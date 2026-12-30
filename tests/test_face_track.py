"""Following a face or a point (face_track.py), and layers that follow (caption_layers.py, composition_render.py, clip_follow.py)."""
import tests._isolation  # Must precede application imports.
import json
from pathlib import Path
import re
import tempfile
import unittest

import cv2
import numpy as np

import caption_layers
import composition_render
import face_track

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = json.loads((ROOT / 'tests' / 'fixtures' / 'follow_examples.json').read_text(encoding='utf-8'))
W, H = 540, 960


def ground(seed=5):
    rng = np.random.default_rng(seed)
    big = cv2.resize(rng.integers(60, 200, (40, 30, 3), np.uint8), (W, H), interpolation=cv2.INTER_CUBIC)
    return cv2.addWeighted(big, 0.6, cv2.resize(rng.integers(0, 255, (240, 135, 3), np.uint8), (W, H)), 0.4, 0)


class PointTests(unittest.TestCase):
    """A thing that is no face: a patch with a pattern of its own."""

    def setUp(self):
        self.back = ground()
        rng = np.random.default_rng(8)
        self.patch = cv2.resize(rng.integers(0, 255, (14, 14, 3), np.uint8), (150, 150), interpolation=cv2.INTER_NEAREST)

    def scene(self, count, place, extra=lambda picture, number: picture):
        for number in range(count):
            picture, (x, y) = self.back.copy(), place(number)
            picture[y - 75:y + 75, x - 75:x + 75] = self.patch
            yield extra(picture, number)

    def test_a_point_is_followed_both_ways_from_where_it_was_picked(self):
        def place(number):
            return 150 + number * 3, 400 + round(40 * np.sin(number / 8))
        track = face_track.find(self.scene(60, place), (W, H), 30, [(1.0, place(30)[0] / W, place(30)[1] / H)])
        self.assertEqual((track['kind'], len(track['x']), track['cuts']), ('point', 60, []))
        off = [np.hypot(track['x'][at] / 100 * W - place(at)[0], track['y'][at] / 100 * H - place(at)[1]) for at in range(60)]
        self.assertLess(max(off), 8)
        self.assertLess(np.mean(off), 3)

    def test_it_holds_the_place_and_says_so_when_the_thing_is_hidden(self):
        def curtain(picture, number):
            if 25 <= number < 45:
                picture[330:510, 180:360] = 30
            return picture
        track = face_track.find(self.scene(60, lambda number: (270, 420), curtain), (W, H), 30, [(0.3, 0.5, 420 / H)])
        self.assertTrue(track['unsure'])
        self.assertLess(track['unsure'][0][0], 1.1)
        self.assertTrue(all(abs(value - 50) < 4 for value in track['x']))
        self.assertTrue(all(size > 0 for size in track['size']))  # never uncovered

    def test_a_cut_ends_it_until_somebody_shows_where_it_is(self):
        other = ground(77)[:, ::-1]

        def scene():
            for number, picture in enumerate(self.scene(60, lambda number: (200, 300))):
                if number >= 30:
                    picture = other.copy()
                    picture[600:750, 300:450] = self.patch
                yield picture
        track = face_track.find(scene(), (W, H), 30, [(0.5, 200 / W, 300 / H)])
        self.assertEqual(track['cuts'], [30])
        self.assertTrue(all(track['size'][:30]) and not any(track['size'][30:]))
        track = face_track.find(scene(), (W, H), 30, [(0.5, 200 / W, 300 / H), (1.5, 375 / W, 675 / H)])
        self.assertTrue(all(track['size']))
        self.assertLess(abs(track['x'][45] / 100 * W - 375), 5)


class ChainTests(unittest.TestCase):
    def test_two_faces_that_pass_each_other_keep_their_chains(self):
        def face(x):
            return face_track.Face(x, 400, 100, 0, 0.9, None)
        found = [[face(100 + 4 * number), face(500 - 4 * number)] for number in range(40)]
        for number in range(40, 60):
            found.append([face(500 - 4 * number)])  # the other one is hidden behind this one
        names = face_track.chains(found, [])
        self.assertEqual({one[0] for one in names[:40]}, {0})
        self.assertEqual({one[-1] for one in names}, {1})
        self.assertNotEqual(face_track.chains(found, [20])[20][0], 0)  # nothing goes on over a cut


class CorrectionTests(unittest.TestCase):
    def track(self):
        return dict(kind='face', rate=30, shape=0.5625, x=[50.0] * 90, y=[40.0] * 90, size=[10.0] * 90, turn=[0.0] * 90, cuts=[60], unsure=[[1.0, 1.5], [2.5, 3.0]])

    def test_only_the_unsure_stretch_is_put_right(self):
        done = face_track.corrected(self.track(), 1.2, dict(x=60, y=40, size=12))
        self.assertEqual((done['x'][36], done['size'][36]), (60, 12))
        self.assertEqual((done['x'][29], done['x'][46]), (50, 50))
        self.assertGreater(done['x'][40], 50)
        self.assertEqual(done['unsure'], [[2.5, 3.0]])

    def test_it_holds_to_the_end_of_a_shot(self):
        done = face_track.corrected(self.track(), 2.7, dict(x=60, y=40, size=10))
        self.assertEqual((done['x'][89], done['x'][81]), (60, 60))
        self.assertEqual(done['x'][59], 50)

    def test_two_corrections_in_one_stretch(self):
        track = {**self.track(), 'unsure': [[0.0, 2.0]]}
        once = face_track.corrected(track, 0.5, dict(x=60, y=40, size=10))
        twice = face_track.corrected(once, 1.5, dict(x=70, y=40, size=10))
        self.assertEqual((twice['x'][15], twice['x'][45]), (60, 70))

    def test_a_look_that_finds_it_right_only_clears_the_mark(self):
        done = face_track.corrected(self.track(), 1.2)
        self.assertEqual((done['x'], done['unsure']), ([50.0] * 90, [[2.5, 3.0]]))


class FollowingLayerTests(unittest.TestCase):
    def layer(self, example):
        return caption_layers.filled({'kind': 'image', **example['layer'], 'id': 'ly_follow1', 'media': 'm', 'name': 'a', 'path': example['track']})

    def test_where_it_is_as_in_the_preview(self):
        for example in EXAMPLES:
            for time, place in example['at']:
                with self.subTest(example['why'], time=time):
                    found = caption_layers.followed(self.layer(example), time)
                    if place is None:
                        self.assertIsNone(found)
                    else:
                        self.assertEqual([round(found[key], 3) for key in ('x', 'y', 'width', 'rotation')], place)

    def test_the_export_goes_the_same_way(self):
        rng = np.random.default_rng(1)
        track = dict(kind='face', rate=30, shape=0.5625, cuts=[70], unsure=[], turn=[0.0] * 150, x=(50 + np.cumsum(rng.normal(0, 0.8, 150))).round(2).tolist(),
                     y=(40 + 10 * np.sin(np.arange(150) / 9)).round(2).tolist(), size=[12.0] * 100 + [0.0] * 20 + [14.0] * 30)
        layer = caption_layers.filled(dict(id='ly_follow1', kind='image', media='m', name='a', start=1.0, duration=4.0, path=track,
                                           follow=dict(track='track_0123456789ab.json', since=0.0, across=0.2, down=-0.5, size=1.5, turns=False, picks=[])))
        motion = composition_render.Motion(layer, dict(kind='image', width=100, height=100), 1080, 1920)

        def value(sums, time):
            sums = sums.replace('t', repr(time)) if 'lt(' not in sums else re.sub(r'\bt\b', repr(time), sums)
            return eval(sums, {'lt': lambda a, b: a < b, 'max': max, 'pow': pow}, {'if': None}) if 'if(' not in sums else eval(sums.replace('if(', 'pick('), {'lt': lambda a, b: a < b, 'pick': lambda test, yes, no: yes if test else no, 'max': max, 'pow': pow})
        for number in range(30, 149):
            place = caption_layers.followed(layer, number / 30)
            if place:
                self.assertAlmostEqual(value(motion.centre('x', 't'), number / 30 - 1), place['x'] * 10.8, delta=1.2, msg=number)
                self.assertAlmostEqual(value(motion.centre('y', 't'), number / 30 - 1), place['y'] * 19.2, delta=1.6, msg=number)
        self.assertEqual(len(motion.followed.gone), 1)
        first, last = motion.followed.gone[0]
        self.assertTrue(99 / 30 < first <= 100 / 30 and 119 / 30 < last <= 120 / 30)

    def test_what_is_saved_is_checked(self):
        good = dict(track='track_0123456789ab.json', since=1, across=0.5, down=0, size=1.35, turns=True, picks=[[1, 50, 50]], more='x')
        base = dict(id='ly_follow1', kind='blur', media=None, name='Hidden face', start=0, duration=2)
        clean = caption_layers.validate([{**base, 'follow': good}], {}, 10)[0]
        self.assertEqual(clean['follow'], {key: value for key, value in good.items() if key != 'more'})
        self.assertNotIn('follow', caption_layers.validate([base], {}, 10)[0])
        for wrong in (dict(track='../project.json'), dict(size=0), dict(picks=[[1, 2]]), dict(across='a')):
            with self.subTest(wrong), self.assertRaises(ValueError):
                caption_layers.validate([{**base, 'follow': {**good, **wrong}}], {}, 10)
        with tempfile.TemporaryDirectory() as folder:
            self.assertNotIn('follow', caption_layers.with_track(clean, folder))  # its track is gone: it stays where it was put

    def test_a_large_face_gets_a_stronger_blur(self):
        layer = caption_layers.filled(dict(blur=100.0, follow=dict(size=1.35), path=dict(size=[40.0, 10.0])))
        self.assertAlmostEqual(caption_layers.softness(layer), 0.4 * 1.35 * caption_layers.FOLLOWED_BLUR)
        self.assertEqual(caption_layers.softness({**layer, 'path': dict(size=[5.0])}), caption_layers.BLUR_STRONGEST)


if __name__ == '__main__':
    unittest.main()
