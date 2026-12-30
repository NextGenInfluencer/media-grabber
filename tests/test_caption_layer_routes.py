"""Layers through the real routes: adding files, saving, copying a project, "Update video" and a real export."""
import tests._isolation  # Must precede application imports.
import copy
import io
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from flask import Flask
import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw

import caption_layers
from assets import hwaccel
import captions_layer_media
from captions import register_captions

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
RED, GREEN, BLUE, YELLOW = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)


def picture(size, colour, kind='PNG', **extra):
    data = io.BytesIO()
    Image.new('RGB', size, colour).save(data, format=kind, **extra)
    return data.getvalue()


def make_video(path, *colours, size='320x180', seconds=1):
    """A small video with sound that shows each colour for ``seconds``, one after the other."""
    inputs, labels = [], ''
    for number, colour in enumerate(colours):
        inputs += ['-f', 'lavfi', '-i', f'color={colour}:size={size}:rate=10:duration={seconds}']
        labels += f'[{number}:v]'
    subprocess.run([FFMPEG, '-y', *inputs, '-f', 'lavfi', '-i', f'sine=frequency=440:duration={seconds * len(colours)}',
                    '-filter_complex', f'{labels}concat=n={len(colours)}:v=1:a=0[v]', '-map', '[v]', '-map', f'{len(colours)}:a',
                    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(path)], capture_output=True, check=True)


class LayerRouteTests(unittest.TestCase):
    def setUp(self):
        artifacts = Path(__file__).resolve().parents[1] / 'audit_artifacts'
        artifacts.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=artifacts)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.downloads = self.root / 'downloads'
        self.downloads.mkdir()
        self.source = self.root / 'source.mp4'
        make_video(self.source, 'black', size='640x360', seconds=4)
        app = Flask('layer_test')
        register_captions(app, self.root / 'library', lambda: None, lambda: None, lambda: None,
                          lambda path: Path(path).parent == self.downloads)
        self.client = app.test_client()
        self.pid = self.client.post('/api/captions', data={'video': (io.BytesIO(self.source.read_bytes()), 'main.mp4')}).json['id']
        self.project = self.wait()
        self.folder = self.root / 'library' / 'Caption Projects' / self.pid

    def wait(self, state='ready'):
        for _ in range(600):
            data = self.client.get('/api/captions/' + self.pid).json
            if data.get('state') != 'busy':
                self.assertEqual(data.get('state'), state, data.get('status'))
                return data
            time.sleep(.05)
        raise TimeoutError('The job did not finish')

    def add(self, content, name, at=0, expect=None, **more):
        response = self.client.post(f'/api/captions/{self.pid}/layers', data={
            'revision': self.project['revision'], 'time': at, 'file': (io.BytesIO(content), name), **more})
        self.assertEqual(response.status_code, expect or (201 if name.lower().endswith(('.png', '.jpg', '.webp')) else 202), response.json)
        if response.status_code < 300:
            self.project = self.wait()
        return response

    def save(self, expect=200, **changes):
        response = self.client.put('/api/captions/' + self.pid, json={**self.project, **changes})
        self.assertEqual(response.status_code, expect, response.json)
        if expect == 200:
            self.project = response.json
        return response

    def export(self, **options):
        response = self.client.post(f'/api/captions/{self.pid}/render', json={'quality': 'standard', **options})
        self.assertEqual(response.status_code, 202, response.json)
        self.project = self.wait()
        return self.folder / self.project['last_render']

    def frame(self, path, at, size):
        """One exported frame as numbers: rows, columns, red green blue."""
        raw = subprocess.run([FFMPEG, '-v', 'error', '-ss', str(at), '-i', str(path), '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
                             capture_output=True, check=True).stdout
        return np.frombuffer(raw, dtype=np.uint8).reshape(size[1], size[0], 3).astype(int)

    def seen(self, frame, colour):
        """The box that holds every pixel of this colour: left, top, right, bottom, or None."""
        near = np.all(np.abs(frame - np.array(colour)) < 90, axis=2)
        rows, columns = np.nonzero(near)
        return (columns.min(), rows.min(), columns.max() + 1, rows.max() + 1) if len(rows) else None

    def assert_sits(self, frame, colour, layer, size, within=2):
        """The layer's colour is where the layer's numbers say, cut off at the edge of the frame."""
        box = caption_layers.box(layer, self.project['layer_media'][layer['media']], *size)
        expected = (max(0, box.left), max(0, box.top), min(size[0], box.left + box.width), min(size[1], box.top + box.height))
        found = self.seen(frame, colour)
        self.assertIsNotNone(found, f'{layer["name"]} is not in the frame')
        for side, (got, wanted) in enumerate(zip(found, expected)):
            self.assertLessEqual(abs(got - wanted), within, f'{layer["name"]}, side {side}: found {found}, expected {expected}')

    # Adding

    def test_a_picture_becomes_a_layer_in_the_middle_at_the_red_line(self):
        response = self.add(picture((400, 200), RED), 'My logo.png', at=1.5)
        layer, = response.json['layers']
        media = response.json['layer_media'][layer['media']]
        self.assertEqual((layer['kind'], layer['name'], layer['x'], layer['y'], layer['start'], layer['duration']),
                         ('image', 'My logo.png', 50.0, 50.0, 1.5, 2.5))  # four seconds, cut at the end of a 4-second video
        self.assertEqual((media['kind'], media['width'], media['height'], media['name']), ('image', 400, 200, 'My logo.png'))
        self.assertRegex(media['file'], r'^layer_[0-9a-f]{12}\.png$')
        self.assertEqual(response.json['status'], 'Layer added. Drag it on the preview to place it.')
        served = self.client.get(f'/api/captions/{self.pid}/media/{media["file"]}')
        self.assertEqual(served.status_code, 200)
        self.assertEqual(Image.open(io.BytesIO(served.data)).size, (400, 200))
        served.close()
        # The project file on disk holds the same layer, so it is there after a restart.
        self.assertEqual(json.loads((self.folder / 'project.json').read_text(encoding='utf-8'))['layers'], [layer])

    def test_a_file_dropped_on_the_preview_becomes_a_layer_there(self):
        self.add(picture((400, 200), RED), 'logo.png', x=20, y=75.5)
        layer, = self.project['layers']
        self.assertEqual((layer['x'], layer['y']), (20.0, 75.5))
        self.add(picture((400, 200), RED), 'outside.png', expect=400, x=20, y=101)

    def test_a_layer_saved_before_layers_could_turn_is_read_whole(self):
        self.add(picture((400, 200), RED), 'logo.png')
        file = self.folder / 'project.json'
        saved = json.loads(file.read_text(encoding='utf-8'))
        for key in ('rotation', 'mirror'):
            saved['layers'][0].pop(key)
        file.write_text(json.dumps(saved), encoding='utf-8')
        self.project = self.client.get('/api/captions/' + self.pid).json
        layer, = self.project['layers']
        self.assertEqual((layer['rotation'], layer['mirror']), (0.0, False))
        self.save()  # and it can be saved and exported as it is
        self.assertIsNotNone(self.seen(self.frame(self.export(), 1.0, (640, 360)), RED))

    def test_a_clip_gets_a_small_preview_copy_with_its_sound(self):
        clip = self.root / 'clip.mp4'
        make_video(clip, 'red', 'blue', size='1280x720', seconds=1)
        self.add(clip.read_bytes(), 'clip.mp4', at=1)
        layer, = self.project['layers']
        media = self.project['layer_media'][layer['media']]
        self.assertEqual((media['kind'], media['width'], media['height'], media['has_audio']), ('video', 1280, 720, True))
        self.assertAlmostEqual(media['duration'], 2.0, delta=0.15)
        self.assertEqual((layer['start'], layer['duration']), (1.0, media['duration']))
        self.assertRegex(media['preview'], r'^layerview_[0-9a-f]{12}\.mp4$')
        probe = subprocess.run([FFMPEG, '-i', str(self.folder / media['preview'])], capture_output=True, text=True).stderr
        self.assertIn('720x406', probe)  # the longer side is 720, and both sides are even
        self.assertIn('Audio: aac', probe)
        self.assertEqual((self.folder / media['file']).read_bytes(), clip.read_bytes())  # the file itself is kept as it was
        served = self.client.get(f'/api/captions/{self.pid}/media/{media["preview"]}')
        self.assertEqual(served.status_code, 200)
        served.close()

    def test_a_file_from_the_downloads_folder_can_be_a_layer_and_other_paths_cannot(self):
        (self.downloads / 'saved.jpg').write_bytes(picture((300, 300), GREEN, 'JPEG'))
        outside = self.root / 'private.png'
        outside.write_bytes(picture((10, 10), RED))
        form = lambda path: {'revision': self.project['revision'], 'time': 0, 'path': str(path)}  # noqa: E731
        self.assertEqual(self.client.post(f'/api/captions/{self.pid}/layers', data=form(outside)).status_code, 400)
        self.assertEqual(self.client.post(f'/api/captions/{self.pid}/layers', data=form(self.downloads / 'missing.png')).status_code, 400)
        response = self.client.post(f'/api/captions/{self.pid}/layers', data=form(self.downloads / 'saved.jpg'))
        self.assertEqual(response.status_code, 201, response.json)
        self.assertEqual(response.json['layers'][0]['name'], 'saved.jpg')
        self.assertTrue((self.downloads / 'saved.jpg').is_file())  # copied, never moved

    def test_a_photo_that_a_phone_marked_as_turned_is_stored_upright(self):
        turned = io.BytesIO()
        mark = Image.Exif()
        mark[0x0112] = 6  # "turn me a quarter to the right"
        Image.new('RGB', (300, 100), RED).save(turned, format='JPEG', exif=mark)
        self.add(turned.getvalue(), 'phone.jpg')
        media, = self.project['layer_media'].values()
        self.assertEqual((media['width'], media['height']), (100, 300))
        with Image.open(self.folder / media['file']) as stored:
            self.assertEqual((stored.size, stored.getexif().get(0x0112, 1)), ((100, 300), 1))

    def test_what_cannot_be_a_layer_is_refused_and_leaves_nothing_behind(self):
        before = sorted(path.name for path in self.folder.iterdir())
        refused = [(b'not a picture at all', 'fake.png', 'could not be read'),
                   (picture((50, 50), RED, 'JPEG'), 'really-a-jpeg.png', 'not the kind of picture its name says'),
                   (b'hello', 'notes.txt', 'A layer can be a picture'),
                   (b'', '', 'A layer can be a picture')]
        for content, name, words in refused:
            with self.subTest(name=name):
                response = self.add(content, name, expect=400)
                self.assertIn(words, response.json['error'])
        self.assertIn('could not be read', self.add(b'GIF89a broken', 'broken.gif', expect=400).json['error'])
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), before)
        self.assertEqual(self.wait()['layers'], [])

    def test_a_file_that_is_not_a_video_fails_the_job_and_leaves_nothing_behind(self):
        before = sorted(path.name for path in self.folder.iterdir())
        response = self.client.post(f'/api/captions/{self.pid}/layers', data={
            'revision': self.project['revision'], 'file': (io.BytesIO(b'not a video'), 'broken.mp4')})
        self.assertEqual(response.status_code, 202)
        failed = self.wait('error')
        self.assertIn('no video or sound the app can read', failed['status'])
        self.assertEqual((failed['layers'], failed['layer_media']), ([], {}))
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), before)

    def test_a_picture_added_after_a_failed_job_leaves_the_project_ready(self):
        self.client.post(f'/api/captions/{self.pid}/layers', data={
            'revision': self.project['revision'], 'file': (io.BytesIO(b'not a video'), 'broken.mp4')})
        self.project = self.wait('error')
        added = self.add(picture((40, 20), RED), 'logo.png').json
        self.assertEqual((added['state'], added['status']), ('ready', 'Layer added. Drag it on the preview to place it.'))

    def test_a_fifth_video_at_one_moment_is_refused_before_its_preview_copy_is_made(self):
        clip = self.root / 'clip.mp4'
        make_video(clip, 'red')
        with patch('captions_layer_media.preview_args', wraps=captions_layer_media.preview_args) as previews:
            for _ in range(caption_layers.MAX_VIDEOS_AT_ONCE):
                self.add(clip.read_bytes(), 'clip.mp4')
            self.assertEqual(previews.call_count, 4)
            before = sorted(path.name for path in self.folder.iterdir())
            self.client.post(f'/api/captions/{self.pid}/layers', data={
                'revision': self.project['revision'], 'file': (io.BytesIO(clip.read_bytes()), 'clip.mp4')})
            failed = self.wait('error')
            self.assertEqual(previews.call_count, 4)
        self.assertIn('Up to 4 videos can play at the same moment', failed['status'])
        self.assertEqual(len(failed['layers']), 4)
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), before)
        # At another moment the same clip is welcome.
        self.project = failed
        self.add(clip.read_bytes(), 'clip.mp4', at=2)
        self.assertEqual(len(self.project['layers']), 5)

    def test_adding_needs_the_current_project(self):
        stale = self.client.post(f'/api/captions/{self.pid}/layers', data={
            'revision': self.project['revision'] + 1, 'file': (io.BytesIO(picture((10, 10), RED)), 'a.png')})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(list(self.folder.glob('layer_*')), [])

    def test_no_more_than_forty_layers(self):
        self.add(picture((10, 10), RED), 'one.png')
        layer = self.project['layers'][0]
        self.save(layers=[{**layer, 'id': f'ly_copy{number:04d}'} for number in range(40)])
        response = self.add(picture((10, 10), RED), 'one-more.png', expect=400)
        self.assertIn('up to 40 layers', response.json['error'])

    # Saving

    def test_layers_are_saved_with_the_project_in_their_order(self):
        self.add(picture((400, 200), RED), 'back.png')
        self.add(picture((100, 100), GREEN), 'front.png', at=1)
        back, front = self.project['layers']
        self.save(layers=[{**front, 'x': 12.5, 'width': 20, 'locked': True}, {**back, 'hidden': True, 'start': 0.4, 'duration': 2}])
        saved = self.client.get('/api/captions/' + self.pid).json['layers']
        self.assertEqual([(layer['name'], layer['x'], layer['hidden'], layer['locked']) for layer in saved],
                         [('front.png', 12.5, False, True), ('back.png', 50.0, True, False)])
        self.assertEqual((saved[1]['start'], saved[1]['duration']), (0.4, 2.0))

    def test_a_save_without_layers_keeps_them(self):
        self.add(picture((400, 200), RED), 'logo.png')
        payload = {key: value for key, value in self.project.items() if key != 'layers'}
        self.assertEqual(self.client.put('/api/captions/' + self.pid, json=payload).json['layers'], self.project['layers'])

    def test_a_save_with_layers_the_app_cannot_use_is_refused_whole(self):
        self.add(picture((400, 200), RED), 'logo.png')
        layer = self.project['layers'][0]
        for broken in ([{**layer, 'width': 0}], [{**layer, 'media': 'm_someone_elses'}], 'layers', [{**layer, 'id': '../x'}]):
            with self.subTest(broken=broken):
                self.save(expect=400, layers=broken)
        self.assertEqual(self.client.get('/api/captions/' + self.pid).json['layers'], [layer])

    def test_a_deleted_layers_file_is_kept_for_a_week_so_undo_can_bring_it_back(self):
        self.add(picture((400, 200), RED), 'logo.png')
        layer, = self.project['layers']
        file = self.folder / self.project['layer_media'][layer['media']]['file']
        self.save(layers=[])
        self.assertTrue(file.is_file())
        self.assertIn('unused_since', self.project['layer_media'][layer['media']])
        self.save(layers=[layer])  # undo
        self.assertNotIn('unused_since', self.project['layer_media'][layer['media']])
        self.save(layers=[])
        with patch('captions_layer_media.time.time', return_value=time.time() + caption_layers.UNUSED_MEDIA_SECONDS + 60):
            self.save(layers=[])
        self.assertFalse(file.exists())
        self.assertEqual(self.project['layer_media'], {})
        self.assertIn('no longer in this project', self.save(expect=400, layers=[layer]).json['error'])

    def test_a_copy_of_the_project_has_its_own_copies_of_the_layer_files(self):
        clip = self.root / 'clip.mp4'
        make_video(clip, 'red')
        self.add(clip.read_bytes(), 'clip.mp4')
        self.add(picture((400, 200), GREEN), 'logo.png')
        self.add(picture((50, 50), BLUE), 'deleted.png')
        self.save(layers=self.project['layers'][:2])
        copy = self.client.post(f'/api/captions/{self.pid}/duplicate', json={'revision': self.project['revision']})
        self.assertEqual(copy.status_code, 201, copy.json)
        self.assertEqual(copy.json['layers'], self.project['layers'])
        self.assertEqual(len(copy.json['layer_media']), 2)  # the deleted layer's file stays behind
        copied = self.folder.parent / copy.json['id']
        for media in copy.json['layer_media'].values():
            self.assertNotIn('unused_since', media)
            for name in (media['file'], media.get('preview')):
                if name:
                    self.assertEqual((copied / name).read_bytes(), (self.folder / name).read_bytes())
        self.assertEqual(len(list(copied.glob('layer*'))), 3)

    # "Update video"

    def test_update_video_moves_layers_with_the_video_and_going_back_restores_them(self):
        self.add(picture((400, 200), RED), 'early.png', at=0.2)
        self.add(picture((400, 200), GREEN), 'late.png', at=2.5)
        early, late = self.project['layers']
        self.save(layers=[{**early, 'duration': 0.5}, {**late, 'duration': 1.5}])
        before = self.project['layers']
        settings = {**self.project['studio']['settings'], 'start': 1.0}  # the first second of the main video is cut away
        response = self.client.post(f'/api/captions/{self.pid}/composition', data={
            'revision': self.project['revision'], 'settings': json.dumps(settings)})
        self.assertIn(response.status_code, (200, 202), response.json)
        self.project = self.wait()
        self.assertAlmostEqual(self.project['duration'], 3.0, delta=0.1)
        # The early layer ended before the new start, so it is gone; the late one starts a second sooner.
        self.assertEqual([(layer['name'], layer['start'], layer['duration']) for layer in self.project['layers']], [('late.png', 1.5, 1.5)])
        self.assertEqual(self.project['composition_backup']['layers'], before)
        restored = self.client.post(f'/api/captions/{self.pid}/restore-composition', json={'revision': self.project['revision']})
        self.assertEqual(restored.json['layers'], before)

    # Older projects

    def old_project_with_a_picture_on_top(self, name, content, **settings):
        """Rewrite the saved project the way a version before layers left it: a "Picture on top" in the studio."""
        (self.folder / name).write_bytes(content)
        path = self.folder / 'project.json'
        saved = json.loads(path.read_text(encoding='utf-8'))
        saved.pop('layers', None), saved.pop('layer_media', None)
        saved['studio']['assets']['broll'] = dict(file=name, kind='image' if name.endswith('.png') else 'video')
        saved['studio']['settings'].update({**dict(broll_start=0.5, broll_duration=2, broll_x=50, broll_y=50, broll_scale=100,
                                                   broll_opacity=1, broll_fade=0), **settings})
        saved['studio']['tracks'].append(dict(kind='overlays', clips=[dict(kind='broll', asset='broll', start=0.5, duration=2)]))
        path.write_text(json.dumps(saved), encoding='utf-8')
        return saved

    def test_an_older_picture_on_top_becomes_a_layer_in_the_same_place(self):
        old = self.old_project_with_a_picture_on_top('asset_0123.png', picture((400, 400), RED), broll_scale=50, broll_x=0, broll_y=100,
                                                     broll_opacity=0.5, broll_fade=0.4)
        project = self.wait()
        layer, = project['layers']
        media = project['layer_media'][layer['media']]
        self.assertEqual((media['file'], media['kind'], media['width'], media['height']), ('asset_0123.png', 'image', 400, 400))
        self.assertEqual((layer['name'], layer['start'], layer['duration'], layer['opacity'], layer['fade_in'], layer['fade_out']),
                         ('Picture on top', 0.5, 2.0, 0.5, 0.4, 0.4))
        # Half the frame's size, in the bottom left corner, cut to the frame's shape.
        box = caption_layers.box(layer, media, 640, 360)
        for got, wanted in zip(box, (0, 180, 320, 180)):
            self.assertAlmostEqual(got, wanted, delta=0.05)
        # The studio no longer holds it, and the project as it was is kept beside the new one.
        self.assertNotIn('broll', project['studio']['assets'])
        self.assertFalse(any(key.startswith('broll_') for key in project['studio']['settings']))
        self.assertEqual([clip for clip in project['studio']['tracks'][3]['clips'] if clip.get('kind') == 'broll'], [])
        self.assertEqual(json.loads((self.folder / 'pre-layers-project.json').read_text(encoding='utf-8')), old)
        # Reading again changes nothing more.
        self.assertEqual(self.wait()['layers'], [layer])
        self.assertEqual(json.loads((self.folder / 'project.json').read_text(encoding='utf-8'))['layers'], [layer])

    def test_an_older_clip_on_top_repeats_as_before_and_gets_its_preview_copy_in_the_editor(self):
        clip = self.root / 'clip.mp4'
        make_video(clip, 'red')
        self.old_project_with_a_picture_on_top('asset_4567.mp4', clip.read_bytes())
        self.project = self.wait()
        layer, = self.project['layers']
        media = self.project['layer_media'][layer['media']]
        self.assertEqual((layer['kind'], layer['loop'], layer['duration']), ('video', True, 2.0))  # a 1-second clip shown for 2
        self.assertNotIn('preview', media)
        response = self.client.post(f'/api/captions/{self.pid}/layers/previews', json={'revision': self.project['revision']})
        self.assertEqual(response.status_code, 202, response.json)
        ready = self.wait()['layer_media'][layer['media']]
        self.assertTrue((self.folder / ready['preview']).is_file())

    def test_an_older_picture_on_top_that_was_switched_off_or_lost_is_only_tidied_away(self):
        self.old_project_with_a_picture_on_top('asset_0123.png', picture((40, 40), RED), broll_duration=0)
        self.assertEqual(self.wait()['layers'], [])
        self.old_project_with_a_picture_on_top('asset_9999.png', picture((40, 40), RED))
        (self.folder / 'asset_9999.png').unlink()
        project = self.wait()
        self.assertEqual((project['layers'], project['missing_assets']), ([], []))

    # Sound

    def tone(self, name, hertz, seconds=4, level=0.2, start=0):
        """A sound file: silence up to ``start``, then one steady tone."""
        path = self.root / name
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', f"aevalsrc='gte(t,{start})*{level}*sin(2*PI*{hertz}*t)':s=44100:d={seconds}", str(path)],
                       capture_output=True, check=True)
        return path.read_bytes()

    def sound(self, path):
        """What the left speaker plays of a file, as numbers between -1 and 1."""
        raw = subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-af', 'pan=mono|c0=c0', '-ar', '44100', '-f', 'f32le', '-'], capture_output=True, check=True).stdout
        return np.frombuffer(raw, dtype=np.float32)

    def level(self, samples, hertz, start, end):
        """How loud one tone is between two moments."""
        part = samples[int(start * 44100):int(end * 44100)]
        times = np.arange(len(part)) / 44100
        return 2 * abs(np.mean(part * np.exp(-2j * np.pi * hertz * times)))

    def test_a_sound_file_becomes_a_layer_that_is_heard_and_not_seen(self):
        response = self.add(self.tone('beat.mp3', 880, seconds=2), 'beat.mp3', at=1, expect=202)
        self.assertEqual(response.json['status'], 'Adding your layer…')
        layer, = self.project['layers']
        media = self.project['layer_media'][layer['media']]
        self.assertEqual((layer['kind'], layer['muted'], layer['start'], media['kind'], media['has_audio']), ('audio', False, 1.0, 'audio', True))
        self.assertAlmostEqual(layer['duration'], 2, delta=0.1)
        self.assertRegex(media['preview'], r'^layerview_[0-9a-f]{12}\.m4a$')
        self.assertEqual(self.project['status'], 'Sound added. Drag it on the timeline to place it.')
        served = self.client.get(f'/api/captions/{self.pid}/media/{media["preview"]}')
        self.assertEqual(served.status_code, 200)
        served.close()

    def test_a_file_with_neither_picture_nor_sound_cannot_be_a_layer(self):
        response = self.client.post(f'/api/captions/{self.pid}/layers', data={
            'revision': self.project['revision'], 'time': 0, 'file': (io.BytesIO(b'no sound here'), 'broken.mp3')})
        self.assertEqual(response.status_code, 202)
        self.project = self.wait('error')
        self.assertIn('no video or sound', self.project['status'])
        self.assertEqual((self.project['layers'], self.project['layer_media']), ([], {}))

    def assert_layers_are_heard(self, exported, shift=0):
        """The two sounds of ``sounding`` are heard at their times, at their volumes, with their fades."""
        heard = self.sound(exported)
        for hertz, start, end, expected in ((880, 0.6, 0.9, 0), (880, 1.6, 1.9, 0.1), (880, 2.6, 2.9, 0), (1500, 1.7, 1.9, 0), (1500, 2.2, 2.25, 0.036), (1500, 3.1, 3.4, 0.16)):
            if start - shift < 0 or end - shift > len(heard) / 44100:
                continue
            with self.subTest(hertz=hertz, at=start):
                self.assertAlmostEqual(self.level(heard, hertz, start - shift, end - shift), expected, delta=0.02)

    def sounding(self):
        """A tone from 1 to 2.5 seconds at half volume, and the sound of a clip, without its picture, that fades in from 2 seconds on."""
        self.add(self.tone('beat.wav', 880, seconds=3), 'beat.wav', expect=202)
        clip = self.root / 'clip.mp4'
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'color=red:size=160x90:rate=10:duration=4', '-f', 'lavfi', '-i',
                        "aevalsrc='gte(t,2)*0.2*sin(2*PI*1500*t)':s=44100:d=4", '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(clip)],
                       capture_output=True, check=True)
        self.add(clip.read_bytes(), 'clip.mp4')
        beat, picture_layer = self.project['layers']
        self.assertTrue(picture_layer['muted'])
        self.save(layers=[{**beat, 'start': 1, 'duration': 1.5, 'volume': 0.5},
                          {**picture_layer, 'id': 'ly_sound0001', 'kind': 'audio', 'muted': False, 'volume': 0.8, 'start': 2, 'source_start': 2, 'duration': 2, 'fade_in': 1},
                          {**beat, 'id': 'ly_silent001', 'muted': True}])

    def test_the_export_plays_each_sound_at_its_time_and_volume(self):
        self.sounding()
        exported = self.export()
        self.assert_layers_are_heard(exported)
        # The video's own sound is as loud as it is without the layers.
        own = self.level(self.sound(self.source), 440, 0.2, 3.8)
        self.assertGreater(own, 0.1)
        self.assertAlmostEqual(self.level(self.sound(exported), 440, 0.2, 3.8), own, delta=0.01)
        self.assertIsNone(self.seen(self.frame(exported, 3.0, (640, 360)), RED))  # the sound's picture is not
        # A five-second check that starts later has them at the same moments of the video.
        self.assert_layers_are_heard(self.export(preview=True, start=1.5), shift=1.5)

    def test_sounds_are_heard_after_update_video_too(self):
        self.sounding()
        self.client.post(f'/api/captions/{self.pid}/composition', data={
            'revision': self.project['revision'], 'settings': json.dumps({**self.project['studio']['settings'], 'brightness': 0.02})})
        self.project = self.wait()
        self.assert_layers_are_heard(self.export())

    def test_a_clip_on_the_video_row_can_be_muted_or_turned_down_alone(self):
        clips = [self.downloads / name for name in ('first.mp4', 'second.mp4')]
        for path, hertz in zip(clips, (880, 1500)):
            subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'color=red:size=160x90:rate=10:duration=2', '-f', 'lavfi', '-i',
                            f"aevalsrc='0.2*sin(2*PI*{hertz}*t)|0.2*sin(2*PI*{hertz}*t)':s=44100:d=2", '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(path)],
                           capture_output=True, check=True)
        sequence = [dict(path=str(clips[0]), name='first.mp4', duration=2, speed=1, muted=True), dict(path=str(clips[1]), name='second.mp4', duration=2, speed=1, volume=0.5)]
        response = self.client.post(f'/api/captions/{self.pid}/composition', data={
            'revision': self.project['revision'], 'settings': json.dumps({**self.project['studio']['settings'], 'background_volume': 1, 'sequence': sequence})})
        self.assertIn(response.status_code, (200, 202), response.json)
        self.project = self.wait()
        saved = self.project['studio']['settings']['sequence']
        self.assertEqual([(clip.get('muted'), clip.get('volume')) for clip in saved], [(True, None), (None, 0.5)])
        heard = self.sound(self.export())
        self.assertAlmostEqual(self.level(heard, 880, 0.3, 1.7), 0, delta=0.01)
        self.assertAlmostEqual(self.level(heard, 1500, 2.3, 3.7), 0.1, delta=0.02)

    def test_a_video_without_sound_can_still_have_sounding_layers(self):
        silent = self.root / 'silent.mp4'
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'color=black:size=640x360:rate=10:duration=4', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(silent)],
                       capture_output=True, check=True)
        self.pid = self.client.post('/api/captions', data={'video': (io.BytesIO(silent.read_bytes()), 'silent.mp4')}).json['id']
        self.project = self.wait()
        self.folder = self.root / 'library' / 'Caption Projects' / self.pid
        self.sounding()
        self.assert_layers_are_heard(self.export())

    def test_loud_sounds_together_do_not_crackle(self):
        self.add(self.tone('one.wav', 330, level=0.9), 'one.wav', expect=202)
        self.add(self.tone('two.wav', 331, level=0.9), 'two.wav', expect=202)
        loudest = np.abs(self.sound(self.export())).max()
        self.assertGreater(loudest, 0.85)
        self.assertLess(loudest, 1.0)

    # The exported video

    def stack(self):
        """Four layers on the 640 x 360 video: a picture, a cut one that leaves the frame, a clip, and one in front."""
        two_tone = Image.new('RGB', (100, 100), 'white')
        two_tone.paste(GREEN, (20, 10, 100, 60))  # the part that stays after the cut below
        data = io.BytesIO()
        two_tone.save(data, format='PNG')
        clip = self.root / 'clip.mp4'
        make_video(clip, 'white', 'blue', seconds=1)
        self.add(picture((200, 100), RED), 'red.png')
        self.add(data.getvalue(), 'cut.png')
        self.add(clip.read_bytes(), 'clip.mp4')
        self.add(picture((50, 50), YELLOW), 'front.png')
        red, cut, clip_layer, front = self.project['layers']
        self.save(layers=[
            {**red, 'start': 0.5, 'duration': 3, 'x': 30, 'y': 40, 'width': 25},
            {**cut, 'start': 0, 'duration': 4, 'x': 97, 'y': 5, 'width': 10, 'crop_left': 20, 'crop_top': 10, 'crop_bottom': 40},
            {**clip_layer, 'start': 1.5, 'duration': 1, 'source_start': 1, 'x': 50, 'y': 80, 'width': 30},  # its blue second only
            {**front, 'start': 0, 'duration': 4, 'x': 20, 'y': 30, 'width': 5},  # over the red picture's corner
        ])
        return self.project['layers']

    def test_the_export_puts_each_layer_where_its_numbers_say(self):
        red, cut, clip, front = self.stack()
        size = (640, 360)
        exported = self.export()
        early, middle, late = (self.frame(exported, at, size) for at in (0.2, 2.0, 3.7))
        # Before the red picture starts and after it ends it is not there; the cut picture is there throughout.
        self.assertIsNone(self.seen(early, RED))
        self.assertIsNone(self.seen(late, RED))
        self.assert_sits(early, GREEN, cut, size)
        self.assert_sits(late, GREEN, cut, size)
        self.assertIsNone(self.seen(early, (255, 255, 255)))  # the white edges were cut away
        # While all four are on screen, each sits in its place.
        self.assert_sits(middle, RED, red, size)
        self.assert_sits(middle, GREEN, cut, size)
        self.assert_sits(middle, YELLOW, front, size)
        self.assert_sits(middle, BLUE, clip, size)  # the clip plays from its second second, which is blue
        self.assertIsNone(self.seen(middle, (255, 255, 255)))
        self.assertIsNone(self.seen(late, BLUE))  # the clip has ended
        # The later layer in the list is in front: yellow covers the red corner it overlaps.
        self.assertEqual(tuple(middle[100, 120]), tuple(middle[108, 128]))
        self.assertLess(abs(middle[108, 128] - np.array(YELLOW)).max(), 90)

    def assert_turned(self, frame, layer, start_colour, end_colour, size):
        """Both halves of a two-coloured picture lie where its cut, mirror and turn put them, and together they fill the turned box."""
        media = self.project['layer_media'][layer['media']]
        box = caption_layers.box(layer, media, *size)
        holds = caption_layers.turned(box, layer['rotation'])
        first, second = self.seen(frame, start_colour), self.seen(frame, end_colour)
        found = [min(first[0], second[0]), min(first[1], second[1]), max(first[2], second[2]), max(first[3], second[3])]
        for got, wanted in zip(found, (holds.left, holds.top, holds.left + holds.width, holds.top + holds.height)):
            # The tip of a turned corner is thinner than a pixel, so its last pixel is too faint to count.
            self.assertLessEqual(abs(got - wanted), 3, f'{layer["name"]}: found {found}, expected {holds}')
        angle, quarter = math.radians(layer['rotation']), box.width / 4 * (-1 if layer['mirror'] else 1)
        middle = (box.left + box.width / 2, box.top + box.height / 2)
        for colour, side in ((start_colour, -1), (end_colour, 1)):
            rows, columns = np.nonzero(np.all(np.abs(frame - np.array(colour)) < 90, axis=2))
            self.assertAlmostEqual(columns.mean() + .5, middle[0] + side * quarter * math.cos(angle), delta=2, msg=f'{layer["name"]} across')
            self.assertAlmostEqual(rows.mean() + .5, middle[1] + side * quarter * math.sin(angle), delta=2, msg=f'{layer["name"]} down')

    def test_turned_and_mirrored_layers_sit_where_their_numbers_say(self):
        two_tone = Image.new('RGB', (240, 100), 'white')
        two_tone.paste(RED, (0, 0, 100, 100))
        two_tone.paste(BLUE, (100, 0, 200, 100))  # what follows is white and is cut away
        data = io.BytesIO()
        two_tone.save(data, format='PNG')
        clip = self.root / 'clip.mp4'
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'color=0x00FF00:size=160x160:rate=10:duration=2', '-f', 'lavfi', '-i',
                        'color=yellow:size=160x160:rate=10:duration=2', '-filter_complex', '[0:v][1:v]hstack', '-c:v', 'libx264',
                        '-pix_fmt', 'yuv420p', str(clip)], capture_output=True, check=True)
        self.add(data.getvalue(), 'picture.png')
        self.add(clip.read_bytes(), 'clip.mp4')
        still, moving = self.project['layers']
        size = (640, 360)
        for degrees, mirror in ((30, False), (-50, True), (90, True), (-90, False), (180, False)):
            with self.subTest(degrees=degrees, mirror=mirror):
                self.save(layers=[{**still, 'x': 25, 'width': 25, 'crop_right': 100 / 6, 'duration': 2, 'rotation': degrees, 'mirror': mirror},
                                  {**moving, 'x': 75, 'width': 25, 'duration': 2, 'rotation': degrees, 'mirror': mirror}])
                frame = self.frame(self.export(), 1.0, size)
                # The white part is cut away. (A video holds colour at half its size, so one pixel on a sharp edge can look pale.)
                self.assertLess(np.all(frame > 165, axis=2).sum(), 10)
                self.assert_turned(frame, self.project['layers'][0], RED, BLUE, size)
                self.assert_turned(frame, self.project['layers'][1], GREEN, YELLOW, size)

    def test_a_turned_layer_has_no_dark_rim(self):
        self.add(picture((160, 90), (255, 255, 255)), 'white.png')
        self.add(picture((100, 100), YELLOW), 'yellow.png')
        white, yellow = self.project['layers']
        self.save(layers=[{**white, 'width': 100}, {**yellow, 'width': 30, 'rotation': 33}])
        frame = self.frame(self.export(), 1.0, (640, 360))
        self.assertIsNotNone(self.seen(frame, YELLOW))
        brightness = frame @ np.array([0.299, 0.587, 0.114])  # yellow is 226, white is 255: nothing between them is darker than yellow
        self.assertGreater(brightness[2:-2, 2:-2].min(), 212)

    # Looks. The expected values are the sums a browser window uses (CSS filters, blend modes and rounded borders).

    def assert_colour(self, frame, x, y, expected, within=8):
        found = frame[y - 1:y + 2, x - 1:x + 2].mean(axis=(0, 1))
        self.assertLessEqual(np.abs(found - np.array(expected)).max(), within, f'at {x}, {y}: found {found.round()}, expected {expected}')

    def grey_project(self):
        """A project whose video is one colour, so that a blend has something to work on."""
        source = self.root / 'grey.mp4'
        make_video(source, '0x406080', size='640x360', seconds=2)
        self.pid = self.client.post('/api/captions', data={'video': (io.BytesIO(source.read_bytes()), 'grey.mp4')}).json['id']
        self.project = self.wait()
        self.folder = self.root / 'library' / 'Caption Projects' / self.pid

    def clip_of(self, colour):
        clip = self.root / 'one colour.mp4'
        make_video(clip, colour, size='200x200', seconds=2)
        return clip.read_bytes()

    def test_corners_border_and_shadow_show_in_the_export(self):
        self.grey_project()
        self.add(picture((200, 200), RED), 'still.png')
        self.add(self.clip_of('red'), 'moving.mp4')
        look = dict(y=50, width=25, radius=100, border=2, border_color='#ffff00', shadow=100, duration=2)
        still, moving = self.project['layers']
        self.save(layers=[{**still, **look, 'x': 25}, {**moving, **look, 'x': 75}])
        frame = self.frame(self.export(), 1.0, (640, 360))
        # Each is 160 pixels across: a full circle with a radius of 80 and a border of 12.8 inside its edge.
        for centre in (160, 480):
            with self.subTest(centre=centre):
                self.assert_colour(frame, centre, 180, RED, 12)
                self.assert_colour(frame, centre - 73, 180, YELLOW, 40)
                self.assert_colour(frame, centre + 52, 180 - 52, YELLOW, 40)  # 73.5 pixels from the middle: still the border
                self.assert_colour(frame, centre, 180 - 76, YELLOW, 40)
                self.assert_colour(frame, centre + 74, 180 - 74, (64, 96, 128), 8)  # the corner is cut away, and the shadow does not reach it
                below, above = frame[180 + 85, centre].sum(), frame[180 - 86, centre].sum()
                self.assertLess(below, above - 25)  # the shadow falls down
                self.assertLess(below, 220)

    def test_see_through_parts_stay_see_through_with_corners_and_a_filter(self):
        self.grey_project()
        ring = Image.new('RGBA', (200, 200), (255, 0, 0, 255))
        ring.paste((0, 0, 0, 0), (60, 60, 140, 140))
        data = io.BytesIO()
        ring.save(data, format='PNG')
        self.add(data.getvalue(), 'ring.png')
        layer, = self.project['layers']
        self.save(layers=[{**layer, 'width': 31.25, 'radius': 30, 'filter': 'bw', 'duration': 2}])
        frame = self.frame(self.export(), 1.0, (640, 360))
        self.assert_colour(frame, 320, 180, (64, 96, 128))      # the hole
        self.assert_colour(frame, 320 - 98, 180 - 98, (64, 96, 128), 10)  # the rounded corner
        edge = frame[180, 240]
        self.assertLess(edge.max() - edge.min(), 8)             # red became grey
        # The preview copy with the filter keeps the hole too, and is made once.
        made = self.client.post(f'/api/captions/{self.pid}/layers/previews', json={'revision': self.project['revision']})
        self.assertEqual(made.status_code, 202)
        self.project = self.wait()
        entry = self.project['layer_media'][layer['media']]
        served = self.client.get(f'/api/captions/{self.pid}/media/{entry["looks"]["bw"]}')
        copy = Image.open(io.BytesIO(served.data)).convert('RGBA')
        served.close()
        self.assertEqual(copy.getpixel((100, 100))[3], 0)
        red, green, blue, solid = copy.getpixel((20, 100))
        self.assertEqual(solid, 255)
        self.assertLess(max(red, green, blue) - min(red, green, blue), 4)

    def test_a_clip_with_a_filter_gets_a_preview_copy_that_has_it(self):
        self.add(self.clip_of('red'), 'moving.mp4')
        layer, = self.project['layers']
        self.save(layers=[{**layer, 'filter': 'bw'}])
        self.assertEqual(self.client.post(f'/api/captions/{self.pid}/layers/previews', json={'revision': self.project['revision']}).status_code, 202)
        self.project = self.wait()
        entry, = self.project['layer_media'].values()
        middle = self.frame(self.folder / entry['looks']['bw'], 0.5, (200, 200))[100, 100]
        self.assertLess(middle.max() - middle.min(), 8)
        # A copy of the project takes it along, and the media route serves it.
        served = self.client.get(f'/api/captions/{self.pid}/media/{entry["looks"]["bw"]}')
        self.assertEqual(served.status_code, 200)
        served.close()

    def test_a_layer_keeps_its_colours_on_videos_that_do_not_say_how_theirs_are_stored(self):
        # A player reads an unmarked HD video with the HD colour matrix, so the frame is read that way here too.
        def main_video(name, *marks):
            subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'color=0x3070C0:size=1280x720:rate=10:duration=1,format=gbrp,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p',
                            '-c:v', 'libx264', *marks, str(self.root / name)], capture_output=True, check=True)
            return self.root / name
        marked = main_video('marked.mp4', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709')
        unmarked = main_video('unmarked.mp4', '-bsf:v', 'h264_metadata=matrix_coefficients=2:colour_primaries=2:transfer_characteristics=2')
        self.assertEqual([captions_layer_media.colour_mark(captions_layer_media.video_line(path)[1], 720) for path in (marked, unmarked)],
                         [(True, 'bt709'), (False, 'bt709')])
        for path in (marked, unmarked):
            with self.subTest(path.name):
                self.pid = self.client.post('/api/captions', data={'video': (io.BytesIO(path.read_bytes()), path.name)}).json['id']
                self.project = self.wait()
                self.folder = self.root / 'library' / 'Caption Projects' / self.pid
                self.add(picture((200, 200), (224, 32, 64)), 'still.png')
                self.add(unmarked.read_bytes(), 'clip.mp4')
                still, clip = self.project['layers']
                media = self.project['layer_media'][clip['media']]
                self.assertEqual(media.get('matrix'), 'bt709')
                self.save(layers=[{**still, 'x': 25, 'width': 30, 'duration': 1}, {**clip, 'x': 75, 'width': 30, 'brightness': 0.5}])
                raw = subprocess.run([FFMPEG, '-v', 'error', '-ss', '0.5', '-i', str(self.export()), '-frames:v', '1', '-vf', 'scale=in_color_matrix=bt709:in_range=tv,format=rgb24',
                                      '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout
                frame = np.frombuffer(raw, np.uint8).reshape(720, 1280, 3).astype(int)
                self.assert_colour(frame, 320, 360, (224, 32, 64), 6)
                self.assert_colour(frame, 960, 360, (24, 56, 96), 6)
                self.assert_colour(frame, 640, 60, (48, 112, 192), 6)
                # The preview copy says how its colours are stored, so the window does not have to guess.
                self.assertEqual(captions_layer_media.colour_mark(captions_layer_media.video_line(self.folder / media['preview'])[1], 0), (True, 'bt709'))

    # A better copy of a clip

    def test_a_clip_shows_its_better_copy_in_the_editor_and_the_export(self):
        ask = dict(asset='background', second=0, length=4, speed=1, wanted={'flicker': True})
        url = f'/api/captions/{self.pid}/better-clip'
        told = self.client.post(url, json={**ask, 'estimate': True}).json
        self.assertGreater(told['seconds'], 0)
        self.assertEqual(told['needed'], 3)  # the clip has 10 pictures a second
        self.assertEqual(self.client.post(url, json={**ask, 'revision': -1}).status_code, 409)
        self.assertEqual(self.client.post(url, json={**ask, 'asset': 'audio', 'revision': self.project['revision']}).status_code, 400)
        self.assertIn('should be better', self.client.post(url, json={**ask, 'wanted': {}, 'revision': self.project['revision']}).json['error'])
        self.assertEqual(self.client.post(url, json={**ask, 'token': 'abc', 'revision': self.project['revision']}).status_code, 202)
        self.project = self.wait()
        better = self.project['better_clip']
        self.assertEqual((better.pop('token'), better['flicker'], better['begin'], better['length']), ('abc', True, 0, 4))
        # A red copy in its place shows which file is read.
        make_video(self.folder / better['file'], 'red', size='640x360', seconds=4)
        settings = {**self.project['studio']['settings'], 'sequence': [dict(asset='background', duration=4, speed=1, source_start=0, linked=True, better=better)]}
        response = self.client.post(f'/api/captions/{self.pid}/composition', data={'revision': self.project['revision'], 'settings': json.dumps(settings)})
        self.assertLess(response.status_code, 300, response.json)
        self.project = self.wait()
        self.assertEqual(self.client.get(f"/api/captions/{self.pid}/media/{better['file']}").status_code, 200)
        size = self.project['width'], self.project['height']
        frame = self.frame(self.export(), 1.0, size)
        self.assertGreater(frame[size[1] // 2, size[0] // 2, 0], 200)
        copy = self.client.post(f'/api/captions/{self.pid}/duplicate', json={'revision': self.project['revision']}).json
        self.assertTrue((self.folder.parent / copy['id'] / better['file']).is_file())
        # Without its file the clip shows its own pictures, and the next change forgets the copy.
        (self.folder / better['file']).unlink()
        response = self.client.post(f'/api/captions/{self.pid}/composition', data={'revision': self.project['revision'], 'settings': json.dumps({**settings, 'zoom': 0.1})})
        self.assertLess(response.status_code, 300, response.json)
        self.project = self.wait()
        self.assertNotIn('better', self.project['studio']['settings']['sequence'][0])

    # What a change of the clips must not lose

    def test_the_first_change_of_the_clips_keeps_the_filter(self):
        path = self.folder / 'project.json'
        saved = json.loads(path.read_text(encoding='utf-8'))
        saved['style'].update(video_filter='vintage', film_grain=17)  # a filter that was just chosen is in the style and nowhere else
        saved['studio']['settings'].update(video_filter='none', film_grain=0)
        path.write_text(json.dumps(saved), encoding='utf-8')
        project = self.client.get('/api/captions/' + self.pid).json
        settings = project['studio']['settings']
        self.assertEqual((settings['video_filter'], settings['film_grain']), ('vintage', 17))
        response = self.client.post(f'/api/captions/{self.pid}/composition', data={'revision': project['revision'], 'settings': json.dumps({**settings, 'zoom': 0.1})})
        self.assertLess(response.status_code, 300, response.json)
        self.project = self.wait()
        self.assertEqual((self.project['style']['video_filter'], self.project['style']['film_grain'], self.project['studio']['settings']['zoom']), ('vintage', 17, 0.1))

    # Without its background

    def test_a_layer_loses_its_background_and_can_get_it_back(self):
        import cutout
        from tests.test_cutout import no_model
        self.add(picture((100, 100), RED), 'red.png')
        layer = self.project['layers'][0]
        url, ask = f'/api/captions/{self.pid}/layers/cut-out', dict(media=layer['media'], revision=self.project['revision'], token='abc')
        self.assertGreater(self.client.post(url, json={**ask, 'estimate': True}).json['seconds'], 0)
        missing = self.client.post(url, json=ask)
        self.assertEqual((missing.status_code, missing.json['setup_hint']), (424, cutout.model()))  # the page offers the download
        with patch.object(cutout.models, 'ensure'), no_model():
            self.assertEqual(self.client.post(url, json=ask).status_code, 202)
            self.project = self.wait()
        made = self.project['cut_out']
        entry = self.project['layer_media'][made['media']]
        self.assertEqual((made['token'], entry['cut_from'], entry['kind']), ('abc', layer['media'], 'image'))
        self.save(layers=[{**layer, 'media': made['media']}])
        self.assertNotIn('unused_since', self.project['layer_media'][layer['media']])  # it waits for the way back
        copy = self.client.post(f'/api/captions/{self.pid}/duplicate', json={'revision': self.project['revision']}).json
        self.assertEqual(set(copy['layer_media']), {made['media'], layer['media']})

    # Sound effects

    def test_a_sound_effect_becomes_a_layer_that_is_heard(self):
        self.assertEqual(self.client.get('/api/captions/sound-effects/ding').mimetype, 'audio/mpeg')
        self.assertEqual(self.client.get('/api/captions/sound-effects/none').status_code, 404)
        self.assertEqual(self.client.post(f'/api/captions/{self.pid}/layers', data={'revision': self.project['revision'], 'effect': 'none'}).status_code, 400)
        response = self.client.post(f'/api/captions/{self.pid}/layers', data={'revision': self.project['revision'], 'time': 1, 'effect': 'idea'})
        self.assertEqual(response.status_code, 202, response.json)
        self.project = self.wait()
        layer = self.project['layers'][0]
        self.assertEqual((layer['kind'], layer['name'], layer['muted'], layer['start']), ('audio', 'Idea', False, 1))
        self.assertGreater(self.level(self.sound(self.export()), 3130, 1.05, 1.4), 0.05)

    # Following

    def test_a_layer_follows_a_point_in_the_editor_and_the_export(self):
        """A small picture walks over a dark one, and a red layer goes with it."""
        moving = self.root / 'moving.mp4'
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=30:duration=3,geq=lum=p(X\\,Y)/6+20:cb=128:cr=128', '-f', 'lavfi', '-i',
                        'testsrc=size=90x90:rate=30', '-filter_complex', "[1:v]trim=end_frame=1,loop=loop=-1:size=1,fps=30[s];[0:v][s]overlay=x='80+100*t':y=130:shortest=0,trim=duration=3", '-c:v', 'libx264', '-crf', '12', '-pix_fmt', 'yuv420p', str(moving)],
                       capture_output=True, check=True)
        self.pid = self.client.post('/api/captions', data={'video': (io.BytesIO(moving.read_bytes()), 'moving.mp4')}).json['id']
        self.project = self.wait()
        self.folder = self.root / 'library' / 'Caption Projects' / self.pid
        url = f'/api/captions/{self.pid}/layers/'
        self.assertEqual(self.client.post(url + 'faces', json={'time': 1}).json, {'faces': []})
        ask = dict(revision=self.project['revision'], start=0, duration=3, token='abc')
        self.assertEqual(self.client.post(url + 'follow', json={**ask, 'picks': []}).status_code, 400)
        self.assertEqual(self.client.post(url + 'follow', json={**ask, 'picks': [[1, 35, 48]], 'revision': -1}).status_code, 409)
        self.assertEqual(self.client.post(url + 'follow', json={**ask, 'picks': [[1, 225 / 6.4, 175 / 3.6]]}).status_code, 202)
        self.project = self.wait()
        made = self.project['followed']
        self.assertEqual((made['token'], made['kind'], made['since']), ('abc', 'point', 0))
        track = self.client.get(f"/api/captions/{self.pid}/media/{made['track']}").json
        self.assertEqual(track['unsure'], [])
        self.assertAlmostEqual(track['x'][75], (80 + 250 + 45) / 6.4, delta=2)
        self.add(picture((100, 100), RED), 'red.png')
        layer = {**self.project['layers'][0], 'start': 0, 'duration': 3, 'follow': dict(track=made['track'], since=0, across=0, down=0, size=1, picks=[[1, 35, 48]])}
        self.save(layers=[layer])
        size = self.project['width'], self.project['height']
        export = self.export()
        for time in (0.5, 2.5):
            left, _, right, _ = self.seen(self.frame(export, time, size), RED)
            self.assertAlmostEqual((left + right) / 2 / size[0], (80 + 100 * time + 45) / 640, delta=0.02)
        put = self.client.post(url + 'follow-check', json=dict(track=made['track'], second=1.0, place=dict(x=20, y=20, size=10)))
        self.assertEqual(put.status_code, 201)
        self.assertEqual(self.client.get(f"/api/captions/{self.pid}/media/{put.json['track']}").json['x'][30], 20)
        self.assertEqual(self.client.post(url + 'follow-check', json=dict(track='track_000000000000.json', second=1)).status_code, 400)
        copy = self.client.post(f'/api/captions/{self.pid}/duplicate', json={'revision': self.project['revision']}).json
        self.assertTrue((self.folder.parent / copy['id'] / made['track']).is_file())

    # Texts and stickers

    def text(self, expect=201, **spec):
        response = self.client.post(f'/api/captions/{self.pid}/layers/text', json=dict(text='Hello', font='Montserrat', **spec) if 'text' not in spec else spec)
        self.assertEqual(response.status_code, expect, response.json)
        return response.json

    def drawn(self, entry):
        with Image.open(self.folder / entry['file']) as picture:
            return np.asarray(picture.convert('RGBA')).astype(int)

    def test_a_text_is_drawn_as_a_see_through_picture_with_its_look(self):
        made = self.text(color='#ff0000', outline=10, outline_color='#0000ff')
        entry, pixels = made['entry'], self.drawn(made['entry'])
        self.assertEqual((entry['kind'], entry['name'], entry['text']['text'], entry['width'], entry['height']), ('image', 'Hello', 'Hello', pixels.shape[1], pixels.shape[0]))
        self.assertTrue(0.6 * entry['em'] < entry['height'] < 1.4 * entry['em'], entry)
        solid = pixels[pixels[..., 3] > 250][:, :3]
        self.assertGreater((np.abs(solid - RED).max(axis=1) < 30).sum(), 3000)
        self.assertGreater((np.abs(solid - BLUE).max(axis=1) < 30).sum(), 1500)
        self.assertGreater((pixels[..., 3] == 0).mean(), 0.2)
        # Nowhere is there a rim that is darker or lighter than the colours it lies between.
        rim = pixels[(pixels[..., 3] > 30) & (pixels[..., 3] < 220)][:, :3]
        self.assertLess(np.abs(rim - BLUE).max(axis=1).mean(), 25)
        self.assertEqual(list(self.folder.glob('.text_*')), [])

    def test_greek_korean_several_lines_and_a_plate(self):
        one, two = self.text()['entry'], self.text(text='Hello\nHello', font='Montserrat')['entry']
        self.assertGreater(two['height'], 1.8 * one['height'])
        self.assertAlmostEqual(two['width'], one['width'], delta=3)
        for words, font in (('Χόρεψε μαζί μου', 'Montserrat'), ('사랑해', 'Impact')):
            with self.subTest(words):
                pixels = self.drawn(self.text(text=words, font=font, color='#ffffff', outline=0)['entry'])
                self.assertGreater((pixels[..., 3] > 200).sum(), 4000)
        plate = self.drawn(self.text(text='Hello', font='Montserrat', plate=50, plate_color='#00ff00', outline=0)['entry'])
        self.assertAlmostEqual(plate[plate.shape[0] // 2, 6, 3], 128, delta=3)
        self.assertEqual(plate[0, 0, 3], 0)  # its corners are round
        long = self.text(text='A very long line ' * 25, font='Roboto')['entry']
        self.assertLess(long['width'], 4100)
        self.assertLess(long['em'], 60)

    def test_smaller_lines_under_the_first_and_light_round_the_letters(self):
        even, small = (self.text(text='Hello\nHello', font='Montserrat', outline=0, rest=rest)['entry'] for rest in (100, 50))
        self.assertEqual(small['em'], even['em'])
        self.assertLess(small['height'], even['height'] * 0.85)
        self.assertAlmostEqual(small['width'], even['width'], delta=4)  # the first line keeps its size
        pixels = self.drawn(self.text(text='Hello\nHello', font='Montserrat', outline=0, rest=50, align='left')['entry'])[..., 3] > 128
        below = pixels[-small['em'] // 4:].any(axis=0).nonzero()[0]
        self.assertLess(below.max(), pixels.shape[1] * 0.6)
        self.assertLess(below.min(), small['em'] * 0.1)
        plain, light = self.text(outline=0)['entry'], self.text(outline=0, glow=80, glow_color='#ff0000')['entry']
        room = (light['width'] - plain['width']) // 2
        self.assertGreater(room, plain['em'] * 0.5)
        shine = self.drawn(light)
        beside = shine[shine.shape[0] // 2, room - plain['em'] // 20]
        self.assertGreater(beside[3], 60)
        self.assertGreater(beside[0], beside[1] + 100)
        self.assertLess(shine[0, :, 3].max(), 12)  # the light has faded where the picture ends

    def test_every_ready_title_can_be_drawn(self):
        script = Path(__file__).resolve().parents[1] / 'static' / 'captions_titles.js'
        node = shutil.which('node')
        if not node:
            self.skipTest('Node.js is not installed')
        titles = json.loads(subprocess.run([node, '-e', "require('./static/i18n.js');console.log(JSON.stringify(require('./static/captions_titles.js').TITLES))"],
                                           cwd=script.parents[1], capture_output=True, check=True, encoding='utf-8').stdout)
        greek = json.loads((script.parent / 'languages' / 'el.json').read_text(encoding='utf-8'))['texts']
        for title in titles:
            for words in (title['words'], greek[title['words']]):
                with self.subTest(title['id'], words=words):
                    entry = self.text(text=words, **title['look'])['entry']
                    self.assertGreater((self.drawn(entry)[..., 3] > 200).sum(), 2000)

    def test_a_drawing_is_kept_where_it_was_drawn(self):
        def send(sheet, name='drawing.png', expect=201):
            response = self.client.post(f'/api/captions/{self.pid}/layers/drawing', data={'file': (sheet, name)})
            self.assertEqual(response.status_code, expect, response.json)
            return response.json

        def sheet(size=(1280, 720), box=(320, 180, 640, 540), kind='PNG'):
            picture, held = Image.new('RGBA' if kind == 'PNG' else 'RGB', size), io.BytesIO()
            if box:
                picture.paste((255, 0, 0, 255) if kind == 'PNG' else (255, 0, 0), box)
            picture.save(held, kind)
            held.seek(0)
            return held

        made = send(sheet())
        self.assertEqual((made['entry']['name'], made['entry']['width'], made['entry']['height']), ('Drawing', 320, 360))
        self.assertEqual(made['place'], {'x': 37.5, 'y': 50.0, 'width': 25.0})
        layer = dict(id='ly_draw00001', kind='image', media=made['media'], name='Drawing', start=0, duration=4, **made['place'])
        self.save(layers=[layer])
        self.assert_sits(self.frame(self.export(), 1.0, (640, 360)), RED, self.project['layers'][0], (640, 360), within=3)
        self.assertIn('Draw something', send(sheet(box=None), expect=400)['error'])
        for wrong in (sheet(kind='JPEG'), io.BytesIO(b'no picture'), sheet((5000, 100), (0, 0, 9, 9))):
            self.assertIn('could not be read', send(wrong, expect=400)['error'])

    def test_what_cannot_be_drawn_is_refused_in_words(self):
        for spec, words in ((dict(text='  \n '), 'Write something'), (dict(text='Hi', font='No such font'), 'fonts in the list'),
                            (dict(text='Hi', font='Roboto', color='red'), 'colour'), (dict(text='Hi', font='Roboto', align='middle'), 'could not be read')):
            with self.subTest(words):
                self.assertIn(words, self.text(expect=400, **spec)['error'])

    def test_a_text_layer_is_saved_exported_and_changed(self):
        made = self.text(color='#ff0000', outline=0)
        layer = dict(id='ly_text00001', kind='text', media=made['media'], name='Hello', start=0, duration=4, x=50, y=30, width=60)
        self.save(layers=[layer])
        frame = self.frame(self.export(), 1.0, (640, 360))
        self.assert_sits(frame, RED, self.project['layers'][0], (640, 360), within=3)
        self.assertNotIn('unused_since', self.project['layer_media'][made['media']])
        # A changed text gets a new picture; the old one waits for undo. Neither changes the project's revision.
        revision = self.project['revision']
        other = self.text(text='Bye', font='Montserrat')
        self.project = self.client.get('/api/captions/' + self.pid).json
        self.assertEqual(self.project['revision'], revision)
        self.save(layers=[{**self.project['layers'][0], 'media': other['media']}])
        self.assertIn('unused_since', self.project['layer_media'][made['media']])
        self.save(expect=400, layers=[{**layer, 'media': 'm_nothing'}])

    def test_an_emoji_becomes_a_sticker_picture(self):
        response = self.client.post(f'/api/captions/{self.pid}/layers/emoji', json={'emoji': '\U0001F525'})
        if response.status_code == 400:
            self.assertIn('emoji font', response.json['error'])  # a computer without a colour emoji font
            return
        entry = response.json['entry']
        self.assertEqual((entry['kind'], entry['name']), ('image', 'Sticker \U0001F525'))
        self.assertGreater((self.drawn(entry)[..., 3] > 200).sum(), 1000)
        for wrong in ('', 'far too long to be one emoji'):
            self.assertEqual(self.client.post(f'/api/captions/{self.pid}/layers/emoji', json={'emoji': wrong}).status_code, 400)

    def older_project(self, **settings):
        """Write the project file the way an older version did, with a title or a sticker in its settings."""
        file = self.folder / 'project.json'
        saved = json.loads(file.read_text(encoding='utf-8'))
        saved['studio']['settings'].update(settings)
        for key in ('layers', 'layer_media'):
            saved.pop(key, None)
        return file, saved

    def test_an_older_sticker_becomes_a_layer_in_the_same_place(self):
        file, saved = self.older_project(sticker_start=1, sticker_duration=2, sticker_x=95, sticker_y=50, sticker_scale=20, sticker_opacity=80, sticker_anim='pop', sticker_fade=0.2)
        (self.folder / 'asset_old.png').write_bytes(picture((100, 50), RED))
        saved['studio']['assets']['sticker'] = dict(file='asset_old.png', kind='image', name='Emoji heart')
        file.write_text(json.dumps(saved), encoding='utf-8')
        self.project = self.client.get('/api/captions/' + self.pid).json
        layer, = self.project['layers']
        # It was placed by its middle and kept inside the frame: 20% wide at 95% rests against the right edge.
        self.assertEqual([layer[key] for key in ('kind', 'name', 'x', 'y', 'width', 'start', 'duration', 'opacity', 'enter')],
                         ['image', 'Emoji heart', 90.0, 50.0, 20.0, 1.0, 2.0, 0.8, 'pop'])
        self.assertNotIn('sticker', self.project['studio']['assets'])
        self.assertTrue((self.folder / 'pre-layers-project.json').is_file())
        self.assertEqual(self.client.get('/api/captions/' + self.pid).json['layers'], [layer])  # once
        self.assert_sits(self.frame(self.export(), 2.0, (640, 360)), (204, 0, 0), layer, (640, 360))

    def test_an_older_title_becomes_a_text_layer_that_looks_the_same(self):
        file, saved = self.older_project(title_text='Καλό Νερό · Intro', title_duration=3)
        saved['style'].update(font='Montserrat', size=8, color='#ff0000', outline=2)
        file.write_text(json.dumps(saved), encoding='utf-8')
        self.project = self.client.get('/api/captions/' + self.pid).json
        layer, = self.project['layers']
        entry = self.project['layer_media'][layer['media']]
        self.assertEqual([layer[key] for key in ('kind', 'name', 'x', 'y', 'start', 'duration', 'fade_in', 'fade_out')],
                         ['text', 'Καλό Νερό · Intro', 50.0, 28.0, 0.0, 3.0, 0.25, 0.35])
        self.assertEqual((entry['text']['plate'], entry['text']['color'], entry['text']['font']), (78.0, '#ff0000', 'Montserrat'))
        # Its letters are as high as they were: 8% of the frame's height, and a quarter more for a title.
        self.assertAlmostEqual(layer['width'] / 100 * 640 / entry['width'] * entry['em'], 360 * 0.08 * 1.25, delta=0.2)
        frame = self.frame(self.export(), 1.0, (640, 360))
        self.assertIsNotNone(self.seen(frame, RED))

    # Motion

    def assert_follows(self, exported, layer, colour, times, size=(640, 360), within=4):
        """At each moment the layer's colour fills the box that its pose gives, cut off at the frame's edge."""
        media = caption_layers.file_of(layer, self.project['layer_media'], *size)
        nominal = caption_layers.box(layer, media, *size)
        for at in times:
            with self.subTest(at=at):
                # A video has ten pictures a second here: the picture asked for is the one at or just after `at`.
                pose = caption_layers.pose(layer, media, *size, at)
                wide, high = nominal.width * pose['scale'], nominal.height * pose['scale']
                cos, sin = math.cos(math.radians(pose['rotation'])), math.sin(math.radians(pose['rotation']))
                corners = [(pose['x'] + across * wide / 2 * cos - down * high / 2 * sin, pose['y'] + across * wide / 2 * sin + down * high / 2 * cos)
                           for across, down in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
                shape = Image.new('L', size)
                ImageDraw.Draw(shape).polygon(corners, fill=255)
                expected, found = shape.getbbox(), self.seen(self.frame(exported, at - 0.01, size), colour)
                if expected is None or expected[2] - expected[0] < 3 or expected[3] - expected[1] < 3:
                    self.assertTrue(found is None or found[2] - found[0] < 8, found)
                    continue
                self.assertIsNotNone(found, expected)
                for got, wanted in zip(found, expected):
                    self.assertLessEqual(abs(got - wanted), within, f'found {[int(value) for value in found]}, expected {expected}')

    def test_a_layer_glides_grows_and_turns_from_mark_to_mark(self):
        self.add(picture((200, 100), RED), 'red.png')
        self.add(self.clip_of('0x00FF00'), 'green.mp4')
        red, green = self.project['layers']
        marks = [dict(t=0.5, x=20, y=30, width=15, rotation=0), dict(t=2, x=70, y=60, width=40, rotation=60), dict(t=3, x=70, y=40, width=40, rotation=60)]
        self.save(layers=[{**red, 'start': 0.5, 'duration': 3.5, 'width': 25, 'points': marks},
                          {**green, 'start': 0, 'duration': 2, 'width': 20, 'points': [dict(t=0, x=10, y=85, width=10, rotation=0), dict(t=2, x=60, y=85, width=10, rotation=0)]}])
        exported = self.export()
        red, green = self.project['layers']
        self.assert_follows(exported, red, RED, (0.6, 1.0, 1.5, 2.0, 2.5, 3.2, 3.8))
        self.assert_follows(exported, green, GREEN, (0.1, 0.5, 1.0, 1.5, 1.9))

    def test_layers_slide_pop_and_zoom_in_and_out(self):
        self.add(picture((200, 100), RED), 'red.png')
        red, = self.project['layers']
        for enter, leave, turned in (('left', 'bottom', 0), ('right', 'top', 30), ('pop', 'zoom', 0)):
            with self.subTest(enter=enter, leave=leave):
                self.save(layers=[{**red, 'start': 0, 'duration': 3, 'x': 40, 'y': 40, 'width': 30, 'rotation': turned, 'enter': enter, 'enter_time': 1, 'leave': leave, 'leave_time': 1}])
                self.assert_follows(self.export(), self.project['layers'][0], RED, (0.1, 0.3, 0.6, 0.9, 1.5, 2.2, 2.5, 2.8))

    def test_a_clip_plays_faster_or_slower_with_its_sound(self):
        clip = self.root / 'clip.mp4'
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'color=red:size=160x90:rate=10:duration=1', '-f', 'lavfi', '-i', 'color=0x00FF00:size=160x90:rate=10:duration=1',
                        '-f', 'lavfi', '-i', "aevalsrc='gte(t,1)*0.2*sin(2*PI*1500*t)':s=44100:d=2", '-filter_complex', '[0:v][1:v]concat[v]', '-map', '[v]', '-map', '2:a',
                        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(clip)], capture_output=True, check=True)
        self.add(clip.read_bytes(), 'clip.mp4')
        layer, = self.project['layers']
        for speed, start, times in ((2, 0, ((0.2, RED), (0.7, GREEN))), (0.5, 0, ((0.5, RED), (1.8, RED), (2.4, GREEN), (3.6, GREEN)))):
            with self.subTest(speed=speed):
                self.save(layers=[{**layer, 'start': start, 'duration': 4, 'speed': speed, 'muted': False}])
                self.assertAlmostEqual(self.project['layers'][0]['duration'], 2 / speed, delta=0.05)
                exported = self.export()
                for at, colour in times:
                    self.assert_colour(self.frame(exported, at, (640, 360)), 320, 180, colour, 12)
                # The tone keeps its pitch and starts with the green.
                heard, half = self.sound(exported), 1 / speed
                self.assertLess(self.level(heard, 1500, half * 0.3, half * 0.8), 0.02)
                self.assertGreater(self.level(heard, 1500, half * 1.3, half * 1.8), 0.1)

    def test_a_blur_box_follows_its_marks(self):
        stripes = self.root / 'stripes.mp4'
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', "nullsrc=size=640x360:rate=10:duration=2,format=gray,geq=lum='255*mod(floor(X/8),2)'", '-c:v', 'libx264', '-crf', '10',
                        '-pix_fmt', 'yuv420p', str(stripes)], capture_output=True, check=True)
        self.pid = self.client.post('/api/captions', data={'video': (io.BytesIO(stripes.read_bytes()), 'stripes.mp4')}).json['id']
        self.project = self.wait()
        self.folder = self.root / 'library' / 'Caption Projects' / self.pid
        self.save(layers=[dict(id='ly_blur0001', kind='blur', media=None, name='Blur box', start=0, duration=2, width=20, height=30, blur=100, radius=20,
                               points=[dict(t=0, x=20, y=50, width=20, rotation=0), dict(t=2, x=80, y=50, width=40, rotation=0)])])
        exported, (layer,) = self.export(), self.project['layers']
        for at in (0.1, 1.0, 1.9):
            frame = self.frame(exported, at - 0.01, (640, 360))[180, :, 1]
            smooth = np.array([frame[max(0, x - 8):x + 9].std() < 30 for x in range(640)])  # the stripes are gone where it lies
            found, place = np.nonzero(smooth)[0], caption_layers.place_at(layer, at)
            with self.subTest(at=at):
                self.assertAlmostEqual(found.min(), 6.4 * (place['x'] - place['width'] / 2), delta=14)
                self.assertAlmostEqual(found.max(), 6.4 * (place['x'] + place['width'] / 2), delta=14)

    # Trimming the main video

    def telling_video(self, seconds=6):
        """A video that says where it is: each second has its own grey and its own tone."""
        path = self.root / 'telling.mp4'
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', f"nullsrc=size=640x360:rate=30:duration={seconds},format=gray,geq=lum='30+30*floor(T)'", '-f', 'lavfi', '-i',
                        f"aevalsrc='0.3*sin(2*PI*(400+200*floor(t))*t)':s=44100:d={seconds}", '-c:v', 'libx264', '-crf', '12', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(path)],
                       capture_output=True, check=True)
        self.pid = self.client.post('/api/captions', data={'video': (io.BytesIO(path.read_bytes()), 'telling.mp4')}).json['id']
        self.project = self.wait()
        self.folder = self.root / 'library' / 'Caption Projects' / self.pid

    def compose(self, **settings):
        response = self.client.post(f'/api/captions/{self.pid}/composition', data={
            'revision': self.project['revision'], 'settings': json.dumps({**self.project['studio']['settings'], **settings})})
        self.assertIn(response.status_code, (200, 202), response.json)
        self.project = self.wait()

    def assert_tells(self, path, at, second, size):
        """At this moment both the picture and the sound come from this second of the video."""
        grey = self.frame(path, at, size)[size[1] // 2, size[0] // 2].mean()
        self.assertAlmostEqual(grey, 30 + 30 * second, delta=9, msg=f'picture at {at}')
        heard = self.sound(path)
        loud = {n: self.level(heard, 400 + 200 * n, at - 0.2, at + 0.2) for n in range(6)}
        self.assertEqual(max(loud, key=loud.get), second, f'sound at {at}: {loud}')

    def test_trimming_your_own_video_keeps_sound_captions_and_layers_in_time(self):
        self.telling_video()
        self.add(picture((200, 100), RED), 'red.png')
        layer, = self.project['layers']
        cue = dict(start=3.2, end=3.8, text='Fourth second', words=[dict(text='Fourth', start=3.2, end=3.5), dict(text='second', start=3.5, end=3.8)])
        self.save(cues=[cue], layers=[{**layer, 'start': 3, 'duration': 1, 'y': 15, 'width': 20}])
        whole = self.project['duration']
        # What the page sends when the start is dragged by two seconds, and the end by one.
        self.compose(start=2, end=round(whole - 1, 3), sequence=[dict(asset='background', name='telling', duration=0, speed=1, source_start=2)])
        self.assertAlmostEqual(self.project['duration'], whole - 3, delta=0.01)
        cue, = self.project['cues']
        for found, wanted in ((cue['start'], 1.2), (cue['end'], 1.8), (cue['words'][1]['start'], 1.5)):
            self.assertAlmostEqual(found, wanted, places=6)
        self.assertAlmostEqual(self.project['layers'][0]['start'], 1, delta=0.001)
        size, exported = (self.project['width'], self.project['height']), self.export()
        for at, second in ((0.5, 2), (1.5, 3), (2.5, 4)):
            self.assert_tells(exported, at, second, size)
        self.assertAlmostEqual(len(self.sound(exported)) / 44100, whole - 3, delta=0.08)
        self.assertIsNone(self.seen(self.frame(exported, 0.5, size), RED))
        self.assertIsNotNone(self.seen(self.frame(exported, 1.5, size), RED))
        self.assertIsNone(self.seen(self.frame(exported, 2.5, size), RED))
        # Dragged back out, the whole video is there again.
        self.compose(start=0, end=whole, sequence=[dict(asset='background', name='telling', duration=0, speed=1, source_start=0)])
        self.assertAlmostEqual(self.project['duration'], whole, delta=0.01)
        self.assertAlmostEqual(self.project['layers'][0]['start'], 3, delta=0.001)

    def test_a_skipped_beginning_leaves_no_frozen_picture_at_the_end(self):
        self.telling_video()
        clip = dict(asset='background', name='telling', duration=0, speed=1)
        # As an older version saved it: the picture starts later, its sound does not.
        self.compose(loop=False, fade_out=1, sequence=[{**clip, 'source_start': 2.5}])
        self.assertAlmostEqual(self.project['duration'], 3.5, delta=0.05)
        self.assertAlmostEqual(self.project['studio']['cut'], 2.5, delta=0.05)
        heard = self.sound(self.export())
        self.assertAlmostEqual(len(heard) / 44100, 3.5, delta=0.1)
        self.assertGreater(self.level(heard, 800, 2.1, 2.4), 3 * self.level(heard, 1000, 3.3, 3.45))  # it fades out at the new end
        self.compose(loop=False, end=3)  # enough of the clip is left
        self.assertAlmostEqual(self.project['duration'], 3, delta=0.05)
        self.assertNotIn('cut', self.project['studio'])
        response = self.client.post(f'/api/captions/{self.pid}/composition', data={
            'revision': self.project['revision'], 'settings': json.dumps({**self.project['studio']['settings'], 'sequence': [{**clip, 'source_start': 9}]})})
        self.assertEqual(response.status_code, 400)
        self.assertIn('skips the whole clip', response.json['error'])

    def own(self, start, end, speed=1):
        """A clip of your own video that takes its sound with it, as the page sends it."""
        return dict(asset='background', name='telling', duration=round((end - start) / speed, 3), speed=speed, source_start=start, linked=True)

    def test_cutting_the_middle_out_cuts_its_sound_captions_and_layers(self):
        self.telling_video()
        self.add(picture((200, 100), RED), 'red.png')
        layer, = self.project['layers']
        lines = [dict(start=0.2, end=0.8, text='First', words=[]), dict(start=2.2, end=2.8, text='Third', words=[]),
                 dict(start=4.2, end=4.8, text='Fifth second', words=[dict(text='Fifth', start=4.2, end=4.5), dict(text='second', start=4.5, end=4.8)])]
        self.save(cues=lines, layers=[{**layer, 'start': 4, 'duration': 1, 'y': 15, 'width': 20}])
        before = self.project
        clips, = before['studio']['as_linked'],
        self.assertEqual([(clip['source_start'], clip['linked']) for clip in clips], [(0, True)])
        self.compose(sequence=[self.own(0, 1), self.own(3, 6)])
        self.assertAlmostEqual(self.project['duration'], 4, delta=0.01)
        self.assertEqual([(cue['text'], cue['start']) for cue in self.project['cues']], [('First', 0.2), ('Fifth second', 2.2)])
        self.assertEqual(self.project['cues'][1]['words'][1]['start'], 2.5)
        self.assertEqual(self.project['layers'][0]['start'], 2)
        self.assertTrue(self.project['live'])
        size, exported = (self.project['width'], self.project['height']), self.export()
        for at, second in ((0.5, 0), (1.5, 3), (2.5, 4), (3.5, 5)):
            self.assert_tells(exported, at, second, size)
        self.assertAlmostEqual(len(self.sound(exported)) / 44100, 4, delta=0.08)
        self.assertIsNotNone(self.seen(self.frame(exported, 2.5, size), RED))
        self.assertIsNone(self.seen(self.frame(exported, 3.5, size), RED))
        # The end moved to the front, at double speed, beside a picture that brings no sound.
        (self.downloads / 'blue.png').write_bytes(picture((640, 360), BLUE))
        self.compose(sequence=[self.own(4, 6, speed=2), dict(path=str(self.downloads / 'blue.png'), name='blue', duration=1), self.own(0, 2)])
        exported = self.export()
        for at, second in ((0.25, 4), (0.75, 5), (2.5, 0), (3.5, 1)):
            grey = self.frame(exported, at, size)[size[1] // 2, size[0] // 2].mean()
            self.assertAlmostEqual(grey, 30 + 30 * second, delta=9, msg=f'picture at {at}')
        self.assertLess(np.abs(self.sound(exported)[int(1.2 * 44100):int(1.8 * 44100)]).max(), 0.01)
        self.assertEqual([(cue['text'], cue['start']) for cue in self.project['cues']], [('Fifth second', 0.1), ('First', 2.2)])
        # The whole video again: every caption is back as it was, and so is the layer.
        self.compose(sequence=[self.own(0, before['duration'])])
        self.assertEqual(self.project['cues'], before['cues'])
        self.assertEqual(self.project['layers'], before['layers'])
        self.assertEqual(self.project['composition_backup']['duration'], before['duration'])

    def test_keeping_only_the_sound_of_a_cut_video_leaves_the_song_whole(self):
        self.telling_video()
        self.compose(sequence=[self.own(0, 2), self.own(4, 6)])
        response = self.client.post(f'/api/captions/{self.pid}/composition', data={'revision': self.project['revision'], 'clear_background': 'true', 'settings': json.dumps(
            {**self.project['studio']['settings'], 'loop': False, 'rest': 'color', 'sequence': []})})
        self.assertEqual(response.status_code, 200, response.json)
        self.project = response.json
        self.assertEqual([piece['source_start'] for piece in self.project['studio']['settings']['sound']], [0, 4])
        (self.downloads / 'blue.png').write_bytes(picture((640, 360), BLUE))
        for sequence in ([dict(path=str(self.downloads / 'blue.png'), name='blue', duration=1)], []):
            self.compose(sequence=sequence)
            self.assertAlmostEqual(self.project['duration'], 4, delta=0.01)
        heard = self.sound(self.export())
        for at, second in ((0.5, 0), (1.5, 1), (2.5, 4), (3.5, 5)):
            loud = {n: self.level(heard, 400 + 200 * n, at - 0.2, at + 0.2) for n in range(6)}
            self.assertEqual(max(loud, key=loud.get), second, f'sound at {at}: {loud}')

    def test_undo_puts_clips_captions_layers_and_files_back_exactly(self):
        self.telling_video()
        self.save(cues=[dict(start=2.2, end=2.8, text='Third', words=[])], layers=[])
        (self.downloads / 'blue.png').write_bytes(picture((640, 360), BLUE))
        self.compose(sequence=[self.own(0, 2), dict(path=str(self.downloads / 'blue.png'), name='blue', duration=1), self.own(2, 6)])
        there = self.project
        self.compose(sequence=[self.own(0, 1)])
        self.assertEqual(self.project['cues'], [])
        self.assertNotIn('clip', ''.join(self.project['studio']['assets']))

        def back(**changes):
            state = dict(assets=there['studio']['assets'], cues=there['cues'], layers=there['layers'], held=there['held'], **{}) | changes
            return self.client.post(f'/api/captions/{self.pid}/composition', data={
                'revision': self.project['revision'], 'settings': json.dumps(there['studio']['settings']), 'restore': json.dumps(state)})
        for changes in (dict(assets={'audio': dict(file='../../secret.mp4')}), dict(assets={}), dict(held={'cues': {'x': {}}}), dict(cues=[dict(start=5, end=900, text='x', words=[])])):
            refused = back(**changes)
            self.assertEqual(refused.status_code, 400, changes)
        response = back()
        self.assertEqual(response.status_code, 200, response.json)
        self.project = response.json
        for key in ('cues', 'layers', 'held', 'duration', 'studio', 'peaks'):
            self.assertEqual(self.project[key], there[key], key)
        self.assertEqual(self.client.get(f"/api/captions/{self.pid}/media/{there['studio']['assets']['background']['view']}").status_code, 200)

    def test_speech_recognition_hears_the_cut_video_and_a_face_is_looked_for_in_it(self):
        import captions_live
        from tests.test_captions import subprocess as run
        self.telling_video()
        self.compose(sequence=[self.own(0, 1), self.own(3, 6)])
        ffmpeg = lambda args, cwd, progress=None: run.run([FFMPEG, '-y', *args], cwd=cwd, capture_output=True, check=True)
        with captions_live.heard(self.project, self.folder, ffmpeg) as name:
            heard = self.sound(self.folder / name)
        self.assertAlmostEqual(len(heard) / 44100, 4, delta=0.05)
        self.assertGreater(self.level(heard, 1000, 1.2, 1.8), 5 * self.level(heard, 600, 1.2, 1.8))
        self.assertFalse(list(self.folder.glob('mix_*')))
        with captions_live.picture_at(self.project, self.folder, 1.5, ffmpeg) as picture_file:
            frame = self.as_a_player(picture_file, 0)
            self.assertAlmostEqual(frame[frame.shape[0] // 2, frame.shape[1] // 2].mean(), 120, delta=9)
        answer = self.client.post(f'/api/captions/{self.pid}/track-face', json={'time': 1.5})
        self.assertFalse(answer.json['found'])
        self.assertFalse(list(self.folder.glob('face_*')))
        # The waveform follows the cuts too. (It holds nothing above 500 hertz, so only the first second shows.)
        self.assertEqual(len(self.project['peaks']), 4000)
        self.assertGreater(np.median(self.project['peaks'][100:900]), 0.05)
        self.assertLess(max(self.project['peaks'][1200:]), 0.05)

    def test_every_sound_has_effects_of_its_own(self):
        import composition_render
        import creator_composition
        self.telling_video()
        response = self.client.post(f'/api/captions/{self.pid}/composition', data={
            'revision': self.project['revision'], 'music': (io.BytesIO(self.tone('song.mp3', 880, seconds=6)), 'song.mp3'),
            'settings': json.dumps({**self.project['studio']['settings'], 'music_volume': 1, 'music_ducking': False})})
        self.assertEqual(response.status_code, 202, response.json)
        self.project = self.wait()
        self.add(self.tone('beat.mp3', 1500, seconds=2), 'beat.mp3', at=1, expect=202)
        layer, = self.project['layers']

        def graph(style=None, layers=None, **settings):
            studio = copy.deepcopy(self.project['studio'])
            studio['settings'].update(settings)
            args = composition_render.sound_args(studio, self.folder, 'x.wav', layers=layers or [layer], layer_media=self.project['layer_media'], window=(0, 5))
            return args[args.index('-filter_complex') + 1]

        echo = creator_composition.AUDIO_EFFECTS['echo']
        lines = {name: next(line for line in found.split(';') if echo in line) for name, found in (
            ('song', graph(audio_effect='echo')), ('music_raw', graph(music_audio_effect='echo')), ('layersound0', graph(layers=[{**layer, 'audio_effect': 'echo'}])))}
        for name, line in lines.items():
            self.assertTrue(line.endswith(f'[{name}]'), line)
        self.assertNotIn(echo, graph())
        # What the preview plays: one file for each choice, made once.
        ask = lambda **chosen: self.client.post(f'/api/captions/{self.pid}/sound-with-effects', json=chosen)
        self.assertIsNone(ask(of='audio').json['file'])
        names = {of: ask(of=of, audio_effect='echo').json['file'] for of in ('audio', 'music', layer['media'])}
        self.assertEqual(len(set(names.values())), 3)
        self.assertEqual(ask(of='audio', audio_effect='echo').json['file'], names['audio'])
        for name in names.values():
            self.assertAlmostEqual(len(self.sound(self.folder / name)) / 44100, 2 if name == names[layer['media']] else 6, delta=0.3)  # an echo rings on a little
            with self.client.get(f'/api/captions/{self.pid}/media/{name}') as answer:
                self.assertEqual(answer.status_code, 200)
        self.assertEqual(ask(of='audio', audio_effect='loud; rm').status_code, 400)
        self.assertEqual(ask(of='m_gone').status_code, 400)
        self.assertFalse(list(self.folder.glob('.working_*')))

    def test_the_five_second_check_is_the_same_as_that_part_of_the_export(self):
        self.telling_video()
        self.add(picture((200, 100), RED), 'red.png')
        self.add(self.tone('beat.mp3', 1500, seconds=3), 'beat.mp3', at=2, expect=202)
        layers = self.project['layers']
        moving = {**layers[0], 'start': 1, 'duration': 4, 'width': 20, 'points': [dict(t=0, x=20, y=20, width=20, rotation=0), dict(t=4, x=80, y=80, width=30, rotation=90)]}
        blur = dict(id='ly_blurblur', kind='blur', media=None, name='Blur', start=0.5, duration=5, x=50, y=50, width=30, height=30)
        self.save(cues=[dict(start=3.2, end=3.8, text='Fourth', words=[])], layers=[blur, moving, layers[1]], style={**self.project['style'], 'audio_effect': 'echo'})
        for name, change in (('one finished file', None), ('clips', dict(sequence=[self.own(0, 2), self.own(2, 6)], sequence_transition='fade', zoom=0.2, keyframe_end_x=90)),
                             ('clips with a dip', dict(sequence=[self.own(0, 3), self.own(3, 6)], sequence_transition='fadeblack', transition_out=2, shape='square'))):
            with self.subTest(name):
                if change:
                    self.compose(audio_effect='echo', **change)
                size, whole, check = (self.project['width'], self.project['height']), self.export(), self.export(preview=True, start=2.6)
                self.assertFalse(list(self.folder.glob('????????????.wav')))
                for at in (0.1, 0.8, 1.7, 2.6):
                    near = min(np.abs(self.frame(whole, 2.6 + at + off, size) - self.frame(check, at, size)).mean() for off in (-1 / 30, 0, 1 / 30))
                    self.assertLess(near, 2.5, at)
                one, other = self.sound(whole)[int(2.6 * 44100):][:3 * 44100], self.sound(check)[:3 * 44100]
                self.assertGreater(np.corrcoef(one[:len(other)], other[:len(one)])[0, 1], 0.99)

    def test_a_hundred_clips_are_exported(self):
        """Their filter graph alone is longer than Windows lets a command be."""
        self.telling_video()
        clips = [self.own(round((number * 0.7) % 5.8, 2), round((number * 0.7) % 5.8 + 0.1, 2)) for number in range(100)]
        self.compose(sequence=clips)
        with patch('assets.hwaccel.run_render', wraps=hwaccel.run_render) as render:
            exported = self.export(quality='draft')
        command = render.call_args.args[0]
        self.assertIn('-/filter_complex', command)
        self.assertLess(sum(len(word) + 3 for word in command), 8000)
        size = tuple(captions_layer_media.export_size.inspect(exported)[side] for side in ('width', 'height'))
        for number in (0, 41, 99):
            shown = self.frame(exported, number / 10 + 0.05, size)[size[1] // 2, size[0] // 2].mean()
            self.assertAlmostEqual(shown, 30 + 30 * int(clips[number]['source_start'] + 0.05), delta=9)
        self.assertAlmostEqual(len(self.sound(exported)) / 44100, 10, delta=0.08)
        self.assertFalse(list(self.folder.glob('.working_*')), 'The graph does not stay behind')
        # Nor does it after a render that fails.
        with patch('assets.hwaccel.run_render', side_effect=OSError('stopped')):
            self.assertEqual(self.client.post(f'/api/captions/{self.pid}/render', json={}).status_code, 202)
            self.wait('error')
        self.assertFalse(list(self.folder.glob('.working_*')))

    def test_as_many_files_and_layers_as_a_project_can_hold_still_fit_in_a_command(self):
        import creator_composition
        name = lambda kind, number: f'{kind}_{number:032x}.mp4'
        assets = {'audio': dict(file='original.mp4', kind='video', has_audio=True), 'music': dict(file=name('asset', 999), kind='audio'),
                  **{f'clip_{number:08x}': dict(file=name('asset', number), kind='video', has_audio=True) for number in range(creator_composition.MOST_CLIPS)}}
        settings = creator_composition.validate({'end': 1200, 'loop': False, 'rest': 'color', 'background_volume': 1, 'sequence': [
            dict(asset=key, duration=11.123, source_start=123.456, speed=1.25) for key in assets if key.startswith('clip_')]}, 1200)
        media = {f'm_{number}': dict(file=name('layer', number), kind='video', width=640, height=360, duration=3600, has_audio=True, decoder='libvpx-vp9') for number in range(20)}
        layers = [caption_layers.filled(dict(id=f'ly_{number:012}', kind='video', media=f'm_{number}', name='x', start=number * 50.0, duration=49.123, source_start=1234.567, muted=False)) for number in range(20)]
        args = creator_composition.render_args(creator_composition.schema(assets, settings, {}), self.folder, 'out.mp4', True, layers=layers, layer_media=media)
        args.pop(args.index('-filter_complex') + 1)
        self.assertGreater(args.count('-i'), 120)
        self.assertLess(sum(len(word) + 3 for word in args), 16000, 'Half of what Windows allows')

    def test_edits_made_while_the_clips_change_move_with_them(self):
        self.telling_video()
        self.add(picture((200, 100), RED), 'red.png')
        layer, = self.project['layers']
        self.save(cues=[dict(start=0.2, end=0.8, text='First', words=[]), dict(start=4.2, end=4.8, text='Fifth', words=[])], layers=[{**layer, 'start': 4, 'duration': 1}])
        before = copy.deepcopy(self.project)
        self.compose(sequence=[self.own(0, 1), self.own(3, 6)])
        # The app has answered, and only then hears what was typed, moved and added on the clips as they were.
        first, last = before['cues']
        typed = [first, {**last, 'text': 'Typed meanwhile'}, dict(start=5.1, end=5.6, text='Added meanwhile', words=[], id='cue_meanwhile')]
        sent = dict(settings=before['studio']['settings'], assets=before['studio']['assets'], cues=typed, held=None, timing='edited',
                    layers=[{**before['layers'][0], 'start': 3.5}], style={**before['style'], 'size': 9}, translation_settings=dict(notes='A note'))

        def tell(**changes):
            return self.client.post(f'/api/captions/{self.pid}/composition', data={'revision': self.project['revision'],
                                    'settings': json.dumps(self.project['studio']['settings']), 'from': json.dumps({**sent, **changes})})
        self.assertEqual(tell(cues=[dict(start=1, end=2, text='', words=[])]).status_code, 400)
        self.assertEqual(tell(assets={'audio': dict(file='other.mp4')}).status_code, 400)
        answer = tell()
        self.assertEqual(answer.status_code, 200, answer.json)
        self.project = answer.json
        self.assertEqual([(cue['text'], cue['start']) for cue in self.project['cues']], [('First', 0.2), ('Typed meanwhile', 2.2), ('Added meanwhile', 3.1)])
        self.assertEqual((self.project['layers'][0]['start'], self.project['style']['size'], self.project['translation_settings']['notes']), (1.5, 9, 'A note'))
        self.assertAlmostEqual(self.project['duration'], 4, delta=0.01)
        self.assertEqual(self.project['composition_backup']['duration'], before['duration'])

    def test_an_older_project_of_your_own_video_can_be_cut_from_its_first_change_on(self):
        self.telling_video()
        path = self.folder / 'project.json'
        saved = json.loads(path.read_text(encoding='utf-8'))
        self.assertTrue(saved['studio'].pop('as_linked'))
        path.write_text(json.dumps(saved), encoding='utf-8')  # as an earlier version saved it
        self.project = self.client.get(f'/api/captions/{self.pid}').json
        clip, = self.project['studio']['as_linked']
        self.assertEqual((clip['source_start'], clip['duration'], clip['linked']), (0, self.project['duration'], True))
        self.assertNotIn('as_linked', json.loads(path.read_text(encoding='utf-8'))['studio'], 'Opening it changes nothing in the file')

    def test_a_clip_that_no_window_can_play_gets_a_small_copy(self):
        self.telling_video()
        odd = self.downloads / 'odd.avi'
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'color=0x00FF00:size=320x180:rate=30:duration=1', '-c:v', 'mpeg4', str(odd)], capture_output=True, check=True)
        self.compose(sequence=[self.own(0, 1), dict(path=str(odd), name='odd', duration=1)])
        asset = next(asset for key, asset in self.project['studio']['assets'].items() if key.startswith('clip_'))
        self.assertTrue(asset['view'].startswith('clipview_'))
        self.assertEqual(captions_layer_media.export_size.inspect(self.folder / asset['view'])['codec'], 'h264')
        self.assertEqual(self.project['studio']['assets']['background']['view'], 'preview.mp4')

    def test_a_music_video_keeps_only_its_sound_and_gets_other_clips(self):
        self.telling_video()
        whole = self.project['duration']
        cue = dict(start=3.2, end=3.8, text='Fourth second', words=[dict(text='Fourth', start=3.2, end=3.5), dict(text='second', start=3.5, end=3.8)])
        self.add(picture((200, 100), YELLOW), 'front.png')
        self.save(cues=[cue], layers=[{**self.project['layers'][0], 'start': 3, 'duration': 1, 'y': 15, 'width': 20}])
        before = self.project['cues'], self.project['layers']
        song = {n: self.level(self.sound(self.folder / 'original.mp4'), 400 + 200 * n, n + 0.3, n + 0.7) for n in range(6)}
        # "Keep only the sound": no picture at all, in the plain colour. The song is whole.
        response = self.client.post(f'/api/captions/{self.pid}/composition', data={'revision': self.project['revision'], 'clear_background': 'true', 'settings': json.dumps(
            {**self.project['studio']['settings'], 'loop': False, 'rest': 'color', 'color': '#3070c0', 'sequence': []})})
        self.assertIn(response.status_code, (200, 202), response.json)
        self.project = self.wait()
        self.assertNotIn('background', self.project['studio']['assets'])
        # Then a clip that is trimmed at its start, a picture, and a clip that is shorter than its place. The last second and a half stays open.
        make_video(self.downloads / 'two.mp4', 'red', '0x00FF00', size='320x180', seconds=1)
        (self.downloads / 'white.png').write_bytes(picture((320, 180), (255, 255, 255)))
        make_video(self.downloads / 'blue.mp4', 'blue', size='320x180', seconds=1)
        self.compose(sequence=[dict(path=str(self.downloads / 'two.mp4'), name='two', duration=1, speed=1, source_start=1),
                               dict(path=str(self.downloads / 'white.png'), name='white', duration=1.5, speed=1),
                               dict(path=str(self.downloads / 'blue.mp4'), name='blue', duration=2, speed=1)])
        self.assertAlmostEqual(self.project['duration'], whole, delta=0.01)
        self.assertEqual((self.project['cues'], self.project['layers']), before)  # nothing on the song has moved
        exported, size = self.export(), (self.project['width'], self.project['height'])
        for at, colour in ((0.5, GREEN), (1.7, (255, 255, 255)), (2.7, BLUE), (4.2, BLUE), (5, (0x30, 0x70, 0xC0)), (5.8, (0x30, 0x70, 0xC0))):
            frame = self.as_a_player(exported, at)
            with self.subTest(at=at):
                # (The small test clips do not say how their colours are stored, so theirs are only nearly these.)
                self.assert_colour(frame, size[0] // 2, size[1] // 4 * 3, colour, 50 if colour in (GREEN, BLUE) else 8)
        self.assertIsNotNone(self.seen(self.frame(exported, 3.5, size), YELLOW))
        heard = self.sound(exported)
        self.assertAlmostEqual(len(heard) / 44100, whole, delta=0.08)
        for n, loud in song.items():
            self.assertAlmostEqual(self.level(heard, 400 + 200 * n, n + 0.3, n + 0.7), loud, delta=0.02)
        # In another order, and with a crossfade, the song is still whole.
        clips = self.project['studio']['settings']['sequence']
        self.compose(sequence=[clips[2], clips[0], clips[1]], sequence_transition='dissolve')
        self.assertAlmostEqual(self.project['duration'], whole, delta=0.01)
        self.assert_colour(self.as_a_player(self.export(), 0.5), size[0] // 2, size[1] // 4 * 3, BLUE, 50)

    def as_a_player(self, path, at):
        """One frame read the way a player reads an HD video: by what the file says, and with the HD colours when it says nothing."""
        text, line = captions_layer_media.video_line(path)
        width, height = (int(side) for side in re.search(r' (\d{2,5})x(\d{2,5})', line).groups())
        matrix = captions_layer_media.colour_mark(line, height)[1]
        raw = subprocess.run([FFMPEG, '-v', 'error', '-ss', str(at), '-i', str(path), '-frames:v', '1', '-vf', f'scale=in_color_matrix={matrix}:in_range=tv,format=rgb24',
                              '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(height, width, 3).astype(int)

    def test_a_picture_and_a_plain_colour_as_the_main_background_keep_their_colours(self):
        colour = (0x30, 0x70, 0xC0)
        (self.downloads / 'blue.png').write_bytes(picture((900, 1600), colour))
        make_video(self.downloads / 'clip.mp4', '0x804020', size='720x1280', seconds=2)
        settings = {**self.project['studio']['settings'], 'color': '#3070c0'}
        clips = [dict(path=str(self.downloads / name), name=name, duration=2, speed=1) for name in ('blue.png', 'clip.mp4')]
        for shape in ('landscape', 'portrait'):
            for name, sequence, more in (('plain colour', [], dict(clear_background='true')), ('picture', clips[:1], {}), ('picture and clip', clips, {}), ('clip', clips[1:], {})):
                with self.subTest(shape=shape, name=name):
                    response = self.client.post(f'/api/captions/{self.pid}/composition', data={
                        'revision': self.project['revision'], 'settings': json.dumps({**settings, 'shape': shape, 'sequence': sequence}), **more})
                    self.assertIn(response.status_code, (200, 202), response.json)
                    self.project = self.wait()
                    exported = self.export()
                    if name != 'clip':
                        frame = self.as_a_player(exported, 1)
                        self.assert_colour(frame, frame.shape[1] // 2, frame.shape[0] // 2, colour, 6)
                    last = self.as_a_player(exported, 3)
                    if name == 'picture and clip':
                        beside = last[last.shape[0] // 2, last.shape[1] // 2]
                    elif name == 'clip':  # a clip looks the same beside a picture as it does alone
                        self.assertLessEqual(np.abs(last[last.shape[0] // 2, last.shape[1] // 2] - beside).max(), 3)

    def test_a_song_on_a_picture_or_a_colour_starts_with_the_right_colours(self):
        song = self.tone('song.wav', 440, seconds=1)
        for name, more in (('colour', {}), ('picture', dict(background=(io.BytesIO(picture((900, 1600), (0x30, 0x70, 0xC0))), 'blue.png')))):
            with self.subTest(name):
                made = self.client.post('/api/captions', data={'audio': (io.BytesIO(song), 'song.wav'), 'shape': 'landscape', 'color': '#3070c0', **more})
                self.pid = made.json['id']
                self.project = self.wait()
                self.folder = self.root / 'library' / 'Caption Projects' / self.pid
                for file in (self.project['source'], self.project.get('preview') or 'preview.mp4'):
                    frame = self.as_a_player(self.folder / file, 0.5)
                    self.assert_colour(frame, frame.shape[1] // 2, frame.shape[0] // 2, (0x30, 0x70, 0xC0), 6)

    # See-through clips

    def moving_picture(self, kind, **options):
        """Two pictures: a red one for 0.4 seconds and a blue one for 0.2. Nearly the whole right half of both is see-through."""
        pictures = []
        for colour in (RED, BLUE):
            one = Image.new('RGBA', (80, 60), (0, 0, 0, 0))
            one.paste((*colour, 255), (0, 0, 40, 60))
            one.paste((0, 0, 0, 0), (30, 0, 40, 10))  # a corner is missing: a plain rectangle would let the WebP count as solid
            pictures.append(one)
        data = io.BytesIO()
        pictures[0].save(data, format='PNG' if kind == 'WEBP' else kind, save_all=True, append_images=pictures[1:], duration=[400, 200], loop=0, **options)
        if kind != 'WEBP':
            return data.getvalue()
        source, target = self.root / 'source.apng', self.root / 'target.webp'  # made by FFmpeg, as most are
        source.write_bytes(data.getvalue())
        subprocess.run([FFMPEG, '-y', '-f', 'apng', '-i', str(source), '-vf', 'fps=5', '-c:v', 'libwebp_anim', '-lossless', '1', '-loop', '0', str(target)],
                       capture_output=True, check=True)
        return target.read_bytes()

    def test_moving_pictures_become_see_through_clips_that_go_round(self):
        self.grey_project()
        for kind, name in (('GIF', 'moving.gif'), ('WEBP', 'moving.webp'), ('PNG', 'moving.png')):
            with self.subTest(kind):
                self.save(layers=[])
                self.add(self.moving_picture(kind, **(dict(disposal=2) if kind == 'GIF' else {})), name, expect=202)
                layer, = self.project['layers']
                media = self.project['layer_media'][layer['media']]
                self.assertEqual((layer['kind'], layer['loop'], layer['duration'], media['moving'], media['see_through']), ('video', True, 2.0, True, True))
                self.assertAlmostEqual(media['duration'], 0.6, delta=0.01)
                self.assertTrue(media['preview'].endswith('.webm'))
                self.save(layers=[{**layer, 'x': 25, 'width': 50}])
                exported = self.export()
                # It is 320 pixels wide round 160: its left half has a colour, its right half shows the video. It starts again every 0.6 seconds.
                for at, colour in ((0.15, RED), (0.45, BLUE), (0.75, RED), (1.05, BLUE), (1.65, BLUE)):
                    frame = self.frame(exported, at, (640, 360))
                    self.assert_colour(frame, 80, 180, colour, 14)
                    self.assert_colour(frame, 240, 180, (64, 96, 128), 8)
        # A GIF that holds one picture is a picture.
        self.save(layers=[])
        still = io.BytesIO()
        Image.new('RGB', (40, 40), RED).save(still, format='GIF')
        self.add(still.getvalue(), 'still.gif', expect=201)
        self.assertEqual(self.project['layers'][0]['kind'], 'image')

    def test_a_see_through_clip_stays_see_through_in_the_export_and_the_preview_copies(self):
        self.grey_project()
        clip = self.root / 'see.webm'
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'color=red:size=80x120:rate=10:duration=2', '-vf', 'format=yuva420p,pad=160:120:0:0:color=black@0',
                        '-c:v', 'libvpx-vp9', '-pix_fmt', 'yuva420p', '-auto-alt-ref', '0', str(clip)], capture_output=True, check=True)
        self.add(clip.read_bytes(), 'see.webm')
        layer, = self.project['layers']
        media = self.project['layer_media'][layer['media']]
        self.assertEqual((media['see_through'], media['decoder']), (True, 'libvpx-vp9'))
        self.save(layers=[{**layer, 'width': 50, 'filter': 'sepia', 'shadow': 50}])
        self.assertEqual(self.client.post(f'/api/captions/{self.pid}/layers/previews', json={'revision': self.project['revision']}).status_code, 202)
        self.project = self.wait()
        media = self.project['layer_media'][layer['media']]
        for name in (media['preview'], media['looks']['sepia']):
            raw = subprocess.run([FFMPEG, '-v', 'error', '-c:v', 'libvpx-vp9', '-i', str(self.folder / name), '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgba', '-'],
                                 capture_output=True, check=True).stdout
            pixels = np.frombuffer(raw, np.uint8).reshape(120, 160, 4)
            self.assertGreater(pixels[60, 30, 3], 250)
            self.assertLess(pixels[60, 130, 3], 5)
        frame = self.frame(self.export(), 1.0, (640, 360))
        self.assert_colour(frame, 240, 180, (100, 88, 69), 14)  # red in sepia
        self.assert_colour(frame, 440, 180, (64, 96, 128), 8)
        # After "Update video" the export is built from the original files: there too, and in the five-second check.
        self.compose(brightness=0.02)
        size = (self.project['width'], self.project['height'])
        for exported in (self.export(), self.export(preview=True, start=0.5), self.export(force_cpu=True)):
            frame = self.as_a_player(exported, 0.7)
            self.assertLess(np.abs(frame[size[1] // 2, size[0] * 3 // 8] - (100, 88, 69)).max(), 25)
            self.assertGreater(frame[size[1] // 2, size[0] * 11 // 16][2], 110)  # the video shows through

    def test_a_green_screen_goes_and_what_stands_before_it_stays(self):
        self.grey_project()
        clip = self.root / 'green.mp4'
        # A screen with a darker stripe, as a shadow makes; in front of it something red, something yellow and something with green light on it.
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'color=0x14DC28:size=320x180:rate=10:duration=2', '-vf',
                        'drawbox=x=0:y=0:w=40:h=180:color=0x10A01E:t=fill,drawbox=x=80:y=60:w=60:h=60:color=0xD02020:t=fill,'
                        'drawbox=x=160:y=60:w=60:h=60:color=0xE0D020:t=fill,drawbox=x=240:y=60:w=60:h=60:color=0x80A080:t=fill',
                        '-c:v', 'libx264', '-crf', '10', '-pix_fmt', 'yuv420p', str(clip)], capture_output=True, check=True)
        self.add(clip.read_bytes(), 'green.mp4')
        layer, = self.project['layers']
        self.save(layers=[{**layer, 'width': 100, 'key': True, 'key_color': '#14dc28', 'key_strength': 30, 'key_soft': 10}])
        frame = self.frame(self.export(), 1.0, (640, 360))
        for x, y, expected in ((120, 60, (64, 96, 128)), (30, 180, (64, 96, 128)), (220, 180, (208, 32, 32)), (380, 180, (224, 208, 32)), (540, 180, (128, 128, 128))):
            self.assert_colour(frame, x, y, expected, 16)
        # On a picture that is see-through itself, both what was see-through and the colour are gone.
        picture_file = Image.new('RGBA', (90, 30), (255, 255, 255, 255))
        picture_file.paste((0, 0, 0, 0), (0, 0, 30, 30))
        picture_file.paste((200, 0, 0, 255), (60, 0, 90, 30))
        data = io.BytesIO()
        picture_file.save(data, format='PNG')
        self.save(layers=[])
        self.add(data.getvalue(), 'white.png')
        layer, = self.project['layers']
        self.save(layers=[{**layer, 'width': 90, 'key': True, 'key_color': '#ffffff', 'filter': 'bw', 'duration': 2}])
        frame = self.frame(self.export(), 1.0, (640, 360))
        for x, expected in ((128, (64, 96, 128)), (320, (64, 96, 128)), (512, (60, 60, 60))):
            self.assert_colour(frame, x, 180, expected, 16)

    def test_brightness_contrast_and_colour_strength_are_the_sums_of_a_window(self):
        colour = (200, 100, 50)
        self.add(picture((200, 200), colour), 'still.png')
        layer, = self.project['layers']
        self.save(layers=[{**layer, 'brightness': 0.8, 'contrast': 1.5, 'saturation': 0.5, 'duration': 4}])
        value = np.clip(np.clip(np.array(colour) * 0.8, 0, 255) * 1.5 + 127.5 * (1 - 1.5), 0, 255)
        grey = value @ np.array([0.213, 0.715, 0.072])
        self.assert_colour(self.frame(self.export(), 1.0, (640, 360)), 320, 180, value * 0.5 + grey * 0.5, 5)

    def test_blending_is_the_sum_of_a_window_and_fades_with_the_layer(self):
        self.grey_project()
        # The video's own colour as it was encoded; a blend doubles any small difference from the one asked for.
        under, over = self.frame(self.folder / 'original.mp4', 0.5, (640, 360))[180, 320] / 255, np.array([200, 100, 50]) / 255
        self.add(picture((200, 200), (200, 100, 50)), 'still.png')
        layer, = self.project['layers']
        sums = dict(screen=1 - (1 - under) * (1 - over), multiply=under * over,
                    overlay=np.where(under <= 0.5, 2 * under * over, 1 - 2 * (1 - under) * (1 - over)))
        layers = [{**layer, 'id': f'ly_blend{number}x', 'x': 20 + 30 * number, 'width': 20, 'blend': name, 'opacity': 0.75, 'duration': 1}
                  for number, name in enumerate(sums)]
        self.save(layers=layers)
        exported = self.export()
        frame, after = self.frame(exported, 0.5, (640, 360)), self.frame(exported, 1.6, (640, 360))
        for number, (name, blended) in enumerate(sums.items()):
            with self.subTest(name):
                self.assert_colour(frame, 128 + 192 * number, 180, 255 * (0.25 * under + 0.75 * blended), 6)
                self.assert_colour(after, 128 + 192 * number, 180, 255 * under, 5)  # it has ended
        self.assert_colour(frame, 224, 40, 255 * under, 4)  # beside the layers nothing changes

    def test_a_blur_box_softens_only_what_lies_under_it(self):
        half = self.root / 'half.mp4'
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'color=black:size=320x360:rate=10:duration=2', '-f', 'lavfi', '-i', 'color=white:size=320x360:rate=10:duration=2',
                        '-filter_complex', '[0:v][1:v]hstack', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(half)], capture_output=True, check=True)
        self.pid = self.client.post('/api/captions', data={'video': (io.BytesIO(half.read_bytes()), 'half.mp4')}).json['id']
        self.project = self.wait()
        self.folder = self.root / 'library' / 'Caption Projects' / self.pid
        box = dict(id='ly_blur0001', kind='blur', media=None, name='Blur box', start=0, duration=1, x=50, y=50, width=50, height=50, blur=100)
        self.save(layers=[box])
        exported = self.export()
        frame = self.frame(exported, 0.5, (640, 360))
        # At 100 it is as soft as a twentieth of the width: 32 pixels. One such step from the edge between the halves, 16% has crossed over.
        for x, expected in ((320, 127), (288, 41), (352, 214)):
            self.assert_colour(frame, x, 180, (expected,) * 3, 12)
        self.assert_colour(frame, 310, 60, (0, 0, 0), 14)     # above the box the edge is sharp
        self.assert_colour(frame, 330, 60, (255,) * 3, 14)
        self.assert_colour(self.frame(exported, 1.6, (640, 360)), 310, 180, (0, 0, 0), 14)  # and after it has ended
        # A round box that is turned and reaches outside the picture.
        self.save(layers=[{**box, 'x': 50, 'y': 0, 'radius': 100, 'rotation': 40, 'width': 30, 'height': 53.333}])
        frame = self.frame(self.export(), 0.5, (640, 360))
        self.assert_colour(frame, 320, 60, (127,) * 3, 20)
        self.assert_colour(frame, 312, 110, (0, 0, 0), 14)    # 110 pixels from its middle: outside a circle of 96
        # A box that lies outside the picture altogether does no harm.
        self.save(layers=[{**box, 'x': 150, 'y': 150, 'width': 10, 'height': 10}])
        self.assertTrue(self.export().is_file())

    def test_front_and_back_and_hidden_show_in_the_export(self):
        red, cut, clip, front = self.stack()
        self.save(layers=[front, red, {**cut, 'hidden': True}, clip])  # yellow now lies behind red, and the cut picture is hidden
        middle = self.frame(self.export(), 2.0, (640, 360))
        self.assertLess(abs(middle[108, 128] - np.array(RED)).max(), 90)
        self.assertIsNone(self.seen(middle, GREEN))

    def test_opacity_and_fades_show_in_the_export(self):
        self.add(picture((200, 100), (255, 255, 255)), 'white.png')
        layer, = self.project['layers']
        self.save(layers=[{**layer, 'start': 1, 'duration': 2, 'opacity': 0.8, 'fade_in': 1, 'fade_out': 0.5}])
        exported = self.export()
        # The video has ten pictures a second; each time asked for lies just before the picture that is checked.
        for at, share in ((1.45, 0.4), (2.15, 0.8), (2.65, 0.48)):
            with self.subTest(at=at):
                brightness = self.frame(exported, at, (640, 360))[180, 320].mean() / 255
                self.assertAlmostEqual(brightness, share, delta=0.08)

    def test_the_five_second_check_shows_layers_at_their_times(self):
        red, cut, clip, front = self.stack()
        check = self.export(preview=True, start=1.8)
        self.assertTrue(check.name.startswith('check_'))
        first = self.frame(check, 0.2, (640, 360))  # two seconds into the video
        self.assert_sits(first, RED, red, (640, 360))
        self.assert_sits(first, BLUE, clip, (640, 360))
        self.assertIsNone(self.seen(self.frame(check, 1.9, (640, 360)), RED))  # 3.7 seconds in: the red picture has ended

    def test_the_export_of_a_changed_video_puts_layers_in_the_same_places_on_the_full_frame(self):
        red, cut, clip, front = self.stack()
        response = self.client.post(f'/api/captions/{self.pid}/composition', data={
            'revision': self.project['revision'], 'settings': json.dumps({**self.project['studio']['settings'], 'brightness': 0.02})})
        self.assertIn(response.status_code, (200, 202), response.json)
        self.project = self.wait()
        size = (self.project['width'], self.project['height'])
        self.assertEqual(size, (1920, 1080))
        middle = self.frame(self.export(), 2.0, size)
        red, cut, clip, front = self.project['layers']
        for colour, layer in ((RED, red), (GREEN, cut), (YELLOW, front), (BLUE, clip)):
            self.assert_sits(middle, colour, layer, size)

    def test_an_export_is_refused_when_a_layers_file_is_missing(self):
        self.add(picture((200, 100), RED), 'logo.png')
        layer, = self.project['layers']
        (self.folder / self.project['layer_media'][layer['media']]['file']).unlink()
        response = self.client.post(f'/api/captions/{self.pid}/render', json={'quality': 'standard'})
        self.assertEqual(response.status_code, 400)
        self.assertIn('The file for the layer "logo.png" is missing', response.json['error'])
        # A hidden layer is not exported, so its missing file does not stop the export.
        self.save(layers=[{**layer, 'hidden': True}, ])
        self.add(picture((200, 100), GREEN), 'other.png')
        self.assertTrue(self.export().is_file())


if __name__ == '__main__':
    unittest.main()
