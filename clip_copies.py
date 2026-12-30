"""Files that Captions Studio makes out of a clip: one picture of it that stands still, and a stretch of it that runs backwards.

Both become clips of their own, so everything that follows treats them like any other picture or video.
"""
from pathlib import Path
import re
import uuid

import imageio_ffmpeg

import captions_layer_media as layer_media
import job_process as process

CHUNK = 2.0  # seconds that are turned round at once: FFmpeg holds all their pictures in memory
LONGEST_REVERSE = 600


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


def _rate(path):
    text = layer_media.video_line(path)[1]
    found = re.search(r'([\d.]+) fps', text)
    return min(60.0, max(1.0, float(found[1]))) if found else 30.0


def loudness(path) -> float | None:
    """How loud a file sounds, in LUFS, or None when it is silent or has no sound."""
    result = process.run([imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-i', str(path), '-vn', '-af', 'ebur128=framelog=quiet', '-f', 'null', '-'], capture_output=True)
    found = re.findall(r'I:\s+(-?[\d.]+) LUFS', result.stderr.decode('utf-8', errors='replace'))
    return float(found[-1]) if found and float(found[-1]) > -65 else None
