"""BiRefNet lite, the model behind "Remove the background", written for PyTorch.

By Peng Zheng and others, MIT licence (https://github.com/ZhengPeng7/BiRefNet, and huggingface.co/ZhengPeng7/BiRefNet_lite). Its
backbone is Swin Transformer by Microsoft, MIT licence. This is the part of their code that looks at pictures, for the one shape that
the lite model has; what is needed to train it, and the other shapes, are left out. The names of the parts are those in the model's
file. On an NVIDIA card it is about four times as fast as the ONNX file of the same model.
"""
import json
import struct

import numpy as np
import torch
from torch import nn
import torch.nn.functional as F
from torchvision.ops import deform_conv2d

WINDOW = 7
WIDE = (1536, 768, 384, 192)  # channels of the four stages, the smallest picture first
ONLY_FOR_TRAINING = ('decoder.conv_ms_spvn_', 'decoder.gdt_convs_pred_')


def _sized(x, like):
    return F.interpolate(x, size=like.shape[2:], mode='bilinear', align_corners=True)


# ─── Swin Transformer, tiny ───

def _windows(x):
    count, high, wide, deep = x.shape
    return x.view(count, high // WINDOW, WINDOW, wide // WINDOW, WINDOW, deep).permute(0, 1, 3, 2, 4, 5).reshape(-1, WINDOW * WINDOW, deep)


class Attention(nn.Module):
    def __init__(self, deep, heads):
        super().__init__()
        self.heads = heads
        self.relative_position_bias_table = nn.Parameter(torch.zeros((2 * WINDOW - 1) ** 2, heads))
        spots = torch.stack(torch.meshgrid(torch.arange(WINDOW), torch.arange(WINDOW), indexing='ij')).flatten(1)
        apart = (spots[:, :, None] - spots[:, None, :]) + WINDOW - 1
        self.register_buffer('relative_position_index', apart[0] * (2 * WINDOW - 1) + apart[1])
        self.qkv = nn.Linear(deep, deep * 3)
        self.proj = nn.Linear(deep, deep)

    def forward(self, x, mask):
        count, spots, deep = x.shape
        q, k, v = self.qkv(x).view(count, spots, 3, self.heads, deep // self.heads).permute(2, 0, 3, 1, 4)
        looks = (q * (deep // self.heads) ** -0.5) @ k.transpose(-2, -1) + self.relative_position_bias_table[self.relative_position_index].permute(2, 0, 1)
        if mask is not None:
            looks = (looks.view(-1, len(mask), self.heads, spots, spots) + mask[:, None]).view(count, self.heads, spots, spots)
        return self.proj((looks.softmax(-1) @ v).transpose(1, 2).reshape(count, spots, deep))


class Mlp(nn.Module):
    def __init__(self, deep):
        super().__init__()
        self.fc1, self.fc2 = nn.Linear(deep, deep * 4), nn.Linear(deep * 4, deep)

    def forward(self, x):
        return self.fc2(F.gelu(self.fc1(x)))


class Block(nn.Module):
    def __init__(self, deep, heads, shift):
        super().__init__()
        self.shift = shift
        self.norm1, self.attn = nn.LayerNorm(deep), Attention(deep, heads)
        self.norm2, self.mlp = nn.LayerNorm(deep), Mlp(deep)

    def forward(self, x, mask):
        """``x`` is (count, high, wide, deep)."""
        count, high, wide, deep = x.shape
        y = F.pad(self.norm1(x), (0, 0, 0, -wide % WINDOW, 0, -high % WINDOW))
        if self.shift:
            y = torch.roll(y, (-self.shift, -self.shift), (1, 2))
        down, across = y.shape[1:3]
        y = self.attn(_windows(y), mask if self.shift else None)
        y = y.view(count, down // WINDOW, across // WINDOW, WINDOW, WINDOW, deep).permute(0, 1, 3, 2, 4, 5).reshape(count, down, across, deep)
        if self.shift:
            y = torch.roll(y, (self.shift, self.shift), (1, 2))
        x = x + y[:, :high, :wide]
        return x + self.mlp(self.norm2(x))


class Merging(nn.Module):
    def __init__(self, deep):
        super().__init__()
        self.reduction, self.norm = nn.Linear(4 * deep, 2 * deep, bias=False), nn.LayerNorm(4 * deep)

    def forward(self, x):
        x = F.pad(x, (0, 0, 0, x.shape[2] % 2, 0, x.shape[1] % 2))
        return self.reduction(self.norm(torch.cat([x[:, 0::2, 0::2], x[:, 1::2, 0::2], x[:, 0::2, 1::2], x[:, 1::2, 1::2]], -1)))


class Stage(nn.Module):
    def __init__(self, deep, blocks, heads, last):
        super().__init__()
        self.blocks = nn.ModuleList(Block(deep, heads, WINDOW // 2 * (number % 2)) for number in range(blocks))
        self.downsample = None if last else Merging(deep)

    @staticmethod
    def mask(x):
        """Which points of a window may look at each other after the picture was rolled: those that were neighbours before."""
        high, wide = (side + -side % WINDOW for side in x.shape[1:3])
        parts = (slice(0, -WINDOW), slice(-WINDOW, -(WINDOW // 2)), slice(-(WINDOW // 2), None))
        areas = torch.zeros(1, high, wide, 1, device=x.device)
        for number, (down, across) in enumerate((down, across) for down in parts for across in parts):
            areas[:, down, across] = number
        areas = _windows(areas)[..., 0]
        return torch.where(areas[:, None] == areas[:, :, None], 0.0, -100.0).to(x.dtype)

    def forward(self, x):
        mask = self.mask(x)
        for block in self.blocks:
            x = block(x, mask)
        return x


class PatchEmbed(nn.Module):
    def __init__(self, deep):
        super().__init__()
        self.proj, self.norm = nn.Conv2d(3, deep, 4, 4), nn.LayerNorm(deep)

    def forward(self, x):
        return self.norm(self.proj(F.pad(x, (0, -x.shape[3] % 4, 0, -x.shape[2] % 4))).permute(0, 2, 3, 1))


class Swin(nn.Module):
    def __init__(self):
        super().__init__()
        self.patch_embed = PatchEmbed(96)
        self.layers = nn.ModuleList(Stage(96 * 2 ** number, blocks, 3 * 2 ** number, number == 3) for number, blocks in enumerate((2, 2, 6, 2)))
        for number in range(4):
            self.add_module(f'norm{number}', nn.LayerNorm(96 * 2 ** number))

    def forward(self, x):
        x, seen = self.patch_embed(x), []
        for number, stage in enumerate(self.layers):
            x = stage(x)
            seen.append(getattr(self, f'norm{number}')(x).permute(0, 3, 1, 2).contiguous())
            if stage.downsample is not None:
                x = stage.downsample(x)
        return seen


# ─── The decoder ───

class Deformable(nn.Module):
    def __init__(self, into, out, size):
        super().__init__()
        self.padding = size // 2
        self.offset_conv = nn.Conv2d(into, 2 * size * size, size, padding=self.padding)
        self.modulator_conv = nn.Conv2d(into, size * size, size, padding=self.padding)
        self.regular_conv = nn.Conv2d(into, out, size, padding=self.padding, bias=False)

    def forward(self, x):
        return deform_conv2d(x, self.offset_conv(x), self.regular_conv.weight, padding=self.padding, mask=2 * torch.sigmoid(self.modulator_conv(x)))


class DeformableStep(nn.Module):
    def __init__(self, into, out, size):
        super().__init__()
        self.atrous_conv, self.bn = Deformable(into, out, size), nn.BatchNorm2d(out)

    def forward(self, x):
        return F.relu(self.bn(self.atrous_conv(x)))


class Pyramid(nn.Module):
    def __init__(self, deep):
        super().__init__()
        self.aspp1 = DeformableStep(deep, 256, 1)
        self.aspp_deforms = nn.ModuleList(DeformableStep(deep, 256, size) for size in (1, 3, 7))
        self.global_avg_pool = nn.Sequential(nn.AdaptiveAvgPool2d(1), nn.Conv2d(deep, 256, 1, bias=False), nn.BatchNorm2d(256), nn.ReLU())
        self.conv1, self.bn1 = nn.Conv2d(256 * 5, deep, 1, bias=False), nn.BatchNorm2d(deep)

    def forward(self, x):
        parts = [self.aspp1(x), *(step(x) for step in self.aspp_deforms), self.global_avg_pool(x).expand(-1, -1, *x.shape[2:])]
        return F.relu(self.bn1(self.conv1(torch.cat(parts, 1))))


class DecoderBlock(nn.Module):
    def __init__(self, into, out):
        super().__init__()
        self.conv_in, self.bn_in = nn.Conv2d(into, 64, 3, padding=1), nn.BatchNorm2d(64)
        self.dec_att = Pyramid(64)
        self.conv_out, self.bn_out = nn.Conv2d(64, out, 3, padding=1), nn.BatchNorm2d(out)

    def forward(self, x):
        return self.bn_out(self.conv_out(self.dec_att(F.relu(self.bn_in(self.conv_in(x))))))


class Lateral(nn.Module):
    def __init__(self, deep):
        super().__init__()
        self.conv = nn.Conv2d(deep, deep, 1)

    def forward(self, x):
        return self.conv(x)


class FromPicture(nn.Module):
    """The picture itself once more, cut into tiles that lie on top of each other."""

    def __init__(self, tiles, out):
        super().__init__()
        self.conv1, self.conv_out = nn.Conv2d(3 * tiles, 64, 3, padding=1), nn.Conv2d(64, out, 3, padding=1)

    def forward(self, picture, like):
        count, deep, high, wide = picture.shape
        down, across = high // like.shape[2], wide // like.shape[3]
        tiles = picture.view(count, deep, down, high // down, across, wide // across).permute(0, 1, 2, 4, 3, 5).reshape(count, deep * down * across, high // down, wide // across)
        return torch.cat([like, self.conv_out(self.conv1(tiles))], 1)


class Decoder(nn.Module):
    def __init__(self):
        super().__init__()
        one, two, three, four = WIDE
        for number, tiles, deep in ((5, 1024, one), (4, 256, one), (3, 64, two), (2, 16, three), (1, 1, four)):
            self.add_module(f'ipt_blk{number}', FromPicture(tiles, deep // 8))
        self.decoder_block4 = DecoderBlock(one + one // 8, two)
        self.decoder_block3 = DecoderBlock(two + one // 8, three)
        self.decoder_block2 = DecoderBlock(three + two // 8, four)
        self.decoder_block1 = DecoderBlock(four + three // 8, four // 2)
        self.conv_out1 = nn.Sequential(nn.Conv2d(four // 2 + four // 8, 1, 1))
        for number, deep in ((4, two), (3, three), (2, four)):
            self.add_module(f'lateral_block{number}', Lateral(deep))
            self.add_module(f'gdt_convs_{number}', nn.Sequential(nn.Conv2d(deep, 16, 3, padding=1), nn.BatchNorm2d(16), nn.ReLU()))
            self.add_module(f'gdt_convs_attn_{number}', nn.Sequential(nn.Conv2d(16, 1, 1)))

    def forward(self, picture, seen):
        x = seen[3]
        for number in (4, 3, 2):
            x = getattr(self, f'decoder_block{number}')(getattr(self, f'ipt_blk{number + 1}')(picture, x))
            x = x * getattr(self, f'gdt_convs_attn_{number}')(getattr(self, f'gdt_convs_{number}')(x)).sigmoid()
            next_one = seen[number - 2]
            x = _sized(x, next_one) + getattr(self, f'lateral_block{number}')(next_one)
        x = _sized(self.decoder_block1(self.ipt_blk2(picture, x)), picture)
        return self.conv_out1(self.ipt_blk1(picture, x))


class BiRefNetLite(nn.Module):
    def __init__(self):
        super().__init__()
        self.bb = Swin()
        self.squeeze_module = nn.Sequential(DecoderBlock(sum(WIDE), WIDE[0]))
        self.decoder = Decoder()

    def forward(self, picture):
        """Pictures of (count, 3, 1024, 1024) with the usual means and spreads; the answer goes through a sigmoid."""
        half = self.bb(F.interpolate(picture, size=[side // 2 for side in picture.shape[2:]], mode='bilinear', align_corners=True))
        seen = [torch.cat([large, _sized(small, large)], 1) for large, small in zip(self.bb(picture), half)]
        seen[3] = self.squeeze_module(torch.cat([*(_sized(one, seen[3]) for one in seen[:3]), seen[3]], 1))
        return self.decoder(picture, seen)


KINDS = {'F16': np.float16, 'F32': np.float32, 'I64': np.int64}


def weights(path):
    """The numbers in a .safetensors file: the length of a list in 8 bytes, the list (what, which kind, where), and the numbers.
    The library for it is not in the AI packs, and packs that are installed already would never get it."""
    with open(path, 'rb') as file:
        (length,) = struct.unpack('<Q', file.read(8))
        listed, numbers = json.loads(file.read(length)), file.read()
    return {name: torch.from_numpy(np.frombuffer(numbers, KINDS[one['dtype']], offset=one['data_offsets'][0], count=int(np.prod(one['shape'], dtype=np.int64))).reshape(one['shape']).copy())
            for name, one in listed.items() if name != '__metadata__'}


def load(path):
    """The model with the weights from its file."""
    model = BiRefNetLite()
    model.load_state_dict({name: value for name, value in weights(path).items() if not name.startswith(ONLY_FOR_TRAINING)})
    return model.eval()
