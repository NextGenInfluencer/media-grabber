"""Taking the background away (cutout.py), with a stand-in for the model."""
import tests._isolation  # Must precede application imports.
import contextlib
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import imageio_ffmpeg
import numpy as np
from PIL import Image

from ai_core import catalog
import captions_layer_media as layer_media
import cutout

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


class RedIsInFront:
    """Finds whatever is red."""

    together = 4

    def many(self, pictures):
        return [(picture[..., 2].astype(np.float32) - picture[..., 1] > 90).astype(np.float32) for picture in pictures]

    def close(self):
        pass


@contextlib.contextmanager
def no_model():
    with patch.object(cutout, 'cutter', RedIsInFront), patch.object(cutout.gpu, 'lease', lambda *a, **k: contextlib.nullcontext()):
        yield


class CutoutTests(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = Path(held.name)

    def test_a_picture_becomes_see_through_and_keeps_its_size(self):
        picture = Image.new('RGBA', (60, 40), (0, 90, 200, 255))
        picture.paste((230, 20, 20, 255), (20, 10, 40, 30))
        picture.save(self.folder / 'a.png')
        with no_model():
            made = cutout.still(self.folder, dict(kind='image', file='a.png', name='A', width=60, height=40))
        done = np.asarray(Image.open(self.folder / made['file']))
        self.assertEqual((made['width'], made['height'], done.shape), (60, 40, (40, 60, 4)))
        self.assertEqual((tuple(done[20, 30]), done[5, 5, 3]), ((230, 20, 20, 255), 0))

    def test_a_part_of_a_video_with_its_sound(self):
        subprocess.run([FFMPEG, '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=0x0050c0:size=320x180:rate=30:duration=4', '-f', 'lavfi', '-i', 'color=0xe01414:size=60x60:rate=30:duration=4',
                        '-f', 'lavfi', '-i', 'sine=440:duration=4', '-filter_complex', "[0][1]overlay=x='60*t':y=60", '-map_metadata', '-1', '-c:v', 'libx264', '-crf', '12', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(self.folder / 'v.mp4')], check=True)
        entry, seen = dict(layer_media.clip_facts(self.folder / 'v.mp4'), file='v.mp4', name='V'), []
        with no_model():
            made, first = cutout.clip(self.folder, entry, 2.0, 1.0, seen.append)
        self.assertEqual((first, made['duration'], made['see_through'], made['has_audio'], made['kind']), (1.5, 2.0, True, True, 'video'))
        self.assertAlmostEqual(seen[-1], 1)
        raw = subprocess.run([FFMPEG, '-v', 'error', '-c:v', made['decoder'], '-i', str(self.folder / made['file']), '-pix_fmt', 'rgba', '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout
        done = np.frombuffer(raw, np.uint8).reshape(-1, 180, 320, 4)
        self.assertEqual(len(done), 60)
        for number in (0, 30, 59):  # the red square is where it is in the file at 1.5 seconds and later
            across = np.nonzero(done[number, 90, :, 3] > 128)[0]
            self.assertAlmostEqual(across.mean(), 60 * (1.5 + number / 30) + 29.5, delta=3)
        self.assertGreater(done[30, 90, int(60 * 2.5 + 30), 0], 190)
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), sorted(['v.mp4', made['file']]))

    def test_a_flash_in_one_picture_is_smoothed_and_a_real_move_is_not(self):
        before, now, after = np.float32([[1, 0, 0]]), np.float32([[0, 0.5, 1]]), np.float32([[1, 0.05, 1]])
        np.testing.assert_allclose(cutout.steady(before, now, after), [[1, 0.025, 1]], atol=1e-6)

    def test_the_background_does_not_shine_through_at_the_edge(self):
        front = np.tile(np.clip((np.arange(80) - 36) / 8, 0, 1), (60, 1)).astype(np.float32)
        picture = (np.array([20, 20, 220]) * front[..., None] + np.array([20, 220, 20]) * (1 - front[..., None])).astype(np.uint8)
        done = cutout.without_rim(picture, front)
        self.assertGreater(done[30, 40, 2], picture[30, 40, 2] + 40)
        self.assertLess(done[30, 40, 1], picture[30, 40, 1] - 40)
        np.testing.assert_array_equal(done[:, 60:], picture[:, 60:])

    def test_which_file_of_the_model(self):
        for profile, card, wanted in (('gpu_high', True, cutout.FAST), ('gpu_high', False, cutout.ANY), ('laptop', True, cutout.ANY)):
            torch = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda card=card: card))
            with patch.object(cutout.hardware, 'current_profile', return_value=profile), patch.dict('sys.modules', torch=torch):
                self.assertEqual(cutout.model(), wanted)
        for name in (cutout.FAST, cutout.ANY):
            self.assertTrue(catalog.exists(name))

    def test_how_long_it_takes(self):
        video = dict(kind='video')
        with patch.object(cutout.hardware, 'current_profile', return_value='gpu_high'):
            fast = cutout.estimate(video, 10)
        with patch.object(cutout.hardware, 'current_profile', return_value='laptop'):
            self.assertGreater(cutout.estimate(video, 10), 10 * fast)


if __name__ == '__main__':
    unittest.main()
