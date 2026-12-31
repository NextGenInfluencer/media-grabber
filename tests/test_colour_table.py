"""Colour changes: the sums, the settings as text, the filters' tables, and that FFmpeg applies them."""
import tests._isolation  # Must precede application imports.
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import imageio_ffmpeg
import numpy as np

import colour_table
import composition_render
import creator_composition as model

EXAMPLES = json.loads((Path(__file__).parent / 'fixtures' / 'colour_examples.json').read_text(encoding='utf-8'))


def run_ffmpeg(args, sent=None, cwd=None):
    result = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', *args], input=sent, capture_output=True, cwd=cwd)
    if result.returncode:
        raise AssertionError(result.stderr.decode('utf-8', 'replace')[-600:])
    return result.stdout


class ColourTableTests(unittest.TestCase):
    def test_examples_shared_with_the_preview(self):
        for example in EXAMPLES['examples']:
            grade = colour_table.parse(example['grade'])
            self.assertEqual(colour_table.text_of(grade), example['grade'])
            np.testing.assert_allclose(colour_table.apply(EXAMPLES['colours'], grade), example['out'], atol=2e-5)
        np.testing.assert_allclose(colour_table.apply(EXAMPLES['colours'], {}), EXAMPLES['colours'], atol=1e-9)

    def test_only_sound_settings_are_taken(self):
        self.assertEqual(colour_table.parse('{"shadows":0,"fade":5}'), {'fade': 5})
        self.assertEqual((colour_table.parse(''), colour_table.text_of({})), ({}, ''))
        for bad in ('{', '[]', '{"shadows":101}', '{"shadows":0.5}', '{"shadows":true}', '{"other":1}', '{"hsl":[[1,2,3]]}', '{"curves":{"all":[[0,0]]}}',
                    '{"curves":{"all":[[9,0],[9,5]]}}', '{"curves":{"pink":[[0,0],[255,255]]}}', '{"wheels":{"low":[1,2]}}', 7, 'x' * 5000):
            with self.assertRaises(ValueError, msg=bad):
                colour_table.parse(bad)
        self.assertEqual(colour_table.checked_match([1000, 900, 1100, 0, -20, 30]), [1000, 900, 1100, 0, -20, 30])
        for bad in ([1000] * 5, [100, 900, 1100, 0, 0, 0], [1000, 1000, 1000, 0, 0, 1001], 'match'):
            with self.assertRaises(ValueError, msg=bad):
                colour_table.checked_match(bad)

    def test_every_filter_has_a_table(self):
        colour_table._known.clear()
        tables = colour_table.filter_tables(run_ffmpeg)
        each = colour_table.SIZE ** 3 * 3
        self.assertEqual(len(tables), each * len(model.VIDEO_FILTERS))
        self.assertIs(colour_table.filter_tables(None), tables, 'worked out once')
        plain = np.frombuffer(tables[:each], 'uint8').astype(int)
        self.assertLessEqual(np.abs(plain - np.round(colour_table.identity() * 255).ravel()).max(), 3)
        grey = np.frombuffer(tables[each * list(model.VIDEO_FILTERS).index('bw'):][:each], 'uint8').reshape(-1, 3).astype(int)
        self.assertLessEqual((grey.max(axis=1) - grey.min(axis=1)).max(), 2)
        self.assertEqual(colour_table.colour_steps(model.VIDEO_FILTERS['vhs']), 'eq=contrast=1.16:saturation=1.12:brightness=-0.02')

    def exported(self, folder, **settings):
        """The middle of the first picture of an export of a plain orange clip."""
        clips = settings.pop('clips', [])
        studio = {'assets': {'audio': dict(file='clip.mp4', kind='video', duration=1, has_audio=False), 'background': dict(file='clip.mp4', kind='video')},
                  'settings': model.validate({'end': 1, 'sequence': clips, **settings}, 1)}
        run_ffmpeg(['-y', *composition_render.render_args(studio, folder, 'out.mp4', matrix='bt709')], cwd=folder)
        picture = run_ffmpeg(['-i', 'out.mp4', '-frames:v', '1', '-vf', 'scale=in_color_matrix=bt709:out_range=pc:flags=accurate_rnd+full_chroma_int,format=rgb24,crop=8:8', '-f', 'rawvideo', '-'], cwd=folder)
        return np.frombuffer(picture, 'uint8').reshape(8, 8, 3)[4, 4] / 255

    def test_the_export_shows_what_the_table_says(self):
        orange = np.array([0.8, 0.5, 0.2])
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            run_ffmpeg(['-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '1080x1920', '-r', '10', '-i', '-', '-vf', 'scale=out_color_matrix=bt709:out_range=tv,format=yuv420p',
                        '-c:v', 'libx264', '-crf', '8', '-colorspace', 'bt709', 'clip.mp4'], bytes((204, 128, 51)) * (1080 * 1920 * 10), cwd=folder)
            np.testing.assert_allclose(self.exported(folder), orange, atol=0.02)
            self.assertFalse(list(folder.glob('*.cube')), 'without a change there is no table')
            grade = '{"temperature":-60,"shadows":40,"hsl":[[0,0,0],[60,-40,0],[0,0,0],[0,0,0],[0,0,0],[0,0,0],[0,0,0],[0,0,0]]}'
            np.testing.assert_allclose(self.exported(folder, grade=grade), colour_table.apply([orange], colour_table.parse(grade))[0], atol=0.03)
            np.testing.assert_allclose(self.exported(folder, grade='{"clarity":80}'), orange, atol=0.02, err_msg='nothing stands out in a plain picture')
            clip = dict(asset='background', duration=1, match=[500, 1200, 1000, 0, 0, 300])
            np.testing.assert_allclose(self.exported(folder, clips=[clip]), [0.4, 0.6, 0.5], atol=0.03)
            for number in range(12):
                colour_table.write(folder, [[number / 20] * 3])
            self.assertGreater(len(list(folder.glob('colours_*.cube'))), 12, 'an export of many clips needs all of its tables')
            for table in folder.glob('colours_*.cube'):
                os.utime(table, (1, 1))
            colour_table.write(folder, [[1, 1, 1]])
            self.assertEqual(len(list(folder.glob('colours_*.cube'))), colour_table.TABLES_KEPT)

    def test_a_slow_filter_looks_the_same_from_its_table(self):
        with tempfile.TemporaryDirectory() as name:
            folder, slow = Path(name), []
            source = ['-f', 'lavfi', '-i', 'testsrc2=s=320x568:r=1:d=1,format=gbrp,eq=saturation=0.6,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=range=tv:colorspace=bt709']
            for name, chain in model.VIDEO_FILTERS.items():
                quick = colour_table.filter_steps(folder, name, chain, 'bt709')
                if quick == chain:
                    continue
                slow.append(name)
                shown = [np.frombuffer(run_ffmpeg([*source, '-vf', f'{steps},setparams=range=tv:colorspace=bt709,scale=in_color_matrix=bt709:out_range=pc,format=rgb24', '-frames:v', '1', '-f', 'rawvideo', '-'],
                                                  cwd=folder), 'uint8').astype(int) for steps in (chain, quick)]
                self.assertLess(np.abs(shown[0] - shown[1]).mean(), 2.5, name)
            self.assertEqual(slow, ['cyberpunk', 'warm', 'cool', 'teal_orange', 'vaporwave', 'noir'])


if __name__ == '__main__':
    unittest.main()
