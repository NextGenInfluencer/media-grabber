"""Where the person is in the main video, so that words can lie behind them.

The model (Robust Video Matting) looks at a clip's pictures one after another and remembers the ones before, which keeps the edges
steady. What it finds is kept per file, as a grey video: white where the person is. The export and the preview lay the person over the
words with it. Because it belongs to the clip's own pictures, it fits however the clip is trimmed, moved, sped up or framed later.

For the preview there is a second file with the picture on top and the grey one below it. In one file the two can never drift apart.
"""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import math
from pathlib import Path
import subprocess
import uuid

import cv2
import imageio_ffmpeg
import numpy as np

from ai_core import gpu, hardware, models
from ai_core.onnx_runtime import select_providers
from assets import lyric_layout
import captions_layer_media as layer_media
import composition_render
import export_size
import face_track
import job_process as process

log = logging.getLogger(__name__)
MODEL = 'rvm-person'
SIDE, SIDE_PROCESSOR = 720, 540  # of the pictures that are kept for the preview, the shorter one
LOOKED_AT = 540    # and of those the model sees. At 720 it takes half as long again, and the edges are the same to the eye
INSIDE = 512       # and inside the model, the longer one
MOST_RATE = 60
PAD = 0.3          # seconds before and after words, in which the model warms up
JOINED = 3.0       # seconds between words that are looked at as well, because starting again costs more
NOBODY = 0.006     # less of the pictures than this on average: there is no person
CROWD = 4          # faces
CUT = 26           # how much two small grey pictures differ at a cut
EXAMPLES = 5


class Finder:
    """Says for every point of a picture how much of it is the person, from 0 to 255. Call it with one picture after another."""

    def __init__(self):
        self.path, providers = Path(models.ensure(MODEL)), select_providers()
        import onnxruntime
        self.runtime = onnxruntime
        if providers[0] == 'CUDAExecutionProvider':
            try:
                self._start(True, providers)
                self._look(self.ready(np.zeros((64, 64, 3), np.uint8)))  # a card that is listed may still not work
                self.forget()
                return
            except Exception as error:  # onnxruntime has no common kind of error for this
                log.warning('The graphics card cannot find the person, the processor does it: %s', error)
        self._start(False, ['CPUExecutionProvider'])

    def _start(self, card, providers):
        self.card, self.session = card, None
        options = self.runtime.SessionOptions()
        options.log_severity_level = 4
        self.session = self.runtime.InferenceSession(str(self.path.with_name(f'rvm_mobilenetv3_{"fp16" if card else "fp32"}.onnx')), options, providers=providers)
        self.kind = np.float16 if card else np.float32
        self.shares = (np.arange(256, dtype=np.float32) / 255).astype(self.kind)
        self.forget()

    def forget(self):
        """The next picture has nothing to do with the last one."""
        self.memory = None

    def ready(self, picture):
        """A BGR picture as the model reads it. May run in another thread."""
        return np.ascontiguousarray(np.take(self.shares, cv2.cvtColor(picture, cv2.COLOR_BGR2RGB)).transpose(2, 0, 1)[None])

    def __call__(self, ready):
        try:
            return self._look(ready.astype(self.kind, copy=False))
        except Exception as error:
            if not self.card:
                raise
            log.warning('The graphics card stopped, the processor goes on: %s', error)  # its memory is full, for example
            self._start(False, ['CPUExecutionProvider'])
            return self._look(ready.astype(self.kind))

    def _look(self, ready):
        smaller = np.array([min(1.0, INSIDE / max(ready.shape[2:]))], np.float32)
        nothing = np.zeros((1, 1, 1, 1), self.kind)
        if not self.card:
            memory = self.memory or [nothing] * 4
            _, person, *self.memory = self.session.run(None, {'src': ready, **{f'r{number}i': one for number, one in enumerate(memory, 1)}, 'downsample_ratio': smaller})
            return self._bytes(person)
        # What it remembers stays on the card; only the picture goes there and only the mask comes back.
        value, bound = self.runtime.OrtValue.ortvalue_from_numpy, self.session.io_binding()
        bound.bind_ortvalue_input('src', value(ready, 'cuda', 0))
        for number, one in enumerate(self.memory or [value(nothing, 'cuda', 0)] * 4, 1):
            bound.bind_ortvalue_input(f'r{number}i', one)
        bound.bind_ortvalue_input('downsample_ratio', value(smaller, 'cpu'))
        for name in ('fgr', 'pha', 'r1o', 'r2o', 'r3o', 'r4o'):
            bound.bind_output(name, 'cuda', 0)
        self.session.run_with_iobinding(bound)
        _, person, *self.memory = bound.get_outputs()
        return self._bytes(person.numpy())

    @staticmethod
    def _bytes(person):
        return (person[0, 0].astype(np.float32) * 255 + 0.5).astype(np.uint8)


# ─── Which seconds are needed ───

def times_behind(project):
    """The seconds of the video in which words or a layer lie behind the person: [from, to], in order."""
    from captions import DEFAULT_STYLE
    style, found = {**DEFAULT_STYLE, **project.get('style', {})}, []
    for cue in project.get('cues', []):
        if rows_behind(lyric_layout.style_of(style, cue)):
            found.append([cue['start'], cue['end']])
    found += [[layer['start'], layer['start'] + layer['duration']] for layer in project.get('layers', []) if layer.get('behind') and not layer.get('hidden')]
    return joined([[max(0.0, begin - PAD), min(project['duration'], end + PAD)] for begin, end in found], JOINED)


def rows_behind(style):
    """Which rows of a caption with this look lie behind the person."""
    shown = {'original': ['original'], 'translation': ['translation']}.get(style['track_mode'], ['original', 'translation'])
    if style.get('romanize') and 'original' in shown:
        shown.append('romanized')
    return [kind for kind in shown if lyric_layout.row_style(style, kind).get('behind')]


def joined(spans, near=0.0):
    """Spans in order, with those that touch or nearly touch as one."""
    done = []
    for begin, end in sorted(spans):
        if end <= begin:
            continue
        if done and begin <= done[-1][1] + near:
            done[-1][1] = max(done[-1][1], end)
        else:
            done.append([begin, end])
    return [[round(begin, 3), round(end, 3)] for begin, end in done]


def clips(project, folder):
    """The clips of the main video as the export reads them: (file, start, duration, source second, speed, kind, repeats)."""
    plan = composition_render._plan(project['studio'], folder)
    if plan.segments:
        return [(plan.assets[one['asset']], one['start'], one['duration'], one.get('source_start') or 0.0, float(one.get('speed') or 1), plan.repeats) for one in plan.segments]
    background, s = plan.assets.get('background'), plan.settings
    return [(background, 0.0, plan.duration, s['background_start'], s['background_speed'], bool(s['loop']))] if background else []


def needed(project, folder):
    """What has to be looked at: {file: {'kind', 'spans', 'used'}} in seconds of each file. ``used`` is all that its clips show."""
    wanted, found = times_behind(project), {}
    for asset, start, duration, source, speed, repeats in clips(project, folder) if wanted else []:
        mine = [[max(begin, start), min(end, start + duration)] for begin, end in wanted if min(end, start + duration) - max(begin, start) > 0.01]
        if not mine:
            continue
        one = found.setdefault(asset['file'], dict(kind=asset['kind'], spans=[], used=[]))
        if asset['kind'] == 'image':
            one['spans'], one['used'] = [[0.0, 1.0]], [[0.0, 1.0]]
            continue
        length = export_size.inspect(folder / asset['file']).get('seconds') or source + duration * speed
        if repeats and source + duration * speed > length + 0.05:
            one['spans'].append([0.0, length])
            one['used'].append([0.0, length])
            continue
        one['spans'] += [[min(length, source + (begin - start) * speed), min(length, source + (end - start) * speed)] for begin, end in mine]
        one['used'].append([min(length, source), min(length, source + duration * speed)])
    return {file: dict(kind=one['kind'], spans=joined(one['spans'], 0.5), used=[min(begin for begin, _ in one['used']), max(end for _, end in one['used'])]) for file, one in found.items()}


def missing(project, folder):
    """The part of ``needed`` that was not looked at yet: {file: {..., 'todo': spans}}."""
    have, left = project.get('person') or {}, {}
    for file, one in needed(project, folder).items():
        entry = have.get(file)
        if entry and all((folder / entry[key]).is_file() for key in ('mask', 'view')) and entry['begin'] <= one['used'][0] + 0.02 and entry['begin'] + entry['length'] >= one['used'][1] - 0.1:
            todo = [span for wanted in one['spans'] for span in without(wanted, entry['spans']) if span[1] - span[0] > 0.1]
        else:
            todo = one['spans']
        if todo or not entry:
            left[file] = {**one, 'todo': todo}
    return left


def without(span, taken):
    """What is left of a span."""
    left = [list(span)]
    for begin, end in taken:
        left = [piece for one, two in left for piece in ([one, min(two, begin)], [max(one, end), two]) if piece[1] - piece[0] > 1e-6]
    return left


def estimate(project, folder):
    """About how many seconds of work are left, 0 when everything is there."""
    left = missing(project, folder)
    if not left:
        return 0
    fast, seconds = hardware.current_profile().startswith('gpu'), 0.0
    for file, one in left.items():
        if one['kind'] == 'image':
            seconds += 1
            continue
        rate = min(MOST_RATE, export_size.inspect(folder / file).get('fps') or 30)
        looked, all_of_it = sum(end - begin for begin, end in one['todo']) * rate, (one['used'][1] - one['used'][0]) * rate
        seconds += looked * (0.025 if fast else 0.085) + all_of_it * 0.004
    return max(3, round(seconds + 4))


# ─── Looking ───

def complete(project, folder, report=None):
    """Look at everything that is needed and still missing. Changes ``project['person']``. Returns 'nobody' or 'crowd' when words had better stay in front."""
    left = missing(project, folder)
    if not left:
        return verdict(project, folder)
    lengths = {file: (one['used'][1] - one['used'][0]) or 1 for file, one in left.items()}
    done, finder = 0.0, None
    with gpu.lease('person', 2):
        for file, one in left.items():
            finder = finder or Finder()
            finder.forget()

            def step(part, done=done, long=lengths[file]):
                report((done + part * long) / sum(lengths.values()))
            entry = _still(folder, file, finder) if one['kind'] == 'image' else _video(folder, file, one, (project.get('person') or {}).get(file), finder, step if report else None)
            project['person'] = {**(project.get('person') or {}), file: entry}
            done += lengths[file]
    return verdict(project, folder)


def verdict(project, folder):
    entries = [entry for file, entry in (project.get('person') or {}).items() if file in needed(project, folder)]
    if entries and all(entry['people'] == 'nobody' for entry in entries):
        return 'nobody'
    return 'crowd' if any(entry['people'] == 'crowd' for entry in entries) else ''


def _size(width, height, card):
    """Even sizes of the smaller picture, in the shape of the clip."""
    scale = min(1.0, (SIDE if card else SIDE_PROCESSOR) / min(width, height))
    return tuple(max(2, round(side * scale / 2) * 2) for side in (width, height))


def _looked_at(width, height):
    scale = min(1.0, LOOKED_AT / min(width, height))
    return tuple(max(2, round(side * scale / 2) * 2) for side in (width, height))


def _names():
    token = uuid.uuid4().hex[:12]
    return f'person_{token}', f'personview_{token}'


def _people(examples, share):
    """'nobody', 'crowd' or 'some', from how much of the pictures is a person and from the faces in a few of them."""
    if share < NOBODY:
        return 'nobody'
    counts = []
    for picture in examples:
        scale = face_track.LONG_SIDE / max(picture.shape[:2])
        size = (round(picture.shape[1] * scale), round(picture.shape[0] * scale))
        counts.append(sum(face.score >= 0.6 for face in face_track.Finder(*size)(cv2.resize(picture, size))))
    return 'crowd' if counts and np.median(counts) >= CROWD else 'some'


def _still(folder, file, finder):
    picture = cv2.imdecode(np.fromfile(folder / file, np.uint8), cv2.IMREAD_COLOR)
    if picture is None:
        raise ValueError('This picture could not be read. Try another file.')
    height, width = picture.shape[:2]
    scale = min(1.0, 1440 / max(width, height))
    picture = cv2.resize(picture, tuple(max(2, round(side * scale / 2) * 2) for side in (width, height)), interpolation=cv2.INTER_AREA)
    for _ in range(4):  # it gets surer the longer it looks
        person = finder(finder.ready(picture))
    mask, view = _names()
    cv2.imwrite(str(folder / f'{mask}.png'), person)
    cv2.imwrite(str(folder / f'{view}.jpg'), np.vstack([picture, cv2.cvtColor(person, cv2.COLOR_GRAY2BGR)]), [cv2.IMWRITE_JPEG_QUALITY, 92])
    return dict(kind='image', mask=f'{mask}.png', view=f'{view}.jpg', begin=0.0, length=1.0, spans=[[0.0, 1.0]], people=_people([picture], person.mean() / 255))


def _read(program, long):
    while len(data := program.stdout.read(long)) == long:
        yield data


def _video(folder, file, one, old, finder, report):
    path, exe = folder / file, [imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-v', 'error', '-y']
    facts = export_size.inspect(path)
    rate = min(float(MOST_RATE), facts.get('fps') or 30.0)
    if old and (old.get('rate') != rate or not (folder / old['mask']).is_file()):
        old = None
    begin = math.floor(max(0.0, min(one['used'][0], old['begin'] if old else 1e9) - 0.5) * rate) / rate
    end = max(one['used'][1], old['begin'] + old['length'] if old else 0) + 0.5
    end = min(end, facts.get('seconds') or end)
    count = max(1, math.ceil((end - begin) * rate - 0.01))
    width, height = _size(facts['width'], facts['height'], finder.card)
    if old and old['size'] != [width, height]:
        old = None
    seen = _looked_at(width, height)
    spans = joined([*(old['spans'] if old else []), *(one['todo'] if old else one['spans'])])
    known = old['spans'] if old else []
    mask, view = _names()
    matrix = layer_media.unmarked_matrix([path], facts['height'])
    colours = f'setparams=colorspace={matrix},' if matrix else ''
    size, seconds = width * height, count / rate
    common = dict(cwd=folder, stderr=subprocess.DEVNULL)
    reader = process.Popen([*exe, '-ss', f'{begin:.4f}', '-i', file, '-an', '-vf', f'{colours}fps={rate:.5f}:start_time=0,scale={width}:{height}', '-frames:v', str(count), '-pix_fmt', 'bgr24', '-f', 'rawvideo', '-'],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, **common)
    before = process.Popen([*exe, '-i', old['mask'], '-an', '-vf', 'scale=in_range=tv:out_range=pc,format=gray', '-f', 'rawvideo', '-'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, **common) if old else None
    lead = round(((old['begin'] if old else begin) - begin) * rate)  # pictures before the old mask begins
    light = ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-g', str(max(1, round(rate / 2)))]
    sound = ['-ss', f'{begin:.4f}', '-t', f'{seconds:.4f}', '-i', file] if 'audio_kbps' in facts else []
    writers = [
        process.Popen([*exe, '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', f'{width}x{height}', '-r', f'{rate:.5f}', '-i', '-', '-vf', 'scale=in_range=pc:out_range=tv,format=yuv420p', '-color_range', 'tv',
                       *light, '-preset', 'veryfast', '-crf', '12', f'.working_{mask}.mp4'], stdin=subprocess.PIPE, **common),
        process.Popen([*exe, '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{width}x{height * 2}', '-r', f'{rate:.5f}', '-i', '-', *sound, '-map', '0:v:0', *(['-map', '1:a:0', '-c:a', 'aac', '-b:a', '128k'] if sound else []),
                       '-vf', 'scale=out_color_matrix=bt709:out_range=tv,format=yuv420p', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv',
                       *light, '-preset', 'veryfast', '-crf', '21', '-movflags', '+faststart', f'.working_{view}.mp4'], stdin=subprocess.PIPE, **common)]
    area, looked, examples, every = 0.0, 0, [], max(1, round(sum(b - a for a, b in spans) * rate / EXAMPLES))

    def inside(number, some):
        second = begin + number / rate
        return any(first - 1e-6 <= second < last + 1e-6 for first, last in some)

    def prepare(number, data):
        picture = np.frombuffer(data, np.uint8).reshape(height, width, 3)
        wanted = inside(number, spans) and not inside(number, known)
        return number, picture, finder.ready(picture if seen == (width, height) else cv2.resize(picture, seen, interpolation=cv2.INTER_AREA)) if wanted else None, cv2.resize(cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY), (48, 48), interpolation=cv2.INTER_AREA).astype(np.int16)

    def write(picture, person):
        writers[0].stdin.write(person.tobytes())
        writers[1].stdin.write(np.vstack([picture, np.repeat(person[..., None], 3, 2)]).tobytes())

    number = 0
    try:
        with ThreadPoolExecutor(1) as reading, ThreadPoolExecutor(3) as ahead, ThreadPoolExecutor(1) as behind:
            waiting, writing, small, dark = deque(), deque(), None, np.zeros((height, width), np.uint8)
            pictures = enumerate(_read(reader, size * 3))
            coming, following = deque(reading.submit(next, pictures, None) for _ in range(6)), True  # reading takes as long as looking, so it goes on meanwhile
            while following or waiting:
                while following and len(waiting) < 8:
                    following = coming.popleft().result()
                    if following:
                        coming.append(reading.submit(next, pictures, None))
                        waiting.append(ahead.submit(prepare, *following))
                if not waiting:
                    break
                process.check_cancelled()
                number, picture, ready, grey = waiting.popleft().result()
                kept = before.stdout.read(size) if before and number >= lead else b''
                if ready is not None:
                    if small is not None and np.abs(grey - small).mean() > CUT:
                        finder.forget()
                    person = finder(ready)
                    if seen != (width, height):
                        person = cv2.resize(person, (width, height), interpolation=cv2.INTER_CUBIC)
                    area, looked = area + person.mean() / 255, looked + 1
                    if looked % every == 1 and len(examples) < EXAMPLES:
                        examples.append(picture)
                else:
                    finder.forget()
                    person = np.frombuffer(kept, np.uint8).reshape(height, width) if len(kept) == size and inside(number, known) else dark
                small = grey
                writing.append(behind.submit(write, picture, person))
                while len(writing) > 8:
                    writing.popleft().result()
                if report and number % 5 == 0:
                    report(number / count)
            for one_written in writing:
                one_written.result()
        for writer in writers:
            writer.stdin.close()
        if any([writer.wait() for writer in writers]) or not number:
            raise ValueError('The app could not cut out the person in this clip.')
        process.check_cancelled()
        for name in (mask, view):
            (folder / f'.working_{name}.mp4').replace(folder / f'{name}.mp4')
    except OSError as error:
        process.check_cancelled()  # Stop ends the programs, and then writing to them fails
        raise ValueError('The app could not cut out the person in this clip.') from error
    finally:
        for program in filter(None, (reader, before, *writers)):
            if program.poll() is None:
                program.kill()
            program.wait()
            for pipe in (program.stdout, program.stdin):
                try:
                    if pipe:
                        pipe.close()
                except OSError:
                    pass
        for name in (mask, view):
            (folder / f'.working_{name}.mp4').unlink(missing_ok=True)
    people = _people(examples, area / looked) if looked else 'some'
    if old and people != 'crowd' and old['people'] != 'nobody':
        people = old['people']
    return dict(kind='video', mask=f'{mask}.mp4', view=f'{view}.mp4', begin=round(begin, 5), length=round((number + 1) / rate, 4), rate=rate, size=[width, height], spans=spans, people=people)


def files_of(project):
    return [entry[key] for entry in (project.get('person') or {}).values() for key in ('mask', 'view')]


def forget_unused(project, folder, older_than):
    """Delete masks that nothing names any more. A new one replaces the one before it."""
    named = json.dumps([project.get('person'), project.get('composition_backup')])
    for path in [*folder.glob('person_*'), *folder.glob('personview_*')]:
        if path.name not in named and path.stat().st_mtime < older_than:
            path.unlink(missing_ok=True)


# ─── The export ───

def for_export(project, folder, subtitles=None):
    """What the export needs to lay the person over the words, or None when nothing lies behind them or nobody was found."""
    wanted = needed(project, folder)
    entries = {file: entry for file, entry in (project.get('person') or {}).items() if file in wanted and entry['people'] == 'some' and (folder / entry['mask']).is_file()}
    return dict(entries=entries, subtitles=subtitles) if entries else None


def ready(project, folder):
    """Whether words may lie behind the person at all: somebody was found."""
    return bool(for_export(project, folder))
