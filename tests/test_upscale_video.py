"""Sharper videos: picture, sound, length and colours stay right, parts leave nothing behind, and Stop works."""
import tests._isolation  # Must precede application imports.
from fractions import Fraction
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import imageio_ffmpeg
import numpy as np
from PIL import Image

import app_local
import export_size
import job_process
import media_export
import media_tools
import upscale
import upscale_video as uv

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def probe(path):
    return subprocess.run([FFMPEG, '-hide_banner', '-i', str(path)], capture_output=True).stderr.decode('utf-8', 'replace')


def program(ready, before, after, progress=None, tile=0, limit=None, made=None):
    """Stands in for Real-ESRGAN: every picture four times larger, without inventing anything."""
    for path in Path(before).iterdir():
        with Image.open(path) as picture:
            picture.resize((picture.width * 4, picture.height * 4), Image.Resampling.BICUBIC).save(Path(after) / path.name)
    assert made is None or made()
    return {'device': 'test', 'start': 0.1, 'work': 1.0}


class SumTests(unittest.TestCase):
    def test_sizes_and_parts(self):
        self.assertEqual(uv.size_of(576, 1024), (1152, 2048))
        self.assertEqual(uv.size_of(1920, 1080), (3840, 2160))
        self.assertEqual(uv.size_of(2560, 1440), (3840, 2160))
        self.assertEqual(uv.size_of(3840, 2160), (3840, 2160))
        self.assertEqual(uv.size_of(607, 1080), (1214, 2160))
        for size in ((320, 240), (576, 1024), (1920, 1080)):
            pictures = uv.part_length(*size)
            self.assertTrue(4 <= pictures <= 48)
        self.assertLess(uv.part_length(1920, 1080), uv.part_length(576, 1024))

    def test_rates_are_exact(self):
        for fps, exact in ((29.97, Fraction(30000, 1001)), (23.98, Fraction(24000, 1001)), (30.0, 30), (25.0, 25), (12.5, Fraction(round(12.5 * 1001), 1001))):
            self.assertEqual(uv.exact_rate(fps), exact)
        self.assertLess(abs(float(uv.exact_rate(29.97)) * 3600 - 30000 / 1001 * 3600), 0.01, 'no drift in an hour')

    def test_the_time_comes_from_this_pc(self):
        with patch.object(upscale, 'checked', return_value={'ok': True, 'start': 2}):
            self.assertIsNone(uv.seconds_for(576, 1024, 30, 15))
        with patch.object(upscale, 'checked', return_value={'ok': True, 'start': 2, 'video_megapixels_per_second': 0.5}):
            self.assertAlmostEqual(uv.seconds_for(576, 1024, 30, 15) / 60, 9.9, delta=1.5)
            self.assertGreater(uv.seconds_for(576, 1024, 30, 7200), 24 * 3600)
        self.assertEqual(upscale.time_words(7300), 'about 2 hours')

    def test_the_speed_is_kept_beside_the_check(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        with patch.object(upscale, '_check_file', return_value=folder / 'check.json'):
            upscale.remember_video_speed(0.5)
            self.assertIsNone(upscale.checked(), 'nothing is known before the check')
            upscale._remember({'ok': True, 'start': 2})
            upscale.remember_video_speed(0.5)
            upscale._remember_speed(1, {'device': 'x', 'start': 1, 'work': 2})
            self.assertEqual(upscale.checked()['video_megapixels_per_second'], 0.5)

    def test_bare_walls_stay_calm_and_edges_come_from_the_model(self):
        original = np.full((64, 64, 3), 90, np.uint8)
        original[:, 32:] = 200
        made = np.random.default_rng(1).integers(0, 255, (256, 256, 3), dtype=np.uint8)
        calm = uv._calm(original, made, (128, 128)).astype(int)
        self.assertLessEqual(np.abs(calm[:, :20] - 90).max(), 1)
        self.assertGreater(np.abs(calm[:, 60:68] - 145).std(), 10)


class VideoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp(prefix='mg-larger-', dir=app_local.DEFAULT_SAVE_DIR))
        cls.addClassCleanup(shutil.rmtree, cls.folder, ignore_errors=True)
        cls.video = cls.folder / 'clip.mp4'
        # Red, then blue from second 2 on, and a tone that starts at the same moment.
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'color=c=0xb04030:s=96x160:r=30000/1001:d=2', '-f', 'lavfi', '-i', 'color=c=0x3050b0:s=96x160:r=30000/1001:d=2',
                        '-f', 'lavfi', '-i', "aevalsrc='if(gte(t,2),0.5*sin(2*PI*440*t),0)':s=44100:d=4", '-filter_complex', '[0][1]concat=n=2:v=1:a=0[v]', '-map', '[v]', '-map', '2:a',
                        '-c:v', 'libx264', '-crf', '12', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(cls.video)], check=True, capture_output=True)

    def setUp(self):
        for name, value in (('_ready', lambda: None), ('_run_program', program), ('remember_video_speed', lambda speed: None)):
            patcher = patch.object(upscale, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.work = Path(tempfile.mkdtemp(dir=self.folder))

    def export(self, say=lambda text: None, **choices):
        return media_tools.export_file(str(self.video), media_tools.Choices(larger=2, upscale_method='sharper', **choices), str(self.folder), 'done', str(self.work), say)

    def frames(self, path, size):
        """The pictures as a player shows them, which reads how the colours of the file are stored."""
        data = subprocess.run([FFMPEG, '-v', 'error', '-i', path, '-fps_mode', 'passthrough', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-'], capture_output=True).stdout
        return list(np.frombuffer(data, np.uint8).reshape(-1, size[1], size[0], 3))

    def test_picture_sound_length_and_colours(self):
        said = []
        with patch.object(uv, 'part_length', return_value=17):  # many parts, none of them ending with the video
            out = self.export(said.append)
        text = probe(out)
        self.assertIn('192x320', text)
        self.assertIn('29.97 fps', text)
        self.assertRegex(text, r'Duration: 00:00:0(4\.0|3\.9)')
        before, after = self.frames(str(self.video), (96, 160)), self.frames(out, (192, 320))
        self.assertEqual(len(after), len(before))
        turns = [next(number for number, frame in enumerate(found) if frame[..., 0].mean() > frame[..., 2].mean()) for found in (before, after)]
        self.assertEqual(turns[0], turns[1], 'the picture changes at the same moment')
        for number in (10, len(before) - 10):
            self.assertLess(np.abs(before[number].mean(axis=(0, 1)) - after[number].mean(axis=(0, 1))).max(), 3, 'the colours stay')
        sound = np.frombuffer(subprocess.run([FFMPEG, '-v', 'error', '-i', out, '-ac', '1', '-ar', '8000', '-f', 'f32le', '-'], capture_output=True).stdout, np.float32)
        self.assertAlmostEqual(int(np.argmax(np.abs(sound) > 0.1)) / 8000, 2.0, delta=0.06)
        self.assertTrue(any(re.fullmatch(r'Making it sharper\.\.\. \d+%', text) for text in said), said)
        self.assertFalse([path.name for path in self.work.iterdir()], 'no pictures are left')

    def test_a_part_of_it_with_a_shape_and_other_formats(self):
        for output_format, codec in (('mov_prores', 'prores'), ('mkv', 'h264'), ('mp4_hevc', 'hevc')):
            text = probe(self.export(format=output_format, start=1.0, end=2.0, resize='crop_1_1'))
            self.assertIn(f'Video: {codec}', text)
            self.assertIn('192x192', text)
            self.assertRegex(text, r'Duration: 00:00:0(1\.0|0\.9)')

    def test_what_is_never_made_larger(self):
        self.assertIsNone(media_tools.read_choices({'format': 'gif', 'upscale': '2x'}).larger)
        with patch.object(upscale, 'installed', return_value=True):
            self.assertEqual(media_tools.read_choices({'format': 'mp4', 'upscale': '4x'}).larger, 2)
        with patch.object(upscale, 'installed', return_value=False), self.assertRaises(media_tools.ChoiceError) as raised:
            media_tools.read_choices({'format': 'mp4', 'upscale': '2x', 'upscale_method': 'sharper'})
        self.assertEqual(raised.exception.status, 409)
        with self.assertRaisesRegex(media_tools.ChoiceError, 'one video larger at a time'):
            media_tools.read_choices({'format': 'mp4', 'upscale': '2x'}, 2)

    def test_stop_and_failures_leave_nothing_behind(self):
        parts = []

        def slow(*args, **more):
            parts.append(1)
            return program(*args, **more)
        with patch.object(uv, 'part_length', return_value=8), patch.object(upscale, '_run_program', slow), \
                self.assertRaisesRegex(RuntimeError, 'Cancelled'), job_process.cancellation_scope(lambda: len(parts) >= 2):
            self.export()
        self.assertEqual(len(parts), 2)
        time.sleep(0.3)
        self.assertFalse([path for path in self.work.iterdir() if path.is_dir()])
        with patch.object(uv.shutil, 'disk_usage', return_value=shutil._ntuple_diskusage(1, 1, 1000)), self.assertRaisesRegex(RuntimeError, 'free space'):
            self.export()
        with patch.object(media_export.Encoder, 'video', return_value=['-c:v', 'no_such_encoder']), self.assertRaises(media_export.ExportError):
            self.export()
        self.assertEqual(len(parts), 2, 'an encoder that does not work is found out before the model starts')

    def test_an_encoder_that_dies_is_reported_as_such(self):
        """Windows answers a write to a program that is gone with "Invalid argument"."""
        real = uv._finished

        def gone(*args):
            real(*args)
            raise OSError(22, 'Invalid argument')
        dead = [FFMPEG, '-v', 'error', '-i', 'no such file']
        popen = uv.process.Popen
        with patch.object(uv, '_finished', gone), patch.object(uv.process, 'Popen', lambda command, **more: popen(dead if more.get('stdin') == subprocess.PIPE else command, **more)), \
                self.assertRaises(media_export.ExportError):
            self.export()
        with patch.object(uv, '_finished', side_effect=OSError(28, 'No space left')), self.assertRaises(OSError):  # not the encoder's fault
            self.export()
        time.sleep(0.3)
        self.assertFalse([path for path in self.work.iterdir() if path.is_dir()])

    def test_the_page_is_told_the_size_and_the_time(self):
        info = export_size.inspect(str(self.video))
        wanted = export_size.plan(info, 'mp4', 'none', larger=2)
        self.assertEqual((wanted['width'], wanted['height'], wanted['selectable']), (192, 320, False))
        self.assertIn('It will be 192 × 320.', export_size.describe(info, wanted, 'mp4'))
        huge = {**info, 'width': 3840, 'height': 2160}
        self.assertIn('This video is already as large', export_size.describe(huge, export_size.plan(huge, 'mp4', 'none', larger=2), 'mp4'))
        client = app_local.app.test_client()
        client.get('/')
        with client.session_transaction() as session:
            headers = {'X-Media-Token': session['api_token']}
        ask = lambda: client.post('/api/convert/estimate', data={'source_path': str(self.video), 'format': 'mp4', 'upscale': '2x'}, headers=headers).get_json()
        with patch.object(upscale, 'checked', return_value=None):
            self.assertEqual(ask()['video'], {'size': [96, 160], 'seconds': None, 'ask': False, 'words': None})
        with patch.object(upscale, 'checked', return_value={'ok': True, 'video_megapixels_per_second': 0.0005}):
            answer = ask()
        self.assertTrue(answer['video']['ask'])
        self.assertIn('Takes about', answer['text'])
        with patch.object(uv, 'measure', return_value=1.25):
            self.assertEqual(client.post('/api/ai/upscale/video-check', json={'width': 96, 'height': 160}, headers=headers).get_json(), {'seconds_per_picture': 1.25})
        self.assertEqual(client.post('/api/ai/upscale/video-check', json={'width': 'x'}, headers=headers).status_code, 400)

    def test_measuring(self):
        speeds = []
        with patch.object(upscale, 'remember_video_speed', speeds.append), patch.object(upscale.paths, 'ENGINES_DIR', self.work):
            self.assertAlmostEqual(uv.measure(96, 160), 1 / 3, places=2)
        self.assertEqual(len(speeds), 1)


if __name__ == '__main__':
    unittest.main()
