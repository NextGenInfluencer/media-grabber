"""Media Tools: cutting without encoding again, and joining several files into one."""
import tests._isolation  # Must precede application imports.
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import imageio_ffmpeg
from PIL import Image, ImageCms

import app_local
import export_size
import media_export
import media_join
import media_tools

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def ffmpeg(*args):
    subprocess.run([FFMPEG, '-y', *map(str, args)], check=True, capture_output=True)


def streams(path):
    """The checksum of the picture and of the sound, as they are stored."""
    return subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-map', '0', '-c', 'copy', '-f', 'streamhash', '-'], capture_output=True, text=True).stdout.split()


class Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name)
        cls.red, cls.blue, cls.photo, cls.song = (cls.folder / name for name in ('red.mp4', "blue it's.mp4", 'photo.png', 'song.mp3'))
        ffmpeg('-f', 'lavfi', '-i', 'color=red:s=640x360:r=30', '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=44100', '-t', '4', '-g', '60', '-c:v', 'libx264',
               '-pix_fmt', 'yuv420p', '-c:a', 'aac', cls.red)
        ffmpeg('-f', 'lavfi', '-i', 'color=blue:s=200x300:r=25', '-t', '2', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', cls.blue)
        Image.new('RGB', (300, 301), (0, 255, 0)).save(cls.photo)
        ffmpeg('-f', 'lavfi', '-i', 'sine=frequency=880', '-t', '2', cls.song)

    def setUp(self):
        self.work = self.folder / 'work'
        self.work.mkdir()
        self.addCleanup(shutil.rmtree, self.work)

    def colour_at(self, path, seconds, spot=(0.5, 0.5)):
        still = self.work / 'still.png'
        ffmpeg('-ss', seconds, '-i', path, '-frames:v', '1', still)
        with Image.open(still) as picture:
            pixel = picture.convert('RGB').getpixel((int(picture.width * spot[0]), int(picture.height * spot[1])))
        return max(range(3), key=lambda channel: pixel[channel]) if max(pixel) > 60 else 'black'


class CutTests(Files):
    def cut(self, path, **form):
        choices = media_tools.read_choices({'format': 'copy', **form})
        saved = media_tools.export_file(str(path), choices, str(self.folder), 'cut', str(self.work))
        return Path(saved), media_tools.early_start(str(path), saved, choices)

    def test_nothing_is_encoded_again(self):
        saved, note = self.cut(self.red)
        self.assertEqual((streams(saved), note), (streams(self.red), None))

    def test_the_start_is_the_full_picture_before_and_that_is_said(self):
        saved, note = self.cut(self.red, trimStart='3', trimEnd='3.5')
        self.assertAlmostEqual(export_size.inspect(saved)['seconds'], 1.5, delta=.15)     # there is a full picture every 2 seconds
        self.assertRegex(note, r'^It starts (0\.9|1\.0|1\.1) seconds before your start')
        saved, note = self.cut(self.red, trimStart='2', trimEnd='3')
        self.assertIsNone(note)
        self.assertAlmostEqual(export_size.inspect(saved)['seconds'], 1, delta=.2)

    def test_the_sound_can_go_and_a_song_is_cut_exactly(self):
        self.assertNotIn('audio_kbps', export_size.inspect(self.cut(self.red, mute='true')[0]))
        saved, note = self.cut(self.song, trimStart='1', mute='true')
        self.assertEqual((saved.suffix, note), ('.mp3', None))
        self.assertAlmostEqual(export_size.inspect(saved)['seconds'], 1, delta=.1)

    def test_a_picture_has_nothing_to_cut(self):
        with self.assertRaises(media_tools.ChoiceError):
            self.cut(self.photo)
        self.assertEqual(media_tools.read_choices({'format': 'copy'}, 2).for_kind({'picture': True, 'width': 5}).format, 'png')

    def test_the_expected_size(self):
        info = export_size.inspect(self.red)
        wanted = export_size.plan(info, 'copy', 'half', start=0, end=2)
        self.assertAlmostEqual(wanted['bytes'], info['size'] / 2, delta=info['size'] * .02)
        self.assertFalse(wanted['selectable'])
        self.assertLess(export_size.plan(info, 'copy', 'none', mute=True)['bytes'], info['size'])
        self.assertIn('640 × 360', export_size.describe(info, wanted, 'copy'))


class JoinTests(Files):
    def join(self, *paths, **form):
        said = []
        choices = media_tools.read_choices(form, len(paths))
        saved = media_join.join([(path.name, str(path)) for path in paths], choices, str(self.folder), 'made', str(self.work), said.append)
        self.assertEqual([path.name for path in self.work.glob('part*')], [])
        return Path(saved), export_size.inspect(saved), said

    def test_videos_and_a_picture_in_their_order(self):
        for output_format in ('mp4', 'mp4_hevc', 'webm', 'mov_prores'):
            with self.subTest(output_format):
                saved, info, said = self.join(self.red, self.blue, self.photo, format=output_format)
                self.assertEqual((info['width'], info['height']), (640, 360))
                self.assertAlmostEqual(info['fps'], 30, delta=.05)
                self.assertAlmostEqual(info['seconds'], 9, delta=.1)
                self.assertEqual([self.colour_at(saved, second) for second in (.2, 3.8, 4.2, 5.8, 6.2, 8.8)], [0, 0, 2, 2, 1, 1])
                self.assertEqual(self.colour_at(saved, 5, (.1, .5)), 'black', 'bars, and not stretched')
                self.assertTrue(said[-1].startswith('[3/3] '))

    def test_every_kind_of_picture(self):
        for name in ('photo.jpg', 'photo.webp', 'photo.avif'):
            picture = self.folder / name
            with Image.open(self.photo) as photo:
                photo.save(picture)
            with self.subTest(name):
                saved, info, _ = self.join(picture, self.blue, format='mp4')
                self.assertAlmostEqual(info['seconds'], 5, delta=.1)
                self.assertEqual([self.colour_at(saved, second) for second in (.1, 2.8, 3.2)], [1, 1, 2])

    def test_a_photo_of_a_phone_is_one_picture(self):
        """It lies in the file as tiles, and on its side: red is at the bottom left when it stands, and green at the top right."""
        photo = Path(__file__).resolve().parent / 'fixtures' / 'tiles.heic'
        info = export_size.inspect(photo)
        self.assertEqual((info['width'], info['height'], info['picture']), (640, 1024, True))
        self.assertGreater(export_size.sample(photo, info, 'jpg'), 1000)
        for form, size in (({'format': 'jpg'}, (640, 1024)), ({'format': 'png', 'turn': '90'}, (1024, 640))):
            with self.subTest(form), Image.open(media_tools.export_file(str(photo), media_tools.read_choices(form), str(self.folder), 'photo', str(self.work))) as made:
                self.assertEqual(made.size, size)
        saved, info, _ = self.join(photo, self.blue, format='mp4')
        self.assertEqual((info['width'], info['height']), (640, 1024))
        self.assertEqual([self.colour_at(saved, 1, spot) for spot in ((.05, .95), (.95, .05))], [0, 1], 'all of it, and not one tile')

    def test_a_photo_of_a_phone_keeps_its_colours(self):
        """Its colours are Display P3. Seen as normal ones without a conversion they would be paler."""
        photo = Path(__file__).resolve().parent / 'fixtures' / 'tiles.heic'
        profile = export_size.colour_profile(photo)
        stored = self.work / 'stored.png'
        ffmpeg('-i', photo, '-frames:v', '1', stored)
        with Image.open(stored) as opened:
            raw = opened.convert('RGB')
        wanted = ImageCms.profileToProfile(raw, ImageCms.ImageCmsProfile(io.BytesIO(profile)), ImageCms.createProfile('sRGB'), renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC)
        spots = [(20, 300), (20, 700), (620, 512), (330, 30)]
        moved = max(abs(a - b) for spot in spots for a, b in zip(raw.getpixel(spot), wanted.getpixel(spot)))
        self.assertGreater(moved, 10, 'the two differ enough to tell')
        for output_format in ('png', 'jpg', 'webp', 'mp4'):
            with self.subTest(output_format):
                made = self.join(photo, self.blue, format='mp4')[0] if output_format == 'mp4' else \
                    media_tools.export_file(str(photo), media_tools.read_choices({'format': output_format}), str(self.folder), 'photo', str(self.work))
                if output_format == 'mp4':
                    ffmpeg('-ss', 1, '-i', made, '-frames:v', '1', '-vf', 'scale=in_color_matrix=bt709', self.work / 'seen.png')
                    made = self.work / 'seen.png'
                with Image.open(made) as opened:
                    self.assertNotIn('icc_profile', opened.info)
                    seen = opened.convert('RGB')
                off = max(abs(a - b) for spot in spots for a, b in zip(seen.getpixel(spot), wanted.getpixel(spot)))
                self.assertLessEqual(off, 6)
        broken = self.folder / 'broken.heic'
        broken.write_bytes(photo.read_bytes().replace(b'rXYZ', b'xxxx'))
        self.assertNotEqual(export_size.one_picture(str(broken), export_size.inspect(broken), str(self.work)), str(broken), 'a damaged profile is no reason to refuse it')

    def test_the_sound_stays_with_its_file(self):
        saved, info, _ = self.join(self.blue, self.red, format='mp4')
        self.assertEqual((info['width'], info['height']), (200, 300))
        for start, quiet in ((.2, True), (2.3, False), (5.5, False)):
            text = subprocess.run([FFMPEG, '-ss', str(start), '-t', '0.4', '-i', str(saved), '-af', 'volumedetect', '-vn', '-f', 'null', '-'], capture_output=True, text=True).stderr
            self.assertEqual(float(re.search(r'max_volume: (-?[\d.]+)', text)[1]) < -60, quiet, start)
        self.assertNotIn('audio_kbps', self.join(self.red, self.red, format='mp4', mute='true')[1])

    def test_the_same_choices_for_each(self):
        saved, info, _ = self.join(self.red, self.blue, format='mp4', resize='crop_1_1', pixels='480', compress='half')
        self.assertEqual((info['width'], info['height']), (480, 480))
        self.assertEqual(self.colour_at(saved, 5, (.05, .5)), 2, 'both are square, so there are no bars')

    def test_songs(self):
        saved, info, _ = self.join(self.song, self.red, format='mp3')
        self.assertEqual(saved.suffix, '.mp3')
        self.assertAlmostEqual(info['seconds'], 6, delta=.15)

    def test_what_cannot_be_joined(self):
        for paths, form, words in (((self.red, self.song), {'format': 'mp4'}, 'has no picture'), ((self.red, self.blue), {'format': 'mp3'}, 'has no sound'),
                                   ((self.red, self.red), {'format': 'gif'}, 'choose a video'), ((self.red, self.red), {'format': 'copy'}, 'choose a video'),
                                   ((self.red, self.red), {'format': 'mp4', 'burn_subtitles': 'true'}, 'Join the files first')):
            with self.subTest(words), self.assertRaisesRegex(media_tools.ChoiceError, words):
                self.join(*paths, **form)

    def test_all_parts_come_from_one_encoder(self):
        made, real = [], media_join._part

        def part(number, total, path, info, choices, look, encoder, *rest):
            made.append((number, encoder.processor_only))
            result = real(number, total, path, info, choices, look, encoder, *rest)
            encoder.processor_only = encoder.processor_only or number == 2      # the card refuses the second one
            return result
        with patch.object(media_join, '_part', side_effect=part), patch.object(media_export.hwaccel, 'get_bitrate_encoder_args', return_value=['-c:v', 'libx264', '-b:v', '500k']):
            saved, info, _ = self.join(self.red, self.blue, format='mp4')
        self.assertEqual(made, [(1, False), (2, False), (1, True), (2, True)])
        self.assertAlmostEqual(info['seconds'], 6, delta=.1)

    def test_through_the_page(self):
        client = app_local.app.test_client()
        client.get('/')
        with client.session_transaction() as session:
            headers = {'X-Media-Token': session['api_token']}
        home = Path(app_local.DEFAULT_SAVE_DIR) / 'Other' / 'join test'
        home.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, home)
        saved = [shutil.copy(path, home) for path in (self.red, self.blue)]

        def post(**form):
            answer = client.post('/api/convert', data={'source_path': saved, 'join': 'true', **form}, headers=headers, buffered=True)
            return [json.loads(line[6:]) for line in answer.data.decode().splitlines() if line.startswith('data: ')][-1]
        done = post(format='mp4')
        self.assertEqual((done['saved_count'], done['failed'], Path(done['file_path']).name), (1, [], 'red (joined).mp4'))
        with patch('traceback.print_exc'):
            self.assertIn('choose a video', post(format='gif')['error'])


if __name__ == '__main__':
    unittest.main()
