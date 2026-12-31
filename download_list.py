"""The list under "Your downloads".

The app keeps it, not the page: links that wait survive a closed window, another screen and a restart. The oldest
come first, and a few are downloaded side by side. The page only draws what ``entries()`` reports.
"""
from __future__ import annotations

import copy
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from download_support import read_json_with_recovery, write_json_with_backup

WAITING, RUNNING, DONE, FAILED, STOPPED = 'waiting', 'running', 'done', 'failed', 'stopped'
ACTIVE = (WAITING, RUNNING)
ENDED = (DONE, FAILED, STOPPED)
KEEP_ENDED = 200     # older rows leave the list; the files and History stay
KEPT_IN_FILE = ('id', 'number', 'payload', 'info', 'state', 'message', 'result')
INFO = ('title', 'thumbnail', 'username', 'uploader', 'creator', 'platform', 'is_profile', 'is_playlist')


def _is_list(data) -> bool:
    return isinstance(data, list)


def _known_info(info) -> dict:
    """What the page showed about a link, without anything that does not belong in a row."""
    return {key: info[key] for key in INFO if isinstance(info.get(key), (str, bool))} if isinstance(info, dict) else {}


class DownloadList:
    """``run(payload)`` downloads one entry and yields its messages; the last one has ``done`` or ``error``.

    ``cancel(id)`` stops the entry that runs, ``on_hold()`` is true while nothing may start, and
    ``prepare(report, stopped)`` updates the download tools for an entry that asks for it, while nothing else runs.
    ``at_once()`` is how many entries may run side by side. ``alone(payload)`` names what an entry must have for
    itself, such as a site that blocks a PC which asks too fast: entries that share a name never run together.
    """

    def __init__(self, path, run: Callable[[dict], Iterable[dict]], cancel: Callable[[str], Any],
                 on_hold: Callable[[], bool] = lambda: False, prepare: Callable[[Callable, Callable], Any] = lambda report, stopped: None,
                 at_once: Callable[[], int] = lambda: 1, alone: Callable[[dict], set[str]] = lambda payload: set()):
        self._path = Path(path)
        self._run, self._cancel, self._on_hold, self._prepare = run, cancel, on_hold, prepare
        self._at_once, self._alone = at_once, alone
        self._lock = threading.RLock()
        self._look_again = threading.Event()   # an entry ended, so another may start
        self._worker: threading.Thread | None = None
        self._closing = False
        self.version = 1     # changes with every change, so the page only asks for what is new
        self._entries = self._load()
        self._last_number = max((entry['number'] for entry in self._entries), default=0)

    # --- File ---

    def _load(self) -> list[dict]:
        entries = []
        for entry in read_json_with_recovery(self._path, list, _is_list):
            if not isinstance(entry, dict) or not isinstance(entry.get('payload'), dict) or not entry['payload'].get('url'):
                continue
            # What ran when the app closed is not finished. Finished rows were seen, and their files are in the Library.
            state = WAITING if entry.get('state') in (WAITING, RUNNING) else entry.get('state')
            if state in (WAITING, FAILED):
                entries.append({'id': str(entry.get('id') or uuid.uuid4().hex), 'number': int(entry.get('number') or 0),
                                'payload': entry['payload'], 'info': _known_info(entry.get('info')), 'state': state,
                                'message': str(entry.get('message') or '') if state == FAILED else '',
                                'result': entry.get('result') if isinstance(entry.get('result'), dict) else {}, 'stopping': False})
        return entries

    def _changed(self, save=True):
        self.version += 1
        if save:
            try:
                write_json_with_backup(self._path, [{key: entry[key] for key in KEPT_IN_FILE} for entry in self._entries], _is_list)
            except OSError as exc:
                print(f'Could not save the download list: {exc}', flush=True)

    # --- What the page asks for ---

    def entries(self) -> list[dict]:
        """The rows from top to bottom."""
        with self._lock:
            return [{'id': entry['id'], 'url': entry['payload']['url'], 'info': dict(entry['info']), 'state': entry['state'],
                     'message': entry['message'], 'stopping': entry['stopping'], 'result': copy.deepcopy(entry['result'])}
                    for entry in self._entries]

    def unfinished(self) -> int:
        with self._lock:
            return sum(entry['state'] in (WAITING, RUNNING) for entry in self._entries)

    def add(self, items: Iterable[dict]) -> list[str]:
        """Put links on top of the list. ``items``: ``{'payload', 'info'}``, in the order they are downloaded."""
        with self._lock:
            new = [self._entry(item['payload'], item.get('info')) for item in items]
            self._entries[:0] = new
            ended = [entry for entry in self._entries if entry['state'] in ENDED]
            for entry in ended[KEEP_ENDED:]:
                self._entries.remove(entry)
            self._changed()
            self.start()
            return [entry['id'] for entry in new]

    def _entry(self, payload, info=None) -> dict:
        self._last_number += 1
        task = uuid.uuid4().hex
        return {'id': task, 'number': self._last_number, 'payload': {**payload, 'task_id': task}, 'info': _known_info(info),
                'state': WAITING, 'message': '', 'result': {}, 'stopping': False}

    def describe(self, url: str, info) -> None:
        """The title and picture of a link, when they were found after it was put in the list."""
        with self._lock:
            found = [entry for entry in self._entries if entry['payload']['url'] == url and not entry['info']]
            for entry in found:
                entry['info'] = _known_info(info)
            if found:
                self._changed()

    def retry(self, entry_id: str, changes: dict) -> str | None:
        """Try an entry that has ended again, in the same row. ``changes`` go into what is asked for."""
        with self._lock:
            entry = self._find(entry_id)
            if not entry or entry['state'] not in ENDED:
                return None
            # The file is there, but a step after it failed: without this, trying again would only find that file.
            if entry['state'] == FAILED and entry['result'].get('saved_count'):
                changes = {'download_again': True, **changes}
            new = self._entry({**entry['payload'], **changes}, entry['info'])
            self._entries[self._entries.index(entry)] = new
            self._changed()
            self.start()
            return new['id']

    def stop(self, entry_id: str | None = None) -> None:
        """Stop one entry, or all of them."""
        with self._lock:
            for entry in self._entries if entry_id is None else filter(None, [self._find(entry_id)]):
                if entry['state'] == WAITING:
                    entry['state'], entry['message'] = STOPPED, 'Stopped'
                elif entry['state'] == RUNNING:
                    entry['stopping'], entry['message'] = True, 'Stopping after the current step…'
                    self._cancel(entry['id'])
            self._changed()

    def note(self, entry_id: str, **details) -> None:
        """Add something to the result of an entry that has ended. It is not worth a file: it ends with the app."""
        with self._lock:
            entry = self._find(entry_id)
            if entry:
                entry['result'].update(details)
                self._changed(save=False)

    def clear_ended(self) -> None:
        with self._lock:
            self._entries = [entry for entry in self._entries if entry['state'] not in ENDED]
            self._changed()

    def stop_waiting(self, matches: Callable[[str], bool], message: str) -> None:
        """End the entries that wait and whose link ``matches``: the site asked for a pause."""
        with self._lock:
            for entry in self._entries:
                if entry['state'] == WAITING and matches(entry['payload']['url']):
                    entry['state'], entry['message'] = FAILED, message
            self._changed()

    def needs_parts(self, url: str) -> bool:
        """Whether half of a second copy of this link is still of use: the app is closing and goes on later, or another second copy waits."""
        with self._lock:
            return self._closing or any(entry['state'] == WAITING and entry['payload'].get('download_again') and url in entry['payload']['url'] for entry in self._entries)

    def _find(self, entry_id) -> dict | None:
        return next((entry for entry in self._entries if entry['id'] == entry_id), None)

    # --- Side by side ---

    def start(self) -> None:
        """Download what waits, if that is not going on already."""
        with self._lock:
            self._look_again.set()
            if not self._closing and not self._worker and any(entry['state'] == WAITING for entry in self._entries):
                self._worker = threading.Thread(target=self._work, name='download-list', daemon=True)
                self._worker.start()

    def close(self) -> None:
        """The app ends: what runs now is stopped, and goes on when the app is opened again."""
        self._closing = True
        self._look_again.set()

    def _needs(self, entry) -> set[str]:
        """What the entry must have for itself. A link is never downloaded twice at the same time."""
        return {*self._alone(entry['payload']), *entry['payload']['url'].split()}

    def _next(self) -> dict | None:
        """The oldest entry that can start now."""
        running = [entry for entry in self._entries if entry['state'] == RUNNING]
        if len(running) >= max(1, self._at_once()) or any(entry['payload'].get('update_tools') for entry in running):
            return None
        taken = set().union(*map(self._needs, running))
        for entry in sorted((entry for entry in self._entries if entry['state'] == WAITING), key=lambda one: one['number']):
            if entry['payload'].get('update_tools'):
                return None if running else entry  # tools that are in use must not change
            if not self._needs(entry) & taken:
                return entry
        return None

    def _work(self) -> None:
        """Start entries until none waits. Each runs in a thread of its own."""
        while True:
            self._look_again.clear()
            with self._lock:
                if self._closing or not any(entry['state'] == WAITING for entry in self._entries):
                    self._worker = None
                    return
                entry = None if self._on_hold() else self._next()
                if entry:
                    entry['state'], entry['message'] = RUNNING, 'Starting…'
                    self._changed()
            if entry:
                threading.Thread(target=self._download, args=(entry,), name='download', daemon=True).start()
            else:
                self._look_again.wait(0.5)

    def _download(self, entry) -> None:
        result: dict = {}
        try:
            for message in self._messages(entry):
                if entry['stopping']:
                    self._cancel(entry['id'])  # also when Stop was pressed before the download had really begun
                if message.get('error') or message.get('done'):
                    result = message
                elif message.get('status') and not entry['stopping']:
                    with self._lock:
                        entry['message'] = message['status']
                        self._changed(save=False)
        except Exception as exc:
            traceback.print_exc()
            result = {'error': str(exc) or type(exc).__name__}
        self._finish(entry, result or {'error': 'The download ended without an answer. Try again.'})
        self._look_again.set()

    def _messages(self, entry) -> Iterator[dict]:
        payload = dict(entry['payload'])
        if payload.pop('update_tools', False):
            def report(text):
                with self._lock:
                    entry['message'] = text
                    self._changed(save=False)
            try:
                self._prepare(report, lambda: entry['stopping'] or self._closing)
            finally:
                with self._lock:
                    entry['payload'].pop('update_tools')  # once is enough, and now others may start
                self._look_again.set()
        if not entry['stopping']:
            yield from self._run(payload)

    def _finish(self, entry, result) -> None:
        with self._lock:
            if self._closing:
                return  # the file still says that it runs, so it goes on next time
            error = result.get('error')
            entry['state'] = STOPPED if entry['stopping'] and (error or not result) else FAILED if error else DONE
            entry['message'] = 'Stopped' if entry['state'] == STOPPED else error or ''
            entry['result'] = {key: value for key, value in result.items() if key not in ('error', 'done', 'status') and value is not None}
            entry['stopping'] = False
            self._changed()
