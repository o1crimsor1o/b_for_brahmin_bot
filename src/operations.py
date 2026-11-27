"""
Operations priority: what the bot does FIRST when several things are waiting.

    events        join and stay in the best event (the Event Priority list picks which)
    rabbit        follow the Rabbit: find the starred friend (+Homelander) and join his world
    teams         join / create the team, find a friend's public team, greet friends who join
    housekeeping  emote wheel, friend icons, the S.C.O.R.E. booster
    scrapping     the Scrap Bot

The player orders them (drag and drop in the Control Panel); the bot always drops to the highest one that has work.
"Lock in" on an operation means: when it has work, it is completed without distraction, whatever its rank, and only
then does the bot go back to the priority list. Only ONE operation can be locked in at a time. (A lock never holds for more than LOCK_MAX_S: no stalling.)

State is one small file (operations_priority.json in the data folder), re-read when it changes, so the Control Panel
and the bot process always agree.
"""
import json
import os
import time

import event_stats

OPS = ("events", "rabbit", "teams", "housekeeping", "scrapping")
LABELS = {"events": "Events", "rabbit": "Follow Rabbit", "teams": "Join / Create Teams",
          "housekeeping": "Housekeeping", "scrapping": "Scrapping"}
DESCRIPTIONS = {
    "events": "Join and stay in the best event. Which one is decided by Event Priority.",
    "rabbit": "Find the starred friend (+Homelander) and join his world.",
    "teams": "Create or join the team, find a friend's public team, greet friends who join.",
    "housekeeping": "Emote wheel, friend icons and the S.C.O.R.E. booster.",
    "scrapping": "Run the Scrap Bot.",
}
DEFAULT_ORDER = ["events", "rabbit", "teams", "housekeeping", "scrapping"]
FILE = "operations_priority.json"
LOCK_MAX_S = 20 * 60          # a lock gives up after this long (the bot never waits on one for ever)

_cache = {"mtime": None, "path": None, "order": list(DEFAULT_ORDER), "locks": frozenset()}


def _path():
    return os.path.join(event_stats.data_dir(), FILE)


def _valid(order):
    return isinstance(order, list) and sorted(order) == sorted(OPS)


def _one_lock(order, locks):
    """Only ONE operation can be locked in (locking several makes no sense): the highest ranked of any given."""
    wanted = [o for o in locks if o in OPS]
    for o in order:
        if o in wanted:
            return frozenset([o])
    return frozenset()


def load(path=None):
    """(order, locks) from the file; the default order and no locks if it is missing or damaged."""
    try:
        with open(path or _path(), encoding="utf-8") as f:
            d = json.load(f)
        order = d.get("order") if isinstance(d, dict) else None
        if isinstance(order, list) and set(order) <= set(OPS):        # tolerate an older file with fewer operations
            order = [o for o in order if o in OPS]
            order += [o for o in DEFAULT_ORDER if o not in order]
        order = order if _valid(order) else list(DEFAULT_ORDER)
        locks = _one_lock(order, (d.get("lock_in") or []))
        return order, locks
    except (OSError, ValueError, AttributeError, TypeError):
        return list(DEFAULT_ORDER), frozenset()


def get():
    """Current (order, locks), re-read only when the file changed."""
    path = _path()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = None
    if mtime != _cache["mtime"] or path != _cache["path"]:
        _cache["order"], _cache["locks"] = load(path)
        _cache["mtime"], _cache["path"] = mtime, path
    return _cache["order"], _cache["locks"]


def save(order, locks=()):
    """Write the state; returns True if the file could be written."""
    if not _valid(list(order)):
        return False
    try:
        path = _path()
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"order": list(order), "lock_in": sorted(_one_lock(list(order), locks))}, f, indent=2)
        os.replace(path + ".tmp", path)
        _cache["mtime"] = None                 # re-read next time
        return True
    except OSError:
        return False


def order():
    return list(get()[0])


def is_locked(op):
    return op in get()[1]


def rank(op):
    return get()[0].index(op)


def higher(op):
    """The operations ranked above `op`, best first."""
    o = get()[0]
    return o[:o.index(op)]


def outranks(a, b):
    return rank(a) < rank(b)


# ---------------------------------------------------------------- the runtime rules (pure: the bot supplies readiness)
class Arbiter:
    """
    Decides whether an operation may run now. The bot gives it ready(op) -> bool (has work) and event_waiting() -> bool
    (a joinable event is up and not joined yet); everything else is rules, so it is testable without the game.
    """
    STALL_RUNS = 3            # an op that "ran" this many times in STALL_WINDOW_S without finishing is parked ...
    STALL_WINDOW_S = 60
    STALL_PARK_S = 120        # ... for this long (so a task that can't make progress never starves the rest)

    def __init__(self, ready, event_waiting, in_event, now=time.time):
        self.ready, self.event_waiting, self.in_event, self.now = ready, event_waiting, in_event, now
        self.lock_since = {}
        self.runs = {}
        self.parked = {}

    # ----- stall guard
    def ran(self, op):
        t = self.now()
        q = [x for x in self.runs.get(op, []) if t - x < self.STALL_WINDOW_S] + [t]
        self.runs[op] = q
        if len(q) >= self.STALL_RUNS:
            self.parked[op] = t + self.STALL_PARK_S
            self.runs[op] = []

    def parked_now(self, op):
        return self.parked.get(op, 0) > self.now()

    def _ready(self, op):
        return (not self.parked_now(op)) and bool(self.ready(op))

    # ----- locks
    def _lock_active(self, op):
        """A locked op that has work (events: in one / one waiting) and whose lock hasn't run out."""
        if op not in get()[1]:
            self.lock_since.pop(op, None)
            return False
        has_work = (self.in_event() or self.event_waiting()) if op == "events" else self._ready(op)
        if not has_work:
            self.lock_since.pop(op, None)
            return False
        since = self.lock_since.setdefault(op, self.now())
        return self.now() - since < LOCK_MAX_S

    def locked_op(self):
        for op in get()[0]:
            if self._lock_active(op):
                return op
        return None

    # ----- the rule
    def may_run(self, op):
        L = self.locked_op()
        if L is not None:
            return op == L                     # a locked operation finishes first, then the list again
        if self.parked_now(op):
            return False
        for h in higher(op):
            if h == "events":
                if self.event_waiting():       # in an event the bot waits anyway: that is downtime for everything below
                    return False
            elif self._ready(h):
                return False
        return True

    def next_op(self):
        """The operation to work on now: the locked one, else the highest ranked that is ready (events: waiting)."""
        L = self.locked_op()
        if L is not None:
            return L
        for op in get()[0]:
            if (self.event_waiting() if op == "events" else self._ready(op)):
                return op
        return None
