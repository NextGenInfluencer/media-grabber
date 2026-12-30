"""Better copies of a clip (clip_fixes.py): what they change, that they keep time, and that the export shows them."""
import tests._isolation  # Must precede application imports.
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

import cv2
import imageio_ffmpeg
import numpy as np

import clip_fixes
import composition_render
import creator_composition as model
import job_process as process

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
WIDTH, HEIGHT = 320, 240
EXAMPLES = json.loads((Path(__file__).parent / 'fixtures' / 'better_copy_examples.json').read_text(encoding='utf-8'))


def run_ffmpeg(args, folder, progress=None):
    result = process.run([FFMPEG, '-nostdin', '-y', *args], cwd=folder, capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.decode('utf-8', 'replace')[-600:])


def scenery(seed):
    """A picture with enough detail to see how it moves."""
    rng = np.random.default_rng(seed)
    big = cv2.resize(rng.integers(0, 255, (30, 40, 3), np.uint8), (640, 480), interpolation=cv2.INTER_CUBIC)
    return cv2.addWeighted(big, 0.7, cv2.resize(rng.integers(0, 255, (120, 160, 3), np.uint8), (640, 480)), 0.3, 0)


def seen_from(picture, across, down):
    return cv2.warpAffine(picture, np.float32([[1, 0, -across], [0, 1, -down]]), (WIDTH, HEIGHT), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


def write(path, pictures, rate=30, sound=False):
    noise = ['-f', 'lavfi', '-i', f'sine=440:duration={len(pictures) / rate}', '-c:a', 'aac'] if sound else []
    program = subprocess.Popen([FFMPEG, '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{WIDTH}x{HEIGHT}', '-r', str(rate), '-i', '-', *noise,
                                '-c:v', 'libx264', '-crf', '10', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', str(path)], stdin=subprocess.PIPE)
    program.communicate(b''.join(np.clip(picture, 0, 255).astype(np.uint8).tobytes() for picture in pictures))


def read(path):
    data = subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-f', 'rawvideo', '-pix_fmt', 'gray', '-'], capture_output=True, check=True).stdout
    return np.frombuffer(data, np.uint8).reshape(-1, HEIGHT, WIDTH).astype(np.float32)


def off(one, other, edge=30):
    return float(np.abs(one[:, edge:-edge, edge:-edge] - other[:, edge:-edge, edge:-edge]).mean())


class BetterCopyTests(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder, self.view = Path(held.name), scenery(3)

    def make(self, source, wanted, factor=1, begin=0, long=2, **more):
        copy = clip_fixes.make(self.folder, source, begin, long, wanted, factor, more.pop('has_audio', False), run_ffmpeg, **more)
        self.assertEqual(list(self.folder.glob('.working*')), [])
        return copy

    def test_a_shaky_clip_gets_steady(self):
        rng = np.random.default_rng(1)
        write(self.folder / 'shaky.mp4', [seen_from(self.view, 100 + index + rng.normal(0, 4), 80 + rng.normal(0, 4)) for index in range(60)])

        def jumps(name):
            moves = [cv2.phaseCorrelate(one[20:-20, 20:-20], two[20:-20, 20:-20], cv2.createHanningWindow((WIDTH - 40, HEIGHT - 40), cv2.CV_32F))[0]
                     for one, two in zip(read(self.folder / name), read(self.folder / name)[1:])]
            return float(np.abs(np.diff(np.array(moves), axis=0)).mean())

        copy = self.make('shaky.mp4', {'steady': 'normal'})
        self.assertLess(jumps(copy['file']), jumps('shaky.mp4') / 3)
        self.assertEqual(len(read(self.folder / copy['file'])), 60)

    def test_noise_and_flicker_go_away(self):
        rng = np.random.default_rng(2)
        clean = [seen_from(self.view, 60 + index, 60).astype(np.float32) * 0.6 for index in range(45)]
        write(self.folder / 'clean.mp4', clean)
        write(self.folder / 'noisy.mp4', [picture + rng.normal(0, 14, (HEIGHT, WIDTH, 1)) for picture in clean])
        write(self.folder / 'flicker.mp4', [picture * (1 + 0.12 * np.sin(index * 2.1)) for index, picture in enumerate(clean)])
        truth = read(self.folder / 'clean.mp4')
        for source, wanted, share in (('noisy.mp4', {'noise': 'strong'}, 0.7), ('flicker.mp4', {'flicker': True}, 0.5)):
            with self.subTest(source):
                copy = self.make(source, wanted, long=1.5)
                self.assertLess(off(read(self.folder / copy['file']), truth), off(read(self.folder / source), truth) * share)

    def test_slow_motion_gets_true_pictures_in_between(self):
        every = [seen_from(self.view, 60 + index * 2, 60 + 10 * np.sin(index / 9)) for index in range(80)]
        write(self.folder / 'truth.mp4', every, 60)
        write(self.folder / 'half.mp4', every[::2], 30)
        copy = self.make('half.mp4', {}, 2, long=1.33)
        truth, made = read(self.folder / 'truth.mp4'), read(self.folder / copy['file'])
        self.assertEqual((len(made), copy['smooth']), (80, 2))
        between = range(1, 77, 2)
        repeated = np.stack([truth[index - 1] for index in between])
        self.assertLess(off(made[between], truth[between]), off(repeated, truth[between]) / 4)

    def test_a_cut_stays_a_cut(self):
        other = scenery(9)
        pictures = [seen_from(self.view, 60 + index, 60) for index in range(30)] + [seen_from(other, 90, 60 + index) for index in range(30)]
        write(self.folder / 'cut.mp4', pictures)
        self.assertEqual(clip_fixes.cuts_in(self.folder / 'cut.mp4', 0, 60, 30.0), [30])
        truth = read(self.folder / 'cut.mp4')
        made = read(self.folder / self.make('cut.mp4', {}, 2)['file'])
        self.assertEqual(len(made), 120)
        self.assertLess(off(made[58:60], truth[[29, 29]]), 3)  # nothing is mixed out of two shots
        self.assertLess(off(made[60:61], truth[30:31]), 3)
        self.assertEqual(clip_fixes.shots([3, 30, 58], 60, 30.0), [(0, 30), (30, 30)])

    def test_it_covers_the_used_part_and_is_made_once(self):
        write(self.folder / 'long.mp4', [seen_from(self.view, 60 + index, 60) for index in range(180)], sound=True)
        seen = []
        copy = self.make('long.mp4', {'flicker': True}, begin=2.5, long=1, has_audio=True, progress=seen.append)
        self.assertEqual((copy['begin'], copy['length']), (1.5, 3.0))
        self.assertAlmostEqual(seen[-1], 3.0, places=1)
        self.assertLess(off(read(self.folder / copy['file']), read(self.folder / 'long.mp4')[45:135]), 3)  # the same pictures at the same moments
        self.assertIn('audio_kbps', clip_fixes.export_size.inspect(self.folder / copy['file']))
        stamp = (self.folder / copy['file']).stat().st_ctime_ns
        self.assertEqual(self.make('long.mp4', {'flicker': True}, begin=2.5, long=1, has_audio=True), copy)
        self.assertEqual((self.folder / copy['file']).stat().st_ctime_ns, stamp)
        clip_fixes.forget_unused({'clip': copy['file']}, self.folder, time.time() + 10)
        self.assertTrue((self.folder / copy['file']).is_file())
        clip_fixes.forget_unused({}, self.folder, time.time() + 10)
        self.assertFalse((self.folder / copy['file']).is_file())

    def test_stop_leaves_nothing_behind(self):
        write(self.folder / 'half.mp4', [seen_from(self.view, 60 + index, 60) for index in range(60)])
        asked = []

        def stop():
            asked.append(1)
            return len(asked) > 12

        with self.assertRaises(RuntimeError), process.cancellation_scope(stop):
            self.make('half.mp4', {}, 4)
        self.assertEqual([path.name for path in self.folder.iterdir()], ['half.mp4'])

    def test_how_many_pictures_and_how_long(self):
        self.assertEqual([clip_fixes.pictures_needed(rate, speed) for rate, speed in ((30, 0.5), (30, 1), (25, 0.5), (60, 0.5), (29.97, 0.5), (30, 0.25))], [2, 1, 3, 1, 2, 4])
        write(self.folder / 'a.mp4', [self.view[:HEIGHT, :WIDTH]] * 60)
        few, more = (clip_fixes.estimate(self.folder / 'a.mp4', 0, 2, wanted, factor) for wanted, factor in (({'flicker': True}, 1), ({'flicker': True, 'steady': 'normal'}, 2)))
        self.assertLess(few, more)


class BetterCopyInTheVideoTests(unittest.TestCase):
    def test_when_a_clip_shows_its_copy(self):
        for example in EXAMPLES:
            with self.subTest(example['why']):
                found = model.better_copy({**example['clip'], 'better': example['better']}, example['asset'], example.get('again', False))
                self.assertEqual(bool(found), example['shown'])

    def test_what_a_clip_may_say_about_its_copy(self):
        good = dict(file='better_0123456789abcdef.mp4', begin=1, length=3, steady='normal', flicker=True, smooth=2)
        self.assertEqual(model.checked_better({**good, 'other': 1}), good)
        for wrong in (dict(file='original.mp4'), dict(file='../better_0123456789abcdef.mp4'), dict(steady='a lot'), dict(length=0), dict(view='x.mp4'), dict(smooth=99)):
            with self.subTest(wrong), self.assertRaises(ValueError):
                model.checked_better({**good, **wrong})

    def test_the_export_reads_the_copy_and_keeps_the_sound(self):
        better = dict(file='better_0123456789abcdef.mp4', begin=1.0, length=4.0, steady='normal')
        assets = dict(audio=dict(file='original.mp4', kind='audio', duration=10, has_audio=True), background=dict(file='original.mp4', kind='video', length=10, has_audio=True))
        clips = [dict(asset='background', name='a', duration=2.0, speed=1.0, source_start=2.0, linked=True, better=better),
                 dict(asset='background', name='a', duration=2.0, speed=1.0, source_start=6.0, linked=True, better=better)]
        studio = model.schema(assets, model.validate({**model.DEFAULTS, 'end': 10, 'sequence': clips}, 10), {})
        self.assertEqual(studio['tracks'][0]['clips'][0]['better'], better)
        with tempfile.TemporaryDirectory() as folder:
            for name in ('original.mp4', better['file']):
                Path(folder, name).write_bytes(b'')
            plan = composition_render._plan(studio, Path(folder))
            self.assertEqual([(plan.assets[one['asset']]['file'], one['source_start']) for one in plan.segments], [(better['file'], 1.0), ('original.mp4', 6.0)])
            self.assertEqual([piece['source_start'] for piece in plan.pieces], [2.0, 6.0])
            Path(folder, better['file']).unlink()
            self.assertEqual({plan.assets[one['asset']]['file'] for one in composition_render._plan(studio, Path(folder)).segments}, {'original.mp4'})


if __name__ == '__main__':
    unittest.main()
