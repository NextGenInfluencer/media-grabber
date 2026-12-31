"""Looks for new posts of the saved creators by itself while the app is open.

It asks for one creator at a time, with minutes in between, because sites block a PC or limit a login that asks a lot.
It only looks: nothing is downloaded. What it finds waits on the creator's card.
"""
from __future__ import annotations

import random
import threading
import time
import traceback
from typing import Callable

# What can be chosen, and the hours from one look at a creator to the next. 0: never.
HOURS = {'never': 0, 'twice': 12, 'day': 24, 'week': 7 * 24}
DEFAULT = 'day'
START_AFTER = 120   # seconds after the app has opened
LOOK_EVERY = 30     # seconds between two looks at whose turn it is
RETRY_AFTER = 6 * 3600   # after a check that failed, or a site that asked for a pause
# Seconds from one creator to the next on the same site. YouTube blocked a PC after about ten questions in five
# minutes, and a creator there takes up to four.
GAPS = {'youtube': (300, 480), 'instagram': (150, 300), 'tiktok': (45, 90)}


def is_due(creator: dict, hours: float, now: float) -> bool:
    """Whether it is time to look at a creator again. ``tried`` is when a check of its own last failed."""
    if not hours or not creator.get('watch', True):
        return False
    return now - (creator.get('last_checked') or 0) >= hours * 3600 and now - (creator.get('tried') or 0) >= RETRY_AFTER


class CreatorWatch:
    """``choice()`` is a key of ``HOURS`` and ``creators()`` the saved creators.

    ``may_ask(creator)`` is false while the site is in use or the creator does not count. ``check(creator)`` looks for
    new posts and returns how many were not there before. ``tell({name: count})`` gets what one round has found.
    """

    def __init__(self, choice: Callable[[], str], creators: Callable[[], list[dict]], may_ask: Callable[[dict], bool],
                 check: Callable[[dict], int], tell: Callable[[dict], object]):
        self._choice, self._creators, self._may_ask, self._check, self._tell = choice, creators, may_ask, check, tell
        self._ready_at: dict[str, float] = {}   # site -> when it may be asked about the next creator
        self._found: dict[str, int] = {}
        self._quiet = threading.Event()   # nothing is being asked right now
        self._quiet.set()

    def start(self) -> None:
        threading.Thread(target=self._run, name='creator-watch', daemon=True).start()

    def wait_until_quiet(self, seconds: float) -> bool:
        return self._quiet.wait(seconds)

    def _run(self) -> None:
        time.sleep(START_AFTER)
        while True:
            try:
                self.look()
            except Exception:
                traceback.print_exc()
            time.sleep(LOOK_EVERY)

    def look(self) -> bool:
        """Check the creator that waited longest, if it is time for one. Returns whether one was checked."""
        hours, now = HOURS.get(self._choice(), 0), time.time()
        # One that failed comes last. It could make its whole site wait again before the others had their turn.
        due = sorted((creator for creator in self._creators() if is_due(creator, hours, now)),
                     key=lambda creator: (bool(creator.get('problem')), creator.get('last_checked') or 0))
        ready = [creator for creator in due if self._ready_at.get(creator['site'], 0) <= time.monotonic()]
        creator = next(filter(self._may_ask, ready), None)
        if creator:
            self._quiet.clear()
            try:
                count = self._check(creator)
            finally:
                self._ready_at[creator['site']] = time.monotonic() + random.uniform(*GAPS[creator['site']])
                self._quiet.set()
            if count:
                self._found[creator['name']] = count
        # One message for the whole round, not one for each creator.
        if self._found and len(due) <= bool(creator):
            found, self._found = self._found, {}
            self._tell(found)
        return bool(creator)
