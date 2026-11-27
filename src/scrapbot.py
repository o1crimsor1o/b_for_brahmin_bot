"""
Scrap Bot. Started from the Control Panel's "Start Scrap Bot" button, or by the event bot itself as the Auto Scrap Bot
(the starred friend is private / offline: see auto_run at the bottom).

The player stops the event bot, walks to any workbench and opens the scrap menu (R) SCRAP ITEMS), then presses
Start Scrap Bot. For each selected tab, in order (Armor, then Weapons, by default):

  1. Go to the tab with Z / C (the menu always opens on NEW; the selected tab is read from the yellow box and its
     label, the same "which tab is selected, how far to the target" logic as the social menu).
  2. Press Q until the hint bar shows the wanted sort (Control Panel > Scrap Bot > Sort order). Default = Auto: Q)
     SORT (WT) when the character carries more than 1799 (the weight footer "2314/380": heaviest items first, so
     the weight drops fastest), else Q) SORT (LOCK), which groups locked items together (fastest skipping).
  3. Top of the list: the bot only ever goes down, so it must start on the first row. Switching tab (Z then C, or C
     then Z) puts the selection on the top row by itself, so no Up presses are needed: arriving on the tab by Z / C
     with the sort already right is already the top, and otherwise (the sort had to be changed with Q, which can
     move the highlight, or the tab was already selected) the bot presses Z then C to get back there. Up bursts are
     only a fallback. The end of the list ends the tab.
  4. Loop on the selected row:
       locked (hint bar shows L) UNLOCK), or a CLEAR list-row reading that is on the DO NOT SCRAP list / starts
       with one of the "Mods to skip"            -> Down (skip it). If Down no longer changes the list, the tab is done.
       anything else                             -> Space. The SCRAP THIS ITEM? box names the item: it is checked
                                                    again against both lists (the list row can be half hidden by the
                                                    HUD team panel), then Space) SCRAP or Tab) CANCEL + Down.
       no box after Space                        -> look again first: a locked row (the list had not finished
                                                    refreshing after the last scrap) is just skipped, a row that is a
                                                    different item now is just looked at again. Only when the same
                                                    unlocked item still gives no box is the table bugged: Esc, R,
                                                    confirm the scrap menu is open again, back to the same tab,
                                                    re-sort, Z then C to the top, carry on. An item that does this
                                                    twice is skipped for the rest of the run.
       a box already up (left from before)       -> decided the same way before anything else is pressed.
  4b. Speed: once an unlocked row has been seen (Sort LOCK puts locked rows first), a row protected by NAME is skipped
      without reading the hint bar, and a "Mods to skip" group is jumped through in bursts (see gallop).
  5. When every selected tab only has locked / protected items left: Esc out of the menu and exit with code 0.
     The Control Panel sees exit code 0 and starts the event bot with the settings in the panel at that moment.

Not at a bench when started: WalkToScrapBench (walk_to_bench.py) fast travels to the Whitespring Mall with UniMap
and walks to the power armor station. If that fails, exit code 3 and the Control Panel runs the event bot instead.

Exit codes: 0 = finished (event bot starts), 3 = couldn't reach a bench (event bot starts), 2 = stopped for a
reason the player must fix (message in scrap_status.json and the log), 1 = crashed. F5 kills the process like the event bot (no event bot start).

Auto Scrap Bot (auto_run): the EVENT bot runs this same Scrap Bot in its own process when the starred friend is read
as private / offline. It then looks for him (testmain.scrap_friend_check, the social menu): once the Whitespring
Mall has loaded, at every walk checkpoint, after an event run by the walk, and every SCRAP_FRIEND_CHECK_SECONDS
(7 s) while scrapping (Ctrl+Tab opens and closes the social menu over the scrap menu). Online or in our server ->
FriendBack: the scrap menu is closed and the event bot takes over (joining him if he is online). Otherwise the
scrap run simply carries on. auto_run never exits the process; it returns what happened.
"""
import json
import os
import re
import sys
import time
from collections import defaultdict
from difflib import SequenceMatcher

try:
    import testmain as tm
except ImportError:          # compile.py renames testmain.py to fo76_bot_module.py in the build
    import fo76_bot_module as tm
import live_status
import readtext
import scrap_db
import todd
import scrap_vision as sv
import walk_to_bench

logger = tm.logger
inputs = tm.inputs

STATUS_FILE = "scrap_status.json"
TAB_ORDER_DEFAULT = ["armor", "weapons"]
# Sort preference (Control Panel > Scrap Bot). "auto" picks WT when the character is heavy, else LOCK.
SORT_PREFS = ("auto", "lock", "wt", "stack wt", "val", "default")
DEFAULT_SORT = "auto"
DEFAULT_WEIGHT_LIMIT = 1799   # auto: carrying MORE than this (the "1799" of "1799/380") -> sort by weight
SCRAPPABLE_TABS = ("armor", "weapons", "apparel")   # tabs the panel offers

KEY_GAP = 0.35            # seconds between Z / C / Q presses
UP_RESET_PRESSES = 20
TOP_BURST = 10            # Up presses per burst while going to the top of a long list
TOP_MAX_BURSTS = 120      # 1200 rows: far more than any tab holds
POPUP_WAIT = 1.5          # seconds to wait for the SCRAP THIS ITEM? box after Space
POPUP_CLOSE_WAIT = 3.0    # seconds to wait for the box to close after Space) SCRAP / Tab) CANCEL
POLL = 0.05               # seconds between screen checks while waiting
EVENT_CHECK_SECONDS = getattr(tm, "SCRAP_EVENT_CHECK_SECONDS", 60)   # Auto Scrap Bot: look at the event list this often
FRIEND_CHECK_SECONDS = getattr(tm, "SCRAP_FRIEND_CHECK_SECONDS", 7)   # Auto Scrap Bot: social menu check this often
MENU_OPEN_WAIT = 6.0      # seconds to wait for the scrap menu after R
FAILS_BEFORE_SKIP = 2     # an item that bugs the table this many times is skipped for the rest of the run
MAX_REOPENS = 6           # Esc + R this many times IN A ROW with nothing scrapped in between -> give up
LATE_CLOSE_WAIT = 3.0     # a box still up after its wait: look this much longer before calling the table stuck
LOCK_BURST = 10           # Downs per burst through the locked block (Sort LOCK puts every locked row first)
SKIP_BURST_GAP = 0.06      # s between the Downs of a skip_ahead burst
GALLOP_BURST = 6          # rows jumped per burst through a "Mods to skip" group (see gallop)
MAX_ACTIONS_PER_TAB = 2000
LIST_SETTLE_WAIT = 1.6    # after a scrap: wait at most this long for the list to show the next item (it redraws late)
RESETS_IN_A_ROW = 2       # selection resets with no scrap in between: after this many, scrap anyway (never loop)
MAX_TAB_ROUNDS = 4


def clean_sort(value):
    """A sort preference from the Control Panel / config.json -> one of SORT_PREFS (bad / missing = auto)."""
    v = " ".join(str(value or "").lower().replace("_", " ").split())
    return v if v in SORT_PREFS else DEFAULT_SORT


def clean_weight_limit(value):
    """The auto sort's weight limit -> a whole number >= 0 (bad / missing = 1799)."""
    try:
        n = int(float(str(value).strip().replace(",", "").replace(" ", "")))   # "1,799" = 1799 (thousands comma)
    except (TypeError, ValueError):
        return DEFAULT_WEIGHT_LIMIT
    return n if n >= 0 else DEFAULT_WEIGHT_LIMIT


class StopScrap(Exception):
    """Stop with exit code 2 and this message (something the player has to look at)."""


class FriendBack(Exception):
    """Auto Scrap Bot: the starred friend is online / in our server. Stop scrapping and go back to events."""

    def __init__(self, state, where):
        super().__init__(f"starred friend is {state} ({where})")
        self.state = state


class EventUp(Exception):
    """Auto Scrap Bot: an event is running. Stop scrapping and let the event bot join it."""

    def __init__(self, where):
        super().__init__(f"an event is running ({where})")
        self.state = "event"


EVENT_POLL_GAP = 0.25
LOCK_IN_RETRY_WAIT = 20      # Lock In: UniMap wouldn't open -> wait this long and try again (no event in between)


_live = {"bot": None}       # the ScrapBot running in this process (settings changed while paused go to it)


def apply_live_settings(scrap):
    """Resume after a pause: the Scrap Bot box as it is now -> the running ScrapBot. Tabs already done stay done."""
    bot = _live["bot"]
    if bot is None or not scrap:
        return
    if scrap.get("tabs"):
        bot.tabs = [t for t in scrap["tabs"] if t in SCRAPPABLE_TABS] or bot.tabs
    if "skip_mods" in scrap:
        bot.mods = scrap_db.PrefixMatcher(scrap.get("skip_mods") or [])
    try:                                  # the "Scrap anyway" ticks (do_not_scrap.json) may have changed while paused
        bot.matcher, info = scrap_db.load(url=scrap.get("db_url"), refresh=False, log=logger.info)
        bot.status.set(db=info)
    except Exception as e:
        logger.debug(f"Do Not Scrap reload: {e}")
    if "sort" in scrap:
        bot.sort_pref = clean_sort(scrap["sort"])
        bot.tab_sort = {}                 # the next tab (or table reopen) sorts the new way
    if "weight_limit" in scrap:
        bot.weight_limit = clean_weight_limit(scrap["weight_limit"])
    if "lock_in" in scrap and bool(scrap["lock_in"]) != bot.lock_in:
        bot.lock_in = bool(scrap["lock_in"])
        if bot.lock_in:
            bot.friend_check = bot.event_check = None
    logger.info(f"Scrap Bot: settings from the Control Panel applied (tabs {', '.join(t.upper() for t in bot.tabs)}, "
                f"sort {bot.sort_pref.upper()}, limit {bot.weight_limit}, Lock In {'on' if bot.lock_in else 'off'}).")


def _scrap_resume_hook(st):
    apply_live_settings(st.get("scrap"))


def lock_in_wait():
    """Lock In: the walk's 'run one event, then try UniMap again' becomes a plain wait. Nothing but scrapping."""
    logger.info(f"Lock In: no event run. Waiting {LOCK_IN_RETRY_WAIT}s, then trying UniMap again.")
    time.sleep(LOCK_IN_RETRY_WAIT)


def run_one_event(timeout=walk_to_bench.EVENT_TIMEOUT):
    """Run the event bot's loop until ONE event has finished (completed / failed banner), or timeout."""
    start = tm.events_finished
    saved = (tm.team_check_pending, tm.startup_star_pending)   # the Auto Scrap Bot runs inside the event bot
    tm.open_map_after_completion = False
    tm.team_check_pending = False        # the Scrap Bot's own run: no start-up team / friend sequence
    tm.startup_star_pending = False
    logger.info("Running one event before trying UniMap again.")
    end = time.time() + timeout
    try:
        while time.time() < end and tm.events_finished == start:
            if tm.step() is False:
                raise walk_to_bench.WalkFailed("the event loop lost the game window")
            time.sleep(EVENT_POLL_GAP)
    finally:
        tm.open_map_after_completion = True
        tm.team_check_pending, tm.startup_star_pending = saved
    if tm.events_finished == start:
        logger.warning(f"No event finished within {timeout // 60} minutes. Trying UniMap again anyway.")
    else:
        logger.info("Event finished. Back to WalkToScrapBench.")


# ---------------------------------------------------------------- status file for the Control Panel
class Status:
    def __init__(self):
        self.data = {"state": "starting", "tab": "", "scrapped": 0, "skipped": 0, "reopens": 0,
                     "message": "", "started": time.time(), "updated": time.time(), "scrapped_names": []}

    def set(self, **kw):
        self.data.update(kw)
        self.data["updated"] = time.time()
        try:
            with open(os.path.join(os.path.abspath("."), STATUS_FILE), "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=1)
        except Exception:
            pass


def read_status():
    try:
        with open(os.path.join(os.path.abspath("."), STATUS_FILE), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


# ---------------------------------------------------------------- screen helpers
def frame():
    tm.invalidate_frame()
    return sv.to_frame(tm.grab_frame())


def focus():
    if not tm.switch_to_application(open_if_not_found=False):
        raise StopScrap("The Fallout 76 window was not found / could not be focused.")


def key(name, hold=0.08, wait=0.0):
    inputs.press(name, hold)
    if wait:
        time.sleep(wait)


def hint_now(f=None):
    f = frame() if f is None else f
    return sv.parse_hint(sv.hint_text(f)), f


def menu_open(f=None):
    """True if the scrap menu is on screen (tab bar + its hint bar)."""
    f = frame() if f is None else f
    if sv.selected_tab_box(f) is None:
        return False
    return sv.parse_hint(sv.hint_text(f))["in_menu"]


_STAR_NOISE = {"k", "kk", "kak", "ok", "wk", "ak", "x", "xx", "es", "s"}


def readable(reading):
    """An OCR reading with enough letters to be judged (a half-hidden row reads as a few stray letters)."""
    return len(re.sub(r"[^a-z]", "", scrap_db.norm(reading))) >= 6


def display_name(reading):
    """'bolstering urban scout armor chest piece * * *' -> 'bolstering urban scout armor chest piece'."""
    words = scrap_db.norm(reading).split()
    while words and (words[-1] in _STAR_NOISE or len(words[-1]) <= 1):
        words.pop()
    return " ".join(words) or str(reading).strip()


def same_name(a, b):
    return SequenceMatcher(None, display_name(a), display_name(b)).ratio() >= 0.85


# ---------------------------------------------------------------- the bot
class ScrapBot:
    def __init__(self, tabs, matcher, status, mods=None, friend_check=None, sort=DEFAULT_SORT,
                 weight_limit=DEFAULT_WEIGHT_LIMIT, event_check=None, lock_in=False):
        self.tabs = [t for t in tabs if t in SCRAPPABLE_TABS] or list(TAB_ORDER_DEFAULT)
        self.sort_pref = clean_sort(sort)
        self.weight_limit = clean_weight_limit(weight_limit)
        self.sort_used = None             # the sort this tab really got: "lock" / "wt" / ...
        self.tab_sort = {}                # tab -> the sort chosen for it: decided once, kept over table reopens
        self.matcher = matcher
        self.mods = mods or scrap_db.PrefixMatcher([])   # "Mods to skip" from the Control Panel
        self.status = status
        self.fails = defaultdict(int)     # item name -> times it bugged the table
        self.unscrappable = set()         # names skipped for the rest of the run
        self.reopens = 0
        self.last_scrap_stars = "none"   # stars of the item just scrapped (True/False/None unknown), "none" = nothing since a move
        self.always_reset = False        # set once the locked-table glitch was seen despite the star check
        self.resets = 0
        self.resets_in_a_row = 0          # selection resets since the last scrap (a loop guard, see needs_reset)
        self.idle_passes = 0              # loop passes since the last scrap / move (5 in a row: a loop, see todd.py)
        self._at_top = False              # the selection is known to be on the first row (a tab switch puts it there)
        self.stuck_in_a_row = 0           # reopens since the last item scrapped (only these can end the run)
        self.scrapped = 0
        self.skipped = 0
        self._logged_skips = set()
        self.tab_sorted_by_lock = False   # the sort really is Q) SORT (LOCK): locked rows first, then alphabetical
        self.past_locked = False          # this tab: an unlocked row was seen, so everything below is unlocked too
        # Auto Scrap Bot: friend_check(where) -> 'online' / 'same_server' (stop) or None (carry on). None = manual run.
        self.friend_check = friend_check
        self.last_friend_check = time.time()
        # Lock In (Scrap Bot box): nothing but scrapping. No event checks, no friend checks (so no joining him / his
        # team), and the walk never runs an event while it waits for UniMap. Scraps until only protected items remain.
        self.lock_in = bool(lock_in)
        if self.lock_in:
            friend_check = event_check = None
            self.friend_check = None
        # Auto Scrap Bot: event_check(where) -> True when an event is running (the map is left open on it).
        self.event_check = event_check
        self.last_event_check = time.time()

    # ------------------------------------------------ Auto Scrap Bot: is the starred friend back?
    def check_friend(self, where):
        """Raises FriendBack if he is online / in our server. Manual runs (no friend_check) never look."""
        if self.friend_check is None:
            return
        try:
            state = self.friend_check(where)
        finally:
            self.last_friend_check = time.time()   # the next look is 7 s after this one FINISHED
        if state in ("online", "same_server"):
            raise FriendBack(state, where)

    # ------------------------------------------------ Auto Scrap Bot: is an event running?
    def event_check_due(self):
        return self.event_check is not None and time.time() - self.last_event_check >= EVENT_CHECK_SECONDS

    def check_event(self, where):
        """Raises EventUp when an event is on the map. The scrap menu is closed for the look (the map opens from the
        game view); when nothing is running the caller opens it again. Manual runs (no event_check) never look."""
        if self.event_check is None:
            return
        self.status.set(message="Looking for a running event.")
        if menu_open():
            self.close_menu()
        try:
            running = self.event_check(where)
        finally:
            self.last_event_check = time.time()
            self.last_friend_check = time.time()      # the map look is as good as a friend look for a moment
        if running:
            raise EventUp(where)

    def resume_after_check(self, tab):
        """No event: R at the bench again, back to `tab`, sorted, at the top. Not a 'reopen' (those are counted and
        capped: a check every minute would use them all up)."""
        self.past_locked = False
        for _ in range(3):
            if sv.workbench_prompt_visible(frame()):
                break
            time.sleep(1.0)
        for _ in range(2):
            key("R")
            if self.wait_for_menu():
                logger.info("Scrap menu is open again after the event check.")
                return self.prepare_tab(tab)
        return self.reopen(tab, "the scrap menu would not open after the event check")

    def friend_check_due(self):
        return self.friend_check is not None and time.time() - self.last_friend_check >= FRIEND_CHECK_SECONDS

    # ------------------------------------------------ menu open / close
    def wait_for_menu(self, timeout=MENU_OPEN_WAIT):
        end = time.time() + timeout
        while time.time() < end:
            time.sleep(0.5)
            if menu_open():
                return True
        return False

    def ensure_menu_open(self):
        f = frame()
        if menu_open(f):
            logger.info("Scrap menu is open.")
            return True
        if not sv.workbench_prompt_visible(f):
            # WalkToScrapBench; raises WalkFailed (-> the event bot runs instead) if it can't get to one
            walker = walk_to_bench.Walker(lock_in_wait if self.lock_in else run_one_event,
                                          status=lambda m: self.status.set(message=m),
                                          checkpoint=self.check_friend if self.friend_check else None)
            walker.run()
            self.last_friend_check = time.time()
        logger.info("At a workbench but the scrap menu is closed: pressing R.")
        key("R")
        if self.wait_for_menu():
            return True
        raise StopScrap("Pressed R at the bench but the scrap menu did not open.")

    def close_menu(self):
        self.clear_popup(allow_scrap=False, why="leaving the scrap menu")
        for name in ("ESC", "ESC", "TAB"):
            if not menu_open():
                logger.info("Scrap menu closed.")
                return True
            logger.info(f"Closing the scrap menu with {name}.")
            key(name, wait=1.2)
        return not menu_open()

    def reopen(self, tab, why):
        """Esc out of the (bugged) table, R back in, confirm the menu and get back to `tab`, sorted, at the top."""
        self.reopens += 1
        self.stuck_in_a_row += 1
        self.status.set(reopens=self.reopens, message=f"Reopening the table ({why}).")
        if self.stuck_in_a_row > MAX_REOPENS:
            raise StopScrap(f"The table was reopened {MAX_REOPENS} times in a row without scrapping anything in "
                            "between, and still isn't responding.")
        logger.warning(f"Table not responding ({why}). Esc, then R to reopen (reopen #{self.reopens}).")
        self.clear_popup(allow_scrap=False, why="reopening the table")
        key("ESC", wait=1.5)
        if menu_open():
            key("ESC", wait=1.5)
        for attempt in range(3):
            if sv.workbench_prompt_visible(frame()):
                break
            time.sleep(1.0)
        key("R")
        if not self.wait_for_menu():
            key("R")   # one more try: the first R can land while the menu is still closing
            if not self.wait_for_menu():
                raise StopScrap("Pressed R but the scrap menu did not open again. Are you still at the workbench?")
        name, _ = sv.selected_tab(frame())
        logger.info(f"Scrap menu is open again, on the {(name or '?').upper()} tab.")
        self.past_locked = False   # a fresh menu starts at the top of the list again, in the locked block
        self.last_scrap_stars = "none"
        return self.prepare_tab(tab)

    # ------------------------------------------------ tabs / sort / position
    def settle_popup(self, why):
        """A SCRAP THIS ITEM? box can pop up late (after a reopen). Z / C / Q do nothing while it is up (the hint bar
        even reads as garbage), so answer it first: True if there was one."""
        if sv.popup_box(frame()) is None:
            return False
        self.clear_popup(why=why)
        return True

    def go_to_tab(self, target):
        """Z / C until `target` is the selected tab. Returns True, or False if the tab isn't there (empty)."""
        want = sv.TAB_NAMES.index(target)
        self._at_top = False
        for _ in range(MAX_TAB_ROUNDS):
            self.settle_popup("while going to the tab")
            name, idx = sv.selected_tab(frame())
            if idx is None:
                if not menu_open():
                    raise StopScrap("The scrap menu closed unexpectedly.")
                time.sleep(0.5)
                continue
            current = sv.TAB_NAMES.index(name) if name else idx
            if name == target:
                logger.info(f"On the {target.upper()} tab.")
                return True
            if name is None and idx == want:
                logger.info(f"On the {target.upper()} tab (by position; the label didn't read).")
                return True
            delta = want - current
            if delta == 0:   # label says otherwise but we're at its position: tabs shifted, step once and re-read
                delta = 1
            press = "C" if delta > 0 else "Z"
            logger.info(f"Scrap menu is on {(name or sv.TAB_NAMES[idx]).upper()}: {press} x{abs(delta)} "
                        f"to reach {target.upper()}.")
            for _ in range(abs(delta)):
                key(press, wait=KEY_GAP)
            self._at_top = True            # switching tab puts the selection on the top row
            time.sleep(0.5)
            new_name, _ = sv.selected_tab(frame())
            landed = sv.TAB_NAMES.index(new_name) if new_name else None
            if landed is not None and ((current < want < landed) or (landed < want < current)):
                logger.info(f"Went past where {target.upper()} would be (landed on {new_name.upper()}): "
                            "that tab isn't in this menu, so it has nothing to scrap.")
                return False
        logger.warning(f"Could not confirm the {target.upper()} tab.")
        return False

    def choose_sort(self):
        """The sort this tab gets. A fixed preference is used as it is. Auto: WT when the character carries more than
        the weight limit (read from the footer 'carried/capacity'), else LOCK; footer unreadable -> LOCK."""
        pref = self.sort_pref
        if pref != "auto":
            logger.info(f"Sort preference: {pref.upper()}.")
            return pref
        reading = None
        for _ in range(3):
            reading = sv.carry_weight(frame())
            if reading is not None:
                break
            time.sleep(0.3)
        if reading is None:
            logger.info("Sort (auto): the carry weight couldn't be read. Using LOCK.")
            return "lock"
        carried, capacity = reading
        if carried > self.weight_limit:
            logger.info(f"Sort (auto): carrying {carried:g}/{capacity:g}, more than {self.weight_limit}. "
                        "WT sort: the heaviest items go first.")
            return "wt"
        logger.info(f"Sort (auto): carrying {carried:g}/{capacity:g}, not more than {self.weight_limit}. LOCK sort.")
        return "lock"

    def ensure_sort(self, target):
        """Q until the hint bar shows Q) SORT (<target>). Order (wraps): SORT, (VAL), (WT), (STACK WT), (LOCK)."""
        label = "SORT" if target == "default" else f"SORT ({target.upper()})"
        for _ in range(10):
            if self.settle_popup("while sorting"):
                continue
            hint, _ = hint_now()
            mode = hint["sort"]
            if mode == target:
                logger.info(f"Sort is Q) {label}.")
                self.sort_used = target
                self.tab_sorted_by_lock = target == "lock"
                return True
            if mode in sv.SORT_ORDER:
                presses = (sv.SORT_ORDER.index(target) - sv.SORT_ORDER.index(mode)) % len(sv.SORT_ORDER)
            else:
                presses = 1   # unknown option (this tab may have extra sorts): step one and re-read
            logger.info(f"Sort is {mode or 'unreadable'}: Q x{presses}.")
            self._at_top = False           # a re-sort can leave the highlight anywhere in the new order
            for _ in range(presses):
                key("Q", wait=KEY_GAP)
            time.sleep(0.4)
        logger.warning(f"Could not get Q) {label}. Continuing; locked items are still skipped one by one.")
        self.sort_used = None
        self.tab_sorted_by_lock = False
        return False

    def ensure_sort_lock(self):
        return self.ensure_sort("lock")

    def go_to_top(self):
        """FALLBACK: Up in bursts until the list stops changing (the first row). Normally reset_to_top (Z then C) is
        used instead: it needs no scrolling at all."""
        for _ in range(TOP_MAX_BURSTS):
            before = sv.list_signature(frame())
            for _ in range(TOP_BURST):
                self.arrow("up")
                time.sleep(0.04)
            time.sleep(0.25)
            if not sv.list_changed(before, sv.list_signature(frame())):
                self._at_top = True
                return True
        logger.warning("Up never reached the top of the list; carrying on from where it is.")
        return False

    def reset_to_top(self, tab):
        """Switching tab puts the selection on the top row: Z then C (back onto `tab`) instead of arrowing up. Returns
        False if the tab can't be confirmed afterwards (then the caller falls back to Up)."""
        self.settle_popup("before going to the top")
        logger.info(f"{tab.upper()}: Z then C to put the selection on the top row (a tab switch resets it).")
        key("Z", wait=KEY_GAP)
        key("C", wait=KEY_GAP)
        time.sleep(0.5)
        if not self.go_to_tab(tab):      # confirms we are back on `tab` (and steps again if a press was missed)
            return False
        self._at_top = True
        return True

    def prepare_tab(self, tab):
        if not self.go_to_tab(tab):
            return False
        target = self.tab_sort.get(tab)
        if target is None:   # decided once per tab: after a table reopen the weight is lower, don't flip mid-tab
            target = self.tab_sort[tab] = self.choose_sort()
        sorted_ok = self.ensure_sort(target)
        self.status.set(sort=(self.sort_used or "unchanged").upper())
        # Arrived by Z / C and the sort needed no Q: the selection is already on the first row. Anything else (the tab
        # was already selected, or Q moved the highlight): a tab switch puts it back there.
        for _ in range(2):
            if self._at_top:
                break
            if not self.reset_to_top(tab):
                self.go_to_top()
                break
            self.ensure_sort(target)           # the sort should survive a tab switch; make sure it did
        return True

    # ------------------------------------------------ one item
    def find_selected(self):
        """(row box, row index, frame) of the selected item, or (None, None, frame). No OCR (it is the cheap part)."""
        for _ in range(3):
            f = frame()
            box = sv.selected_row_box(f)
            if box:
                return box, sv.row_index(box), f
            time.sleep(0.4)
        return None, None, f

    def read_selected(self):
        """(name reading, row index, frame) of the selected item, or (None, None, frame) if none is selected."""
        box, row, f = self.find_selected()
        if box is None:
            return None, None, f
        return sv.row_text(f, box), row, f

    def arrow(self, direction):
        """An arrow key in the list. Moving the selection also clears the 'just scrapped' memory (see needs_reset)."""
        self.last_scrap_stars = "none"
        self._at_top = False
        self.idle_passes = 0
        inputs.arrow(direction)

    def needs_reset(self, stars):
        """
        Bethesda's glitch: scrap a starred (legendary) item and then, with no movement in between, scrap a plain one
        (or the other way round) and the table locks its UI and has to be reopened. Moving the arrow off the item
        and back avoids it. True when the item about to be scrapped differs from the one just scrapped (or either
        is unknown), or always once the glitch has been seen with no reset.
        """
        last = self.last_scrap_stars
        if last == "none":
            return False
        if self.resets_in_a_row >= RESETS_IN_A_ROW:   # reset twice already and still nothing scrapped: never loop
            return False
        if self.always_reset:
            return True
        return last is None or stars is None or last != stars

    def reset_selection(self, stars):
        """Down, then Up (Up, then Down at the end of the list): the same item selected again, glitch avoided."""
        self.resets += 1
        self.resets_in_a_row += 1
        if self.last_scrap_stars == stars:
            logger.info(f"Moving the arrow down and up before this scrap (the table locks without it; "
                        f"reset #{self.resets}).")
        else:
            logger.info(f"Stars changed since the last scrap (was {self.last_scrap_stars}, now {stars}): moving the "
                        f"arrow down and up to reset the selection (reset #{self.resets}).")
        before = sv.list_signature(frame())
        inputs.arrow("down")
        moved = False
        for _ in range(6):
            time.sleep(0.07)
            if sv.list_changed(before, sv.list_signature(frame())):
                moved = True
                break
        time.sleep(0.12)
        if moved:
            inputs.arrow("up")
        else:                       # the last row: there is nothing below, so up first, then back down
            inputs.arrow("up")
            time.sleep(0.2)
            inputs.arrow("down")
        time.sleep(0.2)
        # The selection HAS moved since the last scrap, so the glitch can't happen now: the next scrap needs no reset.
        # (Keeping the old stars here made needs_reset answer True again and again once always_reset was on: an
        # endless reset loop that never pressed Space.)
        self.last_scrap_stars = "none"

    def move_down(self):
        """Down one row. False if nothing changed (the end of the list)."""
        before = sv.list_signature(frame())
        self.arrow("down")
        for _ in range(8):
            time.sleep(0.07)
            if sv.list_changed(before, sv.list_signature(frame())):
                return True
        return False

    def settle_list(self, before=None, timeout=LIST_SETTLE_WAIT):
        """
        After a scrap the list redraws a moment AFTER the box closes: for a short while the scrapped item is still
        drawn (and the hint bar still shows ITS lock state) although the highlight is already on the next one. Reading
        the row then makes the bot press Space on whatever really is there (often a locked item, which gives no box).
        So wait until the list has changed from `before` (the picture taken before Space) and then stopped moving.
        Returns False if it never settled (the caller carries on: the checks after Space cover it).
        """
        end = time.time() + timeout
        changed = before is None
        prev = None
        while time.time() < end:
            time.sleep(POLL)
            sig = sv.list_signature(frame())
            if not changed:
                if sv.list_changed(before, sig):
                    changed = True
                    prev = sig
                continue
            if prev is not None and not sv.list_changed(prev, sig):
                return True
            prev = sig
        return False

    def fresh_selection(self):
        """(frame, row) of the selected row now, for skip_ahead (row None if nothing is selected)."""
        box, row, f = self.find_selected()
        return f, row

    def recheck_selection(self, name):
        """
        Space gave no SCRAP THIS ITEM? box. Before calling the table bugged (which costs a full Esc + R + tab + sort
        reopen), look at what is selected NOW, in a fresh picture:
          'locked'  the selected row is locked (padlock / L) UNLOCK): a locked item never opens a box. Space was
                    pressed on a stale picture. Just skip it.
          'changed' the selected row is a different item than the one Space was meant for: the list had moved on.
                    Look at it afresh.
          'bugged'  the same unlocked item is still selected and nothing happens: the table is stuck.
        """
        time.sleep(0.3)
        box, row, f = self.find_selected()
        hint = sv.parse_hint(sv.hint_text(f))
        if hint["locked"] or (box is not None and sv.selected_row_locked(f, box)):
            return "locked"
        if box is not None:
            reading = sv.row_text(f, box)
            if readable(reading) and name and not same_name(reading, name):
                return "changed"
        return "bugged"

    # ------------------------------------------------ the SCRAP THIS ITEM? box
    def verdict(self, reading):
        """Why this item must NOT be scrapped (DO NOT SCRAP list / Mods to skip), or None if it may be."""
        protected = self.matcher.match(reading)
        if protected:
            return f"DO NOT SCRAP list ({protected})"
        mod = self.mods.match(reading)
        if mod:
            return f"Mods to skip ({mod})"
        return None

    def read_popup(self):
        """The box on screen now (see sv.scrap_popup), re-reading the item name up to twice if it came out empty."""
        pop = sv.scrap_popup(frame())
        for _ in range(2):
            if pop is None or not pop["is_scrap"] or readable(pop["name"]):
                return pop
            time.sleep(0.2)
            pop = sv.scrap_popup(frame()) or pop
        return pop

    def popup_gone(self, timeout):
        end = time.time() + timeout
        while time.time() < end:
            time.sleep(POLL)
            if sv.popup_box(frame()) is None:
                return True
        return False

    def closed_late(self, name=None):
        """
        The box didn't close in time. A slow table often closes it a moment later, or the next item's box is
        already up in its place: neither is a stuck table. True unless the SAME box is still there after a while.
        """
        end = time.time() + LATE_CLOSE_WAIT
        while time.time() < end:
            time.sleep(POLL)
            if sv.popup_box(frame()) is None:
                logger.info("The box closed late (slow table): not stuck, carrying on.")
                return True
        if name is not None:
            pop = self.read_popup()
            if pop and pop["is_scrap"] and readable(pop["name"]) and not same_name(pop["name"], name):
                logger.info(f"A box for another item ('{display_name(pop['name'])}') is up now: not stuck.")
                return True
        return False

    def cancel_popup(self):
        """Tab) CANCEL. A second Tab only while the box is still up (a Tab without the box EXITS the menu)."""
        pop = self.read_popup()
        name = pop["name"] if pop else None
        for _ in range(2):
            key("TAB")
            if self.popup_gone(POPUP_CLOSE_WAIT):
                return True
            if self.closed_late(name):
                return True
        return False

    def confirm_popup(self, name):
        """Space) SCRAP. One more Space only if the SAME item's box is still up."""
        key("SPACE")
        if self.popup_gone(POPUP_CLOSE_WAIT):
            return True
        if self.closed_late(name):
            return True
        again = self.read_popup()
        if again and again["is_scrap"] and same_name(again["name"], name):
            logger.info(f"Box for '{name}' still up after Space: Space once more.")
            key("SPACE")
            return self.popup_gone(POPUP_CLOSE_WAIT) or self.closed_late(name)
        return again is None

    def resolve_popup(self, pop, stray=False, allow_scrap=True):
        """
        A box is up: decide from the item name IN the box, then Space) SCRAP or Tab) CANCEL.
        Returns 'scrapped', 'cancelled' or 'stuck' (the box would not close). stray = we did not just open it
        (left over from an earlier step / run): then it is also cancelled if its tab isn't one being scrapped.
        """
        if not pop["is_scrap"]:
            self.save_popup_shot(frame(), "scrap_unknown_box")
            logger.warning(f"A box that isn't SCRAP THIS ITEM? is up ({pop['title']!r}): Tab to close it.")
            return "cancelled" if self.cancel_popup() else "stuck"
        name = display_name(pop["name"])
        why = self.verdict(pop["name"])
        if not why and not readable(pop["name"]):
            why = "its name in the box could not be read (cancelled to be safe)"
        if not why and not allow_scrap:
            why = "not scrapping right now"
        if not why and stray:
            tab, _ = sv.selected_tab(frame())
            if tab not in self.tabs:
                why = f"it is on the {(tab or '?').upper()} tab, which isn't being scrapped"
        if why:
            logger.info(f"SCRAP THIS ITEM? '{name}': {why}. Tab) CANCEL.")
            return "cancelled" if self.cancel_popup() else "stuck"
        logger.info(f"SCRAP THIS ITEM? '{name}': not protected. Space) SCRAP.")
        if self.confirm_popup(pop["name"]):
            self.scrapped += 1
            self.stuck_in_a_row = 0           # progress: a stuck table earlier doesn't count towards giving up
            names = self.status.data.get("scrapped_names", [])[-49:] + [name]
            self.status.set(scrapped=self.scrapped, scrapped_names=names)
            return "scrapped"
        return "stuck"

    def clear_popup(self, allow_scrap=True, why=""):
        """If a box is already up (stray), deal with it. Returns the outcome, or None if there was no box."""
        pop = self.read_popup()
        if pop is None:
            return None
        logger.info(f"A box is already on screen{' (' + why + ')' if why else ''}: dealing with it first.")
        return self.resolve_popup(pop, stray=True, allow_scrap=allow_scrap)

    def scrap_selected(self, row_name):
        """
        Space on the selected item, then let the box decide (resolve_popup). 'scrapped', 'cancelled', 'stuck' or
        'no_response' (no box at all: the table is bugged). A second Space is only sent when the screen did not
        move at all, so a slow box is never confirmed blind.
        """
        s0 = sv.screen_signature(frame())
        for press in (1, 2):
            key("SPACE")
            moved = False
            end = time.time() + POPUP_WAIT
            while time.time() < end:
                time.sleep(POLL)
                f = frame()
                if sv.popup_box(f) is not None:
                    time.sleep(0.1)    # let the box finish drawing before reading it
                    pop = self.read_popup()
                    if pop:
                        return self.resolve_popup(pop)
                if sv.screen_changed(s0, sv.screen_signature(f)):
                    moved = True
            if moved:   # something changed but no box was found: one last look before giving up
                time.sleep(0.6)
                pop = self.read_popup()
                if pop:
                    return self.resolve_popup(pop)
                self.save_popup_shot(frame(), "scrap_no_box")
                return "no_response"
            if press == 1:
                logger.info(f"No box after Space on '{row_name}'. Trying Space once more.")
        return "no_response"

    def save_popup_shot(self, f, name="scrap_popup"):
        """Keep one screenshot per kind of surprise in debug/, for calibration."""
        saved = getattr(self, "_shots_saved", set())
        self._shots_saved = saved
        if name in saved:
            return
        saved.add(name)
        try:
            from PIL import Image
            os.makedirs("debug", exist_ok=True)
            Image.fromarray(f).save(os.path.join("debug", f"{name}.png"))
            logger.info(f"Saved debug/{name}.png.")
        except Exception:
            pass

    def skip(self, name, why):
        sig = (name, why)
        if sig not in self._logged_skips:
            logger.info(f"Skipping '{name}': {why}.")
            self._logged_skips.add(sig)
        self.skipped += 1
        self.status.set(skipped=self.skipped)

    # ------------------------------------------------ skipping a run of rows in one go
    def skip_ahead(self, f, row, tab):
        """
        The selected row (visible row `row`) is being skipped. Look at the rows below it in the SAME picture: a
        padlock (locked; no OCR needed) or a clear reading on the DO NOT SCRAP / Mods to skip lists (or an item the
        table wouldn't scrap) is skipped too. Then press Down once for each in one burst, landing straight on the
        first row that may be scrapped, instead of a Down + hint-bar read per row. A row that can't be read clearly
        ends the run (it gets its normal look). False at the end of the list.
        """
        extra, last = 0, sv.LIST_ROWS - 1          # the bottom row can be cut off: never judged from here
        for i in range((row if row is not None else last) + 1, last):
            if sv.row_locked(f, i):
                extra += 1
                continue
            reading = sv.row_text(f, sv.row_box(i))
            if not readable(reading):
                break
            if self.verdict(reading) or display_name(reading) in self.unscrappable:
                extra += 1
                continue
            break
        if extra == 0:
            return self.move_down()
        before = sv.list_signature(frame())
        for _ in range(extra + 1):
            self.arrow("down")
            time.sleep(SKIP_BURST_GAP)
        time.sleep(0.2)
        if not sv.list_changed(before, sv.list_signature(frame())):
            return False
        self.skipped += extra
        self.status.set(skipped=self.skipped)
        logger.info(f"{tab.upper()}: skipped {extra} more locked / protected row(s) below it in one go.")
        return True

    def gallop_locked(self, tab):
        """
        Sort LOCK and the selected row is locked: every locked row comes first, so jump down LOCK_BURST rows at a
        time while the row landed on still shows the padlock (an image check, no OCR). On the first unlocked one,
        Up until a padlock shows again, then Down once: the selection is on the first unlocked row.
        Returns 'ok', 'end' (only locked rows to the end of the list) or 'lost'.
        """
        jumped = 0
        while True:
            before = sv.list_signature(frame())
            for _ in range(LOCK_BURST):
                self.arrow("down")
                time.sleep(SKIP_BURST_GAP)
            time.sleep(0.2)
            if not sv.list_changed(before, sv.list_signature(frame())):
                self.skipped += jumped
                self.status.set(skipped=self.skipped)
                return "end"
            box, row, f = self.find_selected()
            if box is None:
                return "lost"
            jumped += LOCK_BURST
            if sv.selected_row_locked(f, box):
                continue
            break
        for _ in range(LOCK_BURST):          # past the block: back to its last locked row
            self.arrow("up")
            time.sleep(0.12)
            box, row, f = self.find_selected()
            if box is None:
                return "lost"
            if sv.selected_row_locked(f, box):
                break
            jumped -= 1
        self.skipped += max(0, jumped)
        self.status.set(skipped=self.skipped)
        logger.info(f"{tab.upper()}: jumped over about {max(0, jumped)} locked rows (Sort LOCK keeps them together).")
        self.move_down()                     # the first unlocked row
        return "ok"

    # ------------------------------------------------ jumping through a "Mods to skip" group
    def gallop(self, prefix):
        """
        The selected row starts with the skipped mod `prefix` (e.g. "Hunter's") and we are in the unlocked part of the
        list, which is alphabetical by full name: every row between two rows starting with the same prefix starts with
        it too. So instead of OCR-ing each row, press Down GALLOP_BURST times, read the row we land on and, while it
        still has the prefix, jump again. On the first row without it, walk Up until a prefixed row is selected and go
        Down once: the selection is then on the first row after the group.
        Returns 'ok' (selection is on the first row after the group), 'end' (the group runs to the end of the list)
        or 'lost' (nothing selected / menu gone).
        """
        pos = 0   # rows below where we started (approximate when a burst is cut short by the end of the list)
        while True:
            before = sv.list_signature(frame())
            for _ in range(GALLOP_BURST):
                self.arrow("down")
                time.sleep(0.04)
            time.sleep(0.2)   # let the list stop scrolling before it is read
            if not sv.list_changed(before, sv.list_signature(frame())):
                logger.info(f"Mods to skip ({prefix}): the group runs to the end of the list.")
                self.skipped += pos
                self.status.set(skipped=self.skipped)
                return "end"
            box, row, f = self.find_selected()
            if box is None:
                return "lost"
            reading = sv.row_text(f, box)
            pos += GALLOP_BURST
            if readable(reading) and self.mods.match(reading) == prefix:
                continue
            break
        for _ in range(GALLOP_BURST):   # overshot the group: back up to its last row
            self.arrow("up")
            time.sleep(0.12)
            box, row, f = self.find_selected()
            if box is None:
                return "lost"
            reading = sv.row_text(f, box)
            if readable(reading) and self.mods.match(reading) == prefix:
                break
            pos -= 1
        else:
            logger.warning(f"Mods to skip ({prefix}): walked back a whole burst without finding the group again.")
        self.skipped += max(0, pos)
        self.status.set(skipped=self.skipped)
        logger.info(f"Mods to skip ({prefix}): jumped over about {max(0, pos)} rows of that group.")
        self.move_down()   # the first row after the group
        return "ok"

    # ------------------------------------------------ one tab
    def scrap_tab(self, tab):
        self.status.set(state="running", tab=tab, message=f"Scrapping {tab.upper()}.")
        self.past_locked = False
        if not self.prepare_tab(tab):
            logger.info(f"{tab.upper()}: tab not available, nothing to scrap there.")
            return
        actions = 0
        self.idle_passes = 0
        while actions < MAX_ACTIONS_PER_TAB:
            actions += 1
            self.idle_passes += 1
            if self.idle_passes == todd.LOOP_PASSES + 1:    # 5 passes, nothing scrapped and the selection never moved
                logger.warning(f"{tab.upper()}: {self.idle_passes} passes in a row with no scrap and no move: a loop.")
                todd.say("loop")
            focus()
            outcome = self.clear_popup(why="start of a step")   # a box left up from before: decide it first
            if outcome == "stuck":
                if not self.reopen(tab, "a box would not close"):
                    return
                continue
            if outcome == "cancelled":
                self.skipped += 1
                self.status.set(skipped=self.skipped)
                if not self.move_down():
                    logger.info(f"{tab.upper()}: end of the list, only locked / protected items remain.")
                    return
                continue
            if outcome == "scrapped":
                self.last_scrap_stars = None     # scrapped from a box left over: we never saw its stars
                self.resets_in_a_row = 0
                self.settle_list()
                continue

            if self.event_check_due():    # Auto Scrap Bot: an event beats scrapping, whether the friend is away or not
                self.check_event("while scrapping")
                if not self.resume_after_check(tab):
                    return
                continue

            if self.friend_check_due():   # Auto Scrap Bot: Ctrl+Tab, look at the starred friend, Ctrl+Tab
                self.check_friend("while scrapping")
                if not menu_open():
                    if not self.reopen(tab, "the scrap menu closed during the friend check"):
                        return
                continue

            box, row, f = self.find_selected()
            if box is None:
                if not menu_open(f):
                    if not self.reopen(tab, "scrap menu disappeared"):
                        return
                    continue
                logger.info(f"{tab.upper()}: no item selected, the tab is empty.")
                return
            pre = None
            if self.past_locked:
                # Below the locked block everything is unlocked, so a row that is protected by NAME needs no hint bar
                # read (the slow OCR): read the row, and skip it straight away if it is protected.
                pre = sv.row_text(f, box)
                why = self.verdict(pre) if readable(pre) else None
                if why:
                    name = display_name(pre)
                    self.skip(name, why)
                    prefix = self.mods.match(pre) if why.startswith("Mods to skip") else None
                    if prefix:
                        result = self.gallop(prefix)
                        if result == "end":
                            logger.info(f"{tab.upper()}: end of the list, only locked / protected items remain.")
                            return
                        if result == "lost":
                            if not self.reopen(tab, "selection lost while skipping"):
                                return
                        continue
                    if not self.skip_ahead(f, row, tab):
                        logger.info(f"{tab.upper()}: end of the list, only locked / protected items remain.")
                        return
                    continue
            hint = sv.parse_hint(sv.hint_text(f))
            if not hint["in_menu"] or hint["locked"] is None:
                time.sleep(0.4)   # a box may still be closing; read again before deciding anything
                hint = sv.parse_hint(sv.hint_text(frame()))
                if not hint["in_menu"]:
                    if not self.reopen(tab, "hint bar missing"):
                        return
                    continue

            if hint["locked"] is False and sv.selected_row_locked(f, box):
                # the row shows a padlock but the hint bar says L) LOCK: one of the two is from a picture taken while
                # the list was still redrawing. Look again before pressing anything.
                time.sleep(0.35)
                box2, row2, f2 = self.find_selected()
                if box2 is None:
                    continue
                f, box, row = f2, box2, row2
                hint = sv.parse_hint(sv.hint_text(f))
                pre = None
                if not hint["in_menu"] or hint["locked"] is None:
                    continue

            reading = None
            if hint["locked"]:
                name, why = "a locked item", "locked"   # locked: no need to OCR the row (saves ~0.2 s each)
            elif hint["locked"] is None:
                name, why = display_name(sv.row_text(f, box)), "lock state could not be read (skipped to be safe)"
            else:
                if self.tab_sorted_by_lock:
                    self.past_locked = True   # locked rows come first: this one is unlocked, so all below are
                reading = pre if pre is not None else sv.row_text(f, box)
                name = display_name(reading)
                why = self.verdict(reading) if readable(reading) else None   # a row half hidden by the HUD: don't trust it
            if not why and name in self.unscrappable:
                why = "the table would not scrap it earlier"
            if why:
                self.skip(name, why)
                if why == "locked" and self.tab_sorted_by_lock and not self.past_locked:
                    if row is not None and row < sv.LIST_ROWS - 2 and not sv.row_locked(f, row + 1):
                        pass             # the next row is already unlocked: a plain Down below
                    else:
                        result = self.gallop_locked(tab)
                        if result == "end":
                            logger.info(f"{tab.upper()}: end of the list, only locked / protected items remain.")
                            return
                        if result == "lost" and not self.reopen(tab, "selection lost while skipping locked rows"):
                            return
                        continue
                if not self.skip_ahead(f, row, tab):
                    logger.info(f"{tab.upper()}: end of the list, only locked / protected items remain.")
                    return
                continue

            stars = sv.reading_has_stars(reading) if reading is not None else None
            if self.needs_reset(stars):
                self.reset_selection(stars)
                continue                          # look at the row again, then scrap it
            logger.info(f"Space on '{name}' (row {row}){'' if stars is None else (' with stars' if stars else ' without stars')}.")
            last_before = self.last_scrap_stars
            pre_sig = sv.list_signature(f)
            result = self.scrap_selected(name)
            if result == "no_response":
                state = self.recheck_selection(name)
                if state == "locked":
                    # a locked item gives no box: the picture the row was read from was stale. Not a table bug.
                    logger.info(f"No box for '{name}' because the selected row is locked (the list had not finished "
                                "redrawing). Skipping it; the table is fine.")
                    self.skip("a locked item", "locked")
                    if not self.skip_ahead(*self.fresh_selection(), tab):
                        logger.info(f"{tab.upper()}: end of the list, only locked / protected items remain.")
                        return
                    continue
                if state == "changed":
                    logger.info(f"No box for '{name}': a different item is selected now (the list had moved on). "
                                "Looking at it afresh.")
                    continue
            if result == "scrapped":
                self.last_scrap_stars = stars
                self.resets_in_a_row = 0
                self.idle_passes = 0
                self.settle_list(pre_sig)        # let the list redraw before the next row is read
                continue
            if result == "cancelled":   # the box named something protected: leave it and move on
                self.skipped += 1
                self.status.set(skipped=self.skipped)
                if not self.move_down():
                    logger.info(f"{tab.upper()}: end of the list, only locked / protected items remain.")
                    return
                continue
            if last_before != "none" and not self.always_reset:
                self.always_reset = True          # the table locked right after a scrap with no move in between
                logger.warning("The table locked right after a scrap: from now on the selection is reset (down, up) "
                               "before every scrap, whatever the stars.")
            self.fails[name] += 1
            if self.fails[name] >= FAILS_BEFORE_SKIP:
                logger.warning(f"'{name}' bugged the table {self.fails[name]} times: skipping it from now on.")
                self.unscrappable.add(name)
            why = "a box would not close" if result == "stuck" else f"no SCRAP THIS ITEM? box for '{name}'"
            if not self.reopen(tab, why):
                logger.info(f"{tab.upper()}: tab gone after reopening (nothing left to scrap).")
                return
        logger.warning(f"{tab.upper()}: stopped after {MAX_ACTIONS_PER_TAB} actions (safety limit).")

    def run(self):
        focus()
        # started on a loading screen, the title screen, a menu, a prompt ...? Walk out of it first (the scrap
        # menu already being open is fine: that's where this is going)
        self.status.set(message="Checking what is on screen.")
        settle = getattr(tm, "settle_to_world", None)
        if settle is not None and not settle("the Scrap Bot", allow=("scrap_menu",)):
            logger.warning("Scrap Bot: couldn't confirm the normal game view. Trying anyway.")
        self.ensure_menu_open()
        if self.clear_popup(why="when the Scrap Bot started") == "stuck":
            raise StopScrap("A SCRAP THIS ITEM? box is open and would not close (Space / Tab did nothing).")
        done = set()
        while True:                      # self.tabs is re-read each time: Resume can bring a new tab list
            tab = next((t for t in self.tabs if t not in done), None)
            if tab is None:
                break
            done.add(tab)
            self.scrap_tab(tab)
        logger.info(f"Scrap Bot done: {self.scrapped} scrapped, {self.skipped} skips. Leaving the scrap menu.")
        if not self.close_menu():
            logger.warning("Scrap menu did not close cleanly; the event bot will deal with whatever is on screen.")


# ---------------------------------------------------------------- entry point (multiprocessing target)
def auto_run(tabs, db_url=None, skip_mods=None, friend_check=None, sort=DEFAULT_SORT,
             weight_limit=DEFAULT_WEIGHT_LIMIT, event_check=None, lock_in=False):
    """
    The Auto Scrap Bot, called by the event bot (same process, same logger / game state). Returns:
      'done'        nothing left to scrap (menu closed)
      'online'      the starred friend is online in another world (scrap menu closed; the event bot joins him)
      'same_server' he is in our server (scrap menu closed)
      'event'       an event is running (scrap menu closed, map left open: the event bot joins it)
      'walk_failed' no scrap bench reached         'stopped' / 'error'  something went wrong (see the log)
    """
    status = Status()
    status.set(state="starting", message="Auto Scrap Bot: loading the Do Not Scrap list.", auto=True)
    tabs = [t for t in (tabs or TAB_ORDER_DEFAULT)]
    logger.info(f"Auto Scrap Bot starting. Tabs, in order: {', '.join(t.upper() for t in tabs)}.")
    bot = None
    try:
        matcher, info = scrap_db.load(url=db_url, log=logger.info)
        status.set(db=info)
        mods = scrap_db.PrefixMatcher(skip_mods or [])
        if lock_in:
            logger.info("Lock In: scrapping only (no event or friend checks) until nothing unprotected is left.")
        bot = ScrapBot(tabs, matcher, status, mods=mods, friend_check=friend_check, sort=sort,
                       weight_limit=weight_limit, event_check=event_check, lock_in=lock_in)
        _live["bot"] = bot
        bot.run()
    except EventUp as e:
        logger.info(f"Auto Scrap Bot: {e}. Leaving the scrap run for the event bot.")
        status.set(state="done", message="Stopped: an event is running.")
        _leave_menus(bot)
        return "event"
    except FriendBack as e:
        logger.info(f"Auto Scrap Bot: {e}. Leaving the scrap menu.")
        status.set(state="done", message=f"Stopped: starred friend is back ({e.state}).")
        _leave_menus(bot)
        return e.state
    except walk_to_bench.WalkFailed as e:
        logger.warning(f"Auto Scrap Bot: WalkToScrapBench failed: {e}. Back to events.")
        status.set(state="fallback", message=f"Couldn't reach a scrap bench ({e}). Running events.")
        return "walk_failed"
    except StopScrap as e:
        logger.error(f"Auto Scrap Bot stopped: {e}. Back to events.")
        status.set(state="stopped", message=str(e))
        _leave_menus(bot)
        return "stopped"
    status.set(state="done", message=f"Done: {bot.scrapped} scrapped. Back to events.")
    return "done"


def _leave_menus(bot):
    """After an auto run is cut short: social menu closed, scrap menu closed (never sits in either)."""
    try:
        tm.close_friends_menu()
        if bot is not None and menu_open():
            bot.close_menu()
    except Exception:
        logger.exception("Could not close the menus cleanly; the event bot will deal with the screen.")


def scrap_main(tesseract_path, tabs=None, db_url=None, skip_mods=None, friends=None, live=None, background=None,
               sort=DEFAULT_SORT, weight_limit=DEFAULT_WEIGHT_LIMIT, lock_in=False):
    tm.setup_logger()
    live_status.attach(live, logger)
    tm.gamewin.configure(background)   # Background Mode (Control Panel > Configuration), None = off
    readtext.tesseract_path_init(tesseract_path)
    sv.tesseract_cmd = tesseract_path
    tm.tv.tesseract_cmd = tesseract_path
    tm.set_friends(friends)     # used if WalkToScrapBench has to run an event
    status = Status()
    status.set(state="starting", message="Loading the Do Not Scrap list.")
    tabs = [t for t in (tabs or TAB_ORDER_DEFAULT)]
    logger.info(f"Scrap Bot starting. Tabs, in order: {', '.join(t.upper() for t in tabs)}.")
    try:
        matcher, info = scrap_db.load(url=db_url, log=logger.info)
        status.set(db=info)
        mods = scrap_db.PrefixMatcher(skip_mods or [])
        logger.info(f"Mods to skip: {', '.join(p for _, p in mods.prefixes) or 'none'}.")
        if lock_in:
            logger.info("Lock In: scrapping only (no events while walking) until nothing unprotected is left.")
        bot = ScrapBot(tabs, matcher, status, mods=mods, sort=sort, weight_limit=weight_limit, lock_in=lock_in)
        _live["bot"] = bot
        tm.pause_control.on_resume(_scrap_resume_hook)   # settings changed while paused
        logger.info(f"Sort order: {clean_sort(sort).upper()}"
                    + (f" (WT above {clean_weight_limit(weight_limit)} carried, else LOCK)"
                       if clean_sort(sort) == "auto" else "") + ".")
        bot.run()
    except walk_to_bench.WalkFailed as e:
        logger.warning(f"WalkToScrapBench failed: {e}. Falling back to the event bot.")
        status.set(state="fallback", message=f"Couldn't reach a scrap bench ({e}). Running events instead.")
        sys.exit(3)
    except StopScrap as e:
        logger.error(f"Scrap Bot stopped: {e}")
        status.set(state="stopped", message=str(e))
        sys.exit(2)
    except SystemExit:
        raise
    except Exception as e:
        logger.exception("Scrap Bot crashed:")
        status.set(state="error", message=f"Crashed: {e}")
        sys.exit(1)
    status.set(state="done", message=f"Done: {bot.scrapped} scrapped. Starting the event bot.")
    sys.exit(0)
