"""Keep what a layer follows on the same pictures when the clips or the frame change.

A track (face_track.py) says where a face or a point is at every moment of the finished video, in % of its frame. When a clip is
trimmed, cut out, moved, sped up or turned round, or the frame gets another shape, those moments and places are wrong. So every place
is also known by what it belongs to: the clip's file, the second of that file, and the spot in its own picture. ``Pictures`` knows
which of those the video shows when, and ``moved`` lays the path out again for a changed video.

What was found once is kept in the track under ``pool``, also for parts that are cut away, so it is there again when they come back.
Where nothing is known, as in a clip that was added later, the track says that it should be checked.
"""
from collections import namedtuple
import json
import math

import numpy as np

import caption_layers
import composition_render
import creator_composition as model
import crop_follow
import export_size
import face_track
import speed_curve

RATE = 30
FARTHEST = 0.2   # seconds of a clip between two known places with the way between them still known
HOLDS = 3.0      # seconds of a clip for which the last known place is held, larger and marked, where nothing is known
LARGER = 1.3
STEADIER = 1.15  # a steadier copy of a clip moves the picture a little, so the cover is larger there

# One clip in the finished video. ``source`` is the second of ``file`` at its beginning and ``speed`` how many seconds of it go by in one: 0 for
# a still picture, less than 0 when it runs backwards. ``frame`` is the clip's own framing (creator_composition.checked_frame) as text.
Strip = namedtuple('Strip', 'file start duration source speed width height kind length repeats steady frame', defaults=('',))
# What is known about pictures of a file, one row each. Where the thing is not in the picture (``gone``), the four places hold which part
# of the picture could be seen then: left, top, right, bottom.
SECOND, X, Y, SIZE, TURN, DOUBT, GONE = range(7)


def _facts(path, known={}):
    try:
        key = str(path), path.stat().st_mtime_ns
    except OSError:
        return {}
    if key not in known:
        known[key] = export_size.inspect(path)
    return known[key]


def film_used(settings, assets, folder):
    """Which seconds of which files the main video shows, {file: [from, to]}, when its crop follows a face."""
    used = {}
    if crop_follow.active({**model.DEFAULTS, **settings}):
        pictures = Pictures(settings, assets, folder)
        for strip in pictures.strips:
            for _, _, low, high, file in pictures._runs(strip, strip.start, strip.start + strip.duration + pictures.overlap):
                before = used.setdefault(file, [low, high])
                used[file] = [min(low, before[0]), max(high, before[1])]
    return used


class Pictures:
    """Which picture of which file the main video shows at every moment, and where in the frame it lies."""

    def __init__(self, settings, assets, folder):
        settings = {**model.DEFAULTS, **settings}
        self.settings, self.assets, self.folder = settings, assets, folder
        self.chosen = crop_follow.active(settings)
        self.stacked = bool(self.chosen) and self.chosen['who'] == crop_follow.STACKED
        self.width, self.height = model.frame_size(settings)
        plan = composition_render._plan(dict(settings=settings, assets=assets), folder)
        self.length, self.overlap = plan.duration, 0.0
        if str(settings.get('sequence_transition') or 'none') in composition_render.XFADE_TRANSITIONS:
            overlap = composition_render._overlap(plan)
            self.overlap = overlap if overlap >= 0.05 else 0.0
        segments = model.timeline(settings, assets)[0]
        if segments:
            self.strips = [self._strip(one, plan.repeats) for one in segments]
        elif 'background' in assets:
            alone = dict(asset='background', start=0.0, duration=self.length, source_start=settings['background_start'], speed=settings['background_speed'])
            self.strips = [self._strip(alone, bool(settings['loop']))]
            if settings['background_duration'] and self.strips[0].kind == 'video':
                self.strips[0] = self.strips[0]._replace(length=min(self.strips[0].length, settings['background_start'] + settings['background_duration'] * settings['background_speed']), repeats=False)
        else:
            self.strips = []
        self.strips = [one for one in self.strips if one]
        self.slides = {'slideleft': -1, 'slideright': 1}.get(settings.get('sequence_transition'), 0) if self.overlap else 0

    def changes(self):
        """Each change in which two clips are seen together, as (number of the clip that goes, of the one that comes, first second, last second)."""
        return [(number, number + 1, after.start, after.start + self.overlap) for number, (before, after) in enumerate(zip(self.strips, self.strips[1:]))
                if self.overlap and abs(before.start + before.duration - after.start) < 0.005]

    def pushed(self, strip, times):
        """How far a slide has pushed a clip aside at each time, in shares of the frame's width."""
        times = np.asarray(times, float)
        if not self.slides:
            return np.zeros_like(times)
        coming = np.clip((times - strip.start) / self.overlap, 0, 1) if strip is not self.strips[0] else np.ones_like(times)
        going = np.clip((times - strip.start - strip.duration) / self.overlap, 0, 1) if strip is not self.strips[-1] else np.zeros_like(times)
        return self.slides * (going - (1 - coming))

    def _strip(self, segment, repeats):
        asset = self.assets.get(segment['asset']) or {}
        facts = _facts(self.folder / asset['file']) if asset.get('file') else {}
        if not facts.get('width'):
            return None
        better = model.better_copy(segment, asset, repeats) or {}
        steady = better['file'] if better.get('steady') else ''
        return Strip(asset['file'], segment['start'], segment['duration'], segment.get('source_start') or 0.0, 0.0 if asset['kind'] == 'image' else float(segment.get('speed') or 1),
                     facts['width'], facts['height'], asset['kind'], facts.get('seconds') or 0.0, repeats, steady, json.dumps(segment['frame'], sort_keys=True) if segment.get('frame') and not self.stacked else '')

    def same_as(self, other):
        keys = ('fit', 'follow', 'x', 'y', 'zoom', 'keyframe_end_x', 'keyframe_end_y')
        return (self.strips, self.width, self.height, self.overlap, self.slides, round(self.length, 3)) == (other.strips, other.width, other.height, other.overlap, other.slides, round(other.length, 3)) \
            and all(self.settings[key] == other.settings[key] for key in keys)

    def _origin(self, strip, seconds):
        """The file that was filmed and its seconds, for seconds of a clip that was made out of another one (clip_copies.py)."""
        file, made = strip.file, self._made(strip.file)
        for _ in range(20):
            if not made:
                break
            if made['kind'] == 'curve':
                seconds = made['begin'] + speed_curve.plays(made['points'], made['length'], seconds)
            else:
                seconds = np.full_like(seconds, made['begin']) if made['kind'] == 'freeze' else made['begin'] + made['length'] - seconds
            file, made = made['file'], self._made(made['file'])
        return file, seconds

    def _made(self, file):
        return next((asset['made_of'] for asset in self.assets.values() if asset.get('file') == file and asset.get('made_of')), None)

    def seconds(self, strip, times):
        """The file and its seconds that a clip shows at times of the video."""
        found = strip.source + (np.asarray(times, float) - strip.start) * strip.speed
        if strip.kind == 'image':
            found = np.zeros_like(found)
        elif strip.length:
            found = found % strip.length if strip.repeats else np.clip(found, 0, max(0.0, strip.length - 1 / RATE))
        return self._origin(strip, found)

    def which(self, times, cuts=()):
        """The number of the clip that is seen at each time, or -1. While one clip turns into the next it is the one that is seen more, or the one before ``cuts``."""
        found = np.full(len(times), -1)
        for number, strip in enumerate(self.strips):
            begin = strip.start
            if number and self.overlap:
                inside = [cut for cut in cuts if begin - 1e-6 <= cut <= begin + self.overlap + 1e-6]
                begin = inside[0] if inside else begin + self.overlap / 2
            found[times >= begin - 1e-6] = number
            found[times >= strip.start + strip.duration + (self.overlap if number < len(self.strips) - 1 else 0) - 1e-6] = -1
        return found

    def _corner(self, strip, times, half):
        """How large a pixel of the clip is in the frame, and where the clip's corner lies, before any zoom. ``half`` counts only in a stacked frame."""
        s, w, h, top = self.settings, self.width, self.height, 0
        crop = crop_follow.of(self.assets, self.folder, self.chosen, strip.file) if self.chosen else None
        size, across, down = self.framing(strip, times)
        if self.stacked:
            upper, lower, _ = crop_follow.halves(h)
            h, top = (lower, upper) if half else (upper, 0)
        scale = (max if s['fit'] == 'fill' else min)(w / strip.width, h / strip.height)
        wide, high = strip.width * scale, strip.height * scale
        if self.stacked and not crop:
            return scale, -float(crop_follow.corner(crop_follow.RESTS[half], wide, w)), top - (high - h) / 2
        if not crop or not (self.stacked or crop.found):
            return scale * size, (w - wide * size) * across / 100, (h - high * size) * down / 100
        numbers = crop_follow.shown(crop, strip.source, strip.speed, np.asarray(times, float) - strip.start + 0.5 / RATE, strip.length, strip.repeats)
        x, y = crop.tracks[half]
        left, upper = -crop_follow.corner(x[numbers], wide, w), top - crop_follow.corner(y[numbers], high, h)
        if not strip.frame:
            return scale, left, upper
        return scale * size, left * size + w * (1 - size) * across / 100, upper * size + h * (1 - size) * down / 100

    def framing(self, strip, times):
        """The size and place of the clip's picture at each time: its own, or those of the whole video."""
        if not strip.frame:
            return 1, self.settings['x'], self.settings['y']
        return model.framing(json.loads(strip.frame), (np.asarray(times, float) - strip.start) / strip.duration)

    def lies(self, strip, times, pushed=True, half=0):
        """How large a pixel of the clip is in the frame at each time, and where the clip's corner lies, in pixels."""
        s, w, h = self.settings, self.width, self.height
        scale, left, top = self._corner(strip, times, half)
        moves = s['keyframe_end_x'] != s['x'] or s['keyframe_end_y'] != s['y']
        times = np.asarray(times, float)
        if pushed:  # by a change in which one clip slides in and the other out
            left = left + self.pushed(strip, times) * w
        share = np.clip(times * RATE / max(1, round(self.length * RATE) - 1), 0, 1) if s['zoom'] or moves else np.zeros_like(times)
        zoom = 1 + max(s['zoom'], 0.04 if moves else 0) * share
        across, down = (s[key] / 100 + (s[end] - s[key]) / 100 * share for key, end in (('x', 'keyframe_end_x'), ('y', 'keyframe_end_y')))
        return scale * zoom, (left - (w - w / zoom) * across) * zoom, (top - (h - h / zoom) * down) * zoom

    def seen(self, strip, times):
        """Which part of the clip's picture is inside the frame: left, top, right and bottom, each from 0 to 1."""
        if self.stacked:
            # Both halves together: what either of them shows.
            parts = [self._part(strip, times, half, *band) for half, band in enumerate(self.bands())]
            return np.concatenate([np.minimum(*parts)[:, :2], np.maximum(*parts)[:, 2:]], 1)
        return self._part(strip, times, 0, 0, self.height)

    def bands(self):
        """From which to which row of the frame each half goes."""
        upper = crop_follow.halves(self.height)[0]
        return (0, upper), (upper, self.height)

    def _part(self, strip, times, half, first, last):
        scale, left, top = self.lies(strip, times, half=half)
        return np.stack([np.clip(value, 0, 1) for value in (-left / scale / strip.width, (first - top) / scale / strip.height,
                                                            (self.width - left) / scale / strip.width, (last - top) / scale / strip.height)], 1)

    def parts(self, start, end):
        """Which seconds of which files play from ``start`` to ``end``, as clip_follow keeps them."""
        parts = []
        for strip in self.strips:
            begin, stop = max(start, strip.start), min(end, strip.start + strip.duration)
            if stop - begin < 0.002:
                continue
            for first, last, low, high, file in self._runs(strip, begin, stop):
                parts.append(dict(key='film:' + file, begin=round(low, 4), stop=round(max(high, low + 0.001), 4), at=round(first, 4), long=round(last - first, 4), edges=[round(low, 4), round(max(high, low + 0.001), 4)]))
        return parts

    def _runs(self, strip, begin, stop):
        """The stretches of a clip in which its file goes on without a jump: from, to, lowest and highest second, file."""
        joins = [begin, stop]
        if strip.repeats and strip.length and strip.speed:
            turn = math.ceil((strip.source + (begin - strip.start) * strip.speed) / strip.length + 1e-6)
            while (at := strip.start + (turn * strip.length - strip.source) / strip.speed) < stop - 0.002:
                joins.insert(-1, at)
                turn += 1
        if self._bends(strip.file):
            joins = [at for first, last in zip(joins, joins[1:]) for at in self._straight(strip, first, last)] + [stop]
        for first, last in zip(joins, joins[1:]):
            if last - first > 0.002:
                file, ends = self.seconds(strip, np.array([first + 1e-5, last - 1e-5]))
                yield first, last, float(min(ends)), float(max(ends)), file

    def _bends(self, file):
        """Whether a clip, or one that it was made out of, runs along a speed curve."""
        made = self._made(file)
        return bool(made) and (made['kind'] == 'curve' or self._bends(made['file']))

    def _straight(self, strip, first, last):
        """Where to cut a stretch of a clip that runs along a curve, so that each part runs at about one speed. The end is left out."""
        times = np.linspace(first + 1e-5, last - 1e-5, max(2, math.ceil((last - first) * RATE) + 1))
        kept = composition_render._simpler(times, self.seconds(strip, times)[1], 0.02)
        return [first, *times[kept[1:-1]].tolist()]

    def shown(self, parts):
        """Where those seconds are now: (from, to, seconds since the beginning of the first part), and whether all of them are there."""
        found, left = [], [[part['key'], part['begin'], part['stop']] for part in parts]
        for strip in self.strips:
            for first, last, low, high, file in self._runs(strip, strip.start, strip.start + strip.duration):
                for part in parts:
                    begin, stop = max(low, part['begin']), min(high, part['stop'])
                    if part['key'] != 'film:' + file or stop - begin < (0.01 if high - low > 0.01 and part['stop'] - part['begin'] > 0.01 else -0.002):
                        continue
                    ends = [first, last]
                    if high - low > 0.01:
                        back = self.seconds(strip, np.array([first + 1e-5]))[1][0] > low + (high - low) / 2
                        shares = [(high - stop) / (high - low), (high - begin) / (high - low)] if back else [(begin - low) / (high - low), (stop - low) / (high - low)]
                        ends = [first + (last - first) * share for share in shares]
                    since = part['at'] + max(0.0, begin - part['begin']) / max(1e-6, part['stop'] - part['begin']) * part['long']
                    found.append((ends[0], ends[1], since))
                    left = [piece for key, one, two in left for piece in ([[key, one, two]] if key != part['key'] else [[key, one, min(two, begin)], [key, max(one, stop), two]])
                            if piece[2] - piece[1] > 0.005]
        left = [piece for piece in left if not any(piece == [part['key'], part['begin'], part['stop']] and part['stop'] - part['begin'] < 0.005 for part in parts)]
        return sorted(found), not left


def _name(file, steady):
    return file + ('|' + steady if steady else '')


def _rows(track, since, pictures, only=None):
    """What a track says about the pictures it was made on, as runs without a jump: (name, rows)."""
    count = len(track['x'])
    numbers = np.arange(count) if only is None else np.arange(max(0, only[0]), min(count, only[1]))
    if not len(numbers):
        return []
    times = since + numbers / track['rate']
    doubts = np.zeros(count, bool)
    for begin, end in track['unsure']:
        doubts[max(0, round(begin * track['rate'])):round(end * track['rate'])] = True
    x, y, size, turn = (np.array(track[key], float)[numbers] for key in ('x', 'y', 'size', 'turn'))
    which, runs = pictures.which(times, [since + cut / track['rate'] for cut in track['cuts']]), []
    groups = [(strip, np.flatnonzero(which == number), (x, y, size)) for number, strip in enumerate(pictures.strips)]
    # While one clip changes into the next, the place in the other one is known as well.
    both = {int(number): place for number, place in (track.get('also') or {}).items()}
    for going, coming, begin, end in pictures.changes() if both else ():
        near = [at for at in np.flatnonzero((times >= begin - 0.05) & (times <= end + 0.05)) if int(numbers[at]) in both]
        for one, other in ((going, coming), (coming, going)):
            mine = np.array([at for at in near if which[at] == other], int)
            places = np.zeros((3, len(times)))
            places[:, mine] = np.array([both[int(numbers[at])] for at in mine], float).reshape(-1, 3).T
            groups.append((pictures.strips[one], mine, places))
    for strip, mine, (x, y, size) in groups:
        if not len(mine):
            continue
        file, seconds = pictures.seconds(strip, times[mine])
        scale, left, top = pictures.lies(strip, times[mine])
        if pictures.stacked:
            low = y[mine] / 100 * pictures.height >= pictures.bands()[1][0]
            scale, left, top = (np.where(low, below, above) for above, below in zip((scale, left, top), pictures.lies(strip, times[mine], half=1)))
        rows = np.zeros((len(mine), 7))
        rows[:, SECOND], rows[:, TURN], rows[:, DOUBT], rows[:, GONE] = seconds, turn[mine], doubts[numbers[mine]], size[mine] == 0
        rows[:, X] = (x[mine] / 100 * pictures.width - left) / scale / strip.width
        rows[:, Y] = (y[mine] / 100 * pictures.height - top) / scale / strip.height
        rows[:, SIZE] = size[mine] / 100 * pictures.width / scale / strip.width
        gone = rows[:, GONE] > 0
        rows[gone, X:TURN + 1] = pictures.seen(strip, times[mine])[gone]
        jumps = np.isin(numbers[mine], track['cuts']) | (np.abs(np.diff(seconds, prepend=seconds[0])) > FARTHEST)
        for run in np.split(rows, np.flatnonzero(jumps[1:]) + 1):
            if len(run) > 1 and np.ptp(run[:, SECOND]) < 1e-4:
                run = run[np.argsort(run[:, GONE] * 2 + run[:, DOUBT], kind='stable')][:1]  # one picture that stands still
            runs.append((_name(file, strip.steady), run[np.argsort(run[:, SECOND], kind='stable')]))
    return runs


def _without(runs, begin, end):
    """The runs without what they say from one second to another."""
    left = []
    for run in runs:
        left += [part for part in (run[run[:, SECOND] < begin - 1e-6], run[run[:, SECOND] > end + 1e-6]) if len(part)]
    return left


def _pool(track, since, pictures):
    """Everything that is known, by the file it is known about."""
    pool = {name: [np.array(run, float) for run in runs] for name, runs in (track.get('pool') or {}).items()}
    if pool:
        # What somebody put right since then counts instead of what was known.
        new = [run for only in track.get('touched', []) for run in _rows(track, since, pictures, only)]
        for name, run in new:
            pool[name] = [*_without(pool.get(name, []), run[0, SECOND], run[-1, SECOND]), run]
        return pool
    # A picture can be in the video twice. Then the time at which more was found counts.
    for name, run in sorted(_rows(track, since, pictures), key=lambda one: (one[1][:, GONE].mean() * 2 + one[1][:, DOUBT].mean(), -len(one[1]))):
        for known in pool.get(name, []):
            run = run[(run[:, SECOND] < known[0, SECOND] - 1e-6) | (run[:, SECOND] > known[-1, SECOND] + 1e-6)]
        if len(run):
            parts = np.split(run, np.flatnonzero(np.diff(run[:, SECOND]) > FARTHEST) + 1)
            pool.setdefault(name, []).extend(parts)
    return pool


def _look_up(runs, seconds):
    """What is known about each of these seconds: rows, the number of the run each is from, and whether anything is known there."""
    runs = sorted(runs, key=lambda run: run[0, SECOND])
    rows, of = np.concatenate(runs), np.concatenate([np.full(len(run), number) for number, run in enumerate(runs)])
    order = np.argsort(rows[:, SECOND], kind='stable')
    rows, of = rows[order], of[order]
    after = np.clip(np.searchsorted(rows[:, SECOND], seconds), 0, len(rows) - 1)
    before = np.maximum(0, after - 1)
    before = np.where(rows[after, SECOND] <= seconds, after, before)
    nearest = np.where(np.abs(rows[before, SECOND] - seconds) <= np.abs(rows[after, SECOND] - seconds), before, after)
    gap = rows[after, SECOND] - rows[before, SECOND]
    between = (of[before] == of[after]) & (gap > 1e-6) & (gap <= FARTHEST + 0.01) & (rows[before, GONE] == 0) & (rows[after, GONE] == 0) & (rows[before, SECOND] <= seconds) & (seconds <= rows[after, SECOND])
    share = np.where(between, (seconds - rows[before, SECOND]) / np.maximum(gap, 1e-6), 0)[:, None]
    found = np.where(between[:, None], rows[before] * (1 - share) + rows[after] * share, rows[nearest])
    found[:, DOUBT] = np.where(between, np.maximum(rows[before, DOUBT], rows[after, DOUBT]), rows[nearest, DOUBT])
    # Between two shots of a file that were both followed nothing is missing, so there the nearer one counts.
    known = between | (np.abs(rows[nearest, SECOND] - seconds) <= 0.07) | (gap <= FARTHEST + 0.01) & (rows[before, SECOND] <= seconds) & (seconds <= rows[after, SECOND])
    return found, of[nearest], known


def _held(runs, seconds):
    """The nearest place that is known at all, for seconds nothing is known about."""
    there = np.concatenate([run[run[:, GONE] == 0] for run in runs]) if runs else np.zeros((0, 7))
    if not len(there):
        return np.zeros((len(seconds), 7)), np.zeros(len(seconds), bool)
    there = there[np.argsort(there[:, SECOND], kind='stable')]
    after = np.clip(np.searchsorted(there[:, SECOND], seconds), 0, len(there) - 1)
    before = np.maximum(0, after - 1)
    nearest = np.where(np.abs(there[before, SECOND] - seconds) <= np.abs(there[after, SECOND] - seconds), before, after)
    return there[nearest], np.abs(there[nearest, SECOND] - seconds) <= HOLDS


def _picked(track, picks, pictures):
    """Where somebody pointed, by file, second and spot, in the order in which they did."""
    found = [list(one) for one in track.get('picked', [])]
    for at, x, y in picks:
        number = int(pictures.which(np.array([at]))[0])
        if number < 0:
            continue
        strip = pictures.strips[number]
        file, second = pictures.seconds(strip, np.array([at]))
        scale, left, top = pictures.lies(strip, np.array([at]), half=int(pictures.stacked and y / 100 * pictures.height >= pictures.bands()[1][0]))
        one = [file, round(float(second[0]), 3), round(float((x / 100 * pictures.width - left[0]) / scale[0] / strip.width), 4), round(float((y / 100 * pictures.height - top[0]) / scale[0] / strip.height), 4)]
        if not any(other[0] == file and abs(other[1] - one[1]) < 0.05 for other in found):
            found.append(one)
    return found[-60:]


def _picks_now(picked, pictures):
    """The same points in the video as it is now. Those that are cut away are left out."""
    picks = []
    for file, second, across, down in picked:
        for strip in pictures.strips:
            times = np.arange(strip.start, strip.start + strip.duration, 1 / RATE)
            shows, seconds = pictures.seconds(strip, times)
            if shows != file or not len(times) or (off := np.abs(seconds - second)).min() > 0.1:
                continue
            at = times[off.argmin()]
            scale, left, top = pictures.lies(strip, np.array([at]))
            if pictures.stacked and not 0 <= across * strip.width * scale[0] + left[0] <= pictures.width:
                scale, left, top = pictures.lies(strip, np.array([at]), half=1)
            x, y = (across * strip.width * scale[0] + left[0]) / pictures.width * 100, (down * strip.height * scale[0] + top[0]) / pictures.height * 100
            if 0 <= x <= 100 and 0 <= y <= 100:
                picks.append([round(float(at), 3), round(float(x), 2), round(float(y), 2)])
            break
    return picks


def moved(track, since, picks, old, new):
    """The same track on the changed video, which it covers from its first second to its last, and the places somebody pointed at."""
    pool = _pool(track, since, old)
    count = max(1, math.ceil(new.length * RATE))
    times = np.arange(count) / RATE
    which = new.which(times)
    x, y, size, turn = np.zeros(count), np.zeros(count), np.zeros(count), np.zeros(count)
    twice = {}  # in a stacked frame, the place in the other half
    doubt, shots, starts_again = np.zeros(count, bool), np.zeros((count, 2), int) - 1, set()

    def look_up(strip, mine):
        """The place in a clip on the pictures ``mine``: x, y, size and turn, what is in doubt, the shot each is from, and the clip's seconds."""
        file, seconds = new.seconds(strip, times[mine])
        rows, shot, known, larger = np.zeros((len(mine), 7)), np.full(len(mine), -1), np.zeros(len(mine), bool), np.ones(len(mine))
        # First what is known about these very pictures, then what is known about them before or after they were made steadier.
        names = [name for name in pool if name.split('|')[0] == file]
        for name in sorted(names, key=lambda name: name != _name(file, strip.steady)):
            found, of, there = _look_up(pool[name], seconds)
            use = there & ~known
            rows[use], shot[use] = found[use], of[use] + 1000 * names.index(name)
            if name != _name(file, strip.steady):
                larger[use] = STEADIER
            known |= use
        rows[~known, DOUBT], rows[~known, GONE] = 1, 1
        held, near = _held([run for name in names for run in pool[name]], seconds)
        use = near & ~known
        rows[use], larger[use] = held[use], LARGER
        rows[use, DOUBT] = 1
        gone = rows[:, GONE] > 0
        # Where it was not in the picture, more of the picture may be seen now than was looked at then.
        seen = new.seen(strip, times[mine])
        more = (seen[:, :2] < rows[:, X:Y + 1] - 0.02).any(1) | (seen[:, 2:] > rows[:, SIZE:TURN + 1] + 0.02).any(1)
        def place(half):
            scale, left, top = new.lies(strip, times[mine], half=half)
            return np.stack([(rows[:, X] * strip.width * scale + left) / new.width * 100, (rows[:, Y] * strip.height * scale + top) / new.height * 100,
                             rows[:, SIZE] * strip.width * scale / new.width * 100 * larger, rows[:, TURN]])
        found = place(0)
        if new.stacked:
            found, second = _in_halves(found, place(1), new)
            for at in np.flatnonzero((second[2] > 0) & ~gone):
                twice[int(mine[at])] = [round(float(value), 2) for value in second[:3, at]]
        return np.where(gone, 0, found), (rows[:, DOUBT] > 0) | gone & more, shot, seconds

    for number, strip in enumerate(new.strips):
        mine = np.flatnonzero(which == number)
        if not len(mine):
            continue
        (x[mine], y[mine], size[mine], turn[mine]), doubt[mine], shot, seconds = look_up(strip, mine)
        shots[mine, 0], shots[mine, 1] = [one.file for one in new.strips].index(strip.file), shot
        starts_again.update(mine[np.flatnonzero(np.abs(np.diff(seconds)) > FARTHEST) + 1].tolist())
    cuts = starts_again | set((np.flatnonzero((np.diff(shots, axis=0) != 0).any(1)) + 1).tolist())
    # Two clips of one file that do not follow each other in it are two shots as well.
    for number, (before, after) in enumerate(zip(new.strips, new.strips[1:])):
        ends = [new.seconds(before, np.array([before.start + before.duration]))[1][0], new.seconds(after, np.array([after.start]))[1][0]]
        if before.file != after.file or abs(ends[0] - ends[1]) > 0.1 or not _framed_alike(new, before, after):
            cuts.update((np.flatnonzero(which == number + 1)[:1]).tolist())
    also = {}
    for going, coming, begin, end in new.changes():
        mine = np.arange(max(0, math.floor(begin * RATE) - 1), min(count, math.ceil(end * RATE) + 1))
        for one, other in ((going, coming), (coming, going)):
            here = mine[which[mine] == other]
            if len(here):
                places, unclear = look_up(new.strips[one], here)[:2]
                doubt[here] |= unclear
                _both_places(here, places, (x, y, size, turn), also, new, int(np.argmax(which == coming)))
                if new.stacked:
                    doubt[here] = True  # up to four places at once: more than a track can hold, so somebody has to look
    also.update({str(at): place for at, place in twice.items() if str(at) not in also})
    picked = _picked(track, picks, old)
    done = dict(kind=track['kind'], rate=RATE, also=also, shape=round(new.width / new.height, 5), x=x.round(2).tolist(), y=y.round(2).tolist(),
                size=np.where(size > 0, np.maximum(size, 0.01), 0).round(2).tolist(), turn=turn.round(1).tolist(), cuts=sorted(cuts), unsure=face_track._stretches(doubt, RATE),
                pool={name: [[[round(value, 4) for value in row[:5]] + [int(row[DOUBT] > 0), int(row[GONE] > 0)] for row in run.tolist()] for run in runs] for name, runs in pool.items()},
                picked=picked)
    return done, _picks_now(picked, new)


def _in_halves(upper, lower, pictures):
    """Where a thing is in a stacked frame: its place in the half that shows it best, and the one in the other half. A size of 0 means it is not there."""
    seen, shape = [], pictures.width / pictures.height
    for (x, y, size, _), (first, last) in zip((upper, lower), pictures.bands()):
        first, last = first / pictures.height * 100, last / pictures.height * 100
        across, down = np.minimum(x + size / 2, 100) - np.maximum(x - size / 2, 0), np.minimum(y + size / 2 * shape, last) - np.maximum(y - size / 2 * shape, first)
        seen.append(np.maximum(across, 0) * np.maximum(down, 0))
    swap = seen[1] > seen[0] * 1.01
    main, other = np.where(swap, lower, upper), np.where(swap, upper, lower)
    main[2], other[2] = np.where(np.maximum(*seen) > 0, main[2], 0), np.where(np.minimum(*seen) > 0, other[2], 0)
    return main, other


def _both_places(numbers, places, main, also, pictures, switch=-1):
    """Note a second place of the thing on some pictures: x, y, size and turn. Only what is inside the frame has to be covered, but round
    ``switch``, the first picture on which the other clip is the main one, both places are always kept, or the cover would jump there."""
    x, y, size, turn = main
    shape = pictures.width / pictures.height
    soon = 100 / pictures.overlap / RATE if pictures.slides else 0  # as far as a slide moves in one picture: it may come in before the next one

    def seen(across, down, large):
        return large > 0 and -large / 2 - soon < across < 100 + large / 2 + soon and -large / 2 * shape < down < 100 + large / 2 * shape
    for number, (across, down, large, angle) in zip(numbers.tolist(), np.asarray(places, float).T.tolist()):
        both = number in (switch - 1, switch) and large > 0 and size[number] > 0
        if not both and not seen(across, down, large):
            continue
        if both or seen(x[number], y[number], size[number]):
            also[str(number)] = [round(across, 2), round(down, 2), round(max(large, 0.01), 2)]
        else:
            x[number], y[number], size[number], turn[number] = across, down, large, angle


def order(pictures, begin, count):
    """Which pictures to look at to follow something from ``begin`` on, over ``count`` pictures of the video, so that no change of clips hides it.

    Every picture is looked at as if clips simply followed each other. Where one changes into the next, the end of the clip that goes comes
    first, although the next one has begun. Returns (number in the video, whether it is of the clip that goes) for each, the pictures at
    which another shot begins, and how many seconds later the clips have to be left for that.
    """
    first_of = lambda second: composition_render._picture_at(second, RATE) - round(begin * RATE)
    looked, cuts, done, late = [], [], 0, 0.0
    ends = {going: (first_of(first), first_of(last) + 1) for going, _, first, last in pictures.changes()}
    for number, strip in enumerate(pictures.strips[:-1]):
        start, stop = ends.get(number, (first_of(strip.start + strip.duration),) * 2)
        late = max(late, (stop - start) / RATE)
        if stop <= 0 or start >= count:
            continue
        looked += [(at, False) for at in range(done, max(done, start))]
        if not _goes_on(pictures, strip, pictures.strips[number + 1]):
            looked += [(at, True) for at in range(max(0, start), min(count, stop))]
            cuts.append(len(looked))
        done = max(done, start)
    return looked + [(at, False) for at in range(done, count)], cuts, late


def _goes_on(pictures, before, after):
    """Whether a clip only goes on with the pictures of the one before it, as after a cut in the middle of a take."""
    (file, last), (other, first) = pictures.seconds(before, np.array([before.start + before.duration])), pictures.seconds(after, np.array([after.start]))
    return file == other and before.speed == after.speed and before.steady == after.steady and abs(last[0] - first[0]) < 0.05 and _framed_alike(pictures, before, after)


def _framed_alike(pictures, before, after):
    """Whether a clip begins with the framing that the one before it ends with, so that nothing jumps between them."""
    ends = pictures.framing(before, before.start + before.duration), pictures.framing(after, after.start)
    return not before.frame and not after.frame or all(abs(float(one) - float(other)) < limit for one, other, limit in zip(*ends, (0.002, 0.2, 0.2)))


def laid_together(track, looked, begin, count, pictures):
    """The track of the video from the track of the pictures that ``order`` named: during a change of clips it has a place in both."""
    numbers, goes = np.array([number for number, _ in looked]), np.array([leaves for _, leaves in looked])
    values = np.array([track[key] for key in ('x', 'y', 'size', 'turn')], float)
    values = np.pad(values, ((0, 0), (0, max(0, len(looked) - values.shape[1]))), mode='edge')  # the video can end a picture early
    unsure = np.zeros(len(looked), bool)
    for first, last in track['unsure']:
        unsure[max(0, round(first * RATE)):round(last * RATE)] = True
    main, ends = np.zeros((4, count)), {int(number): at for at, number in enumerate(numbers) if goes[at]}
    doubt = np.zeros(count, bool)
    main[:, numbers[~goes]] = values[:, ~goes]
    doubt[numbers] |= unsure
    cuts, also, times = {int(numbers[cut]) for cut in track['cuts'] if cut < len(looked) and not goes[cut]}, {}, begin + np.arange(count) / RATE
    for going, coming, first, last in pictures.changes():
        mine = np.array([at for at in range(count) if first - 1.01 / RATE <= times[at] <= last + 1.01 / RATE], int)
        if not len(mine):
            continue
        before, after = pictures.strips[going], pictures.strips[coming]
        inside = sorted(at for at in mine.tolist() if at in ends)
        begun = max(0, composition_render._picture_at(first, RATE) - round(begin * RATE))  # the first picture of the clip that comes
        # Without an end of its own the clip that goes has the same pictures as the one that comes.
        there = np.stack([values[:, ends[min(at, inside[-1])]] if inside and at >= inside[0] else main[:, at] for at in mine.tolist()], 1)
        comes = main[:, np.maximum(mine, begun) if inside and begun < count else mine].copy()
        for places, strip in ((there, before), (comes, after)):
            pushed = pictures.lies(strip, times[mine])[1] - pictures.lies(strip, times[mine], pushed=False)[1]
            places[0] += np.where(places[2] > 0, pushed / pictures.width * 100, 0)
        half = (first + last) / 2
        early = times[mine] < half - 1e-6
        main[:, mine] = np.where(early, there, comes)
        _both_places(mine, np.where(early, comes, there), main, also, pictures, int(mine[~early][0]) if early.any() and not early.all() else -1)
        cuts.discard(begun)
        if early.any() and not early.all() and (inside or pictures.slides):
            cuts.add(int(mine[~early][0]))
    x, y, size, turn = main
    return {**track, 'x': x.round(2).tolist(), 'y': y.round(2).tolist(), 'size': np.where(size > 0, np.maximum(size, 0.01), 0).round(2).tolist(), 'turn': turn.round(1).tolist(),
            'cuts': sorted(cuts), 'also': also, 'unsure': face_track._stretches(doubt, RATE)}


class Mover:
    """Lays the tracks of a project's layers out again after a change, each once."""

    def __init__(self, project, settings, assets, folder, keep):
        self.folder, self.keep, self.done = folder, keep, {}
        studio = project['studio']
        self.old, self.new = Pictures(studio['settings'], studio['assets'], folder), Pictures(settings, assets, folder)
        self.changed = not self.old.same_as(self.new)

    def move(self, layer):
        """Put a layer on what it follows in the changed video. Changes ``layer``."""
        if not self.changed:
            return
        layer['follow'] = self._follow(layer['follow'])
        shape = (self.new.width / self.new.height) / (self.old.width / self.old.height)
        if layer['kind'] == 'blur' and abs(shape - 1) > 0.001:
            # Its height is counted in heights of the frame. It has to stay as tall as it was for its width, or a face would look out.
            height, (low, high), (thin, wide) = layer['height'] * shape, *(caption_layers.NUMBERS[key][:2] for key in ('height', 'width'))
            fits = min(high, max(low, height)) / height
            layer['height'] = round(height * fits, 3)
            layer['width'] = round(min(wide, max(thin, layer['width'] * fits)), 3)

    def _follow(self, follow):
        key = follow['track'], follow['since'], json.dumps(follow['picks'])
        if key not in self.done:
            try:
                track = json.loads((self.folder / follow['track']).read_text(encoding='utf-8'))
            except (OSError, ValueError):
                return follow  # the export says that it is missing
            track, picks = moved(track, follow['since'], follow['picks'], self.old, self.new)
            self.done[key] = dict(track=self.keep(track, self.folder), since=0.0, picks=picks)
        return {**follow, **self.done[key]}
