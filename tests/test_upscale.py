"""Picture upscaling: the sizes, the simple resize, the Real-ESRGAN runner, the check of this PC and the export."""
import tests._isolation  # noqa: F401  (must precede application imports)
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from flask import Flask
import imageio_ffmpeg
from PIL import Image, ImageCms

import app_local
import export_size
import job_process
import routes_ai
import upscale
from ai_core import catalog, gpu, hardware, models, paths
from ai_core.errors import AIUnavailable, ModelMissing
from tests._ai_support import IsolatedAIMixin, wait_for

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == 'nt'
DEVICE = '[0 NVIDIA GeForce RTX 3080]  queueC=2[8]  queueG=0[16]  queueT=1[2]'
PHOTO = {'size': 388_000, 'picture': True, 'codec': 'mjpeg', 'width': 1080, 'height': 1440, 'fps': 25.0,
         'whole': True, 'jpg': 400_000.0}


def _item(item_id, data, path, **extra):
    digest = hashlib.sha256(data).hexdigest()
    return {'id': item_id, 'kind': 'upscale', 'backend': 'realesrgan', 'roles': [], 'profiles': ['laptop'],
            'name': item_id, 'purpose': 'test', 'features': ['Upscale pictures'],
            'source': {'publisher': 'Test', 'url': 'https://example.invalid'},
            'files': [{'path': path, 'url': f'https://example.invalid/{item_id}', 'size_bytes': len(data), 'sha256': digest}],
            'size_bytes': len(data), 'sha256': digest,
            'license': {'name': 'Test', 'url': 'https://example.invalid/license', 'non_commercial': False},
            'vram_gb': 0, 'ram_gb': 1, 'local': True, 'companions': [], **extra}


def _gradient(size, mode='RGB'):
    return Image.linear_gradient('L').resize(size).convert(mode)


def _four_times(given):
    with Image.open(given['-i']) as picture:
        picture.resize((picture.width * 4, picture.height * 4), Image.Resampling.NEAREST).save(given['-o'])


class _Ended:
    """A program that has said its lines and ended."""

    def __init__(self, lines):
        self.stderr = iter(f'{line}\n' for line in lines)
        self.killed = False

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return False

    def kill(self):
        self.killed = True


class FakeProgram:
    """Stands in for the Real-ESRGAN program. Each start takes the next of ``runs``; the last one repeats.

    A run can give the ``lines`` the program says and what it ``makes``: by default the picture four
    times larger, None for no file, or a function that writes the file. Other programs start as usual.
    """

    def __init__(self, *runs):
        self.runs = list(runs) or [{}]
        self.commands, self.options, self.fed = [], [], []
        self._start = job_process.Popen

    def __call__(self, command, **options):
        if Path(command[0]).name != upscale.PROGRAM:
            return self._start(command, **options)
        run = self.runs[min(len(self.commands), len(self.runs) - 1)]
        self.commands.append(command)
        self.options.append(options)
        given = self.given(-1)
        with Image.open(given['-i']) as picture:
            self.fed.append((picture.size, picture.mode))
        makes = run.get('makes', _four_times)
        if makes:
            makes(given)
        return _Ended(run.get('lines', [DEVICE, '0.00%', '50.00%']))

    def given(self, index):
        command = self.commands[index]
        return dict(zip(command[1::2], command[2::2]))


class InstalledMixin(IsolatedAIMixin):
    """The program and the model are on this PC, as two small files."""
    WEIGHTS = b'weights ' * 64

    def setUp(self):
        super().setUp()
        self.use_catalog([
            _item(upscale.ENGINE, b'zip', 'downloads/realesrgan.zip', kind='engine', backend='engine',
                  install_root='engines', extract={'format': 'zip', 'to': 'realesrgan', 'needs': [upscale.PROGRAM, upscale.GRAPH]}),
            _item(upscale.MODEL, self.WEIGHTS, 'upscale-models/photo.bin', companions=[upscale.ENGINE],
                  generated_files=['upscale-models/photo.param'])])
        self.engine = paths.ENGINES_DIR / 'realesrgan'
        (self.engine / 'models').mkdir(parents=True)
        (self.engine / upscale.PROGRAM).write_bytes(b'program')
        (self.engine / upscale.GRAPH).write_text('graph')
        self.weights = paths.MODELS_DIR / 'upscale-models' / 'photo.bin'
        self.weights.parent.mkdir(parents=True)
        self.weights.write_bytes(self.WEIGHTS)
        self.work = self.root / 'work'
        self.work.mkdir()
        windows = self.root / 'Windows'
        (windows / 'System32').mkdir(parents=True)
        (windows / 'System32' / 'vulkan-1.dll').write_bytes(b'')
        self.swap(os, 'environ', os.environ | {'SystemRoot': str(windows)})
        self.swap(upscale, '_busy', lambda: False)

    def swap(self, owner, name, value):
        patcher = patch.object(owner, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def program(self, *runs):
        return self.swap(job_process, 'Popen', FakeProgram(*runs))

    def picture(self, name='photo.png', size=(60, 40), mode='RGB'):
        path = self.work / name
        _gradient(size, mode).save(path)
        return path


class SizeTests(unittest.TestCase):
    def test_a_size_choice_is_two_or_four_times(self):
        self.assertEqual([upscale.factor(value) for value in ('2x', '4x', 'off', None, '8x')], [2, 4, None, None, None])
        self.assertEqual(upscale.target_size(1080, 1440, 2), (2160, 2880))
        self.assertEqual(upscale.target_size(1080, 1440, 4), (4320, 5760))

    def test_the_long_side_stops_at_the_limit_and_nothing_gets_smaller(self):
        self.assertEqual(upscale.target_size(3072, 4096, 4), (6000, 8000))
        self.assertEqual(upscale.target_size(4096, 3072, 2), (8000, 6000))
        self.assertEqual(upscale.target_size(9000, 12000, 2), (9000, 12000))
        self.assertEqual(upscale.target_size(1, 5000, 4), (2, 8000))

    def test_the_model_gets_the_whole_picture_while_its_result_stays_reasonable(self):
        self.assertEqual(upscale._feed_size(1080, 1440, (4320, 5760)), (1080, 1440))
        self.assertEqual(upscale._feed_size(768, 1024, (1536, 2048)), (768, 1024))
        fed = upscale._feed_size(3072, 4096, (6000, 8000))
        self.assertEqual(fed, (1936, 2582))
        self.assertLessEqual(fed[0] * fed[1] * upscale.MODEL_SCALE ** 2, upscale.MODEL_MOST * 1.001)
        self.assertEqual(upscale._feed_size(20000, 20000, (40000, 40000)), (10000, 10000), 'never less than the result needs')

    def test_time_in_words(self):
        said = {3: 'about 5 seconds', 12: 'about 10 seconds', 44: 'about 45 seconds', 49: 'about 50 seconds',
                50: 'about a minute', 80: 'about a minute', 200: 'about 3 minutes'}
        self.assertEqual({seconds: upscale.time_words(seconds) for seconds in said}, said)


class SimpleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)

    def made(self, picture, times=2, target='larger.png', **options):
        source = self.work / options.pop('name', 'photo.png')
        picture.save(source, **options)
        upscale.run('simple', source, self.work / target, times)
        with Image.open(self.work / target) as result:
            result.load()
            return result

    def test_a_photo_keeps_its_colours_and_stands_upright(self):
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
        turned = Image.Exif()
        turned[0x0112] = 6  # the camera was held on its side
        result = self.made(_gradient((60, 40)), 2, 'larger.jpg', name='photo.jpg', icc_profile=profile, exif=turned)
        self.assertEqual((result.size, result.mode, result.format), ((80, 120), 'RGB', 'JPEG'))
        self.assertEqual(result.info.get('icc_profile'), profile)
        self.assertNotIn(0x0112, result.getexif())

    def test_every_kind_of_picture_comes_out_as_a_usual_one(self):
        self.assertEqual(self.made(_gradient((30, 20), 'L'), 4).mode, 'L')
        self.assertEqual(self.made(_gradient((30, 20), 'RGBA')).mode, 'RGBA')
        self.assertEqual(self.made(_gradient((30, 20), 'LA'), target='larger.jpg').mode, 'L')
        self.assertEqual(self.made(_gradient((30, 20), 'CMYK'), name='print.jpg').mode, 'RGB')
        clear = _gradient((30, 20), 'P')
        clear.info['transparency'] = 0
        self.assertEqual(self.made(clear, transparency=0).mode, 'RGBA')
        self.assertEqual(self.made(_gradient((30, 20), 'P')).mode, 'RGB')
        deep = self.made(Image.new('I;16', (30, 20), 40_000))
        self.assertEqual((deep.mode, deep.getpixel((0, 0))), ('L', 156))
        clear = _gradient((30, 20), 'RGBA')
        clear.putalpha(_gradient((30, 20), 'L'))
        web = self.made(clear, 4, 'larger.webp')
        self.assertEqual((web.size, web.format, web.mode), ((120, 80), 'WEBP', 'RGBA'))

    def test_a_file_that_is_no_picture_says_so(self):
        broken = self.work / 'broken.jpg'
        broken.write_bytes(b'not a picture')
        with self.assertRaisesRegex(AIUnavailable, 'could not be opened'):
            upscale.simple(broken, self.work / 'larger.jpg', 2)
        self.assertFalse((self.work / 'larger.jpg').exists())


@unittest.skipUnless(WINDOWS, 'The upscaling program is a Windows one')
class SharperTests(InstalledMixin, unittest.TestCase):
    def sharper(self, source=None, target='larger.png', times=2, progress=None):
        target = self.work / target
        upscale.run('sharper', source or self.picture(), target, times, progress)
        with Image.open(target) as result:
            result.load()
            return result

    def test_the_program_draws_the_picture_and_the_app_brings_it_to_size(self):
        program = self.program()
        seen = []
        result = self.sharper(target='larger.jpg', progress=seen.append)
        self.assertEqual((result.size, result.mode), ((120, 80), 'RGB'))
        self.assertEqual(seen, [0.0, 0.5])
        given = program.given(0)
        self.assertEqual(Path(program.commands[0][0]), self.engine / upscale.PROGRAM)
        self.assertEqual([given[key] for key in ('-n', '-m', '-s', '-t', '-f')], ['photo', 'upscale-models', '4', '0', 'png'])
        self.assertEqual(Path(program.options[0]['cwd']).resolve(), paths.MODELS_DIR.resolve())
        self.assertEqual(program.fed, [((60, 40), 'RGB')])
        self.assertEqual(self.weights.with_suffix('.param').read_text(), 'graph')
        self.assertEqual(sorted(path.name for path in self.work.iterdir()), ['larger.jpg', 'photo.png'], 'nothing is left behind')
        self.assertNotIn('upscale', gpu.status(), 'the graphics memory is free again')

    def test_a_large_picture_goes_in_smaller(self):
        program = self.program()
        with patch.object(upscale, 'MODEL_MOST', 30 * 20 * 16):
            self.assertEqual(self.sharper(times=2).size, (120, 80))
            self.assertEqual(self.sharper(times=4).size, (240, 160))
        self.assertEqual(program.fed, [((30, 20), 'RGB'), ((60, 40), 'RGB')], 'four times larger needs all of it')

    def test_see_through_and_grey_pictures_stay_that_way(self):
        self.program()
        clear = _gradient((60, 40), 'RGBA')
        clear.putalpha(_gradient((60, 40), 'L'))
        clear.save(self.work / 'clear.png')
        result = self.sharper(self.work / 'clear.png')
        self.assertEqual((result.size, result.mode), ((120, 80), 'RGBA'))
        clearest, fullest = result.getchannel('A').getextrema()
        self.assertTrue(clearest < 10 and fullest > 245, (clearest, fullest))
        self.assertEqual(self.sharper(self.picture('grey.png', mode='L')).mode, 'L')
        self.assertEqual(self.sharper(self.picture('grey clear.png', mode='LA')).mode, 'LA')

    def test_too_little_graphics_memory_tries_small_pieces_first(self):
        full = {'lines': [DEVICE, 'vkAllocateMemory failed -2'], 'makes': None}
        program = self.program(full, {})
        self.assertEqual(self.sharper().size, (120, 80))
        self.assertEqual([program.given(index)['-t'] for index in (0, 1)], ['0', '32'])
        program = self.program(full)
        with self.assertRaises(AIUnavailable) as failed:
            self.sharper(target='second.png')
        self.assertEqual(failed.exception.message, upscale.OUT_OF_MEMORY)
        self.assertEqual(len(program.commands), 2)
        self.assertFalse((self.work / 'second.png').exists())

    def test_a_program_that_makes_no_picture_is_an_error(self):
        self.program({'lines': [DEVICE, 'decode image in.png failed'], 'makes': None})
        with self.assertRaisesRegex(AIUnavailable, 'It said: decode image in.png failed'):
            self.sharper()
        for lines in ([], ['invalid gpu device'], [DEVICE, 'invalid gpu device']):
            self.program({'lines': lines, 'makes': None})
            with self.assertRaises(AIUnavailable) as failed:
                self.sharper()
            self.assertEqual(failed.exception.message, upscale.NOT_ON_THIS_PC, lines)
        self.program({'makes': lambda given: Path(given['-o']).write_bytes(b'not a picture')})
        with self.assertRaisesRegex(AIUnavailable, 'could not be read'):
            self.sharper()
        self.assertEqual([path.name for path in self.work.iterdir()], ['photo.png'])

    def test_without_the_download_it_asks_for_it(self):
        program = self.program()
        (self.engine / upscale.PROGRAM).unlink()
        self.assertFalse(upscale.installed())
        # As after an antivirus: its folder is still there, and the app still knows that the program has to be downloaded again.
        self.assertTrue(any(self.engine.iterdir()))
        self.assertFalse(models.installed(upscale.ENGINE))
        with self.assertRaises(ModelMissing) as missing:
            self.sharper()
        self.assertEqual(missing.exception.setup_hint, upscale.MODEL)
        self.assertEqual(program.commands, [])

    def test_a_pc_without_vulkan_never_starts_the_program(self):
        program = self.program()
        (self.root / 'Windows' / 'System32' / 'vulkan-1.dll').unlink()
        with self.assertRaises(AIUnavailable) as failed:
            self.sharper()
        self.assertEqual(failed.exception.message, upscale.NOT_ON_THIS_PC)
        self.assertEqual(upscale.check(), {'ok': False, 'message': upscale.NOT_ON_THIS_PC})
        self.assertEqual(upscale.checked(), {'ok': False, 'message': upscale.NOT_ON_THIS_PC})
        self.assertEqual(program.commands, [])
        self.assertEqual([path.name for path in self.work.iterdir()], ['photo.png'])

    def test_the_description_of_the_model_is_written_and_removed_with_it(self):
        self.program()
        description = self.weights.with_suffix('.param')
        description.write_text('something else')
        self.sharper()
        self.assertEqual(description.read_text(), 'graph')
        removed = models.remove(upscale.MODEL)['removed']
        self.assertEqual(sorted(Path(path).name for path in removed), ['photo.bin', 'photo.param'])
        self.assertEqual(list(self.weights.parent.iterdir()), [])
        self.assertFalse(upscale.installed())

    def test_a_folder_with_letters_the_program_cannot_read(self):
        greek = self.work / 'φωτογραφίες 사진'
        greek.mkdir()
        with upscale._work_folder(greek) as folder:
            self.assertTrue(folder.is_dir())
            self.assertTrue(upscale._fits_windows(folder))
        self.assertFalse(folder.exists())
        self.assertEqual(list(greek.iterdir()), [])
        self.program()
        self.picture().replace(greek / 'photo.png')
        upscale.run('sharper', greek / 'photo.png', greek / 'larger.png', 2)
        self.assertEqual(sorted(path.name for path in greek.iterdir()), ['larger.png', 'photo.png'])
        with patch.object(upscale, '_fits_windows', return_value=False):
            with self.assertRaises(AIUnavailable) as failed, upscale._work_folder(greek):
                self.fail('no folder fits')
        self.assertEqual(failed.exception.message, upscale.FOLDER_NAME)
        self.assertEqual(sorted(path.name for path in greek.iterdir()), ['larger.png', 'photo.png'])

    def test_waiting_for_the_graphics_card_ends_with_stop_or_after_a_while(self):
        program = self.program()
        self.swap(upscale.gpu, 'lease', Mock(side_effect=TimeoutError))
        with patch.object(job_process, 'check_cancelled', side_effect=[None, RuntimeError('Cancelled by user')]):
            with self.assertRaisesRegex(RuntimeError, 'Cancelled by user'):
                self.sharper()
        with patch.object(upscale, 'WAIT_FOR_GRAPHICS', -1), self.assertRaisesRegex(AIUnavailable, 'Another AI job'):
            self.sharper()
        self.assertEqual(program.commands, [])
        self.assertEqual([path.name for path in self.work.iterdir()], ['photo.png'])

    def test_a_program_that_hangs_is_ended(self):
        program = self.program()
        with tempfile.TemporaryDirectory(dir=self.work) as folder:
            source = Path(folder) / 'in.png'
            _gradient((20, 20)).save(source)
            with patch.object(upscale.threading, 'Timer') as timer:
                upscale._run_program(upscale._ready(), source, Path(folder) / 'out.png', limit=7)
        self.assertEqual(timer.call_args.args[0], 7)
        timer.return_value.start.assert_called_once_with()
        timer.return_value.cancel.assert_called_once_with()
        self.assertEqual(len(program.commands), 1)


@unittest.skipUnless(WINDOWS, 'The upscaling program is a Windows one')
class CheckTests(InstalledMixin, unittest.TestCase):
    def test_a_pc_that_can_run_it_is_remembered_with_its_speed(self):
        program = self.program()
        result = upscale.check()
        self.assertEqual((result['ok'], result['device']), (True, 'NVIDIA GeForce RTX 3080'))
        self.assertGreater(result['megapixels_per_second'], 0)
        self.assertEqual(program.fed, [((upscale.CHECK_SIDE,) * 2, 'RGB')])
        self.assertEqual(json.loads((self.engine / '.check.json').read_text()), result)
        self.assertEqual(upscale.checked(), result)
        self.assertEqual(sorted(path.name for path in paths.ENGINES_DIR.iterdir()), ['realesrgan'])
        self.assertEqual(upscale.status(), {'sizes': ['2x', '4x'], 'longest': 8000, 'sharper': {
            'offered': True, 'installed': True, 'item': upscale.MODEL, 'download_bytes': 0, 'check': result, 'busy': False}})

    def test_the_time_for_a_picture_comes_from_this_pc(self):
        self.assertIsNone(upscale.seconds_for(1080, 1440, 4), 'nothing is known before the first check')
        upscale._remember_speed(2.0, {'device': 'Card', 'start': 3.04, 'work': 8})
        self.assertEqual(upscale.checked(), {'ok': True, 'device': 'Card', 'start': 3.0, 'megapixels_per_second': 0.25})
        self.assertAlmostEqual(upscale.seconds_for(1080, 1440, 4), 3 + 1.5552 / 0.25)
        self.assertAlmostEqual(upscale.seconds_for(3072, 4096, 4), 3 + 1936 * 2582 / 1e6 / 0.25)
        upscale._remember_speed(2.0, {'device': 'Card', 'start': 1, 'work': 0.1})
        self.assertEqual(upscale.checked()['megapixels_per_second'], 0.25, 'a run this short says nothing')
        self.weights.unlink()
        self.assertIsNone(upscale.seconds_for(1080, 1440, 4))

    def test_a_wrong_picture_means_this_pc_cannot_run_it(self):
        for makes in (lambda given: Image.new('RGB', (1600, 1600)).save(given['-o']),
                      lambda given: _gradient((800, 800)).save(given['-o'])):
            self.program({'makes': makes})
            self.assertEqual(upscale.check(), {'ok': False, 'message': upscale.NOT_ON_THIS_PC})
            self.assertEqual(upscale.checked(), {'ok': False, 'message': upscale.NOT_ON_THIS_PC})
        self.program({'lines': [], 'makes': None})
        (self.engine / '.check.json').unlink()
        self.assertEqual(upscale.check()['message'], upscale.NOT_ON_THIS_PC)
        self.assertFalse(upscale.checked()['ok'])

    def test_a_passing_problem_is_not_remembered(self):
        self.program({'lines': [DEVICE, 'vkAllocateMemory failed -2'], 'makes': None})
        self.assertEqual(upscale.check(), {'ok': False, 'message': upscale.OUT_OF_MEMORY})
        self.program({'lines': [DEVICE, 'encode image out.png failed'], 'makes': None})
        self.assertIn('It said: encode image out.png failed', upscale.check()['message'])
        self.program({'makes': lambda given: Path(given['-o']).write_bytes(b'not a picture')})
        self.assertEqual(upscale.check(), {'ok': False, 'message': 'The check could not run. Try again.'})
        self.assertIsNone(upscale.checked())

    def test_the_check_needs_the_download(self):
        self.program()
        shutil.rmtree(self.engine)
        with self.assertRaises(ModelMissing):
            upscale.check()
        self.assertEqual(upscale._remember({'ok': True}), {'ok': True}, 'a result that cannot be kept is still given')
        self.assertIsNone(upscale.checked())

    def test_only_a_sound_result_is_read(self):
        for kept in ('not json', '[1, 2]', '{"ok": "yes"}'):
            (self.engine / '.check.json').write_text(kept)
            self.assertIsNone(upscale.checked(), kept)

    def test_what_media_tools_is_told(self):
        self.weights.unlink()
        self.assertEqual(upscale.status()['sharper'], {'offered': True, 'installed': False, 'item': upscale.MODEL,
                                                       'download_bytes': len(self.WEIGHTS), 'check': None, 'busy': False})
        self.use_catalog([])
        self.assertEqual(upscale.status(), {'sizes': ['2x', '4x'], 'longest': 8000, 'sharper': {'offered': False}})
        self.assertFalse(upscale.installed())


class BusyTests(unittest.TestCase):
    def test_a_full_graphics_memory_counts_as_busy(self):
        with patch.object(upscale.shutil, 'which', return_value=None):
            self.assertFalse(upscale._busy())
        for said, busy in (('11000\n', False), ('900\n', True), ('900\n11000\n', False), ('', False), ('[N/A]\n', False)):
            with patch.object(upscale.shutil, 'which', return_value='nvidia-smi'), \
                    patch.object(hardware, '_run', return_value=said) as asked:
                self.assertEqual(upscale._busy(), busy, said)
            self.assertIn('--query-gpu=memory.free', asked.call_args.args[0])


class CatalogTests(unittest.TestCase):
    def test_the_two_downloads_fit_what_the_app_runs(self):
        engine, model = catalog.get(upscale.ENGINE), catalog.get(upscale.MODEL)
        self.assertEqual(engine['extract'], {'format': 'zip', 'to': 'realesrgan', 'needs': [upscale.PROGRAM, upscale.GRAPH]})
        self.assertEqual(engine.get('install_root'), 'engines')
        for needed in (upscale.PROGRAM, upscale.GRAPH, 'vcomp140.dll'):
            self.assertNotIn(needed, engine['post_install_remove'])
        self.assertEqual(model['companions'], [upscale.ENGINE])
        weights = Path(model['files'][0]['path'])
        self.assertEqual(model['generated_files'], [weights.with_suffix('.param').as_posix()])
        self.assertFalse(engine['license']['non_commercial'] or model['license']['non_commercial'])
        self.assertEqual(upscale.offered(), WINDOWS)
        self.assertFalse(upscale.installed(), 'nothing for upscaling comes with the app')
        notices = (ROOT / 'THIRD_PARTY_NOTICES.md').read_text(encoding='utf-8')
        for name in ('Real-ESRGAN', '4xNomosWebPhoto', 'Philip Hofmann', 'Xintao Wang'):
            self.assertIn(name, notices)


class PlanTests(unittest.TestCase):
    def test_a_larger_picture_gets_no_size_to_fit(self):
        for output_format in ('jpg', 'png', 'webp'):
            wanted = export_size.plan(PHOTO, output_format, 'half', larger=4)
            self.assertEqual((wanted['width'], wanted['height'], wanted['shaped']), (4320, 5760, (1080, 1440)))
            self.assertEqual((wanted['selectable'], wanted['target']), (False, None))
            self.assertEqual(export_size.describe(PHOTO, wanted, output_format),
                             'It will be 4320 × 5760. The original is 379 KB, 1080 × 1440. The size choice above is not used while Upscale is on.')
        self.assertNotIn('larger', export_size.plan(PHOTO, 'jpg', 'half'))
        self.assertNotIn('larger', export_size.plan(PHOTO, 'mp4', 'half', larger=4))

    def test_the_new_shape_comes_first(self):
        wanted = export_size.plan(PHOTO, 'png', 'none', resize='crop_1_1', larger=2)
        self.assertEqual((wanted['shaped'], wanted['width'], wanted['height']), ((1080, 1080), 2160, 2160))

    def test_the_hint_says_when_the_limit_holds_it_back(self):
        large = PHOTO | {'width': 3072, 'height': 4096}
        self.assertEqual(export_size.describe(large, export_size.plan(large, 'jpg', 'none', larger=4), 'jpg'),
                         'It will be 6000 × 8000, the largest the app makes. The original is 379 KB, 3072 × 4096.')
        huge = PHOTO | {'width': 9000, 'height': 12000}
        self.assertEqual(export_size.describe(huge, export_size.plan(huge, 'jpg', 'none', larger=2), 'jpg'),
                         'This picture is already as large as the app makes them, so it stays 9000 × 12000. '
                         'The original is 379 KB, 9000 × 12000.')


class RouteTests(InstalledMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        app = Flask(__name__)
        routes_ai.register_ai_routes(app)
        self.client = app.test_client()

    def test_media_tools_can_ask_and_check(self):
        told = self.client.get('/api/ai/upscale').get_json()
        self.assertEqual((told['sizes'], told['sharper']['offered']), (['2x', '4x'], WINDOWS))
        full = {'ok': False, 'message': upscale.OUT_OF_MEMORY}
        with patch.object(upscale, 'check', return_value=full) as check:
            checked = self.client.post('/api/ai/upscale/check').get_json()
        check.assert_called_once_with()
        self.assertEqual(checked['sharper'].pop('check'), full, 'a result that is not kept is told as well')
        told['sharper'].pop('check', None)
        self.assertEqual(checked, told)
        with patch.object(upscale, 'check', side_effect=ModelMissing('Not on this PC yet.', setup_hint=upscale.MODEL)):
            refused = self.client.post('/api/ai/upscale/check')
        self.assertEqual((refused.status_code, refused.get_json()['setup_hint']), (424, upscale.MODEL))


class ExportTests(InstalledMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.photo = Path(folder.name) / 'photo.jpg'
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-f', 'lavfi', '-i', 'testsrc2=size=320x240', '-frames:v', '1',
                        '-q:v', '2', str(cls.photo)], check=True, capture_output=True)

    def setUp(self):
        super().setUp()
        self.client = app_local.app.test_client()
        self.client.get('/')
        with self.client.session_transaction() as session:
            self.headers = {'X-Media-Token': session['api_token']}

    def estimate(self, **fields):
        data = self.photo.read_bytes()
        return self.client.post('/api/convert/estimate', data={'size': len(data), 'head': (io.BytesIO(data), 'photo.jpg'), **fields},
                                headers=self.headers).get_json()

    def post(self, **options):
        return self.client.post('/api/convert', data={'files': (io.BytesIO(self.photo.read_bytes()), 'photo.jpg'), **options},
                                headers=self.headers, buffered=True)

    def export(self, **options):
        said = [json.loads(line[6:]) for line in self.post(**options).data.decode().splitlines() if line.startswith('data: ')]
        self.assertTrue(said[-1].get('done'), said[-1])
        self.addCleanup(os.remove, said[-1]['file_path'])
        with Image.open(said[-1]['file_path']) as made:
            return made.size, made.format, [line['status'] for line in said]

    def test_the_hint_gives_the_new_size(self):
        answer = self.estimate(format='jpg', compress='half', upscale='2x')
        self.assertRegex(answer['text'], r'^It will be 640 × 480\. The original is \d+ KB, 320 × 240\. The size choice above is not used while Upscale is on\.$')
        self.assertFalse(answer['selectable'])
        self.assertIn('It will be 960 × 960.', self.estimate(format='png', upscale='4x', resize='crop_1_1')['text'])
        self.assertNotIn('It will be 640', self.estimate(format='jpg', upscale='off')['text'])
        self.assertNotIn('It will be', self.estimate(format='mp4', upscale='2x')['text'])

    def test_the_hint_gives_the_time_of_the_sharper_method(self):
        with patch.object(upscale, 'seconds_for', return_value=12.0) as asked:
            text = self.estimate(format='jpg', upscale='4x', upscale_method='sharper', resize='crop_1_1')['text']
            self.assertNotIn('Takes', self.estimate(format='jpg', upscale='4x', upscale_method='simple')['text'])
        self.assertTrue(text.endswith('320 × 240. Takes about 10 seconds on this PC.'), text)
        asked.assert_called_once_with(240, 240, 4)
        with patch.object(upscale, 'seconds_for', return_value=None):
            self.assertNotIn('Takes', self.estimate(format='jpg', upscale='4x', upscale_method='sharper')['text'])

    def test_a_simple_export_has_the_promised_size(self):
        size, kind, said = self.export(format='jpg', upscale='2x', compress='tenth')
        self.assertEqual((size, kind), ((640, 480), 'JPEG'))
        self.assertIn('Making it larger...', said)
        size, kind, _ = self.export(format='png', upscale='4x', upscale_method='simple', resize='crop_1_1')
        self.assertEqual((size, kind), ((960, 960), 'PNG'))
        self.assertEqual(self.export(format='jpg', upscale='off')[0], (320, 240))

    @unittest.skipUnless(WINDOWS, 'The upscaling program is a Windows one')
    def test_a_sharper_export_runs_the_program_on_the_shaped_picture(self):
        program = self.program()
        size, kind, said = self.export(format='jpg', upscale='2x', upscale_method='sharper', resize='crop_1_1')
        self.assertEqual((size, kind), ((480, 480), 'JPEG'))
        self.assertEqual(program.fed, [((240, 240), 'RGB')])
        self.assertIn('Making it larger... 50%', said)
        self.assertEqual(said[-1], 'Saved to Exports > Media Tools')

    @unittest.skipUnless(WINDOWS, 'The upscaling program is a Windows one')
    def test_a_failure_of_the_program_is_told_and_nothing_is_saved(self):
        self.program({'lines': [DEVICE, 'vkAllocateMemory failed -2'], 'makes': None})
        exports = Path(app_local.DEFAULT_SAVE_DIR) / 'Exports' / 'Media Tools'
        before = sorted(exports.iterdir()) if exports.is_dir() else []
        last = self.post(format='jpg', upscale='2x', upscale_method='sharper').data.decode().strip().splitlines()[-1]
        self.assertIn('ran out of memory', json.loads(last[6:])['error'])
        self.assertTrue(wait_for(lambda: sorted(exports.iterdir()) == before), 'the working files are cleared away')

    def test_what_cannot_run_is_refused_before_it_starts(self):
        self.assertEqual(self.post(format='jpg', upscale='8x').status_code, 400)
        self.assertEqual(self.post(format='jpg', upscale='2x', upscale_method='magic').status_code, 400)
        self.weights.unlink()
        refused = self.post(format='jpg', upscale='2x', upscale_method='sharper')
        self.assertEqual(refused.status_code, 409)
        self.assertIn('Download it under Upscale', refused.get_json()['error'])


class PageTests(unittest.TestCase):
    def test_the_page_offers_what_the_app_accepts(self):
        page = (ROOT / 'templates' / 'index.html').read_text(encoding='utf-8')
        self.assertEqual(re.findall(r'data-upscale="(\w+)"', page), ['off', *upscale.SIZES])
        self.assertEqual(tuple(re.findall(r'class="mg-choice" data-method="(\w+)"', page)), upscale.METHODS)
        for field in ('name="upscale" value="off"', 'name="upscale_method" value="simple"'):
            self.assertIn(field, page)
        formats = re.search(r"const PICTURE_FORMATS = \[([^\]]+)\]", page)[1].replace("'", '').split(', ')
        self.assertLessEqual(set(formats), upscale.FORMATS)
        for value in formats:
            self.assertIn(f'<option value="{value}">', page)


if __name__ == '__main__':
    unittest.main()
