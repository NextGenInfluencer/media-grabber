"""The sums of a speed curve: how long a stretch of a clip takes along it, and which second of the stretch plays when.

A curve is two to five points, ``[[place, speed], ...]``: the place is a share of the stretch, from 0 to 1, and the speed goes from one point
to the next in even steps of times as fast, which is a straight line on the graph in the editor. captions_curve.js does the same sums.
"""
import math

import numpy as np

SLOWEST, FASTEST, MOST_POINTS = 0.1, 8.0, 5


def checked(points) -> list[list[float]]:
    try:
        clean = [[float(place), float(speed)] for place, speed in points]
    except (TypeError, ValueError):
        clean = []
    places = [place for place, _ in clean]
    if (not 2 <= len(clean) <= MOST_POINTS or places[0] != 0 or places[-1] != 1 or any(not after - before >= 0.01 for before, after in zip(places, places[1:]))
            or any(not SLOWEST <= speed <= FASTEST for _, speed in clean)):
        raise ValueError('This speed curve cannot be used.')
    return [[round(place, 4), round(speed, 4)] for place, speed in clean]


def _parts(points, long):
    """Each part between two points: where it begins, how long it is, its first speed, how fast that grows, and how long it takes."""
    parts = []
    for (place, speed), (then, after) in zip(points, points[1:]):
        length, growth = (then - place) * long, math.log(after / speed)
        took = length / speed if abs(growth) < 1e-6 else length / growth * (1 / speed - 1 / after)
        parts.append((place * long, length, speed, growth, took))
    return parts


def takes(points, long) -> float:
    """How many seconds ``long`` seconds of a clip take along the curve."""
    return sum(part[-1] for part in _parts(points, long))


def plays(points, long, times):
    """Which second of the stretch plays at each of these times."""
    times, found, since = np.asarray(times, float), None, 0.0
    for begin, length, speed, growth, took in _parts(points, long):
        passed = np.clip(times - since, 0, took)
        way = passed * speed if abs(growth) < 1e-6 else -length / growth * np.log(np.maximum(1e-12, 1 - passed * speed * growth / length))
        here = begin + np.minimum(way, length)
        found = here if found is None else np.where(times >= since, here, found)
        since += took
    return found


def when(points, long, seconds):
    """At which time each second of the stretch plays."""
    seconds, found, since = np.asarray(seconds, float), None, 0.0
    for begin, length, speed, growth, took in _parts(points, long):
        share = np.clip((seconds - begin) / length, 0, 1)
        here = since + (share * length / speed if abs(growth) < 1e-6 else length / growth / speed * (1 - np.exp(-growth * share)))
        found = here if found is None else np.where(seconds >= begin, here, found)
        since += took
    return found


def speeds(points, long, seconds):
    """How fast the clip runs at each second of the stretch."""
    places, logs = zip(*((place, math.log(speed)) for place, speed in points))
    return np.exp(np.interp(np.asarray(seconds, float) / long, places, logs))


def ffmpeg_when(points, long) -> str:
    """``when`` as a sum for FFmpeg's ``setpts``, for the second ``T``."""
    total, text = takes(points, long), ''
    since = [0.0]
    for part in _parts(points, long):
        since.append(since[-1] + part[-1])
    for (begin, length, speed, growth, _), before in reversed(list(zip(_parts(points, long), since))):
        way = f'(T-{begin:.6f})/{speed:.6f}' if abs(growth) < 1e-6 else f'{length / growth / speed:.8f}*(1-exp({-growth / length:.8f}*(T-{begin:.6f})))'
        here = f'{before:.6f}+{way}'
        text = f'if(lt(T,{begin + length:.6f}),{here},{text})' if text else f'if(lt(T,{begin + length:.6f}),{here},{total:.6f}+T-{long:.6f})'
    return text
