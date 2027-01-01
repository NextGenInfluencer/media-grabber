"""Words behind the person (person_mask.py and its part of composition_render.py), with a stand-in for the model."""
import tests._isolation  # Must precede application imports.
import contextlib
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import cv2
import imageio_ffmpeg
import numpy as np

import person_mask
from tests import test_caption_layer_routes as routes

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


class RedIsThePerson:
    """Finds whatever is red."""
    card, looked = False, 0

    def forget(self):
        pass

    def ready(self, picture):
        return picture

    def __call__(self, picture):
        type(self).looked += 1
        return ((picture[..., 2].astype(int) - picture[..., 1] > 90) * 255).astype(np.uint8)


def own(begin, end, speed=1.0):
    return dict(asset='background', name='v', duration=round((end - begin) / speed, 3), speed=speed, source_start=float(begin), linked=True)


class SpanTests(unittest.TestCase):
    def test_spans(self):
        self.assertEqual(person_mask.joined([[4, 5], [0, 1], [1, 2], [2.5, 3], [7, 7]], 0.6), [[0, 3], [4, 5]])
        self.assertEqual(person_mask.without([0, 10], [[2, 3], [9, 12]]), [[0, 2], [3, 9]])
        self.assertEqual(person_mask.without([2, 3], [[0, 5]]), [])

    def test_only_the_seconds_with_words_behind_the_person_are_looked_at(self):
        cues = [dict(start=0.0, end=1.0, text='a'), dict(start=9.0, end=10.0, text='b', style_override={'behind': True})]
        project = dict(style={}, cues=cues, duration=20.0, layers=[dict(start=15.0, duration=2.0, behind=True), dict(start=3.0, duration=1.0, behind=True, hidden=True)])
        self.assertEqual(person_mask.times_behind(project), [[8.7, 10.3], [14.7, 17.3]])

    def test_each_row_has_its_own_switch(self):
        from captions import DEFAULT_STYLE
        style = {**DEFAULT_STYLE, 'track_mode': 'both', 'romanize': True}
        self.assertEqual(person_mask.rows_behind(style), [])
        self.assertEqual(person_mask.rows_behind({**style, 'rows': {'translation': {'behind': True}}}), ['translation'])
        self.assertEqual(person_mask.rows_behind({**style, 'behind': True, 'rows': {'translation': {'behind': False}}}), ['original', 'romanized'])


class FinderTests(unittest.TestCase):
    """The model itself is not here: a stand-in for onnxruntime whose graphics card does not work, or stops after a while."""

    def runtime(self, works):
        kinds = []

        class Value:
            def __init__(self, held):
                self.held = held

            def numpy(self):
                return self.held

            @staticmethod
            def ortvalue_from_numpy(held, *place):
                if place and place[0] == 'cuda' and len(kinds) == 1 and works[0] <= 0:
                    raise RuntimeError('CUDA failure 100')
                return Value(held)

        class Session:
            def __init__(self, path, options, providers):
                kinds.append((Path(path).name, providers[0]))

            def io_binding(self):
                return MagicMock(get_outputs=lambda: [Value(np.full((1, 1, 64, 64), 0.5, np.float16))] * 6)

            def run_with_iobinding(self, bound):
                works[0] -= 1

            def run(self, names, given):
                assert given['src'].dtype == np.float32
                return [np.full((1, 1, 64, 64), 1.0, np.float32)] * 6
        return SimpleNamespace(OrtValue=Value, InferenceSession=Session, SessionOptions=SimpleNamespace), kinds

    def test_the_processor_takes_over(self):
        for works, answers in ((0, [255, 255, 255]), (2, [128, 255, 255]), (9, [128, 128, 128])):
            runtime, kinds = self.runtime([works])
            with self.subTest(works), patch.dict('sys.modules', onnxruntime=runtime), patch.object(person_mask, 'select_providers', return_value=['CUDAExecutionProvider', 'CPUExecutionProvider']), \
                    patch.object(person_mask.models, 'ensure', return_value='x/rvm_mobilenetv3_fp16.onnx'), patch.object(person_mask.log, 'warning'):
                finder = person_mask.Finder()
                ready = finder.ready(np.zeros((64, 64, 3), np.uint8))
                self.assertEqual([int(finder(ready)[0, 0]) for _ in range(3)], answers)
                self.assertEqual(finder.card, works == 9)
                self.assertEqual(kinds[-1], ('rvm_mobilenetv3_fp16.onnx', 'CUDAExecutionProvider') if works == 9 else ('rvm_mobilenetv3_fp32.onnx', 'CPUExecutionProvider'))


class PersonRouteTests(unittest.TestCase):
    """The way of a video through the app: words over it, the cut-out, later changes of the clips, and the export."""

    def setUp(self):
        self.help = routes.LayerRouteTests('setUp')
        self.help.setUp()
        self.addCleanup(self.help.doCleanups)
        for patched in (patch.object(person_mask, 'Finder', RedIsThePerson), patch.object(person_mask.models, 'ensure', return_value='model'),
                        patch.object(person_mask.models, 'installed', return_value=True), patch.object(person_mask.gpu, 'lease', lambda *a, **k: contextlib.nullcontext())):
            patched.start()
            self.addCleanup(patched.stop)
        RedIsThePerson.looked = 0

    def project(self, person=True):
        file = self.help.root / 'v.mp4'
        square = "[0][1]overlay=x='60+30*t':y=20" if person else '[0]null'
        subprocess.run([FFMPEG, '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=0x104080:size=320x180:rate=30:duration=4', '-f', 'lavfi', '-i', 'color=0xd01818:size=90x140:rate=30:duration=4',
                        '-filter_complex', square, '-c:v', 'libx264', '-crf', '10', '-pix_fmt', 'yuv420p', str(file)], check=True)
        import io
        self.help.pid = self.help.client.post('/api/captions', data={'video': (io.BytesIO(file.read_bytes()), 'v.mp4')}).json['id']
        self.help.project = self.help.wait()
        self.folder = self.help.root / 'library' / 'Caption Projects' / self.help.pid
        cues = [dict(id=f'cue_{number:08d}', start=float(number), end=number + 1.0, text='MMMMMMMM', words=[]) for number in range(4)]
        self.help.save(cues=cues, style={**self.help.project['style'], 'behind': True, 'size': 24, 'color': '#ffffff', 'outline': 0, 'position': 70, 'font': 'Arial'})
        self.compose()

    def compose(self, **settings):
        project = self.help.project
        said = self.help.client.post(f'/api/captions/{self.help.pid}/composition', data={'revision': project['revision'], 'settings': json.dumps({**project['studio']['settings'], **settings})})
        self.assertLess(said.status_code, 300, said.json)
        self.help.project = self.help.wait()

    def ask(self, **sent):
        return self.help.client.post(f'/api/captions/{self.help.pid}/person', json=sent)

    def find(self):
        said = self.ask(revision=self.help.project['revision'])
        self.assertEqual(said.status_code, 202, said.json)
        self.help.project = self.help.wait()

    def pictures(self):
        said = self.help.client.post(f'/api/captions/{self.help.pid}/render', json={'quality': 'high', 'revision': self.help.project['revision']})
        self.assertEqual(said.status_code, 202, said.json)
        self.help.project = self.help.wait()
        video, found = cv2.VideoCapture(str(self.folder / self.help.project['last_render'])), []
        while (read := video.read())[0]:
            found.append(read[1].astype(int))
        video.release()
        self.assertTrue(found, self.help.project['status'])
        return found

    def check(self, found):
        """The words show beside the person, and nowhere on the person. The person is one upright block, so a word on it would leave a hole."""
        for number in range(5, len(found), 17):
            picture = found[number]
            red, white = (picture[..., 2] - picture[..., 1] > 90), picture.min(2) > 200
            self.assertGreater(white.mean(), 0.01, number)
            rows, columns = np.where(red)
            top, bottom, left, right = rows.min(), rows.max(), columns.min(), columns.max()
            edge = max(3, (right - left) // 20)
            inside = red[top + edge:bottom - edge, left + edge:right - edge]
            self.assertGreater(inside.mean(), 0.995, number)

    def test_the_words_stay_behind_after_every_change_of_the_clips(self):
        self.project()
        first = self.ask(estimate=True).json
        self.assertTrue(first['seconds'] > 0 and first['installed'])
        self.find()
        self.assertEqual(self.help.project['status'], 'Your words are behind the person now.')
        self.assertEqual(self.ask(estimate=True).json['seconds'], 0)
        self.check(self.pictures())
        looked = RedIsThePerson.looked
        self.compose(sequence=[own(2, 4), own(0, 1, .5)])  # cut, put in another order, and slowed down
        self.check(self.pictures())
        self.compose(shape='square', zoom=.1)
        self.check(self.pictures())
        glide = dict(size=1, x=50, y=50, to=dict(size=1.3, x=30, y=60), ease='soft')
        self.compose(shape='landscape', zoom=0, sequence=[{**own(0, 2), 'frame': dict(size=1.2, x=40, y=50)}, {**own(2, 4), 'frame': glide}])  # larger, and gliding
        self.check(self.pictures())
        self.assertEqual(RedIsThePerson.looked, looked)  # none of it had to be looked at again

    def test_a_layer_behind_and_words_in_front(self):
        self.project()
        self.help.save(style={**self.help.project['style'], 'behind': False})
        self.assertEqual(self.ask(estimate=True).json['seconds'], 0)
        found = self.pictures()[20]
        red = found[..., 2] - found[..., 1] > 90
        rows, columns = np.where(red)
        self.assertLess(red[rows.min():rows.max(), columns.min():columns.max()].mean(), 0.95)  # the words lie on the person

    def test_the_export_finds_what_is_missing_by_itself(self):
        self.project()
        self.check(self.pictures())
        self.assertGreater(RedIsThePerson.looked, 0)

    def test_a_copy_of_the_project_has_the_person_too(self):
        self.project()
        self.find()
        looked = RedIsThePerson.looked
        copy = self.help.client.post(f'/api/captions/{self.help.pid}/duplicate', json={'revision': self.help.project['revision']}).json
        self.help.pid, self.help.project, self.folder = copy['id'], copy, self.folder.with_name(copy['id'])
        self.assertEqual(self.ask(estimate=True).json['seconds'], 0)
        self.check(self.pictures())
        self.assertEqual(RedIsThePerson.looked, looked)

    def test_nobody_there(self):
        self.project(person=False)
        self.find()
        self.assertIn('No person was found', self.help.project['status'])
        self.assertEqual(self.ask(estimate=True).json['people'], 'nobody')
        self.assertGreater((self.pictures()[20].min(2) > 200).mean(), 0.05)  # the words are there, in front

    def test_only_the_new_words_are_looked_at(self):
        self.project()
        cues, style = self.help.project['cues'], {**self.help.project['style'], 'behind': False}
        self.help.save(cues=[{**cues[0], 'style_override': {'behind': True}}, *cues[1:]], style=style)
        self.find()
        first = RedIsThePerson.looked
        self.assertLess(first, 60)
        self.help.save(cues=[{**cue, 'style_override': {'behind': True}} for cue in cues], style=style)
        self.find()
        self.assertLess(RedIsThePerson.looked, 130)  # 120 pictures in all, so the first ones were not done twice
        self.check(self.pictures())

    def test_the_page_may_load_the_view_and_old_masks_go(self):
        self.project()
        self.find()
        entry = next(iter(self.help.project['person'].values()))
        with self.help.client.get(f'/api/captions/{self.help.pid}/media/{entry["view"]}') as sent:
            self.assertEqual(sent.status_code, 200)
        (self.folder / 'person_old.mp4').write_bytes(b'x')
        person_mask.forget_unused(self.help.project, self.folder, 9e12)
        self.assertFalse((self.folder / 'person_old.mp4').exists())
        self.assertTrue((self.folder / entry['mask']).is_file())


if __name__ == '__main__':
    unittest.main()
