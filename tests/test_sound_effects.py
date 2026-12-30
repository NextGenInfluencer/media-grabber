"""The sounds that come with the app (sound_effects.py and assets/sounds)."""
from pathlib import Path
import re
import subprocess
import unittest

import imageio_ffmpeg
import numpy as np

from safe_update import release_files
import sound_effects

ROOT = Path(__file__).resolve().parents[1]


class SoundEffectTests(unittest.TestCase):
    def test_every_sound_is_short_loud_enough_and_starts_at_once(self):
        for name in sound_effects.SOUNDS:
            with self.subTest(name):
                raw = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-nostdin', '-i', str(sound_effects.path(name)), '-ac', '2', '-ar', '44100', '-f', 'f32le', '-'],
                                     stdin=subprocess.DEVNULL, capture_output=True, check=True).stdout
                sound = np.abs(np.frombuffer(raw, np.float32).reshape(-1, 2)).max(axis=1)
                self.assertTrue(0.1 <= len(sound) / 44100 <= 4.5, len(sound) / 44100)
                self.assertTrue(0.2 < sound.max() <= 1.0, sound.max())
                self.assertLess(np.flatnonzero(sound > 0.04 * sound.max())[0] / 44100, 0.06)
                self.assertLess(sound[-20:].max(), 0.02)

    def test_every_sound_says_where_it_is_from_and_may_be_given_on(self):
        for name, sound in sound_effects.SOUNDS.items():
            with self.subTest(name):
                self.assertEqual(sound['licence'], 'CC0 1.0')
                self.assertRegex(sound['source'], r'^https://(bigsoundbank\.com/s\d{4}\.html|archive\.org/details/SSE_Library_\w+)$')
                self.assertTrue(sound['author'] and sound['title'])
                self.assertIn(sound['group'], ('effect', 'meme'))

    def test_the_folder_has_these_sounds_and_no_others(self):
        self.assertEqual({path.stem for path in sound_effects.FOLDER.glob('*' + sound_effects.KIND)}, set(sound_effects.SOUNDS))

    def test_the_installer_and_the_updater_take_every_sound(self):
        taken = {str(path).replace('\\', '/') for path in release_files(ROOT)}
        self.assertLessEqual({f'assets/sounds/{name}{sound_effects.KIND}' for name in sound_effects.SOUNDS}, taken)

    def test_the_notices_name_every_sound(self):
        notices = (ROOT / 'THIRD_PARTY_NOTICES.md').read_text(encoding='utf-8')
        for name, sound in sound_effects.SOUNDS.items():
            self.assertIn(f"| {sound['name']} | {sound['title']} | {sound['author']} | {sound['source']} |", notices, name)

    def test_the_page_offers_the_same_ones(self):
        script = (ROOT / 'static' / 'captions_sound.js').read_text(encoding='utf-8')
        self.assertEqual(dict(re.findall(r"\['(\w+)', T\('([^']+)'\)\]", script)), sound_effects.NAMES)


if __name__ == '__main__':
    unittest.main()
