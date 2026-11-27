"""
Fo76Bot - simplified event loop.

Loop:
  1. Map open?  -> look for event icons.
        found     -> UP x5, DOWN x1, ENTER x2  (keyboard only)
        not found -> wait a bit, close/reopen map to refresh
  2. Map closed -> if loading / already in an event, wait.
                   otherwise press M to open the map.

No mouse clicking anywhere. No server hopping.
"""
import os
import sys
import time
import logging
import logging.handlers
import subprocess
import re
import difflib
import ctypes
import threading

import psutil
import linux_compat  # noqa: F401  (Linux: stand-ins for win32gui / win32api / SendInput / pyautogui)
import pyautogui
import win32con
import win32gui

from press import WindowsInputSimulator
import pause_control        # F7 / Pause button: the bot sends and reads nothing while paused
import gamewin               # Background Mode: sees / presses on the game WINDOW so you can keep using the PC
from difflib import SequenceMatcher
from readtext import (readui, read_region_text, read_words_fast, read_block_text, read_world_activity,
                      read_text_lines, tesseract_path_init)
import friend_images
import friend_icons          # the small square icon on each friend's row, shown next to the name in the Control Panel
import event_stats
import live_status          # current action + boost state for the Control Panel
import friend_status        # the Friends tab's status for each friend (what the bot last saw of them)
import event_context        # which event a loading screen belongs to (EVENT DETAILS card + join intent)
import score_boost          # S.C.O.R.E. booster timer + "use a booster" sequence
import scrap_vision as sv   # scrap / workbench menu reading (shared with the Scrap Bot)
import team_vision as tv    # HUD team panel names + "<name> joined the team." notice
import caps_vision as cvis   # the Pay Caps box read from its pixels: which button (Yes / No) is selected
import menu_vision as mv    # main menu (which item is highlighted) + play select screen, without the INFO badge
import emote_wheel as ew    # the emote wheel: which emotes the player owns, and picking one by mouse wheel
import random
# The bot works in event KINDS (0 seasonal, 1 Head Hunt, 2 mutated, 3 nuke, 4 other): what an event IS decides list
# positions, the seasonal followthrough and the tier-4 logic. The user's Event Priority order is applied only where
# two events are compared (better(), best_kind()).
from event_data import (classify_event_kind as classify_event, classify_row_kind as classify_row, norm_text,
                        seasonal_names, KIND_LABELS as PRIORITY_LABELS, kind_rank)


def better(a, b):
    """True if event kind a is preferred over kind b (Event Priority order). None never wins; anything beats None."""
    return a is not None and (b is None or kind_rank(a) < kind_rank(b))


def best_kind(kinds):
    kinds = [k for k in kinds if k is not None]
    return min(kinds, key=kind_rank) if kinds else None


def is_top_kind(kind):
    """Nothing can beat this kind (it is first in the Event Priority order)."""
    return kind is not None and kind_rank(kind) == 0


# --------------------------------------------------------------------------
# Paths / logging
# --------------------------------------------------------------------------
def resource_path(relative_path):
    """Works for dev and for PyInstaller. A file that isn't where the bot was started from (icons/ lives next to
    src/ in some copies of the project and inside it in others) is looked for next to this file and one folder up."""
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    relative_path = relative_path.replace('/', os.sep).replace('\\\\', os.sep)
    first = os.path.join(base_path, relative_path)
    if os.path.exists(first):
        return first
    here = os.path.dirname(os.path.abspath(__file__))
    for root in (here, os.path.dirname(here)):
        alt = os.path.join(root, relative_path)
        if os.path.exists(alt):
            return alt
    return first


LOG_FILENAME = 'fo76bot.log'
logger = logging.getLogger('Fo76Bot')


def setup_logger():
    if logger.hasHandlers():
        logger.handlers.clear()
    logger.setLevel(logging.DEBUG)
    fmt = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(funcName)s:%(lineno)d - %(message)s')

    fh = logging.handlers.RotatingFileHandler(
        LOG_FILENAME, maxBytes=5 * 1024 * 1024, backupCount=3,
        mode='a', encoding='utf-8')
    fh.setLevel(logging.INFO)
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(logging.DEBUG)
    ch.setFormatter(fmt)
    logger.addHandler(ch)

    logger.propagate = False
    import todd
    todd.install(logger, ch)       # "It just works." on an error or a loop over 4 passes
    logger.info("Fo76Bot logger setup complete.")


# --------------------------------------------------------------------------
# Globals / icon sets
# --------------------------------------------------------------------------
GAME_PROCS = ["Fallout76.exe", "Project76.exe", "Project76_GamePass.exe"]

falloutpath = None
class _Inputs(WindowsInputSimulator):
    """Same API; every key press marks the cached screenshot stale (the screen is about to change)."""
    LONG_HOLD = 0.6      # a hold this long (the walk's W / D legs) pauses and resumes mid-hold

    def press(self, key, time2):
        if time2 > self.LONG_HOLD:
            code = self.scan_codes[key.upper()]
            pause_control.hold(lambda: self.press_key(code), lambda: self.release_key(code), time2)
        else:
            super().press(key, time2)
        invalidate_frame()

    def arrow(self, key, hold=0.05):
        super().arrow(key, hold)
        invalidate_frame()

    def _mouse(self, flags, data=0):
        """One mouse SendInput (wheel / button). press.py's click_mouse hands Windows a Python list of two
        structs as if it were an array, which is not guaranteed to be contiguous: buttons go one at a time here."""
        extra = ctypes.c_ulong(0)
        ii = self.INPUT_I()
        ii.mi = self.MOUSEINPUT(0, 0, data, flags, 0, ctypes.pointer(extra))
        x = self.INPUT(type=win32con.INPUT_MOUSE, ii=ii)
        gamewin.send_input(x)

    def scroll(self, clicks=-1):
        """Mouse wheel, in clicks (negative = down). One click = 120 units, just enough to trigger a wheel."""
        self._mouse(0x0800, (int(clicks) * 120) & 0xFFFFFFFF)  # MOUSEEVENTF_WHEEL
        invalidate_frame()

    def left_click(self, hold=0.06):
        self._mouse(win32con.MOUSEEVENTF_LEFTDOWN)
        time.sleep(hold)
        self._mouse(win32con.MOUSEEVENTF_LEFTUP)
        invalidate_frame()


inputs = _Inputs()
empty_map_scans = 0

EVENT_ICONS = ["icons/lowresicon.png", "icons/mutieevent.png", "icons/lowresicon1.png"]
MAP_SCORE_ICON = "icons/scoreicon.png"
MAP_OPS_ICONS = ["icons/tester.png", "icons/tester1.png", "icons/tester2.png"]
MENU_ICONS = ["icons/menuicon.png", "icons/fo1menuicon.png"]
TAB_CONTINUE_ICONS = ["icons/tab_continue.png", "icons/tab_continue_selected.png"]  # "Tab) CONTINUE" prompt before the main menu

# HUD team panel ("CASUAL TEAM ... X1 BONUS!", bottom-left of your sample, 263x61 for one member).
# Its two labels are used to (a) tell whether the player is on a team and (b) find the panel so it can be
# ignored by the map detection: some map icon template false-matches inside it.
PLAYER_ON_TEAM_ICON = "icons/player_on_team.png"        # the word TEAM in the panel title (31x12)
PLAYER_TEAM_BONUS_ICON = "icons/player_team_bonus.png"  # the word BONUS! in the panel (36x11)
TEAM_PANEL_W, TEAM_PANEL_H = 263, 61                    # one member's panel
TEAM_LABEL_OFFSET, TEAM_LABEL_SIZE = (58, 2), (31, 12)  # top-left of TEAM inside the panel, and its size
TEAM_BONUS_OFFSET, TEAM_BONUS_SIZE = (224, 1), (36, 11)
TEAM_PANEL_MEMBER_ROW_H = 39                            # extra height per additional member (measured: 38.5 px)
TEAM_PANEL_MAX_MEMBERS = 4
# Text that only the map's event list shows (corroborates a lone icon match; the HUD never shows these)
MAP_LIST_MARKERS = ("public events", "head hunts", "mutated events", "nuke events", "seasonal events")

# Team types vary (Casual, plus legacy ones such as Roleplay), and the bonus runs X1..X4. So "on a team" must not
# depend on the type name or the multiplier: the labels are matched loosely (grayscale) and an OCR fallback
# reads "X1".."X4 BONUS" from the HUD corner. ESTIMATE: bottom-left HUD block, confirm with a screenshot.
TEAM_LABEL_CONFIDENCE = 0.8
TEAM_HUD_OCR_REGION = (0, 520, 360, 280)   # left, top, width, height in the 1280x800 window
TEAM_BONUS_RE = re.compile(r"\bx ?([1-4li]) ?bonus")
TEAM_TAB_MAX_PRESSES = 3
friends_list_at_top = False   # Right, Left reset already done in the open social menu
# "Pay N Caps to travel to this location?" (Yes / No) and "It costs N Caps. You do not have enough Caps..." (OK):
# the bot is fast travelling to a wrong (paid) location. NEVER pay: No (Down, Enter) or OK (Enter, Up x10).
PAY_CAPS_YESNO_ICON = "icons/PayCapsYesNo.png"      # Yes (highlighted) over No
PAY_CAPS_OK_ICON = "icons/PayCapsOk.png"            # the OK button
NOT_ENOUGH_CAPS_ICON = "icons/NotEnoughCaps.png"    # "You do not have enough"
PAY_CAPS_PROMPT_ICON = "icons/PayCapsPrompt.png"    # "Caps to travel to this location?"
CAPS_ICONS = (PAY_CAPS_YESNO_ICON, PAY_CAPS_OK_ICON, NOT_ENOUGH_CAPS_ICON, PAY_CAPS_PROMPT_ICON)
CAPS_CONFIDENCE = 0.8      # grayscale: these crops include the dim map behind the dialog
wrong_travel_times = []    # timestamps of caps prompts, to spot a loop
_scan_cache = {"t": 0.0, "words": None, "panel": None}   # words of the last map scan (re-used instead of a second OCR)
SCAN_CACHE_MAX_AGE = 20
RESET_UP_GAP = 0.07            # seconds between the Up presses of the list reset (was 0.15)
caps_interrupt = False     # press_join_enters stopped early because of a caps prompt
team_check_pending = False     # set by main(): check once, in game, that the player is on a team
team_check_attempts = 0
TEAM_CHECK_MAX_ATTEMPTS = 3
TEAM_CREATE_MAX_FAILURES = 2   # panel still missing after creating the team this many times -> ignore the team check
team_create_failures = 0
in_game_confirmed = False      # True once we KNOW we are in the game world (map opened, in an event, loaded after a join)
UNKNOWN_SCREEN_LOOPS = 3       # consecutive loops where the map will not open before a debug screenshot is saved
UNKNOWN_SHOT_COOLDOWN = 120    # seconds between debug screenshots
unknown_screen_count = 0
last_unknown_shot = 0.0
_panel_cache = {"t": 0.0, "origin": None}

# The "C.A.M.P. SLOTS" label of the map menu: it only exists on the map screen, so it is strong evidence by itself.
CAMP_SLOTS_ICON = "icons/camp_slots.png"
CAMP_SLOTS_CONFIDENCE = 0.8   # looser than the 0.9 default, matched in grayscale
LOG_ICON_MISSES = False       # True = log every "image not found" (with its best confidence) at DEBUG level
OK_ICON = "icons/ok.png"
OVERWEIGHT_ICON = "icons/overweight.png"
LOADING_ICON = "icons/loading.png"
ACTIVITY_SELECTED_ICON = "icons/event_selected_is_activity.png"  # the selected list row is an Activity
PUBLIC_SELECTED_ICON = "icons/event_selected_is_public.png"      # the selected list row is a Public event
NUKE_ZONE_SELECTED_ICON = "icons/nuke_zone_selected.png"         # the selected list row is a Nuke Blast Zone (treated like an Activity)
ACTIVITY_COOLDOWN = 20   # seconds to leave the event list alone after blocking an Activity
last_activity_block = 0.0

# Title screen: set after a title screen join starts loading, cleared by the first in-game +Homelander check
title_join_pending = False

# Set by scan_map: a seasonal name was read ONLY inside quotes (tracked-challenges list), never unquoted
last_seasonal_quoted_only = False

# Friend-follow feature. Each entry is a pool: drop extra variants in here if a match is flaky.
FRIEND_TAB_ICONS = {  # checked in this order
    "friends": ["icons/friends_tab.png"],
    "public": ["icons/PublicTeamTab.png"],   # PUBLIC TEAMS tab, SELECTED look (framed). Tab order: Recent, Friends, Team, Public Teams
    "team": ["icons/team_tab.png"],
    "recent": ["icons/recent_tab.png"],
}
HOMELANDER_ONLINE = ["icons/homelander_online.png", "icons/homelander_online_selected.png"]
HOMELANDER_SELECTED = ["icons/homelander_online_selected.png"]
HOMELANDER_VISITING = ["icons/homelander_visiting.png"]
# Plain "+Homelander" row (no status text) = he is in OUR server, selected or not.
HOMELANDER_SAME_SERVER = ["icons/homelander_in_server.png", "icons/homelander_in_server_selected.png"]
# ---- Starred / hearted friends (set from the UI) ----
# Starred = "+Homelander" role: joined first, in list order. Hearted = preferred by the friend world join protocol
# when no starred friend is online. Everything below still says "+Homelander": it now means "the starred friend(s)".
# "+Homelander" itself keeps the image checks above; any other name is read from the selected list row by OCR.
DEFAULT_FRIENDS = [{"name": "+Homelander", "star": True, "heart": False},
                   {"name": "+LuxDafuqs", "star": True, "heart": True}]
friends_config = [dict(f) for f in DEFAULT_FRIENDS]
star_target = None   # starred friend the last state read acted on: {"name", "kind": "image" | "ocr" | "icon", "index"}
# Selected list row = a filled yellow bar. Its colour pulses between ~(180,157,82) and ~(254,215,100) (RGB).
HIGHLIGHT_LO, HIGHLIGHT_HI = (140, 115, 45), (255, 235, 130)
HIGHLIGHT_MIN_ROW_PX = 150          # a bar row has at least this many highlight pixels (tab frames / text have fewer)
HIGHLIGHT_MIN_H, HIGHLIGHT_MAX_H = 14, 45
FRIEND_ROW_STEP_WAIT = 0.4          # seconds after a Down before reading the newly selected row

# +Homelander is checked when the event map comes up empty this many scans in a row
EMPTY_SCANS_BEFORE_FRIEND_CHECK = 4

# ---- Friend world join protocol (when +Homelander is offline / private) ----
ONLINE_SELECTED_ICON = "icons/online_selected.png"          # selected friend row showing "(Online)" = in ANOTHER world
ONLINE_UNSELECTED_ICON = "icons/online_not_selected.png"    # same label on an unselected row
ONLINE_SELECTED_HALF_WIDTH = 31     # px, half the width of online_selected.png (62 px)
ONLINE_UNSELECTED_HALF_WIDTH = 27   # px, half the width of online_not_selected.png (54 px)
FRIEND_NAME_WIDTH = 280             # px of the row, left of the "(Online)" label, that holds the name
FRIEND_NAME_MATCH = 0.85            # fuzzy name match (OCR slips); 1.0 = exact only
FRIEND_NAME_MIN_LEN = 3             # an OCR reading shorter than this is noise: use the list position instead
FRIEND_HOP_AFTER_SECONDS = 180      # after the first hop: stay this long with no events before hopping again (0 = hop at every check)
MAX_FRIEND_DOWN_PRESSES = 40

last_friend_check = time.time()  # time of the last +Homelander check (informational)

# Friend hopping memory (wiped when +Homelander's server is reached)
friend_memory = {"joined": [], "seen": []}   # normalised names: friends joined this session / friends noted on the list
server_since = time.time()                    # when we arrived in the current server
last_event_activity = time.time()             # last time we joined, or were inside, an event
homelander_join_pending = False               # we joined +Homelander and still have to confirm it worked

# Event priority: 1 Head Hunt, 2 Mutated, 3 Nuke, 4 Other public event
PRIORITY_CHECK_INTERVAL = 60   # seconds between "is something better running?" map checks while in an event
RESET_UP_PRESSES = 10          # Up presses to guarantee the list selection is back on Daily Op
last_priority_check = time.time()
joined_priority = None         # priority of the event we last joined (HUD text may not show "mutated")

# Fast travel upgrade: Escape out of a fast travel if a better event shows up on screen
FAST_TRAVEL_CANCEL_COOLDOWN = 60   # never cancel twice within this many seconds (prevents loops)
FAST_TRAVEL_MAX_WAIT = 120         # ignore "fast travel" text that stays on screen this long
last_fast_travel_cancel = 0.0
fast_travel_since = None
fast_travel_friend_checked = False  # once per fast travel: has +Homelander been checked yet?

# Completed: an event / head hunt just finished -> go find the next one
COMPLETED_COOLDOWN = 20   # seconds between "completed" reactions (the banner lingers)
last_completed_handled = 0.0
events_finished = 0             # completed / failed banners handled (the Scrap Bot's "run one event" waits on it)
open_map_after_completion = True   # False while the Scrap Bot runs one event: stop at the banner, don't join the next
EMOTE_KEY = "g"          # opens the emote wheel
EMOTE_WAIT = 2.0         # seconds to let the salute play before looking for the next event
# "Your Party Favor:" on screen (seen by image or read by OCR) -> heart emote (G, wheel UP 1, left click), then carry on.
PARTY_FAVOR_ICON = "icons/YourPartyFavor.png"
PARTY_FAVOR_CONFIDENCE = 0.8     # grayscale
PARTY_FAVOR_REARM = 20           # seconds the text must be gone before it can trigger another heart (one heart per sighting)
party_favor_last_seen = 0.0
# The "Event Completed: Head Hunt" banner is only on screen for a few seconds, so the waits that watch for it must not
# sleep through it (they used to sleep 10s between screen reads).
COMPLETION_POLL_SECONDS = 3
# Banner read without its verb ("Event ... Head Hunt", the word 'completed' not read): still counts, as long as the live
# tracker words (bounty / hunting) are gone. False = require a completed / complete word.
HEAD_HUNT_BANNER_LOOSE = True
_last_near_miss_log = 0.0

# Team greeting (greet protocol): a greeted friend joins the team -> heart emote, then robot emote.
# Greeted = everyone in GREET_ALWAYS plus every friend hearted OR starred in the UI's Friends box. A greeted friend who
# is already on the team when the bot first sees the panel gets the heart + robot too (we love them, and the robot
# says we can't answer: it's a bot).
GREET_ALWAYS = []   # names greeted even when not on the Friends tab (none by default)
TEAM_GREET_READ_SECONDS = 4     # the HUD team panel is read at most this often (unchanged rows reuse their last read)
TEAM_GREET_ABSENT_READS = 3     # gone from the panel this many reads in a row = left the team (a rejoin greets again)
TEAM_GREET_COOLDOWN = 180       # seconds before the same friend can be greeted again (safety net; was 600, which
                                # also swallowed a real leave + rejoin within 10 minutes)
TEAM_GREET_PENDING_MAX = 120    # a greet that could not be played (loading, fast travel) is dropped after this long
TEAM_MAP_PEEK_SECONDS = 15      # map open and the team panel not seen for this long: close the map to look at it
TEAM_MAP_PEEK_BACKOFF = 60      # ...but only this often once a few peeks found no panel (labels not matching)
team_greet = {"present": {}, "greeted": {}, "last_read": 0.0, "seeded": False,
              "pending": {},        # normalised name -> when the join was seen (greeted as soon as the screen allows)
              "panel_seen": 0.0,    # last time the HUD team panel was on screen and read
              "last_peek": 0.0, "peek_misses": 0}

# Start-up: the starred friend (+Homelander) is checked BEFORE a team is created. If he is online in another
# world we join him first; the team is only created once he is confirmed in OUR world (or no friend is starred).
STAR_RECHECK_SECONDS = 90       # team still waiting on him: look at the Friends list again this often
startup_star_pending = False    # set by main(): do the start-up starred friend check once we are in game
star_confirmed = False          # a starred friend was seen in OUR world since the last server change
last_star_check = 0.0
_star_wait_logged = 0.0

# Respawn
respawn_active = False    # we are mid respawn (so an open social menu belongs to the respawn)
dying_only_loops = 0      # loops where only "Critically Injured" was readable (no prompt yet)

# Vendor symbol (green V in a ring) on the map: reset the list position with  M, M, Up, Z, Up x10.
VENDOR_SYMBOL_ICON = "icons/VendorSymbol.png"
VENDOR_CONFIDENCE = 0.85      # grayscale
VENDOR_RESET_MAX = 3          # resets allowed within VENDOR_RESET_WINDOW; more than that = the symbol is not going away
VENDOR_RESET_WINDOW = 120     # seconds
VENDOR_IGNORE_SECONDS = 300   # how long the symbol is ignored once it will not go away (stops a reset loop / Z toggling)
vendor_reset_times = []
vendor_ignore_until = 0.0

# Tier 4 only: normal public events and nothing better for a while -> see where +Homelander is.
TIER4_ONLY_CHECK_SECONDS = 60   # this long running only tier 4 events triggers the +Homelander check
TIER4_CHECK_HOPS = True         # +Homelander offline / private at that check: use the friend world join protocol (False = just stay)
tier4_since = None              # when the current run of tier-4-only events began (None = not in one)
tier4_check_suppressed = False  # +Homelander is in our server: no more tier-4 checks until the run is broken
last_homelander_state = None    # what the last +Homelander check saw: online / visiting / same_server / None

# Head Hunt in progress: finish it before any +Homelander check (the tier-4 check never interrupts one).
HEAD_HUNT_OPEN_TIMEOUT = 180    # a Head Hunt not seen for this long is treated as over (in case the banner was missed)
head_hunt_open = False
head_hunt_seen_at = 0.0

# +Homelander in a PRIVATE world: probably just resetting his bot. Carry on as normal, but look again after every
# map opening and every loading screen. "(Online)" next to his name = online in ANOTHER world = not ours: join him.
homelander_private = False
PRIVATE_WATCH_MIN_GAP = 15      # seconds between those looks (the map can open every few seconds)
last_private_watch = 0.0
_in_private_watch = False
loading_seen = False

# Seasonal event followthrough: join it, fast travel to it again every SEASONAL_REPEAT_SECONDS (or as soon as
# possible after a loading screen), and wait for "<event> completed" or "<event> failed".
SEASONAL_REPEAT_SECONDS = 20
SEASONAL_MAX_MISSES = 3         # map scans in a row where the event is not listed any more -> it is over
SEASONAL_MAX_SECONDS = 1500     # safety net: give up following after this long, whatever the banner did
SEASONAL_REJOIN_BLOCK = 600     # an event that completed / failed is not joined again for this long
seasonal_active = None          # {"name", "started", "last_travel", "misses"} while following one
seasonal_done = {}              # seasonal name -> when it completed / failed
last_scan_seasonal_name = None  # the seasonal event the last map scan found

# Auto Scrap Bot: a starred friend read as anything but Online / In our server (private, offline) starts the Scrap Bot
# inside this process. While it runs it looks for him: after the Whitespring Mall load, at every walk checkpoint and
# every SCRAP_FRIEND_CHECK_SECONDS while scrapping. Online -> stop scrapping and join him; in our server -> stop
# scrapping; anything else -> carry on. Then events as normal, until he is read away again.
AUTO_SCRAP_ENABLED = True
AUTO_SCRAP_REARM_SECONDS = 3600   # he stays away: scrap again after this long (re-armed at once when he is seen back)
SCRAP_EVENT_CHECK_SECONDS = 60   # while scrapping: look at the event list this often (events beat scrapping)
SCRAP_FRIEND_CHECK_SECONDS = 7    # while scrapping: social menu check this long after the last one finished
auto_scrap = {"armed": True, "pending": None, "active": False, "finished": 0.0, "settings": None,
              "deferred_logged": 0.0}

# Which event are we loading into? (event_context.py) The EVENT DETAILS loading card names it; with no card, it is the
# event the bot was joining; no join = not an event. current_event is the latest answer.
loading_ctx = event_context.LoadingContext()
current_event = {"name": None, "kind": None, "how": None, "t": 0.0}

# S.C.O.R.E. booster (see score_boost.py). The tracker posts its state to the Control Panel.
boost = score_boost.BoostTracker(on_change=live_status.post_boost, on_timer=live_status.post_boost_timer)


# --------------------------------------------------------------------------
# Workbench menus: the event bot must never sit in one (left open by the player or the Scrap Bot)
# --------------------------------------------------------------------------
WORKBENCH_HINT_WORDS = ("inspect", "extract", "craft", "modify", "repair", "scrap", "lock all", "junk")
# ("sort" is left out on purpose: the map's event list has "R) SORT" and "TAB) EXIT" too)
WORKBENCH_EXIT_KEYS = ("tab", "esc", "esc")   # TAB) EXIT first; Esc only while a menu is still detected


# Text only the map (normal or SELECT RESPAWN LOCATION) shows. The map's Challenges panel lists "Scrap junk to produce
# ..." challenges and its hint bar has "TAB) EXIT", which used to read as a workbench menu: Tab then closed the respawn
# map, Space respawned, and round it went.
MAP_ONLY_WORDS = ("respawn", "photomode", "place marker", "zoom", "challenges", "mapbook", "expeditions",
                  "campslots", "c.a.m.p")
CHALLENGE_SCRAP_RE = re.compile(r"scrap\s+\S*\s*to\s+produce|ultracite\s+scrap")


def workbench_text(words):
    """Hint-bar words of a workbench menu (scrap / craft / modify): 'exit' plus two more of its prompts.
    Never on the map: its challenge list ("Scrap junk to produce ...") and TAB) EXIT look the same to this test."""
    t = " ".join(words).lower() if words else ""
    if not t or "exit" not in t:
        return False
    if any(m in t for m in MAP_ONLY_WORDS) or camp_slots_text(words):
        return False
    t = CHALLENGE_SCRAP_RE.sub(" ", t)   # challenge / tracker lines naming scrap are not the hint bar
    return sum(w in t for w in WORKBENCH_HINT_WORDS) >= 2


def workbench_menu(words=None):
    """'scrap menu' / 'workbench menu' if one is open, else None. The pixel check is ~free; OCR only if it hits."""
    invalidate_frame()
    f = sv.to_frame(grab_frame())
    if sv.selected_tab_box(f) is not None and sv.parse_hint(sv.hint_text(f))["in_menu"]:
        return "scrap menu"
    if words is not None and workbench_text(words):
        return "workbench menu"
    return None


def leave_workbench(kind):
    """Close the workbench menu (TAB, then Esc), checking before every press so Esc never opens the pause menu."""
    logger.info(f"In a {kind} at a workbench. Leaving it and going back to normal operations.")
    invalidate_frame()
    if sv.popup_box(sv.to_frame(grab_frame())) is not None:   # a SCRAP THIS ITEM? box: the event bot never scraps
        logger.info("A SCRAP THIS ITEM? box is open: Tab) CANCEL first.")
        inputs.press("tab", 0.1)
        time.sleep(1.0)
    for key in WORKBENCH_EXIT_KEYS:
        inputs.press(key, 0.1)
        time.sleep(1.2)
        still = workbench_menu() if kind == "scrap menu" else workbench_menu(read_screen_words())
        if not still:
            logger.info("Workbench menu closed.")
            return True
    logger.warning("Workbench menu still detected after TAB / Esc. Carrying on; it is checked again next loop.")
    return True


# --------------------------------------------------------------------------
# Favorites weapon wheel: opens when Q / a favorite key is held or stuck. Tab closes it.
# --------------------------------------------------------------------------
WHEEL_EXIT_TRIES = 3


def weapon_wheel_text(words):
    """The wheel's bottom hint bar: 'FAVORITES ... Mousewheel) SCROLL  Space) SELECT ... C) CHANGE  X) INSPECT/REPAIR'."""
    t = " ".join(words).lower() if words else ""
    hits = sum(k in t for k in ("favorites", "mousewheel", "scroll", "select", "change", "inspect/repair"))
    return "favorites" in t and hits >= 3


def close_weapon_wheel(words=None):
    """Tab (only while the wheel text is still read), re-reading after every press. True if it was open."""
    if words is None:
        words = read_screen_words()
    if not weapon_wheel_text(words):
        return False
    for n in range(WHEEL_EXIT_TRIES):
        logger.info(f"Favorites weapon wheel is open. Pressing Tab to close it ({n + 1}/{WHEEL_EXIT_TRIES}).")
        inputs.press("tab", 0.1)
        time.sleep(1.0)
        words = read_screen_words()
        if not weapon_wheel_text(words):
            logger.info("Weapon wheel closed.")
            return True
    logger.warning("Weapon wheel still detected after Tab. Carrying on; it is checked again next loop.")
    return True


# --------------------------------------------------------------------------
# Challenges screen (Seasons > Challenges): Tab) BACK. Its rows name events, so it must never be read as a HUD.
# --------------------------------------------------------------------------
CHALLENGES_EXIT_KEYS = ("tab", "tab", "esc")   # one at a time, a look after each. Never X (GO TO SEASON), Enter, Space, R


def challenges_screen_text(words):
    return mv.challenges_screen_hint(words)


def leave_challenges_screen(words=None):
    """Tab) BACK (then Tab, then Esc if it is still up), re-reading the screen after every key. True if it was open."""
    if words is None:
        words = read_screen_words()
    if not challenges_screen_text(words):
        return False
    for n, key in enumerate(CHALLENGES_EXIT_KEYS):
        logger.info(f"Challenges screen is open (its event names are not the HUD). Pressing {key.title()} "
                    f"({n + 1}/{len(CHALLENGES_EXIT_KEYS)}).")
        inputs.press(key, 0.1)
        time.sleep(1.2)
        invalidate_frame()
        words = read_screen_words()
        if not challenges_screen_text(words):
            logger.info("Challenges screen closed.")
            return True
    logger.warning("Challenges screen still detected after Tab / Esc. Carrying on; it is checked again next loop.")
    return True


# --------------------------------------------------------------------------
# Known Yes/No style message boxes: pick the right choice, Enter, carry on
# --------------------------------------------------------------------------
# (name, test on the box text, word the highlighted choice must contain before Enter)
KNOWN_DIALOGS = [
    ("Survival Tent could not be placed",
     lambda n: "survival tent" in n or "stay on this world" in n or ("tent" in n.split() and "placed" in n),
     "stay"),            # Stay On This World (NOT "Try to Find Another World", which would leave the server)
    ("Leave your current team?",
     lambda n: "leave your current team" in n or "leave your team" in n or "leave team" in n,
     "yes"),
]


def dialog_step():
    """
    A gold-bordered message box we know is up: make sure the right choice is highlighted (Up moves to it, the
    wanted one is the top choice in both), press Enter, check it closed. False if no known box is on screen.
    The box itself must be found (pixels) before its text counts, so a 'Leave Team' button elsewhere (social menu)
    is never mistaken for it.
    """
    invalidate_frame()
    f = sv.to_frame(grab_frame())
    box = sv.popup_box(f)
    if box is None:
        return False
    text = norm_text(sv.ocr(f, box, psm=6, scale=2))
    match = next(((name, want) for name, test, want in KNOWN_DIALOGS if test(text)), None)
    if match is None:
        return False
    name, want = match
    logger.info(f"'{name}' box on screen: choosing '{want}' and pressing Enter.")
    for _ in range(3):
        opt_box = sv.highlighted_option(f, box)
        opt = sv.ocr(f, opt_box, psm=7, scale=3, accept=lambda t: len(t) >= 2) if opt_box else ""
        if not opt or want in opt:
            break
        logger.info(f"Highlighted choice is {opt!r}, not '{want}': Up.")
        inputs.arrow("up")
        time.sleep(0.4)
        invalidate_frame()
        f = sv.to_frame(grab_frame())
        box = sv.popup_box(f) or box
    else:
        logger.warning(f"Could not get '{want}' highlighted in the '{name}' box. Not pressing Enter.")
        return True
    inputs.press("enter", 0.1)
    time.sleep(1.5)
    invalidate_frame()
    still = sv.popup_box(sv.to_frame(grab_frame()))
    logger.info(f"'{name}' box {'still up, will look again next loop' if still else 'closed'}. Carrying on.")
    return True


def known_dialog_in_words(words):
    """Name of a KNOWN_DIALOGS message box whose text is in these OCR words (text only), else None."""
    if weapon_wheel_text(words):   # its "T) SURVIVAL TENT" hint is not the Survival Tent box
        return None
    n = norm_text(" ".join(words)) if words else ""
    return next((name for name, test, want in KNOWN_DIALOGS if test(n)), None)


# --------------------------------------------------------------------------
# "You are too close to fast travel." [OK]: we are already at that event
# --------------------------------------------------------------------------
TOO_CLOSE_REGION = (240, 200, 800, 400)   # middle of the 1280x800 window, where the game's message boxes sit
TOO_CLOSE_MEMORY = 900                    # seconds an event stays "we are already here" (cleared on any loading)
TOO_CLOSE_MEMORY_SEASONAL = 120           # the seasonal followthrough re-travels on purpose: shorter memory
too_close_events = []                     # [{"kind", "name", "t"}]
last_join_attempt = {"kind": None, "name": None, "t": 0.0}
last_selected_public_name = None          # event name read off the selected list row (selected_public_kind)
last_scan_name = None                     # event name behind scan_map's best priority
last_list_names = {}                      # row index -> event name, from the last one-pass list read
too_close_interrupt = False               # press_join_enters hit the message (finish_join then stays put)


def is_too_close_text(text):
    n = norm_text(text)
    return "too close" in n or ("close" in n.split() and "fast travel" in n)


def too_close_visible(words=None):
    """The 'too close to fast travel' box is on screen (from words already read, else one OCR of the middle)."""
    if words and is_too_close_text(" ".join(words)):
        return True
    invalidate_frame()
    f = sv.to_frame(grab_frame())
    return is_too_close_text(sv.ocr(f, TOO_CLOSE_REGION, psm=6, scale=2, accept=is_too_close_text))


def note_join_attempt(kind, name=None):
    last_join_attempt.update(kind=kind, name=name, t=time.time())
    loading_ctx.note_intent(kind, name, "event")


def _same_event(a, b):
    return bool(a and b) and SequenceMatcher(None, norm_text(a), norm_text(b)).ratio() >= 0.85


def too_close_blocked(kind=None, name=None):
    """True if we were told we are too close to this event (by name; by kind when either name is unknown)."""
    now = time.time()
    too_close_events[:] = [e for e in too_close_events if now - e["t"] < (
        TOO_CLOSE_MEMORY_SEASONAL if e["kind"] == 0 else TOO_CLOSE_MEMORY)]
    for e in too_close_events:
        if name and e["name"]:
            if _same_event(name, e["name"]):
                return True
        elif kind is not None and e["kind"] == kind:
            return True
    return False


JOIN_STUCK_LIMIT = 3            # the map stays open after the join keys this many times for one event...
JOIN_STUCK_WINDOW = 180         # ...within this many seconds -> stop trying that event (stops a join loop)
join_stuck = []                 # [(t, kind, name)]


def note_join_stuck(kind):
    """Safety net: the same event keeps leaving the map open after the join keys. True if it is now blocked."""
    now = time.time()
    name = last_join_attempt["name"] if now - last_join_attempt["t"] < 60 else None
    join_stuck[:] = [j for j in join_stuck if now - j[0] < JOIN_STUCK_WINDOW] + [(now, kind, name)]
    same = [j for j in join_stuck if j[1] == kind and (not name or not j[2] or _same_event(j[2], name))]
    if len(same) < JOIN_STUCK_LIMIT:
        return False
    join_stuck.clear()
    logger.warning(f"Joining the {PRIORITY_LABELS.get(kind, 'event')}{' ' + repr(name) if name else ''} left the "
                   f"map open {JOIN_STUCK_LIMIT} times. Treating it like 'too close to fast travel'.")
    too_close_events.append({"kind": kind, "name": name, "t": now})
    at_event_already(kind, name, "the join keeps failing")
    return True


def forget_too_close(reason):
    if too_close_events:
        logger.info(f"Forgetting 'too close to fast travel' events ({reason}).")
        too_close_events.clear()


def at_event_already(kind, name, why):
    """We are at this event: stop trying to travel to it and wait in it like any joined event."""
    global joined_priority, last_priority_check
    label = PRIORITY_LABELS.get(kind, "event")
    logger.info(f"Already at the {label}{' ' + repr(name) if name else ''} ({why}). Not fast travelling to it; "
                "waiting in it.")
    if map_visible():
        close_map()
    if kind is not None:
        joined_priority = kind
        note_event_tier(kind)
    note_event_activity()
    last_priority_check = time.time()
    if kind == 0 and seasonal_active is not None:
        seasonal_active["last_travel"] = time.time()   # the followthrough tries again later, not every loop
        seasonal_active["misses"] = 0
    time.sleep(COMPLETION_POLL_SECONDS)


def handle_too_close(where):
    """The message is up: remember which event it was about, OK it, and treat that event as joined."""
    a = last_join_attempt
    recent = time.time() - a["t"] < 60
    kind, name = (a["kind"], a["name"]) if recent else (None, None)
    if kind is not None or name:
        too_close_events[:] = [e for e in too_close_events
                               if not (_same_event(e["name"], name) or (e["kind"] == kind and not e["name"]))]
        too_close_events.append({"kind": kind, "name": name, "t": time.time()})
        mins = (TOO_CLOSE_MEMORY_SEASONAL if kind == 0 else TOO_CLOSE_MEMORY) // 60
        logger.info(f"'You are too close to fast travel' ({where}): remembering the "
                    f"{PRIORITY_LABELS.get(kind, 'event')}{' ' + repr(name) if name else ''} for {mins} min.")
    else:
        logger.info(f"'You are too close to fast travel' ({where}), but no recent join attempt to pin it on.")
    for _ in range(2):   # OK it
        inputs.press("enter", 0.1)
        time.sleep(0.6)
        if not too_close_visible():
            break
    if kind is not None:
        at_event_already(kind, name, "too close to fast travel")
    elif map_visible():
        close_map()
    return True


# --------------------------------------------------------------------------
# Game process / window management
# --------------------------------------------------------------------------
def fo76running():
    for process in psutil.process_iter(['pid', 'name']):
        try:
            if process.info['name'] in GAME_PROCS:
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            pass
    return False


def close_exe():
    killed = False
    for proc in psutil.process_iter(['pid', 'name']):
        try:
            if proc.info['name'] in GAME_PROCS:
                proc.kill()
                killed = True
                logger.info("Game process killed via psutil.")
        except (psutil.NoSuchProcess, psutil.AccessDenied) as e:
            logger.warning(f"Could not kill game process: {e}")
    if killed:
        time.sleep(5)
    while fo76running():
        logger.info("Game still running, attempting taskkill.")
        if sys.platform.startswith("linux"):
            subprocess.call(["pkill", "-9", "-f", "Fallout76.exe"])
        else:
            subprocess.call(["taskkill", "/f", "/im", "Fallout76.exe"])
        time.sleep(2)
    logger.info("Game process closed.")


STEAM_APP_ID = "1151340"


def launch_game_linux():
    """Linux: the game runs through Steam (Proton), so Steam starts it by its app id. True if a launch was asked."""
    import shutil
    flatpak_steam = os.path.isdir(os.path.expanduser("~/.var/app/com.valvesoftware.Steam"))
    for cmd in (["steam", "-applaunch", STEAM_APP_ID],
                ["flatpak", "run", "com.valvesoftware.Steam", "-applaunch", STEAM_APP_ID] if flatpak_steam else None,
                ["xdg-open", f"steam://rungameid/{STEAM_APP_ID}"]):
        if cmd and shutil.which(cmd[0]):
            logger.info(f"Launching game through Steam: {' '.join(cmd)}")
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return True
    logger.error("Could not start Fallout 76: no Steam found (steam, the Steam Flatpak or xdg-open).")
    return False


def open_exe():
    try:
        if sys.platform.startswith("linux"):
            if not launch_game_linux():
                return False
        elif not falloutpath or not os.path.exists(falloutpath):
            logger.error(f"Fallout 76 executable path not valid: {falloutpath}")
            return False
        else:
            logger.info(f"Launching game: {falloutpath}")
            subprocess.Popen(falloutpath)

        tries = 0
        while not fo76running() and tries < 6:
            time.sleep(10)
            tries += 1
        if not fo76running():
            logger.warning("Game did not start after 60 seconds.")
            return False

        for i in range(10):
            if switch_to_application(open_if_not_found=False, tries=1):
                return True
            logger.warning(f"Failed to switch window, attempt {i + 1}. Retrying in 5s.")
            time.sleep(5)
        logger.error("Failed to switch to game window after multiple tries.")
        return False
    except Exception:
        logger.exception("Exception during open_exe:")
        return False


GAME_WINDOW_TITLES = ("Fallout76", "Project76")
FOCUS_TRIES = 10                 # tries to bring the game window to the front before the self-destruct warning
FOCUS_RETRY_WAIT = 2.0
SELF_DESTRUCT_SECONDS = 30       # the warning's countdown before the game client is restarted
SELF_DESTRUCT_WAIT = 120         # after NOOOO!: how long to wait for the player to click the game window


def find_game_window():
    """The game's window handle, or 0."""
    if gamewin.enabled():          # the window picked in the Control Panel, else Fallout76 / Project76
        return gamewin.find_window()
    for title in GAME_WINDOW_TITLES:
        try:
            hwnd = win32gui.FindWindow(None, title)
        except Exception:
            hwnd = 0
        if hwnd:
            return hwnd
    return 0


def game_is_foreground():
    hwnd = find_game_window()
    if gamewin.enabled():          # Background Mode never needs the front: open and not minimized is enough
        try:
            return bool(hwnd) and not win32gui.IsIconic(hwnd)
        except Exception:
            return False
    try:
        return bool(hwnd) and win32gui.GetForegroundWindow() == hwnd and not win32gui.IsIconic(hwnd)
    except Exception:
        return False


def focus_window(hwnd):
    """
    One go at putting the window in front. Windows refuses SetForegroundWindow to a background process now and
    then (it raises instead): borrowing the foreground window's input thread, and a tap of Alt, get round that.
    True if the window is in front afterwards.
    """
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            time.sleep(0.2)
    except Exception:
        pass
    user32 = getattr(getattr(ctypes, "windll", None), "user32", None)
    for how in ("plain", "attach", "alt"):
        try:
            if how == "plain":
                win32gui.SetForegroundWindow(hwnd)
            elif user32 is not None and how == "attach":
                fg = user32.GetForegroundWindow()
                fg_thread = user32.GetWindowThreadProcessId(fg, None)
                me = ctypes.windll.kernel32.GetCurrentThreadId()
                attached = fg_thread and fg_thread != me and user32.AttachThreadInput(me, fg_thread, True)
                try:
                    user32.BringWindowToTop(hwnd)
                    user32.SetForegroundWindow(hwnd)
                finally:
                    if attached:
                        user32.AttachThreadInput(me, fg_thread, False)
            elif user32 is not None and how == "alt":
                user32.keybd_event(0x12, 0, 0, 0)          # Alt down / up: Windows then allows the switch
                user32.keybd_event(0x12, 0, 0x0002, 0)
                user32.SetForegroundWindow(hwnd)
        except Exception:
            pass
        time.sleep(0.1)
        try:
            if win32gui.GetForegroundWindow() == hwnd:
                return True
        except Exception:
            pass
    return False


def switch_to_application(open_if_not_found=True, tries=FOCUS_TRIES):
    """
    Bring the game window to the front. Not running at all: start it (open_if_not_found). Running: up to `tries`
    goes at focusing its window (waiting for the window if the game is still starting). False if it never came to
    the front: the caller decides (the event bot asks before restarting it: game_unreachable).
    """
    pause_control.wait_if_paused()     # F7: the game is never brought back to the front while paused
    hwnd = find_game_window()
    if not hwnd:
        if fo76running():
            logger.warning("Fallout 76 is running but its window isn't there (yet). Waiting for it.")
            for _ in range(tries):
                time.sleep(FOCUS_RETRY_WAIT)
                hwnd = find_game_window()
                if hwnd:
                    break
            else:
                logger.error(f"Fallout 76 is running but no game window appeared in "
                             f"{int(tries * FOCUS_RETRY_WAIT)}s.")
                return False
        else:
            logger.warning("Fallout 76 window not found (the game isn't running).")
            if open_if_not_found:
                time.sleep(5)
                return open_exe()
            return False

    if gamewin.enabled():
        # Background Mode: never take the focus here. The window only has to be open, not minimized (a minimized
        # game stops drawing) and at Bot Resolution; keys borrow the focus themselves, only when they must.
        return gamewin.prepare(hwnd)
    try:
        if win32gui.GetForegroundWindow() == hwnd and not win32gui.IsIconic(hwnd):
            return True   # already focused: skip the 0.1s focus dance every step
    except Exception:
        pass
    for attempt in range(tries):
        if focus_window(hwnd):
            if attempt:
                logger.info(f"Game window in front (attempt {attempt + 1}/{tries}).")
            return True
        logger.warning(f"Game window not in front yet (attempt {attempt + 1}/{tries}).")
        time.sleep(FOCUS_RETRY_WAIT)
        hwnd = find_game_window() or hwnd
    logger.error(f"Could not bring Fallout 76 to the front after {tries} tries.")
    return False


def game_unreachable():
    """
    The game window wouldn't come to the front. Not running: False (the main loop starts it). Running: never
    killed straight away. The self-destruct warning counts down first: NOOOO! stops it (then the player clicks the
    game window), clicking the game window stops it too, and only a countdown that runs out restarts the game.
    Returns False = restart the game client, True = carry on.
    """
    if not fo76running():
        return False
    logger.warning(f"Fallout 76 is open but won't come to the front. Self-destruct warning: "
                   f"{SELF_DESTRUCT_SECONDS}s to stop it (NOOOO!) or click the game window.")
    import self_destruct
    answer = self_destruct.countdown(SELF_DESTRUCT_SECONDS, focused=game_is_foreground)
    if answer == "focused":
        logger.info("Self-destruct stopped: the game window is in front again. Carrying on.")
        return True
    if answer == "stopped":
        logger.info(f"Self-destruct stopped (NOOOO!). Waiting up to {SELF_DESTRUCT_WAIT}s for you to click the "
                    "game window.")
        end = time.time() + SELF_DESTRUCT_WAIT
        while time.time() < end:
            if game_is_foreground():
                logger.info("Game window in front. Carrying on.")
                return True
            time.sleep(1)
        logger.info("The game window still isn't in front. Trying again (the warning comes back if it can't).")
        return True
    logger.warning("Self-destruct countdown ran out: restarting the game client.")
    return False


# --------------------------------------------------------------------------
# Image helpers
# --------------------------------------------------------------------------
GAME_REGION = (0, 0, 1280, 800)   # the game is forced to 1280x800 at 0,0 by main(); no need to scan the whole monitor
FRAME_MAX_AGE = 0.35              # seconds a screenshot may be shared between icon searches
_frame = {"t": 0.0, "img": None}
_needles = {}


def invalidate_frame():
    _frame["t"] = 0.0


def grab_frame():
    """One shared screenshot for all icon searches in the same moment (was: one full-screen grab PER icon)."""
    now = time.time()
    if _frame["img"] is None or now - _frame["t"] > FRAME_MAX_AGE:
        _frame["img"] = gamewin.screenshot(region=GAME_REGION)
        _frame["t"] = time.time()
    return _frame["img"]


def _needle(path):
    img = _needles.get(path)
    if img is None:
        from PIL import Image
        img = Image.open(path).convert("RGB")
        _needles[path] = img
    return img


def find_icon_positions(icon_image, confidence=0.9, grayscale=False):
    try:
        path = resource_path(icon_image)
        hay = grab_frame()
        ox, oy = GAME_REGION[0], GAME_REGION[1]
        out = []
        for loc in pyautogui.locateAll(_needle(path), hay, confidence=confidence, grayscale=grayscale):
            cx, cy = pyautogui.center(loc)
            out.append((cx + ox, cy + oy))
        return out
    except pyautogui.ImageNotFoundException:
        return []
    except Exception as e:
        if "ImageNotFound" in type(e).__name__ or "Could not locate" in str(e):
            if LOG_ICON_MISSES:
                logger.debug(f"{icon_image}: {e}")
            return []
        logger.error(f"Icon search error for {icon_image}: {e}")
        return []


def find_any(icon_list, **kw):
    found = []
    for icon in icon_list:
        found += find_icon_positions(icon, **kw)
    return found


def icon_exists(icon):
    return os.path.exists(resource_path(icon))


def team_panel_rect():
    """
    (left, top, right, bottom) of the HUD team panel on screen, or None when not on a team.
    Found from the TEAM / BONUS! labels and their known position inside the panel. Cached for 3s.
    """
    origin = team_panel_origin()
    if origin is None:
        return None
    left, top = origin
    extra = TEAM_PANEL_MEMBER_ROW_H * (TEAM_PANEL_MAX_MEMBERS - 1)
    return left - 6, top - 6, left + TEAM_PANEL_W + 6, top + TEAM_PANEL_H + extra + 6


def team_panel_origin(max_age=3.0):
    """(left, top) of the HUD team panel, from its TEAM / BONUS! labels, or None when it isn't on screen."""
    now = time.time()
    if now - _panel_cache["t"] < max_age:
        return _panel_cache["origin"]
    origin = None
    # BONUS! first: it is right-aligned, so its offset is the same for every team type. The TEAM word moves
    # with the type name (CASUAL TEAM vs a longer legacy name), so it is only a fallback.
    for icon, off, size in ((PLAYER_TEAM_BONUS_ICON, TEAM_BONUS_OFFSET, TEAM_BONUS_SIZE),
                            (PLAYER_ON_TEAM_ICON, TEAM_LABEL_OFFSET, TEAM_LABEL_SIZE)):
        if not icon_exists(icon):
            continue
        pos = find_icon_positions(icon, confidence=TEAM_LABEL_CONFIDENCE, grayscale=True)
        if pos:
            cx, cy = pos[0]
            origin = (cx - size[0] // 2 - off[0], cy - size[1] // 2 - off[1])
            break
    _panel_cache["t"] = now
    _panel_cache["origin"] = origin
    return origin


def find_map_icons(icons, **kw):
    """Map icon matches, minus any inside the HUD team panel (a known false-match zone)."""
    found = find_icon_positions(icons, **kw) if isinstance(icons, str) else find_any(icons, **kw)
    rect = team_panel_rect()
    if rect and found:
        found = [p for p in found if not (rect[0] <= p[0] <= rect[2] and rect[1] <= p[1] <= rect[3])]
    return found


def map_evidence():
    camp = []
    if icon_exists(CAMP_SLOTS_ICON):
        camp = find_map_icons(CAMP_SLOTS_ICON, confidence=CAMP_SLOTS_CONFIDENCE, grayscale=True)
    return {"score": find_map_icons(MAP_SCORE_ICON),
            "ops": find_map_icons(MAP_OPS_ICONS),
            "events": find_map_icons(EVENT_ICONS),
            "camp": camp}


def camp_slots_text(words):
    """'C.A.M.P. SLOTS' read by OCR ('c.a.m.p. slots' -> 'c a m p slots' -> 'campslots')."""
    return "campslots" in norm_text(" ".join(words)).replace(" ", "")


def map_list_words(words):
    """Map-only text is on screen: the C.A.M.P. SLOTS label, or the event list headers."""
    norm = norm_text(" ".join(words))
    return camp_slots_text(words) or "activities" in norm.split() or any(m in norm for m in MAP_LIST_MARKERS)


def map_state():
    """
    Is the map open? Returns (state, evidence, words); words is set when the screen had to be read.
      open   - the C.A.M.P. SLOTS label matched, OR two kinds of map icon matched,
               OR one kind matched AND map text (C.A.M.P. SLOTS, the event list, respawn) is on screen
      weak   - a lone icon match with no map text: a false match, not the map
      closed - nothing matched
    """
    ev = map_evidence()
    kinds = sum(bool(v) for v in ev.values())
    words = None
    if ev["camp"] or kinds >= 2:  # the C.A.M.P. SLOTS label alone, or two kinds of icon
        state = "open"
    elif kinds == 1:
        words = read_screen_words()
        state = "open" if (map_list_words(words) or is_select_respawn_location(words)) else "weak"
        if state == "weak":
            logger.info("One map icon matched but no map text is on screen: not the map, ignoring it.")
    else:
        state = "closed"
    return state, ev, words


def map_is_open():
    return map_state()[0] == "open"


def map_visible():
    """True only when the map is really open (see map_state). The label alone is enough, so check it first."""
    if camp_label_found():
        return True
    return map_state()[0] == "open"


# --------------------------------------------------------------------------
# Keyboard actions (no mouse)
# --------------------------------------------------------------------------
def okcheck():
    """Dismiss an OK popup with Enter."""
    if find_icon_positions(OK_ICON):
        if too_close_visible():
            return handle_too_close("OK popup")
        logger.info("OK popup found, pressing Enter.")
        inputs.press("enter", 0.1)
        time.sleep(0.3)
        return True
    return False


def camp_label_found():
    """
    The C.A.M.P. SLOTS label (one grayscale search, ~30 ms). On its own it means the map is open, so it is checked
    first: the full map check is about 8 colour searches (~1.5 s) and was being run even when the label was right there.
    """
    return icon_exists(CAMP_SLOTS_ICON) and bool(
        find_map_icons(CAMP_SLOTS_ICON, confidence=CAMP_SLOTS_CONFIDENCE, grayscale=True))


def map_open_quick():
    """Cheap map check for polling: C.A.M.P. SLOTS label, or two kinds of map icon. No OCR."""
    if camp_label_found():
        return True
    ev = map_evidence()
    return bool(ev["camp"]) or sum(bool(v) for v in ev.values()) >= 2


def open_map():
    logger.info("Pressing M to open map.")
    clear_scan_cache()
    inputs.press("m", 0.1)
    end = time.time() + 12
    polls = 0
    while time.time() < end:   # slow PCs: wait for the map to actually render
        time.sleep(0.25)
        invalidate_frame()
        polls += 1
        # The label is one ~30 ms search. The full check (8 colour searches, ~1.5 s) only joins in after a few polls,
        # as the fallback for a screen where the label never matches; the heaviest one (may OCR) only now and then.
        if (camp_label_found()
                or (polls >= 4 and polls % 2 == 0 and map_open_quick())
                or (polls % 6 == 0 and map_visible())):
            note_in_game()
            time.sleep(0.5)  # let the icons finish drawing (was 1s)
            return True
    logger.warning("Map did not appear within 12s of pressing M.")
    return False


def close_map():
    logger.info("Pressing M to close map.")
    clear_scan_cache()
    labelled = camp_label_found()   # was the label on screen? then it is the cheap thing to wait on
    inputs.press("m", 0.1)
    end = time.time() + 2
    while time.time() < end:   # leave as soon as the map is gone (was a blind 2s)
        time.sleep(0.25)
        invalidate_frame()
        if labelled:
            if not camp_label_found():   # one 30 ms search instead of the full 8-search check
                return
            continue
        ev = map_evidence()
        if not any(ev.values()):
            return
    time.sleep(0.2)


def cached_map_words():
    """Words from the scan made when the map opened, if fresh; else None (scan_map then reads the screen)."""
    if _scan_cache["words"] is not None and time.time() - _scan_cache["t"] < SCAN_CACHE_MAX_AGE:
        return _scan_cache["words"]
    return None


def clear_scan_cache():
    _scan_cache["words"] = None
    _scan_cache["panel"] = None


def caps_icons_found():
    """{'yesno','ok','notenough','prompt'} -> bool, by image (cheap: shares one screenshot)."""
    def seen(icon):
        return icon_exists(icon) and bool(find_icon_positions(icon, confidence=CAPS_CONFIDENCE, grayscale=True))
    return {"yesno": seen(PAY_CAPS_YESNO_ICON), "ok": seen(PAY_CAPS_OK_ICON),
            "notenough": seen(NOT_ENOUGH_CAPS_ICON), "prompt": seen(PAY_CAPS_PROMPT_ICON)}


def caps_state(fresh=True):
    """caps_vision.state of a fresh look: {"box", "selected": yes / no / None, "caps", "title"}."""
    if fresh:
        invalidate_frame()
    return cvis.state(sv.to_frame(grab_frame()))


def caps_prompt_visible():
    """A Pay Caps prompt is up: by its pixels (the box + its Yes / No block), or by the old icon pictures."""
    try:
        if cvis.visible(sv.to_frame(grab_frame())):
            return True
    except Exception:
        logger.exception("Pay Caps check failed (falling back to the icon check):")
    return any(caps_icons_found().values())


def is_caps_prompt_text(words):
    """
    'Pay N Caps to travel to this location?' / 'It costs N Caps. You do not have enough Caps...' read by OCR.
    Any two of pay / caps / travel, or caps with costs / enough. ('travel' alone is the normal Fast Travel banner.)
    """
    toks = {_clean(w) for w in words}
    if len(toks & {"pay", "caps", "travel"}) >= 2:
        return True
    return "caps" in toks and bool(toks & {"cost", "costs", "enough"})


def caps_step_dismissed_on_map():
    """After answering the prompt: is the map back? Returns True when it is (and records that we are in game)."""
    for _ in range(3):
        time.sleep(1)
        invalidate_frame()
        if caps_prompt_visible():
            return False
        if map_visible():
            note_in_game()
            return True
    return False


DECLINE_LOOKS = 14           # looks (and presses) before giving the prompt back to the main loop
DECLINE_MAX_ENTERS = 3


def decline_pay_caps():
    """
    The bot NEVER pays Caps. The box opens with Yes selected, and the mouse over a button selects it. So:
      look -> Yes selected: ONE Down (the mouse is parked first), look again
      look -> No selected: Enter, once (a fresh look came right before it)
      look -> neither readable (still fading in, hidden by the cursor): press nothing, look again
    Esc / Tab / M do nothing on this prompt, so they are never pressed. Enter is only ever pressed on a look that
    shows No selected.
    """
    logger.warning("Pay Caps prompt. The bot never pays: it needs No selected before it presses Enter.")
    try:
        park_mouse_top_left()          # a button under the mouse is the selected one
    except Exception:
        pass
    enters = 0
    for n in range(DECLINE_LOOKS):
        st = caps_state()
        if not st["box"] or not st["caps"]:
            if enters:
                break                  # it closed after our Enter
            time.sleep(0.4)            # nothing there on this look: make sure it really isn't (draw / fade)
            st = caps_state()
            if not st["box"] or not st["caps"]:
                break
        sel = st["selected"]
        if sel == "no":
            if enters >= DECLINE_MAX_ENTERS:
                logger.warning("Enter on No was pressed 3 times and the prompt is still up. Leaving it to the main loop.")
                return True
            logger.info("Pay Caps prompt: No is selected. Enter.")
            inputs.press("enter", 0.1)
            enters += 1
            time.sleep(0.8)
        elif sel == "yes":
            logger.info("Pay Caps prompt: Yes is selected. Down once, then looking again (no Enter yet).")
            inputs.arrow("down")
            time.sleep(0.5)
        else:
            time.sleep(0.4)
    else:
        logger.warning("Pay Caps prompt: couldn't get No selected after several looks. Nothing pressed; "
                       "the main loop looks again.")
        return True
    if caps_step_dismissed_on_map():
        logger.info("Declined. Back on the map.")
        return True
    logger.info("Prompt gone but the map is not showing. The next loop will sort out the screen.")
    return True


def dismiss_not_enough_caps():
    """'You do not have enough Caps' OK: Enter, then Up x10 to put the event list selection back at the top."""
    logger.warning("Not-enough-Caps OK prompt. Enter, then Up x10 to reset the event list.")
    inputs.press("enter", 0.1)
    time.sleep(0.5)
    for _ in range(RESET_UP_PRESSES):
        inputs.arrow("up")
        time.sleep(0.15)
    if caps_step_dismissed_on_map():
        logger.info("OK dismissed. Back on the map with the list reset to the top.")
    else:
        logger.info("OK dismissed, the map is not showing. The next loop will sort out the screen.")
    return True


def caps_prompt_step(words=None):
    """The bot is travelling somewhere that costs Caps. Never pay: answer No / OK and carry on."""
    now = time.time()
    wrong_travel_times[:] = [t for t in wrong_travel_times if now - t < 120] + [now]
    logger.warning(f"Wrong fast travel location (it costs Caps). Occurrence {len(wrong_travel_times)} in the last 2 minutes.")
    for _ in range(3):
        st = caps_state()
        if st["selected"] is not None and not any(w in st["title"] for w in ("enough", "cost")):
            return decline_pay_caps()        # Yes / No: answered No, and only once No is selected
        icons = caps_icons_found()
        if icons["yesno"]:
            return decline_pay_caps()
        if icons["ok"] or icons["notenough"]:
            return dismiss_not_enough_caps()
        time.sleep(0.6)       # buttons may still be drawing
        invalidate_frame()
    toks = {_clean(w) for w in read_screen_words()}   # buttons not recognised by image: read them
    if "yes" in toks and "no" in toks:
        return decline_pay_caps()
    if toks & {"ok", "okay"}:
        return dismiss_not_enough_caps()
    logger.warning("Caps prompt text seen but no Yes/No or OK button found. Pressing nothing (Esc / Tab / M do "
                   "nothing on it and Enter could pay); looking again next loop.")
    time.sleep(1)
    return True


JOIN_ENTER_SETTLE = 0.9      # looked at this long after every Enter before the next one (a prompt can draw late)


def enter_is_safe():
    """A fresh look right before an Enter: no Pay Caps box (or lookalike) is up, and no 'too close' / OK box."""
    invalidate_frame()
    return not caps_prompt_visible()


def press_join_enters():
    """
    Enter x4 to join the event - but never blind. If the event ended just before the row was picked, the game
    answers with a "Pay N Caps to travel?" box (Yes selected) in place of the join step, and the next Enter would pay.
      - a fresh look BEFORE every Enter (the first one too): a Pay Caps box up -> no Enter, it is declined (No)
      - after every Enter the screen is watched for JOIN_ENTER_SETTLE seconds, so a box that draws late is caught
        before the next Enter, not after it
    Stops early on a caps box (caps_interrupt) or the "too close to fast travel" message (too_close_interrupt).
    """
    global caps_interrupt, too_close_interrupt
    caps_interrupt = False
    too_close_interrupt = False
    for i in range(4):
        if not enter_is_safe():
            logger.warning(f"Join: a Pay Caps prompt is up before Enter {i + 1}. Not pressing it.")
            caps_interrupt = True
            caps_prompt_step()
            return
        inputs.press("enter", 0.1)
        end = time.time() + JOIN_ENTER_SETTLE
        while time.time() < end:    # poll: the box may draw a moment after the Enter
            time.sleep(0.1)
            invalidate_frame()
            if caps_prompt_visible():
                caps_interrupt = True
                caps_prompt_step()
                return
        # An OK box after an Enter: "You are too close to fast travel." means we are already at this event.
        # (OCR only when the OK button is showing, so a normal join costs nothing extra.)
        if find_icon_positions(OK_ICON) and too_close_visible():
            too_close_interrupt = True
            handle_too_close("joining")
            return
    time.sleep(0.6)
    invalidate_frame()
    if caps_prompt_visible():       # it drew after the last Enter: it is answered, not left sitting on Yes
        caps_interrupt = True
        caps_prompt_step()


def selected_row_type():
    """
    What kind of row is selected in the event list, by its icon.
    Returns ('public', (x, y)), ('activity', (x, y)), ('nuke_zone', (x, y)) or (None, None).
    Public is checked FIRST: it is the more specific icon, so a Public row can never be mistaken for an Activity.
    """
    pub = find_icon_positions(PUBLIC_SELECTED_ICON)
    if pub:
        return "public", pub[0]
    act = find_icon_positions(ACTIVITY_SELECTED_ICON)
    if act:
        return "activity", act[0]
    nuke = find_icon_positions(NUKE_ZONE_SELECTED_ICON)
    if nuke:
        return "nuke_zone", nuke[0]
    return None, None


# Geometry of a World Activity row, from the centre of its (matched) icon: a big type label ("Public Event") sits
# ~5px ABOVE the centre and the event name ("Bounty Hunting: Head Hunt") in small text ~10px BELOW it. The old crop
# (x+16, y-14, 340x28) covered only the type label and ran off the panel onto the map: it could never read the title.
ROW_TITLE_CROP = (20, 1, 165, 20)    # dx, dy, width, height: the event name line only
ROW_WIDE_CROP = (20, -18, 165, 40)   # fallback: type label + event name (two lines)
SAVE_ROW_CROPS = True                # writes debug/row_title.png / row_wide.png so the geometry can be checked by eye


def selected_public_kind(pos):
    """Kind (0-4) of the selected Public row, read from the row's event name. None if it couldn't be read."""
    x, y = pos
    ok = lambda t: classify_row(t)[0] is not None
    dx, dy, w, h = ROW_TITLE_CROP
    text = read_region_text(x + dx, y + dy, w, h, accept=ok, save_as="row_title" if SAVE_ROW_CROPS else None)
    p, name = classify_row(text)
    if p is None:   # name line not readable: read both lines of the row
        dx, dy, w, h = ROW_WIDE_CROP
        wide = read_region_text(x + dx, y + dy, w, h, accept=ok, psm=6, save_as="row_wide" if SAVE_ROW_CROPS else None)
        text = f"{text} | {wide}"
        p, name = classify_row(wide)
    logger.info(f"Selected public row reads {text!r} -> {PRIORITY_LABELS.get(p, 'unreadable')} ({name}).")
    global last_selected_public_name
    last_selected_public_name = name
    return p


# The open event list is NOT grouped by type: it can be sorted alphabetically ("R) SORT (ALPHABETICAL)"), so
# "Beasts of Burden" sits above "Bounty Hunting: Head Hunt". Row positions can't be predicted from event types:
# every join reads the whole list first, then goes to the best row and reads it again before Enter.
EVENT_PANE_X = (35, 245)       # x range of the World Activity pane (1280x800), where the selected row's bar is
PANE_BAR_MIN_PX = 100          # a bar row is mostly highlight colour across the pane (its dark text lowers the count)
PANE_BAR_MIN_H = 20            # the selected row bar is ~34 px tall (a map tooltip bar is ~13)
MAX_LIST_ROWS = 14             # Downs while reading the list (stops earlier at the end of the list)
LIST_ROW_PITCH = 37            # px from one row's top to the next (bar 441-475, separators at 476 / 513 / 550)
LIST_READ_ROWS = 8             # rows below the top one that one read covers
LIST_VERIFY_RETRIES = 2        # selected row isn't the intended event: Left, Up x10, read the list again (this often)
LIST_CONFLICT_LIMIT = 2        # map scan and list disagree this many times in a row -> trust the list
list_conflicts = 0
last_joined_kind = None        # kind of the row join_event_keyboard actually joined


def pane_bar_box():
    """(left, top, width, height) of the selected row's yellow bar in the open event pane, or None."""
    import numpy as np
    x0, x1 = EVENT_PANE_X
    frame = np.asarray(grab_frame().convert("RGB")).astype(np.int16)[:, x0:x1]
    mask = (np.all((frame >= np.array(HIGHLIGHT_LO)) & (frame <= np.array(HIGHLIGHT_HI)), axis=2)
            & (frame[:, :, 0] - frame[:, :, 2] > 60))
    rows = mask.sum(axis=1) >= PANE_BAR_MIN_PX
    best, y = None, 0
    while y < len(rows):
        if not rows[y]:
            y += 1
            continue
        top = y
        while y < len(rows) and rows[y]:
            y += 1
        if y - top >= PANE_BAR_MIN_H and (best is None or y - top > best[1]):
            best = (top, y - top)
    if best is None:
        return None
    return x0 + GAME_REGION[0], best[0] + GAME_REGION[1], x1 - x0, best[1]


def kind_from_bar(box):
    """Kind of the selected row read straight off its bar (rows whose icon isn't one of the known ones)."""
    left, top, w, h = box
    text = read_region_text(left, top, w, h, accept=lambda t: classify_row(t)[0] is not None, psm=6)
    return classify_row(text)[0]


def read_list_row():
    """
    The selected row of the open event list: (row type, kind, signature). Waits up to ~1s for its icon.
    signature tells rows apart, so the end of the list (Down no longer moves) can be spotted.
    """
    global last_selected_public_name
    last_selected_public_name = None
    row, pos = None, None
    for _ in range(5):
        time.sleep(0.2)
        invalidate_frame()
        row, pos = selected_row_type()
        if row:
            break
    bar = pane_bar_box()
    if row == "public":
        kind = selected_public_kind(pos)
    elif row is None and bar:
        kind = kind_from_bar(bar)   # e.g. a seasonal row with an icon the bot has no image of
    else:
        kind = None
    sig = (row, pos[1] if pos else None, bar[1] if bar else None, kind)
    return row, kind, sig


def survey_event_list():
    """
    Up x10 (top of the list), then Down through every row, reading each one.
    Returns [(downs, row type, kind)], downs = Down presses from the top. None if the vendor symbol reset the list.
    """
    for _ in range(RESET_UP_PRESSES):
        inputs.arrow("up")
        time.sleep(RESET_UP_GAP)
    time.sleep(0.15)
    rows, last = [], None
    for i in range(MAX_LIST_ROWS):
        if i:
            inputs.arrow("down")
            time.sleep(0.15)
        if vendor_symbol_visible() and vendor_reset():
            return None
        row, kind, sig = read_list_row()
        if i and sig == last:
            break   # Down didn't move the selection: end of the list
        last = sig
        rows.append((i, row, kind))
    summary = ", ".join(f"{i}:{PRIORITY_LABELS.get(k, r or 'other')}" for i, r, k in rows)
    logger.info(f"Event list read ({len(rows)} rows): {summary}")
    return rows


def row_from_text(text):
    """(row type, kind) of one event-list row from all the text OCR'd in it."""
    norm = norm_text(text)
    toks = norm.split()
    fuzzy = lambda word: any(SequenceMatcher(None, t, word).ratio() >= 0.8 for t in toks)
    if "blast zone" in norm:
        return "nuke_zone", None
    if fuzzy("daily") and not fuzzy("public"):
        return "daily", None
    if fuzzy("activity") and not fuzzy("public"):
        return "activity", None
    kind = classify_row(text)[0]
    if kind is not None:
        return "public", kind
    if fuzzy("public") or fuzzy("event"):
        return "public", None   # a public event whose name couldn't be read
    return None, None


def read_event_list():
    """
    Read the WHOLE open event list in one OCR pass. The selection must be on the top row (after Up x10): its bar
    marks where row 0 starts, and every text line is put in the row it sits in (rows are LIST_ROW_PITCH apart).
    Returns [(downs, row type, kind)] for rows with text, or None if the selected bar isn't visible.
    """
    invalidate_frame()
    bar = pane_bar_box()
    if not bar:
        return None
    left, top, w, _ = bar
    height = min(LIST_ROW_PITCH * (LIST_READ_ROWS + 1), GAME_REGION[1] + GAME_REGION[3] - top)
    texts = {}
    for y, line in read_text_lines(left, top, w, height):
        i = int((y - top) // LIST_ROW_PITCH)
        texts.setdefault(i, []).append(line)
    rows = []
    last_list_names.clear()
    for i in sorted(texts):
        row, kind = row_from_text(" ".join(texts[i]))
        rows.append((i, row, kind))
        if row == "public":
            last_list_names[i] = classify_row(" ".join(texts[i]))[1]
    summary = ", ".join(f"{i}:{PRIORITY_LABELS.get(k, r or '?')}" for i, r, k in rows)
    logger.info(f"Event list read in one pass ({len(rows)} rows): {summary}")
    return rows


def pick_from_list(rows):
    """(downs, kind) of the best joinable row: never Activities / Nuke Blast Zones / Daily Op. Unreadable public = 4."""
    options = []
    for i, row, kind in rows:
        if row in ("activity", "nuke_zone"):
            continue
        if kind is None and row == "public":
            kind = 4
        if kind is not None and last_list_names.get(i) and too_close_blocked(kind, last_list_names[i]):
            logger.info(f"Row {i} ({last_list_names[i]}) is an event we are already at (too close): not joining it.")
            continue
        if kind is not None:
            options.append((i, kind))
    if not options:
        return None, None
    top = best_kind([k for _, k in options])
    return next((i, k) for i, k in options if k == top)


def reset_list_position():
    for _ in range(RESET_UP_PRESSES):
        inputs.arrow("up")
        time.sleep(RESET_UP_GAP)
    time.sleep(0.25)


def join_event_keyboard(downs=1, redo_allowed=True):
    """
      before: the map scan (map text + World Activity panel) says what the best event on the map is.
      after:  Up x10 opens the list at the top; the WHOLE list is read in one pass and the best joinable row is
              picked against every active event (the list order can't be predicted: it can be alphabetical).
      then:   Down to that row, read the selected row, and Enter only if it is the intended event. If not:
              Left, Up x10, read the list again (LIST_VERIFY_RETRIES times), then give up and rescan.
    If the one-pass read can't find the list, it falls back to reading the rows one Down at a time.
    `downs` (the old type-order guess) is no longer used to choose the row.
    Returns True when the Enters were sent, False when only an Activity / Nuke Blast Zone was on offer, None when
    nothing was joined (vendor symbol reset, the row couldn't be confirmed, or the list and the map disagree).
    """
    global list_conflicts, last_joined_kind
    last_joined_kind = None
    scan_best, _ = scan_map(cached_map_words())           # before opening the list

    for attempt in range(LIST_VERIFY_RETRIES + 1):
        reset_list_position()                              # opens the list on its top row
        if vendor_symbol_visible() and vendor_reset():
            return None
        rows = read_event_list()
        if rows is None:
            logger.info("Couldn't find the selected row bar: reading the list one row at a time instead.")
            rows = survey_event_list()
            if rows is None:
                return None
            reset_list_position()
        target_downs, target = pick_from_list(rows)
        if target is None:
            if any(r in ("activity", "nuke_zone") for _, r, _ in rows):
                logger.warning("Only Activities / Nuke Blast Zones on the list. Not pressing Enter.")
                return False
            logger.warning("No joinable event could be read on the list. Rescanning.")
            return None

        if attempt == 0 and better(scan_best, target):
            list_conflicts += 1
            if list_conflicts < LIST_CONFLICT_LIMIT:
                logger.warning(f"The map shows a {PRIORITY_LABELS[scan_best]}, but the best row on the list reads "
                               f"as a {PRIORITY_LABELS[target]}. Not joining a worse event; reading again.")
                return None
            logger.warning(f"The list still has no {PRIORITY_LABELS[scan_best]} row after {list_conflicts} reads. "
                           f"Going with the list: {PRIORITY_LABELS[target]}.")
        if attempt == 0:
            list_conflicts = 0
            if better(target, scan_best):
                logger.info(f"The list has a better event than the map scan saw: {PRIORITY_LABELS[target]}.")

        logger.info(f"Best event on the list: {PRIORITY_LABELS[target]} (row {target_downs}). Down x{target_downs}.")
        for _ in range(target_downs):
            inputs.arrow("down")
            time.sleep(0.2)
        if vendor_symbol_visible() and vendor_reset():
            return None
        row, kind, _ = read_list_row()                      # check the selected row before Enter
        if row in ("activity", "nuke_zone"):
            got = "an Activity / Nuke Blast Zone"
        else:
            if kind is None and row == "public":
                kind = 4
            if kind == target:
                logger.info(f"Confirmed {PRIORITY_LABELS[target]} is selected. Joining it.")
                last_joined_kind = target
                note_join_attempt(target, (last_selected_public_name if row == "public" else None)
                                  or last_list_names.get(target_downs) or last_scan_name)
                press_join_enters()
                return True
            got = PRIORITY_LABELS.get(kind, "unreadable")
        if attempt < LIST_VERIFY_RETRIES:
            logger.warning(f"Row {target_downs} is {got}, not {PRIORITY_LABELS[target]}. "
                           f"Left, Up x{RESET_UP_PRESSES}, reading the list again.")
            inputs.arrow("left")
            time.sleep(0.4)
    logger.warning(f"Couldn't confirm the {PRIORITY_LABELS[target]} row after {LIST_VERIFY_RETRIES + 1} tries. "
                   "Not pressing Enter; rescanning.")
    return None


# --------------------------------------------------------------------------
# Which event is this loading screen for? (event_context.py)
# --------------------------------------------------------------------------
def watch_loading(loading, words=None):
    """Feed every screen read to the loading context; act on what it decides. Never raises."""
    try:
        apply_loading_result(loading_ctx.observe(loading, words))
    except Exception:
        logger.exception("Loading screen event check failed (carrying on).")


def joined_without_loading():
    """A join that was already loaded in by the first look: the event is the one the bot joined."""
    try:
        apply_loading_result(loading_ctx.finish_unseen())
    except Exception:
        logger.exception("Loading screen event check failed (carrying on).")


def apply_loading_result(res):
    """
    The loading context decided which event we are loading into (or that it isn't one):
      log it; the card naming a different event than the one we meant to join wins (joined kind, name, tier,
      seasonal followthrough / Head Hunt tracking follow it); 'not an event' changes nothing.
    """
    global joined_priority, last_scan_name
    if not res:
        return
    if res["type"] == "finished" and res["how"] == "card" and current_event.get("pending_card") == res["event"]:
        logger.info(f"Loaded in: {res['event']} ({PRIORITY_LABELS.get(res['kind'], 'event')}).")
    else:
        logger.info(event_context.describe(res))
    current_event["pending_card"] = res["event"] if res["type"] == "card" else None
    if not res["event"]:
        return
    current_event.update(name=res["event"], kind=res["kind"], how=res["how"], t=time.time())
    live_status.post("event", res["event"], PRIORITY_LABELS.get(res["kind"], ""))
    kind = res["kind"]
    if kind is None:
        return
    if res["how"] == "card" and (res["mismatch"] or joined_priority is None or joined_priority != kind):
        if joined_priority is not None and joined_priority != kind:
            logger.info(f"Event type from the card: {PRIORITY_LABELS.get(kind)} (was {PRIORITY_LABELS.get(joined_priority)}).")
        joined_priority = kind
        last_scan_name = norm_text(res["event"])
        note_event_tier(kind)
    note_event_activity()
    if kind == 0 and seasonal_active is None and res["how"] == "card":
        seasonal_start(norm_text(res["event"]))
    if kind == 1:
        mark_head_hunt()


# --------------------------------------------------------------------------
# Head Hunt in progress
# --------------------------------------------------------------------------
def mark_head_hunt():
    global head_hunt_open, head_hunt_seen_at
    head_hunt_open = True
    head_hunt_seen_at = time.time()


def end_head_hunt(why):
    global head_hunt_open
    if head_hunt_open:
        logger.info(f"Head Hunt over ({why}).")
    head_hunt_open = False


def head_hunt_in_progress():
    return head_hunt_open and (time.time() - head_hunt_seen_at) < HEAD_HUNT_OPEN_TIMEOUT


def is_failed(words):
    """'Failed' on screen (a Head Hunt / seasonal event was lost). Words are already lowercase."""
    return any("fail" in w for w in words)


# --------------------------------------------------------------------------
# +Homelander in a private world
# --------------------------------------------------------------------------
def private_watch_due():
    return (homelander_private and seasonal_active is None and not _in_private_watch
            and time.time() - last_private_watch >= PRIVATE_WATCH_MIN_GAP)


def private_homelander_watch(reason):
    """Look at +Homelander again. Online ('(Online)' = another world) -> friend_join joins him. Anything else is noted."""
    global last_private_watch, _in_private_watch
    last_private_watch = time.time()
    _in_private_watch = True
    try:
        logger.info(f"+Homelander was in a private world. Looking for him again ({reason}).")
        friend_join(stop_if_missing=False, hop_if_missing=False)
    finally:
        _in_private_watch = False


def loading_just_cleared(loading):
    """True once, on the first loop after a loading screen has gone."""
    global loading_seen
    if loading:
        loading_seen = True
        return False
    if loading_seen:
        loading_seen = False
        return True
    return False


# --------------------------------------------------------------------------
# Seasonal event followthrough
# --------------------------------------------------------------------------
def strip_blocked_seasonals(text):
    """Remove the names of seasonal events that already completed / failed: the map may keep listing them for a while."""
    now = time.time()
    for name, done_at in list(seasonal_done.items()):
        if now - done_at >= SEASONAL_REJOIN_BLOCK:
            del seasonal_done[name]
            continue
        text = re.sub(r"(?i)" + r"[^a-z0-9]+".join(re.escape(w) for w in name.split()), " ", text)
    return text


def seasonal_start(name):
    """A seasonal event was joined: follow it until it completes or fails."""
    global seasonal_active
    now = time.time()
    name = name or "seasonal event"
    if seasonal_active is None or seasonal_active["name"] != name:
        seasonal_active = {"name": name, "started": now, "last_travel": now, "misses": 0}
        logger.info(f"Seasonal followthrough: following '{name}' until it completes or fails.")
    else:
        seasonal_active["last_travel"] = now
        seasonal_active["misses"] = 0


def seasonal_end(reason):
    global seasonal_active
    st = seasonal_active
    if st:
        seasonal_done[st["name"]] = time.time()
        logger.info(f"Seasonal followthrough over: '{st['name']}' {reason}. Not joining it again for {SEASONAL_REJOIN_BLOCK}s.")
    seasonal_active = None


def seasonal_outcome(words):
    """'completed' / 'failed' next to a seasonal event name (unquoted: quoted names are the challenge list). Else None."""
    completed, failed = is_completed(words), is_failed(words)
    if not (completed or failed):
        return None
    unquoted, _quoted_only = seasonal_names(" ".join(words))
    if not unquoted:
        return None  # a "completed" toast for something else
    return "completed" if completed else "failed"


def seasonal_map_step(words):
    """The map is open while following a seasonal event: join it again, and never anything else (not even a Head Hunt)."""
    st = seasonal_active
    priority, downs = scan_map(words)
    if priority == 0:
        st["misses"] = 0
        if too_close_blocked(0, last_scan_name or st["name"]):
            at_event_already(0, st["name"], "too close to fast travel a moment ago")
            return True
        logger.info(f"Seasonal followthrough: '{st['name']}' is listed. Fast travelling (Down x{downs}).")
        do_join(downs, 0)
        return True
    st["misses"] += 1
    logger.info(f"Seasonal followthrough: '{st['name']}' is not on the map list ({st['misses']}/{SEASONAL_MAX_MISSES}).")
    if st["misses"] >= SEASONAL_MAX_MISSES:
        seasonal_end("is no longer on the map")
    close_map()
    return True


def seasonal_refast_travel():
    """Fast travel to the followed seasonal event again (open the map, join it)."""
    st = seasonal_active
    st["last_travel"] = time.time()
    logger.info(f"Seasonal followthrough: fast travelling to '{st['name']}' again.")
    if open_map():
        return handle_open_map(None, read_screen_words())
    st["misses"] += 1
    if st["misses"] >= SEASONAL_MAX_MISSES:
        seasonal_end("could not be reached (the map will not open)")
    return True


def seasonal_followthrough_step(words):
    """
    Called from step() while a seasonal event is being followed. Returns True when it handled the loop,
    None when nothing is being followed. Runs BEFORE the Head Hunt logic: seasonal events beat everything.
    """
    global last_completed_handled
    st = seasonal_active
    if st is None:
        return None
    now = time.time()

    outcome = seasonal_outcome(words)
    if outcome:
        logger.info(f"Seasonal followthrough: '{st['name']}' {outcome}.")
        event_stats.record(0, outcome, PRIORITY_LABELS[0], st["name"])
        seasonal_end(outcome)
        last_completed_handled = now  # so the generic Completed handler leaves the lingering banner alone
        if outcome == "completed":  # before anything else (not for a failed event)
            celebrate(words, event=st["name"])
        clear_joined_priority()
        if open_map():  # on to the next event
            return handle_open_map(None, read_screen_words())
        return True

    if now - st["started"] > SEASONAL_MAX_SECONDS:
        seasonal_end("was followed for too long, giving up")
        return True

    if loading_now(words):  # a fast travel is loading: nothing to do until it finishes
        time.sleep(3)
        return True

    if now - st["last_travel"] >= SEASONAL_REPEAT_SECONDS:  # due (and, being past a loading screen, possible)
        return seasonal_refast_travel()

    logger.info(f"Seasonal followthrough: waiting for '{st['name']}' to complete or fail.")
    time.sleep(3)
    return True


def vendor_symbol_visible():
    """The vendor symbol is on screen (and we are not currently ignoring it)."""
    if time.time() < vendor_ignore_until or not icon_exists(VENDOR_SYMBOL_ICON):
        return False
    return bool(find_icon_positions(VENDOR_SYMBOL_ICON, confidence=VENDOR_CONFIDENCE, grayscale=True))


def vendor_reset():
    """
    Vendor symbol on the map: M (close), M (open), Up, Z, Up x10. The list position is then considered reset.
    If the symbol keeps coming back after VENDOR_RESET_MAX resets it is ignored for a while, so a symbol that Z
    cannot remove can not cause an endless reset loop. Returns True if the reset was done.
    """
    global vendor_ignore_until
    now = time.time()
    vendor_reset_times[:] = [x for x in vendor_reset_times if now - x < VENDOR_RESET_WINDOW]
    if len(vendor_reset_times) >= VENDOR_RESET_MAX:
        vendor_ignore_until = now + VENDOR_IGNORE_SECONDS
        logger.warning(f"The vendor symbol keeps coming back after {VENDOR_RESET_MAX} resets. "
                       f"Ignoring it for {VENDOR_IGNORE_SECONDS}s.")
        return False
    vendor_reset_times.append(now)
    logger.info("Vendor symbol on screen. Resetting the list position: M, M, Up, Z, Up x10.")
    close_map()
    open_map()
    inputs.arrow("up")
    time.sleep(0.3)
    inputs.press("z", 0.1)
    time.sleep(0.4)
    for _ in range(10):
        inputs.arrow("up")
        time.sleep(RESET_UP_GAP)
    time.sleep(0.3)
    clear_scan_cache()
    logger.info("Vendor reset done. Position reset, back to normal.")
    return True


def handle_open_map(events, words):
    """The map is open (by icons, or by its text): respawn map, the one-time team check, or the event scan."""
    if is_caps_prompt_text(words):  # the prompt sits on top of the map, so the map icons still match
        return caps_prompt_step(words)
    if is_select_respawn_location(words):  # the respawn map also shows event icons
        return respawn_step(words)
    if vendor_symbol_visible() and vendor_reset():  # vendor symbol on the map: reset the list position first
        return True
    note_in_game()
    watch_loading(False)  # the map is up: any load is over
    import operations
    joinable = joinable_event_on_map(words) and not in_event_now()
    if joinable:
        forget_no_event()
    elif not in_event_now():
        note_no_event()   # nothing to join right now: downtime
    current = words
    for op in operations.order():     # the player's order: the first operation that has work and may run goes
        if op == "events":
            if joinable and op_may_run("events", current):
                logger.info("Events first: joining the event on the map." if operations.order()[0] == "events"
                            else "Joining the event on the map (nothing ranked above it has work).")
                if seasonal_active is not None:
                    return seasonal_map_step(words)
                return map_step(events, words)
            continue
        if op_ready(op) and op_may_run(op, current) and map_operation(op, events, words):
            return True
    if seasonal_active is not None:  # following a seasonal event: that, and nothing else, whatever else is listed
        return seasonal_map_step(words)
    return map_step(events, words)


def map_operation(op, events, words):
    """One operation's work from the open map. True if it did something (the caller returns)."""
    if op == "rabbit":
        if private_watch_due():  # map opened and +Homelander is in a private world: look for him again
            op_ran("rabbit")
            close_map()  # the social menu opens from the game view
            private_homelander_watch("map opened")
            return True
        if startup_due():
            close_map()
            return startup_step(None, only="rabbit")
        return False
    if op == "teams":
        if map_team_peek():   # friends who joined the team are greeted (the map hides the team panel)
            op_ran("teams")
            return True
        if startup_due():
            close_map()
            return startup_step(None, only="teams")
        if not team_check_pending and friend_team_seek_due():
            op_ran("teams")
            close_map()
            friend_team_seek("no friend on our team")
            return True
        return False
    if op == "housekeeping":
        if boost_map_step():  # S.C.O.R.E. boost timer read off the map; a booster used when it is about to run out
            op_ran("housekeeping")
            return True
        if emote_scan_due():
            op_ran("housekeeping")
            close_map()
            return emote_scan()
        if friend_icon_pass_due():
            op_ran("housekeeping")
            close_map()
            friend_icon_pass()
            return True
        return False
    if op == "scrapping":
        if auto_scrap_due():  # scrap while the starred friend is away; the run itself looks for events unless locked
            op_ran("scrapping")
            close_map()
            return auto_scrap_run()
        return False
    return False


def note_in_game():
    global in_game_confirmed
    in_game_confirmed = True


def reset_unknown_screen():
    global unknown_screen_count
    unknown_screen_count = 0


def settle_to_world(purpose, allow=(), timeout=None):
    """screen_guard: get out of whatever is on screen (loading, title screen, menus, prompts ...) to the normal game
    view. True when there. Never raises, never hangs; see screen_guard.py."""
    import screen_guard
    kw = {} if timeout is None else {"timeout": timeout}
    return screen_guard.settle(sys.modules[__name__], purpose, allow=allow, **kw)


UNKNOWN_SCREEN_GUARD_AT = 1   # unrecognised screens in a row (the map would not open) before the screen guard steps in


def note_unknown_screen(words):
    """The map will not open and nothing on screen is recognised: the screen guard walks out of it (Tab / Esc one at
    a time, looking after each); after a few loops, save evidence to look at."""
    global unknown_screen_count, last_unknown_shot
    unknown_screen_count += 1
    if unknown_screen_count >= UNKNOWN_SCREEN_GUARD_AT:
        if settle_to_world("an unrecognised screen", timeout=240):
            unknown_screen_count = 0
            return
    if unknown_screen_count < UNKNOWN_SCREEN_LOOPS:
        return
    logger.warning(f"Unrecognised screen for {unknown_screen_count} loops (the map will not open). OCR words: {words}")
    if time.time() - last_unknown_shot >= UNKNOWN_SHOT_COOLDOWN:
        last_unknown_shot = time.time()
        try:
            os.makedirs("debug", exist_ok=True)
            path = os.path.join("debug", time.strftime("unknown_screen_%Y%m%d_%H%M%S.png"))
            gamewin.screenshot().save(path)
            logger.warning(f"Saved a screenshot of the unrecognised screen to {path}")
        except Exception as e:
            logger.error(f"Could not save the debug screenshot: {e}")


def tab_continue_visible():
    """'Tab) CONTINUE' by image. Looser than the other icons (0.8, grayscale), but still scale-sensitive."""
    return bool(find_any(TAB_CONTINUE_ICONS, confidence=0.8, grayscale=True))


def is_tab_continue_text(words):
    """
    'Tab) CONTINUE' read by OCR, independent of screen scale. The first letter is often misread
    (the selected state reads as '‘ab) continue'), so any word ending in 'ab' plus 'continue'.
    """
    tokens = norm_text(" ".join(words)).split()
    return "continue" in tokens and any(tok.endswith("ab") for tok in tokens)


def tab_continue_step():
    """'Tab) CONTINUE' (selected or not): press Tab, assume the next screen is the main menu, and treat it as such."""
    logger.info("Tab) CONTINUE on screen. Pressing Tab and treating the next screen as the main menu.")
    inputs.press("tab", 0.1)
    time.sleep(3)  # let the main menu come up
    return title_screen_join()


def team_bonus_multiplier(text):
    """The N of 'X<N> BONUS' (1-4) in OCR text, or None. OCR often reads the 1 as l or i."""
    m = TEAM_BONUS_RE.search(norm_text(text))
    if not m:
        return None
    return {"l": 1, "i": 1}.get(m.group(1)) or int(m.group(1))


def player_on_team():
    """
    True if the HUD shows ANY team: TEAM label, BONUS! label (both matched loosely, so the type name and the
    X1-X4 multiplier do not matter), or 'X1'..'X4 BONUS' read from the HUD corner by OCR.
    """
    labels = [i for i in (PLAYER_ON_TEAM_ICON, PLAYER_TEAM_BONUS_ICON) if icon_exists(i)]
    if labels and find_any(labels, confidence=TEAM_LABEL_CONFIDENCE, grayscale=True):
        return True
    mult = team_bonus_multiplier(read_block_text(*TEAM_HUD_OCR_REGION))
    if mult:
        logger.info(f"Team bonus X{mult} read from the HUD by OCR: on a team.")
        return True
    return False


def social_tab_from_matches(friends, team, recent, public=False):
    """
    Which social tab is SELECTED, from which tab images matched. friends_tab.png and PublicTeamTab.png are the
    SELECTED look (framed); team_tab.png / recent_tab.png are the UNSELECTED look, so a visible TEAM / RECENT image
    means that tab is NOT selected. Tab order: Friends, Team, Public Teams, Recent (it wraps).
      friends image                    -> Friends        public image (framed)          -> Public Teams
      Team image, no Recent image      -> Recent         Recent image, no Team image    -> Team
      both or neither (Friends / Public selected but not matched, or mid-animation)   -> None (unknown)
    """
    if friends:
        return "friends"
    if public:
        return "public"
    if team and not recent:
        return "recent"
    if recent and not team:
        return "team"
    return None


def tab_is_framed(icon, pos, need=0.5):
    """
    A match of a SELECTED-look tab image (friends_tab.png / PublicTeamTab.png) really is the selected tab: the
    yellow frame lines of the image are on screen there too. The tab's plain (unselected) label can match the
    image on its text alone; then those lines are dark. True if it can't be checked (no screenshot).
    """
    try:
        import numpy as np
        needle = np.asarray(_needle(resource_path(icon))).astype(np.int16)
        hay = np.asarray(grab_frame().convert("RGB")).astype(np.int16)
        h, w = needle.shape[:2]
        x0, y0 = int(pos[0] - GAME_REGION[0] - w // 2), int(pos[1] - GAME_REGION[1] - h // 2)

        def yellow(a):
            return (a[..., 0] > 140) & (a[..., 1] > 110) & (a[..., 2] < 120) & (a[..., 0] - a[..., 2] > 60)
        rows = [r for r in range(h) if yellow(needle[r]).mean() > 0.6]     # the frame's top / bottom lines
        if not rows:
            return True
        hits = []
        for r in rows:
            best = 0.0
            for dy in (-1, 0, 1):          # a pixel of slack for the match position
                y = y0 + r + dy
                if 0 <= y < hay.shape[0]:
                    seg = hay[y, max(0, x0):max(0, x0 + w)]
                    if len(seg):
                        best = max(best, float(yellow(seg).mean()))
            hits.append(best)
        return float(np.mean(hits)) >= need * 0.6     # the image's lines are >60% yellow: half of that
    except Exception:
        return True


def selected_social_tab():
    """The selected social menu tab: read off its box label (exact), else from the tab icons (the old way)."""
    try:
        label = tv.social_tab_label(sv.to_frame(grab_frame()))
        if label:
            return label
    except Exception as e:
        logger.debug(f"social tab label read: {e}")
    public = [p for p in find_any(FRIEND_TAB_ICONS["public"])
              if tab_is_framed(FRIEND_TAB_ICONS["public"][0], p)]
    return social_tab_from_matches(bool(find_any(FRIEND_TAB_ICONS["friends"])),
                                   bool(find_any(FRIEND_TAB_ICONS["team"])),
                                   bool(find_any(FRIEND_TAB_ICONS["recent"])),
                                   bool(public))


_social = {"via_map": False}


CROUCH_TRIES = 3


def crouching():
    """True while the character is crouching: the [ HIDDEN ] brackets are up top."""
    try:
        return bool(mv.is_crouched(menu_frame()))
    except Exception as e:
        logger.warning(f"Could not check for crouching: {e}")
        return False


def stand_up():
    """
    Crouching ([ HIDDEN ]) makes the Whitespring walk fall short of the bench every time, so before walking the bot
    looks, and a crouching character presses Ctrl (the crouch toggle) and looks again. True once standing.
    """
    for attempt in range(1, CROUCH_TRIES + 1):
        if not crouching():
            return True
        logger.info(f"Crouching ([ HIDDEN ]): pressing Ctrl to stand up (try {attempt}/{CROUCH_TRIES}).")
        inputs.press("LEFT_CTRL", 0.1)
        time.sleep(1.0)
    standing = not crouching()
    if not standing:
        logger.warning("Still crouching after trying to stand up.")
    return standing


def open_social_menu(over_menu=False):
    """
    Open the social menu and wait for its tabs: True once it is open.
    In the plain game view Ctrl+Tab makes the character CROUCH (the Ctrl half is the crouch key), and a crouching
    character misses the Whitespring bench every time. So there the map is the way in: M, then C (the map's own
    SOCIAL key). Ctrl+Tab stays for where Ctrl is harmless: over a menu (the scrap menu: over_menu), the main
    menu, a loading / fast travel screen, and when the map is already open (C only).
    """
    _social["via_map"] = False
    route = "ctrl_tab"
    if not over_menu:
        words = read_screen_words()
        if (loading_now(words) or is_fast_travelling(words) or main_menu_visible(words)
                or is_select_respawn_location(words)):
            route = "ctrl_tab"          # no character to crouch here (the respawn map is already a map: no M)
        elif map_visible() or camp_slots_text(words):
            route = "c_on_map"
        else:
            route = "map_c"
    if route == "map_c":
        logger.info("Opening the social menu through the map (M, C): Ctrl+Tab would crouch.")
        if open_map():
            route = "c_on_map"
        else:
            # The map would not open (an unrecognised screen, a menu): better a Ctrl+Tab that may crouch (the Whitespring
            # walk stands the character up again) than a social menu that never opens.
            logger.warning("The map did not open for the social menu. Trying Ctrl+Tab instead.")
            route = "ctrl_tab"
    if route == "c_on_map":
        _social["via_map"] = True
        inputs.press("c", 0.1)
    else:
        press_chord("LEFT_CTRL", "TAB")
    for _ in range(8):
        time.sleep(1)
        if find_friend_tab():   # any of the three tab images = the social menu is open
            return True
    if _social["via_map"]:
        logger.warning("The map's C did not open the social menu. Closing the map.")
        if map_visible():
            close_map()
        _social["via_map"] = False
    return False


def open_public_teams_tab():
    """Ctrl+Tab, then the short way round (the tabs wrap) until PUBLIC TEAMS is the selected tab (teams are created
    there, not on Team). True once on the Public Teams page."""
    if not world_ready("opening the social menu"):
        return False
    if not open_social_menu():
        logger.warning("Social menu did not appear (no Friends/Team/Recent tab found).")
        return False
    park_mouse_for_social_menu()
    if go_to_social_tab("public"):
        logger.info("Confirmed on the Public Teams page.")
        return True
    logger.warning("Could not reach the Public Teams page.")
    return False


open_team_tab = open_public_teams_tab   # old name, kept so nothing else breaks


def grab_own_name():
    """
    A team we just created has ONE member: us. If this John hasn't set a name yet (and never typed one), read it off the
    team panel so the scoreboard and the Friends lists get it without typing. Typed names always win.
    """
    try:
        import highscores as hs
        p = hs.player()
        if p.get("name") or p.get("manual"):
            return None
        import numpy as np
        origin = team_panel_origin(max_age=0)
        if origin is None:
            return None
        names = tv.read_panel_names(np.asarray(grab_frame()), *origin)
        if len(names) != 1:
            logger.info(f"Own name: the team panel shows {len(names)} names, expected just me: not guessing.")
            return None
        got = hs.auto_name(names[0])
        if got:
            logger.info(f"Own name read from my new team: '{got}' (read as '{names[0]}'). Type a different one in the "
                        "High Scores box any time; yours always wins.")
        return got
    except Exception as e:
        logger.debug(f"grab_own_name: {e}")
        return None


def team_check():
    """
    Once after the bot starts, in game: if no team of ANY type is showing (see player_on_team), create one.
    On the Public Teams page: Enter, Right x4, Down x1, Left x1, Enter.
    """
    global team_check_pending, team_check_attempts, team_create_failures
    if not any(icon_exists(i) for i in (PLAYER_ON_TEAM_ICON, PLAYER_TEAM_BONUS_ICON)):
        logger.warning("No PlayerOnTeam / PlayerTeamBonus image in the icons folder: relying on the OCR bonus read only.")

    if player_on_team():
        logger.info("Player is on a team. Continuing as normal.")
        team_check_pending = False
        return True

    if not world_ready("creating a team"):   # the HUD panel is missing on a loading screen too: not proof of no team
        return True
    if team_check_attempts == 0 and team_friend_names() and friend_team_seek("before creating a team"):
        team_check_pending = False             # on a friend's public team: no team of our own needed
        return True
    team_check_attempts += 1
    logger.info(f"Player is not on a team. Creating one (attempt {team_check_attempts}).")
    if not open_public_teams_tab():
        close_friends_menu()
        if team_check_attempts >= TEAM_CHECK_MAX_ATTEMPTS:
            logger.warning("Could not reach the Public Teams page to create a team. Giving up on the team check.")
            team_check_pending = False
        return True

    inputs.press("enter", 0.1)
    time.sleep(0.5)
    for _ in range(4):
        inputs.arrow("right")
        time.sleep(0.25)
    inputs.arrow("down")
    time.sleep(0.25)
    inputs.arrow("left")
    time.sleep(0.25)
    inputs.press("enter", 0.1)
    time.sleep(1.5)

    close_friends_menu()
    time.sleep(1.5)
    if player_on_team():
        logger.info("Team created: the team panel is showing.")
        team_check_pending = False
        grab_own_name()
        return True

    # Panel not showing. The Pip-Boy map may be open on top of the HUD (a Tab press can open it): close it with M.
    # Only if it really is open, because M on a closed map would open it.
    if map_visible() or camp_slots_text(read_screen_words()):
        logger.info("Team panel not visible and the map is open. Pressing M to close it.")
        close_map()
        if player_on_team():
            logger.info("Team created: the team panel shows once the map is closed.")
            team_check_pending = False
            grab_own_name()
            return True

    team_create_failures += 1
    if team_create_failures >= TEAM_CREATE_MAX_FAILURES:
        logger.warning("Team panel still not visible after creating the team again. Ignoring the team check from now on.")
        team_check_pending = False
    else:
        logger.warning("Team panel not visible after creating the team. Will check once more.")
    return True


MAIN_MENU_UP_PRESSES = 10   # Up x10 from anywhere in the main menu lands on PLAY (the top)
MAIN_MENU_WAIT = 6           # seconds to wait for the main menu to come up (after Tab) CONTINUE)
PLAY_SELECT_WAIT = 8         # seconds to wait for the play select screen after Enter on PLAY


def menu_frame():
    """A fresh screenshot of the game window as an RGB array, for menu_vision."""
    invalidate_frame()
    return sv.to_frame(grab_frame())


def main_menu_visible(words=None):
    """
    The main menu (PLAY / CHARACTER / ATOMIC SHOP ...). The old "V) INFO" badge template first, then the yellow
    highlight bar + the menu column read on its own (menu_vision): the badge now reads "R) INFO", and the
    full-screen OCR of the menu is mostly noise. Cheap when it's not the menu: no bar, no OCR.
    """
    if find_any(MENU_ICONS):
        return True
    return mv.is_main_menu(menu_frame(), words)


def play_select_visible():
    """The play select screen: ADVENTURE / PRIVATE ADVENTURE / HIGH RISK / CUSTOM WORLD."""
    return mv.is_play_select(menu_frame())


def wait_for_screen(check, seconds, label, poll=0.5):
    """Poll check() until it's True or `seconds` have passed."""
    end = time.time() + seconds
    while True:
        if check():
            return True
        if time.time() >= end:
            logger.info(f"{label} did not show up within {seconds}s.")
            return False
        time.sleep(poll)


def select_play():
    """
    Main menu: log which item is highlighted, Up x10 to the top, then make sure PLAY is the one highlighted.
    If the menu wraps around (Up x10 over 10 items = back where it started), the item read after the presses
    says how many more Ups PLAY is away. False if PLAY could not be selected.
    """
    sel = mv.selected_item(menu_frame())
    logger.info(f"Main menu: {mv.selected_label(sel)} is selected. Up x{MAIN_MENU_UP_PRESSES} to PLAY.")
    for _ in range(MAIN_MENU_UP_PRESSES):
        inputs.arrow("up")
        time.sleep(0.15)
    time.sleep(0.4)
    for _ in range(3):
        now = mv.selected_item(menu_frame())
        if now == 0:
            return True
        if now is None:
            # Highlight not readable (a small item's bar, or a frame mid-animation): Up x10 from anywhere is PLAY.
            logger.info("Main menu: highlight not readable after the Up presses. Taking PLAY (the top) as selected.")
            return True
        logger.info(f"Main menu: {mv.selected_label(now)} still selected. Up x{now} more.")
        for _ in range(now):
            inputs.arrow("up")
            time.sleep(0.15)
        time.sleep(0.4)
    return False


def select_adventure():
    """Play select: make sure ADVENTURE (the first card) has the yellow frame. False if it could not be selected."""
    for _ in range(3):
        card = mv.selected_card(menu_frame())
        if card == 0:
            return True
        presses = card if card is not None else len(mv.PLAY_SELECT_CARDS)
        logger.info(f"Play select: {mv.PLAY_SELECT_CARDS[card] if card is not None else 'no card'} selected. "
                    f"Left x{presses} to ADVENTURE.")
        for _ in range(presses):
            inputs.arrow("left")
            time.sleep(0.25)
        time.sleep(0.4)
        if card is None and mv.selected_card(menu_frame()) is None:
            logger.info("Play select: card frame not readable. Taking ADVENTURE (the far left) as selected.")
            return True
    return False


MENU_GUESS_MAX = 2          # main menu guesses from full-screen words that didn't confirm, in a row
MENU_GUESS_PAUSE = 120      # then no such guess for this long (the real main menu is still found by its bar / badge)
_menu_guess = {"fails": 0, "t": 0.0}


def main_menu_guess_allowed():
    """step()'s main menu guess from the full-screen words: off for a while after it kept being wrong."""
    if _menu_guess["fails"] < MENU_GUESS_MAX:
        return True
    if time.time() - _menu_guess["t"] >= MENU_GUESS_PAUSE:
        _menu_guess["fails"] = 0
        return True
    return False


def title_screen_join():
    """
    Main menu -> Adventure:
      1. confirm the main menu is on screen and read which item is highlighted
      2. Up x10 to the top, check PLAY is highlighted, Enter
      3. confirm the play select screen (ADVENTURE / PRIVATE ADVENTURE / HIGH RISK / CUSTOM WORLD)
      4. ADVENTURE selected, Enter
      5. confirm the loading screen (wait_after_join), then carry on as normal
    Any step that can't be confirmed returns to the main loop, which comes back here while the menu is up.
    """
    if not wait_for_screen(main_menu_visible, MAIN_MENU_WAIT, "The main menu"):
        _menu_guess["fails"] += 1
        _menu_guess["t"] = time.time()
        if _menu_guess["fails"] == MENU_GUESS_MAX:
            logger.warning(f"The main menu was guessed {MENU_GUESS_MAX} times in a row from the screen text but "
                           f"never confirmed: not guessing it again for {MENU_GUESS_PAUSE}s, so this screen gets "
                           "handled as what it really is.")
        return True
    _menu_guess["fails"] = 0
    if follow_from_main_menu():
        if main_menu_follow():
            return True
        if not wait_for_screen(main_menu_visible, MAIN_MENU_WAIT, "The main menu"):
            return True
    loading_ctx.note_intent(None, None, "title")
    if not select_play():
        logger.warning("Main menu: could not get PLAY highlighted. Will retry.")
        return True
    logger.info("Main menu: PLAY selected. Enter.")
    inputs.press("enter", 0.1)
    time.sleep(1)
    if not wait_for_screen(play_select_visible, PLAY_SELECT_WAIT, "The play select screen"):
        logger.warning("Enter on PLAY did not open the play select screen. Will retry from the main menu.")
        return True
    return play_select_join()


MAIN_MENU_FOLLOW_RETRY = 60      # seconds before the main menu looks for him again after he wasn't online
_last_menu_follow = {"t": 0.0}


def main_menu_follow():
    """
    Follow from Main Menu (Friends tab switch): on the main menu, Ctrl+Tab opens the social menu; on the Friends
    tab the top starred friend Online -> select him, Enter, Enter (join his world) -> True once it loads.
    Anything else (not online, menu won't open, join didn't load): the social menu is closed and False, so
    PLAY / Adventure goes ahead as usual.
    """
    global friends_list_at_top
    stars = starred_names()
    if not stars:
        return False
    if time.time() - _last_menu_follow["t"] < MAIN_MENU_FOLLOW_RETRY:
        return False            # looked a moment ago and he wasn't there: PLAY this time
    _last_menu_follow["t"] = time.time()
    logger.info(f"Main menu: Follow from Main Menu is on. Ctrl+Tab, looking for {stars[0]} on the Friends tab.")
    press_chord("LEFT_CTRL", "TAB")
    for _ in range(8):
        time.sleep(1)
        if find_friend_tab():
            break
    else:
        logger.warning("Main menu: the social menu did not open with Ctrl+Tab. PLAY instead.")
        close_friends_menu()       # in case it opens late: PLAY's keys mustn't land in it
        return False
    park_mouse_for_social_menu()
    friends_list_at_top = False
    if not go_to_friends_tab():
        close_friends_menu()
        logger.warning("Main menu: could not get onto the Friends tab. PLAY instead.")
        return False
    if not starred_on_screen():
        reset_friends_selection()
    state = read_homelander_state()
    name = (star_target or {}).get("name") or stars[0]
    if state != "online":
        logger.info(f"Main menu: {name} is {STATE_WORDS.get(state, 'not online')}. Closing the social menu, "
                    "PLAY / Adventure instead.")
        close_friends_menu()
        return False
    logger.info(f"Main menu: {name} is online. Joining his world from the main menu.")
    if select_and_join_star():      # loading: confirmed in game like any join of his (confirm_homelander_join)
        return True
    logger.warning(f"Main menu: joining {name} didn't load. PLAY / Adventure instead.")
    close_friends_menu()
    return False


STATE_WORDS = {"same_server": "in a server with no status", "visiting": "in a private world", None: "offline"}


def play_select_join():
    """
    On the play select screen: ADVENTURE, Enter, then look for the loading screen. If loading shows up we
    remember that we came from the title screen, so +Homelander gets checked once we are in game
    (see title_join_friend_check).
    """
    global title_join_pending
    logger.info("Play select screen confirmed.")
    loading_ctx.note_intent(None, None, "title")
    if not select_adventure():
        logger.warning("Play select: could not get ADVENTURE selected. Will retry.")
        return True
    logger.info("Play select: ADVENTURE selected. Enter.")
    inputs.press("enter", 0.1)
    time.sleep(1)

    if wait_after_join():
        title_join_pending = True
        note_new_server()
        logger.info("Title screen join is loading. +Homelander will be checked once we are in game.")
    else:
        logger.warning("No loading screen after the title screen join. Will retry if still on the title screen.")
    return True


def title_join_friend_check():
    """
    We just started from the title screen and are in game: the start-up starred friend check (see
    startup_star_check). Offline -> the friend world join protocol (a hearted friend's world).
    """
    global title_join_pending
    title_join_pending = False
    logger.info("Started from the title screen. Checking the social menu for the starred friend.")
    if checked_wait(5, "Title join settle", waiting_for_load=False) == "handled":  # let the world settle (checked halfway)
        title_join_pending = True   # something needed handling first: do the friend check on the next loop
        return True
    return startup_star_check(hop_if_missing=True)


def mark_star_confirmed(name):
    """A starred friend is in OUR world: the start-up team creation may go ahead."""
    global star_confirmed
    if not star_confirmed:
        star_confirmed = True
        if team_check_pending:
            logger.info(f"Starred friend {name} confirmed in our world. The team can be created now.")


def star_recheck_due():
    return (team_check_pending and not star_confirmed and not homelander_join_pending
            and time.time() - last_star_check >= STAR_RECHECK_SECONDS)


# --------------------------------------------------------------------------
# Operations priority (operations.py): what the bot does FIRST when several things are waiting.
# The player orders Events / Follow Rabbit / Teams / Housekeeping / Scrapping. A joinable event is "waiting" until a
# map scan shows none (or the bot is inside one: then it is downtime for everything below it). The bot drops to the
# highest ranked operation that has work; a LOCKED operation with work is finished first, whatever its rank.
# --------------------------------------------------------------------------
NO_EVENT_GRACE = 150      # s: after a map with nothing to join, events are not "waiting" for this long
last_no_event = 0.0       # when the map last had nothing to join (0 = not in this world / not since an event)
current_words = []        # the words of the screen being handled (so readiness checks can see the event HUD)
_arbiter = None


def note_no_event():
    """The map has no joinable event: it is downtime until something shows up."""
    global last_no_event
    last_no_event = time.time()


def forget_no_event():
    global last_no_event
    last_no_event = 0.0


def in_event_now(words=None):
    """Inside an event (joined one and not out yet), or the event HUD / a Head Hunt is on screen."""
    if joined_priority is not None:
        return True
    words = words if words else current_words
    return bool(words) and bool(is_head_hunt(words) or "event" in words or "event:" in words)


def event_waiting(words=None):
    """A joinable event is up and not joined yet: assumed until a map scan says otherwise."""
    return not in_event_now(words) and not (last_no_event and time.time() - last_no_event <= NO_EVENT_GRACE)


def op_ready(op):
    """Does this operation have work right now? (cheap checks only; the handlers do the real work)"""
    try:
        if op == "events":
            return event_waiting()
        if op == "rabbit":
            return bool(title_join_pending or startup_star_pending or homelander_join_pending or private_watch_due()
                        or (team_check_pending and not star_confirmed and star_recheck_due()))
        if op == "teams":
            return bool((team_check_pending and star_confirmed) or (not team_check_pending and friend_team_seek_due()))
        if op == "housekeeping":
            return bool(emote_scan_due() or friend_icon_pass_due() or boost_attention_due())
        if op == "scrapping":
            return bool(auto_scrap_due() or auto_scrap["active"])
    except Exception:
        return False
    return False


def arbiter():
    global _arbiter
    if _arbiter is None:
        import operations
        _arbiter = operations.Arbiter(ready=op_ready, event_waiting=event_waiting, in_event=in_event_now)
    return _arbiter


def op_may_run(op, words=None):
    """May this operation start / continue now? (higher ranked work and locks decide; see operations.Arbiter)"""
    global current_words
    if words:
        current_words = words
    return arbiter().may_run(op)


def op_ran(op):
    arbiter().ran(op)


def op_locked(op):
    import operations
    return operations.is_locked(op)


def joinable_event_on_map(words):
    """The open map lists an event worth joining. Reuses the scan's cached reads."""
    try:
        best, _ = scan_map(words)
    except Exception:
        return False
    return best is not None


def side_task_in_event(words):
    """Downtime inside an event: the operations that don't need a world change, in the player's order. True if one ran."""
    import operations
    for op in operations.order():
        if op == "teams" and not team_check_pending and friend_team_seek_due() and op_may_run("teams", words):
            op_ran("teams")
            friend_team_seek("no friend on our team (while in an event)")
            return True
        if op == "housekeeping" and boost_attention_due() and op_may_run("housekeeping", words):
            op_ran("housekeeping")
            return boost_look()
    return False


def startup_due():
    """A start-up step is waiting. They all use the social menu, so the map has to be closed for them."""
    return bool(title_join_pending or startup_star_pending
                or (team_check_pending and (homelander_join_pending or star_confirmed or star_recheck_due())))


def startup_star_check(hop_if_missing=False):
    """
    Read the starred friend's state on the Friends list and act on it BEFORE any team is created:
      in our world          -> confirmed: the team is created next
      online in another one -> join him; the team waits until he is confirmed in our world after the load
      private / offline     -> no team yet; looked at again every STAR_RECHECK_SECONDS (offline + hop_if_missing:
                               the friend world join protocol, as before)
    """
    global startup_star_pending, last_star_check
    startup_star_pending = False
    last_star_check = time.time()
    stars = starred_names()
    if not stars:
        mark_star_confirmed("(none starred)")
        return False
    logger.info(f"Start-up check: where is {', '.join(stars)}? (before creating a team)")
    for _ in range(3):
        if open_friends_tab():
            state = read_homelander_state()     # 'same_server' marks him confirmed
            if state != "same_server" and team_check_pending:
                logger.info(f"Starred friend is {state or 'offline / not found'}: "
                            f"no team until he is confirmed in our world.")
            join_homelander_from_open_menu(state, stop_if_missing=False, hop_if_missing=hop_if_missing)
            return True
        close_friends_menu()
        time.sleep(3)
    logger.warning(f"Could not open the social menu for the start-up check. Trying again in {STAR_RECHECK_SECONDS}s.")
    return True


def startup_step(words, only=None):
    """
    The start-up sequence, one step per loop. words=None when called with the map just closed.
      1. a +Homelander join made by the start-up check finished loading -> confirm he is in our world   (Follow Rabbit)
      2. came from the title screen / bot just started -> the starred friend check                    (Follow Rabbit)
      3. team creation, only once he is confirmed in our world (no starred friend = straight away)    (Teams)
    `only` = "rabbit" / "teams" runs just that operation's part. Each part waits for its place in the operations
    priority. Returns True if it did something (the caller returns).
    """
    global _star_wait_logged
    if not startup_due():
        return False
    if words is not None and loading_now(words):
        return False
    if team_check_pending and homelander_join_pending:
        return confirm_homelander_join()          # a join that is already under way: finish it

    def mine(op):
        return only in (None, op) and op_may_run(op, words)

    if title_join_pending:   # the title screen join finished loading: we are in the world
        if not mine("rabbit"):
            return False
        op_ran("rabbit")
        note_in_game()
        return title_join_friend_check()
    if not in_game_confirmed:   # not sure we're in the world yet: the next map opening confirms it
        return False
    if startup_star_pending:
        if not mine("rabbit"):
            return False
        op_ran("rabbit")
        return startup_star_check()
    if team_check_pending:
        if star_confirmed:
            if not mine("teams"):
                return False
            op_ran("teams")
            return team_check()
        if star_recheck_due():
            if not mine("rabbit"):
                return False
            op_ran("rabbit")
            return startup_star_check()
        if time.time() - _star_wait_logged > 60:
            _star_wait_logged = time.time()
            logger.info("Team not created yet: waiting until the starred friend is confirmed in our world.")
    return False


# --------------------------------------------------------------------------
# Screen text
# --------------------------------------------------------------------------
HEAD_HUNT_WORDS = {"bounty", "hunting", "head", "hunt"}
POST_JOIN_WAIT = 20  # seconds


def read_screen_words():
    invalidate_frame()
    words = read_words_fast().split()
    note_completion_seen(words)   # every read looks for a finished event, whatever the bot is doing at the time
    return words


# An "Event Completed" banner can come up while the bot is busy with something else (waiting after a join, a
# loading check, the social menu ...). Every screen read looks for it; one seen is handled at the start of the next
# loop (stats, the completed emote, the map for the next event), even if the banner has gone by then.
pending_completion = None          # {"t": when seen, "words": [...]}
PENDING_COMPLETION_MAX_AGE = 90     # older than this: the moment has passed, dropped


def completion_banner(words):
    """An event / Head Hunt completed banner in these words (stricter than the main loop's check: this runs on every
    screen read, so it also wants an event word or a known event name next to 'completed')."""
    try:
        if not words or map_list_words(words) or camp_slots_text(words) or is_loading(words):
            return False          # the map's lists and loading screen tips talk about events too
        if head_hunt_completed(words):
            return True
        if not is_completed(words):
            return False
        toks = norm_text(" ".join(words)).split()
        return "event" in toks or classify_event(" ".join(words))[0] is not None
    except Exception:
        return False


def note_completion_seen(words):
    global pending_completion
    if pending_completion is not None or time.time() - last_completed_handled < COMPLETED_COOLDOWN:
        return
    if completion_banner(words):
        pending_completion = {"t": time.time(), "words": list(words)}
        logger.info("Event completed banner seen: handled at the start of the next loop.")


def take_pending_completion():
    """The completion banner seen earlier, if still fresh (cleared either way)."""
    global pending_completion
    pc, pending_completion = pending_completion, None
    if pc and time.time() - pc["t"] <= PENDING_COMPLETION_MAX_AGE:
        return pc
    return None


def _clean(word):
    return word.strip().lower().strip(".:;,!?()[]")


LOADING_LOOKALIKES = {"looking", "lodging", "loving", "locking", "logging", "lowing", "loaded", "loader", "lobbing",
                      "lofting", "lording", "lowering"}


def is_loading(words):
    """
    Any OCR word that STARTS with 'loading' after stray punctuation ('loading', 'loading...', "'loading"), or an OCR
    slip of it ('loboing..', 'loadinq'). Words that merely contain it (reloading, downloading) are not the loading
    screen. Seasonal events have their own loading card ("EVENT DETAILS" + description), which counts too.
    """
    for w in words:
        t = re.sub(r"[^a-z]", "", w.lower().replace("0", "o").replace("1", "l"))   # OCR digit slips
        if t.startswith("loading"):
            return True
        if (t.startswith("lo") and 6 <= len(t) <= 9 and t not in LOADING_LOOKALIKES
                and SequenceMatcher(None, t[:7], "loading").ratio() >= 0.7):
            return True
    return "event details" in norm_text(" ".join(words))


def loading_icon_present():
    """Template match on the LOADING banner (works even if OCR misses it)."""
    return bool(find_icon_positions(LOADING_ICON))


def loading_now(words=None):
    """Loading screen detected by image first, then by OCR text."""
    if loading_icon_present():
        return True
    if words is None:
        words = read_screen_words()
    return is_loading(words)


TEAM_TYPE_WORDS = {"hunting", "casual", "building", "event", "exploration", "roleplay", "pvp"}


def strip_team_labels(words):
    """
    Drop the HUD team panel's title ("HUNTING TEAM", "CASUAL TEAM" ...) from the screen words. A Hunting Team's
    title has the word 'hunting' in it, which used to make the bot think a Head Hunt was on screen.
    'team' is matched loosely (OCR: 'tean', 'teah', 'team:').
    """
    out, skip = [], False
    cleaned = [_clean(w) for w in words]
    for i, w in enumerate(words):
        if skip:
            skip = False
            continue
        nxt = cleaned[i + 1] if i + 1 < len(cleaned) else ""
        if cleaned[i] in TEAM_TYPE_WORDS and (nxt.startswith("tea") or SequenceMatcher(None, nxt, "team").ratio() >= 0.75):
            skip = True        # drop "hunting" AND "team"
            continue
        out.append(w)
    return out


def is_head_hunt(words):
    """
    'Bounty Hunting: Head Hunt' (the event tracker / banner) on screen. Needs the phrase 'head hunt' /
    'bounty hunting', or two different words of it ('hunt down ... head honchos' in the tracker counts),
    after the team panel title is removed: 'HUNTING TEAM' alone is a team type, not a Head Hunt.
    """
    words = strip_team_labels(words)
    norm = norm_text(" ".join(words))
    if "head hunt" in norm or "bounty hunting" in norm or "headhunt" in norm:
        return True
    return len({_clean(w) for w in words} & HEAD_HUNT_WORDS) >= 2


LIMBO_PHRASES = ("world full", "found world")


def in_limbo(words):
    """'World Full' / 'Found World' on screen."""
    text = " ".join(words).lower()
    return any(phrase in text for phrase in LIMBO_PHRASES)


def wait_in_limbo():
    """Sit still until neither phrase is on screen anymore, then resume."""
    logger.info("Limbo: 'World Full' / 'Found World' detected, waiting until it clears.")
    while True:
        time.sleep(5)
        words = read_screen_words()
        if not in_limbo(words):
            logger.info("Limbo cleared, resuming operations.")
            return
        logger.info("Still in limbo...")


def world_ready(action):
    """
    Look at the screen again before doing something in the world (social menu, team creation). False on a loading
    screen, the World Full / Found World screen or the title screen: the action is skipped and retried later.
    (A fast travel in progress is fine: the fast travel friend check opens the social menu on purpose.)
    """
    invalidate_frame()
    words = read_screen_words()
    if loading_now(words):
        where = "a loading screen"
    elif in_limbo(words):
        where = "the World Full / Found World screen"
    elif main_menu_visible(words):
        where = "the title screen"
    else:
        return True
    logger.info(f"Not {action}: on {where}. Will try again once in the world.")
    return False


def screen_is_dark(threshold=18):
    """A (nearly) black frame: the gap between the fast travel text and the loading screen, not a game view."""
    try:
        import numpy as np
        return float(np.asarray(grab_frame().convert("L")).mean()) < threshold
    except Exception:
        return False


POST_JOIN_DETECT_TRIES = 8
POST_JOIN_QUIET_NEEDED = 2   # consecutive "normal game view, no loading, no travel" reads = already loaded in (1/4 of the tries)


def mid_wait_check(label):
    """
    Read + view check, run halfway through a wait after loading / joining, so a long blind sleep cannot sit through
    something important. Deals with a Pay Caps prompt, an OK popup and the respawn screen itself.
    Returns {"handled": bool, "loading": bool, "words": [...]}.
    """
    invalidate_frame()
    if caps_prompt_visible():
        logger.warning(f"{label}: halfway check found a Caps prompt.")
        caps_prompt_step()
        return {"handled": True, "loading": False, "words": []}
    if okcheck():
        logger.info(f"{label}: halfway check found an OK popup and answered it.")
        return {"handled": True, "loading": False, "words": []}
    words = read_screen_words()
    if is_caps_prompt_text(words):
        logger.warning(f"{label}: halfway check read a Caps prompt.")
        caps_prompt_step(words)
        return {"handled": True, "loading": False, "words": words}
    if is_respawn_state(words):
        logger.warning(f"{label}: halfway check found the respawn screen.")
        respawn_step(words)
        return {"handled": True, "loading": False, "words": words}
    loading = loading_icon_present() or is_loading(words)
    watch_loading(loading, words)
    logger.info(f"{label}: halfway check, still loading={loading}. Words: {words[:25]}")
    return {"handled": False, "loading": loading, "words": words}


WAIT_SCAN_SECONDS = 5   # a wait never goes longer than this without a look at the screen


def checked_wait(total, label, waiting_for_load=True):
    """
    Wait `total` seconds, looking at the screen (mid_wait_check) at least every WAIT_SCAN_SECONDS (and at least once,
    halfway through a short wait), so nothing important (a prompt, the respawn screen, an event completing) sits
    unnoticed through a blind sleep.
    Returns "done" (whole wait), "loaded" (the loading screen is already gone: rest of the wait skipped, we are in),
    or "handled" (a prompt / the respawn screen was dealt with, or an event completed).
    """
    end = time.time() + total
    chunk = max(0.5, min(WAIT_SCAN_SECONDS, total / 2))
    while True:
        left = end - time.time()
        if left <= 0:
            return "done"
        time.sleep(min(chunk, left))
        if time.time() >= end - 0.05:
            return "done"
        r = mid_wait_check(label)
        if r["handled"]:
            return "handled"
        if pending_completion is not None and not r["loading"]:
            logger.info(f"{label}: an event completed during the wait.")
            return "handled"
        if waiting_for_load and not r["loading"]:
            logger.info(f"{label}: already loaded in. Not waiting out the rest.")
            return "loaded"


def wait_after_join(target_priority=None):
    """
    Called after the join keys closed the map. Waits for the loading text to show up (successful join), then waits
    POST_JOIN_WAIT (20s, checked halfway), then keeps waiting while the loading text is still on screen.
    Returns True if a join was confirmed.

    A short or fast join can finish loading before the first read, so the loading screen is never seen. Rather than
    keep looking for it for the whole detect loop, two quiet reads in a row (no loading, no travel text, no menu,
    not a black frame) at the quarter point mean we are already in, and a read + view check runs at the halfway point.
    """
    logger.info("Waiting for loading screen to confirm join...")
    seen = False
    already_in = False
    quiet = 0
    dialog_tries = 0
    i = -1
    while i < POST_JOIN_DETECT_TRIES - 1:
        i += 1
        if map_visible():
            logger.info("Map still visible, not a loading screen.")
            quiet = 0
            time.sleep(1)
            continue
        if loading_icon_present():
            seen = True
            watch_loading(True, read_screen_words())   # the EVENT DETAILS card, if this load has one
            break
        words = read_screen_words()
        logger.info(f"Post-join OCR words: {words}")
        # The join itself can raise a Yes/No box ("Leave your current team?" after the bot made a team, or the
        # Survival Tent box). Nothing loads until it is answered, so answer it here instead of timing out.
        # Answering it does not use up one of the detect tries.
        dlg = known_dialog_in_words(words)
        if dlg and dialog_tries < 3:
            dialog_tries += 1
            logger.info(f"Post-join: '{dlg}' box is up (answer {dialog_tries}/3).")
            if dialog_step():
                quiet = 0
                time.sleep(1)
                i -= 1
                continue
        if (target_priority is not None and is_fast_travelling(words)
                and not fast_travel_friend_checked and fast_travel_friend_check()):
            return True
        if (target_priority is not None and is_fast_travelling(words)
                and cancel_allowed() and better_event_on_screen(words, target_priority)):
            cancel_fast_travel_and_rejoin()
            return True
        if in_limbo(words):
            logger.info("Limbo after join (World Full / Found World).")
            wait_in_limbo()
            return True
        if is_loading(words):
            seen = True
            watch_loading(True, words)
            break

        # Nothing loading yet. Is this already a normal in-game view (the loading screen came and went)?
        invalidate_frame()
        if (not main_menu_visible(words) and not tab_continue_visible()
                and not (mv.play_select_words_hint(words) and play_select_visible())
                and not is_fast_travelling(words) and not screen_is_dark()):
            quiet += 1
        else:
            quiet = 0
        if quiet >= POST_JOIN_QUIET_NEEDED:
            already_in = True
            break
        if i == POST_JOIN_DETECT_TRIES // 2 - 1:   # halfway: the same read + view check as the other waits
            r = mid_wait_check("Post-join detect")
            if r["handled"]:
                return False   # a Caps prompt / respawn screen was dealt with: the join did not happen
            if r["loading"]:
                seen = True
                break
        time.sleep(1)

    if already_in:
        logger.info("No loading screen seen, but the screen is a normal game view: already loaded in. Join confirmed.")
        joined_without_loading()
        return True
    if not seen:
        logger.warning("Loading screen never detected after join keys.")
        return False

    forget_too_close("travelled somewhere")
    logger.info(f"Loading detected, join successful. Waiting up to {POST_JOIN_WAIT}s (read + view check halfway).")
    checked_wait(POST_JOIN_WAIT, "Post-join wait")
    while not map_visible():
        words = read_screen_words()
        if not loading_now(words):
            break
        watch_loading(True, words)
        logger.info("Still loading, waiting 5s more.")
        time.sleep(5)
    logger.info("Loading finished.")
    watch_loading(False)
    return True


# --------------------------------------------------------------------------
# Friend follow (+Homelander)
# --------------------------------------------------------------------------
def press_chord(*keys, hold=0.1):
    """Hold several keys together (e.g. LEFT_CTRL + TAB)."""
    codes = [inputs.scan_codes[k] for k in keys]
    with gamewin.hold_focus():
        for c in codes:
            inputs.press_key(c)
            time.sleep(0.05)
        time.sleep(hold)
        for c in reversed(codes):
            inputs.release_key(c)
            time.sleep(0.05)


def find_friend_tab():
    """
    Is the social menu open? Returns the name of the first tab IMAGE that matched, or None. This is NOT the
    selected tab (team_tab.png / recent_tab.png are the unselected look): use selected_social_tab() for that.
    """
    for name, icons in FRIEND_TAB_ICONS.items():
        if find_any(icons):
            return name
    return None


def stop_bot(message):
    logger.error(message)
    try:
        import ctypes
        # MB_ICONINFORMATION | MB_TOPMOST
        ctypes.windll.user32.MessageBoxW(0, message, "John76 stopped", 0x40 | 0x40000)
    except Exception:
        pass
    sys.exit(0)


def close_friends_menu():
    """Close the social menu, verifying by the tab images. Only presses while it is still open."""
    global friends_list_at_top
    friends_list_at_top = False
    forget_friend_list()
    via_map = _social["via_map"]
    # Opened through the map: Ctrl would crouch in the world, so Tab / Esc first and Ctrl+Tab last.
    order = (("Tab", lambda: inputs.press("tab", 0.1)),
             ("Esc", lambda: inputs.press("esc", 0.1)),
             ("Ctrl+Tab", lambda: press_chord("LEFT_CTRL", "TAB")))
    if not via_map:
        order = (order[2], order[0], order[1])
    for name, press in order:
        if not find_friend_tab():
            break
        logger.info(f"Closing friends menu with {name}.")
        press()
        time.sleep(1.5)
    closed = not find_friend_tab()
    if closed and via_map:
        _social["via_map"] = False
        if map_visible():       # the social menu was opened from the map: put the map away too
            close_map()
    return closed


SOCIAL_TAB_ORDER = ["friends", "team", "public", "recent"]   # left to right in the social menu
SOCIAL_TAB_LABELS = {"recent": "Recent", "friends": "Friends", "team": "Team", "public": "Public Teams"}
# The tabs WRAP (Right on Recent -> Friends, Left on Friends -> Recent), so pressing one way always ends up on any
# tab. Two full laps of presses cover dropped keys and moments when the selected tab can't be read.
SOCIAL_TAB_MAX_PRESSES = 2 * len(SOCIAL_TAB_ORDER) + 2
FRIENDS_TAB_MAX_PRESSES = SOCIAL_TAB_MAX_PRESSES   # old name


def social_tab_step(current, target):
    """
    Which arrow takes `current` to `target` soonest, the tabs wrapping round: ('left' | 'right', presses).
    A tie (two tabs away) goes Left. Unknown current tab: Right (it wraps, so it gets there anyway).
    """
    n = len(SOCIAL_TAB_ORDER)
    if current not in SOCIAL_TAB_ORDER:
        return "right", None
    right = (SOCIAL_TAB_ORDER.index(target) - SOCIAL_TAB_ORDER.index(current)) % n
    left = (n - right) % n
    return ("right", right) if right < left else ("left", left)


def go_to_social_tab(target):
    """
    Social menu is open: get onto the `target` tab ('friends' | 'team' | 'public' | 'recent') and CONFIRM it is the
    selected one. True once confirmed. One arrow press at a time, re-reading the selected tab after each. The
    direction is the short way round from the first tab read, and then it is KEPT: the tabs wrap, so one direction
    always reaches every tab, while turning round on a misread tab could swing between two tabs for ever. A
    dropped key is simply pressed again. False only after two full laps without reaching it.
    """
    label = SOCIAL_TAB_LABELS[target]
    presses, tab, key = 0, None, None
    while True:
        invalidate_frame()
        tab = selected_social_tab()
        if tab == target:
            if presses:
                logger.info(f"Confirmed on the {label} tab.")
            return True
        if presses >= SOCIAL_TAB_MAX_PRESSES:
            break
        if key is None:
            key, n = social_tab_step(tab, target)
            if tab is None:
                logger.info(f"Social menu: can't tell which tab is selected. {key.capitalize()} until {label} "
                            "(the tabs wrap).")
            else:
                logger.info(f"Social menu is on {SOCIAL_TAB_LABELS[tab]}. {key.capitalize()} x{n} to {label} "
                            "(the tabs wrap).")
        elif tab is not None and tab != expected:
            logger.info(f"Social menu reads {SOCIAL_TAB_LABELS[tab]} (expected "
                        f"{SOCIAL_TAB_LABELS.get(expected, 'another tab')}). Still {key.capitalize()}: the tabs "
                        "wrap, it gets there.")
        start = tab
        inputs.arrow(key)
        time.sleep(0.7)
        presses += 1
        expected = None
        if start in SOCIAL_TAB_ORDER:
            expected = SOCIAL_TAB_ORDER[(SOCIAL_TAB_ORDER.index(start) + (1 if key == "right" else -1))
                                        % len(SOCIAL_TAB_ORDER)]
    logger.warning(f"Could not confirm the {label} tab after {presses} presses "
                   f"(selected tab: {SOCIAL_TAB_LABELS.get(tab, 'unknown')}).")
    return False


def go_to_friends_tab(tab=None):
    """Social menu is open: get onto the Friends tab and confirm it (go_to_social_tab). `tab` is ignored (old
    callers pass it): the screen is always read again. False = Friends not confirmed: don't read the list."""
    if go_to_social_tab("friends"):
        return True
    logger.warning("Not reading the Friends list.")
    return False


def reset_friends_selection():
    """On the Friends tab: Right, Left puts the selection back at the top of the list."""
    global friends_list_at_top
    inputs.arrow("right")
    time.sleep(0.5)
    inputs.arrow("left")
    time.sleep(0.5)
    friends_list_at_top = True


def open_friends_tab(reset=True, over_menu=False):
    """Open the social menu (open_social_menu: through the map in the plain game view, so no crouch), get onto the
    Friends tab, reset the list selection. True if the menu is open. over_menu: a menu (the scrap menu) is open."""
    forget_friend_list()          # a list read from an earlier opening may have moved since
    if not world_ready("opening the social menu"):
        return False
    tab = find_friend_tab() if open_social_menu(over_menu) else None
    if not tab:
        logger.warning("Social menu did not appear (no Friends/Team/Public Teams/Recent tab found).")
        return False
    park_mouse_for_social_menu()
    logger.info(f"Social menu open on tab: {selected_social_tab() or 'unknown'}.")
    if not go_to_friends_tab():
        close_friends_menu()   # not on Friends: reading this list would give a wrong friend state
        return False
    if reset:
        seen = starred_on_screen()
        if seen:
            logger.info(f"{seen} is already on screen: no Right, Left reset of the list.")
        else:
            reset_friends_selection()
    try:
        if friends_dot_pass():         # a team invite / friend request (dot by a name): accepted, list moved
            reset_friends_selection()
    except Exception:
        logger.exception("Friends list dot check failed:")
    return True


def starred_on_screen():
    """One look at the open Friends list: the first starred friend whose picture (any state) is on screen, else
    None. Then the list needn't be reset to the top to read him."""
    invalidate_frame()
    for name in starred_names():
        pools = friend_image_pools(name)
        icons = pools["online"] + pools["visiting"] + pools["same_server"]
        if icons and find_any(icons):
            return name
    return None


friend_board = friend_status.Board(on_change=lambda snap: live_status.post("friends", snap))


def note_friend_reading(raw_name, state):
    """A Friends-list row / team panel name was read: if it is one of the Friends tab's friends (OCR spelling
    forgiven), note what state they were in for the Control Panel. Never raises."""
    try:
        n = norm_friend_name(raw_name)
        if len(n) < FRIEND_NAME_MIN_LEN:
            return
        # Stricter than same_friend: the whole list goes by here, and "Friend03" must not be taken for "Friend05".
        best, score = None, 0.0
        for f in friends_config:
            k = norm_friend_name(f["name"])
            if k == n:
                best, score = f, 2.0
                break
            r = difflib.SequenceMatcher(None, n, k).ratio()
            if len(n) >= 8 and len(k) >= 8 and (n in k or k in n):
                r = max(r, 0.95)          # stray characters at the edges ('© FriendName')
            if r >= LISTED_SAME and r > score:
                best, score = f, r
        if best is not None:
            friend_board.note(best["name"], state)
    except Exception as e:
        logger.debug(f"friend status: {e}")


def set_friends(friends):
    """Friends list from the UI: [{"name", "star", "heart"}, ...]. None keeps the default (+Homelander starred)."""
    global friends_config
    if friends is None:
        return
    clean = []
    for f in friends:
        name = str(f.get("name", "")).strip()
        if len(norm_friend_name(name)) >= FRIEND_NAME_MIN_LEN:
            clean.append({"name": name, "star": bool(f.get("star")), "heart": bool(f.get("heart")),
                          "follow": bool(f.get("follow")),
                          "emotes": [str(e) for e in (f.get("emotes") or []) if e]})
    friends_config = clean
    friend_board.track([f["name"] for f in friends_config])
    if follow_from_main_menu():
        logger.info(f"Follow from Main Menu: ON. On the main menu the bot looks for {starred_names()[0]} in the "
                    "social menu first (PLAY / Adventure if he isn't online).")
    logger.info(f"Starred (join first): {starred_names() or 'none'}. Hearted (join if no star is online): "
                f"{[f['name'] for f in friends_config if f['heart']] or 'none'}.")


def follow_from_main_menu():
    """The Friends tab's 'Follow from Main Menu?' switch, on the top starred friend."""
    top = next((f for f in friends_config if f["star"]), None)
    return bool(top and top.get("follow"))


def starred_names():
    return [f["name"] for f in friends_config if f["star"]]


rabbit_last = {"state": "unknown"}     # the starred friend's last read state (see live_status.rabbit_labels)
_KEEP = object()


def post_rabbit(state=_KEEP, finding=False):
    """Tell the Control Panel about the starred friend: "Rabbit Status: ★ name [Online] [Joining]". Never raises.
    state: a new read ('online' / 'same_server' / 'visiting' / None = offline / 'unknown'); omitted = the last one."""
    try:
        if state is not _KEEP:
            rabbit_last["state"] = state
        names = starred_names()
        name = ((star_target or {}).get("name") if star_target else None) or (names[0] if names else None)
        live_status.post_rabbit(name, rabbit_last["state"] if names else "unknown",
                                joining=bool(homelander_join_pending), finding=bool(finding))
    except Exception:
        pass


def hearted_norms():
    return [norm_friend_name(f["name"]) for f in friends_config if f["heart"]]


def is_homelander_name(name):
    return norm_friend_name(name) == "homelander"


def selected_row_box():
    """(left, top, width, height) of the yellow selected-row bar in the game window, or None."""
    import numpy as np
    frame = np.asarray(grab_frame().convert("RGB")).astype(np.int16)
    lo, hi = np.array(HIGHLIGHT_LO), np.array(HIGHLIGHT_HI)
    mask = np.all((frame >= lo) & (frame <= hi), axis=2) & (frame[:, :, 0] - frame[:, :, 2] > 60)
    rows = mask.sum(axis=1) >= HIGHLIGHT_MIN_ROW_PX
    best, y = None, 0
    while y < len(rows):
        if not rows[y]:
            y += 1
            continue
        top = y
        while y < len(rows) and rows[y]:
            y += 1
        h = y - top
        if HIGHLIGHT_MIN_H <= h <= HIGHLIGHT_MAX_H:
            cols = np.where(mask[top:y].sum(axis=0) >= h // 2)[0]
            if len(cols) and (best is None or len(cols) * h > best[4]):
                best = (int(cols[0]), top, int(cols[-1] - cols[0] + 1), h, len(cols) * h)
    if best is None:
        return None
    left, top, w, h, _ = best
    return left + GAME_REGION[0], top + GAME_REGION[1], w, h


def _state_of(words):
    """Row status words -> 'same_server' (none) / 'online' / 'visiting' / 'other'."""
    joined = " ".join(words)
    if not words:
        return "same_server"
    if any(SequenceMatcher(None, w, "online").ratio() >= 0.75 for w in words):
        return "online"
    if "visit" in joined or "priv" in joined:
        return "visiting"
    return "other"


def parse_friend_row(text):
    """'+Name (Online)' -> ('name', 'online'). States: online / visiting / same_server (no status) / other."""
    text = text.strip()
    if "(" in text:
        name, _, status = text.partition("(")
        words = norm_text(status).split()
    else:   # OCR dropped the bracket: the status words are the last ones
        words = norm_text(text).split()
        status_words = []
        while words and any(SequenceMatcher(None, words[-1], s).ratio() >= 0.75
                            for s in ("online", "visiting", "private")):
            status_words.insert(0, words.pop())
        name, words = "".join(words), status_words
    name = norm_friend_name(name)
    if len(name) < FRIEND_NAME_MIN_LEN:
        return None
    return name, _state_of(words)


def parse_row_status(text):
    """Only the status of a row's text: 'online' / 'visiting' when the words are really there (after the bracket, or
    the last two words when OCR dropped it), else None. A row with NO status (= in our server) is never reported
    from here: an empty or garbled reading looks the same."""
    text = text.strip()
    words = norm_text(text.partition("(")[2] if "(" in text else " ".join(text.split()[-2:])).split()
    state = _state_of([w for w in words if len(w) >= 4])
    return state if state in ("online", "visiting") else None


def read_selected_friend_row():
    """[(name, state), ...] read from the selected Friends row (both OCR polarities), or [] if no row is selected."""
    global last_row_box
    box = selected_row_box()
    if not box:
        return []
    last_row_box = box
    left, top, w, h = box
    readings = read_region_text(left, top - 2, w, h + 4, as_list=True,
                                accept=lambda s: parse_friend_row(s) is not None)
    return [r for r in (parse_friend_row(t) for t in readings) if r]


# --------------------------------------------------------------------------
# The whole Friends list, a page at a time (v1.10)
# --------------------------------------------------------------------------
# The list shows FRIEND_ROWS rows. One look reads every visible row (name + "(Online)" / "(Private)" / nothing = in
# our server); then the selection goes to the bottom row and Down is pressed one row at a time, a page's worth
# (each press scrolls one new friend into view), and the next page is read. It stops when a page brings no new name
# (the list wrapped round to the top: the same names again), when a page isn't full (a short list), or when the
# selection jumps back to the top (the end of the list: Up once puts it back on the last page, which is read too).
# Positions are counted from the top, so a friend found here is selected again with select_friend_row(index, name).
FRIEND_PAGE_MAX = 12                 # pages at most (180 friends)
FRIEND_PAGE_KEY_WAIT = 0.22          # after each Down while paging (the selection / scroll redraw)
FRIEND_LIST_CACHE_SECONDS = 25       # a list read this recently, menu still open: used again (no second scan)
_friend_list_cache = {"t": 0.0, "rows": None}


def _parse_ok(text):
    return parse_friend_row(text) is not None


LISTED_SAME = 0.92   # two list rows are the same friend read twice only when this alike (friends' names can be close)


def same_listed(a, b):
    """The same row read again on another page (the OCR can differ by a stray character), not just a similar name."""
    return a == b or (len(a) >= 4 and difflib.SequenceMatcher(None, a, b).ratio() >= LISTED_SAME)


def scan_friend_list(force=False):
    """
    The Friends tab is open: read the WHOLE list, page by page. [(index from the top, normalised name, state)] in
    list order; state 'online' (another world) / 'visiting' (private) / 'same_server' / 'other'. Every friend read is
    noted for the Control Panel's Friends tab statuses.
    """
    global friends_list_at_top
    c = _friend_list_cache
    if not force and c["rows"] is not None and time.time() - c["t"] < FRIEND_LIST_CACHE_SECONDS:
        return list(c["rows"])
    if not friends_list_at_top:
        reset_friends_selection()
    seen, rows = [], []
    window_top = 0
    ended = False
    for page in range(FRIEND_PAGE_MAX):
        f = _menu_frame()
        visible = tv.read_friend_page(f, accept=_parse_ok)
        new = 0
        for k, text in visible:
            got = parse_friend_row(text)
            if not got:
                continue
            name, state = got
            if any(same_listed(name, n) for n in seen):
                continue                          # already read on an earlier page (overlap / wrapped)
            seen.append(name)
            rows.append((window_top + k, name, state))
            note_friend_reading(name, state)
            new += 1
        logger.info(f"Friends list page {page + 1}: {len(visible)} row(s), {new} new.")
        if ended or len(visible) < tv.FRIEND_ROWS or (page and not new):
            break
        sel = tv.friend_selected_row(f)
        if sel is None:
            logger.info("Friends list: no selected row to page from. Stopping at this page.")
            break
        bottom = tv.FRIEND_ROWS - 1
        for _ in range(bottom - sel):             # to the bottom row of this page (no scrolling yet)
            inputs.arrow("down")
            time.sleep(0.12)
        friends_list_at_top = False
        time.sleep(FRIEND_PAGE_KEY_WAIT)
        scrolled = 0
        for _ in range(tv.FRIEND_ROWS):           # one page more, a row at a time
            inputs.arrow("down")
            time.sleep(FRIEND_PAGE_KEY_WAIT)
            now_sel = tv.friend_selected_row(_menu_frame())
            if now_sel == bottom:
                scrolled += 1                     # a new friend scrolled in at the bottom
                continue
            # the selection left the bottom row: Down went past the last friend and wrapped to the top
            inputs.arrow("up")                    # back to the last friend: the last page is on screen again
            time.sleep(FRIEND_PAGE_KEY_WAIT)
            ended = True
            break
        window_top += scrolled
        if scrolled == 0 and ended:
            break                                 # the list ended exactly at the page we already read
    c["rows"], c["t"] = list(rows), time.time()
    logger.info(f"Friends list read: {len(rows)} friend(s), "
                f"{sum(1 for r in rows if r[2] == 'online')} online in other worlds, "
                f"{sum(1 for r in rows if r[2] == 'same_server')} in our server.")
    return rows


def forget_friend_list():
    _friend_list_cache["rows"] = None


def friend_list_states(targets):
    """{target: (state, index from the top)} for the normalised names in targets, from the whole-list read."""
    rows = scan_friend_list()
    found = {}
    for t in targets:
        for idx, name, state in rows:
            if same_friend(name, t):
                found[t] = (state, idx)
                break
    return found


def find_and_select_friend(norm):
    """Find a friend on the whole list and leave the selection on their row. (state, index) or None."""
    for force in (False, True):                 # a cached read first; if they're not where it said, read again
        hit = friend_list_states([norm]).get(norm) if not force else None
        if force:
            forget_friend_list()
            hit = friend_list_states([norm]).get(norm)
        if not hit:
            continue
        reset_friends_selection()
        for _ in range(hit[1]):
            inputs.arrow("down")
            time.sleep(0.25)
        time.sleep(FRIEND_ROW_STEP_WAIT)
        if any(same_friend(n, norm) for n, _ in read_selected_friend_row()):
            return hit
        logger.info(f"{norm} is not at list position {hit[1]}.")
    return None


def scan_friend_rows(targets):
    """
    Walk the Friends list from the top with Down, reading the selected row each step. (Used by the friend icon pass,
    which cuts each friend's icon from the selected row as it passes; friend STATES come from scan_friend_list.)
    targets: normalised names. Returns {target: (state, downs_from_top)}. Stops when all are found or the list ends.
    """
    global friends_list_at_top
    if not friends_list_at_top:
        reset_friends_selection()
    found, last, misses, iconned = {}, None, 0, set()
    for i in range(MAX_FRIEND_DOWN_PRESSES + 1):
        rows = read_selected_friend_row()
        if not rows:
            misses += 1
            if misses >= 2:
                break
        else:
            misses = 0
            note_friend_icons(rows, iconned)   # a tracked friend's icon, from the row we are looking at anyway
            for n, st in rows:                 # and their state, for the Friends tab
                note_friend_reading(n, st)
            if last is not None and same_friend(rows[0][0], last):
                break   # Down no longer moves the selection: end of the list
            last = rows[0][0]
            for t in targets:
                if t not in found:
                    hits = [s for n, s in rows if same_friend(n, t)]
                    if hits:
                        # one polarity can drop the "(Online)" part: a status read beats "no status" (same_server)
                        found[t] = (next((s for s in hits if s != "same_server"), hits[0]), i)
            if len(found) == len(targets):
                break
        if i < MAX_FRIEND_DOWN_PRESSES:
            inputs.arrow("down")
            friends_list_at_top = False
            time.sleep(FRIEND_ROW_STEP_WAIT)
    return found


# --------------------------------------------------------------------------
# Friends found by their icon (no walking down the list)
# --------------------------------------------------------------------------
# Every row of the Friends list has its icon at the same spot, the same size, and rows are one bar-height apart. Names
# are right-aligned and the state follows the name ("(Online)", "(Private)", nothing = in our server), so the text
# moves around but the icon never does. Using the selected row's bar and the icon inside it as the ruler, every other
# visible row is cut at fixed offsets and compared with the friend icons the bot has saved (friend_icons/<name>.png).
# That finds a friend in ANY state (in server selected / not, Online, Private ...) and tells how many rows away from
# the selected row they are. Friends can share a default avatar, so the row's name is always read as well: the icon
# finds the row, the text confirms who it is and gives the state.
FRIEND_ICON_READ_ENABLED = True
ICON_ROW_TEXT_WIDTH = 260      # px left of a row's icon that can hold "name (status)" (right-aligned, so it ends at the icon)
ICON_ROW_TEXT_GAP = 4          # px kept clear between the text and the icon
ICON_NAME_PARTIAL = 0.5        # an OCR name this alike the one expected still counts when it is the icon's only candidate
_icon_geom = None              # (inset, top, side) of the icon inside a row, from the last selected row measured


def friend_list_rows(names):
    """
    The visible Friends-list rows whose icon is the saved icon of one of `names`: [{"offset", "box", "who"}], top to
    bottom. offset = rows below (+) / above (-) the selected row, box = (left, top, w, h) of the row in screen
    coordinates, who = normalised names whose icon it is (more than one when they share an avatar).
    [] when nothing is selected, no icon is saved yet for these friends, or the feature is off.
    """
    global _icon_geom
    if not FRIEND_ICON_READ_ENABLED:
        return []
    known = friend_icons.load_known(names)
    if not known:
        return []
    invalidate_frame()
    bar = selected_row_box()
    if not bar:
        return []
    frame = grab_frame()
    bar_picture = row_picture(bar)
    geom = friend_icons.icon_geometry(bar_picture) if bar_picture is not None else None
    geom = geom or _icon_geom
    if geom is None:
        return []
    _icon_geom = geom
    rows = []
    for offset, box, icon in friend_icons.visible_row_icons(frame, bar, geom, origin=GAME_REGION[:2]):
        who = [n for n, _ in friend_icons.candidates(icon, known)]
        if who:
            rows.append({"offset": offset, "box": box, "who": who})
    return rows


def icon_row_text_box(box):
    """(left, top, w, h) of the part of a row that holds its name and status: everything left of the icon."""
    left, top, w, h = box
    inset, _, side = _icon_geom
    right = left + w - inset - side - ICON_ROW_TEXT_GAP
    x0 = max(GAME_REGION[0], right - ICON_ROW_TEXT_WIDTH)
    return x0, top - 2, right - x0, h + 4


def read_icon_row(row):
    """
    Settle who a row with a matching icon is and what state they are in, by reading its text. (normalised name, state)
    or None. The name has to match one of the icon's candidates (so two friends with the same avatar are told apart);
    when the name can't be read but the status words can, a lone candidate is taken. A row whose readable name is
    somebody else's (the friend changed their icon to a look-alike) is not taken.
    """
    x, y, w, h = icon_row_text_box(row["box"])
    readings = read_region_text(x, y, w, h, as_list=True, accept=lambda s: parse_friend_row(s) is not None)
    parsed = [r for r in (parse_friend_row(t) for t in readings) if r]
    hits = [(who, state) for name, state in parsed for who in row["who"] if same_friend(name, who)]
    if hits:
        # one polarity can drop the status: a status read beats "no status" (same_server)
        return next((h for h in hits if h[1] != "same_server"), hits[0])
    if len(row["who"]) == 1:
        who = row["who"][0]
        if parsed and any(difflib.SequenceMatcher(None, n, who).ratio() >= ICON_NAME_PARTIAL for n, _ in parsed):
            return who, parsed[0][1]
        if not parsed:
            states = [s for s in (parse_row_status(t) for t in readings) if s]
            if states:
                return who, states[0]
    return None


def read_icon_states(names):
    """
    The Friends list is open: {name as given: (state, offset)} for the friends in `names` that are on screen, found
    by their saved icon. state = 'online' / 'visiting' / 'same_server' / 'other', offset = rows from the selected row
    (+ below, - above). Friends with no saved icon, or not on screen, are left out.
    """
    wanted = {norm_friend_name(n): n for n in names if norm_friend_name(n)}
    found = {}
    for row in friend_list_rows(list(wanted.values())):
        if all(w in found for w in row["who"]):
            continue
        got = read_icon_row(row)
        if got and got[0] not in found:
            found[got[0]] = (got[1], row["offset"])
        if len(found) == len(wanted):
            break
    if found:
        logger.info(f"Friends found by icon: { {wanted[k]: v for k, v in found.items()} }.")
        for k, (st, _) in found.items():
            friend_board.note(wanted[k], st)
    return {wanted[k]: v for k, v in found.items()}


def step_to_icon_row(name, offset):
    """The Friends list is open with the selection `offset` rows from the friend: Down / Up that many times, then
    check the selection really is them (name read, or their icon in the selected row). True once selected."""
    global friends_list_at_top
    key = norm_friend_name(name)
    for _ in range(abs(offset)):
        inputs.arrow("down" if offset > 0 else "up")
        time.sleep(0.25)
    friends_list_at_top = False
    time.sleep(FRIEND_ROW_STEP_WAIT)
    if any(same_friend(n, key) for n, _ in read_selected_friend_row()):
        return True
    return any(r["offset"] == 0 and key in r["who"] and len(r["who"]) == 1 for r in friend_list_rows([name]))


# --------------------------------------------------------------------------
# Friend icons (the Friends tab of the Control Panel shows each friend's latest icon next to the name)
# --------------------------------------------------------------------------
# The icon is the small square picture at the right end of a friend's row on the in-game Friends list. It is cut out
# of a screenshot of the row (selected / yellow or not), saved by friend_icons.py as friend_icons/<name>.png (next to
# fo76bot.log) and only replaced when a new look at the friend shows a significantly different picture.
# It never comes before joining anything: no work at all while the start-up checks (starred friend, team) are going,
# and the dedicated pass only runs from the map when a scan found NO event to join.
FRIEND_ICONS_ENABLED = True
FRIEND_ICON_RECHECK_SECONDS = 1800   # every tracked friend is looked at again this often (dedicated pass)
FRIEND_ICON_RETRY_SECONDS = 600      # ... or this often while a tracked friend still has no icon (not on the list?)
FRIEND_ICON_NOTE_GAP = 20            # seconds before the same friend's icon is cut out again by an ordinary list scan
last_friend_icon_pass = 0.0
_in_icon_pass = False
last_row_box = None                  # (left, top, w, h), screen coordinates, of the selected row bar last read
row_geometry = None                  # (left, w, h) of a list row: for rows that are not selected (no bar to measure)
_icon_noted = {}                     # normalised friend name -> when their icon was last cut out
_icon_debug_done = set()


def tracked_friends():
    """[(name as typed in the Control Panel, normalised name)] of every friend in the Friends box."""
    return [(f["name"], norm_friend_name(f["name"])) for f in friends_config if norm_friend_name(f["name"])]


def friend_icon_work_allowed():
    """False while the bot is starting up (title screen join, starred friend check, team creation): joining first."""
    return bool(FRIEND_ICONS_ENABLED and not (title_join_pending or startup_star_pending or homelander_join_pending
                                              or team_check_pending))


def friend_icon_pass_due():
    if not friend_icon_work_allowed() or _in_icon_pass or not tracked_friends():
        return False
    missing = any(friend_icons.icon_path(n) is None for n, _ in tracked_friends())
    wait = FRIEND_ICON_RETRY_SECONDS if missing else FRIEND_ICON_RECHECK_SECONDS
    return time.time() - last_friend_icon_pass >= wait


def row_picture(box):
    """The part of the game screen inside box = (left, top, w, h) in screen coordinates, as an image."""
    frame = grab_frame()
    left, top, w, h = box
    x, y = left - GAME_REGION[0], top - GAME_REGION[1]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(frame.size[0], x + w), min(frame.size[1], y + h)
    if x1 - x0 < 20 or y1 - y0 < 8:
        return None
    return frame.crop((x0, y0, x1, y1))


def capture_friend_icon(name, box, selected=True):
    """Cut `name`'s icon out of their row (box = the row in screen coordinates) and keep it if it is new or has
    changed. Returns 'new' / 'updated' / 'same' / 'rejected'. Never raises: the icon is a nicety."""
    try:
        row = row_picture(box)
        if row is None:
            return "rejected"
        icon = friend_icons.extract_icon(row, use_learned=selected)
        key = norm_friend_name(name)
        if key not in _icon_debug_done:   # the first row cut per friend per run: see what was cropped, and from what
            _icon_debug_done.add(key)
            try:
                os.makedirs("debug", exist_ok=True)
                row.save(os.path.join("debug", f"friend_row_{key}.png"))
                if icon is not None:
                    icon.save(os.path.join("debug", f"friend_icon_{key}.png"))
            except Exception:
                pass
        result = friend_icons.update(name, icon)
        _icon_noted[key] = time.time()
        if result in ("new", "updated"):
            logger.info(f"Friend icon {result}: {name}.")
        return result
    except Exception as e:
        logger.debug(f"Friend icon for {name!r} skipped: {e}")
        return "rejected"


def note_friend_icons(rows, done):
    """`rows` = [(name, state)] just read from the SELECTED Friends row: cut out the icon of the tracked friend it
    is (once per friend per scan, and not again within FRIEND_ICON_NOTE_GAP seconds)."""
    global row_geometry
    if not (_in_icon_pass or friend_icon_work_allowed()) or last_row_box is None:
        return
    left, top, w, h = last_row_box
    row_geometry = (left, w, h)
    for name, key in tracked_friends():
        if key in done or time.time() - _icon_noted.get(key, 0.0) < FRIEND_ICON_NOTE_GAP:
            continue
        if any(same_friend(n, key) for n, _ in rows):
            done.add(key)
            capture_friend_icon(name, last_row_box, selected=True)


def capture_visible_friend_icons():
    """Friends whose name pictures (icons/friends/...) are on screen right now: their row is cut out whether it is
    selected or not (rows are all the same size, measured from a selected one). Returns how many were cut."""
    if row_geometry is None:
        return 0
    left, w, h = row_geometry
    cut = 0
    invalidate_frame()
    for name, key in tracked_friends():
        pools = friend_image_pools(name)
        icons = pools["online"] + pools["visiting"] + pools["same_server"]
        positions = find_any(icons) if icons else []
        if not positions:
            continue
        y = positions[0][1]
        capture_friend_icon(name, (left, int(y - h // 2), w, h), selected=False)
        cut += 1
    return cut


def friend_icon_pass():
    """
    Idle work, called from the map when a scan found no event: open the Friends list, go down it once and cut out
    the icon of every tracked friend that is on it, then close it. Runs every FRIEND_ICON_RECHECK_SECONDS.
    """
    global last_friend_icon_pass, _in_icon_pass
    last_friend_icon_pass = time.time()
    _in_icon_pass = True
    try:
        names = [n for n, _ in tracked_friends()]
        logger.info(f"Friend icons: looking at the Friends list for {names}.")
        if not open_friends_tab():
            close_friends_menu()
            return False
        scan_friend_rows([k for _, k in tracked_friends()])   # note_friend_icons() cuts each one as the scan passes it
        try:
            capture_visible_friend_icons()   # the friends on screen that are not the selected row
        except Exception as e:
            logger.debug(f"Friend icons: visible rows skipped: {e}")
        close_friends_menu()
        return True
    finally:
        _in_icon_pass = False


def select_friend_row(index, name):
    """Put the selection on the starred friend found `index` Downs from the top. True once it is selected."""
    global friends_list_at_top
    norm = norm_friend_name(name)
    reset_friends_selection()
    for _ in range(index):
        inputs.arrow("down")
        time.sleep(0.25)
    friends_list_at_top = index == 0
    time.sleep(FRIEND_ROW_STEP_WAIT)
    if any(same_friend(n, norm) for n, _ in read_selected_friend_row()):
        return True
    logger.info(f"{name} is not at list position {index} any more. Looking for them again.")
    forget_friend_list()
    hit = find_and_select_friend(norm)          # leaves them selected
    return bool(hit and hit[0] == "online")


def friend_image_pools(name):
    """
    Image pools for a friend, shaped like +Homelander's: {"online", "selected", "visiting", "same_server"}.
    +Homelander = his built-in images plus any added in the UI. Others = pictures added in the UI (icons/friends).
    """
    f = {s: friend_images.slot_files(name, s) for s in friend_images.SLOT_KEYS}
    pools = {"online": f["online"] + f["online_selected"], "selected": list(f["online_selected"]),
             "visiting": list(f["visiting"]), "same_server": f["in_server"] + f["in_server_selected"]}
    if is_homelander_name(name):
        pools = {"online": HOMELANDER_ONLINE + pools["online"], "selected": HOMELANDER_SELECTED + pools["selected"],
                 "visiting": HOMELANDER_VISITING + pools["visiting"],
                 "same_server": HOMELANDER_SAME_SERVER + pools["same_server"]}
    return pools


def pools_complete(pools):
    """True if every state can be seen by image (otherwise a miss is double-checked by reading the list)."""
    return all(pools[k] for k in ("online", "visiting", "same_server"))


def read_image_states(named_pools):
    """
    {name: state} for friends checked by image. Up to 3 looks, 1s apart, until all are found or one is in our server.
    Order matters: the plain name image also scores ~0.88 inside the "(Online)" row, so Online / Visiting go first.
    """
    states = {}
    for attempt in range(3):
        for name, pools in named_pools.items():
            if name in states:
                continue
            if pools["online"] and find_any(pools["online"]):
                states[name] = "online"
            elif pools["visiting"] and find_any(pools["visiting"]):
                states[name] = "visiting"
            elif pools["same_server"] and find_any(pools["same_server"]):
                states[name] = "same_server"
        if len(states) == len(named_pools) or "same_server" in states.values():
            break
        if attempt < 2:
            time.sleep(1)
    return states


def read_homelander_image_state():
    """+Homelander by his images: 'online' (in another server), 'visiting' (private), 'same_server', or None."""
    return read_image_states({"+Homelander": friend_image_pools("+Homelander")}).get("+Homelander")


def read_homelander_state():
    """
    State of the starred friends, combined: 'same_server' if ANY starred friend is in our server, else 'online' for
    the first starred friend (list order) online in another server, else 'visiting', else None.
    The friend it is about is left in star_target. With only +Homelander starred this is exactly the image check.
    """
    global star_target
    star_target = None
    stars = starred_names()
    states = {}
    post_rabbit(finding=True)          # Control Panel: "Finding"
    # By image: +Homelander, and anyone with pictures added in the UI
    by_image = {n: friend_image_pools(n) for n in stars}
    by_image = {n: p for n, p in by_image.items() if p["online"] or p["visiting"] or p["same_server"]}
    for n, st in read_image_states(by_image).items():
        states[n] = (st, "image", None)
    # By icon: the starred friends the pictures did not find (a name picture that no longer matches how the list looks).
    # The icon sits at the same spot of every row, so they are found without walking the list.
    unseen = [n for n in stars if n not in states]
    if unseen and not any(s[0] == "same_server" for s in states.values()):
        for n, (st, offset) in read_icon_states(unseen).items():
            states[n] = (st, "icon", offset)
    # By reading the list: no pictures, or pictures that can't show the state they're in
    custom = [n for n in stars if n not in states and (n not in by_image or not pools_complete(by_image[n]))]
    if custom and not any(s[0] == "same_server" for s in states.values()):
        found = friend_list_states([norm_friend_name(n) for n in custom])
        for n in custom:
            hit = found.get(norm_friend_name(n))
            if hit and hit[0] in ("online", "visiting", "same_server"):
                states[n] = (hit[0], "ocr", hit[1])
        logger.info(f"Starred friends read from the list: "
                    f"{ {n: states[n][0] for n in custom if n in states} or 'none found'}.")
    for n, st in states.items():          # the Friends tab shows what was read of each starred friend
        if st[0] in friend_status.STATES:
            friend_board.note(n, st[0])
    for wanted in ("same_server", "online", "visiting"):
        for n in stars:   # list order = join order
            if n in states and states[n][0] == wanted:
                star_target = {"name": n, "kind": states[n][1], "index": states[n][2],
                               "pools": by_image.get(n) or friend_image_pools(n)}
                if not is_homelander_name(n) or len(stars) > 1:
                    logger.info(f"Starred friend {n} is {wanted}.")
                if wanted == "same_server":
                    mark_star_confirmed(n)
                note_star_state(wanted)
                post_rabbit(wanted)
                return wanted
    for n in stars:                       # every starred friend was looked for and none was found: offline
        if n not in states:
            friend_board.note(n, None)
    note_star_state(None)
    post_rabbit(None)
    return None


def homelander_status():
    """Open the social menu, read +Homelander's state, close the menu. None if unknown / not found."""
    if not open_friends_tab():
        close_friends_menu()
        return None
    state = read_homelander_state()
    close_friends_menu()
    return state


def note_new_server():
    global server_since, tier4_since, tier4_check_suppressed, seasonal_active, head_hunt_open, star_confirmed
    server_since = time.time()
    forget_no_event()                      # a new world: events first again, whatever the last map said
    star_confirmed = not starred_names()   # a new world: the starred friend has to be seen in it again
    if rabbit_last["state"] == "same_server":
        post_rabbit("unknown")             # he was in the world we just left
    forget_too_close("new server")
    seasonal_active = None         # a seasonal / head hunt event belongs to one server
    head_hunt_open = False
    tier4_since = None             # a new server starts a fresh tier-4 run
    tier4_check_suppressed = False


def note_event_activity():
    global last_event_activity, in_game_confirmed
    last_event_activity = time.time()
    in_game_confirmed = True  # inside / joining an event: definitely in the game world


def norm_friend_name(text):
    """lowercase letters/digits only ('+Tex_Ranger99' -> 'texranger99')."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def same_friend(a, b):
    """Fuzzy name match, tolerant of OCR slips. Unreadable (empty) names never match."""
    if not a or not b:
        return False
    if a == b:
        return True
    if len(a) >= 8 and len(b) >= 8 and (a in b or b in a):  # long distinctive names with stray edge characters
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= FRIEND_NAME_MATCH


def friend_in(names, name):
    return any(same_friend(n, name) for n in names)


def friend_row_name(pos, half_width):
    """Name on the friend row whose '(Online)' label is centred at pos (the name sits to its left)."""
    x, y = pos
    right = x - half_width - 4
    readings = read_region_text(right - FRIEND_NAME_WIDTH, y - 14, FRIEND_NAME_WIDTH, 28, as_list=True)
    names = [norm_friend_name(r) for r in readings]
    best = max(names, key=len) if names else ""
    return best if len(best) >= FRIEND_NAME_MIN_LEN else ""


def read_online_friend_names():
    """Names of every visible friend row that shows '(Online)' (online in another world)."""
    names = []
    for icon, half in ((ONLINE_UNSELECTED_ICON, ONLINE_UNSELECTED_HALF_WIDTH),
                       (ONLINE_SELECTED_ICON, ONLINE_SELECTED_HALF_WIDTH)):
        for pos in find_icon_positions(icon):
            n = friend_row_name(pos, half)
            if n:
                names.append(n)
                note_friend_reading(n, "online")
    return names


def wipe_friend_memory(reason):
    had = bool(friend_memory["joined"] or friend_memory["seen"])
    friend_memory["joined"].clear()
    friend_memory["seen"].clear()
    if had:
        logger.info(f"Friend join memory wiped ({reason}).")


def friend_hop_allowed():
    """The first hop of a session goes straight away. After that, only once this server has been event-less long enough."""
    if not friend_memory["joined"]:
        return True
    idle = time.time() - max(server_since, last_event_activity)
    if idle >= FRIEND_HOP_AFTER_SECONDS:
        return True
    logger.info(f"+Homelander still not online, but only {idle:.0f}s without events here "
                f"(hops after {FRIEND_HOP_AFTER_SECONDS}s). Staying.")
    return False


def join_selected_friend(name):
    """The selected row is an online friend in another world: Enter, Up x5, Enter x2, then the loading check."""
    logger.info(f"Joining friend {name!r}: Enter, Up x5, Enter x2.")
    loading_ctx.note_intent(None, None, "friend")
    inputs.press("enter", 0.1)
    time.sleep(1)
    for _ in range(5):
        inputs.arrow("up")
        time.sleep(0.25)
    time.sleep(0.3)
    inputs.press("enter", 0.1)
    time.sleep(0.5)
    inputs.press("enter", 0.1)
    time.sleep(1)
    if wait_after_join():
        friend_memory["joined"].append(name)
        note_new_server()
        logger.info(f"Joined {name!r}'s world. Joined so far this session: {friend_memory['joined']}")
        return True
    logger.warning("No loading screen after joining the friend. Not counting it as joined.")
    close_friends_menu()
    return True


def friend_world_hop():
    """
    +Homelander is not online (offline or private) and the social menu is open on the Friends tab.
    Read the whole Friends list (page by page), pick an online friend we have NOT joined this session (hearted ones
    first), go straight to their row and join them.
    """
    if not friend_hop_allowed():
        close_friends_menu()
        return True

    logger.info("+Homelander is not online. Friend world join protocol.")
    # The whole list in one read (page by page), then straight to the friend picked: hearted friends first.
    rows = scan_friend_list()
    online = [(i, n) for i, n, st in rows if st == "online"]
    for _, n in online:
        if not friend_in(friend_memory["seen"], n):
            friend_memory["seen"].append(n)
    logger.info(f"Friends online in other worlds: {[n for _, n in online]}. "
                f"Already joined this session: {friend_memory['joined']}.")
    hearts = hearted_norms()   # hearted friends are joined before anyone else; nobody hearted = old behaviour
    fresh = [(i, n) for i, n in online if not friend_in(friend_memory["joined"], n)]
    pick = next(((i, n) for i, n in fresh if not hearts or friend_in(hearts, n)), None)
    if pick is None and fresh:
        pick = fresh[0]
        logger.info(f"No hearted friend online. Joining {pick[1]!r} instead.")
    if pick is not None:
        idx, name = pick
        if select_friend_row(idx, name):
            return join_selected_friend(name)
        logger.info(f"Could not put the selection on {name!r}. Not joining anyone this time.")
        close_friends_menu()
        return True

    logger.info("No online friend left to join (nobody online, or all already joined this session).")
    close_friends_menu()
    return True


def confirm_homelander_join(head_hunt_seen=False):
    """After joining +Homelander and the loading screen clears: a Head Hunt, or him showing in our server, confirms it."""
    global homelander_join_pending
    homelander_join_pending = False
    post_rabbit()
    if head_hunt_seen:
        wipe_friend_memory("Head Hunt seen after joining +Homelander")
        return True
    if checked_wait(5, "Homelander join settle", waiting_for_load=False) == "handled":  # let the world settle (checked halfway)
        homelander_join_pending = True   # something needed handling first: confirm on the next loop
        post_rabbit()
        return True
    state = homelander_status()
    if state == "same_server":
        wipe_friend_memory("+Homelander confirmed in our server")
    else:
        logger.info(f"+Homelander is {state or 'not found'} after the join, keeping the friend memory.")
    return True


def friend_join(stop_if_missing=True, hop_if_missing=False):
    """Ctrl+Tab -> Friends tab -> find +Homelander -> select -> Enter, wait 1s, Enter."""
    global last_friend_check, fast_travel_friend_checked
    last_friend_check = time.time()
    fast_travel_friend_checked = True  # we ARE the fast travel now; don't re-check mid-travel
    logger.info("Checking friends list for +Homelander.")

    if not open_friends_tab():
        close_friends_menu()
        return True
    return join_homelander_from_open_menu(read_homelander_state(), stop_if_missing, hop_if_missing)


def join_homelander_from_open_menu(state, stop_if_missing=True, hop_if_missing=False):
    """The social menu is open on the Friends tab and +Homelander's state is known: act on it."""
    global last_friend_check, fast_travel_friend_checked, homelander_join_pending, last_homelander_state
    global homelander_private
    last_friend_check = time.time()
    fast_travel_friend_checked = True
    last_homelander_state = state
    homelander_private = (state == "visiting")  # private: watched after every map opening / loading screen

    # Private / offline and the Auto Scrap Bot is about to run: no friend world hop, no stop. Scrap while he's away.
    if state not in ("online", "same_server") and auto_scrap["pending"] and not auto_scrap["active"]:
        logger.info(f"{', '.join(starred_names())} is {auto_scrap['pending']}: the Scrap Bot runs next "
                    "(instead of a friend world hop).")
        close_friends_menu()
        return True

    # Offline: join a friend's world instead. (Private is NOT offline: he is probably resetting his bot.)
    if state is None and hop_if_missing:
        return friend_world_hop()

    if state is None:
        if stop_if_missing:
            stop_bot(f"{', '.join(starred_names()) or 'No starred friend'} is Offline "
                     "(not found Online or Visiting on the Friends list). Bot stopped.")
        logger.info("+Homelander not found (private / offline). Running as normal.")
        close_friends_menu()
        return True

    if state == "same_server":
        logger.info("+Homelander is already in our server. No stop, no server hop. Resuming normal loop.")
        wipe_friend_memory("+Homelander is in our server")
        close_friends_menu()
        return True

    if state == "visiting":
        logger.info("+Homelander is in a private world (probably resetting his bot). Normal operations; "
                    "he is looked for again after every map opening and loading screen.")
        close_friends_menu()
        return True

    select_and_join_star()
    return True


def select_and_join_star():
    """
    Social menu open on the Friends tab, the starred friend (star_target) online: select his row, Enter, wait 1s,
    Enter. True if a loading screen / limbo follows (then homelander_join_pending, new server). False otherwise
    (the menu is closed).
    """
    global homelander_join_pending
    target = star_target or {"name": "+Homelander", "kind": "image", "index": None,
                             "pools": friend_image_pools("+Homelander")}
    if target["kind"] == "image" and not target["pools"]["selected"]:
        # found by picture, but there's no "selected" picture to stop on: find the row by reading the list
        norm = norm_friend_name(target["name"])
        hit = friend_list_states([norm]).get(norm)
        target = dict(target, kind="ocr", index=hit[1] if hit else 0)
    if target["kind"] == "icon":
        # Found by icon: `index` is how many rows below (+) / above (-) the selected row they are. Step straight there.
        if step_to_icon_row(target["name"], target["index"] or 0):
            selected = True
        else:   # the list moved: find the row by reading the list instead
            logger.info(f"{target['name']} is not {target['index']} rows from the selection any more. Looking for them again.")
            norm = norm_friend_name(target["name"])
            forget_friend_list()
            hit = friend_list_states([norm]).get(norm)
            target = dict(target, kind="ocr", index=hit[1] if hit else 0)
    if target["kind"] == "icon":
        pass
    elif target["kind"] == "ocr":
        # Starred friend read by OCR: go back to the row the scan found them on
        selected = select_friend_row(target["index"], target["name"])
        if not selected:
            logger.warning(f"Could not select starred friend {target['name']}.")
            close_friends_menu()
            return False
    else:
        if not friends_list_at_top and not find_any(target["pools"]["selected"]):
            reset_friends_selection()   # not selected yet: from the top of the list, Down until he is
        # Online: move the selection down until he is selected
        selected = False
        for i in range(MAX_FRIEND_DOWN_PRESSES):
            if find_any(target["pools"]["selected"]):
                selected = True
                break
            inputs.arrow("down")
            time.sleep(0.4)
        if not selected:
            logger.warning(f"{target['name']} never became selected after {MAX_FRIEND_DOWN_PRESSES} Down presses.")
            close_friends_menu()
            return False

    logger.info(f"{target['name']} selected. Enter, wait 1s, Enter.")
    loading_ctx.note_intent(None, None, "friend")
    inputs.press("enter", 0.1)
    time.sleep(1)
    inputs.press("enter", 0.1)
    time.sleep(1)

    # success = loading or limbo
    if wait_after_join():
        logger.info("Joined +Homelander (loading / limbo detected).")
        homelander_join_pending = True  # confirmed later: Head Hunt seen, or him showing in our server
        post_rabbit()
        note_new_server()
        return True

    logger.warning("No loading or limbo after joining +Homelander.")
    close_friends_menu()
    return False


def respawn_signals(words):
    """(give_up, respawn, select_location, dying) from the screen text."""
    norm = norm_text(" ".join(words))
    tokens = norm.split()
    respawn = any("respawn" in tok for tok in tokens)
    give_up = "give up" in norm
    select_loc = "select respawn location" in norm or (
        respawn and "select" in tokens and "location" in tokens)
    dying = "critically" in tokens or "injured" in tokens
    return give_up, respawn, select_loc, dying


def is_respawn_state(words):
    return any(respawn_signals(words))


def is_select_respawn_location(words):
    return respawn_signals(words)[2]


def reset_respawn_state():
    global respawn_active, dying_only_loops
    respawn_active = False
    dying_only_loops = 0


def respawn_pick_top_friend(on_friends_tab=False):
    """
    Social menu is open: make sure we are on Friends, then
    Right, Left (resets the selection to the top of the list), Enter, Up x5, Enter.
    """
    if not on_friends_tab:
        tab = find_friend_tab()
        if not tab:
            logger.warning("Respawn: social menu not actually open.")
            return True
        if not go_to_friends_tab():
            logger.warning("Respawn: could not get onto the Friends tab. Will try again.")
            return True
    logger.info("Respawn: on the Friends tab. Right, Left, Enter, Up x5, Enter.")
    loading_ctx.note_intent(None, None, "respawn")
    inputs.arrow("right")
    time.sleep(0.5)
    inputs.arrow("left")
    time.sleep(0.5)
    inputs.press("enter", 0.1)
    time.sleep(1)
    for _ in range(5):
        inputs.arrow("up")
        time.sleep(0.25)
    inputs.press("enter", 0.1)
    time.sleep(1)
    reset_respawn_state()
    wait_after_join()
    return True


def respawn_step(words):
    """
    One stage of the friend respawn, chosen by what is on screen:
      social menu open               -> go to Friends, pick the top friend
      'Select Respawn Location'      -> open the social menu (Ctrl+Tab), then pick the top friend
      'Give up'                      -> Tab
      'Respawn' (without Give up)    -> Space
      only 'Critically Injured'      -> wait for a prompt; after 3 loops without one, Tab
    """
    global respawn_active, dying_only_loops
    respawn_active = True
    give_up, respawn, select_loc, dying = respawn_signals(words)

    if find_friend_tab():
        return respawn_pick_top_friend()

    if select_loc:
        dying_only_loops = 0
        logger.info("Select Respawn Location is open. Opening the social menu (Ctrl+Tab).")
        if not open_friends_tab(reset=False):   # respawn_pick_top_friend does its own Right, Left
            logger.warning("Social menu did not open from the respawn map, will retry next loop.")
            return True
        return respawn_pick_top_friend(on_friends_tab=True)

    if give_up:
        dying_only_loops = 0
        logger.info("'Give up' on screen. Pressing Tab.")
        inputs.press("tab", 0.1)
        time.sleep(1.5)
        return True

    if respawn:
        dying_only_loops = 0
        logger.info("'Respawn' on screen (no Give up). Pressing Space.")
        loading_ctx.note_intent(None, None, "respawn")
        inputs.press("space", 0.1)
        time.sleep(3)
        return True

    dying_only_loops += 1
    if dying_only_loops >= 3:
        dying_only_loops = 0
        logger.info("Critically Injured but no prompt readable. Pressing Tab.")
        inputs.press("tab", 0.1)
        time.sleep(1.5)
    else:
        logger.info("Critically Injured, waiting for the Give up / Respawn prompt.")
        time.sleep(2)
    return True


def completion_kind(tok):
    """
    'strong' = completed, including OCR slips ('compieted', 'completd'); 'weak' = a bare 'complete'; else None.
    A bare 'complete' is everywhere in the tracked challenge text ("Complete 3 Daily Ops"), so it never counts alone.
    """
    if len(tok) < 6 or tok.startswith(("completel", "completi", "complex", "compliment")):
        return None
    if tok == "complete":
        return "weak"
    if difflib.SequenceMatcher(None, tok, "completed").ratio() >= 0.82:
        return "strong"
    return None


def is_completed(words):
    """'Completed' on screen (event / head hunt finished), tolerant of OCR slips. Words are already lowercase."""
    if any("completed" in w for w in words):
        return True
    return any(completion_kind(tok) == "strong" for tok in norm_text(" ".join(words)).split())


def head_hunt_completed(words):
    """
    The "Event Completed: Head Hunt" banner, even when OCR only gets some of it. One of the banner words
    (completed / complete / event) together with a Head Hunt word (head / hunt):
        completed + head/hunt                 -> yes
        complete  + event + head/hunt         -> yes ('d' lost)
        event + head/hunt, no 'bounty' or 'hunting' on screen -> yes (verb not read; the live tracker text is gone)
    Not a banner: the live tracker ("Bounty Hunting: Head Hunt"), a challenge ("Complete 1 Head Hunt", no event word)
    or anything that says failed.
    """
    toks = norm_text(" ".join(strip_team_labels(words))).split()   # "HUNTING TEAM" is not the Head Hunt tracker
    if not any(tok in ("head", "hunt") for tok in toks):
        return False
    if any("fail" in tok for tok in toks):
        return False
    kinds = {completion_kind(tok) for tok in toks}
    event = "event" in toks
    tracker = any(tok in ("bounty", "hunting") for tok in toks)
    if "strong" in kinds:
        return True
    if "weak" in kinds and event:
        return True
    return HEAD_HUNT_BANNER_LOOSE and event and not tracker


def log_completion_near_miss(words):
    """While waiting in a Head Hunt: say so (at most every 30s) if completion-like words are on screen but did not match."""
    global _last_near_miss_log
    toks = norm_text(" ".join(words)).split()
    near = [tok for tok in toks if completion_kind(tok)]
    if near and time.time() - _last_near_miss_log > 30:
        _last_near_miss_log = time.time()
        logger.warning(f"Head Hunt wait: completion-like words {near} on screen but not read as a finished Head Hunt. "
                       f"Words: {words}")


def celebrate(words=None, event=None):
    """
    Completed an event. A rule for this event (Control Panel: e.g. Mischief Night -> Werewolf) wins; else one of
    the 'Event completed' emotes, picked at random. Said through the learned wheel (emote()); nothing chosen = no emote.
    """
    text = " ".join(str(w) for w in (words or [])) + " " + str(event or "")
    rule = emote_rule_for(text)
    if rule and emote(rule["emotes"], f"Event completed ({rule['when']})"):
        return
    if emote_settings["completed"]:
        emote(emote_settings["completed"], "Event completed")
    elif not _wheel.get("no_completed_logged"):
        _wheel["no_completed_logged"] = True
        logger.info("Event completed: no 'Event completed' emote chosen (Control Panel > Emotes), so no emote.")


def _has_word(tokens, word, cutoff=0.8):
    """OCR-tolerant word match ('favor' also matches 'favar', 'fav0r')."""
    return any(t == word or SequenceMatcher(None, t, word).ratio() >= cutoff for t in tokens)


def party_favor_visible(words):
    """'Your Party Favor' on screen: the image matches, or OCR read the party and favor words."""
    if icon_exists(PARTY_FAVOR_ICON) and find_icon_positions(PARTY_FAVOR_ICON, confidence=PARTY_FAVOR_CONFIDENCE,
                                                            grayscale=True):
        return True
    toks = norm_text(" ".join(words)).split()
    return _has_word(toks, "party") and (_has_word(toks, "favor") or _has_word(toks, "favour"))


def party_favor_step(words):
    """
    'Your Party Favor' seen: heart emote (G, mouse wheel UP 1, left click). The text lingers, so it fires once per sighting:
    it is only armed again after the text has been gone for PARTY_FAVOR_REARM seconds.
    Returns True if the emote was played (the caller then returns, and the next loop carries on as normal).
    """
    global party_favor_last_seen
    now = time.time()
    gap = now - party_favor_last_seen
    party_favor_last_seen = now           # every sighting counts, so a text that stays up never re-triggers
    if gap < PARTY_FAVOR_REARM:
        return False
    emote(emote_settings["party_favor"], "'Your Party Favor' on screen")
    return True


# --------------------------------------------------------------------------
# Emote wheel: learned emotes (src/emote_wheel.py), picked per trigger. Not learned yet (or changed): emote() learns
# it first. No blind fixed scroll counts any more.
# --------------------------------------------------------------------------
EMOTE_SCAN_REQUEST = "emote_scan_request.json"   # the Control Panel's "Scan emote wheel" button writes this
EMOTE_LEARN_GAP = 120          # an emote needing an unlearned wheel learns it, but not more often than this
EMOTE_SCAN_RETRY = 600          # a scan that failed is tried again (in downtime) this much later
EMOTE_DEFAULTS = {
    "completed": [],                                             # empty = no emote on a completed event
    "rules": [{"when": "mischief night", "emotes": ["werewolf"]}],
    "party_favor": ["love"],
    "greet": ["love", "robot"],                                  # heart, then robot (in this order)
}
emote_settings = {}             # filled from EMOTE_DEFAULTS just below, and from the Control Panel by main()
_wheel = {"map": None, "known": None, "last_try": 0.0}


def set_emote_settings(cfg):
    """Control Panel emote choices (missing keys keep the defaults)."""
    global emote_settings
    s = {k: (list(v) if k != "rules" else [dict(x) for x in v]) for k, v in EMOTE_DEFAULTS.items()}
    for k, v in (cfg or {}).items():
        if k == "rules" and isinstance(v, list):
            s["rules"] = [{"when": str(x.get("when", "")).strip(), "emotes": [str(e) for e in x.get("emotes", [])]}
                          for x in v if isinstance(x, dict) and str(x.get("when", "")).strip()]
        elif k in s and isinstance(v, list):
            s[k] = [str(e) for e in v]
    emote_settings = s


set_emote_settings(None)


def emote_rule_for(text):
    t = norm_text(text)
    for rule in emote_settings["rules"]:
        if rule.get("emotes") and norm_text(rule["when"]) in t:
            return rule
    return None


def friend_emotes(key):
    """A greeted friend's own emotes (Friends tab), by normalised name."""
    for f in friends_config:
        if same_friend(norm_friend_name(f["name"]), key):
            return list(f.get("emotes") or [])
    return []


def wheel_map():
    if _wheel["map"] is None:
        _wheel["map"] = ew.WheelMap.load(".")
    return _wheel["map"]


def park_mouse_top_left():
    """Emote wheel open: cursor to the game window's top-left corner, so it hovers over no emote (a hovered emote
    steals the selection). The cursor is kept inside the window; relative pushes move the game's own cursor too."""
    try:
        with gamewin.cursor_in_game():
            gamewin.set_cursor_client(6, 6)
            for _ in range(8):
                inputs.move_mouse(-80, -80)
                time.sleep(0.02)
    except Exception as e:
        logger.warning(f"Could not park the mouse: {e}")


def park_mouse_for_social_menu():
    """Social menu just opened: cursor to the top-left corner of the game window, so it can't sit on a friend's row
    (a hovered row takes the selection and can hide the friend's name / icon the bot reads). Never raises."""
    try:
        park_mouse_top_left()
    except Exception as e:
        logger.warning(f"Could not move the mouse out of the social menu's way: {e}")


class _WheelIO:
    """emote_wheel.Driver's way to the game."""
    @staticmethod
    def key(name, hold=0.08):
        inputs.press(name, hold)

    @staticmethod
    def scroll(clicks):
        inputs.scroll(clicks)

    @staticmethod
    def click():
        with gamewin.cursor_in_game():
            inputs.left_click()

    park = staticmethod(park_mouse_top_left)

    @staticmethod
    def frame():
        invalidate_frame()
        return sv.to_frame(grab_frame())

    sleep = staticmethod(time.sleep)
    log = staticmethod(logger.info)


def wheel_driver():
    if _wheel["known"] is None:
        _wheel["known"] = ew.known_signatures(resource_path)
    return ew.Driver(_WheelIO(), wheel_map(), known=_wheel["known"])


def emote_scan_requested():
    return os.path.exists(EMOTE_SCAN_REQUEST)


def emote_scan_due():
    """Asked for in the Control Panel, or never learned / the wheel changed (then tried in downtime)."""
    if emote_scan_requested():
        return True
    if title_join_pending or startup_star_pending or homelander_join_pending or team_check_pending:
        return False              # starting up (joining the starred friend, making the team) comes first
    m = wheel_map()
    if m.known() and not m.stale:
        return False
    return time.time() - _wheel["last_try"] >= EMOTE_SCAN_RETRY or not _wheel["last_try"]


def emote_scan():
    """Learn the emote wheel now (normal game view). Never raises."""
    _wheel["last_try"] = time.time()
    try:
        os.remove(EMOTE_SCAN_REQUEST)
    except OSError:
        pass
    logger.info("Learning the emote wheel: which emotes you own, and where (scrolls round it once).")
    settle_to_world("the emote scan")      # started on a loading screen / a menu? get to the game view first
    d = wheel_driver()
    try:
        with gamewin.hold_focus():
            try:
                _wheel["map"] = d.scan()
            except ew.WheelError as e:
                if "didn't open" not in str(e):
                    raise
                logger.info("The emote wheel didn't open: looking at what is on screen, then once more.")
                settle_to_world("the emote scan")
                _wheel["map"] = d.scan()
    except ew.WheelError as e:
        logger.warning(f"Emote wheel scan stopped: {e}. Tried again later.")
        d.close()
    except Exception:
        logger.exception("Emote wheel scan crashed:")
        d.close()
    return True


def emote(choices, why):
    """
    THE way the bot says an emote: through the learned emote wheel (emote_wheel.Driver: it reads where the wheel is,
    goes the short way to the emote, checks the centre icon IS that emote, then clicks). The wheel not learned yet,
    or changed since: it is learned first, right now. An emote that isn't on your wheel is not said (no guessing).
    True if it was said.
    """
    choices = [c for c in (choices or []) if c]
    if not choices:
        return False
    m = wheel_map()
    if (not m.known() or m.stale) and time.time() - _wheel["last_try"] >= EMOTE_LEARN_GAP:
        logger.info(f"{why}: the emote wheel isn't learned yet (or it changed). Learning it first.")
        emote_scan()
        m = wheel_map()
    if say_emote(choices, why):
        return True
    owned = [c for c in choices if c in m.emotes]
    if not owned:
        logger.info(f"{why}: {', '.join(choices)} {'is' if len(choices) == 1 else 'are'} not on your emote wheel. "
                    "No emote.")
    else:
        logger.info(f"{why}: the emote couldn't be said this time.")
    return False


def say_emote(choices, why):
    """
    Say one learned emote out of `choices` (picked at random). False when that isn't possible (no learned wheel,
    none of them owned, or the wheel didn't match). Use emote(), which learns the wheel first when needed.
    """
    m = wheel_map()
    avail = [c for c in (choices or []) if c in m.emotes]
    if not avail or m.stale:
        return False
    eid = random.choice(avail)
    logger.info(f"{why}: {m.name(eid)} emote.")
    try:
        with gamewin.hold_focus():
            d = wheel_driver()
            if d.play(eid, wait=EMOTE_WAIT):
                return True
            if getattr(d, "open_failed", False):       # the wheel didn't open: something is in the way
                logger.info("The emote wheel didn't open: looking at what is on screen, then once more.")
                if settle_to_world("an emote", timeout=120):
                    return wheel_driver().play(eid, wait=EMOTE_WAIT)
            return False
    except Exception:
        logger.exception("Emote failed:")
        return False


def greet_names():
    """{normalised name: display name} of everyone who gets greeted: GREET_ALWAYS + hearted + starred friends."""
    names = {}
    for n in GREET_ALWAYS + [f["name"] for f in friends_config if f.get("heart") or f.get("star")]:
        key = norm_friend_name(n)
        if len(key) >= FRIEND_NAME_MIN_LEN:
            names.setdefault(key, n)
    return names


def _greet_names_in(tokens, names):
    toks = [norm_friend_name(t) for t in tokens]
    return {key for key in names if any(same_friend(t, key) for t in toks if len(t) >= FRIEND_NAME_MIN_LEN)}


def _greet_keys_for(raw_names, names):
    """Greeted friends (normalised keys) among names read off the screen."""
    keys = set()
    for raw in raw_names:
        n = norm_friend_name(raw)
        if len(n) < FRIEND_NAME_MIN_LEN:
            continue
        keys |= {k for k in names if same_friend(n, k)}
    return keys


def read_team_hud(names):
    """
    One look at the HUD: the "<name> joined the team." notice and the names on the team panel.
    Returns (keys seen in a join notice, keys on the panel or None when the panel isn't on screen).
    """
    import numpy as np
    frame = np.asarray(grab_frame())
    noticed = _greet_keys_for(tv.read_join_notices(frame), names)
    origin = team_panel_origin(max_age=0)   # fresh: the panel comes and goes with the map / loading screens
    if origin is None:
        return noticed, None
    raw = tv.read_panel_names(frame, *origin)
    on_panel = _greet_keys_for(raw, names)
    try:                                    # the Friends tab: who is on our team right now
        for k, display in names.items():
            friend_board.team(display, k in on_panel or k in noticed)
    except Exception as e:
        logger.debug(f"friend status (team): {e}")
    return noticed, on_panel


def queue_greet(key, names, why):
    """A greeted friend just joined: greet them as soon as the screen allows (before any event logic)."""
    tg = team_greet
    now = time.time()
    tg["present"].setdefault(key, 0)
    if key in tg["pending"] or now - tg["greeted"].get(key, 0) < TEAM_GREET_COOLDOWN:
        return
    tg["pending"][key] = now
    if why == "already on the team":
        logger.info(f"{names.get(key, key)} is already in the party: greeting them anyway (heart + robot), "
                    "before anything else.")
    else:
        logger.info(f"{names.get(key, key)} joined the team ({why}). Greeting them before anything else.")


def greet_blocked(words):
    """Why an emote can't be played right now (None = it can): it needs the normal game view."""
    if words is not None:
        if loading_now(words):
            return "loading screen"
        if is_fast_travelling(words):
            return "fast travelling"
        if is_respawn_state(words):
            return "respawning"
    return None


def greet_pending(words=None):
    """Play the queued greets (heart, then robot). True if it emoted."""
    tg = team_greet
    if not tg["pending"]:
        return False
    now = time.time()
    for k in [k for k, t in tg["pending"].items() if now - t > TEAM_GREET_PENDING_MAX]:
        logger.info(f"Gave up greeting {k}: the game view never came back within {TEAM_GREET_PENDING_MAX}s.")
        del tg["pending"][k]
    if not tg["pending"]:
        return False
    why = greet_blocked(words)
    if why:
        logger.info(f"Greet waiting ({why}).")
        return False
    names = greet_names()
    due = list(tg["pending"])
    tg["pending"].clear()
    for k in due:
        tg["greeted"][k] = now
    # A friend with their own emotes (Friends tab) gets one of those; everyone else the heart, then the robot.
    # Every emote is said through the learned wheel (emote()): it knows where each one is and checks it before the
    # click. There is no blind "scroll N, click" any more.
    plain = []
    for k in due:
        own = friend_emotes(k)
        if own and emote(own, f"Greeting {names.get(k, k)} (their own emote)"):
            continue
        plain.append(k)
    if plain:
        who = ", ".join(names.get(k, k) for k in plain)
        for e in emote_settings["greet"]:
            emote([e], f"Greeting {who}")
    return True


def team_watch(words=None, force=False):
    """
    Runs early in every in-game loop, BEFORE the event logic: a greeted friend (hearted / starred in the UI)
    newly on the team -> heart emote, then robot emote. A join is seen two ways:
      - the "<name> joined the team." notice (its own region; white text the full-screen read misses)
      - the HUD team panel, read name by name: a name that wasn't on it last time
    Greeted friends already on the team the first time the panel is read are greeted too (heart, then robot: we
    love them, and we can't answer because it's a bot). The map hides the HUD, so while the map is
    open map_team_peek() closes it now and then to look (see handle_open_map / map_step).
    Returns True if it emoted (the caller then returns, and the next loop carries on as normal).
    """
    names = greet_names()
    if not names:
        return False
    tg = team_greet
    now = time.time()
    if force or now - tg["last_read"] >= TEAM_GREET_READ_SECONDS:
        tg["last_read"] = now
        noticed, on_panel = read_team_hud(names)
        if on_panel is not None:
            tg["panel_seen"] = now
            tg["peek_misses"] = 0
            if not tg["seeded"]:
                tg["seeded"] = True
                tg["present"] = {k: 0 for k in on_panel - noticed}
                for k in tg["present"]:   # already in the party: heart + robot anyway
                    queue_greet(k, names, "already on the team")
            else:
                for k in on_panel:
                    if k not in tg["present"]:
                        queue_greet(k, names, "new on the team panel")
                for k in list(tg["present"]):   # the panel is showing, so a missing name really is missing
                    if k not in on_panel:
                        tg["present"][k] += 1
                        if tg["present"][k] >= TEAM_GREET_ABSENT_READS:
                            del tg["present"][k]
                            logger.info(f"{names[k]} left the team.")
            for k in on_panel:
                tg["present"][k] = 0
        for k in noticed:   # a notice is a fresh join, even on the very first read
            queue_greet(k, names, "join notice")
        try:
            import numpy as np
            note_team_invites(np.asarray(grab_frame()))     # "<friend> would like you to join a team."
        except Exception as e:
            logger.debug(f"invite read: {e}")
    return greet_pending(words)


team_greet_step = team_watch   # old name


def map_team_peek():
    """
    The map is open, and the map hides the HUD team panel: a friend joining now would go unnoticed until the map
    closed (often a whole event later). If a greet is waiting, or the panel hasn't been seen for
    TEAM_MAP_PEEK_SECONDS, close the map, look, and greet. True if it closed the map (the next loop reopens it).
    """
    names = greet_names()
    tg = team_greet
    if not names or (team_check_pending and not tg["pending"]):   # nobody can join a team that doesn't exist yet
        return False
    now = time.time()
    gap = TEAM_MAP_PEEK_BACKOFF if tg["peek_misses"] >= 3 else TEAM_MAP_PEEK_SECONDS
    if not tg["pending"] and (now - tg["panel_seen"] < gap or now - tg["last_peek"] < gap):
        return False
    tg["last_peek"] = now
    logger.info("Map open: closing it for a moment to check the team panel for friends who joined"
                + (" (a greet is waiting)." if tg["pending"] else "."))
    close_map()
    time.sleep(0.4)   # let the HUD draw
    invalidate_frame()
    team_watch(force=True)
    if tg["panel_seen"] < now:
        tg["peek_misses"] += 1
        if tg["peek_misses"] == 3:
            logger.info(f"Team panel not found on 3 peeks in a row: peeking only every {TEAM_MAP_PEEK_BACKOFF}s.")
    return True


def completed_step(salute=True, words=None):
    """The event / head hunt is done: forget it and open the map for the next one."""
    global last_completed_handled, events_finished
    if time.time() - last_completed_handled < COMPLETED_COOLDOWN:
        logger.info("Completed banner still on screen, waiting for it to clear.")
        time.sleep(3)
        return True
    last_completed_handled = time.time()
    global pending_completion
    pending_completion = None      # this is it: not handled a second time
    # Session stats: which kind finished. The banner names the event; else what we were in.
    banner_kind = classify_event(" ".join(words))[0] if words else None
    kind = banner_kind if banner_kind is not None else (1 if head_hunt_open else joined_priority)
    if kind is not None:
        event_stats.record(kind, "completed" if salute else "failed", PRIORITY_LABELS.get(kind, ""))
    end_head_hunt("completed / failed")
    events_finished += 1
    if salute:  # before anything else
        celebrate(words, event=last_scan_name)
    clear_joined_priority()
    if not open_map_after_completion:
        logger.info("'Completed' on screen: event finished.")
        return True
    logger.info("'Completed' on screen: event finished. Opening the map for the next one.")
    if open_map():  # open_map already confirmed the map
        map_step()
    return True


def fast_travel_friend_check():
    """
    Once per fast travel: look at +Homelander.
      same server          -> stay, carry on as normal
      online (other server)-> cancel the fast travel and join him
      private / not found  -> carry on as normal
    Returns True if the travel was cancelled and a friend join was started.
    """
    global fast_travel_friend_checked
    fast_travel_friend_checked = True
    state = homelander_status()
    logger.info(f"Fast travelling. +Homelander is: {state or 'private / not found'}.")
    if state == "online":
        logger.info("+Homelander is online in another server. Cancelling fast travel and joining him.")
        if cancel_fast_travel():
            friend_join()
            return True
    return False


# --------------------------------------------------------------------------
# Friends' teams: join a public team a hearted friend is on, accept a friend's team invite
# --------------------------------------------------------------------------
# Off a team, or on one with no hearted / starred friend on it: the PUBLIC TEAMS page is looked through (the arrow
# keys move the selection card by card, scrolling the list; the members panel beside the selected card is read). A
# team with a friend on it and fewer than 4 people is joined (Enter on its card). "Unable to join team / Team is full" (the count can be stale): OK, once more, then
# the normal team process. A team invite from a friend ("<name> would like you to join a team.") is accepted from
# the Friends list (the friend's row, Enter, Accept team invite) unless we already have friends on our team.
# Either way, once on their team: heart, then robot.
FRIEND_TEAM_SEEK_SECONDS = 300   # look for a friend's public team at most this often (while no friend is on ours)
FRIEND_TEAM_JOIN_TRIES = 2       # "Team is Full" -> OK, try once more, then give up for this look
FRIEND_TEAM_MAX = 4
FRIEND_TEAM_JOIN_WAIT = 5.0      # seconds after the click for a box / the join to show
FRIEND_INVITE_MAX_AGE = 120      # an invite seen longer ago than this is not acted on any more
friend_team = {"last": 0.0, "invite": None, "dot_skip": {}}     # invite: {"name": .., "t": ..}


def team_friend_names():
    """{normalised name: display name} of hearted + starred friends (the ones whose teams the bot joins)."""
    out = {}
    for f in friends_config:
        if f.get("heart") or f.get("star"):
            k = norm_friend_name(f["name"])
            if len(k) >= FRIEND_NAME_MIN_LEN:
                out.setdefault(k, f["name"])
    return out


def friends_on_our_team():
    """Hearted / starred friends on the HUD team panel: a set of keys (empty: none, or no team at all)."""
    names = team_friend_names()
    if not names or not player_on_team():
        return set()
    _, on_panel = read_team_hud(names)
    return set(on_panel or ())


def friend_team_seek_due():
    return bool(team_friend_names()) and time.time() - friend_team["last"] >= FRIEND_TEAM_SEEK_SECONDS


def _menu_frame():
    invalidate_frame()
    return sv.to_frame(grab_frame())


TEAM_CARD_STEPS = 30          # arrow presses at most while walking the Public Teams cards (scrolling included)
TEAM_GRID_REGION = (955, 180, 315, 470)


def team_grid_signature(f):
    """A coarse picture of the card grid: changes when the selection moves or the list scrolls."""
    import numpy as np
    x, y, w, h = TEAM_GRID_REGION
    g = np.asarray(f)[y:y + h, x:x + w, :3].mean(axis=2)
    return g[::10, ::10].astype(np.int16)


def walk_team_cards():
    """
    Yield (row, col, frame) for every card on the Public Teams page, moving the selection with the arrow keys in a
    snake (left column: Right; right column: Down, then Left; left column again: Down, then Right ...), so Left is
    never pressed in the left column nor Right in the right one. Down on the bottom row scrolls the list; the walk
    ends when a Down changes nothing (the end of the list) or after TEAM_CARD_STEPS presses. The page is always 2
    columns and the selected card is read back after every press (row on screen, column), so the bot always knows
    where it is; if a press ever lands on another social menu tab, it goes straight back and stops.
    """
    import numpy as np
    f = _menu_frame()
    sel = tv.selected_team_card(f)
    if sel is None:
        inputs.arrow("down")              # the grid may not have the selection yet
        time.sleep(0.4)
        f = _menu_frame()
        sel = tv.selected_team_card(f)
        if sel is None:
            logger.info("Public Teams: no selected card to start from.")
            return
    yield sel[0], sel[1], f
    came = None                           # how we got onto the current card
    for _ in range(TEAM_CARD_STEPS):
        r, c = sel
        if c == 0:
            key = "down" if came == "left" else "right"
        else:
            key = "left" if came == "down" else "down"
        before = team_grid_signature(f)
        inputs.arrow(key)
        time.sleep(0.4)
        f = _menu_frame()
        new = tv.selected_team_card(f)
        if new is None and tv.social_tab_label(f) not in (None, "public"):
            # Left / Right past the edge of the 2 columns switches the social menu TAB: straight back, and stop
            back = {"left": "right", "right": "left"}.get(key)
            logger.warning(f"Public Teams: {key.capitalize()} left the Public Teams tab (on card {r},{c}). "
                           + (f"{back.capitalize()} to go back." if back else ""))
            if back:
                inputs.arrow(back)
                time.sleep(0.5)
            return
        changed = new is not None and (new != sel or np.abs(team_grid_signature(f) - before).mean() > 3)
        if not changed:
            if key in ("right", "left"):  # no card on that side: go down instead
                came = "left" if key == "right" else "right"
                continue
            return                        # Down did nothing: the end of the list
        came = key
        sel = new
        yield sel[0], sel[1], f


def join_team_click():
    """Enter on the selected card (it joins); answer what comes up. 'joined' / 'full'."""
    inputs.press("enter", 0.1)
    end = time.time() + FRIEND_TEAM_JOIN_WAIT
    while time.time() < end:
        time.sleep(0.5)
        f = _menu_frame()
        box = sv.popup_box(f)
        if box is None:
            continue
        text = norm_text(sv.ocr(f, box, psm=6, scale=2))
        if tv.team_full_text(text):
            logger.info(f"Team join refused ({text.strip()[:60]!r}): OK.")
            inputs.press("enter", 0.1)
            time.sleep(1.0)
            return "full"
        if dialog_step():          # "Leave your current team?" -> Yes (and other known boxes)
            continue
        if "join" in text and ("yes" in text.split() or "confirm" in text):
            logger.info("Join box: Enter.")
            inputs.press("enter", 0.1)
            time.sleep(1.0)
    return "joined"   # no refusal seen: the HUD decides once the menu is closed


def friend_team_seek(why):
    """
    Not on a team with friends: look through the Public Teams page for a team with a hearted / starred friend and
    fewer than 4 people, and join it. True if we ended up on a friend's team (then greeted).
    """
    friend_team["last"] = time.time()
    names = team_friend_names()
    if not names:
        return False
    if friends_on_our_team():
        return False
    logger.info(f"Looking for a public team with a friend on it ({why}).")
    if not open_public_teams_tab():
        close_friends_menu()
        return False
    seen, joined = set(), None
    for row, col, f in walk_team_cards():
        members = tv.read_team_members(f, row)
        if not members:
            continue
        sig = tuple(sorted(norm_friend_name(m) for m in members))
        if sig in seen:
            continue
        seen.add(sig)
        hits = [k for k in names if any(same_friend(norm_friend_name(m), k) for m in members)]
        logger.info(f"Public team card {len(seen)}: {len(members)} member(s) {members}"
                    + (f", friends: {[names[k] for k in hits]}" if hits else ""))
        if not hits or len(members) >= FRIEND_TEAM_MAX:
            continue
        for attempt in range(1, FRIEND_TEAM_JOIN_TRIES + 1):
            logger.info(f"Joining the team with {', '.join(names[k] for k in hits)} (try {attempt}): Enter.")
            if join_team_click() != "full":
                joined = hits
                break
        else:
            logger.info("The team stayed full. Carrying on with the normal team process.")
        break      # one friend's team tried: joined or not, that's this look done
    close_friends_menu()
    if not joined:
        if not seen:
            logger.info("No public team with members on it to look at.")
        return False
    return confirm_friend_team(joined, names, "joined their public team")


def confirm_friend_team(keys, names, why):
    """Menu closed after a join: are they on our HUD team panel now? Greet them (heart, then robot). Someone who
    isn't hearted / starred is only checked for (a team showing), not greeted."""
    time.sleep(1.5)
    if keys and not any(k in names for k in keys):
        ok = player_on_team()
        logger.info(f"{'On' if ok else 'No team showing after trying to join'} a team ({why}).")
        return ok
    on = friends_on_our_team()
    got = [k for k in keys if k in on] or list(on)
    if not got:
        logger.warning(f"Tried to join a friend's team ({why}), but no friend shows on our team panel.")
        return False
    logger.info(f"On a team with {', '.join(names.get(k, k) for k in got)} ({why}). Greeting them.")
    for k in got:
        team_greet["greeted"].pop(k, None)
        queue_greet(k, names, why)
        team_greet["present"][k] = 0
    greet_pending(read_screen_words())
    return True


def note_team_invites(frame):
    """'<name> would like you to join a team.': remember it (acted on by friend_invite_step). Anyone on the Friends
    list counts (the invite is accepted from their row there); hearted / starred friends are greeted after."""
    names = team_friend_names()
    for raw in tv.read_invites(frame):
        n = norm_friend_name(raw)
        if len(n) < FRIEND_NAME_MIN_LEN:
            continue
        key = next((k for k in names if same_friend(n, k)), n)
        if not (friend_team["invite"] and friend_team["invite"]["key"] == key):
            logger.info(f"Team invite from {names.get(key, raw)}.")
            friend_team["invite"] = {"key": key, "name": names.get(key, raw), "t": time.time()}


def friends_on_team_now():
    """Hearted / starred friends the HUD team panel showed at its last read (team_watch keeps this up to date): usable
    while a menu hides the HUD."""
    return set(team_greet["present"]) & set(team_friend_names())


def friend_invite_step(words=None):
    """Accept a friend's team invite (Friends list: their row, Enter, Accept team invite). True if it acted."""
    inv = friend_team["invite"]
    if not inv:
        return False
    if time.time() - inv["t"] > FRIEND_INVITE_MAX_AGE:
        friend_team["invite"] = None
        return False
    if greet_blocked(words):
        return False
    friend_team["invite"] = None
    names = team_friend_names()
    on = friends_on_our_team()
    if on:
        logger.info(f"Team invite from {inv['name']}: already on a team with {', '.join(names.get(k, k) for k in on)}. "
                    "Ignoring it.")
        return False
    logger.info(f"Accepting {inv['name']}'s team invite.")
    if not open_friends_tab():
        close_friends_menu()
        return True
    if time.time() - friend_team["dot_skip"].get(inv["key"], 0) < 15:   # the dot check on opening just took it
        close_friends_menu()
        confirm_friend_team([inv["key"]], names, "accepted their team invite")
        return True
    hit = find_and_select_friend(inv["key"])                 # leaves them selected
    if not hit:
        logger.warning(f"{inv['name']} is not on the Friends list. Not accepting the invite.")
        close_friends_menu()
        return True
    inputs.press("enter", 0.1)           # their menu: "Accept team invite" is the top choice
    time.sleep(1.0)
    bar = tv.menu_bar_text(_menu_frame())
    for _ in range(FRIEND_MENU_UP_PRESSES):
        if tv.is_accept_invite(bar):
            break
        inputs.arrow("up")
        time.sleep(0.3)
        bar = tv.menu_bar_text(_menu_frame())
    if not tv.is_accept_invite(bar):
        logger.info(f"No 'Accept team invite' in {inv['name']}'s menu (the invite ran out?), highlighted: {bar!r}.")
        inputs.press("esc", 0.1)
        time.sleep(0.8)
        close_friends_menu()
        return True
    logger.info(f"{inv['name']}'s menu: '{bar.strip()}' highlighted. Enter.")
    inputs.press("enter", 0.1)
    time.sleep(1.5)
    if sv.popup_box(_menu_frame()) is not None:
        dialog_step()                    # "Leave your current team?" -> Yes
    close_friends_menu()
    confirm_friend_team([inv["key"]], names, "accepted their team invite")
    return True


DOT_SKIP_SECONDS = 600         # a dotted row acted on (or skipped) is left alone this long


def select_visible_friend_row(k):
    """Move the Friends selection onto visible row k (Up / Down from the selected row). True once it is there."""
    for _ in range(3):
        s0 = tv.friend_selected_row(_menu_frame())
        if s0 is None:
            return False
        if s0 == k:
            return True
        key = "down" if k > s0 else "up"
        for _ in range(abs(k - s0)):
            inputs.arrow(key)
            time.sleep(0.25)
        time.sleep(FRIEND_ROW_STEP_WAIT)
    return tv.friend_selected_row(_menu_frame()) == k


def accept_from_row_menu(name):
    """The selected row's menu (Enter): find its 'Accept ...' choice and take it. Returns 'team' (a team invite),
    'friend' (a friend request), 'skipped' (a team invite while friends are on our team) or None (no accept)."""
    inputs.press("enter", 0.1)
    time.sleep(1.0)
    bar = tv.menu_bar_text(_menu_frame())
    for _ in range(FRIEND_MENU_UP_PRESSES):
        if "accept" in bar:
            break
        inputs.arrow("up")
        time.sleep(0.3)
        bar = tv.menu_bar_text(_menu_frame())
    if "accept" not in bar:
        logger.info(f"Dot by {name}, but nothing to accept in their menu (highlighted: {bar!r}).")
        inputs.press("esc", 0.1)
        time.sleep(0.8)
        return None
    kind = "team" if ("team" in bar or "invite" in bar) else "friend"
    if kind == "team":
        on = friends_on_team_now()
        if on:
            names = team_friend_names()
            logger.info(f"Team invite from {name}: already on a team with "
                        f"{', '.join(names.get(k, k) for k in on)}. Not accepting.")
            inputs.press("esc", 0.1)
            time.sleep(0.8)
            return "skipped"
    logger.info(f"{name}: '{bar.strip()}'. Enter.")
    inputs.press("enter", 0.1)
    time.sleep(1.5)
    if sv.popup_box(_menu_frame()) is not None:
        dialog_step()                    # "Leave your current team?" -> Yes
    return kind


def friends_dot_pass():
    """
    Friends tab open: a dot in front of a name is a team invite (a friend) or a friend request (anyone else). Both are
    accepted from the row's menu; a team invite only while no hearted / starred friend is on our team. One row per
    pass (accepting moves the list about); True if it acted (the caller resets the selection).
    """
    f = _menu_frame()
    for k, y, x, _ in tv.friend_row_dots(f):
        name = tv.friend_row_name(f, y, x) or f"row {k + 1}"
        nk = norm_friend_name(name) or f"row{k}"
        if time.time() - friend_team["dot_skip"].get(nk, 0) < DOT_SKIP_SECONDS:
            continue
        friend_team["dot_skip"][nk] = time.time()
        logger.info(f"Dot by {name} on the Friends list (row {k + 1}): a team invite or a friend request.")
        if not select_visible_friend_row(k):
            logger.info(f"Could not put the selection on {name}'s row.")
            return False
        kind = accept_from_row_menu(name)
        if kind == "team":
            names = team_friend_names()
            key = next((n for n in names if same_friend(nk, n)), None)
            logger.info(f"Accepted {name}'s team invite.")
            if key:
                team_greet["greeted"].pop(key, None)
                queue_greet(key, names, "accepted their team invite")
        elif kind == "friend":
            logger.info(f"Accepted {name}'s friend request.")
        return True
    return False


FRIEND_MENU_UP_PRESSES = 8                  # Up at most this often to find "Accept team invite" (the top choice)


# --------------------------------------------------------------------------
# Auto Scrap Bot (starred friend away)
# --------------------------------------------------------------------------
def star_state_label(state):
    return {"online": "online in another world", "same_server": "in our server", "visiting": "in a private world",
            None: "offline / not found"}.get(state, str(state))


def apply_resume_settings(st):
    """Resume after a pause: the Control Panel's settings as they are now (they could be changed while paused)."""
    changed = []
    if "friends" in st:
        set_friends(st["friends"])
        changed.append("friends")
    if "scrap" in st:
        set_auto_scrap_settings(st["scrap"])
        try:
            import scrapbot
            scrapbot.apply_live_settings(st["scrap"])      # an Auto Scrap run going on right now, too
        except Exception as e:
            logger.debug(f"live scrap settings: {e}")
        changed.append("Scrap Bot")
    if "emotes" in st:
        set_emote_settings(st["emotes"])
        changed.append("emotes")
    if "background" in st:
        gamewin.configure(st["background"])
        changed.append("Background Mode")
    try:
        import event_data
        event_data.load_priority()                         # the Event Priority pane saves its order straight away
        changed.append("Event Priority")
    except Exception as e:
        logger.debug(f"priority reload: {e}")
    logger.info(f"Resumed with the Control Panel's current settings ({', '.join(changed)}).")


def set_auto_scrap_settings(scrap):
    """{"tabs", "db_url", "skip_mods", "sort", "weight_limit"} from the Control Panel's Scrap Bot box. None / no tabs =
    no auto scrap."""
    tabs = [t for t in ((scrap or {}).get("tabs") or [])]
    auto_scrap["settings"] = dict(scrap, tabs=tabs) if (scrap and tabs) else None
    if AUTO_SCRAP_ENABLED and starred_names():
        if auto_scrap["settings"]:
            logger.info(f"Auto Scrap Bot on: scrapping {', '.join(t.upper() for t in tabs)} whenever "
                        f"{', '.join(starred_names())} is not online / in our server.")
        else:
            logger.info("Auto Scrap Bot off: no Scrap Bot tabs ticked in the Control Panel.")


def seed_auto_scrap_from_last_run():
    """A scrap run (manual or auto) finished a moment ago: don't walk back to the bench straight away."""
    try:
        import json
        with open(os.path.join(os.path.abspath("."), "scrap_status.json"), "r", encoding="utf-8") as f:
            st = json.load(f)
        updated = float(st.get("updated", 0))
        if st.get("state") == "done" and time.time() - updated < AUTO_SCRAP_REARM_SECONDS:
            auto_scrap.update(armed=False, finished=updated)
            logger.info(f"A Scrap Bot run finished {int((time.time() - updated) // 60)} min ago: the Auto Scrap Bot "
                        "waits until the starred friend is back (or an hour has passed) before scrapping again.")
    except Exception:
        pass


def note_star_state(state):
    """Every starred friend read lands here. Away (private / offline) -> the Auto Scrap Bot runs next."""
    if not AUTO_SCRAP_ENABLED or not starred_names() or auto_scrap["settings"] is None:
        return
    if state in ("online", "same_server"):
        if not auto_scrap["armed"] and not auto_scrap["active"]:
            logger.info("Starred friend is back: the Auto Scrap Bot will run again the next time he is away.")
        auto_scrap.update(armed=True, pending=None)
        return
    if auto_scrap["active"]:
        return   # the scrap run's own checks: it carries on by itself
    rearmed = time.time() - auto_scrap["finished"] >= AUTO_SCRAP_REARM_SECONDS
    if not (auto_scrap["armed"] or rearmed):
        return
    if auto_scrap["pending"] is None:
        logger.info(f"Starred friend is {star_state_label(state)}: starting the Scrap Bot as soon as possible.")
    auto_scrap["pending"] = star_state_label(state)


def auto_scrap_due():
    """A scrap run is waiting and nothing more important is going on (Head Hunt, seasonal event, a join under way)."""
    if not auto_scrap["pending"] or auto_scrap["active"] or auto_scrap["settings"] is None:
        return False
    busy = ("a Head Hunt" if head_hunt_in_progress() else "a seasonal event" if seasonal_active is not None
            else "a friend join" if homelander_join_pending else "the respawn screen" if respawn_active else None)
    if busy:
        if time.time() - auto_scrap["deferred_logged"] > 60:
            auto_scrap["deferred_logged"] = time.time()
            logger.info(f"Auto Scrap Bot waits: finishing {busy} first.")
        return False
    return True


def auto_scrap_event_listed(events=None, words=None):
    """The open map lists an event the event bot would join: its priority (0 seasonal ... 4 other), else None.
    Same reading map_step uses (scan_map, then an event icon with no readable name counts as an 'other' event)."""
    priority, _ = scan_map(words)
    if priority is None and (events or find_map_icons(EVENT_ICONS)):
        priority = 4
    return priority


def scrap_event_check(where):
    """
    The Scrap Bot's look at the event list (the scrap menu is closed first): True when an event is running. The map
    is then LEFT OPEN so the event bot joins it from there; no event -> the map is closed again and False.
    """
    logger.info(f"Scrap Bot: looking for a running event ({where}).")
    clear_scan_cache()
    if not open_map():
        logger.info("Scrap Bot: the map did not open for the event check. Carrying on scrapping.")
        return False
    priority = auto_scrap_event_listed(None, read_screen_words())
    if priority is None:
        logger.info("Scrap Bot: no event running. Carrying on scrapping.")
        close_map()
        return False
    logger.info(f"Scrap Bot: a {PRIORITY_LABELS[priority]} is running. Leaving the scrap run for it.")
    return True


def scrap_friend_check(where):
    """
    The Scrap Bot's look at the starred friend (social menu; Ctrl+Tab opens and closes it, in the scrap menu too).
    Returns 'online' / 'same_server' when scrapping should stop, else None (carry on scrapping).
    """
    global last_friend_check
    last_friend_check = time.time()
    logger.info(f"Scrap Bot: checking {', '.join(starred_names()) or 'the starred friend'} ({where}).")
    if not open_friends_tab(over_menu=(where == "while scrapping")):
        close_friends_menu()
        logger.info("Scrap Bot: the social menu didn't open. Carrying on scrapping.")
        return None
    state = read_homelander_state()
    close_friends_menu()
    if state in ("online", "same_server"):
        logger.info(f"Scrap Bot: starred friend is {star_state_label(state)}. Stopping the scrap run.")
        return state
    logger.info(f"Scrap Bot: starred friend is {star_state_label(state)}. Carrying on scrapping.")
    return None


def auto_scrap_run():
    """Run the Scrap Bot in this process while the starred friend is away, then go back to events."""
    try:
        import scrapbot
    except ImportError:
        logger.error("Auto Scrap Bot: scrapbot.py could not be loaded. Turning the Auto Scrap Bot off.")
        auto_scrap["settings"] = None
        return True
    why = auto_scrap["pending"]
    auto_scrap.update(pending=None, armed=False, active=True)
    live_status.post("scrap", "running")
    logger.info(f"Auto Scrap Bot: starred friend is {why}. Scrapping while he is away.")
    if map_visible():
        close_map()
    close_friends_menu()
    s = auto_scrap["settings"]
    import operations
    # The operations priority decides who interrupts whom: a run ranked ABOVE events is not interrupted by one (and
    # not by the Rabbit if it outranks that); a locked Scrapping finishes without any distraction.
    locked = bool(s.get("lock_in")) or operations.is_locked("scrapping")
    try:
        outcome = scrapbot.auto_run(s["tabs"], db_url=s.get("db_url"), skip_mods=s.get("skip_mods"),
                                    friend_check=None if operations.outranks("scrapping", "rabbit") else scrap_friend_check,
                                    event_check=None if operations.outranks("scrapping", "events") else scrap_event_check,
                                    lock_in=locked,
                                    sort=s.get("sort", scrapbot.DEFAULT_SORT),
                                    weight_limit=s.get("weight_limit", scrapbot.DEFAULT_WEIGHT_LIMIT))
    except SystemExit:
        raise
    except Exception:
        logger.exception("Auto Scrap Bot crashed. Back to events.")
        outcome = "error"
    finally:
        auto_scrap.update(active=False, finished=time.time())
        live_status.post("scrap", "idle")
    clear_scan_cache()
    invalidate_frame()
    if outcome == "online":
        logger.info("Auto Scrap Bot: starred friend is online. Joining him, then events as normal.")
        auto_scrap["armed"] = True
        friend_join(stop_if_missing=False)
    elif outcome == "same_server":
        auto_scrap["armed"] = True
        logger.info("Auto Scrap Bot: starred friend is in our server. Back to events.")
    elif outcome == "event":
        # The map is open on the event: the event bot joins it. The friend is still away, so the scrap run stays
        # pending and starts again (from the map, with no event listed) once the event is over.
        auto_scrap.update(pending=why, armed=True, finished=0.0)
        logger.info("Auto Scrap Bot: an event is running. Joining it; scrapping resumes when no event is up.")
    else:
        logger.info(f"Auto Scrap Bot finished ({outcome}). Back to events.")
    return True


# --------------------------------------------------------------------------
# S.C.O.R.E. booster
# --------------------------------------------------------------------------
def boost_io():
    io = score_boost.BoostIO()
    io.frame = lambda: (invalidate_frame(), sv.to_frame(grab_frame()))[1]
    io.press = lambda k: inputs.press(k, 0.1)
    io.arrow = lambda k: inputs.arrow(k)
    io.sleep = time.sleep
    io.map_open = map_visible
    io.open_map = open_map
    io.log = logger
    return io


SCORE_READ_SECONDS = 60     # the S.C.O.R.E. level (map: "RANK 188/100") is read off an open map at most this often
_score_read = {"t": 0.0, "rank": None}


def score_note_frame(f):
    """The S.C.O.R.E. level off an open map frame, for the Control Panel's Session Stats. Never raises."""
    if time.time() - _score_read["t"] < SCORE_READ_SECONDS:
        return
    _score_read["t"] = time.time()
    try:
        got = score_boost.read_map_rank(f)
        if not got:
            return
        if got["rank"] != _score_read["rank"]:
            if _score_read["rank"] is not None and got["rank"] > _score_read["rank"]:
                logger.info(f"S.C.O.R.E. level up: {_score_read['rank']} -> {got['rank']}.")
            elif _score_read["rank"] is None:
                logger.info(f"S.C.O.R.E. level {got['rank']}"
                            + (f" ({got['points']}/{got['needed']})." if got["points"] is not None else "."))
            _score_read["rank"] = got["rank"]
        event_stats.note_score(got["rank"], got["points"], got["needed"])
    except Exception as e:
        logger.debug(f"S.C.O.R.E. level read: {e}")


def boost_note_frame(f, force=False):
    """Read the boost widget off an open map frame when a read is due. Logs what it saw."""
    score_note_frame(f)             # the S.C.O.R.E. level, from the same map frame (at most once a minute)
    if not (force or boost.should_read()):
        return
    try:
        msg = boost.note(score_boost.read_map_boost(f))
        if msg:
            logger.info(msg)
    except Exception as e:
        logger.warning(f"Could not read the S.C.O.R.E. boost timer: {e}")


def boost_map_step(force_read=False):
    """The map is open: note the boost timer; if a booster is due, run the sequence. True if it did the sequence."""
    invalidate_frame()
    boost_note_frame(sv.to_frame(grab_frame()), force=force_read)
    if not score_boost.enabled() or not boost.due():   # "Use boosters" tickbox off: read the timer, never use one
        return False
    result = score_boost.run_sequence(boost_io(), boost)
    logger.info(f"Score booster sequence: {result}.")
    clear_scan_cache()
    return True


def boost_attention_due():
    """Waiting somewhere with the map closed, and the booster should be looked at / used now."""
    if not score_boost.enabled():       # tickbox off: no map opened just for a booster
        return False
    return boost.state != "unknown" and (boost.due() or boost.wants_look())


def boost_look():
    """Open the map just for the boost timer (and the booster if it is due), then close it again."""
    logger.info("Score booster: opening the map to look at the boost timer.")
    if not open_map():
        boost.attempted()   # don't try again every loop
        boost.last_read = time.time()
        return True
    boost_map_step(force_read=True)
    if map_visible():
        close_map()
    return True


# --------------------------------------------------------------------------
# One loop iteration
# --------------------------------------------------------------------------
def panel_public_title(panel):
    """
    The event NAME on the Public Event row of the World Activity panel: the line under 'Public Event ... 1s ago'.
    Only that row counts: the Daily Ops and Activity rows have names of their own that must not be classified.
    Returns '' when the row cannot be found.
    """
    lines = [ln.strip() for ln in panel.splitlines() if ln.strip()]
    for i, ln in enumerate(lines):
        toks = norm_text(ln).split()
        if any(SequenceMatcher(None, t, "public").ratio() >= 0.8 for t in toks) and \
           any(SequenceMatcher(None, t, "event").ratio() >= 0.8 for t in toks):
            return lines[i + 1] if i + 1 < len(lines) else ""
    return ""


def scan_map(words=None, daily=None, panel=None):
    """
    Best event on the open map list, by words. Returns (priority, downs) or (None, None).

    List order:
        Daily Op / Head Hunts / Seasonal Events / Mutated Events / Nuke Events / Public Events / Activities
    Priority order is Seasonal > Head Hunt > Mutated > Nuke > Other, so the best event is the
    first row after Daily Op (Down x1), EXCEPT a seasonal event, which sits one row lower when a
    Head Hunt is listed above it (only one Head Hunt can be active at a time).
    """
    global last_seasonal_quoted_only, last_scan_seasonal_name
    if words is None:
        words = read_screen_words()
    # Re-used words (join paths) come with their World Activity panel read; fresh words need a fresh panel read.
    panel_cached = (panel is None and words is _scan_cache["words"] and _scan_cache["panel"] is not None)
    _scan_cache["t"], _scan_cache["words"] = time.time(), words
    text = strip_blocked_seasonals(" ".join(words))  # a seasonal event that already completed / failed does not count
    norm = norm_text(text)
    unq, qonly = seasonal_names(text)
    last_seasonal_quoted_only = bool(qonly) and not unq
    if last_seasonal_quoted_only:
        logger.info(f"Seasonal name only inside quotes {qonly}: challenge-list text, event not running.")
    if daily is None:  # priority_check reads the map from a captured frame and passes this in
        daily = bool(find_map_icons(MAP_OPS_ICONS))
    daily = daily or "daily" in norm.split()
    # The event name in the World Activity panel is too small for the full-screen read: OCR the panel on its own.
    if panel is None:
        panel = _scan_cache["panel"] if panel_cached else read_world_activity()
    _scan_cache["panel"] = panel
    has_head = "head hunt" in norm or "bounty hunting" in norm or "head hunt" in norm_text(panel)
    priority, name = classify_event(text)  # 0 seasonal > 1 head hunt > 2 mutated > 3 nuke > 4 other
    title = panel_public_title(panel)      # the Public Event row's name, OCR-tolerant
    p2, n2 = classify_row(title) if title else (None, None)
    if panel.strip():
        logger.info(f"World Activity panel: public event name {title!r} -> {p2} ({n2}). Full panel: {panel.strip()!r}")
    if better(p2, priority):
        priority, name = p2, n2
    last_scan_seasonal_name = name if priority == 0 else None
    global last_scan_name
    last_scan_name = name
    logger.info(f"Map scan: priority={priority} ({name}) head_hunt={has_head} daily_op={daily}")
    if priority is None:
        return None, None
    downs = (1 if daily else 0) + (1 if priority == 0 and has_head else 0)
    return priority, downs


def is_fast_travelling(words):
    """'Fast Travel' / 'Fast Travelling' / 'Fast Traveling' on screen."""
    return "fast travel" in norm_text(" ".join(words))


def better_event_on_screen(words, travelling_priority):
    """True if the screen text names an event of strictly higher priority than the one we're heading to."""
    p, name = classify_event(" ".join(words))
    if better(p, travelling_priority):
        logger.info(f"Better event on screen while fast travelling: {PRIORITY_LABELS[p]} ({name}).")
        return True
    return False


def cancel_allowed():
    return (time.time() - last_fast_travel_cancel) >= FAST_TRAVEL_CANCEL_COOLDOWN


def cancel_fast_travel():
    """Press Escape and confirm the fast travel text went away."""
    global last_fast_travel_cancel, joined_priority
    last_fast_travel_cancel = time.time()
    logger.info("Pressing Escape to cancel fast travel.")
    inputs.press("esc", 0.1)
    time.sleep(2)
    joined_priority = None
    if is_fast_travelling(read_screen_words()):
        logger.warning("Fast travel text still on screen after Escape. Not pressing it again.")
        return False
    return True


def cancel_fast_travel_and_rejoin():
    """Escape out of the fast travel, then open the map and join the best event."""
    if not cancel_fast_travel():
        return False
    if open_map():  # open_map already confirmed the map
        map_step()
    return True


def fast_travel_step(words):
    """
    Called from step() when 'fast travel' text is on screen (map closed).
    Waits it out, or cancels and rejoins if a better event is on screen.
    Returns True when handled, None to fall through (text stuck on screen too long).
    """
    global fast_travel_since
    now = time.time()
    if fast_travel_since is None:
        fast_travel_since = now
    elif now - fast_travel_since > FAST_TRAVEL_MAX_WAIT:
        logger.warning("Fast travel text stuck on screen too long, ignoring it.")
        return None

    if joined_priority is not None and not fast_travel_friend_checked:
        if fast_travel_friend_check():
            fast_travel_since = None
            return True

    if (joined_priority is not None and cancel_allowed()
            and better_event_on_screen(words, joined_priority)):
        fast_travel_since = None
        cancel_fast_travel_and_rejoin()
        return True

    logger.info("Fast travelling, waiting.")
    time.sleep(2)
    return True


def reset_fast_travel_timer():
    global fast_travel_since, fast_travel_friend_checked
    fast_travel_since = None
    fast_travel_friend_checked = False


def block_activity():
    """An Activity row got selected: reset the list with Tab, then check +Homelander and proceed as usual."""
    global last_activity_block, joined_priority
    last_activity_block = time.time()
    joined_priority = None
    logger.warning("Never joining an Activity / Nuke Blast Zone. Pressing Tab to reset the list, then checking +Homelander.")
    inputs.press("tab", 0.1)
    time.sleep(1)
    # online -> join him, same server -> stay, private / not found -> run as normal (never stops the bot here)
    friend_join(stop_if_missing=False)


def finish_join(priority):
    """After the join Enters were sent: overweight check, wait for loading, seasonal confirmation."""
    global joined_priority, last_priority_check, caps_interrupt
    global too_close_interrupt
    if caps_interrupt:   # a caps prompt was answered during the Enters: not joined, rescan next loop
        caps_interrupt = False
        return
    if too_close_interrupt:   # "too close to fast travel": handle_too_close already set us up as in this event
        too_close_interrupt = False
        return
    if find_icon_positions(OVERWEIGHT_ICON):
        logger.error("Player overweight, cannot fast travel. Stopping bot.")
        okcheck()
        sys.exit(1)

    if not map_visible():
        logger.info("Map closed after join keys.")
        retravel = (priority == 0 and seasonal_active is not None
                    and seasonal_active["name"] == (last_scan_seasonal_name or "seasonal event"))
        if not retravel:   # the seasonal followthrough travels to the same event every 20s: count it once
            event_stats.record(priority, "joined", PRIORITY_LABELS.get(priority, ""),
                               last_scan_seasonal_name if priority == 0 else "")
        joined_priority = priority
        last_priority_check = time.time()
        note_event_activity()
        note_event_tier(priority)
        if priority == 0:  # seasonal: follow it through (also resets its repeat timer on every fast travel)
            seasonal_start(last_scan_seasonal_name)
        ok = wait_after_join(priority)
        if ok and private_watch_due():  # loading finished and +Homelander is in a private world: look again
            private_homelander_watch("loading finished")
            if homelander_join_pending:  # we left for his server
                return
        if ok and priority == 0 and joined_priority == 0:
            wait_for_seasonal_event()
    else:
        if too_close_visible():   # the message may have come up after the last Enter
            handle_too_close("after the join keys")
            return
        # The last Enter may have OK'd the message away. One more Enter shows it again if that is what's going on.
        if not enter_is_safe():          # ...but never onto a Pay Caps box
            caps_prompt_step()
            return
        inputs.press("enter", 0.1)
        time.sleep(0.7)
        invalidate_frame()
        if caps_prompt_visible():
            caps_prompt_step()
            return
        if too_close_visible():
            handle_too_close("after one more Enter")
            return
        if not map_visible():
            logger.info("Map closed after one more Enter.")
            return
        if note_join_stuck(priority):
            return
        logger.warning("Map still open after join keys, will retry next loop.")
        time.sleep(2)


def join_current_selection():
    """
    Nothing real was found on the list (a seasonal name was only seen in quotes), but something may
    already be selected. Look at what it is and continue the normal logic.
    Returns True if it acted (blocked an Activity / Nuke Blast Zone, or joined), False if nothing to do.
    """
    if time.time() - last_activity_block < ACTIVITY_COOLDOWN:
        return False
    row, pos = selected_row_type()
    if row is None:
        logger.info("Nothing recognisable is selected in the list.")
        return False
    logger.info(f"Something is already selected: {row}.")
    if row in ("activity", "nuke_zone"):
        block_activity()
        return True

    kind = selected_public_kind(pos)           # public row: which kind is it?
    if kind is None:
        kind = 4                               # unreadable: treated as a plain public event, as before
    best, new_downs = scan_map(cached_map_words())               # anything better on screen?
    if better(best, kind):
        logger.info(f"Selected a {PRIORITY_LABELS[kind]} but a {PRIORITY_LABELS[best]} is on screen. "
                    f"Redoing the Up x{RESET_UP_PRESSES} reset.")
        result = join_event_keyboard(new_downs, redo_allowed=False)
        if result is False:
            block_activity()
            return True
        if result is None:  # nothing joined: rescan
            return True
        finish_join(last_joined_kind if last_joined_kind is not None else best)
        return True
    if too_close_blocked(kind, last_selected_public_name):
        at_event_already(kind, last_selected_public_name, "told earlier we are too close to fast travel")
        return True
    logger.info(f"Joining the selected {PRIORITY_LABELS[kind]}.")
    note_join_attempt(kind, last_selected_public_name)
    press_join_enters()
    finish_join(kind)
    return True


def do_join(downs, priority):
    global joined_priority, last_priority_check, fast_travel_friend_checked
    fast_travel_friend_checked = False

    if time.time() - last_activity_block < ACTIVITY_COOLDOWN:
        logger.info("An Activity was just blocked, leaving the event list alone for a moment.")
        time.sleep(3)
        return

    result = join_event_keyboard(downs)
    if result is False:
        block_activity()
        return
    if result is None:  # nothing joined (vendor reset / list changed / list and map disagree): rescan
        return

    finish_join(last_joined_kind if last_joined_kind is not None else priority)   # what was really joined


SEASONAL_SHOW_WAIT = 25  # seconds


def wait_for_seasonal_event():
    """After joining a seasonal event: wait up to 25s for a seasonal event name (Mischief Night, ...) on screen."""
    logger.info(f"Seasonal event joined. Waiting up to {SEASONAL_SHOW_WAIT}s for it to show on screen.")
    end = time.time() + SEASONAL_SHOW_WAIT
    while time.time() < end:
        words = read_screen_words()
        if is_completed(words):
            logger.info("Completed banner while waiting for the seasonal event, stopping the wait.")
            return False
        p, name = classify_event(" ".join(words))
        if p == 0:
            logger.info(f"Seasonal event confirmed on screen: {name}.")
            return True
        time.sleep(1)
    logger.warning("Seasonal event never showed on screen within the wait.")
    return False


def note_event_tier(priority):
    """
    Track how long ONLY tier 4 events (normal public events) have been running. Anything better (Head Hunt,
    seasonal, mutated, nuke) breaks the run and lifts the "+Homelander is here" suppression.
    """
    global tier4_since, tier4_check_suppressed
    if priority is None or priority != 4:         # only plain public events; an Infestation (5) is not one
        tier4_since = None
        tier4_check_suppressed = False
        return
    if tier4_since is None:
        tier4_since = time.time()


def tier4_check_due():
    return (tier4_since is not None and not tier4_check_suppressed and not head_hunt_in_progress()
            and time.time() - tier4_since > TIER4_ONLY_CHECK_SECONDS)


def tier4_homelander_check():
    """
    Only tier 4 events for over a minute: see where +Homelander is (same checks as always).
      online in another server -> join him     in our server -> stay, and stop re-checking until the run breaks
      offline / private        -> friend world join protocol (TIER4_CHECK_HOPS), which has its own pacing
    The clock restarts, so the next check needs another full minute of tier 4 only.
    """
    global tier4_since, tier4_check_suppressed, last_homelander_state
    # Make sure the current event is not a Head Hunt: if it is, finish it first. The run is broken, so the
    # loop carries on and the tier-4 check comes round again once only normal events are running.
    if is_head_hunt(read_screen_words()) or head_hunt_in_progress():
        mark_head_hunt()
        note_event_tier(1)
        logger.info("A Head Hunt is in progress: finishing it first. The tier 4 check waits.")
        return
    logger.info(f"Only tier 4 events for over {TIER4_ONLY_CHECK_SECONDS}s. Checking +Homelander.")
    tier4_since = time.time()
    last_homelander_state = "unchecked"
    friend_join(stop_if_missing=False, hop_if_missing=TIER4_CHECK_HOPS)
    if last_homelander_state == "same_server":
        tier4_check_suppressed = True
        logger.info("+Homelander is in our server: no more tier 4 checks until a better event shows up.")


def clear_joined_priority():
    global joined_priority
    joined_priority = None
    current_event.update(name=None, kind=None, how=None)


def current_event_suffix():
    """' (Free Range)' when the loading screen / join said which event this is."""
    return f" ({current_event['name']})" if current_event.get("name") else ""


def priority_check_due():
    if op_locked("events"):
        return False          # Events locked in: finish this one, no hopping to a better one
    return (time.time() - last_priority_check) >= PRIORITY_CHECK_INTERVAL


def current_event_priority(words):
    """Priority of the event we're in: from the HUD text and/or what we joined (best of both)."""
    p, _ = classify_event(" ".join(words))
    known = [x for x in (p, joined_priority) if x is not None]
    if head_hunt_in_progress():  # even if the HUD text was not read this loop
        known.append(1)
    return best_kind(known) if known else 4


def icons_in_frame(frame, icons):
    """True if any of the icons is in an already captured frame (no new screenshot: safe in a background thread)."""
    for icon in icons:
        if not icon_exists(icon):
            continue
        try:
            for _ in pyautogui.locateAll(_needle(resource_path(icon)), frame, confidence=0.9):
                return True
        except Exception:
            pass
    return False


def analyze_map_async(frame):
    """
    Read a captured map (the words, and whether the Daily Op icon is there) in a background thread.
    Returns a function; call it to get (words, daily). This lets the map be closed while the slow part runs.
    """
    box = {}

    def work():
        try:
            box["daily"] = icons_in_frame(frame, MAP_OPS_ICONS)
            box["words"] = read_words_fast(frame).split()
            box["panel"] = read_world_activity(frame)
        except Exception as e:
            box["error"] = e

    th = threading.Thread(target=work, daemon=True)
    th.start()

    def result():
        th.join()
        if "error" in box:
            raise box["error"]
        result.panel = box.get("panel")   # the World Activity panel, read from the same captured frame
        return box["words"], box["daily"]
    return result


def priority_check(current):
    """In an event (not a Head Hunt): look at the map and jump to a strictly higher priority event."""
    global last_priority_check
    last_priority_check = time.time()
    logger.info(f"In a {PRIORITY_LABELS[current]}. Checking the map for a higher priority event.")
    if not open_map():  # open_map already confirmed the map: no second check
        return
    # Capture the map, then close it while the screen is read in the background: the map used to stay open for the
    # whole read (~2-3 s). If something better turns up the map is simply opened again.
    shot = gamewin.screenshot(region=GAME_REGION)
    get_result = analyze_map_async(shot)
    close_map()
    boost_note_frame(sv.to_frame(shot))   # the same captured map, if a boost timer read is due
    try:
        words, daily = get_result()
    except Exception:
        logger.exception("Could not read the captured map. Staying.")
        return
    priority, downs = scan_map(words, daily=daily, panel=getattr(get_result, "panel", None))
    if better(priority, current) and too_close_blocked(priority, last_scan_name):
        logger.info(f"The better {PRIORITY_LABELS[priority]} is one we are already at (too close). Staying.")
        return
    if better(priority, current):
        logger.info(f"Higher priority event found: {PRIORITY_LABELS[priority]}. Reopening the map to join it.")
        if open_map():
            _scan_cache["t"], _scan_cache["words"] = time.time(), words  # open_map cleared it; these words are still good
            _scan_cache["panel"] = getattr(get_result, "panel", None)
            do_join(downs, priority)
        return
    logger.info("No higher priority event. Staying.")


def map_step(icons=None, words=None):
    global empty_map_scans

    if not joinable_event_on_map(words) and op_may_run("teams", words) and map_team_peek():   # downtime work
        return True

    # Overweight popup blocks fast travel
    if find_icon_positions(OVERWEIGHT_ICON):
        logger.error("Player overweight, cannot fast travel. Stopping bot.")
        okcheck()
        sys.exit(1)

    if icons is None:
        icons = find_map_icons(EVENT_ICONS)

    priority, downs = scan_map(words)
    if priority is None and icons:
        # Event icon seen but no names could be read: old behaviour (first row after Daily Op)
        priority, downs = 4, 1

    if priority is None:
        if last_seasonal_quoted_only and join_current_selection():
            return True
        empty_map_scans += 1
        note_no_event()
        logger.info(f"No event on map (scan {empty_map_scans}/{EMPTY_SCANS_BEFORE_FRIEND_CHECK}).")
        if friend_icon_pass_due() and op_may_run("housekeeping", words):   # nothing to join: friend icons may be looked at
            op_ran("housekeeping")
            close_map()              # the social menu opens from the game view
            friend_icon_pass()
            return True
        if emote_scan_due() and op_may_run("housekeeping", words):         # nothing to join: learn the emote wheel
            op_ran("housekeeping")
            close_map()
            return emote_scan()
        if empty_map_scans >= EMPTY_SCANS_BEFORE_FRIEND_CHECK:
            empty_map_scans = 0
            logger.info("Nothing to join after repeated scans. Checking +Homelander.")
            close_map()  # leave the map so the social menu opens from the game view
            # Online elsewhere -> join him. Same server / private -> back to the loop, which reopens the map
            # and keeps scanning until an event is joined or the next run of empty scans checks him again.
            friend_join(hop_if_missing=True)
        else:
            time.sleep(2)
        return True

    empty_map_scans = 0
    if too_close_blocked(priority, last_scan_name):
        at_event_already(priority, last_scan_name, "told earlier we are too close to fast travel")
        return True
    logger.info(f"Joining {PRIORITY_LABELS[priority]} (Down x{downs}).")
    do_join(downs, priority)
    return True


def step():
    if not switch_to_application():
        return game_unreachable()     # running: the self-destruct warning first, never an instant kill

    if caps_prompt_visible():   # before okcheck/map logic: Enter on this prompt would pay Caps
        return caps_prompt_step()

    if okcheck():
        return True

    if tab_continue_visible():  # "Tab) CONTINUE" -> Tab, then the main menu
        return tab_continue_step()

    if find_any(MENU_ICONS):  # menuicon.png / fo1menuicon.png = the old "V) INFO" badge on the main menu
        return title_screen_join()

    # Mid respawn and the social menu is open: finish picking the friend
    if respawn_active and find_friend_tab():
        return respawn_pick_top_friend()

    # Sitting in a workbench menu (scrap / craft)? Leave it, then carry on as normal. Pixel check: ~free.
    wb = workbench_menu()
    if wb:
        return leave_workbench(wb)

    # Survival Tent could not be placed -> Stay On This World; Leave your current team? -> Yes
    if dialog_step():
        return True

    # The main menu, found by its yellow highlight bar + the menu column's own text (the INFO badge template
    # above no longer matches: the game shows "R) INFO" now). The OCR only runs when the bar is there.
    if main_menu_visible():
        return title_screen_join()

    # An event finished while the bot was busy with something else (seen by an earlier screen read): handle it now.
    if pending_completion is not None:
        pc = take_pending_completion()
        if pc:
            logger.info("Event completed (banner seen a moment ago).")
            return completed_step(salute=True, words=pc["words"])

    # Is the map open? Icons inside the team panel are ignored, and a lone icon match needs map text to count.
    # The text check below must NOT run when the map is open: the map itself contains event / head hunt text.
    state, ev, words = map_state()
    if state == "open":
        if words is None:
            words = read_screen_words()
        return handle_open_map(ev["events"], words)

    # Not the map by its icons. Read the screen.
    if words is None:
        words = read_screen_words()
    logger.info(f"UI words: {words}")
    # The HUD team panel title ("HUNTING TEAM", "EVENT TEAM" ...) is not an event: without this, 'hunting' looked
    # like a Head Hunt and 'event' like being in an event, and the bot sat idle waiting for nothing.
    words = strip_team_labels(words)
    global current_words
    current_words = words
    # The Challenges screen: its rows say "Event" / "Mischief Night", which used to read as a running event
    # ("Already in a Other Public Event, waiting" for ever). Checked before any event / HUD logic.
    if challenges_screen_text(words):
        return leave_challenges_screen(words)
    # The respawn map first: its labels ("C) SOCIAL", "1) PHOTOMODE", a "Season" challenge) name main menu words,
    # and when the main menu guess below came first the bot waited for a main menu forever on this screen.
    if is_select_respawn_location(words):
        return respawn_step(words)
    # Main menu with an unusual highlight (bar not read) but its words on screen, or the play select screen
    # (Adventure / Private Adventure / High Risk / Custom World): never press M on these.
    # Skipped after MENU_GUESS_MAX guesses in a row that title_screen_join couldn't confirm: then this screen is
    # something else, and the rest of step() (respawn, dialogs, the unknown-screen ladder) gets its turn.
    if (len(mv.main_menu_word_hits(words)) >= mv.MAIN_MENU_MIN_WORDS and main_menu_guess_allowed()
            and main_menu_visible(words)):
        return title_screen_join()
    if mv.play_select_words_hint(words) and play_select_visible():
        return play_select_join()
    if is_caps_prompt_text(words):
        return caps_prompt_step(words)
    if is_too_close_text(" ".join(words)):
        return handle_too_close("on screen")
    if is_select_respawn_location(words):   # the respawn map (its icons may not match): before any menu guess
        return respawn_step(words)
    if workbench_text(words):   # a workbench menu without the scrap tab bar (crafting / modify)
        wb = workbench_menu(words)
        if wb:
            return leave_workbench(wb)
    if weapon_wheel_text(words):   # the favorites wheel is stuck open: Tab
        return close_weapon_wheel(words)

    # "C.A.M.P. SLOTS" is on screen: this IS the map, even though none of its icons matched.
    # Without this the bot would press M below and close the map it is looking at.
    if camp_slots_text(words):
        logger.info("'C.A.M.P. SLOTS' read from the screen text: the map is open.")
        return handle_open_map([], words)

    # Where are we? A loading screen is recognised BEFORE anything reads its text: its tips and the seasonal
    # "EVENT DETAILS" card contain event words that used to be taken for the map list or the HUD.
    if loading_now(words):
        loading_just_cleared(True)
        forget_too_close("loading screen")
        watch_loading(True, words)
        logger.info("Loading screen, waiting (read + view check halfway).")
        checked_wait(4, "Loading screen")
        return True
    watch_loading(False)   # not a loading screen: a load that was going on is over

    # Map list text on screen means the map is open even if its icons haven't drawn yet.
    event_text = is_head_hunt(words) or "event" in words or "event:" in words
    if event_text and map_list_words(words):
        logger.info("Event text came from the map list, not the HUD. Ignoring.")
        return True

    # Respawn beats everything else: Give up / Respawn / Select Respawn Location / Critically Injured
    if is_respawn_state(words):
        return respawn_step(words)

    # Waiting states, in order. Loading is checked LAST.
    if in_limbo(words):
        wait_in_limbo()
        return True

    # A greeted friend (hearted / starred in the UI) joined the team: heart, then robot emote. Before fast
    # travel and every event wait, so a friend is greeted first and the event logic carries on afterwards.
    if team_watch(words):
        return True
    if friend_invite_step(words):   # a friend invited us to their team: accept (unless friends are on ours already)
        return True

    # Fast travelling: wait it out, unless a better event shows up on screen.
    # Checked before the Head Hunt wait so a Head Hunt announcement can cancel a worse travel.
    if is_fast_travelling(words):
        handled = fast_travel_step(words)
        if handled is not None:
            return handled
    else:
        reset_fast_travel_timer()

    # "Your Party Favor": heart emote, then straight back to normal operations (checked before the seasonal
    # followthrough, which handles the whole loop while a seasonal event is being followed)
    if party_favor_visible(words) and party_favor_step(words):
        return True

    # The starred friend was read as private / offline: scrap while he is away (waits for a Head Hunt / seasonal
    # event to finish first). A Head Hunt on screen right now counts too, even before it was marked.
    if auto_scrap["pending"] and is_head_hunt(words):
        mark_head_hunt()
    # (The scrap run itself starts from the open map, in handle_open_map, once the event list has been read: it
    # used to start from here with no look at the map, and an event that was running was missed.)

    # S.C.O.R.E. booster close to running out (or none running): look at the map's timer / use one, then carry on.
    # A side task: only in downtime (inside an event, or when the map had nothing to join).
    if boost_attention_due() and op_may_run("housekeeping", words):
        op_ran("housekeeping")
        return boost_look()

    # Seasonal event followthrough: seasonal events beat everything, Head Hunts included. While one is being followed
    # this handles the whole loop (re-travel, completed / failed banner) and the Head Hunt logic below never runs.
    handled = seasonal_followthrough_step(words)
    if handled is not None:
        return handled

    # "Completed": the event / head hunt just finished. Checked BEFORE any event-name logic,
    # because the completion banner names the event and would look like "still in it".
    banner = is_completed(words) or head_hunt_completed(words)  # the Head Hunt banner beats "Head Hunt on screen, waiting"
    if banner or (head_hunt_in_progress() and is_failed(words)):
        return completed_step(salute=banner, words=words)  # no salute for a failure

    # Bot just started. Order: confirm a +Homelander join that is under way -> check the starred friend (join his
    # world if he is online elsewhere) -> create the team, ONLY once he is confirmed in our world.
    if startup_step(words):
        return True

    # Head Hunt overrides every other event type
    if is_head_hunt(words):
        mark_head_hunt()
        note_event_activity()
        if homelander_join_pending:  # joined +Homelander and a Head Hunt is up: it worked
            confirm_homelander_join(head_hunt_seen=True)
        current = current_event_priority(words)  # 1, or 0 if we are in a seasonal event
        note_event_tier(current)  # a Head Hunt / seasonal event breaks a tier-4-only run
        if not is_top_kind(current) and priority_check_due():  # something could still beat it
            priority_check(current)
            return True
        log_completion_near_miss(words)
        if side_task_in_event(words):      # downtime inside the event: the side tasks run here
            return True
        logger.info("Head Hunt on screen, waiting.")
        time.sleep(COMPLETION_POLL_SECONDS)
        return True

    loading = loading_now(words)

    # Joined +Homelander and the loading screen cleared: confirm we are really in his server
    if homelander_join_pending and not loading:
        return confirm_homelander_join()

    # Loading screen just cleared and +Homelander is in a private world: look for him again
    if loading_just_cleared(loading) and private_watch_due() and op_may_run("rabbit", words):
        time.sleep(3)  # let the world settle
        private_homelander_watch("loading finished")
        return True

    if "event" in words or "event:" in words:
        current = current_event_priority(words)
        note_event_tier(current)
        if not is_top_kind(current) and priority_check_due():  # the top Event Priority kind can't be beaten
            priority_check(current)
            return True
        if tier4_check_due():  # only tier 4 events for over a minute: where is +Homelander?
            tier4_homelander_check()
            return True
        note_event_activity()
        if side_task_in_event(words):      # downtime inside the event: the side tasks run here
            return True
        logger.info(f"Already in a {PRIORITY_LABELS[current]}{current_event_suffix()}, waiting.")
        time.sleep(COMPLETION_POLL_SECONDS)
        return True

    if loading:
        logger.info("Loading screen, waiting (read + view check halfway).")
        checked_wait(10, "Loading screen")
        return True

    # Nothing else recognised. Before pressing M: is this the Tab) CONTINUE prompt that the icon missed?
    if is_tab_continue_text(words):
        logger.info("'Tab) CONTINUE' read from the screen text (the icon did not match).")
        return tab_continue_step()

    clear_joined_priority()  # not in an event, not loading
    reset_respawn_state()
    if not team_check_pending and friend_team_seek_due() and op_may_run("teams", words):
        op_ran("teams")
        friend_team_seek("no friend on our team")
        return True
    if emote_scan_requested():   # "Scan emote wheel" pressed in the Control Panel: the normal game view is here
        return emote_scan()
    if open_map():
        reset_unknown_screen()
        # Straight on to the map logic: skips a whole loop of icon checks + the 0.25s pause
        return handle_open_map(None, read_screen_words())
    note_unknown_screen(words)
    return True


def emote_scan_main(tesseract_path, background=None, live=None):
    """Control Panel "Scan emote wheel" while no bot runs: learn the wheel once and exit (0 = learned)."""
    setup_logger()
    live_status.attach(live, logger)
    gamewin.configure(background)
    tesseract_path_init(tesseract_path)
    sv.tesseract_cmd = ew.tesseract_cmd = tesseract_path
    if not switch_to_application(open_if_not_found=False):
        logger.error("Emote wheel scan: Fallout 76 isn't open (or won't come to the front).")
        sys.exit(2)
    time.sleep(0.5)
    emote_scan()
    m = wheel_map()
    sys.exit(0 if m.known() and not m.stale else 1)


# --------------------------------------------------------------------------
# Entry point (signature unchanged so ui.py / compile.py still work)
# --------------------------------------------------------------------------
def main(tesseract_path, fallout_path, ini_path, height, width, loc_x, loc_y, fullscreen, borderless, friends=None,
         scrap=None, live=None, background=None, emotes=None):
    """scrap = the Control Panel's Scrap Bot settings {"tabs", "db_url", "skip_mods"} for the Auto Scrap Bot;
    live = a multiprocessing.Queue for the Control Panel's Current Action box and boost badge;
    background = the Control Panel's Background Mode settings (gamewin.DEFAULTS keys), None = off."""
    global falloutpath, last_friend_check, last_priority_check, team_check_pending, team_check_attempts
    global in_game_confirmed, unknown_screen_count, team_create_failures
    global startup_star_pending, star_confirmed, last_star_check
    last_friend_check = last_priority_check = time.time()
    team_check_pending = True   # check once, as soon as we KNOW we are in game, that the player is on a team
    team_check_attempts = 0
    team_create_failures = 0
    in_game_confirmed = False
    unknown_screen_count = 0
    setup_logger()
    live_status.attach(live, logger)
    gamewin.configure(background)
    set_emote_settings(emotes)
    ew.tesseract_cmd = tesseract_path
    live_status.post_boost(boost.state)
    event_stats.new_session()   # Control Panel stats start from zero for every run
    set_friends(friends)
    set_auto_scrap_settings(scrap)
    seed_auto_scrap_from_last_run()
    pause_control.on_resume(apply_resume_settings)   # settings changed in the Control Panel while paused
    global loading_ctx
    loading_ctx = event_context.LoadingContext()   # event_loading_cards.json next to fo76bot.log
    # The starred friend is checked before the team is created (startup_step); with nobody starred there is
    # nothing to wait for.
    startup_star_pending = bool(starred_names())
    star_confirmed = not starred_names()
    post_rabbit("unknown", finding=bool(starred_names()))
    last_star_check = 0.0
    falloutpath = fallout_path
    tesseract_path_init(tesseract_path)
    sv.tesseract_cmd = tesseract_path
    tv.tesseract_cmd = tesseract_path
    mv.tesseract_cmd = tesseract_path

    # Background Mode: the window may sit anywhere (the picked area), only its size / borderless matter.
    bg_area = gamewin.area() if gamewin.enabled() else None
    want_x, want_y = bg_area if bg_area else (0, 0)
    location_ok = gamewin.enabled() or [loc_x, loc_y] == [0, 0]
    if [height, width, fullscreen, borderless] != [800, 1280, 0, 1] or not location_ok:
        close_exe()
        import configparser
        config = configparser.ConfigParser()
        config.read(ini_path)
        config.set('Display', 'iSize H', '800')
        config.set('Display', 'iSize W', '1280')
        config.set('Display', 'iLocation X', str(want_x))
        config.set('Display', 'iLocation Y', str(want_y))
        config.set('Display', 'bFull Screen', '0')
        config.set('Display', 'bBorderless', '1')
        with open(ini_path, 'w') as configfile:
            config.write(configfile)

    while True:
        pause_control.wait_if_paused()      # F7 / Pause button
        try:
            ok = step()
        except SystemExit:
            raise
        except Exception:
            logger.exception("Unhandled error in step():")
            time.sleep(5)
            ok = True
        if ok is False:
            close_exe()
            time.sleep(5)
        time.sleep(0.25)
