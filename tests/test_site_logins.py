"""Connect Instagram and Connect TikTok: what is kept, who gets to see it, and what Disconnect removes."""
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import tests._isolation  # noqa: F401  (storage first)
import app_local
import download_support as ds
import site_logins as logins

HOME = 'https://www.instagram.com/'


def cookie(name, value='SECRET', domain='.instagram.com', **more):
    return {'name': name, 'value': value, 'domain': domain, 'path': '/', 'expires': time.time() + 9999, 'secure': True,
            'httpOnly': name == 'sessionid', 'session': False, **more}


INSTAGRAM = [cookie('sessionid'), cookie('ds_user_id', '42'), cookie('csrftoken')]
TIKTOK = [cookie('sessionid', domain='.tiktok.com'), cookie('sid_tt', domain='.tiktok.com')]


class LoginCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        environment = patch.dict(os.environ, {'MEDIA_GRABBER_DATA_DIR': folder.name})
        environment.start()
        self.addCleanup(environment.stop)


class FileTests(LoginCase):
    def test_signed_in_only_when_the_site_is_done(self):
        self.assertTrue(logins.signed_in('instagram', HOME + 'accounts/onetap/', INSTAGRAM))
        self.assertFalse(logins.signed_in('instagram', HOME, INSTAGRAM[:1]))
        self.assertFalse(logins.signed_in('instagram', HOME + 'challenge/1/', INSTAGRAM))
        self.assertFalse(logins.signed_in('instagram', HOME + 'accounts/login/two_factor', INSTAGRAM))
        self.assertFalse(logins.signed_in('instagram', 'https://instagram.com.example.com/', INSTAGRAM))
        self.assertFalse(logins.signed_in('instagram', HOME, [cookie('sessionid', ''), INSTAGRAM[1]]))
        self.assertFalse(logins.signed_in('tiktok', 'https://www.tiktok.com/', INSTAGRAM))

    def test_each_site_comes_and_goes_alone(self):
        self.assertFalse(logins.any_connected())
        logins.save('instagram', [*INSTAGRAM, cookie('other', domain='.example.com')])
        logins.save('tiktok', TIKTOK)
        text = logins.path().read_text(encoding='utf-8')
        self.assertNotIn('example.com', text)
        self.assertIn('#HttpOnly_.instagram.com\tTRUE\t/\tTRUE\t', text)
        self.assertTrue(logins.disconnect('instagram'))
        self.assertEqual((logins.is_connected('instagram'), logins.is_connected('tiktok')), (False, True))
        self.assertNotIn('instagram', logins.path().read_text(encoding='utf-8'))
        self.assertTrue(logins.disconnect('tiktok'))
        self.assertFalse(logins.path().exists())
        self.assertFalse(logins.disconnect('tiktok'))

    def test_a_new_login_replaces_the_old_one(self):
        logins.save('instagram', INSTAGRAM)
        logins.save('instagram', [cookie('sessionid', 'NEW'), INSTAGRAM[1]])
        text = logins.path().read_text(encoding='utf-8')
        self.assertNotIn('SECRET', text)
        self.assertEqual(text.count('sessionid'), 1)

    def test_an_expired_login_is_not_connected(self):
        logins.save('instagram', [cookie('sessionid', expires=time.time() - 5), INSTAGRAM[1]])
        self.assertFalse(logins.is_connected('instagram'))
        logins.save('instagram', [cookie('sessionid', expires=-1, session=True), INSTAGRAM[1]])
        self.assertTrue(logins.is_connected('instagram'))

    def test_a_cookie_that_would_break_the_file_is_left_out(self):
        logins.save('instagram', [*INSTAGRAM, cookie('bad', 'a\tb'), cookie('worse', 'a\nb'), cookie('')])
        self.assertEqual(len(logins._lines()), 3)

    def test_a_damaged_line_is_left_out(self):
        logins.save('instagram', INSTAGRAM)
        logins.path().write_text(logins.path().read_text(encoding='utf-8') + '.tiktok.com\tTRUE\t/\tTRUE\tsoon\tsessionid\tx\n', encoding='utf-8')
        self.assertTrue(logins.is_connected('instagram'))
        self.assertFalse(logins.is_connected('tiktok'))

    def test_the_login_is_kept_outside_documents(self):
        with patch.dict(os.environ, {'LOCALAPPDATA': str(self.data)}):
            self.assertTrue(logins.folder().is_relative_to(self.data / 'cookies'))
            del os.environ['MEDIA_GRABBER_DATA_DIR']
            self.assertEqual(logins.folder(), self.data / 'MediaGrabberLogins')


class ToolTests(LoginCase):
    def test_yt_dlp_reads_it_again_and_again_and_never_writes(self):
        import yt_dlp
        logins.save('instagram', INSTAGRAM)
        before = logins.path().read_bytes()
        options, arguments = ds.cookie_options('connected')
        for _ in range(2):
            with yt_dlp.YoutubeDL({'quiet': True, **options}) as ydl:
                self.assertEqual({found.name for found in ydl.cookiejar}, {'sessionid', 'ds_user_id', 'csrftoken'})
                ydl.cookiejar.clear()
        self.assertEqual(logins.path().read_bytes(), before)
        self.assertEqual(arguments, ['--cookies', str(logins.path()), '-o', 'cookies-update=false'])

    def test_gallery_dl_reads_it(self):
        from gallery_dl import util
        logins.save('instagram', INSTAGRAM)
        with logins.path().open(encoding='utf-8') as file:
            self.assertEqual({found.name for found in util.cookiestxt_load(file)}, {'sessionid', 'ds_user_id', 'csrftoken'})

    def test_without_a_connected_site_it_is_like_no_login(self):
        self.assertEqual(ds.cookie_options('connected'), ({}, []))
        self.assertFalse(ds._uses_login_session('connected'))
        self.assertEqual(ds.background_login('https://www.tiktok.com/@a'), 'none')
        logins.save('tiktok', TIKTOK)
        self.assertFalse(ds._uses_login_session('connected'))   # it says whether Instagram has one
        self.assertEqual(ds.background_login('https://vm.tiktok.com/x/'), 'connected')
        self.assertEqual(ds.background_login('https://www.instagram.com/p/x/'), 'none')
        ds.import_cookie_bytes(b'# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\ta\tb\n')
        self.assertEqual(ds.background_login('https://youtu.be/x'), 'cookies.txt')   # the login of another site is no reason to skip it
        logins.save('instagram', INSTAGRAM)
        self.assertTrue(ds._uses_login_session('connected'))


class ConnectorTests(LoginCase):
    def setUp(self):
        super().setUp()
        self.windows = MagicMock()
        self.connector = logins.Connector(self.windows)

    def finish(self, result):
        self.windows.call_args.args[-1](result)

    def test_from_the_window_to_the_file(self):
        self.connector.open('instagram')
        title, address = self.windows.call_args.args[:2]
        self.assertEqual((title, address), ('Connect Instagram', HOME + 'accounts/login/'))
        self.assertEqual(self.connector.state()['waiting'], 'instagram')
        self.connector.open('instagram')   # a second click brings the same window forward
        self.windows.assert_called_once()
        with self.assertRaises(RuntimeError):
            self.connector.open('tiktok')
        self.finish(INSTAGRAM)
        state = self.connector.state()
        self.assertEqual((state['waiting'], state['last']), (None, {'site': 'instagram', 'outcome': 'connected'}))
        self.assertTrue(state['sites']['instagram']['connected'])
        self.assertNotIn('SECRET', str(state))

    def test_closed_and_failed(self):
        for result, outcome in ((None, 'closed'), (OSError('no'), 'failed'), ([], 'failed')):
            self.connector.open('tiktok')
            self.finish(result)
            self.assertEqual(self.connector.state()['last'], {'site': 'tiktok', 'outcome': outcome})
        with patch.object(logins, 'save', side_effect=OSError('SECRET')), patch('builtins.print') as said:
            self.connector.open('tiktok')
            self.finish(TIKTOK)
        self.assertEqual(self.connector.state()['last']['outcome'], 'failed')
        self.assertNotIn('SECRET', str(said.call_args_list))

    def test_disconnect_takes_what_a_window_left_behind(self):
        logins.save('instagram', INSTAGRAM)
        left = logins.folder() / 'window-abc'
        left.mkdir()
        self.connector.open('tiktok')
        self.connector.disconnect('instagram')
        self.assertTrue(left.exists())    # it may be the window that is open now
        self.finish(None)
        self.connector.disconnect('instagram')
        self.assertFalse(left.exists())

    def test_what_a_window_left_behind_goes(self):
        left = logins.folder() / 'window-abc' / 'EBWebView'
        left.mkdir(parents=True)
        logins.save('tiktok', TIKTOK)
        logins.clear_leftovers()
        self.assertFalse(left.parent.exists())
        self.assertTrue(logins.is_connected('tiktok'))


class RouteTests(LoginCase):
    def setUp(self):
        super().setUp()
        self.client = app_local.app.test_client()
        self.client.get('/')
        with self.client.session_transaction() as session:
            self.headers = {'X-Media-Token': session['api_token']}
        self.window = MagicMock()
        for name, value in (('connector', logins.Connector(self.window)), ('_can_connect', lambda: self.available)):
            changed = patch.object(app_local, name, value)
            changed.start()
            self.addCleanup(changed.stop)
        self.available = True

    def test_connect_and_disconnect(self):
        self.assertFalse(self.client.get('/api/logins').json['sites']['instagram']['connected'])
        self.assertEqual(self.client.post('/api/logins/instagram').status_code, 403)   # another program
        self.assertEqual(self.client.post('/api/logins/example', headers=self.headers).status_code, 404)
        self.assertEqual(self.client.post('/api/logins/instagram', headers=self.headers).json['waiting'], 'instagram')
        self.assertEqual(self.client.post('/api/logins/tiktok', headers=self.headers).status_code, 409)
        self.window.call_args.args[-1](INSTAGRAM)
        answer = self.client.get('/api/logins')
        self.assertTrue(answer.json['sites']['instagram']['connected'])
        self.assertNotIn('SECRET', answer.get_data(as_text=True))
        self.assertFalse(self.client.delete('/api/logins/instagram', headers=self.headers).json['sites']['instagram']['connected'])
        self.assertFalse(logins.path().exists())

    def test_a_pc_without_webview2(self):
        self.available = False
        self.assertFalse(self.client.get('/api/logins').json['available'])
        answer = self.client.post('/api/logins/instagram', headers=self.headers)
        self.assertEqual(answer.status_code, 400)
        self.assertIn('WebView2', answer.json['error'])
        self.window.assert_not_called()


@unittest.skipUnless(os.name == 'nt', 'Windows only')
class WindowTests(LoginCase):
    def window(self, signed_in=lambda address, cookies: False):
        import login_window
        self.done, self.result = threading.Event(), []
        root = Path(app_local.app.root_path)
        return login_window.LoginWindow('Login unit test', HOME, str(self.data), str(root), str(root / 'assets/app_icon.ico'), signed_in,
                                        lambda result: (self.result.append(result), self.done.set()))

    def test_closing_it_ends_everything_once(self):
        import own_window as own
        window = self.window()
        self.assertTrue(window.start())
        os.makedirs(window.data_folder)
        own.win.PostMessage(window.hwnd, own.win.WM_CLOSE, 0, 0)
        window.cancel()
        self.assertTrue(self.done.wait(5))
        for _ in range(50):
            if not os.path.exists(window.data_folder):
                break
            time.sleep(0.1)
        self.assertFalse(os.path.exists(window.data_folder))
        self.assertEqual(self.result, [None])

    def test_without_webview2_it_says_so(self):
        window = self.window()
        with patch('own_window.load_loader', return_value=MagicMock()), patch('own_window.win._declare', return_value=lambda *_: -1), \
                patch('own_window.win.bring_forward'), patch('own_window.win.ShowWindow'):
            window.open()
            self.assertTrue(self.done.wait(5))
        self.assertIsInstance(self.result[0], OSError)

    def test_a_second_window_of_the_site_cannot_keep_the_browser(self):
        import subprocess
        import sys
        import login_window
        window = self.window()
        for seconds, ended_by_itself in ((0, True), (60, False)):
            process = subprocess.Popen([sys.executable, '-c', f'import time; time.sleep({seconds})'])
            self.addCleanup(process.kill)
            window._browser = login_window.win.OpenProcess(login_window.SYNCHRONIZE_AND_TERMINATE, False, process.pid)
            with patch.object(login_window, 'GRACE', 5000 if ended_by_itself else 100):
                window._end_browser()
            self.assertEqual(process.wait(5), 0)
            self.assertIsNone(window._browser)

    def test_only_safe_addresses_and_no_permissions(self):
        import login_window
        import own_window as own
        window = self.window()
        for link, allowed in ((HOME, True), ('https://accounts.google.com/', True), ('about:blank', True), ('http://www.instagram.com/', False),
                              ('ms-settings:', False), ('file:///C:/a.html', False)):
            with patch.object(own, 'get_text', return_value=link), patch.object(own, 'put') as put:
                window._navigation(None, 'details')
                self.assertEqual(put.called, not allowed, link)
        with patch.object(own, 'put') as put:
            window._permission(None, 'details')
        self.assertEqual(put.call_args.args[1:3], (7, login_window.DENY))

    def test_a_lost_answer_is_asked_for_again(self):
        import login_window
        import own_window as own
        window = self.window()
        window._view = 'view'
        with patch.object(own, 'get_text', return_value=HOME), patch.object(own, 'call', side_effect=[OSError('page is loading'), None]) as call:
            with self.assertRaises(OSError):
                window._look()
            window._look()
            self.assertEqual(call.call_count, 1)   # not yet
            window._asked -= login_window.ANSWER_LIMIT
            window._look()
            self.assertEqual(call.call_count, 2)

    def test_cookies_end_it_only_when_signed_in(self):
        import ctypes
        import own_window as own
        answer = ctypes.create_unicode_buffer('{"cookies": [{"name": "a"}]}')
        for signed_in in (False, True):
            window = self.window(lambda address, cookies: signed_in)
            window._view, window._asked = 'view', time.monotonic()
            with patch.object(own, 'get_text', return_value=HOME), patch.object(window, '_later') as later:
                window._cookies(-1, None)
                later.assert_not_called()
                window._cookies(0, ctypes.addressof(answer))
            self.assertEqual(later.called, signed_in)
            self.assertFalse(window._asked)


if __name__ == '__main__':
    unittest.main()
