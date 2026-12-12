"""
What the bot last saw of each friend on the Control Panel's Friends tab ("Rabbit Status" for everybody).

The bot looks at friends in several places anyway: the Friends list (starred friend checks, the friend world join,
walking the list), friend icons, and the HUD team panel. Every time it reads a friend there, it notes it here:

    board.note("+Homelander", "online")         # 'same_server' | 'online' | 'visiting' | 'offline'
    board.team("+Homelander", True)             # on our team (the HUD team panel), False = left it

and the Control Panel gets {normalised name: {"name", "state", "team", "seen"}} whenever something changed. It only
ever shows what the bot really saw, with how long ago: nothing is guessed for a friend it hasn't looked at.
Pure Python (no game, no Tk).
"""
import logging
import re
import time

import log_once

# The bot's log.
log = logging.getLogger("Fo76Bot")

# what each state is called on the Friends tab, and how it ranks (for colours)
LABELS = {"same_server": "In Server", "online": "Online", "visiting": "Visiting Private", "offline": "Offline",
          "team": "On Team"}
# Every state note() takes.
STATES = ("same_server", "online", "visiting", "offline")
REFRESH_SECONDS = 30       # a re-read with no change still updates the panel's "how long ago" this often


def norm(name):
    """The name's key: lower case letters and digits only."""
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


def label(entry):
    """'On Team' / 'In Server' / 'Online' / 'Visiting Private' / 'Offline' for one entry (None: never seen)."""
    if not entry:
        return None
    if entry.get("team"):
        return LABELS["team"]
    return LABELS.get(entry.get("state"))


def age_text(seen, now=None):
    """'now', '3m', '2h', '1d': how long ago the bot saw this."""
    if not seen:
        return ""
    s = max(0, int((time.time() if now is None else now) - seen))
    if s < 60:
        return "now"
    if s < 3600:
        return f"{s // 60}m"
    if s < 86400:
        return f"{s // 3600}h"
    return f"{s // 86400}d"


class Board:
    """The friends' last seen states. on_change(snapshot) runs after every change."""
    def __init__(self, on_change=None, clock=time.time):
        """`clock` is for tests."""
        self.entries = {}          # normalised name -> {"name", "state", "team", "seen"}
        self.on_change = on_change
        self.clock = clock
        self.tracked = None        # set of normalised names to keep (the Friends tab); None = everyone
        self._last_post = 0.0

    def track(self, names):
        """Only friends on the Friends tab are kept (someone else on the list or the team isn't shown)."""
        self.tracked = {norm(n) for n in names if norm(n)}
        gone = [k for k in self.entries if k not in self.tracked]
        for k in gone:
            del self.entries[k]
        if gone:
            self._changed()

    def _key(self, name):
        """The friend's key, or None when they aren't tracked."""
        k = norm(name)
        if not k or (self.tracked is not None and k not in self.tracked):
            return None
        return k

    def note(self, name, state):
        """The bot read this friend's state on the Friends list. state None = not found there (offline)."""
        state = "offline" if state is None else state
        if state not in STATES:
            return False
        k = self._key(name)
        if k is None:
            return False
        e = self.entries.get(k)
        now = self.clock()
        if e is None:
            self.entries[k] = {"name": str(name), "state": state, "team": False, "seen": now}
            self._changed()
            return True
        changed = e["state"] != state
        e["state"], e["seen"] = state, now
        if state in ("offline", "visiting", "online"):
            changed = changed or e["team"]
            e["team"] = False      # not in our world, so not on the team panel either
        if changed or now - self._last_post >= REFRESH_SECONDS:   # "seen 5m ago" -> "now" once in a while
            self._changed()
        return changed

    def team(self, name, on):
        """The HUD team panel shows (on=True) / no longer shows (on=False) this friend."""
        k = self._key(name)
        if k is None:
            return False
        e = self.entries.get(k)
        now = self.clock()
        if e is None:
            if not on:
                return False
            self.entries[k] = {"name": str(name), "state": "same_server", "team": True, "seen": now}
            self._changed()
            return True
        changed = e["team"] != bool(on) or (on and e["state"] != "same_server")
        e["team"] = bool(on)
        if on:
            e["state"], e["seen"] = "same_server", now
        if changed:
            self._changed()
        return changed

    def snapshot(self):
        """A copy of every entry, safe to send to another process."""
        return {k: dict(v) for k, v in self.entries.items()}

    def _changed(self):
        """Hand a snapshot to on_change. A callback that fails is logged, never raised."""
        self._last_post = self.clock()
        if self.on_change:
            try:
                self.on_change(self.snapshot())
            except Exception:
                log_once.note(log, "friend-status-post", "Couldn't post friend statuses to the Control Panel",
                              exc_info=True)
