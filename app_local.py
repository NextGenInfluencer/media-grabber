from pathlib import Path
# Apply staged files before importing application dependencies.
if __name__ == '__main__':
    import os as _os, sys as _sys
    import one_copy
    if one_copy.leave_terminal(_os.path.abspath(__file__), _sys.argv[1:]):
        _sys.exit(0)
    if not one_copy.claim():
        print('Media Grabber is already running.', flush=True)
        _sys.exit(0)
    from safe_update import apply_pending
    if apply_pending(_os.path.dirname(_os.path.abspath(__file__))):
        if _os.name == 'nt':
            import subprocess as _sp
            _target = _os.path.abspath(__file__)
            _cmd = [_sys.executable, _target] + _sys.argv[1:]
            _sp.Popen(_cmd, cwd=_os.path.dirname(_target))
            _sys.exit(0)
        else:
            _os.execv(_sys.executable, [_sys.executable, __file__] + _sys.argv[1:])

import gc
import os
import re
import sys
import string
import job_process as subprocess
from job_process import cancellation_scope, check_cancelled, media_entries
import threading
import traceback
import uuid
import urllib.parse
from collections import deque
from datetime import datetime
import languages
from flask import Flask, render_template, request, jsonify, Response, send_file, send_from_directory, abort, session
import queue
import random
import socket
import json
import imageio_ffmpeg
import asyncio
import tempfile
import shutil
import contextlib
from shazamio import Shazam
import time
import yt_dlp
import math
from media_safety import contained_path, safe_media_name, MEDIA_EXTENSIONS
from download_support import (FORMAT_ORDER, MAX_COOKIE_FILE_BYTES, YOUTUBE_BLOCKED, AlreadySavedError, CookieError, InstagramPauseError,
                              LoginRequiredError, atomic_write_json,
                              background_login, browser_options, cookie_options, cookie_status, delete_cookies,
                              extract_instagram_preview, ffmpeg_filter_path, format_choice, friendly_download_error,
                              gallery_download, host_matches, import_cookie_bytes,
                              is_instagram_url, migrate_legacy_cookies, platform_folder,
                              read_json_with_recovery, reload_yt_dlp, wants_playlist, write_json_with_backup,
                              check_download_engines, download_engines_status,
                              update_download_engines, validate_engine_packages)
import creator_watch
import download_list
import one_copy
import own_subtitles
import playlist_music
from profile_download import MAX_CONSECUTIVE_FAILURES, expand_collection, is_collection_url, preview_collection, tiktok_username
from ai_runtime import segments_to_srt
from ai_core import asr
import creator_composition
import creators
import export_size
import hdr
import instagram_stories
import library_files
import media_captions
import media_export
import media_join
import media_setups
import media_tools
from media_tools import format_srt_timestamp, parse_time_seconds
import quick_download
import saved_work
import site_logins
import upscale
import upscale_video
from turns import Turns
from app_exit import CHOICES, ExitControl, load_choice, load_settings, save_choice, save_preferences, save_setting
from assets import hwaccel
from typing import Any, Optional, cast

# --- Constants ---
MAX_UPLOAD_BYTES = 500 * 1024 * 1024  # 500 MB
UPDATE_CHECK_INTERVAL = 86400  # 24 hours in seconds
GALLERY_CACHE_TTL = 15  # seconds

# --- Live Server Log Capture (Tee stdout & stderr for In-App Live Console) ---
class LogCapture:
    def __init__(self, maxlen=1000):
        self.logs = deque(maxlen=maxlen)
        self.lock = threading.RLock()
        self.subscribers = []
        self._orig_stdout = sys.stdout
        self._orig_stderr = sys.stderr
        self.encoding = getattr(sys.stdout, 'encoding', 'utf-8') or 'utf-8'
        self.errors = 'replace'

    def isatty(self):
        return False

    def write(self, message):
        if self._orig_stdout:
            try:
                self._orig_stdout.write(message)
                self._orig_stdout.flush()
            except Exception:
                try:
                    enc = getattr(self._orig_stdout, 'encoding', 'utf-8') or 'utf-8'
                    self._orig_stdout.write(message.encode(enc, errors='replace').decode(enc))
                    self._orig_stdout.flush()
                except Exception:
                    pass
        if message:
            text = message.strip()
            if text:
                entry = {
                    "time": datetime.now().strftime("%H:%M:%S"),
                    "text": text
                }
                with self.lock:
                    self.logs.append(entry)
                    dead = []
                    for q in self.subscribers:
                        try:
                            q.put_nowait(entry)
                        except Exception:
                            dead.append(q)
                    for q in dead:
                        if q in self.subscribers:
                            self.subscribers.remove(q)

    def flush(self):
        if self._orig_stdout:
            try:
                self._orig_stdout.flush()
            except Exception:
                pass

log_capture = LogCapture()
sys.stdout = log_capture
sys.stderr = log_capture

# Global dict to store cancel flags for download tasks
cancel_flags = {}
# Links of the downloads that are running now, by task
running_links: dict[str, list[str]] = {}
creator_checks: set[str] = set()  # tasks that look for new posts

# Ensure the Documents/Media Grabber folder exists immediately on startup
DEFAULT_SAVE_DIR = os.environ.get("MEDIA_GRABBER_DATA_DIR") or os.path.join(os.path.expanduser("~"), "Documents", "Media Grabber")
os.makedirs(DEFAULT_SAVE_DIR, exist_ok=True)
for sub in ['YouTube', 'Instagram', 'TikTok', 'Twitter', 'Other']:
    os.makedirs(os.path.join(DEFAULT_SAVE_DIR, sub), exist_ok=True)
for _export_kind in saved_work.EXPORT_FOLDERS:
    saved_work.export_dir(DEFAULT_SAVE_DIR, _export_kind)

_gallery_cache: dict[str, Any] = {"time": 0.0, "data": []}

def invalidate_gallery_cache():
    global _gallery_cache
    _gallery_cache = {"time": 0.0, "data": []}

HISTORY_FILE = os.path.join(DEFAULT_SAVE_DIR, "history.json")
history_lock = threading.RLock()

FAVORITES_FILE = os.path.join(DEFAULT_SAVE_DIR, "favorites.json")
favorites_lock = threading.RLock()

def load_favorites() -> set[str]:
    """Load set of favorited / liked file paths (normalized lowercase)."""
    with favorites_lock:
        if os.path.exists(FAVORITES_FILE):
            try:
                with open(FAVORITES_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        return {os.path.normpath(p).lower() for p in data if p}
            except Exception:
                pass
        return set()

def save_favorites(fav_set: set[str]):
    """Persist favorited / liked file paths to favorites.json."""
    with favorites_lock:
        try:
            atomic_write_json(FAVORITES_FILE, sorted(fav_set))
        except Exception as e:
            print(f"Error saving favorites: {e}")

def _is_history_list(data) -> bool:
    return isinstance(data, list)

def load_history():
    """Return history newest-first. A corrupt file is preserved and recovered from its backup."""
    with history_lock:
        if os.path.exists(HISTORY_FILE):
            data = read_json_with_recovery(HISTORY_FILE, list, _is_history_list)
        else:
            # Migrate legacy history only once. Deleted rows must stay deleted.
            legacy = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'history.json')
            data = read_json_with_recovery(legacy, list, _is_history_list) if os.path.exists(legacy) else []
            save_history(data)
        rows = [item for item in data if isinstance(item, dict)]
        return sorted(rows, key=lambda item: float(item.get('timestamp') or 0), reverse=True)


def save_history(data):
    with history_lock:
        write_json_with_backup(HISTORY_FILE, data, _is_history_list)


def save_url_shortcut(file_path, url):
    """Write a Windows .url internet shortcut into the Details folder of the downloaded media."""
    try:
        if not file_path or not url:
            return
        url_file = saved_work.details_path(file_path, ".url")
        with open(url_file, "w", encoding="utf-8") as f:
            f.write("[InternetShortcut]\n")
            f.write(f"URL={url}\n")
    except Exception as e:
        print(f"Failed to save .url shortcut: {e}")

def add_history_entry(url, title, uploader, file_path, platform, kind='download', profile=None):
    """Record a saved file (``kind``: download or export); a history problem never fails the job itself.

    ``profile``: who posted it, from ``creators.poster``.
    """
    with history_lock:
        try:
            h = load_history()
            h.insert(0, {
                "id": str(uuid.uuid4()),
                "url": url,
                "title": title,
                "uploader": uploader,
                "file_path": file_path,
                "platform": platform,
                "kind": kind,
                "timestamp": time.time(),
                **({"profile": profile} if profile else {})
            })
            save_history(h)
        except Exception as e:
            print(f"Could not update download history: {e}")
    show_in_library([file_path])


def show_in_library(paths):
    """A file that is saved or asked for again belongs in the Library, also when one there was taken off the list."""
    try:
        library_files.put_back(DEFAULT_SAVE_DIR, [file for path in paths for file in with_first_frame(path)])
    except Exception as e:
        print(f"Could not update the Library's list: {e}")


def with_first_frame(path):
    """A file and the first frame the app saved of it, which goes where its video goes in the Library's list."""
    return [path, *(frame for frame in saved_work.helper_candidates(path, '_first_frame.png') if os.path.isfile(frame))]


def record_export(file_path, kind):
    """List a file made in the app in History, next to the downloads."""
    title = os.path.splitext(os.path.basename(file_path))[0]
    add_history_entry('', title, '', file_path, saved_work.EXPORT_FOLDERS[kind], kind='export')
    invalidate_gallery_cache()


_DERIVED_SUFFIXES = ("_first_frame", "_subbed", "_h264_temp", "_normalized", "_prompt", "_song", "_caption", "_transcript")


def _source_stem(file_path):
    """Lower-case file stem without the suffixes the app adds to derived files."""
    stem = os.path.splitext(os.path.basename(file_path))[0].lower()
    for suffix in _DERIVED_SUFFIXES:
        if stem.endswith(suffix):
            return stem[:-len(suffix)]
    return stem


def build_history_index(history_data):
    """Index history once per gallery refresh: by exact path, by folder and by file stem."""
    index = {"path": {}, "dir": {}, "stem": {}}
    for item in history_data or []:
        item_path = item.get("file_path") if isinstance(item, dict) else None
        if not item_path or not item.get("url"):
            continue
        value = (item.get("url"), item.get("uploader"))
        norm = os.path.normpath(item_path).lower()
        index["path"].setdefault(norm, value)
        if not os.path.splitext(norm)[1]:
            index["dir"].setdefault(norm, value)
        index["stem"].setdefault(_source_stem(item_path), value)
    return index


def _lookup_history_index(file_path, index):
    norm = os.path.normpath(file_path).lower()
    if norm in index["path"]:
        return index["path"][norm]
    match = index["stem"].get(_source_stem(file_path))
    if match:
        return match
    parent = os.path.dirname(norm)
    for _ in range(4):
        if parent in index["dir"]:
            return index["dir"][parent]
        next_parent = os.path.dirname(parent)
        if next_parent == parent:
            break
        parent = next_parent
    return None


_shortcuts = {}  # link file -> (when it was written, its address)


def _folder_times():
    """``when(path)``: when a file was written, or None when it isn't there. Reads each folder once, for many questions."""
    folders = {}

    def when(path):
        folder, name = os.path.split(path)
        if folder not in folders:
            try:
                with os.scandir(folder) as entries:
                    folders[folder] = {entry.name.lower(): entry.stat().st_mtime_ns for entry in entries}
            except OSError:
                folders[folder] = {}
        return folders[folder].get(name.lower())
    return when


def _shortcut_address(path, when):
    """The address in a link file, or None. An unchanged file is read only once."""
    written = when(path)
    if written is None:
        return None
    if _shortcuts.get(path, (None,))[0] != written:
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                address = next((line[4:].strip() for line in f if line.startswith("URL=")), None)
        except OSError:
            return None
        _shortcuts[path] = (written, address)
    return _shortcuts[path][1]


def resolve_source_url(file_path, history_index=None, when=None):
    """Attempt to find or infer the source post URL and influencer info for a media file.

    ``history_index`` comes from ``build_history_index``; a raw history list is also accepted.
    ``when`` comes from ``_folder_times`` and is shared by questions about many files.
    """
    if not file_path:
        return None, None

    base, _ = os.path.splitext(file_path)
    url_candidates = saved_work.helper_candidates(file_path, ".url")
    for suffix in ("_first_frame", "_subbed", "_h264_temp"):
        if base.endswith(suffix):
            url_candidates.extend(saved_work.helper_candidates(base[:-len(suffix)] + ".mp4", ".url"))

    when = when or _folder_times()
    for candidate in url_candidates:
        address = _shortcut_address(candidate, when)
        if address is not None:
            return address, None

    file_name = os.path.basename(file_path)
    if isinstance(history_index, list):
        history_index = build_history_index(history_index)
    if history_index:
        match = _lookup_history_index(file_path, history_index)
        if match:
            return match

    # Regex Auto-inference from filename
    # 1. Instagram: "Video by <user>_<shortcode>" or filename with Instagram shortcode
    ig_post_match = re.search(r'Video by ([^_]+)_([A-Za-z0-9_-]+)', file_name, re.I)
    if ig_post_match:
        user = ig_post_match.group(1).strip()
        shortcode = ig_post_match.group(2).strip()
        shortcode = re.sub(r'_first_frame.*$', '', shortcode, flags=re.I)
        return f"https://www.instagram.com/p/{shortcode}/", user

    if "Instagram" in file_path or "instagram" in file_path.lower():
        ig_code = re.search(r'([A-Za-z0-9_-]{11})', file_name)
        if ig_code:
            code = ig_code.group(1)
            return f"https://www.instagram.com/p/{code}/", None

    # 2. TikTok: 19 digit ID
    tt_match = re.search(r'(\d{18,20})', file_name)
    if tt_match and ("TikTok" in file_path or "tiktok" in file_path.lower()):
        place = Path(file_path).parent
        uploader = place.parents[1].name if place.parent.name == 'Carousels' else place.name
        if uploader and uploader.lower() != "tiktok":
            return f"https://www.tiktok.com/@{uploader}/video/{tt_match.group(1)}", uploader
        return f"https://www.tiktok.com/video/{tt_match.group(1)}", None

    # 3. YouTube: 11 char ID
    if "YouTube" in file_path or "youtube" in file_path.lower():
        yt_match = re.search(r'_([A-Za-z0-9_-]{11})(?:_first_frame)?\.[a-zA-Z0-9]+$', file_name)
        if yt_match:
            return f"https://www.youtube.com/watch?v={yt_match.group(1)}", None

    return None, None

# Ensure ffmpeg is in PATH for whisper
os.environ["PATH"] += os.pathsep + os.path.dirname(imageio_ffmpeg.get_ffmpeg_exe())


app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = MAX_UPLOAD_BYTES
app.secret_key = os.urandom(32)
app.config.update(SESSION_COOKIE_NAME='media_grabber_session', SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Strict')
from routes_ai import register_ai_routes
register_ai_routes(app)
MEDIA_ROOTS_FILE = os.path.join(DEFAULT_SAVE_DIR, 'media_roots.json')
GALLERY_MAX_DEPTH = 4
GALLERY_MAX_FILES = 100000  # without the first frames of videos


def _is_filesystem_root(path):
    """Drive roots (C:\\) and '/' are never approved as media folders."""
    real = os.path.realpath(path)
    return os.path.dirname(real) == real


def _load_approved_roots():
    try:
        with open(MEDIA_ROOTS_FILE, encoding='utf-8') as roots_file:
            roots = json.load(roots_file)
    except (FileNotFoundError, ValueError):
        return set()
    return {root for root in roots if isinstance(root, str) and root and not _is_filesystem_root(root)}


def approve_media_root(folder):
    """Approve exactly one platform folder created for a download so the gallery can show it."""
    real = os.path.realpath(folder)
    if _is_filesystem_root(real) or contained_path(real, DEFAULT_SAVE_DIR) or real in _approved_media_roots:
        return
    _approved_media_roots.add(real)
    with history_lock:
        atomic_write_json(MEDIA_ROOTS_FILE, sorted(_approved_media_roots))


_approved_media_roots = _load_approved_roots()
try:
    migrate_legacy_cookies()
except OSError as _cookie_migration_error:
    print(f"Legacy cookies.txt was not migrated: {_cookie_migration_error}")

_approved_preview_files = set()


@app.before_request
def protect_local_service():
    from urllib.parse import urlsplit
    if urlsplit('http://' + request.host).hostname not in {'localhost', '127.0.0.1', '::1'}:
        abort(403)
    origin = request.headers.get('Origin')
    if origin and origin != request.host_url.rstrip('/'):
        abort(403)
    if request.path.startswith('/api/') and request.path not in {'/api/health_check', '/api/open_window'}:
        if not session.get('authorized'):
            abort(403)
        if request.method not in {'GET', 'HEAD'} and request.headers.get('X-Media-Token') != session.get('api_token'):
            abort(403)
    if request.method == 'POST' and (request.path.startswith('/api/captions') or request.path in {'/api/download', '/api/convert', '/api/convert/upload', '/api/convert/captions', '/api/batch_clean', '/api/batch_clean_upload'}):
        if globals().get('ai_installer_state', {}).get('is_installing') or globals().get('app_updater_state', {}).get('is_updating'):
            return jsonify(error='Wait for installation or update preparation to finish.'), 409


@app.after_request
def secure_local_response(response):
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response

# Dependency changes are explicit installation operations, never startup side effects.

def sanitize_filename(name):
    # Remove illegal characters for Windows/Linux/Mac
    return re.sub(r'[\\/*?:"<>|]', "", name)

def is_safe_path(path):
    try:
        return any(contained_path(path, root) for root in [DEFAULT_SAVE_DIR, *_approved_media_roots])
    except Exception:
        return False

SHAZAM_TIMEOUT = 12  # seconds

def shazam_file(audio_path):
    async def recognize():
        shazam = Shazam()
        # The library retries for almost a minute when the service refuses a request.
        return await asyncio.wait_for(shazam.recognize(audio_path), SHAZAM_TIMEOUT)
    try:
        return asyncio.run(recognize())
    except Exception as e:
        print("Shazam error:", str(e) or type(e).__name__)
        return None

APP_VERSION = "1.5.1"
PORT = one_copy.port()
# The window titles are how the app finds its own windows, so a copy on another port must not share them.
APP_TITLE = "Media Grabber" if PORT == 5000 else f"Media Grabber {PORT}"
CAPTIONS_TITLE = f"Captions Studio \u2014 {APP_TITLE}"
APP_SETTINGS_FILE = os.path.join(DEFAULT_SAVE_DIR, 'app_settings.json')
PREFERENCES_FILE = os.path.join(DEFAULT_SAVE_DIR, 'page_preferences.json')
SERVER_START_TIME = time.time()
languages.use(load_settings(APP_SETTINGS_FILE).get('language') or os.environ.get('MEDIA_GRABBER_LANGUAGE') or languages.of_windows())

# --- Active Job & Auto-Shutdown Watchdog State ---
# Desktop applications must stay running without spontaneous timeouts or shutdowns.
# Watchdog is opt-in via --enable-watchdog or MEDIA_GRABBER_ENABLE_WATCHDOG=1.
HEARTBEAT_TIMEOUT = float(os.environ.get("MEDIA_GRABBER_HEARTBEAT_TIMEOUT", "86400.0"))  # Default: 24h if enabled
ENABLE_WATCHDOG = os.environ.get("MEDIA_GRABBER_ENABLE_WATCHDOG", "").lower() in ["1", "true", "yes"] or "--enable-watchdog" in sys.argv
_last_heartbeat = time.time()
_has_received_heartbeat = False
_active_jobs_lock = threading.Lock()
_active_jobs_count = 0

def increment_active_job():
    subprocess.begin_job()
    global _active_jobs_count
    with _active_jobs_lock:
        _active_jobs_count += 1

def decrement_active_job():
    subprocess.end_job()
    global _active_jobs_count
    with _active_jobs_lock:
        _active_jobs_count = max(0, _active_jobs_count - 1)

def is_busy():
    with _active_jobs_lock:
        installer_busy = False
        if "ai_installer_state" in globals():
            installer_busy = globals()["ai_installer_state"].get("is_installing", False)
        updater_busy = False
        if "app_updater_state" in globals():
            updater_busy = globals()["app_updater_state"].get("is_updating", False)
        return _active_jobs_count > 0 or installer_busy or updater_busy

def running_work():
    """Everything that exiting would stop, in words. Wider than is_busy(): includes model and tool downloads."""
    from ai_core import models
    work = []
    with _active_jobs_lock:
        other_jobs = _active_jobs_count - len(running_links) - len(creator_checks)
    if running_links:
        work.append('a download')
    if creator_checks:
        work.append('a check for new posts')
    if other_jobs > 0:
        work.append('an export or another job')
    if models._downloads_running():
        work.append('an AI model download')
    if ai_installer_state["is_installing"]:
        work.append('the AI installation')
    elif app_updater_state["is_updating"]:
        work.append('an app update')
    elif _maintenance_lock.locked():
        work.append('an update of the download tools')
    return work

def stop_all_work():
    from ai_core import models
    downloads.close()  # what is stopped here goes on when the app opens again
    subprocess.cancel_all()
    for task_id in list(cancel_flags):
        cancel_flags[task_id] = True
    for job in models.jobs():
        models.cancel(job['id'])

def release_ai_models():
    from ai_core import engines
    engines.ollama.unload_used()

def tray_tip():
    work = running_work()
    if not work:
        return APP_TITLE
    return f"{APP_TITLE}: {'downloading' if any('download' in item and 'tools' not in item for item in work) else 'working'}"

exit_control = ExitControl(APP_SETTINGS_FILE, running_work, stop_all_work, release_ai_models, APP_TITLE,
                           (APP_TITLE, CAPTIONS_TITLE), lambda place: open_desktop_window(f'http://127.0.0.1:{PORT}{place}'),
                           lambda: downloads.unfinished())

@app.context_processor
def window_titles():
    exit_control.pages.loading()  # every app page is rendered through here
    return {'app_title': APP_TITLE, 'captions_title': CAPTIONS_TITLE, 'saved_choices': load_settings(PREFERENCES_FILE),
            'app_languages': languages.available(), 'app_language': languages.current()}

@app.route('/')
def index():
    session['authorized'] = True
    if not session.get('api_token'):
        session['api_token'] = uuid.uuid4().hex
    return languages.page(render_template('index.html', version=APP_VERSION, caption_places=media_captions.PLACES, api_token=session['api_token']))


@app.route('/texts.js')
def page_texts():
    """The language and its texts, for static/i18n.js."""
    script = f"window.APP_LANGUAGE = {json.dumps({'language': languages.current(), 'texts': languages.texts()}, ensure_ascii=False)};"
    return Response(script, mimetype='text/javascript', headers={'Cache-Control': 'no-store'})


@app.route('/api/list_drives', methods=['GET'])
def list_drives():
    """List available drive letters on Windows, or root on Unix."""
    drives = []
    if os.name == 'nt':
        for letter in string.ascii_uppercase:
            drive = f"{letter}:\\"
            if os.path.exists(drive):
                drives.append(drive)
    else:
        drives = ['/']
    return jsonify({"drives": drives})

@app.route('/api/list_dirs', methods=['POST'])
def list_dirs():
    """List subdirectories of a given path."""
    data = request.get_json() or {}
    path = data.get('path', '')
    if not path:
        path = os.path.expanduser('~')

    try:
        entries = []
        for entry in sorted(os.scandir(path), key=lambda e: e.name.lower()):
            if entry.is_dir() and not entry.name.startswith('.'):
                try:
                    # Check if we can access it
                    os.listdir(entry.path)
                    entries.append({"name": entry.name, "path": entry.path.replace('\\', '/')})
                except PermissionError:
                    pass
        return jsonify({"path": path.replace('\\', '/'), "dirs": entries})
    except Exception as e:
        return jsonify({"error": str(e), "path": path, "dirs": []}), 200

@app.route('/api/list_files', methods=['POST'])
def list_files_endpoint():
    """List media files in a given path."""
    data = request.get_json() or {}
    path = data.get('path', '')
    if not path:
        path = os.path.expanduser('~')

    media_exts = {'.mp4', '.mov', '.m4v', '.webm', '.avi', '.mkv', '.jpg', '.png', '.jpeg', '.webp'}
    try:
        files = []
        dirs = []
        for entry in sorted(os.scandir(path), key=lambda e: (not e.is_dir(), e.name.lower())):
            if entry.is_dir() and not entry.name.startswith('.'):
                try:
                    os.listdir(entry.path)
                    dirs.append({"name": entry.name, "path": entry.path.replace('\\', '/'), "is_dir": True})
                except PermissionError:
                    pass
            elif entry.is_file():
                ext = os.path.splitext(entry.name)[1].lower()
                if ext in media_exts:
                    _approved_preview_files.add(os.path.realpath(entry.path))
                    files.append({"name": entry.name, "path": entry.path.replace('\\', '/'), "is_dir": False})
        return jsonify({"path": path.replace('\\', '/'), "entries": dirs + files})
    except Exception as e:
        return jsonify({"error": str(e), "path": path, "entries": []}), 200

def is_saved_media(path) -> bool:
    """True for a video, song or picture the app saved. Media Tools reads such a file where it is."""
    return bool(path) and is_safe_path(path) and os.path.isfile(path) and os.path.splitext(path)[1].lower() in MEDIA_EXTENSIONS


def measured_for_size(path, size=None, whole=True) -> dict:
    """What the expected size depends on, with the samples a GIF, JPG or WebP needs."""
    info = export_size.inspect(path, size, whole=whole)
    for kind in ('gif', *export_size.STILLS) if info['picture'] else ('gif',):
        info[kind] = export_size.sample(path, info, kind)
    return info


@app.route('/api/convert/estimate', methods=['POST'])
def estimate_export():
    """The expected size of an export. The page sends the file once, a long one only as its two ends.
    A file the app saved is not sent at all: it is looked at where it is."""
    form = request.form
    output_format = form.get('format') or 'mp4'
    saved_path = form.get('source_path')
    head = request.files.get('head')
    try:
        if saved_path:
            if not is_saved_media(saved_path):
                raise ValueError(saved_path)
            info = measured_for_size(saved_path)
        elif head:
            size = int(form['size'])
            with tempfile.TemporaryDirectory(prefix='mg-size-') as folder:
                path = os.path.join(folder, 'file' + os.path.splitext(head.filename or '')[1].lower())
                head.save(path)
                tail = request.files.get('tail')
                if tail:
                    if os.name == 'nt':  # otherwise Windows writes zeros for the part in between
                        subprocess.run(['fsutil', 'sparse', 'setflag', path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    with open(path, 'r+b') as file:
                        end = tail.read()
                        file.seek(max(0, size - len(end)))
                        file.write(end)
                info = measured_for_size(path, size, whole=not tail)
        else:
            info = json.loads(form['info'])
        resize, follow = form.get('resize'), form.get('autocrop') == 'true'
        picture = media_tools.read_picture(form)
        wanted = export_size.plan(info, output_format, form.get('compress'), resize=resize, follow=follow,
                                  start=parse_time_seconds(form.get('trimStart')), end=parse_time_seconds(form.get('trimEnd')),
                                  grain=float(form.get('film_grain') or 0), larger=upscale.factor(form.get('upscale')),
                                  turn=picture['turn'], box=picture['box'], size=picture['size'], mute=form.get('mute') == 'true', captions=form.get('burn_subtitles') == 'true')
        text = export_size.describe(info, wanted, output_format)
        video = None  # what making a video larger takes on this PC
        if wanted.get('larger') and not info['picture']:
            seconds = upscale_video.seconds_for(*wanted['shaped'], info['fps'], wanted['seconds'])
            video = {'size': wanted['shaped'], 'seconds': seconds, 'ask': bool(seconds) and seconds > upscale_video.ASK_ABOVE,
                     'words': upscale.time_words(seconds) if seconds else None}
            if seconds:
                text += f" Takes {video['words']} on this PC."
        elif wanted.get('larger') and form.get('upscale_method') == 'sharper':
            seconds = upscale.seconds_for(*wanted['shaped'], wanted['larger'])
            if seconds:
                text += f' Takes {upscale.time_words(seconds)} on this PC.'
    except media_tools.ChoiceError as exc:
        return jsonify(error=str(exc)), exc.status
    except (ArithmeticError, AttributeError, KeyError, TypeError, ValueError):
        return jsonify(error='The size could not be worked out.'), 400
    return jsonify(info=info, bytes=wanted['bytes'], selectable=wanted['selectable'], text=text, video=video)


def _uploads_dir():
    """Files from this PC that wait for an export of several files."""
    return os.path.join(saved_work.export_dir(DEFAULT_SAVE_DIR, 'tools'), '.uploads')


@app.route('/api/convert/upload', methods=['POST'])
def upload_for_export():
    """Take one of several files before the export starts. The answer's ``id`` goes into the export as ``upload``."""
    file = request.files.get('file')
    if not file or not file.filename:
        return jsonify(error='No selected file'), 400
    file_id = uuid.uuid4().hex + os.path.splitext(safe_media_name(file.filename))[1].lower()
    os.makedirs(_uploads_dir(), exist_ok=True)
    file.save(os.path.join(_uploads_dir(), file_id))
    return jsonify(id=file_id)


def _files_to_export(form, uploads, work_dir):
    """``[(name, path)]`` in the order they were chosen. A file the app saved is read where it is and never changed."""
    found = []
    for path in form.getlist('source_path'):
        if not is_saved_media(path):
            raise media_tools.ChoiceError('This file is no longer where it was saved. Choose it again.', 404)
        found.append((os.path.basename(path), os.path.abspath(path)))
    names = form.getlist('upload_name')
    for number, file_id in enumerate(form.getlist('upload')):
        path = os.path.join(_uploads_dir(), file_id)
        if not re.fullmatch(r'[0-9a-f]{32}(\.\w{1,8})?', file_id) or not os.path.isfile(path):
            raise media_tools.ChoiceError('This file did not arrive. Choose it again.', 404)
        found.append((names[number] if number < len(names) else file_id, shutil.move(path, os.path.join(work_dir, file_id))))
    for file in uploads:
        if file.filename:
            path = os.path.join(work_dir, uuid.uuid4().hex + os.path.splitext(file.filename)[1].lower())
            file.save(path)
            found.append((file.filename, path))
    if not found:
        raise media_tools.ChoiceError('No selected file')
    return found


@app.route('/api/convert/setups', methods=['GET', 'POST', 'DELETE'])
def tool_setups():
    path = os.path.join(DEFAULT_SAVE_DIR, 'media_tools_setups.json')
    data = request.get_json(silent=True) or {}
    try:
        if request.method == 'POST':
            name, setups = media_setups.save(path, data.get('name'), data.get('values'))
            return jsonify(name=name, setups=setups)
        setups = media_setups.delete(path, data.get('name')) if request.method == 'DELETE' else media_setups.load(path)
    except media_setups.SetupError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(setups=setups)


def _log_export_error(exc):
    traceback.print_exc()
    with open(os.path.join(DEFAULT_SAVE_DIR, 'converter_debug.log'), 'a', encoding='utf-8', errors='replace') as log:
        log.write(f"Conversion Error:\n{traceback.format_exc()}\n{getattr(exc, 'details', '')}\n")


def _tools_stream(task_id, work, messages, work_dir, first):
    """Run ``work`` beside the request and send what it puts into ``messages``, until one says done or error."""
    def run():
        increment_active_job()
        try:
            with cancellation_scope(lambda: cancel_flags.get(task_id, False)):
                work()
        except Exception as exc:
            messages.put({'error': str(exc)})
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
            cancel_flags.pop(task_id, None)
            decrement_active_job()

    def generate():
        yield f"data: {json.dumps({'status': first})}\n\n"
        threading.Thread(target=run, daemon=True).start()
        while True:
            try:
                message = messages.get(timeout=10)
            except queue.Empty:
                yield ': working\n\n'
                continue
            yield f'data: {json.dumps(message)}\n\n'
            if message.get('done') or message.get('error'):
                break

    return Response(generate(), mimetype='text/event-stream')


@app.route('/api/convert/captions', methods=['POST'])
def listen_for_captions():
    """The words of one file, to check them before the export. With ``captions`` nobody listens again: they are only translated."""
    task_id = request.form.get('task_id') or uuid.uuid4().hex
    if task_id in cancel_flags:
        return jsonify(error='This task is already running.'), 409
    work_dir = tempfile.mkdtemp(prefix='.working-', dir=saved_work.export_dir(DEFAULT_SAVE_DIR, 'tools'))
    try:
        choices = media_tools.read_choices(request.form)
        path = None if choices.lines is not None else _files_to_export(request.form, request.files.getlist('files'), work_dir)[0][1]
    except media_tools.ChoiceError as exc:
        shutil.rmtree(work_dir, ignore_errors=True)
        return jsonify(error=str(exc)), exc.status
    messages: queue.Queue = queue.Queue()
    cancel_flags[task_id] = False

    def say(text):
        messages.put({'status': text})

    def work():
        lines = choices.lines
        if lines is None:
            cut = media_export.part(choices.start, choices.end) if choices.start or choices.end is not None else []
            lines = media_captions.moved(media_captions.listen(path, cut, work_dir, say), choices.start or 0)
        answer = {'done': True, 'lines': lines, 'language': 'none', 'translated': None}
        if choices.translate_to != 'none' and lines:
            answer |= {'translated': media_captions.translated(lines, choices.translate_to, say), 'language': choices.translate_to}
        messages.put(answer)
    return _tools_stream(task_id, work, messages, work_dir, 'Starting...')


@app.route('/api/convert', methods=['POST'])
def convert_media():
    """Export one file or several with the same choices, one after another. A file that fails does not stop the rest."""
    task_id = request.form.get('task_id') or uuid.uuid4().hex
    if task_id in cancel_flags:
        return jsonify(error='This task is already running.'), 409
    output_dir = saved_work.export_dir(DEFAULT_SAVE_DIR, 'tools')
    work_dir = tempfile.mkdtemp(prefix='.working-', dir=output_dir)
    try:
        files = _files_to_export(request.form, request.files.getlist('files'), work_dir)
        choices = media_tools.read_choices(request.form, len(files))
    except media_tools.ChoiceError as exc:
        shutil.rmtree(work_dir, ignore_errors=True)
        return jsonify(error=str(exc)), exc.status
    messages: queue.Queue = queue.Queue()
    total = len(files)
    joins = total > 1 and request.form.get('join') == 'true'
    cancel_flags[task_id] = False

    def work():
        saved, failed, note = [], [], None
        if joins:
            stem = f'{os.path.splitext(safe_media_name(files[0][0]))[0]} (joined)'
            try:
                saved.append(media_join.join(files, choices, output_dir, stem, work_dir, lambda text: messages.put({'status': text})))
            except Exception as exc:
                check_cancelled()
                _log_export_error(exc)
                messages.put({'error': str(exc)[:500]})
                return
            record_export(saved[-1], 'tools')
        for number, (name, path) in enumerate([] if joins else files, 1):
            check_cancelled()
            prefix = f'[{number}/{total}] ' if total > 1 else ''
            messages.put({'status': f'{prefix}Processing {name}...'})
            try:
                saved.append(media_tools.export_file(path, choices, output_dir, f'{os.path.splitext(safe_media_name(name))[0]} (edited)',
                                                     work_dir, lambda text, prefix=prefix: messages.put({'status': prefix + text})))
                record_export(saved[-1], 'tools')
                note = media_tools.early_start(path, saved[-1], choices)
            except Exception as exc:
                check_cancelled()  # Stop ends all of them.
                _log_export_error(exc)
                failed.append({'name': name, 'error': str(exc)[:500]})
                messages.put({'status': f"{prefix}{failed[-1]['error']}"})
            if contained_path(path, work_dir):  # free the working copy right away
                try:
                    os.remove(path)
                except OSError:
                    pass
        invalidate_gallery_cache()
        if not saved:
            details = '; '.join(f"{one['name']}: {one['error']}" for one in failed)
            messages.put({'error': f'{len(failed)} file(s) failed. {details}'})
            return
        messages.put({'status': 'Saved to Exports > Media Tools', 'done': True, 'file_path': saved[-1], 'output_path': output_dir,
                      'saved_count': len(saved), 'failed': failed, 'note': note, 'size': export_size.words(sum(map(os.path.getsize, saved)))})

    return _tools_stream(task_id, work, messages, work_dir, 'Starting conversion...')

@app.route('/api/cancel_all', methods=['POST'])
def cancel_all_jobs():
    subprocess.cancel_all()
    for task_id in list(cancel_flags):
        cancel_flags[task_id] = True
    return jsonify(status='Stopping jobs. An AI inference already running must finish its current step.')

@app.route('/api/cancel/<task_id>', methods=['POST'])
def cancel_task(task_id):
    if task_id in cancel_flags:
        cancel_flags[task_id] = True
    return jsonify({"success": True})

@app.route('/api/cookies/options', methods=['GET'])
def api_cookie_options():
    """Login-session choices that work on this operating system."""
    return jsonify(browser_options())


@app.route('/api/cookies/status', methods=['GET'])
def api_cookie_status():
    """Metadata about the imported cookies.txt (never names or values)."""
    return jsonify(cookie_status())


@app.route('/api/cookies/import', methods=['POST'])
def api_cookie_import():
    upload = request.files.get('file')
    if upload is None or not upload.filename:
        return jsonify(error='Choose a cookies.txt file to import.'), 400
    try:
        raw = upload.stream.read(MAX_COOKIE_FILE_BYTES + 1)
    finally:
        upload.close()
    try:
        status = import_cookie_bytes(raw)
    except CookieError as e:
        return jsonify(error=str(e)), 400
    return jsonify(success=True, status=status)


@app.route('/api/cookies', methods=['DELETE'])
def api_cookie_delete():
    return jsonify(success=True, deleted=delete_cookies())


# --- Connect Instagram, Connect TikTok ---

def _webview_loader():
    return os.path.join(app.root_path, 'assets', 'webview2')


def _can_connect():
    if os.name != 'nt':
        return False
    from own_window import webview_version
    return bool(webview_version(_webview_loader()))


def _login_window(title, start, folder, signed_in, on_done):
    from login_window import LoginWindow
    return LoginWindow(languages.translate(title), start, folder, _webview_loader(), os.path.join(app.root_path, 'assets', 'app_icon.ico'),
                       signed_in, on_done)


connector = site_logins.Connector(_login_window)


@app.route('/api/logins', methods=['GET'])
def api_logins():
    """Which sites are connected, and what the login window does. Never names or values of cookies."""
    return jsonify(**connector.state(), available=_can_connect())


@app.route('/api/logins/<site>', methods=['POST', 'DELETE'])
def api_login(site):
    if site not in site_logins.SITES:
        abort(404)
    if request.method == 'DELETE':
        connector.disconnect(site)
    elif not _can_connect():
        return jsonify(error="This needs Microsoft Edge WebView2, a free part of Windows that this PC doesn't have."), 400
    else:
        try:
            connector.open(site)
        except RuntimeError as e:
            return jsonify(error=str(e)), 409
    return jsonify(**connector.state(), available=True)


@app.route('/api/preview', methods=['POST'])
def preview_url():
    data = request.get_json(silent=True) or {}
    url = str(data.get('url') or '').strip()
    browser = data.get('browser')
    if not url:
        return jsonify({"error": "No URL provided"}), 400
    if not url.startswith(('http://', 'https://')) and not url.startswith('@'):
        return jsonify({"error": "Invalid URL scheme"}), 400

    try:
        ydl_patch, _ = cookie_options(browser)
    except CookieError as e:
        return jsonify({"error": str(e)}), 400

    try:
        if is_collection_url(url):
            return jsonify(preview_collection(url, browser=browser))
        if instagram_stories.is_link(url):  # Instagram is not asked before someone presses Download.
            return jsonify(title='Instagram stories', uploader='', thumbnail='', duration=0)
        if is_instagram_url(url):
            ig_info = extract_instagram_preview(url, browser=browser)
            if not ig_info:
                return jsonify({"error": "Instagram returned no data for this post"}), 502
            return jsonify(ig_info)
        ydl_opts: dict[str, Any] = {
            'quiet': True,
            'no_warnings': True,
            'extract_flat': 'in_playlist',  # follow short links such as vm.tiktok.com
            'skip_download': True,
            'noplaylist': not wants_playlist(url),
            **ydl_patch,
        }
        with yt_dlp.YoutubeDL(cast(Any, ydl_opts)) as ydl:
            info = ydl.extract_info(url, download=False) or {}
        return jsonify({
            "title": info.get('title', 'Unknown Title'),
            "uploader": info.get('uploader', 'Unknown Creator'),
            "thumbnail": info.get('thumbnail', ''),
            "duration": info.get('duration', 0),
            "playlist_url": playlist_music.whole_playlist_url(url)
        })
    except LoginRequiredError as e:
        return jsonify({"error": str(e), "login_required": True}), 401
    except Exception as e:
        return jsonify({"error": friendly_download_error(strip_ansi(e), url)}), 500

@app.route('/api/instagram/stories', methods=['POST'])
def list_stories():
    """The stories and highlights of an account. Only the button in "Pick posts" asks for this."""
    data = request.get_json(silent=True) or {}
    if not _stories_lock.acquire(blocking=False):
        return jsonify(error='The app is already asking Instagram. Wait until it is done.'), 409
    try:
        increment_active_job()
        try:
            wait_for_instagram(lambda text: None)
            return jsonify(instagram_stories.look(str(data.get('username') or ''), data.get('browser')))
        finally:
            instagram_was_asked(True)
            decrement_active_job()
    except Exception as e:
        return _creator_failure(e, 'https://www.instagram.com/')
    finally:
        _stories_lock.release()


_stories_lock = threading.Lock()
# YouTube and Instagram stop answering a PC that asks for many posts quickly. yt-dlp's makers advise 5 to 10 seconds
# in between for YouTube. With a login, Instagram can limit the account as well, so then the pause is longer.
YOUTUBE_PAUSE = (5, 10)
INSTAGRAM_PAUSE = (5, 10)
INSTAGRAM_LOGIN_PAUSE = (8, 15)
_youtube_ready_at = 0.0
_instagram_ready_at = 0.0


def is_youtube(url):
    return host_matches(url, 'youtube.com', 'youtu.be', 'youtube-nocookie.com')


def wait_for_youtube(report):
    """Let some time pass since the last YouTube video, also when that was another download."""
    if _youtube_ready_at > time.monotonic():
        report("Pausing a few seconds so YouTube doesn't block this PC...")
    while _youtube_ready_at > time.monotonic():
        check_cancelled()
        time.sleep(0.1)


def youtube_was_asked():
    global _youtube_ready_at
    _youtube_ready_at = time.monotonic() + random.uniform(*YOUTUBE_PAUSE)


def wait_for_instagram(report):
    """Let some time pass since the app last asked Instagram for a post, also when that was another download."""
    if _instagram_ready_at > time.monotonic():
        report("Pausing a few seconds so Instagram doesn't limit you...")
    while _instagram_ready_at > time.monotonic():
        check_cancelled()
        time.sleep(0.1)


def instagram_was_asked(login):
    global _instagram_ready_at
    _instagram_ready_at = time.monotonic() + random.uniform(*(INSTAGRAM_LOGIN_PAUSE if login else INSTAGRAM_PAUSE))


# Downloads run side by side, and creators are checked meanwhile. These sites still get one question after another.
ONE_AT_A_TIME = {'Instagram', 'YouTube'}
turns = Turns()


@contextlib.contextmanager
def turn_at(url, report):
    """The app's turn to ask a site. Everything else that wants to ask it waits, first come, first served."""
    site = platform_folder(url)
    if site not in ONE_AT_A_TIME:
        yield
        return
    with turns.take(site, lambda: report(f'Waiting for something else that is using {site}...')):
        yield


def sites_to_ask(payload):
    """The sites of a row in the download list that must not be asked by another row at the same time."""
    return {platform_folder(link) for link in payload['url'].split()} & ONE_AT_A_TIME


class HalfLoaded:
    """The files that a second copy of a post is being loaded into, as yt-dlp names them, so that Stop can delete exactly those."""

    def __init__(self, base):
        self.base, self.written = base, {}   # the path of the copy without its ending; {file: the name it has until it is whole}
        folder = os.path.dirname(base)
        self.there = set(os.listdir(folder)) if os.path.isdir(folder) else set()

    def note(self, progress):
        """A progress hook. Only what is being written counts: yt-dlp also reports files that were there already."""
        if progress.get('status') == 'downloading' and progress.get('filename') and progress.get('tmpfilename'):
            self.written[os.path.abspath(progress['filename'])] = os.path.abspath(progress['tmpfilename'])

    def remove(self):
        for whole, half in self.written.items():
            folder, name = os.path.split(whole)
            mine = {whole + '.ytdl'} | ({half} if half != whole else set())
            piece = re.compile(re.escape(os.path.basename(half)) + r'-Frag\d+(\.part)?')
            mine |= {os.path.join(folder, other) for other in os.listdir(folder) if piece.fullmatch(other)}
            # Picture or sound alone, which would have been put together. The finished copy itself is never deleted.
            if os.path.splitext(whole)[0] != os.path.abspath(self.base) and name not in self.there:
                mine.add(whole)
            for path in filter(os.path.isfile, mine):
                try:
                    os.remove(path)
                except OSError:  # still open: it is only left over
                    traceback.print_exc()


@app.route('/api/download', methods=['POST'])
def download_video():
    return start_download(request.get_json(silent=True) or {})

def start_download(data):
    """Response that streams the progress. Also used by the icon by the clock, outside a request."""
    urls_raw = str(data.get('url') or '')
    output_root = str(data.get('path') or '').strip() or DEFAULT_SAVE_DIR
    custom_name = data.get('filename')
    browser = data.get('browser')
    task_id = str(data.get('task_id') or uuid.uuid4().hex)
    processing_options = data.get('processing_options')
    if not isinstance(processing_options, dict):
        processing_options = {}

    if task_id in cancel_flags:
        return jsonify(error='This task is already running.'), 409

    urls = [u.strip() for u in urls_raw.split('\n') if u.strip().startswith(('http://', 'https://'))]
    if not urls:
        return jsonify({"error": "Valid URL(s) required"}), 400
    try:
        cookie_patch, _ = cookie_options(browser)
    except CookieError as e:
        return jsonify({"error": str(e)}), 400

    cancel_flags[task_id] = False
    quality = processing_options.get('quality', 'max')
    profile_mode = processing_options.get('profile_mode') or data.get('profile_mode', 'all')
    selected_urls = processing_options.get('selected_urls') or data.get('selected_urls')
    playlist_folder = str(data.get('playlist_folder') or '').strip() or None
    skip_downloaded = data.get('skip_downloaded') is True  # new posts of a saved creator
    again = data.get('download_again') is True  # a second copy of a post that is there already

    postprocessors = []
    if quality == 'audio_only':
        postprocessors = [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': '320'}]
    elif processing_options.get('forceH264', False):
        postprocessors = [{'key': 'FFmpegVideoConvertor', 'preferedformat': 'mp4'}]

    clean_name = sanitize_filename(custom_name) if custom_name else ''
    name_template = f'{clean_name}_%(id)s.%(ext)s' if clean_name else '%(title)s_%(id)s.%(ext)s'
    node_exe = os.path.join(app.root_path, 'node_runtime', 'node.exe')

    def generate():
        yield f"data: {json.dumps({'status': 'Fetching metadata...'})}\n\n"
        q = queue.Queue()

        def hook(d):
            if cancel_flags.get(task_id):
                raise Exception("Cancelled by user")
            if d['status'] == 'downloading':
                percent = strip_ansi(d.get('_percent_str', '0%').strip())
                speed = strip_ansi(d.get('_speed_str', '').strip())
                q.put({"status": f"Downloading: {percent} at {speed}" if speed else f"Downloading: {percent}"})
            elif d['status'] == 'finished':
                q.put({"status": "Merging files..."})
            elif d['status'] == 'error':
                # The worker receives the exception and reports the final outcome; keep the stream open.
                q.put({"status": "A download step failed; finishing up..."})

        common_opts: dict[str, Any] = {
            'format': format_choice(quality),
            'format_sort': FORMAT_ORDER,
            'merge_output_format': 'mp4',
            'quiet': True,
            'no_warnings': True,
            'ffmpeg_location': imageio_ffmpeg.get_ffmpeg_exe(),
            'retries': 10,
            'fragment_retries': 10,
            'socket_timeout': 30,
            'progress_hooks': [hook],
        }
        if postprocessors:
            common_opts['postprocessors'] = postprocessors

        def ydl_options(target_dir, url, job):
            if job.get('folder'):
                out_dir = os.path.join(target_dir, job['folder'].replace('%', '%%'))
                number = str(job['index']).zfill(max(2, len(str(job['total']))))
                # Songs carry their id in the file's tags, so their names stay clean.
                out_name = f"{number} - " + ('%(title).150B.%(ext)s' if quality == 'audio_only' else name_template)
            else:
                out_dir = os.path.join(target_dir, '%(playlist_title,uploader)s')
                out_name = '%(playlist_index|)s%(playlist_index& - |)s' + name_template
            opts: dict[str, Any] = {
                **common_opts,
                **cookie_patch,
                'outtmpl': os.path.join(out_dir, out_name),
                'noplaylist': not wants_playlist(url),
                'js_runtimes': {'node': {'path': node_exe}} if os.path.isfile(node_exe) else {'node': {}},
            }
            if cookie_patch:
                # A random 5 to 15 second delay between requests avoids account bans when logged in.
                opts['sleep_interval'] = 5
                opts['max_sleep_interval'] = 15
            return opts

        def download_with_ytdlp(url, target_dir, prefix, job):
            """YouTube now and then refuses a file it just offered; asking for it again usually works."""
            for wait in (2, 6, None):
                try:
                    return try_ytdlp(url, target_dir, prefix, job)
                except RuntimeError as e:
                    if wait is None or 'HTTP Error 403' not in str(e):
                        raise
                    q.put({"status": f"{prefix}The site refused the file. Trying again..."})
                    for _ in range(wait * 5):
                        check_cancelled()
                        time.sleep(0.2)

        def try_ytdlp(url, target_dir, prefix, job):
            """One extraction per URL; a name collision gets a ' (n)' suffix without re-extracting."""
            opts = ydl_options(target_dir, url, job)
            half_loaded = None
            try:
                with contextlib.ExitStack() as being_written, yt_dlp.YoutubeDL(cast(Any, opts)) as ydl:
                    info = ydl.extract_info(url, download=False)
                    if not info:
                        raise RuntimeError('No downloadable media found at this URL')
                    page = str(info.get('webpage_url') or '')
                    if not job.get('again') and page != url and not job.get('folder'):  # a short link says only now which post it is
                        copies = saved_copies(page)
                        if copies:
                            raise AlreadySavedError(copies)
                    if info.get('_type', 'video') == 'video':
                        base, ext = os.path.splitext(ydl.prepare_filename(cast(Any, info)))
                        # Two links can lead to one post, and then the second download finds the file of the first.
                        being_written.enter_context(turns.take(os.path.normcase(os.path.abspath(base)), lambda: q.put(
                            {"status": f"{prefix}Another download is saving this post. Waiting for it..."})))
                        endings = {ext, '.mp3' if quality == 'audio_only' else '.mp4'}
                        there = [base + ending for ending in endings if os.path.exists(base + ending)]
                        if there and not job.get('again') and '%(id)s' in opts['outtmpl']:
                            raise AlreadySavedError(there)
                        if there:
                            c = 1
                            while any(os.path.exists(f"{base} ({c}){ending}") for ending in endings):
                                c += 1
                            half_loaded = HalfLoaded(f"{base} ({c})")
                    if half_loaded:
                        with yt_dlp.YoutubeDL(cast(Any, {**opts, 'outtmpl': half_loaded.base + '.%(ext)s', 'progress_hooks': [half_loaded.note, *opts['progress_hooks']]})) as unique_ydl:
                            return unique_ydl.process_ie_result(info, download=True), unique_ydl
                    return ydl.process_ie_result(info, download=True), ydl
            except AlreadySavedError:
                raise
            except Exception as e:
                err_msg = strip_ansi(e)
                if not half_loaded or not cancel_flags.get(task_id):
                    check_cancelled()
                    unsupported = any(message in err_msg for message in UNSUPPORTED_BY_YTDLP)
                    if unsupported or host_matches(url, 'pinterest.com', 'pin.it'):
                        q.put({"status": f"{prefix}Unsupported by yt-dlp. Downloading via gallery-dl..."})
                        username = tiktok_username(url)
                        return gallery_download(url, target_dir, browser, q.put, custom_name=custom_name,
                                                folder_name=username, again=bool(job.get('again'))), None
                    raise RuntimeError(friendly_download_error(err_msg, url)) from e
            # A second copy was stopped. Only here, with the error gone, does yt-dlp let go of the file it was writing.
            gc.collect()
            if not downloads.needs_parts(url):
                half_loaded.remove()
            raise RuntimeError('Cancelled by user')

        def saved_copies(link):
            return creators.saved_copies(link, {DEFAULT_SAVE_DIR, output_root}, load_history(), quality == 'audio_only')

        def _run_dl_worker():
            failed_count = 0
            failure_messages = []
            login_required = False
            already_saved = 0
            already_files = []  # what a pasted link gave before
            consecutive_failures = 0
            jobs = []
            instagram_pause = None  # Instagram's wish for a pause, in words, once it came
            known_posts = {}
            if skip_downloaded:  # "Try again" only fetches the posts that are still missing.
                known_posts = {site: known_creator_posts(site, output_root) for site in creators.SITES
                               if any(platform_folder(url) == creators.SITES[site] for url in urls)}
            for url in urls:
                if creators.is_downloaded(url, known_posts):
                    already_saved += 1
                    continue
                stories = instagram_stories.is_link(url)
                if not is_collection_url(url) and not stories:
                    copies = [] if again or skip_downloaded else saved_copies(url)
                    already_saved += bool(copies)
                    already_files.extend(copies)
                    if not copies:
                        jobs.append({'url': url, 'again': again})
                    continue
                check_cancelled()
                if instagram_pause and is_instagram_url(url):
                    failed_count += 1
                    continue
                if not stories:
                    q.put({"status": "Listing every post. Large profiles can take a minute..."})
                try:
                    songs = quality == 'audio_only' and wants_playlist(url)
                    place = os.path.join(output_root, playlist_music.MUSIC if songs else platform_folder(url))
                    with turn_at(url, lambda text: q.put({"status": text})):
                        if stories:
                            wait_for_instagram(lambda text: q.put({"status": text}))
                            try:
                                found, saved = instagram_stories.expand(url, place, browser, q.put, selected_urls, str(data.get('story_creator') or '') or None)
                            finally:
                                instagram_was_asked(True)
                        else:
                            found, saved = expand_collection(
                                url, place, browser, q.put, mode=profile_mode, selected_urls=selected_urls,
                                audio_only=quality == 'audio_only', playlist_folder=playlist_folder)
                    found = [{**job, 'place': place, 'of_profile': True} for job in found]
                    if found and found[0].get('playlist'):
                        playlist_music.remember_folder(url, os.path.join(place, found[0]['folder']))
                    elif found and not stories:
                        creators.learn_profile_name(url, found[0].get('creator'))
                    jobs.extend(found)
                    already_saved += saved
                except Exception as e:
                    check_cancelled()
                    login_required = login_required or isinstance(e, LoginRequiredError)
                    if isinstance(e, InstagramPauseError):
                        instagram_pause = str(e)
                    failed_count += 1
                    error_msg = friendly_download_error(strip_ansi(e), url)
                    failure_messages.append(error_msg[:300])
                    q.put({"status": f"Error: {error_msg}"})
            total = len(jobs)
            youtube_blocked = 0  # videos not downloaded because of YouTube's bot check
            saved_paths = []
            posters = []  # who posted each saved file
            last_target_dir = None
            for idx, job in enumerate(jobs, 1):
                url = job['url']
                check_cancelled()
                if youtube_blocked and is_youtube(url):  # Asking on would only make the block last longer.
                    youtube_blocked += 1
                    failed_count += 1
                    continue
                if instagram_pause and is_instagram_url(url):
                    failed_count += 1
                    continue
                if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    failed_count += total - idx + 1
                    failure_messages.insert(0, f"Stopped after {consecutive_failures} failures in a row; "
                                               f"{total - idx + 1} post(s) were not tried. Try again later")
                    break
                consecutive_failures += 1  # reset once this post succeeds
                prefix = f"[{idx}/{total}] " if total > 1 else ""
                q.put({"status": f"{prefix}Starting download..."})
                target_dir = job.get('place') or os.path.join(output_root, platform_folder(url))
                try:
                    os.makedirs(target_dir, exist_ok=True)
                    approve_media_root(target_dir)
                    last_target_dir = target_dir
                    namer = None

                    def say(text, prefix=prefix):
                        q.put({"status": prefix + text})
                    if is_instagram_url(url):
                        def report(message, prefix=prefix):
                            q.put({**message, 'status': f"{prefix}{message['status']}"} if 'status' in message else message)

                        # A post from a profile's list is saved without asking Instagram again.
                        with contextlib.nullcontext() if job.get('post') else turn_at(url, say):
                            if not job.get('post'):
                                wait_for_instagram(say)
                            try:
                                info = gallery_download(url, target_dir, browser, report, custom_name=custom_name,
                                                        download_opts={**common_opts, 'format': format_choice(quality, combined=True)},
                                                        post=job.get('post'), slides=job.get('slides'), creator=job.get('creator'),
                                                        again=bool(job.get('again')), **({'kind_folder': job['kind_folder']} if job.get('kind_folder') else {}))
                            finally:
                                if not job.get('post'):
                                    instagram_was_asked(bool(cookie_patch))
                    else:
                        with turn_at(url, say):
                            if is_youtube(url) and not cookie_patch:  # With a login, ydl_options sets a longer pause.
                                wait_for_youtube(say)
                            try:
                                info, namer = download_with_ytdlp(url, target_dir, prefix, job)
                            finally:
                                if is_youtube(url):
                                    youtube_was_asked()
                        if quality == 'audio_only':
                            for entry in media_entries(info):
                                try:
                                    playlist_music.tag_song(_resolve_final_path(entry, namer), entry, album=job.get('folder'),
                                                            track=job.get('index'), total=job.get('total'))
                                except Exception as e:
                                    print(f"Could not add song details: {e}")

                    steps = processing_options
                    if quality == 'audio_only' and job.get('playlist'):  # A song from a playlist already has its name.
                        steps = {**processing_options, 'identifySong': False}
                    elif job.get('of_profile') or skip_downloaded:  # One lookup after another would make a profile slow.
                        steps = {**processing_options, 'lookUpSong': False}
                    entries = list(media_entries(info))
                    if not entries:
                        raise RuntimeError('Nothing was downloaded from this URL')
                    for entry in entries:
                        check_cancelled()
                        final_path, problems = postprocess_download(entry, url, steps, q.put, prefix, namer)
                        if is_youtube(url) and not (quality == 'audio_only' and job.get('playlist')) and entry.get('subtitles'):
                            with yt_dlp.YoutubeDL(cast(Any, {'quiet': True, 'no_warnings': True, **cookie_patch})) as ydl:
                                own_subtitles.keep(entry, final_path, ydl.urlopen)
                        saved_paths.append(final_path)
                        posters.append(creators.poster(url, entry))
                        failed_count += len(problems)
                        failure_messages.extend(problems)
                    consecutive_failures = 0
                except AlreadySavedError as e:
                    consecutive_failures = 0
                    already_saved += 1
                    already_files.extend(e.files)
                except InstagramPauseError as e:
                    instagram_pause = str(e)
                    failed_count += 1
                    q.put({"status": f"{prefix}{e}"})
                except LoginRequiredError as e:
                    login_required = True
                    failed_count += 1
                    failure_messages.append(f"{prefix}{e}")
                    q.put({"status": f"{prefix}{e}"})
                except Exception as e:
                    failed_count += 1
                    error_msg = friendly_download_error(strip_ansi(e), url)
                    if error_msg == YOUTUBE_BLOCKED:
                        youtube_blocked += 1
                    failure_messages.append(f"{prefix}{error_msg[:300]}")
                    q.put({"status": f"{prefix}Error: {error_msg}"})

            if already_files:
                show_in_library(already_files)
            invalidate_gallery_cache()
            one_poster = bool(posters and posters[0]) and all(profile == posters[0] for profile in posters)
            result = {"done": True, "posted_by": creators.describe(posters[0]) if one_poster else None, "file_path": saved_paths[-1] if saved_paths else None, "output_path": last_target_dir,
                      "saved_count": len(saved_paths), "already_saved": already_saved,
                      "already_path": already_files[0] if already_files else None,
                      "other_format": len(saved_paths) == 1 and not opens_everywhere(saved_paths[0]),
                      "folder": os.path.commonpath([os.path.dirname(path) for path in saved_paths]) if saved_paths else None}
            if failed_count == 0:
                q.put({**result, "status": f"All Downloads Complete! ({already_saved} already in your library)" if already_saved else "All Downloads Complete!"})
            elif instagram_pause:
                missing = f' {failed_count} posts were not downloaded.' if failed_count > 1 else ''
                q.put({**result, "error": instagram_pause + missing, "instagram_pause": instagram_pause})
            elif youtube_blocked == failed_count:
                q.put({**result, "error": YOUTUBE_BLOCKED + (f' {youtube_blocked} videos were not downloaded.' if youtube_blocked > 1 else '')})
            else:
                if youtube_blocked > 1:
                    failure_messages.insert(0, f'{youtube_blocked} YouTube videos were not downloaded')
                summary = '; '.join(failure_messages[:5]) or 'Check the activity log.'
                q.put({**result, "error": f"Finished with {failed_count} failed item(s): {summary}",
                       "login_required": login_required, "tools_may_help": not login_required})

        def run_dl():
            increment_active_job()
            running_links[task_id] = urls
            try:
                with cancellation_scope(lambda: cancel_flags.get(task_id, False)):
                    _run_dl_worker()
            except Exception as exc:
                q.put({'error': str(exc), 'done': True})
            finally:
                cancel_flags.pop(task_id, None)
                running_links.pop(task_id, None)
                decrement_active_job()

        t = threading.Thread(target=run_dl, daemon=True)
        t.start()

        # The worker goes on when the window closes; the exit question or a Stop button ends it.
        while True:
            try:
                msg = q.get(timeout=10)
            except queue.Empty:
                yield ': working\n\n'
                continue
            yield f"data: {json.dumps(msg)}\n\n"
            if msg.get("done") or msg.get("error"):
                break

    return Response(generate(), mimetype='text/event-stream')


# --- The download list ---

def download_messages(data):
    """The messages of one download, for the parts of the app that follow it without a page."""
    with app.app_context():
        answer = start_download(data)
        if isinstance(answer, tuple):
            yield answer[0].get_json()
            return
        for part in answer.response:
            yield json.loads(part[6:]) if part.startswith('data: ') else {}


def _run_listed_download(payload):
    for message in download_messages(payload):
        if message.get('instagram_pause'):
            downloads.stop_waiting(is_instagram_url, message['instagram_pause'])
            creators.put_off('instagram')
        elif str(message.get('error') or '').startswith(YOUTUBE_BLOCKED):
            creators.put_off('youtube')
        yield message


def _update_download_tools(report, stopped):
    """Install the newest download tools and use them at once. A failure is told, and the link is tried anyway."""
    report('Updating the download tools…')
    while (running_links or creator_checks) and not stopped():  # Files that are in use must not change.
        time.sleep(0.5)
    if stopped():
        return
    if not _maintenance_lock.acquire(timeout=300):
        report(_MAINTENANCE_BUSY)
        return
    try:
        result = update_and_reload_tools()
    finally:
        _maintenance_lock.release()
    if not result['ok']:
        report('The update of the download tools failed, so the old version is back. Trying the link anyway…')


def update_and_reload_tools(packages=None):
    watch.wait_until_quiet(60)  # a check of the app's own ends as soon as an update begins
    result = update_download_engines(packages=packages)
    if result.get('ok') and 'yt-dlp' in result.get('updated', {}):
        try:
            reload_yt_dlp()
        except Exception as exc:
            traceback.print_exc()
            result['message'] += f' Restart the app to use the new version ({exc}).'
    return result


# Many phones, editors and AI video sites refuse the newer formats. H.264 with AAC sound opens everywhere.
_COPY_MARK = ' (H.264)'


def opens_everywhere(path):
    """False for a video that is saved in one of the newer formats."""
    try:
        info = export_size.inspect(path)
    except OSError:
        return True
    return info.get('codec', 'h264') == 'h264' and info.get('pixels', 'yuv420p') in {'yuv420p', 'yuvj420p'} and info.get('sound', 'aac') in {'aac', 'mp3'}


def _copy_name(path, url):
    """Name of the H.264 copy. The post's id stays at the end, where the Library and the creators look for it."""
    stem = Path(path).stem
    title, _, post = stem.rpartition('_')
    return f'{title}{_COPY_MARK}_{post}' if title and post and post in url else stem + _COPY_MARK


def make_copy_for_everywhere(entry_id):
    """Save an H.264 copy next to a finished download. The row in the list shows how far it is."""
    entry = next((row for row in downloads.entries() if row['id'] == entry_id), None)
    path = entry and entry['result'].get('file_path')
    if not path or not is_saved_media(path):
        raise media_tools.ChoiceError('This file is no longer where it was saved.', 404)
    if (entry['result'].get('copy') or {}).get('state') == 'running':
        raise media_tools.ChoiceError('This is already being done.', 409)
    task_id = uuid.uuid4().hex
    cancel_flags[task_id] = False
    show = lambda **copy: downloads.note(entry_id, copy={'task': task_id, **copy})
    show(state='running', message='Starting…')

    def work():
        increment_active_job()
        folder = os.path.dirname(path)
        work_dir = tempfile.mkdtemp(prefix='.working-', dir=saved_work.export_dir(DEFAULT_SAVE_DIR, 'tools'))
        try:
            with cancellation_scope(lambda: cancel_flags.get(task_id, False)):
                saved = media_tools.export_file(path, media_tools.Choices(), folder, _copy_name(path, entry['url']), work_dir,
                                                lambda text: show(state='running', message=text))
            save_url_shortcut(saved, entry['url'])
            invalidate_gallery_cache()
            show(state='done', file_path=saved)
        except Exception as exc:
            if not cancel_flags.get(task_id):
                _log_export_error(exc)
            show(state='failed', message='Stopped' if cancel_flags.get(task_id) else str(exc)[:500])
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
            cancel_flags.pop(task_id, None)
            decrement_active_job()
    threading.Thread(target=work, daemon=True).start()


def _nothing_may_start():
    return ai_installer_state["is_installing"] or app_updater_state["is_updating"] or _maintenance_lock.locked()


def _cancel_listed_download(task_id):
    if task_id in cancel_flags:
        cancel_flags[task_id] = True


DOWNLOADS_AT_ONCE = (1, 2, 3, 5)


def downloads_at_once():
    chosen = load_settings(APP_SETTINGS_FILE).get('downloads_at_once')
    return chosen if chosen in DOWNLOADS_AT_ONCE else 3


downloads = download_list.DownloadList(os.path.join(DEFAULT_SAVE_DIR, 'download_list.json'), _run_listed_download,
                                       _cancel_listed_download, _nothing_may_start, _update_download_tools,
                                       downloads_at_once, sites_to_ask)


@app.route('/api/downloads/at_once', methods=['GET', 'POST'])
def choose_downloads_at_once():
    if request.method == 'POST':
        count = (request.get_json(silent=True) or {}).get('count')
        if count not in DOWNLOADS_AT_ONCE:
            return jsonify(error='Choose 1, 2, 3 or 5.'), 400
        save_setting(APP_SETTINGS_FILE, 'downloads_at_once', count)
        downloads.start()
    return jsonify(count=downloads_at_once())


@app.route('/api/downloads', methods=['GET'])
def list_downloads():
    """The rows under "Your downloads". ``after``: the version the page has, so nothing is sent when nothing changed."""
    if request.args.get('after') == str(downloads.version):
        return jsonify(version=downloads.version)
    version, rows = downloads.version, downloads.entries()
    for row in rows:
        poster = row['result'].get('posted_by')
        if poster and not poster.get('saved'):  # they may have been added to Creators since
            row['result']['posted_by'] = creators.describe(poster)
    return jsonify(version=version, entries=rows)


@app.route('/api/downloads', methods=['POST'])
def add_downloads():
    items = (request.get_json(silent=True) or {}).get('items')
    if not isinstance(items, list) or not all(isinstance(item, dict) and isinstance(item.get('payload'), dict) for item in items):
        return jsonify(error='No links were sent.'), 400
    for item in items:
        links = str(item['payload'].get('url') or '').split('\n')
        if not any(link.strip().startswith(('http://', 'https://')) for link in links):
            return jsonify(error='Valid URL(s) required'), 400
    return jsonify(ids=downloads.add(items))


@app.route('/api/downloads/describe', methods=['POST'])
def describe_download():
    data = request.get_json(silent=True) or {}
    downloads.describe(str(data.get('url') or ''), data.get('info'))
    return jsonify(success=True)


@app.route('/api/downloads/stop', methods=['POST'])
def stop_downloads():
    downloads.stop()
    return jsonify(success=True)


@app.route('/api/downloads/clear', methods=['POST'])
def clear_downloads():
    downloads.clear_ended()
    return jsonify(success=True)


@app.route('/api/downloads/<entry_id>/stop', methods=['POST'])
def stop_download(entry_id):
    downloads.stop(entry_id)
    return jsonify(success=True)


@app.route('/api/downloads/<entry_id>/retry', methods=['POST'])
def retry_download(entry_id):
    data = request.get_json(silent=True) or {}
    changes = {name: data[name] for name in ('browser', 'download_again', 'update_tools') if name in data}
    new_id = downloads.retry(entry_id, changes)
    return jsonify(id=new_id) if new_id else (jsonify(error='This download is no longer in the list.'), 404)


@app.route('/api/downloads/<entry_id>/copy', methods=['POST'])
def copy_download(entry_id):
    try:
        make_copy_for_everywhere(entry_id)
    except media_tools.ChoiceError as exc:
        return jsonify(error=str(exc)), exc.status
    return jsonify(success=True)


# --- Download the copied link from the icon by the clock ---

_quick_links: set[str] = set()
_quick_lock = threading.Lock()
_link_for_page: dict[str, Any] = {'link': None, 'until': 0.0}


def fill_in_link(link):
    """Show the Download screen with the link in the box, not started. The page picks it up with its heartbeat."""
    _link_for_page.update(link=link, until=time.time() + 60)
    exit_control.show_window(title=APP_TITLE)


def take_link_for_page():
    link, _link_for_page['link'] = _link_for_page['link'], None
    return link if time.time() < _link_for_page['until'] else None


def leads_to_many(link):
    """Short links and other sites can hide a whole profile or album."""
    if quick_download.is_one_post(link):
        return False
    try:
        options = {'quiet': True, 'no_warnings': True, 'extract_flat': 'in_playlist', 'skip_download': True,
                   'playlistend': quick_download.MANY + 1, 'socket_timeout': 30}
        with yt_dlp.YoutubeDL(cast(Any, options)) as ydl:
            info = ydl.extract_info(link, download=False) or {}
        return is_collection_url(str(info.get('webpage_url') or '')) or quick_download.has_many(info)
    except Exception:
        return False  # the download itself reports what is wrong


def download_copied_link(text):
    kind, link = quick_download.sort_link(text)
    if kind is None:
        exit_control.notify('No link copied', 'Copy one link to a post or video, then try again.')
        return
    if kind == 'collection':
        fill_in_link(link)
        return
    if ai_installer_state["is_installing"] or app_updater_state["is_updating"]:
        exit_control.notify("Can't download yet", 'Wait for the installation or update to finish.')
        return
    with _quick_lock:
        if link in _quick_links or any(link in links for links in list(running_links.values())):
            return
        _quick_links.add(link)
    try:
        exit_control.notify('Download started', urllib.parse.urlsplit(link).hostname)
        if leads_to_many(link):
            fill_in_link(link)
            return
        browser = background_login(link)
        result = {}
        for message in download_messages({'url': link, 'browser': browser, 'processing_options': quick_download.DEFAULT_OPTIONS}):
            result = message or result
        exit_control.notify(*quick_download.result_message(result))
    except Exception as exc:
        exit_control.notify(*quick_download.result_message({'error': friendly_download_error(strip_ansi(exc), link)}))
    finally:
        with _quick_lock:
            _quick_links.discard(link)


# --- Saved creators ---

def known_creator_posts(site, save_path=None):
    roots = {DEFAULT_SAVE_DIR, save_path or DEFAULT_SAVE_DIR}
    return creators.downloaded_posts(site, roots, load_history())


def _creator_error(e, url=''):
    """What went wrong, in words, and the status code for it."""
    if isinstance(e, (creators.CreatorError, CookieError)):
        return {'error': str(e)}, 400
    if isinstance(e, LoginRequiredError):
        return {'error': str(e), 'login_required': True}, 401
    return {'error': friendly_download_error(strip_ansi(e), url)}, 502


def _creator_failure(e, url=''):
    details, code = _creator_error(e, url)
    return jsonify(details), code


@app.route('/api/creators', methods=['GET'])
def list_creators():
    in_list = [link for entry in downloads.entries() if entry['state'] in download_list.ACTIVE for link in entry['url'].split()]
    return jsonify(creators.cards(DEFAULT_SAVE_DIR, load_history(), in_list))


@app.route('/api/creators', methods=['POST'])
def add_creator():
    data = request.get_json(silent=True) or {}
    try:
        return jsonify(creators.save_creator(data.get('url'), data.get('name')))
    except creators.CreatorError as e:
        return _creator_failure(e)


def _known_poster(path):
    if not isinstance(path, str) or not os.path.isfile(path) or not is_safe_path(path):
        raise creators.CreatorError('The file was moved or deleted.')
    return creators.who_posted(path, load_history())


@app.route('/api/creators/of_file', methods=['GET'])
def creator_of_file():
    """Whether the poster of a downloaded file can be saved. This never asks the site."""
    try:
        known = _known_poster(request.args.get('path'))
        if known.get('profile'):
            return jsonify(creators.describe(known['profile']))
    except creators.CreatorError as e:
        return _creator_failure(e)
    return jsonify(saved=known.get('saved', False), look_up=bool(known.get('link')), unknown=bool(known) and not known.get('link'))


@app.route('/api/creators/of_file', methods=['POST'])
def save_creator_of_file():
    """Save who posted a downloaded file. For an older download the site is asked first."""
    data = request.get_json(silent=True) or {}
    link = ''
    try:
        known = _known_poster(data.get('path'))
        profile = known.get('profile')
        if not profile:
            link = known.get('link')
            if not link:
                raise creators.CreatorError("The app can't tell who posted this file.")
            try:
                profile = creators.look_up_poster(data['path'], link, data.get('browser'))
            finally:
                if is_youtube(link):
                    youtube_was_asked()
        described = creators.describe(profile)
        if described['saved']:
            return jsonify(**described, already=True)
        creator = creators.save_creator(profile['url'], profile['name'], known['old_name'])
        return jsonify(**{**described, 'saved': True}, creator=creator)
    except Exception as e:
        return _creator_failure(e, link)


@app.route('/api/creators/<creator_id>', methods=['PATCH', 'DELETE'])
def edit_creator(creator_id):
    try:
        if request.method == 'DELETE':
            creators.remove(creator_id)
            return jsonify(success=True)
        data = request.get_json(silent=True) or {}
        if 'watch' in data:
            return jsonify(creators.set_watch(creator_id, data['watch'] is True))
        return jsonify(creators.set_note(creator_id, data.get('note')))
    except creators.CreatorError as e:
        return _creator_failure(e)


@app.route('/api/creators/<creator_id>/picture', methods=['GET', 'POST'])
def creator_picture(creator_id):
    try:
        creator = creators.get(creator_id)
        if request.method == 'POST':
            return jsonify(creators.fetch_picture(creator_id, (request.get_json(silent=True) or {}).get('browser')))
    except Exception as e:
        return _creator_failure(e)
    path = creators.picture_path(creator['id'])
    return send_file(path, mimetype='image/jpeg') if path.is_file() else ('', 404)


def ask_about(creator, browser, check, say):
    """``check()`` when it is this site's turn and its pause is over."""
    site = creator['site']
    with turn_at(creator['url'], say):
        if site == 'instagram':
            wait_for_instagram(say)
        elif site == 'youtube':
            wait_for_youtube(say)
        try:
            return check()
        finally:
            if site == 'instagram':
                instagram_was_asked(str(browser or 'none') != 'none')
            elif site == 'youtube':
                youtube_was_asked()


def _site_refuses(e, url):
    """True when asking the same site about someone else would fail as well, or make it worse."""
    return isinstance(e, (InstagramPauseError, LoginRequiredError)) or friendly_download_error(strip_ansi(e), url) == YOUTUBE_BLOCKED


# --- Checks of the app's own ---

def _watch_choice():
    choice = load_settings(APP_SETTINGS_FILE).get('creator_checks')
    return choice if choice in creator_watch.HOURS else creator_watch.DEFAULT


def _others_go_first(site):
    """Someone's own click, a download from the same site and an update come before a check of the app's own."""
    return bool(_nothing_may_start() or creator_checks or exit_control.ending
                or any(platform_folder(link) == creators.SITES[site] for links in list(running_links.values()) for link in links))


def _may_ask_about(creator):
    if _others_go_first(creator['site']):
        return False
    try:  # Without internet it waits, instead of telling about an error on every card.
        socket.create_connection((urllib.parse.urlsplit(creator['url']).hostname, 443), timeout=5).close()
    except OSError:
        return False
    return True


def _check_by_itself(creator):
    """Returns how many posts were not known before. A failure is told on the creator's card."""
    browser = load_settings(PREFERENCES_FILE).get('setting_browser')  # the login chosen on the Download screen
    subprocess.begin_job()
    try:
        with cancellation_scope(lambda: _others_go_first(creator['site'])):
            return ask_about(creator, browser, lambda: creators.posts_since(
                creator['id'], known_creator_posts(creator['site']), browser), lambda text: None)
    except Exception as e:
        if str(e) != 'Cancelled by user':
            print(f"Could not check {creator['name']} for new posts: {strip_ansi(e)[:300]}", flush=True)
            details = _creator_error(e, creator['url'])[0]
            with contextlib.suppress(creators.CreatorError):  # removed meanwhile
                creators.note_problem(creator['id'], {'text': details['error'][:300], 'login': details.get('login_required', False)},
                                      whole_site=_site_refuses(e, creator['url']))
        return 0
    finally:
        subprocess.end_job()
        creators_changed()


def _tell_new_posts(found):
    """A message next to the clock, unless the app is on the screen, where the cards show it."""
    if not exit_control.app_windows():
        names = list(found)
        exit_control.notify('New posts', f'New posts from {", ".join(names)}.' if len(names) < 4 else f'New posts from {len(names)} creators.')


_creators_version = 0


def creators_changed():
    global _creators_version
    _creators_version += 1


watch = creator_watch.CreatorWatch(_watch_choice, creators.saved, _may_ask_about, _check_by_itself, _tell_new_posts)


@app.route('/api/creators/checks', methods=['GET', 'POST'])
def creator_check_choice():
    """How often the app looks for new posts by itself."""
    if request.method == 'POST':
        choice = (request.get_json(silent=True) or {}).get('choice')
        if choice not in creator_watch.HOURS:
            return jsonify(error='Choose never, twice, day or week.'), 400
        save_setting(APP_SETTINGS_FILE, 'creator_checks', choice)
    return jsonify(choice=_watch_choice())


@app.route('/api/creators/<creator_id>/check', methods=['POST'])
def check_creator(creator_id):
    """Stream the search for a creator's posts that were never downloaded. Nothing is downloaded here.

    It ends when it is stopped, and also when the page that asked for it is gone.
    """
    data = request.get_json(silent=True) or {}
    task_id = str(data.get('task_id') or uuid.uuid4().hex)
    if task_id in cancel_flags:
        return jsonify(error='This task is already running.'), 409
    try:
        creator = creators.get(creator_id)
    except creators.CreatorError as e:
        return _creator_failure(e)
    messages: queue.Queue = queue.Queue()
    page_gone = threading.Event()

    def stopped():
        return page_gone.is_set() or cancel_flags.get(task_id, False)

    def work():
        creator_checks.add(task_id)
        increment_active_job()
        try:
            with cancellation_scope(stopped):
                found = ask_about(creator, data.get('browser'), lambda: creators.new_posts(
                    creator_id, known_creator_posts(creator['site'], str(data.get('path') or '').strip()), data.get('browser'), messages.put),
                    lambda text: messages.put({'status': text}))
            messages.put({'done': True, **found})
        except Exception as e:
            if str(e) == 'Cancelled by user':
                messages.put({'done': True, 'stopped': True})
            else:
                if _site_refuses(e, creator['url']):
                    creators.put_off(creator['site'])
                messages.put({'done': True, **_creator_error(e, creator['url'])[0]})
        finally:
            cancel_flags.pop(task_id, None)
            creator_checks.discard(task_id)
            decrement_active_job()

    def generate():
        cancel_flags[task_id] = False
        threading.Thread(target=work, daemon=True).start()
        try:
            while True:
                try:
                    message = messages.get(timeout=2)
                except queue.Empty:
                    yield ': working\n\n'  # Fails once the page is gone.
                    continue
                yield f'data: {json.dumps(message)}\n\n'
                if message.get('done'):
                    break
        finally:
            page_gone.set()

    return Response(generate(), mimetype='text/event-stream')


@app.route('/api/creators/<creator_id>/skip', methods=['POST'])
def skip_creator_posts(creator_id):
    urls = (request.get_json(silent=True) or {}).get('urls')
    if not isinstance(urls, list):
        return jsonify(error='No posts were given.'), 400
    try:
        creators.skip_posts(creator_id, urls)
        return jsonify(success=True)
    except creators.CreatorError as e:
        return _creator_failure(e)


UNSUPPORTED_BY_YTDLP = ('Unsupported URL', 'No video formats found', 'Unable to extract data', 'HTTP Error 400',
                        'Video info extraction failed', 'There is no video in this post', "There's no video",
                        'no video', 'empty media response', 'does not contain any video', 'only images')


def strip_ansi(text):
    return re.sub(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])', '', str(text))


def _resolve_final_path(entry, namer=None):
    """Locate the file yt-dlp/gallery-dl produced for one entry."""
    final_path = None
    for item in entry.get('requested_downloads') or []:
        if isinstance(item, dict) and item.get('filepath'):
            final_path = str(item['filepath'])
            break
    if not final_path:
        final_path = entry.get('filepath') or entry.get('_filename')
        if not final_path and namer is not None:
            final_path = namer.prepare_filename(cast(Any, entry))
    if final_path and not os.path.exists(final_path):
        merged = os.path.splitext(final_path)[0] + '.mp4'
        if os.path.exists(merged):
            final_path = merged
    return str(final_path) if final_path else None


def extract_first_frame(video_path, frame_path):
    """Save the first frame as PNG. Returns False (never raises) when ffmpeg cannot decode it."""
    try:
        with hdr.for_command(video_path) as (colours, folder):
            result = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-i", os.path.abspath(video_path), *colours, "-vframes", "1", "-q:v", "2", os.path.abspath(frame_path)],
                                    cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except OSError as exc:
        print(f"First frame extraction could not start: {exc}")
        return False
    return result.returncode == 0 and os.path.isfile(frame_path) and os.path.getsize(frame_path) > 0


def postprocess_download(info, url, processing_options, report, prefix='', namer=None):
    """History, sidecars and the optional AI/encoding steps for one downloaded file.

    Returns ``(final_path, problems)`` where problems are failures of steps the user asked for.
    Raises only when the downloaded file itself cannot be found.
    """
    problems = []
    final_path = _resolve_final_path(info, namer)
    if not final_path or not os.path.isfile(final_path):
        raise RuntimeError('Downloaded media file could not be located')
    media_extension = os.path.splitext(final_path)[1].lower()
    is_video = media_extension in {'.mp4', '.mov', '.mkv', '.webm', '.avi', '.m4v'}
    has_audio_media = is_video or media_extension in {'.mp3', '.m4a', '.wav', '.ogg'}

    # Add to history & save URL shortcut IMMEDIATELY (never skipped!)
    title = info.get('title') or 'Unknown Title'
    uploader = info.get('uploader') or 'Unknown'
    platform = info.get('extractor_key') or 'Other'
    add_history_entry(url, title, uploader, final_path, platform, profile=creators.poster(url, info))
    try:
        creators.remember_download(url, final_path)
    except Exception as e:
        print(f"Could not record the downloaded post: {e}")
    save_url_shortcut(final_path, url)
    invalidate_gallery_cache()

    base, _ = os.path.splitext(final_path)
    frame_path = None
    # Extract first frame (a convenience: failure is a warning, never a failed download)
    if is_video and processing_options.get('extractFrame', True):
        report({"status": f"{prefix}Extracting frame..."})
        frame_path = saved_work.details_path(final_path, "_first_frame.png")
        if not extract_first_frame(final_path, frame_path):
            frame_path = None
            report({"status": f"{prefix}Warning: could not extract the first frame; the video itself was saved."})

    # Audio Recognition & Metadata
    if processing_options.get('identifySong', True) and has_audio_media:
        look_up = processing_options.get('lookUpSong', True)  # The texts of the post are saved either way.
        if look_up:
            report({"status": f"{prefix}Identifying song & metadata..."})
        song_txt_path = saved_work.details_path(final_path, "_song.txt")
        temp_audio = base + "_temp_audio.mp3"

        # Extract 15 seconds of audio
        ffmpeg_audio_cmd = [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-y",
            "-i", final_path,
            "-t", "15",
            "-vn",
            "-acodec", "libmp3lame",
            temp_audio
        ]
        if look_up:
            subprocess.run(ffmpeg_audio_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        shazam_track = None
        shazam_artist = None

        if os.path.exists(temp_audio):
            shazam_res = shazam_file(temp_audio)
            if shazam_res and 'track' in shazam_res:
                shazam_track = shazam_res['track'].get('title')
                shazam_artist = shazam_res['track'].get('subtitle')
            try:
                os.remove(temp_audio)
            except Exception:
                pass

        # Write metadata to files
        yt_track = info.get('track') or info.get('alt_title')
        yt_artist = info.get('artist') or info.get('creator')
        yt_desc = info.get('description', '')

        with open(song_txt_path, "w", encoding="utf-8") as f:
            f.write("--- VIDEO AUDIO INFO ---\n\n")
            if shazam_track:
                f.write(" Shazam Match:\n")
                f.write(f"Song: {shazam_track}\n")
                f.write(f"Artist: {shazam_artist}\n\n")
            elif look_up:
                f.write(" Shazam Match: No match found.\n\n")

            f.write(" Original Upload Metadata (yt-dlp):\n")
            f.write(f"Track: {yt_track or 'Unknown'}\n")
            f.write(f"Artist/Creator: {yt_artist or 'Unknown'}\n")

        if yt_desc:
            caption_txt_path = saved_work.details_path(final_path, "_caption.txt")
            with open(caption_txt_path, "w", encoding="utf-8") as f:
                f.write(yt_desc)

    # Transcribe Video (Whisper) if a transcript or subtitles are requested
    want_transcribe = processing_options.get('transcribeAudio')
    want_burn = processing_options.get('burn_subtitles')
    want_export = processing_options.get('export_subtitles')

    if has_audio_media and (want_transcribe or want_burn or want_export):
        report({"status": f"{prefix}Transcribing speech..."})
        transcript_path = saved_work.details_path(final_path, "_transcript.txt")
        full_audio = base + "_full_audio.mp3"
        try:
            ffmpeg_full_audio = [
                imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-i", final_path,
                "-vn", "-acodec", "libmp3lame", full_audio
            ]
            subprocess.run(ffmpeg_full_audio, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            result: dict[str, Any] = asr.transcribe(full_audio, word_timestamps=False)
            transcript_text = result.get("text", "").strip()
            if want_transcribe and transcript_text:
                with open(transcript_path, "w", encoding="utf-8") as f:
                    f.write(transcript_text)

            if (want_burn or want_export) and final_path.endswith(('.mp4', '.mkv', '.mov')) and result:
                srt_path = base + "_subtitles.srt"
                with open(srt_path, "w", encoding="utf-8") as srt_f:
                    srt_f.write(segments_to_srt(result.get("segments", []), format_srt_timestamp))

                if want_burn:
                    report({"status": f"{prefix}Burning subtitles into video..."})
                    temp_sub = base + "_subbed" + os.path.splitext(final_path)[1]
                    sub_enc = hwaccel.get_video_encoder_args(codec="h264", quality="high")
                    with hdr.for_command(final_path, f"subtitles={ffmpeg_filter_path(srt_path)}") as (picture, folder):
                        ffmpeg_sub = [
                            imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-i", os.path.abspath(final_path),
                            *picture, *sub_enc, "-c:a", "aac", os.path.abspath(temp_sub)
                        ]
                        subprocess.run(ffmpeg_sub, check=True, cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                    if os.path.exists(temp_sub):
                        os.replace(temp_sub, final_path)

                if not want_export and os.path.exists(srt_path):
                    try: os.remove(srt_path)
                    except Exception: pass
        except Exception as e:
            problems.append(f"{prefix}Transcription failed: {e}")
            report({"status": f"{prefix}Transcription failed: {e}"})
        finally:
            try:
                os.remove(full_audio)
            except OSError:
                pass

    # "Works everywhere (H.264)". A file that is H.264 already keeps its picture and sound as they are.
    if processing_options.get('forceH264') and final_path.endswith('.mp4'):
        report({"status": f"{prefix}Making it work everywhere (H.264)..."})
        temp_h264 = base + "_h264_temp.mp4"
        encoding = ["-c", "copy"] if opens_everywhere(final_path) else [
            *hwaccel.get_video_encoder_args(codec="h264", quality="standard"), "-c:a", "aac", "-pix_fmt", "yuv420p"]
        with hdr.for_command(final_path) as (colours, folder):
            ffmpeg_h264_cmd = [
                imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-i", os.path.abspath(final_path),
                *([] if encoding[1] == "copy" else colours), *encoding, "-movflags", "+faststart", os.path.abspath(temp_h264)
            ]
            subprocess.run(ffmpeg_h264_cmd, check=True, cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if os.path.exists(temp_h264) and os.path.getsize(temp_h264) > 0:
            os.replace(temp_h264, final_path)

    # AI Bypass (Clean & Scramble)
    if processing_options.get('aiBypass'):
        report({"status": f"{prefix}Applying AI Bypass (Scramble & Clean)..."})
        from cleaner import clean_video, clean_photo, backup_file

        # Backup first
        backup_file(final_path, DEFAULT_SAVE_DIR)

        ext = final_path.split('.')[-1].lower()
        is_vid = ext in ['mp4', 'mov', 'm4v', 'webm', 'avi', 'mkv']

        if is_vid:
            success, msg = clean_video(final_path, imageio_ffmpeg.get_ffmpeg_exe())
        else:
            success, msg = clean_photo(final_path)

        if not success:
            problems.append(f"{prefix}Metadata cleanup failed: {msg}")
            report({"status": f"{prefix}Metadata cleanup failed: {msg}"})

    return final_path, problems


GALLERY_EXTENSIONS = {'.mp4', '.mov', '.mkv', '.webm', '.avi', '.jpg', '.jpeg', '.png', '.webp', '.gif', '.mp3', '.wav', '.m4a', '.flac'}
GALLERY_SKIP_FOLDERS = saved_work.INTERNAL_FOLDERS


def iter_gallery_files(folder_path, budget, max_depth=GALLERY_MAX_DEPTH):
    """Yield (directory, filename) for media under ``folder_path`` with depth and file-count caps.

    ``budget`` is a one-element list holding the remaining number of files for the whole scan. It goes below zero
    once a file was left out. First frames and caption projects are free: the Library shows few or none of their files.
    """
    free = os.path.basename(folder_path) == saved_work.PROJECTS
    for root, dirs, files in os.walk(folder_path):
        relative = os.path.relpath(root, folder_path)
        depth = 0 if relative == '.' else relative.count(os.sep) + 1
        if depth >= max_depth:
            dirs[:] = []
        else:
            dirs[:] = [name for name in dirs if not name.startswith('.')]
        for file in files:
            if os.path.splitext(file)[1].lower() in GALLERY_EXTENSIONS:
                if not free and not saved_work.is_first_frame(file):
                    if budget[0] <= 0:
                        budget[0] = -1
                        return
                    budget[0] -= 1
                yield root, file


def added_time(stat):
    """When a file came into the library. A download can carry the date of its post as its modified time."""
    return max(stat.st_mtime, getattr(stat, 'st_birthtime', 0))


def caption_project_facts(project_folder):
    """Readable name of the Captions Studio project that owns ``project_folder``, and which of its videos were also put into Exports."""
    try:
        with open(os.path.join(project_folder, 'project.json'), encoding='utf-8') as project_file:
            project = json.load(project_file)
        return os.path.splitext(str(project.get('name') or ''))[0] or None, set(project.get('placed') or ())
    except (OSError, ValueError, AttributeError, TypeError):
        return None, set()


@app.route('/api/gallery', methods=['GET'])
def list_gallery():
    """Every saved file. Those a person took off the list are only in it with ``?removed=1``, marked ``removed``."""
    global _gallery_cache

    def answer(items, full):
        response = jsonify(items if request.args.get('removed') else [item for item in items if not item['removed']])
        if full:
            response.headers['X-Library-Full'] = str(GALLERY_MAX_FILES)
        return response
    if time.time() - _gallery_cache["time"] < GALLERY_CACHE_TTL:
        return answer(_gallery_cache["data"], _gallery_cache.get("full"))

    base_dir = DEFAULT_SAVE_DIR
    known_order = ['YouTube', playlist_music.MUSIC, 'Instagram', 'TikTok', 'Twitter', saved_work.EXPORTS, 'Conversions', 'AI Cleaned', 'Other']

    # Dynamically find all subfolders in Media Grabber
    existing_dirs = []
    if os.path.exists(base_dir):
        existing_dirs = [d for d in os.listdir(base_dir)
                         if os.path.isdir(os.path.join(base_dir, d)) and not d.startswith('.') and d not in GALLERY_SKIP_FOLDERS]

    folders = [f for f in known_order if f in existing_dirs] + [f for f in existing_dirs if f not in known_order]
    if not folders:
        folders = known_order

    media = []
    try:
        history = load_history()
    except Exception as e:
        print(f"Gallery: history unavailable ({e}); continuing without source links")
        history = []
    history_index = build_history_index(history)
    fav_set = load_favorites()
    is_removed = library_files.removed(DEFAULT_SAVE_DIR)
    budget = [GALLERY_MAX_FILES]
    when = _folder_times()
    quote = urllib.parse.quote

    locations = [(folder, os.path.join(base_dir, folder)) for folder in folders]
    locations.extend((os.path.basename(root) or 'Other', root) for root in sorted(_approved_media_roots)
                     if not contained_path(root, base_dir) and not _is_filesystem_root(root))
    for folder, folder_path in locations:
        if not os.path.isdir(folder_path):
            continue
        for root, file in iter_gallery_files(folder_path, budget):
            file_path = os.path.join(root, file)
            try:
                stat = os.stat(file_path)
            except OSError:
                continue
            ext = os.path.splitext(file)[1].lower()
            rel_dir = os.path.relpath(root, folder_path)
            if rel_dir == '.':
                item_path = file
            else:
                item_path = f"{rel_dir}/{file}".replace('\\', '/')

            placed = saved_work.classify(folder, item_path)
            if placed is None:
                continue
            category, place = placed
            title = os.path.splitext(file)[0]
            if folder == saved_work.PROJECTS:
                name, placed_too = caption_project_facts(root)
                if file in placed_too:
                    continue  # shown once, as the file in Exports, and not again when that one is deleted
                title = name or title
            source_url, uploader = resolve_source_url(file_path, history_index, when)
            home = saved_work.creator_home(folder, item_path) if category in ('download', 'frame') else None
            home = os.path.join(folder_path, *home.split('/')) if home else None
            norm_fp = os.path.normpath(file_path).lower()
            post_type, group = saved_work.post_type(item_path) if place in ('Instagram', 'TikTok') else (None, None)
            if place == 'TikTok' and ext in ('.mp3', '.m4a'):
                post_type = group = None  # the song of a photo post is no slide

            media.append({
                "name": file,
                "url": '/api/preview_file?path=' + quote(file_path),
                "folder": folder,
                "category": category,
                "place": place,
                "title": title,
                "post_type": post_type,
                "group": group,
                "path": f"{folder}/{item_path}",
                "full_path": file_path,
                "type": "video" if ext in ['.mp4', '.mov', '.mkv', '.webm', '.avi', '.m4v'] else "audio" if ext in ['.mp3', '.wav', '.m4a', '.flac', '.ogg'] else "image",
                "timestamp": stat.st_mtime,
                "added": added_time(stat),
                "size": stat.st_size,
                "source_url": source_url,
                "uploader": uploader,
                "home": home,
                "liked": norm_fp in fav_set,
                "removed": is_removed(file_path, stat)
            })

    if budget[0] < 0:
        print(f"Gallery scan stopped at {GALLERY_MAX_FILES} files")
    # Downloads live in <site>/<creator>/, so the folder says who it is, whatever the site called them that day.
    people = creators.people_of({(item['place'], item['home']) for item in media if item['home']}, history)
    for item in media:
        if item['home']:
            item['uploader'], item['creator_id'] = people[item['home']]['name'], people[item['home']]['id']
    media = saved_work.without_copies(media)
    media.sort(key=lambda x: x['timestamp'], reverse=True)
    _gallery_cache["time"] = time.time()
    _gallery_cache["data"], _gallery_cache["full"] = media, budget[0] < 0
    return answer(media, budget[0] < 0)

@app.route('/api/media/<path:filename>')
def serve_media(filename):
    base_dir = DEFAULT_SAVE_DIR
    norm = os.path.normpath(filename)
    if os.path.isabs(filename) or os.path.splitdrive(filename)[0] or norm.startswith('..'):
        abort(403)
    full_path = os.path.join(base_dir, norm)
    if not contained_path(full_path, base_dir):
        abort(403)
    if not os.path.exists(full_path) or not os.path.isfile(full_path):
        abort(404)
    return send_from_directory(os.path.dirname(full_path), os.path.basename(full_path))

@app.route('/api/open_folder', methods=['POST'])
def open_folder():
    path = library_files.where_now(DEFAULT_SAVE_DIR, (request.get_json(silent=True) or {}).get('path'))
    if not path:
        path = DEFAULT_SAVE_DIR
        try:
            os.makedirs(path, exist_ok=True)
        except Exception:
            pass
    if not is_safe_path(path) and not moved_from_library(path):
        return jsonify({"error": "Path not found or forbidden"}), 403

    abs_path = os.path.abspath(path)
    missing = not os.path.exists(abs_path)
    if missing:
        # Fall back to parent folder if available
        parent = os.path.dirname(abs_path)
        if os.path.exists(parent):
            abs_path = parent
        else:
            return jsonify({"error": "Path not found"}), 404

    try:
        if sys.platform == 'win32':
            if os.path.isfile(abs_path):
                subprocess.Popen(['explorer', '/select,', abs_path])
            else:
                os.startfile(abs_path)
        elif sys.platform == 'darwin':
            if os.path.isfile(abs_path):
                subprocess.Popen(['open', '-R', abs_path])
            else:
                subprocess.Popen(['open', abs_path])
        else:
            # Linux
            dir_to_open = os.path.dirname(abs_path) if os.path.isfile(abs_path) else abs_path
            subprocess.Popen(['xdg-open', dir_to_open])
        return jsonify({"success": True, "missing": missing})
    except Exception as e:
        print(f"Error opening folder: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/open_file', methods=['POST'])
def open_file():
    path = library_files.where_now(DEFAULT_SAVE_DIR, request.json.get('path')) if request.json else None
    if not path or not (is_safe_path(path) or moved_from_library(path)) or not os.path.isfile(path) or os.path.splitext(path)[1].lower() not in MEDIA_EXTENSIONS:
        return jsonify({"error": "File not found or forbidden"}), 404
    abs_path = os.path.abspath(path)
    try:
        if sys.platform == 'win32':
            os.startfile(abs_path)
        elif sys.platform == 'darwin':
            subprocess.Popen(['open', abs_path])
        else:
            subprocess.Popen(['xdg-open', abs_path])
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/hwaccel', methods=['GET'])
def api_hwaccel():
    try:
        force_cpu = request.args.get('force_cpu', '').lower() in ['1', 'true', 'yes']
        info = hwaccel.detect_best_encoder(force_cpu=force_cpu)
        return jsonify({
            "success": True,
            "encoder": info.get("encoder"),
            "display_name": info.get("display_name"),
            "vendor": info.get("vendor"),
            "type": info.get("type"),
            "hardware_accelerated": info.get("hardware_accelerated", False),
            "codec": info.get("codec")
        })
    except Exception as exc:
        return jsonify({
            "success": False,
            "encoder": "libx264",
            "display_name": "CPU Software Encoder (libx264)",
            "vendor": "Software",
            "type": "cpu",
            "hardware_accelerated": False,
            "error": str(exc)
        })

@app.route('/api/grab_frame', methods=['POST'])
def grab_frame():
    """Save the frame at ``timestamp`` seconds of a library video as a PNG in Exports/Frames."""
    data = request.get_json(silent=True) or {}
    path = data.get('path')
    if not isinstance(path, str) or not os.path.isfile(path) or not is_safe_path(path):
        return jsonify({"error": "File not found or forbidden"}), 404
    try:
        timestamp = float(data.get('timestamp') or 0)
    except (TypeError, ValueError):
        timestamp = -1
    if not math.isfinite(timestamp) or timestamp < 0:
        return jsonify({"error": "Choose a valid time in the video."}), 400
    with tempfile.TemporaryDirectory(prefix='.frame-', dir=DEFAULT_SAVE_DIR) as working:
        still = os.path.join(working, 'frame.png')
        with hdr.for_command(path) as (colours, folder):
            result = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-y', '-ss', f'{timestamp:.3f}', '-i', os.path.abspath(path),
                                     *colours, '-frames:v', '1', os.path.abspath(still)], cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if result.returncode or not os.path.isfile(still):
            return jsonify({"error": "The frame could not be saved."}), 500
        target = saved_work.move_into(still, saved_work.export_dir(DEFAULT_SAVE_DIR, 'frames'),
                                      saved_work.readable_stem(os.path.basename(path)), '.png')
    record_export(target, 'frames')
    return jsonify({"path": target})


@app.route('/api/preview_file')
def preview_file():
    # send_file is imported at the top of the file
    path = request.args.get('path')
    if not path or not os.path.isfile(path) or os.path.splitext(path)[1].lower() not in MEDIA_EXTENSIONS or not (is_safe_path(path) or os.path.realpath(path) in _approved_preview_files):
        return "Not found or forbidden", 403
    return send_file(path)


def keep_going(work, finish=lambda: None):
    """Stream ``work`` but run it on its own thread, so it also finishes when the window closes."""
    messages = queue.Queue()

    def run():
        try:
            for message in work:
                messages.put(message)
        except Exception as exc:
            print(f'Work stopped: {exc}', flush=True)
        finally:
            finish()
            messages.put(None)

    threading.Thread(target=run, daemon=True).start()
    return iter(messages.get, None)


def tracked_cleaner(targets, output_dir, **options):
    from cleaner import run_batch_cleaner
    increment_active_job()
    try:
        yield from run_batch_cleaner(targets, output_dir, on_saved=lambda path: record_export(path, 'cleaned'),
                                     skip_dirs=[os.path.join(DEFAULT_SAVE_DIR, 'AI Cleaned'),
                                                os.path.join(DEFAULT_SAVE_DIR, saved_work.EXPORTS, saved_work.ORIGINALS)], **options)
    finally:
        invalidate_gallery_cache()
        decrement_active_job()

@app.route('/api/batch_clean', methods=['POST'])
def batch_clean():
    data = request.json
    target_dirs = data.get('target_dirs', [])
    inject_exif = data.get('inject_exif', False)
    privacy_only = data.get('privacy_only') is True

    output_dir = saved_work.export_dir(DEFAULT_SAVE_DIR, 'cleaned')

    try:
        from cleaner import run_batch_cleaner
        return Response(keep_going(tracked_cleaner(target_dirs, output_dir, is_upload=False, inject_exif=inject_exif, privacy_only=privacy_only)), mimetype='text/event-stream')
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/batch_clean_upload', methods=['POST'])
def batch_clean_upload():
    if 'files' not in request.files:
        return jsonify({"error": "No files uploaded"}), 400

    files = request.files.getlist('files')
    if not files or not files[0].filename:
        return jsonify({"error": "No selected files"}), 400

    inject_exif = request.form.get('inject_exif', 'false').lower() == 'true'
    privacy_only = request.form.get('privacy_only', 'false').lower() == 'true'

    output_dir = saved_work.export_dir(DEFAULT_SAVE_DIR, 'cleaned')
    # Uploaded copies still hold their private metadata, so they never sit beside the cleaned files.
    upload_folder = tempfile.mkdtemp(prefix='.uploads-', dir=DEFAULT_SAVE_DIR)

    def discard_uploads():
        shutil.rmtree(upload_folder, ignore_errors=True)

    try:
        uploaded_paths = []
        for number, file in enumerate(files):
            if file and file.filename:
                # One folder per file keeps the original name without collisions.
                file_folder = os.path.join(upload_folder, str(number))
                os.makedirs(file_folder)
                file_path = os.path.join(file_folder, safe_media_name(file.filename))
                file.save(file_path)
                uploaded_paths.append(file_path)
        return Response(keep_going(tracked_cleaner(uploaded_paths, output_dir, is_upload=True, inject_exif=inject_exif, privacy_only=privacy_only),
                                   discard_uploads), mimetype='text/event-stream')
    except Exception as e:
        discard_uploads()
        return jsonify({"error": str(e)}), 500

@app.route('/api/history', methods=['GET'])
def get_history():
    """Everything saved, newest first; ``exists`` is False when the file was moved or deleted since."""
    return jsonify([{**item, 'kind': item.get('kind') or 'download',
                     'exists': bool(item.get('file_path')) and os.path.exists(item['file_path'])}
                    for item in load_history()])

@app.route('/api/history', methods=['DELETE'])
def clear_history():
    save_history([])
    return jsonify({"success": True})

@app.route('/api/history/<history_id>', methods=['DELETE'])
def delete_history_item(history_id):
    h = load_history()
    h = [item for item in h if item.get('id') != history_id]
    save_history(h)
    return jsonify({"success": True})

def library_paths():
    """The files a request of the Library names, as ``(allowed, refused)``. A file that is gone is still allowed."""
    paths = (request.get_json(silent=True) or {}).get('paths')
    if not isinstance(paths, list):
        return [], []
    paths = list(dict.fromkeys(path for path in paths if isinstance(path, str) and path))
    allowed = [path for path in paths if is_safe_path(path) and not os.path.isdir(path)
               and os.path.splitext(path)[1].lower() in MEDIA_EXTENSIONS]
    return allowed, [path for path in paths if path not in allowed]


@app.route('/api/gallery/delete', methods=['POST'])
def delete_gallery_items():
    """Move files to the Recycle Bin. Files that can't go stay, and ``stayed`` says why; the others go."""
    paths, refused = library_paths()
    if not paths:
        return jsonify({"error": "File not found or forbidden"}), 403
    try:
        creators.remember_files(paths)  # so that a check of a creator does not offer these posts as new
    except Exception as e:
        print(f"Could not record the deleted posts: {e}")
    try:
        liked = load_favorites()
        stayed = library_files.recycle(paths, keep=lambda path: os.path.normpath(path).lower() in liked)
    except Exception as e:
        return jsonify({'error': f'Could not move file to the recycle bin. File preserved: {e}'}), 500

    gone = [path for path in paths if path not in stayed]
    library_files.put_back(DEFAULT_SAVE_DIR, [file for path in gone for file in (path, *saved_work.helper_candidates(path, library_files.FIRST_FRAME))])
    fav_set = load_favorites()
    left = fav_set - {os.path.normpath(path).lower() for path in gone}
    if left != fav_set:
        save_favorites(left)

    invalidate_gallery_cache()
    return jsonify({"gone": gone, "stayed": [{"path": path, "error": why} for path, why in stayed.items()]
                    + [{"path": path, "error": "File not found or forbidden"} for path in refused]})


@app.route('/api/gallery/remove', methods=['POST'])
def remove_gallery_items():
    """Take files off the Library's list, or with ``back`` put them on it again. The files stay where they are."""
    paths, _ = library_paths()
    if not paths:
        return jsonify({"error": "File not found or forbidden"}), 403
    change = library_files.put_back if request.get_json().get('back') is True else library_files.take_off
    change(DEFAULT_SAVE_DIR, [file for path in paths for file in with_first_frame(path)])
    invalidate_gallery_cache()
    return jsonify({"success": True})

def moved_from_library(path):
    """Whether History has this file outside the app's folders because it was moved there in the Library."""
    norm = os.path.normcase(os.path.normpath(path))
    return any(entry.get('moved') and os.path.normcase(os.path.normpath(str(entry.get('file_path') or ''))) == norm for entry in load_history())


def library_place(folder):
    """``(may be used, shown in the Library)`` for a folder that files are to be moved to."""
    if contained_path(folder, DEFAULT_SAVE_DIR):
        parts = Path(os.path.relpath(os.path.realpath(folder), os.path.realpath(DEFAULT_SAVE_DIR))).parts
        if not parts:
            return False, False
        if parts[0] in GALLERY_SKIP_FOLDERS or parts[0] == saved_work.PROJECTS or saved_work.DETAILS in parts or any(part.startswith('.') for part in parts):
            return False, False
        return len(parts) <= GALLERY_MAX_DEPTH, True
    root = next((root for root in _approved_media_roots if contained_path(folder, root)), None)
    if root:
        parts = Path(os.path.relpath(os.path.realpath(folder), os.path.realpath(root))).parts
        return len(parts) < GALLERY_MAX_DEPTH and saved_work.DETAILS not in parts, True
    return True, False


def home_of(path):
    """The creator's folder a file or folder is in, or None."""
    for root in (DEFAULT_SAVE_DIR, *_approved_media_roots):
        if contained_path(path, root):
            relative = os.path.relpath(path, root).replace('\\', '/')
            folder = os.path.basename(root)
            if root == DEFAULT_SAVE_DIR:
                folder, _, relative = relative.partition('/')
                root = os.path.join(root, folder)
            placed = saved_work.classify(folder, relative) if relative else None
            home = saved_work.creator_home(folder, relative) if placed and placed[0] in ('download', 'frame') else None
            return os.path.join(root, *home.split('/')) if home else None
    return None


def moving_to(path, folder, to_creator):
    """Where in ``folder`` a file goes: with a creator it is sorted as before, and the slides of a carousel stay together."""
    home, inside = home_of(path), []
    if home:
        inside = list(Path(os.path.relpath(os.path.dirname(path), home)).parts)
    if not to_creator:
        inside = inside[1:2] if len(inside) > 1 and inside[0] == 'Carousels' else []
    elif saved_work.DETAILS in inside:
        inside = [saved_work.DETAILS]
    return os.path.join(folder, *inside)


@app.route('/api/gallery/move', methods=['POST'])
def move_gallery_items():
    """Move files to another folder. Likes, History and the app's own notes go with them."""
    paths, refused = library_paths()
    folder = request.get_json(silent=True).get('folder') if paths else None
    if not paths or not isinstance(folder, str) or not os.path.isabs(folder) or not os.path.isdir(folder):
        return jsonify({"error": "The folder was not found."}), 404
    folder = os.path.normpath(folder)
    usable, shown = library_place(folder)
    if not usable:
        return jsonify({"error": "The app needs this folder for itself. Choose another one."}), 400
    try:
        creators.remember_files(paths)  # so that a check of a creator does not offer these posts as new
    except Exception as e:
        print(f"Could not record the moved posts: {e}")
    to_creator = home_of(os.path.join(folder, 'x.jpg')) == folder
    moved, stayed = library_files.move([(path, moving_to(path, folder, to_creator)) for path in paths], DEFAULT_SAVE_DIR)
    if moved:
        library_files.remember_moves(DEFAULT_SAVE_DIR, moved)
        library_files.forget_places(DEFAULT_SAVE_DIR, moved.values())
        places = {os.path.normcase(os.path.normpath(old)): new for old, new in moved.items()}
        with history_lock:
            rows = load_history()
            for row in rows:
                new = places.get(os.path.normcase(os.path.normpath(str(row.get('file_path') or ''))))
                if new:
                    row.update(file_path=new, moved=True)
            save_history(rows)
        with favorites_lock:
            liked = {os.path.normpath(old).lower(): os.path.normpath(new).lower() for old, new in moved.items()}
            save_favorites({liked.get(path, path) for path in load_favorites()})
    invalidate_gallery_cache()
    return jsonify({"moved": [path for path in paths if path in moved], "shown": shown,
                    "stayed": [{"path": path, "error": why} for path, why in stayed.items()]
                    + [{"path": path, "error": "File not found or forbidden"} for path in refused]})


@app.route('/api/folders', methods=['GET', 'POST'])
def choose_folder():
    """The folders in ``path``, for choosing one in the page. POST makes the folder ``name`` in it first."""
    data = (request.get_json(silent=True) or {}) if request.method == 'POST' else request.args
    path = str(data.get('path') or DEFAULT_SAVE_DIR)
    if not os.path.isabs(path) or not os.path.isdir(path):
        return jsonify({"error": "The folder was not found."}), 404
    path = os.path.normpath(path)
    try:
        if request.method == 'POST':
            if not str(data.get('name') or '').strip():
                return jsonify({"error": "Write a name for the folder."}), 400
            path = os.path.join(path, playlist_music.folder_name(data['name'], 'New folder'))
            os.makedirs(path, exist_ok=True)
        names = library_files.folders_in(path)
    except OSError as e:
        print(f"Could not open {path}: {e}")
        return jsonify({"error": "Windows did not allow the app to use this folder."}), 403
    if path == os.path.normpath(DEFAULT_SAVE_DIR):
        names = [name for name in names if name not in GALLERY_SKIP_FOLDERS and name != saved_work.PROJECTS]
    usable, shown = library_place(path)
    parent = os.path.dirname(path)
    return jsonify({"path": path, "parent": parent if parent != path else None, "usable": usable, "shown": shown,
                    "folders": [{"name": name, "path": os.path.join(path, name)} for name in names],
                    "places": [{"name": "Media Grabber", "path": os.path.normpath(DEFAULT_SAVE_DIR)}, *library_files.usual_folders()]})


@app.route('/api/gallery/like', methods=['POST'])
def toggle_gallery_like():
    data = request.json or {}
    path = data.get('path')
    if not path or not os.path.exists(path) or not is_safe_path(path):
        return jsonify({"error": "File not found or forbidden"}), 400

    norm = os.path.normpath(path).lower()
    fav_set = load_favorites()

    explicit_liked = data.get('liked')
    if explicit_liked is not None:
        want_liked = bool(explicit_liked)
    else:
        want_liked = norm not in fav_set

    if want_liked:
        fav_set.add(norm)
    else:
        fav_set.discard(norm)

    save_favorites(fav_set)

    # Invalidate or sync memory cache
    global _gallery_cache
    if _gallery_cache.get("data"):
        for item in _gallery_cache["data"]:
            if os.path.normpath(item.get("full_path", "")).lower() == norm:
                item["liked"] = want_liked

    return jsonify({"success": True, "path": path, "liked": want_liked, "total_liked": len(fav_set)})

@app.route('/api/gallery/set_url', methods=['POST'])
def set_gallery_url():
    data = request.json or {}
    path = data.get('path')
    url = data.get('url', '').strip()
    if not path or not os.path.exists(path) or not is_safe_path(path):
        return jsonify({"error": "Invalid or unsafe path"}), 400
    if not url:
        return jsonify({"error": "No URL provided"}), 400

    save_url_shortcut(path, url)
    global _gallery_cache
    _gallery_cache["time"] = 0
    return jsonify({"success": True, "url": url})

@app.route('/api/logs', methods=['GET'])
def get_logs():
    with log_capture.lock:
        return jsonify(list(log_capture.logs))

@app.route('/api/logs/stream')
def stream_logs():
    def event_generator():
        q = queue.Queue(maxsize=200)
        with log_capture.lock:
            recent = list(log_capture.logs)[-80:]
            log_capture.subscribers.append(q)
        try:
            for item in recent:
                yield f"data: {json.dumps(item)}\n\n"
            while True:
                try:
                    item = q.get(timeout=10)
                except queue.Empty:
                    yield ': keepalive\n\n'
                    continue
                yield f"data: {json.dumps(item)}\n\n"
        except GeneratorExit:
            with log_capture.lock:
                if q in log_capture.subscribers:
                    log_capture.subscribers.remove(q)

    return Response(event_generator(), mimetype='text/event-stream', headers={
        'Cache-Control': 'no-cache',
        'X-Accel-Buffering': 'no'
    })

# AI Status and Installer State
ai_installer_state: dict[str, Any] = {
    "is_installing": False,
    "progress": 0,
    "status": "idle",
    "error": None,
    "pack": None,
    "log": []
}

# One maintenance job (AI pack install or app update) at a time; double clicks get a 409.
_maintenance_lock = threading.Lock()
_MAINTENANCE_BUSY = 'Another installation or update is already running. Wait for it to finish.'


def _run_maintenance(worker, *args):
    try:
        worker(*args)
    finally:
        _maintenance_lock.release()


def get_ai_status():
    # find_spec only: AI libraries are never imported into the server process.
    from assets.ai_setup import installed_features
    st = installed_features()
    st['all_installed'] = all(st.values())
    return st


def _run_pip(cmd):
    """Stream one pip command into the installer log; returns its exit code."""
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    process = subprocess.Popen(
        cmd,
        cwd=app.root_path,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        creationflags=flags
    )
    if process.stdout:
        for line in iter(process.stdout.readline, ''):
            line_clean = line.strip()
            if line_clean:
                ai_installer_state["log"].append(line_clean)
                if len(ai_installer_state["log"]) > 40:
                    ai_installer_state["log"].pop(0)
                if "Downloading" in line_clean:
                    ai_installer_state["progress"] = min(85, ai_installer_state["progress"] + 2)
                    ai_installer_state["status"] = f"Downloading AI packages: {line_clean[:55]}..."
                elif "Installing collected packages" in line_clean:
                    ai_installer_state["progress"] = max(ai_installer_state["progress"], 90)
                    ai_installer_state["status"] = "Unpacking and configuring AI packages..."
                elif "Successfully installed" in line_clean:
                    ai_installer_state["progress"] = max(ai_installer_state["progress"], 95)
        process.stdout.close()
    return process.wait()


def run_ai_install_worker(pack=None):
    global ai_installer_state
    from assets import ai_setup
    ai_installer_state["is_installing"] = True
    ai_installer_state["status"] = "Installing AI Engine pack..."
    ai_installer_state["progress"] = 10
    ai_installer_state["error"] = None
    ai_installer_state["log"] = ["Starting AI Engine installation via pip..."]

    try:
        pack = pack or ai_setup.recommended_pack(app.root_path)[0]
        commands = ai_setup.install_commands(sys.executable, app.root_path, pack)
        missing = [cmd[-1] for cmd in commands if not os.path.exists(os.path.join(app.root_path, cmd[-1]))]
        if missing:
            raise FileNotFoundError(f"{', '.join(missing)} not found. Reinstall the app with the release installer.")
        ai_installer_state["pack"] = pack
        ai_installer_state["log"].append(f"Selected pack: {pack}")
        ai_installer_state['status'] = 'Preparing AI installation tools...'
        ai_setup.prepare_build_tools(sys.executable, app.root_path)
        code = 0
        for cmd in commands:
            code = _run_pip(cmd)
            if code:
                break

        if code == 0:
            ai_installer_state["status"] = "Verifying AI libraries..."
            ai_installer_state["progress"] = 99
            ai_setup.verify_runtime(sys.executable, app.root_path, pack)
            ai_installer_state["is_installing"] = False
            ai_installer_state["status"] = "complete"
            ai_installer_state["progress"] = 100
            ai_installer_state["log"].append("AI Engine Pack verified. Restart the app before using AI features; model files are downloaded separately.")
        else:
            ai_installer_state["is_installing"] = False
            ai_installer_state["status"] = "failed"
            ai_installer_state["error"] = f"Installation exited with code {code}"
            ai_installer_state["log"].append(f"Installation failed with code {code}")
    except Exception as e:
        ai_installer_state["is_installing"] = False
        ai_installer_state["status"] = "failed"
        ai_installer_state["error"] = str(e)
        ai_installer_state["log"].append(f"Error: {str(e)}")

@app.route('/api/ai_status', methods=['GET'])
def api_ai_status():
    st = get_ai_status()
    return jsonify({
        **st,
        "is_installing": ai_installer_state["is_installing"],
        "install_status": ai_installer_state["status"],
        "install_progress": ai_installer_state["progress"],
        "install_error": ai_installer_state["error"],
        "install_pack": ai_installer_state.get("pack"),
        "install_log": ai_installer_state["log"][-8:]
    })

@app.route('/api/install_ai/notice', methods=['GET'])
def api_install_ai_notice():
    """Itemized download notice (packages, sizes, licenses, chosen pack and why) shown before install."""
    from assets.ai_setup import notice
    try:
        return jsonify(notice(app.root_path, request.args.get('pack') or None))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400

@app.route('/api/install_ai/update', methods=['GET'])
def api_newer_ai_pack():
    """The size of an update of the installed AI pack; ``null`` when it is up to date, or being installed now."""
    from assets.ai_setup import newer_pack
    return jsonify(update=None if ai_installer_state['is_installing'] else newer_pack(app.root_path))

_PACK_UPDATE_SETTING, _PACK_UPDATE_MINUTES = 'pack_update_after_restart', 10


@app.route('/api/install_ai/resume', methods=['GET'])
def api_resume_ai_update():
    """The pack whose update waits for this restart. The page cannot remember it: the app's own window ends with the app."""
    waiting = load_settings(APP_SETTINGS_FILE).get(_PACK_UPDATE_SETTING)
    fresh = isinstance(waiting, dict) and 0 <= time.time() - float(waiting.get('at') or 0) < _PACK_UPDATE_MINUTES * 60
    return jsonify(pack=waiting.get('pack') if fresh else None)


@app.route('/api/install_ai', methods=['POST'])
def api_install_ai():
    global ai_installer_state
    from assets.ai_setup import detect_gpu, load_packs, old_driver
    data = request.get_json(silent=True) or {}
    if data.get('accept') is not True:
        return jsonify({"error": "Review the download notice (GET /api/install_ai/notice) and accept it first.",
                        "requires_accept": True}), 400
    pack = data.get('pack') or None
    if pack is not None and pack not in load_packs(app.root_path)['packs']:
        return jsonify({"error": f"Unknown AI pack: {pack}"}), 400
    if data.get('update') is True and load_settings(APP_SETTINGS_FILE).get(_PACK_UPDATE_SETTING):
        save_setting(APP_SETTINGS_FILE, _PACK_UPDATE_SETTING, None)  # it is tried once, not after every restart
    blocked = old_driver(detect_gpu()) if pack == 'gpu' else None
    if blocked:
        return jsonify({"error": blocked}), 409
    if data.get('update') is True and any(name in sys.modules for name in ('torch', 'onnxruntime', 'llama_cpp', 'numba')):
        # Windows does not let go of their files before the app ends. The page restarts it and asks again.
        return jsonify({"error": "The AI pack is in use. Restart the app, then do this first.", "restart": True}), 409
    if is_busy():
        return jsonify({"error": "Finish active jobs before installing AI packages."}), 409
    if not _maintenance_lock.acquire(blocking=False):
        return jsonify({"error": _MAINTENANCE_BUSY}), 409
    ai_installer_state["is_installing"] = True

    t = threading.Thread(target=_run_maintenance, args=(run_ai_install_worker, pack), daemon=True)
    t.start()
    return jsonify({"status": "started", "pack": pack})

@app.route('/api/heartbeat', methods=['GET', 'POST'])
def heartbeat():
    global _last_heartbeat, _has_received_heartbeat
    _last_heartbeat = time.time()
    _has_received_heartbeat = True
    answer = {"status": "alive", "busy": is_busy()}
    page = request.get_json(silent=True)
    if isinstance(page, dict) and page.get('id'):
        number = page['n'] if isinstance(page.get('n'), int) else 0
        register = exit_control.pages.leave if page.get('leaving') else exit_control.pages.beat
        register(str(page['id'])[:64], number, tab=page.get('tab') is True, place=page.get('place'))
        if page.get('page') == 'home' and not page.get('leaving'):
            answer['link'] = take_link_for_page()
            answer['creators'] = _creators_version
    return jsonify(answer)

@app.route('/api/close_choice', methods=['GET', 'POST'])
def close_choice():
    """What closing the window does, and what is running now."""
    if request.method == 'POST':
        choice = (request.get_json(silent=True) or {}).get('choice')
        if choice not in CHOICES:
            return jsonify(error='Choose ask, keep or exit.'), 400
        save_choice(APP_SETTINGS_FILE, choice)
    return jsonify(choice=load_choice(APP_SETTINGS_FILE), available=exit_control.tray is not None, work=running_work(),
                   waiting=downloads.unfinished(),
                   browser=exit_control.tray is not None and exit_control.own is None, window_failed=window_failed)

@app.route('/api/language', methods=['POST'])
def choose_language():
    code = (request.get_json(silent=True) or {}).get('language')
    if code not in languages.available():
        return jsonify(error='The app does not have this language.'), 400
    save_setting(APP_SETTINGS_FILE, 'language', code)
    languages.use(code)
    return jsonify(language=code)

def _watchdog_loop():
    if not ENABLE_WATCHDOG:
        return
    time.sleep(120)  # Initial grace period for desktop window launch
    while True:
        time.sleep(15)
        if _has_received_heartbeat:
            elapsed = time.time() - _last_heartbeat
            if elapsed > HEARTBEAT_TIMEOUT:
                if not is_busy():
                    print(f"[Watchdog] No client heartbeat for {int(elapsed)}s (timeout={int(HEARTBEAT_TIMEOUT)}s). Shutting down cleanly...", flush=True)
                    exit_control.remove_icon()
                    os._exit(0)

if ENABLE_WATCHDOG:
    threading.Thread(target=_watchdog_loop, daemon=True).start()

@app.route('/api/shutdown', methods=['POST'])
def shutdown_app():
    work = running_work()
    if work and (request.get_json(silent=True) or {}).get('stop_work') is not True:
        return jsonify(error=f'Still running: {", ".join(work)}.', work=work), 409
    def do_shutdown():
        time.sleep(0.5)
        exit_control.exit()
    threading.Thread(target=do_shutdown, daemon=True).start()
    return jsonify({"status": "App shutting down..."})

@app.route('/api/exit_answer', methods=['POST'])
def exit_answer():
    """Answer to the exit question that the app's own window shows in the page."""
    data = request.get_json(silent=True) or {}
    known = exit_control.answered(data.get('id'), data.get('choice'), data.get('remember') is True)
    return jsonify(ok=known), 200 if known else 409

@app.route('/api/preferences', methods=['POST'])
def keep_preferences():
    try:
        return jsonify(saved=len(save_preferences(PREFERENCES_FILE, request.get_json(silent=True))))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400

@app.route('/api/open_window', methods=['POST'])
def open_window():
    """For the shortcut, which has no session: it can only bring the app window forward or open it."""
    exit_control.show_window()
    return jsonify(status='ok')

@app.route('/api/health_check', methods=['GET'])
def health_check():
    if exit_control.ending:
        return jsonify(status='closing'), 503  # the shortcut then starts a fresh copy
    needs_restart = False
    try:
        root = Path(__file__).resolve().parent
        paths = [*root.glob('*.py'), *root.glob('assets/*.py'), *root.glob('templates/*.html'),
                 *root.glob('static/*.js'), *root.glob('static/*.css')]
        needs_restart = any(os.path.getmtime(path) > SERVER_START_TIME + 2 for path in paths)
    except Exception:
        pass

    return jsonify({
        "status": "ok",
        "version": APP_VERSION,
        "started_at": int(SERVER_START_TIME),
        "needs_restart": needs_restart
    })

@app.route('/api/restart', methods=['POST'])
def restart_server():
    if is_busy():
        return jsonify(error='Work is still running. Wait for it to finish before restarting.'), 409
    pack = (request.get_json(silent=True) or {}).get('update_pack')
    if pack is not None:
        from assets.ai_setup import PACK_NAMES
        if pack not in PACK_NAMES:
            return jsonify(error=f'Unknown AI pack: {pack}'), 400
    save_setting(APP_SETTINGS_FILE, _PACK_UPDATE_SETTING, {'pack': pack, 'at': time.time()} if pack else None)
    def restart_task():
        time.sleep(0.5)
        print("Restarting server from UI...", flush=True)
        try:
            script_path = os.path.abspath(__file__)
            python_exe = sys.executable
            extra_args = ["--no-browser"] if "--no-browser" in sys.argv else []
            if exit_control.own and exit_control.own.visible():
                # The window ends with this process, so the new one opens it again on the same screen.
                extra_args = [f"--open={exit_control.pages.place}"]

            helper_cmd = (
                "import time, subprocess\n"
                "time.sleep(1.2)\n"
                f"subprocess.Popen([{repr(python_exe)}, {repr(script_path)}] + {repr(extra_args)}, cwd={repr(os.path.dirname(script_path))})\n"
            )

            if os.name == 'nt':
                subprocess.Popen(
                    [python_exe, "-c", helper_cmd],
                    cwd=os.path.dirname(script_path),
                    # A hidden console, which the new app takes over. Without any console Windows would open a terminal for it.
                    creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
                )
            else:
                subprocess.Popen(
                    [python_exe, "-c", helper_cmd],
                    cwd=os.path.dirname(script_path),
                    start_new_session=True
                )
        except Exception as e:
            print(f"Failed to schedule server restart: {e}", flush=True)
        finally:
            time.sleep(0.2)
            if exit_control.own:
                exit_control.own.close()
            exit_control.remove_icon()
            os._exit(0)
    threading.Thread(target=restart_task, daemon=True).start()
    return jsonify({"status": "Server restarting..."})

# ====================================================================
# In-App GitHub OTA Auto-Updater Engine
# ====================================================================

GITHUB_REPO = "NextGenInfluencer/media-grabber"
# The repository had another name before. An address with the old one is accepted too.
UPDATE_REPOS = (GITHUB_REPO, "NextGenInfluencer/ai-influencer-media-grabber")
_update_check_cache: dict[str, Any] = {"time": 0.0, "data": None}

app_updater_state: dict[str, Any] = {
    "is_checking": False,
    "has_update": False,
    "current_version": APP_VERSION,
    "latest_version": APP_VERSION,
    "release_title": "",
    "release_notes": "",
    "published_at": "",
    "zipball_url": "",
    "html_url": "",
    "is_updating": False,
    "needs_installer": False,
    "progress": 0,
    "status": "idle",
    "error": None,
    "log": []
}

def parse_semver(v_str: str) -> tuple:
    """Extract (major, minor, patch, ...) integer tuple from a version string."""
    clean = re.sub(r'^[vV]', '', v_str.strip())
    parts = []
    for piece in clean.split('.'):
        match = re.match(r'^\d+', piece)
        if match:
            parts.append(int(match.group(0)))
        else:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)

def fetch_latest_release(force=False) -> dict[str, Any]:
    global _update_check_cache, app_updater_state
    now = time.time()
    if not force and _update_check_cache["data"] and (now - _update_check_cache["time"] < 300):
        return _update_check_cache["data"]

    app_updater_state["is_checking"] = True
    try:
        import requests
        url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
        headers = {"User-Agent": "Media-Grabber-Updater"}
        resp = requests.get(url, headers=headers, timeout=6)
        if resp.status_code == 200:
            rel = resp.json()
            tag = rel.get("tag_name", "")
            title = rel.get("name") or tag
            body = rel.get("body", "")
            zip_url = rel.get("zipball_url") or f"https://api.github.com/repos/{GITHUB_REPO}/zipball/{tag}"
            html_url = rel.get("html_url", f"https://github.com/{GITHUB_REPO}/releases")
            pub_at = rel.get("published_at", "")

            curr_v = parse_semver(APP_VERSION)
            latest_v = parse_semver(tag)
            has_update = latest_v > curr_v

            # Only an address of this project's own releases is offered as a download.
            installer = next((str(asset.get('browser_download_url') or '') for asset in rel.get('assets') or [] if isinstance(asset, dict)
                              and str(asset.get('name') or '').endswith('-Setup.exe')), '')
            if not installer.startswith(tuple(f'https://github.com/{repo}/releases/download/' for repo in UPDATE_REPOS)):
                installer = html_url

            result: dict[str, Any] = {
                "installer_url": installer,
                "has_update": has_update,
                "update_available": has_update,
                "current_version": APP_VERSION,
                "latest_version": tag,
                "release_title": title,
                "release_name": title,
                "release_notes": body,
                "published_at": pub_at,
                "zipball_url": zip_url,
                "html_url": html_url,
                "error": None
            }
            _update_check_cache["time"] = now
            _update_check_cache["data"] = result

            app_updater_state.update({
                "has_update": has_update,
                "update_available": has_update,
                "latest_version": tag,
                "release_title": title,
                "release_name": title,
                "release_notes": body,
                "published_at": pub_at,
                "zipball_url": zip_url,
                "html_url": html_url,
                "error": None
            })
            return result
        else:
            err = f"GitHub API returned status {resp.status_code}"
            app_updater_state["error"] = err
            return {"has_update": False, "update_available": False, "error": err, "current_version": APP_VERSION}
    except Exception as e:
        err = str(e)
        app_updater_state["error"] = err
        return {"has_update": False, "error": err, "current_version": APP_VERSION}
    finally:
        app_updater_state["is_checking"] = False

def run_ota_update_worker():
    app_updater_state.update(progress=5, status="Checking release...", error=None, needs_installer=False,
                             log=["Preparing a staged update."])
    archive = None
    try:
        import requests
        from safe_update import InstallerNeeded, stage_archive, MAX_BYTES
        rel = fetch_latest_release(force=True)
        if rel.get('error'):
            raise RuntimeError(rel['error'])
        if not rel.get('has_update'):
            raise RuntimeError('You already have the latest published release.')
        url = rel.get('zipball_url', '')
        if not url.startswith(tuple(f'https://api.github.com/repos/{repo}/zipball/' for repo in UPDATE_REPOS)):
            raise ValueError('Unexpected release archive address')
        root = os.path.dirname(os.path.abspath(__file__))
        with tempfile.NamedTemporaryFile(dir=root, suffix='.update.zip', delete=False) as out:
            archive = out.name
            with requests.get(url, timeout=(10, 60), stream=True) as response:
                response.raise_for_status()
                total = 0
                for chunk in response.iter_content(65536):
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise ValueError('Release archive exceeds download limit')
                    out.write(chunk)
        app_updater_state.update(progress=70, status="Validating application files...")
        try:
            stage_archive(root, archive, rel['latest_version'])
        except InstallerNeeded:
            app_updater_state['needs_installer'] = True
            raise
        # The cached release check would still offer the update that is now staged.
        _update_check_cache.update(time=0.0, data=None)
        app_updater_state.update(progress=100, status='complete', has_update=False)
        app_updater_state['log'].append('Update staged. Restart to apply it. Recovery copies will be kept.')
    except Exception as exc:
        app_updater_state.update(status='failed', error=str(exc))
        app_updater_state['log'].append(f'Update failed: {exc}')
    finally:
        if archive and os.path.exists(archive):
            os.remove(archive)
        app_updater_state['is_updating'] = False

@app.route('/api/check_update', methods=['GET', 'POST'])
def api_check_update():
    force = request.args.get('force') == '1' or request.method == 'POST'
    result = fetch_latest_release(force=force)
    return jsonify(result)

@app.route('/api/apply_update', methods=['POST'])
def api_apply_update():
    global app_updater_state
    if is_busy():
        return jsonify({"error": "Finish active jobs before updating."}), 409
    if not _maintenance_lock.acquire(blocking=False):
        return jsonify({"error": _MAINTENANCE_BUSY}), 409
    app_updater_state["is_updating"] = True
    threading.Thread(target=_run_maintenance, args=(run_ota_update_worker,), daemon=True).start()
    return jsonify({"status": "Update started"})

@app.route('/api/update_status', methods=['GET'])
def api_update_status():
    global app_updater_state
    resp = dict(app_updater_state)
    resp["completed"] = (app_updater_state.get("status") == "complete")
    return jsonify(resp)


@app.route('/api/download_engines/status', methods=['GET'])
def api_download_engines_status():
    if request.args.get('check') == '1' or request.args.get('force') == '1':
        return jsonify(check_download_engines(force=(request.args.get('force') == '1')))
    return jsonify(download_engines_status())


@app.route('/api/download_engines/check', methods=['POST'])
def api_download_engines_check():
    data = request.get_json(silent=True) or {}
    force = bool(data.get('force')) or request.args.get('force') == '1'
    return jsonify(check_download_engines(force=force))


@app.route('/api/download_engines/update', methods=['POST'])
def api_download_engines_update():
    data = request.get_json(silent=True) or {}
    try:
        validate_engine_packages(data.get('packages'))
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    if is_busy():
        return jsonify({"ok": False, "error": "Finish active jobs before updating download engines."}), 409
    if not _maintenance_lock.acquire(blocking=False):
        return jsonify({"ok": False, "error": _MAINTENANCE_BUSY}), 409
    try:
        result = update_and_reload_tools(data.get('packages'))
    finally:
        _maintenance_lock.release()
    return jsonify(result), (200 if result.get("ok") else 500)

window_failed = False  # True when this PC has WebView2 and the app's own window still did not open

def own_window():
    """The app's own window, or None when this PC has no WebView2 and a browser has to show the app."""
    if os.name != 'nt' or os.environ.get('MEDIA_GRABBER_WINDOW') == 'browser':
        return None
    from own_window import OwnWindow, webview_version
    loader = _webview_loader()
    version = webview_version(loader)
    if not version:
        print('No Microsoft Edge WebView2 on this PC: the app opens in the browser.', flush=True)
        return None
    launcher = os.path.join(app.root_path, 'launch-silent.vbs')
    # Browser caches do not belong in Documents, where they would be backed up or synced.
    local = os.environ.get('LOCALAPPDATA')
    data = os.path.join(DEFAULT_SAVE_DIR, 'Window data') if os.environ.get('MEDIA_GRABBER_DATA_DIR') or not local \
        else os.path.join(local, 'MediaGrabberWindow')
    window = OwnWindow(APP_TITLE, f'http://127.0.0.1:{PORT}', data, loader,
                       os.path.join(app.root_path, 'assets', 'app_icon.ico'), exit_control.close_clicked, exit_control.end_asked,
                       exit_control.use_browser, load_settings(APP_SETTINGS_FILE).get('window'),
                       lambda placement: save_setting(APP_SETTINGS_FILE, 'window', placement),
                       f'"{os.path.expandvars("%SystemRoot%")}\\System32\\wscript.exe" "{launcher}"' if PORT == 5000 else '')
    global window_failed
    window_failed = not window.start()
    return None if window_failed else window

def open_desktop_window(url=f"http://127.0.0.1:{PORT}"):
    candidates = [
        os.path.expandvars(r'%ProgramFiles%\Google\Chrome\Application\chrome.exe'),
        os.path.expandvars(r'%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe'),
        os.path.expandvars(r'%ProgramFiles%\Microsoft\Edge\Application\msedge.exe'),
        os.path.expandvars(r'%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe'),
        os.path.expandvars(r'%LocalAppData%\Google\Chrome\Application\chrome.exe'),
    ]
    for exe in candidates:
        if os.path.exists(exe):
            try:
                subprocess.Popen([
                    exe,
                    f"--app={url}",
                    "--window-size=1380,880",
                    "--app-id=AiriStudioMediaGrabber"
                ])
                return
            except Exception:
                pass
    import webbrowser
    webbrowser.open(url)

try:
    from captions import register_captions
except ModuleNotFoundError as exc:
    if exc.name != 'captions':
        raise
    raise RuntimeError('Captions & Lyrics requires the new application component. Upgrade from v2.4.x using the Windows installer on the GitHub release page.') from None
register_captions(app, DEFAULT_SAVE_DIR, increment_active_job, decrement_active_job, invalidate_gallery_cache, is_safe_path,
                  export_saved=lambda path: record_export(path, 'captions'))


if __name__ == '__main__':
    import atexit
    from waitress import create_server
    print("\n" + "="*50, flush=True)
    print(f" SERVER ONLINE AND READY! http://127.0.0.1:{PORT} ", flush=True)
    print("="*50 + "\n", flush=True)
    server = create_server(app, host='127.0.0.1', port=PORT, threads=24)

    def copied_link():
        # The clipboard is read here only, after a click on the menu.
        download_copied_link(exit_control.windows.clipboard_text())

    exit_control.start(os.path.join(app.root_path, 'assets', 'app_icon.ico'),
                       [('Open Media Grabber', exit_control.show_window), ('Download copied link', copied_link),
                        ('Open downloads folder', lambda: os.startfile(DEFAULT_SAVE_DIR))], tray_tip)
    shutil.rmtree(_uploads_dir(), ignore_errors=True)  # chosen before the app closed, and never exported
    site_logins.clear_leftovers()
    ways = library_files.clear_half_copies(DEFAULT_SAVE_DIR)
    # It looks into the folders of other drives, which can take a while, so the app does not wait for it.
    threading.Thread(target=library_files.clear_lost_copies, args=(DEFAULT_SAVE_DIR, ways), daemon=True).start()
    downloads.start()  # links that were not finished when the app closed
    watch.start()
    exit_control.own = own_window()
    atexit.register(exit_control.remove_icon)
    if "--no-browser" not in sys.argv:
        first_screen = next((item[7:] for item in sys.argv if item.startswith('--open=')), '/')
        exit_control.show_window(first_screen)
    # Long-lived SSE streams and polling each hold a worker thread.
    server.run()
