"""Take the background away behind people and things, for pictures and videos that lie on top in Captions Studio.

The model (BiRefNet lite) says for every point of a picture how much of it belongs to what is in front. What is left becomes a
see-through copy, a PNG or a WebM; the file itself stays, so the background can come back.
"""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import math
from pathlib import Path
import subprocess
import uuid

import cv2
import imageio_ffmpeg
import numpy as np
from PIL import Image

from ai_core import gpu, hardware, models
from ai_core.onnx_runtime import select_providers
import captions_layer_media as layer_media
import export_size
import job_process as process

FAST, ANY = 'birefnet-lite-torch', 'birefnet-lite'  # the same model: for PyTorch on an NVIDIA card, and for every other PC
TOGETHER = 4         # pictures that go through a large card at once
SIDE = 1024          # the model looks at pictures of this size
LONGEST_SIDE = 1920  # of a see-through video
SPARE = 0.5          # seconds before and after the part that is used
LONGEST = 300        # seconds in one go
MEANS, SPREADS = np.float32([0.485, 0.456, 0.406]), np.float32([0.229, 0.224, 0.225])


def _nvidia():
    if not hardware.current_profile().startswith('gpu'):
        return False
    try:
        import torch
    except (ImportError, OSError):
        return False
    return torch.cuda.is_available()


def model():
    """Which file of the model this PC works with. With the other one an NVIDIA card would take four times as long."""
    return FAST if _nvidia() else ANY


def cutter():
    """The model, loaded once for a whole job. Its ``many`` takes pictures (BGR) and says for each how much of every point belongs to
    what is in front, from 0 to 1. ``together`` is how many it likes to have at once."""
    return Card() if model() == FAST else Cutter()


class Card:
    """The model in PyTorch, on an NVIDIA card."""

    def __init__(self):
        path = models.ensure(FAST)
        import torch
        from ai_core import birefnet_lite
        self.torch, self.together = torch, TOGETHER if torch.cuda.get_device_properties(0).total_memory > 7.5e9 else 1
        self.model = birefnet_lite.load(path).half().cuda().to(memory_format=torch.channels_last)
        self.means, self.spreads = (torch.tensor(each, device='cuda').view(1, 3, 1, 1) for each in (MEANS, SPREADS))

    def many(self, pictures):
        try:
            return self._look(pictures)
        except self.torch.cuda.OutOfMemoryError:
            self.torch.cuda.empty_cache()
            if len(pictures) == 1:
                raise ValueError('The graphics card has no memory left for this. Close other programs that use it and try again.') from None
            self.together = 1
            return [self._look([picture])[0] for picture in pictures]

    def _look(self, pictures):
        torch, resize = self.torch, self.torch.nn.functional.interpolate
        with torch.inference_mode():
            x = torch.from_numpy(np.stack(pictures)).cuda().permute(0, 3, 1, 2).flip(1).float() / 255
            size = x.shape[2:]
            x = (resize(x, (SIDE, SIDE), mode='bilinear', antialias=True, align_corners=False) - self.means) / self.spreads
            front = self.model(x.half().to(memory_format=torch.channels_last)).float().sigmoid()
            return list(resize(front, size, mode='bilinear', align_corners=False)[:, 0].cpu().numpy())

    def close(self):
        self.model = None
        self.torch.cuda.empty_cache()


class Cutter:
    """The model as an ONNX file, for the processor and for cards of AMD and Intel."""
    together = 1

    def close(self):
        self.session = None

    def many(self, pictures):
        return [self(picture) for picture in pictures]

    def __init__(self):
        path, providers = models.ensure(ANY), select_providers()
        import onnxruntime
        options = onnxruntime.SessionOptions()
        options.log_severity_level = 4
        self.session = onnxruntime.InferenceSession(str(path), options, providers=providers)
        self.name = self.session.get_inputs()[0].name

    def __call__(self, picture):
        """How much of each point belongs to what is in front, from 0 to 1. ``picture`` is BGR."""
        height, width = picture.shape[:2]
        small = cv2.cvtColor(cv2.resize(picture, (SIDE, SIDE), interpolation=cv2.INTER_AREA if max(height, width) > SIDE else cv2.INTER_LINEAR), cv2.COLOR_BGR2RGB)
        ready = ((small.astype(np.float32) / 255 - MEANS) / SPREADS).transpose(2, 0, 1)[None]
        front = self.session.run(None, {self.name: ready})[-1][0, 0].astype(np.float32)
        if front.min() < -0.01 or front.max() > 1.01:
            front = 1 / (1 + np.exp(-front))
        return np.clip(cv2.resize(front, (width, height), interpolation=cv2.INTER_LINEAR), 0, 1)


def without_rim(picture, front):
    """The colours of what is in front, without the background that shines through at its edges and in hair."""
    height, width = front.shape
    # What each side looks like round a point, worked out small: these are only broad colours.
    small = max(1, round(min(height, width) / 360))
    size = (max(1, width // small), max(1, height // small))
    colour, share = cv2.resize(picture, size, interpolation=cv2.INTER_AREA).astype(np.float32), cv2.resize(front, size, interpolation=cv2.INTER_AREA)
    held = cv2.blur(share, (31, 31))
    inside = cv2.blur(colour * share[..., None], (31, 31)) / (held[..., None] + 1e-4)
    behind = cv2.blur(colour * (1 - share[..., None]), (31, 31)) / (1 - held[..., None] + 1e-4)
    done = picture.copy()
    done[front <= 0.02] = 0
    down, across = np.nonzero((front > 0.02) & (front < 0.98))
    if len(down):
        spots = np.minimum(down // small, size[1] - 1), np.minimum(across // small, size[0] - 1)
        part, near, far = front[down, across][:, None], inside[spots], behind[spots]
        done[down, across] = np.clip(near + part * (picture[down, across] - part * near - (1 - part) * far), 0, 255).astype(np.uint8)
    return done


def steady(before, now, after):
    """A point that is wrong in one picture only, while the ones before and after agree, is taken from those."""
    agree = np.abs(before - after) < 0.1
    alone = (np.abs(now - before) > 0.1) & (np.abs(now - after) > 0.1)
    return np.where(agree & alone, (before + after) / 2, now)


def estimate(entry, long):
    """About how many seconds of work it is."""
    fast = hardware.current_profile().startswith('gpu')
    if entry['kind'] == 'image':
        return 8 if fast else 20
    pictures = (long + 2 * SPARE) * min(30, entry.get('fps', 30))
    return round(6 + pictures * (0.055 if fast else 6.5))


def still(folder, entry):
    """A see-through copy of a picture. Returns its entry."""
    with Image.open(folder / entry['file']) as source:
        picture = np.asarray(source.convert('RGBA'))
    colours = cv2.cvtColor(picture[..., :3], cv2.COLOR_RGB2BGR)
    with gpu.lease('cutout', 3):
        looking = cutter()
        front = looking.many([colours])[0] * (picture[..., 3] / 255)
        looking.close()
    name = f'layer_{uuid.uuid4().hex[:12]}.png'
    done = np.dstack([cv2.cvtColor(without_rim(colours, front), cv2.COLOR_BGR2RGB), (front * 255).round().astype(np.uint8)])
    Image.fromarray(done, 'RGBA').save(folder / name)
    return dict(kind='image', file=name, name=entry['name'], width=picture.shape[1], height=picture.shape[0])


def clip(folder, entry, begin, long, progress=None):
    """A see-through copy of a part of a video. Returns its entry and the second at which that part begins."""
    source, facts = folder / entry['file'], export_size.inspect(folder / entry['file'])
    first = max(0.0, begin - SPARE)
    length = min(entry['duration'], begin + long + SPARE) - first
    if length > LONGEST + 2 * SPARE:
        raise ValueError('The background can be removed from up to 5 minutes at once. Make the layer shorter first.')
    rate = min(30.0, facts.get('fps') or 30.0)
    first = math.floor(first * rate) / rate
    scale = min(1.0, LONGEST_SIDE / max(entry['width'], entry['height']))
    width, height = (max(2, round(entry[side] * scale / 2) * 2) for side in ('width', 'height'))
    count, exe = max(1, round(length * rate)), [imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-v', 'error', '-y']
    name = f'layer_{uuid.uuid4().hex[:12]}.webm'
    working = f'.working_{uuid.uuid4().hex[:12]}.webm'
    matrix = f"setparams=colorspace={entry['matrix']}," if entry.get('matrix') else ''
    reader = process.Popen([*exe, *(['-c:v', entry['decoder']] if entry.get('decoder') else []), '-ss', f'{first:.4f}', '-i', entry['file'], '-an', '-vf', f'{matrix}fps={rate:.5f}:start_time=0,scale={width}:{height}', '-frames:v', str(count),
                            '-pix_fmt', 'bgr24', '-f', 'rawvideo', '-'], cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    sound = ['-ss', f'{first:.4f}', '-t', f'{count / rate:.4f}', '-i', entry['file']] if entry.get('has_audio') else []
    writer = process.Popen([*exe, '-f', 'rawvideo', '-pix_fmt', 'bgra', '-s', f'{width}x{height}', '-r', f'{rate:.5f}', '-i', '-', *sound, '-map', '0:v:0', *(['-map', '1:a:0'] if sound else []),
                            '-vf', 'scale=out_color_matrix=bt709:out_range=tv,format=yuva420p', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv',
                            '-c:v', 'libvpx-vp9', '-deadline', 'realtime', '-cpu-used', '6', '-row-mt', '1', '-b:v', '0', '-crf', '20', '-auto-alt-ref', '0', '-g', str(round(rate)),
                            *(['-c:a', 'libopus', '-b:a', '160k'] if sound else []), working], cwd=folder, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    near, waiting, long_ = deque(), deque(), width * height * 3
    done = 0

    def finished(picture, front):
        return np.dstack([without_rim(picture, front), (front * 255).round().astype(np.uint8)]).tobytes()

    try:
        # Reading and writing go on while the model looks, so the graphics card does not wait for them.
        with gpu.lease('cutout', 3), ThreadPoolExecutor(1) as ahead, ThreadPoolExecutor(5) as pool, ThreadPoolExecutor(1) as behind:
            coming = deque(ahead.submit(reader.stdout.read, long_) for _ in range(6))

            def store(ready):
                writer.stdin.write(ready.result())

            def write(before, now, after, picture):
                def work():
                    return finished(picture, now if before is None else steady(before, now, after))
                waiting.append(behind.submit(store, pool.submit(work)))
                while len(waiting) > 10:
                    waiting.popleft().result()

            looking, more = cutter(), True
            while more:
                process.check_cancelled()
                pictures = []
                while more and len(pictures) < looking.together:
                    more = len(data := coming.popleft().result()) == long_
                    if more:
                        coming.append(ahead.submit(reader.stdout.read, long_))
                        pictures.append(np.frombuffer(data, np.uint8).reshape(height, width, 3))
                for seen in zip(pictures, looking.many(pictures) if pictures else []):
                    near.append(seen)
                    if len(near) == 2:
                        write(None, near[0][1], None, near[0][0])
                    elif len(near) == 3:
                        write(near[0][1], near[1][1], near[2][1], near[1][0])
                        near.popleft()
                    done += 1
                if progress and pictures:
                    progress(done / count)
            looking.close()
            if not near:
                raise ValueError('This part of the clip could not be read.')
            if len(near) > 1 or done == 1:
                write(None, near[-1][1], None, near[-1][0])
            while waiting:
                waiting.popleft().result()
        writer.stdin.close()
        if writer.wait():
            raise ValueError('The clip without its background could not be written.')
        process.check_cancelled()
        (folder / working).replace(folder / name)
    except OSError as error:
        process.check_cancelled()  # Stop ends both programs, and then writing to them fails
        raise ValueError('The clip without its background could not be written.') from error
    finally:
        for program in (reader, writer):
            if program.poll() is None:
                program.kill()
            program.wait()
            for pipe in (program.stdout, program.stdin):
                try:
                    if pipe:
                        pipe.close()
                except OSError:
                    pass
        (folder / working).unlink(missing_ok=True)
    made = dict(layer_media.clip_facts(folder / name), file=name, name=entry['name'], duration=round(done / rate, 3))
    return {**made, 'see_through': True, 'decoder': 'libvpx-vp9'}, round(first, 4)
