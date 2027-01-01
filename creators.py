"""Saved creators: a short list of profiles the person follows, and which posts they already have.

Checking a creator lists their newest posts and compares them with every post downloaded before,
so a post whose file was deleted afterwards is not offered again. ``creator_watch`` checks them by itself.

Files in the app's data folder::

    creators.json            the saved creators
    creators/<id>.jpg        the app's own copy of each profile picture
    downloaded_posts.json    ids of downloaded posts, per site
"""
from __future__ import annotations

import io
import os
from pathlib import Path
import re
import tempfile
import threading
import time
from typing import Any, Callable, Iterable
import urllib.parse
import uuid

from PIL import Image, ImageOps
import requests
import yt_dlp

import download_support as support
import library_files
from media_safety import MEDIA_EXTENSIONS, safe_media_name
import profile_download
import saved_work

MAX_NOTE = 500
MAX_PICTURE_BYTES = 15 * 1024 * 1024
PICTURE_SIZE = 320
THUMBNAILS = 4
# How far back a check looks in each tab. Instagram gives 12 posts at a time, a few seconds apart.
LISTING_LIMITS = {'instagram': 120, 'tiktok': 300, 'youtube': 300}
KNOWN_RUN = 5    # This many downloaded posts in a row: everything older was handled before.
PINNED = 3       # Pinned posts come first, whatever their age.
IDS_BY_TIME = ('instagram', 'tiktok')  # A later post has a larger number there.
FIRST_LOOK = 48  # The first check looks at least this far, for posts an interrupted download left out.
MAX_OFFERS = 3
MAX_SEEN = 1000   # ids of a creator's posts that a check has seen

SITES = {'instagram': 'Instagram', 'tiktok': 'TikTok', 'youtube': 'YouTube'}
_SHORTCODE = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'
_lock = threading.RLock()


class CreatorError(ValueError):
    """The message is shown to the person."""


# --- Post ids ---------------------------------------------------------------------------------

def _instagram_id(code: str) -> str:
    """Numeric post id behind ``instagram.com/p/<code>``; file names use either of the two."""
    number = 0
    for letter in code[:11]:  # Codes of private posts carry extra letters after the id.
        number = number * 64 + _SHORTCODE.index(letter)
    return str(number)


def post_ids(site: str, url: str = '', path: str = '') -> set[str]:
    """Ids of the post that a link or a downloaded file belongs to."""
    parts = [part for part in re.split(r'[\\/]', path) if part]
    stem = re.sub(r' \(\d+\)$', '', os.path.splitext(parts[-1])[0]) if parts else ''
    found: set[str] = set()
    if site == 'youtube':
        link = re.search(r'(?:[?&]v=|/shorts/|/live/|/embed/|youtu\.be/)([\w-]{11})(?![\w-])', url)
        name = re.search(r'_([\w-]{11})$', stem)
        found.update(match[1] for match in (link, name) if match)
    elif site in ('instagram', 'tiktok'):
        # Long numbers in the file name or the link are post or slide ids.
        found.update(re.findall(r'(?<!\d)\d{15,20}(?!\d)', f'{stem} {url}'))
        if site == 'instagram':
            codes = re.findall(r'/(?:p|reel|reels|tv)/([\w-]{8,})', url)
            codes += re.findall(r'_([\w-]{11})$', stem, re.ASCII)
            if len(parts) > 2 and parts[-3] == 'Carousels':
                codes += re.findall(r'(?:^| )([\w-]{11})$', parts[-2], re.ASCII)
            found.update(_instagram_id(code) for code in codes if code.isascii())
    return found


def _site_of(url: str) -> str | None:
    folder = support.platform_folder(url)
    return next((site for site, name in SITES.items() if name == folder), None)


# --- Storage ----------------------------------------------------------------------------------

def _creators_file() -> Path:
    return support.data_dir() / 'creators.json'


def _posts_file() -> Path:
    return support.data_dir() / 'downloaded_posts.json'


def picture_path(creator_id: str) -> Path:
    return support.data_dir() / 'creators' / f'{creator_id}.jpg'


def _is_creator_list(data: Any) -> bool:
    return isinstance(data, list) and all(isinstance(item, dict) and item.get('id') for item in data)


def _is_post_index(data: Any) -> bool:
    return isinstance(data, dict) and all(isinstance(ids, list) for ids in data.values())


def _load() -> list[dict]:
    return support.read_json_with_recovery(_creators_file(), list, _is_creator_list)


def _save(rows: list[dict]) -> None:
    support.write_json_with_backup(_creators_file(), rows, _is_creator_list)


def get(creator_id: str) -> dict:
    with _lock:
        for row in _load():
            if row['id'] == creator_id:
                return row
    raise CreatorError('This creator is no longer in your list.')


def update(creator_id: str, **changes) -> dict:
    with _lock:
        rows = _load()
        for row in rows:
            if row['id'] == creator_id:
                row.update(changes)
                _save(rows)
                return row
    raise CreatorError('This creator is no longer in your list.')


def identify(url: str) -> tuple[str, str, str]:
    """``(site, handle, address)`` of a profile link."""
    url = str(url or '').strip()
    if url.startswith(('http://', 'https://')):
        if support.is_instagram_profile_url(url):
            handle = support.extract_instagram_username(url).lower()
            return 'instagram', handle, f'https://www.instagram.com/{handle}/'
        if profile_download.is_tiktok_profile_url(url):
            handle = (profile_download.tiktok_username(url) or '').lower()
            return 'tiktok', handle, f'https://www.tiktok.com/@{handle}'
        if profile_download.is_youtube_collection_url(url) and not support.wants_playlist(url):
            parts = [urllib.parse.unquote(part) for part in urllib.parse.urlsplit(url).path.split('/') if part]
            handle = parts[0].lower() if parts[0].startswith('@') else '/'.join(parts[:2])
            return 'youtube', handle.lstrip('@'), 'https://www.youtube.com/' + urllib.parse.quote(handle, safe='@/')
    raise CreatorError('Only Instagram, TikTok and YouTube profiles can be saved as creators.')


def save_creator(url: str, name: str = '', old_name: str = '') -> dict:
    """``old_name``: what the creator was called when a file was downloaded, which still names its folder."""
    site, handle, address = identify(url)
    with _lock:
        rows = _load()
        for row in rows:
            if row['site'] == site and row['handle'] == handle:
                return row
        row = {'id': uuid.uuid4().hex, 'site': site, 'handle': handle, 'url': address,
               'name': ' '.join(str(name or '').split())[:100] or handle,
               'note': '', 'added': time.time(), 'last_checked': None}
        if old_name and old_name != row['name']:
            row['old_names'] = [old_name]
        _save([row, *rows])
        return row


def learn_name(creator: dict, name: str | None) -> None:
    """Remember the name a site shows for a creator: Instagram downloads are saved in a folder of that name."""
    name = ' '.join(str(name or '').split())[:100]
    with _lock:
        row = get(creator['id'])
        if name and name != row['name']:
            # A creator can change their name; downloads made before that stay in the old folder.
            update(row['id'], name=name, old_names=[*row.get('old_names', []), row['name']][-20:])


def learn_profile_name(url: str, name: str | None) -> None:
    """``learn_name`` for a profile link, when it belongs to a saved creator."""
    try:
        site, handle, _ = identify(url)
    except CreatorError:
        return
    for row in _load():
        if row['site'] == site and row['handle'] == handle:
            learn_name(row, name)


def set_note(creator_id: str, note: str) -> dict:
    lines = [' '.join(line.split()) for line in str(note or '').strip().splitlines()]
    return update(creator_id, note='\n'.join(lines)[:MAX_NOTE])


def set_watch(creator_id: str, watch: bool) -> dict:
    """Whether this creator is part of the checks the app does by itself."""
    return update(creator_id, watch=bool(watch), problem=None)


def note_problem(creator_id: str, problem: dict, whole_site: bool = False) -> None:
    """A check of the app's own failed: show why on the card, and try again only after a while.

    ``whole_site``: the site refused, so its other creators wait as well.
    """
    with _lock:
        creator, rows = get(creator_id), _load()
        for row in rows:
            if row['id'] == creator_id:
                row['problem'] = problem
            if row['id'] == creator_id or whole_site and row['site'] == creator['site']:
                row['tried'] = time.time()
        _save(rows)


def put_off(site: str) -> None:
    """A site asked for a pause, so the app does not look at its creators by itself for a while."""
    with _lock:
        rows = _load()
        theirs = [row for row in rows if row['site'] == site]
        for row in theirs:
            row['tried'] = time.time()
        if theirs:
            _save(rows)


def saved() -> list[dict]:
    return _load()


def remove(creator_id: str) -> None:
    """Take a creator off the list. Downloads and the record of downloaded posts stay."""
    with _lock:
        get(creator_id)
        _save([row for row in _load() if row['id'] != creator_id])
        picture_path(creator_id).unlink(missing_ok=True)


# --- Who posted a file ------------------------------------------------------------------------

def poster(url: str, info: dict) -> dict | None:
    """``{'url', 'name'}`` of the profile behind a post, as the site itself named it. None: it did not say."""
    site, found, name = _site_of(url), [], info.get('uploader')
    if site == 'instagram':  # "uploader" is the display name there, and "channel" the username.
        if re.fullmatch(r'[\w.]{1,30}', str(info.get('channel') or ''), re.ASCII):
            found = [f'https://www.instagram.com/{info["channel"]}/']
    elif site == 'tiktok':
        handle = str(info.get('uploader') or profile_download.tiktok_username(url) or '')
        if re.fullmatch(r'[\w.]{2,24}', handle, re.ASCII):
            found, name = [f'https://www.tiktok.com/@{handle}'], handle
    elif site == 'youtube':
        found, name = [info.get('uploader_url'), info.get('channel_url')], info.get('channel') or name
    addresses = []
    for address in found:
        try:
            addresses.append(identify(address)[2])
        except CreatorError:
            continue
    if not addresses:
        return None
    # A YouTube channel has two addresses, and may have been saved under the other one.
    return {'url': addresses[0], 'name': str(name or ''), **({'also': addresses[1]} if len(addresses) > 1 else {})}


def describe(profile: dict) -> dict:
    """A profile from ``poster`` for the page: what to call it, and whether it is in the list."""
    known = {identify(url)[:2] for url in (profile['url'], profile.get('also')) if url}
    site, handle, _ = identify(profile['url'])
    return {'url': profile['url'], 'name': profile['name'],
            'label': profile['name'] or handle if site == 'youtube' else f'@{handle}',
            'saved': any((row['site'], row['handle']) in known for row in _load())}


def _instagram_code(number: str) -> str:
    """The reverse of ``_instagram_id``."""
    rest, code = int(number), ''
    while rest:
        rest, digit = divmod(rest, 64)
        code = _SHORTCODE[digit] + code
    return code


def _post_link(site: str, path: str) -> str:
    """Address of the post a file came from, by its name, or ''. A carousel slide's own id is not a post."""
    parts = Path(path).parts
    stem = re.sub(r' \(\d+\)$', '', Path(path).stem)
    if site == 'youtube':
        name = re.search(r'_([\w-]{11})$', stem, re.ASCII)
        return f'https://www.youtube.com/watch?v={name[1]}' if name else ''
    if site == 'tiktok':
        name = re.search(r'(?<!\d)\d{18,20}(?!\d)', stem)
        return f'https://www.tiktok.com/@_/video/{name[0]}' if name else ''
    if len(parts) > 2 and parts[-3] == 'Carousels':
        name = re.search(r'(?:^| )([\w-]{11})$', parts[-2], re.ASCII)
    elif number := re.match(r'(\d{17,20})(?:_\d{17,20})?$', stem):
        return f'https://www.instagram.com/p/{_instagram_code(number[1])}/'
    else:
        name = None if re.match(r'\d+ - ', stem) else re.search(r'_([\w-]{11})$', stem, re.ASCII)
    return f'https://www.instagram.com/p/{name[1]}/' if name else ''


def _shortcut_link(path: str) -> str:
    for file in saved_work.helper_candidates(path, '.url'):
        try:
            found = re.search(r'^URL=(\S+)', Path(file).read_text(encoding='utf-8', errors='ignore'), re.MULTILINE)
        except OSError:
            continue
        if found:
            return found[1]
    return ''


_looked_up: dict[str, dict] = {}  # file -> the profile the site named, so it is asked only once


def who_posted(path: str, history: list[dict]) -> dict:
    """What the app knows about who posted a downloaded file, without asking the site.

    ``profile``: the poster, when it is certain. ``link``: the post, where the site can say who it is.
    ``saved``: the file is in the folder of a saved creator. A folder or file name alone is never taken for a
    username: folders carry display names, and file names lose what follows a dot.
    """
    place = os.path.normcase(os.path.normpath(path))
    entry = next((row for row in history if row.get('kind', 'download') in ('download', None)
                  and os.path.normcase(os.path.normpath(str(row.get('file_path') or ''))) == place), {})
    link = str(entry.get('url') or '') or _shortcut_link(path)
    site = _site_of(link) or next((site for site, name in SITES.items() if name in Path(path).parts), None)
    if not site:
        return {}
    name = str(entry.get('uploader') or '')
    known = {'site': site, 'old_name': '' if name in ('Unknown', 'Instagram') else name}  # what the app writes for "no name"
    profile = entry.get('profile') or _looked_up.get(place)
    if not profile and link:
        try:  # Earlier versions noted the profile that was downloaded, not each post.
            profile = {'url': identify(link)[2], 'name': known['old_name']}
        except CreatorError:
            pass
    if profile:
        return {**known, 'profile': profile}
    folders = {parent.name.casefold() for parent in Path(path).parents if parent.parent.name == SITES[site]}
    return {**known, 'link': link or _post_link(site, path),
            'saved': any(row['site'] == site and folders & _folder_names(row) for row in _load())}


def look_up_poster(path: str, link: str, browser=None) -> dict:
    """Ask the site who posted a file. One request."""
    try:
        info = _ask_about_post(link, browser)
    except (support.CookieError, support.LoginRequiredError):
        raise
    except Exception as exc:
        print(f'Could not look up who posted {link}: {exc}')
        if support.is_youtube_bot_check(str(exc), link):
            raise CreatorError(support.YOUTUBE_BLOCKED) from exc
        if _site_of(link) == 'instagram' and not support._uses_login_session(browser):
            raise CreatorError("Instagram didn't show this post without a login. On the Download screen, choose one "
                               'under "Login for private posts", then try again.') from exc
        raise CreatorError("Couldn't find out who posted this. The post may be private or deleted.") from exc
    profile = poster(link, info or {})
    if not profile:
        raise CreatorError(f"{SITES[_site_of(link) or 'instagram']} didn't say who posted this.")
    _looked_up[os.path.normcase(os.path.normpath(path))] = profile
    return profile


def _ask_about_post(link: str, browser) -> dict | None:
    if _site_of(link) == 'instagram':
        return support._instagram_extract(link, browser)
    cookie_patch, _ = support.cookie_options(browser)
    options: dict[str, Any] = {'quiet': True, 'no_warnings': True, 'skip_download': True, 'noplaylist': True,
                               'extract_flat': 'in_playlist', 'ignore_no_formats_error': True, **cookie_patch}
    with yt_dlp.YoutubeDL(options) as ydl:
        return ydl.extract_info(link.replace('/photo/', '/video/'), download=False)


# --- What was downloaded before ---------------------------------------------------------------

def remember_download(url: str, path: str) -> None:
    """Record the post behind a file that was just downloaded."""
    site = _site_of(url)
    if site:
        _remember(site, post_ids(site, url, path))


def remember_files(paths: Iterable[str]) -> None:
    """Record the posts behind downloaded files that are about to be deleted. Versions before the record left some out."""
    found: dict[str, set[str]] = {}
    for path in paths:
        site = next((site for site, name in SITES.items() if name in Path(path).parts), None)
        if site and saved_work.EXPORTS not in Path(path).parts:
            found.setdefault(site, set()).update(post_ids(site, _shortcut_link(path), path))
    for site, ids in found.items():
        _remember(site, ids)


def _remember(site: str, ids: Iterable[str]) -> set[str]:
    """Add ids to the record and return everything recorded for the site."""
    with _lock:
        index = support.read_json_with_recovery(_posts_file(), dict, _is_post_index)
        known = set(index.get(site, []))
        if not known.issuperset(ids):
            known.update(ids)
            index[site] = sorted(known)
            support.write_json_with_backup(_posts_file(), index, _is_post_index)
        return known


def skip_posts(creator_id: str, urls: Iterable[str]) -> None:
    """Treat posts as already handled, so only later ones count as new."""
    site = get(creator_id)['site']
    _remember(site, {post for url in urls if isinstance(url, str) for post in post_ids(site, url)})


def downloaded_posts(site: str, save_dirs: Iterable[str | os.PathLike], history: list[dict]) -> set[str]:
    """Every post of a site that was downloaded: recorded, listed in history, or on disk."""
    ids: set[str] = set()
    for entry in history:
        url = str(entry.get('url') or '')
        if entry.get('kind', 'download') == 'download' and _site_of(url) == site:
            ids |= post_ids(site, url, str(entry.get('file_path') or ''))
    for root in {Path(root) / SITES[site] for root in save_dirs}:
        for file in _media_files(root):
            ids |= post_ids(site, path=str(file))
    return _remember(site, ids)


def is_downloaded(url: str, known: dict[str, set[str]]) -> bool:
    site = _site_of(url)
    return bool(site and post_ids(site, url) & known.get(site, set()))


def _link_key(url: str) -> str:
    """The same for two links to one post, as far as the address shows it. For sites without ids in ``post_ids``."""
    post = re.search(r'(?:twitter|x)\.com/[^/]+/status/(\d+(?:/(?:video|photo)/\d+)?)', url)
    return f'x {post[1]}' if post else url.split('#')[0].rstrip('/')


def saved_copies(url: str, save_dirs: Iterable[str | os.PathLike], history: list[dict], audio_only: bool = False) -> list[str]:
    """Files of the post behind a link that are still on this PC. Empty when it was never downloaded, only as sound
    and now a video is asked for (or the other way round), or when slides of a carousel are missing."""
    site = _site_of(url)
    ids, key = post_ids(site, url) if site else set(), _link_key(url)

    def fits(path):
        return (os.path.splitext(path)[1].lower() in profile_download.AUDIO_EXTENSIONS) == audio_only
    found, gone = [], set()
    for entry in history:
        link, path = str(entry.get('url') or ''), str(entry.get('file_path') or '')
        if not path or entry.get('kind', 'download') != 'download' or not fits(path):
            continue
        if _link_key(link) != key and not (ids and _site_of(link) == site and ids & post_ids(site, link, path)):
            continue
        if os.path.isfile(path):
            found.append(path)
        else:
            gone.add(os.path.dirname(path))
    found = [path for path in sorted(set(found))
             if not (os.path.dirname(path) in gone and Path(path).parent.parent.name == 'Carousels')]
    if found or not ids:
        return found
    # Not in history, which can be cleared. A carousel found this way may be unfinished, so it is left to the download.
    return [str(file) for root in {Path(root) / SITES[site] for root in save_dirs} for file in _media_files(root)
            if fits(file.name) and file.parent.parent.name != 'Carousels' and ids & post_ids(site, path=str(file))]


def _media_files(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return [Path(root, name) for root, _, names in os.walk(folder) for name in names
            if os.path.splitext(name)[1].lower() in MEDIA_EXTENSIONS and not saved_work.is_first_frame(name)
            and os.path.basename(root) != saved_work.DETAILS]


# --- Cards ------------------------------------------------------------------------------------

def _folder_names(creator: dict) -> set[str]:
    names = {creator['handle'], creator['name'], *creator.get('old_names', [])}
    if creator['site'] == 'instagram':  # The downloader drops everything after the last dot.
        names |= {safe_media_name(name).rsplit('.', 1)[0] for name in names}
    names |= {safe_media_name(name) for name in names} | {yt_dlp.utils.sanitize_filename(name) for name in names}
    return {name.casefold() for name in names}


def _creator_folders(save_dir: str | os.PathLike, history: list[dict]) -> dict[tuple[str, str], set[Path]]:
    """``{(site folder, name of a creator's folder): folders}``. Looked up once for all creators: a long history takes time."""
    found: dict[tuple[str, str], set[Path]] = {}
    for site_folder in SITES.values():
        base = Path(save_dir) / site_folder
        for folder in base.iterdir() if base.is_dir() else ():
            if folder.is_dir():
                found.setdefault((site_folder, folder.name.casefold()), set()).add(folder)
    for place in {os.path.dirname(str(entry.get('file_path') or '')) for entry in history}:  # Downloads saved to another folder.
        for folder in (Path(place), *Path(place).parents) if place else ():
            if folder.parent.name in SITES.values():
                found.setdefault((folder.parent.name, folder.name.casefold()), set()).add(folder)
    return found


def creator_files(creator: dict, save_dir: str | os.PathLike, history: list[dict], places: dict | None = None) -> list[Path]:
    """Files downloaded from a creator that are still on disk, newest first. ``places``: ``_creator_folders``, when it is known."""
    if places is None:
        places = _creator_folders(save_dir, history)
    folders = {folder for name in _folder_names(creator) for folder in places.get((SITES[creator['site']], name), ())}
    dated = []
    for file in {file for folder in folders for file in _media_files(folder)}:
        try:
            dated.append((file.stat().st_mtime, file))
        except OSError:
            continue
    return [file for _, file in sorted(dated, reverse=True)]


def _handle_of(entry: dict, site: str) -> str:
    """Who posted a downloaded file by the name that no one else has on the site, or '' when History doesn't say."""
    try:
        found, handle, _ = identify((entry.get('profile') or {}).get('url'))
        if found == site:
            return handle
    except CreatorError:
        pass
    title = re.fullmatch(r'(?:Video|Photo) by ([\w.]{1,30})', str(entry.get('title') or ''), re.ASCII) if site == 'instagram' else None
    return title[1].lower() if title else ''


def _home_among(place: str, folders: dict, known: dict[str, str | None]) -> str | None:
    """The creator's folder that ``place`` is in. ``known`` keeps the answers, because many files share a folder."""
    if place not in known:
        known[place] = next((parent for parent in (place, *map(str, Path(place).parents)) if parent in folders), None)
    return known[place]


def people_of(homes: Iterable[tuple[str, str]], history: list[dict]) -> dict[str, dict]:
    """``{folder: {'name', 'id'}}`` for ``(site name, folder of a creator)``: what the Library calls the person.

    Folders carry display names, which people change. Folders of one account get one name here, and stay as they are
    on disk. ``id`` is the saved creator, if it is one.
    """
    sites = {name: site for site, name in SITES.items()}
    folders = {os.path.normcase(home): (sites.get(place), home) for place, home in homes}
    seen: dict[str, list[str]] = {}
    newest: dict[str, float] = {}
    homes_of: dict[str, str | None] = {}
    for entry in history:
        file = '' if entry.get('moved') else str(entry.get('file_path') or '')  # A moved file belongs where the person put it.
        home = _home_among(os.path.normcase(os.path.dirname(file)), folders, homes_of) if file else None
        if home:
            seen.setdefault(home, []).append(_handle_of(entry, folders[home][0] or ''))
            newest[home] = max(newest.get(home, 0), float(entry.get('timestamp') or 0))
    rows, groups = _load(), {}
    names_of = {row['id']: _folder_names(row) for row in rows}
    for key, (site, home) in folders.items():
        handles = seen.get(key, [])
        # A profile's folder also has posts made with others, so the handle has to be that of most files.
        handle = next((name for name in set(handles) if name and handles.count(name) * 2 > len(handles)), '')
        name = os.path.basename(home)
        row = next((row for row in rows if row['site'] == site and handle and row['handle'] == handle), None) or next(
            (row for row in rows if row['site'] == site and not handle and name.casefold() in names_of[row['id']]), None)
        account = f"{site} {row['handle'] if row else handle}" if row or handle else key
        groups.setdefault(account, []).append((newest.get(key, 0), name, key, row))
    people = {}
    for group in groups.values():
        name, row = max(group, key=lambda one: one[0])[1], group[0][3]
        for _, _, key, _ in group:
            people[folders[key][1]] = {'name': row['name'] if row else name, 'id': row['id'] if row else None}
    return people


def _thumbnails(site: str, files: list[Path]) -> list[dict]:
    """Newest pictures, one per post, so a carousel does not fill the whole card."""
    chosen, seen = [], set()
    for file in files:
        extension = file.suffix.lower()
        if extension in profile_download.AUDIO_EXTENSIONS:
            continue
        post = str(file.parent) if file.parent.parent.name == 'Carousels' else min(post_ids(site, path=str(file)), default=str(file))
        if post in seen:
            continue
        seen.add(post)
        shown, kind = file, 'image' if extension in support.IMAGE_EXTENSIONS else 'video'
        if kind == 'video':
            for frame in saved_work.helper_candidates(str(file), '_first_frame.png'):
                if os.path.isfile(frame):
                    shown, kind = Path(frame), 'image'
                    break
        chosen.append({'path': str(shown), 'type': kind})
        if len(chosen) == THUMBNAILS:
            break
    return chosen


def _still_new(creator: dict, known: dict[str, set[str]]) -> dict | None:
    """What the last check found and nobody downloaded or skipped since."""
    found = creator.get('found') or {}
    urls = [url for url in found.get('urls') or [] if not is_downloaded(url, known)]
    return {'urls': urls, 'more': bool(found.get('more'))} if urls else None


def cards(save_dir: str | os.PathLike, history: list[dict], in_list: Iterable[str] = ()) -> list[dict]:
    """``in_list``: links that are being downloaded, which are not offered a second time."""
    rows = []
    index = support.read_json_with_recovery(_posts_file(), dict, _is_post_index)
    known = {site: set(index.get(site, [])) for site in SITES}
    for url in in_list:
        site = _site_of(url)
        if site in known:
            known[site] |= post_ids(site, url)
    off_the_list = library_files.removed(str(save_dir))
    places = _creator_folders(save_dir, history)
    for creator in _load():
        files = [file for file in creator_files(creator, save_dir, history, places) if not off_the_list(str(file))]
        picture = picture_path(creator['id'])
        new = _still_new(creator, known)
        for internal in ('waiting', 'found', 'tried', 'seen'):
            creator.pop(internal, None)
        home = next((parent for parent in files[0].parents if parent.parent.name == SITES[creator['site']]), None) if files else None
        rows.append({'watch': True, **creator, 'new': new, 'home': str(home) if home else None, 'site_name': SITES[creator['site']], 'files': len(files),
                     'folder': str(files[0].parent) if files else None,
                     'picture': int(picture.stat().st_mtime) if picture.is_file() else None,
                     'thumbnails': _thumbnails(creator['site'], files)})
    return rows


# --- Profile pictures -------------------------------------------------------------------------

def _youtube_picture(creator: dict, browser) -> tuple[bytes, str]:
    cookie_patch, _ = support.cookie_options(browser)
    options: dict[str, Any] = {'quiet': True, 'no_warnings': True, 'skip_download': True,
                               'extract_flat': 'in_playlist', 'playlistend': 1, **cookie_patch}
    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(creator['url'], download=False, process=False) or {}
    pictures = {picture.get('id'): picture.get('url') for picture in info.get('thumbnails') or []}
    # The remaining pictures of a channel are its wide banner.
    square = [picture['url'] for picture in info.get('thumbnails') or []
              if picture.get('url') and picture.get('width') and picture.get('width') == picture.get('height')]
    url = pictures.get('avatar_uncropped') or (square[-1] if square else None)
    if not url:
        raise CreatorError('YouTube did not give a profile picture.')
    return _read_picture(url), str(info.get('channel') or '')


def _read_picture(url: str) -> bytes:
    with requests.get(url, headers=support._HEADERS, timeout=20, stream=True) as response:
        response.raise_for_status()
        return response.raw.read(MAX_PICTURE_BYTES, decode_content=True)


def _instagram_picture(creator: dict, browser) -> tuple[bytes, str]:
    # Instagram refuses gallery-dl's own request for the picture, but its list of posts names it.
    listing = profile_download.list_collection(creator['url'], browser, limit=12)
    url = listing.get('avatar')
    learn_name(creator, listing.get('creator'))
    if not url:
        raise CreatorError('Instagram did not give a profile picture.')
    return _read_picture(url), ''


def _tiktok_picture(creator: dict, browser) -> tuple[bytes, str]:
    _, session_args = support.cookie_options(browser)
    with tempfile.TemporaryDirectory(prefix='mg-picture-') as folder:
        code, lines, _ = support._run_gallery_dl(
            support._gallery_dl('-D', folder, *session_args, creator['url'].rstrip('/') + '/avatar'), lambda message: None)
        files = [file for file in Path(folder).iterdir() if file.is_file() and file.stat().st_size <= MAX_PICTURE_BYTES]
        if files:
            return files[0].read_bytes(), ''
        if support.is_login_error(' '.join(lines[-20:])):
            raise support.LoginRequiredError(SITES[creator['site']])
        raise CreatorError(f'{SITES[creator["site"]]} did not give a profile picture (code {code}).')


_PICTURES = {'instagram': _instagram_picture, 'tiktok': _tiktok_picture, 'youtube': _youtube_picture}


def fetch_picture(creator_id: str, browser=None) -> dict:
    """Save the app's own copy of a profile picture. A picture that was saved before is only replaced by a new one."""
    creator = get(creator_id)
    data, name = _PICTURES[creator['site']](creator, browser)
    with Image.open(io.BytesIO(data)) as image:
        image = ImageOps.exif_transpose(image).convert('RGB')
        side = min(PICTURE_SIZE, *image.size)
        picture = ImageOps.fit(image, (side, side))
    target = picture_path(creator_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        learn_name(creator, name)  # Fails if the creator was removed meanwhile.
        temporary = target.with_suffix('.tmp')
        picture.save(temporary, 'JPEG', quality=90)
        os.replace(temporary, target)
        return get(creator_id)


# --- New posts --------------------------------------------------------------------------------

def _feeds(creator: dict, browser) -> list[Callable[[int, Callable[[str], bool]], dict]]:
    """One listing function per tab of the profile; each passes on that tab's posts, newest first."""
    url = creator['url'].rstrip('/')
    if creator['site'] == 'tiktok':
        return [lambda limit, enough: profile_download.list_collection(url, browser, limit=limit, enough=enough)]

    def read_tab(limit, enough, tab):
        try:
            listing = profile_download.list_collection(f'{url}/{tab}', browser, limit=limit, enough=enough)
        except Exception as exc:
            if re.search(r'does not have a .* tab|No public videos were found|has no public posts', str(exc)):
                return {}  # Not every profile uses every tab.
            raise
        learn_name(creator, listing.get('creator'))
        return listing
    tabs = ('posts', 'reels') if creator['site'] == 'instagram' else ('videos', 'shorts', 'streams')
    return [lambda limit, enough, tab=tab: read_tab(limit, enough, tab) for tab in tabs]


def new_posts(creator_id: str, known: set[str], browser=None, report: Callable[[dict], Any] = lambda message: None) -> dict:
    """``urls``: the creator's posts that were never downloaded, newest first. ``more``: older ones were not looked at.

    Every tab is read once, from its newest post back to where the downloads of before begin.
    """
    creator = get(creator_id)
    site, limit = creator['site'], LISTING_LIMITS[creator['site']]
    earlier = creator.get('waiting')
    fresh: dict[str, str] = {}
    listed: list[str] = []
    more, checked = False, 0
    for feed in _feeds(creator, browser):
        read = run = 0

        def enough(url: str) -> bool:
            nonlocal checked, read, run
            ids = post_ids(site, url)
            listed.extend(ids)
            checked, read = checked + 1, read + 1
            if checked % 12 == 0:
                report({'status': f'Looking for new posts. {checked} checked so far…'})
            if ids & known:
                run += read > PINNED
            elif ids:
                fresh.setdefault(min(ids), url)
                run = 0
            return run >= KNOWN_RUN and (earlier is not None or read >= FIRST_LOOK)
        listing = feed(limit, enough)
        if run < KNOWN_RUN and (read >= limit or listing.get('partial')):
            more = True
    # Posts found before whose download was stopped or failed. One that keeps failing is given up.
    left = {url: times for url, times in (earlier or {}).items()
            if times < MAX_OFFERS and not post_ids(site, url) & (known | fresh.keys())}
    urls = [*fresh.values(), *left]
    _keep_found(creator, urls, more, listed,
                waiting={**{url: times + 1 for url, times in left.items()}, **dict.fromkeys(fresh.values(), 1)})
    return {'urls': urls, 'more': more}


def posts_since(creator_id: str, known: set[str], browser=None) -> int:
    """What the app looks for by itself: posts that came after the last look, or after the newest download.

    Someone who saved one reel of a creator does not want to hear about every older post, so those do not count.
    It reads less than ``new_posts``, and what it finds joins what waits on the card. Returns how many are new.
    """
    creator = get(creator_id)
    site, limit = creator['site'], LISTING_LIMITS[creator['site']]
    first_time = creator.get('seen') is None
    settled = known | set(creator.get('seen') or ())
    fresh: dict[str, str] = {}
    listed: list[str] = []
    more = False
    for feed in _feeds(creator, browser):
        newer: dict[str, str] = {}
        read = run = newest = 0

        def enough(url: str) -> bool:
            nonlocal read, run, newest
            ids = post_ids(site, url)
            listed.extend(ids)
            read += 1
            if ids & settled:
                if site in IDS_BY_TIME:
                    newest = max(newest, *map(int, ids & settled))
                run += first_time or read > PINNED  # later on, what is pinned was seen before
            elif ids and not run:
                newer[min(ids)] = url
            else:
                run += bool(ids)  # older than a post that is known
            return run >= KNOWN_RUN or first_time and read >= FIRST_LOOK
        feed(limit, enough)
        if run or not first_time:  # Else nothing says where "new" begins: from now on this look does.
            # An old post that is pinned comes before newer ones, also before those that are known.
            newer = {post: url for post, url in newer.items() if not newest or int(post) > newest}
            fresh.update((post, url) for post, url in newer.items() if post not in fresh)
            more = more or bool(newer) and not run and read >= limit
    before = creator.get('found') or {}
    urls = [*fresh.values(), *(url for url in before.get('urls') or [] if not post_ids(site, url) & (known | fresh.keys()))]
    _keep_found(creator, urls, more or bool(before.get('more')), listed)
    return len(fresh)


def _keep_found(creator: dict, urls: list[str], more: bool, listed: list[str], **changes) -> None:
    seen = [*dict.fromkeys([*listed, *(creator.get('seen') or [])])][:MAX_SEEN]
    update(creator['id'], last_checked=time.time(), problem=None, tried=None, seen=seen, found={'urls': urls, 'more': more}, **changes)
