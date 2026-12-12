"""
S.C.O.R.E. booster: keep the Boost running by using a S.C.O.R.E. Booster when the current one is about to end.

Where the timer is read (1280x800 game window):
  - the map's CHALLENGES panel, top right: "BOOST: 50%  [1st][lightning]  (4h)". The lightning icon is blue/yellow
    while a booster runs and grey when none does, and then the "(4h)" box is gone.
  - the Seasons screen (V on the map): "M) REFRESH (42m)" while one runs, "M) USE (4)" when none does.

The bot notes the timer whenever it has the map open and a read is due (BoostTracker.should_read): straight away
when it doesn't know yet, every READ_EVERY seconds after that, and on every map opening once the booster is close
to ending. While it waits in an event it opens the map on purpose 1 minute before it expects to need a booster
(BoostTracker.wants_look). When the map says the booster has 1 minute or less left (or none is running):

  1. make sure the map is open           4. press M
  2. press V                             5. the USE A S.C.O.R.E. BOOSTER? box: Yes / No -> Yes highlighted, Enter
  3. the Seasons screen: M) REFRESH      6. no Yes / No: out of boosters -> answer the box (Enter if it has a
     must read (1m) or less (no time,      highlighted button, else Tab), mark [Need More Boosts]
     or USE / BOOST: press M anyway)     7. Tab) CANCEL back to the map, carry on with events

The screen reading and the tracker are pure (no keys), so tests can run them on screenshots; run_sequence() gets
its keys / map helpers from the event bot through a small adapter (see testmain.boost_io).
"""
import json
import logging

import log_once
import os
import settings
import re
import time

import numpy as np

import scrap_vision as sv

# ---------------------------------------------------------------- geometry (1280x800)
MAP_BOOST_WORD = (895, 133, 100, 22)      # "BOOST: 50%" on the map's challenge panel (the panel is there)
MAP_TIMER = (1055, 126, 80, 22)           # "(4h)" box right of the lightning icon
MAP_TIMER_WIDE = (1050, 122, 110, 30)     # fallback crop
MAP_ICON = (1038, 130, 22, 20)            # lightning icon: blue while a booster runs, grey when not
SEASONS_PROMPT = (1048, 56, 135, 26)      # "M) REFRESH (42m)" / "M) USE (4)"
SEASONS_TITLE = (430, 88, 420, 46)        # "AVAILABLE SEASONS"
ICON_BLUE_MIN = 0.06                      # share of strongly blue pixels in the icon: active ~0.15, grey 0.0

# Seconds in each unit the game shows, and a time like "(4h)" in OCR text.
UNIT_SECONDS = {"d": 86400, "h": 3600, "m": 60, "s": 1}
TIMER_RE = re.compile(r"\(?\s*(\d{1,2})\s*([dhms])\s*\)?")

# ---------------------------------------------------------------- timing
USE_AT = 60              # REFRESH reads (1m) or less -> use a booster
RECHECK_BEFORE = 60      # look at the timer again this long before the expected use time
READ_EVERY = 300         # the map is open anyway: re-read the timer at least this often
OUT_RETRY = 1800         # out of boosters: try the sequence again after this long (more may have been bought)
FAIL_RETRY = 180         # the sequence didn't finish: try again after this long
SCREEN_WAIT = 5.0        # seconds to wait for the Seasons screen / the booster box


# ---------------------------------------------------------------- the "Use boosters" tickbox
# The Control Panel's settings file.
CONFIG_PATH = settings.CACHE_FILE
CONFIG_KEY = "use_boosters"        # config.json: true / false (missing = true). The Control Panel's header tickbox.
_enabled_cache = {"read": 0.0, "mtime": None, "value": True, "announced": None}
log = logging.getLogger("Fo76Bot")


def enabled(path=None, now=None):
    """
    Should the bot USE S.C.O.R.E. boosters? The Control Panel's "Use boosters" tickbox (next to the boost readout)
    saves config.json "use_boosters"; the bot looks at it again whenever it is about to use one (at most every 2 s),
    so ticking / unticking works while the bot runs. Off: the timer is still read for the readout, but no booster
    is used and the map is not opened just for it. Anything unreadable = on.
    """
    now = time.time() if now is None else now
    c = _enabled_cache
    path = path or CONFIG_PATH
    if now - c["read"] >= 2.0 or c.get("path") != path:
        c["read"], c["path"] = now, path
        try:
            mtime = os.path.getmtime(path)
            if mtime != c["mtime"] or c.get("path_read") != path:
                with open(path, encoding="utf-8") as f:
                    value = json.load(f).get(CONFIG_KEY, True)
                c["value"] = value if isinstance(value, bool) else True
                c["mtime"], c["path_read"] = mtime, path
        except Exception:
            c["value"], c["mtime"] = True, None
    if c["announced"] != c["value"]:
        if c["announced"] is not None:
            log.info("S.C.O.R.E. boosters: " + ("will be used again." if c["value"] else
                                                "NOT used (tickbox off). The timer is still read."))
        c["announced"] = c["value"]
    return c["value"]


# ---------------------------------------------------------------- screen reading
def parse_timer(text):
    """'(4h)' -> (4, 3600). '(43m)' -> (43, 60). None if no time is in the text."""
    m = TIMER_RE.search(str(text or "").lower())
    if not m:
        return None
    return int(m.group(1)), UNIT_SECONDS[m.group(2)]


def parse_prompt(text):
    """
    The Seasons screen's M) prompt: {"kind": "refresh" | "use" | "boost" | None, "timer": (v, unit) | None,
    "count": n | None}. 'm) refresh (42m)' -> refresh, (42, 60). 'm) use (4)' -> use, count 4.
    """
    t = str(text or "").lower()
    kind = "refresh" if "refresh" in t else "use" if re.search(r"\buse\b|wuuse|use\s*\(", t) else \
        "boost" if "boost" in t else None
    timer = parse_timer(t) if kind != "use" else None
    count = None
    if kind == "use":
        m = re.search(r"use\s*\(?\s*(\d{1,3})", t)
        count = int(m.group(1)) if m else None
    return {"kind": kind, "timer": timer, "count": count}


def icon_active(f, region=MAP_ICON):
    """True if the lightning icon is lit (blue): a booster is running."""
    x, y, w, h = region
    a = f[y:y + h, x:x + w].astype(np.int16)
    if a.size == 0:
        return False
    return float(((a[..., 2] > 150) & (a[..., 2] - a[..., 0] > 60)).mean()) >= ICON_BLUE_MIN


def read_map_boost(f):
    """
    The boost widget on an open map frame. None if the challenge panel isn't showing (nothing learned).
    Else {"active": bool, "timer": (v, unit) | None}.
    """
    word = sv.ocr(f, MAP_BOOST_WORD, psm=7, scale=3, accept=lambda t: "boost" in t)
    if not ("boost" in word or "oost" in word):
        return None
    timer = None
    for region in (MAP_TIMER, MAP_TIMER_WIDE):
        timer = parse_timer(sv.ocr(f, region, psm=7, scale=3, accept=lambda t: parse_timer(t) is not None))
        if timer:
            break
    return {"active": bool(timer) or icon_active(f), "timer": timer}


# The map's CHALLENGES panel also shows the S.C.O.R.E. level: "RANK 188/100" and "S.C.O.R.E. 2631/3500" (the
# points into the next level). The Control Panel's Session Stats show it and how many levels this session made.
MAP_RANK = (890, 168, 150, 22)
MAP_SCORE = (890, 186, 170, 22)
RANK_RE = re.compile(r"rank\s*[:.]?\s*(\d{1,4})\s*/\s*\d+")
POINTS_RE = re.compile(r"(\d{1,5})\s*/\s*(\d{3,5})")


def parse_rank(text):
    """'rank 188/100' -> 188 (the level; /100 is only the season board's length). None if not there."""
    m = RANK_RE.search(str(text or "").lower())
    return int(m.group(1)) if m else None


def parse_points(text):
    """'s.c.o.r.e. 2631/3500' -> (2631, 3500): points into the next level / the points a level takes."""
    for a, b in POINTS_RE.findall(str(text or "").lower().replace("o", "0")):
        a, b = int(a), int(b)
        if 500 <= b <= 20000 and 0 <= a <= b:
            return a, b
    return None


def read_map_rank(f):
    """{"rank", "points", "needed"} off an open map frame (points / needed None when unreadable), or None."""
    rank = parse_rank(sv.ocr(f, MAP_RANK, psm=7, scale=3, accept=lambda t: parse_rank(t) is not None))
    if rank is None:
        return None
    pts = parse_points(sv.ocr(f, MAP_SCORE, psm=7, scale=3, accept=lambda t: parse_points(t) is not None))
    return {"rank": rank, "points": pts[0] if pts else None, "needed": pts[1] if pts else None}


def seasons_screen(f):
    """The Seasons screen is up (its title, or its M) prompt). Returns the parsed prompt, or None."""
    prompt = parse_prompt(sv.ocr(f, SEASONS_PROMPT, psm=7, scale=3,
                                 accept=lambda t: parse_prompt(t)["kind"] is not None))
    if prompt["kind"] is not None:
        return prompt
    title = sv.ocr(f, SEASONS_TITLE, psm=7, scale=2, accept=lambda t: "season" in t)
    return prompt if "season" in title else None


def booster_box(f):
    """
    A message box is up: {"text", "yes_no", "highlighted", "booster", "remaining"}; None if no box.
    yes_no = it offers Yes / No (the highlighted Yes isn't in the dark-text read, so either word counts).
    """
    box = sv.popup_box(f)
    if not box:
        return None
    text = sv.ocr(f, box, psm=6, scale=2)
    ob = sv.highlighted_option(f, box)
    hl = sv.ocr(f, ob, psm=7, scale=3, accept=lambda t: len(t) >= 2).split(" | ")[0] if ob else ""
    words = set(re.findall(r"[a-z]+", text + " " + hl))
    norm = text.replace("0", "o")
    m = re.search(r"have\s+(\d+)\s+s\.?c", norm)
    return {"text": text, "highlighted": hl, "yes_no": "yes" in words or ("no" in words and bool(hl)),
            "booster": "booster" in norm or "s.c.o.r.e" in norm, "remaining": int(m.group(1)) if m else None}


# ---------------------------------------------------------------- what the bot knows about the booster
class BoostTracker:
    """
    state: unknown (never read) | active (one is running) | inactive (none running) | out (no boosters left)
    The timer shows whole units ("(4h)" can be 4h-something), so the earliest possible end is planned for:
    expires_lo = read time + (value - 1 unit).
    """

    def __init__(self, on_change=None, clock=time.time, on_timer=None):
        """on_change(state) runs when the state changes; on_timer(seconds, read_at) on every timer read. `clock` is for
        tests.
        """
        self.state = "unknown"
        self.shown = None          # last displayed time left, in seconds (value * unit), None if not read
        self.unit = None
        self.expires_lo = None
        self.last_read = 0.0
        self.last_attempt = 0.0
        self.remaining = None      # boosters left, when a box said so
        self.on_change = on_change or (lambda state: None)
        self.on_timer = on_timer or (lambda seconds, at: None)   # time left as read (None = no timer), when read
        self.clock = clock
        self._timer_sent = None

    def _post_timer(self, now):
        """Tell the Control Panel the time left: on every read of it, and once when it goes away."""
        if self.shown is None and self._timer_sent is None:
            return
        self._timer_sent = self.shown
        try:
            self.on_timer(self.shown, now if self.shown is not None else None)
        except Exception:
            log_once.note(log, "boost-timer-post", "Couldn't post the booster timer to the Control Panel",
                          exc_info=True)

    def _set(self, state):
        """Change the state and tell on_change."""
        if state != self.state:
            self.state = state
            self.on_change(state)

    # -- reads
    def note(self, reading, now=None):
        """A read_map_boost / parse_prompt result. Returns a short description for the log, or None."""
        now = self.clock() if now is None else now
        self.last_read = now          # even a miss (panel not showing): don't look again every loop
        if reading is None:
            return None
        timer = reading.get("timer")
        active = reading.get("active", reading.get("kind") == "refresh" or bool(timer))
        if active:
            self._set("active")
            if timer:
                v, unit = timer
                self.shown, self.unit = v * unit, unit
                self.expires_lo = now + max(0, (v - 1) * unit)
                self._post_timer(now)
            return f"Score boost active ({timer[0]}{_unit_name(timer[1])} left)." if timer else \
                "Score boost active (time left not readable)."
        self.shown = self.unit = self.expires_lo = None
        self._post_timer(now)
        if self.state == "out" and now - self.last_attempt < OUT_RETRY:
            return "No score boost running (out of boosters)."
        self._set("inactive")
        return "No score boost running."

    def should_read(self, now=None):
        """The map is open: is it worth OCR-ing the boost widget now?"""
        now = self.clock() if now is None else now
        if self.state == "unknown":
            return now - self.last_read >= 20
        if now - self.last_read >= READ_EVERY:
            return True
        if self.state == "active":
            if self.expires_lo is None:
                return now - self.last_read >= 60
            return now >= self.expires_lo - USE_AT - RECHECK_BEFORE and now - self.last_read >= self._gap()
        if self.state == "inactive":
            return now - self.last_read >= 60
        return False

    def _gap(self):
        """Seconds between reads near the end: closer together the less time is left."""
        if self.shown is not None and self.shown <= 5 * 60:
            return 20
        return 60 if self.unit == 60 else 300

    def due(self, now=None):
        """Use a booster now: one is running with (1m) or less shown, or none is running (and boosters may be left)."""
        now = self.clock() if now is None else now
        if now - self.last_attempt < FAIL_RETRY:
            return False
        if self.state == "inactive":
            return True
        if self.state == "out":
            return now - self.last_attempt >= OUT_RETRY
        if self.state == "active" and self.shown is not None:
            return self.shown <= USE_AT and now - self.last_read <= 120
        return False

    def wants_look(self, now=None):
        """Waiting in an event with the map closed: open the map now to look at the timer (1 min before use)?"""
        now = self.clock() if now is None else now
        if self.state == "active" and self.expires_lo is not None:
            return now >= self.expires_lo - USE_AT - RECHECK_BEFORE and now - self.last_read >= self._gap()
        if self.state == "inactive":
            return self.due(now)
        return False

    # -- the sequence's outcome
    def attempted(self, now=None):
        """Note that the sequence was started: due() then waits FAIL_RETRY."""
        self.last_attempt = self.clock() if now is None else now

    def used(self, remaining=None, now=None):
        """A booster was used: active for about 24 h, until the timer is read again. `remaining` = boosters left, if
        known.
        """
        now = self.clock() if now is None else now
        self.remaining = remaining
        self.shown, self.unit = 24 * 3600, 3600
        self.expires_lo = now + 23 * 3600
        self.last_read = now
        self._set("active")
        self._post_timer(now)

    def ran_out(self, now=None):
        """No boosters left: don't try again for OUT_RETRY."""
        self.last_attempt = self.clock() if now is None else now
        self.remaining = 0
        self.shown = self.unit = self.expires_lo = None
        self._post_timer(self.last_attempt)
        self._set("out")


def _unit_name(unit):
    """The letter the game shows for a unit given in seconds."""
    return {86400: "d", 3600: "h", 60: "m", 1: "s"}.get(unit, "?")


# ---------------------------------------------------------------- the sequence
class BoostIO:
    """What run_sequence needs from the bot. testmain fills it in; tests give a simulated game."""
    frame = None        # () -> fresh 800x1280 RGB frame
    press = None        # (key) -> None        keys: "v", "m", "enter", "tab", "esc"
    arrow = None        # ("up" | "down") -> None
    sleep = time.sleep
    map_open = None     # () -> bool
    open_map = None     # () -> bool
    log = None          # logger


def _wait(io, test, timeout=SCREEN_WAIT, poll=0.4):
    """test(frame) until it returns something truthy, for about `timeout` seconds of polls."""
    for i in range(int(timeout / poll) + 1):
        if i:
            io.sleep(poll)
        r = test(io.frame())
        if r:
            return r
    return None


def leave_seasons(io):
    """Tab) CANCEL back to the map; Esc only if the Seasons screen is still up after two Tabs."""
    for key in ("tab", "tab", "esc"):
        io.press(key)
        io.sleep(1.0)
        if seasons_screen(io.frame()) is None:
            return True
    return False


def answer_unknown_box(io, info):
    """A box that isn't the Yes / No booster box: Enter on a highlighted button (OK), else Tab, then Esc."""
    if info.get("highlighted"):
        io.log.info(f"Booster box has one button ({info['highlighted']!r}): Enter.")
        io.press("enter")
    else:
        io.log.info("Booster box has no highlighted button: Tab.")
        io.press("tab")
    io.sleep(1.0)
    if sv.popup_box(io.frame()) is not None:
        io.press("esc")
        io.sleep(1.0)


def run_sequence(io, tracker):
    """
    Use a S.C.O.R.E. Booster (see the module doc). Returns "used", "out", "not_yet" or "failed".
    Leaves the game on the map (or in the game view if the map would not come back).
    """
    log = io.log
    tracker.attempted()
    if not io.map_open():
        log.info("Score booster: opening the map first.")
        if not io.open_map():
            log.warning("Score booster: the map would not open. Trying again later.")
            return "failed"
    log.info("Score booster: pressing V for the Seasons screen.")
    io.press("v")
    prompt = _wait(io, seasons_screen)
    if prompt is None:
        log.warning("Score booster: the Seasons screen did not open after V. Trying again later.")
        return "failed"
    if prompt["kind"] == "refresh" and prompt["timer"] and prompt["timer"][0] * prompt["timer"][1] > USE_AT:
        v, unit = prompt["timer"]
        log.info(f"Score booster: M) REFRESH reads ({v}{_unit_name(unit)}), more than 1 minute. Not yet.")
        tracker.note(prompt)
        tracker.last_attempt = 0.0       # nothing was tried: free to try again when it is really due
        leave_seasons(io)
        return "not_yet"
    shown = (f"{prompt['kind'].upper()} ({prompt['timer'][0]}{_unit_name(prompt['timer'][1])})" if prompt["timer"]
             else f"{(prompt['kind'] or 'unreadable').upper()}" + (f" ({prompt['count']})" if prompt["count"] is not None
                                                                     else ""))
    log.info(f"Score booster: on the Seasons screen, M) {shown}. Pressing M.")
    io.press("m")
    info = _wait(io, booster_box, timeout=4.0)
    if info is None:
        log.warning("Score booster: no box after M. Out of S.C.O.R.E. Boosters.")
        tracker.ran_out()
        leave_seasons(io)
        return "out"
    if not info["yes_no"]:
        log.warning(f"Score booster: the box has no Yes / No ({info['text'][:80]!r}). Out of S.C.O.R.E. Boosters.")
        tracker.ran_out()
        answer_unknown_box(io, info)
        leave_seasons(io)
        return "out"
    for _ in range(3):   # Yes is the top choice: make sure it is the highlighted one before Enter
        if "yes" in info["highlighted"] or not info["highlighted"]:
            break
        log.info(f"Score booster: {info['highlighted']!r} is highlighted, not Yes: Up.")
        io.arrow("up")
        io.sleep(0.4)
        info = booster_box(io.frame()) or info
    else:
        log.warning("Score booster: could not get Yes highlighted. Tab, trying again later.")
        io.press("tab")
        io.sleep(1.0)
        leave_seasons(io)
        return "failed"
    left = info["remaining"]
    log.info("Score booster: USE A S.C.O.R.E. BOOSTER? Yes, Enter."
             + (f" ({left} booster{'s' if left != 1 else ''} before this one.)" if left is not None else ""))
    io.press("enter")
    io.sleep(1.5)
    after = seasons_screen(io.frame())
    tracker.used(remaining=(left - 1) if left else None)
    if after and after["timer"]:
        tracker.note(after)
        log.info(f"Score booster used: M) {after['kind'].upper()} now reads "
                 f"({after['timer'][0]}{_unit_name(after['timer'][1])}).")
    else:
        log.info("Score booster used.")
    leave_seasons(io)
    if not io.map_open():
        log.info("Score booster: not back on the map after leaving the Seasons screen; the next loop sorts it out.")
    return "used"
