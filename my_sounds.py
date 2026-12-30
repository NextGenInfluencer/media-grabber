"""A person's own short sounds for Captions Studio. Each is added once and is there in every project of this PC.

They lie in one folder, next to a list of their names. A project gets a copy of the ones it uses, so deleting one here changes no project.
"""
import json
from pathlib import Path
import re
import shutil
import uuid

from flask import jsonify, request, send_file

import composition_render
import creator_composition as model
import export_size

FOLDER = 'My sounds'
LONGEST = 120  # seconds
MOST = 300
LARGEST = 200 * 1024 * 1024  # of the file a sound is taken from
KINDS = model.AUDIO | model.VIDEOS | {'.aac', '.opus', '.oga'}


def _clean_name(name):
    return re.sub(r'\s+', ' ', re.sub(r'[\x00-\x1f\x7f]', ' ', str(name or ''))).strip()[:60]


class Sounds:
    def __init__(self, folder):
        self.folder, self.list = Path(folder), Path(folder) / 'sounds.json'

    def all(self):
        """The sounds whose files are there, the newest first."""
        try:
            held = json.loads(self.list.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return []
        return [one for one in held if isinstance(one, dict) and re.fullmatch(r'[0-9a-f]{12}', str(one.get('id'))) and self.path(one['id']).is_file()]

    def path(self, key):
        return self.folder / f'sound_{key}.m4a'

    def find(self, key):
        found = next((one for one in self.all() if one['id'] == key), None)
        if not found:
            raise ValueError('This sound is no longer in My sounds.')
        return found

    def _write(self, sounds):
        self.folder.mkdir(parents=True, exist_ok=True)
        working = self.list.with_suffix('.tmp')
        working.write_text(json.dumps(sounds, ensure_ascii=False, indent=1), encoding='utf-8')
        working.replace(self.list)

    def add(self, source, name, run_ffmpeg):
        """Keep the sound of a file, which may also be a video. The file itself stays as it is."""
        sounds = self.all()
        if len(sounds) >= MOST:
            raise ValueError(f'My sounds can hold up to {MOST} sounds. Delete some first.')
        facts = export_size.inspect(source)
        if 'audio_kbps' not in facts:
            raise ValueError('There is no sound in this file.')
        if (facts.get('seconds') or 0) > LONGEST + 1:
            raise ValueError('A sound for My sounds can be up to 2 minutes long. Add a longer one as a song.')
        key = uuid.uuid4().hex[:12]
        self.folder.mkdir(parents=True, exist_ok=True)
        try:
            run_ffmpeg(['-i', str(Path(source).resolve()), '-map', '0:a:0', '-vn', '-map_metadata', '-1', '-t', str(LONGEST), '-af', composition_render.AS_HEARD,
                        '-ac', '2', '-c:a', 'aac', '-b:a', '256k', '-movflags', '+faststart', self.path(key).name], self.folder)
            seconds = export_size.inspect(self.path(key)).get('seconds') or 0
            if seconds < 0.03:
                raise ValueError('There is no sound in this file.')
        except Exception:
            self.path(key).unlink(missing_ok=True)
            raise
        entry = dict(id=key, name=_clean_name(name) or 'Sound', seconds=round(seconds, 2))
        self._write([entry, *sounds])
        return entry

    def rename(self, key, name):
        self.find(key)
        if not (name := _clean_name(name)):
            raise ValueError('Give the sound a name.')
        self._write([{**one, 'name': name} if one['id'] == key else one for one in self.all()])

    def remove(self, key):
        self.find(key)
        self._write([one for one in self.all() if one['id'] != key])
        self.path(key).unlink(missing_ok=True)


def register_sound_routes(bp, sounds, lock, is_allowed_media, run_ffmpeg):
    @bp.get('/api/captions/my-sounds')
    def my_sounds():
        with lock:
            return jsonify(sounds=sounds.all())

    @bp.post('/api/captions/my-sounds')
    def add_my_sound():
        """Add the sound of a file from the PC (``file``) or from the Library (``path``)."""
        upload, library = request.files.get('file'), request.form.get('path', '')
        name = Path(upload.filename if upload else library).name
        if Path(name).suffix.lower() not in KINDS:
            raise ValueError('Choose a sound (MP3, WAV, M4A, FLAC or OGG) or a video with sound.')
        if not upload and (not is_allowed_media(library) or not Path(library).is_file()):
            raise ValueError('Choose a file from your downloads or from your computer.')
        held = None
        try:
            if upload:
                sounds.folder.mkdir(parents=True, exist_ok=True)
                held = sounds.folder / f'.working_{uuid.uuid4().hex[:12]}{Path(name).suffix.lower()}'
                with held.open('wb') as target:
                    shutil.copyfileobj(upload.stream, target)
            source = held or Path(library)
            if source.stat().st_size > LARGEST:
                raise ValueError('This file is too large for My sounds. Choose a shorter one.')
            with lock:
                sounds.add(source, Path(name).stem, run_ffmpeg)
                return jsonify(sounds=sounds.all()), 201
        finally:
            if held:
                held.unlink(missing_ok=True)

    @bp.get('/api/captions/my-sounds/<key>')
    def hear_my_sound(key):
        with lock:
            sounds.find(key)
        return send_file(sounds.path(key), mimetype='audio/mp4', conditional=True)

    @bp.put('/api/captions/my-sounds/<key>')
    def rename_my_sound(key):
        with lock:
            sent = request.get_json(silent=True)
            sounds.rename(key, sent.get('name') if isinstance(sent, dict) else '')
            return jsonify(sounds=sounds.all())

    @bp.delete('/api/captions/my-sounds/<key>')
    def remove_my_sound(key):
        with lock:
            sounds.remove(key)
            return jsonify(sounds=sounds.all())
