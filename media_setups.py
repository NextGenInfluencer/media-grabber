"""Saved setups of Media Tools: the choices of its panel under a name, in ``media_tools_setups.json``."""
from __future__ import annotations

import os
import re
import threading

from download_support import read_json_with_recovery, write_json_with_backup

MOST = 50
_lock = threading.Lock()


class SetupError(ValueError):
    """The message is for the person."""


def _valid(data) -> bool:
    return isinstance(data, dict) and all(isinstance(values, dict) for values in data.values())


def _clean(values) -> dict:
    """Only choices by the names of the page's controls. The page itself leaves out what it no longer has."""
    if not isinstance(values, dict):
        raise SetupError('There is nothing to save.')
    kept = {name: value for name, value in values.items()
            if re.fullmatch(r'conv[A-Za-z]{1,30}', str(name)) and isinstance(value, (str, bool)) and len(str(value)) <= 40}
    if not kept:
        raise SetupError('There is nothing to save.')
    return kept


def load(path) -> dict:
    return read_json_with_recovery(path, dict, _valid) if os.path.exists(path) else {}


def save(path, name, values) -> tuple[str, dict]:
    """Keep the choices under this name, also when it was used before. Returns the name as it was kept, and all setups."""
    name = ' '.join(str(name or '').split())[:60]
    if not name:
        raise SetupError('Give the setup a name.')
    with _lock:
        setups = load(path)
        if name not in setups and len(setups) >= MOST:
            raise SetupError('There are 50 setups already. Delete one first.')
        setups[name] = _clean(values)
        write_json_with_backup(path, setups, _valid)
    return name, setups


def delete(path, name) -> dict:
    with _lock:
        setups = load(path)
        if setups.pop(name, None) is not None:
            write_json_with_backup(path, setups, _valid)
    return setups
