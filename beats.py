"""Where the beats of a song are, worked out with numpy alone.

The sound is read every 10 milliseconds for how much new sound starts, over 40 bands of pitch: in a loud mix the drums no longer
stand out by loudness, but each hit still starts something new somewhere. The tempo is the distance at which those starts repeat,
and the beats are the row that lies on the most starts while it stays close to that tempo (D. Ellis, "Beat Tracking by Dynamic
Programming", 2007).

It counts on one tempo for the whole song, and it does not know which beat begins a bar.
"""
import json
import os
from pathlib import Path
import uuid

import imageio_ffmpeg
import numpy as np

import job_process as process

WAY = 1  # changes when the same sound would get other beats, so that what was kept is worked out anew
RATE, HOP, WINDOW = 22050, 220, 1024
STEP = HOP / RATE  # seconds from one reading to the next
BANDS, BACK = 40, 3  # a start is measured against the sound BACK readings earlier
LATE = WINDOW / 2 / RATE  # seconds; a reading is named after its first sample, and sees a hit best in its middle
SLOWEST, FASTEST, USUAL = 55, 200, 120  # beats a minute
TIGHT = 100  # how much an uneven step costs against the starts it would reach
STEADY = 0.07  # how alike the starts have to be one beat later; songs reach 0.12 to 0.5, long speech stays near 0.02
SHORTEST = 4  # seconds of sound in which a tempo can be heard


def starts(values):
    """How much new sound starts at each reading, with slow changes of loudness taken out."""
    if len(values) < WINDOW:
        return np.zeros(0)
    frames = np.lib.stride_tricks.sliding_window_view(values, WINDOW)[::HOP]
    edges = np.unique(np.round(np.geomspace(2, WINDOW // 2, BANDS + 1)).astype(int))
    window, bands = np.hanning(WINDOW).astype('f4'), np.empty((len(frames), len(edges) - 1), dtype='f4')
    for first in range(0, len(frames), 2000):  # in pieces, so that a long sound does not fill the memory
        spectrum = np.abs(np.fft.rfft(frames[first:first + 2000] * window, axis=1))
        bands[first:first + 2000] = np.add.reduceat(spectrum, edges[:-1], axis=1)
    bands = np.log1p(100 * bands)
    found = np.zeros(len(bands))
    found[BACK:] = np.maximum(0, bands[BACK:] - bands[:-BACK]).sum(axis=1)
    found = np.maximum(0, found - np.convolve(found, np.ones(101) / 101, mode='same'))
    spread = found.std()
    return found / spread if spread > 1e-6 else np.zeros(len(found))


def tempo(found):
    """The readings from one beat to the next, and how alike the starts are at that distance (0 to 1)."""
    centred = found - found.mean()
    size = 2 ** int(np.ceil(np.log2(2 * len(centred))))
    alike = np.fft.irfft(np.abs(np.fft.rfft(centred, size)) ** 2)[:len(centred)]
    alike = alike / (alike[0] or 1)
    lags = np.arange(round(60 / FASTEST / STEP), round(60 / SLOWEST / STEP))
    score = alike[lags].copy()
    for times in (2, 3):  # twice and three times the distance count too, so that half a beat does not win
        far = lags * times
        there = far < len(alike) // 2
        score[there] += 0.5 * alike[far[there]]
    score *= np.exp(-0.5 * (np.log2(60 / (lags * STEP) / USUAL) / 0.9) ** 2)
    period = float(lags[np.argmax(score)])
    # A reading is too coarse for a whole song. Many beats further on the same distance shows finer.
    for times in (1, 2, 4, 8, 16):
        about = round(period * times)
        reach = max(1, times // 2)
        if about + reach + 1 >= len(alike) // 2:
            break
        near = alike[about - reach - 1:about + reach + 2]
        top = int(np.argmax(near[1:-1])) + 1
        low, high, next_ = near[top - 1:top + 2]
        bend = low - 2 * high + next_
        period = (about - reach - 1 + top + (0.5 * (low - next_) / bend if bend < 0 and high >= max(low, next_) else 0)) / times
    return period, float(alike[max(1, round(period)) - 1:round(period) + 2].max())


def row(found, period):
    """The readings of the beats."""
    score, before = found.copy(), np.full(len(found), -1)
    steps = np.arange(-round(2 * period), -round(period / 2) + 1)
    cost = TIGHT * np.log(-steps / period) ** 2
    for at in range(-steps[-1], len(found)):
        skip = max(0, -(at + steps[0]))
        reached = score[at + steps[skip]:at + steps[-1] + 1] - cost[skip:]
        best = int(np.argmax(reached))
        if reached[best] > 0:
            score[at] += reached[best]
            before[at] = at + steps[skip + best]
    tail = max(1, round(period))
    at, beats = len(score) - tail + int(np.argmax(score[-tail:])), []
    while at >= 0:
        beats.append(at)
        at = before[at]
    return np.array(beats[::-1])


def find(values):
    """The times of the beats of a sound at ``RATE``, in seconds. There are none when it has no steady beat."""
    found = starts(np.asarray(values, dtype='f4'))
    if len(found) * STEP < SHORTEST or not found.any():
        return []
    period, steady = tempo(found)
    if steady < STEADY:
        return []
    beats = row(found, period)
    # The row goes on through the silence before and after a song; those are no beats.
    near = np.array([found[max(0, at - 3):at + 4].max() for at in beats])
    heard = np.flatnonzero(near > 0.5 * np.sqrt(np.mean(near ** 2)))
    beats = beats[heard[0]:heard[-1] + 1] if len(heard) else beats[:0]
    return [round(max(0.0, float(at) * STEP + LATE), 3) for at in beats]


def of_file(path, kept):
    """The beats of a sound file. They are worked out once and written to ``kept``."""
    try:
        known = json.loads(Path(kept).read_text(encoding='utf-8'))
        if known['way'] == WAY:
            return known['beats']
    except (OSError, ValueError, KeyError, TypeError):
        pass  # not there yet, half written, or from an older finder
    result = process.run([imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-v', 'error', '-i', str(path), '-vn', '-ac', '1', '-ar', str(RATE), '-f', 'f32le', '-'], capture_output=True)
    if result.returncode:
        raise ValueError('The sound of this project could not be read.')
    beats = find(np.frombuffer(result.stdout, dtype='<f4'))
    part = Path(kept).with_name(f'.working_{uuid.uuid4().hex[:12]}.json')
    try:
        part.write_text(json.dumps(dict(way=WAY, beats=beats)), encoding='utf-8')
        os.replace(part, kept)
    finally:
        part.unlink(missing_ok=True)
    return beats
