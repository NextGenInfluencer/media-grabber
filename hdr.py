"""HDR videos, as many phones make them, in the normal colours that every app and screen shows.

An HDR video stores its light in another way (HLG or PQ) and with more colours (BT.2020). Read as a normal video it looks grey and flat.
Here is one table that says for every HDR colour which normal one it becomes. FFmpeg lays it over the pictures (``lut3d``).

- ``steps`` gives the filter steps for a video that is encoded anyway, as in Media Tools.
- ``for_command`` does the same for a command that has no folder of its own to run in.
- ``settle`` turns a video that was just copied into a Captions Studio project into a normal one, so that nothing after it has to know about HDR.
"""
from contextlib import contextmanager
import functools
import os
from pathlib import Path
import re
import tempfile
import uuid

import numpy as np

import export_size

HLG, PQ = 'arib-std-b67', 'smpte2084'  # as FFmpeg names them
SIZE = 65        # steps from dark to light in each colour of the table
WHITE = 203      # nits: a white sheet of paper in an HDR video (ITU-R BT.2408)
BRIGHTEST = 1000  # nits: phones do not go further; what is brighter becomes white
SCREEN_GAMMA = 2.4  # of a normal screen (ITU-R BT.1886)
LIGHT = np.array([0.2126, 0.7152, 0.0722])  # how bright red, green and blue look, for normal colours
HDR_LIGHT = np.array([0.2627, 0.6780, 0.0593])
TO_NORMAL = np.array([[1.660491, -0.587641, -0.072850], [-0.124550, 1.132900, -0.008349], [-0.018151, -0.100579, 1.118730]])  # BT.2020 to BT.709
SOUNDS_THAT_STAY = {'aac', 'mp3'}
BECOMES = '.mp4'


def _light_of_pq(values):
    """The light in nits behind PQ values from 0 to 1 (ITU-R BT.2100)."""
    power = np.maximum(values, 0) ** (32 / 2523)
    return 10000 * (np.maximum(power - 0.8359375, 0) / (18.8515625 - 18.6875 * power)) ** (16384 / 2610)


def _pq_of_light(nits):
    power = (np.maximum(nits, 0) / 10000) ** (2610 / 16384)
    return ((0.8359375 + 18.8515625 * power) / (1 + 18.6875 * power)) ** (2523 / 32)


def _light_of_hlg(values):
    """The light in nits behind HLG values, on a screen of 1,000 nits (ITU-R BT.2100)."""
    scene = np.where(values <= 0.5, values ** 2 / 3, (np.exp((values - 0.55991073) / 0.17883277) + 0.28466892) / 12)
    return BRIGHTEST * scene * np.maximum(scene @ HDR_LIGHT, 1e-9)[:, None] ** 0.2


def _softer(nits):
    """Bring the light of an HDR screen down to that of a normal one: dark and middle tones stay, bright ones come closer together (ITU-R BT.2390)."""
    top = _pq_of_light(BRIGHTEST)
    values, most = np.clip(_pq_of_light(nits) / top, 0, 1), _pq_of_light(WHITE) / top
    knee = 1.5 * most - 0.5
    share = np.clip((values - knee) / (1 - knee), 0, 1)
    bent = (2 * share ** 3 - 3 * share ** 2 + 1) * knee + (share ** 3 - 2 * share ** 2 + share) * (1 - knee) + (3 * share ** 2 - 2 * share ** 3) * most
    return _light_of_pq(np.where(values < knee, values, bent) * top)


def normal_colours(colours, kind):
    """HDR colours from 0 to 1, one per row, as normal ones."""
    colours = np.asarray(colours, dtype=float)
    light = (_light_of_hlg if kind == HLG else _light_of_pq)(colours) @ TO_NORMAL.T
    # A colour that a normal screen does not have is made paler until it has it, so that its brightness stays.
    grey = np.maximum(light @ LIGHT, 0)[:, None]
    least = light.min(axis=1)[:, None]
    light = np.maximum(grey + (light - grey) * np.where(least < 0, grey / np.maximum(grey - least, 1e-9), 1), 0)
    most = light.max(axis=1)[:, None]
    light *= _softer(most) / np.maximum(most, 1e-9)
    return np.clip(light / WHITE, 0, 1) ** (1 / SCREEN_GAMMA)


@functools.lru_cache(2)
def _table(kind) -> str:
    """The table as FFmpeg reads it, red changing fastest."""
    ladder = np.linspace(0, 1, SIZE)
    blue, green, red = np.meshgrid(ladder, ladder, ladder, indexing='ij')
    colours = normal_colours(np.stack([red.ravel(), green.ravel(), blue.ravel()], axis=1), kind)
    return f'LUT_3D_SIZE {SIZE}\n' + '\n'.join('%.5f %.5f %.5f' % row for row in map(tuple, colours.tolist())) + '\n'


def kind_in(text):
    """Which kind of HDR FFmpeg's description of a file names, or None for a normal video."""
    picture = next((line for line in text.splitlines() if ' Video: ' in line and 'attached pic' not in line), '')
    found = re.search(rf'\b({HLG}|{PQ})\b', picture)
    return found[1] if found else None


def kind_of(path):
    return kind_in(export_size._ffmpeg('-i', str(path)).stderr)


def steps(path, folder) -> list[str]:
    """The filter steps that give a video normal colours, or none when it has them. They come before all others.

    ``folder`` is where FFmpeg runs: the table is put there, and named without a path.
    """
    kind = kind_of(path)
    return _steps(kind, folder) if kind else []


def _steps(kind, folder):
    name = f"hdr_{'hlg' if kind == HLG else 'pq'}.cube"
    if not (Path(folder) / name).is_file():
        part = Path(folder) / f'.working_{uuid.uuid4().hex[:12]}.cube'
        part.write_text(_table(kind), encoding='ascii')
        os.replace(part, Path(folder) / name)
    return ['scale=in_color_matrix=bt2020:out_range=pc', 'format=gbrp10le', f'lut3d=file={name}:interp=tetrahedral',
            # From here on it is a normal picture. This has to be said before the next step, which would else go by the old marks.
            'setparams=range=pc:color_primaries=bt709:color_trc=bt709:colorspace=gbr',
            'scale=out_color_matrix=bt709:out_range=tv', 'format=yuv420p', 'setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709']


@contextmanager
def for_command(path, *others):
    """FFmpeg's arguments for the picture filters: normal colours if the video needs them, then ``others``. With the folder to run it in."""
    with tempfile.TemporaryDirectory(prefix='mg-hdr-') as folder:
        chain = [*steps(path, folder), *others]
        yield (['-vf', ','.join(chain)] if chain else []), folder


def settle(path, run_ffmpeg, reporter=None):
    """Turn a video that was just copied into a project into a normal one, when it is HDR. Returns the file to use, and deletes the HDR one.

    ``run_ffmpeg`` is the project's (captions.py): it takes FFmpeg's arguments and the folder to run in. ``reporter`` gets the video's
    length in seconds and gives what is told how far the work is.
    """
    path = Path(path)
    text = export_size._ffmpeg('-i', str(path)).stderr
    kind = kind_in(text)
    if not kind:
        return path
    from assets import hwaccel
    part = path.with_name(f'.working_{uuid.uuid4().hex[:12]}{BECOMES}')
    table = None
    try:
        chain = _steps(kind, path.parent)
        table = path.parent / f"hdr_{'hlg' if kind == HLG else 'pq'}.cube"
        sound = re.search(r' Audio: (\w+)', text)
        # The first sound only: a phone can add one that no other program reads.
        heard = ['-c:a', 'copy'] if sound and sound[1] in SOUNDS_THAT_STAY else ['-c:a', 'aac', '-b:a', '256k']
        run_ffmpeg(['-i', path.name, '-map', '0:v:0', '-map', '0:a:0?', '-vf', ','.join([*chain, 'scale=trunc(iw/2)*2:trunc(ih/2)*2']),
                    *hwaccel.get_video_encoder_args(codec='h264', quality='high'), '-pix_fmt', 'yuv420p', *heard, '-movflags', '+faststart', part.name],
                   path.parent, progress=reporter(export_size.inspect(path).get('seconds') or 1) if reporter else None)
        path.unlink()
        settled = path.with_suffix(BECOMES)
        os.replace(part, settled)
        return settled
    finally:
        part.unlink(missing_ok=True)
        if table:
            table.unlink(missing_ok=True)
