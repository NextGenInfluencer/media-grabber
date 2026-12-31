"""Make a video larger with the sharper method of ``upscale.py``: every picture of it goes through the model.

The video is read once and written once. In between, its pictures wait in a folder in small parts, so a long video needs
no more space than a short one, and picture and sound stay together to the end.
"""
from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
import errno
from fractions import Fraction
import os
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Any, Callable

import cv2
import imageio_ffmpeg
import numpy as np
from PIL import Image

import job_process as process
from ai_core.errors import AIUnavailable
import media_export
import upscale

TIMES = 2                     # the only size: more would take four times the space and add nothing
LONGEST = 3840                # pixels on the long side
FORMATS = ('mp4', 'mp4_hevc', 'mov_prores', 'mov', 'mkv')
PART_BYTES = 400_000_000      # roughly what the pictures of one part may take on the disk
MEASURED_PICTURES = 3
ASK_ABOVE = 5 * 60            # seconds: before a longer job the page asks once
PLAIN, BUSY = 2.0, 6.0        # how much the light varies round a point (0 to 255) on a bare wall, and where there is detail


def size_of(width: int, height: int) -> tuple[int, int]:
    """Width and height of the finished video, or the same as before when it is as large as the app makes them."""
    times = max(1, min(TIMES, LONGEST / max(width, height)))
    return int(width * times) // 2 * 2, int(height * times) // 2 * 2


def part_length(width: int, height: int) -> int:
    """How many pictures go through the model at once. Its result is four times as wide and high, about 1.5 bytes a point."""
    fed = upscale._feed_size(width, height, size_of(width, height))
    return max(4, min(48, int(PART_BYTES / (fed[0] * fed[1] * upscale.MODEL_SCALE ** 2 * 1.5))))


# ---------------------------------------------------------------- the time it takes

def measure(width: int, height: int) -> float:
    """Seconds for one picture of this size on this PC, from a short try with the model."""
    ready = upscale._ready()
    fed = upscale._feed_size(width, height, size_of(width, height))
    picture = upscale._check_picture().resize(fed, Image.Resampling.BICUBIC)
    with upscale._work_folder(upscale.paths.ENGINES_DIR) as folder:
        before, after = _folders(folder)
        for number in range(MEASURED_PICTURES):
            picture.save(before / f'{number:06d}.png', compress_level=1)
        with upscale._graphics_card():
            result = _through_the_model(ready, before, after, MEASURED_PICTURES)
    seconds = max(result['work'], 0.05) / MEASURED_PICTURES
    upscale.remember_video_speed(fed[0] * fed[1] / 1e6 / seconds)
    return seconds


def seconds_for(width: int, height: int, fps: float, seconds: float) -> float | None:
    """About how long a video takes on this PC. None until it was measured here."""
    known = (upscale.checked() or {}).get('video_megapixels_per_second')
    if not known:
        return None
    fed = upscale._feed_size(width, height, size_of(width, height))
    pictures = max(1, seconds * fps)
    starts = pictures / part_length(width, height) * (upscale.checked() or {}).get('start', 2)
    return pictures * (fed[0] * fed[1] / 1e6 / known + 0.05) + starts


# ---------------------------------------------------------------- one part

def _folders(folder: Path) -> tuple[Path, Path]:
    before, after = folder / 'in', folder / 'out'
    for place in (before, after):
        shutil.rmtree(place, ignore_errors=True)
        place.mkdir()
    return before, after


def _through_the_model(ready, before: Path, after: Path, count: int) -> dict:
    def complete():
        return sum(1 for path in after.iterdir() if path.stat().st_size) >= count
    try:
        return upscale._run_program(ready, before, after, made=complete)
    except upscale._OutOfMemory:
        try:  # small pieces need little memory, and take longer
            return upscale._run_program(ready, before, after, tile=32, made=complete)
        except upscale._OutOfMemory:
            raise AIUnavailable(upscale.OUT_OF_MEMORY) from None


# ---------------------------------------------------------------- the whole video

def _matrix(path) -> str:
    """How the colours of a video are stored. Many files don't say, and then it depends on their size, as in players."""
    text = process.run([imageio_ffmpeg.get_ffmpeg_exe(), '-hide_banner', '-nostdin', '-i', str(path)], capture_output=True).stderr.decode('utf-8', errors='replace')
    line = next((line for line in text.splitlines() if ' Video: ' in line), '')
    if re.search(r'bt709|bt470bg|smpte170m|bt2020|smpte240m', line):
        return 'auto'
    sides = re.search(r'[ ,](\d{2,5})x(\d{2,5})', line)
    return 'bt709' if sides and min(map(int, sides.groups())) >= 720 else 'smpte170m'


def exact_rate(fps: float) -> Fraction:
    """29.97 as 30000/1001: a rounded rate would let the sound drift away in a long video."""
    exact = Fraction(round(fps * 1001), 1001)
    for base in (24, 30, 48, 60, 120):
        if abs(fps - base * 1000 / 1001) < 0.006:
            return Fraction(base * 1000, 1001)
    return Fraction(round(fps)) if abs(fps - round(fps)) < 0.006 else exact


def run(source, target, *, fps: float, seconds: float, cut: list[str], filters: list[str], after_filters: list[str],
        encode: Callable[[], list[str]], encoder: media_export.Encoder, sound: list[str], say: Callable[[str], Any]) -> None:
    """Write ``source`` to ``target``, twice as large.

    ``cut`` picks a part of it, ``filters`` shape its pictures before the model sees them, and ``after_filters`` come after it.
    ``encode`` gives the arguments of the video encoder, and ``sound`` those of the sound.
    """
    ready = upscale._ready()
    ffmpeg, rate = imageio_ffmpeg.get_ffmpeg_exe(), exact_rate(fps)
    shaped = ','.join([*filters, f'scale=trunc(iw*sar/2)*2:trunc(ih/2)*2:in_color_matrix={_matrix(source)}:out_range=pc', 'setsar=1', 'format=rgb24'])
    # The rate is set for the output: as a filter behind the others it loses the last picture.
    read = [ffmpeg, '-v', 'error', '-nostdin', *cut, '-i', str(source), '-map', '0:v:0', '-vf', shaped, '-fps_mode', 'cfr', '-r', str(rate)]
    folder_of_job = Path(encoder.folder)
    first = folder_of_job / 'first.png'
    process.run([*read, '-frames:v', '1', '-y', str(first)], cwd=encoder.folder, stdout=process.DEVNULL, stderr=process.DEVNULL)
    if not first.is_file():
        raise RuntimeError(media_export.BROKEN)
    with Image.open(first) as picture:
        width, height = picture.size
    first.unlink()
    size, fed = size_of(width, height), upscale._feed_size(width, height, size_of(width, height))
    total, step = max(1, round(seconds * rate)), part_length(width, height)
    # The finished file at a high rate, and one part of pictures.
    if shutil.disk_usage(encoder.folder).free < size[0] * size[1] * total * 0.2 / 8 + 2 * PART_BYTES:
        raise RuntimeError(media_export.NO_SPACE)
    colours = f"scale=out_color_matrix=bt709:out_range=tv,format={'yuv422p10le' if str(target).endswith('.mov') else 'yuv420p'}," \
              'setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709'
    chain = ','.join([*after_filters, colours])
    # A card that cannot encode this size says so now, and not after an hour of work.
    encoder.run(lambda: [ffmpeg, '-y', '-f', 'lavfi', '-i', f'color=s={size[0]}x{size[1]}:r={rate}', '-frames:v', '5', '-vf', colours, *encode(), '-f', 'null', '-'])

    say(f'Making it sharper... {0}%')
    raw = width * height * 3
    write = [ffmpeg, '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{size[0]}x{size[1]}', '-r', str(rate), '-i', '-',
             *cut, '-i', str(source), '-map', '0:v:0', '-map', '1:a:0?', '-vf', chain, *encode(), *sound, str(target)]
    said: deque = deque(maxlen=20)
    done, started, worked = 0, time.monotonic(), 0.0
    with upscale._work_folder(encoder.folder) as folder, ThreadPoolExecutor(min(6, os.cpu_count() or 2)) as pool, \
            process.Popen(read + ['-f', 'rawvideo', '-'], cwd=encoder.folder, stdin=process.DEVNULL, stdout=process.PIPE, stderr=process.DEVNULL) as reader, \
            process.Popen(write, cwd=encoder.folder, stdin=process.PIPE, stdout=process.DEVNULL, stderr=process.PIPE) as writer:
        listener = threading.Thread(target=lambda: said.extend(writer.stderr), daemon=True)
        listener.start()
        try:
            while True:
                before, after = _folders(folder)
                count = _put(reader.stdout, raw, (width, height), fed, before, step, pool)
                process.check_cancelled()
                if not count:
                    break
                with upscale._graphics_card(patient=True):
                    worked += _through_the_model(ready, before, after, count)['work']
                for pixels in pool.map(lambda number: _finished(before / f'{number:06d}.png', after / f'{number:06d}.png', size), range(count)):
                    process.check_cancelled()
                    writer.stdin.write(pixels)
                done += count
                left = (time.monotonic() - started) / done * max(0, total - done)
                say(f'Making it sharper... {min(99, int(done / total * 100))}%' + (f', {upscale.time_words(left)} left' if left > 10 else ''))
            writer.stdin.close()
            code = writer.wait()
        except BaseException as error:
            if _encoder_ended(error, writer):
                code = writer.returncode or 1
            else:
                for one in (reader, writer):
                    process._kill_tree(one)
                raise
        listener.join(5)
    process.check_cancelled()
    if code or not done or not os.path.isfile(target):
        raise media_export.ExportError(b''.join(said).decode('utf-8', errors='replace'))
    upscale.remember_video_speed(fed[0] * fed[1] / 1e6 * done / max(worked, 0.05))


def _encoder_ended(error, writer) -> bool:
    """Whether writing failed because the encoder is gone. Windows often calls that "Invalid argument" and not a broken pipe."""
    if not isinstance(error, OSError) or not (isinstance(error, BrokenPipeError) or error.errno == errno.EINVAL):
        return False
    try:
        writer.wait(5)
    except process.TimeoutExpired:
        return False
    return True


def _put(stream, raw: int, size, fed, folder: Path, most: int, pool) -> int:
    """Write the next pictures of the video into ``folder``; returns how many there were."""
    def write(number, data):
        picture = Image.frombytes('RGB', size, data)
        (picture if fed == size else picture.resize(fed, Image.Resampling.LANCZOS)).save(folder / f'{number:06d}.png', compress_level=1)
    jobs = []
    for number in range(most):
        process.check_cancelled()
        data = stream.read(raw)
        if len(data) < raw:
            break
        jobs.append(pool.submit(write, number, data))
    for job in jobs:
        job.result()
    return len(jobs)


def _finished(before: Path, after: Path, size) -> bytes:
    """One picture from the model, brought to the size of the video. Its files are no longer needed then."""
    pictures = []
    for path in (before, after):
        with Image.open(path) as opened:
            pictures.append(np.asarray(opened.convert('RGB')))
        path.unlink(missing_ok=True)
    return _calm(*pictures, size).tobytes()


def _calm(original, made, size):
    """The model's picture where there is something to see, and the plain enlarged one on bare walls and skies.

    There the model turns the leftovers of compression into fine patterns, which change from picture to picture and shimmer.
    """
    light = cv2.cvtColor(original, cv2.COLOR_RGB2GRAY).astype(np.float32)
    middle = cv2.blur(light, (9, 9))
    varies = np.sqrt(np.maximum(cv2.blur(light * light, (9, 9)) - middle * middle, 0))
    varies = cv2.GaussianBlur(cv2.dilate(varies, np.ones((3, 3), np.uint8)), (0, 0), 3)
    share = cv2.resize(np.clip((varies - PLAIN) / (BUSY - PLAIN), 0, 1), size, interpolation=cv2.INTER_LINEAR)[..., None]
    made = made if made.shape[1::-1] == tuple(size) else cv2.resize(made, size, interpolation=cv2.INTER_AREA)
    plain = cv2.resize(original, size, interpolation=cv2.INTER_LANCZOS4)
    return np.rint(made * share + plain * (1 - share)).astype(np.uint8)
