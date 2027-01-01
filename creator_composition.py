"""Versioned local composition model and shared FFmpeg render specification.

All timeline values use seconds from output zero. Assets are immutable local
basenames. Caption edits remain in the enclosing project for backwards reading.
"""
import copy, html
import json
import math
import os
import re
import time
import sys
import colour_table
import crop_follow
import job_process as process
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

LANGUAGES = {'en':'English', 'fr':'French', 'ko':'Korean', 'el':'Greek', 'es':'Spanish',
             'de':'German', 'it':'Italian', 'pt':'Portuguese', 'ja':'Japanese',
             'zh':'Chinese', 'ar':'Arabic', 'hi':'Hindi', 'ru':'Russian', 'tr':'Turkish'}
MIXED = {'en-el':('en','el'), 'ko-el':('ko','el'), 'en-fr':('en','fr'), 'en-ko':('en','ko'), 'en-fr-ko':('en','fr','ko')}
SHAPES = {'portrait':(1080,1920), 'square':(1080,1080), 'landscape':(1920,1080), 'tall':(1080,1440), 'classic':(1440,1080)}


def frame_size(settings) -> tuple[int, int]:
    """Width and height of the finished video. The 'original' shape is the shape of the project's own video (``own_size``)."""
    if settings['shape'] == 'original':
        return tuple(settings.get('own_size') or SHAPES['portrait'])
    return SHAPES[settings['shape']]


def fitting_size(width, height) -> list[int]:
    """A video's own shape as a frame: even numbers, the short side 1080 pixels unless the long side would pass 1920."""
    scale = min(1080 / min(width, height), 1920 / max(width, height))
    return [max(240, round(side * scale / 2) * 2) for side in (width, height)]


IMAGES = {'.png','.jpg','.jpeg','.webp'}
VIDEOS = {'.mp4','.mov','.mkv','.webm','.avi','.m4v'}
AUDIO = {'.mp3','.wav','.m4a','.flac','.ogg'}
MOST_CLIPS = 100
VISUALIZER_STYLES = {'waveform', 'spectrum', 'mirror', 'pulse'}
VISUALIZER_POSITIONS = {'bottom', 'center', 'top'}
RENDER_QUALITIES = {
    'draft': dict(preset='veryfast', crf='24', audio_bitrate='160k', max_side=720, fps=0),
    'standard': dict(preset='fast', crf='18', audio_bitrate='256k', max_side=0, fps=0),
    'high': dict(preset='medium', crf='15', audio_bitrate='320k', max_side=0, fps=0),
    '60fps': dict(preset='fast', crf='17', audio_bitrate='320k', max_side=0, fps=60),
    '4k': dict(preset='medium', crf='15', audio_bitrate='320k', max_side=2160, fps=0),
}
VIDEO_FILTERS = {
    'none': '',
    'bw': 'hue=s=0',
    'sepia': 'colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131',
    'vintage': 'curves=vintage,vignette=PI/4',
    'cyberpunk': 'eq=contrast=1.25:saturation=1.6,colorbalance=rs=-0.15:gs=-0.05:bs=0.25:rh=0.2:gh=-0.1:bh=0.25',
    'warm': 'colorbalance=rs=0.12:gs=0.04:bs=-0.12:rm=0.1:gm=0.03:bm=-0.1,eq=saturation=1.15',
    'cool': 'colorbalance=rs=-0.12:gs=0.02:bs=0.16:rm=-0.08:gm=0.02:bm=0.12,eq=contrast=1.08',
    'dramatic': 'eq=contrast=1.35:brightness=-0.04:saturation=0.85,vignette=PI/4',
    'dreamy': 'gblur=sigma=1.2,eq=brightness=0.06:contrast=0.95:saturation=1.2',
    'beauty': 'gblur=sigma=2.0:steps=2,eq=contrast=1.08:saturation=1.14:brightness=0.04',
    'vhs': 'rgbashift=rh=-3:bh=3,eq=contrast=1.16:saturation=1.12:brightness=-0.02,noise=alls=15:allf=t+u',
    'teal_orange': 'colorbalance=rs=-0.12:gs=0.03:bs=0.22:rm=0.15:gm=0.05:bm=-0.12:rh=0.2:gh=0.06:bh=-0.16,eq=contrast=1.2:saturation=1.25',
    'vaporwave': 'colorbalance=rs=0.2:gs=-0.1:bs=0.25:rh=0.25:gh=-0.05:bh=0.3,eq=contrast=1.25:saturation=1.65',
    'bling': 'eq=contrast=1.25:brightness=0.05:saturation=1.35,unsharp=5:5:1.2:5:5:0.0',
    'fisheye': 'lenscorrection=cx=0.5:cy=0.5:k1=-0.22:k2=-0.22',
    'noir': 'colorbalance=rs=-0.1:gs=-0.1:bs=0.05,eq=contrast=1.4:saturation=0.5:brightness=-0.04',
}
CAPTION_ANIMATIONS = {'none', 'fade', 'pop', 'pop_in', 'slide_up', 'typewriter', 'zoom_in', 'bounce', 'blur_in'}
SEQUENCE_TRANSITIONS = {'none', 'fade', 'dissolve', 'fadeblack', 'fadewhite', 'slideleft', 'slideright', 'circlecrop', 'wipeleft', 'wiperight'}
AUDIO_EFFECTS = {
    'none': '',
    'echo': 'aecho=0.8:0.88:220:0.4',
    'concert_hall': 'aecho=0.8:0.9:500|1000:0.3|0.2',
    'studio_vocal': 'highpass=f=80,afftdn=nf=-22,acompressor=threshold=-16dB:ratio=3:makeup=2,equalizer=f=4500:t=q:w=1.2:g=3,aecho=0.8:0.88:90:0.18',
    'lofi_radio': 'highpass=f=400,lowpass=f=3200,acompressor=threshold=-15dB:ratio=4,afftdn=nf=-20',
    'bass_boost': 'bass=g=8:f=110:w=0.6,acompressor=threshold=-14dB:ratio=2',
    'chorus': 'chorus=0.7:0.9:55:0.4:0.25:2',
    'slowed_reverb': 'aresample=44100,asetrate=38808,aresample=44100,atempo=1.13636,aecho=0.8:0.88:350|700:0.35|0.25',
    'nightcore': 'aresample=44100,asetrate=50715,aresample=44100,atempo=0.86957',
    'vocal_remover': 'stereotools=mlev=0.015625',
}
MOST_VOLUME_POINTS = 40
# The effects that the caption style holds too. What the style says is what the export uses.
STYLE_EFFECTS = ('video_filter', 'vignette', 'film_grain', 'sharpen', 'chromatic', 'noise_cancel', 'voice_isolation', 'audio_effect')
DEFAULTS = dict(shape='portrait', color='#141526', fit='fill', x=50, y=50,
                blur=0, dim=0, overlay='#000000', opacity=0, zoom=0,
                brightness=0, contrast=1, saturation=1, background_speed=1,
                video_filter='none', vignette=False, film_grain=0, sharpen=0, chromatic=0,
                transition_in=0, transition_out=0, keyframe_end_x=50, keyframe_end_y=50,
                start=0, end=0, offset=0, volume=1, fade_in=0, fade_out=0,
                noise_cancel=False, voice_isolation=False, audio_effect='none',
                background_volume=0, ducking=False, loop=True, background_start=0, background_duration=0,
                music_volume=0.35, music_start=0, music_duration=0, music_offset=0, music_loop=True,
                music_fade_in=0, music_fade_out=0, music_ducking=True,
                music_audio_effect='none', music_noise_cancel=False, music_voice_isolation=False,  # effects of the added music alone
                visualizer=False, visualizer_style='waveform', visualizer_position='bottom',
                visualizer_height=20, visualizer_sensitivity=1, visualizer_color='#bba6ff',
                sequence=[], sequence_transition='none', sequence_transition_duration=0.5,
                sound=[],  # the pieces of a main sound that was cut together from several places of its file (main_sound)
                follow='',  # whose face the crop follows, as the text that crop_follow.py reads
                grade='',  # further colour changes, as the text that colour_table.py reads
                volume_line='',  # how loud the main sound is from moment to moment, as the text that volume_points reads
                rest='last')  # what fills the time after the last clip when clips do not repeat: the last clip, or the plain 'color'


def video_fx_chain(cfg: dict) -> list[str]:
    """Return FFmpeg video filter expressions for CapCut-style color filters and visual FX."""
    chain: list[str] = []
    preset = VIDEO_FILTERS.get(str(cfg.get('video_filter') or 'none'), '')
    if preset:
        chain.append(preset)
    sharpen = float(cfg.get('sharpen') or 0)
    if sharpen > 0:
        chain.append(f'unsharp=5:5:{sharpen:.2f}:5:5:0.0')
    chromatic = int(round(float(cfg.get('chromatic') or 0)))
    if chromatic > 0:
        chain.append(f'rgbashift=rh=-{chromatic}:bh={chromatic}')
    grain = int(round(float(cfg.get('film_grain') or 0)))
    if grain > 0:
        chain.append(f'noise=alls={grain}:allf=t+u')
    if cfg.get('vignette'):
        chain.append('vignette=PI/4')
    return chain


def audio_fx_chain(cfg: dict) -> list[str]:
    """Return FFmpeg audio filter expressions for noise cancellation, voice isolation, and audio FX."""
    chain: list[str] = []
    if cfg.get('voice_isolation'):
        chain.append('highpass=f=100,lowpass=f=7500,afftdn=nf=-25,equalizer=f=3000:t=q:w=1:g=4,acompressor=threshold=-18dB:ratio=3:makeup=2')
    elif cfg.get('noise_cancel'):
        chain.append('afftdn=nf=-25')
    fx = AUDIO_EFFECTS.get(str(cfg.get('audio_effect') or 'none'), '')
    if fx:
        chain.append(fx)
    return chain


def finite(value, low, high):
    value = float(value)
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'Composition value must be between {low} and {high}.')
    return value


def local_asset(folder, asset):
    name = asset['file']
    if not isinstance(name, str) or Path(name).name != name or '/' in name or '\\' in name:
        raise ValueError('Invalid media asset path.')
    path = folder / name
    if path.resolve().parent != folder.resolve():
        raise ValueError('Media must stay inside its project.')
    return path


def migrate(project, folder):
    """Derive a new schema without changing the old render or original assets."""
    if 'studio' in project:
        if project['studio'].get('version') != 1:
            raise ValueError('This project needs a newer Creator Studio version.')
        studio = project['studio']
        studio['settings'] = {**DEFAULTS, **studio.get('settings', {})}
        # A project saved by an earlier version does not say yet how its clips are cut, and its very first change needs to know.
        studio.pop('as_linked', None)
        if 'audio' in studio.get('assets', {}):
            try:
                linked = as_linked(studio['settings'], studio['assets'], *timeline(studio['settings'], studio['assets']))
            except ValueError:
                linked = None  # its clips cannot be laid out; the first change says why
            if linked:
                studio['as_linked'] = linked
        return studio
    duration = project['duration']
    old = project.get('composition', {})
    song = next((p for p in sorted(folder.glob('song.*')) if p.suffix.lower() in AUDIO), None)
    bg = next((p for p in sorted(folder.glob('background.*')) if p.suffix.lower() in IMAGES | VIDEOS), None)
    assets = {}
    settings = {**DEFAULTS, **old, 'end':duration}
    settings['shape'] = old.get('shape', 'portrait' if project['height'] > project['width'] else 'square' if project['height'] == project['width'] else 'landscape')
    if song:
        assets['audio'] = dict(file=song.name, kind='audio', duration=duration)
        if bg:
            assets['background'] = dict(file=bg.name, kind='image' if bg.suffix.lower() in IMAGES else 'video')
            if isinstance(old.get('provenance'), dict):
                assets['background']['provenance'] = copy.deepcopy(old['provenance'])
    else:
        # Legacy uploaded videos retain their video/audio as independent track references.
        assets['audio'] = dict(file=project['source'], kind='video', duration=duration)
        assets['background'] = dict(file=project['source'], kind='video')
        settings['loop'] = False
    return schema(assets, settings, project['style'])


def clip_extras(item) -> dict:
    """A clip's own volume, speaker switch, matched colours and framing. They are only there when they were changed, so older projects stay as they are."""
    volume, muted = finite(item.get('volume', 1), 0, 1), item.get('muted', False)
    if type(muted) is not bool:
        raise ValueError('Invalid clip sequence entry.')
    match = {'match': colour_table.checked_match(item['match'])} if item.get('match') else {}
    better = {'better': checked_better(item['better'])} if item.get('better') else {}
    frame = {'frame': checked_frame(item['frame'])} if item.get('frame') else {}
    return {**({'volume': volume} if volume != 1 else {}), **({'muted': True} if muted else {}), **match, **better, **frame}


LARGEST_FRAMING = 4  # times as large as the picture fits by itself


def checked_frame(frame) -> dict:
    """A clip's own framing: how large its picture is, and which part of it is seen, in % of what is too much on each side.

    With ``to`` it is another one at the clip's end, and the clip glides there, evenly or ``soft`` at both ends. ``span`` is the part of
    that way which the clip goes, after it was split.
    """
    def one(part):
        if not isinstance(part, dict):
            raise ValueError('Invalid clip sequence entry.')
        return {key: round(finite(part.get(key, usual), low, high), 4) for key, usual, low, high in (('size', 1, 1, LARGEST_FRAMING), ('x', 50, 0, 100), ('y', 50, 0, 100))}
    clean = one(frame)
    if frame.get('to'):
        clean['to'] = one(frame['to'])
        if frame.get('ease') not in (None, 'even', 'soft'):
            raise ValueError('Invalid clip sequence entry.')
        clean['ease'] = frame.get('ease') or 'even'
        if frame.get('span'):
            if not isinstance(frame['span'], list) or len(frame['span']) != 2:
                raise ValueError('Invalid clip sequence entry.')
            clean['span'] = [round(finite(end, 0, 1), 5) for end in frame['span']]
    return clean


def framing(frame, share):
    """The size and place of a clip's picture when ``share`` of the clip is over, as (size, x, y). captions_player.js does the same sum."""
    if not frame.get('to'):
        return frame['size'], frame['x'], frame['y']
    begin, end = frame.get('span') or (0, 1)
    done = begin + (end - begin) * np.clip(share, 0, 1)
    if frame.get('ease') == 'soft':
        done = done * done * (3 - 2 * done)
    return tuple(frame[key] + (frame['to'][key] - frame[key]) * done for key in ('size', 'x', 'y'))


def checked_wishes(wanted) -> dict:
    """What is to be better about a clip (clip_fixes.py): only what was asked for."""
    if not isinstance(wanted, dict):
        raise ValueError('Invalid clip sequence entry.')
    clean = {}
    for key, allowed in (('steady', ('normal', 'strong')), ('noise', ('light', 'strong')), ('flicker', (True,))):
        if wanted.get(key):
            if wanted[key] not in allowed:
                raise ValueError('Invalid clip sequence entry.')
            clean[key] = wanted[key]
    return clean


def checked_better(better) -> dict:
    """A clip's better copy: its file, which part of the clip it holds, and what is better in it."""
    clean = checked_wishes(better)
    if not re.fullmatch(r'better_[0-9a-f]{16}\.mp4', str(better.get('file'))):
        raise ValueError('Invalid clip sequence entry.')
    if better.get('smooth'):
        clean['smooth'] = int(finite(better['smooth'], 2, 8))
    if better.get('view'):
        if not re.fullmatch(r'clipview_[0-9a-f]{12}\.mp4', str(better['view'])):
            raise ValueError('Invalid clip sequence entry.')
        clean['view'] = better['view']
    return {**clean, 'file': better['file'], 'begin': finite(better.get('begin'), 0, 7200), 'length': finite(better.get('length'), 0.01, 7200)}


def better_copy(clip, asset, repeats=False):
    """A clip's better copy, when it holds everything that the clip shows. A clip that was made longer since then shows its own pictures again.

    The editor does the same in captions_player.js.
    """
    better, length = clip.get('better'), asset.get('length') or 0
    if not better or asset.get('kind') != 'video':
        return None
    first, end = clip.get('source_start', 0), better['begin'] + better['length']
    last = first + clip['duration'] * (clip.get('speed') or 1)
    whole = bool(length) and end >= length - 0.1 and (better['begin'] == 0 or not repeats)
    return better if first >= better['begin'] - 0.001 and (last <= end + 0.02 or whole) else None


def validate_sequence(seq) -> list[dict]:
    if not seq:
        return []
    if not isinstance(seq, list) or len(seq) > MOST_CLIPS:
        raise ValueError(f'A video can have up to {MOST_CLIPS} clips.')
    cleaned = []
    for item in seq:
        if not isinstance(item, dict):
            raise ValueError('Invalid clip sequence entry.')
        asset = str(item.get('asset') or '').strip()
        if not re.fullmatch(r'(background|clip_[a-zA-Z0-9_]+)', asset):
            raise ValueError('Invalid clip asset reference.')
        dur = finite(item.get('duration', 0), 0, 1200)
        speed = finite(item.get('speed', 1.0), 0.25, 4.0)
        name = re.sub(r'[\r\n\t]+', ' ', str(item.get('name') or asset)).strip()[:120]
        source_start = finite(item.get('source_start', 0), 0, 7200)
        linked = item.get('linked', False)
        if type(linked) is not bool:
            raise ValueError('Invalid clip sequence entry.')
        cleaned.append(dict(asset=asset, name=name, duration=dur, speed=speed, source_start=source_start, **clip_extras(item), **({'linked': True} if linked else {})))
    return cleaned


def validate_sound(pieces) -> list[dict]:
    """The checked pieces of a main sound that was cut together: when each starts and how long it plays, from which second of the file, how fast."""
    if not isinstance(pieces, list) or len(pieces) > MOST_CLIPS:
        raise ValueError('Invalid main sound.')
    clean, until = [], 0.0
    for piece in pieces:
        if not isinstance(piece, dict):
            raise ValueError('Invalid main sound.')
        piece = dict(start=finite(piece.get('start'), 0, 1200), duration=finite(piece.get('duration'), 0.01, 1200),
                     source_start=finite(piece.get('source_start'), 0, 7200), speed=finite(piece.get('speed', 1), 0.25, 4.0))
        if piece['start'] < until - 0.002:
            raise ValueError('Invalid main sound.')
        until = piece['start'] + piece['duration']
        clean.append(piece)
    return clean


def volume_points(text) -> list[list[int]]:
    """The checked points of ``volume_line``: milliseconds of the main sound's own file, and how loud it is there in percent."""
    try:
        points = json.loads(text) if text and isinstance(text, str) and len(text) < 4000 else []
    except ValueError:
        points = None
    if not isinstance(points, list) or len(points) > MOST_VOLUME_POINTS:
        raise ValueError('Invalid volume line.')
    before = -1
    for point in points:
        if not isinstance(point, list) or len(point) != 2 or any(type(value) is not int for value in point) or not before < point[0] <= 7200000 or not 0 <= point[1] <= 200:
            raise ValueError('Invalid volume line.')
        before = point[0]
    return points


def is_linked(item, assets) -> bool:
    """Whether a clip takes its own sound with it: a clip of your own video, whose sound is the main sound."""
    return bool(item.get('linked')) and (assets.get(item['asset']) or {}).get('file') == assets['audio']['file']


def schedule_linked(seq, assets) -> list[dict]:
    """The clips one after another, each at its own length. The video is as long as all of them together."""
    segments, t = [], 0.0
    for item in seq:
        asset = assets.get(item['asset'])
        if not asset or asset.get('kind') not in {'video', 'image'}:
            continue
        duration = float(item.get('duration') or 0)
        if duration < 0.05:
            raise ValueError('Each clip must be at least 0.05 seconds long.')
        segments.append(dict(asset=item['asset'], name=str(item.get('name') or asset.get('name') or asset['file'])[:120], start=round(t, 3),
                             duration=round(duration, 3), speed=finite(item.get('speed', 1.0), 0.25, 4.0),
                             source_start=finite(item.get('source_start', 0), 0, 7200), **clip_extras(item),
                             **({'linked': True} if is_linked(item, assets) else {})))
        t = round(t + segments[-1]['duration'], 3)
    if t > 1200:
        raise ValueError('The video can be up to 20 minutes long. Shorten or delete some clips.')
    return segments


def schedule_sequence(seq: list, assets: dict, total_duration: float, loop: bool = True, stretch: bool = True) -> list[dict]:
    """The clips laid out in time. When they end before the video does, the last one is stretched, unless ``stretch`` is False."""
    valid = [item for item in (seq or []) if isinstance(item, dict) and item.get('asset') in assets and assets[item['asset']].get('kind') in {'video', 'image'}]
    if not valid or (len(valid) == 1 and float(valid[0].get('duration') or 0) <= 0):
        if len(valid) == 1:
            a_key = valid[0]['asset']
            spd = finite(valid[0].get('speed', 1.0), 0.25, 4.0)
            return [dict(asset=a_key, name=str(valid[0].get('name') or assets[a_key]['file'])[:120], start=0.0, duration=round(total_duration, 3), speed=spd, source_start=finite(valid[0].get('source_start', 0), 0, 7200), **clip_extras(valid[0]))]
        return []
    fixed_sum = sum(float(item['duration']) for item in valid if float(item.get('duration') or 0) > 0)
    auto_count = sum(1 for item in valid if float(item.get('duration') or 0) <= 0)
    if auto_count > 0:
        auto_dur = max(0.2, (total_duration - fixed_sum) / auto_count) if total_duration > fixed_sum else max(0.2, total_duration / len(valid))
    else:
        auto_dur = 5.0
    base = [(item, float(item['duration']) if float(item.get('duration') or 0) > 0 else auto_dur) for item in valid]
    if any(not math.isfinite(d) or d < 0.05 for _, d in base):
        raise ValueError('Each clip duration must be at least 0.05 seconds, or 0 for automatic timing.')
    segments: list[dict] = []
    t = 0.0
    while t < total_duration - 0.05:
        for item, b_dur in base:
            if t >= total_duration - 0.05:
                break
            if len(segments) >= 600:
                raise ValueError('This sequence needs more than 600 cuts. Increase clip durations or shorten the song range.')
            seg_d = min(b_dur, total_duration - t)
            if seg_d < 0.05:
                break
            a_key = item['asset']
            spd = finite(item.get('speed', 1.0), 0.25, 4.0)
            segments.append(dict(
                asset=a_key,
                name=str(item.get('name') or assets[a_key].get('name') or assets[a_key]['file'])[:120],
                start=round(t, 3),
                duration=round(seg_d, 3),
                speed=spd,
                source_start=finite(item.get('source_start', 0), 0, 7200),
                **clip_extras(item)
            ))
            t += seg_d
        if not loop or auto_count > 0:
            break
    if stretch and segments and t < total_duration - 0.05:
        segments[-1]['duration'] = round(segments[-1]['duration'] + (total_duration - t), 3)
    return segments


def frozen_end(segments, assets, settings, total):
    """How many seconds the video would stand still at its end because "Skip first" took that much of its last clip.

    The video ends that much earlier, when the clip's own sound is the main sound: a song under other clips always keeps its
    length. A clip that repeats never stands still, and one that is too short even without the skip
    is left as it is. A clip whose length is not known, as in a project from before this rule, counts as long enough.
    """
    background = assets.get('background') or {}
    last = segments[-1] if segments else dict(asset='background', duration=total, source_start=settings['background_start'], speed=settings['background_speed'])
    asset = assets.get(last['asset']) or background
    length, skipped = asset.get('length'), last.get('source_start') or 0
    if asset.get('file') != assets['audio']['file'] or settings['loop'] or asset.get('kind') != 'video' or not length or not skipped or (not segments and settings['background_duration']):
        return 0
    if skipped > length - 0.1:
        raise ValueError('"Skip first" skips the whole clip. Choose a smaller number.')
    speed = float(last.get('speed') or 1)
    shown = last['duration'] * speed  # in seconds of the clip
    frozen = (max(0.0, shown - (length - skipped)) - max(0.0, shown - length)) / speed
    return round(min(frozen, last['duration'] - 0.1), 3) if frozen >= 0.05 else 0


def leaves_open(settings):
    """Whether the time after the last clip stays open, in the plain colour, as when clips are put on a song one by one."""
    return not settings['loop'] and settings.get('rest') == 'color'


def timeline(settings, assets):
    """The clips of the main video laid out in time, how long the video is, and how much was taken off its end (``frozen_end``).

    There are two ways to lay clips out. When clips of your own video take their sound with them (``is_linked``), the clips make
    the video: they follow each other at their own lengths, and cutting one cuts the sound. Otherwise the main sound makes the
    video, as a song does, and the clips fill its time.
    """
    if any(is_linked(item, assets) for item in settings.get('sequence') or []):
        segments = schedule_linked(settings['sequence'], assets)
        return segments, round(sum(segment['duration'] for segment in segments), 3), 0
    if settings.get('sound'):
        total = round(max(piece['start'] + piece['duration'] for piece in settings['sound']), 3)
    else:
        total = settings['end'] - settings['start'] + settings['offset']
    segments = schedule_sequence(settings.get('sequence') or [], assets, total, loop=settings['loop'],
                                 stretch=not leaves_open(settings))
    cut = frozen_end(segments, assets, settings, total)
    if cut and segments:
        segments[-1]['duration'] = round(segments[-1]['duration'] - cut, 3)
    return segments, total - cut, cut


def main_sound(settings, segments, cut=0):
    """The pieces of the main sound in time. A whole song, or your own video before it is cut, is one piece."""
    linked = [segment for segment in segments if segment.get('linked')]
    if not linked:
        return settings.get('sound') or [dict(start=settings['offset'], duration=settings['end'] - settings['start'] - cut,
                                              source_start=settings['start'], speed=1.0)]
    pieces = []
    for segment in linked:
        piece = dict(start=segment['start'], duration=segment['duration'], source_start=segment['source_start'], speed=segment['speed'])
        before = pieces[-1] if pieces else None
        if (before and before['speed'] == piece['speed'] and abs(before['start'] + before['duration'] - piece['start']) < 0.002
                and abs(before['source_start'] + before['duration'] * before['speed'] - piece['source_start']) < 0.002):
            before['duration'] = round(before['duration'] + piece['duration'], 3)  # a clip that was only split sounds as one
        else:
            pieces.append(piece)
    return pieces


def as_linked(settings, assets, segments, length, cut):
    """The clips as they are when their sound goes with them, or None when their sound does not run in step with them.

    The page uses this at the first change of a clip. Nothing looks or sounds different by it alone.
    """
    if settings.get('sound') or settings['offset'] or any(segment.get('linked') for segment in segments):
        return None
    if not segments:
        if 'background' not in assets or settings['background_duration'] or abs(settings['background_speed'] - 1) > 1e-4:
            return None
        segments = [dict(asset='background', name='', start=0.0, duration=length, speed=1.0, source_start=settings['background_start'])]
    elif len(segments) != len(settings['sequence']) or leaves_open(settings) and sum(segment['duration'] for segment in segments) < length - 0.05:
        return None
    for segment in segments:
        in_step = abs(segment['source_start'] - settings['start'] - segment['start']) < 0.05 and abs(segment['speed'] - 1) < 1e-4
        if not in_step or not is_linked({**segment, 'linked': True}, assets):
            return None
    return [dict(asset=segment['asset'], name=segment['name'] or assets[segment['asset']].get('name') or '', duration=round(segment['duration'], 3), speed=1.0,
                 source_start=round(segment['source_start'], 3), **clip_extras(segment), linked=True) for segment in segments]


def keep_sound(old_studio, settings):
    """When the last clip that carried its sound is gone, the main sound stays as it was heard. Changes ``settings``."""
    old = {**DEFAULTS, **old_studio['settings']}
    segments, _, cut = timeline(old, old_studio['assets'])
    pieces = main_sound(old, segments, cut)
    if len(pieces) == 1 and pieces[0]['speed'] == 1 and pieces[0]['start'] <= 120:
        piece = pieces[0]
        settings.update(sound=[], start=piece['source_start'], end=round(piece['source_start'] + piece['duration'], 3), offset=piece['start'])
    else:
        settings['sound'] = pieces


def schema(assets, settings, style):
    s = {**DEFAULTS, **settings}
    seq_segments, length, cut = timeline(s, assets)
    tf = {k: s[k] for k in ('fit','x','y','blur','dim','overlay','opacity','zoom',
                            'brightness','contrast','saturation','transition_in','transition_out',
                            'keyframe_end_x','keyframe_end_y')}
    if seq_segments:
        bg_clips = [dict(asset=seg['asset'], name=seg['name'], start=seg['start'], duration=seg['duration'],
                         source_offset=seg.get('source_start', 0), speed=seg.get('speed', s['background_speed']), transform=tf,
                         **{key: seg[key] for key in ('volume', 'muted', 'match', 'better', 'frame', 'linked') if key in seg}) for seg in seq_segments]
    else:
        bg_clips = [dict(asset='background', start=0, duration=length,
                         source_offset=s['background_start'], speed=s['background_speed'], transform=tf)]
    audio_clips = [dict(asset='audio', start=piece['start'], duration=piece['duration'], source_offset=piece['source_start'], ducking=s['ducking'],
                        **({'speed': piece['speed']} if piece['speed'] != 1 else {})) for piece in main_sound(s, seq_segments, cut)]
    if 'music' in assets:
        m_offset = float(s.get('music_offset') or 0)
        m_dur = float(s.get('music_duration') or 0)
        if m_dur <= 0:
            m_dur = max(0.0, round(length - m_offset, 3))
        audio_clips.append(dict(
            asset='music',
            name=assets['music'].get('name') or assets['music']['file'],
            start=m_offset,
            duration=m_dur,
            source_offset=float(s.get('music_start') or 0),
            volume=float(s.get('music_volume', 0.35)),
            loop=bool(s.get('music_loop', True)),
            ducking=bool(s.get('music_ducking', True)),
        ))
    tracks = [
        dict(kind='background', clips=bg_clips),
        dict(kind='audio', clips=audio_clips),
        dict(kind='captions', cue_source='cues', style=copy.deepcopy(style)),
    ]
    linked = as_linked(s, assets, seq_segments, length, cut)
    # ``cut``: what was taken off the end; the editor needs it to lay the clips out the same way.
    return dict(version=1, timebase='seconds', assets=copy.deepcopy(assets), settings=copy.deepcopy(s), tracks=tracks,
                **({'cut': cut} if cut else {}), **({'as_linked': linked} if linked else {}))


def validate(settings, source_duration):
    s = {**DEFAULTS, **{k:v for k,v in settings.items() if k in DEFAULTS}}
    s['sequence'] = validate_sequence(settings.get('sequence', []))
    s['sound'] = validate_sound(s['sound'])
    s['volume_line'] = json.dumps(volume_points(s['volume_line']), separators=(',', ':')) if s['volume_line'] else ''
    s['grade'] = colour_table.text_of(colour_table.parse(s['grade']))
    s['follow'] = crop_follow.text_of(crop_follow.parse(s['follow']))
    if s['rest'] not in {'last', 'color'}:
        raise ValueError('Choose what follows the last clip.')
    if s['shape'] not in {*SHAPES, 'original'} or s['fit'] not in {'fit','fill','blur'}:
        raise ValueError('Choose a supported canvas format and fit mode.')
    if s['shape'] == 'original' and settings.get('own_size'):
        size = settings['own_size']
        if not isinstance(size, list) or len(size) != 2 or any(type(side) is not int or side % 2 or not 240 <= side <= 1920 for side in size):
            raise ValueError('Choose a supported canvas format and fit mode.')
        s['own_size'] = size
    if s['visualizer_style'] not in VISUALIZER_STYLES or s['visualizer_position'] not in VISUALIZER_POSITIONS:
        raise ValueError('Choose a supported visualizer style and position.')
    if s['video_filter'] not in VIDEO_FILTERS or s['audio_effect'] not in AUDIO_EFFECTS or s['music_audio_effect'] not in AUDIO_EFFECTS:
        raise ValueError('Choose a supported video filter and audio effect.')
    if s.get('sequence_transition', 'none') not in SEQUENCE_TRANSITIONS:
        raise ValueError('Choose a supported clip transition.')
    s['sequence_transition_duration'] = finite(s.get('sequence_transition_duration') or 0.5, 0.1, 2.0)
    for key in ('color','overlay','visualizer_color'):
        if not re.fullmatch('#[0-9a-fA-F]{6}', str(s[key])):
            raise ValueError('Choose a valid composition color.')
    bounds = dict(x=(0,100),y=(0,100),blur=(0,30),dim=(0,1),opacity=(0,1),zoom=(0,.2),
                  brightness=(-.5,.5),contrast=(.5,2),saturation=(0,3),background_speed=(.25,2),
                  film_grain=(0,30),sharpen=(0,2),chromatic=(0,10),
                  transition_in=(0,10),transition_out=(0,10),keyframe_end_x=(0,100),keyframe_end_y=(0,100),
                  start=(0,source_duration),end=(0,source_duration),offset=(0,120),volume=(0,2),
                  fade_in=(0,60),fade_out=(0,60),background_volume=(0,2),
                  background_start=(0,7200),background_duration=(0,7200),
                  music_volume=(0,2),music_start=(0,7200),music_duration=(0,7200),
                  music_offset=(0,1200),music_fade_in=(0,60),music_fade_out=(0,60),
                  visualizer_height=(10,40),visualizer_sensitivity=(.5,3))
    for key, (lo,hi) in bounds.items(): s[key] = finite(s[key],lo,hi)
    length = s['end']-s['start']
    if length < .1 or length+s['offset'] > 1200:
        raise ValueError('Choose a song range of at least 0.1 seconds and an output up to 20 minutes.')
    if s['sound'] or any(clip.get('linked') for clip in s['sequence']):
        # The clips, or the pieces, say how long the sound is, whatever the range says. The fades get shorter with them.
        length = sum(piece['duration'] for piece in s['sound'] or s['sequence'])
        s['fade_in'], s['fade_out'] = min(s['fade_in'], length), min(s['fade_out'], length)
    if max(s['fade_in'],s['fade_out']) > length:
        raise ValueError('Audio fades must fit inside the selected song range.')
    for key in ('loop','visualizer','ducking','music_loop','music_ducking','music_noise_cancel','music_voice_isolation','vignette','noise_cancel','voice_isolation'):
        if type(s[key]) is not bool: raise ValueError('Invalid composition checkbox value.')
    return s


def shift_cues(cues, delta, duration, speed=1.0):
    """Keep lyrics attached to the same source audio; trim edge cues and re-evaluate on speed changes."""
    speed = finite(speed, .25, 4.0)
    result = []
    for original in cues:
        c = copy.deepcopy(original)
        a = (c['start'] * (1.0 / speed)) + delta
        b = (c['end'] * (1.0 / speed)) + delta
        if b <= 0 or a >= duration: continue
        c['start'],c['end'] = max(0,a),min(duration,b)
        if a < 0 or b > duration:
            c['words'] = []
            c['karaoke'] = dict(state='review',note='Line crosses the song trim. Review its text and timing.')
        else:
            c['words'] = [{**w,'start':(w['start']*(1.0/speed))+delta,'end':(w['end']*(1.0/speed))+delta} for w in c.get('words',[])]
            if abs(speed - 1.0) > 1e-4:
                c['karaoke'] = dict(state='review',note='Playback speed changed. Review lyric synchronization.')
        result.append(c)
    return result


def render_args(studio, folder, output, background_has_audio=False, bake_fx=True, fps=30, output_size=None,
                quality='high', layers=(), layer_media=None, matrix=None, person=None, labels=None):
    """The FFmpeg arguments that render a composition; ``composition_render`` builds them."""
    from composition_render import render_args as build  # imported here because that module builds on this one
    return build(studio, folder, output, background_has_audio=background_has_audio, bake_fx=bake_fx,
                 fps=fps, output_size=output_size, quality=quality,
                 layers=layers, layer_media=layer_media, matrix=matrix, person=person, labels=labels)


# --- Phase 4: Integrated Stock Background Browser (Pexels & Pixabay) ---

STOCK_PROVIDERS = {'pexels', 'pixabay', 'mixkit', 'youtube'}
STOCK_HOSTS = {
    'pexels': ('pexels.com', 'akamaized.net', 'vimeo.com'),
    'pixabay': ('pixabay.com', 'vimeocdn.com'),
    'mixkit': ('mixkit.co', 'envatousercontent.com'),
    'youtube': ('youtube.com', 'youtu.be', 'ytimg.com', 'ggpht.com'),
}
STOCK_LICENSES = {
    'pexels': 'Pexels License',
    'pixabay': 'Pixabay Content License',
    'mixkit': 'Check this item’s license on Mixkit',
    'youtube': 'Check permission with the source creator',
}
MAX_STOCK_BYTES = 80 * 1024 * 1024
_STOCK_CACHE: dict[tuple, tuple[float, list[dict]]] = {}


def validate_stock_url(url: str, provider: str) -> str:
    """Validate that a remote stock URL uses HTTPS and belongs to the provider's official domains."""
    if provider not in STOCK_PROVIDERS:
        raise ValueError('Choose Pexels, Pixabay, Mixkit, or YouTube.')
    url = str(url or '').strip()
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or '').lower()
    if parsed.scheme != 'https' or not host or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError('Blocked untrusted stock media URL.')
    allowed_domains = STOCK_HOSTS[provider]
    if not any(host == d or host.endswith('.' + d) for d in allowed_domains):
        raise ValueError('Blocked remote host outside the approved stock provider.')
    return url


def validate_provenance(prov: dict) -> dict:
    """Validate and sanitize stock asset attribution and licensing metadata."""
    if not isinstance(prov, dict):
        raise ValueError('Invalid stock provenance metadata.')
    provider = str(prov.get('provider', '')).strip().lower()
    if provider not in STOCK_PROVIDERS:
        raise ValueError('Invalid stock provider in provenance.')
    source_url = validate_stock_url(prov.get('source_url', ''), provider)
    creator = str(prov.get('creator', 'Unknown Creator')).strip()[:120] or 'Unknown Creator'
    license_name = STOCK_LICENSES.get(provider, 'Pixabay Content License')
    attribution = str(prov.get('attribution', '')).strip()[:240] or f'Media by {creator} on {provider.capitalize()}'
    return dict(provider=provider, creator=creator, source_url=source_url,
                license=license_name, attribution=attribution)


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, provider: str):
        super().__init__()
        self.provider = provider

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, newurl)
        validate_stock_url(target, self.provider)
        return super().redirect_request(req, fp, code, msg, headers, target)


def _stock_opener(provider: str, opener=None):
    if opener is not None:
        return opener
    return urllib.request.build_opener(_SafeRedirectHandler(provider))


_MIXKIT_CARD_RE = re.compile(
    r'data-item-grid--video-player-item-id-value="(\d+)".*?'
    r'<img\s+src="(https://assets\.mixkit\.co/videos/[^"]+\.jpg)"[^>]*alt="([^"]*)"[^>]*width="(\d+)"[^>]*height="(\d+)".*?'
    r'<video\s+src="(https://assets\.mixkit\.co/videos/[^"]+\.mp4)"',
    re.S
)


def _search_mixkit(query: str, orientation: str, opener=None) -> list[dict]:
    """Search Mixkit free HD stock video catalog without requiring any API key."""
    slug = re.sub(r'[^a-z0-9]+', '-', query.lower()).strip('-') or 'dance'
    slugs = [slug]
    if orientation == 'portrait' and not slug.startswith('vertical'):
        slugs = [f'vertical-{slug}', slug]
    client = _stock_opener('mixkit', opener)
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    seen: set[str] = set()
    results: list[dict] = []
    for s in slugs:
        url = f'https://mixkit.co/free-stock-video/discover/{s}/'
        validate_stock_url(url, 'mixkit')
        req = urllib.request.Request(url, headers=headers)
        try:
            with client.open(req, timeout=10) as resp:
                page = resp.read(4 * 1024 * 1024).decode('utf-8', errors='replace')
        except (urllib.error.URLError, TimeoutError, OSError):
            continue
        for vid_id, thumb_raw, alt_raw, w_str, h_str, video_360 in _MIXKIT_CARD_RE.findall(page):
            if vid_id in seen:
                continue
            seen.add(vid_id)
            dl_raw = re.sub(r'-360\.mp4$', '-720.mp4', video_360)
            try:
                dl_url = validate_stock_url(dl_raw, 'mixkit')
                prev_url = validate_stock_url(thumb_raw, 'mixkit')
            except ValueError:
                continue
            vw, vh = int(w_str or 460), int(h_str or 259)
            title = html.unescape(alt_raw or '').strip('. ')[:100] or f'Mixkit clip #{vid_id}'
            results.append(dict(
                id=str(vid_id),
                provider='mixkit',
                kind='video',
                title=title,
                duration=15.0,
                width=1080 if vh >= vw else 1280,
                height=1920 if vh >= vw else 720,
                preview_url=prev_url,
                download_url=dl_url,
                creator='Mixkit Studio',
                source_url='https://mixkit.co/free-stock-video/',
                license='Check this item’s license on Mixkit',
                attribution='Free HD Stock Video on Mixkit'
            ))
    if orientation == 'portrait':
        results.sort(key=lambda r: (1 if r['height'] >= r['width'] else 0), reverse=True)
    return results[:24]


def _search_youtube(query: str, orientation: str, max_duration: float) -> list[dict]:
    """Search YouTube Shorts / Google Video via yt-dlp without requiring any API key."""
    search_q = query
    if orientation == 'portrait' and '#shorts' not in query.lower():
        search_q = f'{query} #shorts vertical'
    try:
        result = process.run([sys.executable, str(Path(__file__).with_name('social_worker.py')), '--ignore-config',
                              '--proxy', '',
                              '--flat-playlist', '--skip-download', '--dump-single-json',
                              '--no-warnings', '--socket-timeout', '10', '--retries', '1',
                              '--', f'ytsearch24:{search_q}'], capture_output=True, timeout=45)
        process.check_cancelled()
        if result.returncode:
            raise ValueError('Search provider unavailable. Please try again.')
        info = json.loads(result.stdout)
    except Exception as exc:
        raise ValueError(f'YouTube Shorts search failed: {exc}') from None
    entries = (info or {}).get('entries') or []
    results: list[dict] = []
    dur_cap = max_duration if max_duration > 0 else 180.0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        vid_id = str(entry.get('id') or '').strip()
        if not re.match(r'^[a-zA-Z0-9_-]{6,20}$', vid_id):
            continue
        dur = float(entry.get('duration') or 0)
        if dur > dur_cap:
            continue
        if dur <= 0:
            dur = 15.0
        dl_url = f'https://www.youtube.com/watch?v={vid_id}'
        prev_url = f'https://i.ytimg.com/vi/{vid_id}/hqdefault.jpg'
        creator = str(entry.get('channel') or entry.get('uploader') or 'YouTube Creator').strip()[:120]
        raw_title = str(entry.get('title') or f'YouTube Short #{vid_id}').strip()[:90]
        results.append(dict(
            id=vid_id,
            provider='youtube',
            kind='video',
            title=f'{raw_title} ({int(dur)}s)',
            duration=round(dur, 1),
            width=1080 if orientation == 'portrait' else 1920,
            height=1920 if orientation == 'portrait' else 1080,
            preview_url=prev_url,
            download_url=dl_url,
            creator=creator,
            source_url=dl_url,
            license='Check permission with the source creator',
            attribution=f'Video by {creator} on YouTube'
        ))
        if len(results) >= 24:
            break
    return results


def search_stock(provider: str, query: str, kind: str = 'video', orientation: str = 'portrait',
                 max_duration: float = 0, api_key: str = '', opener=None) -> list[dict]:
    """Search Pexels, Pixabay, Mixkit (no key), or YouTube Shorts (no key) with filtering and provenance."""
    provider = str(provider or '').strip().lower()
    if provider not in STOCK_PROVIDERS:
        raise ValueError('Choose Pexels, Pixabay, Mixkit, or YouTube.')
    kind = str(kind or 'video').strip().lower()
    if kind not in {'video', 'image'}:
        raise ValueError('Choose video or image search.')
    orientation = str(orientation or 'portrait').strip().lower()
    if orientation not in {'portrait', 'landscape', 'square', 'all'}:
        raise ValueError('Choose a valid orientation filter.')
    max_duration = finite(max_duration or 0, 0, 600)
    query = re.sub(r'\s+', ' ', str(query or '').strip())[:100]
    if not query:
        raise ValueError('Enter a search term for stock backgrounds.')

    cache_key = (provider, query.lower(), kind, orientation, max_duration)
    cached = _STOCK_CACHE.get(cache_key)
    if cached and time.time() - cached[0] < 300 and opener is None:
        return copy.deepcopy(cached[1])

    if provider == 'mixkit':
        results = _search_mixkit(query, orientation, opener=opener)
        if opener is None:
            _STOCK_CACHE[cache_key] = (time.time(), copy.deepcopy(results))
        return results

    if provider == 'youtube':
        results = _search_youtube(query, orientation, max_duration)
        if opener is None:
            _STOCK_CACHE[cache_key] = (time.time(), copy.deepcopy(results))
        return results

    api_key = str(api_key or '').strip()
    if not api_key:
        raise ValueError(f'Enter your free {provider.capitalize()} API key to search {provider.capitalize()} inside the app. Local uploads and library backgrounds work without a key.')

    q_enc = urllib.parse.quote(query)
    headers = {'User-Agent': 'Media-Grabber/1.0'}
    if provider == 'pexels':
        headers['Authorization'] = api_key
        orient_param = f'&orientation={orientation}' if orientation != 'all' else ''
        if kind == 'video':
            url = f'https://api.pexels.com/videos/search?query={q_enc}{orient_param}&per_page=18'
        else:
            url = f'https://api.pexels.com/v1/search?query={q_enc}{orient_param}&per_page=18'
    else:
        key_enc = urllib.parse.quote(api_key)
        if kind == 'video':
            url = f'https://pixabay.com/api/videos/?key={key_enc}&q={q_enc}&per_page=40&safesearch=true'
        else:
            px_orient = 'vertical' if orientation == 'portrait' else 'horizontal' if orientation == 'landscape' else 'all'
            url = f'https://pixabay.com/api/?key={key_enc}&q={q_enc}&orientation={px_orient}&image_type=photo&per_page=18&safesearch=true'

    validate_stock_url(url, provider)
    req = urllib.request.Request(url, headers=headers)
    client = _stock_opener(provider, opener)
    try:
        with client.open(req, timeout=12) as resp:
            payload = json.loads(resp.read(5 * 1024 * 1024).decode('utf-8', errors='replace'))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise ValueError(f'{provider.capitalize()} rejected the API key (HTTP {exc.code}). Check your key in Stock Backgrounds.') from None
        if exc.code == 429:
            raise ValueError(f'{provider.capitalize()} rate limit reached (HTTP 429). Wait a moment or use a local background.') from None
        raise ValueError(f'{provider.capitalize()} search failed (HTTP {exc.code}).') from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ValueError(f'Could not reach {provider.capitalize()}. Check your internet connection or use a local file.') from None

    results: list[dict] = []
    if provider == 'pexels':
        if kind == 'video':
            for item in payload.get('videos', []):
                dur = float(item.get('duration') or 0)
                if max_duration > 0 and dur > max_duration:
                    continue
                files = [f for f in item.get('video_files', []) if str(f.get('file_type', '')).endswith('mp4') and f.get('link')]
                if not files:
                    continue
                # Prefer HD (<= 1920px max side) to keep downloads fast and bounded
                files.sort(key=lambda f: (max(int(f.get('width') or 0), int(f.get('height') or 0)) <= 1920,
                                          min(1920, max(int(f.get('width') or 0), int(f.get('height') or 0)))), reverse=True)
                chosen = files[0]
                try:
                    dl_url = validate_stock_url(chosen['link'], 'pexels')
                    prev_url = validate_stock_url(item.get('image') or chosen['link'], 'pexels')
                    src_url = validate_stock_url(item.get('url') or 'https://www.pexels.com', 'pexels')
                except ValueError:
                    continue
                creator = str((item.get('user') or {}).get('name') or 'Pexels Creator').strip()[:120]
                results.append(dict(
                    id=str(item.get('id')),
                    provider='pexels',
                    kind='video',
                    title=f'Pexels video #{item.get("id")} ({int(dur)}s)',
                    duration=round(dur, 1),
                    width=int(chosen.get('width') or 0),
                    height=int(chosen.get('height') or 0),
                    preview_url=prev_url,
                    download_url=dl_url,
                    creator=creator,
                    source_url=src_url,
                    license='Pexels License',
                    attribution=f'Video by {creator} on Pexels'
                ))
        else:
            for item in payload.get('photos', []):
                src = item.get('src') or {}
                dl_raw = src.get('large2x') or src.get('large') or src.get('original')
                prev_raw = src.get('medium') or src.get('small') or dl_raw
                if not dl_raw:
                    continue
                try:
                    dl_url = validate_stock_url(dl_raw, 'pexels')
                    prev_url = validate_stock_url(prev_raw, 'pexels')
                    src_url = validate_stock_url(item.get('url') or 'https://www.pexels.com', 'pexels')
                except ValueError:
                    continue
                creator = str(item.get('photographer') or 'Pexels Photographer').strip()[:120]
                title = str(item.get('alt') or f'Pexels photo #{item.get("id")}').strip()[:100]
                results.append(dict(
                    id=str(item.get('id')),
                    provider='pexels',
                    kind='image',
                    title=title,
                    duration=0,
                    width=int(item.get('width') or 0),
                    height=int(item.get('height') or 0),
                    preview_url=prev_url,
                    download_url=dl_url,
                    creator=creator,
                    source_url=src_url,
                    license='Pexels License',
                    attribution=f'Photo by {creator} on Pexels'
                ))
    else:
        for item in payload.get('hits', []):
            creator = str(item.get('user') or 'Pixabay Creator').strip()[:120]
            tags = str(item.get('tags') or f'Pixabay #{item.get("id")}').strip()[:100]
            if kind == 'video':
                dur = float(item.get('duration') or 0)
                if max_duration > 0 and dur > max_duration:
                    continue
                vids = item.get('videos') or {}
                chosen = vids.get('medium') or vids.get('large') or vids.get('small') or {}
                if not chosen.get('url'):
                    continue
                vw, vh = int(chosen.get('width') or 0), int(chosen.get('height') or 0)
                if False and orientation == 'portrait' and vw > vh > 0:
                    continue
                if False and orientation == 'landscape' and vh > vw > 0:
                    continue
                try:
                    dl_url = validate_stock_url(chosen['url'], 'pixabay')
                    thumb = chosen.get('thumbnail') or ''
                    prev_url = validate_stock_url(thumb, 'pixabay') if thumb else dl_url
                    src_url = validate_stock_url(item.get('pageURL') or 'https://pixabay.com', 'pixabay')
                except ValueError:
                    continue
                results.append(dict(
                    id=str(item.get('id')),
                    provider='pixabay',
                    kind='video',
                    title=f'{tags} ({int(dur)}s)',
                    duration=round(dur, 1),
                    width=vw,
                    height=vh,
                    preview_url=prev_url,
                    download_url=dl_url,
                    creator=creator,
                    source_url=src_url,
                    license='Pixabay Content License',
                    attribution=f'Video by {creator} on Pixabay'
                ))
            else:
                dl_raw = item.get('largeImageURL') or item.get('webformatURL')
                prev_raw = item.get('webformatURL') or item.get('previewURL') or dl_raw
                if not dl_raw:
                    continue
                try:
                    dl_url = validate_stock_url(dl_raw, 'pixabay')
                    prev_url = validate_stock_url(prev_raw, 'pixabay')
                    src_url = validate_stock_url(item.get('pageURL') or 'https://pixabay.com', 'pixabay')
                except ValueError:
                    continue
                results.append(dict(
                    id=str(item.get('id')),
                    provider='pixabay',
                    kind='image',
                    title=tags,
                    duration=0,
                    width=int(item.get('imageWidth') or 0),
                    height=int(item.get('imageHeight') or 0),
                    preview_url=prev_url,
                    download_url=dl_url,
                    creator=creator,
                    source_url=src_url,
                    license='Pixabay Content License',
                    attribution=f'Photo by {creator} on Pixabay'
                ))

    if provider == 'pixabay' and kind == 'video':
        if orientation == 'portrait':
            results.sort(key=lambda r: (1 if r['height'] >= r['width'] > 0 else 0), reverse=True)
        elif orientation == 'landscape':
            results.sort(key=lambda r: (1 if r['width'] >= r['height'] > 0 else 0), reverse=True)
        results = results[:24]
    if opener is None:
        _STOCK_CACHE[cache_key] = (time.time(), copy.deepcopy(results))
    return results


def download_stock_asset(url: str, provider: str, kind: str, destination: Path,
                         check_cancel=None, opener=None, max_bytes: int = MAX_STOCK_BYTES) -> Path:
    """Download a validated stock video or image with redirect validation, size bounds, and magic-byte verification."""
    validate_stock_url(url, provider)
    if kind not in {'video', 'image'}:
        raise ValueError('Invalid stock media kind.')
    req = urllib.request.Request(url, headers={'User-Agent': 'Media-Grabber/1.0'})
    client = _stock_opener(provider, opener)
    temp_path = destination.with_suffix(destination.suffix + '.part')
    try:
        with client.open(req, timeout=20) as resp:
            validate_stock_url(resp.geturl(), provider)
            length_hdr = resp.headers.get('Content-Length')
            if length_hdr and length_hdr.isdigit() and int(length_hdr) > max_bytes:
                raise ValueError('Stock media file exceeds the maximum allowed download size (80 MB).')
            ctype = (resp.headers.get('Content-Type') or '').lower()
            if ctype and not any(ctype.startswith(p) for p in ('video/', 'image/', 'application/octet-stream', 'binary/')):
                raise ValueError('Remote server did not return a valid media file.')
            total = 0
            header_bytes = b''
            with open(temp_path, 'wb') as out:
                while True:
                    if check_cancel is not None:
                        check_cancel()
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    if len(header_bytes) < 32:
                        header_bytes += chunk[:32 - len(header_bytes)]
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError('Stock media file exceeds the maximum allowed download size (80 MB).')
                    out.write(chunk)
        if total < 64:
            raise ValueError('Downloaded stock media file is empty or incomplete.')
        if kind == 'video':
            if b'ftyp' not in header_bytes[:16] and not header_bytes.startswith(b'\x1a\x45\xdf\xa3'):
                raise ValueError('Downloaded file is not a supported video container.')
        else:
            is_img = (header_bytes.startswith(b'\x89PNG\r\n\x1a\n') or
                      header_bytes.startswith(b'\xff\xd8\xff') or
                      (header_bytes.startswith(b'RIFF') and header_bytes[8:12] == b'WEBP'))
            if not is_img:
                raise ValueError('Downloaded file is not a supported image format.')
        os.replace(temp_path, destination)
        return destination
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise
