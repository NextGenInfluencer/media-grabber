"""What the Captions Studio editor needs to play a project's clips itself, without a finished video of them.

``ready`` notes in each asset what the editor has to know: its length, whether it has sound, and its ``view``, the file that a
browser window plays for it. That is the file itself when a window can play it, and else a small copy. ``peaks`` works out the
waveform of the whole project from its parts, ``beats`` the beats of its song, and ``heard`` writes its sound for speech recognition.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import uuid

import imageio_ffmpeg
import numpy as np

import beats as beat_finder
import captions_layer_media as layer_media
import composition_render
import creator_composition as model
import export_size
import job_process as process

LARGEST_VIEW = 1920 * 1200  # pixels; a larger clip is played from a small copy, so that a modest PC keeps up
RATE = 1000  # values per second in a file's stored loudness
MUSIC_UNDER = 0.4  # about how loud music is in the waveform while it makes room for the main sound
MOST_SPARES = 60
STRIP_CELLS = 60  # frames in the picture of a clip on the timeline; captions_toolbar.js counts on it
STRIP_LOCK = threading.Lock()
BEATS_LOCK = threading.Lock()
MOST_EFFECTS = 24  # copies of sounds with different effects that a project keeps
SOUND_WITH_EFFECTS = re.compile(r'soundfx_[0-9a-f]{16}\.m4a')


def _plays_in_a_window(path, text):
    """Whether a browser window can play this file as it is."""
    picture = next((line for line in text.splitlines() if ' Video: ' in line and 'attached pic' not in line), '')
    sound = next((line for line in text.splitlines() if ' Audio: ' in line), '')
    size = re.search(r'[ ,](\d{2,5})x(\d{2,5})', picture)
    return (Path(path).suffix.lower() in {'.mp4', '.m4v', '.mov', '.webm'} and bool(size) and int(size[1]) * int(size[2]) <= LARGEST_VIEW
            and bool(re.search(r' Video: (h264|vp8|vp9|av1)\b', picture)) and ' yuv420p' in picture and 'alpha_mode' not in text
            and (not sound or bool(re.search(r' Audio: (aac|mp3|opus|vorbis)\b', sound))))


def _first_copy(asset, folder):
    """The small copy that was made with the project shows its first file from beginning to end, so it serves as that file's view."""
    first = Path(asset['file']).stem in {'original', 'song'}
    return 'preview.mp4' if first and (folder / 'preview.mp4').is_file() else None


def note_facts(assets, folder):
    """Measure the clips and sounds that were not measured yet. Returns the ones that need a small copy before they can be played."""
    waiting = []
    for key, asset in assets.items():
        path = model.local_asset(folder, asset)
        if asset.get('kind') == 'image' or not path.is_file():
            continue
        if 'has_audio' not in asset or key != 'audio' and 'length' not in asset:
            facts = export_size.inspect(path)
            asset['has_audio'] = 'audio_kbps' in facts
            if key != 'audio':
                asset['length'] = facts.get('seconds')
        if not asset.get('view') or not (folder / asset['view']).is_file():
            asset.pop('view', None)
            text, picture = layer_media.video_line(path)
            view = _first_copy(asset, folder) or (asset['file'] if picture and _plays_in_a_window(path, text) else None)
            if view:
                asset['view'] = view
            else:
                waiting.append(asset)
    return waiting


def make_view(asset, folder, run_ffmpeg, progress=None):
    """Make the small copy of a clip or sound that a browser window cannot play."""
    path = folder / asset['file']
    facts = export_size.inspect(path)
    sound = 'width' not in facts or path.suffix.lower() in model.AUDIO
    name = 'clipview_' + uuid.uuid4().hex[:12] + ('.m4a' if sound else '.mp4')
    if sound:
        args = layer_media.sound_preview_args(asset['file'], name)
    else:
        entry = {key: value for key, value in layer_media.picture_facts(path, facts['height']).items() if key == 'matrix'}
        args = layer_media.preview_args(dict(file=asset['file'], **entry), name, facts.get('fps', 30.0))
    try:
        run_ffmpeg(args, folder, progress=progress)
    except Exception:
        (folder / name).unlink(missing_ok=True)
        raise
    asset['view'] = name


def view_files(project):
    """The files the editor plays for the project's clips and sounds."""
    return [asset['view'] for asset in (project.get('studio') or {}).get('assets', {}).values() if asset.get('view')]


def better_files(project):
    """The better copies that the project's clips show (clip_fixes.py), and what the editor plays for them."""
    clips = ((project.get('studio') or {}).get('settings') or {}).get('sequence') or []
    return [name for clip in clips if clip.get('better') for name in (clip['better']['file'], clip['better'].get('view')) if name]


def _loudness(folder, asset):
    """A file's sound at 1,000 values a second, in one channel. It is worked out once and kept beside the file."""
    stored = folder / f"loud_{Path(asset['file']).stem}.npy"
    if stored.is_file():
        try:
            return np.load(stored, allow_pickle=False)
        except (OSError, ValueError):
            pass  # half written; make it again
    result = process.run([imageio_ffmpeg.get_ffmpeg_exe(), '-i', str(folder / asset['file']), '-vn', '-ac', '1', '-ar', str(RATE), '-f', 'f32le', '-'], capture_output=True)
    if result.returncode:
        raise ValueError('The sound of this project could not be read.')
    values = np.frombuffer(result.stdout, dtype='<f4').astype('f2')
    np.save(stored, values)
    return values


def sound_with_effects(folder, asset, chosen, run_ffmpeg):
    """The name of a copy of a sound with its effects, for the preview. It is made once for each choice and kept.

    The effects go over the whole file and never change how long anything takes, so one copy serves for every cut. The export puts
    them on after the cuts and the volume; only an echo that runs over a cut, or a very different volume, can sound a little different.
    """
    chain = ','.join(model.audio_fx_chain(chosen))
    if not chain or asset.get('has_audio') is False:
        return None
    name = f"soundfx_{hashlib.sha256(json.dumps([asset['file'], chain]).encode()).hexdigest()[:16]}.m4a"
    if (folder / name).is_file():
        os.utime(folder / name)
        return name
    part = f'.working_{uuid.uuid4().hex[:12]}.m4a'
    try:
        run_ffmpeg(['-i', asset['file'], '-map', '0:a:0', '-vn', '-af', chain, '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', part], folder)
        os.replace(folder / part, folder / name)
    finally:
        (folder / part).unlink(missing_ok=True)
    for old in sorted(folder.glob('soundfx_*.m4a'), key=lambda path: path.stat().st_mtime)[:-MOST_EFFECTS]:
        try:
            old.unlink()
        except OSError:
            pass  # a player may still hold it
    return name


def strip(folder, asset, run_ffmpeg):
    """The name of a picture with STRIP_CELLS small frames of a clip side by side, for its block on the timeline, and the clip's length.

    It is made once for each file.
    """
    source = asset.get('view') or asset['file']
    if asset.get('kind') != 'video' or not (folder / source).is_file():
        return None, 0
    length = float(asset.get('length') or export_size.inspect(folder / source).get('seconds') or 0)
    if length <= 0:
        return None, 0
    name = f"strip_{hashlib.sha256(json.dumps([source, length]).encode()).hexdigest()[:16]}.jpg"
    with STRIP_LOCK:
        if (folder / name).is_file():
            return name, length
        part = f'.working_{uuid.uuid4().hex[:12]}.jpg'
        try:
            # A long clip has whole pictures often enough to skip the ones in between, which is many times faster.
            run_ffmpeg([*(['-skip_frame', 'nokey'] if length > 120 else []), '-i', source, '-an', '-vf',
                        f'fps={STRIP_CELLS / length:.6f}:start_time=0,scale=-2:80,tile={STRIP_CELLS}x1', '-frames:v', '1', '-q:v', '5', part], folder)
            os.replace(folder / part, folder / name)
        finally:
            (folder / part).unlink(missing_ok=True)
    return name, length


def _lay(total, values, start, duration, source, speed, level, again=False):
    """Add a stretch of a sound to the whole."""
    first, count = round(start * RATE), round(duration * RATE)
    count = min(count, len(total) - first)
    if count <= 0 or not len(values) or level <= 0:
        return
    at = (source * RATE + np.arange(count) * speed).astype(int)
    at = at % len(values) if again else at[at < len(values)]
    total[first:first + len(at)] += values[at].astype('f4') * level


def peaks(studio, folder):
    """Up to 4,000 loudness values for the timeline's waveform and the sound bars: the main sound, the clips' own sound and the music."""
    settings, assets = {**model.DEFAULTS, **studio['settings']}, studio['assets']
    segments, length, cut = model.timeline(settings, assets)
    total = np.zeros(max(1, int(length * RATE)), dtype='f4')
    main = assets['audio'].get('has_audio') is not False and settings['volume'] > 0
    if main:
        values, points = _loudness(folder, assets['audio']), model.volume_points(settings['volume_line'])
        if points:
            values = values * np.interp(np.arange(len(values)) / RATE * 1000, *zip(*points)).astype('f4') / 100
        for piece in model.main_sound(settings, segments, cut):
            _lay(total, values, piece['start'], piece['duration'], piece['source_start'], piece['speed'], settings['volume'])
    if settings['background_volume'] > 0:
        shared = settings['background_volume'] * (0.3 if settings['ducking'] else 1)
        clips = segments or [dict(asset='background', start=0, duration=length, source_start=settings['background_start'], speed=settings['background_speed'])]
        for clip in clips:
            asset = assets.get(clip['asset']) or {}
            if asset.get('kind') == 'video' and asset.get('has_audio') and not clip.get('linked') and not clip.get('muted'):
                _lay(total, _loudness(folder, asset), clip['start'], clip['duration'], clip['source_start'], clip['speed'], shared * clip.get('volume', 1), settings['loop'])
    if 'music' in assets and settings['music_volume'] > 0:
        offset = settings['music_offset']
        level = settings['music_volume'] * (MUSIC_UNDER if settings['music_ducking'] and main else 1)
        _lay(total, _loudness(folder, assets['music']), offset, settings['music_duration'] or length - offset, settings['music_start'], 1, level, settings['music_loop'])
    parts = np.array_split(np.minimum(np.abs(total), 1), min(4000, len(total)))
    return [round(float(part.max()), 4) for part in parts]


def beats_name(asset):
    """The file that keeps the beats of a sound, beside it."""
    return f"beats_{Path(asset['file']).stem}.json"


def _place(found, start, duration, source, speed, again=0):
    """The beats of a stretch of a sound, at their times in the project. ``again`` is the length of a sound that starts over."""
    placed, round_ = [], 0.0
    while True:
        times = [start + (beat + round_ - source) / speed for beat in found]
        placed += [time for time in times if start <= time < start + duration]
        round_ += again
        if not again or start + (round_ - source) / speed >= start + duration:
            return placed


def beats(studio, folder):
    """The times of the beats in the project, in order: of the added music when it is heard, as that is what a talking video is cut to, and else of the main sound."""
    settings, assets = {**model.DEFAULTS, **studio['settings']}, studio['assets']
    segments, length, cut = model.timeline(settings, assets)
    music = 'music' in assets and settings['music_volume'] > 0
    if not music and (assets['audio'].get('has_audio') is False or settings['volume'] <= 0):
        return []
    asset = assets['music' if music else 'audio']
    with BEATS_LOCK:
        found = beat_finder.of_file(model.local_asset(folder, asset), folder / beats_name(asset))
    if not found:
        return []
    if music:
        offset = settings['music_offset']
        whole = len(_loudness(folder, asset)) / RATE if settings['music_loop'] else 0
        placed = _place(found, offset, min(settings['music_duration'] or length, length - offset), settings['music_start'], 1, whole)
    else:
        placed = [time for piece in model.main_sound(settings, segments, cut)
                  for time in _place(found, piece['start'], piece['duration'], piece['source_start'], piece['speed'])]
    return sorted({round(time, 3) for time in placed if 0 <= time < length})


@contextmanager
def heard(project, folder, run_ffmpeg):
    """The name of a file with the project's whole sound, for speech recognition. One is written only while it is needed."""
    if not project.get('live'):
        yield project['source']
        return
    name = 'mix_' + uuid.uuid4().hex[:12] + '.wav'
    try:
        clips_heard = any(asset.get('has_audio') for key, asset in project['studio']['assets'].items() if key not in {'audio', 'music'})
        run_ffmpeg(composition_render.sound_args(project['studio'], folder, name, background_has_audio=clips_heard), folder)
        yield name
    finally:
        (folder / name).unlink(missing_ok=True)


@contextmanager
def picture_at(project, folder, time, run_ffmpeg):
    """A video of the one picture that the main clips show at a time, cut to the shape of the frame, and None when no clip shows there."""
    segments, _, _ = model.timeline({**model.DEFAULTS, **project['studio']['settings']}, project['studio']['assets'])
    if not segments:
        settings = project['studio']['settings']
        segments = [dict(asset='background', start=0, duration=project['duration'], source_start=settings['background_start'], speed=settings['background_speed'])]
    clip = next((one for one in segments if one['start'] <= time < one['start'] + one['duration']), None)
    asset = clip and project['studio']['assets'].get(clip['asset'])
    if not asset or not model.local_asset(folder, asset).is_file():
        yield None
        return
    second = clip['source_start'] + (time - clip['start']) * clip['speed']
    if asset['kind'] == 'video' and asset.get('length'):
        second = min(second, asset['length'] - 0.1)
    name = 'face_' + uuid.uuid4().hex[:12] + '.mp4'
    try:
        run_ffmpeg([*(['-ss', f'{max(0, second):.3f}'] if asset['kind'] == 'video' else []), '-i', asset['file'], '-frames:v', '1',
                    '-vf', composition_render.fitted(project['studio'], (720, 720), folder, {**clip, 'source_start': max(0, second), 'passed': time - clip['start']}), '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', name], folder)
        yield folder / name
    finally:
        (folder / name).unlink(missing_ok=True)


def spare(old_assets, assets, spares):
    """The entries of files that no clip uses any more, by file name, so that undo can bring them back. The newest are kept."""
    used, kept = {asset['file'] for asset in assets.values()}, dict(spares or {})
    for asset in old_assets.values():
        kept[asset['file']] = {**kept.pop(asset['file'], {}), **asset}  # your own video is there twice, as the sound and as a clip
    return dict([(name, entry) for name, entry in kept.items() if name not in used][-MOST_SPARES:])


MADE = ('curve', 'reverse')  # clips that the app wrote out of another one (clip_copies.py) and can write again


def note_unused(old_assets, assets, folder):
    """Date the made clips that a change just put aside, because undo can ask for them for a while yet."""
    used = {asset['file'] for asset in assets.values()}
    for asset in old_assets.values():
        if (asset.get('made_of') or {}).get('kind') in MADE and asset['file'] not in used:
            try:
                os.utime(folder / asset['file'])
            except OSError:
                pass  # gone, or held by a player


def forget_made(project, folder, older_than):
    """Delete the made clips that were put aside before ``older_than`` and that nothing else in the project names. Files of a person are never touched."""
    spares = project.get('spare_assets') or {}
    for name, asset in list(spares.items()):
        if (asset.get('made_of') or {}).get('kind') not in MADE or not re.fullmatch(r'asset_[0-9a-f]{32}\.mp4', name):
            continue
        if name in json.dumps({**project, 'spare_assets': {key: one for key, one in spares.items() if key != name}}):
            continue
        path = folder / name
        try:
            if path.stat().st_mtime >= older_than:
                continue
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            continue  # a player may still hold it
        del spares[name]
        for beside in {asset.get('view'), f'loud_{path.stem}.npy', beats_name(asset)} - {None, name}:
            if beside.startswith(('clipview_', 'loud_', 'beats_')):
                try:
                    (folder / beside).unlink(missing_ok=True)
                except OSError:
                    pass
