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

import creator_composition
import export_size
import hdr
from job_process import check_cancelled
import media_captions
import media_export
from media_safety import crop_filter
import saved_work
import upscale
import upscale_video

COPY = 'copy'               # cut the file without encoding it again: it keeps its own format
EXTENSIONS = {'mp4': 'mp4', 'mp4_hevc': 'mp4', 'mov_prores': 'mov', 'mov': 'mov', 'mkv': 'mkv', 'avi': 'avi', 'webm': 'webm',
              'gif': 'gif', 'mp3': 'mp3', 'wav': 'wav', 'm4a': 'm4a', 'flac': 'flac', 'png': 'png', 'jpg': 'jpg', 'webp': 'webp'}
SOUND_FORMATS = ('mp3', 'wav', 'm4a', 'flac')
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
TURNS = {0: [], 90: ['transpose=clock'], 180: ['hflip', 'vflip'], 270: ['transpose=cclock']}
SMALLEST_BOX = 0.02         # the least of the picture's width and height a crop box may have
LOUDEST = 300               # percent
DEEP_SOUND = ('pcm_s24', 'pcm_s32', 'pcm_f', 'flac', 'alac')  # sound that may hold more than 16 bits
CAN_BE_COPIED = {'.mp4', '.m4v', '.mov', '.mkv', '.webm', '.avi', '.mp3', '.wav', '.m4a', '.flac', '.ogg'}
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
    turn: int = 0                       # degrees to the right
    mirror: bool = False                # after turning
    box: tuple | None = None            # what a crop keeps: x, y, width, height, as shares of the turned picture
    size: str | tuple | None = None     # the resolution, see export_size.sized
    compress: str | None = None
    follow: bool = False
    who: str = 'largest'
    target_x: float | None = None
    start: float | None = None
    end: float | None = None
    burn_subtitles: bool = False
    export_subtitles: bool = False
    translate_to: str = 'none'
    look: str = media_captions.FIRST_LOOK
    place: str = 'bottom'
    lines: list | None = None           # captions that were checked on the screen, with times of the whole file
    lines_language: str = 'none'        # what they were translated to
    larger: int | None = None
    upscale_method: str = 'simple'
    effects: dict = field(default_factory=dict)
    mute: bool = False
    volume: int = 100                   # percent
    several: bool = False

    def for_kind(self, info: dict) -> 'Choices':
        """Among several files, a picture stays a picture, a song a song and a video a video."""
        if not self.several:
            return self
        wanted = self.format
        if info['picture']:
            wanted = wanted if wanted in PICTURE_FORMATS else 'jpg' if info.get('codec') == 'mjpeg' else 'png'
        elif 'width' not in info:
            wanted = wanted if wanted in {COPY, *SOUND_FORMATS} else 'mp3'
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


def read_picture(form, files: int = 1) -> dict:
    """How the picture is turned, cut and sized. The expected size and the export both read it here."""
    try:
        turn = int(form.get('turn') or 0)
        box = tuple(float(share) for share in form['crop_box'].split(',')) if form.get('crop_box') else None
        size = form.get('pixels') or 'none'
        if size == 'own':
            own = tuple(int(form.get(name) or 0) for name in ('width', 'height'))
            size = own if any(own) else 'none'
    except ValueError:
        raise ChoiceError('Enter the width and height as whole numbers.' if form.get('pixels') == 'own' else 'Unsupported picture choice.') from None
    if turn not in TURNS or isinstance(size, str) and size not in {'none', *export_size.SIZES}:
        raise ChoiceError('Unsupported picture choice.')
    least, most = export_size.SIDES
    if isinstance(size, tuple) and not all(not side or least <= side <= most for side in size):
        raise ChoiceError(f'The width and height must be between {least} and {most} pixels.')
    if box:
        x, y, width, height = box if len(box) == 4 and all(map(math.isfinite, box)) else (0, 0, 0, 0)
        if not (x >= 0 and y >= 0 and width >= SMALLEST_BOX and height >= SMALLEST_BOX and x + width <= 1.001 and y + height <= 1.001):
            raise ChoiceError('Draw the crop box again.')
        if files > 1 or not (form.get('resize') or '').startswith('crop_'):  # a place in one picture says nothing about the next one
            box = None
    return {'turn': turn, 'mirror': form.get('mirror') == 'true', 'box': box, 'size': None if size == 'none' else size}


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
    if output_format not in {COPY, *EXTENSIONS}:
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

    picture = read_picture(form, files)
    if larger:  # Upscale decides the size
        picture['size'] = None
    try:
        volume = int(form.get('volume') or 100)
    except ValueError:
        volume = -1
    if not 0 <= volume <= LOUDEST:
        raise ChoiceError('Effect slider values are out of range.')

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
    look, place = form.get('caption_look') or media_captions.FIRST_LOOK, form.get('caption_place') or 'bottom'
    if look not in media_captions.LOOKS or place not in media_captions.PLACES:
        raise ChoiceError('Unsupported caption style.')
    try:
        lines = media_captions.read(form['captions']) if form.get('captions') and files == 1 else None
    except (KeyError, TypeError, ValueError):
        raise ChoiceError('The captions could not be read. Get the words again.') from None
    return Choices(format=output_format, resize=form.get('resize'), compress=form.get('compress'), follow=ticked('autocrop'), who=who,
                   target_x=target_x if 0 <= target_x <= 1 else None, start=start, end=end, burn_subtitles=ticked('burn_subtitles'),
                   export_subtitles=ticked('export_subtitles') or translate_to != 'none', translate_to=translate_to,
                   look=look, place=place, lines=lines, lines_language=form.get('captions_language') or 'none',
                   larger=larger, upscale_method=method, effects=effects, mute=ticked('mute'), volume=volume, several=files > 1, **picture)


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


def _captions(path, cut, choices: Choices, work_dir, say: Say) -> list[dict]:
    """The captions of the part that is exported: those that were checked on the screen, or what is heard now."""
    if choices.lines is not None:
        lines, language = media_captions.within(choices.lines, choices.start, choices.end), choices.lines_language
    else:
        lines, language = media_captions.listen(path, cut, work_dir, say), 'none'
    return media_captions.translated(lines, choices.translate_to, say) if lines and choices.translate_to not in {'none', language} else lines


def export_file(path, choices: Choices, folder, stem: str, work_dir, say: Say = lambda text: None) -> str:
    """Export one file into ``folder`` as ``stem``; returns the finished file. The original is only read."""
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    info = export_size.inspect(path)
    if not {'width', 'audio_kbps'} & info.keys():
        raise RuntimeError(media_export.BROKEN)
    path, choices = export_size.one_picture(path, info, work_dir), choices.for_kind(info)
    if choices.format == COPY:
        return _copied(path, info, choices, folder, stem, work_dir, say)
    if choices.larger and choices.format in upscale_video.FORMATS:
        if info['picture'] or 'width' not in info or not info.get('seconds'):
            choices = replace(choices, larger=None)
    output_format, larger, extension = choices.format, choices.larger, EXTENSIONS[choices.format]
    finished = os.path.join(work_dir, f'{uuid.uuid4().hex}.{extension}')
    # A picture that is made larger is shaped into a PNG first, so nothing is lost on the way.
    sharper_video = bool(larger) and output_format in upscale_video.FORMATS
    encoded = os.path.join(work_dir, f'{uuid.uuid4().hex}.png') if larger and not sharper_video else finished
    if output_format in export_size.GROWTH:
        info[output_format] = export_size.sample(path, info, output_format)
    wanted = export_size.plan(info, output_format, choices.compress, resize=choices.resize, follow=choices.follow,
                              start=choices.start, end=choices.end, grain=choices.effects.get('film_grain', 0), larger=larger,
                              turn=choices.turn, box=choices.box, size=choices.size, mute=choices.mute, captions=choices.burn_subtitles)

    # The part is cut out while it is encoded, so the picture is encoded only once.
    trims = bool(choices.start) or choices.end is not None
    cut = media_export.part(choices.start, choices.end) if trims else []
    encoder = media_export.Encoder(work_dir, say)
    sound_only = output_format in SOUND_FORMATS
    filters: list[str] = []
    words: list[str] = []  # captions that are drawn after the picture was made larger
    subtitles = target = None
    fitted, video_kbps, audio_kbps = False, 0, 320
    read = [ffmpeg, '-y', *cut, '-i', path]
    silent = choices.mute and not sound_only
    heard = [] if silent else sound_filters(choices)

    if not sound_only:
        filters += shape_filters(path, info, choices, wanted, cut, encoder, work_dir, say)
        filters += creator_composition.video_fx_chain(choices.effects)
        if (choices.burn_subtitles or choices.export_subtitles) and not info['picture']:
            lines = _captions(path, cut, choices, work_dir, say)
            if lines and choices.export_subtitles:
                subtitles = os.path.join(work_dir, f'{uuid.uuid4().hex}.srt')
                with open(subtitles, 'w', encoding='utf-8') as file:
                    file.write(media_captions.srt(lines))
            if lines and choices.burn_subtitles:
                (words if sharper_video else filters).append(media_captions.drawn(lines, choices.look, choices.place, wanted['width'], wanted['height'], work_dir, say))
        if output_format in {'mp4', 'mp4_hevc', 'mov_prores', 'mov', 'mkv', 'avi', 'webm'}:
            filters.append('scale=trunc(iw/2)*2:trunc(ih/2)*2')
        target = wanted['target']
        fitted = bool(target) and output_format in export_size.GROWTH
        if target and not fitted:
            streams = {name: value for name, value in info.items() if name != 'audio_kbps'} if silent else info
            video_kbps, audio_kbps = export_size.rates(streams, wanted, target)
            if wanted.get('scale', 1) < 1:
                filters.append(export_size.scale_filter(wanted['scale']))

    if sharper_video:
        sound = ['-an'] if silent else sound_encoder(output_format, min(320, max(192, info.get('audio_kbps', 0))))
        sound += START_FIRST if extension in {'mp4', 'mov'} else []
        upscale_video.run(path, finished, fps=info['fps'], seconds=wanted['seconds'], cut=cut, filters=filters, after_filters=words,
                          encode=lambda: video_encoder(output_format, encoder), encoder=encoder,
                          sound=[*(['-af', ','.join(heard)] if heard else []), *sound], say=say)
        return saved_file(finished, folder, stem, extension, choices, subtitles)

    colours = f'{uuid.uuid4().hex}.png'
    if output_format == 'gif':
        # A GIF has only 256 colours, so it gets the ones its own pictures need.
        say('Choosing the colors...')
        filters.append(f'fps={export_size.GIF_FPS}')
        encoder.run(lambda: [*read, '-vf', ','.join([*filters, media_export.GIF_COLOURS]), '-frames:v', '1', colours])

    def build(value=None):
        """The FFmpeg command. ``value`` is the video kbit/s, or the scale of a GIF or JPG."""
        if sound_only:
            return [*read, *(['-af', ','.join(heard)] if heard else []), '-vn', *sound_encoder(output_format, 0, info), *(START_FIRST if extension == 'm4a' else []), encoded]
        chain = [*filters, export_size.scale_filter(value)] if fitted and value < 1 else filters
        full = [*read]
        if output_format == 'gif':
            full += ['-vf', f"{','.join(chain)}[pictures];movie={colours}[colours];[pictures][colours]{media_export.GIF_DRAWING}"]
        elif chain:
            full += ['-vf', ','.join(chain)]
        if heard and output_format not in {'gif', *PICTURE_FORMATS}:
            full += ['-af', ','.join(heard)]
        if output_format not in {'gif', *PICTURE_FORMATS}:
            many = ['-ac', '2'] if output_format == 'webm' and info.get('channels', 2) > 2 else []  # Opus takes few kinds of surround sound
            full += [*video_encoder(output_format, encoder, value), *sound_encoder(output_format, audio_kbps or 128), *many]
            if extension in {'mp4', 'mov'}:
                full += START_FIRST
        elif output_format == 'gif':
            full.append('-an')
        else:
            full += ['-frames:v', '1', *(export_size.STILLS.get(output_format, []) if not larger else [])]
        return [*full, *(['-an'] if silent else []), encoded]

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
    return saved_file(finished, folder, stem, extension, choices, subtitles)


# What a player needs to know comes first in the file, so a site can show it before it has all of it.
START_FIRST = ['-movflags', '+faststart']


def sound_filters(choices: Choices) -> list[str]:
    return [*creator_composition.audio_fx_chain(choices.effects), *_volume(choices.volume)]


def _volume(percent) -> list[str]:
    """Louder than the original can go past the loudest there is, so the peaks are held just below it."""
    return [] if percent == 100 else [f'volume={percent / 100}'] + (['alimiter=limit=0.97:level=false'] if percent > 100 else [])


def sound_encoder(output_format, kbps, info=None) -> list[str]:
    """The sound of a format. ``info`` is the original of a sound file, which keeps its depth in FLAC."""
    if output_format in {'mov_prores', 'wav'}:
        return ['-c:a', 'pcm_s16le']
    if output_format == 'flac':
        return ['-c:a', 'flac', *([] if info and info.get('sound', '').startswith(DEEP_SOUND) else ['-sample_fmt', 's16'])]
    if output_format in {'mp3', 'm4a'}:
        return ['-c:a', 'libmp3lame', '-b:a', '320k'] if output_format == 'mp3' else ['-c:a', 'aac', '-b:a', '256k']
    return ['-c:a', 'libopus', '-b:a', f'{min(kbps, 256)}k'] if output_format == 'webm' else ['-c:a', 'aac', '-b:a', f'{kbps}k']


def video_encoder(output_format, encoder, kbps=None) -> list[str]:
    """The picture of a video format, for this rate, or in the best quality without one."""
    if output_format == 'mov_prores':  # Apple ProRes 422 Studio Master (HQ)
        return ['-c:v', 'prores_ks', '-profile:v', '3']
    if output_format == 'webm':
        # Without the last three it takes several times as long, for a difference nobody sees.
        return ['-c:v', 'libvpx-vp9', *(['-b:v', f'{kbps:.0f}k'] if kbps else ['-crf', '24', '-b:v', '0']), '-pix_fmt', 'yuv420p',
                '-row-mt', '1', '-deadline', 'good', '-cpu-used', '4']
    if output_format == 'mp4_hevc':  # Apple and Windows players look for this tag
        return [*encoder.video('hevc', kbps), '-tag:v', 'hvc1', '-pix_fmt', 'yuv420p']
    return [*encoder.video('h264', kbps), '-pix_fmt', 'yuv420p']


def _copied(path, info, choices: Choices, folder, stem, work_dir, say: Say) -> str:
    """Cut the file without encoding it again. A video can only start at a full picture, so it starts at the last one before."""
    extension = os.path.splitext(path)[1].lower()
    if extension not in CAN_BE_COPIED:
        raise ChoiceError('Only videos and songs can be cut without encoding. Choose another format under File.')
    say('Cutting...')
    finished = os.path.join(work_dir, uuid.uuid4().hex + extension)
    cut = media_export.part(choices.start, choices.end) if choices.start or choices.end is not None else []
    streams = ['-map', '0:v?', *([] if choices.mute and 'width' in info else ['-map', '0:a?']), '-map', '0:s?']
    media_export.Encoder(work_dir, say).run(lambda: [
        imageio_ffmpeg.get_ffmpeg_exe(), '-y', *cut, '-i', path, *streams, '-dn', '-c', 'copy', '-avoid_negative_ts', 'make_zero',
        *(START_FIRST if extension in {'.mp4', '.m4v', '.mov', '.m4a'} else []), finished])
    return saved_file(finished, folder, stem, extension[1:], choices, None)


def early_start(path, saved, choices: Choices) -> str | None:
    """What to say when a cut without encoding starts noticeably before the chosen start."""
    if choices.format != COPY or not choices.start:
        return None
    before, after = export_size.inspect(path), export_size.inspect(saved)
    if 'width' not in before or not before.get('seconds') or not after.get('seconds'):
        return None
    early = after['seconds'] - (min(choices.end or before['seconds'], before['seconds']) - choices.start)
    return f'It starts {early:.1f} seconds before your start, at the nearest full picture.' if early > 0.3 else None


def saved_file(finished, folder, stem, extension, choices: Choices, subtitles) -> str:
    saved = saved_work.move_into(finished, folder, stem, f'.{extension}')
    if choices.export_subtitles and subtitles:
        # Subtitles sit next to the video they belong to.
        shutil.move(subtitles, os.path.splitext(saved)[0] + '_subtitles.srt')
    return saved


def shape_filters(path, info, choices: Choices, wanted, cut, encoder, work_dir, say: Say) -> list[str]:
    """The filters that give an HDR video normal colours and turn, cut and size the picture. A strip that is cut out of a wide video becomes as large as apps expect."""
    enlarge = [ENLARGE] if wanted.get('enlarged_from') and not wanted.get('larger') else []
    if wanted.get('resized'):
        size = f"{wanted['width']}:{wanted['height']}"
        both = isinstance(choices.size, tuple) and all(choices.size)  # then the edges that are too much are cut off
        enlarge = [f'scale={size}:force_original_aspect_ratio=increase:flags=lanczos', f'crop={size}', 'setsar=1'] if both \
            else [f'scale={size}:flags=lanczos', 'setsar=1']
    colours = [] if info['picture'] else hdr.steps(path, work_dir)
    turned = [*TURNS[choices.turn], *(['hflip'] if choices.mirror else [])]
    if choices.follow and not info['picture'] and 'width' in info:
        look_at = path
        if turned:  # both look at the same even size
            turned.append('crop=trunc(iw/2)*2:trunc(ih/2)*2')
        if cut or turned:  # Only for finding the face in this part; the export itself reads the original.
            if cut:
                say('Trimming clip...')
            look_at = os.path.join(work_dir, f'{uuid.uuid4().hex}_trimmed.mp4')
            # Graphics cards write no H.264 with 10 bits, which HDR videos have, and then the processor would do the whole export.
            encoder.run(lambda: [imageio_ffmpeg.get_ffmpeg_exe(), '-y', *cut, '-i', path, '-vf', ','.join([*turned, 'format=yuv420p']), '-an', *encoder.video('h264'), look_at])
        return [*colours, *turned, face_follow_filter(look_at, work_dir, say, choices.who, choices.target_x) or SHAPES['crop_9_16'], *enlarge]
    shape = _box(choices) if choices.box else SHAPES.get(choices.resize or 'none')
    return [*colours, *turned, *([shape] if shape else []), *enlarge]


def _box(choices: Choices) -> str:
    """The crop box as an FFmpeg filter, with the sums of ``export_size.boxed``."""
    x, y, width, height = choices.box
    wide, high = f'trunc(iw*{width:.5f}/2+0.1)*2', f'trunc(ih*{height:.5f}/2+0.1)*2'
    if choices.resize == 'crop_1_1':
        wide = high = f'min({wide}\\,{high})'
    return f'crop={wide}:{high}:min(iw*{x:.5f}\\,iw-ow):min(ih*{y:.5f}\\,ih-oh)'
