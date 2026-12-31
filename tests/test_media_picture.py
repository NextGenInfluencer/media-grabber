"""Media Tools: turning, mirroring, the crop box, an exact resolution, the sound, and the formats added with them."""
import tests._isolation  # Must precede application imports.
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import imageio_ffmpeg
from PIL import Image

import app_local
import export_size
import media_tools

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
RED, GREEN, BLUE, WHITE = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)
VIDEO = {'size': 20_000_000, 'picture': False, 'seconds': 20.0, 'codec': 'h264', 'width': 1920, 'height': 1080, 'fps': 30.0, 'audio_kbps': 128}
PHOTO = {'size': 900_000, 'picture': True, 'codec': 'mjpeg', 'width': 3000, 'height': 2000, 'fps': 25.0, 'jpg': 1_000_000, 'webp': 500_000}


def probe(path):
    return subprocess.run([FFMPEG, '-hide_banner', '-i', str(path)], capture_output=True).stderr.decode('utf-8', 'replace')


def loudness(path):
    text = subprocess.run([FFMPEG, '-hide_banner', '-i', str(path), '-af', 'volumedetect', '-vn', '-f', 'null', '-'], capture_output=True).stderr.decode()
    return tuple(float(re.search(rf'{name}_volume: (-?[\d.]+) dB', text)[1]) for name in ('mean', 'max'))


class PlanTests(unittest.TestCase):
    def size(self, info=VIDEO, output_format='mp4', choice='none', **options):
        wanted = export_size.plan(info, output_format, choice, **options)
        return wanted['width'], wanted['height']

    def test_a_resolution_fits_any_shape(self):
        for size, wide, high in (('2160', 3840, 2160), ('1080', 1920, 1080), ('720', 1280, 720), ('480', 854, 480)):
            self.assertEqual(self.size(size=size), (wide, high))
            self.assertEqual(self.size(size=size, turn=90), (high, wide))
            self.assertEqual(self.size(size=size, resize='crop_1_1'), (high, high))
        self.assertEqual(self.size(size='720', resize='crop_9_16'), (720, 1280), 'not enlarged to 1080 × 1920 first')
        self.assertEqual(self.size(VIDEO | {'height': 804}, size='1080'), (1920, 804))

    def test_someones_own_size(self):
        self.assertEqual(self.size(size=(1000, 0)), (1000, 562))
        self.assertEqual(self.size(size=(0, 540)), (960, 540))
        self.assertEqual(self.size(size=(1081, 1351)), (1080, 1350), 'a video has even sides')
        self.assertEqual(self.size(PHOTO, 'jpg', size=(1081, 1351)), (1081, 1351))

    def test_a_smaller_picture_needs_less_and_keeps_its_resolution(self):
        full, small = (export_size.plan(VIDEO, 'mp4', 'none', size=size) for size in (None, '480'))
        self.assertLess(small['bytes'], full['bytes'] / 2)
        tenth = export_size.plan(VIDEO, 'mp4', 'tenth', size='1080')
        self.assertEqual((tenth['scale'], tenth['width']), (1, 1920))
        self.assertLess(export_size.plan(VIDEO, 'mp4', 'tenth')['width'], 1920)

    def test_what_is_said(self):
        say = lambda info, output_format, choice='none', **options: export_size.describe(info, export_size.plan(info, output_format, choice, **options), output_format)
        self.assertIn("It is enlarged, so it doesn't get sharper.", say(VIDEO, 'mp4', size='2160'))
        self.assertNotIn('enlarged', say(VIDEO, 'mp4', size='720'))
        self.assertIn("can't be chosen too", say(PHOTO, 'jpg', 'half', size='720'))
        self.assertFalse(export_size.plan(PHOTO, 'webp', 'half', size='720')['selectable'])
        self.assertIn('Roughly 220 KB', say(PHOTO, 'webp', 'quarter'))
        self.assertIn('first picture', say(VIDEO, 'webp'))
        self.assertIn('cannot be told', say(VIDEO, 'flac'))
        self.assertIn('About 625 KB', say(VIDEO, 'm4a'))

    def test_upscale_decides_the_size(self):
        self.assertEqual(self.size(PHOTO, 'png', larger=2, size='480'), (6000, 4000))
        self.assertIsNone(media_tools.read_choices({'format': 'png', 'upscale': '2x', 'pixels': '480'}).size)


class ChoiceTests(unittest.TestCase):
    def test_nonsense_is_refused(self):
        for form in ({'turn': '45'}, {'turn': 'x'}, {'pixels': '999'}, {'pixels': 'own', 'width': '5'}, {'pixels': 'own', 'height': '9000'},
                     {'pixels': 'own', 'width': '10.5'}, {'crop_box': '0,0,1'}, {'crop_box': '0.5,0,0.6,1'}, {'crop_box': '0,0,nan,1'},
                     {'crop_box': '0,0,0,0'}, {'volume': '900'}, {'volume': 'loud'}):
            with self.subTest(form), self.assertRaises(media_tools.ChoiceError):
                media_tools.read_choices(form)

    def test_what_is_read(self):
        form = {'turn': '270', 'mirror': 'true', 'resize': 'crop_free', 'crop_box': '0.1,0.2,0.3,0.4', 'pixels': 'own', 'width': '640', 'height': ''}
        choices = media_tools.read_choices(form)
        self.assertEqual((choices.turn, choices.mirror, choices.box, choices.size), (270, True, (0.1, 0.2, 0.3, 0.4), (640, 0)))
        self.assertIsNone(media_tools.read_choices(form, 2).box, 'a place in one picture says nothing about the next one')
        self.assertIsNone(media_tools.read_choices(form | {'resize': 'pad_9_16'}).box)
        self.assertIsNone(media_tools.read_choices({'pixels': 'own'}).size)

    def test_the_page_offers_what_the_app_knows(self):
        page = (Path(__file__).resolve().parents[1] / 'templates' / 'index.html').read_text(encoding='utf-8')
        values = lambda name: re.findall(r'<option value="(\w+)"', re.search(rf'<select id="{name}".*?</select>', page, re.S)[0])
        self.assertEqual(set(media_tools.EXTENSIONS) - set(values('convFormat')), {'avi'})
        self.assertEqual(set(values('convPixels')), {'none', 'own', *export_size.SIZES})
        self.assertLessEqual(set(values('convResize')), {'none', 'crop_free', *media_tools.SHAPES})


class ExportTests(unittest.TestCase):
    """The picture has four colours: red and green above, blue and white below."""

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name)
        picture = Image.new('RGB', (640, 360), RED)
        for colour, place in ((GREEN, (320, 0, 640, 180)), (BLUE, (0, 180, 320, 360)), (WHITE, (320, 180, 640, 360))):
            picture.paste(colour, place)
        cls.picture, cls.video = cls.folder / 'four.png', cls.folder / 'four.mp4'
        picture.save(cls.picture)
        subprocess.run([FFMPEG, '-y', '-loop', '1', '-i', str(cls.picture), '-f', 'lavfi', '-i', 'sine=frequency=440', '-t', '1', '-r', '24',
                        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(cls.video)], check=True, capture_output=True)

    def export(self, source, **form):
        choices = media_tools.read_choices(form)
        work = self.folder / 'work'
        work.mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        return Path(media_tools.export_file(str(source), choices, str(self.folder), 'made', str(work)))

    def colours(self, path):
        """Which colour is in each corner, from the top left to the bottom right, and the size."""
        if path.suffix not in {'.png', '.jpg', '.webp'}:
            still = path.with_suffix('.still.png')
            subprocess.run([FFMPEG, '-y', '-i', str(path), '-frames:v', '1', str(still)], check=True, capture_output=True)
            path = still
        with Image.open(path) as opened:
            picture = opened.convert('RGB')
        width, height = picture.size
        nearest = lambda point: min((RED, GREEN, BLUE, WHITE), key=lambda colour: sum(abs(a - b) for a, b in zip(colour, picture.getpixel(point))))
        return [nearest((x, y)) for y in (height // 8, height * 7 // 8) for x in (width // 8, width * 7 // 8)], picture.size

    def test_turn_and_mirror(self):
        for turn, mirror, wanted, size in (('90', '', [BLUE, RED, WHITE, GREEN], (360, 640)), ('180', '', [WHITE, BLUE, GREEN, RED], (640, 360)),
                                           ('270', '', [GREEN, WHITE, RED, BLUE], (360, 640)), ('0', 'true', [GREEN, RED, WHITE, BLUE], (640, 360)),
                                           ('90', 'true', [RED, BLUE, GREEN, WHITE], (360, 640))):
            for source, output_format in ((self.picture, 'png'), (self.video, 'mp4')):
                with self.subTest(turn=turn, mirror=mirror, output_format=output_format):
                    self.assertEqual(self.colours(self.export(source, format=output_format, turn=turn, mirror=mirror)), (wanted, size))

    def test_the_box_is_what_stays(self):
        for source, output_format in ((self.picture, 'webp'), (self.video, 'mp4'), (self.video, 'gif')):
            with self.subTest(output_format):
                made = self.export(source, format=output_format, resize='crop_free', crop_box='0.5,0,0.5,0.5')
                self.assertEqual(self.colours(made), ([GREEN] * 4, (320, 180)))
        turned = self.export(self.picture, format='png', turn='90', resize='crop_1_1', crop_box='0,0.5,0.5,0.28125')
        self.assertEqual(self.colours(turned), ([WHITE] * 4, (180, 180)), 'the box is on the picture as it is turned')
        moved = self.export(self.video, format='mp4', resize='crop_9_16', crop_box='0,0,0.31641,1')
        self.assertEqual(self.colours(moved), ([RED, RED, BLUE, BLUE], (1080, 1920)))

    def test_an_exact_size(self):
        self.assertEqual(self.colours(self.export(self.video, format='mp4', pixels='480'))[1], (854, 480))
        self.assertEqual(self.colours(self.export(self.video, format='gif', pixels='own', height='90', compress='half'))[1], (160, 90))
        both, size = self.colours(self.export(self.picture, format='jpg', pixels='own', width='301', height='301'))
        self.assertEqual((both, size), ([RED, GREEN, BLUE, WHITE], (301, 301)), 'cut at the sides, and not squeezed')

    def test_every_new_format_opens(self):
        for output_format, wanted in (('mov', 'Video: h264'), ('webm', 'Video: vp9'), ('m4a', 'Audio: aac'), ('flac', 'Audio: flac')):
            made = self.export(self.video, format=output_format)
            self.assertEqual((made.suffix, wanted in probe(made)), (f'.{output_format}', True), probe(made))
        self.assertIn('Audio: opus', probe(self.export(self.video, format='webm')))
        self.assertIn('s16', probe(self.export(self.video, format='flac')))

    def test_a_see_through_picture_stays_so_in_webp(self):
        clear = self.folder / 'clear.png'
        Image.new('RGBA', (64, 64), (255, 0, 0, 0)).save(clear)
        with Image.open(self.export(clear, format='webp')) as made:
            self.assertEqual(made.convert('RGBA').getpixel((9, 9))[3], 0)

    def test_the_sound_goes_or_gets_louder(self):
        for output_format in ('mp4', 'webm', 'mov_prores'):
            self.assertNotIn('Audio:', probe(self.export(self.video, format=output_format, mute='true')))
        self.assertIn('Audio:', probe(self.export(self.video, format='mp3', mute='true')), 'a sound file without sound is no use')
        usual = loudness(self.export(self.video, format='wav'))[0]
        self.assertAlmostEqual(loudness(self.export(self.video, format='wav', volume='50'))[0], usual - 6, delta=.5)
        louder, peak = loudness(self.export(self.video, format='wav', volume='300'))
        self.assertAlmostEqual(louder, usual + 9.5, delta=.7)
        loud = self.folder / 'loud.wav'
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'sine=frequency=440', '-af', 'volume=7.5', '-t', '1', str(loud)], check=True, capture_output=True)
        self.assertLess(loudness(self.export(loud, format='wav', volume='300'))[1], 0, 'the peaks are held')

    def test_a_face_is_followed_in_the_turned_video(self):
        standing = self.folder / 'standing.mp4'
        subprocess.run([FFMPEG, '-y', '-i', str(self.video), '-vf', 'transpose=clock', '-an', str(standing)], check=True, capture_output=True)
        made = self.export(standing, format='mp4', autocrop='true', turn='270', tracking_mode='largest')
        self.assertEqual(self.colours(made)[1], (1080, 1920), 'it lies on its side after turning, so there is something to cut off')

    def test_a_graphics_card_can_write_the_video_that_faces_are_looked_for_in(self):
        deep = self.folder / 'deep.mp4'
        subprocess.run([FFMPEG, '-y', '-i', str(self.video), '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p10le', str(deep)], check=True, capture_output=True)
        for form in ({'trimStart': '0.2'}, {'turn': '180'}):
            looked_at = []
            with self.subTest(form), patch.object(media_tools, 'face_follow_filter', side_effect=lambda path, *_: looked_at.append(export_size.inspect(path))):
                self.export(deep, format='mp4', autocrop='true', **form)
            self.assertEqual(looked_at[0]['pixels'], 'yuv420p', 'they refuse 10 bits')

    def test_the_library_shows_every_sound_format(self):
        self.assertLessEqual({f'.{name}' for name in media_tools.SOUND_FORMATS}, app_local.GALLERY_EXTENSIONS)


if __name__ == '__main__':
    unittest.main()
