"""What a download saves: a format that opens everywhere, the real file type, no second copy, TikTok photos together."""
import tests._isolation  # Must precede application imports.
import http.server
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

import yt_dlp

import app_local
import creators
import download_support as ds
import saved_work

POST = '7123456789012345678'
TIKTOK = f'https://www.tiktok.com/@anna/photo/{POST}'


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='mg-choices-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)


def stream(name, codec, height, sound='none', **more):
    return {'format_id': name, 'url': f'https://cdn/{name}?x=1', 'ext': 'mp4', 'vcodec': codec, 'acodec': sound,
            'width': height * 9 // 16, 'height': height, **more}


SOUND = {'format_id': 'dash-a', 'url': 'https://cdn/a', 'ext': 'm4a', 'vcodec': 'none', 'acodec': 'mp4a.40.2'}


class FormatTests(unittest.TestCase):
    def choose(self, formats, quality='max', combined=False):
        options = {'quiet': True, 'no_warnings': True, 'format': ds.format_choice(quality, combined), 'format_sort': ds.FORMAT_ORDER}
        with yt_dlp.YoutubeDL(options) as ydl:
            found = ydl.process_ie_result({'id': 'x', 'title': 'x', 'extractor': 'x', 'extractor_key': 'X', 'webpage_url': 'https://x/',
                                           'formats': [dict(item) for item in formats]}, download=False)
        return [item['format_id'] for item in found.get('requested_formats') or [found]]

    def test_h264_wins_only_at_the_same_size(self):
        same = [stream(name, codec, 1920) for name, codec in (('av1', 'av01.0.09M.08'), ('vp9', 'vp09.00.40.08'), ('h265', 'hvc1'), ('h264', 'avc1.64002A'))]
        self.assertEqual(self.choose([*same, SOUND]), ['h264', 'dash-a'])
        self.assertEqual(self.choose([*same[:3], SOUND]), ['h265', 'dash-a'])
        larger = [stream('4k', 'vp09.00.51.08', 3840), *same, SOUND]
        self.assertEqual(self.choose(larger), ['4k', 'dash-a'], 'the size is never lowered for the format')
        self.assertEqual(self.choose(larger, '2160'), ['h264', 'dash-a'])

    def test_sound_only(self):
        self.assertEqual(self.choose([stream('h264', 'avc1', 1920), SOUND], 'audio_only'), ['dash-a'])

    def inspect(self, formats, answer=b'  Stream #0:0: Video: h264 (High) (avc1 / 0x31637661), yuv420p(tv), 720x1280, 30 fps\n  Stream #0:1: Audio: aac'):
        entry = {'formats': [dict(item) for item in formats]}
        with patch.object(ds.subprocess, 'run', return_value=MagicMock(stderr=answer)) as run:
            ds._inspect_combined_video(entry)
        return entry['formats'], run.call_count

    def test_instagram_file_with_sound_is_taken_when_it_is_as_large(self):
        unknown = [{'url': 'https://cdn/whole.mp4?a=1'}, {'url': 'https://cdn/whole.mp4?a=2'}]
        streams = [stream('dash-1', 'vp09.00.31.08', 1280), SOUND]
        formats, asked = self.inspect([*unknown, *streams])
        self.assertEqual(asked, 1)
        self.assertEqual((formats[0]['vcodec'], formats[0]['height'], formats[0]['acodec']), ('h264', 1280, 'aac'))
        for item in formats[:2]:
            item['format_id'] = 'whole'
        self.assertTrue(self.choose(formats, combined=True)[0].startswith('whole'))
        larger = [*formats, stream('dash-2', 'vp09.00.40.08', 1920)]
        self.assertEqual(self.choose(larger, combined=True), ['dash-2', 'dash-a'])

    def test_instagram_is_only_looked_at_when_it_matters(self):
        streams = [stream('dash-1', 'vp09.00.40.08', 1920), SOUND]
        self.assertEqual(self.inspect([stream('101', 'vp09', 1280, 'aac'), *streams])[1], 0, 'smaller anyway')
        self.assertEqual(self.inspect([{'url': 'https://cdn/w'}, stream('dash-1', 'avc1.64', 1920), SOUND])[1], 0, 'H.264 is there')
        self.assertEqual(self.inspect([{'url': 'https://cdn/w'}])[1], 0, 'nothing to choose from')
        formats, _ = self.inspect([{'url': 'https://cdn/w'}, *streams], answer=b'403 Forbidden')
        self.assertNotIn('height', formats[0])


class PictureTypeTests(TempDirTestCase):
    def test_the_ending_follows_the_content(self):
        for start, ending in ((b'\xff\xd8\xff\xe0', '.jpg'), (b'\x89PNG\r\n\x1a\n', '.png'), (b'RIFF1234WEBPVP8 ', '.webp'),
                              (b'GIF89a', '.gif'), (b'\0\0\0\x18ftypheic\0\0', '.heic'), (b'something else', '.webp')):
            with self.subTest(ending), patch.object(ds.requests, 'get') as get:
                get.return_value.iter_content.return_value = [start, b'rest']
                file = ds._download_image('https://cdn/p.webp', self.tmp / 'Photo by a.b_C1.webp')
                self.assertEqual(file.name, f'Photo by a.b_C1{ending}')
                self.assertEqual(file.read_bytes(), start + b'rest')
                self.assertEqual(list(self.tmp.iterdir()), [file])
                file.unlink()


class TikTokPhotoTests(TempDirTestCase):
    def download(self, names, again=False, user='anna'):
        def run(command, report, until=None):
            folder = Path(command[command.index('-d') + 1]) / user / f'2026-12-29 {POST}'
            folder.mkdir(parents=True)
            for name in names:
                (folder / name).write_bytes(b'new')
            return 0, [], 0
        with patch.object(ds, '_run_gallery_dl', side_effect=run):
            result = ds.gallery_download(TIKTOK, self.tmp / 'TikTok', None, lambda message: None, again=again)
        return [Path(entry['filepath']).relative_to(self.tmp).as_posix() for entry in result['entries']], result['entries']

    def test_several_photos_share_a_folder(self):
        names = [f'{POST}_01 Hi.jpg', f'{POST}_02 Hi.jpg', f'{POST} Hi.mp3']
        files, entries = self.download(names)
        folder = f'TikTok/anna/Carousels/2026-12-29 {POST}'
        self.assertEqual(sorted(files), sorted(f'{folder}/{name}' for name in names))
        self.assertEqual(entries[0]['uploader'], 'anna')
        self.assertEqual(saved_work.post_type(files[0].removeprefix('TikTok/')), ('carousel', folder.removeprefix('TikTok/')))
        self.assertEqual([path.name for path in (self.tmp / 'TikTok').iterdir()], ['anna'], 'no working folder is left')
        self.assertIn(POST, creators.post_ids('tiktok', path=files[0]))
        self.assertEqual(app_local.resolve_source_url(str(self.tmp / files[0]))[1], 'anna')
        with self.assertRaises(ds.AlreadySavedError) as raised:
            self.download(names)
        self.assertEqual(len(raised.exception.files), 3)
        second = self.download(names, again=True)[0]
        self.assertEqual({name.rsplit('/', 1)[0] for name in second}, {f'TikTok/anna/Carousels/2026-12-29 (2) {POST}'})
        self.assertEqual(len(list((self.tmp / folder).iterdir())), 3)

    def test_a_second_copy_of_an_instagram_carousel_is_still_known(self):
        folder = self.tmp / 'Instagram' / 'anna' / 'Carousels' / '2026-12-10 DAbcdefghij'
        folder.mkdir(parents=True)
        second = ds._second_folder(folder)
        self.assertEqual(second.name, '2026-12-10 (2) DAbcdefghij')
        self.assertEqual(creators.post_ids('instagram', path=str(second / '01 - a.jpg')), creators.post_ids('instagram', path=str(folder / '01 - a.jpg')))

    def test_one_photo_stays_in_the_creators_folder(self):
        self.assertEqual(self.download([f'{POST}_01 Hi.jpg', f'{POST} Hi.mp3'])[0][0].rsplit('/', 1)[0], 'TikTok/anna')

    def test_failure_leaves_nothing(self):
        with patch.object(ds, '_run_gallery_dl', return_value=(1, ['error'], 0)), self.assertRaises(RuntimeError):
            ds.gallery_download(TIKTOK, self.tmp / 'TikTok', None, lambda message: None)
        self.assertEqual(list((self.tmp / 'TikTok').iterdir()), [])


class SavedCopiesTests(TempDirTestCase):
    REEL = 'https://www.instagram.com/reel/DAbcdefghij/'

    def file(self, *parts):
        path = self.tmp.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'x')
        return str(path)

    def find(self, url, *rows, audio=False):
        return creators.saved_copies(url, [self.tmp], [{'url': link, 'file_path': path} for link, path in rows], audio)

    def test_history_and_disk(self):
        clip = self.file('Instagram', 'anna', 'Reels', 'Video by anna_DAbcdefghij.mp4')
        self.assertEqual(self.find('https://www.instagram.com/p/DAbcdefghij/?igsh=1', (self.REEL, clip)), [clip])
        self.assertEqual(self.find(self.REEL), [clip], 'also when history was cleared')
        self.assertEqual(self.find(self.REEL, audio=True), [], 'a video is not the song that was asked for')
        self.assertEqual(self.find('https://www.instagram.com/p/DZbcdefghij/', (self.REEL, clip)), [])
        Path(clip).unlink()
        self.assertEqual(self.find(self.REEL, (self.REEL, clip)), [], 'a deleted file can be fetched again')

    def test_a_carousel_with_a_missing_slide_is_not_complete(self):
        slides = [self.file('Instagram', 'anna', 'Carousels', '2026-12-01 DAbcdefghij', f'0{n} - a_D{n}bcdefghij.jpg') for n in (1, 2)]
        rows = [(self.REEL, slide) for slide in slides]
        self.assertEqual(self.find(self.REEL, *rows), slides)
        self.assertEqual(self.find(self.REEL), [], 'without history it may be unfinished')
        Path(slides[1]).unlink()
        self.assertEqual(self.find(self.REEL, *rows), [])

    def test_other_sites_go_by_the_link(self):
        clip = self.file('Twitter', 'anna', 'clip_1.mp4')
        self.assertEqual(self.find('https://x.com/anna/status/99?s=20', ('https://twitter.com/anna/status/99', clip)), [clip])
        self.assertEqual(self.find('https://x.com/anna/status/98', ('https://twitter.com/anna/status/99', clip)), [])


class PastedAgainTests(TempDirTestCase):
    def download(self, **options):
        client = app_local.app.test_client()
        client.get('/')
        with client.session_transaction() as session:
            headers = {'X-Media-Token': session['api_token']}
        response = client.post('/api/download', headers=headers, buffered=True, json={
            'url': 'https://example.com/clip', 'path': str(self.tmp / 'lib'), 'processing_options': {'identifySong': False, 'extractFrame': False}, **options})
        return [json.loads(line[6:]) for line in response.data.decode().splitlines() if line.startswith('data: ')][-1]

    def fake(self):
        class FakeYDL:
            def __init__(self, params):
                self.params = params

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def extract_info(self, url, download=False):
                return {'_type': 'video', 'id': 'a', 'title': 'Clip', 'ext': 'mp4', 'uploader': 'anna', 'webpage_url': 'https://example.com/clip'}

            def prepare_filename(self, info):
                return self.params['outtmpl'].replace('%(playlist_title,uploader)s', 'anna').replace(
                    '%(playlist_index|)s%(playlist_index& - |)s', '').replace('%(title)s_%(id)s', 'Clip_a').replace('%(ext)s', 'mp4')

            def process_ie_result(self, info, download=True):
                path = Path(self.prepare_filename(info))
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'v')
                return {**info, 'filepath': str(path)}
        return FakeYDL

    def test_a_link_pasted_again_says_so_and_can_be_downloaded_again(self):
        with patch.object(app_local.yt_dlp, 'YoutubeDL', self.fake()):
            first = self.download()
            self.assertEqual((first['saved_count'], first['already_path']), (1, None), first)
            with patch.object(app_local.yt_dlp.YoutubeDL, 'extract_info', side_effect=AssertionError('the site is not asked')):
                second = self.download()
            self.assertEqual((second['saved_count'], second['already_saved'], second['already_path']), (0, 1, first['file_path']))
            short = self.download(url='https://sho.rt/1')
            self.assertEqual((short['saved_count'], short['already_path']), (0, first['file_path']), 'a short link is recognised after it was looked up')
            third = self.download(download_again=True)
        self.assertEqual((third['saved_count'], Path(third['file_path']).name), (1, 'Clip_a (1).mp4'))
        self.assertEqual(len(list((self.tmp / 'lib').rglob('*.mp4'))), 2)

    def test_a_stopped_second_copy_leaves_nothing_and_other_files_stay(self):
        fake = self.fake()
        loading = {'Clip_a (1).f137.mp4': 'Clip_a (1).f137.mp4', 'Clip_a (1).fhls-1080.mp4': 'Clip_a (1).fhls-1080.mp4.part', 'Clip_a (1).f140.m4a': 'Clip_a (1).f140.m4a.part'}
        halves = ['Clip_a (1).f137.mp4', 'Clip_a (1).fhls-1080.mp4.part', 'Clip_a (1).fhls-1080.mp4.part-Frag3.part', 'Clip_a (1).fhls-1080.mp4.part-Frag4', 'Clip_a (1).fhls-1080.mp4.ytdl', 'Clip_a (1).f140.m4a.part']
        there = ['Clip_a (1).f22.mp4']  # was there before; yt-dlp only says that it has it
        others = ['Clip_a (1).final.mp4', 'Clip_a (1).final.mp4.part', 'Clip_a (1).fhls-1080.mp4.part-Fragment.mp4', 'Clip_a (1).txt', 'Clip_a.mp4.part', 'Clip_a (10).mp4.part', 'Clip_a.f137.mp4']

        def stopped(ydl, info, download=True):
            folder = Path(ydl.prepare_filename(info)).parent
            for name in halves + others:
                (folder / name).write_bytes(b'h')
            hook = ydl.params['progress_hooks'][0]
            for name, half in loading.items():
                hook({'status': 'downloading', 'filename': str(folder / name), 'tmpfilename': str(folder / half)})
            hook({'status': 'finished', 'filename': str(folder / there[0]), 'total_bytes': 1})
            app_local.cancel_flags['t1'] = True
            raise RuntimeError('Cancelled by user')
        with patch.object(app_local.yt_dlp, 'YoutubeDL', fake):
            folder = Path(self.download()['file_path']).parent
            (folder / there[0]).write_bytes(b'own')
            for needed, left in ((True, halves), (False, [])):
                with patch.object(fake, 'process_ie_result', stopped), patch.object(app_local.downloads, 'needs_parts', return_value=needed):
                    self.download(download_again=True, task_id='t1')
                self.assertEqual({path.name for path in folder.iterdir() if path.is_file()}, {'Clip_a.mp4', *there, *others, *left})
                for name in left:
                    (folder / name).unlink()

    def test_stop_with_the_real_yt_dlp(self):
        """In one piece and in many: with many, the half file stays open for as long as the error is still held somewhere."""
        class Slow(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_HEAD(self):
                self.do_GET(False)

            def do_GET(self, body=True):
                pieces = b''.join(b'#EXTINF:2,\n%d.ts\n' % number for number in range(60))
                data = b'#EXTM3U\n#EXT-X-TARGETDURATION:2\n' + pieces + b'#EXT-X-ENDLIST\n' if self.path.endswith('.m3u8') else bytes(60_000 if self.path.endswith('.ts') else 40_000_000)
                self.send_response(200)
                self.send_header('Content-Type', 'application/vnd.apple.mpegurl' if self.path.endswith('.m3u8') else 'video/mp4')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                try:
                    for at in range(0, len(data) if body else 0, 20_000):
                        self.wfile.write(data[at:at + 20_000])
                        time.sleep(0.01)
                except OSError:
                    pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Slow)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        real = app_local.yt_dlp.YoutubeDL.prepare_filename
        for name in ('v.mp4', 'w.m3u8'):
            halves, kept = [], set()

            def first_copy_is_there(ydl, info, *args, **more):
                path = real(ydl, info, *args, **more)
                if not kept:
                    base = os.path.splitext(path)[0]
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    for ending in ('.mp4', ' (1).final.mp4', ' (1).final.mp4.part'):
                        Path(base + ending).write_bytes(b'own')
                        kept.add(Path(base + ending))
                return path

            def stop_soon():
                end = time.monotonic() + 20
                while not halves and time.monotonic() < end:
                    halves.extend(path for path in (self.tmp / 'lib').rglob('* (1)*.part') if path not in kept and kept)
                    time.sleep(0.02)
                time.sleep(0.5)
                app_local.cancel_flags['t2'] = True
            stopper = threading.Thread(target=stop_soon)
            stopper.start()
            with self.subTest(name), patch.object(app_local.yt_dlp.YoutubeDL, 'prepare_filename', first_copy_is_there), \
                    patch.object(app_local.downloads, '_closing', False):  # a test of the exit may have closed it
                self.download(url=f'http://127.0.0.1:{server.server_port}/{name}', download_again=True, task_id='t2')
                stopper.join()
                self.assertTrue(halves, 'it was really being loaded')
                folder = halves[0].parent
                self.assertEqual({path for path in folder.iterdir() if path.name.startswith(name[0])}, kept)

    def test_a_second_copy_that_is_whole_stays_when_a_later_step_is_stopped(self):
        base = str(self.tmp / 'Clip (1)')
        half = app_local.HalfLoaded(base)
        Path(base + '.mp4').write_bytes(b'whole')
        half.note({'status': 'downloading', 'filename': base + '.mp4', 'tmpfilename': base + '.mp4.part'})
        half.remove()
        self.assertTrue(Path(base + '.mp4').is_file())


if __name__ == '__main__':
    unittest.main()
