"""Stories and highlights of an Instagram account.

Instagram only shows them to someone who is logged in, and it may limit an account that asks often. So nothing here runs
by itself: the page asks after a click, one look costs about four requests with pauses in between, and what a look brought
is kept for a while, so that the download asks for nothing again.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable

import download_support as support
from ig_gallery_dl import HIGHLIGHT_MARK, INSTAGRAM_POST_MARK
from media_safety import safe_media_name
import profile_download as profiles
import saved_work

KEPT_SECONDS = 30 * 60        # the addresses of the files work for some hours, and a story can disappear
PAUSE = '3-6'                 # seconds between two requests
STORIES, HIGHLIGHTS = 'Stories', 'Highlights'
LOGIN_NEEDED = 'Instagram only shows stories to someone who is logged in. Choose a login under "Login for private posts" first.'

_kept: dict[tuple[str, str], tuple[float, list[dict]]] = {}
_lock = threading.Lock()


def is_link(url: str) -> bool:
    """True for ``/stories/<name>/``, one story of it, or ``/stories/highlights/<number>/``."""
    return support.host_matches(url, 'instagram.com') and len(_parts(url)) >= 2 and _parts(url)[0] == 'stories'


def _parts(url: str) -> list[str]:
    return [part for part in urllib.parse.urlsplit(url.strip()).path.split('/') if part]


def link_of(username: str) -> str:
    return f'https://www.instagram.com/stories/{username}/'


def _needs_login(browser) -> None:
    if not support._uses_login_session(browser):
        raise support.LoginRequiredError(message=LOGIN_NEEDED)


def _ask(url: str, browser, option: str) -> tuple[list[dict], list[dict]]:
    """Run one look with gallery-dl; returns the stories and the highlights it printed."""
    _, session = support.cookie_options(browser)
    command = support._gallery_dl('-o', f'extractor.instagram.{option}=true', '-o', f'extractor.instagram.sleep-request={PAUSE}', *session, url)
    code, lines, _ = support._run_gallery_dl(command, lambda message: None)
    found: dict[str, list[dict]] = {INSTAGRAM_POST_MARK: [], HIGHLIGHT_MARK: []}
    for line in lines:
        for mark, items in found.items():
            if line.startswith(mark):
                items.append(json.loads(line[len(mark):]))
    if code and not any(found.values()):
        said = ' '.join(line for line in lines[-20:] if not line.startswith((INSTAGRAM_POST_MARK, HIGHLIGHT_MARK)))
        support.raise_instagram_refusal(said)
        missing = support._missing_instagram_login(browser)
        if missing:
            raise missing
        raise RuntimeError('Instagram did not show the stories of this account. It may be private or renamed. Try again later.')
    return found[INSTAGRAM_POST_MARK], found[HIGHLIGHT_MARK]


def _keep(key: tuple[str, str], items: list[dict]) -> None:
    with _lock:
        now = time.monotonic()
        for old in [old for old, (since, _) in _kept.items() if now - since > KEPT_SECONDS]:
            del _kept[old]
        _kept[key] = (now, items)


def _recent(key: tuple[str, str]) -> list[dict] | None:
    with _lock:
        since, items = _kept.get(key, (0.0, None))
    return items if items is not None and time.monotonic() - since < KEPT_SECONDS else None


def look(username: str, browser) -> dict:
    """What the page shows: every story of now, and the names of the highlights."""
    _needs_login(browser)
    if not re.fullmatch(r'[\w.]{1,30}', username or '', re.ASCII):
        raise RuntimeError('This is not the name of an Instagram account.')
    items, highlights = _ask(f'https://www.instagram.com/{username}/highlights/', browser, 'stories-and-highlights')
    _keep((str(browser), username.lower()), items)
    stories = [profiles._instagram_item(item, username) for item in items]
    return {
        'username': username,
        'stories': [{'url': f"{link_of(username)}{item['pk']}/", 'thumbnail': shown['thumbnail'], 'type': shown['type'], 'taken_at': item.get('taken_at')}
                    for item, shown in zip(items, stories)],
        'highlights': [{'url': f"https://www.instagram.com/stories/highlights/{row['id']}/", 'title': row['title'], 'thumbnail': row['cover'], 'count': row['count']}
                       for row in highlights],
    }


def expand(url: str, target_dir, browser, report: Callable[[dict], Any], selected_urls=None, creator: str | None = None) -> tuple[list[dict], int]:
    """``(jobs still to download, number that is there already)`` for the stories of an account, or for one highlight.

    ``selected_urls`` are the stories that were picked. Without them it is everything.
    """
    _needs_login(browser)
    parts = _parts(url)
    is_highlight = parts[1] == 'highlights' and len(parts) > 2
    key = (str(browser), url.rstrip('/').lower() if is_highlight else parts[1].lower())
    items = _recent(key)
    if items is None:
        report({'status': 'Asking Instagram for the stories...'})
        items, _ = _ask(url if is_highlight else link_of(parts[1]), browser, 'list-only')
        _keep(key, items)
    wanted = {_parts(one)[-1] for one in selected_urls or [] if isinstance(one, str)} or ({parts[2]} if not is_highlight and len(parts) > 2 else set())
    if wanted:
        items = [item for item in items if str(item.get('pk')) in wanted]
    if not items:
        raise RuntimeError('There are no stories here any more. Stories disappear after a day.')
    title = next((item['highlight'] for item in items if item.get('highlight')), None)
    place = f"{HIGHLIGHTS}/{saved_work.readable_stem(title, 'Highlight')}" if is_highlight else STORIES
    owner = items[0].get('user') or {}
    folder = Path(target_dir) / (safe_media_name(creator or owner.get('full_name') or owner.get('username') or parts[1]).rsplit('.', 1)[0]) / place
    names = profiles.saved_media_names(folder, False)
    jobs = []
    for item in items:
        shown = profiles._instagram_item(item, owner.get('username') or parts[1])
        if not profiles._item_saved(shown, names, None):
            jobs.append({'url': url if is_highlight else f"{link_of(owner.get('username') or parts[1])}{item['pk']}/", 'folder': None, 'index': None,
                         'post': item, 'creator': creator or owner.get('full_name') or owner.get('username'), 'kind_folder': place})
    return jobs, len(items) - len(jobs)
