"""Frozen and reversed clips, the volume line, loudness and the cover, in a real project."""
import tests._isolation  # Must precede application imports.
import io
import json
from pathlib import Path
import subprocess
import unittest

import imageio_ffmpeg
import numpy as np
from PIL import Image

import captions_live
import clip_copies
import creator_composition
from tests import test_captions

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def sound_of(path):
    raw = subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-ac', '1', '-ar', '8000', '-f', 'f32le', '-'], capture_output=True, check=True).stdout
    return np.frombuffer(raw, '<f4')


def light_at(path, second):
    raw = subprocess.run([FFMPEG, '-v', 'error', '-ss', str(second), '-i', str(path), '-frames:v', '1', '-vf', 'scale=1:1,format=gray', '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout
    return raw[0]


class ClipCopyTests(test_captions.CaptionWorkflowTests):
    """A clip that gets brighter for 5 seconds, with a tone that starts after 3 seconds."""
    # Only the checks below run here, not the ones of the class that prepares the app.

    def setUp(self):
        super().setUp()
        self.clip = self.root / 'brighter.mp4'
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', "color=black:s=160x120:r=25:d=5,geq=lum='16+T*40':cb=128:cr=128", '-f', 'lavfi', '-i', "aevalsrc='if(gte(t,3),0.5*sin(2*PI*440*t),0)':d=5",
                        '-c:v', 'libx264', '-crf', '10', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(self.clip)], capture_output=True, check=True)
        self.pid = self.j(self.client.post('/api/captions', data={'video': (io.BytesIO(self.clip.read_bytes()), 'brighter.mp4')}))['id']
        self.project = self.wait(self.pid)
        self.folder = self.root / 'library' / 'Caption Projects' / self.pid

    def change(self, sequence=None, **settings):
        sent = {**self.project['studio']['settings'], **settings, **({'sequence': sequence} if sequence is not None else {})}
        answer = self.client.post(f'/api/captions/{self.pid}/composition', data={'revision': self.project['revision'], 'settings': json.dumps(sent)})
        if answer.status_code < 300:
            self.project = self.wait(self.pid)
        return answer

    def export(self, **options):
        self.assertEqual(self.client.post(f'/api/captions/{self.pid}/render', json=options).status_code, 202)
        self.project = self.wait(self.pid)
        return self.folder / self.project['last_render'] if self.project.get('last_render') else None

    def own(self, start, duration):
        return dict(asset='background', duration=duration, source_start=start, linked=True)

    def test_a_frozen_picture_in_the_middle(self):
        cue = dict(id='caption-one', start=1.5, end=3, text='one line over the pause', words=[])
        kept = self.client.put('/api/captions/' + self.pid, json={**self.project, 'cues': [cue, dict(id='caption-two', start=4, end=4.8, text='later', words=[])]})
        self.assertEqual(kept.status_code, 200, kept.data)
        self.project = self.wait(self.pid)
        self.change([self.own(0, 2), dict(name='still', duration=2, make=dict(kind='freeze', asset='background', second=2)), self.own(2, 3)])
        kinds = [self.project['studio']['assets'][clip['asset']]['kind'] for clip in self.project['studio']['settings']['sequence']]
        self.assertEqual((kinds, self.project['duration']), (['video', 'image', 'video'], 7))
        self.assertEqual([(cue['start'], cue['end']) for cue in self.project['cues']], [(1.5, 5), (6, 6.8)], 'the line goes on over the pause, the next one moves')
        video = self.export()
        lights = [light_at(video, second) for second in (0.5, 2.2, 3.8, 6.5)]
        self.assertLess(abs(lights[1] - lights[2]), 3)
        self.assertTrue(lights[0] < lights[1] - 20 and lights[3] > lights[2] + 40, lights)
        heard = np.abs(sound_of(video))
        self.assertLess(heard[2 * 8000:int(4.8 * 8000)].max(), 0.02, 'silent while the picture stands still')
        self.assertGreater(heard[int(5.3 * 8000):int(6.5 * 8000)].max(), 0.3)

    def test_backwards_with_its_sound(self):
        self.change([dict(name='turned', duration=5, make=dict(kind='reverse', asset='background', second=0, length=5))], background_volume=1, loop=False)
        clip = self.project['studio']['settings']['sequence'][0]
        made = self.folder / self.project['studio']['assets'][clip['asset']]['file']
        lights = [light_at(made, second) for second in (0.1, 1.9, 2.1, 4.8)]
        self.assertEqual(lights, sorted(lights, reverse=True))
        self.assertGreater(lights[0] - lights[-1], 120)
        heard = np.abs(sound_of(made))
        self.assertGreater(heard[8000:14000].max(), 0.3)
        self.assertLess(heard[int(2.3 * 8000):].max(), 0.02)
        self.assertAlmostEqual(len(heard) / 8000, 5, delta=.1)
        self.assertEqual([path.name for path in self.folder.glob('.working_*')], [])

    def test_what_cannot_be_made_is_refused(self):
        for make in (dict(kind='freeze', asset='nothing', second=1), dict(kind='melt', asset='background', second=1), dict(kind='reverse', asset='background', second=0, length=0), dict(kind='freeze', asset='background', second=60)):
            before = len(list(self.folder.iterdir()))
            self.assertEqual(self.change([dict(name='x', duration=1, make=make)]).status_code, 400, make)
            self.assertEqual(len(list(self.folder.iterdir())), before, 'nothing is left behind')

    def test_volume_line_in_the_export_and_the_waveform(self):
        points = [[3000, 100], [4000, 0]]
        self.change([self.own(2, 3)], volume_line=json.dumps(points))
        self.assertEqual(self.project['studio']['settings']['volume_line'], '[[3000,100],[4000,0]]')
        self.client.put('/api/captions/' + self.pid, json={**self.project, 'cues': [dict(start=.1, end=.5, text='x', words=[])]})
        heard = np.abs(sound_of(self.export()))
        loud = [heard[int(second * 8000):int((second + .1) * 8000)].max() for second in (1.05, 1.5, 2.2)]  # the clip begins at second 2 of its file
        self.assertTrue(loud[0] > 0.3 and 0.4 < loud[1] / loud[0] < 0.62 and loud[2] < 0.03, loud)
        peaks = captions_live.peaks(self.project['studio'], self.folder)
        self.assertLess(max(peaks[int(len(peaks) * .7):]), 0.05)
        for bad in ('[[1]]', '[[5,1],[5,2]]', '[[0,300]]', '[[0,1.5]]', 'x', json.dumps([[n, 1] for n in range(50)])):
            with self.assertRaises(ValueError, msg=bad):
                creator_composition.volume_points(bad)

    def test_loudness_and_the_cover(self):
        found = self.client.get(f'/api/captions/{self.pid}/loudness').json
        self.assertEqual(set(found), {'audio', 'background'})
        self.assertTrue(-20 < found['audio'] < -5, found)
        silent = self.root / 'silent.wav'
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'anullsrc=d=1', str(silent)], capture_output=True, check=True)
        self.assertIsNone(clip_copies.loudness(silent))
        before = self.project.get('last_render')
        self.export(cover=True, start=4)
        self.assertEqual((self.project.get('last_render'), self.project['exports']), (before, []), 'a cover is no export of the video')
        cover = Path(self.project['last_export_path'])
        self.assertEqual((cover.name, cover.parent.name), ('brighter cover.jpg', 'Captions Studio'))
        picture = Image.open(cover).convert('L')
        self.assertAlmostEqual(picture.getpixel((80, 60)), (160) * 255 / 219, delta=8)


for name in dir(test_captions.CaptionWorkflowTests):
    if name.startswith('test_'):
        setattr(ClipCopyTests, name, None)  # they run in their own file


if __name__ == '__main__':
    unittest.main()
