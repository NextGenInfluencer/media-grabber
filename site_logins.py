"""Logins that someone connected with "Connect Instagram" or "Connect TikTok".

The person signs in on the site's own page (``login_window.py``), and only that site's cookies are kept, in one file for
all sites on this PC. Whoever has these cookies can use the account, so they are never printed, returned to the page or
put into the folder of the downloads. Only connecting and disconnecting change the file: yt-dlp and gallery-dl would
otherwise write back an old state of it, also after "Disconnect".
"""
from __future__ import annotations

import os
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, NamedTuple

import storage_utils

CONNECTED = 'connected'  # the choice under "Login for private posts"
HEADER = '# Netscape HTTP Cookie File'
_HTTP_ONLY = '#HttpOnly_'
FILE_NAME = 'connected.txt'


class Site(NamedTuple):
    name: str
    domain: str
    login_page: str
    proof: tuple[str, ...]  # cookies that are only there once the site has let someone in


SITES = {
    'instagram': Site('Instagram', 'instagram.com', 'https://www.instagram.com/accounts/login/', ('sessionid', 'ds_user_id')),
    'tiktok': Site('TikTok', 'tiktok.com', 'https://www.tiktok.com/login', ('sessionid',)),
}
# The site still wants something from the person, such as a code.
_NOT_YET = ('challenge', 'checkpoint', 'two_factor', 'suspended')
_lock = threading.Lock()


def folder() -> Path:
    """Outside Documents, where files may be synced or shared. A test copy keeps everything in its own data folder."""
    configured, local = os.environ.get('MEDIA_GRABBER_DATA_DIR'), os.environ.get('LOCALAPPDATA')
    if local and not configured:
        return Path(local) / 'MediaGrabberLogins'
    return (Path(configured) if configured else Path.home() / 'Documents' / 'Media Grabber') / 'cookies' / 'connected'


def path() -> Path:
    return folder() / FILE_NAME


# --- The file --------------------------------------------------------------------------------------

def _lines() -> list[str]:
    try:
        text = path().read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        return []
    return [line for line in text.splitlines() if line.count('\t') == 6 and _fields(line)[4].isdecimal()]


def _belongs(domain: str, site: Site) -> bool:
    domain = domain.lstrip('.').lower()
    return domain == site.domain or domain.endswith('.' + site.domain)


def _fields(line: str) -> list[str]:
    return line.removeprefix(_HTTP_ONLY).split('\t')


def _write(lines: list[str]) -> None:
    if lines:
        storage_utils.atomic_write_text(path(), '\n'.join([HEADER, '', *lines, '']))
    else:
        path().unlink(missing_ok=True)


def _line(cookie: dict) -> str:
    domain = str(cookie.get('domain') or '')
    expires = 0 if cookie.get('session') else max(0, int(cookie.get('expires') or 0))
    fields = [domain, 'TRUE' if domain.startswith('.') else 'FALSE', str(cookie.get('path') or '/'),
              'TRUE' if cookie.get('secure') else 'FALSE', str(expires), str(cookie.get('name') or ''), str(cookie.get('value') or '')]
    # yt-dlp prints a line that it cannot read, so a broken one must not get into the file.
    if not fields[5] or any(set(field) & set('\t\r\n\v\f\x1c\x1d\x1e\x85\u2028\u2029') for field in fields):
        return ''
    return (_HTTP_ONLY if cookie.get('httpOnly') else '') + '\t'.join(fields)


def signed_in(site_id: str, address: str, cookies: list[dict]) -> bool:
    """Has the site let the person in? ``cookies`` as WebView2 lists them, ``address`` is the page on screen."""
    site = SITES[site_id]
    parts = urllib.parse.urlsplit(address)
    if not _belongs(parts.hostname or '', site) or any(word in parts.path for word in _NOT_YET):
        return False
    there = {cookie.get('name') for cookie in cookies if cookie.get('value') and _belongs(str(cookie.get('domain')), site)}
    return there.issuperset(site.proof)


def save(site_id: str, cookies: list[dict]) -> None:
    site = SITES[site_id]
    new = [line for cookie in cookies if _belongs(str(cookie.get('domain')), site) and (line := _line(cookie))]
    with _lock:
        _write([line for line in _lines() if not _belongs(_fields(line)[0], site)] + new)


def disconnect(site_id: str) -> bool:
    site = SITES[site_id]
    with _lock:
        lines = _lines()
        kept = [line for line in lines if not _belongs(_fields(line)[0], site)]
        _write(kept)
    return len(kept) < len(lines)


def is_connected(site_id: str) -> bool:
    site, now, there = SITES[site_id], time.time(), set()
    for line in _lines():
        domain, _, _, _, expires, name, value = _fields(line)
        if value and _belongs(domain, site) and (expires == '0' or float(expires) > now):
            there.add(name)
    return there.issuperset(site.proof)


def any_connected() -> bool:
    return any(map(is_connected, SITES))


class _ReadOnly:
    """The cookies for yt-dlp, which reads a stream once per use and writes to it at the end."""

    def __init__(self, lines: list[str]):
        self._lines = [f'{line}\n' for line in (HEADER, *lines)]

    def __iter__(self):
        return iter(self._lines)

    def truncate(self, size=None):
        pass

    def write(self, text):
        return len(text)


def tool_options() -> tuple[dict, list[str]]:
    """What yt-dlp and gallery-dl need to use the connected logins."""
    return {'cookiefile': _ReadOnly(_lines())}, ['--cookies', str(path()), '-o', 'cookies-update=false']


# --- Signing in --------------------------------------------------------------------------------------

class Connector:
    """The login window that is open, and how the last one ended. The page asks for ``state()`` while one is open."""

    def __init__(self, make_window: Callable[..., Any]):
        self._make_window = make_window
        self._window: Any = None
        self._site = None
        self._last: dict | None = None
        self._lock = threading.Lock()

    def open(self, site_id: str) -> None:
        site = SITES[site_id]
        with self._lock:
            if self._window and self._site == site_id:
                self._window.show()
                return
            if self._window:
                raise RuntimeError('Finish or close the other login window first.')
            self._site, self._last = site_id, None
            self._window = self._make_window(f'Connect {site.name}', site.login_page, str(folder()),
                                             lambda address, cookies: signed_in(site_id, address, cookies), self._done)
            self._window.open()

    def disconnect(self, site_id: str) -> None:
        with self._lock:
            disconnect(site_id)
            if not self._window:   # what a closed window left behind holds a login too
                clear_leftovers()

    def _done(self, result) -> None:
        with self._lock:
            site_id, outcome = self._site, 'closed'
            if isinstance(result, list):
                try:
                    save(site_id, result)
                    outcome = 'connected' if is_connected(site_id) else 'failed'
                except OSError as exc:
                    print(f'[login] The login could not be kept: {type(exc).__name__}', flush=True)
                    outcome = 'failed'
            elif result is not None:
                print(f'[login] {result}', flush=True)
                outcome = 'failed'
            self._last, self._window = {'site': site_id, 'outcome': outcome}, None

    def state(self) -> dict:
        with self._lock:
            waiting = self._site if self._window else None
            return {'sites': {key: {'name': site.name, 'connected': is_connected(key)} for key, site in SITES.items()},
                    'waiting': waiting, 'last': self._last}


def clear_leftovers() -> None:
    """Remove what a login window left behind when the app ended before it was closed."""
    import shutil
    for left in folder().glob('window-*'):
        shutil.rmtree(left, ignore_errors=True)
