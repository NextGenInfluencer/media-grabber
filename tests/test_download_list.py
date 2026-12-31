"""The list under "Your downloads", Instagram's wish for a pause, and new download tools without a restart."""
import tests._isolation  # Must precede application imports.
import http.server
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

import app_local
import download_support as ds
import ig_gallery_dl
import job_process
import profile_download as pd
from download_list import DownloadList
from turns import Turns

POST = 'https://www.instagram.com/p/{}/'


def until(check, seconds=10):
    end = time.monotonic() + seconds
    while not check():
        if time.monotonic() > end:
            raise AssertionError('It did not happen in time')
        time.sleep(0.01)


class ListTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='mg-list-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.file = self.tmp / 'download_list.json'
        self.asked, self.cancelled, self.stopped, self.answers = [], [], [], {}
        self.go = threading.Event()
        self.go.set()
        self.held = False
        self.list = self.open()
        self.addCleanup(lambda: (self.list.close(), self.go.set()))

    def open(self, **more):
        return DownloadList(self.file, self.run_one, self.cancelled.append, lambda: self.held, **more)

    def run_one(self, payload):
        self.asked.append(payload['url'])
        yield {'status': 'Downloading: 10%'}
        while not self.go.wait(0.01):
            if payload['task_id'] in self.stopped:
                yield {'error': 'Cancelled by user', 'done': True}
                return
            yield {}
        yield self.answers.get(payload['url'], {'done': True, 'status': 'All Downloads Complete!', 'file_path': 'a.mp4', 'saved_count': 1})

    def add(self, *names, **payload):
        return self.list.add([{'payload': {'url': f'https://x/{name}', **payload}, 'info': {'title': name, 'posts': [1]}} for name in names])

    def states(self, a_list=None):
        return {entry['url'][-1]: entry['state'] for entry in (a_list or self.list).entries()}

    def ended(self):
        until(lambda: not self.list.unfinished())

    def test_when_half_of_a_second_copy_is_still_needed(self):
        self.go.clear()
        self.add('a', download_again=True)
        until(lambda: self.states() == {'a': 'running'})
        self.add('b')
        self.assertFalse(self.list.needs_parts('https://x/a'))
        self.assertFalse(self.list.needs_parts('https://x/b'), 'a first copy has files of another name')
        self.add('a', download_again=True)
        self.assertTrue(self.list.needs_parts('https://x/a'))
        self.list.stop()
        self.list.close()
        self.assertTrue(self.list.needs_parts('https://x/a'), 'it goes on when the app opens again')

    def test_one_after_another_in_the_order_they_were_pasted(self):
        self.go.clear()
        self.add('a', 'b')
        self.add('c')
        until(lambda: self.asked)
        self.assertEqual(self.states(), {'c': 'waiting', 'a': 'running', 'b': 'waiting'})
        self.assertEqual([entry['url'][-1] for entry in self.list.entries()], ['c', 'a', 'b'], 'the newest are on top')
        self.assertEqual(self.list.unfinished(), 3)
        self.go.set()
        self.ended()
        self.assertEqual([url[-1] for url in self.asked], ['a', 'b', 'c'])
        first = self.list.entries()[0]
        self.assertEqual((first['info'], first['result']['file_path'], first['message']), ({'title': 'c'}, 'a.mp4', ''))

    def test_side_by_side_but_one_at_a_time_for_a_site_that_blocks(self):
        site = lambda payload: {'slow'} if 'slow' in payload['url'] else set()
        self.list = self.open(at_once=lambda: 3, alone=site)
        self.go.clear()
        self.list.add([{'payload': {'url': f'https://x/{name}'}} for name in ('slow1', 'slow2', 'a', 'a', 'b', 'c')])
        until(lambda: len(self.asked) == 3)
        time.sleep(0.1)
        self.assertEqual(sorted(url[10:] for url in self.asked), ['a', 'b', 'slow1'], 'nothing overtakes without need, and no link runs twice')
        self.list.stop(next(entry['id'] for entry in self.list.entries() if entry['url'].endswith('slow1')))
        self.stopped.extend(entry['id'] for entry in self.list.entries() if entry['url'].endswith('slow1'))
        until(lambda: len(self.asked) == 4)
        self.assertEqual(self.asked[-1], 'https://x/slow2')
        self.go.set()
        self.ended()
        self.assertEqual(len(self.asked), 6)

    def test_new_tools_wait_until_nothing_else_runs(self):
        ready, order = threading.Event(), []

        def prepare(report, stopped):
            order.append([entry['state'] for entry in self.list.entries()].count('running'))
            ready.wait(10)
        self.list = self.open(at_once=lambda: 3, prepare=prepare)
        self.go.clear()
        self.add('a')
        until(lambda: self.asked)
        self.add('b', update_tools=True)
        self.add('c')
        time.sleep(0.1)
        self.assertEqual(self.states(), {'a': 'running', 'b': 'waiting', 'c': 'waiting'})
        self.go.set()
        until(lambda: order)
        time.sleep(0.1)
        self.assertEqual((order, self.states()['c']), ([1], 'waiting'), 'nothing starts while the tools change')
        ready.set()
        self.ended()
        self.assertEqual([url[-1] for url in self.asked], ['a', 'b', 'c'])

    def test_a_restart_loses_nothing_and_runs_nothing_twice(self):
        self.answers['https://x/b'] = {'error': 'Private video', 'tools_may_help': True}
        self.add('a', 'b')
        self.ended()
        self.go.clear()
        self.add('c', 'd')
        until(lambda: len(self.asked) == 3)
        self.list.close()  # the app is closed while "c" runs, which stops it
        self.go.set()
        until(lambda: self.list._worker is None)
        again = self.open()
        self.assertEqual(self.states(again), {'c': 'waiting', 'd': 'waiting', 'b': 'failed'}, '"a" is in the Library')
        self.assertEqual(again.entries()[-1]['message'], 'Private video')
        self.asked.clear()
        again.start()
        until(lambda: not again.unfinished())
        self.assertEqual([url[-1] for url in self.asked], ['c', 'd'])

    def test_a_broken_file_and_foreign_entries_do_no_harm(self):
        self.file.write_text('[{"id": 1}, 5, {"payload": {"url": "https://x/a"}, "state": "running"}]', encoding='utf-8')
        self.assertEqual(self.states(self.open()), {'a': 'waiting'})
        self.file.write_text('{broken', encoding='utf-8')
        self.assertEqual(self.open().entries(), [])

    def test_stop(self):
        self.go.clear()
        running, waiting = self.add('a', 'b')
        until(lambda: self.asked)
        self.list.stop(waiting)
        self.assertEqual(self.states(), {'a': 'running', 'b': 'stopped'})
        self.list.stop()
        self.assertTrue(self.list.entries()[0]['stopping'])
        self.stopped.extend(self.cancelled)  # the download notices it a little later
        self.ended()
        self.assertEqual(self.states(), {'a': 'stopped', 'b': 'stopped'})
        self.assertIn(running, self.stopped)
        self.assertEqual({entry['message'] for entry in self.list.entries()}, {'Stopped'})
        self.list.clear_ended()
        self.assertEqual(self.list.entries(), [])

    def test_try_again_keeps_the_place_in_the_list(self):
        self.answers['https://x/b'] = {'error': 'Metadata cleanup failed', 'saved_count': 1}
        self.add('a', 'b', 'c')
        self.ended()
        failed = self.list.entries()[1]
        self.assertIsNone(self.list.retry('unknown', {}))
        seen = []
        self.list._run = lambda payload: iter([seen.append(payload) or {'done': True}])
        new = self.list.retry(failed['id'], {'browser': 'firefox'})
        self.ended()
        self.assertEqual([entry['id'] for entry in self.list.entries()][1], new)
        self.assertEqual((seen[0]['browser'], seen[0]['task_id'], seen[0]['download_again']), ('firefox', new, True))

    def test_new_tools_come_before_the_link(self):
        order = []
        self.list = self.open(prepare=lambda report, stopped: (report('Updating the download tools…'), order.append(stopped())))
        entry, = self.add('a', update_tools=True)
        self.ended()
        self.assertEqual((order, len(self.asked)), ([False], 1))
        self.list.retry(entry, {})
        self.ended()
        self.assertEqual(len(order), 1, 'only once')

    def test_errors_and_silence_end_as_failed(self):
        def broken(payload):
            if payload['url'].endswith('b'):
                raise RuntimeError('Boom')
            return iter([{}])
        self.list._run = broken
        with patch('traceback.print_exc'):
            self.add('a', 'b')
            self.ended()
        self.assertEqual([entry['message'] for entry in self.list.entries()], ['The download ended without an answer. Try again.', 'Boom'])

    def test_waits_while_something_is_installed(self):
        self.held = True
        self.add('a')
        time.sleep(0.1)
        self.assertEqual((self.states(), self.asked), ({'a': 'waiting'}, []))
        self.held = False
        self.ended()

    def test_late_titles_and_pauses(self):
        self.go.clear()
        self.list.add([{'payload': {'url': f'https://x/{name}'}} for name in 'abc'])
        until(lambda: self.asked)
        self.list.describe('https://x/b', {'title': 'Later'})
        self.assertEqual(self.list.entries()[1]['info'], {'title': 'Later'})
        self.list.stop_waiting(lambda url: url.endswith('b'), 'Wait')
        self.assertEqual(self.states(), {'a': 'running', 'b': 'failed', 'c': 'waiting'})


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.client = app_local.app.test_client()
        self.client.get('/')
        with self.client.session_transaction() as session:
            self.headers = {'X-Media-Token': session['api_token']}
        for name in ('_instagram_ready_at', '_youtube_ready_at'):
            self.addCleanup(setattr, app_local, name, 0.0)
        self.addCleanup(app_local.downloads.clear_ended)
        app_local.downloads._closing = False  # a test of the exit may have closed it

    def post(self, path, body=None):
        return self.client.post(f'/api/downloads{path}', json=body or {}, headers=self.headers)

    def rows(self):
        return self.client.get('/api/downloads').get_json()['entries']

    def add(self, *links, **payload):
        answer = self.post('', {'items': [{'payload': {'url': link, 'processing_options': {}, **payload}} for link in links]})
        self.assertEqual(answer.status_code, 200)
        return answer.get_json()['ids']

    def ended(self):
        until(lambda: not app_local.downloads.unfinished())

    def test_the_list_over_the_routes(self):
        for body in ({}, {'items': [5]}, {'items': [{'payload': {'url': 'ftp://x'}}]}):
            self.assertEqual(self.post('', body).status_code, 400)
        with patch.object(app_local, 'start_download', side_effect=lambda data: (app_local.jsonify(error='Not today'), 400)):
            entry, = self.add('https://vimeo.com/1')
            self.ended()
            row, = self.rows()
            self.assertEqual((row['id'], row['state'], row['message']), (entry, 'failed', 'Not today'))
            new = self.post(f'/{entry}/retry', {'browser': 'none', 'evil': 1}).get_json()['id']
            self.ended()
        self.assertNotEqual(new, entry)
        version = self.client.get('/api/downloads').get_json()['version']
        self.assertEqual(self.client.get(f'/api/downloads?after={version}').get_json(), {'version': version})
        self.assertEqual(self.post(f'/{entry}/retry').status_code, 404)
        self.post('/describe', {'url': 'https://vimeo.com/1', 'info': {'title': 'Sea'}})
        self.assertEqual(self.rows()[0]['info'], {'title': 'Sea'})
        for path in (f'/{new}/stop', '/stop', '/clear'):
            self.assertEqual(self.post(path).status_code, 200)
        self.assertEqual(self.rows(), [])

    def test_how_many_at_once_is_kept(self):
        address = '/api/downloads/at_once'
        self.addCleanup(app_local.save_setting, app_local.APP_SETTINGS_FILE, 'downloads_at_once', 3)
        self.assertEqual(self.client.get(address).get_json(), {'count': 3})
        self.assertEqual(self.post('/at_once', {'count': 40}).status_code, 400)
        self.assertEqual(self.post('/at_once', {'count': 5}).get_json(), {'count': 5})
        self.assertEqual(app_local.downloads_at_once(), 5)

    def test_sites_side_by_side_and_never_two_questions_to_one_that_blocks(self):
        together, most, lock = {}, {}, threading.Lock()

        def answer(data):
            sites = {ds.platform_folder(link) for link in data['url'].split()}
            with lock:
                for site in sites:
                    together[site] = together.get(site, 0) + 1
                    most[site] = max(most.get(site, 0), together[site])
                most['all'] = max(most.get('all', 0), sum(together.values()))
            time.sleep(0.15)
            with lock:
                for site in sites:
                    together[site] -= 1
            return app_local.jsonify(done=True), 200
        with patch.object(app_local, 'start_download', side_effect=answer):
            self.add(*(POST.format(name) for name in 'ABC'), *(f'https://youtu.be/{number}' for number in range(3)),
                     *(f'https://vimeo.com/{number}' for number in range(4)))
            self.ended()
        self.assertEqual((most['Instagram'], most['YouTube']), (1, 1))
        self.assertEqual(most['all'], 3)

    def test_the_other_instagram_links_stop_when_instagram_asks_for_a_pause(self):
        links = [POST.format(name) for name in 'AB']
        with patch.object(app_local, 'gallery_download', side_effect=ds.InstagramPauseError(ds.INSTAGRAM_SLOW_DOWN)) as asked, \
                patch.object(app_local, 'INSTAGRAM_PAUSE', (0, 0)):
            # One row with two posts, then a row of its own.
            self.add('\n'.join(links), POST.format('C'))
            self.ended()
        self.assertEqual(asked.call_count, 1, 'Instagram is not asked again')
        rows = self.rows()
        self.assertEqual([row['state'] for row in rows], ['failed', 'failed'])
        self.assertEqual(rows[0]['message'], f'{ds.INSTAGRAM_SLOW_DOWN} 2 posts were not downloaded.')
        self.assertEqual(rows[1]['message'], ds.INSTAGRAM_SLOW_DOWN)
        self.assertFalse(rows[0]['result'].get('login_required') or rows[0]['result'].get('tools_may_help'))

    def test_pauses_only_between_posts_that_ask_instagram(self):
        jobs = [{'url': POST.format(name), 'post': {'code': name} if name in 'BC' else None} for name in 'ABCD']
        waits = []
        with patch.object(app_local, 'gallery_download', side_effect=RuntimeError('x')), \
                patch.object(app_local, 'wait_for_instagram', side_effect=lambda report: waits.append(1)), \
                patch.object(app_local, 'expand_collection', return_value=(jobs, 0)):
            self.add('https://www.instagram.com/ana/')
            self.ended()
        self.assertEqual(len(waits), 2)
        self.assertGreater(app_local._instagram_ready_at, time.monotonic())
        said = []
        app_local._instagram_ready_at = time.monotonic() + 0.2
        app_local.wait_for_instagram(said.append)
        self.assertEqual(len(said), 1)
        self.assertLessEqual(app_local._instagram_ready_at, time.monotonic())

    def test_a_profile_skips_the_song_lookup_and_keeps_the_text(self):
        folder = Path(tempfile.mkdtemp(prefix='mg-song-'))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        steps = []
        video = folder / 'v.mp4'
        video.write_bytes(b'x')
        info = {'_type': 'playlist', 'entries': [{'filepath': str(video), 'description': 'Hello sea'}]}
        with patch.object(app_local, 'gallery_download', return_value=info), \
                patch.object(app_local, 'postprocess_download', side_effect=lambda entry, url, options, *rest: (steps.append(options), (str(video), []))[1]), \
                patch.object(app_local, 'expand_collection', return_value=([{'url': POST.format('A'), 'post': {}}], 0)), \
                patch.object(app_local, 'INSTAGRAM_PAUSE', (0, 0)):
            for link, more in (('https://www.instagram.com/ana/', {}), (POST.format('B'), {}), (POST.format('C'), {'skip_downloaded': True})):
                self.add(link, **more)
                self.ended()
        self.assertEqual([step.get('lookUpSong', True) for step in steps], [False, True, False])
        with patch.object(app_local, 'shazam_file') as shazam, patch.object(app_local, 'add_history_entry'):
            app_local.postprocess_download(info['entries'][0], POST.format('A'), {'extractFrame': False, 'lookUpSong': False}, lambda message: None)
        shazam.assert_not_called()
        texts = {file.name: file.read_text(encoding='utf-8') for file in folder.rglob('*.txt')}
        self.assertEqual(texts['v_caption.txt'], 'Hello sea')
        self.assertNotIn('Shazam', texts['v_song.txt'])


class TurnTests(unittest.TestCase):
    def test_first_come_first_served_and_stop_ends_the_waiting(self):
        turns, order, waited, stop = Turns(), [], [], threading.Event()

        def work(name):
            with turns.take('site', lambda: waited.append(name)):
                order.append(name)

        def given_up():
            with self.assertRaisesRegex(RuntimeError, 'Cancelled'), job_process.cancellation_scope(stop.is_set):
                with turns.take('site', lambda: waited.append('x')):
                    order.append('x')
        threads = [threading.Thread(target=work, args=(name,)) for name in 'ab']
        threads.insert(1, threading.Thread(target=given_up))
        with turns.take('site'):
            for number, thread in enumerate(threads, 1):
                thread.start()
                until(lambda number=number: len(waited) == number)
            with turns.take('another site'):
                pass
            stop.set()
            threads[1].join(5)
        for thread in threads:
            thread.join(5)
        self.assertEqual((order, waited, turns._lines), (['a', 'b'], ['a', 'x', 'b'], {}))

    def test_a_download_waits_for_a_check_of_the_same_site_only(self):
        said, passed = [], threading.Event()

        def ask(url):
            with app_local.turn_at(url, said.append):
                passed.set()
        with app_local.turns.take('YouTube'):
            ask('https://www.tiktok.com/@anna/video/7300000000000000001')
            self.assertTrue(passed.is_set())
            passed.clear()
            waiting = threading.Thread(target=ask, args=('https://youtu.be/abc',))
            waiting.start()
            until(lambda: said)
            self.assertFalse(passed.is_set())
        waiting.join(5)
        self.assertTrue(passed.is_set())
        self.assertEqual(said, ['Waiting for something else that is using YouTube...'])


class InstagramAnswerTests(unittest.TestCase):
    def test_a_pause_is_told_apart_from_a_login(self):
        for text, words in (("'429 Too Many Requests' for 'https://www.instagram.com/api'", ds.INSTAGRAM_SLOW_DOWN),
                            ('You have exceeded the rate-limit for accessing posts anonymously. Use --cookies', ds.INSTAGRAM_SLOW_DOWN),
                            ('HTTP Error 429: Too Many Requests', ds.INSTAGRAM_SLOW_DOWN),
                            ('checkpoint_required', ds.INSTAGRAM_CONFIRM),
                            ('HTTP redirect to challenge page (https://www.instagram.com/challenge/)', ds.INSTAGRAM_CONFIRM)):
            self.assertEqual(ds.instagram_pause(text), words, text)
            self.assertEqual(ds.friendly_download_error(text, POST.format('A')), words)
            with self.assertRaises(ds.InstagramPauseError):
                ds.raise_instagram_refusal(text)
        self.assertIsNone(ds.instagram_pause('login_required'))
        with self.assertRaises(ds.LoginRequiredError):
            ds.raise_instagram_refusal('login_required')
        self.assertIsNone(ds.raise_instagram_refusal('Something else'))
        self.assertEqual(ds.friendly_download_error(ds.INSTAGRAM_SLOW_DOWN, POST.format('A')), ds.INSTAGRAM_SLOW_DOWN)

    def test_profile_listing_and_gallery_dl(self):
        limited = (4, ["[instagram][error] HttpError: '429 Too Many Requests' for 'x'"], 0)
        with patch.object(ds, '_run_gallery_dl', return_value=limited), self.assertRaises(ds.InstagramPauseError):
            pd.list_collection('https://www.instagram.com/ana/')
        folder = Path(tempfile.mkdtemp(prefix='mg-ig-'))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        with patch.object(ds, 'instagram_download', side_effect=RuntimeError('odd')), \
                patch.object(ds, '_run_gallery_dl', return_value=limited) as run, self.assertRaises(ds.InstagramPauseError):
            ds.gallery_download(POST.format('A'), folder, None, lambda message: None)
        self.assertIn(f'extractor.instagram.sleep-request={ds.INSTAGRAM_REQUEST_PAUSE}', run.call_args.args[0])

    def test_gallery_dl_stops_at_once_when_it_is_limited(self):
        from gallery_dl import exception
        from gallery_dl.extractor.instagram import InstagramExtractor
        ig_gallery_dl.patch_gallery_dl_instagram()
        with self.assertRaises(exception.HttpError) as raised:
            InstagramExtractor._handle_429(MagicMock(), MagicMock(url='https://www.instagram.com/api?secret=1', status_code=429))
        self.assertEqual(ds.instagram_pause(str(raised.exception)), ds.INSTAGRAM_SLOW_DOWN)
        self.assertNotIn('secret', str(raised.exception))


class NewToolsTests(unittest.TestCase):
    def setUp(self):
        """Other tests hold on to the yt-dlp they were loaded with, so it comes back afterwards."""
        import urllib3.util.url as addresses
        is_yt_dlp = lambda name: name.split('.')[0] in ('yt_dlp', 'yt_dlp_ejs')
        before = {name: module for name, module in sys.modules.items() if is_yt_dlp(name)}
        users = [module for module in list(sys.modules.values()) if getattr(module, '__dict__', {}).get('yt_dlp') is before['yt_dlp']]
        extractor, pattern = ds.InstagramMediaIE, addresses._PERCENT_RE

        def back():
            for name in [name for name in sys.modules if is_yt_dlp(name)]:
                del sys.modules[name]
            sys.modules.update(before)
            for module in users:
                module.yt_dlp = before['yt_dlp']
            ds.InstagramMediaIE, addresses._PERCENT_RE = extractor, pattern
        self.addCleanup(back)

    def test_downloads_work_after_two_updates(self):
        """yt-dlp changes parts of urllib3 when it is loaded, and that must not pile up."""
        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(self.path.encode())

            def log_message(self, *args):
                pass
        with http.server.HTTPServer(('127.0.0.1', 0), Page) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            for _ in range(3):
                with app_local.yt_dlp.YoutubeDL({'quiet': True}) as ydl:
                    self.assertEqual(ydl.urlopen(f'http://127.0.0.1:{server.server_port}/a%20b').read(), b'/a%20b')
                ds.reload_yt_dlp()
            server.shutdown()

    def test_yt_dlp_is_loaded_again_everywhere(self):
        old, old_class = app_local.yt_dlp, ds.InstagramMediaIE
        self.assertEqual(ds.reload_yt_dlp(), old.version.__version__)
        for module in (app_local, ds, pd):
            self.assertIs(module.yt_dlp, sys.modules['yt_dlp'])
        self.assertIsNot(app_local.yt_dlp, old)
        self.assertIsNot(ds.InstagramMediaIE, old_class)
        self.assertTrue(issubclass(ds.InstagramMediaIE, ds.yt_dlp.extractor.instagram.InstagramIE))
        with app_local.yt_dlp.YoutubeDL({'quiet': True}) as ydl:
            self.assertTrue(ydl.get_info_extractor('Youtube').suitable('https://www.youtube.com/watch?v=BaW_jenozKc'))

    def test_the_old_one_stays_when_the_new_one_is_broken(self):
        old = app_local.yt_dlp
        with patch('importlib.import_module', side_effect=ImportError('broken')), self.assertRaises(ImportError):
            ds.reload_yt_dlp()
        self.assertIs(sys.modules['yt_dlp'], old)
        self.assertIs(app_local.yt_dlp, old)

    def test_update_before_a_retry(self):
        said = []
        for result, reloads, words in (({'ok': True, 'updated': {'yt-dlp': {}}, 'message': ''}, 1, None),
                                       ({'ok': True, 'updated': {}, 'message': ''}, 0, None),
                                       ({'ok': False, 'message': 'no'}, 0, 'the old version is back')):
            with patch.object(app_local, 'update_download_engines', return_value=result), \
                    patch.object(app_local, 'reload_yt_dlp') as reload:
                said.clear()
                app_local._update_download_tools(said.append, lambda: False)
            self.assertEqual(reload.call_count, reloads)
            self.assertIn(words or 'Updating', said[-1])
        with patch.object(app_local, 'update_download_engines') as update, patch.dict(app_local.running_links, {'t': []}):
            app_local._update_download_tools(said.append, lambda: True)
        update.assert_not_called()


if __name__ == '__main__':
    unittest.main()
