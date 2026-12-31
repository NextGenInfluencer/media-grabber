"""What a person does with files of the Library: into the Recycle Bin, only off the list, or to another folder.

Nothing here deletes a file for good. Files that are only off the list are kept in ``library_removed.json`` in the
media folder, each with its path and what Windows knows it by, so it stays off the list after it is renamed or moved.
"""
import contextlib
import ctypes
import errno
import os
import re
import shutil
import stat as stat_bits
import sys
import threading
import time

from media_safety import MEDIA_EXTENSIONS
import own_subtitles
import saved_work
from storage_utils import atomic_write_json, read_json_with_backup

LIST_FILE = 'library_removed.json'
MOVES_FILE = 'library_moved.json'
HELPER = re.compile(r'\.url|_first_frame\.png|_(?:song|caption|transcript|prompt)\.txt|_subtitles\.srt|' + own_subtitles.SUFFIX + r'\.[\w-]+\.vtt')
FIRST_FRAME = '_first_frame.png'
VIDEO_EXTENSIONS = ('.mp4', '.mov', '.mkv', '.webm', '.avi', '.m4v')
COPYING = '.moving'
LET_GO_SECONDS = 0.6  # The page has just closed its videos; the server needs a moment to close the files too.

IN_USE = 'The file is open in the app or in another program.'
NO_BIN = 'The drive has no Recycle Bin, so the file was kept.'
BIN_OFF = 'The Recycle Bin is turned off for this drive, so the file was kept.'
TOO_LONG = 'The path of the file is too long for the Recycle Bin, so the file was kept.'
LONGEST_PATH = 259  # Windows deletes a file with a longer path for good, and reports no error.
TOO_LARGE = 'The file is larger than the Recycle Bin, so it was kept.'
FAILED = 'Windows could not move the file to the Recycle Bin.'
GONE = 'The file was moved or deleted.'
THERE = 'The file is in this folder already.'
DRIVE_FULL = 'There is not enough space on that drive.'
NOT_MOVED = 'Windows did not allow this file to be moved there.'

_lock = threading.RLock()


# --- Into the Recycle Bin ---------------------------------------------------------------------

def _bin_of(drive):
    """``(problem, largest file in bytes)`` of a drive's Recycle Bin. Windows deletes for good what it can't take."""
    import winreg
    kernel = ctypes.windll.kernel32
    if kernel.GetDriveTypeW(drive) != 3:  # Only a fixed drive has one: not a USB stick or a network folder.
        return NO_BIN, None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Policies\Explorer') as key:
            if winreg.QueryValueEx(key, 'NoRecycleFiles')[0]:
                return BIN_OFF, None
    except OSError:
        pass  # Not set, as on nearly every PC.
    volume = ctypes.create_unicode_buffer(64)
    if not kernel.GetVolumeNameForVolumeMountPointW(drive, volume, len(volume)):
        return None, None
    name = volume.value.strip('\\?').removeprefix('Volume')
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume' + '\\' + name) as key:
            if winreg.QueryValueEx(key, 'NukeOnDelete')[0]:
                return BIN_OFF, None
            return None, winreg.QueryValueEx(key, 'MaxCapacity')[0] * 1024 * 1024
    except OSError:
        return None, None  # Never used on this drive: Windows makes one with its usual size.


def _bin_problem(path, bins):
    if sys.platform != 'win32':
        return None
    if len(os.path.abspath(path).encode('utf-16-le', 'surrogatepass')) // 2 > LONGEST_PATH:
        return TOO_LONG
    drive = os.path.splitdrive(os.path.realpath(path))[0] + '\\'
    if drive not in bins:
        bins[drive] = _bin_of(drive)
    problem, largest = bins[drive]
    return problem or (TOO_LARGE if largest is not None and os.path.getsize(path) > largest else None)


def _in_use(path):
    """Whether a program holds the file open. Windows says so at once here, and only after a second in the Recycle Bin."""
    try:
        os.rename(path, path)
        return False
    except OSError:
        return os.path.exists(path)


def recycle(paths):
    """Move files to the Recycle Bin. Returns what stayed, as ``{path: why}``; one file never stops the others."""
    from send2trash import send2trash
    stayed, bins, ready = {}, {}, []
    for path in paths:
        try:
            problem = _bin_problem(path, bins)
        except OSError:
            continue  # Gone since the page listed it.
        if problem:
            stayed[path] = problem
        else:
            ready.append(path)
    busy = [path for path in ready if _in_use(path)]
    if busy:
        time.sleep(LET_GO_SECONDS)
        stayed.update((path, IN_USE) for path in busy if _in_use(path))
        ready = [path for path in ready if path not in stayed]
    try:
        if ready:
            send2trash(ready)  # Together, which is several times faster than one by one.
    except Exception as exc:
        print(f'Recycle Bin: {exc}; trying the files one by one')
    for path in ready:
        if not os.path.exists(path):
            continue
        try:
            send2trash(path)
        except Exception as exc:
            print(f'Recycle Bin: {path} stayed: {exc}')
        if os.path.exists(path):
            stayed[path] = IN_USE if _in_use(path) else FAILED
    return stayed


# --- Off the list, still on disk --------------------------------------------------------------

def _key(path):
    return os.path.normcase(os.path.normpath(path))


def _identity(stat):
    """What stays the same when a file is renamed or moved on its drive. A later file can get the number again, not the time."""
    born = getattr(stat, 'st_birthtime_ns', None)
    return [stat.st_dev, stat.st_ino, born] if born and stat.st_ino else None


def _is_list(data):
    return isinstance(data, list) and all(isinstance(row, dict) and isinstance(row.get('path'), str) for row in data)


def _load(save_dir):
    return read_json_with_backup(os.path.join(save_dir, LIST_FILE), [], validate=_is_list)


def _save(save_dir, rows):
    atomic_write_json(os.path.join(save_dir, LIST_FILE), rows, backup=True)


def _matcher(rows):
    paths = {_key(row['path']) for row in rows}
    files = {tuple(row['file']) for row in rows if row.get('file')}
    return lambda path, stat=None: _key(path) in paths or bool(stat and (known := _identity(stat)) and tuple(known) in files)


def _stat(path):
    try:
        return os.stat(path)
    except OSError:
        return None


def removed(save_dir):
    """``check(path, stat)``: whether a file was taken off the list."""
    with _lock:
        return _matcher(_load(save_dir))


def take_off(save_dir, paths):
    """Take files off the Library's list. The files are not touched."""
    with _lock:
        rows = _load(save_dir)
        known = {_key(row['path']) for row in rows}
        for path in paths:
            if _key(path) not in known and (stat := _stat(path)):
                rows.append({'path': os.path.normpath(path), 'file': _identity(stat)})
                known.add(_key(path))
        _save(save_dir, rows)


def put_back(save_dir, paths):
    """Show files in the Library again."""
    with _lock:
        rows = _load(save_dir)
        if not rows:
            return
        keys = {_key(path) for path in paths}
        files = [known for path in paths if (stat := _stat(path)) and (known := _identity(stat))]
        left = [row for row in rows if _key(row['path']) not in keys and row.get('file') not in files]
        if len(left) != len(rows):
            _save(save_dir, left)


def forget_places(save_dir, paths):
    """Forget what was taken off the list at these places when another file is there now."""
    with _lock:
        rows = _load(save_dir)
        now = {_key(path): _identity(stat) for path in paths if (stat := _stat(path))}
        left = [row for row in rows if _key(row['path']) not in now or row.get('file') == now[_key(row['path'])]]
        if len(left) != len(rows):
            _save(save_dir, left)


# --- To another folder ------------------------------------------------------------------------

def _helpers(path):
    """``[(file, suffix)]`` of what the app saved about a download: its link, first frame, song, texts and subtitles."""
    folder, name = os.path.split(path)
    stem, found = os.path.splitext(name)[0], []
    for place in (os.path.join(folder, saved_work.DETAILS), folder):
        try:
            names = os.listdir(place)
        except OSError:
            continue
        found += [(os.path.join(place, other), other[len(stem):]) for other in names
                  if other.startswith(stem) and HELPER.fullmatch(other[len(stem):])]
    return found


def _free_name(folder, stem, endings):
    """A stem that no file in ``folder`` has yet with one of the endings: ``clip``, ``clip (2)``..."""
    number, name = 1, stem
    while any(os.path.lexists(os.path.join(folder, name + ending)) for ending in endings):
        number += 1
        name = f'{stem} ({number})'
    return name


def _shares_name(path):
    """Whether another media file here has the same name, such as ``Song.mp4`` beside ``Song.mp3``."""
    folder, name = os.path.split(path)
    stem = os.path.splitext(name)[0]
    return any(other != name and os.path.splitext(other)[0] == stem and os.path.splitext(other)[1].lower() in MEDIA_EXTENSIONS
               for other in os.listdir(folder))


def _delete(path):
    """Delete a file that is safe in another place, also when it is read-only."""
    try:
        os.remove(path)
    except PermissionError:
        mode = os.stat(path).st_mode
        if mode & stat_bits.S_IWRITE:
            raise
        os.chmod(path, stat_bits.S_IWRITE)
        try:
            os.remove(path)
        except OSError:
            os.chmod(path, mode)
            raise


def _carry(source, target):
    """Move one file to a name that is free. Never replaces a file, and never leaves half a copy."""
    try:
        if sys.platform != 'win32' and os.path.lexists(target):  # Windows refuses this by itself.
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), target)
        os.rename(source, target)
        return
    except OSError as exc:
        if exc.errno != errno.EXDEV and getattr(exc, 'winerror', None) != 17:
            raise
    copy = target + COPYING  # Another drive. Under this name half a copy never looks like the file.
    try:
        shutil.copy2(source, copy)
        os.rename(copy, target)
    except BaseException:
        with contextlib.suppress(OSError):
            _delete(copy)
        raise
    try:
        _delete(source)
    except BaseException:
        if os.path.exists(source):
            with contextlib.suppress(OSError):
                _delete(target)
        raise


def move(files):
    """Move ``[(file, folder)]``, each with the files that belong to it.

    Returns ``({old path: new path}, {path: why it stayed})``. One file never stops the others.
    """
    moved, stayed = {}, {}
    busy = {path for path, _ in files if os.path.isfile(path) and _in_use(path)}
    if busy:
        time.sleep(LET_GO_SECONDS)
    for path, folder in files:
        if path in moved:
            continue  # A first frame that went with its video.
        if not os.path.isfile(path):
            stayed[path] = GONE
        elif _key(os.path.dirname(path)) == _key(folder):
            stayed[path] = THERE
        elif path in busy and _in_use(path):
            stayed[path] = IN_USE
        else:
            try:
                os.makedirs(folder, exist_ok=True)
                stem, extension = os.path.splitext(os.path.basename(path))
                name = _free_name(folder, stem, [extension])
                target = os.path.join(folder, name + extension)
                helpers, shared = _helpers(path), _shares_name(path)
                _carry(path, target)
                moved[path] = target
            except OSError as exc:
                print(f'Could not move {path}: {exc}')
                full = exc.errno == errno.ENOSPC or getattr(exc, 'winerror', None) in (39, 112)
                stayed[path] = DRIVE_FULL if full else NOT_MOVED
                continue
            for helper, suffix in helpers:
                if shared and suffix == FIRST_FRAME and extension.lower() not in VIDEO_EXTENSIONS:
                    continue  # It shows the video that stays here.
                try:
                    new = saved_work.details_path(target, suffix)
                    if os.path.lexists(new):
                        continue
                    if shared and suffix != FIRST_FRAME:
                        shutil.copy2(helper, new)  # The other file still needs its own.
                    else:
                        _carry(helper, new)
                        moved[helper] = new
                except OSError as exc:  # The file itself is where it should be.
                    print(f'Could not move {helper}: {exc}')
            _clear_post(os.path.dirname(path))
    return moved, stayed


def _clear_post(folder):
    """Remove the folder of a carousel once its last slide is gone."""
    if os.path.basename(os.path.dirname(folder)) == 'Carousels':
        for place in (os.path.join(folder, saved_work.DETAILS), folder):
            with contextlib.suppress(OSError):
                os.rmdir(place)  # Only ever removes an empty folder.


def remember_moves(save_dir, moved):
    """Note where files went, for what still has the old place, such as a caption project and its exported video."""
    with _lock:
        rows = _moves(save_dir)
        rows.update((_key(old), new) for old, new in moved.items())
        for new in moved.values():
            rows.pop(_key(new), None)
        atomic_write_json(os.path.join(save_dir, MOVES_FILE), rows)


def _moves(save_dir):
    return read_json_with_backup(os.path.join(save_dir, MOVES_FILE), {}, validate=lambda data: isinstance(data, dict))


def where_now(save_dir, path):
    """The place of a file that was moved in the Library, or ``path`` itself."""
    if not path or os.path.exists(path):
        return path
    with _lock:
        rows = _moves(save_dir)
    place = path
    for _ in range(50):
        place = rows.get(_key(place))
        if not place:
            return path
        if os.path.exists(place):
            return place
    return path


# --- Choosing a folder ------------------------------------------------------------------------

def folders_in(path):
    """The folders a person would see in ``path``, by name."""
    found = []
    with os.scandir(path) as entries:
        for entry in entries:
            try:
                if entry.is_dir() and not entry.name.startswith(('.', '$')) and not getattr(entry.stat(follow_symlinks=False), 'st_file_attributes', 0) & 6:
                    found.append(entry.name)
            except OSError:
                continue  # Not readable for this person.
    return sorted(found, key=str.casefold)


def usual_folders():
    """Places to start from: the person's own folders and the drives of the PC."""
    home = os.path.expanduser('~')
    places = [(name, os.path.join(home, name)) for name in ('Desktop', 'Documents', 'Downloads', 'Pictures', 'Videos')]
    drives = [(drive.rstrip('\\'), drive) for drive in os.listdrives()] if sys.platform == 'win32' else [('/', '/')]
    return [{'name': name, 'path': path} for name, path in places + drives if os.path.isdir(path)]
