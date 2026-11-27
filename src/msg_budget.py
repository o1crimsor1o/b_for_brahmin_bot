"""
ntfy.sh lets an anonymous sender publish 250 messages a day (per IP). Everything John76 posts shares that budget:
the High Scores card, update pushes and re-sends, the Overseer's names list. When it is used up EVERY post fails
("couldn't post") until 00:00 UTC. This keeps a count (per UTC day, in the data folder) so the pieces can ration
themselves, and so a refusal says WHY instead of just failing.
"""
import json
import os
import time

import event_stats

FILE = "ntfy_budget.json"
DAILY = 250
CARD_SOFT = 110           # past this many today, the scoreboard card slows down
CARD_HARD = 190           # past this, it nearly stops: the rest is kept for updates
PUSH_KEEP = 8             # never plan a push that would leave fewer than this


def _path():
    return os.path.join(event_stats.data_dir(), FILE)


def _day():
    return time.strftime("%Y-%m-%d", time.gmtime())


def _load():
    try:
        with open(_path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d):
    try:
        with open(_path() + ".tmp", "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(_path() + ".tmp", _path())
    except OSError:
        pass


def used():
    d = _load()
    return int(d.get("n", 0)) if d.get("day") == _day() else 0


def count(n=1):
    d = _load()
    if d.get("day") != _day():
        d = {"day": _day(), "n": 0}
    d["n"] = int(d.get("n", 0)) + n
    _save(d)


def mark_blocked():
    """The server said the daily limit is reached: nothing more goes out until the UTC day changes."""
    d = _load()
    if d.get("day") != _day():
        d = {"day": _day(), "n": DAILY}
    d["blocked"] = True
    d["n"] = max(int(d.get("n", 0)), DAILY)
    _save(d)


def blocked():
    d = _load()
    return d.get("day") == _day() and bool(d.get("blocked"))


def left():
    return 0 if blocked() else max(0, DAILY - used())


def card_gap(changed):
    """Seconds between two scoreboard cards: a changed card is sent sooner than an unchanged keep-alive, and both
    slow down as the day's budget is used."""
    n = used()
    if n >= CARD_HARD:
        return 7200
    if n >= CARD_SOFT:
        return 1800 if changed else 3600
    return 300 if changed else 1200


def reset_time_text():
    """When the budget resets, in local time."""
    now = time.time()
    t = now - (now % 86400) + 86400
    return time.strftime("%H:%M", time.localtime(t))


def is_daily_limit(status, body):
    return status == 429 and any(w in str(body).lower() for w in ("daily", "quota", "per day"))
