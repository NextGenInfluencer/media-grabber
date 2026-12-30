"""How Media Tools runs FFmpeg: progress in percent, another try on the processor, and errors in plain words."""
from __future__ import annotations

from typing import Any, Callable

from assets import hwaccel
import job_process

NO_SPACE = 'There is not enough free space on the disk. Free some space, then try again.'
BROKEN = 'This file could not be read. It may be broken, or not finished downloading. Try another file.'
FAILED = 'The export did not work. Try another format or other settings. The details are in converter_debug.log in your Media Grabber folder.'
TRY_PROCESSOR = "The graphics card couldn't do this one. Trying your processor, which is slower..."

VERTICAL = (1080, 1920)
GIF_COLOURS = 'palettegen=stats_mode=diff'
GIF_DRAWING = 'paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle'


class ExportError(RuntimeError):
    """The message is for the person. ``details`` is what FFmpeg said, for the log."""

    def __init__(self, details: str):
        text = details.lower()
        super().__init__(NO_SPACE if 'no space left' in text or 'not enough space' in text
                         else BROKEN if 'moov atom not found' in text or 'invalid data found when processing input' in text
                         else FAILED)
        self.details = details


def part(start: float | None, end: float | None) -> list[str]:
    """FFmpeg options in front of ``-i`` that read only this part of the file."""
    start = start or 0
    options = ['-ss', str(start)] if start > 0 else []
    return options if end is None else [*options, '-t', str(max(0.1, end - start) if start > 0 else end)]


def percent_of(seconds: float, report: Callable[[int], Any]) -> Callable[[float], None]:
    """Turn the encoded seconds into a percentage, passed on only when it changes. 100 is left for the finished file."""
    last = -1

    def at(done: float) -> None:
        nonlocal last
        percent = max(0, min(99, int(done / max(seconds, .01) * 100)))
        if percent != last:
            last = percent
            report(percent)
    return at


class Encoder:
    """Runs the commands of one export. Once the graphics card has refused, the rest goes to the processor."""

    def __init__(self, folder: str, say: Callable[[str], Any] = lambda text: None):
        self.folder, self.say, self.processor_only = folder, say, False

    def video(self, codec: str, kbps: float | None = None) -> list[str]:
        """Encoder arguments for a file size, or for high quality without ``kbps``."""
        if not self.processor_only:
            return hwaccel.get_bitrate_encoder_args(codec, kbps) if kbps else hwaccel.get_video_encoder_args(codec=codec, quality='high')
        if not kbps:
            return hwaccel.get_video_encoder_args(codec=codec, quality='high', force_cpu=True)
        return ['-c:v', 'libx265' if codec == 'hevc' else 'libx264', '-preset', 'medium', '-b:v', f'{kbps:.0f}k',
                '-maxrate', f'{kbps * 1.5:.0f}k', '-bufsize', f'{kbps * 2:.0f}k']

    def run(self, command: Callable[[], list[str]], progress: Callable[[float], Any] = lambda seconds: None) -> None:
        """Run what ``command`` gives, which asks ``video`` for its encoder. ``progress`` gets the encoded seconds."""
        from captions import progress_runner
        while True:
            words = command()
            result = progress_runner(progress)(words, cwd=self.folder)
            if not result.returncode:
                return
            job_process.check_cancelled()
            error = ExportError(result.stderr.decode('utf-8', errors='replace'))
            place = hwaccel.encoder_position(words)
            on_card = place is not None and words[place + 1].endswith(('_nvenc', '_qsv', '_amf', '_videotoolbox'))
            if self.processor_only or not on_card or str(error) == NO_SPACE:
                raise error
            print(f'The graphics card refused an export: {error.details[-1500:]}')
            self.processor_only = True
            self.say(TRY_PROCESSOR)
