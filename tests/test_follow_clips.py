"""What a layer follows stays on the same pictures when the clips or the frame change (follow_clips.py), measured on pictures of the real export."""
import tests._isolation  # Must precede application imports.
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cv2
import imageio_ffmpeg
import numpy as np

import caption_layers
import captions_follow
import clip_copies
import clip_follow
import composition_render
import creator_composition as comp
import face_track
import speed_curve
from tests.test_clip_follow import MEDIA

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
LONG = 12.0


def run(args, folder):
    subprocess.run([FFMPEG, '-nostdin', '-v', 'error', '-y', *args], cwd=folder, check=True)


def film(path, seed, long=LONG, aside=0):
    """A video in which a red square wanders about, grows, jumps at 7 seconds and is away from 9 to 10. ``aside`` moves it all the time."""
    writer = subprocess.Popen([FFMPEG, '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', '640x360', '-r', '30', '-i', '-', '-f', 'lavfi', '-i', 'anullsrc', '-shortest',
                               '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '12', '-g', '15', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(path)], stdin=subprocess.PIPE)
    rng = np.random.default_rng(seed)
    grounds = [cv2.resize(rng.integers(20, 120, (6, 10, 1), np.uint8), (640, 360), interpolation=cv2.INTER_CUBIC) for _ in range(2)]
    for number in range(round(long * 30)):
        at = number / 30
        picture = cv2.cvtColor(grounds[at >= 7], cv2.COLOR_GRAY2BGR)
        if not 9 <= at < 10:
            x, y = 320 + aside + 45 * np.sin(at * 1.3 + seed) + (30 if at >= 7 else 0), 180 + 60 * np.cos(at * 0.9)
            half = 22 + 8 * np.sin(at)
            cv2.rectangle(picture, (round(x - half), round(y - half)), (round(x + half), round(y + half)), (30, 30, 235), -1)
        writer.stdin.write(picture.tobytes())
    writer.stdin.close()
    writer.wait()


def red(picture):
    """Where the square is in a picture: x, y and size in % of the frame, or None."""
    b, g, r = (picture[..., channel].astype(int) for channel in range(3))
    there = (r > 150) & (g < 110) & (b < 110)
    if there.sum() < 30:
        return None
    down, across = np.nonzero(there)
    height, width = there.shape
    left, right, top, bottom = across.min(), across.max() + 1, down.min(), down.max() + 1
    if left == 0 or top == 0 or right == width or bottom == height:
        return None  # cut off by the frame, so its middle cannot be measured
    return (left + right) / 2 / width * 100, (top + bottom) / 2 / height * 100, (right - left) / width * 100


class SquareFinder:
    """Stands in for the face finder: the red square is the face, and always the same person."""
    look = SimpleNamespace(face=np.ones(128) / 128 ** 0.5, colours=np.ones(192) / 8)

    def __init__(self, width, height):
        self.size = width, height

    def __call__(self, picture):
        b, g, r = (picture[..., channel].astype(int) for channel in range(3))
        down, across = np.nonzero((r > 150) & (g < 110) & (b < 110))
        if len(down) < 30:
            return []
        left, right, top, bottom = across.min(), across.max() + 1, down.min(), down.max() + 1
        return [face_track.Face((left + right) / 2, (top + bottom) / 2, max(right - left, bottom - top), 0.0, 0.95, self.look)]


class FollowedPicturesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory()
        cls.addClassCleanup(held.cleanup)
        smaller = patch.object(face_track, 'LONG_SIDE', 480)
        smaller.start()
        cls.addClassCleanup(smaller.stop)
        cls.folder = Path(held.name)
        film(cls.folder / 'mine.mp4', 1)
        film(cls.folder / 'other.mp4', 4, 5.0)
        film(cls.folder / 'left.mp4', 2, 5.0, aside=-190)
        clip_copies.reverse(cls.folder, 'mine.mp4', 2.0, 4.0, 'turned.mp4', True, run)
        still = clip_copies.still(cls.folder, 'mine.mp4', 4.0, run)
        cls.assets = {'audio': dict(file='mine.mp4', kind='video', duration=LONG), 'background': dict(file='mine.mp4', kind='video', length=LONG),
                      'clip_other': dict(file='other.mp4', kind='video', length=5.0),
                      'clip_left': dict(file='left.mp4', kind='video', length=5.0),
                      'clip_turned': dict(file='turned.mp4', kind='video', length=4.0, made_of=dict(kind='reverse', file='mine.mp4', begin=2.0, length=4.0)),
                      'clip_still': dict(file=still, kind='image', made_of=dict(kind='freeze', file='mine.mp4', begin=4.0))}

    @staticmethod
    def own(start, end, speed=1.0, **more):
        return dict(asset='background', name='Mine', duration=round((end - start) / speed, 3), speed=speed, source_start=float(start), linked=True, **more)

    @staticmethod
    def clip(asset, duration, start=0.0, speed=1.0):
        return dict(asset=asset, name=asset, duration=float(duration), speed=speed, source_start=float(start))

    def settings(self, *clips, **more):
        return comp.validate({'end': LONG, 'loop': False, 'fit': 'fill', 'shape': 'landscape', **more, 'sequence': list(clips)}, LONG)

    def pictures(self, settings, assets=None):
        studio = comp.schema(assets or self.assets, settings, {})
        width, height = comp.frame_size(settings)
        project = dict(composition=settings, studio=studio, width=width, height=height)
        return captions_follow.pictures(project, self.folder, 0, comp.timeline(settings, assets or self.assets)[1], captions_follow.small_size(project))

    def seen(self, settings, assets=None):
        return [red(picture) for picture in self.pictures(settings, assets)]

    def start(self, *clips, begin=0.0, end=None, assets=None, **more):
        """A project with a layer that lies exactly on the square."""
        settings = self.settings(*(clips or [self.own(0, LONG)]), **more)
        places = self.seen(settings, assets)
        blank = [one or (0, 0, 0) for one in places]
        cuts = [number for number in range(1, len(blank)) if (blank[number][2] == 0) != (blank[number - 1][2] == 0) or abs(blank[number][0] - blank[number - 1][0]) > 4]
        width, height = comp.frame_size(settings)
        track = dict(kind='point', rate=30, shape=round(width / height, 5), x=[one[0] for one in blank], y=[one[1] for one in blank], size=[one[2] for one in blank], turn=[0.0] * len(blank), cuts=cuts, unsure=[])
        length = comp.timeline(settings, assets or self.assets)[1]
        layer = caption_layers.validate([{**caption_layers.defaults(), 'id': 'ly_hidden00', 'kind': 'blur', 'media': None, 'name': 'Hidden', 'start': begin, 'duration': (end or length) - begin,
                                          'follow': dict(track=captions_follow.keep(track, self.folder), since=0.0, across=0, down=0, size=1, picks=[[max(begin, 1.0), blank[30][0], blank[30][1]]])}], {}, 60)[0]
        self.project = dict(cues=[], layers=[layer], layer_media=MEDIA, studio=comp.schema(assets or self.assets, settings, {}))

    def change(self, *clips, assets=None, **more):
        settings, assets = self.settings(*clips, **more), assets or self.project['studio']['assets']
        cues, layers, held = clip_follow.follow(self.project, settings, assets, self.folder)
        caption_layers.validate(layers, {}, 60)
        self.assertEqual(json.loads(json.dumps(clip_follow.checked(held, {}))), json.loads(json.dumps(held)))  # undo sends it back
        self.project.update(cues=cues, layers=layers, held=held, studio=comp.schema(assets, settings, {}))

    def track(self, layer):
        return json.loads((self.folder / layer['follow']['track']).read_text(encoding='utf-8'))

    def check(self, why, near=1.0, unsure=0.0, whole=True):
        """Every picture that shows the square has the layer on it, or is marked. ``unsure`` is how many seconds may be marked."""
        settings, layer = self.project['studio']['settings'], caption_layers.with_track(self.project['layers'][0], self.folder)
        path, off, marked, bare = layer['path'], [], 0, []
        for number, place in enumerate(self.seen(settings, self.project['studio']['assets'])):
            at = number / 30
            if any(begin <= at < end for begin, end in path['unsure']):
                marked += 1
                continue
            on = layer['start'] - 0.02 <= at < layer['start'] + layer['duration'] + 0.02
            found = caption_layers.followed(layer, at) if on else None
            if place and found:
                off.append(max(abs(found['x'] - place[0]), abs(found['y'] - place[1]), abs(found['width'] - place[2])))
            elif place and whole:
                bare.append(round(at, 2))
        self.assertLessEqual(len(bare), 2, f'{why}: uncovered at {bare[:10]}')
        self.assertTrue(off, why)
        self.assertLess(np.percentile(off, 98), near, why)
        self.assertLessEqual(sum(one > 3 for one in off), 3, why)  # a picture beside a cut may be counted to the other side
        self.assertLessEqual(marked / 30, unsure + 0.01, why)

    def test_trims_cuts_order_and_speed(self):
        own = self.own
        for why, clips in {'trimmed': [own(4, 12)], 'a piece cut out': [own(0, 3), own(6, 12)], 'another order': [own(6, 12), own(0, 6)], 'faster': [own(0, 12, 2.0)],
                           'slower': [own(1, 5, 0.5)], 'parts at other speeds': [own(5, 8, 1.5), own(0, 4, 0.75), own(8.5, 11)], 'twice': [own(2, 6), own(2, 6)]}.items():
            with self.subTest(why):
                self.start()
                self.change(*clips)
                self.check(why)

    def test_every_picture_is_looked_at(self):
        for clips in ([self.own(0, 12)], [self.own(0, 3), self.own(6, 12)], [self.own(2, 5, 0.5), self.clip('clip_still', 1)]):
            settings = self.settings(*clips)
            self.assertAlmostEqual(len(list(self.pictures(settings))), comp.timeline(settings, self.assets)[1] * 30, delta=1)

    def test_one_change_after_another_and_back(self):
        own = self.own
        self.start()
        first = self.track(self.project['layers'][0])
        for clips in ([own(3, 12)], [own(3, 5), own(8, 12, 1.5)], [own(8, 12, 1.5), own(3, 5)], [own(4, 5)], [own(0, 5)], [own(0, 12)]):
            self.change(*clips)
            self.check(str(clips))
        last = self.track(self.project['layers'][0])
        self.assertLess(np.abs(np.array(first['x']) - last['x']).max(), 0.05)
        self.assertEqual(self.project['held']['layers'], {})

    def test_a_layer_over_a_part_goes_with_its_pictures(self):
        own = self.own
        self.start(begin=4.0, end=6.0)
        self.change(own(3, 12))
        layer = self.project['layers'][0]
        self.assertAlmostEqual(layer['start'], 1.0, delta=0.02)
        self.assertAlmostEqual(layer['duration'], 2.0, delta=0.02)
        self.check('part', whole=False)
        self.change(own(7, 12))
        self.assertEqual(self.project['layers'], [])
        self.change(own(7, 12), own(3, 7))  # the cut comes back at the end
        self.assertAlmostEqual(self.project['layers'][0]['start'], 6.0, delta=0.02)
        self.check('back', whole=False)
        self.change(own(5, 12), own(0, 5))  # the piece is in two places now, so all of it stays covered
        layer = self.project['layers'][0]
        self.assertLess(layer['start'], 0.02)
        self.assertAlmostEqual(layer['start'] + layer['duration'], 12, delta=0.02)
        self.check('two places', whole=False)

    def test_the_shape_place_and_zoom_of_the_frame(self):
        for why, more in {'square': dict(shape='square'), 'square and beside': dict(shape='square', x=20), 'whole, in a tall frame': dict(shape='portrait', fit='fit', y=30),
                          'over a blurred copy': dict(shape='classic', fit='blur'), 'a slow zoom': dict(zoom=0.2, x=70), 'a slow move': dict(shape='square', x=30, keyframe_end_x=70)}.items():
            with self.subTest(why):
                self.start()
                before = self.project['layers'][0]['height'] * 1080 / self.project['layers'][0]['width'] / 1920
                self.change(self.own(0, 5), self.own(6, 12), **more)
                self.check(why, 1.5, unsure=1.2)  # while the square was away, more of the picture can be seen now
                layer = self.project['layers'][0]
                width, height = comp.frame_size(self.project['studio']['settings'])
                self.assertAlmostEqual(layer['height'] * height / layer['width'] / width, before, delta=0.01)  # the cover has the same form
                self.change(self.own(0, 12))
                self.check(why + ', and back', 1.5, unsure=1.2)

    def test_a_clip_with_a_framing_of_its_own(self):
        """Zoomed, gliding and split: what is hidden stays hidden on every picture."""
        glide = dict(size=1.1, x=40, y=50, to=dict(size=1.6, x=60, y=45), ease='soft')
        for why, clips, more in (('zoomed', [self.own(0, 6, frame=dict(size=1.5, x=45, y=50)), self.own(6, 12)], {}), ('glides', [self.own(0, 9, frame=glide), self.own(9, 12)], {}),
                                 ('a split glide, in a square', [self.own(0, 4, frame={**glide, 'span': [0, .5]}), self.own(4, 8, frame={**glide, 'span': [.5, 1]})], dict(shape='square', zoom=0.1)),
                                 ('jumps closer in the middle of a take', [self.own(0, 3), self.own(3, 6, frame=dict(size=1.4, x=50, y=50))], {})):
            with self.subTest(why):
                self.start()
                self.change(*clips, **more)
                self.check(why, 1.0, unsure=1.2)
                self.change(self.own(0, 12))
                self.check(why + ', and back', 1.0, unsure=1.2)
        self.start(self.own(0, 6, frame=glide), self.own(6, 12))
        self.change(self.own(0, 12))
        self.check('followed on a clip that glides', 1.0, unsure=1.2)

    def test_a_clip_with_a_speed_curve(self):
        """What is hidden stays hidden on a clip that runs along a curve, and comes back when the clip is as it was."""
        for why, points, long in (('fast, slow, fast', [[0, 3], [.4, .5], [.6, .5], [1, 3]], 5.0), ('slower and slower', [[0, 2], [1, .3]], 4.0)):
            with self.subTest(why):
                clip_copies.curve(self.folder, 'mine.mp4', 1.0, long, points, 'curved.mp4', True, run)
                made = dict(file='curved.mp4', kind='video', length=speed_curve.takes(points, long), made_of=dict(kind='curve', file='mine.mp4', begin=1.0, length=long, points=points))
                assets = {**self.assets, 'clip_curved': made}
                self.start()
                self.change(self.clip('clip_curved', round(made['length'], 3)), self.own(6, 9), assets=assets)
                self.check(why, 1.2, unsure=0.5)
                self.change(self.own(0, 12), assets=assets)
                self.check(why + ', and back', 1.2, unsure=0.5)
        self.start(begin=3.0, end=4.0)  # a layer over a part of the clip stays over the same part of it
        self.change(self.clip('clip_curved', round(made['length'], 3)), assets=assets)
        layer = self.project['layers'][0]
        begins, ends = speed_curve.when(points, long, [2.0, 3.0])
        self.assertAlmostEqual(layer['start'], begins, delta=0.08)
        self.assertAlmostEqual(layer['start'] + layer['duration'], ends, delta=0.08)

    def test_backwards_still_and_a_change_between_clips(self):
        own = self.own
        self.start()
        self.change(own(0, 2), self.clip('clip_turned', 4), own(6, 12))
        self.check('backwards')
        self.start()
        self.change(own(0, 4), self.clip('clip_still', 2), own(4, 12))
        self.check('stands still')
        self.start()
        self.change(own(0, 3), own(5, 12), sequence_transition='wipeleft', sequence_transition_duration=0.5)
        self.assertLessEqual(len(self.project['layers']), 1)
        self.start(own(0, 3), own(5, 12), sequence_transition='wipeleft', sequence_transition_duration=0.5)
        self.change(own(5, 12))
        self.check('without the change', unsure=0.7)

    def bare(self, layer, fps):
        """The seconds at which some of the square can be seen beside a round cover, in the finished video, also where one clip shows through another."""
        settings = self.project['studio']['settings']
        width, height, length = 480, 270, comp.timeline(settings, self.assets)[1]
        inputs, graph, _ = composition_render.check_args(self.project['studio'], self.folder, 'mine.mp4', (0, length), fps=fps, output_size=(width, height))
        raw = subprocess.run([FFMPEG, '-nostdin', '-v', 'error', *inputs.args, '-filter_complex', graph, '-map', '[out]', '-r', str(fps), '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-'],
                             cwd=self.folder, capture_output=True, check=True).stdout
        down, across = np.mgrid[0:height, 0:width]
        layer, seen = caption_layers.with_track(layer, self.folder), []
        motion = composition_render.Followed(layer)
        for number, picture in enumerate(np.frombuffer(raw, np.uint8).reshape(-1, height, width, 3)):
            at = number / fps
            reddish = picture[..., 2].astype(int) - picture[..., 0] > 45
            if any(first <= at < last for first, last in motion.gone):
                left = reddish
            else:
                x, y, wide = (np.interp(at, [point['t'] for point in motion.points], [point[key] for point in motion.points]) for key in ('x', 'y', 'width'))
                left = reddish & (np.hypot(across - x / 100 * width, down - y / 100 * height) > wide / 200 * width)
            if left.sum() > 12:
                seen.append(round(at, 3))
        return seen

    CHANGES = ('fade', 'fadeblack', 'fadewhite', 'slideleft', 'slideright', 'circlecrop', 'wipeleft', 'wiperight')

    def test_a_face_stays_covered_while_one_clip_changes_into_the_next(self):
        clips = [self.own(0.2, 2.2), self.own(4.5, 6.5), self.own(2.6, 4.1), self.own(4.1, 5.6), self.own(0.4, 1.9, 1.5)]
        for change in self.CHANGES:
            with self.subTest(change), patch.object(face_track, 'Finder', SquareFinder):
                settings = self.settings(*clips, sequence_transition=change, sequence_transition_duration=0.5)
                size = comp.frame_size(settings)
                self.project = project = dict(composition=settings, studio=comp.schema(self.assets, settings, {}), width=size[0], height=size[1])
                first = next(place for place in self.seen(settings) if place)
                length = comp.timeline(settings, self.assets)[1]
                track = captions_follow.track_of(project, self.folder, 0.0, length, captions_follow.small_size(project), [(0.0, first[0] / 100, first[1] / 100)])
                self.assertEqual((track['kind'], len(track['x'])), ('face', round(length * 30)))
                layer = dict(start=0.0, duration=length, rotation=0, width=20, follow=dict(track=captions_follow.keep(track, self.folder), since=0.0, across=0, down=0, size=1.6, turns=False, picks=[]))
                self.assertEqual({fps: self.bare(layer, fps) for fps in (30, 60)}, {30: [], 60: []})
                self.assertLess(max(track['size']), 25, 'It does not simply cover everything')

    def test_a_cover_that_was_dragged_covers_both_faces_too(self):
        clips = [self.own(0.2, 2.2), self.clip('clip_left', 2), self.own(2.6, 4.1)]
        for change in self.CHANGES:
            with self.subTest(change), patch.object(face_track, 'Finder', SquareFinder):
                settings = self.settings(*clips, sequence_transition=change, sequence_transition_duration=0.5)
                size = comp.frame_size(settings)
                self.project = project = dict(composition=settings, studio=comp.schema(self.assets, settings, {}), width=size[0], height=size[1])
                first, length = next(place for place in self.seen(settings) if place), comp.timeline(settings, self.assets)[1]
                track = captions_follow.track_of(project, self.folder, 0.0, length, captions_follow.small_size(project), [(0.0, first[0] / 100, first[1] / 100)])
                layer = dict(kind='blur', start=0.0, duration=length, rotation=0, width=20, height=20 * track['shape'],
                             follow=dict(track=captions_follow.keep(track, self.folder), since=0.0, across=0.15, down=-0.1, size=2.2, turns=False, picks=[]))
                self.assertEqual({fps: self.bare(layer, fps) for fps in (30, 60)}, {30: [], 60: []})

    def test_a_change_that_is_added_later_is_covered_too(self):
        for change in self.CHANGES:
            with self.subTest(change):
                self.start()
                self.project['layers'][0]['follow']['size'] = 1.6
                self.change(self.own(0.2, 2.2), self.own(4.5, 6.5), self.own(2.6, 4.1), sequence_transition=change, sequence_transition_duration=0.5)
                self.assertEqual({fps: self.bare(self.project['layers'][0], fps) for fps in (30, 60)}, {30: [], 60: []})
                self.project['layers'][0]['follow']['size'] = 1
                self.change(self.own(0, LONG))  # and what was known is known again
                self.check(change + ' and back')

    def test_clips_over_a_song_move_the_pictures_and_not_the_sound(self):
        run(['-f', 'lavfi', '-i', 'sine=300:duration=12', 'song.wav'], self.folder)
        assets = {**self.assets, 'audio': dict(file='song.wav', kind='audio', duration=LONG)}
        self.start(self.clip('clip_other', 4), self.clip('background', 8), begin=4.0, end=8.0, assets=assets)
        self.change(self.clip('clip_other', 2), self.clip('background', 10))
        self.assertAlmostEqual(self.project['layers'][0]['start'], 2.0, delta=0.02)
        self.check('song', unsure=2.0, whole=False)  # two seconds of the clip were not in the video before
        self.start(self.clip('clip_other', 3), loop=True, assets=assets)  # a clip that is shorter than the song starts again
        self.change(self.clip('clip_other', 4), loop=True)
        self.check('again and again', unsure=3.0)  # the fourth second of the clip was never seen; the last place is held there

    def test_what_was_never_followed_is_marked(self):
        self.start()
        self.change(self.own(0, 6), self.clip('clip_other', 3), self.own(6, 12))
        track = self.track(self.project['layers'][0])
        self.assertEqual(len(track['unsure']), 1)
        self.assertAlmostEqual(track['unsure'][0][0], 6.0, delta=0.05)
        self.assertAlmostEqual(track['unsure'][0][1], 9.0, delta=0.05)
        self.start(self.own(2, 5))
        self.change(self.own(0, 5))
        track = self.track(self.project['layers'][0])
        self.assertEqual([round(value, 1) for value in track['unsure'][0]], [0.0, 1.9])
        self.assertGreater(min(track['size']), 0)  # and the last known place stays covered

    def test_what_somebody_put_right_stays_right(self):
        self.start()
        layer = self.project['layers'][0]
        track = face_track.corrected(self.track(layer), 3.0, dict(x=80, y=20, size=9))
        layer['follow']['track'] = captions_follow.keep(track, self.folder)
        self.change(self.own(2, 12))
        self.assertAlmostEqual(self.track(self.project['layers'][0])['x'][30], 80, delta=0.5)
        layer = self.project['layers'][0]
        track = face_track.corrected(self.track(layer), 4.0, dict(x=15, y=20, size=9))
        layer['follow']['track'] = captions_follow.keep(track, self.folder)
        self.change(self.own(0, 12))
        found = self.track(self.project['layers'][0])
        self.assertAlmostEqual(found['x'][90], 80, delta=0.5)
        self.assertAlmostEqual(found['x'][180], 15, delta=0.5)

    def test_places_somebody_pointed_at_move_too(self):
        self.start()
        before = self.project['layers'][0]['follow']['picks']
        self.change(self.own(0.5, 12, 0.5))
        self.assertAlmostEqual(self.project['layers'][0]['follow']['picks'][0][0], 1.0, delta=0.05)
        self.change(self.own(6, 12))
        self.assertEqual(self.project['layers'][0]['follow']['picks'], [])
        self.change(self.own(0, 12))
        after = self.project['layers'][0]['follow']['picks']
        self.assertLess(np.abs(np.array(before) - after).max(), 0.1)

    def test_nothing_changes_when_the_pictures_do_not(self):
        self.start()
        before = self.project['layers'][0]['follow']
        self.change(self.own(0, 12), brightness=0.1)
        self.assertEqual(self.project['layers'][0]['follow'], before)

    def test_the_export_stops_when_what_is_followed_is_missing(self):
        import captions_layer_media
        self.start()
        (self.folder / self.project['layers'][0]['follow']['track']).unlink()
        with self.assertRaisesRegex(ValueError, 'follow it again'):
            captions_layer_media.require_files(self.project, self.folder)


if __name__ == '__main__':
    unittest.main()
