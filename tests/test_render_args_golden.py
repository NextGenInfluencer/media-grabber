import tests._isolation  # Must precede application imports.
import json
from pathlib import Path
import unittest
from unittest import mock

import caption_layers
import creator_composition as comp

FIXTURE = Path(__file__).resolve().parent / 'fixtures' / 'render_args_golden.json'


def _stub_encoder(codec='h264', quality='high'):
    # The real choice depends on the machine's GPU, so the recorded commands use a fixed stand-in.
    return ['-c:v', f'stub-{codec}', '-quality', quality]


class RenderArgsGoldenTests(unittest.TestCase):
    """The export command for a spread of recorded projects must stay exactly as recorded.

    The cases come from ``tools/render_args_golden.py``. A deliberate change to an export means
    rebuilding the fixture with that tool and reading the diff.
    """

    @classmethod
    def setUpClass(cls):
        recorded = json.loads(FIXTURE.read_text(encoding='utf-8'))
        cls.cases, cls.layer_files = recorded['cases'], recorded['layer_files']

    def _render(self, case):
        clean = comp.validate(case['settings'], case['source_duration'])
        studio = comp.schema(case['assets'], clean, {})
        keywords = dict(case['keywords'])
        if 'output_size' in keywords:
            keywords['output_size'] = tuple(keywords['output_size'])
        layers = caption_layers.validate(case['layers'], self.layer_files, clean['end'] - clean['start'] + clean['offset'])
        # A filter's table is worked out by FFmpeg and named after what is in it, so the recorded commands name the filter itself.
        with mock.patch('assets.hwaccel.get_video_encoder_args', _stub_encoder), mock.patch('colour_table.filter_steps', lambda folder, name, chain, matrix: chain):
            return comp.render_args(studio, FIXTURE.parent, 'out.mp4', layers=layers, layer_media=self.layer_files, **keywords)

    def test_recorded_projects_render_the_recorded_command(self):
        self.assertGreaterEqual(len(self.cases), 40)
        for number, case in enumerate(self.cases):
            with self.subTest(case=number):
                self.assertEqual(self._render(case), case['expected'])

    def test_recorded_projects_cover_every_kind_of_track(self):
        # A fixture that lost its variety would pin nothing, so check the spread it claims.
        graphs = [case['expected'][case['expected'].index('-filter_complex') + 1] for case in self.cases]
        for marker in ('[layer0]', '[layer4]', 'crop=iw*', '-stream_loop', '[music]', '[ba]', 'xfade=', 'concat=n=', 'zoompan=', 'showwaves=',
                       'showfreqs=', 'anullsrc=', 'sidechaincompress=', 'color=c=', 'eval=frame', '[bg_mid]'):
            with self.subTest(marker=marker):
                joined = '\n'.join(' '.join(case['expected']) for case in self.cases)
                self.assertIn(marker, joined)
        self.assertTrue(all(graph.endswith('[out]') for graph in graphs))

    def test_a_machine_without_an_encoder_choice_still_gets_a_working_command(self):
        case = self.cases[0]
        studio = comp.schema(case['assets'], comp.validate(case['settings'], case['source_duration']), {})
        with mock.patch('assets.hwaccel.get_video_encoder_args', side_effect=RuntimeError('no encoder probe')):
            args = comp.render_args(studio, FIXTURE.parent, 'out.mp4')
        self.assertEqual(args[args.index('-c:v'):args.index('-pix_fmt')], ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18'])


if __name__ == '__main__':
    unittest.main()
