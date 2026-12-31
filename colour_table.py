"""Colour changes of Captions Studio as a table: for every red, green and blue that goes in, the colour that comes out.

FFmpeg reads the table in the export (``lut3d``), and the preview lays the same table over the clips with the graphics card.
``static/captions_colour.js`` does these sums too, so that a slider shows at once; both are checked against the same examples.

What was chosen is kept in the setting ``grade`` as text, with whole numbers only, so that the page and the app write it alike.
"""
import hashlib
import json
import os
from pathlib import Path
import threading
import time
import uuid

import imageio_ffmpeg
import numpy as np

import job_process as process

SIZE = 33  # steps from dark to light in each colour
LIGHT = np.array([0.2126, 0.7152, 0.0722])
SLIDERS = ('temperature', 'tint', 'highlights', 'shadows', 'whites', 'blacks', 'fade', 'clarity')  # each from -100 to 100
BANDS = (0, 30, 60, 120, 180, 240, 285, 330)  # the hues whose colours can be changed one by one, in degrees
CURVES = ('all', 'red', 'green', 'blue')
WHEELS = ('low', 'middle', 'high')
MOST_POINTS = 8
TABLES_KEPT, UNUSED = 6, 86400  # of the tables in a project's folder the newest stay, and those of the last day, in seconds
SLOW = 'colorbalance'  # a step that takes much longer than a table does
SPATIAL = {'gblur', 'vignette', 'noise', 'rgbashift', 'unsharp', 'lenscorrection'}  # steps of a filter that are about places, not colours


def _whole(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError('Invalid colour settings.')
    return value


def parse(text) -> dict:
    """The checked colour settings behind the text of ``grade``. Nothing that stands at its middle is kept."""
    if text in ('', None):
        return {}
    try:
        sent = json.loads(text) if isinstance(text, str) and len(text) < 4000 else None
    except ValueError:
        sent = None
    if not isinstance(sent, dict) or set(sent) - {*SLIDERS, 'hsl', 'curves', 'wheels'}:
        raise ValueError('Invalid colour settings.')
    grade = {key: _whole(sent[key], -100, 100) for key in SLIDERS if sent.get(key)}
    if sent.get('hsl'):
        if not isinstance(sent['hsl'], list) or len(sent['hsl']) != len(BANDS):
            raise ValueError('Invalid colour settings.')
        grade['hsl'] = [[_whole(value, -100, 100) for value in _list(band, 3)] for band in sent['hsl']]
    if sent.get('curves'):
        curves = _named(sent['curves'], CURVES)
        grade['curves'] = {name: _points(curves[name]) for name in CURVES if curves.get(name)}
    if sent.get('wheels'):
        wheels = _named(sent['wheels'], WHEELS)
        grade['wheels'] = {name: [_whole(value, -100, 100) for value in _list(wheels[name], 3)] for name in WHEELS if wheels.get(name)}
    return grade


def _list(value, length):
    if not isinstance(value, list) or len(value) != length:
        raise ValueError('Invalid colour settings.')
    return value


def _named(value, names):
    if not isinstance(value, dict) or set(value) - set(names):
        raise ValueError('Invalid colour settings.')
    return value


def _points(points):
    if not isinstance(points, list) or not 2 <= len(points) <= MOST_POINTS:
        raise ValueError('Invalid colour settings.')
    points = [[_whole(value, 0, 255) for value in _list(point, 2)] for point in points]
    if any(before[0] >= after[0] for before, after in zip(points, points[1:])):
        raise ValueError('Invalid colour settings.')
    return points


def text_of(grade) -> str:
    """The settings as the text that is kept, the same as the page writes it."""
    return json.dumps(grade, separators=(',', ':')) if grade else ''


def checked_match(match) -> list[int]:
    """How a clip is matched to another picture: for red, green and blue how much stronger, and then what is added, in thousandths."""
    return [_whole(value, 200, 4000) for value in _list(match, 6)[:3]] + [_whole(value, -1000, 1000) for value in match[3:]]


def _curve(points, values):
    """A smooth line through the points that never swings past them (monotone cubic)."""
    x, y = np.array(points, dtype=float).T / 255
    steps, slopes = np.diff(x), np.diff(y) / np.diff(x)
    tangents = np.empty(len(x))
    tangents[0], tangents[-1] = slopes[0], slopes[-1]
    for at in range(1, len(x) - 1):
        before, after = slopes[at - 1], slopes[at]
        weights = 2 * steps[at] + steps[at - 1], steps[at] + 2 * steps[at - 1]
        tangents[at] = 0 if before * after <= 0 else sum(weights) / (weights[0] / before + weights[1] / after)
    inside = np.clip(values, x[0], x[-1])
    at = np.clip(np.searchsorted(x, inside, side='right') - 1, 0, len(x) - 2)
    share = (inside - x[at]) / steps[at]
    return ((1 + 2 * share) * (1 - share) ** 2 * y[at] + share * (1 - share) ** 2 * steps[at] * tangents[at]
            + share ** 2 * (3 - 2 * share) * y[at + 1] + share ** 2 * (share - 1) * steps[at] * tangents[at + 1])


def _bands(colours, hsl):
    """Change the hue, strength and light of single colours. A colour between two bands gets a share of both."""
    most, least = colours.max(axis=1), colours.min(axis=1)
    spread = most - least
    safe = np.where(spread > 0, spread, 1)
    red, green, blue = colours.T
    hue = np.where(most == red, ((green - blue) / safe) % 6, np.where(most == green, (blue - red) / safe + 2, (red - green) / safe + 4)) * 60 % 360
    strength = np.where(most > 0, spread / np.where(most > 0, most, 1), 0)
    turn, stronger, lighter = np.zeros_like(hue), np.zeros_like(hue), np.zeros_like(hue)
    for number, centre in enumerate(BANDS):
        nearer, further = BANDS[number - 1], BANDS[(number + 1) % len(BANDS)]
        away = (hue - centre + 180) % 360 - 180
        width = np.where(away < 0, (centre - nearer) % 360, (further - centre) % 360)
        weight = np.clip(1 - np.abs(away) / width, 0, 1)
        turn += weight * hsl[number][0] * 0.3
        stronger += weight * hsl[number][1] / 100
        lighter += weight * hsl[number][2] / 100
    hue = (hue + turn) % 360
    most = np.clip(most * (1 + 0.5 * lighter * strength), 0, 1)
    strength = np.clip(strength * (1 + stronger), 0, 1)
    parts = []
    for shift in (5, 3, 1):
        k = (shift + hue / 60) % 6
        parts.append(most - most * strength * np.clip(np.minimum(k, 4 - k), 0, 1))
    return np.stack(parts, axis=1)


def apply(colours, grade):
    """Colours between 0 and 1, one per row, as they look with the settings. ``clarity`` is about places and is not in here."""
    value = {key: grade.get(key, 0) / 100 for key in SLIDERS}
    out = np.array(colours, dtype=float)
    warm, pink = value['temperature'], value['tint']
    out = out * [(1 + 0.25 * warm) * (1 + 0.06 * pink), 1 - 0.2 * pink, (1 - 0.25 * warm) * (1 + 0.06 * pink)]
    light = np.clip(out @ LIGHT, 0, 1)
    dark = 1 - light
    out = out + (0.8 * value['shadows'] * light * dark ** 3 + 0.8 * value['highlights'] * dark * light ** 3
                 + 0.2 * value['blacks'] * dark ** 4 + 0.2 * value['whites'] * light ** 4)[:, None]
    out = np.clip(out, 0, 1)
    if 'wheels' in grade:
        low, middle, high = (np.array(grade['wheels'].get(name, (0, 0, 0))) / 100 for name in WHEELS)
        out = np.clip(out + 0.4 * low * (1 - out) ** 2 + 0.8 * middle * out * (1 - out) + 0.4 * high * out ** 2, 0, 1)
    for number, name in enumerate(CURVES[1:]):
        if name in grade.get('curves', {}):
            out[:, number] = _curve(grade['curves'][name], out[:, number])
    if 'all' in grade.get('curves', {}):
        out = _curve(grade['curves']['all'], out)
    if 'hsl' in grade:
        out = _bands(np.clip(out, 0, 1), grade['hsl'])
    return np.clip(out * (1 - 0.18 * value['fade']) + 0.1 * value['fade'], 0, 1)


def identity():
    """Every colour of the table, red changing fastest."""
    steps = np.linspace(0, 1, SIZE)
    blue, green, red = np.meshgrid(steps, steps, steps, indexing='ij')
    return np.stack([red.ravel(), green.ravel(), blue.ravel()], axis=1)


def changes_colours(grade):
    return any(key != 'clarity' for key in grade)


def write(folder, colours) -> str:
    """Keep a table in the project's folder as FFmpeg reads it. Returns the file's name."""
    lines = '\n'.join('%.5f %.5f %.5f' % tuple(row) for row in colours)
    text = f'LUT_3D_SIZE {SIZE}\n{lines}\n'
    folder, name = Path(folder), f'colours_{hashlib.sha256(text.encode()).hexdigest()[:16]}.cube'
    if (folder / name).is_file():
        os.utime(folder / name)
        return name
    part = folder / f'.working_{uuid.uuid4().hex[:12]}.cube'
    part.write_text(text, encoding='ascii')
    os.replace(part, folder / name)
    for old in sorted(folder.glob('colours_*.cube'), key=lambda path: path.stat().st_mtime)[:-TABLES_KEPT]:
        if old.stat().st_mtime < time.time() - UNUSED:  # an export can need one for every clip
            old.unlink(missing_ok=True)
    return name


def matched(match):
    """The table that matches a clip to another picture."""
    return np.clip(identity() * (np.array(match[:3]) / 1000) + np.array(match[3:]) / 1000, 0, 1)


def steps(folder, colours, matrix=None) -> str:
    """The FFmpeg steps that apply a table. ``matrix`` is how a video's colours are stored, which is how players read them; a photo says it itself."""
    if not matrix:
        return f'format=gbrp,lut3d=file={write(folder, colours)}:interp=trilinear'
    return (f'scale=in_color_matrix={matrix}:out_range=pc,format=gbrp,lut3d=file={write(folder, colours)}:interp=trilinear,'
            f'scale=out_color_matrix={matrix}:out_range=tv,format=yuv420p')


def colour_steps(chain) -> str:
    """The part of a filter's chain that changes colours only."""
    return ','.join(step for step in chain.split(',') if step and step.split('=', 1)[0] not in SPATIAL)


def filter_steps(folder, name, chain, matrix) -> str:
    """The steps of a filter for a video. The colours of a slow one come from its table, as in the preview, and take about half the work."""
    if SLOW not in chain or colour_steps(chain) != chain:
        return chain
    import creator_composition as model
    each, number = SIZE ** 3 * 3, list(model.VIDEO_FILTERS).index(name)
    table = np.frombuffer(filter_tables(_run)[each * number:][:each], 'uint8').reshape(-1, 3) / 255
    return steps(folder, table, matrix)


def _run(args, sent):
    result = process.run([imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', *args], input=sent, capture_output=True)
    if result.returncode:
        raise ValueError('The filters could not be read.')
    return result.stdout


_known, _LOCK = {}, threading.RLock()


def filter_tables(run=_run) -> bytes:
    """As ``_filter_tables``; two that ask at the same time get one answer."""
    with _LOCK:
        return _filter_tables(run)


def _filter_tables(run) -> bytes:
    """The colours of every filter of ``creator_composition.VIDEO_FILTERS``, worked out by FFmpeg itself, one table after another.

    ``run(arguments, sent)`` runs FFmpeg and returns what it writes. Each table is SIZE ** 3 colours of three bytes.
    """
    import creator_composition as model  # it needs this module itself
    if 'filters' in _known:
        return _known['filters']
    chains = [colour_steps(chain) or 'null' for chain in model.VIDEO_FILTERS.values()]
    into = ''.join(f'[in{number}]' for number in range(len(chains)))
    graph = [f'[0:v]scale=out_color_matrix=bt709:out_range=tv,format=yuv444p,setparams=colorspace=bt709,split={len(chains)}{into}']
    graph += [f'[in{number}]{chain},scale=in_color_matrix=bt709:out_range=pc,format=rgb24[out{number}]' for number, chain in enumerate(chains)]
    graph.append(''.join(f'[out{number}]' for number in range(len(chains))) + f'vstack=inputs={len(chains)}[all]')
    sent = np.round(identity() * 255).astype('uint8').tobytes()
    tables = run(['-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{SIZE * SIZE}x{SIZE}', '-i', '-', '-filter_complex', ';'.join(graph),
                  '-map', '[all]', '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], sent)
    if len(tables) != len(sent) * len(chains):
        raise ValueError('The filters could not be read.')
    _known['filters'] = tables
    return tables
