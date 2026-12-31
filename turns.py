"""Turns: work that must not happen side by side, first come, first served.

Downloads run at the same time, but a site such as Instagram is asked by one of them at a time, and a file is
written by one of them at a time.
"""
from __future__ import annotations

from collections import deque
import contextlib
import threading
from typing import Callable, Iterator

from job_process import check_cancelled


class Turns:
    def __init__(self):
        self._changed = threading.Condition()
        self._lines: dict[str, deque] = {}   # name -> who has the turn, then who waits for it

    @contextlib.contextmanager
    def take(self, name: str, on_wait: Callable[[], object] = lambda: None) -> Iterator[None]:
        """Hold the turn for ``name``. ``on_wait`` is called once when someone else has it. Stop also ends the waiting."""
        me = object()
        with self._changed:
            line = self._lines.setdefault(name, deque())
            line.append(me)
            must_wait = line[0] is not me
        try:
            if must_wait:
                on_wait()
            with self._changed:
                while line[0] is not me:
                    check_cancelled()
                    self._changed.wait(0.1)
            yield
        finally:
            with self._changed:
                line.remove(me)
                if not line:
                    del self._lines[name]
                self._changed.notify_all()
