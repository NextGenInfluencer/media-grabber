"""A person's own sounds in Captions Studio (my_sounds.py), through the app's routes."""
import tests._isolation  # Must precede application imports.
import io
import json
from pathlib import Path
import subprocess
import time
import unittest

from PIL import Image

import export_size
import my_sounds
import tests.test_caption_layer_routes as routes  # the module, or its own tests would run here again


def sound(kind='mp3', seconds=1.0, picture=False):
    path = Path(__file__).resolve().parents[1] / 'audit_artifacts' / f'my_sound_test.{kind}'
    path.parent.mkdir(exist_ok=True)
    subprocess.run([routes.FFMPEG, '-y', '-v', 'error', *(['-f', 'lavfi', '-i', f'color=red:size=64x64:duration={seconds}'] if picture else []),
                    '-f', 'lavfi', '-i', f'sine=frequency=700:duration={seconds}', '-shortest', str(path)], check=True)
    try:
        return path.read_bytes()
    finally:
        path.unlink()


class MySoundTests(unittest.TestCase):
    setUp, wait = routes.LayerRouteTests.setUp, routes.LayerRouteTests.wait
    at = '/api/captions/my-sounds'

    def add_sound(self, content, name, status=201):
        response = self.client.post(self.at, data={'file': (io.BytesIO(content), name)})
        self.assertEqual(response.status_code, status, response.json)
        return response.json

    def test_a_sound_is_there_for_every_project_and_a_project_keeps_its_copy(self):
        self.assertEqual(self.client.get(self.at).json, {'sounds': []})
        self.add_sound(sound(), 'My  funny sound.mp3')
        [one] = self.add_sound(sound('mp4', picture=True), 'Φωνή.mp4')['sounds'][:1]
        self.assertEqual(one['name'], 'Φωνή')
        self.assertAlmostEqual(one['seconds'], 1, delta=0.1)
        self.assertEqual([held['name'] for held in self.client.get(self.at).json['sounds']], ['Φωνή', 'My funny sound'])
        heard = self.client.get(f'{self.at}/{one["id"]}')
        self.assertEqual((heard.status_code, heard.mimetype), (200, 'audio/mp4'))
        heard.close()
        response = self.client.post(f'/api/captions/{self.pid}/layers', data={'revision': self.project['revision'], 'time': 0.5, 'sound': one['id']})
        self.assertEqual(response.status_code, 202, response.json)
        self.project = self.wait()
        [layer] = self.project['layers']
        self.assertEqual((layer['kind'], layer['name'], layer['start']), ('audio', 'Φωνή', 0.5))
        self.assertEqual(self.client.delete(f'{self.at}/{one["id"]}').json['sounds'][0]['name'], 'My funny sound')
        self.assertTrue((self.folder / self.project['layer_media'][layer['media']]['file']).is_file())
        self.assertEqual(self.client.get(f'{self.at}/{one["id"]}').status_code, 400)
        left = sorted(path.name for path in (self.root / 'library' / my_sounds.FOLDER).iterdir())
        self.assertEqual(len(left), 2, left)  # one sound and the list, nothing half done

    def test_a_sound_from_the_library(self):
        path = self.downloads / 'meme.mp3'
        path.write_bytes(sound())
        self.assertEqual(self.client.post(self.at, data={'path': str(path)}).json['sounds'][0]['name'], 'meme')
        self.assertTrue(path.is_file())
        outside = self.root / 'secret.mp3'
        outside.write_bytes(sound())
        self.assertEqual(self.client.post(self.at, data={'path': str(outside)}).status_code, 400)

    def test_a_song_with_a_large_photo_is_ready_soon(self):
        """The photo is made small once. Resizing it for every picture of a song took minutes."""
        photo = io.BytesIO()
        Image.effect_noise((4000, 5200), 60).convert('RGB').save(photo, 'JPEG', quality=80)
        began = time.monotonic()
        self.pid = self.client.post('/api/captions', data={'audio': (io.BytesIO(sound(seconds=40)), 'song.mp3'), 'background': (io.BytesIO(photo.getvalue()), 'photo.jpg'), 'shape': 'portrait'}).json['id']
        project = self.wait()
        self.assertLess(time.monotonic() - began, 30)  # it was over a minute; now a few seconds
        self.assertEqual((project['width'], project['height']), (1080, 1920))
        self.assertAlmostEqual(project['duration'], 40, delta=0.1)
        folder = self.root / 'library' / 'Caption Projects' / self.pid
        facts = [export_size.inspect(folder / name) for name in ('original.mp4', 'preview.mp4')]
        self.assertEqual([(one['width'], one['height'], 'audio_kbps' in one) for one in facts], [(1080, 1920, True), (406, 720, True)])
        self.assertLess(abs(facts[0]['seconds'] - facts[1]['seconds']), 0.1)

    def test_names(self):
        key = self.add_sound(sound(), 'a.mp3')['sounds'][0]['id']
        self.assertEqual(self.client.put(f'{self.at}/{key}', json={'name': '  faaah\n<b>  '}).json['sounds'][0]['name'], 'faaah <b>')
        for wrong in ({'name': '   '}, ['x'], 'x', None):
            self.assertEqual(self.client.put(f'{self.at}/{key}', json=wrong).status_code, 400)
        self.assertEqual(self.client.put(f'{self.at}/000000000000', json={'name': 'x'}).status_code, 400)
        self.assertEqual(self.client.get(f'{self.at}/..%2Fsounds.json').status_code in (400, 404), True)

    def test_what_is_not_taken(self):
        silent = self.source.with_name('silent.mp4')
        subprocess.run([routes.FFMPEG, '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=red:size=64x64:duration=1', str(silent)], check=True)
        for content, name, words in ((silent.read_bytes(), 'silent.mp4', 'no sound'), (b'nothing', 'a.mp3', 'no sound'), (b'x', 'a.exe', 'Choose a sound'), (sound(seconds=125), 'long.mp3', '2 minutes')):
            with self.subTest(name):
                self.assertIn(words, self.add_sound(content, name, 400)['error'])
        self.assertEqual(self.client.get(self.at).json, {'sounds': []})

    def test_a_damaged_list_is_no_reason_to_stop(self):
        folder = self.root / 'library' / my_sounds.FOLDER
        folder.mkdir(parents=True)
        for text in ('{', json.dumps([{'id': '../../x', 'name': 'a'}, 5, {'id': '0123456789ab', 'name': 'gone'}])):
            (folder / 'sounds.json').write_text(text, encoding='utf-8')
            self.assertEqual(self.client.get(self.at).json, {'sounds': []})


if __name__ == '__main__':
    unittest.main()
