"""A clip's own zoom and position: what is accepted, and where the picture lands in the real export."""
import tests._isolation  # Must precede application imports.
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import imageio_ffmpeg
import numpy as np
from PIL import Image

import composition_render
import creator_composition as comp
import follow_clips

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
EXAMPLES = json.loads((Path(__file__).parent / 'fixtures' / 'frame_examples.json').read_text(encoding='utf-8'))['examples']
SPOTS = [(across, down) for across in (0.3, 0.5, 0.7) for down in (0.35, 0.5, 0.65)]
STILL = dict(size=1.5, x=30, y=60)
GLIDE = dict(size=1, x=50, y=50, to=dict(size=1.4, x=20, y=70), ease='even')
SOFT = dict(size=2, x=10, y=50, to=dict(size=1.2, x=90, y=50), ease='soft')


class FramingTests(unittest.TestCase):
    def test_the_same_sums_as_in_the_page(self):
        for frame, share, *expected in EXAMPLES:
            np.testing.assert_allclose([float(one) for one in comp.framing(frame, share)], expected, atol=1e-9)

    def test_only_a_framing_that_can_be_drawn_is_taken(self):
        clip = dict(asset='background', duration=2, speed=1, source_start=0)
        kept = comp.validate_sequence([{**clip, 'frame': {**SOFT, 'span': [0.25, 1], 'else': 1}}])[0]['frame']
        self.assertEqual(kept, {**SOFT, 'span': [0.25, 1]})
        self.assertEqual(comp.checked_frame(dict(size=2, x=1, y=2, ease='soft', span=[0, 1])), dict(size=2, x=1, y=2), 'a clip that stands still has no way')
        self.assertNotIn('frame', comp.validate_sequence([clip])[0])
        for wrong in (5, [1], dict(size=0.5), dict(size=5), dict(x=-1), dict(y=101), dict(size='big'), dict(size=float('nan')), {**GLIDE, 'to': 3}, {**GLIDE, 'to': dict(size=9)},
                      {**GLIDE, 'ease': 'wild'}, {**GLIDE, 'span': [0]}, {**GLIDE, 'span': [0, 2]}, {**GLIDE, 'span': 'x'}):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                comp.validate_sequence([{**clip, 'frame': wrong}])


class ExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory()
        cls.addClassCleanup(held.cleanup)
        cls.folder = Path(held.name)
        for name, (width, height) in dict(tall=(270, 480), wide=(640, 360)).items():
            down, across = np.mgrid[0:height, 0:width] + 0.5
            picture = 60 + sum(170 * np.exp(-((across - width * x) ** 2 + (down - height * y) ** 2) / 32) for x, y in SPOTS)
            Image.fromarray(picture.clip(0, 255).astype('u1')).convert('RGB').save(cls.folder / f'{name}.png')
            subprocess.run([FFMPEG, '-v', 'error', '-loop', '1', '-framerate', '30', '-i', f'{name}.png', '-t', '3', '-c:v', 'libx264', '-crf', '6', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', f'{name}.mp4'],
                           cwd=cls.folder, check=True)
        subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=mono', '-t', '3', 'a.wav'], cwd=cls.folder, check=True)

    def project(self, file, *frames, **settings):
        entry = dict(file=file, kind='image' if file.endswith('png') else 'video', length=3)
        assets = dict(audio=dict(file='a.wav', kind='audio', duration=3), background=entry, clip_b=entry)
        sequence = [dict(asset=key, duration=1.5, speed=1, source_start=0, **({'frame': frame} if frame else {})) for key, frame in zip(('background', 'clip_b'), frames)]
        return dict(settings=comp.validate({**comp.DEFAULTS, 'end': 3, 'shape': 'portrait', 'sequence': sequence, **settings}, 3), assets=assets)

    def pictures(self, studio, window=(0, 3), size=(270, 480)):
        inputs, graph, _ = composition_render.check_args(studio, self.folder, 'a.wav', window, output_size=size, matrix='bt709')
        made = subprocess.run([FFMPEG, '-v', 'error', *inputs.args, '-filter_complex', graph, '-map', '[out]', '-fps_mode', 'passthrough', '-pix_fmt', 'gray', '-f', 'rawvideo', '-'], cwd=self.folder, capture_output=True)
        self.assertEqual((made.returncode, made.stderr), (0, b''))
        return np.frombuffer(made.stdout, 'u1').reshape(-1, size[1], size[0]).astype(float)

    def furthest(self, studio, pictures, clip=0, first=0):
        """How many pixels the spots are away from where ``follow_clips`` says they are, which is also where the page shows them."""
        sums = follow_clips.Pictures(studio['settings'], studio['assets'], self.folder)
        sums.width, sums.height = 270, 480
        strip, off = sums.strips[clip], []
        for number in range(0, len(pictures), 4):
            at = (number + first) / 30
            if not strip.start + 1e-6 <= at + 1e-3 < strip.start + strip.duration - 0.05:
                continue
            scale, left, top = (float(np.ravel(one)[0]) for one in sums.lies(strip, np.array([at])))
            for across, down in SPOTS:
                x, y = left + across * strip.width * scale - 0.5, top + down * strip.height * scale - 0.5
                if not (16 < x < 254 and 16 < y < 464):
                    continue
                around = pictures[number][round(y) - 14:round(y) + 15, round(x) - 14:round(x) + 15]
                around, steps = np.maximum(0, around - np.median(around) - 12), np.arange(-14, 15)
                self.assertGreater(around.sum(), 50, f'no spot at {x:.0f}, {y:.0f} in picture {number}')
                off.append(max(abs((around * steps).sum() / around.sum() + round(x) - x), abs((around * steps[:, None]).sum() / around.sum() + round(y) - y)))
        self.assertGreater(len(off), 5)
        return max(off)

    def test_every_picture_lies_where_the_sums_say(self):
        for file, fit in (('wide.mp4', 'fill'), ('wide.mp4', 'fit'), ('wide.png', 'blur'), ('tall.png', 'fill'), ('wide.mp4', 'blur')):
            for name, frame, near in (('still', STILL, 1.1), ('glide', GLIDE, 0.1), ('soft', SOFT, 0.1), ('half', {**SOFT, 'span': [0.5, 1]}, 0.1)):
                with self.subTest(file=file, fit=fit, frame=name):
                    studio = self.project(file, frame, GLIDE, fit=fit)
                    pictures = self.pictures(studio)
                    self.assertEqual(len(pictures), 90)
                    self.assertLess(self.furthest(studio, pictures), near)
                    self.assertLess(self.furthest(studio, pictures, clip=1), 0.1)

    def test_a_slow_move_does_not_shake(self):
        studio = self.project('wide.mp4', dict(size=1, x=50, y=50, to=dict(size=1.05, x=50, y=50), ease='even'), None)
        pictures = self.pictures(studio, (0, 1.5))
        self.assertLess(self.furthest(studio, pictures), 0.06, 'whole pixels would be up to half a pixel off')

    def test_a_part_goes_on_where_the_part_before_it_ends(self):
        for changes in ('none', 'fade'):
            studio = self.project('wide.mp4', SOFT, GLIDE, sequence_transition=changes, sequence_transition_duration=0.2)
            whole = self.pictures(studio)
            for window in ((0.8, 1.4), (1.5, 3), (2.1, 2.7)):
                part = self.pictures(studio, window)
                self.assertLess(np.abs(part - whole[round(window[0] * 30):round(window[1] * 30)]).mean(), 0.3, (changes, window))

    def test_a_split_clip_looks_as_before(self):
        studio = self.project('wide.mp4', SOFT, None)
        halves = self.project('wide.mp4', SOFT, None)
        first, second = halves['settings']['sequence']
        halves['settings']['sequence'] = [{**first, 'duration': 0.5, 'frame': {**SOFT, 'span': [0, 1 / 3]}}, {**first, 'duration': 1, 'source_start': 0.5, 'frame': {**SOFT, 'span': [1 / 3, 1]}}, second]
        self.assertLess(np.abs(self.pictures(studio) - self.pictures(halves)).max(0).mean(), 1)

    def test_without_a_framing_nothing_changes(self):
        for fit in ('fill', 'fit', 'blur'):
            plain, framed = (self.project('wide.mp4', *frames, fit=fit) for frames in ((None, None), (dict(size=1, x=50, y=50),) * 2))
            commands = [composition_render.render_args(one, self.folder, 'o.mp4', output_size=(270, 480)) for one in (plain, framed)]
            self.assertEqual(*([word.replace('/100', '') for word in command] for command in commands))

    def test_two_people_who_are_stacked_keep_their_places(self):
        both = [self.project('wide.mp4', frame, None, fit='fill', follow=json.dumps(dict(who='split_screen', points={}))) for frame in (None, GLIDE)]
        commands = [composition_render.render_args(one, self.folder, 'o.mp4') for one in both]
        self.assertEqual(*commands)
        self.assertEqual(*(follow_clips.Pictures(one['settings'], one['assets'], self.folder).strips for one in both))

    def test_the_check_picture_of_one_moment(self):
        studio = self.project('wide.mp4', GLIDE, None)
        clip = {**comp.timeline(studio['settings'], studio['assets'])[0][0], 'passed': 0.75}
        self.assertEqual(composition_render.fitted(studio, (270, 480), self.folder, clip),
                         composition_render._fit(composition_render._plan(studio, self.folder, (270, 480)), segment={**clip, 'frame': dict(size=1.2, x=35.0, y=60.0)}))


if __name__ == '__main__':
    unittest.main()
