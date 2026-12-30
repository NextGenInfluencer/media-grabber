"""Layers: the pictures, videos and sounds placed on top of the main video in Captions Studio.

A layer is saved as numbers that do not depend on the size of the window or of the exported video:
where its centre is and how wide it is (both as shares of the frame), how much is cut from each side,
how far it is turned, when it starts, how long it stays, and which second of its clip it starts from.
A layer is cut first, then mirrored, then turned round its middle. The preview
(``static/captions_layers.js``) and the export (``composition_render.py``) each turn those numbers into
a shape on the picture, and both are tested against ``tests/fixtures/layer_examples.json``.

A project keeps its layers in ``project['layers']``, ordered from the back to the front, and the files
they show in ``project['layer_media']``. Several layers can show the same file. A layer of the kind
``audio`` is only heard: it plays a sound file, or the sound of a video. A layer of the kind ``blur`` has
no file: it blurs whatever lies under its box, and it is the only kind with a height of its own. A layer of
the kind ``text`` shows the picture of a text (``captions_text_layer.py``).
"""
from collections import namedtuple
import json
import math
from pathlib import Path
import re

from creator_composition import AUDIO_EFFECTS, VIDEO_FILTERS

MAX_LAYERS = 40
MAX_VIDEOS_AT_ONCE = 4
MIN_SECONDS = 0.1  # the shortest time a layer can stay
UNUSED_MEDIA_SECONDS = 7 * 24 * 3600  # how long a file that no layer shows is kept, so undo can bring it back
KINDS = ('image', 'video', 'audio')  # of a file

# Each number a layer holds: the lowest and highest value it can take, and its value when it is missing.
NUMBERS = {
    'start': (0, 7200, 0), 'duration': (MIN_SECONDS, 7200, 4), 'source_start': (0, 7200, 0),
    'x': (-50, 150, 50), 'y': (-50, 150, 50), 'width': (1, 400, 40),
    'crop_left': (0, 95, 0), 'crop_right': (0, 95, 0), 'crop_top': (0, 95, 0), 'crop_bottom': (0, 95, 0),
    'opacity': (0, 1, 1), 'fade_in': (0, 60, 0), 'fade_out': (0, 60, 0),
    'rotation': (-180, 180, 0),  # degrees, clockwise
    'volume': (0, 1, 1),
    'height': (1, 400, 20),  # of a blur box, in % of the frame's height
    'radius': (0, 100, 0),  # how round the corners are; at 100 a square is a circle
    'border': (0, 10, 0),  # drawn inside the edge, in % of the frame's width
    'shadow': (0, 100, 0),
    'brightness': (0, 2, 1), 'contrast': (0, 2, 1), 'saturation': (0, 2, 1),
    'blur': (1, 100, 40),  # of a blur box
    'key_strength': (1, 100, 40), 'key_soft': (0, 100, 20),  # how much is taken away with the key colour, and how soft the edge is
    'speed': (0.25, 4, 1),  # of a clip or a sound
    'enter_time': (0.1, 5, 0.4), 'leave_time': (0.1, 5, 0.4),
}
# Words a layer holds: what they may be, and the one it has when it is missing.
MOVES = ('none', 'left', 'right', 'top', 'bottom', 'pop', 'zoom')  # slides from a side of the frame, or grows
CHOICES = {'filter': (tuple(VIDEO_FILTERS), 'none'), 'blend': (('normal', 'screen', 'multiply', 'overlay'), 'normal'),
           'enter': (MOVES, 'none'), 'leave': (MOVES, 'none'), 'audio_effect': (tuple(AUDIO_EFFECTS), 'none')}
# A layer that moves has points: where it is at some moments, counted from its start. Between two points it glides.
PLACE = ('x', 'y', 'width', 'rotation')
MOST_POINTS = 40
COLOURS = {'border_color': '#ffffff', 'key_color': '#00ff00'}
SWITCHES = {'loop': False, 'hidden': False, 'locked': False, 'mirror': False, 'muted': True, 'key': False, 'behind': False,
            'noise_cancel': False, 'voice_isolation': False}
MOST_CROPPED = 95  # the two sides together never cut more than this share, so something is always left
LAYER_ID = re.compile(r'ly_[a-z0-9]{6,16}')
COLOUR = re.compile(r'#[0-9a-fA-F]{6}')
# A layer that follows something (face_track.py): its track, the second of the video at which the track begins, how far beside the
# thing it lies and how large it is, both in sizes of the thing, whether it turns with it, and what somebody pointed at (seconds, x and y).
TRACK = re.compile(r'track_[0-9a-f]{12}\.json')
FOLLOW = {'since': (-7200, 7200, 0), 'across': (-30, 30, 0), 'down': (-30, 30, 0), 'size': (0.05, 60, 1.35)}
# A layer's shadow, in shares of the frame's width: how soft it is and how far down it falls. Then how dark it is at 100.
SHADOW_SOFT, SHADOW_FALL, SHADOW_DARKEST = 0.012, 0.008, 0.8
BLUR_STRONGEST = 0.05  # how soft a blur box is at 100, as a share of the frame's width
FOLLOWED_BLUR = 0.22  # and over something it follows, as a share of its own largest width

Box = namedtuple('Box', 'left top width height')


def _number(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError('A layer has a value the app cannot use. Undo the last change and try again.')
    return round(float(value), 3)


def filled(layer):
    """A saved layer with every value it can hold: one saved by an earlier version lacks the newer ones."""
    return {**defaults(), **layer}


def defaults():
    """The values of a layer that nothing was changed on."""
    return {**{field: float(missing) for field, (_, _, missing) in NUMBERS.items()}, **SWITCHES,
            **{field: missing for field, (_, missing) in CHOICES.items()}, **COLOURS, 'points': []}


def file_of(layer, media, frame_width=1, frame_height=1):
    """What a layer shows. A blur box counts as a picture with the shape of the box."""
    if layer['kind'] == 'blur':
        return dict(kind='image', width=frame_width * layer['width'], height=frame_height * layer['height'])
    return media[layer['media']]


def fit_time(layer, media, duration):
    """Keep a layer inside the video and inside its own clip. Changes ``layer`` and returns it."""
    layer['start'] = round(min(max(0.0, layer['start']), max(0.0, duration - MIN_SECONDS)), 3)
    length = max(MIN_SECONDS, min(layer['duration'], duration - layer['start']))
    if media['kind'] != 'image':
        clip = float(media['duration'])
        layer['source_start'] = round(min(layer['source_start'], max(0.0, clip - MIN_SECONDS)), 3)
        if not layer['loop']:
            length = min(length, max(MIN_SECONDS, (clip - layer['source_start']) / layer['speed']))
    else:
        layer['source_start'], layer['loop'], layer['speed'] = 0.0, False, 1.0
    layer['duration'] = round(length, 3)
    layer['fade_in'] = round(min(layer['fade_in'], length), 3)
    layer['fade_out'] = round(min(layer['fade_out'], length - layer['fade_in']), 3)
    return layer


def _follow(follow):
    if not isinstance(follow, dict) or not isinstance(follow.get('track'), str) or not TRACK.fullmatch(follow['track']):
        raise ValueError('A layer has a value the app cannot use. Undo the last change and try again.')
    picks = follow.get('picks') or []
    if not isinstance(picks, list) or len(picks) > 60 or not all(isinstance(pick, list) and len(pick) == 3 for pick in picks):
        raise ValueError('A layer has a value the app cannot use. Undo the last change and try again.')
    return dict(track=follow['track'], turns=follow.get('turns') is True, picks=[[_number(value, 0, 7200) for value in pick] for pick in picks],
                **{key: _number(follow.get(key, missing), low, high) for key, (low, high, missing) in FOLLOW.items()})


def with_track(layer, folder):
    """The layer with what it follows read from its file. One whose file is gone stays where it was put."""
    if not layer.get('follow'):
        return layer
    try:
        path = json.loads((Path(folder) / layer['follow']['track']).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {key: value for key, value in layer.items() if key != 'follow'}
    return {**layer, 'path': path}


def followed(layer, time):
    """Where a layer that follows something is at a time, or None when the thing is not there. As ``followed`` in captions_layers.js."""
    path, follow = layer['path'], layer['follow']
    last, both = len(path['x']) - 1, path.get('also') or {}
    at = min(last, max(0.0, (time - follow['since']) * path['rate']))
    number = min(last, math.floor(at + 1e-6))
    share = max(0.0, at - number)
    if number < last and (number + 1 in path['cuts'] and not (covers(layer) and str(number) in both and str(number + 1) in both) or not path['size'][number] or not path['size'][number + 1]):
        number, share = number + (share >= 0.75), 0.0  # it jumps at a cut
    after = min(last, number + 1)
    if not path['size'][number]:
        return None
    here, there = _picture_place(layer, number), _picture_place(layer, after)
    return {key: here[key] + (there[key] - here[key]) * share for key in PLACE}


def _tall(layer):
    """How high a blur box is for its width, both measured in pixels. Other layers count as squares: their shape is not known here."""
    return layer['height'] / layer['width'] / layer['path']['shape'] if layer.get('kind') == 'blur' and layer.get('height') else 1.0


def covers(layer):
    """Whether a layer hides the thing it follows, and does not lie beside it, as a hat does. As ``covers`` in captions_layers.js.

    A blur box only ever hides, so it is enough that it touches the thing. Another layer has its middle on it, or lies over all of it."""
    across, down, size = abs(layer['follow']['across']), abs(layer['follow']['down']), layer['follow']['size']
    if layer.get('kind') == 'blur':
        return across < (size + 1) / 2 and down < (size * _tall(layer) + 1) / 2
    return max(across, down) <= max(0.5, (size - 1) / 2)


def _picture_place(layer, number):
    """Where a layer that follows something is on one picture of its track. While one clip changes into the next the thing can be at two
    places (``also``). Then a layer that covers it is as large as it takes to cover both."""
    path, follow = layer['path'], layer['follow']
    lies = lambda x, y, size: (x + follow['across'] * size, y + follow['down'] * size * path['shape'], size * follow['size'])
    x, y, width = lies(*(path[key][number] for key in ('x', 'y', 'size')))
    place = dict(x=x, y=y, width=width, rotation=layer['rotation'] + (path['turn'][number] if follow['turns'] else 0))
    other = (path.get('also') or {}).get(str(number)) if covers(layer) else None
    if other:
        across, down, wide = lies(*other)
        apart = math.hypot(across - x, (down - y) / path['shape'] / min(1, _tall(layer)))  # a flat one has to grow more to reach up or down
        if apart + min(wide, place['width']) / 2 <= max(wide, place['width']) / 2:
            share, both = float(wide > place['width']), max(wide, place['width'])  # one lies inside the other
        else:
            share, both = 0.5 + (wide - place['width']) / 4 / apart, apart + (wide + place['width']) / 2
        place.update(x=x + (across - x) * share, y=y + (down - y) * share, width=both)
    return place


def _points(points):
    """The checked points of a layer, in order of time. Of two at the same moment the later one counts."""
    if not isinstance(points, list) or len(points) > MOST_POINTS or not all(isinstance(point, dict) for point in points):
        raise ValueError(f'A layer can have up to {MOST_POINTS} points. Remove some of them.')
    # A point can lie before the start or after the end: the layer was cut there and can be made longer again.
    clean = {_number(point.get('t'), -7200, 7200): {field: _number(point.get(field), *NUMBERS[field][:2]) for field in PLACE} for point in points}
    return [dict(t=t, **clean[t]) for t in sorted(clean)]


def most_videos_at_once(layers):
    """The largest number of video layers on screen at the same moment; hidden ones do not count."""
    changes = []
    for layer in layers:
        if layer['kind'] == 'video' and not layer['hidden']:
            changes += [(layer['start'], 1), (round(layer['start'] + layer['duration'], 3), -1)]
    most = playing = 0
    for _, change in sorted(changes):  # at the same moment an end sorts before a start
        playing += change
        most = max(most, playing)
    return most


def validate(layers, media, duration):
    """Check the layers a save sent. Returns clean copies, or raises ``ValueError`` with words for the user."""
    if not isinstance(layers, list) or not all(isinstance(layer, dict) for layer in layers):
        raise ValueError('The layers could not be read. Reload the project and try again.')
    if len(layers) > MAX_LAYERS:
        raise ValueError(f'A project can hold up to {MAX_LAYERS} layers.')
    clean, seen = [], set()
    for incoming in layers:
        key = incoming.get('id')
        if not isinstance(key, str) or not LAYER_ID.fullmatch(key) or key in seen:
            raise ValueError('The layers could not be read. Reload the project and try again.')
        seen.add(key)
        kind = incoming.get('kind')
        source = media.get(incoming.get('media')) if isinstance(incoming.get('media'), str) else None
        name = re.sub(r'[\r\n\t]+', ' ', str(incoming.get('name') or (source or {}).get('name') or 'Layer')).strip()[:120]
        # The sound of a video can be a layer of its own, without the picture.
        fits = source and source['kind'] in KINDS and (kind == source['kind'] or (kind == 'audio' and source.get('has_audio'))
                           or (kind == 'text' and source.get('text')))
        if kind == 'blur':
            source = dict(kind='image')
        elif not fits:
            raise ValueError(f'The file for the layer "{name}" is no longer in this project. Delete the layer and add the file again.')
        layer = dict(id=key, kind=kind, media=None if kind == 'blur' else incoming['media'], name=name)
        for field, (low, high, missing) in NUMBERS.items():
            layer[field] = _number(incoming.get(field, missing), low, high)
        for field, missing in SWITCHES.items():
            layer[field] = incoming.get(field, missing)
            if type(layer[field]) is not bool:
                raise ValueError('A layer has a value the app cannot use. Undo the last change and try again.')
        for field, (allowed, missing) in CHOICES.items():
            layer[field] = incoming.get(field, missing)
            if layer[field] not in allowed:
                raise ValueError('A layer has a value the app cannot use. Undo the last change and try again.')
        for field, missing in COLOURS.items():
            layer[field] = incoming.get(field, missing)
            if not isinstance(layer[field], str) or not COLOUR.fullmatch(layer[field]):
                raise ValueError('A layer has a colour the app cannot use. Undo the last change and try again.')
        layer['points'] = _points(incoming.get('points', []))
        if incoming.get('follow'):
            layer['follow'] = _follow(incoming['follow'])
        if max(layer['crop_left'] + layer['crop_right'], layer['crop_top'] + layer['crop_bottom']) > MOST_CROPPED:
            raise ValueError(f'The layer "{name}" is cropped away completely. Undo the last change.')
        clean.append(fit_time(layer, source, duration))
    if most_videos_at_once(clean) > MAX_VIDEOS_AT_ONCE:
        raise ValueError(f'Up to {MAX_VIDEOS_AT_ONCE} videos can play at the same moment. Move or shorten one of them.')
    return clean


def box(layer, media, frame_width, frame_height):
    """The part of a layer that is seen, on a frame of this size, in pixels (not rounded)."""
    seen_across = 1 - (layer['crop_left'] + layer['crop_right']) / 100
    seen_down = 1 - (layer['crop_top'] + layer['crop_bottom']) / 100
    width = frame_width * layer['width'] / 100
    height = width * (media['height'] * seen_down) / (media['width'] * seen_across)
    return Box(frame_width * layer['x'] / 100 - width / 2, frame_height * layer['y'] / 100 - height / 2, width, height)


def turned(box, degrees):
    """The upright box that holds a box once it is turned round its middle."""
    angle = math.radians(degrees)
    across, down = abs(math.cos(angle)), abs(math.sin(angle))
    width, height = box.width * across + box.height * down, box.width * down + box.height * across
    return Box(box.left + (box.width - width) / 2, box.top + (box.height - height) / 2, width, height)


def corner(layer, box):
    """The radius of a layer's rounded corners, in the pixels of ``box``."""
    return layer['radius'] / 100 * min(box.width, box.height) / 2


def key_of(layer):
    """How a layer's key colour (a green screen, say) is taken away, or None.

    A strong colour is found by its tint alone, so that shadows on the screen go too; ``tint`` is that tint as the U and V of
    video. Black, white and grey have none. ``spill`` names the screen's light that is taken off what stays.
    """
    if not layer['key']:
        return None
    red, green, blue = colour = [int(layer['key_color'][at:at + 2], 16) for at in (1, 3, 5)]
    strong = max(colour) - min(colour) > 60
    tint = [math.floor(value + 128.5) for value in (-0.14822 * red - 0.29099 * green + 0.43922 * blue, 0.43922 * red - 0.36779 * green - 0.07143 * blue)]
    return dict(colour=colour, tint=tint if strong else None, near=round(layer['key_strength'] / 100 * 0.4, 4), soft=round(layer['key_soft'] / 100 * 0.3, 4),
                spill='green' if green > max(red, blue) + 40 else 'blue' if blue > max(red, green) + 40 else None)


def softness(layer):
    """How soft a blur box makes what lies under it, as a share of the frame's width. Over something it follows it is stronger for
    something large, because a large face can be told through a blur that hides a small one."""
    strongest = BLUR_STRONGEST
    if layer.get('path'):
        strongest = max(strongest, max(layer['path']['size']) * layer['follow']['size'] / 100 * FOLLOWED_BLUR)
    return layer['blur'] / 100 * strongest


def shadow_fall(layer, frame_width):
    """Where a layer's shadow lies, along the layer's own sides, so that it falls straight down however the layer is turned."""
    angle, fall = math.radians(layer['rotation']), frame_width * SHADOW_FALL
    return fall * math.sin(angle), fall * math.cos(angle)


def _nearest_turn(before, degrees):
    """The same angle as ``degrees``, written so that the way there from ``before`` is the shorter one."""
    return before + (degrees - before + 180) % 360 - 180


def path(layer):
    """The points a layer glides through, with angles that never go the long way round. A layer that stays has one."""
    points = []
    for point in layer['points'] or [dict(t=0.0, **{field: layer[field] for field in PLACE})]:
        points.append({**point, 'rotation': _nearest_turn(points[-1]['rotation'], point['rotation'])} if points else point)
    return points


def place_at(layer, time):
    """Where a layer is at this time: ``x``, ``y``, ``width`` and ``rotation``. It starts and stops gently at each point."""
    if layer.get('path'):
        return followed(layer, time) or {field: layer[field] for field in PLACE}
    points, at = path(layer), time - layer['start']
    if at <= points[0]['t']:
        return {field: points[0][field] for field in PLACE}
    for before, after in zip(points, points[1:]):
        if at < after['t']:
            share = (at - before['t']) / (after['t'] - before['t'])
            share = share * share * (3 - 2 * share)
            return {field: before[field] + (after[field] - before[field]) * share for field in PLACE}
    return {field: points[-1][field] for field in PLACE}


def seated(layer, time):
    """The layer as it is at this time, with its place in ``x``, ``y``, ``width`` and ``rotation``."""
    place = place_at(layer, time)
    return {**layer, **place, 'height': layer['height'] * place['width'] / layer['width']}


def comes_and_goes(layer, media, frame_width, frame_height):
    """How a layer enters and leaves: for each, its kind, its seconds, and how far away it starts or ends, in pixels.

    A slide goes to where nothing of the layer is seen any more. When the two together are longer than the layer, both are shortened.
    """
    seconds = {side: layer[f'{side}_time'] if layer[side] != 'none' else 0.0 for side in ('enter', 'leave')}
    fits = min(1.0, layer['duration'] / (sum(seconds.values()) or 1))
    found = {}
    for side, time in (('enter', layer['start']), ('leave', layer['start'] + layer['duration'])):
        there = seated(layer, time)
        holds = turned(box(there, media, frame_width, frame_height), there['rotation'])
        away = {'left': (-(holds.left + holds.width), 0.0), 'right': (frame_width - holds.left, 0.0),
                'top': (0.0, -(holds.top + holds.height)), 'bottom': (0.0, frame_height - holds.top)}.get(layer[side], (0.0, 0.0))
        found[side] = dict(kind=layer[side], seconds=seconds[side] * fits, x=away[0], y=away[1])
    return found


POP = 1.70158  # how far a pop goes beyond its size before it settles


def pose(layer, media, frame_width, frame_height, time):
    """What a layer's place looks like at this time: its centre in pixels, its size against its own ``width``, and its angle."""
    place = place_at(layer, time)
    x, y, scale = frame_width * place['x'] / 100, frame_height * place['y'] / 100, place['width'] / layer['width']
    moves = comes_and_goes(layer, media, frame_width, frame_height)
    for move, gone in ((moves['enter'], time - layer['start']), (moves['leave'], layer['start'] + layer['duration'] - time)):
        if move['kind'] == 'none' or gone >= move['seconds']:
            continue
        rest = 1 - max(0.0, gone / move['seconds'])  # 1 when it is still away, 0 when it is there
        if move['kind'] == 'pop':
            scale *= max(0.0, 1 - (POP + 1) * rest ** 3 + POP * rest ** 2)
        elif move['kind'] == 'zoom':
            scale *= 1 - rest ** 3
        else:
            x, y = x + move['x'] * rest ** 3, y + move['y'] * rest ** 3
    return dict(x=x, y=y, scale=scale, rotation=place['rotation'])


def visible(layer, time):
    """Whether a layer is on screen at this time: from its start up to, but not at, its end."""
    return not layer['hidden'] and layer['start'] <= time < layer['start'] + layer['duration']


def _faded(layer, time):
    """How far a layer has come in or gone out at this time, from 0 to 1. Its picture and its sound fade alike."""
    share = 1.0
    if layer['fade_in'] > 0:
        share = min(share, (time - layer['start']) / layer['fade_in'])
    if layer['fade_out'] > 0:
        share = min(share, (layer['start'] + layer['duration'] - time) / layer['fade_out'])
    return max(0.0, share)


def opacity(layer, time):
    """How solid a layer is at this time, with its fade in and fade out."""
    return layer['opacity'] * _faded(layer, time)


def heard(layer, media):
    """Whether a layer adds sound to the video."""
    return bool((media['kind'] == 'audio' or media.get('has_audio')) and not layer['hidden'] and not layer['muted'] and layer['volume'] > 0)


def loudness(layer, media, time):
    """How loud a layer is at this time, from 0 to 1, with its fade in and fade out."""
    return layer['volume'] * _faded(layer, time) if heard(layer, media) and visible(layer, time) else 0.0


def media_time(layer, media, time):
    """Which second of its clip a video layer shows at this time."""
    if media['kind'] == 'image':
        return 0.0
    at = layer['source_start'] + (time - layer['start']) * layer['speed']
    return at % media['duration'] if layer['loop'] else min(at, media['duration'])


def new_layer(key, media_key, media, at, duration, frame_width, frame_height, centre=None):
    """A layer as it is first added: starting at the red line, in the middle of the picture or where it was dropped."""
    # As wide as fits inside 60% of the frame in both directions.
    widest = 60.0 if media['kind'] == 'audio' else min(60.0, 60.0 * (frame_height / frame_width) * (media['width'] / media['height']))
    length = 4.0 if media['kind'] == 'image' or media.get('moving') else float(media['duration'])
    layer = {**defaults(), 'id': key, 'kind': media['kind'], 'media': media_key, 'name': media['name'],
             'loop': bool(media.get('moving')),  # a GIF goes round and round
             'muted': media['kind'] != 'audio',  # the main sound is usually a song, so a clip starts silent
             'start': round(float(at), 3), 'duration': length, 'width': round(max(NUMBERS['width'][0], widest), 2)}
    if centre:
        layer['x'], layer['y'] = (round(min(max(float(value), 0.0), 100.0), 1) for value in centre)
    return fit_time(layer, media, duration)


def shift(layers, media, delta, duration):
    """Move every layer with the main video when "Update video" trims it or delays its start.

    A layer that falls outside the new video is left out. One that crosses an end is cut there, and a
    video layer cut at its start skips the same amount of its clip, so it stays in step with the video.
    """
    result = []
    for original in layers:
        start, end = original['start'] + delta, original['start'] + original['duration'] + delta
        if end <= MIN_SECONDS or start >= duration - MIN_SECONDS:
            continue
        layer = dict(original)
        file, cut = file_of(layer, media), max(0.0, -start)
        if cut and file['kind'] != 'image':
            layer['source_start'] = round(layer['source_start'] + cut * layer['speed'], 3)
            if layer['loop']:
                layer['source_start'] = round(layer['source_start'] % file['duration'], 3)
        layer['points'] = [{**point, 't': round(point['t'] - cut, 3)} for point in layer['points']]  # they stay with what they were set on
        layer['start'] = round(max(0.0, start), 3)
        layer['duration'] = round(min(end, duration) - layer['start'], 3)
        result.append(fit_time(layer, file, duration))
    return result


def from_picture_on_top(settings, key, media_key, media, frame_width, frame_height, duration):
    """The layer that takes the place of an older project's "Picture on top".

    That picture was cut to the shape of the frame, sized as a share of it and placed by its top left
    corner. The layer sits in the same place, at the same size and time, with the same cut.
    """
    share = settings['broll_scale'] / 100
    frame_shape, media_shape = frame_width / frame_height, media['width'] / media['height']
    crop_sides = max(0.0, 1 - frame_shape / media_shape) * 50   # a wider file loses its sides
    crop_ends = max(0.0, 1 - media_shape / frame_shape) * 50    # a taller file loses its top and bottom
    fade = min(settings['broll_duration'] / 2, settings['broll_fade'])
    layer = {**defaults(), 'id': key, 'kind': media['kind'], 'media': media_key, 'name': media['name'],
             'start': float(settings['broll_start']), 'duration': float(settings['broll_duration']),
             'x': round(((1 - share) * settings['broll_x'] / 100 + share / 2) * 100, 3),
             'y': round(((1 - share) * settings['broll_y'] / 100 + share / 2) * 100, 3),
             'width': round(share * 100, 3),
             'crop_left': round(crop_sides, 3), 'crop_right': round(crop_sides, 3),
             'crop_top': round(crop_ends, 3), 'crop_bottom': round(crop_ends, 3),
             'opacity': float(settings['broll_opacity']), 'fade_in': round(fade, 3), 'fade_out': round(fade, 3),
             'loop': media['kind'] == 'video'}
    return fit_time(layer, media, duration)


def from_sticker(settings, key, media_key, media, frame_width, frame_height, duration):
    """The layer that takes the place of an older project's sticker: the same place, size and time.

    A sticker was placed by its middle and kept inside the frame. Its "slide" came from just above its place; the layer's comes from the top.
    """
    opacity, seconds = float(settings['sticker_opacity']), float(settings['sticker_duration'])
    width, fade = float(settings['sticker_scale']), min(seconds / 2, float(settings['sticker_fade'])) if settings['sticker_anim'] == 'fade' else 0.0
    across, down = width / 2, 50 * (frame_width * width / 100 * media['height'] / media['width']) / frame_height
    layer = {**defaults(), 'id': key, 'kind': media['kind'], 'media': media_key, 'name': media['name'], 'width': width,
             'x': min(max(float(settings['sticker_x']), across), 100 - across), 'y': min(max(float(settings['sticker_y']), down), max(down, 100 - down)),
             'start': float(settings['sticker_start']), 'duration': seconds, 'loop': media['kind'] == 'video',
             'opacity': opacity / 100 if opacity > 1 else opacity,  # older editors saved a slider's 10 to 100
             'fade_in': fade, 'fade_out': fade, 'enter': {'pop': 'pop', 'slide': 'top'}.get(settings['sticker_anim'], 'none'), 'enter_time': 0.22}
    return fit_time(layer, media, duration)


def sweep_media(media, layers, now):
    """Note which files no layer shows any more, and name the ones that have waited long enough to delete.

    A deleted layer comes back with undo, so its file stays for a while. Changes ``media`` and returns
    the entries it dropped.
    """
    used = {layer['media'] for layer in layers}
    # A layer without its background can get it back, so the file it was made from is used too.
    used |= {media[key]['cut_from'] for key in used if key in media and media[key].get('cut_from')}
    dropped = []
    for key in list(media):
        entry = media[key]
        if key in used:
            entry.pop('unused_since', None)
        elif now - entry.setdefault('unused_since', now) > UNUSED_MEDIA_SECONDS:
            dropped.append(media.pop(key))
    return dropped
