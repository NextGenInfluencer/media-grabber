"""Build the FFmpeg command that renders a composition.

The command is put together in three parts, always in this order, so that the input numbers and
the graph labels stay the same from one render to the next:

1. the inputs (main sound, picture clips, layers, music);
2. the sound graph (main sound, the clips' own sound, music, the layers' own sounds, the mix);
3. the picture graph (the clips, the look, the layers, the visualizer).

Every value comes from a studio that ``creator_composition.validate`` has already checked, and from
layers that ``caption_layers.validate`` has already checked.
"""
import ctypes
from dataclasses import dataclass, replace
from functools import lru_cache
import math
import os
from pathlib import Path
import re

import numpy as np

import caption_layers
import colour_table
import creator_composition as model
import crop_follow

BEHIND_SCALE, BEHIND_BLUR = 8, 10  # the blurred copy behind a picture that is shown whole: how much smaller it is blurred, and how far
XFADE_TRANSITIONS = {'fade', 'dissolve', 'wipeleft', 'wiperight', 'slideleft', 'slideright', 'circlecrop',
                     'smoothleft', 'smoothright'}
FALLBACK_ENCODER = ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18']
STEREO = 'aformat=sample_rates=44100:channel_layouts=stereo'
# Stereo as a player gives it: a sound with one channel comes from both speakers at full loudness, where ``STEREO`` makes it a third quieter.
AS_HEARD = 'aformat=sample_rates=44100,pan=stereo|FL=FL+FC+0.707*BL+0.707*SL|FR=FR+FC+0.707*BR+0.707*SR'
# Holds several sounds together just under the loudest level a file can carry, so they never crackle. Anything quieter passes unchanged.
LIMITER = 'alimiter=limit=0.95:attack=5:release=50:level=disabled:latency=1'


class Inputs:
    """The command's inputs in order. ``add`` returns the number the graph uses for that input."""

    def __init__(self):
        self.args = []
        self.count = 0

    def add(self, name, *options):
        self.args += [*options, '-i', name]
        self.count += 1
        return self.count - 1


@dataclass
class Feed:
    """One reading of a clip's file. A clip used in several places is read once, from front to back, as long as the places come in that order."""
    asset: str
    begin: float  # the second of the file from which it is read
    segments: list  # the numbers of the segments that show it
    again: bool = False  # whether the file starts again when it ends

    @property
    def options(self):
        return [*(['-stream_loop', '-1'] if self.again else []), *(['-ss', str(self.begin)] if self.begin else [])]


JUMP_BACK = 1  # seconds; a file that is needed again from further back than this is opened once more, or the pictures in between would wait in memory


@dataclass
class Plan:
    """What every step of the build needs to know about one render."""
    settings: dict
    assets: dict
    folder: Path
    width: int
    height: int
    fps: int
    bake_fx: bool
    duration: float  # length of the finished video
    segments: list  # the clip sequence laid out in time; empty when one background fills the video
    transition_seconds: float  # how long the change from one clip to the next is asked to take
    cut: float = 0  # seconds taken off the end, so that the last clip does not stand still (creator_composition.frozen_end)
    matrix: str | None = None  # how colours are stored, when a picture or a plain colour has to be stored the way its neighbours are read
    labels: dict | None = None  # for clips whose file does not say how its colours are stored, how players read them, and how those are stored that are not like the video: {asset: colour matrix}
    reads: str = 'bt601'  # the colour matrix that players read the clips with, for steps that change colours
    window: tuple | None = None  # only the picture from one second to another is wanted (``see_only``)
    lead: float = 0  # the second of the video at which ``segments`` begin; more than 0 only with a window
    overlap: float | None = None  # how long two clips are seen together, where the clips in ``segments`` cannot say it
    begun: bool = False  # whether the first of ``segments`` began before ``lead``
    whole: list | None = None  # all clips, where ``segments`` holds only the ones that are seen
    sound_only: bool = False  # no picture is made, so nothing large waits in memory
    sounding: list | None = None  # the clips as they lie on their own files, where ``segments`` shows better copies of some
    follow: dict | None = None  # whose face the crop follows (crop_follow.active)
    films: dict | None = None  # the project's own files, where ``assets`` holds others that show the same pictures
    divider: str = '0x2a2323'  # the line between two people who are stacked

    @property
    def length(self):
        """Length of the part of the main sound that is used."""
        return self.settings['end'] - self.settings['start'] - self.cut

    @property
    def rest(self):
        """Seconds after the last clip that show the plain colour."""
        everything = self.whole or self.segments
        open_rest = self.duration - sum(segment['duration'] for segment in everything)
        seen = everything[-1:] and everything[-1]['start'] + everything[-1]['duration'] <= self.segments[-1]['start'] + self.segments[-1]['duration'] + 0.001
        return round(open_rest, 3) if seen and model.leaves_open(self.settings) and open_rest > 0.05 else 0

    @property
    def sequence_assets(self):
        """Each asset the clip sequence uses, once, in order of first use."""
        return list(dict.fromkeys(segment['asset'] for segment in self.segments))

    @property
    def pieces(self):
        """The pieces of the main sound, or None when it is one range of its file."""
        if self.settings.get('sound') or any(segment.get('linked') for segment in self.segments):
            return model.main_sound(self.settings, self.sounding or self.segments, self.cut)
        return None

    @property
    def repeats(self):
        """On a song a clip that is shorter than its place starts again; nothing stands still."""
        return not any(segment.get('linked') for segment in self.whole or self.segments) and (self.settings['loop'] or model.leaves_open(self.settings))

    @property
    def feeds(self):
        """How the files of the clip sequence are read, in the order of the inputs."""
        feeds = []
        for key in self.sequence_assets:
            feeds.append(Feed(key, 0, []))
            asset, before, reached = self.assets[key], 0.0, 0.0  # how far the file was read for the clips before the last one, and for that one
            for number, segment in enumerate(self.segments):
                if segment['asset'] != key:
                    continue
                begin, speed = segment.get('source_start', 0), _segment_speed(self, segment)
                # Whether the file may end before the clip does. The clip is then read from the front, because only a file that is read whole starts again on time.
                runs_out = self.repeats and asset['kind'] != 'image' and begin + (segment['duration'] + self.transition_seconds) * speed > (asset.get('length') or 0) - 0.2
                again = begin < max(before, reached - JUMP_BACK, feeds[-1].begin) or (runs_out and feeds[-1].begin)
                if again and asset['kind'] != 'image' and not (self.sound_only and self.repeats):
                    feeds.append(Feed(key, 0 if runs_out else begin, []))
                    reached = 0.0
                feeds[-1].segments.append(number)
                feeds[-1].again |= runs_out
                before, reached = reached, max(reached, begin + segment['duration'] * speed)
        return feeds

    def crop(self, asset, source, speed, count, again, until=0):
        """Where the crop's middle lies on ``count`` pictures of a clip, as ``crop_follow.Crop``, or None when it does not follow anybody."""
        file, begin = asset.get('film') or (asset.get('file'), 0)
        crop = crop_follow.of(self.films or self.assets, self.folder, self.follow, file) if self.follow and self.folder and file else None
        if not crop:
            return None
        passed = (np.arange(1 if asset['kind'] == 'image' else max(1, count)) + 0.5) / self.fps
        if until:
            passed = np.minimum(passed, until - 0.5 / self.fps)
        numbers = crop_follow.shown(crop, begin + source, speed, passed, asset.get('length') if not begin else 0, again)
        return crop._replace(first=0, tracks=[(x[numbers], y[numbers]) for x, y in crop.tracks])

    def file(self, asset):
        return model.local_asset(self.folder, asset)


@dataclass
class Overlay:
    """One thing placed on top of the picture for part of the video."""
    label: str
    chain: str
    x: str
    y: str
    start: float
    end: float
    blend: str = 'normal'  # how its colours meet the picture under it
    gone: tuple = ()  # the stretches in which it is not there, because what it follows is not in the picture
    behind: bool = False  # it lies behind the person in the main video
    stays: bool = False  # it lasts to the end of the video, so it also lies on a picture that comes a little after it


def see_only(plan, start, end):
    """Leave out the clips that a check of a few seconds does not show, so that they are not worked through for nothing.

    What is left keeps its time: every later step sees the same pictures at the same moments as in the whole video.
    """
    s = plan.settings
    plan.window = (start, end)
    background = plan.assets.get('background')
    if not plan.segments and background and background['kind'] == 'video' and not s['background_duration']:
        plan.segments = [dict(asset='background', start=0.0, duration=plan.duration, speed=s['background_speed'], source_start=s['background_start'])]
    if not plan.segments:
        return
    plan.overlap, plan.whole = _overlap(plan), plan.segments
    kept = [segment for segment in plan.segments if segment['start'] + segment['duration'] + plan.overlap > start and segment['start'] < end]
    if not kept:
        kept = plan.segments[-1:]
    first = kept[0] = dict(kept[0])
    # The first clip starts just before the window, on a whole picture, but not inside a change that it begins or ends with.
    skipped = math.floor(max(0.0, min(start - 0.5, first['start'] + first['duration'] - plan.overlap - 0.5) - first['start']) * plan.fps) / plan.fps
    if skipped > plan.overlap:
        length = plan.assets[first['asset']].get('length')
        second = first.get('source_start', 0) + skipped * _segment_speed(plan, first)
        if plan.repeats and length:
            second %= length
        first.update(**_on_its_way(first, skipped))
        first.update(start=first['start'] + skipped, duration=first['duration'] - skipped, source_start=round(max(0, second - 0.0005), 4))  # a hair early, or rounding could lose the first picture
        plan.begun = True
    plan.segments, plan.lead = kept, first['start']


def _on_its_way(segment, passed):
    """What a clip that is looked at from a later moment on has to know to glide on from there: how much of it is over, and how long all of it is."""
    return dict(passed=segment.get('passed', 0) + passed, whole=segment.get('whole') or segment['duration']) if (segment.get('frame') or {}).get('to') else {}


def _differs(speed):
    return abs(speed - 1.0) > 1e-4


def _segment_speed(plan, segment):
    return float(segment.get('speed', 1.0) or plan.settings.get('background_speed', 1.0))


def _add_picture_inputs(plan, inputs):
    """Add the clip sequence, or the single background, or a plain colour. Returns the single background, if any."""
    s = plan.settings
    if plan.segments:
        for feed in plan.feeds:
            asset, used = plan.assets[feed.asset], [plan.segments[number] for number in feed.segments]
            longest = max(segment.get('source_start', 0) + (segment['duration'] + 2) * max(1.0, float(segment.get('speed', 1.0) or s['background_speed'])) for segment in used)
            if asset['kind'] == 'image':
                inputs.add(plan.file(asset).name)
            else:
                inputs.add(plan.file(asset).name, *feed.options, '-t', str(round(longest - feed.begin + 0.5, 3)))
        return None
    background = plan.assets.get('background')
    if not background:
        inputs.add(f"color=c={s['color']}:s={plan.width}x{plan.height}:r={plan.fps}{',format=gbrp' if plan.matrix else ''}", '-f', 'lavfi')
    elif background['kind'] == 'image':
        inputs.add(plan.file(background).name)
    else:
        inputs.add(plan.file(background).name, *(['-stream_loop', '-1'] if s['loop'] else []), '-ss', str(s['background_start']))
    return background


def _main_sound(plan, primary_has_audio):
    s, duration = plan.settings, plan.duration
    if not primary_has_audio:
        return f"anullsrc=r=44100:cl=stereo,atrim=duration={duration},asetpts=PTS-STARTPTS[song]"
    pieces, line = plan.pieces, _volume_line(model.volume_points(s['volume_line']))
    heard, line = ('[levelled]', f'[0:a]{line}[levelled];') if line else ('[0:a]', '')
    if pieces:
        chain, begins, ends = _joined_sound(pieces, heard) + f",volume={s['volume']}", pieces[0]['start'], round(pieces[-1]['start'] + pieces[-1]['duration'], 3)
    else:
        chain, begins, ends = f"{heard}atrim=start={s['start']}:end={s['end']},asetpts=PTS-STARTPTS,volume={s['volume']}", 0, plan.length
    if plan.bake_fx:
        for effect in model.audio_fx_chain(s):
            chain += f",{effect}"
    if s['fade_in']:
        chain += f",afade=t=in:st={begins}:d={s['fade_in']}"
    if s['fade_out']:
        chain += f",afade=t=out:st={max(0, ends - s['fade_out'])}:d={s['fade_out']}"
    delay = '' if pieces else f",adelay={round(s['offset'] * 1000)}:all=1"
    return line + chain + f"{delay},apad,atrim=duration={duration}[song]"


SOFT_CUT = 0.005  # seconds; a piece of sound comes in and goes out this fast, so that a cut in the middle of a wave does not click


def _volume_line(points):
    """The step that makes the main sound louder and softer along its volume line, or nothing. The preview's `lineAt` does the same."""
    if not points:
        return ''
    level = f'{points[-1][1] / 100:g}'
    for (begin, before), (end, after) in reversed(list(zip(points, points[1:]))):
        level = f'if(lt(t,{end / 1000:g}),{before / 100:g}+{(after - before) / 100:g}*(t-{begin / 1000:g})/{(end - begin) / 1000:g},{level})'
    return f"volume='if(lt(t,{points[0][0] / 1000:g}),{points[0][1] / 100:g},{level})':eval=frame"


def _joined_sound(pieces, heard='[0:a]'):
    """The pieces of the main sound one after another, silent in between, as an open chain that starts with the video."""
    lines, labels, until = [], [], 0.0
    if len(pieces) > 1:
        lines.append(f'{heard}asplit={len(pieces)}' + ''.join(f'[cut{number}]' for number in range(len(pieces))))
    for number, piece in enumerate(pieces):
        silent = round(piece['start'] - until, 3)
        if silent > 0.001:
            lines.append(f'anullsrc=r=44100:cl=stereo,atrim=duration={silent}[gap{number}]')
            labels.append(f'[gap{number}]')
        long, source = piece['duration'], f'[cut{number}]' if len(pieces) > 1 else heard
        lines.append(f"{source}atrim=start={piece['source_start']}:duration={round(long * piece['speed'], 3)},asetpts=PTS-STARTPTS,{_segment_tempo(piece['speed'])}{AS_HEARD},"
                     f"apad,atrim=duration={long},asetpts=PTS-STARTPTS,afade=t=in:st=0:d={SOFT_CUT},afade=t=out:st={round(max(0, long - SOFT_CUT), 3)}:d={SOFT_CUT}[part{number}]")
        labels.append(f'[part{number}]')
        until = piece['start'] + long
    return ';'.join(lines) + f";{''.join(labels)}concat=n={len(labels)}:v=0:a=1"


def _segment_tempo(speed):
    """Keep a clip's own sound in step with its speed; below half speed ``atempo`` needs two steps."""
    if not _differs(speed):
        return ''
    if speed >= 0.5:
        return f"atempo={speed:.4f},"
    return f"atempo=0.5,atempo={speed / 0.5:.4f},"


def _clip_level(segment):
    """One clip's own volume, on top of the volume all clips share; nothing when it is left as it is."""
    level = 0 if segment.get('muted') else segment.get('volume', 1)
    return f'volume={level},' if level != 1 else ''


def _clip_sound(plan):
    """The picture clips' own sound, as ``[ba]``."""
    s, duration = plan.settings, plan.duration
    level = (f"volume='if(between(t,{s['offset']},{duration}),{round(s['background_volume'] * 0.3, 4)},{s['background_volume']})':eval=frame"
             if s['ducking'] else f"volume={s['background_volume']}")
    if not plan.segments:
        tempo = f"atempo={s['background_speed']:.4f}," if _differs(s['background_speed']) else ''
        return [f"[1:a]{tempo}asetpts=PTS-STARTPTS,{level},apad,atrim=duration={duration}[ba]"]
    graph, read = [], {number: (index, feed.begin) for index, feed in enumerate(plan.feeds, start=1) for number in feed.segments}
    for number, segment in enumerate(plan.segments):
        asset = plan.assets[segment['asset']]
        if asset['kind'] == 'video' and asset.get('has_audio', False) and not segment.get('linked'):  # a linked clip's sound is the main sound already
            index, begin = read[number]
            graph.append(f"[{index}:a]atrim=start={_since(segment.get('source_start', 0), begin)},asetpts=PTS-STARTPTS,{_segment_tempo(_segment_speed(plan, segment))}"
                         f"apad,atrim=duration={segment['duration']},asetpts=PTS-STARTPTS,{_clip_level(segment)}{STEREO}[aseg{number}]")
        else:
            graph.append(f"anullsrc=r=44100:cl=stereo,atrim=duration={segment['duration']}[aseg{number}]")
    joined = ''.join(f'[aseg{number}]' for number in range(len(plan.segments)))
    graph.append(f"{joined}concat=n={len(plan.segments)}:v=0:a=1[bg_audio_raw]")
    graph.append(f"[bg_audio_raw]asetpts=PTS-STARTPTS,{level},apad,atrim=duration={duration}[ba]")
    return graph


def _effects(chosen):
    """The steps of a sound's own effects, or nothing."""
    return ''.join(step + ',' for step in model.audio_fx_chain(chosen))


def _music(plan, index, primary_has_audio):
    """The music track as ``[music]`` and the main sound as ``[song_main]``; music can duck under the main sound."""
    s, duration = plan.settings, plan.duration
    offset = float(s.get('music_offset') or 0)
    start = float(s.get('music_start') or 0)
    available = max(0.05, round(duration - offset, 3))
    playing = min(float(s['music_duration']), available) if float(s.get('music_duration') or 0) > 0 else available
    chain = f"[{index}:a]{STEREO},atrim=start={start}:end={round(start + playing, 3)},asetpts=PTS-STARTPTS,{_effects({key: s['music_' + key] for key in ('audio_effect', 'noise_cancel', 'voice_isolation')})}volume={s['music_volume']}"
    fade_in = min(playing, float(s.get('music_fade_in') or 0))
    fade_out = min(playing, float(s.get('music_fade_out') or 0))
    if fade_in > 0:
        chain += f",afade=t=in:st=0:d={round(fade_in, 3)}"
    if fade_out > 0:
        chain += f",afade=t=out:st={max(0.0, round(playing - fade_out, 3))}:d={round(fade_out, 3)}"
    if offset > 0:
        chain += f",adelay={round(offset * 1000)}:all=1"
    graph = [chain + f",apad,atrim=duration={duration},asetpts=PTS-STARTPTS[music_raw]"]
    if s.get('music_ducking', True) and primary_has_audio and float(s.get('volume', 1)) > 0:
        graph.append(f'[song]{STEREO},asetpts=PTS-STARTPTS,asplit=2[song_main][song_sc]')
        graph.append('[music_raw][song_sc]sidechaincompress=threshold=0.03:ratio=6:attack=35:release=320[music]')
    else:
        graph.append(f'[song]{STEREO},asetpts=PTS-STARTPTS[song_main]')
        graph.append('[music_raw]anull[music]')
    return graph


def _sound_graph(plan, primary_has_audio, has_clip_sound, music_index, extra=()):
    """Everything that is heard, mixed into ``[mix]``. ``extra`` are the graph lines of the layers' own sounds."""
    graph = [_main_sound(plan, primary_has_audio)]
    sounds = ['song']
    if has_clip_sound:
        graph += _clip_sound(plan)
        sounds.append('ba')
    if music_index is not None:
        graph += _music(plan, music_index, primary_has_audio)
        sounds[0] = 'song_main'
        if has_clip_sound:
            graph.append(f'[ba]{STEREO},asetpts=PTS-STARTPTS[ba_fmt]')
            sounds[1] = 'ba_fmt'
        sounds.append('music')
    for number, line in enumerate(extra):
        graph.append(f'{line}[layersound{number}]')
        sounds.append(f'layersound{number}')
    if len(sounds) > 1 and sounds[0] == 'song':
        # The mix has as many channels as its first sound: with a main sound of one channel the others would lose their left and right.
        graph.append(f'[song]{AS_HEARD}[song_heard]')
        sounds[0] = 'song_heard'
    graph.append(mix(sounds, 'mix') if len(sounds) > 1 else '[song]anull[mix]')
    return graph


def _filled(w, h, track, size, framing=(1, 50, 50)):
    """Fill a frame with the part of the picture round the middle that ``track`` gives for each picture. ``size`` is the clip's own.

    A clip's own ``framing`` makes that part larger still.
    """
    scale, larger, at = max(w / size[0], h / size[1]), framing[0], []
    for middle, side, frame, place in zip(track, size, (w, h), framing[1:]):
        edge = crop_follow.corner(middle, side * scale, frame) * larger + frame * (larger - 1) * place / 100
        numbers = np.arange(len(edge))
        kept = _simpler(numbers, edge, FOLLOWS)
        at.append(_tree(numbers[kept].tolist(), [round(one, 2) for one in edge[kept].tolist()], 'n'))
    return f"scale={_times(w, larger)}:{_times(h, larger)}:force_original_aspect_ratio=increase,crop={w}:{h}:'{at[0]}':'{at[1]}':exact=1"


def _times(side, larger):
    return side if larger == 1 else _even(side * larger)


def _stacked(plan, name, crop):
    """One person above the other, each in a half of the frame that follows them."""
    w, (upper, lower, line) = plan.width, crop_follow.halves(plan.height)
    tracks, size = (crop.tracks, (crop.width, crop.height)) if crop else ([(np.array([rest]), np.array([0.5])) for rest in crop_follow.RESTS], None)
    parts = [_filled(w, high, track, size) if size else
             f'scale={w}:{high}:force_original_aspect_ratio=increase,crop={w}:{high}:iw*{track[0][0]:.4f}-ow/2:(ih-oh)/2' for high, track in zip((upper, lower), tracks)]
    return (f'split=2[stackone{name}][stacktwo{name}];[stackone{name}]{parts[0]},setsar=1[stackup{name}];[stacktwo{name}]{parts[1]},setsar=1[stackdown{name}];'
            f'[stackup{name}][stackdown{name}]vstack,drawbox=0:{upper - line // 2}:{w}:{line}:color={plan.divider}:t=fill')


def _fit(plan, name='', crop=None, segment=None):
    """Fill the frame and crop, or fit inside it and pad, with a plain colour or a blurred copy of the picture itself.

    The blurred copy needs names inside the graph, so every clip that is fitted gives its own ``name``. ``crop`` (``Plan.crop``) says
    where the crop goes when it follows a face. ``segment`` can have a framing of its own (``creator_composition.checked_frame``); how
    one that glides is drawn is in ``_glide``.
    """
    if _stacks(plan):
        return _stacked(plan, name, crop)
    s, w, h, frame = plan.settings, plan.width, plan.height, (segment or {}).get('frame')
    larger, across, down = model.framing(frame, _share(segment, 0)) if frame else (1, s['x'], s['y'])
    if crop and crop.found:
        return _filled(w, h, crop.tracks[0], (crop.width, crop.height), (float(larger), across, down) if frame else (1, 50, 50))
    wide, high = _times(w, larger), _times(h, larger)
    inside = f"crop='min(iw,{w})':'min(ih,{h})':(iw-ow)*{across/100}:(ih-oh)*{down/100}," if larger != 1 else ''  # what is too much on one side
    if s['fit'] == 'blur':
        return (f'split=2[behind{name}][before{name}];{_blurred(plan, name)};'
                f'[before{name}]scale={wide}:{high}:force_original_aspect_ratio=decrease,{inside}setsar=1[whole{name}];'
                f"[wide{name}][whole{name}]overlay=(W-w)*{across/100}:(H-h)*{down/100}:format=yuv444")
    if s['fit'] == 'fill':
        return f"scale={wide}:{high}:force_original_aspect_ratio=increase,crop={w}:{h}:(iw-ow)*{across/100}:(ih-oh)*{down/100}"
    return f"scale={wide}:{high}:force_original_aspect_ratio=decrease,{inside}pad={w}:{h}:(ow-iw)*{across/100}:(oh-ih)*{down/100}:color={s['color']}"


def _blurred(plan, name):
    """``[behind]`` blurred and as large as the frame, as ``[wide]``. Blurred small and then made large: it looks the same and takes a
    fraction of the time. captions_player.js draws it the same way."""
    small = f'{_even(plan.width / BEHIND_SCALE)}:{_even(plan.height / BEHIND_SCALE)}'
    return (f'[behind{name}]scale={small}:force_original_aspect_ratio=increase,crop={small},gblur=sigma={BEHIND_BLUR},'
            f'scale={plan.width}:{plan.height}:flags=bilinear,setsar=1[wide{name}]')


def _stacks(plan):
    return bool(plan.follow) and plan.follow['who'] == crop_follow.STACKED


def _share(segment, seconds):
    """How much of a clip is over, ``seconds`` after the part of it that is drawn begins."""
    return np.minimum(1, (segment.get('passed', 0) + np.asarray(seconds, float)) / max(0.001, segment.get('whole') or segment['duration']))


def _glides(plan, segment):
    return bool((segment.get('frame') or {}).get('to')) and not _stacks(plan)


def _glide(plan, name, crop, segment, count):
    """Draw a clip that glides from one framing to another: the steps that are done once for a still picture, and those for every picture.

    The whole clip is made as large as its largest framing needs, and ``perspective`` then reads the part that is seen. It reads between
    pixels, so a slow move does not shake: ``zoompan`` and ``scale`` only go in whole ones (measured: 0.005 pixels against 0.6).
    """
    s, w, h, asset = plan.settings, plan.width, plan.height, plan.assets[segment['asset']]
    facts = _facts(plan.file(asset))
    own, follows = (facts.get('width') or w, facts.get('height') or h), bool(crop and crop.found)
    fit = (max if s['fit'] == 'fill' or follows else min)(w / own[0], h / own[1])
    size, across, down = model.framing(segment['frame'], _share(segment, np.arange(max(1, count)) / plan.fps))
    dense = max(1.0, min(float(size.max()), 1 / fit, 2.0))  # no larger than the clip is by itself, or it would only take time
    canvas, view = [], []
    for side, (frame, place) in enumerate(((w, across), (h, down))):
        fitted_side = own[side] * fit
        made = max(2, math.ceil(fitted_side * dense / 2) * 2)
        scale = made / fitted_side
        # Where the seen part begins in the clip, in pixels of the frame before it is made larger. captions_player.js does the same with CSS.
        edge = crop_follow.corner(crop.tracks[0][side], fitted_side, frame) if follows else 0
        begin = (edge + (frame - frame / size) * place / 100 if follows else (fitted_side - frame / size) * place / 100) * scale
        before = max(0, math.ceil(-begin.min() / 2) * 2 + 2) if begin.min() < -0.01 else 0
        long = max(frame, made + before, math.ceil((before + (begin + frame / size * scale).max()) / 2) * 2 + (2 if before else 0))
        canvas.append((made, before, long + long % 2))
        if follows:
            kept = _simpler(np.arange(len(edge)), edge, FOLLOWS)
            inner = f'({_tree([number + 1 for number in kept], [round(float(one), 2) for one in edge[kept]], "in")})*{scale:.6f}+{frame}*({scale:.6f}-ld(1))'
        else:
            inner = f'({fitted_side * scale:.4f}-{frame}*ld(1))'
        # The middles of the pixels have to meet, not their corners.
        view.append([f"{_way(segment, ('x', 'y')[side], scale, plan.fps)}{before - 0.5}+{inner}*ld(2)+{far + 0.5}*ld(1)" for far in (0, canvas[-1][2])])
    (wide, left, all_wide), (high, top, all_high) = canvas
    (x0, x1), (y0, y1) = view
    steps = f"perspective=x0='{x0}':y0='{y0}':x1='{x1}':y1='{y0}':x2='{x0}':y2='{y1}':x3='{x1}':y3='{y1}':interpolation=linear:sense=source:eval=frame,crop={w}:{h}:0:0"
    once = f'scale={wide}:{high}'
    pad = f',pad={all_wide}:{all_high}:{left}:{top}:color=' if (all_wide, all_high) != (wide, high) else ''
    if s['fit'] == 'blur' and not follows:
        return once, (f'split=2[behind{name}][before{name}];{_blurred(plan, name)};[before{name}]format=yuva420p{pad and pad + "black@0"},{steps},setsar=1[whole{name}];'
                      f'[wide{name}][whole{name}]overlay=0:0:format=yuv444')
    return once, (pad and pad[1:] + s['color'] + ',') + steps


def _way(segment, side, scale, fps):
    """The beginning of an FFmpeg sum for a clip that glides: how far it is from one pixel to the next in ``ld(1)``, and its place, from 0 to 1, in ``ld(2)``.

    The same as ``creator_composition.framing``, for the picture ``in``, which ``perspective`` counts from 1.
    """
    frame, whole = segment['frame'], max(0.001, segment.get('whole') or segment['duration'])
    begin, end = frame.get('span') or (0, 1)

    def between(key, by):
        return f"({frame[key] / by:.6f}+{(frame['to'][key] - frame[key]) / by:.6f}*ld(0))"
    steps = [f"clip((in-1)/{fps * whole:.6f}+{segment.get('passed', 0) / whole:.6f},0,1)", f'{begin}+{round(end - begin, 5)}*ld(0)', *(['ld(0)*ld(0)*(3-2*ld(0))'] if frame['ease'] == 'soft' else [])]
    return ''.join(f'st(0,{step});' for step in steps) + f"st(1,{scale:.6f}/{between('size', 1)});st(2,{between(side, 100)});"


@lru_cache(maxsize=256)
def _read_facts(path, changed):
    import export_size  # imported here, because only this needs it
    return export_size.inspect(path)


def _facts(path):
    try:
        return _read_facts(str(path), path.stat().st_mtime_ns)
    except OSError:
        return {}


def fitted(studio, within, folder=None, clip=None):
    """The filter that fits one picture of a clip into the frame, for a small frame of the project's shape that fits in ``within``."""
    width, height = model.frame_size(studio['settings'])
    scale = min(within[0] / width, within[1] / height)
    plan = _plan(studio, folder, (_even(width * scale), _even(height * scale)))
    return _fit(plan, crop=clip and plan.crop(plan.assets[clip['asset']], clip['source_start'], 1.0, 1, False), segment=clip)


def _stored(plan):
    """The steps that store a picture's or a plain colour's own colours as ``plan.matrix`` says, or nothing.

    FFmpeg would use the older colours (bt601), and players read an HD video that does not say so with the newer ones.
    """
    return f'scale=out_color_matrix={plan.matrix}:out_range=tv,format=yuv420p,{_labelled(plan)}' if plan.matrix else ''


def _labelled(plan, asset=None):
    """Say how a clip's colours are stored, and change nothing in it, or store them as the finished video does when the clip has them in another way."""
    matrix = (plan.labels or {}).get(plan.assets.get(asset, {}).get('copy_of', asset)) or plan.matrix
    if plan.reads == 'bt709' and matrix not in (None, 'bt709'):
        read_as = {'bt2020nc': 'bt2020', 'bt2020c': 'bt2020', 'bt470bg': 'bt470'}.get(matrix, matrix)
        return f'scale=in_color_matrix={read_as}:out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709,'
    return f'setparams=colorspace={matrix},' if matrix else ''


def _overlap(plan):
    """How long two clips can be seen together at a change."""
    if str(plan.settings.get('sequence_transition') or 'none') == 'none' or len(plan.segments) < 2:
        return 0.0
    return min(plan.transition_seconds, min(segment['duration'] for segment in plan.segments) * 0.4)


def _since(second, begin):
    """A second of a file, counted from where its reading begins."""
    return round(second - begin, 3) if begin else second


def _picture_at(second, fps):
    """The number of the picture nearest to a second. Exactly between two it is always the later one, also after a sum that is a hair off."""
    return math.floor(second * fps + 0.5 + 1e-4)


def _sequence_picture(plan, first=1):
    """The clip sequence joined into one picture. Returns the graph lines so far and the open chain. ``first`` is the number of its first input."""
    s, fps, segments = plan.settings, plan.fps, plan.segments
    transition = str(s.get('sequence_transition') or 'none')
    overlap = _overlap(plan) if plan.overlap is None else plan.overlap
    crossfade = transition in XFADE_TRANSITIONS and overlap >= 0.05
    graph, begins = [], {}
    for index, feed in enumerate(plan.feeds, start=first):
        begins.update(dict.fromkeys(feed.segments, feed.begin))
        graph.append(f'[{index}:v]split={len(feed.segments)}' + ''.join(f'[seqinput{number}]' for number in feed.segments))
    for number, segment in enumerate(segments):
        shown = round(segment['duration'] + (overlap if crossfade and number < len(segments) - 1 else 0.0), 3)
        # Counted from the clip's place in the whole video, so that no rounding adds up from clip to clip and the picture stays with the sound.
        count = _picture_at(segment['start'] + shown, fps) - _picture_at(segment['start'], fps)
        crop = plan.crop(plan.assets[segment['asset']], segment.get('source_start') or 0, _segment_speed(plan, segment), count, plan.repeats)
        fit, moving = _glide(plan, number, crop, segment, count) if _glides(plan, segment) else (_fit(plan, number, crop, segment), '')
        pictures = f'trim=end_frame={count}'
        if plan.assets.get(segment['asset'], {}).get('kind') == 'image':
            chain = f"[seqinput{number}]{_matched(plan, segment, still=True)}{fit},setsar=1,{_stored(plan)}loop=loop=-1:size=1:start=0,fps={fps},{pictures}{moving and ',' + moving},setsar=1,format=yuv420p,settb=1/{fps}"
        else:
            speed = _segment_speed(plan, segment)
            pts = f"{1.0/speed:.4f}*(PTS-STARTPTS)" if _differs(speed) else 'PTS-STARTPTS'
            chain = (f"[seqinput{number}]{_labelled(plan, segment['asset'])}trim=start={_since(segment.get('source_start', 0), begins[number])},setpts={pts},fps={fps},"
                     f"tpad=stop_mode=clone:stop_duration={shown},{pictures},{_matched(plan, segment)}{fit}{moving and ',' + moving},setsar=1,format=yuv420p,settb=1/{fps}")
            # After ``fps`` the times start at 0 and are even. Setting them once more would hide the frame rate from the steps that
            # join the clips, and another ``fps`` to say it again loses the last picture of every clip.
        if transition in ('fadeblack', 'fadewhite') and overlap >= 0.05:
            colour = 'black' if transition == 'fadeblack' else 'white'
            chain += '' if number == 0 and plan.begun else f",fade=t=in:st=0:d={overlap:.2f}:color={colour}"
            chain += f",fade=t=out:st={round(segment['duration']-overlap, 3):.2f}:d={overlap:.2f}:color={colour}"
        graph.append(chain + f"[vseg{number}]")
    if not crossfade:
        joined = ''.join(f'[vseg{number}]' for number in range(len(segments)))
        return graph, f"{joined}concat=n={len(segments)}:v=1:a=0,setsar=1"
    current = 'vseg0'
    offset = max(0.01, round(segments[0]['duration'], 3))
    # The part of a video begins on a whole picture, so its changes begin that hair later too, on the same picture as in the whole video.
    late = plan.lead - _picture_at(plan.lead, fps) / fps
    for number in range(1, len(segments)):
        graph.append(f"[{current}][vseg{number}]xfade=transition={transition}:duration={overlap:.2f}:offset={round(offset + late, 6) if late else offset}[xf{number}]")
        current = f'xf{number}'
        offset = round(offset + segments[number]['duration'], 3)
    return graph, f"[{current}]setsar=1"


def _matched(plan, segment, still=False):
    """The steps that match a clip's colours to another picture, or nothing."""
    if not segment.get('match'):
        return ''
    return colour_table.steps(plan.folder, colour_table.matched(segment['match']), None if still else plan.reads) + ','


def _clarity(plan, amount):
    """Make edges stand out from what lies around them. The preview does the same (``painter`` in captions_colour.js)."""
    more = round(0.6 * amount / 100, 3)
    return (f'split=2[sharp][round];[round]scale={_even(plan.width / 8)}:{_even(plan.height / 8)},gblur=sigma=4,scale={plan.width}:{plan.height},setsar=1[soft];'
            f"[sharp][soft]mix=inputs=2:weights='{1 + more:.3f} {-more:.3f}'")


def _single_picture(plan, background):
    """One background (a picture, a clip or a plain colour) for the whole video, as an open chain."""
    s, fps, duration = plan.settings, plan.fps, plan.duration
    limit = f",trim=duration={s['background_duration']}" if s['background_duration'] else ''
    crop = background and plan.crop(background, s['background_start'], s['background_speed'], math.ceil(duration * fps) + 1, s['loop'], s['background_duration'])
    if background and background['kind'] == 'image':
        return f'[1:v]{_fit(plan, crop=crop)},setsar=1,{_stored(plan)}loop=loop=-1:size=1:start=0,fps={fps}{limit},trim=duration={duration}'
    pts = f"{1.0/s['background_speed']:.4f}*(PTS-STARTPTS)" if _differs(s['background_speed']) else 'PTS-STARTPTS'
    return f"[1:v]{_labelled(plan, 'background') if background else _stored(plan)}setpts={pts},fps={fps}{limit},tpad=stop_mode=clone:stop_duration={duration},trim=duration={duration},{_fit(plan, crop=crop)},setsar=1"


def _zoom(plan):
    """The slow zoom and move over the whole video, as a chain suffix, or nothing."""
    s, fps = plan.settings, plan.fps
    moves = s['keyframe_end_x'] != s['x'] or s['keyframe_end_y'] != s['y']
    if not s['zoom'] and not moves:
        return ''
    frames = max(1, round(plan.duration * fps) - 1)
    amount = max(s['zoom'], 0.04 if moves else 0)
    begins = math.ceil(plan.window[0] * fps - 1e-6) if plan.window else 0  # the number of the first picture that comes in
    count = f'(on+{begins})' if begins else 'on'
    px = f"({s['x']/100}+({(s['keyframe_end_x']-s['x'])/100})*{count}/{frames})"
    py = f"({s['y']/100}+({(s['keyframe_end_y']-s['y'])/100})*{count}/{frames})"
    chain = f",zoompan=z='1+{amount}*{count}/{frames}':x='(iw-iw/zoom)*{px}':y='(ih-ih/zoom)*{py}':d=1:s={plan.width}x{plan.height}:fps={fps}"
    return f',setpts=PTS-STARTPTS{chain},setpts=PTS+{begins}/{fps}/TB' if begins else chain


def _look(plan):
    """Slow zoom, colour, effects, blur, tint and the fade at each end, as a chain suffix."""
    s, duration = plan.settings, plan.duration
    chain = _zoom(plan)
    if s['brightness'] != 0 or s['contrast'] != 1 or s['saturation'] != 1:
        chain += f",eq=brightness={s['brightness']}:contrast={s['contrast']}:saturation={s['saturation']}"
    grade = colour_table.parse(s['grade'])
    if colour_table.changes_colours(grade):
        chain += ',' + colour_table.steps(plan.folder, colour_table.apply(colour_table.identity(), grade), plan.reads)
    effects = model.video_fx_chain(s) if plan.bake_fx else []
    if effects and s['video_filter'] != 'none':
        effects[0] = colour_table.filter_steps(plan.folder, s['video_filter'], effects[0], plan.reads)
    if grade.get('clarity'):
        effects.insert(1 if effects and s['video_filter'] != 'none' else 0, _clarity(plan, grade['clarity']))
    for effect in effects:
        chain += f",{effect}"
    if s['blur']:
        chain += f",gblur=sigma={s['blur']}"
    if s['dim']:
        chain += f",drawbox=c=black@{s['dim']}:t=fill"
    if s['opacity']:
        chain += f",drawbox=c={s['overlay']}@{s['opacity']}:t=fill"
    if s['transition_in'] > 0:
        chain += f",fade=t=in:st=0:d={min(duration, s['transition_in'])}"
    if s['transition_out'] > 0:
        chain += f",fade=t=out:st={max(0, duration - s['transition_out'])}:d={min(duration, s['transition_out'])}"
    return chain


def _even(value):
    return max(2, round(value / 2) * 2)


def _add_layer_input(inputs, layer, media, folder):
    """Add the file a layer shows. A clip is read only from its chosen second and only for as long as it is shown."""
    name = model.local_asset(folder, media).name
    if media['kind'] == 'image':
        return inputs.add(name)  # one frame; the graph repeats it after it has been resized once
    decoder = ['-c:v', media['decoder']] if media.get('decoder') else []  # FFmpeg's own WebM decoder leaves out what is see-through
    if layer['loop']:
        return inputs.add(name, *decoder, '-stream_loop', '-1', '-t', str(round(layer['source_start'] + layer['duration'] * layer['speed'] + 1, 3)))
    return inputs.add(name, *decoder, *(['-ss', str(layer['source_start'])] if layer['source_start'] else []), '-t', str(round(layer['duration'] * layer['speed'], 3)))


SMOOTH_EDGE = 2  # see-through pixels put round a picture before it is turned, so that its edges come out smooth


def _turn(degrees, wide, high):
    """The steps that turn a picture of this size clockwise round its middle, and the size of what comes out.

    A quarter or half turn only moves pixels. Any other turn mixes neighbouring pixels: the picture gets a
    see-through rim first so that its edges are smooth, and its colours are weighted by how solid they are
    while they are mixed, or the rim would darken the edge.
    """
    if not degrees:
        return [], wide, high
    if abs(degrees) == 180:
        return ['hflip', 'vflip'], wide, high
    if abs(degrees) == 90:
        return ['transpose=' + ('clock' if degrees > 0 else 'cclock')], high, wide
    padded = caption_layers.Box(0, 0, wide + 2 * SMOOTH_EDGE, high + 2 * SMOOTH_EDGE)
    holds = caption_layers.turned(padded, degrees)
    # As many pixels more as keep the picture's middle on the middle of what comes out.
    out_wide = padded.width + 2 * math.ceil((holds.width - padded.width) / 2)
    out_high = padded.height + 2 * math.ceil((holds.height - padded.height) / 2)
    return ['format=gbrap', 'premultiply=inplace=1', f'pad=iw+{2 * SMOOTH_EDGE}:ih+{2 * SMOOTH_EDGE}:{SMOOTH_EDGE}:{SMOOTH_EDGE}:color=black@0',
            f'rotate={math.radians(degrees):.6f}:ow={out_wide}:oh={out_high}:c=black@0', 'unpremultiply=inplace=1', 'format=rgba'], out_wide, out_high


def keeping_see_through(look, label):
    """A chain that puts a colour filter on a picture and leaves its see-through parts as they are; most filters would lose them."""
    return (f'format=rgba,split[{label}c][{label}s];[{label}s]alphaextract[{label}a];[{label}c]{look},format=rgba[{label}l];'
            f'[{label}l][{label}a]alphamerge')


def _key_steps(key, name, see_through):
    """A chain that takes one colour away. ``static/captions_layer_key.js`` does the same sums in the preview.

    The amount that stays is worked out on one copy of the picture, and the screen's light is taken off another: a green
    screen's light is the green that is more than both the red and the blue.
    """
    edge = f"similarity={max(key['near'], 0.00001)}:blend={key['soft']}"
    if key['tint']:  # the tint is given as U and V: from red, green and blue the filter would work out a slightly different one
        find = f"format=yuva444p,chromakey=color=0x80{key['tint'][0]:02X}{key['tint'][1]:02X}:yuv=1:{edge}"
    else:
        find = 'format=rgba,colorkey=color=0x' + ''.join(f'{part:02X}' for part in key['colour']) + ':' + edge
    lines = [f"format=gbrap,split={3 if see_through else 2}[{name}ka][{name}kb]" + (f'[{name}kc]' if see_through else ''),
             f'[{name}ka]{find},alphaextract[{name}kd]']
    solid = f'{name}kd'
    if see_through:
        lines += [f'[{name}kc]alphaextract[{name}ke]', f'[{name}kd][{name}ke]blend=all_mode=multiply[{name}kf]']
        solid = f'{name}kf'
    if key['spill']:
        much, other = ('green', 'blue') if key['spill'] == 'green' else ('blue', 'green')
        planes = {much: f'{name}less', other: f'{name}{other}2'}
        lines += [f'[{name}kb]format=gbrp,extractplanes=r+g+b[{name}red][{name}green][{name}blue]',
                  f'[{name}red]split[{name}red1][{name}red2]', f'[{name}{other}]split[{name}{other}1][{name}{other}2]',
                  f'[{name}red1][{name}{other}1]blend=all_mode=lighten[{name}most]', f'[{name}{much}][{name}most]blend=all_mode=darken[{name}less]',
                  f"[{planes['green']}][{planes['blue']}][{name}red2]mergeplanes=map0s=0:map1s=1:map2s=2:format=gbrp[{name}kz]"]
    else:
        lines.append(f'[{name}kb]format=gbrp[{name}kz]')
    return ';'.join([*lines, f'[{name}kz][{solid}]alphamerge'])


def _colour_steps(layer):
    """Brightness, contrast and colour strength, by the very sums a browser window uses, in the same order."""
    steps, k, c, s = [], layer['brightness'], layer['contrast'], layer['saturation']
    if k != 1 or c != 1:
        value = f'clip(clip(val*{k},0,255)*{c}+{round(127.5 * (1 - c), 4)},0,255)'
        steps.append(f"lutrgb=r='{value}':g='{value}':b='{value}'")
    if s != 1:
        red, green, blue = (round(weight * (1 - s), 6) for weight in (0.213, 0.715, 0.072))
        rows = [(red + s, green, blue), (red, green + s, blue), (red, green, blue + s)]
        steps.append('colorchannelmixer=' + ':'.join(f'{to}{of}={value:.6f}' for to, row in zip('rgb', rows) for of, value in zip('rgb', row)))
    return steps


def _rounded(wide, high, inset, radius, turn=0, box=None):
    """An FFmpeg sum for how much of a pixel lies inside a rounded box in the middle of a picture, from 0 to 1.

    ``box`` is the size of the box when the picture is larger than it, and ``turn`` how far the box is turned, in degrees.
    """
    across, down = box or (wide, high)
    x, y = f'(X+0.5-{wide / 2})', f'(Y+0.5-{high / 2})'
    if turn:
        cos, sin = round(math.cos(math.radians(turn)), 6), round(math.sin(math.radians(turn)), 6)
        x, y = f'({x}*{cos}+{y}*{sin})', f'({y}*{cos}-{x}*{sin})'
    round_x, round_y = f'(abs({x})-{round(across / 2 - inset - radius, 3)})', f'(abs({y})-{round(down / 2 - inset - radius, 3)})'
    return f'clip(0.5+{round(radius, 3)}-hypot(max({round_x},0),max({round_y},0))-min(max({round_x},{round_y}),0),0,1)'


def _one_picture(wide, high, colour, see_through):
    """A single generated picture of one colour; ``see_through`` is a sum from 0 to 1 for each pixel."""
    return f"color=c={colour}:s={wide}x{high}:r=1:d=1,format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='255*{see_through}'"


def _curve(points, value, time):
    """An FFmpeg sum for a value that glides from point to point (``place_at`` in caption_layers.py). ``time`` counts from the layer's start."""
    sums = f'{points[-1][value]}'
    for before, after in reversed(list(zip(points, points[1:]))):
        if before[value] == after[value]:
            step = f'{before[value]}'
        else:
            share = f"(({time}-{before['t']})/{round(after['t'] - before['t'], 3)})"
            step = f"{before[value]}+{round(after[value] - before[value], 3)}*{share}*{share}*(3-2*{share})"
        sums = f"if(lt({time},{after['t']}),{step},{sums})"
    first = points[0]
    return f"if(lt({time},{first['t']}),{first[value]},{sums})" if len(points) > 1 else sums


FOLLOWS = 0.4  # how far, in pixels, the way of a crop that follows a face may be made simpler
LEAVES = 0.04  # how far, in % of the frame, a followed path may be made simpler: less than half a pixel


def _simpler(times, values, near):
    """The numbers of the points that a line has to go through to stay this near to all of them."""
    kept, open_parts = {0, len(times) - 1}, [(0, len(times) - 1)]
    while open_parts:
        first, last = open_parts.pop()
        if last - first < 2:
            continue
        between = np.interp(times[first:last + 1], [times[first], times[last]], [values[first], values[last]])
        off = np.abs(values[first:last + 1] - between)
        worst = first + int(off.argmax())
        if off[worst - first] > near:
            kept.add(worst)
            open_parts += [(first, worst), (worst, last)]
    return sorted(kept)


def _tree(times, values, time):
    """An FFmpeg sum for a line through many points. It asks for the half, the quarter and so on, so a long path takes few steps."""
    if len(times) == 1:
        return f'{values[0]:g}'
    if len(times) == 2:
        slope = (values[1] - values[0]) / (times[1] - times[0])
        return f'{values[0]:g}' if not slope else f'({values[0]:g}+{slope:.6g}*({time}-{times[0]:.5f}))'
    middle = len(times) // 2
    return f'if(lt({time},{times[middle]:.5f}),{_tree(times[:middle + 1], values[:middle + 1], time)},{_tree(times[middle:], values[middle:], time)})'


class Followed:
    """The path of a layer that follows something, as points for every picture it is on, and when it is not there."""

    def __init__(self, layer):
        path, follow, end = layer['path'], layer['follow'], layer['start'] + layer['duration']
        step, first, last = 1 / path['rate'], (layer['start'] - follow['since']) * path['rate'], (end - follow['since']) * path['rate']
        times = []
        for number in range(math.floor(first), math.ceil(last) + 1):
            at = follow['since'] + number * step
            times.append(at)
            if number + 1 in path['cuts'] or 0 <= number < len(path['size']) - 1 and bool(path['size'][number]) != bool(path['size'][number + 1]):
                times += [at + 0.747 * step, at + 0.7501 * step]  # it jumps there, and never slides across a cut
        self.points, self.gone, since = [], [], None
        for time in times:
            place = caption_layers.followed(layer, time)
            if place is None:
                since = time if since is None else since
                place = {**(self.points[-1] if self.points else dict(x=50, y=50, width=layer['width'], rotation=0))}
            elif since is not None:
                self.gone.append((round(since, 4), round(time, 4)))
                since = None
            self.points.append({**place, 't': round(time - layer['start'], 5)})
        if since is not None:
            self.gone.append((round(since, 4), round(end + 1, 4)))
        self.lines = {}

    def curve(self, value, time):
        if value not in self.lines:
            times, values = np.array([point['t'] for point in self.points]), np.array([point[value] for point in self.points], float)
            kept = _simpler(times, values, LEAVES * (5 if value == 'rotation' else 1))
            self.lines[value] = times[kept].tolist(), [round(one, 3) for one in values[kept].tolist()]
        times, values = self.lines[value]
        return _tree(times, values, time)


class Motion:
    """How a layer moves while it is on screen, as FFmpeg sums. ``pose`` in caption_layers.py is the same in plain numbers."""

    def __init__(self, layer, media, width, height):
        self.layer, self.size = layer, (width, height)
        self.followed = Followed(layer) if layer.get('path') else None
        self.points, moves = self.followed.points if self.followed else caption_layers.path(layer), caption_layers.comes_and_goes(layer, media, width, height)
        self.moves = [(move, gone) for move, gone in ((moves['enter'], '{t}'), (moves['leave'], f"({layer['duration']}-{{t}})")) if move['kind'] != 'none']
        self.grows = any(point['width'] != self.points[0]['width'] for point in self.points) or any(move['kind'] in ('pop', 'zoom') for move, _ in self.moves)
        self.turns = any(point['rotation'] != self.points[0]['rotation'] for point in self.points)
        self.travels = any(point[side] != self.points[0][side] for point in self.points for side in 'xy') or any(move['x'] or move['y'] for move, _ in self.moves)
        # The layer is drawn once at its largest size and only ever made smaller.
        self.largest = max(point['width'] for point in self.points) / layer['width'] * (1.1 if any(move['kind'] == 'pop' for move, _ in self.moves) else 1)

    @property
    def stays(self):
        return not (self.grows or self.turns or self.travels) and self.points[0]['width'] == self.layer['width']

    def _curve(self, value, time):
        return self.followed.curve(value, time) if self.followed else _curve(self.points, value, time)

    @staticmethod
    def _rest(move, gone):
        return f"max(0,1-max(0,{gone})/{round(move['seconds'], 4)})"

    def scale(self, time):
        """The size at a moment, as a share of the size it is drawn at."""
        sums = [f"({self._curve('width', time)})/{round(self.layer['width'] * self.largest, 4)}"]
        for move, gone in self.moves:
            rest = self._rest(move, gone.format(t=time))
            if move['kind'] == 'pop':
                sums.append(f'max(0,1-{caption_layers.POP + 1}*pow({rest},3)+{caption_layers.POP}*pow({rest},2))')
            elif move['kind'] == 'zoom':
                sums.append(f'(1-pow({rest},3))')
        return '*'.join(sums)

    def angle(self, time):
        return f"({self._curve('rotation', time)})*PI/180"

    def centre(self, side, time):
        """Where the middle is at a moment, in pixels from the left or the top."""
        size = self.size[side == 'y']
        sums = [f'{size}*({self._curve(side, time)})/100']
        for move, gone in self.moves:
            if move[side]:
                sums.append(f"{round(move[side], 2)}*pow({self._rest(move, gone.format(t=time))},3)")
        return '+'.join(sums)


def _moving(motion, wide, high):
    """The steps that turn and size a finished picture from frame to frame, and how to place it. A turn does not depend on the size, so it comes first."""
    steps = []
    if motion.turns:
        side = 2 * math.ceil(math.hypot(wide, high) / 2) + 2 * SMOOTH_EDGE
        steps += ['format=gbrap', 'premultiply=inplace=1', f'pad=iw+{2 * SMOOTH_EDGE}:ih+{2 * SMOOTH_EDGE}:{SMOOTH_EDGE}:{SMOOTH_EDGE}:color=black@0',
                  f"rotate='{motion.angle('t')}':ow={side}:oh={side}:c=black@0", 'unpremultiply=inplace=1', 'format=rgba']
        wide = high = side
    if motion.grows or motion.largest != 1:
        size = motion.scale('t')
        steps.append(f"scale=w='max(2,round({wide}*{size}))':h='max(2,round({high}*{size}))':eval=frame")
    return steps


def _layer(layer, media, index, number, width, height, fps, begins=0):
    """One layer, drawn as its numbers say, then moved to its time.

    In this order: its key colour taken away, its colour filter, the cut, its size, mirrored, its colours, border and corners, shadow, turned, see-through, faded.
    A window draws the same things in the same order (``place`` in ``static/captions_layer_editor.js``). A layer that moves is drawn at
    its largest size, as on a larger frame, and the finished picture is then turned, sized and placed anew for every frame.
    """
    motion = Motion(layer, media, width, height)
    if not motion.stays:
        width, height = width * motion.largest, height * motion.largest
    box = caption_layers.box(layer, media, width, height)
    wide, high = max(2, round(box.width)), max(2, round(box.height))
    video, name = media['kind'] == 'video', f'layer{number}'
    steps = []
    if video:
        if layer['loop'] and layer['source_start']:
            steps.append(f"trim=start={layer['source_start']}")
        speed = '' if layer['speed'] == 1 else f"/{layer['speed']}"
        steps += [f'setpts=(PTS-STARTPTS){speed}' if speed else 'setpts=PTS-STARTPTS', f'fps={fps}', *([f'trim=start={begins}'] if begins else []),
                  *([f"setparams=colorspace={media['matrix']}"] if media.get('matrix') else [])]
    left, right, top, bottom = (layer[f'crop_{side}'] / 100 for side in ('left', 'right', 'top', 'bottom'))
    look, key = model.VIDEO_FILTERS[layer['filter']], caption_layers.key_of(layer)
    own_see_through = not video or bool(media.get('see_through'))
    see_through = own_see_through or bool(key)
    if look or key:
        # The filter belongs to the whole picture, as in the preview copy: a vignette darkens the picture's corners, not those of the cut.
        whole = max(2, round(wide / (1 - left - right))), max(2, round(high / (1 - top - bottom)))
        steps += [f'scale={whole[0]}:{whole[1]}', 'setsar=1']
        if key:
            steps.append(_key_steps(key, name, own_see_through))
        if look:
            steps.append(keeping_see_through(look, name) if see_through else look)
    if left or right or top or bottom:
        steps.append(f'crop=iw*{1 - left - right:.6f}:ih*{1 - top - bottom:.6f}:iw*{left:.6f}:ih*{top:.6f}')
    # A JPG is stored in the full range of colours, a video hardly ever. If the layer still said so, FFmpeg would store the video under it that way too.
    steps += [f'scale={wide}:{high}', 'setsar=1', 'format=rgba', 'setparams=range=unspecified']
    if layer['mirror']:
        steps.append('hflip')
    steps += _colour_steps(layer)
    chain = f'[{index}:v]' + ','.join(steps)
    radius, border = caption_layers.corner(layer, box), min(layer['border'] / 100 * width, min(wide, high) / 2)
    if border:
        inside = _rounded(wide, high, border, max(0, radius - border))
        chain += (f'[{name}p];{_one_picture(wide, high, "0x" + layer["border_color"][1:], f"(1-{inside})")}[{name}b];'
                  f'[{name}p][{name}b]overlay=format=auto,format=rgba')
    if radius:
        mask = f"color=c=black:s={wide}x{high}:r=1:d=1,format=gray,geq=lum='255*{_rounded(wide, high, 0, radius)}'"
        if not see_through:
            chain += f'[{name}r];{mask}[{name}m];[{name}r][{name}m]alphamerge'
        else:
            chain += (f'[{name}r];{mask}[{name}m];[{name}r]split[{name}c][{name}s];[{name}s]alphaextract[{name}a];'
                      f'[{name}a][{name}m]blend=all_mode=multiply[{name}k];[{name}c][{name}k]alphamerge')
    if layer['shadow'] > 0:
        soft, (aside, fall) = width * caption_layers.SHADOW_SOFT, caption_layers.shadow_fall(layer, width)
        room = math.ceil(3 * soft + width * caption_layers.SHADOW_FALL)
        dark = round(layer['shadow'] / 100 * caption_layers.SHADOW_DARKEST, 4)
        # The outline of a video that is not see-through never changes, so its shadow is drawn once.
        once = '' if see_through else 'trim=end_frame=1,'
        again = '' if see_through else f',loop=loop=-1:size=1:start=0,fps={fps}'
        chain += (f'[{name}o];[{name}o]split[{name}f][{name}g];'
                  f'[{name}g]{once}pad=iw+{2 * room}:ih+{2 * room}:{room + round(aside)}:{room + round(fall)}:color=black@0,'
                  f'colorchannelmixer=rr=0:gg=0:bb=0:aa={dark},format=gbrap,gblur=sigma={round(soft, 3)}:planes=8,format=rgba{again}[{name}d];'
                  f'[{name}d][{name}f]overlay=x={room}:y={room}:format=auto:shortest=1,format=rgba')
        wide, high = wide + 2 * room, high + 2 * room
    steps = []
    if not motion.turns:
        steps, wide, high = _turn(motion.points[0]['rotation'], wide, high)
    if layer['opacity'] < 1:
        steps.append(f"colorchannelmixer=aa={layer['opacity']}")
    if not video:
        steps += ['loop=loop=-1:size=1:start=0', f'fps={fps}', *([f'trim=start={begins}'] if begins else [])]
    if not motion.stays:
        steps += _moving(motion, wide, high)
    steps.append(f"trim={'end' if begins else 'duration'}={layer['duration']}")
    steps += _fade_steps(layer)
    steps.append(f"setpts=PTS+{layer['start']}/TB")
    centre_x, centre_y = box.left + box.width / 2, box.top + box.height / 2
    x, y = str(round(centre_x - wide / 2)), str(round(centre_y - high / 2))
    if not motion.stays:
        since = f"(t-{layer['start']})"
        x, y = f"round({motion.centre('x', since)}-w/2)", f"round({motion.centre('y', since)}-h/2)"
    return Overlay(name, ','.join([chain, *steps]), x, y, layer['start'], round(layer['start'] + layer['duration'], 3), layer['blend'],
                   tuple(motion.followed.gone) if motion.followed else ())


def _fade_steps(layer):
    steps = []
    if layer['fade_in'] > 0:
        steps.append(f"fade=t=in:st=0:d={layer['fade_in']}:alpha=1")
    if layer['fade_out'] > 0:
        steps.append(f"fade=t=out:st={round(layer['duration'] - layer['fade_out'], 3)}:d={layer['fade_out']}:alpha=1")
    return steps


def _blur_box(layer, number, width, height, fps, begins=0):
    """A box that blurs what lies under it. Its chain starts from a copy of the picture under it, which ``place_on_top`` hands over."""
    media = caption_layers.file_of(layer, {}, width, height)
    box = caption_layers.box(layer, media, width, height)
    motion = Motion(layer, media, width, height)
    if not motion.stays:
        return _moving_blur_box(layer, motion, box, number, width, height, fps, begins)
    holds, name = caption_layers.turned(box, layer['rotation']), f'layer{number}'
    # Only the part of the frame that holds the box is blurred.
    left, top = max(0, math.floor(holds.left / 2) * 2), max(0, math.floor(holds.top / 2) * 2)
    right, bottom = min(width, math.ceil((holds.left + holds.width) / 2) * 2), min(height, math.ceil((holds.top + holds.height) / 2) * 2)
    if right - left < 2 or bottom - top < 2:
        return None  # it lies outside the picture
    wide, high = right - left, bottom - top
    centre_x, centre_y = box.left + box.width / 2 - left, box.top + box.height / 2 - top
    # The box is drawn round the middle of a larger picture and the part needed is cut out, so one sum serves for every box.
    full = [2 * math.ceil(max(at, size - at)) for at, size in ((centre_x, wide), (centre_y, high))]
    shape = _rounded(*full, 0, caption_layers.corner(layer, box), layer['rotation'], (box.width, box.height))
    x, y = round(full[0] / 2 - centre_x, 3), round(full[1] / 2 - centre_y, 3)
    shape = shape.replace('X+', f'X+{x}+').replace('Y+', f'Y+{y}+')
    start, end = layer['start'], round(layer['start'] + layer['duration'], 3)
    mask = f"color=c=black:s={wide}x{high}:r=1:d=1,format=gray,geq=lum='{round(255 * layer['opacity'], 3)}*{shape}'"
    steps = [f'trim=start={start}:end={end}', f'setpts=PTS-{start}/TB' if begins else 'setpts=PTS-STARTPTS', f'crop={wide}:{high}:{left}:{top}',
             f"gblur=sigma={round(width * caption_layers.softness(layer), 3)}", 'format=rgba']
    chain = ','.join(steps) + f'[{name}p];{mask}[{name}m];[{name}p][{name}m]alphamerge'
    return Overlay(name, ','.join([chain, *_fade_steps(layer), f'setpts=PTS+{start}/TB']), str(left), str(top), start, end, 'blur')


def _moving_blur_box(layer, motion, box, number, width, height, fps, begins=0):
    """A blur box that moves: the whole picture is blurred, and shown only where a white copy of the box is at that moment."""
    name, start, end = f'layer{number}', layer['start'], round(layer['start'] + layer['duration'], 3)
    wide, high = max(2, round(box.width * motion.largest)), max(2, round(box.height * motion.largest))
    shape = _rounded(wide, high, 0, caption_layers.corner(layer, box) * motion.largest)
    turn, turned_wide, turned_high = ([], wide, high) if motion.turns else _turn(motion.points[0]['rotation'], wide, high)
    still = [_one_picture(wide, high, 'white', shape), *turn, 'loop=loop=-1:size=1:start=0', f'fps={fps}', *_moving(motion, turned_wide, turned_high),
             f"trim=duration={layer['duration']}"]
    lines = [f"trim=start={start}:end={end},setpts={f'PTS-{start}/TB' if begins else 'PTS-STARTPTS'},"
             f"gblur=sigma={round(width * caption_layers.softness(layer), 3)},format=rgba[{name}p]",
             ','.join(still) + f'[{name}a]', f"color=c=black:s={width}x{height}:r={fps}:d={layer['duration']},format=gbrp[{name}b]",
             f"[{name}b][{name}a]overlay=x='round({motion.centre('x', 't')}-w/2)':y='round({motion.centre('y', 't')}-h/2)':format=gbrp,"
             f"extractplanes=g,lut=y='val*{layer['opacity']}'[{name}m]"]
    chain = ';'.join(lines) + f';[{name}p][{name}m]alphamerge'
    return Overlay(name, ','.join([chain, *_fade_steps(layer), f'setpts=PTS+{start}/TB']), '0', '0', start, end, 'blur', tuple(motion.followed.gone) if motion.followed else ())


def _layer_sound(layer, index):
    """The open chain of one layer's sound: its part of the file, at its volume, with the layer's fades, put at its time."""
    steps = [f"[{index}:a]" + (f"atrim=start={layer['source_start']}," if layer['loop'] and layer['source_start'] else '') + 'asetpts=PTS-STARTPTS',
             *model.audio_fx_chain(layer), *([_segment_tempo(layer['speed']).rstrip(',')] if _differs(layer['speed']) else []), AS_HEARD, f"atrim=duration={layer['duration']}", f"volume={layer['volume']}"]
    if layer['fade_in'] > 0:
        steps.append(f"afade=t=in:st=0:d={layer['fade_in']}")
    if layer['fade_out'] > 0:
        steps.append(f"afade=t=out:st={round(layer['duration'] - layer['fade_out'], 3)}:d={layer['fade_out']}")
    # Counting the samples again makes the silence before the sound part of it, so a later cut keeps the sound at its time.
    return ','.join([*steps, f"adelay={round(layer['start'] * 1000)}:all=1", 'asetpts=N/SR/TB'])


def add_layers(inputs, layers, media, folder, width, height, fps, window=None, picture=True, sound=True, total=None):
    """Add the file of every layer that is seen or heard to the inputs.

    Returns the things to lay over the picture, from the back to the front, and the open chain of each layer's sound.
    With a ``window`` only what is seen from its first second to its last is drawn. ``picture`` and ``sound`` leave out the other half.
    ``total`` is how long a video is whose own pictures are used as they are: the last of them can come a hair after that.
    """
    overlays, sounds = [], []
    for layer in layers:
        layer = caption_layers.with_track(layer, folder)
        inside = picture and not (window and (layer['start'] >= window[1] or layer['start'] + layer['duration'] <= window[0]))
        begins = round(max(0.0, window[0] - layer['start']), 3) if window else 0  # seconds of the layer that lie before the window
        if layer['kind'] == 'blur':
            box = _blur_box(layer, len(overlays), width, height, fps, begins) if inside and not layer['hidden'] else None
            if box:
                box.stays = bool(total) and layer['start'] + layer['duration'] > total - LAST_PICTURE
                overlays.append(box)
            continue
        source = media[layer['media']]
        seen, heard = inside and layer['kind'] != 'audio' and not layer['hidden'], sound and caption_layers.heard(layer, source)
        if not seen and not heard:
            continue
        index = _add_layer_input(inputs, layer, source, folder)
        if seen:
            # A picture or two early, so that the one that is still seen when the window begins is there on its first picture.
            overlays.append(_layer(layer, source, index, len(overlays), width, height, fps, round(max(0.0, begins - 2 / fps), 3)))
            overlays[-1].behind = bool(layer.get('behind'))
        if seen and total and layer['start'] + layer['duration'] > total - LAST_PICTURE:
            overlays[-1].stays = True
        if heard:
            sounds.append(_layer_sound(layer, index))
    return overlays, sounds


LAST_PICTURE = 0.05  # seconds: a layer that ends this close to the end of the video lasts to its end
# For each way to blend, the colour that changes nothing.
BLENDS = {'screen': 'black', 'multiply': 'white', 'overlay': '0x808080'}


def place_on_top(picture, overlays, size, fps, matrix=None, begins=0):
    """Close the picture chain and lay each overlay over it in order; the last one writes ``[bg]``.

    ``matrix`` names the colour matrix of a picture that does not say it, so that the overlays' colours are stored the way a
    player will read them. It only labels the picture and changes nothing in it.
    """
    if not overlays:
        return [picture + '[bg]']
    if matrix:
        picture += f',setparams=colorspace={matrix}'
    # A blend works in RGB. Back from there FFmpeg takes the older colours (bt601) unless it is told, and the whole video would change a little.
    stored = f'scale=out_color_matrix={matrix}:out_range=tv,format=yuv420p,setparams=colorspace={matrix}' if matrix else 'format=yuv420p'
    graph = [picture + '[bg0]']
    under = 'bg0'
    for number, overlay in enumerate(overlays):
        last = number == len(overlays) - 1
        over = 'bg' if last else 'bg_mid' if number == 0 else f'bg_mid{number + 1}'
        end, then = (round(overlay.end + 1, 3), 'repeat') if overlay.stays else (overlay.end, 'pass')
        label, chain, shown = overlay.label, overlay.chain, f"enable='between(t,{overlay.start},{end})" + ''.join(f'*(1-gte(t,{first})*lt(t,{last}))' for first, last in overlay.gone) + "'"
        if overlay.blend == 'blur':
            graph.append(f'[{under}]split[{label}u][{label}v]')
            chain, under = f'[{label}v]{chain}', f'{label}u'
        graph.append(f'{chain}[{label}]')
        if overlay.blend in BLENDS:
            # The layer is laid on a sheet of the colour that changes nothing, so its see-through parts and its fades let the picture be.
            # The picture under it is the first input of the blend: that one passes unchanged when the layer is not on screen.
            graph.append(f'color=c={BLENDS[overlay.blend]}:s={size[0]}x{size[1]}:r={fps}:d={end}' + (f',trim=start={begins}' if begins else '') + f',format=gbrp[{label}n]')
            graph.append(f"[{label}n][{label}]overlay=x='{overlay.x}':y='{overlay.y}':{shown}:format=gbrp:eof_action={then},format=gbrp[{label}w]")
            graph.append(f'[{under}]format=gbrp[{label}u]')
            graph.append(f'[{label}u][{label}w]blend=all_mode={overlay.blend}:{shown}:eof_action={then},{stored}[{over}]')
        else:
            graph.append(f"[{under}][{label}]overlay=x='{overlay.x}':y='{overlay.y}':{shown}:eof_action={then}[{over}]")
        under = over
    return graph


def mix(labels, output):
    """One graph line that adds sounds together, as long as the first of them, and keeps the total from crackling."""
    joined = ''.join(f'[{label}]' for label in labels)
    return f'{joined}amix=inputs={len(labels)}:duration=first:normalize=0,{LIMITER}[{output}]'


def _person(plan, inputs, person):
    """Where the person is on every picture of the video, as graph lines that end in ``[person_mask]``: white is the person.

    The grey videos (person_mask.py) go exactly the way of the clips they were made from: the same cuts, speeds, changes, fit and zoom.
    """
    s, files, segments, assets = plan.settings, person['entries'], [], {'nobody': dict(kind='image', file='')}
    seen = plan.segments or [dict(asset='background', start=0.0, duration=plan.duration, speed=s['background_speed'], source_start=s['background_start'])]
    for segment in seen:
        file = plan.assets[segment['asset']]['file']
        entry, second = files.get(file), segment.get('source_start') or 0.0
        found = bool(entry) and (entry['kind'] == 'image' or second >= entry['begin'] - 0.02)
        if found:
            film, since = plan.assets[segment['asset']].get('film') or (file, 0)
            assets['person:' + file] = dict(kind=entry['kind'], file=entry['mask'], length=entry['length'], film=(film, since + (entry['begin'] if entry['kind'] == 'video' else 0)))
        segments.append(dict(asset='person:' + file if found else 'nobody', start=segment['start'], duration=segment['duration'], speed=segment.get('speed') or 1.0,
                             source_start=round(max(0.0, second - entry['begin']), 5) if found and entry['kind'] == 'video' else 0.0, **({'linked': True} if segment.get('linked') else {}),
                             **({key: segment[key] for key in ('frame', 'passed', 'whole') if key in segment} if found else {})))
    # Beside a clip there is nobody, so bars and the blurred copy are black here.
    changes = 'none' if str(s.get('sequence_transition')) in ('fadeblack', 'fadewhite') else s.get('sequence_transition')
    mask = replace(plan, settings={**s, 'fit': 'fill' if s['fit'] == 'fill' else 'fit', 'color': '#000000', 'sequence_transition': changes}, assets=assets, segments=segments, matrix=None, labels=None, divider='black',
                   whole=segments if plan.whole else None, overlap=None if plan.overlap is None else plan.overlap if changes != 'none' else 0.0)
    first = None
    for feed in mask.feeds:
        asset, used = assets[feed.asset], [segments[number] for number in feed.segments]
        if feed.asset == 'nobody':
            number = inputs.add('color=c=black:s=64x64:r=1:d=1', '-f', 'lavfi')
        elif asset['kind'] == 'image':
            number = inputs.add(asset['file'])
        else:
            longest = max(one['source_start'] + (one['duration'] + 2) * max(1.0, one['speed']) for one in used)
            number = inputs.add(asset['file'], *feed.options, '-t', str(round(longest - feed.begin + 0.5, 3)))
        first = number if first is None else first
    graph, picture = _sequence_picture(mask, first)
    if plan.rest and plan.segments:
        picture += f',tpad=stop_mode=add:stop_duration={plan.rest + 0.1:.3f}:color=black'
    if plan.lead:
        picture += f',setpts=PTS+{_picture_at(plan.lead, plan.fps)}/{plan.fps}/TB'
    if plan.window:
        picture += f',trim=start={max(0, plan.window[0] - 0.0005):.4f}:end={plan.window[1] - 0.0005:.4f}'
    # The names in this part of the graph are kept apart from those of the clips themselves.
    return [re.sub(r'\[((?:vseg|seqinput|xf|stack[a-z]+)\d+)\]', r'[person_\1]', line) for line in [*graph, picture + _zoom(plan) + ',scale=in_range=tv:out_range=pc,format=gray[person_mask]']]


def with_person(picture, overlays, person, mask, size, fps, matrix=None, begins=0):
    """As ``place_on_top``, but what is ``behind``, and the captions of ``person``, lie between the picture and the person in it."""
    if not person:
        return place_on_top(picture, overlays, size, fps, matrix, begins)
    behind = place_on_top('[all_words]null', [one for one in overlays if one.behind], size, fps, matrix, begins)
    words = [re.sub(r'\[(bg\w*)\]', r'[back_\1]', line) for line in behind]
    if matrix:
        picture += f',setparams=colorspace={matrix}'  # said for both, or the person can come back in slightly other colours than the picture around it
    return [f'{picture},split=2[all_words][all_person]', *words, *mask, '[all_person][person_mask]alphamerge[person]',
            f"[back_bg]{person['subtitles'] or 'null'}[worded]",
            *place_on_top('[worded][person]overlay=eof_action=pass,format=yuv420p', [one for one in overlays if not one.behind], size, fps, matrix, begins)]


def _finish(plan):
    """Name the final sound and picture; the visualizer, when on, is drawn from the finished mix."""
    s = plan.settings
    if not s['visualizer']:
        return ['[mix]anull[aout]', '[bg]null[out]']
    height = _even(plan.height * (s['visualizer_height'] / 100))
    y = '0' if s['visualizer_position'] == 'top' else '(H-h)/2' if s['visualizer_position'] == 'center' else 'H-h'
    colour = '0x' + str(s['visualizer_color'])[1:]
    if s['visualizer_style'] == 'spectrum':
        wave = f"[vis]volume={s['visualizer_sensitivity']},showfreqs=s={plan.width}x{height}:mode=bar:ascale=sqrt:fscale=log:win_size=2048:rate={plan.fps}:colors={colour}[wave]"
    else:
        wave = f"[vis]volume={s['visualizer_sensitivity']},showwaves=s={plan.width}x{height}:mode=cline:rate={plan.fps}:colors={colour}:scale=sqrt[wave]"
    return ['[mix]asplit=2[aout][vis]', wave, f'[bg][wave]overlay=0:{y}:shortest=1[out]']


def _encoder(quality):
    try:
        from assets import hwaccel
        return hwaccel.get_video_encoder_args(codec='h264', quality=quality)
    except Exception:
        return list(FALLBACK_ENCODER)


def _plan(studio, folder, size=None, fps=30, bake_fx=True):
    s = {**model.DEFAULTS, **studio['settings']}
    width, height = size or model.frame_size(s)
    segments, duration, cut = model.timeline(s, studio['assets'])
    plan = Plan(settings=s, assets=studio['assets'], folder=folder, width=width, height=height, fps=fps, bake_fx=bake_fx, duration=duration,
                segments=segments, cut=cut, follow=crop_follow.active(s), films=studio['assets'], transition_seconds=model.finite(float(s.get('sequence_transition_duration') or 0.5), 0.1, 2.0))
    _take_better_copies(plan)
    return plan


def _take_better_copies(plan):
    """Let the clips that have a better copy (clip_fixes.py) be read from it, as files of their own."""
    assets, segments = dict(plan.assets), []
    for segment in plan.segments:
        asset = plan.assets[segment['asset']]
        better = model.better_copy(segment, asset, plan.repeats)
        if better and (plan.folder / better['file']).is_file():
            assets['better:' + better['file']] = {**asset, 'file': better['file'], 'length': better['length'], 'film': (asset['file'], better['begin']), 'copy_of': segment['asset']}
            segment = {**segment, 'asset': 'better:' + better['file'], 'source_start': round(max(0, segment.get('source_start', 0) - better['begin']), 4)}
        segments.append(segment)
    if len(assets) > len(plan.assets):
        plan.assets, plan.segments, plan.sounding = assets, segments, plan.segments


def _add_music_input(plan, inputs):
    """Add the music track, if there is one that is heard. Returns its input number or None."""
    s, music = plan.settings, plan.assets.get('music')
    if music and float(s.get('music_volume', 0)) > 0 and float(s.get('music_offset', 0)) < plan.duration:
        return inputs.add(plan.file(music).name, *(['-stream_loop', '-1'] if s.get('music_loop', True) else []))
    return None


def _hears_clips(plan, background_has_audio):
    """Whether the picture clips' own sound is part of the mix."""
    background = None if plan.segments else plan.assets.get('background')
    return bool(background_has_audio and plan.settings['background_volume']
                and (plan.segments or bool(background and background.get('has_audio', background_has_audio))))


def sound_args(studio, folder, output, background_has_audio=False, layers=(), layer_media=None, window=None):
    """The FFmpeg arguments that write only the sound of a composition.

    Without a ``window`` it is written as speech recognition reads it: one channel, without the sound effects and the layers. With one it
    is what the export sounds like between those two seconds. It is worked out from the beginning, because echoes and music that steps
    back depend on what came before; for a sound alone that is quick.
    """
    plan, inputs = _plan(studio, folder, bake_fx=bool(window)), Inputs()
    plan.sound_only = True
    inputs.add(plan.file(plan.assets['audio']).name)
    has_clip_sound = _hears_clips(plan, background_has_audio)
    if has_clip_sound:
        _add_picture_inputs(plan, inputs)
    _, extra = add_layers(inputs, layers, layer_media or {}, folder, plan.width, plan.height, plan.fps, picture=False)
    graph = _sound_graph(plan, plan.assets['audio'].get('has_audio') is not False, has_clip_sound, _add_music_input(plan, inputs), extra)
    looped = [word for index in (_looped(plan) if has_clip_sound else ()) for word in ('-map', f'{index}:v:0')]
    beside = [*looped, '-c', 'copy', '-f', 'null', '-'] if looped else []  # the pictures only pass by; nothing is decoded
    if not window:
        return [*inputs.args, *beside, '-filter_complex', ';'.join(graph), '-map', '[mix]', '-t', str(plan.duration), '-vn', '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le', output]
    graph.append(f'[mix]{cut_to(*window)}[part]')
    return [*inputs.args, *beside, '-filter_complex', ';'.join(graph), '-map', '[part]', '-vn', '-c:a', 'pcm_s16le', output]


def cut_to(start, end):
    """The steps that keep only the sound between two seconds of the video."""
    return f'apad,atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS'


def _left_late(plan, seconds):
    """Clips that simply follow each other, each left ``seconds`` later than it is, but with every picture at its time: so the end of a clip
    can be looked at, which a change lays under the beginning of the next one."""
    plan.settings = {**plan.settings, 'sequence_transition': 'none'}
    if seconds and len(plan.segments) > 1:
        first, *others = plan.segments
        moved = [dict(one, **_on_its_way(one, seconds), start=one['start'] + seconds, source_start=one.get('source_start', 0) + seconds * _segment_speed(plan, one)) for one in others]
        moved[-1]['duration'] = max(0.05, moved[-1]['duration'] - seconds)
        plan.segments = [dict(first, **_on_its_way(first, 0), duration=first['duration'] + seconds), *moved]


def _looped(plan):
    """The numbers of the inputs whose file starts again, and which hold a picture and a sound that is heard.

    FFmpeg starts a file again when the longer of the two ends, but only looks at what is used. Picture and sound are made apart for a part
    of a video, so each run has to look at the other one too, or they would drift apart with every turn.
    """
    if not plan.segments or not plan.settings['background_volume']:
        return []
    return [index for index, feed in enumerate(plan.feeds, start=1) if feed.again and plan.assets[feed.asset]['kind'] == 'video' and plan.assets[feed.asset].get('has_audio')]


def check_args(studio, folder, sound, window, fps=30, output_size=None, layers=(), layer_media=None, matrix=None, person=None, plain=None, labels=None, beside=False):
    """The FFmpeg inputs and the open graph for the picture between two seconds of a composition, and the number of the input that is its ``sound``.

    The picture comes out as ``[out]`` at its own time in the video, so that captions can be laid over it, and is the one the whole export shows there.
    With ``beside`` the graph can also give ``[beside]``, a sound that nobody needs but that has to be written with the picture (``_looped``).
    With ``plain`` one clip follows the other without a change between them, and each clip is left that many seconds late (``_left_late``).
    """
    plan, inputs = _plan(studio, folder, output_size, fps), Inputs()
    plan.reads, plan.labels = matrix or 'bt601', labels
    if plain is not None:
        _left_late(plan, plain)
    see_only(plan, *window)
    main = [plan.assets[segment['asset']] for segment in plan.segments] or [plan.assets.get('background') or {}]
    if plan.rest or plan.settings['fit'] == 'fit' or any(asset.get('kind') != 'video' for asset in main):
        plan.matrix = matrix
    number = inputs.add(sound)  # in the place of the main sound, so that the clips keep their numbers
    background = _add_picture_inputs(plan, inputs)
    overlays, _ = add_layers(inputs, layers, layer_media or {}, folder, plan.width, plan.height, fps, window=window, sound=False)
    if plan.segments:
        graph, picture = _sequence_picture(plan)
        if plan.rest:
            picture += f",tpad=stop_mode=add:stop_duration={plan.rest + 0.1:.3f}:color={plan.settings['color']}"
        if plan.lead:
            picture += f',setpts=PTS+{_picture_at(plan.lead, fps)}/{fps}/TB'
    else:
        graph, picture = [], _single_picture(plan, background)
    # A hair early, because the time of a picture is stored in whole millionths and may lie just before the second it stands for.
    picture += f',trim=start={max(0, window[0] - 0.0005):.4f}:end={window[1] - 0.0005:.4f}'
    mask = _person(plan, inputs, person) if person else []
    graph += with_person(picture + _look(plan), overlays, person, mask, (plan.width, plan.height), fps, matrix if layers else None, window[0])
    if beside and _looped(plan):
        # The clips' own sound goes along to the output, or FFmpeg would read the files far ahead of the pictures and keep all of them in memory.
        graph += _clip_sound(plan)[:-1] + ['[bg_audio_raw]anull[beside]']
    return inputs, ';'.join([*graph, '[bg]null[out]']), number


ROOM = 2.5e9  # bytes; about what the clips of one FFmpeg run may take in memory


SHORT = 30  # seconds; a shorter video is not worth drawing in stretches at once
EACH_NEEDS = 3e9  # bytes of free memory for each stretch that is drawn at once, for a frame of 1080 x 1920 (measured: about 1 GB)
MOST_AT_ONCE = 3


def _free_memory():
    """Bytes of memory that no program uses now, or None where that is not known."""
    if os.name != 'nt':
        return None
    status = (ctypes.c_uint64 * 8)()  # MEMORYSTATUSEX: the first eight bytes hold its own length and the share in use, and the third place the free memory
    ctypes.cast(status, ctypes.POINTER(ctypes.c_uint32))[0] = ctypes.sizeof(status)
    return status[2] if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else None


def at_once(size, duration):
    """How many stretches of a video this PC should draw at the same time. One run of FFmpeg keeps only a few of the processor's cores busy."""
    if duration < SHORT:
        return 1
    free = _free_memory()
    room = MOST_AT_ONCE if free is None else int(free / (EACH_NEEDS * size[0] * size[1] / (1080 * 1920)))
    return max(1, min(MOST_AT_ONCE, (os.cpu_count() or 1) // 4, room))


def parts(studio, folder, size, fps=30, person=False, together=1):
    """The stretches of the video, in seconds, that are drawn by themselves, so that many clips do not fill the memory. Most videos are one.

    FFmpeg keeps some pictures for every clip until the run ends, and more for every change in which two clips are mixed (measured with FFmpeg 9).
    A longer video gets at least as many stretches as are drawn ``together``, about equally long. A stretch always begins with a clip.
    """
    plan = _plan(studio, folder, size, fps)
    mixed = str(plan.settings.get('sequence_transition') or 'none') in XFADE_TRANSITIONS
    most = max(4, int(ROOM / together / (plan.width * plan.height * 1.5 * (20 if mixed else 7) * (2 if person else 1))))
    count = math.ceil(len(plan.segments) / most) or 1
    if count < together:
        starts = [segment['start'] for segment in plan.segments[1:]]
        nearest = {min(starts, key=lambda start: abs(start - plan.duration * number / together)) for number in range(1, together)} if starts else ()
        borders = [_picture_at(start, fps) / fps for start in sorted(nearest)]
        return list(zip([0.0, *borders], [*borders, plan.duration]))
    borders = [_picture_at(plan.segments[number * len(plan.segments) // count]['start'], fps) / fps for number in range(1, count)]
    return list(zip([0.0, *borders], [*borders, plan.duration]))


def render_args(studio, folder, output, background_has_audio=False, bake_fx=True, fps=30,
                output_size=None, quality='high', layers=(), layer_media=None, matrix=None, person=None, labels=None):
    """The FFmpeg arguments that render ``studio`` to ``output`` inside ``folder``.

    ``layers`` lie over the picture and its look. The draft that "Update video" makes
    leaves them out, because the editor shows them live. ``matrix`` is how the video stores its colours, or None, and
    ``labels`` how those clips store theirs that do it otherwise or do not say it (``captions_layer_media.stored_otherwise``). ``person`` (person_mask.for_export) puts
    the person of the main video over the layers and captions that lie behind them.
    """
    plan, inputs = _plan(studio, folder, output_size, fps, bake_fx), Inputs()
    plan.reads, plan.labels = matrix or 'bt601', labels
    s, assets, width, height, duration = plan.settings, plan.assets, plan.width, plan.height, plan.duration
    inputs.add(plan.file(assets['audio']).name)
    main = [assets[segment['asset']] for segment in plan.segments] or [assets.get('background') or {}]
    if plan.rest or s['fit'] == 'fit' or any(asset.get('kind') != 'video' for asset in main):
        plan.matrix = matrix  # a picture, a plain colour, or bars in that colour beside a clip
    background = _add_picture_inputs(plan, inputs)
    overlays, layer_sounds = add_layers(inputs, layers, layer_media or {}, folder, width, height, fps)
    music_index = _add_music_input(plan, inputs)
    graph = _sound_graph(plan, assets['audio'].get('has_audio') is not False, _hears_clips(plan, background_has_audio), music_index, layer_sounds)
    if plan.segments:
        clip_lines, picture = _sequence_picture(plan)
        if plan.rest:
            picture += f",tpad=stop_mode=add:stop_duration={plan.rest + 0.1:.3f}:color={s['color']}"
        graph += clip_lines
    else:
        picture = _single_picture(plan, background)
    mask = _person(plan, inputs, person) if person else []
    graph += with_person(picture + _look(plan), overlays, person, mask, (width, height), fps, matrix if layers else None)
    graph += _finish(plan)
    return [*inputs.args, '-filter_complex', ';'.join(graph), '-map', '[out]', '-map', '[aout]',
            '-t', str(duration), *_encoder(quality), '-pix_fmt', 'yuv420p',
            '-c:a', 'aac', '-b:a', '256k', '-movflags', '+faststart', output]
