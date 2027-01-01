"""Captions Studio routes for the main video: changing its clips, going back to an earlier version, and Export.

``captions.register_captions`` registers them on the Captions Studio blueprint and hands over, as
``studio``, the pieces every route shares: the project store, the job runner and FFmpeg.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import copy
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Any
import uuid
import wave

import cv2
import imageio_ffmpeg
from flask import Response, jsonify, request, send_file

from captions import DEFAULT_STYLE, ass_text, gather_fonts, number, prune_renders, validate_edit
import caption_layers
import clip_copies
import clip_fixes
import captions_layer_media as layer_media
import captions_live
import clip_follow
import colour_table
import composition_render
import creator_composition as composition_model
import crop_follow
import export_size
import hdr
import follow_clips
import job_process as process
import person_mask
import speed_curve
from assets import hwaccel
import saved_work


LOOKING = 'Looking for faces...'
FINDING = 'Cutting out the person…'
# The colours of a composed picture are stored in one way, and its file says so.
ONE_MARK = 'scale=out_range=tv,format=yuv420p,setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709'


def register_video_routes(bp, studio):
    lock, folder, read, write = studio.lock, studio.folder, studio.read, studio.write
    ffmpeg, launch, progress_reporter = studio.ffmpeg, studio.launch, studio.progress_reporter
    is_allowed_media, save_dir, export_saved = studio.is_allowed_media, studio.save_dir, studio.export_saved

    loudness_known: dict[tuple, float | None] = {}

    def composition_colours(studio, f):
        """How a composed picture stores its colours, which is how players read an HD video, and the clips whose file does not say that it does so too."""
        used = {segment['asset'] for segment in studio['settings'].get('sequence') or []} or {'background'}
        clips = {key: composition_model.local_asset(f, asset) for key, asset in studio['assets'].items() if key in used and asset.get('kind') == 'video'}
        return dict(matrix='bt709', labels=layer_media.stored_otherwise(clips))

    def own_size(assets, settings, f):
        """The frame for the 'original' shape: that of the first clip, or of the one picture behind everything."""
        first = next(iter(settings.get('sequence') or []), {}).get('asset', 'background')
        asset = assets.get(first) or assets.get('background')
        facts = export_size.inspect(composition_model.local_asset(f, asset)) if asset else {}
        return composition_model.fitting_size(facts['width'], facts['height']) if facts.get('width') else list(composition_model.SHAPES['portrait'])

    def composition_snapshot(d):
        keys = ('studio','source','preview','duration','width','height','peaks','cues','layers','held','live','arrangement','style','timing','karaoke_backup','composition','narrator')
        return {key:copy.deepcopy(d[key]) for key in keys if key in d}

    def sound_length(asset, f):
        """How long a sound really plays: a bounded decode, not what its name or its header says."""
        if asset.get('has_audio') is False:
            cap = cv2.VideoCapture(str(f / asset['file']))
            try:
                rate = cap.get(cv2.CAP_PROP_FPS)  # -1, like the count, when the file cannot be read
                return max(0.0, cap.get(cv2.CAP_PROP_FRAME_COUNT)) / (rate if rate > 0 else 30.0)
            finally:
                cap.release()
        probe = 'duration_' + uuid.uuid4().hex[:12] + '.wav'
        try:
            ffmpeg(['-i',asset['file'],'-t','1200.1','-vn','-ac','1','-ar','1000','-c:a','pcm_s16le',probe], f)
            with wave.open(str(f/probe),'rb') as audio:
                return audio.getnframes()/audio.getframerate()
        finally:
            (f/probe).unlink(missing_ok=True)

    def settle_sound(d, assets, settings, new_sound):
        """Make the settings say which part of the main sound plays now that the clips have changed."""
        old, asset = d['studio'], assets['audio']
        length, clips = asset['duration'], settings.get('sequence') or []
        if new_sound:
            before = old['assets']['audio'].get('duration') or d['duration']
            was = {**composition_model.DEFAULTS, **old['settings']}
            in_pieces = was.get('sound') or any(composition_model.is_linked(clip, old['assets']) for clip in was['sequence'])
            whole = in_pieces or was['start'] < .05 and was['end'] > before - .05
            settings['sound'] = []
            if whole and settings['start'] == was['start'] and settings['end'] == was['end'] or settings['start'] > length - .1:
                settings.update(start=0, end=length)
            settings['end'] = min(settings['end'], length)
        elif any(composition_model.is_linked(clip, assets) for clip in clips):
            settings['sound'] = []
        elif any(composition_model.is_linked(clip, old['assets']) for clip in old['settings'].get('sequence') or []):
            composition_model.keep_sound(old, settings)
        else:
            settings['sound'] = old['settings'].get('sound') or []

    def settle_colours(d, assets, added, path):
        """Give a video that was just added normal colours when it is HDR, and name the new file wherever the old one was named."""
        settled = hdr.settle(path, ffmpeg, lambda seconds: progress_reporter(d, 'Getting your clip ready…', seconds))
        for asset in assets.values():
            if asset['file'] == path.name:
                asset['file'] = settled.name
        added[added.index(path)] = settled

    def composition_work(pid, assets, settings, added, back=None, keep=False, made_first=()):
        """Change the project's clips and settings, and take its captions and layers along. The editor plays the clips
        themselves, so no video is made here: a file is only read when it is new.

        ``back`` holds the captions and layers that undo puts back; ``keep`` remembers the project as it is now for "Go back". ``made_first`` are the clips to make
        out of others first, each as the file to make and what it is made of (``made_of``).
        """
        settings['visualizer'] = False  # The caption-style visualizer is the only one (no baked FFmpeg waveform).
        def work(d, f):
            made = set()
            try:
                for target, of in made_first:
                    source, begin, length = of['file'], of['begin'], of['length']
                    has_audio = 'audio_kbps' in export_size.inspect(f / source)
                    if of['kind'] == 'curve':
                        clip_copies.curve(f, source, begin, length, of['points'], target, has_audio, ffmpeg, bool(of.get('smooth')), progress_reporter(d, 'Changing the speed of your clip…', length))
                    else:
                        clip_copies.reverse(f, source, begin, length, target, has_audio, ffmpeg, progress_reporter(d, 'Turning your clip round…', length))
                new_sound = assets['audio']['file'] != d['studio']['assets']['audio']['file']
                for path in [path for path in added if path.suffix.lower() in composition_model.VIDEOS and path.is_file()]:
                    settle_colours(d, assets, added, path)
                waiting = captions_live.note_facts(assets, f)
                if new_sound or not assets['audio'].get('duration'):
                    assets['audio']['duration'] = sound_length(assets['audio'], f)
                    number(assets['audio']['duration'],.1,1200)
                if 0 < float(settings.get('end',0))-assets['audio']['duration'] <= .05:
                    settings['end'] = assets['audio']['duration']  # Legacy video frame rounding.
                if not back:
                    settle_sound(d, assets, settings, new_sound)
                if settings.get('shape') == 'original':
                    settings['own_size'] = own_size(assets, settings, f)
                clean = composition_model.validate(settings,assets['audio']['duration'])
                follow_faces(d, clean, assets, f)
                studio = composition_model.schema(assets,clean,d['style'])
                duration = composition_model.timeline(clean, assets)[1]
                if back:
                    cues, held = validate_edit(dict(cues=back['cues'],style=d['style']),duration)['cues'], back['held']
                    layers = caption_layers.validate(back['layers'],d['layer_media'],duration)
                else:
                    cues, layers, held = clip_follow.follow(d, clean, assets, f)
                for asset in waiting:
                    label = 'Getting your clip ready…'
                    captions_live.make_view(asset, f, ffmpeg, progress_reporter(d, label, asset.get('length') or asset.get('duration') or 1))
                    made.add(asset['view'])
                    for same in studio['assets'].values():
                        if same['file'] == asset['file']: same['view'] = asset['view']
                peaks = captions_live.peaks(studio, f)
                process.check_cancelled()
                for fx_key in ('video_filter', 'vignette', 'film_grain', 'sharpen', 'chromatic',
                               'noise_cancel', 'voice_isolation', 'audio_effect'):
                    d['style'][fx_key] = clean[fx_key]
                validate_edit(dict(cues=cues,style=d['style']),duration)
                if keep or not d.get('composition_backup'):
                    d['composition_backup'] = composition_snapshot(read(pid))
                spares = captions_live.spare(d['studio']['assets'], assets, d.get('spare_assets'))
                captions_live.note_unused(d['studio']['assets'], assets, f)
                if new_sound:
                    d.pop('karaoke_backup',None)
                    if not back:
                        for cue in cues:
                            cue['karaoke'] = dict(state='review',note='Audio replaced or relinked. Check lyric synchronization.')
                elif abs(duration - d['duration']) > .001:
                    d.pop('karaoke_backup',None)
                d.update(studio=studio,duration=duration,peaks=peaks,cues=cues,layers=layers,held=held,
                         width=composition_model.frame_size(clean)[0],height=composition_model.frame_size(clean)[1],
                         composition={**clean, 'fx_baked': False},missing_assets=[],spare_assets=spares,
                         live=True,arrangement='arr_'+uuid.uuid4().hex[:12])
                prune_renders(d, f)
                clip_fixes.forget_unused(d, f, time.time() - 86400)
                captions_live.forget_made(d, f, time.time() - 86400)
            except BaseException:
                for path in [*added, *(f/name for name in made)]: path.unlink(missing_ok=True)
                raise
        return work

    def curve_of(f, origin, begin, length, sent):
        """What a clip with a speed curve is made of. One that has a curve already is made anew from its first pictures, so nothing is stored twice."""
        points, made = speed_curve.checked(sent.get('points')), origin.get('made_of') or {}
        whole = origin.get('length') or export_size.inspect(f / origin['file']).get('seconds') or begin + length
        if begin > whole - 0.05:
            raise ValueError('There is no picture at this moment of the clip.')
        length = min(length, whole - begin)
        file, before = origin['file'], made if made.get('kind') == 'curve' else None
        if before:
            if not (f / before['file']).is_file():
                raise ValueError('The clip that this speed curve was made from is no longer in the project.')
            first, last = (float(one) for one in speed_curve.plays(before['points'], before['length'], [begin, begin + length]))
            file, begin, length = before['file'], round(before['begin'] + first, 4), round(max(0.05, last - first), 4)
        if speed_curve.takes(points, length) > clip_copies.LONGEST_CURVE:
            raise ValueError('With this curve the clip would be longer than 10 minutes. Make it faster, or split the clip first.')
        return dict(kind='curve', file=file, begin=begin, length=length, points=points, **({'smooth': True} if sent.get('smooth') is True else {}))

    @bp.post('/api/captions/<pid>/curve')
    def curve(pid):
        """About how many seconds it takes to work out the pictures in between for a smooth speed curve. Nothing is made."""
        sent = request.get_json(silent=True) or {}
        with lock:
            asset = ((read(pid).get('studio') or {}).get('assets') or {}).get(str(sent.get('asset')))
        if not asset or asset.get('kind') != 'video':
            raise ValueError('Choose a video clip for this.')
        of = curve_of(folder(pid), asset, composition_model.finite(sent.get('second', 0), 0, 7200), composition_model.finite(sent.get('length'), 0.05, clip_copies.LONGEST_CURVE), sent)
        return jsonify(seconds=clip_fixes.slowed_estimate(folder(pid) / of['file'], of['length'], of['points']))

    def follow_faces(d, settings, assets, f):
        """Look for faces in what the clips show and was not looked at yet, when the crop follows one."""
        used = follow_clips.film_used(settings, assets, f)
        if crop_follow.missing(used, f):
            crop_follow.complete(used, f, progress_reporter(d, LOOKING, 1))

    def files_of(d, named):
        """The entries for the files that the page names, out of everything the project has or had."""
        known, same = dict(d.get('spare_assets') or {}), {}
        for studio in (d['studio'], (d.get('composition_backup') or {}).get('studio') or {}):
            for key, asset in studio.get('assets', {}).items():
                known.setdefault(asset['file'], asset)
                same.setdefault((key, asset['file']), asset)
        assets = {}
        for key, asset in named.items():
            if asset.get('file') not in known: raise ValueError('A file from before this change is no longer in the project, so it cannot be undone.')
            assets[key] = copy.deepcopy(same.get((key, asset['file'])) or known[asset['file']])
            if isinstance(asset.get('name'), str): assets[key]['name'] = asset['name'][:120]
        if 'audio' not in assets: raise ValueError('Invalid composition settings.')
        return assets

    def edited_meanwhile(d):
        """Captions and layers that were changed while the app was putting in the last change of the clips.

        They still stand on the clips as they were before it. The project is taken back to that moment, with these edits in it,
        so that the same change then moves them like everything else. Changes ``d``.
        """
        if not request.form.get('from'): return
        state = json.loads(request.form['from'])
        assets, settings = files_of(d, state['assets']), {**composition_model.DEFAULTS, **state['settings']}
        composition_model.validate({**settings, 'sequence': []}, 7200)
        duration = composition_model.timeline(settings, assets)[1]
        edit = validate_edit(dict(cues=state['cues'], style=state['style']), duration)
        d.update(edit, studio=composition_model.schema(assets, settings, edit['style']), duration=duration,
                 layers=caption_layers.validate(state['layers'], d['layer_media'], duration), held=clip_follow.checked(state.get('held'), d['layer_media']))
        if state.get('timing') in {'manual', 'estimated', 'automatic', 'aligned', 'imported', 'edited'}: d['timing'] = state['timing']
        wanted = state.get('translation_settings')
        if isinstance(wanted, dict):
            d['translation_settings'] = {key: str(wanted.get(key, ''))[:limit] for key, limit in [('notes', 4000), ('glossary', 4000), ('model', 200)]}

    def state_to_put_back(d):
        """What undo sends: the captions and layers of that moment, and which files its clips had."""
        sent = request.form.get('restore')
        if not sent: return None, None
        state = json.loads(sent)
        return files_of(d, state['assets']), dict(cues=state['cues'],layers=state['layers'],held=clip_follow.checked(state.get('held'),d['layer_media']))

    @bp.post('/api/captions/<pid>/composition')
    def update_composition(pid):
        with lock:
            data = read(pid)
            if data['state'] == 'busy' or request.form.get('revision') != str(data['revision']):
                return jsonify(error='Project changed or is processing. Reload before applying composition changes.'),409
            if not data.get('studio'):
                raise ValueError('Finish preparing the project first.')
            settings = json.loads(request.form.get('settings','{}'))
            if not isinstance(settings,dict): raise ValueError('Invalid composition settings.')
            # Validate all numeric controls before saving media; replacement duration is checked in the worker.
            raw_seq = settings.get('sequence') or []
            if not isinstance(raw_seq, list) or len(raw_seq) > composition_model.MOST_CLIPS:
                raise ValueError(f'A video can have up to {composition_model.MOST_CLIPS} clips.')
            old_assets, back = state_to_put_back(data)
            if not back: settings.pop('sound', None)  # only the app itself says which pieces of the main sound play
            composition_model.validate({**settings, 'sequence': []}, 7200)
            assets = old_assets or copy.deepcopy(data['studio']['assets'])
            edited_meanwhile(data)
            f = folder(pid)
            added = []
            try:
                for key, field in [('audio','audio'),('music','music'),('background','background')]:
                    upload = request.files.get(field)
                    library = request.form.get(field+'_path','') if not upload else ''
                    if not upload and not library: continue
                    if library and (not is_allowed_media(library) or not Path(library).is_file()):
                        raise ValueError('Choose media from your library or upload it.')
                    media_name = (upload.filename if upload and upload.filename else library) or ''
                    ext = Path(media_name).suffix.lower()
                    supported = composition_model.AUDIO | composition_model.VIDEOS if key in ('audio', 'music') else composition_model.IMAGES | composition_model.VIDEOS
                    if ext not in supported: raise ValueError('Unsupported composition media type.')
                    name = 'asset_'+uuid.uuid4().hex+ext
                    target = f/name
                    if upload: upload.save(target)
                    else: shutil.copy2(library,target)
                    added.append(target)
                    entry: dict[str, Any] = dict(file=name,kind='audio' if key in ('audio', 'music') else 'image' if ext in composition_model.IMAGES else 'video')
                    if key == 'music':
                        entry['name'] = Path(media_name).name[:120]
                    if key == 'background' and request.form.get('stock_provenance'):
                        entry['provenance'] = composition_model.validate_provenance(
                            json.loads(request.form.get('stock_provenance', '{}'))
                        )
                    assets[key] = entry
                clip_uploads, made_first = request.files.getlist('clip_files'), []
                resolved_seq = []
                for item in raw_seq:
                    if not isinstance(item, dict):
                        raise ValueError('Invalid clip sequence entry.')
                    dur = composition_model.finite(item.get('duration', 0), 0, 1200)
                    spd = composition_model.finite(item.get('speed', 1.0), 0.25, 4.0)
                    source_start = composition_model.finite(item.get('source_start', 0), 0, 7200)
                    own_sound = {**composition_model.clip_extras(item), **({'linked': True} if item.get('linked') is True else {})}
                    if item.get('asset'):
                        a_key = str(item['asset']).strip()
                        if a_key not in assets:
                            raise ValueError(f'Missing clip asset: {a_key}')
                        c_name = str(item.get('name') or assets[a_key].get('name') or assets[a_key]['file'])[:120]
                        resolved_seq.append(dict(asset=a_key, name=c_name, duration=dur, speed=spd, source_start=source_start, **own_sound))
                    elif isinstance(item.get('make'), dict):
                        # A clip made out of another one: a picture of it that stands still, or a stretch of it that runs backwards or along a speed curve.
                        make, origin = item['make'], assets.get(str(item['make'].get('asset')))
                        if not origin or origin.get('kind') != 'video' or make.get('kind') not in ('freeze', 'reverse', 'curve'):
                            raise ValueError('Choose a video clip for this.')
                        begin, c_key = composition_model.finite(make.get('second', 0), 0, 7200), 'clip_'+uuid.uuid4().hex[:8]
                        c_name = str(item.get('name') or origin.get('name') or origin['file'])[:120]
                        if make['kind'] == 'freeze':
                            fname = clip_copies.still(f, origin['file'], begin, ffmpeg)
                            made_of = dict(kind='freeze', file=origin['file'], begin=begin)
                        else:
                            fname = 'asset_'+uuid.uuid4().hex+'.mp4'
                            length = composition_model.finite(make.get('length'), 0.05, clip_copies.LONGEST_REVERSE)
                            if make['kind'] == 'curve' and item.get('linked') is True:
                                raise ValueError('This clip carries the sound of your video. A speed curve would bend your words and the captions, so it only works on clips over a song.')
                            made_of = curve_of(f, origin, begin, length, make) if make['kind'] == 'curve' else dict(kind='reverse', file=origin['file'], begin=begin, length=length)
                            made_first.append((fname, made_of))
                            if make['kind'] == 'curve':
                                dur = min(dur, round(speed_curve.takes(made_of['points'], made_of['length']), 3))  # no longer than its pictures last
                        added.append(f/fname)
                        # What it is made of is kept, so that a layer that follows something stays on it (follow_clips.py).
                        assets[c_key] = dict(file=fname, kind='image' if make['kind'] == 'freeze' else 'video', name=c_name, made_of=made_of)
                        resolved_seq.append(dict(asset=c_key, name=c_name, duration=dur, speed=spd, source_start=source_start, **own_sound))
                    elif item.get('upload_index') is not None:
                        idx = int(item['upload_index'])
                        if idx < 0 or idx >= len(clip_uploads) or not clip_uploads[idx] or not clip_uploads[idx].filename:
                            raise ValueError('Uploaded clip file is missing.')
                        up = clip_uploads[idx]
                        up_name = str(up.filename or 'clip.mp4')
                        ext = Path(up_name).suffix.lower()
                        if ext not in (composition_model.IMAGES | composition_model.VIDEOS):
                            raise ValueError('Unsupported clip media type.')
                        fname = 'asset_'+uuid.uuid4().hex+ext
                        target = f/fname
                        up.save(target)
                        added.append(target)
                        c_key = 'clip_'+uuid.uuid4().hex[:8]
                        c_name = str(item.get('name') or Path(up_name).name)[:120]
                        assets[c_key] = dict(file=fname, kind='image' if ext in composition_model.IMAGES else 'video', name=c_name)
                        resolved_seq.append(dict(asset=c_key, name=c_name, duration=dur, speed=spd, source_start=source_start, **own_sound))
                    elif item.get('path'):
                        lib_path = str(item['path'])
                        if not is_allowed_media(lib_path) or not Path(lib_path).is_file():
                            raise ValueError('Choose clip media from your library or upload it.')
                        ext = Path(lib_path).suffix.lower()
                        if ext not in (composition_model.IMAGES | composition_model.VIDEOS):
                            raise ValueError('Unsupported clip media type.')
                        fname = 'asset_'+uuid.uuid4().hex+ext
                        target = f/fname
                        shutil.copy2(lib_path, target)
                        added.append(target)
                        c_key = 'clip_'+uuid.uuid4().hex[:8]
                        c_name = str(item.get('name') or Path(lib_path).name)[:120]
                        c_entry: dict[str, Any] = dict(file=fname, kind='image' if ext in composition_model.IMAGES else 'video', name=c_name)
                        if isinstance(item.get('provenance'), dict):
                            c_entry['provenance'] = composition_model.validate_provenance(item['provenance'])
                        assets[c_key] = c_entry
                        resolved_seq.append(dict(asset=c_key, name=c_name, duration=dur, speed=spd, source_start=source_start, **own_sound))
                    else:
                        raise ValueError('Clip entry must reference an asset, library path, or upload.')
                if back:
                    pass  # the files are the ones of that moment already
                elif request.form.get('clear_background') == 'true':
                    assets.pop('background', None)
                    resolved_seq = []
                elif (resolved_seq and not request.files.get('background') and not request.form.get('background_path')
                      and all(clip['asset'] != 'background' for clip in resolved_seq)):  # while a clip shows it, it keeps its own file
                    assets['background'] = copy.deepcopy(assets[resolved_seq[0]['asset']])
                used_clips = {c['asset'] for c in resolved_seq}
                for k in [k for k in list(assets.keys()) if k.startswith('clip_') and k not in used_clips]:
                    assets.pop(k, None)
                for clip in resolved_seq:
                    if clip.get('better') and not (f/clip['better']['file']).is_file():
                        clip.pop('better')  # tidied away since then; the clip shows its own pictures
                settings['sequence'] = resolved_seq
                composition_model.validate(settings, 7200)
                if request.form.get('clear_music') == 'true': assets.pop('music',None)
                coming = {name for name, _ in made_first}
                for key,asset in assets.items():
                    if asset['file'] not in coming and not composition_model.local_asset(f,asset).is_file():
                        raise ValueError(f'Missing {key} media. Choose its original file to relink it.')
            except Exception:
                for path in added: path.unlink(missing_ok=True)
                raise
            keep = request.form.get('keep') == 'true'
            if not added and crop_follow.missing(follow_clips.film_used(settings, assets, f), f):
                return launch(data,LOOKING,composition_work(pid,assets,settings,added,back,keep))
            if added or not data['studio']['assets']['audio'].get('duration') or captions_live.note_facts(assets,f):
                return launch(data,'Getting your clips ready…',composition_work(pid,assets,settings,added,back,keep,made_first))
            # Nothing new to read or copy, so the change is there at once.
            composition_work(pid,assets,settings,added,back,keep)(data,f)
            data.pop('setup_hint',None)
            data['state'], data['status'] = 'ready', 'Ready'
            data['revision'] += 1
            write(data)
            return jsonify(data)

    @bp.get('/api/captions/<pid>/crop')
    def crop(pid):
        """Where the crop that follows a face goes, for the preview: for each file of a clip the middle of the crop on each of its pictures."""
        with lock:
            studio = read(pid).get('studio') or {}
        chosen, files = crop_follow.active({**composition_model.DEFAULTS, **studio.get('settings', {})}), {}
        for key, asset in studio.get('assets', {}).items() if chosen else ():
            found = crop_follow.of(studio['assets'], folder(pid), chosen, asset['file']) if key not in ('audio', 'music') else None
            if found:
                files[asset['file']] = dict(rate=found.rate, first=found.first, width=found.width, height=found.height, found=found.found,
                                            tracks=[[side.round(4).tolist() for side in track] for track in found.tracks])
        return jsonify(who=chosen['who'] if chosen else '', files=files)

    @bp.post('/api/captions/<pid>/better-clip')
    def better_clip(pid):
        """Make a better copy of a stretch of a clip: steadier, with less noise or flicker, or with more pictures for slow motion.

        The answer is left in the project as ``better_clip``; the page puts it on the clip, as a change that undo can take back.
        With ``estimate`` nothing is made: it says how long it would take and whether slow motion needs more pictures.
        """
        sent = request.get_json(silent=True) or {}
        with lock:
            data = read(pid)
            key = str(sent.get('asset'))
            asset = ((data.get('studio') or {}).get('assets') or {}).get(key)
            if not asset or key in ('audio', 'music') or asset.get('kind') != 'video':
                raise ValueError('Choose a video clip for this.')
            f, speed = folder(pid), composition_model.finite(sent.get('speed', 1), 0.25, 4)
            path = composition_model.local_asset(f, asset)
            begin, long = composition_model.finite(sent.get('second', 0), 0, 7200), composition_model.finite(sent.get('length'), 0.05, 7200)
            needed = clip_fixes.pictures_needed(clip_fixes.rate_of(path), speed)
            wanted, factor = composition_model.checked_wishes(sent.get('wanted') or {}), needed if sent.get('smooth') is True else 1
            if sent.get('estimate') is True:
                return jsonify(seconds=clip_fixes.estimate(path, begin, long, wanted, factor), needed=needed)
            if data['state'] == 'busy' or sent.get('revision') != data['revision']:
                return jsonify(error='Project changed or is processing. Reload it.'), 409
            if not wanted and factor == 1:
                raise ValueError('Choose what should be better first.')
            def work(d, f):
                report = progress_reporter(d, 'Making your clip better…', long + 2 * clip_fixes.SPARE)
                better = clip_fixes.make(f, asset['file'], begin, long, wanted, factor, bool(asset.get('has_audio')), ffmpeg, report)
                shown = dict(file=better['file'], kind='video')
                if captions_live.note_facts({'copy': shown}, f):
                    captions_live.make_view(shown, f, ffmpeg)
                    better['view'] = shown['view']
                d['better_clip'], d['_completion_notice'] = dict(better, token=str(sent.get('token'))[:40]), 'Your clip is better now.'
            return launch(data, 'Making your clip better…', work)

    @bp.post('/api/captions/<pid>/person')
    def find_person(pid):
        """Find the person in the pictures over which words lie, so that the words can lie behind them (person_mask.py).

        With ``estimate`` nothing is done: it says about how many seconds of work are left, 0 when all is there, and whether the model is here.
        """
        sent = request.get_json(silent=True) or {}
        with lock:
            data = read(pid)
            composed = bool(data.get('live') and data.get('studio'))
            if sent.get('estimate') is True:
                return jsonify(seconds=person_mask.estimate(data, folder(pid)) if composed else 0, people=person_mask.verdict(data, folder(pid)) if composed else '',
                               installed=person_mask.models.installed(person_mask.MODEL))
            if data['state'] == 'busy' or sent.get('revision') != data['revision']:
                return jsonify(error='Project changed or is processing. Reload it.'), 409
            if not composed:
                raise ValueError('Finish preparing the project first.')
            person_mask.models.ensure(person_mask.MODEL)  # says at once when the model has to be downloaded first

            def work(d, f):
                said = person_mask.complete(d, f, progress_reporter(d, FINDING, 1))
                person_mask.forget_unused(d, f, time.time() - 86400)
                d['_completion_notice'] = {'nobody': 'No person was found in this video, so the words stay in front.',
                                           'crowd': 'There are many people in this video. That does not look clean, so the words stay in front.'}.get(said, 'Your words are behind the person now.')
            return launch(data, FINDING, work)

    @bp.post('/api/captions/<pid>/sound-with-effects')
    def sound_with_effects(pid):
        """Hand the preview one of the project's sounds with the chosen effects. Nothing in the project changes, so work on it can go on meanwhile."""
        sent = request.get_json(silent=True) or {}
        chosen = dict(noise_cancel=sent.get('noise_cancel') is True, voice_isolation=sent.get('voice_isolation') is True,
                      audio_effect=str(sent.get('audio_effect') or 'none'))
        if chosen['audio_effect'] not in composition_model.AUDIO_EFFECTS:
            raise ValueError('Choose a supported video filter and audio effect.')
        d = read(pid)
        if not d.get('studio'):
            raise ValueError('Finish preparing the project first.')
        which = str(sent.get('of') or 'audio')  # the main sound, the added music, or the file of a layer
        source = d['layer_media'].get(which) if which.startswith('m_') else d['studio']['assets'].get(which)
        if not source:
            raise ValueError('This sound is no longer in the project.')
        return jsonify(file=captions_live.sound_with_effects(folder(pid), source, chosen, ffmpeg))

    @bp.get('/api/captions/colour-tables')
    def colour_tables():
        """What every filter does to every colour, for the preview. ``X-Filters`` names them in their order."""
        return Response(colour_table.filter_tables(), mimetype='application/octet-stream', headers={'X-Filters': ','.join(composition_model.VIDEO_FILTERS)})

    @bp.get('/api/captions/<pid>/loudness')
    def loudness(pid):
        """How loud each clip, the main sound, the music and each layer with sound are, in LUFS. What has no sound is left out."""
        with lock:
            d = read(pid)
        files = {**(d.get('studio') or {}).get('assets', {}), **d['layer_media']}
        found = {}
        for key, entry in files.items():
            if entry.get('kind') == 'image' or entry.get('has_audio') is False or not entry.get('file'):
                continue
            path = composition_model.local_asset(folder(pid), entry)
            known = (str(path), path.stat().st_mtime_ns)
            if known not in loudness_known:
                loudness_known[known] = clip_copies.loudness(path)
            if loudness_known[known] is not None:
                found[key] = loudness_known[known]
        return jsonify(found)

    @bp.get('/api/captions/<pid>/beats')
    def beats(pid):
        """The times of the beats of the project's song. They are empty when it has no steady beat, as when somebody only talks."""
        with lock:
            d = read(pid)
        return jsonify(captions_live.beats(d['studio'], folder(pid)) if d.get('studio') else [])

    @bp.get('/api/captions/<pid>/strip/<asset>')
    def clip_strip(pid, asset):
        """Small frames of a clip, for its block on the timeline."""
        with lock:
            entry = ((read(pid).get('studio') or {}).get('assets') or {}).get(asset)
        name, length = captions_live.strip(folder(pid), entry, ffmpeg) if entry else (None, 0)
        if not name:
            return jsonify(error='This clip has no pictures.'), 404
        answer = send_file(folder(pid) / name)
        answer.headers['X-Clip-Length'] = f'{length:.3f}'
        return answer

    @bp.post('/api/captions/<pid>/restore-composition')
    def restore_composition(pid):
        with lock:
            d = read(pid)
            if d['state']=='busy' or request.get_json().get('revision') != d['revision']:
                return jsonify(error='Reload the project before restoring.'),409
            backup = d.get('composition_backup')
            if not backup: raise ValueError('No previous composition is available.')
            old = composition_snapshot(d)
            for key in old: d.pop(key,None)
            d.update(copy.deepcopy(backup),composition_backup=old,state='ready',status='Previous composition restored')
            d['revision'] += 1
            write(d)
            # Read again: a video made before layers existed has none, and may hold a "Picture on top" to turn into one.
            return jsonify(read(pid))

    def keep_cover(d, f, video):
        """Save the first picture of a short export as the project's cover."""
        picture = f / f'.working_{uuid.uuid4().hex[:12]}.jpg'
        try:
            ffmpeg(['-i', video.name, '-frames:v', '1', '-vf', 'scale=in_color_matrix=bt709:out_range=pc,format=rgb24', '-q:v', '2', picture.name], f)
            saved = saved_work.place_copy(picture, saved_work.export_dir(save_dir, 'captions'), saved_work.readable_stem(d['name']) + ' cover', '.jpg', link=False)
        finally:
            picture.unlink(missing_ok=True)
        d['last_export_path'], d['_completion_notice'] = saved, 'Cover saved to Exports > Captions Studio.'
        if export_saved:
            export_saved(saved)

    def export_parts(windows, together, studio, f, output, look, after, has_audio, bitrate, encoder, progress):
        """Export a long video, or one with very many clips, in parts, which are then joined without encoding them again.

        Several parts are drawn at once where the PC can do it, because FFmpeg keeps only a few cores busy with one.
        Returns the encoder, or None when the parts did not come out alike and cannot be joined.
        """
        heard, listed = f / (output.stem + '.wav'), f / (output.stem + '.txt')
        files = [output.with_name(f'{output.stem}_{number}.mp4') for number in range(len(windows))]
        try:
            ffmpeg(composition_render.sound_args(studio, f, heard.name, has_audio, look['layers'], look['layer_media'], (0, windows[-1][1])), f)
            after += f',{ONE_MARK},setpts=PTS-STARTPTS'
            done, wanted = [0.0] * len(windows), process.cancellation_check()

            def draw(number, force_cpu):
                begin, end = windows[number]

                def reached(seconds):
                    with telling:
                        done[number] = min(seconds, end - begin)
                        progress(sum(done))
                with process.cancellation_scope(lambda: wanted() or failed.is_set()):
                    seen, drawing, _ = composition_render.check_args(studio, f, heard.name, (begin, end), beside=True, **look)
                    beside = ['-map', '[beside]', '-c:a', 'pcm_s16le', '-ac', '1', '-ar', '8000', '-t', f'{end - begin:.4f}'] if '[beside]' in drawing else []
                    return ffmpeg([*seen.args, '-filter_complex', drawing.replace('[out]', '[composed]') + f';[composed]{after}[out]', '-map', '[out]', *beside,
                                   '-frames:v', str(round((end - begin) * look['fps'])), '-r', str(look['fps']), *encoder(force_cpu), '-pix_fmt', 'yuv420p', '-video_track_timescale', '90000', files[number].name],
                                  f, progress=reached)

            def draw_all(numbers, force_cpu, together):
                """The encoder that made each of these parts. When one fails the others stop too."""
                with ThreadPoolExecutor(together) as pool:
                    waiting = {pool.submit(draw, number, force_cpu): number for number in numbers}
                    try:
                        for one in as_completed(waiting):
                            used[waiting[one]] = one.result()
                    except BaseException:
                        failed.set()
                        for one in waiting:
                            one.cancel()
                        raise

            used, failed, telling = {}, threading.Event(), threading.Lock()
            try:
                draw_all(range(len(windows)), False, together)
            except Exception:
                if together == 1 or wanted():
                    raise
                failed.clear()  # several at once can be too much for this PC, so one after the other before giving up
                draw_all(range(len(windows)), False, 1)
            if len(set(used.values())) > 1:  # the graphics card refused some of them, perhaps only because they came at once
                draw_all([number for number, name in used.items() if name.startswith('lib')], False, 1)
            if len(set(used.values())) > 1:
                draw_all(range(len(windows)), True, 1)
            if len(set(used.values())) > 1 or len({re.sub(r'\d+ kb/s.*', '', layer_media.video_line(file)[1]) for file in files}) > 1:
                return None
            # How long each part's picture is has to be said, because a sound beside it can last a hair longer.
            lengths = [round((end - begin) * look['fps']) / look['fps'] for begin, end in windows]
            listed.write_text(''.join(f"file '{file.name}'\n" + f'duration {long:.6f}\n' for file, long in zip(files, lengths)), encoding='utf-8')
            ffmpeg(['-f', 'concat', '-safe', '0', '-i', listed.name, '-i', heard.name, '-map', '0:v', '-map', '1:a', '-c', 'copy', '-c:a', 'aac', '-b:a', bitrate, '-movflags', '+faststart', output.name], f)
            return used[0]
        finally:
            for file in (heard, listed, *files):
                file.unlink(missing_ok=True)

    @bp.post('/api/captions/<pid>/render')
    def render(pid):
        with lock:
            data = read(pid)
            options = request.get_json()
            if data['state'] == 'busy':
                return jsonify(error='Wait for the current task.'), 409
            fx_keys = ('video_filter', 'vignette', 'film_grain', 'sharpen', 'chromatic',
                       'noise_cancel', 'voice_isolation', 'audio_effect', 'visualizer')
            has_fx = any(data.get('style', {}).get(k, DEFAULT_STYLE[k]) != DEFAULT_STYLE[k] for k in fx_keys)
            cover = options.get('cover') is True  # only the picture at ``start``, kept as a file of its own
            if not cover and not data['cues'] and not data.get('composition') and not has_fx and not data['layers']:
                raise ValueError('Add and save captions before rendering.')
            layer_media.require_files(data, folder(pid))
            start = round(number(options.get('start', 0), 0, data['duration']), 3)
            preview = bool(options.get('preview')) or cover
            if cover:
                start = min(start, max(0, round(data['duration'] - 0.2, 3)))
            quality = str(options.get('quality', 'standard')).strip().lower()
            if quality not in composition_model.RENDER_QUALITIES:
                raise ValueError('Choose a supported render quality preset.')
            q_spec = composition_model.RENDER_QUALITIES[quality]
            def work(d, f):
                if d.get('composition') and d.get('studio'):
                    follow_faces(d, d['studio']['settings'], d['studio']['assets'], f)
                token = uuid.uuid4().hex[:12]
                ass = f / (token + '.ass')
                output = ('check_' if preview else 'captioned_') + token + '.mp4'
                temporary, heard = f / ('.working_' + output), token + '.wav'  # the sound of a five-second check
                clip = min(0.2 if cover else 5, d['duration']-start) if preview else d['duration']
                words = dict(skip_unapproved=bool(options.get('skip_unapproved')), window=(start, start + clip) if preview else None)
                under = f / (token + '_behind.ass')  # the captions that lie behind the person
                try:
                    person = None
                    if d.get('live') and d.get('composition') and person_mask.times_behind(d):
                        if person_mask.models.installed(person_mask.MODEL) and person_mask.missing(d, f):
                            person_mask.complete(d, f, progress_reporter(d, FINDING, 1))
                        person = person_mask.for_export(d, f)
                    if person:
                        under.write_text(ass_text(d, **words, part='behind'), encoding='utf-8-sig')
                        person['subtitles'] = f'ass={under.name}:fontsdir=caption_fonts'
                    ass.write_text(ass_text(d, **words, part='front' if person else None), encoding='utf-8-sig')
                    gather_fonts(f)
                    style_cfg = {**DEFAULT_STYLE, **d.get('style', {})}
                    baked = d.get('composition') if isinstance(d.get('composition'), dict) else {}
                    fx_already_baked = baked.get('fx_baked', True)
                    render_fx = {
                        k: (DEFAULT_STYLE[k] if (fx_already_baked and style_cfg[k] == baked.get(k, DEFAULT_STYLE[k])) else style_cfg[k])
                        for k in ('video_filter', 'vignette', 'film_grain', 'sharpen', 'chromatic',
                                  'noise_cancel', 'voice_isolation', 'audio_effect')
                    }
                    if q_spec.get('max_side') == 720:
                        scale_vf = "scale=w='min(720,iw)':h='min(720,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2"
                    elif q_spec.get('max_side') == 2160:
                        scale_vf = "scale=w='if(gt(iw,ih),3840,2160)':h='if(gte(iw,ih),2160,3840)':force_original_aspect_ratio=increase:force_divisible_by=2"
                    else:
                        scale_vf = 'scale=trunc(iw/2)*2:trunc(ih/2)*2'
                    if q_spec.get('fps'):
                        scale_vf += f",fps={q_spec['fps']}"
                    subtitles = f'ass={ass.name}:fontsdir=caption_fonts'
                    # The picture in three parts: the video with its look, the layers over it, the captions over those.
                    look, seek, after = composition_model.video_fx_chain(render_fx), [], [subtitles, scale_vf]
                    if preview:
                        # Seek on the input (fast), shift frames back to source time for the layers and the
                        # subtitle filter, then restart the clip at zero.
                        seek = ['-ss', f'{start:.3f}', '-t', f'{clip:.3f}']
                        look, after = [f'setpts=PTS+{start:.3f}/TB', *look], [subtitles, 'setpts=PTS-STARTPTS', scale_vf]
                    composed = bool(d.get('composition') and d.get('studio'))
                    inputs = composition_render.Inputs()
                    inputs.add(d['source'], *seek)
                    if preview and not composed: inputs.add(heard)
                    window = (start, start + clip) if preview else None
                    overlays, sounds = composition_render.add_layers(inputs, d['layers'], d['layer_media'], f, d['width'], d['height'],
                                                                     q_spec.get('fps') or 30, window=window, sound=not preview, total=d['duration'])
                    graph = composition_render.place_on_top('[0:v]' + (','.join(look) or 'null'), overlays, (d['width'], d['height']), q_spec.get('fps') or 30,
                                                          layer_media.unmarked_matrix([f / d['source']], d['height']) if overlays else None,
                                                          start if preview else 0)
                    graph.append('[bg]' + ','.join(after) + '[out]')
                    af_chain = composition_model.audio_fx_chain(render_fx)

                    def whole_sound(sounds):
                        """The sound of the whole video, with its effects and the layers' own sounds, as ``[aout]``."""
                        if not sounds:
                            return [f"[0:a:0]{','.join(af_chain) or 'anull'}[aout]"]
                        main = '[0:a:0]' if 'audio_kbps' in export_size.inspect(f / d['source']) else f"anullsrc=r=44100:cl=stereo,atrim=duration={d['duration']:.3f},"
                        chain = ['asetpts=PTS-STARTPTS', *af_chain, composition_render.AS_HEARD, 'apad', f"atrim=duration={d['duration']:.3f}"]
                        return [main + ','.join(chain) + '[song]', *(f'{line}[layersound{index}]' for index, line in enumerate(sounds)),
                                composition_render.mix(['song', *(f'layersound{index}' for index in range(len(sounds)))], 'aout')]

                    if sounds:
                        graph += whole_sound(sounds)
                    if preview and not composed:
                        # The check's sound is cut out of the whole sound, so that echoes and effects are in the middle of their work, as in the export.
                        audible = 'audio_kbps' in export_size.inspect(f / d['source'])
                        listening = composition_render.Inputs()
                        listening.add(d['source'])
                        _, own = composition_render.add_layers(listening, d['layers'], d['layer_media'], f, d['width'], d['height'], 30, picture=False)
                        spoken = whole_sound(own) if own or audible else ['anullsrc=r=44100:cl=stereo[aout]']
                        ffmpeg([*listening.args, '-filter_complex', ';'.join([*spoken, f'[aout]{composition_render.cut_to(start, start + clip)}[part]']),
                                '-map', '[part]', '-c:a', 'pcm_s16le', heard], f)
                    args = [*inputs.args, '-filter_complex', ';'.join(graph), '-map', '[out]', '-map', '1:a:0' if preview else '[aout]' if sounds else '0:a:0?']
                    if af_chain and not sounds and not preview:
                        args += ['-af', ','.join(af_chain)]
                    if preview and not composed:
                        # Counting the time from zero hides the frame rate, and FFmpeg would take 25 pictures a second then.
                        args += ['-r', str(q_spec.get('fps') or export_size.inspect(f / d['source']).get('fps', 30))]
                    if composed:
                        # Render original assets in one pass, avoiding another encode of the preview.
                        studio = copy.deepcopy(d['studio'])
                        for key in ('video_filter', 'vignette', 'film_grain', 'sharpen', 'chromatic',
                                    'noise_cancel', 'voice_isolation', 'audio_effect'):
                            studio['settings'][key] = style_cfg[key]
                        studio['settings']['visualizer'] = False  # Drawn once, by the ASS caption layer.
                        has_audio = False
                        for key, asset in studio['assets'].items():
                            if asset.get('kind') == 'video' and 'has_audio' not in asset:
                                probe = process.run([imageio_ffmpeg.get_ffmpeg_exe(), '-i', str(composition_model.local_asset(f,asset))],capture_output=True)
                                asset['has_audio'] = b'Audio:' in probe.stderr
                            if key != 'audio':
                                has_audio = has_audio or bool(asset.get('has_audio'))
                        size = composition_model.frame_size(studio['settings'])
                        if quality == '4k':
                            size = tuple(x*2 for x in size)
                        fps = 60 if quality == '60fps' else 30
                        look = dict(fps=fps,output_size=size,layers=d['layers'],layer_media=d['layer_media'],person=person,**composition_colours(studio, f))
                        if preview:
                            # The whole sound is quick to work out; of the picture only these seconds are drawn, at their own time.
                            ffmpeg(composition_render.sound_args(studio,f,heard,has_audio,d['layers'],d['layer_media'],window), f)
                            seen, drawing, number = composition_render.check_args(studio, f, heard, window, **look)
                            args = [*seen.args, '-filter_complex', drawing.replace('[out]', '[composed]') + ';[composed]' + ','.join([subtitles, 'setpts=PTS-STARTPTS', scale_vf, ONE_MARK]) + '[out]',
                                    '-map', '[out]', '-map', f'{number}:a:0', '-t', f'{clip:.3f}', '-r', str(fps)]
                        else:
                            together = composition_render.at_once(size, d['duration'])
                            windows = composition_render.parts(studio, f, size, fps, bool(person), together)
                            whole = composition_model.render_args(studio,f,temporary.name,has_audio,True,**look)
                            # Keep inputs, graph and maps; apply the chosen encoder below.
                            args = whole[:hwaccel.encoder_position(whole)]
                            gi = args.index('-filter_complex')+1
                            args[gi] = args[gi].replace('[out]', '[composed]') + ';[composed]' + ','.join([subtitles, scale_vf, ONE_MARK]) + '[out]'

                    def encoder(force_cpu=False):
                        try:
                            return hwaccel.get_video_encoder_args(codec='h264', quality=quality, force_cpu=force_cpu or bool(options.get('force_cpu')))
                        except Exception:
                            return ['-c:v', 'libx264', '-preset', q_spec['preset'], '-crf', q_spec['crf']]
                    progress = progress_reporter(d, 'Rendering five-second check…' if preview else 'Exporting captioned video…', clip)
                    completed_encoder = None
                    if composed and not preview and len(windows) > 1:
                        completed_encoder = export_parts(windows, together, studio, f, temporary, look, f'{subtitles},{scale_vf}', has_audio, q_spec['audio_bitrate'], encoder, progress)
                    if completed_encoder is None:
                        completed_encoder = ffmpeg([*args, *encoder(), '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', q_spec['audio_bitrate'], '-movflags', '+faststart', temporary.name], f,
                                                   progress=progress)
                    if cover:
                        keep_cover(d, f, temporary)
                        return
                    os.replace(temporary, f / output)
                    d['exports'].append(output)
                    d['last_render'] = output
                    prune_renders(d, f)
                    d['_completion_notice'] = f'Export ready ({completed_encoder or "CPU"}).'
                    if not preview:
                        # The project keeps its own copy; this one is where the user looks for it.
                        try:
                            saved = saved_work.place_copy(f / output, saved_work.export_dir(save_dir, 'captions'),
                                                          saved_work.readable_stem(d['name']), '.mp4')
                        except OSError as exc:
                            d['_completion_notice'] = f'Export ready, but it could not be saved to Exports > Captions Studio: {exc}'
                        else:
                            d['last_export_path'] = saved
                            d['placed'] = [name for name in d.get('placed', []) if name in d['exports']] + [output]  # the Library shows the copy in Exports
                            d['_completion_notice'] = f'Saved to Exports > Captions Studio ({completed_encoder or "CPU"}).'
                            if export_saved:
                                export_saved(saved)
                finally:
                    ass.unlink(missing_ok=True)
                    under.unlink(missing_ok=True)
                    (f / heard).unlink(missing_ok=True)
                    temporary.unlink(missing_ok=True)
            return launch(data, 'Rendering five-second check…' if preview else 'Exporting captioned video…', work)
