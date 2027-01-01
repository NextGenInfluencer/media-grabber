"""The crop of the main video follows a face (crop_follow.py), measured on pictures of the real export."""
import tests._isolation  # Must precede application imports.
import io
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import cv2
import imageio_ffmpeg
import numpy as np

import app_local
import captions_follow
import clip_copies
import composition_render
import creator_composition as comp
import crop_follow
import follow_clips

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
LONG, CUT = 8.0, 4.0
RED, BLUE = (30, 30, 235), (235, 60, 30)
STUDIO_FILES = Path(__file__).resolve().parents[1]


def run(args, folder):
    subprocess.run([FFMPEG, '-nostdin', '-v', 'error', '-y', *args], cwd=folder, check=True)


def people(at):
    """Two squares, as (colour, x, y, size) in pixels: a small red one and a larger blue one. At the cut they change sides."""
    red, blue = 160 + 40 * np.sin(at), 480 + 30 * np.cos(at)
    if at >= CUT:
        red, blue = blue, red
    return (RED, red, 170 + 20 * np.sin(at * 2), 40), (BLUE, blue, 200, 60)


def film(path, size=(640, 360), rate=30, only=None):
    writer = subprocess.Popen([FFMPEG, '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{size[0]}x{size[1]}', '-r', str(rate), '-i', '-', '-f', 'lavfi', '-i', 'anullsrc', '-shortest',
                               '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '12', '-g', '15', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(path)], stdin=subprocess.PIPE)
    for number in range(round(LONG * rate)):
        picture = np.full((size[1], size[0], 3), 40 if number / rate < CUT else 110, np.uint8)
        for colour, x, y, large in people(number / rate):
            if only in (None, colour):
                if size[0] < size[1]:
                    x, y = y * 360 / 360, x  # the same way, from top to bottom
                cv2.rectangle(picture, (round(x - large / 2), round(y - large / 2)), (round(x + large / 2), round(y + large / 2)), colour, -1)
        writer.stdin.write(picture.tobytes())
    writer.stdin.close()
    writer.wait()


def spot(picture, colour):
    """Where a square is: x and y in shares of the frame, or None when it is not there or cut off."""
    there = np.abs(picture.astype(int) - np.array(colour)).max(2) < 70
    if there.sum() < 40:
        return None
    down, across = np.nonzero(there)
    height, width = there.shape
    if across.min() == 0 or down.min() == 0 or across.max() == width - 1 or down.max() == height - 1:
        return None
    return (across.min() + across.max() + 1) / 2 / width, (down.min() + down.max() + 1) / 2 / height


class SquareFinder:
    """Stands in for the face finder: every square is a face."""
    asked = 0

    def __init__(self, width, height):
        self.size = width, height

    def places(self, picture):
        type(self).asked += 1
        found = []
        for colour in (RED, BLUE):
            there = np.abs(picture.astype(int) - np.array(colour)).max(2) < 70
            if there.sum() > 30:
                down, across = np.nonzero(there)
                found.append((float(across.mean() / self.size[0]), float(down.mean() / self.size[1]), float(there.sum())))
        return found


def choice(who, **points):
    return json.dumps(dict(who=who, points={file.replace('_mp4', '.mp4'): point for file, point in points.items()}))


class ChoiceTests(unittest.TestCase):
    def test_only_a_choice_that_is_known_is_kept(self):
        self.assertIsNone(crop_follow.parse(''))
        self.assertEqual(crop_follow.parse(choice('custom_point', a_mp4=[1.23456, 0.5, 1])), dict(who='custom_point', points={'a.mp4': [1.2346, 0.5, 1]}))
        for wrong in ('x', '[]', '{}', choice('nobody'), choice('left', a_mp4=[1, 2, 0]), choice('left', a_mp4=[True, 0, 0]), choice('left', a_mp4=[1, 0]), 5,
                      json.dumps(dict(who='left', points={'../a.mp4': [0, 0, 0]})), json.dumps(dict(who='left', points=[]))):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                comp.validate({**comp.DEFAULTS, 'end': 5, 'follow': wrong}, 5)
        self.assertEqual(comp.validate({**comp.DEFAULTS, 'end': 5}, 5)['follow'], '')

    def test_a_picture_that_is_shown_whole_follows_nobody(self):
        self.assertIsNone(crop_follow.active(dict(fit='blur', follow=choice('left'))))
        self.assertEqual(crop_follow.active(dict(fit='fill', follow=choice('left')))['who'], 'left')


class CropTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory()
        cls.addClassCleanup(held.cleanup)
        finder = patch('face_follow.FaceFinder', SquareFinder)
        finder.start()
        cls.addClassCleanup(finder.stop)
        cls.folder = Path(held.name)
        film(cls.folder / 'mine.mp4')
        film(cls.folder / 'cinema.mp4', rate=24)
        film(cls.folder / 'tall.mp4', size=(360, 640), only=BLUE)
        run(['-f', 'lavfi', '-i', 'color=gray:s=640x360:r=30:d=8', '-pix_fmt', 'yuv420p', 'empty.mp4'], cls.folder)
        clip_copies.reverse(cls.folder, 'mine.mp4', 2.0, 4.0, 'turned.mp4', True, run)
        still = clip_copies.still(cls.folder, 'mine.mp4', 5.0, run)
        cls.assets = {'audio': dict(file='mine.mp4', kind='video', duration=LONG), 'background': dict(file='mine.mp4', kind='video', length=LONG),
                      **{f'clip_{name}': dict(file=f'{name}.mp4', kind='video', length=LONG) for name in ('cinema', 'tall', 'empty')},
                      'clip_turned': dict(file='turned.mp4', kind='video', length=4.0, made_of=dict(kind='reverse', file='mine.mp4', begin=2.0, length=4.0)),
                      'clip_still': dict(file=still, kind='image', made_of=dict(kind='freeze', file='mine.mp4', begin=5.0))}

    @staticmethod
    def clip(asset, duration, start=0.0, speed=1.0):
        return dict(asset=asset, name=asset, duration=float(duration), speed=speed, source_start=float(start), **({'linked': True} if asset == 'background' else {}))

    def project(self, who, *clips, points=None, **more):
        settings = comp.validate({'end': LONG, 'loop': False, 'fit': 'fill', 'shape': 'portrait', **more, 'follow': json.dumps(dict(who=who, points=points or {})),
                                  'sequence': list(clips or [self.clip('background', LONG)])}, LONG)
        crop_follow.complete(follow_clips.film_used(settings, self.assets, self.folder), self.folder)
        width, height = comp.frame_size(settings)
        return dict(composition=settings, studio=comp.schema(self.assets, settings, {}), width=width, height=height)

    def pictures(self, project, size=(270, 480), window=None):
        begin, end = window or (0, comp.timeline(project['studio']['settings'], self.assets)[1])
        return list(captions_follow.pictures(project, self.folder, begin, end, size))

    def centred(self, pictures, colour, near=0.09):
        for number, picture in enumerate(pictures):
            place = spot(picture, colour)
            self.assertIsNotNone(place, f'picture {number}')
            self.assertAlmostEqual(place[0], 0.5, delta=near, msg=f'picture {number}')

    def test_each_choice_follows_its_own_person_through_the_cut(self):
        middle = round(CUT * 30)
        for who, points, before, after in (('largest', {}, BLUE, BLUE), ('left', {}, RED, BLUE), ('right', {}, BLUE, RED)):
            with self.subTest(who=who):
                pictures = self.pictures(self.project(who, points=points))
                self.assertEqual(len(pictures), round(LONG * 30))
                self.centred(pictures[:middle], before)
                self.centred(pictures[middle:], after)

    def test_somebody_who_was_clicked_is_followed_to_both_ends_of_the_shot(self):
        red = people(2.0)[0]
        pictures = self.pictures(self.project('custom_point', points={'mine.mp4': [2.0, red[1] / 640, red[2] / 360]}))
        self.centred(pictures[:round(CUT * 30)], RED)
        blue = people(6.0)[1]
        pictures = self.pictures(self.project('custom_point', points={'mine.mp4': [6.0, blue[1] / 640, blue[2] / 360]}))
        self.centred(pictures[round(CUT * 30):], BLUE)

    def test_both_people_are_kept_in_view(self):
        for picture in self.pictures(self.project('center', shape='classic'), (480, 360))[::20]:
            places = [spot(picture, colour) for colour in (RED, BLUE)]
            self.assertTrue(all(places))
            self.assertAlmostEqual(sum(place[0] for place in places) / 2, 0.5, delta=0.05)

    def test_two_people_are_stacked_with_the_left_one_on_top(self):
        pictures = self.pictures(self.project('split_screen'))
        for number in (0, 50, 119, 120, 121, 200, 239):
            upper, lower = (RED, BLUE) if number < CUT * 30 else (BLUE, RED)
            with self.subTest(number=number):
                for half, colour in ((pictures[number][:238], upper), (pictures[number][242:], lower)):
                    x = next(one[1] for one in people(number / 30) if one[0] == colour)
                    wanted = (x - min(max(x - 202.5, 0), 640 - 405)) / 405  # in the middle, or as near to it as the picture's edge lets it be
                    self.assertAlmostEqual(spot(half, colour)[0], wanted, delta=0.09)
                self.assertLess(pictures[number][240, 135].max(), 60, 'the line between them')

    def test_cut_moved_sped_up_reversed_and_still_clips_keep_their_person(self):
        clips = [self.clip('background', 1.5, 5.2), self.clip('background', 1.31, 1.03, 2.0), self.clip('clip_turned', 4.0), self.clip('clip_still', 1.0), self.clip('clip_cinema', 3.0, 2.51), self.clip('background', 1.0, 0.4)]
        self.centred(self.pictures(self.project('largest', *clips)), BLUE)

    def test_the_picture_of_a_cut_is_the_one_on_which_the_crop_jumps(self):
        for asset, speed in (('background', 1.0), ('clip_cinema', 1.0), ('background', 0.7), ('clip_cinema', 2.0)):
            with self.subTest(asset=asset, speed=speed):
                pictures = self.pictures(self.project('left', self.clip(asset, 2.0 / speed, 3.013, speed)))
                for number, picture in enumerate(pictures):
                    self.assertAlmostEqual(spot(picture, RED if picture[5, 5].mean() < 75 else BLUE)[0], 0.5, delta=0.09, msg=f'picture {number}')

    def test_a_clip_that_is_made_larger_keeps_its_person(self):
        glide = dict(size=1, x=50, y=50, to=dict(size=1.6, x=50, y=50), ease='even')
        for name, frame in (('still', dict(size=1.5, x=50, y=50)), ('glide', glide)):
            plain, larger = (self.pictures(self.project('largest', {**self.clip('background', 4.0), **more})) for more in ({}, {'frame': frame}))
            self.centred(larger, BLUE)
            for number in (0, 60, 115):
                sides = [np.sqrt((np.abs(pictures[number].astype(int) - np.array(BLUE)).max(2) < 70).sum()) for pictures in (plain, larger)]
                self.assertAlmostEqual(sides[1] / sides[0], float(comp.framing(frame, number / 120)[0]), delta=0.04, msg=f'{name} {number}')
        beside = self.pictures(self.project('largest', {**self.clip('background', 4.0), 'frame': dict(size=1.5, x=20, y=50)}))
        self.assertAlmostEqual(spot(beside[60], BLUE)[0], 0.5 + 0.5 * 0.3, delta=0.09, msg='moved on top of the crop that follows')

    def test_a_part_shows_the_same_as_the_whole(self):
        clips = [self.clip('background', 3.0, 0.5), self.clip('clip_cinema', 3.0, 2.0)]
        for who in ('left', 'split_screen'):
            project = self.project(who, *clips, sequence_transition='fade')
            whole, part = self.pictures(project), self.pictures(project, window=(2.0, 5.0))
            for number, picture in enumerate(part):
                self.assertLess(np.abs(picture.astype(int) - whole[60 + number]).mean(), 1.5, f'{who}, picture {number}')

    def test_a_tall_clip_is_followed_up_and_down(self):
        pictures = self.pictures(self.project('largest', self.clip('clip_tall', LONG), shape='square', end=LONG), (360, 360))
        seen = [spot(picture, BLUE) for picture in pictures[20:100]]
        self.assertTrue(all(seen))
        self.assertLess(max(abs(place[1] - 0.5) for place in seen), 0.13)

    def test_without_anybody_the_chosen_middle_stays(self):
        project = self.project('largest', self.clip('clip_empty', 2), x=20)
        plan = composition_render._plan(project['studio'], self.folder, (270, 480))
        self.assertEqual(composition_render._fit(plan, 0, plan.crop(self.assets['clip_empty'], 0, 1.0, 60, False)), 'scale=270:480:force_original_aspect_ratio=increase,crop=270:480:(iw-ow)*0.2:(ih-oh)*0.5')

    def test_another_choice_needs_no_second_look(self):
        self.project('left')
        before = SquareFinder.asked
        self.project('right')
        self.project('split_screen', self.clip('background', 2, 5), shape='square')
        self.assertEqual(SquareFinder.asked, before)

    def test_only_the_used_part_of_a_long_file_is_looked_at_and_more_when_it_is_needed(self):
        with patch.multiple(crop_follow, WHOLE=5, AROUND=0.5):
            for name, used, held in (('part', [2, 3], (1.5, 3.5)), ('part', [1.6, 3.2], (1.5, 3.5)), ('part', [4, 5], (1.5, 5.5))):
                if not (self.folder / 'part.mp4').exists():
                    (self.folder / 'part.mp4').write_bytes((self.folder / 'mine.mp4').read_bytes())
                crop_follow.complete({name + '.mp4': used}, self.folder)
                looks = crop_follow._looks(self.folder, name + '.mp4')
                self.assertEqual((looks['begin'], looks['end']), held)
            self.assertEqual(looks['cuts'], [round(CUT * 30)])
            crop = crop_follow.of({}, self.folder, dict(who='left', points={}), 'part.mp4')
            for at in (2.0, 3.9, 4.1, 5.2):
                x = crop.tracks[0][0][crop_follow.numbers_at(crop, at)]
                self.assertAlmostEqual(x, min(one[1] for one in people(at)) / 640, delta=0.03)

    def test_a_layer_knows_where_a_face_lies_in_the_moving_crop(self):
        clips = [self.clip('background', 3.0, 2.5), self.clip('clip_cinema', 2.0, 1.0, 2.0), self.clip('clip_turned', 2.0)]
        for who in ('left', 'split_screen'):
            project = self.project(who, *clips)
            video = follow_clips.Pictures(project['studio']['settings'], self.assets, self.folder)
            for number, picture in list(enumerate(self.pictures(project)))[2::9]:
                at = number / 30
                strip = video.strips[int(video.which(np.array([at]))[0])]
                file, second = video.seconds(strip, np.array([at]))
                for half, (first, last) in enumerate(video.bands() if video.stacked else [(0, video.height)]):
                    shown = picture[round(first / 4):round(last / 4)]
                    for colour, x, y, _ in people(float(second[0])):
                        place = spot(shown, colour)
                        if place is None or abs(second[0] - CUT) < 0.1:
                            continue
                        scale, left, top = video.lies(strip, np.array([at]), half=half)
                        self.assertAlmostEqual((x / 640 * strip.width * scale[()] + left[0]) / video.width, place[0], delta=0.025, msg=f'{who}, picture {number}')
                        self.assertAlmostEqual((y / 360 * strip.height * scale[()] + top[0] - first) / (last - first), place[1], delta=0.03, msg=f'{who}, picture {number}')

    def test_a_cover_stays_on_the_face_when_the_crop_begins_to_follow(self):
        """A track that was made while the crop stood still, laid out for each way of following."""
        still = self.project('largest', shape='landscape')
        places = [spot(picture, RED) for picture in self.pictures(still, (480, 270))]
        track = dict(kind='face', rate=30, shape=1.7778, x=[x * 100 for x, _ in places], y=[y * 100 for _, y in places], size=[6.25] * len(places), turn=[0.0] * len(places), cuts=[120], unsure=[])
        before = follow_clips.Pictures(still['studio']['settings'], self.assets, self.folder)
        clips = [self.clip('background', 5.0, 2.0), self.clip('background', 2.0, 0.0)]
        for who in ('left', 'split_screen'):
            project = self.project(who, *clips)
            after = follow_clips.Pictures(project['studio']['settings'], self.assets, self.folder)
            self.assertFalse(before.same_as(after))
            made, _ = follow_clips.moved(track, 0.0, [], before, after)
            seen = 0
            for number, picture in list(enumerate(self.pictures(project)))[::4]:
                covers = [(made['x'][number], made['y'][number])] if made['size'][number] else []
                covers += [made['also'][str(number)][:2]] if str(number) in made['also'] else []
                for first, last in ((0, 240), (240, 480)) if who == 'split_screen' else ((0, 480),):
                    place = spot(picture[first:last], RED)
                    if place:
                        seen += 1
                        off = min((max(abs(x / 100 - place[0]), abs(y / 100 - (first + place[1] * (last - first)) / 480)) for x, y in covers), default=9)
                        self.assertLess(off, 0.04, f'{who}, picture {number}')
            self.assertGreater(seen, 5, who)

    def test_the_person_is_cropped_like_the_picture(self):
        """Words behind a person: the grey video of the person goes the way of the clip."""
        run(['-i', 'mine.mp4', '-ss', '1', '-an', '-vf', 'scale=320:180', 'person.mp4'], self.folder)
        person = dict(entries={'mine.mp4': dict(kind='video', mask='person.mp4', begin=1.0, length=7.0)}, subtitles=None)
        for who in ('left', 'split_screen'):
            project = self.project(who, self.clip('background', 4.0, 2.0))
            with patch.object(composition_render, 'with_person', lambda picture, overlays, given, mask, *more: [picture + '[bg]', *mask]):
                inputs, graph, _ = composition_render.check_args(project['studio'], self.folder, 'mine.mp4', (0, 4), output_size=(270, 480), person=person)
            graph += ';[person_mask]null[grey]'
            shown = []
            for name in ('out', 'grey'):
                rest = 'grey' if name == 'out' else 'out'
                raw = subprocess.run([FFMPEG, '-v', 'error', '-nostdin', *inputs.args, '-filter_complex', graph + f';[{rest}]nullsink', '-map', f'[{name}]', '-r', '30', '-f', 'rawvideo', '-pix_fmt', 'gray', '-'], cwd=self.folder, capture_output=True)
                self.assertFalse(raw.returncode, raw.stderr[-400:])
                shown.append(np.frombuffer(raw.stdout, np.uint8).reshape(-1, 480, 270).astype(int))
            self.assertEqual(*(len(one) for one in shown))
            for number in range(0, 120, 7):
                one, other = (cv2.resize((two[number] - two[number].mean()).astype(np.float32), (68, 120), interpolation=cv2.INTER_AREA) for two in shown)
                keep = np.r_[0:58, 62:120]
                self.assertGreater(np.corrcoef(one[keep].ravel(), other[keep].ravel())[0, 1], 0.9, f'{who}, picture {number}')


class RouteTests(unittest.TestCase):
    def test_the_app_looks_once_and_tells_the_page_where_the_crop_goes(self):
        client = app_local.app.test_client()
        with client.session_transaction() as session:
            session.update(authorized=True, api_token='test-token')
        token = {'X-Media-Token': 'test-token'}

        def ready(project):
            for _ in range(600):
                project = client.get(f"/api/captions/{project['id']}", headers=token).get_json()
                if project['state'] != 'busy':
                    return project
                time.sleep(0.05)
            self.fail('The job did not end.')

        def change(project, **settings):
            sent = {**project['studio']['settings'], **settings}
            return client.post(f"/api/captions/{project['id']}/composition", headers=token, data=dict(revision=project['revision'], settings=json.dumps(sent)))
        with tempfile.TemporaryDirectory() as directory, patch('face_follow.FaceFinder', SquareFinder):
            film(Path(directory) / 'talk.mp4')
            made = client.post('/api/captions', headers=token, data=dict(video=(io.BytesIO((Path(directory) / 'talk.mp4').read_bytes()), 'talk.mp4')))
            project = ready(made.get_json())
            self.assertEqual(project['state'], 'ready', project['status'])
            self.assertEqual(client.get(f"/api/captions/{project['id']}/crop", headers=token).get_json(), dict(who='', files={}))
            answer = change(project, shape='portrait', follow=choice('left'))
            self.assertEqual((answer.status_code, answer.get_json()['status']), (202, 'Looking for faces...'))
            project = ready(answer.get_json())
            self.assertEqual(project['state'], 'ready', project['status'])
            crop = client.get(f"/api/captions/{project['id']}/crop", headers=token).get_json()
            (found,) = crop['files'].values()
            self.assertEqual((crop['who'], found['found'], found['width'], found['height'], len(found['tracks']), len(found['tracks'][0][0])), ('left', True, 640, 360, 1, 240))
            answer = change(project, follow=choice('split_screen'))
            self.assertEqual(answer.status_code, 200, 'the faces are known already')
            project = answer.get_json()
            self.assertEqual(len(next(iter(client.get(f"/api/captions/{project['id']}/crop", headers=token).get_json()['files'].values()))['tracks']), 2)
            copy = client.post(f"/api/captions/{project['id']}/duplicate", headers=token, json=dict(revision=project['revision'])).get_json()
            self.assertEqual(client.get(f"/api/captions/{copy['id']}/crop", headers=token).get_json()['who'], 'split_screen')
            self.assertTrue(client.get(f"/api/captions/{copy['id']}/crop", headers=token).get_json()['files'])


if __name__ == '__main__':
    unittest.main()
