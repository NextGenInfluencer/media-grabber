"""Files that Captions Studio makes out of a clip: one picture of it that stands still, and a stretch of it that runs backwards or along a speed curve.

They become clips of their own, so everything that follows treats them like any other picture or video.
"""
import math
from pathlib import Path
import re
import uuid

import imageio_ffmpeg
import numpy as np

import captions_layer_media as layer_media
import job_process as process
import speed_curve

CHUNK = 2.0  # seconds that are turned round at once: FFmpeg holds all their pictures in memory
LONGEST_REVERSE = 600
LONGEST_CURVE = 600  # seconds of the clip, and of what it becomes
SOUND_RATE = 44100
HEARD = 0.5, 2.0  # a sound that runs slower or faster than this is only noise


def still(folder, source, second, run_ffmpeg) -> str:
    """The picture of a clip at a second, as a file of its own. Returns the file's name."""
    name = f'asset_{uuid.uuid4().hex}.png'
    matrix = layer_media.unmarked_matrix([folder / source], 1080) or 'bt601'
    run_ffmpeg(['-ss', f'{max(0, second):.3f}', '-i', source, '-frames:v', '1', '-vf', f'scale=in_color_matrix={matrix}:out_range=pc,format=rgb24', name], folder)
    if not (folder / name).is_file():
        raise ValueError('There is no picture at this moment of the clip.')
    return name


def reverse(folder, source, begin, length, target, has_audio, run_ffmpeg, progress=None):
    """Write ``length`` seconds of a clip from ``begin`` on backwards to ``target``, with its sound."""
    folder, token = Path(folder), uuid.uuid4().hex[:12]
    parts, listing, sound = [], folder / f'.working_{token}.txt', f'.working_{token}.m4a'
    # Every picture is given the same length, so that the parts fit together without a gap.
    fps = _rate(folder / source)
    pictures, step = max(1, round(length * fps)), max(1, round(CHUNK * fps))
    try:
        for number, first in enumerate(range(0, pictures, step)):
            process.check_cancelled()
            count, part = min(step, pictures - first), f'.working_{token}_{number}.mp4'
            parts.append(part)
            run_ffmpeg(['-ss', f'{begin + first / fps:.4f}', '-i', source, '-an', '-vf', f'fps={fps:.5f},trim=end_frame={count},reverse,setpts=N/{fps:.5f}/TB', '-r', f'{fps:.5f}',
                        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '16', '-pix_fmt', 'yuv420p', part], folder)
            if progress:
                progress(min(length, (first + count) / fps))
        listing.write_text(''.join(f"file '{part}'\n" for part in reversed(parts)), encoding='utf-8')
        inputs, maps = ['-f', 'concat', '-safe', '0', '-i', listing.name], ['-map', '0:v:0']
        if has_audio:
            run_ffmpeg(['-ss', f'{begin:.4f}', '-t', f'{length:.4f}', '-i', source, '-vn', '-af', f'apad,atrim=duration={length:.4f},areverse', '-c:a', 'aac', '-b:a', '256k', sound], folder)
            inputs, maps = [*inputs, '-i', sound], [*maps, '-map', '1:a:0']
        run_ffmpeg([*inputs, *maps, '-c', 'copy', '-movflags', '+faststart', target], folder)
    finally:
        for name in [*parts, listing.name, sound]:
            (folder / name).unlink(missing_ok=True)


def curve(folder, source, begin, length, points, target, has_audio, run_ffmpeg, smooth=False, progress=None):
    """Write ``length`` seconds of a clip from ``begin`` on along a speed curve to ``target``, with its sound.

    The new file goes on for two pictures more than the curve takes, so that a clip of just that length never runs out of pictures.
    ``smooth`` works out pictures in between where the clip runs slower than it was filmed.
    """
    import clip_fixes  # imported here, because only a smooth curve needs it and it brings a lot along
    folder, token = Path(folder), uuid.uuid4().hex[:12]
    takes, rate = speed_curve.takes(points, length), _rate(folder / source)
    shown = max(rate, 30.0) if smooth else rate
    pictures, silent, sound = math.ceil(takes * shown) + 2, f'.working_{token}.mp4', f'.working_{token}.raw'
    try:
        if smooth:
            clip_fixes.slowed(folder, source, begin, length, points, pictures, shown, silent, progress and (lambda share: progress(share * length)))
        else:
            run_ffmpeg(['-ss', f'{begin:.4f}', '-i', source, '-an', '-vf', f"fps={rate:.5f}:start_time=0,settb=AVTB,setpts='({speed_curve.ffmpeg_when(points, length)})/TB',"
                        f'fps={shown:.5f}:start_time=0,tpad=stop=-1:stop_mode=clone,trim=end_frame={pictures},setpts=N/{shown:.5f}/TB', '-r', f'{shown:.5f}',
                        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '16', '-pix_fmt', 'yuv420p', silent], folder, **({'progress': lambda seconds: progress(min(1, seconds / takes) * length)} if progress else {}))
        process.check_cancelled()
        inputs, maps = ['-i', silent], ['-map', '0:v:0']
        if has_audio:
            _curved_sound(folder, source, begin, points, length, pictures / shown, sound)
            inputs, maps = [*inputs, '-f', 's16le', '-ar', str(SOUND_RATE), '-ac', '2', '-i', sound], [*maps, '-map', '1:a:0', '-c:a', 'aac', '-b:a', '256k']
        run_ffmpeg([*inputs, '-c:v', 'copy', *maps, '-movflags', '+faststart', target], folder)
    finally:
        for name in (silent, sound):
            (folder / name).unlink(missing_ok=True)


def _curved_sound(folder, source, begin, points, length, whole, target):
    """Write the clip's sound along the curve as plain numbers to ``target``, ``whole`` seconds of it. Where the clip runs too slowly or too fast it is silent.

    Short pieces of the sound are laid over each other at the new times. Each may lie a little beside its place, where it goes on best from the
    piece before it (WSOLA), so a voice keeps its pitch and does not crackle. FFmpeg's ``atempo`` loses sound each time its speed changes.
    """
    read = process.run([imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-v', 'error', '-ss', f'{begin:.4f}', '-i', source, '-t', f'{length:.4f}', '-vn', '-ac', '2', '-ar', str(SOUND_RATE), '-f', 's16le', '-'],
                       cwd=folder, capture_output=True)
    if read.returncode:
        raise ValueError('The sound of this clip could not be read.')
    piece, hop, near, rough = 2048, 1024, 512, 4
    sound = np.pad(np.frombuffer(read.stdout[:len(read.stdout) // 4 * 4], '<i2').reshape(-1, 2), ((piece, 2 * piece + near), (0, 0))).astype('f4')
    light = sound.mean(axis=1)
    coarse = light[:len(light) // rough * rough].reshape(-1, rough).mean(axis=1)
    starts = np.arange(-hop, math.ceil(whole * SOUND_RATE) + hop, hop)  # of the pieces in the new sound
    middles = (starts + hop) / SOUND_RATE
    places = speed_curve.plays(points, length, middles)
    speeds = speed_curve.speeds(points, length, places)
    takes = speed_curve.takes(points, length)
    heard = (speeds >= HEARD[0] - 1e-6) & (speeds <= HEARD[1] + 1e-6) & (middles <= takes)
    wanted = np.round(places * SOUND_RATE).astype(int)  # where each piece begins in ``sound``, which has ``piece`` of silence before it
    wanted = np.clip(wanted + piece - hop, near, len(sound) - piece - near)
    made, fade, before = np.zeros((len(starts) * hop + piece, 2), 'f4'), (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(piece) / piece)).astype('f4')[:, None], None
    for number in np.flatnonzero(heard):
        at = int(wanted[number])
        if before is not None and before[0] == number - 1:
            on = min(before[1] + hop, len(sound) - piece)  # where the piece before it simply goes on
            first = (at - near) // rough
            around, like = coarse[first:first + (2 * near + piece) // rough], coarse[on // rough:on // rough + piece // rough]
            power = np.convolve(around * around, np.ones(len(like)), 'valid') if len(around) >= len(like) else np.zeros(0)
            if len(power) and like.any():
                best = (first + int(np.argmax(np.correlate(around, like, 'valid') / np.sqrt(power + 1)))) * rough
                close = range(max(0, best - rough), min(len(sound) - piece, best + rough) + 1)
                at = max(close, key=lambda one: float(light[one:one + piece] @ light[on:on + piece]))
        made[number * hop:number * hop + piece] += sound[at:at + piece] * fade
        before = number, at
    made = made[hop:hop + round(whole * SOUND_RATE)]
    np.clip(made, -32768, 32767).astype('<i2').tofile(folder / target)


def _rate(path):
    text = layer_media.video_line(path)[1]
    found = re.search(r'([\d.]+) fps', text)
    return min(60.0, max(1.0, float(found[1]))) if found else 30.0


def loudness(path) -> float | None:
    """How loud a file sounds, in LUFS, or None when it is silent or has no sound."""
    result = process.run([imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-i', str(path), '-vn', '-af', 'ebur128=framelog=quiet', '-f', 'null', '-'], capture_output=True)
    found = re.findall(r'I:\s+(-?[\d.]+) LUFS', result.stderr.decode('utf-8', errors='replace'))
    return float(found[-1]) if found and float(found[-1]) > -65 else None
