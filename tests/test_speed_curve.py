"""Speed curves: the sums, which picture and which sound of a clip play when, and the clip in a real project."""
import tests._isolation  # Must precede application imports.
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import cv2
import imageio_ffmpeg
import numpy as np

import captions_live
import clip_copies
import clip_fixes
import speed_curve
from tests import test_clip_copies
from tests.test_clip_copies import light_at

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
EXAMPLES = json.loads((Path(__file__).parent / 'fixtures' / 'curve_examples.json').read_text(encoding='utf-8'))['examples']
CURVES = {'fast, slow, fast': [[0, 3], [0.4, 0.5], [0.6, 0.5], [1, 3]], 'slow, fast, slow': [[0, 0.5], [0.4, 3], [0.6, 3], [1, 0.5]], 'faster': [[0, 0.6], [1, 3]], 'slower': [[0, 3], [1, 0.5]],
          'flash in': [[0, 6], [0.3, 1], [1, 1]], 'flash out': [[0, 1], [0.7, 1], [1, 6]], 'as it is': [[0, 1], [1, 1]], 'from one end to the other': [[0, 0.1], [0.1, 8], [1, 1.5]]}


def run(args, folder, progress=None):
    subprocess.run([FFMPEG, '-nostdin', '-v', 'error', '-y', *args], cwd=folder, check=True)


def film(path, pictures, size, sound):
    writer = subprocess.Popen([FFMPEG, '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{size[0]}x{size[1]}', '-r', '30', '-i', '-', '-f', 'lavfi', '-i', sound, '-shortest',
                               '-c:v', 'libx264', '-crf', '10', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(path)], stdin=subprocess.PIPE)
    for picture in pictures:
        writer.stdin.write(picture.tobytes())
    writer.stdin.close()
    assert not writer.wait()


def pictures_of(path):
    video, found = cv2.VideoCapture(str(path)), []
    while (read := video.read())[0]:
        found.append(read[1])
    video.release()
    return found


def sound_of(path, rate=8000):
    raw = subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-ac', '1', '-ar', str(rate), '-f', 'f32le', '-'], capture_output=True, check=True).stdout
    return np.frombuffer(raw, '<f4')


class SumTests(unittest.TestCase):
    def test_the_same_sums_as_in_the_page(self):
        for one in EXAMPLES:
            self.assertAlmostEqual(speed_curve.takes(one['points'], one['long']), one['takes'], places=3)
            for time, second in one['plays']:
                self.assertAlmostEqual(float(speed_curve.plays(one['points'], one['long'], time)), second, delta=2e-3)

    def test_there_and_back(self):
        for name, points in CURVES.items():
            seconds = np.linspace(0, 7, 60)
            np.testing.assert_allclose(speed_curve.plays(points, 7, speed_curve.when(points, 7, seconds)), seconds, atol=1e-6, err_msg=name)

    def test_only_a_curve_that_can_be_played_is_taken(self):
        self.assertEqual(speed_curve.checked([[0, 1], [1, 2]]), [[0, 1], [1, 2]])
        for wrong in (None, 5, [], [[0, 1]], [[0, 1], [0.9, 1]], [[0.1, 1], [1, 1]], [[0, 0.05], [1, 1]], [[0, 1], [1, 9]], [[0, 1], [0.5, 1], [0.5, 1], [1, 1]], [[0, 1], [0.6, 1], [0.4, 1], [1, 1]],
                      [[0, 'x'], [1, 1]], [[0, float('nan')], [1, 1]], [[0, 1, 2], [1, 1]], [[part / 5, 1] for part in range(6)]):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                speed_curve.checked(wrong)


class FileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory()
        cls.addClassCleanup(held.cleanup)
        cls.folder = Path(held.name)

        def numbered():
            """Every picture says its number, in nine bars that are black or white."""
            for number in range(180):
                bars = np.array([235 if number >> bit & 1 else 20 for bit in range(9)], np.uint8)
                yield np.repeat(np.tile(np.repeat(bars, 32), (160, 1))[..., None], 3, 2)
        film(cls.folder / 'numbers.mp4', numbered(), (288, 160), "aevalsrc='if(lt(mod(t,.5),.05),.6*sin(2*PI*880*t),0)':d=6:s=44100")
        rng = np.random.default_rng(1)
        cls.thing = cv2.GaussianBlur(rng.integers(40, 220, (80, 80, 3), np.uint8), (0, 0), 3)
        grounds = [cv2.resize(rng.integers(0, 120, (9, 16, 3), np.uint8), (640, 360), interpolation=cv2.INTER_LINEAR), np.zeros((360, 640, 3), np.uint8)]
        grounds[1][:, 320:] = 230  # another shot, which looks quite different

        def moving():
            """Something goes 4 pixels to the right with every picture; after 2 seconds there is another shot."""
            for number in range(120):
                picture = grounds[number >= 60].copy()
                picture[140:220, 40 + 4 * number:120 + 4 * number] = cls.thing
                yield picture
        film(cls.folder / 'moves.mp4', moving(), (640, 360), 'sine=440:d=4:r=44100')

    def test_which_picture_and_which_beep_plays_when(self):
        begin, length = 1.0, 4.0
        for name, points in CURVES.items():
            with self.subTest(name):
                clip_copies.curve(self.folder, 'numbers.mp4', begin, length, points, 'made.mp4', True, run)
                takes = speed_curve.takes(points, length)
                seen = np.array([(picture[80, 16::32, 0] > 128) @ (1 << np.arange(9)) for picture in pictures_of(self.folder / 'made.mp4')])
                self.assertEqual(len(seen), int(np.ceil(takes * 30 - 1e-9)) + 2)
                whole = int(takes * 30)
                wanted = np.floor(begin * 30 + speed_curve.plays(points, length, (np.arange(whole) + 0.5) / 30) * 30 + 1e-6)
                self.assertLessEqual(np.abs(seen[:whole] - wanted).max(), 1)
                heard = np.flatnonzero(np.abs(sound_of(self.folder / 'made.mp4')) > 0.15) / 8000
                starts = heard[np.concatenate([[True], np.diff(heard) > 0.1])]
                beeps = np.arange(0, length, 0.5)
                speeds = speed_curve.speeds(points, length, beeps)
                expected = speed_curve.when(points, length, beeps[(speeds >= 0.5) & (speeds <= 2)])
                self.assertEqual(len(starts), len(expected), starts)
                self.assertLess(np.abs(starts - expected).max(), 0.05)
        self.assertEqual([path.name for path in self.folder.glob('.working_*')], [])

    def test_a_tone_keeps_its_pitch_and_does_not_crackle(self):
        clip_copies.curve(self.folder, 'moves.mp4', 0, 4, [[0, 0.6], [0.5, 1.9], [1, 0.7]], 'tone.mp4', True, run)
        heard = sound_of(self.folder / 'tone.mp4', 44100)[4000:-9000]
        power, pitch = np.abs(np.fft.rfft(heard * np.hanning(len(heard)))) ** 2, np.fft.rfftfreq(len(heard), 1 / 44100)
        self.assertGreater(power[(pitch > 430) & (pitch < 450)].sum() / power.sum(), 0.99)

    def places(self, name):
        found = []
        for picture in pictures_of(self.folder / name):
            fits = cv2.matchTemplate(picture, self.thing, cv2.TM_CCOEFF_NORMED)
            _, best, _, (x, y) = cv2.minMaxLoc(fits)
            around = fits[y, x - 1:x + 2] if 0 < x < fits.shape[1] - 1 else [0, 1, 0]
            found.append((x + (around[0] - around[2]) / 2 / (around[0] - 2 * around[1] + around[2]), best))
        return np.array(found)

    def test_smooth_slow_motion_has_pictures_in_between(self):
        points = [[0, 0.25], [0.5, 0.25], [0.6, 3], [1, 3]]
        whole = int(speed_curve.takes(points, 4) * 30)
        wanted = np.minimum(40 + 120 * speed_curve.plays(points, 4, np.arange(whole) / 30), 516)
        off = {}
        for smooth in (False, True):
            clip_copies.curve(self.folder, 'moves.mp4', 0, 4, points, 'slow.mp4', True, run, smooth=smooth)
            places = self.places('slow.mp4')[:whole]
            off[smooth] = np.abs(places[:, 0] - wanted)
            self.assertGreater(places[:, 1].min(), 0.4, 'no picture is a mix of two shots')
        self.assertLess(np.percentile(off[True], 90), 0.6)
        self.assertGreater(np.percentile(off[False], 90), 1.5, 'without it each picture stands still for a while')
        self.assertGreater(clip_fixes.slowed_estimate(self.folder / 'moves.mp4', 4, points), clip_fixes.slowed_estimate(self.folder / 'moves.mp4', 4, [[0, 1], [1, 2]]))


class RouteTests(unittest.TestCase):
    """In a project whose clip gets brighter for 5 seconds (tests/test_clip_copies.py)."""

    def setUp(self):
        self.help = test_clip_copies.ClipCopyTests('test_what_cannot_be_made_is_refused')
        self.help.setUp()
        self.addCleanup(self.help.doCleanups)
        self.addCleanup(self.help.tearDown)

    def make(self, points, asset='background', second=0, length=5, duration=None, **more):
        return dict(name='curved', duration=duration or round(speed_curve.takes(points, length), 3), make=dict(kind='curve', asset=asset, second=second, length=length, points=points, **more))

    def first(self):
        clip = self.help.project['studio']['settings']['sequence'][0]
        return clip, self.help.project['studio']['assets'][clip['asset']]

    def test_a_clip_gets_a_curve_and_another_one_from_its_first_pictures(self):
        points = CURVES['slower']
        self.assertLess(self.help.change([self.make(points)], background_volume=1, loop=False).status_code, 300)
        clip, asset = self.first()
        self.assertEqual((clip['speed'], asset['kind'], asset['made_of']), (1, 'video', dict(kind='curve', file='original.mp4', begin=0, length=5, points=points)))
        self.assertGreater(asset['length'], clip['duration'], 'its pictures last to its end')
        for time in (0.5, 2.0, 3.5):
            self.assertAlmostEqual(light_at(self.help.folder / asset['file'], time), light_at(self.help.folder / 'original.mp4', float(speed_curve.plays(points, 5, time))), delta=5)
        # A piece of it that was cut off gets a curve of its own.
        again = CURVES['faster']
        self.assertLess(self.help.change([self.make(again, clip['asset'], 1, 2)]).status_code, 300)
        made = self.first()[1]['made_of']
        first, last = speed_curve.plays(points, 5, [1, 3])
        self.assertEqual((made['file'], made['points']), ('original.mp4', again))
        self.assertAlmostEqual(made['begin'], float(first), places=3)
        self.assertAlmostEqual(made['length'], float(last - first), places=3)

    def test_a_copy_of_the_project_can_still_change_the_curve(self):
        self.help.change([self.make(CURVES['slower'])])
        copied = self.help.client.post(f'/api/captions/{self.help.pid}/duplicate', json=dict(revision=self.help.project['revision']))
        self.assertEqual(copied.status_code, 201, copied.json)
        self.assertTrue((self.help.folder.parent / copied.json['id'] / 'original.mp4').is_file())

    def test_how_long_a_smooth_one_takes(self):
        ask = lambda **sent: self.help.client.post(f'/api/captions/{self.help.pid}/curve', json=dict(asset='background', second=0, length=5, points=CURVES['slower'], smooth=True, **sent))
        self.assertGreater(ask().json['seconds'], 0)
        self.assertEqual(self.help.client.post(f'/api/captions/{self.help.pid}/curve', json=dict(asset='audio2', length=5, points=CURVES['slower'])).status_code, 400)

    def test_a_stretch_ends_where_the_file_ends(self):
        self.assertLess(self.help.change([self.make(CURVES['slower'], second=3, length=5)]).status_code, 300)
        made = self.first()[1]['made_of']
        self.assertAlmostEqual(made['begin'] + made['length'], 5, delta=0.1)
        self.assertLess(self.first()[0]['duration'], self.first()[1]['length'])

    def test_curves_that_were_put_aside_go_after_a_day(self):
        self.help.change([self.make(CURVES['slower'])])
        first, settings = self.first()[1]['file'], self.help.project['studio']['settings']
        (self.help.folder / first).touch()
        yesterday = time.time() - 2 * 86400
        os.utime(self.help.folder / first, (yesterday, yesterday))
        self.help.change([self.make(CURVES['faster'], self.first()[0]['asset'], 0, 3)])  # only now is it put aside, so undo can still have it
        second = self.first()[1]['file']
        self.assertTrue((self.help.folder / first).is_file())
        self.assertIn(first, self.help.project['spare_assets'])
        kept = sorted(path.name for path in self.help.folder.glob('*') if 'original' in path.name or path.name == second)
        os.utime(self.help.folder / first, (yesterday, yesterday))
        self.help.change(self.help.project['studio']['settings']['sequence'], volume=0.9)
        # The project as it was before the change is kept for "Go back", and the file with it.
        named = first in json.dumps(self.help.project.get('composition_backup'))
        self.assertEqual((self.help.folder / first).is_file(), named)
        self.assertEqual(first in self.help.project['spare_assets'], named)
        self.assertFalse(named, 'the backup is of the project before its first change')
        self.assertEqual(sorted(path.name for path in self.help.folder.glob('*') if 'original' in path.name or path.name == second), kept)
        self.assertEqual(settings['sequence'][0]['speed'], 1)

    def test_only_made_clips_that_nothing_names_are_tidied_away(self):
        folder, old = self.help.folder, time.time() - 99999
        names = {kind: f'asset_{number:032x}.mp4' for number, kind in enumerate(('curve', 'own', 'inside', 'backup', 'young', 'freeze'), 1)}
        for kind, name in names.items():
            (folder / name).write_bytes(b'x')
            if kind != 'young':
                os.utime(folder / name, (old, old))
        made = lambda file='original.mp4', kind='curve': dict(made_of=dict(kind=kind, file=file, begin=0, length=1))
        project = dict(spare_assets={names['curve']: dict(file=names['curve'], **made()), names['own']: dict(file=names['own']), names['inside']: dict(file=names['inside'], **made()),
                                     names['backup']: dict(file=names['backup'], **made()), names['young']: dict(file=names['young'], **made()), names['freeze']: dict(file=names['freeze'], **made(kind='freeze'))},
                       studio=dict(assets=dict(clip_a=dict(file='other.mp4', **made(names['inside'])))), composition_backup=dict(studio=dict(assets=dict(clip_b=dict(file=names['backup'])))))
        captions_live.forget_made(project, folder, time.time() - 86400)
        self.assertEqual([kind for kind, name in names.items() if not (folder / name).is_file()], ['curve'])
        self.assertEqual([kind for kind, name in names.items() if name not in project['spare_assets']], ['curve'])

    def test_what_cannot_be_made_is_refused_and_leaves_nothing(self):
        before = sorted(path.name for path in self.help.folder.iterdir())
        for wrong in (self.make(CURVES['slower'], 'nothing'), {**self.make(CURVES['slower']), 'linked': True}, self.make(CURVES['slower'], second=8), self.make(CURVES['slower'], length=5, duration=3) | {'make': dict(kind='curve', asset='background', second=0, length=5)},
                      dict(name='x', duration=1000, make=dict(kind='curve', asset='background', second=0, length=500, points=[[0, 1], [0.5, 9], [1, 1]]))):
            self.assertEqual(self.help.change([wrong]).status_code, 400)
        with patch('clip_copies._curved_sound', side_effect=ValueError('The sound of this clip could not be read.')):
            answer = self.help.client.post(f'/api/captions/{self.help.pid}/composition', data={'revision': self.help.project['revision'], 'settings': json.dumps({**self.help.project['studio']['settings'], 'sequence': [self.make(CURVES['slower'])]})})
            self.assertEqual(answer.status_code, 202)
            with self.assertRaises(AssertionError):
                self.help.wait(self.help.pid)
        self.assertEqual(sorted(path.name for path in self.help.folder.iterdir()), before)


if __name__ == '__main__':
    unittest.main()
