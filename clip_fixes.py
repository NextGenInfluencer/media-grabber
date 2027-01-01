"""Better copies of a clip for Captions Studio: steadier, with less noise or flicker, and with more pictures for slow motion.

A copy covers the part of the clip that is used, with a little to spare, and is kept beside the clip under a name made of what it
was made from. The clip itself stays what it is: its sound, its place and its captions do not change, and the editor and the export
only take its pictures from the copy (``creator_composition.better_copy``). Without the copy the clip looks as it did before.
"""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import threading
import uuid

import cv2
import imageio_ffmpeg
import numpy as np

import captions_layer_media as layer_media
import export_size
import job_process as process
import speed_curve

SPARE = 1.0          # seconds before and after the used part, so that a small trim needs no new copy
LONGEST = 600        # seconds in one go
SHORTEST_SHOT = 0.3  # seconds; less than this between two cuts is not made steady on its own
WORKERS = 4          # pictures that are worked out at the same time
STEADY = {'normal': 0.5, 'strong': 1.3}  # how many seconds before and after a picture its place is levelled with
NOISE = {'light': 8, 'strong': 17}
CUT_LEVEL = 26       # mean difference between two small pictures (0-255) that can be a new shot
CUT_AGAINST = 3.0    # and how many times larger than its neighbours it has to be
# Seconds of work for one second of a 1080 x 1920 clip with 30 pictures a second, measured on a PC with eight cores.
WORK = {'copy': 0.6, 'steady': 1.6, 'noise': 2.2, 'flicker': 0.2, 'moves': 1.6, 'smooth': 1.0}


def rate_of(path) -> float:
    return min(60.0, max(1.0, float(export_size.inspect(path).get('fps') or 30.0)))


def pictures_needed(rate, speed) -> int:
    """How many pictures are needed for each one there is, so that a slowed clip shows a new one 30 times a second."""
    return max(1, min(8, math.ceil(30 / speed / rate - 0.05)))


def stretch_of(length, begin, long, rate):
    """The part of the clip to copy: the used part with something to spare, from one whole picture to another."""
    first = math.floor(max(0.0, begin - SPARE) * rate + 1e-6)
    last = math.ceil(min(length, begin + long + SPARE) * rate - 1e-6)
    return first, max(1, last - first)


def estimate(path, begin, long, wanted, factor) -> float:
    """About how many seconds of work a copy is."""
    facts, rate = export_size.inspect(path), rate_of(path)
    _, pictures = stretch_of(facts.get('seconds') or begin + long, begin, long, rate)
    size = pictures / 30 * facts.get('width', 1080) * facts.get('height', 1920) / (1080 * 1920)
    parts = ['copy', *(key for key in ('steady', 'noise', 'flicker') if wanted.get(key)), *(['moves'] if factor > 1 else [])]
    return round(size * (sum(WORK[part] for part in parts) + WORK['smooth'] * (factor - 1)), 1)


def cuts_in(path, first, pictures, rate):
    """The pictures, counted from ``first``, at which a new shot begins."""
    args = [imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-v', 'error', '-ss', f'{first / rate:.4f}', '-i', str(path), '-an',
            '-vf', f'fps={rate:.5f}:start_time=0,scale=48:48:flags=area,format=gray', '-frames:v', str(pictures), '-f', 'rawvideo', '-']
    data = process.run(args, capture_output=True).stdout
    small = np.frombuffer(data[:len(data) // 2304 * 2304], np.uint8).reshape(-1, 2304).astype(np.int16)
    # The light of the whole picture may change without a cut, as when a lamp flickers.
    level = small - small.mean(axis=1, keepdims=True).astype(np.int16)
    change = np.abs(np.diff(level, axis=0)).mean(axis=1)
    found = []
    for at, size in enumerate(change):
        near = np.delete(change[max(0, at - 4):at + 5], min(at, 4))
        if size > CUT_LEVEL and size > CUT_AGAINST * (np.median(near) if len(near) else 0):
            found.append(at + 1)
    return found


def shots(cuts, pictures, rate):
    """The stretches between the cuts, as (first picture, number of pictures)."""
    edges = [0]
    for cut in cuts:
        if cut - edges[-1] >= SHORTEST_SHOT * rate and pictures - cut >= SHORTEST_SHOT * rate:
            edges.append(cut)
    return [(begin, end - begin) for begin, end in zip(edges, [*edges[1:], pictures])]


class Between:
    """Works out pictures between two pictures from how everything moves from one to the other."""

    def __init__(self, width, height):
        self.size, self.small = (width, height), (max(16, round(width / 2)), max(16, round(height / 2)))
        self.places = self._places(*self.size)
        self.small_places = self._places(*self.small)
        self.stretch = np.float32([self.size[0] / self.small[0], self.size[1] / self.small[1]])
        self.own = threading.local()

    @staticmethod
    def _places(width, height):
        down, across = np.mgrid[:height, :width].astype(np.float32)
        return np.dstack([across, down])

    def __call__(self, one, other, shares):
        """The pictures between two pictures (height x width x 3; the first channel is the brightness), each at its share of the way.
        The first picture itself is given back for 0."""
        if not any(shares):
            return [one] * len(shares)
        if not hasattr(self.own, 'flow'):
            self.own.flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
        light = [cv2.resize(picture[..., 0], self.small, interpolation=cv2.INTER_AREA) for picture in (one, other)]
        there, back = self.own.flow.calc(*light, None), self.own.flow.calc(*reversed(light), None)
        trust_one, trust_other = self._trust(there, back), self._trust(back, there)
        made = []
        for at in shares:
            if not at:
                made.append(one)
                continue
            from_one, from_other = there * at, back * (1 - at)
            weigh_one = self._weight(trust_one, from_one) * (1 - at) + 1e-3
            weigh_other = self._weight(trust_other, from_other) * at + 1e-3
            share = cv2.resize(weigh_one / (weigh_one + weigh_other), self.size)
            made.append(cv2.blendLinear(self._moved(one, from_one), self._moved(other, from_other), share, 1 - share))
        return made

    def _trust(self, there, back):
        """How well the way there and the way back agree. Where something is hidden in one of the pictures they do not."""
        off = cv2.remap(back, self.small_places + there, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE) + there
        return 1 / (1 + (off * off).sum(axis=2))

    def _weight(self, trust, move):
        return cv2.GaussianBlur(cv2.remap(trust, self.small_places - move, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE), (0, 0), 1.5)

    def _moved(self, picture, move):
        return cv2.remap(picture, self.places - cv2.resize(move, self.size) * self.stretch, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def _colours(path, height):
    """The marks that keep a copy's colours what the clip's are: whether they use the full range, and their matrix."""
    line = layer_media.video_line(path)[1]
    full = 'yuvj' in line or '(pc' in line
    marked, matrix = layer_media.colour_mark(line, height)
    return full, matrix if marked else None


def _encoder(rate):
    return ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '16', '-g', str(round(rate)), '-pix_fmt', 'yuv420p']


def _more_pictures(folder, reading, size, rate, shares_of, colours, target, count, step):
    """Read ``count`` pictures with ``reading`` and write ``target`` with ``rate`` pictures a second.

    ``shares_of`` says for the number of each picture which pictures to write until the next one: how far each is on the way there, 0 for the picture itself.
    """
    width, height = size
    full, matrix = colours
    marks = f"setparams=range={'pc' if full else 'tv'}" + (f':colorspace={matrix}' if matrix else '')
    exe = [imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-v', 'error', '-y']
    between, waiting, before, long = Between(width, height), deque(), None, width * height * 3
    source = process.Popen([*exe, *reading, '-frames:v', str(count), '-pix_fmt', 'yuv444p', '-f', 'rawvideo', '-'], cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    writer = process.Popen([*exe, '-f', 'rawvideo', '-pix_fmt', 'yuv444p', '-s', f'{width}x{height}', '-r', f'{rate:.5f}', '-i', '-', '-vf', marks, *_encoder(rate), target],
                           cwd=folder, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def write(pictures):
        for picture in pictures:
            writer.stdin.write(np.ascontiguousarray(picture.transpose(2, 0, 1)).data)
        step(1)

    try:
        with ThreadPoolExecutor(WORKERS) as pool:
            number = -1
            while len(data := source.stdout.read(long)) == long:
                process.check_cancelled()
                now = np.ascontiguousarray(np.frombuffer(data, np.uint8).reshape(3, height, width).transpose(1, 2, 0))
                if before is not None:
                    waiting.append(pool.submit(between, before, now, shares_of(number)))
                before, number = now, number + 1
                if len(waiting) > WORKERS * 2:
                    write(waiting.popleft().result())
            for made in waiting:
                write(made.result())
            if before is None:
                raise ValueError('This part of the clip could not be read.')
            write([before] * sum(len(shares_of(last)) for last in range(number, count)))  # the last picture, and any that the file did not have
        writer.stdin.close()
        if writer.wait():
            raise ValueError('The better copy of the clip could not be written.')
        process.check_cancelled()
    except OSError as error:
        process.check_cancelled()  # Stop ends both programs, and then writing to them fails
        raise ValueError('The better copy of the clip could not be written.') from error
    finally:
        for program in (source, writer):
            if program.poll() is None:
                program.kill()
            program.wait()
            for pipe in (program.stdout, program.stdin):
                if pipe:
                    try:
                        pipe.close()
                    except OSError:
                        pass


def make(folder, source, begin, long, wanted, factor, has_audio, run_ffmpeg, progress=None):
    """Make a better copy of ``long`` seconds of a clip from ``begin`` on, or find the one that is there already.

    ``wanted`` holds what is to be better, ``factor`` how many pictures there are to be for each one. Returns the copy as a clip keeps it.
    """
    folder, path = Path(folder), Path(folder) / source
    facts, rate = export_size.inspect(path), rate_of(path)
    size = facts['width'], facts['height']
    length = facts.get('seconds') or begin + long
    first, pictures = stretch_of(length, begin, long, rate)
    if pictures / rate > LONGEST + 2 * SPARE:
        raise ValueError('Up to 10 minutes can be made better at once. Split the clip first.')
    named = hashlib.sha256(json.dumps([source, path.stat().st_size, first, pictures, wanted, factor, 1], sort_keys=True).encode()).hexdigest()[:16]
    name = f'better_{named}.mp4'
    copy = dict(wanted, **({'smooth': factor} if factor > 1 else {}), file=name, begin=round(first / rate, 4), length=round(pictures / rate, 4))
    if (folder / name).is_file():
        os.utime(folder / name)
        return copy
    token, colours, done = uuid.uuid4().hex[:12], _colours(path, size[1]), [0]
    parts, extra = [], [f'.working_{token}.txt', f'.working_{token}.m4a', f'.working_{token}_whole.mp4']
    whole = pictures * (2 if wanted.get('steady') else 1)

    def step(count):
        done[0] += count
        if progress:
            progress(min(pictures, done[0] * pictures / whole) / rate)

    try:
        for number, (at, count) in enumerate(shots(cuts_in(path, first, pictures, rate) if wanted.get('steady') or factor > 1 else [], pictures, rate)):
            process.check_cancelled()
            part, moves = f'.working_{token}_{number}.mp4', f'.working_{token}_{number}.trf'
            parts.append(part)
            reading, even = ['-ss', f'{(first + at) / rate:.4f}', '-i', source, '-an'], f'fps={rate:.5f}:start_time=0'
            better = ([f'deflicker=size={9 if rate < 40 else 17}:mode=am'] if wanted.get('flicker') else []) + (
                [f"fftdnoiz=sigma={NOISE[wanted['noise']]}:block=32:overlap=0.5:prev=1:next=1"] if wanted.get('noise') else [])
            if wanted.get('steady') and count >= SHORTEST_SHOT * rate:
                extra.append(moves)
                run_ffmpeg([*reading, '-vf', f'{even},vidstabdetect=shakiness=7:accuracy=12:stepsize=8:mincontrast=0.25:result={moves}', '-frames:v', str(count), '-f', 'null', '-'], folder)
                better.append(f"vidstabtransform=input={moves}:smoothing={max(3, round(STEADY[wanted['steady']] * rate))}:optzoom=1:interpol=bicubic")
            step(count if wanted.get('steady') else 0)
            reading += ['-vf', ','.join([even, *better])]
            if factor > 1:
                _more_pictures(folder, reading, size, rate * factor, lambda number: [part / factor for part in range(factor)], colours, part, count, step)
            else:
                before = done[0]
                run_ffmpeg([*reading, '-frames:v', str(count), '-r', f'{rate:.5f}', *_encoder(rate), part], folder,
                           **({'progress': lambda seconds, before=before: progress(min(pictures, (before + seconds * rate) * pictures / whole) / rate)} if progress else {}))
                step(count)
        (folder / extra[0]).write_text(''.join(f"file '{part}'\n" for part in parts), encoding='utf-8')
        inputs, maps = ['-f', 'concat', '-safe', '0', '-i', extra[0]], ['-map', '0:v:0']
        if has_audio:
            run_ffmpeg(['-ss', f"{copy['begin']:.4f}", '-t', f"{copy['length']:.4f}", '-i', source, '-vn', '-af', f"apad,atrim=duration={copy['length']:.4f}", '-c:a', 'aac', '-b:a', '256k', extra[1]], folder)
            inputs, maps = [*inputs, '-i', extra[1]], [*maps, '-map', '1:a:0']
        run_ffmpeg([*inputs, *maps, '-c', 'copy', '-movflags', '+faststart', extra[2]], folder)
        os.replace(folder / extra[2], folder / name)
    finally:
        for file in [*parts, *extra]:
            (folder / file).unlink(missing_ok=True)
    return copy


def slowed(folder, source, begin, length, points, pictures, shown, target, progress=None):
    """Write a stretch of a clip along a speed curve (speed_curve.py) with ``shown`` pictures a second, and new pictures in between where it runs slowly."""
    folder, path = Path(folder), Path(folder) / source
    facts, rate = export_size.inspect(path), rate_of(path)
    count = max(1, math.ceil(length * rate))
    places = np.minimum(speed_curve.plays(points, length, np.arange(pictures) / shown) * rate, count - 1)
    slow = speed_curve.speeds(points, length, places / rate) * rate < shown * 0.95  # there are fewer pictures than are shown
    numbers = np.floor(places + np.where(slow, 1e-4, 0.5)).astype(int).clip(0, count - 1)
    cuts = {cut - 1 for cut in cuts_in(path, begin * rate, count, rate)}
    shares = np.where(slow & ~np.isin(numbers, list(cuts)) & (numbers < count - 1), places - numbers, 0).clip(0, 1)
    shares[shares < 0.02] = 0
    wanted, done = {}, [0]
    for number, share in zip(numbers.tolist(), shares.tolist()):
        wanted.setdefault(number, []).append(round(share, 4))

    def step(more):
        done[0] += more
        if progress:
            progress(min(1, done[0] / count))
    _more_pictures(folder, ['-ss', f'{begin:.4f}', '-i', source, '-an', '-vf', f'fps={rate:.5f}:start_time=0'], (facts['width'], facts['height']), shown,
                   lambda number: wanted.get(number, []), _colours(path, facts['height']), target, count, step)


def slowed_estimate(path, length, points) -> float:
    """About how many seconds of work ``slowed`` is."""
    facts, rate = export_size.inspect(path), rate_of(path)
    size, seconds = facts.get('width', 1080) * facts.get('height', 1920) / (1080 * 1920), np.linspace(0, length, 200)
    slow = speed_curve.speeds(points, length, seconds) * rate < max(rate, 30.0) * 0.95
    return round(size * (length * rate / 30 * (WORK['copy'] + WORK['moves'] * float(slow.mean())) + speed_curve.takes(points, length) * float(slow.mean()) * WORK['smooth']), 1)


def forget_unused(project, folder, older_than):
    """Delete the copies that nothing in the project names any more and that were not used since ``older_than``. Undo can still ask for a newer one."""
    named = json.dumps(project)
    for path in Path(folder).glob('better_*.mp4'):
        if path.name not in named and path.stat().st_mtime < older_than:
            try:
                path.unlink()
            except OSError:
                pass  # a player may still hold it


