"""Cut the sound effects of Captions Studio out of the recordings they come from, and make them about equally loud.

    python tools/make_sounds.py <folder with the recordings> [name ...]

assets/sounds/sounds.json says for each sound which recording it is (`file`, or the number at bigsoundbank.com), who made it, and
which seconds are used. To drop a sound, delete its entry there, its MP3 and its line in static/captions_sound.js.
"""
import json
from pathlib import Path
import subprocess
import sys

import imageio_ffmpeg
import numpy as np

HERE = Path(__file__).resolve().parents[1] / 'assets' / 'sounds'
RATE = 44100
LOUD, PEAK = 0.16, 0.85  # of the loudest 0.3 seconds on average, and of the highest point
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def read(path):
    raw = subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-ac', '2', '-ar', str(RATE), '-f', 'f32le', '-'], stdin=subprocess.DEVNULL, capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2).astype(float)


def cut(sound, begin, end):
    sound = sound[round(begin * RATE):round(end * RATE)]
    sound = sound - sound.mean(axis=0)
    height = np.abs(sound).max(axis=1) / np.abs(sound).max()
    starts, ends = np.flatnonzero(height > 0.04)[0], np.flatnonzero(height > 0.012)[-1]  # it starts at once, and fades out in its own time
    sound = sound[max(0, starts - round(0.004 * RATE)):min(len(sound), ends + round(0.1 * RATE))].copy()
    window = min(len(sound), round(0.3 * RATE))
    energy = np.concatenate([[0], np.cumsum((sound ** 2).mean(axis=1))])
    power = (energy[window:] - energy[:-window]).max() / window
    sound *= min(LOUD / np.sqrt(power), PEAK / np.abs(sound).max())
    fade_in, fade_out = round(0.003 * RATE), min(len(sound) // 3, round(0.25 * RATE))
    sound[:fade_in] *= np.linspace(0, 1, fade_in)[:, None]
    sound[-fade_out:] *= (np.linspace(1, 0, fade_out) ** 2)[:, None]
    return sound


def main(folder, *names):
    for one in json.loads((HERE / 'sounds.json').read_text(encoding='utf-8')):
        if names and one['id'] not in names:
            continue
        source = Path(folder) / one.get('file', f"{one.get('number')}.mp3")
        sound = cut(read(source), *one['seconds'])
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'f32le', '-ar', str(RATE), '-ac', '2', '-i', '-', '-map_metadata', '-1', '-c:a', 'libmp3lame', '-b:a', '160k',
                        str(HERE / f"{one['id']}.mp3")], input=sound.astype(np.float32).tobytes(), check=True)
        print(f"{one['id']:14} {len(sound) / RATE:5.2f} s  highest {np.abs(sound).max():.2f}")


if __name__ == '__main__':
    main(*sys.argv[1:])
