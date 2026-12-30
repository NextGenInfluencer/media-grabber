"""The four size choices of Media Tools: the expected size and the exported file agree."""
import tests._isolation  # Must precede application imports.
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

import imageio_ffmpeg
from PIL import Image

import app_local
import export_size

ROOT = Path(__file__).resolve().parents[1]
REEL = {'size': 15_000_000, 'picture': False, 'seconds': 40.0, 'codec': 'h264', 'width': 1080, 'height': 1920,
        'fps': 30.0, 'audio_kbps': 128, 'hz': 44100, 'channels': 2, 'whole': True, 'gif': 200_000.0}


class PlanTests(unittest.TestCase):
    def test_every_video_choice_is_its_share_of_the_original(self):
        for choice, share in (('none', 1), ('half', .5), ('quarter', .25), ('tenth', .1)):
            for output_format in ('mp4', 'mp4_hevc', 'mkv'):
                self.assertAlmostEqual(export_size.plan(REEL, output_format, choice)['bytes'], 15_000_000 * share)

    def test_trim_counts_only_the_part_that_stays(self):
        wanted = export_size.plan(REEL, 'mp4', 'half', start=10, end=20)
        self.assertAlmostEqual(wanted['bytes'], 15_000_000 / 4 / 2)
        self.assertIn('This part of the original', export_size.describe(REEL, wanted, 'mp4'))

    def test_newer_formats_get_more_space_in_high_quality(self):
        source = REEL | {'codec': 'vp9'}
        wanted = export_size.plan(source, 'mp4', 'none')
        self.assertEqual(wanted['bytes'], 30_000_000)
        self.assertIn('needs more space', export_size.describe(source, wanted, 'mp4'))
        self.assertEqual(export_size.plan(source, 'mp4_hevc', 'none')['bytes'], 15_000_000)
        self.assertEqual(export_size.plan(REEL, 'mp4', 'none', grain=10)['bytes'], 30_000_000)

    def test_huge_masters_are_not_copied_at_full_size(self):
        self.assertLess(export_size.plan(REEL | {'size': 2_000_000_000}, 'mp4', 'none')['bytes'], 250_000_000)

    def test_gif_is_compared_with_the_full_gif(self):
        full = export_size.plan(REEL, 'gif', 'none')
        half = export_size.plan(REEL, 'gif', 'half')
        self.assertAlmostEqual(half['bytes'], full['bytes'] / 2)
        self.assertIn('At full size', export_size.describe(REEL, half, 'gif'))
        cropped = export_size.plan(REEL, 'gif', 'none', resize='crop_1_1')
        self.assertAlmostEqual(cropped['bytes'], full['bytes'] * 1080 / 1920)

    def test_a_small_picture_says_that_it_stops_shrinking(self):
        source = REEL | {'width': 160, 'height': 160}
        wanted = export_size.plan(source, 'gif', 'tenth')
        self.assertGreater(wanted['bytes'], wanted['target'])
        self.assertIn('cannot get smaller', export_size.describe(source, wanted, 'gif'))

    def test_a_tiny_video_is_promised_what_the_encoder_can_do(self):
        clip = REEL | {'size': 1_100_000, 'seconds': 29.0, 'width': 640, 'height': 360, 'fps': 25.0}
        wanted = export_size.plan(clip, 'mp4', 'tenth')
        self.assertGreater(wanted['bytes'], 200_000)
        self.assertEqual(wanted['height'], 240)
        self.assertIn('cannot get smaller', export_size.describe(clip, wanted, 'mp4'))
        self.assertNotIn('cannot get smaller', export_size.describe(clip, export_size.plan(clip, 'mp4', 'quarter'), 'mp4'))

    def test_formats_with_a_fixed_size(self):
        for output_format in ('mp3', 'wav', 'mov_prores', 'png'):
            self.assertFalse(export_size.plan(REEL, output_format, 'half')['selectable'])
        self.assertEqual(export_size.plan(REEL, 'mp3', 'half')['bytes'], 1_600_000)
        silent = {key: value for key, value in REEL.items() if key != 'audio_kbps'}
        wanted = export_size.plan(silent, 'mp3', 'none')
        self.assertIsNone(wanted['bytes'])
        self.assertIn('cannot be told', export_size.describe(silent, wanted, 'mp3'))
        self.assertIn('always big', export_size.describe(REEL, export_size.plan(REEL, 'mov_prores', 'none'), 'mov_prores'))
        self.assertIn('first picture', export_size.describe(REEL, export_size.plan(REEL, 'jpg', 'none'), 'jpg'))
        self.assertIn('PNG', export_size.describe(REEL, export_size.plan(REEL, 'png', 'none'), 'png'))

    def test_shapes(self):
        size = lambda resize, follow=False: tuple(map(round, export_size.picture_size(
            {'width': 1920, 'height': 1080, 'picture': False}, resize, follow)))
        self.assertEqual(size('none'), (1920, 1080))
        self.assertEqual(size('crop_9_16'), (606, 1080))
        self.assertEqual(size('none', follow=True), (606, 1080))
        self.assertEqual(size('crop_1_1'), (1080, 1080))
        self.assertEqual(size('pad_blur_9_16'), (1080, 1920))
        self.assertEqual(size('pad_16_9'), (1920, 1080))

    def test_a_low_rate_gets_a_smaller_picture(self):
        wanted = export_size.plan(REEL, 'mp4', 'tenth')
        video, sound = export_size.rates(REEL, wanted, wanted['target'])
        self.assertAlmostEqual((video + sound) * 1000 / 8 * 40, 1_500_000 * .985, delta=5000)
        self.assertLess(wanted['scale'], 1)
        self.assertLess(wanted['width'], 1080)
        self.assertIn(f"MB, {wanted['width']} × {wanted['height']}. The original is 14 MB, 1080 × 1920.",
                      export_size.describe(REEL, wanted, 'mp4'))
        kept = export_size.plan(REEL | {'size': 1_000_000}, 'mp4', 'none')
        self.assertEqual((kept['scale'], kept['width'], kept['height']), (1, 1080, 1920))

    def test_fit_tries_again_when_the_file_is_too_big(self):
        tried = []

        def encode(rate):
            tried.append(rate)
            return rate * 1.3
        self.assertLessEqual(export_size.fit(encode, 1000, 1000, 20, 1), 1050)
        self.assertEqual(len(tried), 2)
        tried.clear()
        self.assertEqual(export_size.fit(lambda rate: tried.append(rate) or 5000, 1000, 1000, 20, 1), 5000)
        self.assertEqual(len(tried), 2, 'a lower rate changed nothing, so more tries would not either')

    def test_fit_settles_for_any_kind_of_picture(self):
        for growth in (0.9, 1.2, 1.85, 2.9, 4):
            for target in (500, 250, 100):
                size = export_size.fit(lambda scale: 1000 * scale ** growth, target, (target / 1000) ** (1 / 1.2), 0.05, 1.2)
                self.assertLessEqual(size, target * 1.05, (growth, target))
                self.assertGreaterEqual(size, target * .75, (growth, target))

    def test_fit_prefers_a_file_that_is_small_enough(self):
        jumpy = lambda scale: 100 if scale < 0.9 else 5000
        self.assertEqual(export_size.fit(jumpy, 1000, 0.5, 0.05, 1.2), 100)

    def test_choices_match_the_page(self):
        page = (ROOT / 'templates' / 'index.html').read_text(encoding='utf-8')
        select = page[page.index('<select id="convCompress"'):]
        self.assertEqual(re.findall(r'<option value="(\w+)"', select[:select.index('</select>')]), list(export_size.SHARES))
        self.assertEqual(export_size.choice_of(None), 'none')
        self.assertEqual(export_size.choice_of('unknown'), 'none')


class SidewaysPhotoTests(unittest.TestCase):
    def test_a_photo_stored_sideways_has_the_size_it_is_shown_at(self):
        with tempfile.TemporaryDirectory() as folder:
            for mark, expected in ((1, (160, 90)), (6, (90, 160)), (3, (160, 90))):
                photo, exif = Path(folder) / f'{mark}.jpg', Image.Exif()
                exif[0x0112] = mark
                Image.new('RGB', (160, 90), 'red').save(photo, exif=exif)
                info = export_size.inspect(photo)
                self.assertEqual((info['width'], info['height']), expected)


class ExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.video = Path(cls.temp.name) / 'clip.mp4'
        cls.picture = Path(cls.temp.name) / 'photo.jpg'
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        subprocess.run([ffmpeg, '-y', '-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=24,noise=alls=12:allf=t', '-f', 'lavfi',
                        '-i', 'sine=frequency=440', '-t', '6', '-c:v', 'libx264', '-preset', 'veryfast', '-b:v', '4M',
                        '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(cls.video)], check=True, capture_output=True)
        subprocess.run([ffmpeg, '-y', '-f', 'lavfi', '-i', 'testsrc2=size=1280x720,noise=alls=20', '-frames:v', '1', '-q:v', '2',
                        str(cls.picture)], check=True, capture_output=True)

    def setUp(self):
        self.client = app_local.app.test_client()
        self.client.get('/')
        with self.client.session_transaction() as session:
            self.headers = {'X-Media-Token': session['api_token']}

    def estimate(self, **fields):
        return self.client.post('/api/convert/estimate', data=fields, headers=self.headers)

    def export(self, source, **options):
        data = source.read_bytes()
        answer = self.estimate(size=len(data), head=(io.BytesIO(data), source.name), **options).get_json()
        response = self.client.post('/api/convert', data={'files': (io.BytesIO(data), source.name), **options},
                                    headers=self.headers, buffered=True)
        last = [json.loads(line[6:]) for line in response.data.decode().splitlines() if line.startswith('data: ')][-1]
        self.assertTrue(last.get('done'), last)
        self.assertTrue(last['size'])
        if options.get('format') == 'mp4':
            made = export_size.inspect(last['file_path'])
            self.assertIn(f", {made['width']} × {made['height']}. ", answer['text'])
        return len(data), answer, os.path.getsize(last['file_path'])

    def test_exports_have_the_size_they_promise(self):
        for choice, share in (('half', .5), ('quarter', .25), ('tenth', .1)):
            original, answer, size = self.export(self.video, format='mp4', compress=choice)
            self.assertAlmostEqual(answer['bytes'], original * share, delta=2)
            self.assertLess(size, original * share * 1.12, choice)
            self.assertGreater(size, original * share * .6, choice)

    def test_the_promised_resolution_fits_a_new_shape(self):
        for shape in ('crop_9_16', 'crop_4_5', 'pad_9_16'):
            self.export(self.video, format='mp4', compress='quarter', resize=shape)

    def test_a_tiny_video_comes_out_as_promised(self):
        tiny = self.video.with_name('tiny.mp4')
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-f', 'lavfi', '-i', 'testsrc=size=640x360:rate=25', '-f', 'lavfi',
                        '-i', 'sine=frequency=440', '-t', '20', '-c:v', 'libx264', '-b:v', '150k', '-pix_fmt', 'yuv420p',
                        '-c:a', 'aac', '-b:a', '64k', str(tiny)], check=True, capture_output=True)
        _, answer, size = self.export(tiny, format='mp4', compress='tenth')
        self.assertIn('cannot get smaller', answer['text'])
        self.assertAlmostEqual(size / answer['bytes'], 1, delta=.4)

    def test_high_quality_does_not_blow_up(self):
        original, _, size = self.export(self.video, format='mp4')
        self.assertLess(size, original * 1.12)

    def test_gif_and_jpg_fit(self):
        _, answer, size = self.export(self.video, format='gif', compress='quarter', trimStart='1', trimEnd='3')
        self.assertAlmostEqual(size / answer['bytes'], 1, delta=.35)
        original, answer, size = self.export(self.picture, format='jpg', compress='half')
        self.assertLess(size, original * .55)
        self.assertAlmostEqual(size / answer['bytes'], 1, delta=.35)

    def test_a_long_file_is_read_from_its_two_ends(self):
        data = self.video.read_bytes()
        answer = self.estimate(size=len(data), head=(io.BytesIO(data[:200_000]), 'clip.mp4'),
                               tail=(io.BytesIO(data[-200_000:]), 'tail'), compress='half').get_json()
        self.assertEqual((answer['info']['width'], answer['info']['height']), (640, 360))
        self.assertAlmostEqual(answer['bytes'], len(data) / 2, delta=2)
        again = self.estimate(info=json.dumps(answer['info']), compress='tenth').get_json()
        self.assertAlmostEqual(again['bytes'], len(data) / 10, delta=2)

    def test_a_saved_file_is_measured_where_it_is(self):
        saved = Path(app_local.DEFAULT_SAVE_DIR) / 'Instagram' / 'size test' / 'Reel by creator_Cabc.mp4'
        saved.parent.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, saved.parent)
        shutil.copyfile(self.video, saved)
        before = (saved.read_bytes(), saved.stat().st_mtime_ns)
        answer = self.estimate(source_path=str(saved), compress='half').get_json()
        self.assertRegex(answer['text'], r'^About [\d.]+ MB, \d+ × \d+\. The original is [\d.]+ MB, 640 × 360\.')
        self.assertEqual((answer['info']['width'], answer['info']['height']), (640, 360))
        self.assertAlmostEqual(answer['bytes'], len(before[0]) / 2, delta=2)
        self.assertEqual((saved.read_bytes(), saved.stat().st_mtime_ns), before)
        self.assertEqual(os.listdir(saved.parent), [saved.name])

    def test_only_saved_media_is_measured_where_it_is(self):
        notes = Path(app_local.DEFAULT_SAVE_DIR) / 'notes.txt'
        notes.write_text('fixture')
        self.addCleanup(notes.unlink)
        outside = Path(__file__).resolve().parents[1] / 'assets' / 'ui_downloader.png'
        self.assertTrue(outside.is_file())
        for path in (outside, notes, notes.with_name('gone.mp4'), notes.parent):
            with self.subTest(path=path):
                self.assertEqual(self.estimate(source_path=str(path)).status_code, 400)

    def test_nonsense_is_refused(self):
        self.assertEqual(self.estimate().status_code, 400)
        self.assertEqual(self.estimate(info='[]').status_code, 400)
        answer = self.estimate(size=3, head=(io.BytesIO(b'abc'), 'clip.mp4')).get_json()
        self.assertIn('cannot be told', answer['text'])


if __name__ == '__main__':
    unittest.main()
