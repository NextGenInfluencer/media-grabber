"""The files that Captions Studio layers show: taking one in, measuring it, and its small preview copy.

A layer's file lives in its project's folder as ``layer_<id>.<type>``. A clip or a sound also gets
``layerview_<id>``, a small copy that the editor plays; the export always reads the file itself.
``caption_layers`` holds the rules for the layers; this file only deals with their files.
"""
from pathlib import Path
import re
import shutil
import time
import uuid

from flask import Response, jsonify, request
from PIL import Image, ImageOps

import imageio_ffmpeg

import caption_layers
import composition_render
import creator_composition as composition_model
import export_size
import hdr
import job_process as process
import sound_effects

PICTURES = {'.png': 'PNG', '.jpg': 'JPEG', '.jpeg': 'JPEG', '.webp': 'WEBP'}
CLIPS = composition_model.VIDEOS
SOUNDS = composition_model.AUDIO
MOVING = '.gif'
MOVING_SIDE, MOVING_SECONDS = 1080, 60  # a moving picture is made smaller, and cut, when it is larger than this
LONGEST_SIDE = 16384  # pixels; larger pictures are refused before they are read into memory
DRAWING_SIDE = 4096   # of a drawing on the whole frame
PREVIEW_SIDE = 720    # the longer side of a clip's preview copy
OLD_TITLE = dict(title_text='', title_duration=0)
OLD_STICKER = dict(sticker_start=0, sticker_duration=0, sticker_x=85, sticker_y=15, sticker_scale=25, sticker_opacity=1, sticker_fade=0.2, sticker_anim='pop')
OLD_PICTURE_ON_TOP = dict(broll_start=0, broll_duration=0, broll_x=50, broll_y=50, broll_scale=100, broll_opacity=1, broll_fade=0)


def settle_picture(path):
    """Check a picture that was just copied into a project and return its size as it is shown.

    A phone marks a photo as turned instead of turning it. The app's window and the export engine both
    honour that mark for some file types and not for others, so the copy is turned upright once, here.
    """
    too_large = f'This picture is too large. Use one up to {LONGEST_SIDE:,} pixels on its longer side.'
    try:
        with Image.open(path) as picture:
            if picture.format != PICTURES.get(Path(path).suffix.lower()):
                raise ValueError('This file is not the kind of picture its name says. Save it again as PNG or JPG.')
            if max(picture.size) > LONGEST_SIDE:
                raise ValueError(too_large)
            turned = picture.getexif().get(0x0112, 1) not in (None, 1)
            upright = ImageOps.exif_transpose(picture) if turned else picture
            size = upright.size
            if turned:
                upright.load()
        if turned:
            upright.save(path, format=PICTURES[Path(path).suffix.lower()], quality=95)
    except Image.DecompressionBombError as error:
        raise ValueError(too_large) from error
    except OSError as error:
        raise ValueError('This picture could not be read. Try another file.') from error
    return size


def is_moving(path):
    """Whether a picture file holds more than one picture: a GIF, an animated PNG or WebP."""
    try:
        with Image.open(path) as picture:
            return getattr(picture, 'n_frames', 1) > 1
    except (OSError, Image.DecompressionBombError):
        return False  # settle_picture says what is wrong with it


def still_gif(path):
    """Store a GIF that holds one picture as a PNG, like any other picture. Returns the new file."""
    target = path.with_suffix('.png')
    try:
        with Image.open(path) as picture:
            picture.convert('RGBA').save(target)
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('This picture could not be read. Try another file.') from error
    finally:
        path.unlink()
    return target


def settle_moving_picture(path):
    """Turn a GIF, animated PNG or animated WebP into a see-through clip that every later step can read. Returns the new file.

    FFmpeg cannot read an animated WebP, and each kind keeps its times in its own way, so Pillow reads them all.
    """
    target = path.with_suffix('.mkv')
    try:
        with Image.open(path) as picture:
            times = []
            for number in range(picture.n_frames):
                picture.seek(number)
                picture.load()  # an animated WebP knows a picture's time only then
                length = picture.info.get('duration') or 0
                times.append(length if length > 10 else 100)  # browsers show a picture without a time for a tenth of a second
            fps = max(1, min(30, round(1000 / min(times))))
            scale = min(1, MOVING_SIDE / max(picture.size))
            size = tuple(max(2, round(side * scale / 2) * 2) for side in picture.size)
            args = [imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgba', '-s', f'{size[0]}x{size[1]}', '-r', str(fps),
                    '-i', '-', '-c:v', 'ffv1', '-pix_fmt', 'bgra', str(target)]
            with process.Popen(args, stdin=process.PIPE, stderr=process.PIPE) as encoder:
                shown = until = 0
                for number, length in enumerate(times):
                    process.check_cancelled()
                    picture.seek(number)
                    data = picture.convert('RGBA').resize(size, Image.LANCZOS).tobytes()
                    until += length
                    while shown * 1000 / fps < min(until, MOVING_SECONDS * 1000):
                        encoder.stdin.write(data)
                        shown += 1
                encoder.stdin.close()
                failed = encoder.wait()
        if failed or not shown:
            raise OSError('FFmpeg could not store the pictures')
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        target.unlink(missing_ok=True)
        raise ValueError('This moving picture could not be read. Try another file.') from error
    path.unlink()
    return target


def colour_mark(picture_line, height):
    """How a video's colours are stored: (whether the file says so, the colour matrix).

    Many videos do not say. Players and browser windows then assume the HD colours (bt709) from 720 lines on, but FFmpeg
    always assumes the older ones, so a video without a mark has to be given one before its colours are changed.
    """
    marked = re.search(r'yuv\w*\([^)]*?\b(bt709|smpte170m|bt470bg|bt2020nc|bt2020c|fcc|smpte240m)\b(?:/|,|\))', picture_line)
    return (True, marked[1]) if marked else (False, 'bt709' if height >= 720 else 'smpte170m')


def video_line(path):
    """What FFmpeg says about a file, and the line about its picture in it."""
    text = export_size._ffmpeg('-i', str(path)).stderr
    return text, next((line for line in text.splitlines() if ' Video: ' in line), '')


def unmarked_matrix(paths, height):
    """The matrix to name for a video of this height made of these clips: the HD one when players will assume it, or None to leave it as it is."""
    marks = [colour_mark(video_line(path)[1], height) for path in paths] or [colour_mark('', height)]
    return 'bt709' if all(matrix == 'bt709' for _, matrix in marks) else None


def stored_otherwise(paths):
    """Of these clips, {name: path}, the ones that do not say that their colours are stored as in an HD video, with the matrix by which players read them."""
    marks = {}
    for name, path in paths.items():
        line = video_line(path)[1]
        size = re.search(r'[ ,]\d{2,5}x(\d{2,5})', line)
        marks[name] = colour_mark(line, int(size[1]) if size else 1080)
    return {name: matrix for name, mark in marks.items() if mark != (True, 'bt709') for matrix in mark[1:]}


def picture_facts(path, height):
    """Whether a clip has see-through parts, with the decoder that keeps them where FFmpeg's own would not, and its colour matrix if the file does not say it."""
    text, picture = video_line(path)
    marked, matrix = colour_mark(picture, height)
    colours = {} if marked or ' yuv' not in picture else dict(matrix=matrix)
    return {**colours, **see_through_facts(text, picture)}


def see_through_facts(text, picture):
    if 'alpha_mode' in text and '1' in text.split('alpha_mode', 1)[1].split('\n', 1)[0]:
        for codec, decoder in ((' vp9', 'libvpx-vp9'), (' vp8', 'libvpx')):
            if ' Video:' + codec in picture:
                return dict(see_through=True, decoder=decoder)
    return dict(see_through=True) if any(kind in picture for kind in ('yuva', 'rgba', 'bgra', 'argb', 'abgr', 'gbrap')) else {}


def clip_facts(path):
    """What a layer needs to know about a video or a sound: its kind, its length and, for a video, its size as it is shown.

    A video file without a picture is a sound.
    """
    facts = export_size.inspect(path)
    has_audio, has_picture = 'audio_kbps' in facts, 'width' in facts and Path(path).suffix.lower() in CLIPS
    if not facts.get('seconds') or not (has_picture or has_audio):
        raise ValueError('This file has no video or sound the app can read. Try another file.')
    if facts['seconds'] > 7200:
        raise ValueError('This file is too long for a layer. Use one up to two hours long.')
    size = dict(width=facts['width'], height=facts['height'], **picture_facts(path, facts['height'])) if has_picture else {}
    return dict(kind='video' if has_picture else 'audio', **size, duration=round(facts['seconds'], 3), has_audio=has_audio)


def preview_args(entry, output, fps, look=''):
    """The FFmpeg arguments for a clip's small preview copy: quick to make, quick to jump around in. ``look`` is a colour filter.

    A see-through clip becomes a WebM, the one kind of file that a browser window shows see-through.
    """
    see_through = entry.get('see_through')
    if look and see_through:
        look = composition_render.keeping_see_through(look, 'look')
    steps = [*([f"setparams=colorspace={entry['matrix']}"] if entry.get('matrix') else []),
             *(['fps=30'] if fps > 30.5 else []),  # the editor plays at most 30 pictures a second
             f"scale=w='min({PREVIEW_SIDE},iw)':h='min({PREVIEW_SIDE},ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
             'setsar=1', *([look] if look else []),
             'scale=out_color_matrix=bt709:out_range=tv']  # and the copy says so, so that no window has to guess
    source = [*(['-c:v', entry['decoder']] if entry.get('decoder') else []), '-i', entry['file']]
    picture = ['-filter_complex', f"[0:v:0]{','.join(steps)}[picture]", '-map', '[picture]', '-map', '0:a:0?']
    picture += ['-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv']
    if see_through:
        return [*source, *picture, '-c:v', 'libvpx-vp9', '-pix_fmt', 'yuva420p', '-deadline', 'realtime', '-cpu-used', '8', '-row-mt', '1',
                '-b:v', '0', '-crf', '32', '-auto-alt-ref', '0', '-g', '15', '-c:a', 'libopus', '-b:a', '128k', output]
    return [*source, *picture, '-c:v', 'libx264', '-preset', 'veryfast',
            '-crf', '26', '-g', '15', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', output]


def picture_look_args(source, output, look):
    """The FFmpeg arguments for a picture's preview copy with a colour filter; what is see-through stays so."""
    size = f"scale=w='min({2 * PREVIEW_SIDE},iw)':h='min({2 * PREVIEW_SIDE},ih)':force_original_aspect_ratio=decrease,setsar=1"
    return ['-i', source, '-filter_complex', f'[0:v]{size},{composition_render.keeping_see_through(look, "look")}[out]', '-map', '[out]', '-frames:v', '1', output]


def sound_preview_args(source, output):
    """The FFmpeg arguments for a sound's preview copy, which every browser window plays and can jump around in."""
    return ['-i', source, '-map', '0:a:0', '-vn', '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart', output]


def media_files(project):
    """Every file name the project's layers can show: each file and each preview copy."""
    names = [layer['follow']['track'] for layer in project.get('layers', []) if layer.get('follow')]
    for entry in project.get('layer_media', {}).values():
        names += entry_files(entry)
    return names


def entry_files(entry):
    """The files of one entry: the file itself, its preview copy, and its preview copies with a colour filter."""
    return [name for name in (entry['file'], entry.get('preview'), *entry.get('looks', {}).values()) if name]


def missing_looks(project):
    """The colour filters that layers use and whose preview copies are not made yet: (entry, filter) pairs."""
    wanted = {(layer['media'], layer['filter']) for layer in project['layers'] if layer['media'] and layer['kind'] != 'audio' and layer['filter'] != 'none'}
    entries = project['layer_media']
    return [(entries[key], name) for key, name in sorted(wanted) if name not in entries[key].get('looks', {})]


def require_files(project, folder):
    """Refuse an export, in words for the user, when a layer's file has gone missing from the project folder."""
    for layer in project['layers']:
        if layer['media'] and not layer['hidden'] and not composition_model.local_asset(folder, project['layer_media'][layer['media']]).is_file():
            raise ValueError(f'The file for the layer "{layer["name"]}" is missing from this project. Delete the layer and add the file again.')
        if layer.get('follow') and not layer['hidden'] and not (folder / layer['follow']['track']).is_file():
            raise ValueError(f'What the layer "{layer["name"]}" follows is missing from this project, so it would not be in the right place. Select the layer and follow it again.')


def forget_unused(project, folder, now=None):
    """Delete the files of layers that were removed a week ago or longer.

    A removed layer comes back with undo, or with "the previous video", so its file is kept for a while.
    A file that the main video still uses is never deleted here.
    """
    backup = project.get('composition_backup') or {}
    kept = [*project['layers'], *backup.get('layers', [])]
    for state in (project, backup):  # layers that a cut took away and that come back with their clip
        kept += [record['item'] for record in ((state.get('held') or {}).get('layers') or {}).values()]
    built_from = set()
    for studio in (project.get('studio'), backup.get('studio')):
        built_from |= {asset.get('file') for asset in (studio or {}).get('assets', {}).values()}
    built_from |= set(project.get('spare_assets') or {})
    for entry in caption_layers.sweep_media(project['layer_media'], kept, time.time() if now is None else now):
        for name in entry_files(entry):
            if name not in built_from:
                composition_model.local_asset(folder, dict(file=name)).unlink(missing_ok=True)


def has_old_overlays(project):
    """Whether an older project still has a "Picture on top", a sticker or a title that is not a layer yet."""
    studio = project.get('studio') or {}
    settings = studio.get('settings', {})
    titled = str(settings.get('title_text') or '').strip() and (settings.get('title_duration') or 0) > 0
    return bool({'broll', 'sticker'} & studio.get('assets', {}).keys() or titled)


def adopt_old_overlays(project, folder, run_ffmpeg):
    """Turn an older project's "Picture on top", sticker and title into layers, in the order they lay in.

    Each layer shows the very file that was used, in the same place, at the same size and time. A clip's preview copy
    is made later, by the editor, because that takes a few seconds.
    """
    import captions_text_layer  # imported here because that module builds on the captions module, which imports this one
    studio = project['studio']
    old = {**OLD_PICTURE_ON_TOP, **OLD_STICKER, **OLD_TITLE, **{key: value for key, value in studio['settings'].items() if value is not None}}
    frame, found = (project['width'], project['height'], project['duration']), []
    for asset_key, name, shown, make in (('broll', 'Picture on top', old['broll_duration'], caption_layers.from_picture_on_top),
                                         ('sticker', 'Sticker', old['sticker_duration'], caption_layers.from_sticker)):
        asset = studio['assets'].pop(asset_key, None)
        path = asset and composition_model.local_asset(folder, asset)
        if asset and shown > 0 and path.is_file():
            entry = _old_file(path, asset.get('name') or name)
            if entry:
                token = uuid.uuid4().hex[:12]
                found.append(('m_' + token, entry, make(old, 'ly_' + token, 'm_' + token, entry, *frame)))
    if str(old['title_text']).strip() and old['title_duration'] > 0:
        try:
            entry, values = captions_text_layer.from_title(project, old, folder, run_ffmpeg)
        except ValueError:
            pass  # words that no font can draw were not shown before either
        else:
            token = uuid.uuid4().hex[:12]
            layer = {**caption_layers.defaults(), **values, 'id': 'ly_' + token, 'media': 'm_' + token}
            found.append(('m_' + token, entry, caption_layers.fit_time(layer, entry, project['duration'])))
    room = caption_layers.MAX_LAYERS - len(project['layers'])
    for key, entry, layer in found[:max(0, room)]:
        project['layer_media'][key] = entry
        # The "Picture on top" lay under everything else; the sticker and the title lay over it.
        project['layers'].insert(0 if layer['name'] == 'Picture on top' else len(project['layers']), layer)
    for key in (*OLD_PICTURE_ON_TOP, *OLD_STICKER, *OLD_TITLE):
        studio['settings'].pop(key, None)
    for track in studio.get('tracks', []):
        if track.get('kind') == 'overlays':
            track['clips'] = []


def _old_file(path, name):
    """The entry for a file that an older project showed on top, or None for one that cannot be read, which was not shown before either."""
    try:
        if path.suffix.lower() in {*PICTURES, MOVING} and is_moving(path):
            copied = path.with_name(f'layer_{uuid.uuid4().hex[:12]}{path.suffix.lower()}')
            shutil.copy2(path, copied)
            settled = settle_moving_picture(copied)
            return dict(file=settled.name, name=name, moving=True, **clip_facts(settled))
        if path.suffix.lower() in {*PICTURES, MOVING}:
            with Image.open(path) as picture:
                width, height = picture.size
            return dict(file=path.name, kind='image', name=name, width=width, height=height)
        facts = clip_facts(path)
        return dict(file=path.name, name=name, **facts) if facts['kind'] == 'video' else None
    except (OSError, ValueError):
        return None


def register_layer_routes(bp, studio, own_sounds):
    lock, folder, read, write = studio.lock, studio.folder, studio.read, studio.write
    ffmpeg, launch, progress_reporter, is_allowed_media = studio.ffmpeg, studio.launch, studio.progress_reporter, studio.is_allowed_media

    def make_preview(project, project_folder, entry, label):
        """Make a clip's preview copy and note its real length, which a finished copy states exactly."""
        sound = entry['kind'] == 'audio'
        name = 'layerview_' + uuid.uuid4().hex[:12] + ('.m4a' if sound else '.webm' if entry.get('see_through') else '.mp4')
        try:
            args = (sound_preview_args(entry['file'], name) if sound
                    else preview_args(entry, name, export_size.inspect(project_folder / entry['file']).get('fps', 30.0)))
            ffmpeg(args, project_folder, progress=progress_reporter(project, label, entry['duration']))
            if not entry.get('moving'):  # a GIF's length was counted, picture by picture
                entry['duration'] = round(export_size.inspect(project_folder / name).get('seconds') or entry['duration'], 3)
        except Exception:
            (project_folder / name).unlink(missing_ok=True)
            raise
        entry['preview'] = name

    def make_look(project, project_folder, entry, name, label):
        """Make a preview copy that has a colour filter, by the same engine that makes the export."""
        look, still = composition_model.VIDEO_FILTERS[name], entry['kind'] == 'image'
        file = 'layerview_' + uuid.uuid4().hex[:12] + ('.png' if still else '.webm' if entry.get('see_through') else '.mp4')
        try:
            args = (picture_look_args(entry['file'], file, look) if still
                    else preview_args(entry, file, export_size.inspect(project_folder / entry['file']).get('fps', 30.0), look))
            ffmpeg(args, project_folder, **({} if still else dict(progress=progress_reporter(project, label, entry['duration']))))
        except Exception:
            (project_folder / file).unlink(missing_ok=True)
            raise
        entry.setdefault('looks', {})[name] = file

    def add_work(target, shown_name, at, centre, moving):
        """Measure a file that was just copied in, then put it on the picture as a new layer."""
        def work(project, project_folder):
            entry, token = dict(file=target.name, name=shown_name), target.stem.removeprefix('layer_')

            def with_new_layer():
                layer = caption_layers.new_layer('ly_' + token, 'm_' + token, entry, at, project['duration'], project['width'], project['height'], centre)
                return caption_layers.validate([*project['layers'], layer], {**project['layer_media'], 'm_' + token: entry}, project['duration'])

            try:
                if moving:
                    entry['file'] = settle_moving_picture(target).name
                    entry.update(clip_facts(project_folder / entry['file']), moving=True)
                    with_new_layer()
                    make_preview(project, project_folder, entry, 'Adding your layer…')
                elif target.suffix.lower() in PICTURES:
                    width, height = settle_picture(target)
                    entry.update(kind='image', width=width, height=height)
                else:
                    if target.suffix.lower() in CLIPS:
                        entry['file'] = hdr.settle(target, ffmpeg, lambda seconds: progress_reporter(project, 'Adding your layer…', seconds)).name
                    entry.update(clip_facts(project_folder / entry['file']))
                    with_new_layer()  # a clip that cannot join is refused before the slow part
                    make_preview(project, project_folder, entry, 'Adding your layer…')
                project['layers'] = with_new_layer()
                project['layer_media']['m_' + token] = entry
                project['_completion_notice'] = ('Sound added. Drag it on the timeline to place it.' if entry['kind'] == 'audio'
                                                 else 'Layer added. Drag it on the preview to place it.')
            except Exception:
                for name in {target.name, *entry_files(entry)}:
                    (project_folder / name).unlink(missing_ok=True)
                raise
        return work

    @bp.post('/api/captions/<pid>/layers')
    def add_layer(pid):
        with lock:
            project = read(pid)
            if project['state'] == 'busy' or request.form.get('revision') != str(project['revision']):
                return jsonify(error='Project changed or is processing. Reload it before adding a layer.'), 409
            if not project.get('duration'):
                raise ValueError('Finish preparing the project first.')
            if len(project['layers']) >= caption_layers.MAX_LAYERS:
                raise ValueError(f'A project can hold up to {caption_layers.MAX_LAYERS} layers. Delete one to add another.')
            upload, effect, own = request.files.get('file'), request.form.get('effect', ''), request.form.get('sound', '')
            library = '' if upload or effect or own else request.form.get('path', '')
            if effect and effect not in sound_effects.SOUNDS:
                raise ValueError('Choose one of the sound effects.')
            if library and (not is_allowed_media(library) or not Path(library).is_file()):
                raise ValueError('Choose a file from your downloads or from your computer.')
            shown_name = Path((upload.filename if upload else library) or '').name[:120]
            kind = Path(shown_name).suffix.lower()
            if effect:
                shown_name, kind = sound_effects.NAMES[effect], sound_effects.KIND
            elif own:
                shown_name, kind = own_sounds.find(own)['name'], '.m4a'
            if not shown_name or kind not in PICTURES.keys() | CLIPS | SOUNDS | {MOVING}:
                raise ValueError('A layer can be a picture (PNG, JPG, WebP or GIF), a video (MP4, MOV, MKV, WebM, AVI or M4V) or a sound (MP3, WAV, M4A, FLAC or OGG).')
            at = composition_model.finite(request.form.get('time', 0), 0, 7200)
            # A file dropped on the preview becomes a layer right there; any other lands in the middle.
            centre = [composition_model.finite(request.form[side], 0, 100) for side in ('x', 'y')] if 'x' in request.form and 'y' in request.form else None
            target = folder(pid) / f'layer_{uuid.uuid4().hex[:12]}{kind}'
            if upload:
                upload.save(target)
            elif effect:
                shutil.copyfile(sound_effects.path(effect), target)
            elif own:
                shutil.copy2(own_sounds.path(own), target)
            else:
                shutil.copy2(library, target)
            moving = kind in PICTURES.keys() | {MOVING} and is_moving(target)
            if kind == MOVING and not moving:
                # A GIF with one picture is a picture. (A file that is no GIF at all is refused as one that cannot be read.)
                target = still_gif(target)
            work = add_work(target, shown_name, at, centre, moving)
            if moving or kind not in PICTURES.keys() | {MOVING}:
                return launch(project, 'Adding your layer…', work)
            # A picture needs no preview copy, so it is ready at once, and the project is left as a finished job leaves it.
            work(project, folder(pid))
            project.pop('setup_hint', None)
            project['state'], project['status'] = 'ready', project.pop('_completion_notice')
            project['revision'] += 1
            write(project)
            return jsonify(project), 201

    @bp.get('/api/captions/sound-effects/<name>')
    def sound_effect(name):
        """One of the app's own sound effects, to listen to before it is added."""
        if name not in sound_effects.SOUNDS:
            return jsonify(error='Choose one of the sound effects.'), 404
        return Response(sound_effects.path(name).read_bytes(), mimetype='audio/mpeg', headers={'Cache-Control': 'max-age=86400'})

    def picture_for_a_layer(pid, make, more=None):
        """Store a picture that is made here, a text, an emoji or a drawing, and hand it back. The page makes the layer that shows it.
        What ``make`` puts in ``more`` is handed back too.

        The project stays at its revision, because nothing in it changes until the page saves a layer with the picture.
        """
        with lock:
            project = read(pid)
            if project['state'] == 'busy':
                return jsonify(error='The app is still working on this project. Try again when it is done.'), 409
            if not project.get('duration'):
                raise ValueError('Finish preparing the project first.')
            entry, key = make(folder(pid)), 'm_' + uuid.uuid4().hex[:12]
            project['layer_media'][key] = {**entry, 'unused_since': time.time()}  # until a layer shows it
            write(project)
            return jsonify(media=key, entry=entry, **(more or {})), 201

    @bp.post('/api/captions/<pid>/layers/text')
    def draw_text(pid):
        import captions_text_layer
        return picture_for_a_layer(pid, lambda place: captions_text_layer.text_entry(request.get_json(silent=True), place, ffmpeg))

    @bp.post('/api/captions/<pid>/layers/drawing')
    def keep_drawing(pid):
        """Take a drawing, a see-through picture of the whole frame, and keep the part that is drawn on."""
        drawing, more = request.files.get('file'), {}

        def make(place):
            try:
                with Image.open(drawing.stream) as sheet:
                    if sheet.format != 'PNG' or max(sheet.size) > DRAWING_SIDE:
                        raise ValueError('The drawing could not be read. Try again.')
                    sheet = sheet.convert('RGBA')
            except (AttributeError, OSError, Image.DecompressionBombError) as error:
                raise ValueError('The drawing could not be read. Try again.') from error
            seen = sheet.getchannel('A').getbbox()
            if not seen:
                raise ValueError('Draw something first.')
            left, top, right, bottom = seen
            more['place'] = dict(x=(left + right) / 2 / sheet.width * 100, y=(top + bottom) / 2 / sheet.height * 100, width=(right - left) / sheet.width * 100)
            name = f'layer_{uuid.uuid4().hex[:12]}.png'
            sheet.crop(seen).save(place / name)
            return dict(file=name, kind='image', name='Drawing', width=right - left, height=bottom - top)
        return picture_for_a_layer(pid, make, more)

    @bp.post('/api/captions/<pid>/layers/cut-out')
    def cut_out(pid):
        """Take the background away behind what a layer shows. The page puts the answer, ``cut_out``, on the layer; the file it had stays.

        With ``estimate`` nothing is made: it only says how long it would take.
        """
        import cutout
        sent = request.get_json(silent=True) or {}
        with lock:
            project = read(pid)
            key, place = str(sent.get('media')), folder(pid)
            entry = project['layer_media'].get(key)
            if not entry or entry['kind'] not in ('image', 'video') or entry.get('text'):
                raise ValueError('Choose a picture or a video for this.')
            begin, long = composition_model.finite(sent.get('second', 0), 0, 7200), composition_model.finite(sent.get('length', 1), 0.05, 7200)
            if sent.get('estimate') is True:
                return jsonify(seconds=cutout.estimate(entry, long))
            if project['state'] == 'busy' or sent.get('revision') != project['revision']:
                return jsonify(error='Project changed or is processing. Reload it.'), 409
            cutout.models.ensure(cutout.model())  # says at once when the model has to be downloaded first

            def work(d, f):
                label = 'Taking the background away…'
                if entry['kind'] == 'image':
                    made, first = cutout.still(f, entry), 0.0
                else:
                    made, first = cutout.clip(f, entry, begin, long, progress_reporter(d, label, 1))
                    make_preview(d, f, made, 'Adding your layer…')
                new = 'm_' + uuid.uuid4().hex[:12]
                d['layer_media'][new] = {**made, 'cut_from': key, 'cut_at': first, 'unused_since': time.time()}
                d['cut_out'], d['_completion_notice'] = dict(token=str(sent.get('token'))[:40], media=new), 'The background is gone.'
            return launch(project, 'Taking the background away…', work)

    @bp.post('/api/captions/<pid>/layers/emoji')
    def draw_emoji(pid):
        from captions import render_emoji_sticker
        emoji = str((request.get_json(silent=True) or {}).get('emoji') or '').strip()
        if not emoji or len(emoji) > 16:
            raise ValueError('Choose one emoji.')

        def make(place):
            picture, name = render_emoji_sticker(emoji, size=512), f'layer_{uuid.uuid4().hex[:12]}.png'
            picture.save(place / name)
            return dict(file=name, kind='image', name=f'Sticker {emoji}', width=picture.width, height=picture.height)
        return picture_for_a_layer(pid, make)

    @bp.post('/api/captions/<pid>/layers/previews')
    def make_missing_previews(pid):
        """Make every preview copy that is missing: of a "Picture on top" that became a layer, and of files with a colour filter."""
        with lock:
            project = read(pid)
            if project['state'] == 'busy' or (request.get_json(silent=True) or {}).get('revision') != project['revision']:
                return jsonify(error='Project changed or is processing. Reload it.'), 409

            def work(project, project_folder):
                for entry in project['layer_media'].values():
                    if entry['kind'] != 'image' and not entry.get('preview') and (project_folder / entry['file']).is_file():
                        make_preview(project, project_folder, entry, 'Getting your layers ready…')
                for entry, name in missing_looks(project):
                    if (project_folder / entry['file']).is_file():
                        make_look(project, project_folder, entry, name, 'Putting the filter on your layer…')
            return launch(project, 'Getting your layers ready…', work)
