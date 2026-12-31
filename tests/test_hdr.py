"""HDR videos get normal colours: the sums, the filter steps, and every way a video comes into Captions Studio."""
import tests._isolation  # Must precede application imports.
from pathlib import Path
import subprocess
import tempfile
import unittest

import imageio_ffmpeg
import numpy as np

import app_local
import export_size
import hdr
import media_tools

# What is stored in the HDR clip, as HLG values, and what a normal video should show for it.
STORED = np.array([[0.75, 0.75, 0.75], [0.5, 0.5, 0.5], [0.2, 0.2, 0.2], [0.62, 0.45, 0.35]])
WIDE, HIGH = 160, 320


def run_ffmpeg(args, cwd=None, progress=None, sent=None):
    result = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-y', *map(str, args)], input=sent, capture_output=True, cwd=cwd)
    if result.returncode:
        raise AssertionError(result.stderr.decode('utf-8', 'replace')[-600:])
    return result.stdout


def hdr_clip(path, kind=hdr.HLG, seconds=1, sound=True):
    """Four stripes of known HDR colours, stored as a phone does it."""
    picture = np.repeat(np.repeat(np.round(STORED * 65535).astype('<u2')[:, None, None], HIGH // len(STORED), axis=1), WIDE, axis=2)
    run_ffmpeg(['-f', 'rawvideo', '-pix_fmt', 'rgb48le', '-s', f'{WIDE}x{HIGH}', '-r', '30', '-i', '-', *(['-f', 'lavfi', '-i', 'sine=440:r=48000'] if sound else []), '-t', seconds,
                '-vf', f'loop=-1:1,scale=out_color_matrix=bt2020:out_range=tv,format=yuv420p10le,setparams=range=tv:colorspace=bt2020nc:color_primaries=bt2020:color_trc={kind}',
                '-c:v', 'libx265', '-preset', 'ultrafast', '-crf', '8', '-x265-params', 'log-level=error', '-tag:v', 'hvc1', '-c:a', 'aac', path], sent=picture.tobytes())


def stripes(path, *before):
    """The colours of the four stripes, as a player shows a video that is marked as a normal one."""
    raw = run_ffmpeg([*before, '-i', path, '-frames:v', '1', '-vf', f'scale={WIDE}:{HIGH}:in_color_matrix=bt709:out_range=pc,format=rgb24', '-f', 'rawvideo', '-'])
    picture = np.frombuffer(raw, np.uint8).reshape(len(STORED), -1, WIDE, 3)
    return picture[:, 8:-8, 16:-16].reshape(len(STORED), -1, 3).mean(axis=1)


class HdrTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=tests._isolation.DATA_ROOT)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def assert_normal(self, path, kind=hdr.HLG):
        self.assertIsNone(hdr.kind_of(path))
        wanted = hdr.normal_colours(STORED, kind) * 255
        np.testing.assert_allclose(stripes(path), wanted, atol=5)

    def test_light_and_dark(self):
        grey = lambda value, kind: hdr.normal_colours([[value] * 3], kind)[0] * 255
        for kind, white, middle, brightest in ((hdr.HLG, 0.75, 0.38, 1), (hdr.PQ, 0.5807, 0.38, 0.7518)):
            self.assertAlmostEqual(grey(white, kind)[0], 230, delta=2)  # white paper is nearly white, with room for what is brighter
            self.assertAlmostEqual(grey(middle, kind)[0], 109, delta=4)
            np.testing.assert_allclose(grey(brightest, kind), 255, atol=1)
            np.testing.assert_allclose(grey(0, kind), 0, atol=1)
        self.assertAlmostEqual(grey(1, hdr.PQ)[0], 255, delta=0.1)
        ladder = hdr.normal_colours(np.repeat(np.linspace(0, 1, 200)[:, None], 3, axis=1), hdr.HLG)
        self.assertTrue((np.diff(ladder[:, 0]) >= 0).all())
        np.testing.assert_allclose(ladder[:, 0], ladder[:, 2], atol=1e-3)  # grey stays grey
        self.assertTrue(np.isfinite(hdr.normal_colours([[1, 0, 0], [0, 1, 0], [0, 0, 1]], hdr.PQ)).all())

    def test_steps(self):
        for kind in (hdr.HLG, hdr.PQ):
            clip = self.folder / f'{kind}.mov'
            hdr_clip(clip, kind)
            self.assertEqual(hdr.kind_of(clip), kind)
            run_ffmpeg(['-i', clip.name, '-vf', ','.join(hdr.steps(clip, self.folder)), '-c:v', 'libx264', '-qp', '0', 'out.mp4'], self.folder)
            self.assert_normal(self.folder / 'out.mp4', kind)
        self.assertEqual(hdr.steps(self.folder / 'out.mp4', self.folder), [])
        with hdr.for_command(clip, 'hflip') as (picture, folder):
            self.assertTrue(picture[1].endswith(',hflip') and list(Path(folder).glob('*.cube')))
        with hdr.for_command(self.folder / 'out.mp4') as (picture, _):
            self.assertEqual(picture, [])

    def test_a_clip_that_was_copied_in(self):
        clip, reported = self.folder / 'clip.mov', []
        hdr_clip(clip)
        settled = hdr.settle(clip, run_ffmpeg, reported.append)
        self.assertEqual((settled.name, clip.exists()), ('clip.mp4', False))
        self.assert_normal(settled)
        facts = export_size.inspect(settled)
        self.assertEqual((facts['width'], facts['height'], facts['sound']), (WIDE, HIGH, 'aac'))
        self.assertAlmostEqual(reported[0], 1, delta=0.1)
        self.assertEqual([path.name for path in self.folder.iterdir()], ['clip.mp4'])
        self.assertEqual(hdr.settle(settled, None), settled)  # a normal one is left alone

        def fails(*_, **__):
            raise ValueError('stopped')
        hdr_clip(clip, sound=False)
        with self.assertRaises(ValueError):
            hdr.settle(clip, fails)
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), ['clip.mov', 'clip.mp4'])


    def test_media_tools_and_saved_frames(self):
        clip = Path(app_local.DEFAULT_SAVE_DIR) / 'phone clip.mov'
        hdr_clip(clip)
        self.addCleanup(clip.unlink)
        for form in ({'format': 'mp4', 'resolution': 'none'}, {'format': 'mp4_hevc'}, {'format': 'webm'}):
            with self.subTest(form=form), tempfile.TemporaryDirectory(dir=self.folder) as working:
                saved = media_tools.export_file(str(clip), media_tools.read_choices(form), str(self.folder), form['format'], working)
                self.assertIsNone(hdr.kind_of(saved))
                np.testing.assert_allclose(stripes(saved), hdr.normal_colours(STORED, hdr.HLG) * 255, atol=6)
        still = self.folder / 'still.png'
        self.assertTrue(app_local.extract_first_frame(str(clip), str(still)))
        np.testing.assert_allclose(stripes(still), hdr.normal_colours(STORED, hdr.HLG) * 255, atol=5)


if __name__ == '__main__':
    unittest.main()
