"""
WalkToScrapBench: get the Scrap Bot to a scrap bench on its own (Whitespring Mall power armor station).

  1. Already at a bench (a SCRAP ITEMS prompt on screen)? Done.
  2. Open the map, mouse to the bottom-right corner, LEFT CLICK -> the UniMap: Quick FT panel opens (it never
     opens without the click).
     Not open: map closed -> open it and try again; map open -> Tab, close the map, run ONE event, try again.
  3. Down x15 -> "The Whitespring North Entrance" (the highlighted row is read and corrected if it's off), Enter.
  4. "Choose a travel point for The Whitespring North Entrance": Down x1 -> "Whitespring Mall", Enter.
     Box doesn't show: Tab, look where we are, and get back to it.
     NEVER pays caps (this fast travel is free): before every Enter the screen is checked for a Pay Caps prompt;
     one on screen is declined (No / Esc) and the walk fails -> event bot.
  5. Wait for the load, then 2 s, stand up if crouching ([ HIDDEN ]: Ctrl). Walk: W 17 s, then on to the end of the hallway by the view
     (opposite Artisan's Corner, the 2nd door), D 12.7 s (workroom), W 3.3 s (chemistry station),
     D 2.2 s (power armor station).
  6. A SCRAP ITEMS prompt on screen = success. Not there: a few small steps around, looking for it after each.

Checkpoints (tests/screens, icons/walk/*.png) are only LOGGED as confirmed / unsure: lag shifts the position and
enemies can stand in the view, so the walk always finishes and only the prompt decides. Any other failure raises
WalkFailed; the Scrap Bot then falls back to the event bot.

Auto Scrap Bot: Walker(checkpoint=fn) calls fn(where) once the Whitespring Mall has loaded, after every walk leg
(hallway, workroom, chemistry station, power armor station) and after an event the walk had to run. fn looks at
the starred friend and raises (scrapbot.FriendBack) to stop the walk when he is back; otherwise the walk goes on.
"""
import ctypes
import os
import re
import time
from difflib import SequenceMatcher

import numpy as np

try:
    import cv2
except ImportError:
    cv2 = None

try:
    import testmain as tm
except ImportError:          # compile.py renames testmain.py to fo76_bot_module.py in the build
    import fo76_bot_module as tm
import scrap_vision as sv
import gamewin
import pause_control

logger = tm.logger
inputs = tm.inputs

DOWNS_TO_NORTH_ENTRANCE = 15
UNIMAP_TITLE_REGION = (1040, 125, 240, 40)      # "UniMap: Quick FT"
UNIMAP_PANEL_X = (1045, 1245)                   # x range of the panel rows (highlight bar search)
UNIMAP_OPEN_WAIT = 4.0
UNIMAP_TRIES = 5                                # UniMap never opens after this many rounds (events between) -> give up
# The panel's location rows in order: used to correct the selection if Down x15 landed a row or two off
UNIMAP_LOCATIONS = ["vault 76", "the whitespring resort", "the whitespring north entrance", "foundation",
                    "the crater", "fort atlas", "the rusty pick", "nuka-world on tour", "the rose room"]
TARGET_ROW = "the whitespring north entrance"
FT_BOX_WAIT = 5.0
LOAD_TIMEOUT = 90
AFTER_LOAD_WAIT = 2.0
# The hallway leg is walked SHORT on the clock, then finished on the view (seek_hallway_end): on 2026-10-09 the full
# 19.5 s ended ~3 s of walking short (a slow load-in, ghosts in the way), opposite Studio 58, the FIRST door on the
# right, so the D leg went into the wrong shop. The bench is through Artisan's Corner, the SECOND door.
HALLWAY_TIMED = 17.0
# Timed from a video of a human standing walk (frame-by-frame motion, W/D speed identical to the bot's): hallway W
# ~19.8 s, D ~12.7 s, then W ~3.3 s toward the Chemistry Station sign, D ~2.2 s -> POWER ARMOR STATION prompt.
# The old D 16 s ran the bot ~3 s past where the human stopped (it ended pressed against the counter / wall), so the
# last two legs then walked into the wall and never reached the bench.
WALK = [("W", HALLWAY_TIMED, "ws_hallway", "hallway"), ("D", 12.7, "ws_workroom", "workroom"),
        ("W", 3.3, "ws_chemistry", "chemistry station"), ("D", 2.2, "ws_power_armor_station", "power armor station")]
NUDGES = [("D", 0.3), ("D", 0.3), ("A", 0.9), ("A", 0.3), ("W", 0.3), ("S", 0.6), ("D", 0.6)]
PROMPT_WATCH_LEGS = 2       # the last legs (chemistry station, power armor station) stop as soon as the prompt is up
PROMPT_SETTLE_WAIT = 2.5    # after the walk: seconds to keep looking for the prompt before any small step
PROMPT_NUDGE_WAIT = 1.0     # after each small step
CHECKPOINT_MATCH = 0.70     # template search score: same spot >= ~0.85 even shifted; another room <= ~0.55
EVENT_TIMEOUT = 30 * 60     # "run one event": give up waiting for it to finish after this long
TPL_REGION = (460, 150, 360, 320)    # where the checkpoint crops were cut from (1280x800)
SEARCH_REGION = (250, 40, 780, 620)  # where they are looked for (no quest tracker / team panel / bottom HUD)
SCALES = (0.85, 0.93, 1.0, 1.08, 1.17)
# The hallway mark (icons/walk/ws_hallway.png = tests/screens/WsHallwayCheckpoint.png): where the hallway leg must
# END. The bot used to walk past it, and the loose 5-scale match still said "confirmed" (a view a few metres too far
# scored 0.73 > 0.70). Matched TIGHT here (at the mark 0.96, too far 0.67, hallway start 0.55), and if the leg ends
# off the mark the bot walks BACK in short steps until it matches (forward instead if it turns out to be short).
HALLWAY_SCALES = (0.96, 1.0, 1.04)
HALLWAY_MATCH = 0.80
HALLWAY_STEP = 0.3          # seconds per step
HALLWAY_BACK_STEPS = 14
HALLWAY_FWD_STEPS = 10
# OFF: the W leg's time is what places the bot, the hallway view is only LOGGED. The seek used to run on every walk:
# the leg ended in the right spot, the tight match scored it 0.68-0.78 (under HALLWAY_MATCH = 0.80, because enemies,
# ghosts and lag move the score by 0.1+ with the bot standing still), so the bot "corrected" itself 1.5 s forward and
# every later leg started from the wrong place. Turn it on only if a score that separates "on the mark" from "past
# it" is ever found; the seek itself (settle_on_hallway_mark) and its tests are kept.
HALLWAY_SETTLE = False


class WalkFailed(Exception):
    """WalkToScrapBench could not get to a bench: fall back to running events."""


# ---------------------------------------------------------------- screen reading (frames are 800x1280 RGB arrays)
def frame():
    tm.invalidate_frame()
    return sv.to_frame(tm.grab_frame())


def bench_prompt(f=None):
    """A SCRAP ITEMS prompt (workbench, power armor station ...) is on screen."""
    return sv.workbench_prompt_visible(frame() if f is None else f)


def unimap_open(f):
    t = sv.ocr(f, UNIMAP_TITLE_REGION, psm=7, scale=3)
    return "quick" in t or "unimap" in t or "unmap" in t


def unimap_selected(f):
    """Text of the highlighted UniMap row, or ''."""
    x0, x1 = UNIMAP_PANEL_X
    rows = np.where(sv.highlight_mask(f[:, x0:x1]).sum(axis=1) >= 100)[0]
    if not len(rows):
        return ""
    top, bottom = int(rows.min()), int(rows.max())
    if bottom - top > 40:     # more than one bar-like band: take the first one
        bottom = top + 20
    return sv.ocr(f, (x0 + 5, top - 2, x1 - x0 - 10, bottom - top + 5), psm=7, scale=3).split(" | ")[0]


def row_offset(selected):
    """Rows from the selected UniMap location to the target (+ = press Down). None if the row isn't a known one."""
    sel = " ".join(re.sub(r"[^a-z0-9\- ]", " ", str(selected).lower()).split())
    best, best_i = 0.0, None
    for i, name in enumerate(UNIMAP_LOCATIONS):
        r = SequenceMatcher(None, sel, name).ratio()
        if r > best:
            best, best_i = r, i
    if best < 0.8:
        return None
    return UNIMAP_LOCATIONS.index(TARGET_ROW) - best_i


def ft_box(f):
    """'whitespring' travel point box: (box text, highlighted option text) or None."""
    box = sv.popup_box(f)
    if not box:
        return None
    text = sv.ocr(f, box, psm=6, scale=2)
    if "travel point" not in text and "whitespring" not in text:
        return None
    ob = sv.highlighted_option(f, box)
    return text, (sv.ocr(f, ob, psm=7, scale=3).split(" | ")[0] if ob else "")


_templates = {}


def _template(name):
    if name not in _templates:
        from PIL import Image
        path = tm.resource_path(os.path.join("icons", "walk", f"{name}.png"))
        _templates[name] = cv2.cvtColor(np.asarray(Image.open(path).convert("RGB")), cv2.COLOR_RGB2GRAY)
    return _templates[name]


def checkpoint_score(f, name, scales=SCALES):
    """How well the view matches a checkpoint: its reference crop searched over the scene, 5 scales, at 1/4 size."""
    t = _template(name)
    x, y, w, h = SEARCH_REGION
    s = cv2.cvtColor(np.ascontiguousarray(f[y:y + h, x:x + w]), cv2.COLOR_RGB2GRAY)
    s = cv2.resize(s, (w // 4, h // 4), interpolation=cv2.INTER_AREA)
    best = -1.0
    for sc in scales:
        tt = cv2.resize(t, (int(t.shape[1] * sc / 4), int(t.shape[0] * sc / 4)), interpolation=cv2.INTER_AREA)
        best = max(best, float(cv2.matchTemplate(s, tt, cv2.TM_CCOEFF_NORMED).max()))
    return best


def hallway_score(f=None):
    """How well the view matches the hallway mark, matched tight (a view a few metres off scores well under)."""
    return checkpoint_score(frame() if f is None else f, "ws_hallway", HALLWAY_SCALES)


# ---------------------------------------------------------------- the end of the hallway (where the W leg must stop)
# icons/walk/ws_hallway_end.png: the view at the exact spot the W leg must end (opposite Artisan's Corner, the
# SECOND door on the right), cut from a video of a walk that reached the bench. Compared WITHOUT a scale search (the
# checkpoints above search 5 scales, so a view 3 m short still scores 0.6-0.7 and can't tell the two doors apart):
# one step off and the score falls away fast (on the spot 0.9-1.0, 1 s of walking short ~0.75, 3 s short ~0.4).
HALLWAY_END_REGION = (320, 60, 620, 470)   # x, y, w, h it was cut from: no quest list, team panel or bottom HUD
HALLWAY_END_SHIFT = 8                      # px (at 1/4 size) of sideways / up-down give in the comparison
HALLWAY_END_GOOD = 0.88                    # this close: on the spot, stop at once
HALLWAY_END_MIN_PEAK = 0.50                # a peak lower than this is not the spot (still far short): keep walking
HALLWAY_END_DROP = 0.08                    # fallen this far below the best so far: the best spot is behind us
HALLWAY_SEEK_STEP = 0.4                    # seconds of W per step
HALLWAY_SEEK_MAX_STEPS = 18                # 7.2 s of extra walking at most (the worst seen: ~3 s short)
HALLWAY_BLIND_STEPS = 6                    # view never matched: 6 x 0.4 s past the 17 s leg = the human's 19.5 s
HALLWAY_SEEK_BACK_STEPS = 8               # ended past the spot: look this far back
HALLWAY_SEEK = True


def _end_gray(f):
    x, y, w, h = HALLWAY_END_REGION
    g = cv2.cvtColor(np.ascontiguousarray(np.asarray(f)[y:y + h, x:x + w, :3]), cv2.COLOR_RGB2GRAY)
    return cv2.resize(g, (w // 4, h // 4), interpolation=cv2.INTER_AREA).astype(np.float32)


def hallway_end_score(f=None):
    """How close the view is to the exact end of the hallway leg (1.0 = the reference view)."""
    f = frame() if f is None else f
    if "ws_hallway_end" not in _templates:
        t = _template("ws_hallway_end")
        m = HALLWAY_END_SHIFT
        t4 = cv2.resize(t, (t.shape[1] // 4, t.shape[0] // 4), interpolation=cv2.INTER_AREA).astype(np.float32)
        _templates["ws_hallway_end_4"] = t4[m:-m, m:-m]
    return float(cv2.matchTemplate(_end_gray(f), _templates["ws_hallway_end_4"], cv2.TM_CCOEFF_NORMED).max())


def seek_hallway_end(press, score, log=None, step=HALLWAY_SEEK_STEP, max_steps=HALLWAY_SEEK_MAX_STEPS):
    """
    After the (deliberately short) timed W leg: W a step at a time while the view comes closer to the end-of-hallway
    reference, stop on its peak. Walked past the peak -> S back to the best step. press(key, secs) walks,
    score() reads the view. Returns (best score, steps forward from where the leg ended).
    """
    log = log or (lambda m: None)
    pos = 0
    first = score()
    best = (first, 0)
    log(f"Hallway end: match {first:.2f} after the timed W leg.")
    if first >= HALLWAY_END_GOOD:
        return best
    below = 0
    for _ in range(max_steps):
        press("W", step)
        pos += 1
        sc = score()
        if sc > best[0]:
            best, below = (sc, pos), 0
        if sc >= HALLWAY_END_GOOD:
            log(f"Hallway end: on the spot after {pos} step(s) (match {sc:.2f}).")
            return sc, pos
        if best[0] >= HALLWAY_END_MIN_PEAK and sc < best[0] - HALLWAY_END_DROP:
            below += 1
            if below >= 2:      # two steps in a row clearly worse: the peak is behind
                break
        else:
            below = 0
    if best[0] < HALLWAY_END_MIN_PEAK:
        # nothing ever looked like the end of the hallway (someone standing in the view?): don't trust the view, go
        # by the clock the human walk gave (19.5 s in all), from where the timed leg ended
        want = HALLWAY_BLIND_STEPS
        log(f"Hallway end: the view never matched (best {best[0]:.2f}; blocked?). Going by time: "
            f"{want} step(s) past the timed leg.")
        if pos > want:
            press("S", step * (pos - want))
        elif pos < want:
            press("W", step * (want - pos))
        return best[0], want
    back = pos - best[1]
    if back > 0:
        log(f"Hallway end: best spot was {back} step(s) back (match {best[0]:.2f}). Walking back.")
        press("S", step * back)
        pos = best[1]
    if best[1] == 0 and best[0] >= HALLWAY_END_MIN_PEAK and pos == 0:
        # Never better than where the leg ended: maybe it ended PAST the spot. Look behind, a step at a time.
        for i in range(1, HALLWAY_SEEK_BACK_STEPS + 1):
            press("S", step)
            sc = score()
            if sc >= HALLWAY_END_GOOD:
                log(f"Hallway end: on the spot {i} step(s) back (match {sc:.2f}).")
                return sc, -i
            if sc > best[0]:
                best = (sc, -i)
            elif sc < best[0] - HALLWAY_END_DROP:
                break
        fwd = best[1] + i
        if fwd > 0:
            press("W", step * fwd)
    log(f"Hallway end: stopping at the best spot found (match {best[0]:.2f}, {best[1]:+d} step(s)).")
    return best


HUD_WORDS = ("stimpak", "treasury", "local:", "xp:", "lvl", "score:", "superstim")
LOAD_HUD_READS = 3          # HUD text on this many reads in a row (no loading screen, no map) = loaded in
LOAD_HUD_MIN_SECONDS = 8    # ...and at least this long after the travel was chosen (the old world's HUD before it)


def hud_in_world(words):
    """The normal game HUD is on screen (2+ of its words), so this is the world, not a loading screen or a menu."""
    text = " ".join(str(w).lower() for w in (words or []))
    return sum(1 for w in HUD_WORDS if w in text) >= 2


def log_checkpoint(name, label):
    score = checkpoint_score(frame(), name)
    verdict = "confirmed" if score >= CHECKPOINT_MATCH else "NOT confirmed (lag / enemies in view?), carrying on"
    logger.info(f"Walk checkpoint '{label}': {verdict} (match {score:.2f}).")
    return score >= CHECKPOINT_MATCH


# ---------------------------------------------------------------- input
CORNER = (1276, 796)        # just inside the game window's bottom-right corner (client coordinates)
CORNER_PUSHES = 10          # relative moves that push the game's own map cursor into that corner
CORNER_PUSH = 60            # px per push


def mouse_to_corner():
    """
    Cursor to the bottom-right corner of the game window. MUST be called inside gamewin.cursor_in_game() (the
    clip that keeps the Windows cursor in the window), with the click in the same block.
    The old way (SetCursorPos(1279, 799) assuming the game at 0,0, then a +1 px nudge) put the cursor one pixel
    PAST the window, or anywhere at all with the game somewhere else: the click went to the desktop, so UniMap
    never opened (it only worked while Steam streaming captured the cursor). Now: a point a few pixels inside,
    measured from wherever the window really is, then relative pushes toward the corner, which move the game's
    own cursor too and can't leave the window while the clip is on.
    """
    try:
        gamewin.set_cursor_client(*CORNER)
        for _ in range(CORNER_PUSHES):
            inputs.move_mouse(CORNER_PUSH, CORNER_PUSH)
            time.sleep(0.02)
        if not gamewin.cursor_inside_game():
            logger.warning("Mouse ended outside the game window: putting it back inside.")
            gamewin.set_cursor_client(*CORNER)
    except Exception as e:
        logger.warning(f"Could not move the mouse: {e}")


def caps_prompt(f=None):
    """A Pay Caps / caps prompt is on screen: by image (testmain's checks), or a message box mentioning caps."""
    if tm.caps_prompt_visible():
        return True
    f = frame() if f is None else f
    box = sv.popup_box(f)
    return bool(box) and "caps" in sv.ocr(f, box, psm=6, scale=2)


def refuse_caps(where):
    """Decline the prompt (never Yes) and give up the walk: this fast travel is free, so a price means wrong place."""
    logger.warning(f"Pay Caps prompt {where}. The bot never spends caps: declining and giving up the walk.")
    tm.decline_pay_caps()
    if caps_prompt():
        inputs.press("ESC", 0.1)
        time.sleep(0.8)
    raise WalkFailed("a Pay Caps prompt appeared (declined; the bot never spends caps)")


def enter(where):
    """Enter, but never onto a caps prompt."""
    if caps_prompt():
        refuse_caps(f"before Enter ({where})")
    key("ENTER", wait=0.5)


def key(name, hold=0.08, wait=0.3):
    inputs.press(name, hold)
    time.sleep(wait)


def arrow(name, n=1, gap=0.15):
    for _ in range(n):
        inputs.arrow(name)
        time.sleep(gap)


# ---------------------------------------------------------------- the protocol
class Walker:
    def __init__(self, run_event, status=None, checkpoint=None):
        self.run_event = run_event      # callable: run ONE event in the event bot (see scrapbot.run_one_event)
        self.status = status or (lambda msg: None)
        self.checkpoint = checkpoint    # Auto Scrap Bot: fn(where) -> may raise to stop the walk (friend is back)

    def friend_checkpoint(self, where):
        if self.checkpoint is not None:
            self.checkpoint(where)
            tm.switch_to_application(open_if_not_found=False)

    def run(self):
        """True once a SCRAP ITEMS prompt is on screen. Raises WalkFailed if it can't get there."""
        tm.switch_to_application(open_if_not_found=False)
        if bench_prompt():
            logger.info("WalkToScrapBench: already at a bench (SCRAP ITEMS prompt on screen).")
            return True
        self.status("Walking to the Whitespring Mall scrap bench.")
        logger.info("WalkToScrapBench: no bench here. Fast travelling to the Whitespring Mall.")
        for attempt in range(1, 4):
            self.open_unimap()
            self.select_north_entrance()
            if self.choose_mall():
                break
            logger.warning(f"WalkToScrapBench: travel point box not reached (attempt {attempt}/3).")
        else:
            raise WalkFailed("never got to the Whitespring travel point box")
        self.wait_loaded()
        self.friend_checkpoint("loaded in at the Whitespring Mall")
        return self.walk()

    # -- the hallway mark
    def walk_watching(self, k, secs):
        """Hold k for secs, looking for the SCRAP ITEMS prompt every 0.2 s; let go as soon as it shows. True if it did."""
        codes = getattr(inputs, "scan_codes", None)
        if not codes or not hasattr(inputs, "press_key"):
            inputs.press(k, secs)            # an input layer without separate key down / up: walk the leg, then look
            return False
        code = codes[k.upper()]
        return bool(pause_control.hold(lambda: inputs.press_key(code), lambda: inputs.release_key(code), secs,
                                       stop=lambda: bench_prompt()))

    @staticmethod
    def prompt_soon(wait=PROMPT_SETTLE_WAIT):
        """The prompt fades in a moment after the character stops: look a few times before deciding it isn't there."""
        end = time.time() + wait
        while True:
            if bench_prompt():
                return True
            if time.time() >= end:
                return False
            time.sleep(0.25)

    def finish_hallway(self):
        """The timed W leg stops short on purpose: step on (or back) until the view is the end of the hallway."""
        def press(k, secs):
            inputs.press(k, secs)
            time.sleep(0.3)        # let the view settle before it is read
        return seek_hallway_end(press, hallway_end_score, log=logger.info)

    def settle_on_hallway_mark(self):
        """
        End the hallway leg ON the mark (WsHallwayCheckpoint). Off it: walk BACK (S) a step at a time until the view
        matches. If going back only makes it worse, the leg was short: walk forward (W) instead. Never matched:
        stop at the best-looking spot seen. True if the mark was matched.
        """
        score = hallway_score()
        if score >= HALLWAY_MATCH:
            logger.info(f"Walk checkpoint 'hallway': on the mark (match {score:.2f}).")
            return True
        logger.info(f"Walk checkpoint 'hallway': not on the mark (match {score:.2f}). Walked past it? "
                    "Walking back until it matches.")
        pos, best, prev, worse = 0, (score, 0), score, 0
        for i in range(1, HALLWAY_BACK_STEPS + 1):
            inputs.press("S", HALLWAY_STEP)
            time.sleep(0.35)
            pos -= 1
            sc = hallway_score()
            if sc > best[0]:
                best = (sc, pos)
            if sc >= HALLWAY_MATCH:
                logger.info(f"Back on the hallway mark after {i} step(s) back (match {sc:.2f}).")
                return True
            worse = worse + 1 if sc < prev - 0.02 else 0
            prev = sc
            if worse >= 3 and best[1] == 0:
                break                         # worse the further back: the leg was short, not long
        if best[1] == 0:
            logger.info("Going back only made it worse: the hallway leg was short. Walking forward instead.")
            inputs.press("W", HALLWAY_STEP * -pos)
            time.sleep(0.35)
            pos = 0
            for i in range(1, HALLWAY_FWD_STEPS + 1):
                inputs.press("W", HALLWAY_STEP)
                time.sleep(0.35)
                pos += 1
                sc = hallway_score()
                if sc > best[0]:
                    best = (sc, pos)
                if sc >= HALLWAY_MATCH:
                    logger.info(f"On the hallway mark after {i} step(s) forward (match {sc:.2f}).")
                    return True
        d = best[1] - pos
        if d:
            inputs.press("W" if d > 0 else "S", HALLWAY_STEP * abs(d))
            time.sleep(0.35)
        logger.info(f"Hallway mark never matched (best {best[0]:.2f}): carrying on from the best-looking spot.")
        return False

    # -- UniMap
    def open_unimap(self):
        for round_ in range(1, UNIMAP_TRIES + 1):
            if not tm.map_visible():
                if not tm.open_map():
                    raise WalkFailed("the map would not open")
            tm.switch_to_application(open_if_not_found=False)   # the click must land in the game
            with gamewin.hold_focus(), gamewin.cursor_in_game():   # cursor can't leave the window till the click
                mouse_to_corner()
                time.sleep(0.3)
                if gamewin.cursor_inside_game():
                    inputs.left_click()  # UniMap's Quick FT panel only opens on a left click there
                else:
                    logger.warning("Mouse isn't over the game window: not clicking (it would hit the desktop).")
            end = time.time() + UNIMAP_OPEN_WAIT
            while time.time() < end:
                time.sleep(0.4)
                if unimap_open(frame()):
                    logger.info("UniMap Quick FT panel is open.")
                    return True
            if not tm.map_visible():
                logger.info("UniMap didn't open and the map closed: opening the map again.")
                continue
            logger.info(f"UniMap didn't open (round {round_}/{UNIMAP_TRIES}): Tab, close the map, run one event, "
                        "then try again.")
            key("TAB", wait=1.0)
            if tm.map_visible():
                tm.close_map()
            self.run_event()
            self.friend_checkpoint("after running an event")
        raise WalkFailed(f"UniMap's Quick FT panel never opened ({UNIMAP_TRIES} rounds)")

    def select_north_entrance(self):
        arrow("down", DOWNS_TO_NORTH_ENTRANCE)
        time.sleep(0.4)
        for _ in range(3):
            sel = unimap_selected(frame())
            off = row_offset(sel) if sel else None
            if off == 0:
                logger.info("UniMap: The Whitespring North Entrance is selected.")
                return True
            if off is None:
                logger.warning(f"UniMap: selected row reads {sel!r}; pressing Enter anyway (the box is checked next).")
                return False
            logger.info(f"UniMap: selected row is {sel!r}, {abs(off)} row(s) {'above' if off > 0 else 'below'} "
                        "the target. Correcting.")
            arrow("down" if off > 0 else "up", abs(off))
            time.sleep(0.3)
        return False

    # -- the travel point box
    def choose_mall(self):
        enter("on The Whitespring North Entrance")
        box = self.wait_ft_box()
        if box is None and caps_prompt():
            refuse_caps("instead of the travel point box")
        if box is None:
            logger.info("No travel point box: Tab, then looking where we are.")
            key("TAB", wait=1.0)
            return False
        text, opt = box
        if "north entrance" not in text:
            logger.warning(f"Travel point box is not for the North Entrance ({text!r}): backing out.")
            key("TAB", wait=1.0)
            return False
        arrow("down", 1)
        time.sleep(0.4)
        box = ft_box(frame())
        opt = box[1] if box else ""
        if "mall" not in opt:
            logger.info(f"Highlighted travel point reads {opt!r}, not Whitespring Mall. Down once more.")
            arrow("down", 1)
            time.sleep(0.4)
            box = ft_box(frame())
            if not box or "mall" not in box[1]:
                key("TAB", wait=1.0)
                return False
        logger.info("Whitespring Mall selected. Enter.")
        tm.loading_ctx.note_intent(None, None, "travel")   # this load is not an event
        enter("on Whitespring Mall")
        time.sleep(0.5)
        if caps_prompt():
            refuse_caps("after choosing Whitespring Mall")
        return True

    def wait_ft_box(self):
        end = time.time() + FT_BOX_WAIT
        while time.time() < end:
            time.sleep(0.4)
            box = ft_box(frame())
            if box:
                return box
        return None

    # -- the load
    def wait_loaded(self):
        logger.info("Waiting for the Whitespring Mall to load.")
        started = time.time()
        end = started + LOAD_TIMEOUT
        seen_loading, quiet, hud_reads = False, 0, 0
        while time.time() < end:
            time.sleep(1.0)
            if caps_prompt():
                refuse_caps("while waiting for the load")
            words = tm.read_screen_words()
            if tm.loading_now(words) or tm.is_fast_travelling(words):
                seen_loading, quiet = True, 0
                tm.watch_loading(True, words)
                continue
            if tm.map_visible():
                quiet = 0
                continue
            quiet += 1
            matched = checkpoint_score(frame(), "ws_loaded_in") >= CHECKPOINT_MATCH
            hud = hud_in_world(words)
            hud_reads = hud_reads + 1 if hud else 0
            # Backup when the view can't be matched (another player standing right in front of the camera): the HUD
            # text (LVL / XP / Stimpaks / Treasury notes / Local time) says we are in the world, not on a load.
            by_hud = hud_reads >= LOAD_HUD_READS and time.time() - started >= LOAD_HUD_MIN_SECONDS
            if matched or (seen_loading and quiet >= 2) or by_hud:
                how = ("view confirmed" if matched else "view unsure" if seen_loading
                       else "the view is blocked, but the HUD says we're in the world")
                logger.info(f"Loaded in at the Whitespring Mall ({how}). Waiting {AFTER_LOAD_WAIT:.0f}s, then walking "
                            "anyway.")
                tm.watch_loading(False)
                time.sleep(AFTER_LOAD_WAIT)
                return True
        raise WalkFailed("the Whitespring Mall never finished loading")

    # -- the walk
    def walk(self):
        tm.switch_to_application(open_if_not_found=False)
        with gamewin.hold_focus():     # Background Mode: keep one borrowed focus for the whole route
            tm.stand_up()              # crouched ([ HIDDEN ]) the timed legs fall short and the bench is missed
            for i, (k, secs, ref, label) in enumerate(WALK):
                logger.info(f"Walking: {k} for {secs}s (to the {label}).")
                if i >= len(WALK) - PROMPT_WATCH_LEGS:
                    # the bench is close: watch for its prompt while walking, and stop the moment it is up
                    if self.walk_watching(k, secs):
                        logger.info(f"WalkToScrapBench: SCRAP ITEMS prompt came up while walking to the {label}. "
                                    "Stopped there: at the bench.")
                        return True
                else:
                    inputs.press(k, secs)
                time.sleep(0.5)
                if ref == "ws_hallway" and HALLWAY_SEEK:
                    self.finish_hallway()              # on to the exact spot opposite Artisan's Corner
                    log_checkpoint(ref, label)
                elif ref == "ws_hallway" and HALLWAY_SETTLE:
                    self.settle_on_hallway_mark()      # walked past it? back up until the view matches
                else:
                    log_checkpoint(ref, label)         # logged only: the leg's time places the bot
                self.friend_checkpoint(f"walk checkpoint: {label}")
            if self.prompt_soon():
                logger.info("WalkToScrapBench: SCRAP ITEMS prompt on screen. At the bench.")
                return True
            logger.info("No SCRAP ITEMS prompt yet: small steps around the station.")
            for k, secs in NUDGES:
                if bench_prompt():             # it may come up late: never step away from a prompt that is there
                    logger.info("WalkToScrapBench: SCRAP ITEMS prompt on screen. At the bench.")
                    return True
                inputs.press(k, secs)
                time.sleep(0.5)
                if self.prompt_soon(PROMPT_NUDGE_WAIT):
                    logger.info(f"WalkToScrapBench: SCRAP ITEMS prompt on screen after a small step ({k}). "
                                "At the bench.")
                    return True
        try:
            os.makedirs("debug", exist_ok=True)
            from PIL import Image
            Image.fromarray(frame()).save(os.path.join("debug", "walk_no_prompt.png"))
        except Exception:
            pass
        raise WalkFailed("walked the route but no SCRAP ITEMS prompt appeared (see debug/walk_no_prompt.png)")
