"""Follow a face with the crop of the main video in Captions Studio.

``face_follow.py`` does the same for Media Tools, for one whole file at once. Here the clips can be cut, moved and sped up at any time,
so what is found belongs to a clip's file and not to the finished video. Every face that is seen in a file is kept beside it
(``faces_<file>.json``). Where the crop goes is worked out from that whenever it is needed, so another choice of whom to follow, another
shape or a cut needs no second look at the video.

The choice is one text in the project's settings: '' or ``{"who": …, "points": {file: [second, x, y]}}``.
"""
from collections import namedtuple
import json
import math
from pathlib import Path
import re

import cv2
import numpy as np

import export_size
import face_follow
import job_process as process
import speed_curve

MODES = face_follow.MODES
STACKED = 'split_screen'
MOST_RATE = 60
WHOLE = 300       # seconds; a file up to this long is looked at from beginning to end, so that no later trim needs another look
AROUND = 20       # seconds before and after the used part of a longer file that are looked at too
RESTS = (1 / 3, 2 / 3)  # where the two halves look when nobody is there
FILE = re.compile(r'[^/\\:*?"<>|]{1,160}')

# Where the middle of the crop lies on every picture of a file, in shares of its width and height: one (x, y) for a whole frame, two for a
# stacked one. ``first`` is the number of the first picture, and ``found`` whether there is anybody at all.
Crop = namedtuple('Crop', 'rate first tracks width height found')


# ─── The choice ───

def parse(text):
    """The checked choice, or None when no face is followed."""
    if not text:
        return None
    try:
        chosen = json.loads(text) if isinstance(text, str) and len(text) < 40000 else None
    except ValueError:
        chosen = None
    points = chosen.get('points', {}) if isinstance(chosen, dict) else None
    if not isinstance(points, dict) or len(points) > 200 or chosen.get('who') not in MODES:
        raise ValueError('Choose who to follow.')
    clean = {}
    for file, point in points.items():
        numbers = isinstance(point, list) and len(point) == 3 and all(type(value) in (int, float) and math.isfinite(value) for value in point)
        if not FILE.fullmatch(file) or not numbers or not 0 <= point[0] <= 86400 or not all(0 <= value <= 1 for value in point[1:]):
            raise ValueError('Choose who to follow.')
        clean[file] = [round(value, 4) for value in point]
    return dict(who=chosen['who'], points=clean)


def text_of(chosen):
    return json.dumps(chosen, separators=(',', ':'), sort_keys=True) if chosen else ''


def active(settings):
    """The choice, when the clips fill the frame. A picture that is shown whole has nothing to follow with."""
    return parse(settings.get('follow')) if settings.get('fit') == 'fill' else None


# ─── Looking ───

def _file(folder, file):
    return Path(folder) / f'faces_{file}.json'


def _looks(folder, file, known={}):
    """What was seen in a file, or None."""
    path = _file(folder, file)
    try:
        key, stamp = str(path), path.stat().st_mtime_ns
        if known.get(key, (None,))[0] != stamp:
            if len(known) > 60:
                known.clear()
            known[key] = stamp, json.loads(path.read_text(encoding='utf-8'))
        return known[key][1]
    except (OSError, ValueError):
        return None


def missing(used, folder):
    """The part of ``used``, {file: [from, to]} in seconds of each file, that was not looked at yet."""
    left = {}
    for file, (begin, end) in used.items():
        looks = _looks(folder, file)
        if not looks and not (Path(folder) / file).is_file():
            continue  # a clip that was made out of a file which is gone; its middle is shown
        if not looks or looks['begin'] > begin + 0.05 or looks['end'] < min(end, looks['seconds']) - 0.1:
            left[file] = [begin, end]
    return left


def complete(used, folder, report=None):
    """Find the faces in everything that is used and was not looked at yet."""
    todo = []
    for file, (begin, end) in missing(used, folder).items():
        facts, old = export_size.inspect(Path(folder) / file), _looks(folder, file)
        seconds = 0 if facts.get('picture') else facts.get('seconds') or end
        if seconds <= WHOLE:
            begin, end = 0, seconds
        else:
            begin, end = max(0, begin - AROUND), min(seconds, end + AROUND)
            if old:
                begin, end = min(begin, old['begin']), max(end, old['end'])
        todo.append((file, facts, begin, end, seconds))
    everything, done = sum(end - begin for _, _, begin, end, _ in todo) or 1, 0
    for file, facts, begin, end, seconds in todo:
        found = _look(Path(folder) / file, facts, begin, end, seconds, lambda second, done=done: report((done + second) / everything) if report else None)
        target = _file(folder, file)
        target.with_suffix('.tmp').write_text(json.dumps(found, separators=(',', ':')), encoding='utf-8')
        target.with_suffix('.tmp').replace(target)
        done += end - begin


def _look(path, facts, begin, end, seconds, report):
    if not facts.get('width'):
        raise ValueError('The video could not be read.')
    width, height = facts['width'], facts['height']
    scale = min(1, face_follow.SCAN_WIDTH / max(width, height))
    wide, high = (max(2, round(side * scale / 2) * 2) for side in (width, height))
    find = face_follow.FaceFinder(wide, high)
    kept = dict(width=width, height=height, begin=begin, end=end, seconds=seconds)
    if not seconds:
        picture = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        if picture is None:
            raise ValueError('This picture could not be read. Try another file.')
        return dict(kept, rate=1, first=0, count=1, cuts=[], looks=[[0, _rounded(find.places(cv2.resize(picture, (wide, high), interpolation=cv2.INTER_AREA)))]])
    rate = facts.get('fps') or 30.0
    rate = min(float(MOST_RATE), rate if rate >= 1 else 30.0)
    first, every, is_cut = math.ceil(begin * rate - 0.01), max(1, round(rate / face_follow.LOOKS_PER_SECOND)), face_follow.CutFinder()
    cuts, looks, number = [], [], first
    for number, frame in enumerate(face_follow.small_frames(str(path), rate, wide, high, max(0, (first - 0.25) / rate), end - begin), first):  # a little early, or rounding could lose the first one
        process.check_cancelled()
        cut = is_cut(frame)
        if cut:
            cuts.append(number)
        if cut or number % every == 0 or number == first:
            looks.append([number, _rounded(find.places(frame))])
        if number % max(1, int(rate)) == 0:
            report((number - first) / rate)
    if not looks:
        raise ValueError('The video has no readable frames.')
    return dict(kept, rate=rate, first=first, count=number - first + 1, cuts=cuts, looks=looks)


def _rounded(faces):
    return [[round(x, 4), round(y, 4), round(area, 1)] for x, y, area in faces]


# ─── Where the crop goes ───

def _face_at(faces, x):
    """The height at which the face with this x is. Between two faces it is the middle of both."""
    near = min(faces, key=lambda face: abs(face[0] - x))
    return x, near[1]


def _chosen(looks, cuts, who, point, rate):
    """Whom each look is about, as (x, y) or None."""
    if who == 'center':
        return [((min(f[0] for f in faces) + max(f[0] for f in faces)) / 2, (min(f[1] for f in faces) + max(f[1] for f in faces)) / 2) if faces else None for _, faces in looks]
    start, target = 0, None
    if who == 'custom_point' and point:
        start, target = min(range(len(looks)), key=lambda number: abs(looks[number][0] - point[0] * rate)), point[1]
    elif who == 'custom_point':
        who = 'largest'  # nobody was clicked in this clip
    found = [None] * len(looks)
    # From the moment that was clicked the same person is followed to the end, and to the beginning.
    for numbers in (range(start, len(looks)), range(start, -1, -1)):
        choose, before = face_follow.Follower(who, target), None
        for number in numbers:
            frame, faces = looks[number]
            if before is not None and any(min(before, frame) < cut <= max(before, frame) for cut in cuts):
                choose.new_shot()
            x = choose([(face[0], face[2]) for face in faces])
            found[number] = None if x is None else _face_at(faces, x)
            before = frame
        if start == 0:
            break
    return found


def _stacked(looks):
    """The person on the left and the one on the right, for the two halves."""
    halves = [], []
    for _, faces in looks:
        for half, x in zip(halves, face_follow.pair([(face[0], face[2]) for face in faces])):
            half.append(None if x is None else _face_at(faces, x))
    return halves


def _track(seen, looks, chosen, rest):
    """The middle of the crop on every picture, eased like a camera that is moved by hand."""
    count, first = seen['count'], seen['first']
    if count == 1:
        at = next((one for one in chosen if one), (rest, 0.5))
        return np.array([at[0]]), np.array([at[1]])
    return tuple(face_follow.smooth_path([(frame - first, one and one[side]) for (frame, _), one in zip(looks, chosen)], [cut - first for cut in seen['cuts'] if cut > first],
                                         count, seen['rate'], middle) for side, middle in ((0, rest), (1, 0.5)))


def _own(folder, chosen, file, known={}):
    """The crop for a file that was looked at, or None."""
    seen = _looks(folder, file)
    if not seen:
        return None
    who, point = chosen['who'], chosen['points'].get(file)
    key = str(_file(folder, file)), id(seen), who, tuple(point or ())
    if key not in known:
        if len(known) > 100:
            known.clear()
        looks = seen['looks']
        halves = _stacked(looks) if who == STACKED else [_chosen(looks, seen['cuts'], who, point, seen['rate'])]
        tracks = [_track(seen, looks, half, rest) for half, rest in zip(halves, RESTS if who == STACKED else (0.5,))]
        # ``seen`` is kept with it, so that its id stays its own.
        known[key] = Crop(seen['rate'], seen['first'], tracks, seen['width'], seen['height'], any(one for half in halves for one in half)), seen
    return known[key][0]


def of(assets, folder, chosen, file):
    """The crop for a clip's file, counted in the pictures of that very file, or None when the clip was not looked at.

    A clip that was made out of another one (clip_copies.py) shows the same pictures, so it is cropped as they are.
    """
    turns = []
    for _ in range(20):
        made = next((asset['made_of'] for asset in assets.values() if asset.get('file') == file and asset.get('made_of')), None)
        if not made:
            break
        turns.append(made)
        file = made['file']
    crop = _own(folder, chosen, file)
    for made in reversed(turns if crop else []):
        if made['kind'] == 'freeze':
            numbers, rate = numbers_at(crop, np.array([made['begin'] + 0.001])), 1
        elif made['kind'] == 'curve':
            rate = crop.rate
            times = (np.arange(max(1, math.ceil(speed_curve.takes(made['points'], made['length']) * rate))) + 0.5) / rate
            numbers = numbers_at(crop, made['begin'] + speed_curve.plays(made['points'], made['length'], times))
        else:
            rate = crop.rate
            numbers = numbers_at(crop, made['begin'] + made['length'] - (np.arange(max(1, math.ceil(made['length'] * rate))) + 0.5) / rate)
        crop = crop._replace(rate=rate, first=0, tracks=[(x[numbers], y[numbers]) for x, y in crop.tracks])
    return crop


def numbers_at(crop, seconds):
    """Which entry of its tracks belongs to each second of the file."""
    return np.clip(np.floor(np.asarray(seconds, float) * crop.rate + 0.01).astype(int) - crop.first, 0, len(crop.tracks[0][0]) - 1)


def shown(crop, source, speed, passed, length=0, again=False):
    """Which entry belongs to the picture that a clip shows, ``passed`` seconds after its start, as FFmpeg's ``fps`` picks it.

    ``source`` is the second of the file at its start. ``passed`` should be the middle of the time for which the picture is shown.
    """
    seconds = (np.floor(np.asarray(passed, float) * speed * crop.rate - 1e-3) + 0.5 + math.ceil(source * crop.rate - 0.02)) / crop.rate
    if length:
        seconds = seconds % length if again else np.minimum(seconds, length - 0.5 / crop.rate)
    return numbers_at(crop, seconds)


def corner(middle, large, frame):
    """How far the crop's left or upper edge lies inside a picture that is ``large`` pixels wide or high, for a frame of this size."""
    return np.clip(np.asarray(middle, float) * large - frame / 2, 0, max(0, large - frame))


def halves(height):
    """The heights of the upper and the lower half of a stacked frame, and how thick the line between them is."""
    upper = max(2, round(height / 4) * 2)
    return upper, height - upper, 4 * max(1, round(height / 960))
