"""Media Tools: join several files into one, in the order they were chosen.

Each file is encoded once, to the same size, rate and settings, and the parts are then put one after another without
encoding them again. So a long list needs no more memory than one file. The sound waits uncompressed until the end,
because parts of compressed sound leave small gaps between them.
"""
from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path
import uuid

import imageio_ffmpeg

import creator_composition
import export_size
import media_export
import media_tools
from media_tools import ChoiceError, Choices, Say
import upscale_video

PICTURE_SECONDS = 3
FASTEST = 60                # pictures a second
HZ = 48000
VIDEO_FORMATS = ('mp4', 'mp4_hevc', 'mov_prores', 'mov', 'mkv', 'webm')


def join(files: list[tuple[str, str]], choices: Choices, folder, stem: str, work_dir, say: Say = lambda text: None) -> str:
    """Join ``[(name, path)]`` with the same choices for each; returns the finished file. The originals are only read."""
    output_format = choices.format
    sound_only = output_format in media_tools.SOUND_FORMATS
    if not sound_only and output_format not in VIDEO_FORMATS:
        raise ChoiceError('To join files, choose a video or sound format under File.')
    if not sound_only and (choices.burn_subtitles or choices.export_subtitles):
        raise ChoiceError('Join the files first, then add captions to the joined file.')
    choices = replace(choices, several=False, larger=None, box=None, start=None, end=None)
    parts = [(name, path, export_size.inspect(path)) for name, path in files]
    for name, _, info in parts:
        if not {'width', 'audio_kbps'} & info.keys():
            raise RuntimeError(f'{name}: {media_export.BROKEN}')
        if sound_only and 'audio_kbps' not in info:
            raise ChoiceError(f'"{name}" has no sound. Take it out, or choose a video format.')
        if not sound_only and 'width' not in info:
            raise ChoiceError(f'"{name}" has no picture. Take it out, or choose a sound format.')
        if info['picture'] or not info.get('seconds'):
            info['still'], info['seconds'] = True, PICTURE_SECONDS
    parts = [(name, export_size.one_picture(path, info, work_dir), info) for name, path, info in parts]

    encoder = media_export.Encoder(work_dir, say)
    silent = not sound_only and (choices.mute or not any('audio_kbps' in info for _, _, info in parts))
    if sound_only:
        made = [_part(number, len(parts), path, info, choices, None, encoder, work_dir, say, silent) for number, (_, path, info) in enumerate(parts, 1)]
    else:
        look = _look(parts, choices)
        while True:
            on_processor = encoder.processor_only
            made = [_part(number, len(parts), path, info, choices, look, encoder, work_dir, say, silent) for number, (_, path, info) in enumerate(parts, 1)]
            if encoder.processor_only == on_processor:
                break
            # The graphics card gave up on the way. Parts of two encoders don't fit together, so all come from the processor.
            for path in made:
                os.remove(path)

    last = f'[{len(parts)}/{len(parts)}] '
    say(last + f'Joining the files... {99}%')
    listed = Path(work_dir) / f'{uuid.uuid4().hex}.txt'
    listed.write_text(''.join(f"file '{Path(path).name}'\n" for path in made), encoding='ascii')
    extension = media_tools.EXTENSIONS[output_format]
    finished = os.path.join(work_dir, f'{uuid.uuid4().hex}.{extension}')
    kbps = min(320, max([128, *(info['audio_kbps'] for _, _, info in parts if 'audio_kbps' in info)]))
    sound = ['-an'] if silent else media_tools.sound_encoder(output_format, kbps)
    encoder.run(lambda: [imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-f', 'concat', '-i', listed.name, *(['-vn'] if sound_only else ['-c:v', 'copy']),
                         *(['-tag:v', 'hvc1'] if output_format == 'mp4_hevc' else []), *sound,
                         *(media_tools.START_FIRST if extension in {'mp4', 'mov', 'm4a'} else []), finished])
    for path in made:
        os.remove(path)
    return media_tools.saved_file(finished, folder, stem, extension, choices, None)


def _look(parts, choices: Choices) -> dict:
    """The size, rate and quality all parts share. The first file sets the size, and the smoothest one the rate."""
    plans = [export_size.plan(info, choices.format, choices.compress, resize=choices.resize, follow=choices.follow, turn=choices.turn, size=choices.size,
                              mute=choices.mute, grain=choices.effects.get('film_grain', 0)) for _, _, info in parts]
    rates = [info['fps'] for _, _, info in parts if not info.get('still')]
    known = [(export_size.rates(info, wanted, wanted['target'])[0], wanted['seconds']) for (_, _, info), wanted in zip(parts, plans) if wanted['target'] and not info.get('still')]
    size = plans[0]['width'] // 2 * 2, plans[0]['height'] // 2 * 2
    if not known:                                   # only pictures
        kbps = max(2000, size[0] * size[1] * 30 * 0.1 / 1000)
    elif export_size.SHARES[plans[0]['choice']] is None:
        kbps = max(rate for rate, _ in known)
        if any(info['picture'] for _, _, info in parts):  # a photo beside a very plain video needs more than that one, or it gets blotchy
            kbps = max(kbps, size[0] * size[1] * 30 * 0.03 / 1000)
    else:
        kbps = sum(rate * seconds for rate, seconds in known) / sum(seconds for _, seconds in known)
    return {'plans': plans, 'size': size, 'rate': upscale_video.exact_rate(min(FASTEST, max(rates, default=30))), 'kbps': kbps}


def _part(number, total, path, info, choices: Choices, look, encoder, work_dir, say: Say, silent) -> str:
    """One file as a part: every part has the same kind of streams, and picture and sound of the same length."""
    prefix = f'[{number}/{total}] '
    tell = lambda text: say(prefix + text)
    still, has_sound = info.get('still'), 'audio_kbps' in info
    seconds = info['seconds']
    read = ['-i', path]  # a picture is one frame, which tpad below holds: FFmpeg can loop a PNG or JPG by itself, but no AVIF or HEIC
    out: list[str] = []
    made = os.path.join(work_dir, f'part{uuid.uuid4().hex}.' + ('wav' if look is None else 'mkv' if choices.format == 'webm' else 'mov'))
    if look:
        rate, (width, height) = look['rate'], look['size']
        seconds = max(1, round(seconds * rate)) / rate
        filters = media_tools.shape_filters(path, info, choices, look['plans'][number - 1], [], encoder, work_dir, tell)
        filters += creator_composition.video_fx_chain(choices.effects)
        filters += [f'scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos', f'pad={width}:{height}:(ow-iw)/2:(oh-ih)/2',
                    'setsar=1', f'fps={rate}:start_time=0', 'tpad=stop_mode=clone:stop=-1',
                    # Players expect the HD colours from 720 lines on, but FFmpeg writes the older ones when it turns a picture into video.
                    *(['scale=out_color_matrix=bt709:out_range=tv'] if info['picture'] and height >= 720 else []), 'format=yuv422p10le' if choices.format == 'mov_prores' else 'format=yuv420p']
        out += ['-map', '0:v:0', '-vf', ','.join(filters)]
    if not silent:
        if not has_sound:
            read += ['-f', 'lavfi', '-i', f'anullsrc=r={HZ}:cl=stereo']
        heard = media_tools.sound_filters(choices) if has_sound else []
        out += ['-map', '0:a:0' if has_sound else '1:a:0', '-af', ','.join([*heard, f'aresample={HZ}:async=1:first_pts=0', *(['apad'] if look else [])]),
                '-ac', '2', '-ar', str(HZ), '-c:a', 'pcm_s16le']
    limit = ['-t', f'{float(seconds):.6f}'] if look else []

    def command():
        video = media_tools.video_encoder(choices.format, encoder, look['kbps']) if look else ['-vn']
        return [imageio_ffmpeg.get_ffmpeg_exe(), '-y', *read, *out, *video, *limit, made]
    tell('Encoding...')
    encoder.run(command, media_export.percent_of(float(seconds), lambda percent: tell(f'Encoding... {percent}%')))
    if still and not os.path.getsize(made):
        raise RuntimeError(media_export.BROKEN)
    return made
