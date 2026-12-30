import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import tests._isolation  # noqa: F401  (keeps tests away from the user's data folder)

import cv2
import imageio_ffmpeg
import numpy as np

import app_local
import face_follow
import media_tools

FPS, WIDTH, HEIGHT = 20, 640, 360


class BoxFinder:
    """Stands in for the face detector: every bright box in the test video is a face."""

    def __init__(self, width, height):
        self.width = width

    def __call__(self, frame):
        bright = (frame.min(axis=2) > 200).astype(np.uint8)
        count, _, stats, _ = cv2.connectedComponentsWithStats(bright)
        return [((s[0] + s[2] / 2) / self.width, int(s[4])) for s in stats[1:count] if s[4] > 50]


def make_video(path, frames):
    """``frames`` is a list of (background level, [(centre x share, box size), ...])."""
    command = [imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'bgr24',
               '-s', f'{WIDTH}x{HEIGHT}', '-r', str(FPS), '-i', '-', '-c:v', 'libx264', '-preset', 'ultrafast',
               '-crf', '10', '-pix_fmt', 'yuv420p', path]
    data = bytearray()
    for level, boxes in frames:
        frame = np.full((HEIGHT, WIDTH, 3), level, dtype=np.uint8)
        for x, size in boxes:
            left = int(x * WIDTH - size / 2)
            frame[150:150 + size, left:left + size] = 255
        data += frame.tobytes()
    subprocess.run(command, input=bytes(data), check=True)


class ModelTests(unittest.TestCase):
    def test_shipped_model_is_the_published_one_and_loads(self):
        digest = hashlib.sha256(face_follow.MODEL_FILE.read_bytes()).hexdigest()
        self.assertEqual(digest, '8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4')
        self.assertTrue(face_follow.MODEL_FILE.with_name('YUNET-LICENSE.txt').is_file())
        self.assertEqual(face_follow.FaceFinder(640, 360)(np.zeros((360, 640, 3), dtype=np.uint8)), [])

    def test_faces_are_given_as_a_share_of_the_width(self):
        finder = face_follow.FaceFinder(640, 360)
        found = np.array([[300, 50, 40, 60] + [0] * 10 + [0.9]], dtype=np.float32)
        finder.detector = SimpleNamespace(detect=lambda frame: (1, found))
        self.assertEqual(finder(None), [(0.5, 2400.0)])


class FollowVideoTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        self.source = os.path.join(self.dir, 'in.mp4')
        patcher = patch('face_follow.FaceFinder', BoxFinder)
        patcher.start()
        self.addCleanup(patcher.stop)

    def render(self, frames, mode='largest', target_x=None):
        make_video(self.source, frames)
        crop = face_follow.plan(self.source, self.dir, 'follow', mode, target_x)
        output = os.path.join(self.dir, 'out.avi')
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-v', 'error', '-i', self.source, '-vf', crop,
                        '-c:v', 'ffv1', '-pix_fmt', 'yuv420p', output], cwd=self.dir, check=True)
        capture, result = cv2.VideoCapture(output), []
        while (item := capture.read())[0]:
            result.append(item[1])
        capture.release()
        return result

    def boxes(self, frame):
        """Centres of the boxes as a share of the picture width, left to right."""
        return sorted(x for x, _ in BoxFinder(frame.shape[1], 0)(frame))

    def test_each_single_choice_keeps_its_own_person_in_the_middle(self):
        people = [(0.25, 40), (0.5, 60), (0.75, 50)]
        for mode, target, expected_size in (('largest', None, 60), ('left', None, 40), ('right', None, 50),
                                            ('custom_point', 0.8, 50), ('custom_point', 0.2, 40)):
            with self.subTest(mode=mode, target=target):
                frames = self.render([(60, people)] * 30, mode, target)
                self.assertEqual(len(frames), 30)
                self.assertEqual(frames[0].shape[:2], (360, 202))
                for frame in frames[::10]:
                    xs = self.boxes(frame)
                    self.assertEqual(len(xs), 1)
                    self.assertAlmostEqual(xs[0], 0.5, delta=0.03)
                    self.assertAlmostEqual((frame[165].min(axis=1) > 200).sum(), expected_size, delta=3)

    def test_both_people_stay_in_view(self):
        frame = self.render([(60, [(0.4, 40), (0.55, 40)])] * 25, 'center')[12]
        xs = self.boxes(frame)
        self.assertEqual(len(xs), 2)
        self.assertAlmostEqual(sum(xs) / 2, 0.5, delta=0.03)

    def test_stacked_puts_left_person_on_top_and_right_person_below(self):
        frame = self.render([(60, [(0.3, 30), (0.7, 60)])] * 25, 'split_screen')[12]
        self.assertEqual(frame.shape[:2], (360, 202))
        top, bottom = frame[:178], frame[182:]
        self.assertAlmostEqual(self.boxes(top)[0], 0.5, delta=0.04)
        self.assertAlmostEqual(self.boxes(bottom)[0], 0.5, delta=0.04)
        area = [max(area for _, area in BoxFinder(202, 0)(half)) for half in (top, bottom)]
        self.assertGreater(area[1], area[0] * 3)
        self.assertLess(frame[180].mean(), 55)  # the dividing line

    def test_crop_moves_on_the_exact_frame_of_a_cut(self):
        first, second = [(40, [(0.25, 50)])] * 23, [(130, [(0.75, 50)])] * 23
        frames = self.render(first + second)
        for index in (0, 21, 22, 23, 24, 45):
            with self.subTest(frame=index):
                self.assertAlmostEqual(self.boxes(frames[index])[0], 0.5, delta=0.03)

    def test_a_moving_person_stays_near_the_middle(self):
        frames = self.render([(60, [(0.25 + 0.5 * i / 60, 40)]) for i in range(61)])
        for frame in frames:
            self.assertAlmostEqual(self.boxes(frame)[0], 0.5, delta=0.12)

    def test_tall_video_is_left_to_the_plain_crop(self):
        with patch('face_follow._probe', return_value=(360, 640, 20.0, 1.0)):
            self.assertIsNone(face_follow.plan('x.mp4', self.dir, 'follow'))

    def test_unreadable_video_falls_back_and_says_so(self):
        messages = []
        with open(self.source, 'wb') as file:
            file.write(b'not a video')
        with patch('traceback.print_exc'):
            self.assertIsNone(media_tools.face_follow_filter(self.source, self.dir, messages.append))
        self.assertIn('cropping the middle', messages[-1])

    def test_every_choice_works_through_media_tools(self):
        make_video(self.source, [(60, [(0.3, 40), (0.7, 60)])] * 20)
        client = app_local.app.test_client()
        with client.session_transaction() as session:
            session.update(authorized=True, api_token='test-token')
        with open(self.source, 'rb') as file:
            data = file.read()
        for mode in face_follow.MODES:
            with self.subTest(mode=mode):
                response = client.post('/api/convert', headers={'X-Media-Token': 'test-token'}, buffered=True, data={
                    'files': (io.BytesIO(data), 'clip.mp4'), 'format': 'mov_prores', 'autocrop': 'true',  # not squeezed into the size of a tiny file
                    'tracking_mode': mode, 'target_x': '0.7', 'video_filter': 'none', 'trimStart': '0.1'})
                events = [json.loads(line[6:]) for line in response.data.decode().splitlines() if line.startswith('data: ')]
                self.assertTrue(events[-1].get('done'), events)
                self.assertFalse([e for e in events if 'cropping the middle' in e.get('status', '')])
                capture = cv2.VideoCapture(events[-1]['file_path'])
                ok, frame = capture.read()
                capture.release()
                self.assertTrue(ok)
                self.assertEqual(frame.shape[:2], (1920, 1080), 'as large as the plain crop')
                if mode in ('largest', 'custom_point', 'right'):
                    self.assertAlmostEqual(self.boxes(frame)[0], 0.5, delta=0.03)


class PathTests(unittest.TestCase):
    def path(self, xs, cuts=(), rest=0.5):
        """One look every four frames at 20 frames a second."""
        return face_follow.smooth_path([(i * 4, x) for i, x in enumerate(xs)], list(cuts), len(xs) * 4, FPS, rest)

    def test_nobody_in_the_shot_is_centred(self):
        np.testing.assert_allclose(self.path([None] * 20), 0.5)
        np.testing.assert_allclose(self.path([None] * 20, rest=1 / 3), 1 / 3)

    def test_empty_shot_after_a_cut_is_centred_at_once(self):
        path = self.path([0.2] * 10 + [None] * 10, cuts=[40])
        self.assertAlmostEqual(path[39], 0.2, delta=0.02)
        self.assertAlmostEqual(path[40], 0.5, places=3)

    def test_eases_to_the_middle_when_the_person_leaves_and_back_when_they_return(self):
        path = self.path([0.2] * 15 + [None] * 30 + [0.8] * 15)
        self.assertAlmostEqual(path[20], 0.2, delta=0.02)
        self.assertAlmostEqual(path[120], 0.5, delta=0.02)
        self.assertAlmostEqual(path[185], 0.8, delta=0.05)
        self.assertLess(np.abs(np.diff(path)).max(), 0.04)

    def test_missed_and_wrong_looks_do_not_move_the_crop(self):
        path = self.path([0.3] * 8 + [None, None] + [0.3] * 5 + [0.9] + [0.3] * 8)
        np.testing.assert_allclose(path, 0.3, atol=0.001)

    def test_small_wobble_is_held_still(self):
        path = self.path([0.4, 0.41] * 15)
        self.assertLess(np.ptp(path), 0.005)


class FollowerTests(unittest.TestCase):
    def test_stays_with_the_same_person_unless_another_is_much_larger(self):
        follow = face_follow.Follower('largest')
        self.assertEqual(follow([(0.2, 100), (0.8, 90)]), 0.2)
        self.assertEqual(follow([(0.21, 100), (0.8, 120)]), 0.21)
        self.assertEqual(follow([(0.21, 100), (0.8, 300)]), 0.8)

    def test_clicked_person_is_not_swapped_for_someone_far_away(self):
        follow = face_follow.Follower('custom_point', 0.2)
        self.assertEqual(follow([(0.25, 10), (0.9, 99)]), 0.25)
        self.assertIsNone(follow([(0.9, 99)]))
        self.assertEqual(follow([(0.3, 10), (0.9, 99)]), 0.3)

    def test_clicked_person_is_found_again_after_a_new_shot(self):
        follow = face_follow.Follower('custom_point', 0.2)
        follow([(0.2, 10)])
        follow.new_shot()
        self.assertEqual(follow([(0.9, 99)]), 0.9)

    def test_nobody_on_the_chosen_side(self):
        self.assertIsNone(face_follow.Follower('left')([(0.9, 10)]))
        self.assertIsNone(face_follow.Follower('right')([(0.1, 10)]))
        self.assertIsNone(face_follow.Follower('center')([]))

    def test_unknown_choice_follows_the_biggest_face(self):
        self.assertEqual(face_follow.Follower('nonsense')([(0.1, 1), (0.6, 5)]), 0.6)


if __name__ == '__main__':
    unittest.main()
