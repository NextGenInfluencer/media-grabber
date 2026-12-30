"""Media Tools exports: one encode, a percentage, another try on the processor, plain errors, GIF colours, 9:16 size."""
import tests._isolation  # Must precede application imports.
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import imageio_ffmpeg

import app_local
from assets import hwaccel
import export_size
import job_process
import media_export
import media_tools

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def probe(path):
    return subprocess.run([FFMPEG, '-hide_banner', '-i', str(path)], capture_output=True).stderr.decode('utf-8', 'replace')


class SmallPartsTests(unittest.TestCase):
    def test_part(self):
        self.assertEqual(media_export.part(None, None), [])
        self.assertEqual(media_export.part(0, 4), ['-t', '4'])
        self.assertEqual(media_export.part(2, None), ['-ss', '2'])
        self.assertEqual(media_export.part(2, 5), ['-ss', '2', '-t', '3'])

    def test_percent_is_told_once_and_never_100(self):
        told = []
        at = media_export.percent_of(10, told.append)
        for seconds in (0, 0.05, 5, 5.01, 12):
            at(seconds)
        self.assertEqual(told, [0, 50, 99])

    def test_errors_in_words(self):
        for details, text in (('av_interleaved_write_frame(): No space left on device', media_export.NO_SPACE),
                              ('moov atom not found', media_export.BROKEN), ('Conversion failed!', media_export.FAILED)):
            error = media_export.ExportError(details)
            self.assertEqual((str(error), error.details), (text, details))


class EncoderTests(unittest.TestCase):
    def run_with(self, results, encoder='h264_nvenc', kbps=None):
        """The commands that were run, when FFmpeg ends with these (code, words)."""
        commands, said, results = [], [], list(results)

        def runner(progress):
            def run(command, *, cwd=None):
                commands.append(command)
                code, text = results.pop(0)
                return job_process.CompletedProcess(command, code, b'', text.encode())
            return run
        with tempfile.TemporaryDirectory() as folder, patch('captions.progress_runner', runner), patch('builtins.print'), \
                patch.object(hwaccel, 'get_video_encoder_args', side_effect=lambda codec, quality, force_cpu=False: ['-c:v', 'libx264' if force_cpu else encoder]), \
                patch.object(hwaccel, 'get_bitrate_encoder_args', side_effect=lambda codec, kbps: ['-c:v', encoder, '-b:v', f'{kbps}k']):
            export = media_export.Encoder(folder, said.append)
            try:
                export.run(lambda: ['ffmpeg', '-i', 'a', *export.video('h264', kbps), 'out.mp4'])
                error = None
            except media_export.ExportError as raised:
                error = raised
        return commands, said, error

    def test_a_refusing_graphics_card_hands_over_to_the_processor(self):
        commands, said, error = self.run_with([(1, 'OpenEncodeSessionEx failed'), (0, '')])
        self.assertEqual([command[command.index('-c:v') + 1] for command in commands], ['h264_nvenc', 'libx264'])
        self.assertEqual((said, error), ([media_export.TRY_PROCESSOR], None))

    def test_the_chosen_size_is_kept_on_the_processor(self):
        commands, _, _ = self.run_with([(1, 'x'), (0, '')], kbps=900)
        self.assertEqual(commands[1][commands[1].index('-b:v') + 1], '900k')
        self.assertIn('libx264', commands[1])

    def test_no_second_try_that_cannot_help(self):
        for results, encoder in (([(1, 'x')], 'libx264'), ([(1, 'No space left on device')], 'h264_nvenc'), ([(1, 'x'), (1, 'y')], 'h264_nvenc')):
            commands, _, error = self.run_with(results, encoder)
            self.assertEqual(len(commands), len(results))
            self.assertIsNotNone(error)
            self.assertNotIn('ffmpeg', str(error).lower())


class ShapeTests(unittest.TestCase):
    WIDE = {'size': 15_000_000, 'picture': False, 'seconds': 40.0, 'codec': 'h264', 'width': 1920, 'height': 1080, 'fps': 30.0, 'audio_kbps': 128}

    def plan(self, output_format='mp4', choice='none', follow=False, resize='crop_9_16', **changes):
        info = self.WIDE | changes
        wanted = export_size.plan(info, output_format, choice, resize=resize, follow=follow)
        return wanted, export_size.describe(info, wanted, output_format)

    def test_a_cropped_landscape_video_is_full_size_and_says_it_is_enlarged(self):
        wanted, text = self.plan()
        self.assertEqual((wanted['width'], wanted['height']), (1080, 1920))
        self.assertIn('The part you keep is 606 × 1080, so it is enlarged', text)
        self.assertEqual(self.plan(follow=True, resize='none'), (wanted, text), 'following a face gives the same size')

    def test_what_stays_as_it_was(self):
        for options, size in (({'width': 3840, 'height': 2160}, (1214, 2160)), ({'width': 720, 'height': 1280}, (720, 1280)),
                              ({'output_format': 'gif'}, (606, 1080)), ({'output_format': 'gif', 'follow': True}, (606, 1080)),
                              ({'follow': True, 'width': 720, 'height': 1280}, (720, 1280)), ({'resize': 'crop_16_9'}, (1920, 1080))):
            with self.subTest(options):
                wanted, text = self.plan(**options)
                self.assertEqual((int(wanted['width']), int(wanted['height'])), size)
                self.assertNotIn('enlarged', text)

    def test_nothing_is_said_when_a_small_file_ends_up_smaller(self):
        self.assertNotIn('enlarged', self.plan(choice='tenth', size=2_000_000)[1])


class ExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(app_local.DEFAULT_SAVE_DIR) / 'Other' / 'media export'
        cls.folder.mkdir(parents=True)
        cls.addClassCleanup(shutil.rmtree, cls.folder)
        cls.video = cls.folder / 'wide.mp4'
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=24', '-f', 'lavfi', '-i', 'sine=frequency=440',
                        '-t', '4', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(cls.video)], check=True, capture_output=True)

    def export(self, **options):
        client = app_local.app.test_client()
        client.get('/')
        with client.session_transaction() as session:
            headers = {'X-Media-Token': session['api_token']}
        commands = []
        original = job_process.Popen

        class Recorded(original):
            def __init__(self, args, *rest, **more):
                commands.append(list(args))
                super().__init__(args, *rest, **more)
        with patch.object(job_process, 'Popen', Recorded):
            response = client.post('/api/convert', data={'source_path': str(self.video), 'format': 'mp4', **options}, headers=headers, buffered=True)
        events = [json.loads(line[6:]) for line in response.data.decode().splitlines() if line.startswith('data: ')]
        return events, [command for command in commands if '-progress' in command]

    def test_a_trim_is_encoded_once_with_a_percentage(self):
        events, commands = self.export(trimStart='1', trimEnd='3')
        self.assertTrue(events[-1].get('done'), events)
        self.assertEqual(len(commands), sum(event.get('status') in ('Encoding...', 'Getting closer to the size...') for event in events))
        self.assertTrue(all(str(self.video) in command for command in commands), 'every try reads the original')
        self.assertTrue(any(re.fullmatch(r'Encoding\.\.\. \d+%', event.get('status', '')) for event in events), events)
        self.assertRegex(probe(events[-1]['file_path']), r'Duration: 00:00:0[12]\.\d')

    def test_a_crop_to_vertical_is_1080_by_1920(self):
        events, _ = self.export(resize='crop_9_16')
        self.assertRegex(probe(events[-1]['file_path']), r'1080x1920(?! \[SAR (?!1:1))')

    def test_a_gif_gets_its_own_colours(self):
        for shape in ('none', 'pad_blur_9_16'):
            events, commands = self.export(format='gif', trimEnd='1', resize=shape)
            self.assertTrue(events[-1].get('done'), events)
            self.assertIn('palettegen', ' '.join(commands[0]))
            self.assertIn('paletteuse', ' '.join(commands[1]))
            self.assertRegex(probe(events[-1]['file_path']), r'(15|14\.\d+) tbr')

    def test_a_failure_shows_no_command(self):
        with patch.object(media_export.Encoder, 'video', return_value=['-c:v', 'no_such_encoder']), patch('traceback.print_exc'):
            events, _ = self.export()
        self.assertIn(media_export.FAILED, events[-1]['error'])
        self.assertNotIn('ffmpeg', json.dumps(events).lower().replace('converter_debug', ''))
        log = Path(app_local.DEFAULT_SAVE_DIR, 'converter_debug.log')
        self.assertIn('no_such_encoder', log.read_text(encoding='utf-8'))

    def client(self):
        client = app_local.app.test_client()
        client.get('/')
        with client.session_transaction() as session:
            return client, {'X-Media-Token': session['api_token']}

    def several(self, paths, **options):
        client, headers = self.client()
        answer = client.post('/api/convert', data={'source_path': [str(path) for path in paths], 'format': 'mp4', **options}, headers=headers, buffered=True)
        return [json.loads(line[6:]) for line in answer.data.decode().splitlines() if line.startswith('data: ')] or answer.get_json()

    def make(self, name, *options):
        path = self.folder / name
        subprocess.run([FFMPEG, '-y', '-i', str(self.video), *options, str(path)], check=True, capture_output=True)
        return path

    def test_several_files_each_keep_their_kind_and_a_broken_one_stops_nothing(self):
        broken = self.folder / 'broken.mp4'
        broken.write_bytes(b'not a video')
        files = [self.video, broken, self.make('picture.jpg', '-frames:v', '1'), self.make('song.mp3', '-vn'), self.make('second.mkv', '-t', '1')]
        with patch('traceback.print_exc'):
            events = self.several(files, resize='crop_1_1', autocrop='false', tracking_mode='custom_point', target_x='0.2')
        result = events[-1]
        self.assertEqual((result['saved_count'], [one['name'] for one in result['failed']]), (4, ['broken.mp4']))
        self.assertIn('could not be read', result['failed'][0]['error'])
        folder = Path(result['output_path'])
        for name, shape in (('wide (edited)', '360x360'), ('picture (edited)', '360x360'), ('second (edited)', '360x360')):
            found = sorted(folder.glob(f'{name}*'), key=lambda file: file.stat().st_mtime)[-1]
            self.assertEqual(found.suffix, '.jpg' if name.startswith('picture') else '.mp4')
            self.assertIn(shape, probe(found))
        self.assertTrue(list(folder.glob('song (edited)*.mp3')))
        self.assertTrue(any(event.get('status', '').startswith('[4/5] ') for event in events))
        self.assertFalse([path for path in folder.iterdir() if path.name.startswith('.working')], 'nothing is left behind')

    def test_choices_for_several_files(self):
        choices = media_tools.read_choices({'format': 'png', 'upscale': '2x', 'tracking_mode': 'custom_point', 'target_x': '0.5'}, 2)
        self.assertEqual((choices.who, choices.target_x), ('largest', None))
        picture, video, song = {'picture': True, 'width': 5}, {'picture': False, 'width': 5}, {'picture': False}
        self.assertEqual([(kind.format, kind.larger) for kind in map(choices.for_kind, (picture, video, song))], [('png', 2), ('mp4', None), ('mp3', None)])
        self.assertEqual(media_tools.read_choices({'format': 'png'}).for_kind(video).format, 'png', 'one video can become a picture')
        self.assertIn('Trim one', self.several([self.video, self.video], trimStart='1')['error'])

    def test_stop_ends_all_of_them(self):
        started = []

        def export(path, *rest):
            started.append(path)
            app_local.cancel_flags['mine'] = True
            raise RuntimeError('FFmpeg was ended')
        with patch.object(media_tools, 'export_file', side_effect=export):
            events = self.several([self.video] * 3, task_id='mine')
        self.assertEqual((len(started), events[-1]['error']), (1, 'Cancelled by user'))
        self.wait(lambda: 'mine' not in app_local.cancel_flags)

    def test_files_from_this_pc_arrive_one_by_one(self):
        client, headers = self.client()
        ids = []
        for name in ('../a.mp4', 'b.mp4'):
            with open(self.video, 'rb') as file:
                ids.append(client.post('/api/convert/upload', data={'file': (file, name)}, headers=headers).get_json()['id'])
        with patch.object(media_tools, 'export_file', side_effect=lambda path, choices, folder, stem, work, say: (Path(path).stat(), str(self.video))[1]) as export:
            answer = client.post('/api/convert', data={'upload': ids, 'upload_name': ['../a.mp4', 'b.mp4']}, headers=headers, buffered=True)
        self.assertIn('"done": true', answer.data.decode())
        self.assertEqual([call.args[3] for call in export.call_args_list], ['a (edited)', 'b (edited)'])
        self.assertEqual(list(Path(app_local._uploads_dir()).iterdir()), [])
        for bad in (ids[0], '../../history.json'):
            self.assertEqual(client.post('/api/convert', data={'upload': bad}, headers=headers).status_code, 404)
        self.assertEqual(client.post('/api/convert/upload', data={}, headers=headers).status_code, 400)

    def test_a_download_gets_a_copy_that_opens_everywhere(self):
        client, headers = self.client()
        link = 'https://www.instagram.com/reel/Cabc123/'
        video = self.make('Reel by ana_Cabc123.mp4', '-c:v', 'libx265', '-t', '1')
        self.assertFalse(app_local.opens_everywhere(video))
        self.assertTrue(app_local.opens_everywhere(self.video))
        self.assertTrue(app_local.opens_everywhere(self.folder / 'gone.mp4'))
        before = video.read_bytes()
        with patch.object(app_local, 'start_download', side_effect=lambda data: (app_local.jsonify(done=True, saved_count=1, file_path=str(video), other_format=True), 200)):
            entry, = app_local.downloads.add([{'payload': {'url': link}}])
            self.wait(lambda: not app_local.downloads.unfinished())
        self.addCleanup(app_local.downloads.clear_ended)
        self.assertEqual(client.post(f'/api/downloads/{entry}/copy', headers=headers).status_code, 200)
        row = lambda: next(one for one in app_local.downloads.entries() if one['id'] == entry)['result']['copy']
        self.wait(lambda: row()['state'] != 'running')
        copy = Path(row()['file_path'])
        self.assertEqual((copy.name, copy.parent), ('Reel by ana (H.264)_Cabc123.mp4', video.parent))
        self.assertIn('Video: h264', probe(copy))
        self.assertEqual(video.read_bytes(), before)
        self.assertEqual(app_local.resolve_source_url(str(copy))[0], link)
        with patch.object(media_tools, 'export_file', side_effect=RuntimeError('No')), patch('traceback.print_exc'):
            client.post(f'/api/downloads/{entry}/copy', headers=headers)
            self.wait(lambda: row()['state'] != 'running')
        self.assertEqual((row()['state'], row()['message']), ('failed', 'No'))
        video.unlink()
        self.assertEqual(client.post(f'/api/downloads/{entry}/copy', headers=headers).status_code, 404)

    def test_works_everywhere_keeps_a_file_that_already_does(self):
        def start_first(path):
            return Path(path).read_bytes().index(b'moov') < Path(path).read_bytes().index(b'mdat')

        def download(name, *made):
            path = self.make(name, *made, '-t', '1')
            with patch.object(app_local, 'save_history'):
                app_local.postprocess_download({'filepath': str(path), 'title': 'a'}, 'https://x.com/a/status/1',
                                               {'forceH264': True, 'extractFrame': False, 'lookUpSong': False}, lambda message: None)
            return path

        picture = lambda path: subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-i', str(path), '-map', '0:v', '-c', 'copy', '-f', 'md5', '-'],
                                              capture_output=True, text=True, check=True).stdout
        fine = ('-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac')
        untouched = self.make('same.mp4', *fine, '-t', '1')
        kept = download('fine.mp4', *fine)
        self.assertEqual(picture(kept), picture(untouched))
        self.assertTrue(start_first(kept))
        for name, *made in (('hevc.mp4', '-c:v', 'libx265', '-c:a', 'aac'), ('444.mp4', '-c:v', 'libx264', '-pix_fmt', 'yuv444p', '-c:a', 'aac'),
                            ('opus.mp4', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'libopus')):
            with self.subTest(name):
                path = download(name, *made)
                self.assertTrue(app_local.opens_everywhere(path))
                self.assertIn('yuv420p', probe(path))
                self.assertIn('Audio: aac', probe(path))
                self.assertTrue(start_first(path))

    def wait(self, check):
        end = time.monotonic() + 100
        while not check():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.05)

    def test_subtitles_can_be_translated_to_greek(self):
        from ai_core import translate
        page = Path(app_local.app.root_path, 'templates', 'index.html').read_text(encoding='utf-8')
        choices = re.findall(r'<option value="(\w+)"', page[page.index('id="convTranslateLang"'):].split('</select>')[0])
        self.assertIn('Greek', choices)
        for name in choices[1:]:
            self.assertIn(name, [language for language, _ in translate.LANGUAGES.values()])


if __name__ == '__main__':
    unittest.main()
