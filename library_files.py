"""What a person does with files of the Library: into the Recycle Bin, only off the list, or to another folder.

Nothing here deletes a file for good. Files that are only off the list are kept in ``library_removed.json`` in the
media folder, each with its path and what Windows knows it by, so it stays off the list after it is renamed or moved.
"""
import contextlib
import ctypes
import errno
import filecmp
import json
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
from storage_utils import atomic_write_json, atomic_write_text, read_json_with_backup

LIST_FILE = 'library_removed.json'
MOVES_FILE = 'library_moved.json'
COPIES_FILE = 'library_moving.jsonl'
HELPER = re.compile(r'\.url|_first_frame\.png|_(?:song|caption|transcript|prompt)\.txt|_subtitles\.srt|' + own_subtitles.SUFFIX + r'\.[\w-]+\.vtt')
LINK = '.url'
FIRST_FRAME = '_first_frame.png'
VIDEO_EXTENSIONS = ('.mp4', '.mov', '.mkv', '.webm', '.avi', '.m4v')
COPYING = '.moving'
NOTE_SECONDS = 30 * 86400  # How long a note about a copy is kept while its drive is there.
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


def recycle(paths, keep=lambda path: False):
    """Move files to the Recycle Bin, each with its link and first frame, except first frames to ``keep`` and their links.

    Returns what stayed, as ``{path: why}``, also a link or first frame; one file never stops the others.
    """
    stayed = _to_bin(paths)
    gone = [path for path in paths if path not in stayed and not os.path.exists(path)]
    folders, extras = _Folders(), {}
    for path in gone:
        home, name = os.path.split(path)
        alone = name.endswith(FIRST_FRAME)
        if alone:  # Its link is the one of the video, and stays while the video is there.
            home = os.path.dirname(home) if os.path.basename(home) == saved_work.DETAILS else home
            path = os.path.join(home, name.removesuffix(FIRST_FRAME) + '.mp4')
            if folders.media(path):
                continue
        elif folders.shares_name(path):
            continue
        # Both can be in Details and, from earlier versions, beside the video as well.
        frames = [helper for helper, suffix in folders.helpers(path) if suffix == FIRST_FRAME]
        kept = frames if alone else [frame for frame in frames if keep(frame)]
        extras.update(dict.fromkeys(frame for frame in frames if frame not in kept))
        if not kept:
            extras.update(dict.fromkeys(helper for helper, suffix in folders.helpers(path) if suffix == LINK))
    if extras:
        stayed.update(_to_bin(list(extras)))
    for folder in {os.path.dirname(path) for path in gone}:
        _clear_post(folder)
    return stayed


def _to_bin(paths):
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

class _Folders:
    """What is in the folders of one request. Each is read once, because one can hold thousands of files."""

    def __init__(self):
        self._names = {}

    def names(self, folder):
        """``{name as Windows compares it: name}``"""
        if folder not in self._names:
            try:
                self._names[folder] = {os.path.normcase(name): name for name in os.listdir(folder)}
            except OSError:
                self._names[folder] = {}
        return self._names[folder]

    def note(self, old, new):
        """A file went from ``old`` to ``new``. Either can be None."""
        if old:
            self.names(os.path.dirname(old)).pop(os.path.normcase(os.path.basename(old)), None)
        if new:
            self.names(os.path.dirname(new))[os.path.normcase(os.path.basename(new))] = os.path.basename(new)

    def _starting(self, folder, stem):
        start = os.path.normcase(stem)
        return sorted(name for key, name in self.names(folder).items() if key.startswith(start))

    def helpers(self, path):
        """``[(file, suffix)]`` of what the app saved about a download: its link, first frame, song, texts and subtitles."""
        folder, name = os.path.split(path)
        stem = os.path.splitext(name)[0]
        return [(os.path.join(place, other), other[len(stem):]) for place in (os.path.join(folder, saved_work.DETAILS), folder)
                for other in self._starting(place, stem) if HELPER.fullmatch(other[len(stem):])]

    def media(self, path):
        """The media files here that have the name of ``path``, with any extension."""
        folder, name = os.path.split(path)
        stem = os.path.splitext(name)[0]
        return [other for other in self._starting(folder, stem) if len(os.path.splitext(other)[0]) == len(stem)
                and os.path.splitext(other)[1].lower() in MEDIA_EXTENSIONS]

    def shares_name(self, path):
        """Whether another media file here has the same name, such as ``Song.mp4`` beside ``Song.mp3``."""
        mine = os.path.normcase(os.path.basename(path))
        return any(os.path.normcase(other) != mine for other in self.media(path))

    def free_name(self, folder, stem, extension, helpers):
        """``clip``, ``clip (2)``...: a name no file in ``folder`` has, and nothing saved there about another file would fit."""
        mine = {suffix: helper for helper, suffix in helpers}
        number, name = 1, stem
        while os.path.lexists(os.path.join(folder, name + extension)) or any(
                not _same(mine.get(suffix), other) for other, suffix in self.helpers(os.path.join(folder, name + extension))
                if suffix != FIRST_FRAME or extension.lower() in VIDEO_EXTENSIONS):
            number += 1
            name = f'{stem} ({number})'
        return name


def _same(one, other):
    try:
        return bool(one) and filecmp.cmp(one, other, shallow=False)
    except OSError:
        return False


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


class _Copies:
    """Notes the copies of one move to another drive, a line for each, so that half a copy can go if the app is closed meanwhile."""

    def __init__(self, save_dir):
        self._save_dir, self._made, self._ways = save_dir, set(), set()

    def note(self, source, copy):
        with _lock, open(os.path.join(self._save_dir, COPIES_FILE), 'a', encoding='utf-8') as file:
            file.write('\n' + json.dumps([source, copy, time.time()]))  # A line of its own, also after one that was cut off.
            # After a power cut the first note between two folders is enough to find the other half copies. Each on the disk would be slow.
            way = os.path.dirname(source), os.path.dirname(copy)
            if way not in self._ways:
                self._ways.add(way)
                file.flush()
                os.fsync(file.fileno())
        self._made.add(copy)

    def done(self):
        if self._made:
            _forget_copies(self._save_dir, lambda source, copy, when: copy in self._made and not os.path.exists(copy))


def _noted_copies(save_dir):
    """``[[source, copy, when]]``. A line that was not written to its end is left out; before 1.5.0 they had no time."""
    rows = []
    with contextlib.suppress(OSError), open(os.path.join(save_dir, COPIES_FILE), encoding='utf-8', errors='replace') as file:
        for line in file:
            with contextlib.suppress(ValueError):
                row = json.loads(line)
                if isinstance(row, list) and len(row) in (2, 3) and all(isinstance(path, str) for path in row[:2]):
                    when = row[2] if len(row) == 3 and isinstance(row[2], (int, float)) else time.time()
                    rows.append([*row[:2], when])
    return rows


def _forget_copies(save_dir, gone):
    with _lock:
        place = os.path.join(save_dir, COPIES_FILE)
        left = [row for row in _noted_copies(save_dir) if not gone(*row)]
        with contextlib.suppress(OSError):  # A note too many does no harm.
            if left:
                atomic_write_text(place, ''.join(json.dumps(row) + '\n' for row in left))
            else:
                os.remove(place)


def clear_half_copies(save_dir):
    """Remove what a move to another drive left there when the app was closed in the middle. The original is still whole.

    Returns the ways those moves took, ``{(from folder, to folder)}``, for ``clear_lost_copies``.
    """
    noted = _noted_copies(save_dir)
    for source, copy, _ in noted:
        if copy.endswith(COPYING) and os.path.isfile(source):
            with contextlib.suppress(OSError):
                _delete(copy)

    def settled(source, copy, when):
        if not os.path.exists(copy) and os.path.isdir(os.path.dirname(copy)):
            return True
        # Without its original a copy is never removed, so the note is of no use. A drive that is not there now may come back.
        return _drive_there(source) and not os.path.exists(source) or _drive_there(copy) and time.time() - when > NOTE_SECONDS
    _forget_copies(save_dir, settled)
    return {(os.path.dirname(source), os.path.dirname(copy)) for source, copy, _ in noted}


def clear_lost_copies(save_dir, ways=()):
    """Move half copies to the Recycle Bin whose note was lost in a power cut. They are looked for where files were moved to before."""
    with _lock:
        ways = {*ways, *((os.path.dirname(old), os.path.dirname(new)) for old, new in _moves(save_dir).items() if isinstance(new, str))}
    sources, lost = {}, []
    for old, new in ways:
        if os.path.splitdrive(os.path.normcase(old))[0] != os.path.splitdrive(os.path.normcase(new))[0]:  # Only there a copy is made.
            sources.setdefault(new, set()).add(old)
    for folder, places in sources.items():
        try:
            names = [name for name in os.listdir(folder) if name.endswith(COPYING)]
        except OSError:
            continue
        # Read after the folder: a copy that is being made now has its note already, and must not be opened here, or it could not get its name.
        noted = {_key(copy) for _, copy, _ in _noted_copies(save_dir)} if names else set()
        names = [name for name in names if _key(os.path.join(folder, name)) not in noted]
        for name in names:
            stem, extension = os.path.splitext(name.removesuffix(COPYING))
            wanted = {stem + extension, re.sub(r' \(\d+\)$', '', stem) + extension}  # ``free_name`` can have added a number.
            if any(_begins_like(os.path.join(folder, name), os.path.join(place, one)) for place in places for one in wanted):
                lost.append(os.path.join(folder, name))
    return _to_bin(lost) if lost else {}


def _drive_there(path):
    return os.path.exists(os.path.splitdrive(path)[0] + os.sep)


def _begins_like(half, whole):
    """Whether ``half`` can be the beginning of a copy of ``whole``. After a power cut its end can be empty."""
    try:
        if not os.path.isfile(whole) or not 0 < os.path.getsize(half) <= os.path.getsize(whole):  # An empty file says nothing and takes no room.
            return False
        with open(half, 'rb') as one, open(whole, 'rb') as other:
            start = one.read(1 << 20).rstrip(b'\0')
            return other.read(len(start)) == start
    except OSError:
        return False


def _carry(source, target, copies=None):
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
    if copies:
        copies.note(source, copy)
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


def move(files, save_dir=None):
    """Move ``[(file, folder)]``, each with the files that belong to it.

    Returns ``({old path: new path}, {path: why it stayed})``. One file never stops the others.
    In ``save_dir`` it notes copies to another drive while they are made.
    """
    copies = _Copies(save_dir) if save_dir else None
    try:
        return _move(files, copies)
    finally:
        if copies:
            copies.done()


def _move(files, copies):
    moved, stayed, folders = {}, {}, _Folders()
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
                helpers, shared = folders.helpers(path), folders.shares_name(path)
                if shared and extension.lower() not in VIDEO_EXTENSIONS:  # The first frame shows the video that stays here.
                    helpers = [one for one in helpers if one[1] != FIRST_FRAME]
                target = os.path.join(folder, folders.free_name(folder, stem, extension, helpers) + extension)
                _carry(path, target, copies)
                folders.note(path, target)
                moved[path] = target
            except OSError as exc:
                print(f'Could not move {path}: {exc}')
                full = exc.errno == errno.ENOSPC or getattr(exc, 'winerror', None) in (39, 112)
                stayed[path] = DRIVE_FULL if full else NOT_MOVED
                continue
            for helper, suffix in helpers:
                try:
                    new = saved_work.details_path(target, suffix)
                    if os.path.lexists(new):
                        if not shared and _same(helper, new):  # It went there with the file that had the same name.
                            _delete(helper)
                            folders.note(helper, None)
                        continue
                    if shared and suffix != FIRST_FRAME:
                        shutil.copy2(helper, new)  # The other file still needs its own.
                        folders.note(None, new)
                    else:
                        _carry(helper, new, copies)
                        folders.note(helper, new)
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
