"""Make a picture larger in Media Tools.

Simple is a careful resize and needs nothing extra. Sharper runs the Real-ESRGAN program with a model
trained on photos; both are a separate download (ai_core/catalog.json). The program is its own
process, so it needs none of the AI libraries, Stop ends it at once, and the graphics memory is free
again when it is done.
"""
import collections
import contextlib
import ctypes
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time

from PIL import Image, ImageChops, ImageDraw, ImageOps, ImageStat

import job_process as subprocess
from ai_core import catalog, gpu, hardware, models, paths
from ai_core.errors import AIUnavailable, ModelMissing

SIZES = {'2x': 2, '4x': 4}
METHODS = ('simple', 'sharper')
FORMATS = {'png', 'jpg', 'webp'}
LONGEST = 8000              # pixels on the long side: more is slow to make and few programs open it

ENGINE, MODEL = 'engine-realesrgan', 'upscale-nomos-webphoto'
PROGRAM = 'realesrgan-ncnn-vulkan.exe'
# The model is an ESRGAN network of the standard shape, so it runs with the description the program
# brings for its own model of that shape. The description its author publishes ends in a step that
# crashes this program; without that step the two give the same picture.
GRAPH = 'models/realesrgan-x4plus.param'
MODEL_SCALE = 4
MODEL_MOST = 80_000_000     # pixels the model's result may have, which keeps a run to about a minute
GRAPHICS_MEMORY_GB = 2      # measured: 1.6 GB on an RTX 3080
WAIT_FOR_GRAPHICS = 120     # seconds to wait while another AI job holds the graphics card
BUSY_BELOW_MB = 1500
CHECK_SIDE = 400
CHECK_LIMIT = 180           # seconds: the first run builds the driver's shader cache, later ones take a few

NOT_ON_THIS_PC = ("The graphics card of this PC can't run the sharper method. "
                  'Simple works everywhere. A newer graphics driver can help.')
OUT_OF_MEMORY = ('The graphics card ran out of memory. Close games and other heavy programs, '
                 'then try again, or use Simple.')
FOLDER_NAME = ('The sharper method cannot write to this folder, because its name has letters the upscaling '
               'program cannot read. Simple works here.')
_PERCENT = re.compile(r'^(\d+(?:\.\d+)?)%')
_DEVICE = re.compile(r'^\[\d+ (.+?)\]')
_check_lock = threading.Lock()


class _OutOfMemory(Exception):
    pass


# ---------------------------------------------------------------- sizes

def factor(value):
    """2 or 4 for a size choice of the page, None for none."""
    return SIZES.get(value)


def target_size(width, height, times):
    """Width and height of a picture made ``times`` larger, held to LONGEST on its long side."""
    scale = max(1, min(times, LONGEST / max(width, height)))
    return max(1, round(width * scale)), max(1, round(height * scale))


def _feed_size(width, height, size):
    """The size that goes into the model, which makes it MODEL_SCALE times larger.

    The model gets the whole picture while its result stays under MODEL_MOST, and never less than
    the wanted size needs.
    """
    most = math.sqrt(MODEL_MOST / (width * height)) / MODEL_SCALE
    least = max(size[0] / width, size[1] / height) / MODEL_SCALE
    scale = min(1, max(most, least))
    return max(1, round(width * scale)), max(1, round(height * scale))


# ---------------------------------------------------------------- pictures

def _opened(source):
    """The picture upright, with 8 bits a channel and in grey or colour, and its colour profile."""
    try:
        with Image.open(source) as opened:
            picture = ImageOps.exif_transpose(opened)
            picture.load()
            profile = opened.info.get('icc_profile')
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise AIUnavailable('This picture could not be opened to make it larger.') from error
    if picture.mode.startswith('I') or picture.mode == 'F':
        picture = picture.convert('I').point(lambda value: value / 256).convert('L')
    if picture.mode not in ('L', 'LA', 'RGB', 'RGBA'):
        clear = 'A' in picture.getbands() or 'transparency' in picture.info
        picture = picture.convert('RGBA' if clear else 'RGB')
    return picture, profile


def _saved(picture, target, profile):
    kind = Path(target).suffix.lower()
    if kind in ('.jpg', '.jpeg'):
        picture.convert('L' if picture.mode in ('L', 'LA') else 'RGB').save(target, quality=95, optimize=True, icc_profile=profile)
    elif kind == '.webp':
        picture.save(target, quality=95, method=4, icc_profile=profile)
    else:
        picture.save(target, icc_profile=profile)


def simple(source, target, times):
    """A careful resize (Lanczos). Adds no detail and changes nothing else."""
    picture, profile = _opened(source)
    _saved(picture.resize(target_size(*picture.size, times), Image.Resampling.LANCZOS), target, profile)


def sharper(source, target, times, progress=None):
    """Real-ESRGAN draws the picture four times larger; a resize then brings it to the wanted size."""
    ready = _ready()
    picture, profile = _opened(source)
    size = target_size(*picture.size, times)
    see_through = picture.getchannel('A') if 'A' in picture.getbands() else None
    feed = picture.convert('RGB')
    feed_size = _feed_size(*picture.size, size)
    if feed_size != feed.size:
        feed = feed.resize(feed_size, Image.Resampling.LANCZOS)
    with _work_folder(Path(target).parent) as folder:
        before, after = folder / 'in.png', folder / 'out.png'
        feed.save(before, compress_level=1)
        megapixels = feed.width * feed.height / 1e6
        with _graphics_card():
            try:
                measured = _run_program(ready, before, after, progress)
            except _OutOfMemory:
                after.unlink(missing_ok=True)
                try:  # small pieces need little memory, and take longer
                    measured = _run_program(ready, before, after, progress, tile=32)
                except _OutOfMemory:
                    raise AIUnavailable(OUT_OF_MEMORY) from None
        try:
            with Image.open(after) as made:
                result = made.convert('RGB')
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            raise AIUnavailable('The upscaler made a picture that could not be read.') from error
    if result.size != size:
        result = result.resize(size, Image.Resampling.LANCZOS)
    if picture.mode in ('L', 'LA'):
        result = result.convert('L')    # the model may tint a grey picture
    if see_through:
        result.putalpha(see_through.resize(size, Image.Resampling.LANCZOS))
    _saved(result, target, profile)
    _remember_speed(megapixels, measured)


def run(method, source, target, times, progress=None):
    """Write ``source`` to ``target``, ``times`` larger. The format follows the name of ``target``."""
    if method == 'sharper':
        sharper(source, target, times, progress)
    else:
        simple(source, target, times)


# ---------------------------------------------------------------- the program

def _engine_folder():
    return paths.ENGINES_DIR / 'realesrgan'


def offered():
    """True where the sharper method can be installed: the program is a Windows one."""
    return os.name == 'nt' and catalog.exists(ENGINE) and catalog.exists(MODEL)


def installed():
    return (offered() and models.installed(ENGINE) and models.installed(MODEL)
            and (_engine_folder() / PROGRAM).is_file() and (_engine_folder() / GRAPH).is_file())


def _ready():
    """(program, folder of the model, name of the model), with the model's description in place."""
    if not installed():
        raise ModelMissing('The sharper method is not on this PC yet. Download it in Media Tools, under Upscale.',
                           setup_hint=MODEL)
    # Windows shows a box that waits for a click when a program starts without this file.
    if not (Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'vulkan-1.dll').is_file():
        raise AIUnavailable(NOT_ON_THIS_PC)
    weights = models.ensure(MODEL)
    description = weights.with_suffix('.param')
    graph = _engine_folder() / GRAPH
    if not description.is_file() or description.stat().st_size != graph.stat().st_size:
        shutil.copyfile(graph, description)
    return _engine_folder() / PROGRAM, weights.parent, weights.stem


def _fits_windows(folder):
    """The program stops at the end when the folder it writes to has letters outside the code page of Windows."""
    try:
        str(folder).encode('mbcs', 'strict')
        return True
    except UnicodeEncodeError:
        return False


def _short_name(folder):
    """The old 8.3 name of a folder, which has plain letters only. Not every drive keeps one."""
    name = ctypes.create_unicode_buffer(1024)
    length = ctypes.windll.kernel32.GetShortPathNameW(str(folder), name, len(name))
    return Path(name.value) if 0 < length < len(name) else folder


@contextlib.contextmanager
def _work_folder(near):
    """A folder for the program's two files: next to the export, or among the temporary files."""
    for parent in (near, tempfile.gettempdir()):
        made = Path(tempfile.mkdtemp(prefix='.upscale-', dir=parent))
        try:
            for folder in (made, _short_name(made)):
                if _fits_windows(folder):
                    yield folder
                    return
        finally:
            shutil.rmtree(made, ignore_errors=True)
    raise AIUnavailable(FOLDER_NAME)


@contextlib.contextmanager
def _graphics_card(patient=False):
    """One heavy job on the graphics card at a time. Stop also works while waiting for the turn. A ``patient`` job, such as a
    video that is half done, waits as long as it takes."""
    try:
        with contextlib.ExitStack() as held:
            deadline = time.monotonic() + (math.inf if patient else WAIT_FOR_GRAPHICS)
            while True:
                subprocess.check_cancelled()
                try:
                    held.enter_context(gpu.lease('upscale', GRAPHICS_MEMORY_GB, timeout=1))
                    break
                except TimeoutError:
                    if time.monotonic() > deadline:
                        raise AIUnavailable('Another AI job is using the graphics card. Try again when it is done.') from None
            yield
    finally:
        gpu.release('upscale')  # the program has ended, so its memory is free again


def _run_program(ready, source, target, progress=None, tile=0, limit=None, made=None):
    """Run Real-ESRGAN on one picture, or on a folder of them when ``made`` tells whether all are there. Returns the card it used and the seconds it took to start and to work."""
    program, folder, name = ready
    # The model folder is given from inside its parent: the program holds that path in 256 letters,
    # and asks for the word "models" in it.
    command = [str(program), '-i', str(source), '-o', str(target), '-n', name, '-m', folder.name,
               '-s', str(MODEL_SCALE), '-t', str(tile), '-f', 'png']
    said = collections.deque(maxlen=12)
    device = first = None
    started = time.monotonic()
    process = subprocess.Popen(command, cwd=str(folder.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace')
    timer = threading.Timer(limit, process.kill) if limit else None
    if timer:
        timer.start()
    try:
        with process:
            for line in process.stderr:
                line = line.strip()
                if found := _PERCENT.match(line):
                    first = first or time.monotonic()
                    if progress:
                        progress(float(found[1]) / 100)
                elif line:
                    if not device and (found := _DEVICE.match(line)):
                        device = found[1]
                    said.append(line)
    finally:
        if timer:
            timer.cancel()
    subprocess.check_cancelled()
    ended = time.monotonic()
    text = '\n'.join(said)
    if 'vkAllocateMemory failed' in text or 'out of memory' in text.lower():
        raise _OutOfMemory()
    # The program also ends with "all fine" when it could not read or write the picture, so look at the file.
    if not (made() if made else os.path.isfile(target) and os.path.getsize(target)):
        if not device or 'invalid gpu device' in text:
            raise AIUnavailable(NOT_ON_THIS_PC)
        raise AIUnavailable(f'The upscaler stopped before the picture was done. It said: {said[-1] if said else "nothing"}')
    first = first or ended
    return {'device': device, 'start': first - started, 'work': ended - first}


# ---------------------------------------------------------------- what this PC can do

def _check_file():
    return _engine_folder() / '.check.json'


def checked():
    """The result of the last check on this PC, or None."""
    try:
        result = json.loads(_check_file().read_text(encoding='utf-8'))
        return result if isinstance(result, dict) and isinstance(result.get('ok'), bool) else None
    except (OSError, ValueError):
        return None


def _remember(result):
    known = (checked() or {}).get('video_megapixels_per_second')
    if known and result['ok']:
        result = {'video_megapixels_per_second': known, **result}
    try:
        _check_file().write_text(json.dumps(result), encoding='utf-8')
    except OSError:
        pass  # the check then runs again next time
    return result


def _remember_speed(megapixels, measured):
    """Every real run says more about this PC than the check with its small picture."""
    if measured['work'] > 0.5:
        _remember({'ok': True, 'device': measured['device'], 'start': round(measured['start'], 1),
                   'megapixels_per_second': round(megapixels / measured['work'], 4)})


def remember_video_speed(megapixels_per_second):
    """In a video the program starts once for many pictures, so its speed is kept apart from that of single ones."""
    result = checked()
    if result and result['ok']:
        _remember({**result, 'video_megapixels_per_second': round(megapixels_per_second, 4)})


def _check_picture():
    """A small picture with shapes, edges and colour, the same every time."""
    side = CHECK_SIDE
    picture = Image.linear_gradient('L').resize((side, side)).convert('RGB')
    draw = ImageDraw.Draw(picture)
    draw.ellipse((side * .15, side * .2, side * .6, side * .7), fill=(214, 92, 64))
    draw.rectangle((side * .55, side * .5, side * .9, side * .85), fill=(58, 120, 200))
    for step in range(0, side, 20):
        draw.line((step, 0, side - step, side), fill=(240, 240, 235), width=1)
    return picture


def check():
    """Run the sharper method on a small picture: does it work here, and how fast?

    The first run after a download also builds the graphics driver's cache, so the first export is quick.
    """
    with _check_lock:
        picture = _check_picture()
        try:
            ready = _ready()
            with _work_folder(paths.ENGINES_DIR) as folder:
                before, after = folder / 'in.png', folder / 'out.png'
                picture.save(before)
                with _graphics_card():
                    measured = _run_program(ready, before, after, limit=CHECK_LIMIT)
                with Image.open(after) as made:
                    wanted = (CHECK_SIDE * MODEL_SCALE,) * 2
                    back = made.convert('RGB').resize(picture.size, Image.Resampling.BOX)
                    off = sum(ImageStat.Stat(ImageChops.difference(picture, back)).mean) / 3
                    if made.size != wanted or off > 12:
                        return _remember({'ok': False, 'message': NOT_ON_THIS_PC})
        except _OutOfMemory:
            return {'ok': False, 'message': OUT_OF_MEMORY}  # not kept: it passes once the memory is free
        except ModelMissing:
            raise
        except AIUnavailable as error:
            result = {'ok': False, 'message': error.message}
            return _remember(result) if error.message == NOT_ON_THIS_PC else result
        except (OSError, ValueError):
            return {'ok': False, 'message': 'The check could not run. Try again.'}
        megapixels = CHECK_SIDE ** 2 / 1e6
        return _remember({'ok': True, 'device': measured['device'], 'start': round(measured['start'], 1),
                          'megapixels_per_second': round(megapixels / max(measured['work'], 0.05), 4)})


def seconds_for(width, height, times):
    """About how long the sharper method takes for a picture on this PC, or None before the first check."""
    result = checked() if installed() else None
    if not (result and result['ok'] and result.get('megapixels_per_second')):
        return None
    fed = _feed_size(width, height, target_size(width, height, times))
    return result.get('start', 3) + fed[0] * fed[1] / 1e6 / result['megapixels_per_second']


def time_words(seconds):
    if seconds < 50:
        return f'about {max(5, round(seconds / 5) * 5)} seconds'
    minutes = max(1, round(seconds / 60))
    if minutes >= 90:
        return f'about {round(minutes / 60)} hours'
    return 'about a minute' if minutes == 1 else f'about {minutes} minutes'


def _busy():
    """True when most of the graphics memory is in use, for example by a game. Only NVIDIA cards tell."""
    program = shutil.which('nvidia-smi')
    if not program:
        return False
    free = hardware._run([program, '--query-gpu=memory.free', '--format=csv,noheader,nounits'], timeout=4)
    try:
        return max(float(line) for line in free.split()) < BUSY_BELOW_MB
    except ValueError:
        return False


def status():
    """What the Upscale group of Media Tools shows."""
    result = {'sizes': list(SIZES), 'longest': LONGEST, 'sharper': {'offered': offered()}}
    if not result['sharper']['offered']:
        return result
    ready = installed()
    missing = [item for item in (ENGINE, MODEL) if not models.installed(item)]
    result['sharper'] |= {
        'installed': ready, 'item': MODEL,
        'download_bytes': sum(catalog.get(item).get('size_bytes') or 0 for item in missing),
        'check': checked() if ready else None, 'busy': ready and _busy(),
    }
    return result
