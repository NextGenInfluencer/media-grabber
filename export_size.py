"""The "Quality and size" choice in Media Tools: what it aims for, and the size to expect.

A share is a share of the original file. Only a GIF is compared with the same GIF at full size,
because GIFs are so much bigger than videos that a share of the video would leave a stamp.
The estimate on the screen and the export both use ``plan``, so they cannot disagree.
"""
import io
import logging
import math
import os
from pathlib import Path
import re
import tempfile
import uuid

import imageio_ffmpeg
from PIL import Image, ImageCms

import job_process as subprocess
from media_export import GIF_COLOURS, GIF_DRAWING, VERTICAL
import upscale
import upscale_video

log = logging.getLogger(__name__)

SHARES = {'none': None, 'half': 0.5, 'quarter': 0.25, 'tenth': 0.1}  # None is "High quality"
VIDEO_FORMATS = {'mp4', 'mp4_hevc', 'mov', 'mkv', 'avi', 'webm'}
SOUND_FORMATS = {'mp3', 'wav', 'm4a', 'flac'}
STILLS = {'jpg': ['-q:v', '2'], 'webp': ['-quality', '90']}  # pictures that can be made to fit a size
PICTURE_TYPES = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff', '.heic', '.avif'}
EFFICIENT_CODECS = {'hevc', 'vp9', 'av1', 'vvc'}

PRORES_BITS = 3.1       # per pixel, measured with prores_ks profile 3
MUCH_ENOUGH = 0.35      # bits per pixel; more is not visible in H.264
TOO_THIN = 0.045        # bits per pixel below which a smaller picture looks better
FOR_CAPTIONS = 0.03     # bits per pixel that sharp letters need on top, also when the video itself is very plain
AT_LEAST = 0.012        # bits per pixel that encoders use even at their lowest rate, measured
LEAST_SOUND = 32        # kbit/s
GIF_FPS = 15
GROWTH = {'gif': 1.85, 'jpg': 1.2, 'webp': 1.2}  # measured: bytes grow with the width to this power
SHORTEST_SIDE = 120     # a GIF or picture never gets smaller than this
SMALLEST_VIDEO = 240
CONTENT = 0.985         # the rest of a video file is the container
TOLERANCE = 1.05
MAX_TRIES = 4
SIZES = {'2160': (3840, 2160), '1080': (1920, 1080), '720': (1280, 720), '480': (854, 480)}  # long and short side
SIDES = (16, 8000)      # pixels a side of someone's own size may have


def choice_of(value):
    """The choice for a sent value. Anything unknown means High quality."""
    return value if value in SHARES else 'none'


def _ffmpeg(*args):
    return subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-hide_banner', '-nostdin', '-y', *args],
                          stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace')


def inspect(path, size=None, whole=True):
    """What the size depends on. ``size`` is the real file size when ``path`` holds only parts of it."""
    text = _ffmpeg('-i', str(path)).stderr
    info = {'size': size or os.path.getsize(path), 'picture': Path(path).suffix.lower() in PICTURE_TYPES}
    if found := re.search(r'Duration: (\d+):(\d+):([\d.]+)', text):
        info['seconds'] = int(found[1]) * 3600 + int(found[2]) * 60 + float(found[3])
    for line in text.splitlines():
        if ': Tile Grid: ' in line and 'width' not in info:  # how phones store a HEIC photo
            line, info['tiles'] = line.replace(': Tile Grid: ', ': Video: '), True
        if ' Video: ' in line and 'width' not in info and 'attached pic' not in line:
            if dims := re.search(r'[ ,](\d{2,5})x(\d{2,5})', line):
                info['codec'] = line.split(' Video: ')[1].split()[0].strip(',')
                info['width'], info['height'] = int(dims[1]), int(dims[2])
                info['pixels'] = kind[1] if (kind := re.search(r', (\w+)(?=[(,])', line)) else ''
                info['fps'] = float(rate[1]) if (rate := re.search(r'([\d.]+) fps', line)) else 30.0
        elif ' Audio: ' in line and 'audio_kbps' not in info:
            info['sound'] = line.split(' Audio: ')[1].split()[0].strip(',')
            info['audio_kbps'] = int(rate[1]) if (rate := re.search(r'(\d+) kb/s', line)) else 160
            info['hz'] = int(hz[1]) if (hz := re.search(r'(\d+) Hz', line)) else 48000
            layout = line.split(' Hz, ')[-1].split(',')[0]
            info['channels'] = {'mono': 1, '5.1': 6, '5.1(side)': 6, '7.1': 8}.get(layout, 2)
        elif turn := re.search(r'rotation of (-?[\d.]+) degrees', line):
            if 'width' in info and round(abs(float(turn[1]))) % 180 == 90:
                info['width'], info['height'] = info['height'], info['width']
    info['whole'] = whole
    if info['picture']:
        info.pop('seconds', None)  # FFmpeg counts a JPG as one video frame
        if 'width' in info and _on_its_side(path):
            info['width'], info['height'] = info['height'], info['width']
    return info


PHONE_TYPES = {'.heic', '.avif'}  # FFmpeg reads their pictures, and forgets which colours they are in


def colour_profile(path):
    """The ICC profile in a HEIC or AVIF photo, or None. Photos of an iPhone have more vivid colours than the normal ones (Display P3)."""
    with open(path, 'rb') as file:
        head = file.read(1_000_000)
    for found in re.finditer(b'colr(?:prof|rICC)', head):
        length = int.from_bytes(head[max(0, found.start() - 4):found.start()], 'big')
        profile = head[found.end():found.start() - 4 + length]
        if len(profile) == length - 12 >= 128 and profile[36:40] == b'acsp':
            return profile
    return None


def one_picture(path, info, folder):
    """A photo of a phone as one plain picture in ``folder``, in normal colours (sRGB), which look the same on every site and in a video.

    FFmpeg allows no filters where it puts the tiles of a photo together. Any other file stays.
    """
    profile = colour_profile(path) if info['picture'] and Path(path).suffix.lower() in PHONE_TYPES else None
    if not info.get('tiles') and not profile:
        return path
    whole = Path(folder) / f'{uuid.uuid4().hex}.png'
    _ffmpeg('-i', str(path), '-frames:v', '1', str(whole))
    if not whole.is_file():
        return path
    if profile:
        try:
            with Image.open(whole) as opened:
                clear = opened.getchannel('A') if 'A' in opened.getbands() else None
                normal = ImageCms.profileToProfile(opened.convert('RGB'), ImageCms.ImageCmsProfile(io.BytesIO(profile)), ImageCms.createProfile('sRGB'),
                                                   renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC)
            if clear:
                normal.putalpha(clear)
            normal.info.clear()
            normal.save(whole, compress_level=1)
        except (ImageCms.PyCMSError, OSError) as error:  # a damaged profile: the photo is still worth more than an error
            log.warning('The colours of this photo stay as they are stored: %s', error)
    return str(whole)


def _on_its_side(path):
    """Whether a photo is stored sideways, as phones do. FFmpeg turns it when it reads it, but does not say so beforehand."""
    try:
        with Image.open(path) as picture:
            return picture.getexif().get(0x0112, 1) in (5, 6, 7, 8)
    except OSError:
        return False


def sample(path, info, kind):
    """Bytes of one full-size GIF frame, or of the JPG or WebP, measured on the file itself."""
    if 'width' not in info:
        return None
    with tempfile.TemporaryDirectory(prefix='mg-size-') as folder:
        out, path = Path(folder) / f'sample.{kind}', one_picture(path, info, folder)
        if kind in STILLS:
            _ffmpeg('-i', str(path), '-frames:v', '1', *STILLS[kind], str(out))
            return out.stat().st_size if out.is_file() else None
        seconds = info.get('seconds') or 0
        # Clips often start still, so look at three places when the whole file is here.
        spots = [seconds * part for part in (0.1, 0.5, 0.85)] if info['whole'] and seconds > 2 else [0]
        sizes = []
        for spot in spots:
            out.unlink(missing_ok=True)
            _ffmpeg('-ss', str(spot), '-t', str(6 / GIF_FPS), '-i', str(path), '-frames:v', '6', '-an', '-vf',
                    f'fps={GIF_FPS},split[a][b];[a]{GIF_COLOURS}[c];[b][c]{GIF_DRAWING}', str(out))
            if out.is_file() and out.stat().st_size:
                sizes.append(out.stat().st_size / 6)
        return sum(sizes) / len(sizes) if sizes else None


def boxed(length, share):
    """Pixels of a side of the crop box. ``media_tools`` gives FFmpeg the same sum."""
    return int(length * share / 2 + 0.1) * 2


def picture_size(info, resize, follow, turn=0, box=None):
    """Width and height after turning the picture, and after the Shape choice. ``box`` is (x, y, width, height) in shares."""
    width, height = info['width'], info['height']
    if turn % 180:
        width, height = height, width
    if follow and not info['picture']:
        resize = 'crop_9_16'
    elif box:
        width, height = boxed(width, box[2]), boxed(height, box[3])
        return (min(width, height),) * 2 if resize == 'crop_1_1' else (width, height)
    kind, _, ratio = (resize or 'none').rpartition('_')[0].rpartition('_')
    side = (resize or 'none').rpartition('_')[2]
    if kind not in {'crop', 'pad', 'pad_blur'} or not (ratio.isdigit() and side.isdigit()):
        return width, height
    if kind != 'crop':
        return (1080, 1920) if ratio == '9' else (1920, 1080)
    shape = int(ratio) / int(side)
    return _even(min(width, height * shape)), _even(min(height, width / shape))


def sized(width, height, size, step=1):
    """Width and height for a chosen resolution. ``size`` is a name of SIZES, or someone's own (width, height).

    A name keeps the shape and fits it in, lying or standing. Of the own sides, a missing one follows from the shape.
    The sides are multiples of ``step``.
    """
    if size in SIZES:
        longer, shorter = SIZES[size]
        scale = min(longer / max(width, height), shorter / min(width, height))
        sides = width * scale, height * scale
    else:
        wide, high = size
        sides = wide or width * high / height, high or height * wide / width
    # Half-way is down, so someone's own odd side becomes the even one below it.
    return tuple(max(2, math.ceil(side / step - 0.5) * step) for side in sides)


def plan(info, output_format, choice, *, resize='none', follow=False, start=None, end=None, grain=0, larger=None,
         turn=0, box=None, size=None, mute=False, captions=False):
    """What to aim for. The format 'copy' only cuts, see ``media_tools``. ``bytes`` is the expected size, or None when nobody can tell.

    ``target`` is set when the export has to be fitted to that size. ``scale`` is how much smaller
    the picture gets, and ``width`` and ``height`` are the result. For a GIF or JPG it is a first guess.
    ``larger`` is 2 or 4 for a picture that is upscaled: it then gets no size to fit, only its new
    width and height, and ``shaped`` holds the ones it had before. ``enlarged_from`` is the size of the
    part that a crop to 9:16 cuts out, when that is smaller than the finished video. ``size`` is a chosen
    resolution (see ``sized``): the picture then has exactly that one, and ``resized`` holds it.
    """
    if mute and output_format not in {'copy', *SOUND_FORMATS}:
        info = {name: value for name, value in info.items() if name != 'audio_kbps'}
    choice = choice_of(choice)
    share = SHARES[choice]
    whole = info.get('seconds') or 0
    seconds = max(0.1, min(end or whole, whole) - (start or 0)) if whole else 0
    original = info['size'] * (seconds / whole if whole else 1)
    result = {'choice': choice, 'bytes': None, 'target': None, 'seconds': seconds, 'original': original, 'selectable': True}

    if output_format == 'copy':
        sound = info.get('audio_kbps', 0) * 1000 / 8 * seconds if mute and 'width' in info else 0
        return result | {'selectable': False, 'bytes': max(1, original - sound)} | {side: info[side] for side in ('width', 'height') if side in info}
    if output_format in SOUND_FORMATS:
        hz, channels = info.get('hz', 48000), info.get('channels', 2)
        rate = {'mp3': 40000, 'm4a': min(32000, hz * channels * 6 / 8)}.get(output_format, hz * channels * 2)
        has_sound = seconds and 'audio_kbps' in info and output_format != 'flac'  # how far FLAC packs depends on the song
        return result | {'selectable': False, 'bytes': rate * seconds if has_sound else None}
    if 'width' not in info:
        if output_format in VIDEO_FORMATS and share and seconds:
            result['bytes'] = result['target'] = original * share
        return result

    width, height = picture_size(info, resize, follow, turn, box)
    before = width * height
    size = None if larger else size
    sides_cut = (follow or resize == 'crop_9_16') and not info['picture'] and width < info['height' if turn % 180 else 'width'] - 1
    if size:
        part = width, height
        shape = re.fullmatch(r'crop_(\d+)_(\d+)', 'crop_9_16' if follow and not info['picture'] else resize or '')
        if shape:  # 606 × 1080 is as close as even sides get to 9:16, and 1080 × 1920 is it
            width = height * int(shape[1]) / int(shape[2])
        width, height = sized(width, height, size, 2 if output_format in VIDEO_FORMATS | {'mov_prores'} else 1)
        result['resized'] = True
        result['stretched'] = max(width / part[0], height / part[1]) > 1.01
    elif sides_cut and width < VERTICAL[0] and output_format in VIDEO_FORMATS | {'mov_prores'}:
        result['enlarged_from'] = (_even(width), _even(height))
        width, height = VERTICAL  # the size apps expect for a vertical video, as with black or blurred bars
    pixels = width * height
    even = _even if output_format in VIDEO_FORMATS or output_format == 'mov_prores' else int
    result |= {'scale': 1, 'width': even(width), 'height': even(height)}
    if larger and output_format in upscale_video.FORMATS and not info['picture'] and seconds:
        width, height = result.get('enlarged_from') or (result['width'], result['height'])
        big = upscale_video.size_of(width, height)
        return result | {'selectable': False, 'larger': larger, 'shaped': (width, height), 'width': big[0], 'height': big[1], 'enlarged_from': None}
    if larger and output_format in upscale.FORMATS:
        big = upscale.target_size(result['width'], result['height'], larger)
        return result | {'selectable': False, 'larger': larger, 'shaped': (result['width'], result['height']),
                         'width': big[0], 'height': big[1]}

    def shrunk(scale):
        return {'scale': scale} | ({'width': _even(width * scale), 'height': _even(height * scale)} if scale < 1 else {})

    if output_format == 'mov_prores':
        return result | {'selectable': False, 'bytes': pixels * info['fps'] * seconds * PRORES_BITS / 8 or None}
    if output_format in GROWTH:
        if output_format in STILLS and not info['picture']:
            return result | {'selectable': False}
        if size:  # these are fitted by making the picture smaller, which would undo the resolution
            result['selectable'], share = False, None
            result['choice'] = 'none'
        if not (one := info.get(output_format)):
            return result
        full = one * (pixels / (info['width'] * info['height'])) ** (GROWTH[output_format] / 2 if size else 1) * (GIF_FPS * seconds if output_format == 'gif' and seconds else 1)
        goal = (full if output_format == 'gif' else original) * (share or 1)
        if share is None or full <= goal:
            return result | {'bytes': full, 'full': full}
        smallest = min(1, SHORTEST_SIDE / min(width, height))
        return result | {'bytes': max(goal, full * smallest ** GROWTH[output_format]), 'target': goal, 'full': full, 'smallest': smallest,
                         **shrunk(max(smallest, (goal / full) ** (1 / GROWTH[output_format])))}
    if output_format not in VIDEO_FORMATS:
        return result | {'selectable': False}
    if not seconds or info['picture']:
        return result

    if share is None:
        # Newer formats need about half the space, so H.264 needs twice as much to look the same.
        newer = info['codec'] in EFFICIENT_CODECS
        factor = 2 if newer and output_format not in {'mp4_hevc', 'webm'} else 1
        if grain:
            factor *= 2
        if size:  # fewer pixels need less, and enlarged ones hold little that is new
            factor *= (pixels / before) ** (0.75 if pixels < before else 0.5)
        most = pixels * info['fps'] * seconds * MUCH_ENOUGH / 8
        letters = pixels * info['fps'] * seconds * FOR_CAPTIONS / 8 if captions else 0
        result['bytes'] = result['target'] = min(original * factor + letters, max(most, original * 0.1))
    else:
        # Nothing gets smaller than the lowest rate of the smallest picture, so promise that instead.
        smallest = 1 if size else min(1, SMALLEST_VIDEO / min(width, height))
        least = max(20, pixels * smallest ** 2 * info['fps'] * AT_LEAST / 1000) + ('audio_kbps' in info) * LEAST_SOUND
        least = least * 1000 / 8 * seconds / CONTENT
        result['bytes'] = result['target'] = max(original * share, least)
        result['at_least'] = least > original * share
    return result | shrunk(video_scale(info, result, width, height, output_format))


def rates(info, wanted, target):
    """Split a size into (video, sound) kbit/s."""
    total = target * 8 / 1000 / wanted['seconds'] * CONTENT
    if 'audio_kbps' not in info:
        return max(20, total), 0
    sound = min(320, max(128, info['audio_kbps']), max(LEAST_SOUND, total * 0.15))
    return max(20, total - sound), round(sound)


def video_scale(info, wanted, width, height, output_format):
    """How much smaller the picture gets, because the rate is too low for the full one. 1 keeps it."""
    if SHARES[wanted['choice']] is None or wanted.get('resized'):
        return 1
    video_kbps, _ = rates(info, wanted, wanted['target'])
    enough = TOO_THIN * (0.6 if output_format in {'mp4_hevc', 'webm'} else 1)
    scale = math.sqrt(video_kbps * 1000 / (width * height * info['fps']) / enough)
    scale = max(scale, min(1, SMALLEST_VIDEO / min(width, height)))
    return 1 if scale > 0.95 else round(scale, 4)


def _even(length):
    return int(length / 2 + 1e-6) * 2


def scale_filter(scale):
    return f'scale=trunc(iw*{scale:.4f}/2)*2:trunc(ih*{scale:.4f}/2)*2'


def fit(encode, target, first, smallest, power):
    """Encode until the file is close to ``target``, and never end on a file that is too big if a smaller one fits.

    ``encode(value)`` returns the size in bytes, which grows with ``value`` to about the ``power``.
    A rate (power 1) only goes down from ``first``. A picture scale may also go up, to 1.
    """
    most = 1 if power > 1 else first
    value, tries = first, {}
    while True:
        size = tries[value] = encode(value)
        fits = size <= target * TOLERANCE
        if fits and (power == 1 or size >= target * 0.8 or value >= most):
            return size
        fitting = [tried for tried in tries if tries[tried] <= target * TOLERANCE]
        if len(tries) >= MAX_TRIES:
            return size if fits or not fitting else encode(max(fitting))
        if len(tries) > 1:
            # Two results show how this very file grows.
            near, far = sorted(tries, key=lambda tried: abs(math.log(tries[tried] / target)))[:2]
            if tries[near] != tries[far]:
                power = min(6, max(0.5, math.log(tries[near] / tries[far]) / math.log(near / far)))
            value = near
        value = max(smallest, min(most, value * (target * 0.97 / tries[value]) ** (1 / power)))
        if any(abs(value / tried - 1) < 0.01 for tried in tries):
            return size if fits or not fitting else encode(max(fitting))


def words(size):
    if size < 1e6:
        return f'{max(1, round(size / 1024))} KB'
    size /= 1024 ** 2
    return f'{size:.0f} MB' if size >= 9.95 else f'{size:.1f} MB'


def dimensions(source):
    return f", {source['width']} × {source['height']}" if source.get('width') else ''


def describe(info, wanted, output_format):
    """The line under the choice."""
    size, share = wanted['bytes'], SHARES[wanted['choice']]
    if wanted.get('larger'):
        unused = ' The size choice above is not used while Upscale is on.' if share else ''
        before = f"The original is {words(wanted['original']) + dimensions(info)}."
        if (wanted['width'], wanted['height']) == wanted['shaped']:
            stays = dimensions(wanted)[2:]
            line = f'This picture is already as large as the app makes them, so it stays {stays}.' if info['picture'] \
                else f'This video is already as large as the app makes them, so it stays {stays}.'
            return f'{line} {before}{unused}'
        held = wanted['width'] < wanted['shaped'][0] * wanted['larger'] - 1
        larger = dimensions(wanted)[2:]
        return (f'It will be {larger}, the largest the app makes.' if held else f'It will be {larger}.') + f' {before}{unused}'
    if output_format == 'png':
        return 'PNG keeps every detail, so its size cannot be chosen.' + (f' It will be {dimensions(wanted)[2:]}.' if 'width' in wanted else '')
    if output_format in STILLS and not info['picture']:
        return f'Saves the first picture of the video{dimensions(wanted)}.'
    if not size:
        return 'The size of this file cannot be told in advance.'
    trimmed = info.get('seconds') and wanted['seconds'] < info['seconds'] - 0.05
    was, will_be = words(wanted['original']) + dimensions(info), words(size) + dimensions(wanted)
    before = f'This part of the original is {was}.' if trimmed else f'The original is {was}.'
    line = (f'Roughly {will_be}.' if output_format in {*GROWTH, 'mov_prores'} else f'About {will_be}.') + f' {before}'
    if wanted.get('resized') and output_format in GROWTH:
        line += " With an exact resolution, the size of the file can't be chosen too."
    if output_format == 'gif' and share:
        line = f"Roughly {will_be}. At full size this GIF would be {words(wanted['full'])}."
    if wanted.get('enlarged_from') and wanted['width'] > wanted['enlarged_from'][0]:
        line += f" The part you keep is {dimensions(dict(zip(('width', 'height'), wanted['enlarged_from'])))[2:]}, so it is enlarged and doesn't get sharper."
    if wanted.get('stretched'):
        line += " It is enlarged, so it doesn't get sharper."
    if output_format == 'mov_prores':
        return line + ' ProRes files are always big.'
    if wanted.get('at_least') or wanted['target'] and size > wanted['target'] * 1.2:
        return line + ' It cannot get smaller than this.'
    if share is None and output_format in VIDEO_FORMATS and size > wanted['original'] * 1.2:
        return line + ' It needs more space to look the same in this format.'
    return line
