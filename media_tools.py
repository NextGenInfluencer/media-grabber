"""Media Tools: the choices of the screen, and the export of one file with them."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import math
import os
import shutil
import traceback
from typing import Any, Callable
import uuid

import imageio_ffmpeg

from ai_core import asr
from ai_runtime import segments_to_srt, translate_srt
import creator_composition
import export_size
import job_process as subprocess
from job_process import check_cancelled
import media_export
from media_safety import crop_filter
import saved_work
import upscale
import upscale_video

EXTENSIONS = {'mp4': 'mp4', 'mp4_hevc': 'mp4', 'mov_prores': 'mov', 'mov': 'mov', 'mkv': 'mkv', 'avi': 'avi', 'webm': 'webm',
              'gif': 'gif', 'mp3': 'mp3', 'wav': 'wav', 'png': 'png', 'jpg': 'jpg', 'webp': 'webp'}
SOUND_FORMATS = ('mp3', 'wav')
PICTURE_FORMATS = ('png', 'jpg', 'webp')
ENLARGE = 'scale={}:{}:flags=lanczos,setsar=1'.format(*media_export.VERTICAL)
SHAPES = {
    'crop_9_16': crop_filter(9, 16),
    'pad_9_16': 'scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2',
    'pad_blur_9_16': 'split[original][copy];[copy]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=20:5[bg];'
                     '[original]scale=1080:1920:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2',
    'crop_16_9': crop_filter(16, 9),
    'pad_16_9': 'scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2',
    'crop_1_1': 'crop=trunc(min(iw\\,ih)/2)*2:trunc(min(iw\\,ih)/2)*2',
    'crop_4_5': crop_filter(4, 5),
}
Say = Callable[[str], Any]


class ChoiceError(ValueError):
    """A choice that cannot be used. The message is for the person."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Choices:
    """What is set on the screen. The defaults change nothing but the format."""
    format: str = 'mp4'
    resize: str | None = None
    compress: str | None = None
    follow: bool = False
    who: str = 'largest'
    target_x: float | None = None
    start: float | None = None
    end: float | None = None
    burn_subtitles: bool = False
    export_subtitles: bool = False
    translate_to: str = 'none'
    larger: int | None = None
    upscale_method: str = 'simple'
    effects: dict = field(default_factory=dict)
    several: bool = False

    def for_kind(self, info: dict) -> 'Choices':
        """Among several files, a picture stays a picture, a song a song and a video a video."""
        if not self.several:
            return self
        wanted = self.format
        if info['picture']:
            wanted = wanted if wanted in PICTURE_FORMATS else 'jpg' if info.get('codec') == 'mjpeg' else 'png'
        elif 'width' not in info:
            wanted = wanted if wanted in SOUND_FORMATS else 'mp3'
        elif wanted in PICTURE_FORMATS:
            wanted = 'mp4'
        return replace(self, format=wanted, larger=self.larger if wanted in upscale.FORMATS else None)


def parse_time_seconds(time_str: str | None) -> float | None:
    if not time_str or not time_str.strip():
        return None
    parts = time_str.strip().split(':')
    try:
        if len(parts) > 3:
            return None
        return sum(float(part) * 60 ** power for power, part in enumerate(reversed(parts)))
    except ValueError:
        return None


def format_srt_timestamp(seconds: float) -> str:
    """Format seconds into SRT timestamp format: HH:MM:SS,mmm"""
    ms = int((seconds - int(seconds)) * 1000)
    return f'{int(seconds / 3600):02d}:{int(seconds / 60) % 60:02d}:{int(seconds) % 60:02d},{ms:03d}'


def read_choices(form, files: int = 1) -> Choices:
    """The choices the page sent for this many files. Raises ``ChoiceError``."""
    def ticked(name):
        return form.get(name) == 'true'

    try:
        grain, sharpen, chromatic = (float(form.get(name) or 0) for name in ('film_grain', 'sharpen', 'chromatic'))
    except ValueError:
        raise ChoiceError('Invalid effect slider value.') from None
    effects = {'video_filter': form.get('video_filter') or 'none', 'vignette': ticked('vignette'), 'film_grain': grain,
               'sharpen': sharpen, 'chromatic': chromatic, 'noise_cancel': ticked('noise_cancel'),
               'voice_isolation': ticked('voice_isolation'), 'audio_effect': form.get('audio_effect') or 'none'}
    if effects['video_filter'] not in creator_composition.VIDEO_FILTERS or effects['audio_effect'] not in creator_composition.AUDIO_EFFECTS:
        raise ChoiceError('Unsupported video filter or audio effect.')
    if not (0 <= grain <= 30 and 0 <= sharpen <= 2 and 0 <= chromatic <= 10):
        raise ChoiceError('Effect slider values are out of range.')

    output_format = form.get('format') or 'mp4'
    if output_format not in EXTENSIONS:
        raise ChoiceError('Unsupported output format')
    size, method = form.get('upscale') or 'off', form.get('upscale_method') or 'simple'
    if size not in {'off', *upscale.SIZES} or method not in upscale.METHODS:
        raise ChoiceError('Unsupported upscale choice.')
    # Only pictures and videos are made larger. With any other format the choice is left alone.
    larger = upscale.factor(size) if output_format in upscale.FORMATS else upscale_video.TIMES if size != 'off' and output_format in upscale_video.FORMATS else None
    if larger and output_format in upscale_video.FORMATS:
        if files > 1:
            raise ChoiceError('Make one video larger at a time.')
        method = 'sharper'  # a plain resize of a video has no use: every player does that
    if larger and method == 'sharper' and not upscale.installed():
        raise ChoiceError('The sharper method is not on this PC yet. Download it under Upscale, or use Simple.', 409)

    times = []
    for value in (form.get('trimStart'), form.get('trimEnd')):
        seconds = parse_time_seconds(value)
        if value and value.strip() and (seconds is None or not math.isfinite(seconds) or seconds < 0):
            raise ChoiceError('Enter a valid, non-negative trim time.')
        times.append(seconds)
    start, end = times
    if end is not None and end <= (start or 0):
        raise ChoiceError('Trim end must be after trim start.')
    if files > 1 and times != [None, None]:
        raise ChoiceError('Trim one video at a time.')

    who = form.get('tracking_mode') or 'largest'
    try:
        target_x = float(form.get('target_x') or 'nan')
    except ValueError:
        target_x = math.nan
    if files > 1 and who == 'custom_point':  # a place in one video says nothing about the next one
        who, target_x = 'largest', math.nan
    translate_to = form.get('translate_lang') or 'none'
    return Choices(format=output_format, resize=form.get('resize'), compress=form.get('compress'), follow=ticked('autocrop'), who=who,
                   target_x=target_x if 0 <= target_x <= 1 else None, start=start, end=end, burn_subtitles=ticked('burn_subtitles'),
                   export_subtitles=ticked('export_subtitles') or translate_to != 'none', translate_to=translate_to,
                   larger=larger, upscale_method=method, effects=effects, several=files > 1)


def face_follow_filter(path, work_dir, say: Say, mode='largest', target_x=None):
    """FFmpeg crop filter that follows a face, or None to use the plain centre crop."""
    say('Looking for faces...')
    try:
        import face_follow
        return face_follow.plan(path, work_dir, f'follow{uuid.uuid4().hex[:8]}', mode, target_x,
                                lambda percent: say(f'Looking for faces... ({percent}%)'))
    except Exception:
        check_cancelled()
        traceback.print_exc()
        say('Could not follow a face, cropping the middle instead...')
        return None


def _subtitles(path, cut, choices: Choices, work_dir, say: Say) -> str:
    """Listen to the file and write its subtitles; returns the .srt file."""
    say('Generating Subtitles...')
    sound = os.path.join(work_dir, f'{uuid.uuid4().hex}.mp3')
    subtitles = os.path.join(work_dir, f'{uuid.uuid4().hex}.srt')
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', *cut, '-i', path, '-vn', '-acodec', 'libmp3lame', sound],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not os.path.exists(sound):
        raise RuntimeError('Could not extract audio for subtitles. Check that the video has an audio track.')
    try:
        text = segments_to_srt(asr.transcribe(sound, word_timestamps=False).get('segments', []), format_srt_timestamp)
        if choices.translate_to != 'none':
            say(f'Translating Subtitles to {choices.translate_to}...')
            try:
                text = translate_srt(text, choices.translate_to)
            except Exception as exc:
                raise RuntimeError(f'Translation failed: {exc}') from exc
    except Exception as exc:
        raise RuntimeError(f'Subtitle generation failed: {exc}') from exc
    with open(subtitles, 'w', encoding='utf-8') as file:
        file.write(text)
    return subtitles


def export_file(path, choices: Choices, folder, stem: str, work_dir, say: Say = lambda text: None) -> str:
    """Export one file into ``folder`` as ``stem``; returns the finished file. The original is only read."""
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    info = export_size.inspect(path)
    if not {'width', 'audio_kbps'} & info.keys():
        raise RuntimeError(media_export.BROKEN)
    choices = choices.for_kind(info)
    if choices.larger and choices.format in upscale_video.FORMATS:
        if info['picture'] or 'width' not in info or not info.get('seconds'):
            choices = replace(choices, larger=None)
    output_format, larger, extension = choices.format, choices.larger, EXTENSIONS[choices.format]
    finished = os.path.join(work_dir, f'{uuid.uuid4().hex}.{extension}')
    # A picture that is made larger is shaped into a PNG first, so nothing is lost on the way.
    sharper_video = bool(larger) and output_format in upscale_video.FORMATS
    encoded = os.path.join(work_dir, f'{uuid.uuid4().hex}.png') if larger and not sharper_video else finished
    if output_format in {'gif', 'jpg'}:
        info[output_format] = export_size.sample(path, info, output_format)
    wanted = export_size.plan(info, output_format, choices.compress, resize=choices.resize, follow=choices.follow,
                              start=choices.start, end=choices.end, grain=choices.effects.get('film_grain', 0), larger=larger)

    # The part is cut out while it is encoded, so the picture is encoded only once.
    trims = bool(choices.start) or choices.end is not None
    cut = media_export.part(choices.start, choices.end) if trims else []
    encoder = media_export.Encoder(work_dir, say)
    sound_only = output_format in SOUND_FORMATS
    filters: list[str] = []
    words: list[str] = []  # subtitles that are drawn after the picture was made larger
    subtitles = target = None
    fitted, video_kbps, audio_kbps = False, 0, 320
    read = [ffmpeg, '-y', *cut, '-i', path]
    sound_filters = creator_composition.audio_fx_chain(choices.effects)

    if not sound_only:
        filters += _shape(path, info, choices, wanted, cut, encoder, work_dir, say)
        filters += creator_composition.video_fx_chain(choices.effects)
        if choices.burn_subtitles or choices.export_subtitles:
            subtitles = _subtitles(path, cut, choices, work_dir, say)
            if choices.burn_subtitles:
                place = subtitles.replace('\\', '\\\\').replace(':', '\\:')
                (words if sharper_video else filters).append(f"subtitles='{place}':force_style='FontSize=24,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2'")
        if output_format in {'mp4', 'mp4_hevc', 'mov_prores', 'mov', 'mkv', 'avi'}:
            filters.append('scale=trunc(iw/2)*2:trunc(ih/2)*2')
        target = wanted['target']
        fitted = bool(target) and output_format in {'gif', 'jpg'}
        if target and not fitted:
            video_kbps, audio_kbps = export_size.rates(info, wanted, target)
            if wanted.get('scale', 1) < 1:
                filters.append(export_size.scale_filter(wanted['scale']))

    if sharper_video:
        sound = ['-c:a', 'pcm_s16le'] if output_format == 'mov_prores' else ['-c:a', 'aac', '-b:a', f"{min(320, max(192, info.get('audio_kbps', 0)))}k"]
        sound += _START_FIRST if extension in {'mp4', 'mov'} else []
        upscale_video.run(path, finished, fps=info['fps'], seconds=wanted['seconds'], cut=cut, filters=filters, after_filters=words,
                          encode=lambda: _video_encoder(output_format, encoder), encoder=encoder,
                          sound=[*(['-af', ','.join(sound_filters)] if sound_filters else []), *sound], say=say)
        return _saved(finished, folder, stem, extension, choices, subtitles)

    colours = f'{uuid.uuid4().hex}.png'
    if output_format == 'gif':
        # A GIF has only 256 colours, so it gets the ones its own pictures need.
        say('Choosing the colors...')
        filters.append(f'fps={export_size.GIF_FPS}')
        encoder.run(lambda: [*read, '-vf', ','.join([*filters, media_export.GIF_COLOURS]), '-frames:v', '1', colours])

    def build(value=None):
        """The FFmpeg command. ``value`` is the video kbit/s, or the scale of a GIF or JPG."""
        if sound_only:
            codec = ['libmp3lame', '-b:a', '320k'] if output_format == 'mp3' else ['pcm_s16le']
            return [*read, *(['-af', ','.join(sound_filters)] if sound_filters else []), '-vn', '-acodec', *codec, encoded]
        chain = [*filters, export_size.scale_filter(value)] if fitted and value < 1 else filters
        full = [*read]
        if output_format == 'gif':
            full += ['-vf', f"{','.join(chain)}[pictures];movie={colours}[colours];[pictures][colours]{media_export.GIF_DRAWING}"]
        elif chain:
            full += ['-vf', ','.join(chain)]
        if sound_filters and output_format not in {'gif', *PICTURE_FORMATS}:
            full += ['-af', ','.join(sound_filters)]
        if output_format in {'mp4', 'mkv', 'avi', 'mov', 'mp4_hevc'}:
            codec = 'hevc' if output_format == 'mp4_hevc' else 'h264'
            full += [*encoder.video(codec, value), '-c:a', 'aac', '-b:a', f'{audio_kbps or 128}k', '-pix_fmt', 'yuv420p']
            if codec == 'hevc':
                full += ['-tag:v', 'hvc1']  # Apple and Windows players look for this tag
            if extension in {'mp4', 'mov'}:
                full += _START_FIRST
        elif output_format == 'mov_prores':  # Apple ProRes 422 Studio Master (HQ)
            full += ['-c:v', 'prores_ks', '-profile:v', '3', '-c:a', 'pcm_s16le']
        elif output_format == 'webm':
            quality = ['-b:v', f'{value:.0f}k'] if value else ['-crf', '24', '-b:v', '0']
            full += ['-c:v', 'libvpx-vp9', *quality, '-c:a', 'libopus', '-b:a', f'{min(audio_kbps or 128, 256)}k']
        elif output_format == 'gif':
            full.append('-an')
        else:
            full += ['-frames:v', '1', *(['-q:v', '2'] if output_format == 'jpg' and not larger else [])]
        return [*full, encoded]

    tries = 0

    def encode(value=None):
        nonlocal tries
        tries += 1
        # The first result can miss the size that was chosen, and then the video is encoded again.
        step = 'Encoding...' if tries == 1 else 'Getting closer to the size...'
        say(step)
        progress = media_export.percent_of(wanted['seconds'], lambda percent: say(f'{step} {percent}%')) if wanted['seconds'] else lambda done: None
        encoder.run(lambda: build(value), progress)
        if not os.path.exists(encoded) or not os.path.getsize(encoded):
            raise RuntimeError('Encoder produced no output.')
        return os.path.getsize(encoded)

    if not target:
        encode()
    elif fitted:
        export_size.fit(encode, target, wanted['scale'], wanted['smallest'], export_size.GROWTH[output_format])
    else:
        export_size.fit(encode, target, video_kbps, 20, 1)
    if larger:
        say('Making it larger...')
        upscale.run(choices.upscale_method, encoded, finished, larger, progress=lambda part: say(f'Making it larger... {part * 100:.0f}%'))
    return _saved(finished, folder, stem, extension, choices, subtitles)


# What a player needs to know comes first in the file, so a site can show it before it has all of it.
_START_FIRST = ['-movflags', '+faststart']


def _video_encoder(output_format, encoder) -> list[str]:
    """The best quality of a format, for a video that has no size to fit."""
    if output_format == 'mov_prores':
        return ['-c:v', 'prores_ks', '-profile:v', '3']
    return [*encoder.video('hevc'), '-tag:v', 'hvc1'] if output_format == 'mp4_hevc' else encoder.video('h264')


def _saved(finished, folder, stem, extension, choices: Choices, subtitles) -> str:
    saved = saved_work.move_into(finished, folder, stem, f'.{extension}')
    if choices.export_subtitles and subtitles:
        # Subtitles sit next to the video they belong to.
        shutil.move(subtitles, os.path.splitext(saved)[0] + '_subtitles.srt')
    return saved


def _shape(path, info, choices: Choices, wanted, cut, encoder, work_dir, say: Say) -> list[str]:
    """The filters for the Shape choice. A strip that is cut out of a wide video becomes as large as apps expect."""
    enlarge = [ENLARGE] if wanted.get('enlarged_from') and not wanted.get('larger') else []
    if choices.follow and not info['picture'] and 'width' in info:
        look_at = path
        if cut:  # Only for finding the face in this part; the export itself reads the original.
            say('Trimming clip...')
            look_at = os.path.join(work_dir, f'{uuid.uuid4().hex}_trimmed.mp4')
            encoder.run(lambda: [imageio_ffmpeg.get_ffmpeg_exe(), '-y', *cut, '-i', path, '-an', *encoder.video('h264'), look_at])
        return [face_follow_filter(look_at, work_dir, say, choices.who, choices.target_x) or SHAPES['crop_9_16'], *enlarge]
    shape = SHAPES.get(choices.resize or 'none')
    return [shape, *enlarge] if shape else []
