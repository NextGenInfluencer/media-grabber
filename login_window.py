"""The window in which someone signs in to Instagram or TikTok, so that the app can use that login.

It shows the site's own login page and nothing of the app. The app runs no script in it and never sees what is typed.
Once the site has signed the person in, the window asks WebView2 for the cookies of that one site, closes itself, and
deletes everything else the site left behind. Import this on Windows only.
"""
import ctypes
import json
import os
import shutil
import threading
import time
import urllib.parse
import uuid

import own_window as own
import win_desktop as win

LOOK_EVERY = 1  # seconds
ANSWER_LIMIT = 5  # seconds; an answer that takes longer got lost, for example while another page loaded
COOKIES_ANSWER = '5c4889f0-5ef6-4c5a-952c-d8f1b92d0574'
DENY = 2
GRACE = 3000  # milliseconds that WebView2 gets to end by itself
SYNCHRONIZE_AND_TERMINATE = 0x100001
_kept = []  # the handlers of closed windows: WebView2 may still let go of one later, which must not crash the app
UnregisterClass = win._declare(win.user32, 'UnregisterClassW', ctypes.c_int, ctypes.c_wchar_p, ctypes.c_void_p)
WaitFor = win._declare(win.kernel32, 'WaitForSingleObject', ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32)
SetWindowText = win._declare(win.user32, 'SetWindowTextW', ctypes.c_int, ctypes.c_void_p, ctypes.c_wchar_p)


class LoginWindow(own.OwnWindow):
    """One sign-in. ``on_done(cookies)`` is called once: with the cookies, or with None when the window was closed.

    ``signed_in(address, cookies)`` says whether the site has let the person in. ``on_done`` gets an OSError when the
    window could not be shown.
    """

    first_size = (520, 780)

    def __init__(self, title, start, folder, loader_folder, icon_path, signed_in, on_done):
        parts = urllib.parse.urlsplit(start)
        super().__init__(title, f'{parts.scheme}://{parts.netloc}', os.path.join(folder, f'window-{uuid.uuid4().hex}'),
                         loader_folder, icon_path, self.cancel, self.cancel, lambda: None)
        self.window_class = f'MediaGrabberLogin{uuid.uuid4().hex}'  # a window class belongs to one Python object
        self._start = start[len(self.home):] or '/'
        self._signed_in, self._on_done = signed_in, on_done
        self._result, self._ended, self._asked = None, False, 0.0
        self._browser = None  # the WebView2 process of this window; no other window shares it
        self._answer = own.Handler(COOKIES_ANSWER, self._cookies, answer=True)

    # --- From any thread ---

    def open(self):
        if self.start():
            self.show(self._start)
            threading.Thread(target=self._watch, name='login-window', daemon=True).start()

    def cancel(self):
        self._later(lambda: self._end(None))

    def _watch(self):
        while not self._ended:
            time.sleep(LOOK_EVERY)
            if not self._ended:
                self._later(self._look)

    # --- On the window's thread ---

    def _run(self):
        super()._run()
        if not self.hwnd:
            self._ended, self._result = True, OSError('No window')
        _kept.append((self._keep, self._answer))
        self._view = None
        if self._environment not in (None, True):
            own.call(self._environment, 2)  # Release: with it the last WebView2 process ends
            self._environment = None
        UnregisterClass(self.window_class, win.GetModuleHandle(None))
        threading.Thread(target=self._after, name='login-done', daemon=True).start()

    def _after(self):
        self._on_done(self._result)
        self._end_browser()
        remove_folder(self.data_folder)

    def _end_browser(self):
        """A second window that the site opened, such as "Continue with Google", would keep WebView2 and the login alive."""
        if self._browser:
            if WaitFor(self._browser, GRACE):
                win.TerminateProcess(self._browser, 0)
                WaitFor(self._browser, GRACE)
            win.CloseHandle(self._browser)
            self._browser = None

    def _end(self, result):
        if self._ended:
            return
        self._ended, self._result = True, result
        win.ShowWindow(self.hwnd, win.SW_HIDE)
        if self._controller:
            own.call(self._controller, 24)
            self._controller = None
        own.DestroyWindow(self.hwnd)
        win.PostQuitMessage(0)

    def _failed(self, code):
        self._end(OSError(f'WebView2 did not start ({code & 0xffffffff:#x})'))

    def _controller_ready(self, code, controller):
        if self._ended:
            return
        if code < 0 or not controller:
            self._failed(code)
            return
        own.call(controller, 1)
        self._controller = controller
        self._view = own.get(controller, 25)
        self._browser = win.OpenProcess(SYNCHRONIZE_AND_TERMINATE, False, own.get(self._view, 37, ctypes.c_uint32))
        settings = own.get(self._view, 3)
        own.put(settings, 6, False)   # no messages from the page
        own.put(settings, 16, False)  # no host objects
        self._listen(self._view, 7, own.NAVIGATION_STARTING, self._navigation)
        self._listen(self._view, 23, own.PERMISSION_REQUESTED, self._permission)
        self._listen(self._view, 25, own.PROCESS_FAILED, self._process_failed)
        self._fit()
        own.call(self._view, 5, self.home + self._place, types=(ctypes.c_wchar_p,))
        own.call(controller, 12, 0, types=(ctypes.c_int,))

    def _navigation(self, _, details):
        """Any site may follow, because "Continue with Google" leads to one, but only over a safe connection."""
        address = own.get_text(details, 3)
        if not address.startswith('https://') and address != 'about:blank':
            own.put(details, 8, True)

    def _permission(self, _, details):
        own.put(details, 7, DENY, ctypes.c_int)

    def _process_failed(self, _, details):
        if own.get(details, 3, ctypes.c_int) == 0:
            self._controller = None
            self._end(OSError('WebView2 ended'))

    def _look(self):
        if self._ended or not self._view or self._asked and time.monotonic() - self._asked < ANSWER_LIMIT:
            return
        # There is no address bar, so the title says whose page this is.
        host = urllib.parse.urlsplit(own.get_text(self._view, 4)).hostname or ''
        SetWindowText(self.hwnd, f'{self.title} - {host}' if host else self.title)
        self._asked = time.monotonic()
        own.call(self._view, 36, 'Network.getCookies', json.dumps({'urls': [self.home + '/']}), self._answer.pointer,
                 types=(ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_void_p))

    def _cookies(self, code, result):
        self._asked = 0.0
        if code < 0 or not result or self._ended:
            return
        cookies = json.loads(ctypes.wstring_at(result)).get('cookies', [])
        if self._signed_in(own.get_text(self._view, 4), cookies):
            self._later(lambda: self._end(cookies))  # not from inside WebView2's own call


def remove_folder(folder):
    """WebView2 lets go of its files a moment after the window is gone."""
    for _ in range(120):
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.exists(folder):
            return True
        time.sleep(0.25)
    return False
