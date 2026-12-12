"""
The event bot: main() sets it up, then step() runs in a loop, reading the screen and deciding what to press.

Each step first gets the game in front, then deals with what is on screen (loading, the title screen, menus, prompts,
respawn, a completed event, the Pay Caps box), then works down Operations Priority: join the best event on the map
(World Activity panel / event list, keyboard only), follow the starred friend into their world, make or join a team
and greet friends, housekeeping (S.C.O.R.E. booster, friend icons, emote scan), scrapping (the Auto Scrap Bot).

What it remembers between steps lives on bot_state.S. Stateless helpers live in game, screen_text, map_screen,
social_menu, friend_rows and emotes.
"""
import os
import game_ini
import log_once
import paths
import sys
import time
import difflib


import pause_control        # F7 / Pause button: the bot sends and reads nothing while paused
import game_io               # screenshots and key / mouse events, paused-aware
from readtext import read_region_text, read_words_fast, read_world_activity, tesseract_path_init
import friend_icons          # the small square icon on each friend's row, shown next to the name in the Control Panel
import event_stats
import live_status          # current action + boost state for the Control Panel
import friend_status        # the Friends tab's status for each friend (what the bot last saw of them)
import event_context        # which event a loading screen belongs to (EVENT DETAILS card + join intent)
import score_boost          # S.C.O.R.E. booster timer + "use a booster" sequence
import scrap_vision as sv   # scrap / workbench menu reading (shared with the Scrap Bot)
import team_vision as tv    # HUD team panel names + "<name> joined the team." notice
import menu_vision as mv    # main menu (which item is highlighted) + play select screen, without the INFO badge
import emote_wheel as ew    # the emote wheel: which emotes the player owns, and picking one by mouse wheel
import random
# The bot works in event KINDS (0 seasonal, 1 Head Hunt, 2 mutated, 3 nuke, 4 other, 5 infestation): what an event IS decides list
# positions, the seasonal followthrough and the tier-4 logic. The user's Event Priority order is applied only where
# two events are compared (better(), best_kind()).
from event_data import (classify_event_kind as classify_event, classify_row_kind as classify_row, norm_text,
                        seasonal_names, KIND_LABELS as PRIORITY_LABELS)
from game import (GAME_REGION, _menu_frame, close_exe, find_any, find_icon_positions, game_unreachable, grab_frame,
                  icon_exists, inputs, invalidate_frame, logger, press_chord, screen_is_dark, setup_logger,
                  stop_bot, switch_to_application)
from screen_text import (SEASONAL_REJOIN_BLOCK, _clean, best_kind, better, camp_slots_text, challenges_screen_text,
                         completion_banner, completion_kind, current_event, current_event_suffix,
                         head_hunt_completed, in_limbo, is_caps_prompt_text, is_completed, is_failed,
                         is_fast_travelling, is_head_hunt, is_loading, is_respawn_state, is_select_respawn_location,
                         is_tab_continue_text, is_too_close_text, is_top_kind, known_dialog_in_words,
                         map_list_words, panel_public_title, respawn_signals, seasonal_done, seasonal_outcome,
                         star_state_label, strip_blocked_seasonals, strip_team_labels, weapon_wheel_text,
                         workbench_text)
from friend_rows import (FRIEND_NAME_MIN_LEN, LISTED_SAME, _friend_list_cache, _icon_noted, _parse_ok,
                         capture_friend_icon, forget_friend_list, friend_image_pools, friend_in, friend_memory,
                         is_homelander_name, norm_friend_name, parse_friend_row, parse_row_status, pools_complete,
                         read_image_states, row_picture, same_friend, same_listed, selected_row_box,
                         wipe_friend_memory)
from map_screen import (EVENT_ICONS, MAP_OPS_ICONS, PLAYER_ON_TEAM_ICON, PLAYER_TEAM_BONUS_ICON, RESET_UP_GAP,
                        RESET_UP_PRESSES, SCAN_CACHE_MAX_AGE, TOO_CLOSE_MEMORY, TOO_CLOSE_MEMORY_SEASONAL, _same_event,
                        _scan_cache,
                        analyze_map_async, better_event_on_screen, boost, boost_attention_due, boost_note_frame,
                        cached_map_words, camp_label_found, caps_icons_found, caps_prompt_visible, caps_state,
                        clear_scan_cache, close_map, dialog_step, enter_is_safe, find_map_icons, forget_too_close,
                        kind_from_bar, last_list_names, loading_icon_present, map_evidence, map_open_quick,
                        pane_bar_box, party_favor_visible, pick_from_list, read_event_list, reset_list_position,
                        selected_row_type, tab_continue_visible, too_close_blocked, too_close_events,
                        too_close_visible, workbench_menu)
from social_menu import (FRIEND_ROW_STEP_WAIT, MENU_GUESS_MAX, MENU_GUESS_PAUSE, MENU_ICONS, _menu_guess,
                         find_friend_tab, friend_board, go_to_friends_tab, go_to_social_tab, join_team_click,
                         main_menu_guess_allowed, main_menu_visible, play_select_visible, player_on_team,
                         queue_greet, read_team_hud, select_adventure, select_play, select_visible_friend_row,
                         selected_social_tab, team_greet, wait_for_screen, walk_team_cards)
from emotes import (EMOTE_SCAN_REQUEST, _wheel, emote_scan_requested, park_mouse_for_social_menu,
                    park_mouse_top_left, wheel_driver, wheel_map)
from bot_state import S          # everything the event bot remembers between steps


# --------------------------------------------------------------------------
# Globals / icon sets
# --------------------------------------------------------------------------


S.empty_map_scans = 0          # map scans in a row with nothing to join
S.friends_list_at_top = False   # Right, Left reset already done in the open social menu
wrong_travel_times = []    # timestamps of caps prompts, to spot a loop
S.caps_interrupt = False     # press_join_enters stopped early because of a caps prompt
S.team_check_pending = False     # set by main(): check once, in game, that the player is on a team
S.step_rule = None               # the STEP_RULES rule step() is in (named in an error report)
S.map_text_streak = 0            # steps in a row that saw map-list text with no map (see _rule_map_list_text)
S.team_check_attempts = 0        # tries at creating a team
BOT_DISPLAY = {"iSize H": "800", "iSize W": "1280", "iLocation X": "0", "iLocation Y": "0",
               "bFull Screen": "0", "bBorderless": "1"}   # [Display] in Fallout76Prefs.ini: the 1280x800 borderless game
TEAM_CHECK_MAX_ATTEMPTS = 3    # Public Teams page not reached this many times -> ignore the team check
TEAM_CREATE_MAX_FAILURES = 2   # panel still missing after creating the team this many times -> ignore the team check
S.team_create_failures = 0        # teams created that then didn't show on the HUD
S.in_game_confirmed = False      # True once we KNOW we are in the game world (map opened, in an event, loaded after a join)
UNKNOWN_SCREEN_LOOPS = 3       # consecutive loops where the map will not open before a debug screenshot is saved
UNKNOWN_SHOT_COOLDOWN = 120    # seconds between debug screenshots
S.unknown_screen_count = 0        # loops in a row on a screen nobody knows
S.last_unknown_shot = 0.0         # when the last such debug screenshot was saved

# The OK button of a plain popup, and the popup that says you carry too much to fast travel.
OK_ICON = "icons/ok.png"
OVERWEIGHT_ICON = "icons/overweight.png"
ACTIVITY_COOLDOWN = 20   # seconds to leave the event list alone after blocking an Activity
S.last_activity_block = 0.0       # when block_activity last ran

# Title screen: set after a title screen join starts loading, cleared by the first in-game +Homelander check
S.title_join_pending = False

# Set by scan_map: a seasonal name was read ONLY inside quotes (tracked-challenges list), never unquoted
S.last_seasonal_quoted_only = False

# ---- Starred / hearted friends (set from the UI) ----
# Starred = "+Homelander" role: joined first, in list order. Hearted = preferred by the friend world join protocol
# when no starred friend is online. Everything below still says "+Homelander": it now means "the starred friend(s)".
# "+Homelander" itself keeps the image checks above; any other name is read from the selected list row by OCR.
DEFAULT_FRIENDS = [{"name": "+Homelander", "star": True, "heart": False}]
S.friends_config = [dict(f) for f in DEFAULT_FRIENDS]  # the Friends tab's list, as set_friends cleaned it
S.star_target = None   # starred friend the last state read acted on: {"name", "kind": "image" | "ocr" | "icon", "index"}

# +Homelander is checked when the event map comes up empty this many scans in a row
EMPTY_SCANS_BEFORE_FRIEND_CHECK = 4

FRIEND_HOP_AFTER_SECONDS = 180      # after the first hop: stay this long with no events before hopping again (0 = hop at every check)
MAX_FRIEND_DOWN_PRESSES = 40        # Down at most this often when walking the Friends list to one friend

S.last_friend_check = time.time()  # time of the last +Homelander check (informational)

S.server_since = time.time()                    # when we arrived in the current server
S.last_event_activity = time.time()             # last time we joined, or were inside, an event
S.homelander_join_pending = False               # we joined +Homelander and still have to confirm it worked

# Looking for a better event while in one ("priority" in these names is an event kind, see KIND_LABELS)
PRIORITY_CHECK_INTERVAL = 60   # seconds between "is something better running?" map checks while in an event
S.last_priority_check = time.time()  # when the map was last checked for a better event
S.joined_priority = None         # priority of the event we last joined (HUD text may not show "mutated")

# Fast travel upgrade: Escape out of a fast travel if a better event shows up on screen
FAST_TRAVEL_CANCEL_COOLDOWN = 60   # never cancel twice within this many seconds (prevents loops)
FAST_TRAVEL_MAX_WAIT = 120         # ignore "fast travel" text that stays on screen this long
S.last_fast_travel_cancel = 0.0   # when a fast travel was last cancelled
S.fast_travel_since = None        # when the fast travel text came up (None = not travelling)
S.fast_travel_friend_checked = False  # once per fast travel: has +Homelander been checked yet?

# Completed: an event / head hunt just finished -> go find the next one
COMPLETED_COOLDOWN = 20   # seconds between "completed" reactions (the banner lingers)
S.last_completed_handled = 0.0    # when completed_step last handled a banner
S.events_finished = 0             # completed / failed banners handled (the Scrap Bot's "run one event" waits on it)
open_map_after_completion = True   # False while the Scrap Bot runs one event: stop at the banner, don't join the next
EMOTE_WAIT = 2.0         # seconds to let the salute play before looking for the next event
PARTY_FAVOR_REARM = 20           # seconds the text must be gone before it can trigger another heart (one heart per sighting)
S.party_favor_last_seen = 0.0     # when the text was last on screen
# The "Event Completed: Head Hunt" banner is only on screen for a few seconds, so the waits that watch for it must not
# sleep through it.
COMPLETION_POLL_SECONDS = 3
S._last_near_miss_log = 0.0       # last log line of log_completion_near_miss

# Team greeting (greet protocol): a greeted friend joins the team -> heart emote, then robot emote.
# Greeted = everyone in GREET_ALWAYS plus every friend hearted OR starred in the UI's Friends box. A greeted friend who
# is already on the team when the bot first sees the panel gets the heart + robot too (we love them, and the robot
# says we can't answer: it's a bot).
GREET_ALWAYS = []   # names greeted even when not on the Friends tab (none by default)
TEAM_GREET_READ_SECONDS = 4     # the HUD team panel is read at most this often (unchanged rows reuse their last read)
TEAM_GREET_ABSENT_READS = 3     # gone from the panel this many reads in a row = left the team (a rejoin greets again)
TEAM_GREET_PENDING_MAX = 120    # a greet that could not be played (loading, fast travel) is dropped after this long
TEAM_MAP_PEEK_SECONDS = 15      # map open and the team panel not seen for this long: close the map to look at it
TEAM_MAP_PEEK_BACKOFF = 60      # ...but only this often once a few peeks found no panel (labels not matching)

# Start-up: the starred friend (+Homelander) is checked BEFORE a team is created. If he is online in another
# world we join him first; the team is only created once he is confirmed in OUR world (or no friend is starred).
STAR_RECHECK_SECONDS = 90       # team still waiting on him: look at the Friends list again this often
S.startup_star_pending = False    # set by main(): do the start-up starred friend check once we are in game
S.star_confirmed = False          # a starred friend was seen in OUR world since the last server change
S.last_star_check = 0.0           # when the start-up check last looked for the starred friend
S._star_wait_logged = 0.0         # last "team not created yet" log line

# Respawn
S.respawn_active = False    # we are mid respawn (so an open social menu belongs to the respawn)
S.dying_only_loops = 0      # loops where only "Critically Injured" was readable (no prompt yet)

# Vendor symbol (green V in a ring) on the map: reset the list position with  M, M, Up, Z, Up x10.
VENDOR_SYMBOL_ICON = "icons/VendorSymbol.png"
VENDOR_CONFIDENCE = 0.85      # grayscale
VENDOR_RESET_MAX = 3          # resets allowed within VENDOR_RESET_WINDOW; more than that = the symbol is not going away
VENDOR_RESET_WINDOW = 120     # seconds
VENDOR_IGNORE_SECONDS = 300   # how long the symbol is ignored once it will not go away (stops a reset loop / Z toggling)
vendor_reset_times = []
S.vendor_ignore_until = 0.0       # the symbol is ignored until this time

# Tier 4 only: normal public events and nothing better for a while -> see where +Homelander is.
TIER4_ONLY_CHECK_SECONDS = 60   # this long running only tier 4 events triggers the +Homelander check
TIER4_CHECK_HOPS = True         # +Homelander offline / private at that check: use the friend world join protocol (False = just stay)
S.tier4_since = None              # when the current run of tier-4-only events began (None = not in one)
S.tier4_check_suppressed = False  # +Homelander is in our server: no more tier-4 checks until the run is broken
S.last_homelander_state = None    # what the last +Homelander check saw: online / visiting / same_server / None

# Head Hunt in progress: finish it before any +Homelander check (the tier-4 check never interrupts one).
HEAD_HUNT_OPEN_TIMEOUT = 180    # a Head Hunt not seen for this long is treated as over (in case the banner was missed)
S.head_hunt_open = False          # a Head Hunt was seen and hasn't ended
S.head_hunt_seen_at = 0.0         # when it was last seen

# +Homelander on a PRIVATE server: never chased there. Events run as normal, and every look for him is skipped until
# PRIVATE_RECHECK_SECONDS after the last one (then the next map opening / loading screen looks again). "(Online)"
# next to his name = online in ANOTHER world = not ours: joined as usual.
S.homelander_private = False     # the last read of him said private (note_star_state)
PRIVATE_RECHECK_SECONDS = 300    # while he is private: look at him again this often
S.last_private_watch = 0.0       # when he was last looked at while private
S._in_private_watch = False       # private_homelander_watch is running (it must not start itself)
S._private_skip_logged = 0.0      # last "not looking for him" log line
S.loading_seen = False            # the last loop saw a loading screen (see loading_just_cleared)

# Seasonal event followthrough: join it, fast travel to it again every SEASONAL_REPEAT_SECONDS (or as soon as
# possible after a loading screen), and wait for "<event> completed" or "<event> failed".
SEASONAL_REPEAT_SECONDS = 20
SEASONAL_MAX_MISSES = 3         # map scans in a row where the event is not listed any more -> it is over
SEASONAL_MAX_SECONDS = 1500     # safety net: give up following after this long, whatever the banner did
S.seasonal_active = None          # {"name", "started", "last_travel", "misses"} while following one
S.last_scan_seasonal_name = None  # the seasonal event the last map scan found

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
S.loading_ctx = event_context.LoadingContext()


# --------------------------------------------------------------------------
# Workbench menus: the event bot must never sit in one (left open by the player or the Scrap Bot)
# --------------------------------------------------------------------------
# ("sort" is left out on purpose: the map's event list has "R) SORT" and "TAB) EXIT" too)
WORKBENCH_EXIT_KEYS = ("tab", "esc", "esc")   # TAB) EXIT first; Esc only while a menu is still detected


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
# Tab presses before giving up on the wheel until the next loop.
WHEEL_EXIT_TRIES = 3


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
# "You are too close to fast travel." [OK]: we are already at that event
# --------------------------------------------------------------------------
# The event last joined (or tried), and when.
last_join_attempt = {"kind": None, "name": None, "t": 0.0}
S.last_selected_public_name = None          # event name read off the selected list row (selected_public_kind)
S.last_scan_name = None                     # event name behind scan_map's best priority
S.too_close_interrupt = False               # press_join_enters hit the message (finish_join then stays put)


def note_join_attempt(kind, name=None):
    """Remember the event the bot is about to join, for the too-close message and for the loading screen that follows."""
    last_join_attempt.update(kind=kind, name=name, t=time.time())
    S.loading_ctx.note_intent(kind, name, "event")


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


def at_event_already(kind, name, why):
    """We are at this event: stop trying to travel to it and wait in it like any joined event."""
    label = PRIORITY_LABELS.get(kind, "event")
    logger.info(f"Already at the {label}{' ' + repr(name) if name else ''} ({why}). Not fast travelling to it; "
                "waiting in it.")
    if map_visible():
        close_map()
    if kind is not None:
        S.joined_priority = kind
        note_event_tier(kind)
    note_event_activity()
    S.last_priority_check = time.time()
    if kind == 0 and S.seasonal_active is not None:
        S.seasonal_active["last_travel"] = time.time()   # the followthrough tries again later, not every loop
        S.seasonal_active["misses"] = 0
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
# Image helpers
# --------------------------------------------------------------------------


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


def open_map():
    """Press M and wait up to 12 s for the map to draw. True once it shows (which also confirms we are in the world)."""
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
    except Exception as e:
        log_once.note(logger, "park-mouse", f"Couldn't move the mouse out of the way: {e!r}")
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


def press_join_enters():
    """
    Enter x4 to join the event - but never blind. If the event ended just before the row was picked, the game
    answers with a "Pay N Caps to travel?" box (Yes selected) in place of the join step, and the next Enter would pay.
      - a fresh look BEFORE every Enter (the first one too): a Pay Caps box up -> no Enter, it is declined (No)
      - after every Enter the screen is watched for JOIN_ENTER_SETTLE seconds, so a box that draws late is caught
        before the next Enter, not after it
    Stops early on a caps box (caps_interrupt) or the "too close to fast travel" message (too_close_interrupt).
    """
    S.caps_interrupt = False
    S.too_close_interrupt = False
    for i in range(4):
        if not enter_is_safe():
            logger.warning(f"Join: a Pay Caps prompt is up before Enter {i + 1}. Not pressing it.")
            S.caps_interrupt = True
            caps_prompt_step()
            return
        inputs.press("enter", 0.1)
        end = time.time() + JOIN_ENTER_SETTLE
        while time.time() < end:    # poll: the box may draw a moment after the Enter
            time.sleep(0.1)
            invalidate_frame()
            if caps_prompt_visible():
                S.caps_interrupt = True
                caps_prompt_step()
                return
        # An OK box after an Enter: "You are too close to fast travel." means we are already at this event.
        # (OCR only when the OK button is showing, so a normal join costs nothing extra.)
        if find_icon_positions(OK_ICON) and too_close_visible():
            S.too_close_interrupt = True
            handle_too_close("joining")
            return
    time.sleep(0.6)
    invalidate_frame()
    if caps_prompt_visible():       # it drew after the last Enter: it is answered, not left sitting on Yes
        S.caps_interrupt = True
        caps_prompt_step()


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
    S.last_selected_public_name = name
    return p


MAX_LIST_ROWS = 14             # Downs while reading the list (stops earlier at the end of the list)
LIST_VERIFY_RETRIES = 2        # selected row isn't the intended event: Left, Up x10, read the list again (this often)
LIST_CONFLICT_LIMIT = 2        # map scan and list disagree this many times in a row -> trust the list
S.list_conflicts = 0             # such disagreements in a row so far
S.last_joined_kind = None        # kind of the row join_event_keyboard actually joined


def read_list_row():
    """
    The selected row of the open event list: (row type, kind, signature). Waits up to ~1s for its icon.
    signature tells rows apart, so the end of the list (Down no longer moves) can be spotted.
    """
    S.last_selected_public_name = None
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
    S.last_joined_kind = None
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
            S.list_conflicts += 1
            if S.list_conflicts < LIST_CONFLICT_LIMIT:
                logger.warning(f"The map shows a {PRIORITY_LABELS[scan_best]}, but the best row on the list reads "
                               f"as a {PRIORITY_LABELS[target]}. Not joining a worse event; reading again.")
                return None
            logger.warning(f"The list still has no {PRIORITY_LABELS[scan_best]} row after {S.list_conflicts} reads. "
                           f"Going with the list: {PRIORITY_LABELS[target]}.")
        if attempt == 0:
            S.list_conflicts = 0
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
                S.last_joined_kind = target
                note_join_attempt(target, (S.last_selected_public_name if row == "public" else None)
                                  or last_list_names.get(target_downs) or S.last_scan_name)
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
        apply_loading_result(S.loading_ctx.observe(loading, words))
    except Exception:
        logger.exception("Loading screen event check failed (carrying on).")


def joined_without_loading():
    """A join that was already loaded in by the first look: the event is the one the bot joined."""
    try:
        apply_loading_result(S.loading_ctx.finish_unseen())
    except Exception:
        logger.exception("Loading screen event check failed (carrying on).")


def apply_loading_result(res):
    """
    The loading context decided which event we are loading into (or that it isn't one):
      log it; the card naming a different event than the one we meant to join wins (joined kind, name, tier,
      seasonal followthrough / Head Hunt tracking follow it); 'not an event' changes nothing.
    """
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
    if res["how"] == "card" and (res["mismatch"] or S.joined_priority is None or S.joined_priority != kind):
        if S.joined_priority is not None and S.joined_priority != kind:
            logger.info(f"Event type from the card: {PRIORITY_LABELS.get(kind)} (was {PRIORITY_LABELS.get(S.joined_priority)}).")
        S.joined_priority = kind
        S.last_scan_name = norm_text(res["event"])
        note_event_tier(kind)
    note_event_activity()
    if kind == 0 and S.seasonal_active is None and res["how"] == "card":
        seasonal_start(norm_text(res["event"]))
    if kind == 1:
        mark_head_hunt()


# --------------------------------------------------------------------------
# Head Hunt in progress
# --------------------------------------------------------------------------
def mark_head_hunt():
    """A Head Hunt was seen or joined just now."""
    S.head_hunt_open = True
    S.head_hunt_seen_at = time.time()


def end_head_hunt(why):
    """The Head Hunt is over. `why` goes in the log."""
    if S.head_hunt_open:
        logger.info(f"Head Hunt over ({why}).")
    S.head_hunt_open = False


def head_hunt_in_progress():
    """True while a Head Hunt was seen within the last HEAD_HUNT_OPEN_TIMEOUT seconds and hasn't ended."""
    return S.head_hunt_open and (time.time() - S.head_hunt_seen_at) < HEAD_HUNT_OPEN_TIMEOUT


# --------------------------------------------------------------------------
# +Homelander in a private world
# --------------------------------------------------------------------------
def private_watch_due():
    """True when the starred friend, last seen on a private server, may be looked at again and no seasonal event is on."""
    return (S.homelander_private and S.seasonal_active is None and not S._in_private_watch
            and private_recheck_wait() == 0)


def private_recheck_wait():
    """Seconds until +Homelander, last seen on a private server, may be looked at again (0: now, or not private)."""
    if not S.homelander_private:
        return 0
    return max(0, int(PRIVATE_RECHECK_SECONDS - (time.time() - S.last_private_watch)))


def skip_private_look(why):
    """True (and nothing is opened) while +Homelander is on a private server and his next look isn't due."""
    left = private_recheck_wait()
    if not left:
        return False
    if time.time() - S._private_skip_logged >= 60:
        S._private_skip_logged = time.time()
        logger.info(f"+Homelander is on a private server: not looking for him ({why}). Next look in {left}s; "
                    "events as normal.")
    return True


def private_homelander_watch(reason):
    """His look is due: look at +Homelander again. Online ('(Online)' = another world) -> friend_join joins him;
    still private -> the next look is PRIVATE_RECHECK_SECONDS away. A look that couldn't open the menu counts too."""
    S._in_private_watch = True
    try:
        logger.info(f"+Homelander was on a private server. Looking for him again ({reason}).")
        friend_join(stop_if_missing=False, hop_if_missing=False)
    finally:
        S._in_private_watch = False
        if S.homelander_private:
            S.last_private_watch = time.time()


def loading_just_cleared(loading):
    """True once, on the first loop after a loading screen has gone."""
    if loading:
        S.loading_seen = True
        return False
    if S.loading_seen:
        S.loading_seen = False
        return True
    return False


# --------------------------------------------------------------------------
# Seasonal event followthrough
# --------------------------------------------------------------------------


def seasonal_start(name):
    """A seasonal event was joined: follow it until it completes or fails."""
    now = time.time()
    name = name or "seasonal event"
    if S.seasonal_active is None or S.seasonal_active["name"] != name:
        S.seasonal_active = {"name": name, "started": now, "last_travel": now, "misses": 0}
        logger.info(f"Seasonal followthrough: following '{name}' until it completes or fails.")
    else:
        S.seasonal_active["last_travel"] = now
        S.seasonal_active["misses"] = 0


def seasonal_end(reason):
    """Stop following the seasonal event and don't join it again for SEASONAL_REJOIN_BLOCK seconds."""
    st = S.seasonal_active
    if st:
        seasonal_done[st["name"]] = time.time()
        logger.info(f"Seasonal followthrough over: '{st['name']}' {reason}. Not joining it again for {SEASONAL_REJOIN_BLOCK}s.")
    S.seasonal_active = None


def seasonal_map_step(words):
    """The map is open while following a seasonal event: join it again, and never anything else (not even a Head Hunt)."""
    st = S.seasonal_active
    priority, downs = scan_map(words)
    if priority == 0:
        st["misses"] = 0
        if too_close_blocked(0, S.last_scan_name or st["name"]):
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
    st = S.seasonal_active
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
    st = S.seasonal_active
    if st is None:
        return None
    now = time.time()

    outcome = seasonal_outcome(words)
    if outcome:
        logger.info(f"Seasonal followthrough: '{st['name']}' {outcome}.")
        event_stats.record(0, outcome, PRIORITY_LABELS[0], st["name"])
        seasonal_end(outcome)
        S.last_completed_handled = now  # so the generic Completed handler leaves the lingering banner alone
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
    if time.time() < S.vendor_ignore_until or not icon_exists(VENDOR_SYMBOL_ICON):
        return False
    return bool(find_icon_positions(VENDOR_SYMBOL_ICON, confidence=VENDOR_CONFIDENCE, grayscale=True))


def vendor_reset():
    """
    Vendor symbol on the map: M (close), M (open), Up, Z, Up x10. The list position is then considered reset.
    If the symbol keeps coming back after VENDOR_RESET_MAX resets it is ignored for a while, so a symbol that Z
    cannot remove can not cause an endless reset loop. Returns True if the reset was done.
    """
    now = time.time()
    vendor_reset_times[:] = [x for x in vendor_reset_times if now - x < VENDOR_RESET_WINDOW]
    if len(vendor_reset_times) >= VENDOR_RESET_MAX:
        S.vendor_ignore_until = now + VENDOR_IGNORE_SECONDS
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
                if S.seasonal_active is not None:
                    return seasonal_map_step(words)
                return map_step(events, words)
            continue
        if op_ready(op) and op_may_run(op, current) and map_operation(op, events, words):
            return True
    if S.seasonal_active is not None:  # following a seasonal event: that, and nothing else, whatever else is listed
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
        if not S.team_check_pending and friend_team_seek_due():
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
    """We are certainly in the game world."""
    S.in_game_confirmed = True


def reset_unknown_screen():
    """A screen was recognised: the count of unknown ones starts again."""
    S.unknown_screen_count = 0


UNKNOWN_SCREEN_GUARD_AT = 1   # unrecognised screens in a row (the map would not open) before the screen guard steps in


def settle_to_world(purpose, allow=(), timeout=None):
    """screen_guard: get out of whatever is on screen (loading, title screen, menus, prompts ...) to the normal game
    view. True when there. Never raises, never hangs; see screen_guard.py."""
    import screen_guard
    kw = {} if timeout is None else {"timeout": timeout}
    return screen_guard.settle(sys.modules[__name__], purpose, allow=allow, **kw)


def note_unknown_screen(words):
    """The map will not open and nothing on screen is recognised: the screen guard walks out of it (Tab / Esc one at
    a time, looking after each); after a few loops, save evidence to look at."""
    S.unknown_screen_count += 1
    if S.unknown_screen_count >= UNKNOWN_SCREEN_GUARD_AT:
        if settle_to_world("an unrecognised screen", timeout=240):
            S.unknown_screen_count = 0
            return
    if S.unknown_screen_count < UNKNOWN_SCREEN_LOOPS:
        return
    logger.warning(f"Unrecognised screen for {S.unknown_screen_count} loops (the map will not open). OCR words: {words}")
    if time.time() - S.last_unknown_shot >= UNKNOWN_SHOT_COOLDOWN:
        S.last_unknown_shot = time.time()
        try:
            os.makedirs(paths.state("debug"), exist_ok=True)
            path = os.path.join(paths.state("debug"), time.strftime("unknown_screen_%Y%m%d_%H%M%S.png"))
            game_io.screenshot().save(path)
            logger.warning(f"Saved a screenshot of the unrecognised screen to {path}")
        except Exception as e:
            logger.error(f"Could not save the debug screenshot: {e}")


def tab_continue_step():
    """'Tab) CONTINUE' (selected or not): press Tab, assume the next screen is the main menu, and treat it as such."""
    logger.info("Tab) CONTINUE on screen. Pressing Tab and treating the next screen as the main menu.")
    inputs.press("tab", 0.1)
    time.sleep(3)  # let the main menu come up
    return title_screen_join()


# via_map: the open social menu was opened from the map, so closing it has a map to close too.
_social = {"via_map": False}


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


def team_check():
    """
    Once after the bot starts, in game: if no team of ANY type is showing (see player_on_team), create one.
    On the Public Teams page: Enter, Right x4, Down x1, Left x1, Enter.
    """
    if not any(icon_exists(i) for i in (PLAYER_ON_TEAM_ICON, PLAYER_TEAM_BONUS_ICON)):
        logger.warning("No PlayerOnTeam / PlayerTeamBonus image in the icons folder: relying on the OCR bonus read only.")

    if player_on_team():
        logger.info("Player is on a team. Continuing as normal.")
        S.team_check_pending = False
        return True

    if not world_ready("creating a team"):   # the HUD panel is missing on a loading screen too: not proof of no team
        return True
    if S.team_check_attempts == 0 and team_friend_names() and friend_team_seek("before creating a team"):
        S.team_check_pending = False             # on a friend's public team: no team of our own needed
        return True
    S.team_check_attempts += 1
    logger.info(f"Player is not on a team. Creating one (attempt {S.team_check_attempts}).")
    if not open_public_teams_tab():
        close_friends_menu()
        if S.team_check_attempts >= TEAM_CHECK_MAX_ATTEMPTS:
            logger.warning("Could not reach the Public Teams page to create a team. Giving up on the team check.")
            S.team_check_pending = False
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
        S.team_check_pending = False
        return True

    # Panel not showing. The Pip-Boy map may be open on top of the HUD (a Tab press can open it): close it with M.
    # Only if it really is open, because M on a closed map would open it.
    if map_visible() or camp_slots_text(read_screen_words()):
        logger.info("Team panel not visible and the map is open. Pressing M to close it.")
        close_map()
        if player_on_team():
            logger.info("Team created: the team panel shows once the map is closed.")
            S.team_check_pending = False
            return True

    S.team_create_failures += 1
    if S.team_create_failures >= TEAM_CREATE_MAX_FAILURES:
        logger.warning("Team panel still not visible after creating the team again. Ignoring the team check from now on.")
        S.team_check_pending = False
    else:
        logger.warning("Team panel not visible after creating the team. Will check once more.")
    return True


MAIN_MENU_WAIT = 6           # seconds to wait for the main menu to come up (after Tab) CONTINUE)
PLAY_SELECT_WAIT = 8         # seconds to wait for the play select screen after Enter on PLAY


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
    S.loading_ctx.note_intent(None, None, "title")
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
    S.friends_list_at_top = False
    if not go_to_friends_tab():
        close_friends_menu()
        logger.warning("Main menu: could not get onto the Friends tab. PLAY instead.")
        return False
    if not starred_on_screen():
        reset_friends_selection()
    state = read_homelander_state()
    name = (S.star_target or {}).get("name") or stars[0]
    if not star_joinable(state):
        logger.info(f"Main menu: {name} is {STATE_WORDS.get(state, 'not online')}. Closing the social menu, "
                    "PLAY / Adventure instead.")
        close_friends_menu()
        return False
    logger.info(f"Main menu: {name} is {'online' if state == 'online' else 'on a private server'}. Joining his "
                "world from the main menu.")
    if select_and_join_star(private=state == "visiting"):      # loading: confirmed in game like any join of his (confirm_homelander_join)
        return True
    logger.warning(f"Main menu: joining {name} didn't load. PLAY / Adventure instead.")
    close_friends_menu()
    return False


# A friend's read state in words, for the log.
STATE_WORDS = {"same_server": "in a server with no status", "visiting": "in a private world", None: "offline"}


def play_select_join():
    """
    On the play select screen: ADVENTURE, Enter, then look for the loading screen. If loading shows up we
    remember that we came from the title screen, so +Homelander gets checked once we are in game
    (see title_join_friend_check).
    """
    logger.info("Play select screen confirmed.")
    S.loading_ctx.note_intent(None, None, "title")
    if not select_adventure():
        logger.warning("Play select: could not get ADVENTURE selected. Will retry.")
        return True
    logger.info("Play select: ADVENTURE selected. Enter.")
    inputs.press("enter", 0.1)
    time.sleep(1)

    if wait_after_join():
        S.title_join_pending = True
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
    S.title_join_pending = False
    logger.info("Started from the title screen. Checking the social menu for the starred friend.")
    if checked_wait(5, "Title join settle", waiting_for_load=False) == "handled":  # let the world settle (checked halfway)
        S.title_join_pending = True   # something needed handling first: do the friend check on the next loop
        return True
    return startup_star_check(hop_if_missing=True)


def mark_star_confirmed(name):
    """A starred friend is in OUR world: the start-up team creation may go ahead."""
    if not S.star_confirmed:
        S.star_confirmed = True
        if S.team_check_pending:
            logger.info(f"Starred friend {name} confirmed in our world. The team can be created now.")


def star_recheck_due():
    """True when the team still waits for the starred friend and it is time to look for them again."""
    return (S.team_check_pending and not S.star_confirmed and not S.homelander_join_pending
            and time.time() - S.last_star_check >= STAR_RECHECK_SECONDS and not private_recheck_wait())


# --------------------------------------------------------------------------
# Operations priority (operations.py): what the bot does FIRST when several things are waiting.
# The player orders Events / Follow Rabbit / Teams / Housekeeping / Scrapping. A joinable event is "waiting" until a
# map scan shows none (or the bot is inside one: then it is downtime for everything below it). The bot drops to the
# highest ranked operation that has work; a LOCKED operation with work is finished first, whatever its rank.
# --------------------------------------------------------------------------
NO_EVENT_GRACE = 150      # s: after a map with nothing to join, events are not "waiting" for this long
S.last_no_event = 0.0       # when the map last had nothing to join (0 = not in this world / not since an event)
S.current_words = []        # the words of the screen being handled (so readiness checks can see the event HUD)
S._arbiter = None                 # the operations.Arbiter, made by arbiter()


def note_no_event():
    """The map has no joinable event: it is downtime until something shows up."""
    S.last_no_event = time.time()


def forget_no_event():
    """Events count as waiting again (a new world, or the last empty map is out of date)."""
    S.last_no_event = 0.0


def in_event_now(words=None):
    """Inside an event (joined one and not out yet), or the event HUD / a Head Hunt is on screen."""
    if S.joined_priority is not None:
        return True
    words = words if words else S.current_words
    return bool(words) and bool(is_head_hunt(words) or "event" in words or "event:" in words)


def event_waiting(words=None):
    """A joinable event is up and not joined yet: assumed until a map scan says otherwise."""
    return not in_event_now(words) and not (S.last_no_event and time.time() - S.last_no_event <= NO_EVENT_GRACE)


def op_ready(op):
    """Does this operation have work right now? (cheap checks only; the handlers do the real work)"""
    try:
        if op == "events":
            return event_waiting()
        if op == "rabbit":
            return bool(S.title_join_pending or S.startup_star_pending or S.homelander_join_pending or private_watch_due()
                        or (S.team_check_pending and not S.star_confirmed and star_recheck_due()))
        if op == "teams":
            return bool((S.team_check_pending and S.star_confirmed) or (not S.team_check_pending and friend_team_seek_due()))
        if op == "housekeeping":
            return bool(emote_scan_due() or friend_icon_pass_due() or boost_attention_due())
        if op == "scrapping":
            return bool(auto_scrap_due() or auto_scrap["active"])
    except Exception:
        return False
    return False


def arbiter():
    """The operations.Arbiter that decides what runs first, made on first use."""
    if S._arbiter is None:
        import operations
        S._arbiter = operations.Arbiter(ready=op_ready, event_waiting=event_waiting, in_event=in_event_now)
    return S._arbiter


def op_may_run(op, words=None):
    """May this operation start / continue now? (higher ranked work and locks decide; see operations.Arbiter)"""
    if words:
        S.current_words = words
    return arbiter().may_run(op)


def op_ran(op):
    """Tell the arbiter this operation just did something."""
    arbiter().ran(op)


def op_locked(op):
    """True when the player locked this operation in on the Operations box."""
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
        if op == "teams" and not S.team_check_pending and friend_team_seek_due() and op_may_run("teams", words):
            op_ran("teams")
            friend_team_seek("no friend on our team (while in an event)")
            return True
        if op == "housekeeping" and boost_attention_due() and op_may_run("housekeeping", words):
            op_ran("housekeeping")
            return boost_look()
    return False


def startup_due():
    """A start-up step is waiting. They all use the social menu, so the map has to be closed for them."""
    return bool(S.title_join_pending or S.startup_star_pending
                or (S.team_check_pending and (S.homelander_join_pending or S.star_confirmed or star_recheck_due())))


def startup_star_check(hop_if_missing=False):
    """
    Read the starred friend's state on the Friends list and act on it BEFORE any team is created:
      in our world          -> confirmed: the team is created next
      online in another one -> join him; the team waits until he is confirmed in our world after the load
      private / offline     -> no team yet; looked at again every STAR_RECHECK_SECONDS (offline + hop_if_missing:
                               the friend world join protocol, as before)
    """
    S.startup_star_pending = False
    S.last_star_check = time.time()
    stars = starred_names()
    if not stars:
        mark_star_confirmed("(none starred)")
        return False
    logger.info(f"Start-up check: where is {', '.join(stars)}? (before creating a team)")
    for _ in range(3):
        if open_friends_tab():
            state = read_homelander_state()     # 'same_server' marks him confirmed
            if state != "same_server" and S.team_check_pending:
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
    if not startup_due():
        return False
    if words is not None and loading_now(words):
        return False
    if S.team_check_pending and S.homelander_join_pending:
        return confirm_homelander_join()          # a join that is already under way: finish it

    def mine(op):
        """May this operation's part of the start-up run now?"""
        return only in (None, op) and op_may_run(op, words)

    if S.title_join_pending:   # the title screen join finished loading: we are in the world
        if not mine("rabbit"):
            return False
        op_ran("rabbit")
        note_in_game()
        return title_join_friend_check()
    if not S.in_game_confirmed:   # not sure we're in the world yet: the next map opening confirms it
        return False
    if S.startup_star_pending:
        if not mine("rabbit"):
            return False
        op_ran("rabbit")
        return startup_star_check()
    if S.team_check_pending:
        if S.star_confirmed:
            if not mine("teams"):
                return False
            op_ran("teams")
            return team_check()
        if star_recheck_due():
            if not mine("rabbit"):
                return False
            op_ran("rabbit")
            return startup_star_check()
        if time.time() - S._star_wait_logged > 60:
            S._star_wait_logged = time.time()
            logger.info("Team not created yet: waiting until the starred friend is confirmed in our world.")
    return False


# --------------------------------------------------------------------------
# Screen text
# --------------------------------------------------------------------------
POST_JOIN_WAIT = 20  # seconds


def read_screen_words():
    """OCR the whole game window: its words, lower case. Every call also looks for an event completion."""
    invalidate_frame()
    words = read_words_fast().split()
    note_completion_seen(words)   # every read looks for a finished event, whatever the bot is doing at the time
    return words


# An "Event Completed" banner can come up while the bot is busy with something else (waiting after a join, a
# loading check, the social menu ...). Every screen read looks for it; one seen is handled at the start of the next
# loop (stats, the completed emote, the map for the next event), even if the banner has gone by then.
S.pending_completion = None          # {"t": when seen, "words": [...]}
PENDING_COMPLETION_MAX_AGE = 90     # older than this: the moment has passed, dropped


def note_completion_seen(words):
    """Keep a completion banner found in these words for the next loop (see S.pending_completion)."""
    if S.pending_completion is not None or time.time() - S.last_completed_handled < COMPLETED_COOLDOWN:
        return
    if completion_banner(words):
        S.pending_completion = {"t": time.time(), "words": list(words)}
        logger.info("Event completed banner seen: handled at the start of the next loop.")


def take_pending_completion():
    """The completion banner seen earlier, if still fresh (cleared either way)."""
    pc, S.pending_completion = S.pending_completion, None
    if pc and time.time() - pc["t"] <= PENDING_COMPLETION_MAX_AGE:
        return pc
    return None


def loading_now(words=None):
    """Loading screen detected by image first, then by OCR text."""
    if loading_icon_present():
        return True
    if words is None:
        words = read_screen_words()
    return is_loading(words)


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


# Looks for the loading screen after a join, about a second apart.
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
    logger.info(f"{label}: halfway check, still loading={loading}.")
    logger.debug(f"{label}: halfway check words: {words[:25]}")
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
        if S.pending_completion is not None and not r["loading"]:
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
        logger.debug(f"Post-join OCR words: {words}")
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
                and not S.fast_travel_friend_checked and fast_travel_friend_check()):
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


def close_friends_menu():
    """Close the social menu, verifying by the tab images. Only presses while it is still open."""
    S.friends_list_at_top = False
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


def reset_friends_selection():
    """On the Friends tab: Right, Left puts the selection back at the top of the list."""
    inputs.arrow("right")
    time.sleep(0.5)
    inputs.arrow("left")
    time.sleep(0.5)
    S.friends_list_at_top = True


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


def note_friend_reading(raw_name, state):
    """A Friends-list row / team panel name was read: if it is one of the Friends tab's friends (OCR spelling
    forgiven), note what state they were in for the Control Panel. Never raises."""
    try:
        n = norm_friend_name(raw_name)
        if len(n) < FRIEND_NAME_MIN_LEN:
            return
        # Stricter than same_friend: the whole list goes by here, and "Friend03" must not be taken for "Friend05".
        best, score = None, 0.0
        for f in S.friends_config:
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
    if friends is None:
        return
    clean = []
    for f in friends:
        name = str(f.get("name", "")).strip()
        if len(norm_friend_name(name)) >= FRIEND_NAME_MIN_LEN:
            clean.append({"name": name, "star": bool(f.get("star")), "heart": bool(f.get("heart")),
                          "follow": bool(f.get("follow")), "private": f.get("private", True) is not False,
                          "emotes": [str(e) for e in (f.get("emotes") or []) if e]})
    S.friends_config = clean
    friend_board.track([f["name"] for f in S.friends_config])
    if follow_from_main_menu():
        logger.info(f"Follow from Main Menu: ON. On the main menu the bot looks for {starred_names()[0]} in the "
                    "social menu first (PLAY / Adventure if he isn't online).")
    logger.info(f"Starred (join first): {starred_names() or 'none'}. Hearted (join if no star is online): "
                f"{[f['name'] for f in S.friends_config if f['heart']] or 'none'}.")


def joins_private(name, listed_only=False):
    """The Friends tab's key switch for this friend: join them on a private server too (on by default). A friend not
    on the Friends tab counts as on, unless listed_only (the friend world hop joins only listed friends there)."""
    entry = next((f for f in S.friends_config if friend_in([f["name"]], name)), None) if name else None
    if entry is None:
        return not listed_only
    return entry.get("private", True)


def star_joinable(state):
    """The starred friend just read (star_target) may be joined: online in another world, or on a private server
    with their 'join on a private server' key on."""
    return state == "online" or (state == "visiting" and joins_private((S.star_target or {}).get("name")))


def follow_from_main_menu():
    """The Friends tab's 'Follow from Main Menu?' switch, on the top starred friend."""
    top = next((f for f in S.friends_config if f["star"]), None)
    return bool(top and top.get("follow"))


def starred_names():
    """Starred friends as typed in the Control Panel, in list order (= join order)."""
    return [f["name"] for f in S.friends_config if f["star"]]


rabbit_last = {"state": "unknown"}     # the starred friend's last read state (see live_status.rabbit_labels)
_KEEP = object()


def post_rabbit(state=_KEEP, finding=False):
    """Tell the Control Panel about the starred friend: "Rabbit Status: ★ name [Online] [Joining]". Never raises.
    state: a new read ('online' / 'same_server' / 'visiting' / None = offline / 'unknown'); omitted = the last one."""
    try:
        if state is not _KEEP:
            rabbit_last["state"] = state
        names = starred_names()
        name = ((S.star_target or {}).get("name") if S.star_target else None) or (names[0] if names else None)
        live_status.post_rabbit(name, rabbit_last["state"] if names else "unknown",
                                joining=bool(S.homelander_join_pending), finding=bool(finding))
    except Exception:
        log_once.note(logger, "post-rabbit", "Couldn't post Rabbit Status to the Control Panel", exc_info=True)


def hearted_norms():
    """Hearted friends' normalised names."""
    return [norm_friend_name(f["name"]) for f in S.friends_config if f["heart"]]


def read_selected_friend_row():
    """[(name, state), ...] read from the selected Friends row (both OCR polarities), or [] if no row is selected."""
    box = selected_row_box()
    if not box:
        return []
    S.last_row_box = box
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


def scan_friend_list(force=False):
    """
    The Friends tab is open: read the WHOLE list, page by page. [(index from the top, normalised name, state)] in
    list order; state 'online' (another world) / 'visiting' (private) / 'same_server' / 'other'. Every friend read is
    noted for the Control Panel's Friends tab statuses.
    """
    c = _friend_list_cache
    if not force and c["rows"] is not None and time.time() - c["t"] < FRIEND_LIST_CACHE_SECONDS:
        return list(c["rows"])
    if not S.friends_list_at_top:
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
        S.friends_list_at_top = False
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
    if not S.friends_list_at_top:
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
            S.friends_list_at_top = False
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
S._icon_geom = None              # (inset, top, side) of the icon inside a row, from the last selected row measured


def friend_list_rows(names):
    """
    The visible Friends-list rows whose icon is the saved icon of one of `names`: [{"offset", "box", "who"}], top to
    bottom. offset = rows below (+) / above (-) the selected row, box = (left, top, w, h) of the row in screen
    coordinates, who = normalised names whose icon it is (more than one when they share an avatar).
    [] when nothing is selected, no icon is saved yet for these friends, or the feature is off.
    """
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
    geom = geom or S._icon_geom
    if geom is None:
        return []
    S._icon_geom = geom
    rows = []
    for offset, box, icon in friend_icons.visible_row_icons(frame, bar, geom, origin=GAME_REGION[:2]):
        who = [n for n, _ in friend_icons.candidates(icon, known)]
        if who:
            rows.append({"offset": offset, "box": box, "who": who})
    return rows


def icon_row_text_box(box):
    """(left, top, w, h) of the part of a row that holds its name and status: everything left of the icon."""
    left, top, w, h = box
    inset, _, side = S._icon_geom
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
    key = norm_friend_name(name)
    for _ in range(abs(offset)):
        inputs.arrow("down" if offset > 0 else "up")
        time.sleep(0.25)
    S.friends_list_at_top = False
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
S.last_friend_icon_pass = 0.0     # when friend_icon_pass last ran
S._in_icon_pass = False           # friend_icon_pass is running: it may cut icons whatever else is due
S.last_row_box = None                  # (left, top, w, h), screen coordinates, of the selected row bar last read
S.row_geometry = None                  # (left, w, h) of a list row: for rows that are not selected (no bar to measure)


def tracked_friends():
    """[(name as typed in the Control Panel, normalised name)] of every friend in the Friends box."""
    return [(f["name"], norm_friend_name(f["name"])) for f in S.friends_config if norm_friend_name(f["name"])]


def friend_icon_work_allowed():
    """False while the bot is starting up (title screen join, starred friend check, team creation): joining first."""
    return bool(FRIEND_ICONS_ENABLED and not (S.title_join_pending or S.startup_star_pending or S.homelander_join_pending
                                              or S.team_check_pending))


def friend_icon_pass_due():
    """True when the Friends list should be opened just to refresh the friends' icons."""
    if not friend_icon_work_allowed() or S._in_icon_pass or not tracked_friends():
        return False
    missing = any(friend_icons.icon_path(n) is None for n, _ in tracked_friends())
    wait = FRIEND_ICON_RETRY_SECONDS if missing else FRIEND_ICON_RECHECK_SECONDS
    return time.time() - S.last_friend_icon_pass >= wait


def note_friend_icons(rows, done):
    """`rows` = [(name, state)] just read from the SELECTED Friends row: cut out the icon of the tracked friend it
    is (once per friend per scan, and not again within FRIEND_ICON_NOTE_GAP seconds)."""
    if not (S._in_icon_pass or friend_icon_work_allowed()) or S.last_row_box is None:
        return
    left, top, w, h = S.last_row_box
    S.row_geometry = (left, w, h)
    for name, key in tracked_friends():
        if key in done or time.time() - _icon_noted.get(key, 0.0) < FRIEND_ICON_NOTE_GAP:
            continue
        if any(same_friend(n, key) for n, _ in rows):
            done.add(key)
            capture_friend_icon(name, S.last_row_box, selected=True)


def capture_visible_friend_icons():
    """Friends whose name pictures (icons/friends/...) are on screen right now: their row is cut out whether it is
    selected or not (rows are all the same size, measured from a selected one). Returns how many were cut."""
    if S.row_geometry is None:
        return 0
    left, w, h = S.row_geometry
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
    S.last_friend_icon_pass = time.time()
    S._in_icon_pass = True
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
        S._in_icon_pass = False


def select_friend_row(index, name):
    """Put the selection on the starred friend found `index` Downs from the top. True once it is selected."""
    norm = norm_friend_name(name)
    reset_friends_selection()
    for _ in range(index):
        inputs.arrow("down")
        time.sleep(0.25)
    S.friends_list_at_top = index == 0
    time.sleep(FRIEND_ROW_STEP_WAIT)
    if any(same_friend(n, norm) for n, _ in read_selected_friend_row()):
        return True
    logger.info(f"{name} is not at list position {index} any more. Looking for them again.")
    forget_friend_list()
    hit = find_and_select_friend(norm)          # leaves them selected
    return bool(hit and hit[0] == "online")


def read_homelander_state():
    """
    State of the starred friends, combined: 'same_server' if ANY starred friend is in our server, else 'online' for
    the first starred friend (list order) online in another server, else 'visiting', else None.
    The friend it is about is left in star_target. With only +Homelander starred this is exactly the image check.
    """
    S.star_target = None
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
                S.star_target = {"name": n, "kind": states[n][1], "index": states[n][2],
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
    """We are loading into another world: forget everything that belonged to the last one."""
    S.server_since = time.time()
    forget_no_event()                      # a new world: events first again, whatever the last map said
    S.star_confirmed = not starred_names()   # a new world: the starred friend has to be seen in it again
    if rabbit_last["state"] == "same_server":
        post_rabbit("unknown")             # he was in the world we just left
    forget_too_close("new server")
    S.seasonal_active = None         # a seasonal / head hunt event belongs to one server
    S.head_hunt_open = False
    S.tier4_since = None             # a new server starts a fresh tier-4 run
    S.tier4_check_suppressed = False


def note_event_activity():
    """We are in, or just joined, an event: the world hop clock starts again."""
    S.last_event_activity = time.time()
    S.in_game_confirmed = True  # inside / joining an event: definitely in the game world


def friend_hop_allowed():
    """The first hop of a session goes straight away. After that, only once this server has been event-less long enough."""
    if not friend_memory["joined"]:
        return True
    idle = time.time() - max(S.server_since, S.last_event_activity)
    if idle >= FRIEND_HOP_AFTER_SECONDS:
        return True
    logger.info(f"+Homelander still not online, but only {idle:.0f}s without events here "
                f"(hops after {FRIEND_HOP_AFTER_SECONDS}s). Staying.")
    return False


def join_selected_friend(name):
    """The selected row is an online friend in another world: Enter, Up x5, Enter x2, then the loading check."""
    logger.info(f"Joining friend {name!r}: Enter, Up x5, Enter x2.")
    S.loading_ctx.note_intent(None, None, "friend")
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
    online = [(i, n) for i, n, st in rows
              if st == "online" or (st == "visiting" and joins_private(n, listed_only=True))]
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
    S.homelander_join_pending = False
    post_rabbit()
    if head_hunt_seen:
        wipe_friend_memory("Head Hunt seen after joining +Homelander")
        return True
    if checked_wait(5, "Homelander join settle", waiting_for_load=False) == "handled":  # let the world settle (checked halfway)
        S.homelander_join_pending = True   # something needed handling first: confirm on the next loop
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
    S.last_friend_check = time.time()
    S.fast_travel_friend_checked = True  # we ARE the fast travel now; don't re-check mid-travel
    if skip_private_look("friends list check"):
        S.last_homelander_state = "visiting"
        return True
    logger.info("Checking friends list for +Homelander.")

    if not open_friends_tab():
        close_friends_menu()
        return True
    return join_homelander_from_open_menu(read_homelander_state(), stop_if_missing, hop_if_missing)


def join_homelander_from_open_menu(state, stop_if_missing=True, hop_if_missing=False):
    """The social menu is open on the Friends tab and +Homelander's state is known: act on it."""
    S.last_friend_check = time.time()
    S.fast_travel_friend_checked = True
    S.last_homelander_state = state

    # Private / offline and the Auto Scrap Bot is about to run: no friend world hop, no stop. Scrap while he's away.
    if not (star_joinable(state) or state == "same_server") and auto_scrap["pending"] and not auto_scrap["active"]:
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

    if state == "visiting" and star_joinable(state):
        logger.info("+Homelander is on a private server and 'join on a private server' is on: joining him.")
        select_and_join_star(private=True)
        return True

    if state == "visiting":
        logger.info(f"+Homelander is on a private server: not joining him ('join on a private server' is off). Events as normal; he is looked at again "
                    f"in {PRIVATE_RECHECK_SECONDS // 60} min.")
        close_friends_menu()
        return True

    select_and_join_star()
    return True


def select_and_join_star(private=False):
    """
    Social menu open on the Friends tab, the starred friend (star_target) online: select his row, Enter, wait 1s,
    Enter. True if a loading screen / limbo follows (then homelander_join_pending, new server). False otherwise
    (the menu is closed).
    """
    target = S.star_target or {"name": "+Homelander", "kind": "image", "index": None,
                             "pools": friend_image_pools("+Homelander")}
    if target["kind"] == "image" and (private or not target["pools"]["selected"]):
        # found by picture, but there's no "selected" picture to stop on (none is made for a private row): find
        # the row by reading the list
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
        if not S.friends_list_at_top and not find_any(target["pools"]["selected"]):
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
    S.loading_ctx.note_intent(None, None, "friend")
    inputs.press("enter", 0.1)
    time.sleep(1)
    inputs.press("enter", 0.1)
    time.sleep(1)

    # success = loading or limbo
    if wait_after_join():
        logger.info("Joined +Homelander (loading / limbo detected).")
        S.homelander_join_pending = True  # confirmed later: Head Hunt seen, or him showing in our server
        post_rabbit()
        note_new_server()
        return True

    logger.warning("No loading or limbo after joining +Homelander.")
    close_friends_menu()
    return False


def reset_respawn_state():
    """The respawn is over."""
    S.respawn_active = False
    S.dying_only_loops = 0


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
    S.loading_ctx.note_intent(None, None, "respawn")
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
    S.respawn_active = True
    give_up, respawn, select_loc, dying = respawn_signals(words)

    if find_friend_tab():
        return respawn_pick_top_friend()

    if select_loc:
        S.dying_only_loops = 0
        logger.info("Select Respawn Location is open. Opening the social menu (Ctrl+Tab).")
        if not open_friends_tab(reset=False):   # respawn_pick_top_friend does its own Right, Left
            logger.warning("Social menu did not open from the respawn map, will retry next loop.")
            return True
        return respawn_pick_top_friend(on_friends_tab=True)

    if give_up:
        S.dying_only_loops = 0
        logger.info("'Give up' on screen. Pressing Tab.")
        inputs.press("tab", 0.1)
        time.sleep(1.5)
        return True

    if respawn:
        S.dying_only_loops = 0
        logger.info("'Respawn' on screen (no Give up). Pressing Space.")
        S.loading_ctx.note_intent(None, None, "respawn")
        inputs.press("space", 0.1)
        time.sleep(3)
        return True

    S.dying_only_loops += 1
    if S.dying_only_loops >= 3:
        S.dying_only_loops = 0
        logger.info("Critically Injured but no prompt readable. Pressing Tab.")
        inputs.press("tab", 0.1)
        time.sleep(1.5)
    else:
        logger.info("Critically Injured, waiting for the Give up / Respawn prompt.")
        time.sleep(2)
    return True


def log_completion_near_miss(words):
    """While waiting in a Head Hunt: say so (at most every 30s) if completion-like words are on screen but did not match."""
    toks = norm_text(" ".join(words)).split()
    near = [tok for tok in toks if completion_kind(tok)]
    if near and time.time() - S._last_near_miss_log > 30:
        S._last_near_miss_log = time.time()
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
    if S.emote_settings["completed"]:
        emote(S.emote_settings["completed"], "Event completed")
    elif not _wheel.get("no_completed_logged"):
        _wheel["no_completed_logged"] = True
        logger.info("Event completed: no 'Event completed' emote chosen (Control Panel > Emotes), so no emote.")


def party_favor_step(words):
    """
    'Your Party Favor' seen: heart emote (G, mouse wheel UP 1, left click). The text lingers, so it fires once per sighting:
    it is only armed again after the text has been gone for PARTY_FAVOR_REARM seconds.
    Returns True if the emote was played (the caller then returns, and the next loop carries on as normal).
    """
    now = time.time()
    gap = now - S.party_favor_last_seen
    S.party_favor_last_seen = now           # every sighting counts, so a text that stays up never re-triggers
    if gap < PARTY_FAVOR_REARM:
        return False
    emote(S.emote_settings["party_favor"], "'Your Party Favor' on screen")
    return True


# --------------------------------------------------------------------------
# Emote wheel: learned emotes (src/emote_wheel.py), picked per trigger. Not learned yet (or changed): emote() learns
# it first. No blind fixed scroll counts any more.
# --------------------------------------------------------------------------
EMOTE_LEARN_GAP = 120          # an emote needing an unlearned wheel learns it, but not more often than this
EMOTE_SCAN_RETRY = 600          # a scan that failed is tried again (in downtime) this much later
EMOTE_DEFAULTS = {
    "completed": [],                                             # empty = no emote on a completed event
    "rules": [{"when": "mischief night", "emotes": ["werewolf"]}],
    "party_favor": ["love"],
    "greet": ["love", "robot"],                                  # heart, then robot (in this order)
}
S.emote_settings = {}             # filled from EMOTE_DEFAULTS just below, and from the Control Panel by main()


def set_emote_settings(cfg):
    """Control Panel emote choices (missing keys keep the defaults)."""
    s = {k: (list(v) if k != "rules" else [dict(x) for x in v]) for k, v in EMOTE_DEFAULTS.items()}
    for k, v in (cfg or {}).items():
        if k == "rules" and isinstance(v, list):
            s["rules"] = [{"when": str(x.get("when", "")).strip(), "emotes": [str(e) for e in x.get("emotes", [])]}
                          for x in v if isinstance(x, dict) and str(x.get("when", "")).strip()]
        elif k in s and isinstance(v, list):
            s[k] = [str(e) for e in v]
    S.emote_settings = s


set_emote_settings(None)


def emote_rule_for(text):
    """The first emote rule whose "when" words are in this text, or None."""
    t = norm_text(text)
    for rule in S.emote_settings["rules"]:
        if rule.get("emotes") and norm_text(rule["when"]) in t:
            return rule
    return None


def friend_emotes(key):
    """A greeted friend's own emotes (Friends tab), by normalised name."""
    for f in S.friends_config:
        if same_friend(norm_friend_name(f["name"]), key):
            return list(f.get("emotes") or [])
    return []


def emote_scan_due():
    """Asked for in the Control Panel, or never learned / the wheel changed (then tried in downtime)."""
    if emote_scan_requested():
        return True
    if S.title_join_pending or S.startup_star_pending or S.homelander_join_pending or S.team_check_pending:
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
    for n in GREET_ALWAYS + [f["name"] for f in S.friends_config if f.get("heart") or f.get("star")]:
        key = norm_friend_name(n)
        if len(key) >= FRIEND_NAME_MIN_LEN:
            names.setdefault(key, n)
    return names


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
        for e in S.emote_settings["greet"]:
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


def map_team_peek():
    """
    The map is open, and the map hides the HUD team panel: a friend joining now would go unnoticed until the map
    closed (often a whole event later). If a greet is waiting, or the panel hasn't been seen for
    TEAM_MAP_PEEK_SECONDS, close the map, look, and greet. True if it closed the map (the next loop reopens it).
    """
    names = greet_names()
    tg = team_greet
    if not names or (S.team_check_pending and not tg["pending"]):   # nobody can join a team that doesn't exist yet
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
    if time.time() - S.last_completed_handled < COMPLETED_COOLDOWN:
        logger.info("Completed banner still on screen, waiting for it to clear.")
        time.sleep(3)
        return True
    S.last_completed_handled = time.time()
    S.pending_completion = None      # this is it: not handled a second time
    # Session stats: which kind finished. The banner names the event; else what we were in.
    banner_kind = classify_event(" ".join(words))[0] if words else None
    kind = banner_kind if banner_kind is not None else (1 if S.head_hunt_open else S.joined_priority)
    if kind is not None:
        event_stats.record(kind, "completed" if salute else "failed", PRIORITY_LABELS.get(kind, ""))
    end_head_hunt("completed / failed")
    S.events_finished += 1
    if salute:  # before anything else
        celebrate(words, event=S.last_scan_name)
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
    S.fast_travel_friend_checked = True
    if skip_private_look("fast travel"):
        return False
    state = homelander_status()
    logger.info(f"Fast travelling. +Homelander is: {state or 'private / not found'}.")
    if star_joinable(state):
        logger.info(f"+Homelander is {'online in another server' if state == 'online' else 'on a private server'}. "
                    "Cancelling fast travel and joining him.")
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
FRIEND_INVITE_MAX_AGE = 120      # an invite seen longer ago than this is not acted on any more
friend_team = {"last": 0.0, "invite": None, "dot_skip": {}}     # invite: {"name": .., "t": ..}


def team_friend_names():
    """{normalised name: display name} of hearted + starred friends (the ones whose teams the bot joins)."""
    out = {}
    for f in S.friends_config:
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
    """True when it is time to look for a friend's public team again."""
    return bool(team_friend_names()) and time.time() - friend_team["last"] >= FRIEND_TEAM_SEEK_SECONDS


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
        with open(paths.state("scrap_status.json"), "r", encoding="utf-8") as f:
            st = json.load(f)
        updated = float(st.get("updated", 0))
        if st.get("state") == "done" and time.time() - updated < AUTO_SCRAP_REARM_SECONDS:
            auto_scrap.update(armed=False, finished=updated)
            logger.info(f"A Scrap Bot run finished {int((time.time() - updated) // 60)} min ago: the Auto Scrap Bot "
                        "waits until the starred friend is back (or an hour has passed) before scrapping again.")
    except FileNotFoundError:
        pass                    # no Scrap Bot run yet
    except (OSError, ValueError, AttributeError) as e:
        logger.warning(f"Couldn't read the last Scrap Bot status: {e!r}")


def note_star_state(state):
    """Every starred friend read lands here. Private -> not chased until his next look is due; away (private /
    offline) -> the Auto Scrap Bot runs next."""
    S.homelander_private = state == "visiting" and not star_joinable(state)
    if S.homelander_private:
        S.last_private_watch = time.time()
    if not AUTO_SCRAP_ENABLED or not starred_names() or auto_scrap["settings"] is None:
        return
    if star_joinable(state) or state == "same_server":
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
    busy = ("a Head Hunt" if head_hunt_in_progress() else "a seasonal event" if S.seasonal_active is not None
            else "a friend join" if S.homelander_join_pending else "the respawn screen" if S.respawn_active else None)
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
    S.last_friend_check = time.time()
    logger.info(f"Scrap Bot: checking {', '.join(starred_names()) or 'the starred friend'} ({where}).")
    if not open_friends_tab(over_menu=(where == "while scrapping")):
        close_friends_menu()
        logger.info("Scrap Bot: the social menu didn't open. Carrying on scrapping.")
        return None
    state = read_homelander_state()
    close_friends_menu()
    if star_joinable(state) or state == "same_server":
        logger.info(f"Scrap Bot: starred friend is {star_state_label(state)}. Stopping the scrap run.")
        return "same_server" if state == "same_server" else "online"    # online = go and join him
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
    """The score_boost.BoostIO that drives the real game: frames, keys and the map."""
    io = score_boost.BoostIO()
    io.frame = lambda: (invalidate_frame(), sv.to_frame(grab_frame()))[1]
    io.press = lambda k: inputs.press(k, 0.1)
    io.arrow = lambda k: inputs.arrow(k)
    io.sleep = time.sleep
    io.map_open = map_visible
    io.open_map = open_map
    io.log = logger
    return io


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


def scan_map(words=None, daily=None, panel=None):
    """
    Best event on the open map list, by words. Returns (priority, downs) or (None, None).

    List order:
        Daily Op / Head Hunts / Seasonal Events / Mutated Events / Nuke Events / Public Events / Activities
    Priority order is Seasonal > Head Hunt > Mutated > Nuke > Other, so the best event is the
    first row after Daily Op (Down x1), EXCEPT a seasonal event, which sits one row lower when a
    Head Hunt is listed above it (only one Head Hunt can be active at a time).
    """
    if words is None:
        words = read_screen_words()
    # The same words scanned a moment ago (the operations check, joinable_event_on_map and map_step all ask about one
    # map read): the same answer, without a second icon search or log line.
    done = _scan_cache["result"]
    if (daily is None and panel is None and done is not None and done["words"] is words
            and time.time() - _scan_cache["t"] < SCAN_CACHE_MAX_AGE):
        S.last_seasonal_quoted_only, S.last_scan_seasonal_name, S.last_scan_name = done["state"]
        return done["answer"]
    # Re-used words (join paths) come with their World Activity panel read; fresh words need a fresh panel read.
    panel_cached = (panel is None and words is _scan_cache["words"] and _scan_cache["panel"] is not None)
    _scan_cache["t"], _scan_cache["words"] = time.time(), words
    text = strip_blocked_seasonals(" ".join(words))  # a seasonal event that already completed / failed does not count
    norm = norm_text(text)
    unq, qonly = seasonal_names(text)
    S.last_seasonal_quoted_only = bool(qonly) and not unq
    if S.last_seasonal_quoted_only:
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
        logger.info(f"World Activity panel: public event name {title!r} -> {p2} ({n2}).")
        logger.debug(f"World Activity panel text: {panel.strip()!r}")
    if better(p2, priority):
        priority, name = p2, n2
    S.last_scan_seasonal_name = name if priority == 0 else None
    S.last_scan_name = name
    logger.info(f"Map scan: priority={priority} ({name}) head_hunt={has_head} daily_op={daily}")
    downs = None if priority is None else (1 if daily else 0) + (1 if priority == 0 and has_head else 0)
    _scan_cache["result"] = {"words": words, "answer": (priority, downs),
                             "state": (S.last_seasonal_quoted_only, S.last_scan_seasonal_name, S.last_scan_name)}
    return priority, downs


def cancel_allowed():
    """True when the last cancelled fast travel is long enough ago to cancel another."""
    return (time.time() - S.last_fast_travel_cancel) >= FAST_TRAVEL_CANCEL_COOLDOWN


def cancel_fast_travel():
    """Press Escape and confirm the fast travel text went away."""
    S.last_fast_travel_cancel = time.time()
    logger.info("Pressing Escape to cancel fast travel.")
    inputs.press("esc", 0.1)
    time.sleep(2)
    S.joined_priority = None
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
    now = time.time()
    if S.fast_travel_since is None:
        S.fast_travel_since = now
    elif now - S.fast_travel_since > FAST_TRAVEL_MAX_WAIT:
        logger.warning("Fast travel text stuck on screen too long, ignoring it.")
        return None

    if S.joined_priority is not None and not S.fast_travel_friend_checked:
        if fast_travel_friend_check():
            S.fast_travel_since = None
            return True

    if (S.joined_priority is not None and cancel_allowed()
            and better_event_on_screen(words, S.joined_priority)):
        S.fast_travel_since = None
        cancel_fast_travel_and_rejoin()
        return True

    logger.info("Fast travelling, waiting.")
    time.sleep(2)
    return True


def reset_fast_travel_timer():
    """Not fast travelling: the next travel gets a full wait and its own friend check."""
    S.fast_travel_since = None
    S.fast_travel_friend_checked = False


def block_activity():
    """An Activity row got selected: reset the list with Tab, then check +Homelander and proceed as usual."""
    S.last_activity_block = time.time()
    S.joined_priority = None
    logger.warning("Never joining an Activity / Nuke Blast Zone. Pressing Tab to reset the list, then checking +Homelander.")
    inputs.press("tab", 0.1)
    time.sleep(1)
    # online -> join him, same server -> stay, private / not found -> run as normal (never stops the bot here)
    friend_join(stop_if_missing=False)


def finish_join(priority):
    """After the join Enters were sent: overweight check, wait for loading, seasonal confirmation."""
    if S.caps_interrupt:   # a caps prompt was answered during the Enters: not joined, rescan next loop
        S.caps_interrupt = False
        return
    if S.too_close_interrupt:   # "too close to fast travel": handle_too_close already set us up as in this event
        S.too_close_interrupt = False
        return
    if find_icon_positions(OVERWEIGHT_ICON):
        logger.error("Player overweight, cannot fast travel. Stopping bot.")
        okcheck()
        sys.exit(1)

    if not map_visible():
        logger.info("Map closed after join keys.")
        retravel = (priority == 0 and S.seasonal_active is not None
                    and S.seasonal_active["name"] == (S.last_scan_seasonal_name or "seasonal event"))
        if not retravel:   # the seasonal followthrough travels to the same event every 20s: count it once
            event_stats.record(priority, "joined", PRIORITY_LABELS.get(priority, ""),
                               S.last_scan_seasonal_name if priority == 0 else "")
        S.joined_priority = priority
        S.last_priority_check = time.time()
        note_event_activity()
        note_event_tier(priority)
        if priority == 0:  # seasonal: follow it through (also resets its repeat timer on every fast travel)
            seasonal_start(S.last_scan_seasonal_name)
        ok = wait_after_join(priority)
        if ok and private_watch_due():  # loading finished and +Homelander is in a private world: look again
            private_homelander_watch("loading finished")
            if S.homelander_join_pending:  # we left for his server
                return
        if ok and priority == 0 and S.joined_priority == 0:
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
    if time.time() - S.last_activity_block < ACTIVITY_COOLDOWN:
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
        finish_join(S.last_joined_kind if S.last_joined_kind is not None else best)
        return True
    if too_close_blocked(kind, S.last_selected_public_name):
        at_event_already(kind, S.last_selected_public_name, "told earlier we are too close to fast travel")
        return True
    logger.info(f"Joining the selected {PRIORITY_LABELS[kind]}.")
    note_join_attempt(kind, S.last_selected_public_name)
    press_join_enters()
    finish_join(kind)
    return True


def do_join(downs, priority):
    """Join the event `downs` rows below the top of the map's list, then follow the join through.

    priority is the kind the map scan expected; what was really selected wins (S.last_joined_kind).
    """
    S.fast_travel_friend_checked = False

    if time.time() - S.last_activity_block < ACTIVITY_COOLDOWN:
        logger.info("An Activity was just blocked, leaving the event list alone for a moment.")
        time.sleep(3)
        return

    result = join_event_keyboard(downs)
    if result is False:
        block_activity()
        return
    if result is None:  # nothing joined (vendor reset / list changed / list and map disagree): rescan
        return

    finish_join(S.last_joined_kind if S.last_joined_kind is not None else priority)   # what was really joined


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
    if priority is None or priority != 4:         # only plain public events; an Infestation (5) is not one
        S.tier4_since = None
        S.tier4_check_suppressed = False
        return
    if S.tier4_since is None:
        S.tier4_since = time.time()


def tier4_check_due():
    """True when only normal public events have run for TIER4_ONLY_CHECK_SECONDS and the starred friend may be looked
    for.
    """
    return (S.tier4_since is not None and not S.tier4_check_suppressed and not head_hunt_in_progress()
            and time.time() - S.tier4_since > TIER4_ONLY_CHECK_SECONDS)


def tier4_homelander_check():
    """
    Only tier 4 events for over a minute: see where +Homelander is (same checks as always).
      online in another server -> join him     in our server -> stay, and stop re-checking until the run breaks
      offline / private        -> friend world join protocol (TIER4_CHECK_HOPS), which has its own pacing
    The clock restarts, so the next check needs another full minute of tier 4 only.
    """
    # Make sure the current event is not a Head Hunt: if it is, finish it first. The run is broken, so the
    # loop carries on and the tier-4 check comes round again once only normal events are running.
    if is_head_hunt(read_screen_words()) or head_hunt_in_progress():
        mark_head_hunt()
        note_event_tier(1)
        logger.info("A Head Hunt is in progress: finishing it first. The tier 4 check waits.")
        return
    logger.info(f"Only tier 4 events for over {TIER4_ONLY_CHECK_SECONDS}s. Checking +Homelander.")
    S.tier4_since = time.time()
    S.last_homelander_state = "unchecked"
    friend_join(stop_if_missing=False, hop_if_missing=TIER4_CHECK_HOPS)
    if S.last_homelander_state == "same_server":
        S.tier4_check_suppressed = True
        logger.info("+Homelander is in our server: no more tier 4 checks until a better event shows up.")


def clear_joined_priority():
    """We are in no event."""
    S.joined_priority = None
    current_event.update(name=None, kind=None, how=None)


def priority_check_due():
    """True when it is time to look at the map for a better event. Never while Events is locked in."""
    if op_locked("events"):
        return False          # Events locked in: finish this one, no hopping to a better one
    return (time.time() - S.last_priority_check) >= PRIORITY_CHECK_INTERVAL


def current_event_priority(words):
    """Priority of the event we're in: from the HUD text and/or what we joined (best of both)."""
    p, _ = classify_event(" ".join(words))
    known = [x for x in (p, S.joined_priority) if x is not None]
    if head_hunt_in_progress():  # even if the HUD text was not read this loop
        known.append(1)
    return best_kind(known) if known else 4


def priority_check(current):
    """In an event (not a Head Hunt): look at the map and jump to a strictly higher priority event."""
    S.last_priority_check = time.time()
    logger.info(f"In a {PRIORITY_LABELS[current]}. Checking the map for a higher priority event.")
    if not open_map():  # open_map already confirmed the map: no second check
        return
    # Capture the map, then close it while the screen is read in the background: the map used to stay open for the
    # whole read (~2-3 s). If something better turns up the map is simply opened again.
    shot = game_io.screenshot(region=GAME_REGION)
    get_result = analyze_map_async(shot)
    close_map()
    boost_note_frame(sv.to_frame(shot))   # the same captured map, if a boost timer read is due
    try:
        words, daily = get_result()
    except Exception:
        logger.exception("Could not read the captured map. Staying.")
        return
    priority, downs = scan_map(words, daily=daily, panel=getattr(get_result, "panel", None))
    if better(priority, current) and too_close_blocked(priority, S.last_scan_name):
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
    """The map is open: join the best event on it, or use the quiet for a side task. Always True.

    icons: event icons already found on this map; words: its text if already read. Exits the bot when overweight.
    """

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
        if S.last_seasonal_quoted_only and join_current_selection():
            return True
        S.empty_map_scans += 1
        note_no_event()
        logger.info(f"No event on map (scan {S.empty_map_scans}/{EMPTY_SCANS_BEFORE_FRIEND_CHECK}).")
        if friend_icon_pass_due() and op_may_run("housekeeping", words):   # nothing to join: friend icons may be looked at
            op_ran("housekeeping")
            close_map()              # the social menu opens from the game view
            friend_icon_pass()
            return True
        if emote_scan_due() and op_may_run("housekeeping", words):         # nothing to join: learn the emote wheel
            op_ran("housekeeping")
            close_map()
            return emote_scan()
        if S.empty_map_scans >= EMPTY_SCANS_BEFORE_FRIEND_CHECK:
            S.empty_map_scans = 0
            logger.info("Nothing to join after repeated scans. Checking +Homelander.")
            close_map()  # leave the map so the social menu opens from the game view
            # Online elsewhere -> join him. Same server / private -> back to the loop, which reopens the map
            # and keeps scanning until an event is joined or the next run of empty scans checks him again.
            friend_join(hop_if_missing=True)
        else:
            time.sleep(2)
        return True

    S.empty_map_scans = 0
    if too_close_blocked(priority, S.last_scan_name):
        at_event_already(priority, S.last_scan_name, "told earlier we are too close to fast travel")
        return True
    logger.info(f"Joining {PRIORITY_LABELS[priority]} (Down x{downs}).")
    do_join(downs, priority)
    return True


# ---------------------------------------------------------------- one step: the rules, in order
# step() asks each rule in STEP_RULES, in order, whether it knows the screen. The first that does handles it and its
# result is step()'s (False: the game is gone; anything else: carry on). PASS = not this screen, ask the next rule.
# The ORDER is the logic: a rule only runs when every rule above it passed. tests/test_step_rules.py pins the orders
# that matter (they are explained where each rule is).
PASS = object()


class StepLook:
    """What this step has seen so far, for the rules below: the map check (map_state), the screen's words once read,
    and whether it is a loading screen (read late, once)."""

    def __init__(self):
        """Nothing seen yet: state / ev / words are filled by the map and read-the-screen rules."""
        self.state = self.ev = self.words = None
        self.loading = False


def _rule_game_window(look):
    """Bring the game to the front. When it can't be, game_unreachable() decides (False from there: close and restart it)."""
    if not switch_to_application():
        return game_unreachable()     # running: the self-destruct warning first, never an instant kill
    return PASS


def _rule_caps_prompt(look):
    """The Pay Caps prompt: answer it without paying.

    Before okcheck / the map logic: Enter on this prompt would pay Caps.
    """
    return caps_prompt_step() if caps_prompt_visible() else PASS


def _rule_ok_popup(look):
    """A popup with only an OK button: press it."""
    return True if okcheck() else PASS


def _rule_tab_continue(look):
    """The title's "Tab) CONTINUE": Tab, then the main menu."""
    return tab_continue_step() if tab_continue_visible() else PASS


def _rule_main_menu_badge(look):
    """The main menu, known by its badge picture: join a world.

    menuicon.png / fo1menuicon.png = the old "V) INFO" badge on the main menu.
    """
    return title_screen_join() if find_any(MENU_ICONS) else PASS


def _rule_respawn_friend(look):
    """Mid respawn with the social menu open: finish picking the friend to spawn at."""
    return respawn_pick_top_friend() if S.respawn_active and find_friend_tab() else PASS


def _rule_workbench(look):
    """A workbench menu: leave it.

    Scrap or craft. A pixel check, so nearly free.
    """
    wb = workbench_menu()
    return leave_workbench(wb) if wb else PASS


def _rule_dialog(look):
    """A Yes / No box the bot knows: answer it.

    Survival Tent could not be placed -> Stay On This World; Leave your current team? -> Yes.
    """
    return True if dialog_step() else PASS


def _rule_main_menu(look):
    """The main menu, known by its highlight bar: join a world.

    The bar and the menu column's own text are read (the INFO badge template above no longer matches: the game shows
    "R) INFO" now). The OCR only runs when the bar is there.
    """
    return title_screen_join() if main_menu_visible() else PASS


def _rule_pending_completion(look):
    """An event completion noticed by an earlier screen read: handle it.

    The bot was busy with something else when the banner came up, and it may be gone by now.
    """
    if S.pending_completion is not None:
        pc = take_pending_completion()
        if pc:
            logger.info("Event completed (banner seen a moment ago).")
            return completed_step(salute=True, words=pc["words"])
    return PASS


def _rule_map(look):
    """The open map: hand it to handle_open_map().

    Icons inside the team panel are ignored, and a lone icon match needs map text to count.
    The text rules below must NOT run when the map is open: the map itself contains event / head hunt text.
    """
    look.state, look.ev, look.words = map_state()
    if look.state == "open":
        if look.words is None:
            look.words = read_screen_words()
        return handle_open_map(look.ev["events"], look.words)
    return PASS


def _rule_read_words(look):
    """Read the screen's words into look.words. Never handles the screen itself.

    Not the map by its icons, so every rule from here on goes by the screen's words.
    """
    if look.words is None:
        look.words = read_screen_words()
    logger.debug(f"UI words: {look.words}")
    # The HUD team panel title ("HUNTING TEAM", "EVENT TEAM" ...) is not an event: without this, 'hunting' looked
    # like a Head Hunt and 'event' like being in an event, and the bot sat idle waiting for nothing.
    look.words = strip_team_labels(look.words)
    S.current_words = look.words
    return PASS


def _rule_challenges(look):
    """The Challenges screen: leave it.

    Its rows say "Event" / "Mischief Night", which used to read as a running event
    ("Already in a Other Public Event, waiting" for ever). Before any event / HUD rule.
    """
    return leave_challenges_screen(look.words) if challenges_screen_text(look.words) else PASS


def _rule_respawn_map(look):
    """The Select Respawn Location map: one respawn step.

    Before any menu guess: its labels ("C) SOCIAL", "1) PHOTOMODE", a "Season" challenge) name
    main menu words, and when the main menu guess came first the bot waited for a main menu forever on it.
    """
    return respawn_step(look.words) if is_select_respawn_location(look.words) else PASS


def _rule_main_menu_words(look):
    """The main menu, known only by its words: join a world.

    Main menu with an unusual highlight (bar not read) but its words on screen: never press M on it. Skipped after
    MENU_GUESS_MAX guesses in a row that title_screen_join couldn't confirm: then this screen is something else.
    """
    words = look.words
    if (len(mv.main_menu_word_hits(words)) >= mv.MAIN_MENU_MIN_WORDS and main_menu_guess_allowed()
            and main_menu_visible(words)):
        return title_screen_join()
    return PASS


def _rule_play_select(look):
    """The play select screen: pick ADVENTURE.

    The play select screen (Adventure / Private Adventure / High Risk / Custom World): never press M on it.
    """
    return play_select_join() if mv.play_select_words_hint(look.words) and play_select_visible() else PASS


def _rule_caps_prompt_text(look):
    """The Pay Caps prompt, known by its text when its pictures didn't match."""
    return caps_prompt_step(look.words) if is_caps_prompt_text(look.words) else PASS


def _rule_too_close(look):
    """"You are too close to fast travel": we are already at that event."""
    return handle_too_close("on screen") if is_too_close_text(" ".join(look.words)) else PASS


def _rule_workbench_text(look):
    """A workbench menu known by its text: leave it.

    A workbench menu without the scrap tab bar (crafting / modify)
    """
    if workbench_text(look.words):
        wb = workbench_menu(look.words)
        if wb:
            return leave_workbench(wb)
    return PASS


def _rule_weapon_wheel(look):
    """The favorites weapon wheel: close it.

    The favorites wheel is stuck open: Tab.
    """
    return close_weapon_wheel(look.words) if weapon_wheel_text(look.words) else PASS


def _rule_camp_slots_text(look):
    """The open map, known by its C.A.M.P. SLOTS label.

    "C.A.M.P. SLOTS" is on screen: this IS the map, even though none of its icons matched. Without this the bot
    would press M below and close the map it is looking at.
    """
    if camp_slots_text(look.words):
        logger.info("'C.A.M.P. SLOTS' read from the screen text: the map is open.")
        return handle_open_map([], look.words)
    return PASS


def _rule_loading_screen(look):
    """A loading screen: note which event it names, and wait.

    A loading screen is recognised BEFORE anything reads its text: its tips and the seasonal "EVENT DETAILS"
    card contain event words that used to be taken for the map list or the HUD.
    """
    if loading_now(look.words):
        loading_just_cleared(True)
        forget_too_close("loading screen")
        watch_loading(True, look.words)
        logger.info("Loading screen, waiting (read + view check halfway).")
        checked_wait(4, "Loading screen")
        return True
    watch_loading(False)   # not a loading screen: a load that was going on is over
    return PASS


MAP_TEXT_MAX_STEPS = 3   # map-list text with no map: the map still drawing for this many steps, then HUD text


def _rule_map_list_text(look):
    """Text from the map's event list while no map was found: wait for the map to finish drawing.

    Map list text on screen means the map is open even if its icons haven't drawn yet: wait for it. Not for ever:
    text that stays with no map is the HUD's (the quest tracker: "... lurking near Head Hunts"), and the rules
    below (in the end: press M) get their turn.
    """
    words = look.words
    event_text = is_head_hunt(words) or "event" in words or "event:" in words
    if not (event_text and map_list_words(words)):
        S.map_text_streak = 0
        return PASS
    S.map_text_streak += 1
    if S.map_text_streak <= MAP_TEXT_MAX_STEPS:
        logger.info("Event text came from the map list, not the HUD. Ignoring.")
        return True
    if S.map_text_streak == MAP_TEXT_MAX_STEPS + 1:
        logger.info(f"Map-list text but no map for {MAP_TEXT_MAX_STEPS} looks: it's HUD text (the quest "
                    "tracker). Carrying on.")
    return PASS


def _rule_respawn(look):
    """Dead or dying: one respawn step.

    Respawn beats everything else: Give up / Respawn / Select Respawn Location / Critically Injured.
    """
    return respawn_step(look.words) if is_respawn_state(look.words) else PASS


def _rule_limbo(look):
    """World Full / Found World: sit still until it clears."""
    if in_limbo(look.words):
        wait_in_limbo()
        return True
    return PASS


def _rule_team_watch(look):
    """A friend joined the team: greet them.

    A greeted friend (hearted / starred in the UI) joined the team: heart, then robot emote. Before fast travel
    and every event wait, so a friend is greeted first and the event logic carries on afterwards.
    """
    return True if team_watch(look.words) else PASS


def _rule_friend_invite(look):
    """A friend's team invite: accept it.

    A friend invited us to their team: accept (unless friends are on ours already)
    """
    return True if friend_invite_step(look.words) else PASS


def _rule_fast_travel(look):
    """Fast travelling: wait, or cancel for something better.

    Fast travelling: wait it out, unless a better event shows up on screen. Before the Head Hunt wait, so a Head
    Hunt announcement can cancel a worse travel.
    """
    if is_fast_travelling(look.words):
        handled = fast_travel_step(look.words)
        if handled is not None:
            return handled
    else:
        reset_fast_travel_timer()
    return PASS


def _rule_party_favor(look):
    """"Your Party Favor" on screen: play its emote.

    "Your Party Favor": heart emote, then straight back to normal operations (before the seasonal
    followthrough, which handles the whole loop while a seasonal event is being followed)
    """
    return True if party_favor_visible(look.words) and party_favor_step(look.words) else PASS


def _rule_auto_scrap_head_hunt(look):
    """Note a Head Hunt on screen while a scrap run is waiting. Never handles the screen itself.

    The starred friend was read as private / offline: scrap while he is away (waits for a Head Hunt / seasonal
    event to finish first). A Head Hunt on screen right now counts too, even before it was marked. (The scrap run
    itself starts from the open map, in handle_open_map, once the event list has been read.)
    """
    if auto_scrap["pending"] and is_head_hunt(look.words):
        mark_head_hunt()
    return PASS


def _rule_booster(look):
    """The S.C.O.R.E. booster needs a look: open the map for it.

    S.C.O.R.E. booster close to running out (or none running): look at the map's timer / use one, then carry on.
    A side task: only in downtime (inside an event, or when the map had nothing to join).
    """
    if boost_attention_due() and op_may_run("housekeeping", look.words):
        op_ran("housekeeping")
        return boost_look()
    return PASS


def _rule_seasonal(look):
    """A seasonal event is being followed: its own step.

    Seasonal event followthrough: seasonal events beat everything, Head Hunts included. While one is being
    followed this handles the whole loop (re-travel, completed / failed banner) and the Head Hunt rule never runs.
    """
    handled = seasonal_followthrough_step(look.words)
    return PASS if handled is None else handled


def _rule_completed(look):
    """An event completed, or our Head Hunt failed: finish up and look for the next one.

    "Completed": the event / head hunt just finished. Before any event-name rule, because the completion banner
    names the event and would look like "still in it". The Head Hunt banner beats "Head Hunt on screen, waiting".
    """
    words = look.words
    banner = is_completed(words) or head_hunt_completed(words)
    if banner or (head_hunt_in_progress() and is_failed(words)):
        return completed_step(salute=banner, words=words)  # no salute for a failure
    return PASS


def _rule_startup(look):
    """The start-up sequence (startup_step): one step of it.

    Bot just started. Order: confirm a +Homelander join that is under way -> check the starred friend (join his
    world if he is online elsewhere) -> create the team, ONLY once he is confirmed in our world.
    """
    return True if startup_step(look.words) else PASS


def _rule_head_hunt(look):
    """A Head Hunt is running: stay in it, with side tasks while waiting.

    A Head Hunt overrides every other event type.
    """
    words = look.words
    if not is_head_hunt(words):
        return PASS
    mark_head_hunt()
    note_event_activity()
    if S.homelander_join_pending:  # joined +Homelander and a Head Hunt is up: it worked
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


def _rule_homelander_join(look):
    """The starred friend's world has loaded: check they are in it. Also sets look.loading.

    Joined +Homelander and the loading screen cleared: confirm we are really in his server.
    """
    look.loading = loading_now(look.words)
    return confirm_homelander_join() if S.homelander_join_pending and not look.loading else PASS


def _rule_private_watch(look):
    """The starred friend was on a private server: look for them again after a load.

    Loading screen just cleared and +Homelander is in a private world: look for him again.
    """
    if loading_just_cleared(look.loading) and private_watch_due() and op_may_run("rabbit", look.words):
        time.sleep(3)  # let the world settle
        private_homelander_watch("loading finished")
        return True
    return PASS


def _rule_in_event(look):
    """Inside an event (the HUD says so): look for a better one now and then, run side tasks, else wait."""
    words = look.words
    if not ("event" in words or "event:" in words):
        return PASS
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


def _rule_still_loading(look):
    """A loading screen the earlier loading rule missed: wait."""
    if look.loading:
        logger.info("Loading screen, waiting (read + view check halfway).")
        checked_wait(10, "Loading screen")
        return True
    return PASS


def _rule_tab_continue_text(look):
    """"Tab) CONTINUE", known by its text.

    Nothing else recognised: before pressing M, is this the Tab) CONTINUE prompt that the icon missed?
    """
    if is_tab_continue_text(look.words):
        logger.info("'Tab) CONTINUE' read from the screen text (the icon did not match).")
        return tab_continue_step()
    return PASS


def _rule_idle(look):
    """Nothing recognised, so not in an event and not respawning: forget both. Never handles the screen itself."""
    clear_joined_priority()
    reset_respawn_state()
    return PASS


def _rule_friend_team(look):
    """No friend on our team for a while: look for a public team with one on it."""
    if not S.team_check_pending and friend_team_seek_due() and op_may_run("teams", look.words):
        op_ran("teams")
        friend_team_seek("no friend on our team")
        return True
    return PASS


def _rule_emote_scan(look):
    """The Control Panel asked for an emote wheel scan: do it.

    "Scan emote wheel" pressed in the Control Panel: the normal game view is here.
    """
    return emote_scan() if emote_scan_requested() else PASS


def _rule_open_map(look):
    """Open the map and go straight on to its logic. PASS when it didn't open."""
    if open_map():
        reset_unknown_screen()
        # straight on to the map logic: skips a whole loop of icon checks + the 0.25 s pause
        return handle_open_map(None, read_screen_words())
    return PASS


def _rule_unknown(look):
    """The last rule: a screen nobody knows. Always handles it (note_unknown_screen)."""
    note_unknown_screen(look.words)
    return True


STEP_RULES = (
    # pictures first: cheap, and nothing below may press a key on these
    ("game window", _rule_game_window),
    ("Pay Caps prompt", _rule_caps_prompt),
    ("OK popup", _rule_ok_popup),
    ("Tab) CONTINUE", _rule_tab_continue),
    ("main menu badge", _rule_main_menu_badge),
    ("respawn friend pick", _rule_respawn_friend),
    ("workbench menu", _rule_workbench),
    ("dialog box", _rule_dialog),
    ("main menu", _rule_main_menu),
    ("event completed earlier", _rule_pending_completion),
    ("map", _rule_map),
    # the screen's words from here on
    ("read the screen", _rule_read_words),
    ("Challenges screen", _rule_challenges),
    ("respawn map", _rule_respawn_map),
    ("main menu words", _rule_main_menu_words),
    ("play select", _rule_play_select),
    ("Pay Caps text", _rule_caps_prompt_text),
    ("too close", _rule_too_close),
    ("workbench text", _rule_workbench_text),
    ("weapon wheel", _rule_weapon_wheel),
    ("C.A.M.P. SLOTS text", _rule_camp_slots_text),
    ("loading screen", _rule_loading_screen),
    ("map list text", _rule_map_list_text),
    ("respawn", _rule_respawn),
    ("limbo", _rule_limbo),
    ("friend joined the team", _rule_team_watch),
    ("team invite", _rule_friend_invite),
    ("fast travel", _rule_fast_travel),
    ("Your Party Favor", _rule_party_favor),
    ("Head Hunt while away", _rule_auto_scrap_head_hunt),
    ("S.C.O.R.E. booster", _rule_booster),
    ("seasonal event", _rule_seasonal),
    ("event completed", _rule_completed),
    ("startup", _rule_startup),
    ("Head Hunt", _rule_head_hunt),
    ("+Homelander join", _rule_homelander_join),
    ("+Homelander private", _rule_private_watch),
    ("in an event", _rule_in_event),
    ("still loading", _rule_still_loading),
    ("Tab) CONTINUE text", _rule_tab_continue_text),
    # nothing recognised: idle
    ("idle", _rule_idle),
    ("find a friend's team", _rule_friend_team),
    ("emote wheel scan", _rule_emote_scan),
    ("open the map", _rule_open_map),
    ("unknown screen", _rule_unknown),
)


def step():
    """One look at the game and one thing done about it. False: the game is gone (main() closes and restarts it)."""
    look = StepLook()
    for name, rule in STEP_RULES:
        S.step_rule = name      # where an error happened, for StepFailures' report
        result = rule(look)
        if result is not PASS:
            return result
    raise AssertionError("the last step rule always handles the screen")


def emote_scan_main(tesseract_path, live=None):
    """Control Panel "Scan emote wheel" while no bot runs: learn the wheel once and exit (0 = learned)."""
    setup_logger()
    live_status.attach(live, logger)
    tesseract_path_init(tesseract_path)
    if not switch_to_application(open_if_not_found=False):
        logger.error("Emote wheel scan: Fallout 76 isn't open (or won't come to the front).")
        sys.exit(2)
    time.sleep(0.5)
    emote_scan()
    m = wheel_map()
    sys.exit(0 if m.known() and not m.stale else 1)


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------
STEP_FAILURES_BEFORE_STOP = 20   # unhandled errors in a row (5 s apart): a broken bot, not a bad moment


class StepFailures:
    """Unhandled errors in step() in a row. The first of a kind is logged with its traceback, a repeat in one line;
    failed() is True once there have been STEP_FAILURES_BEFORE_STOP in a row, when retrying won't help."""

    def __init__(self, limit=STEP_FAILURES_BEFORE_STOP):
        """limit = errors in a row before failed() says to stop."""
        self.limit = limit
        self.count = 0
        self.last = None

    def failed(self, exc):
        """Count and log one error. True when there have been too many in a row."""
        self.count += 1
        kind = (type(exc), str(exc))
        where = f"step() ({S.step_rule})" if S.step_rule else "step()"
        if kind != self.last:
            logger.error(f"Unhandled error in {where}:", exc_info=exc)
        else:
            logger.error(f"Same error in {where} again ({self.count} in a row): {exc!r}")
        self.last = kind
        return self.count >= self.limit

    def succeeded(self):
        """A step went through: the count starts again."""
        self.count = 0
        self.last = None


def main(tesseract_path, ini_path, height, width, loc_x, loc_y, fullscreen, borderless, friends=None,
         scrap=None, live=None, emotes=None):
    """scrap = the Control Panel's Scrap Bot settings {"tabs", "db_url", "skip_mods"} for the Auto Scrap Bot;
    live = a multiprocessing.Queue for the Control Panel's Current Action box and boost badge."""
    S.last_friend_check = S.last_priority_check = time.time()
    S.team_check_pending = True   # check once, as soon as we KNOW we are in game, that the player is on a team
    S.team_check_attempts = 0
    S.team_create_failures = 0
    S.in_game_confirmed = False
    S.unknown_screen_count = 0
    setup_logger()
    live_status.attach(live, logger)
    set_emote_settings(emotes)
    live_status.post_boost(boost.state)
    event_stats.new_session()   # Control Panel stats start from zero for every run
    set_friends(friends)
    set_auto_scrap_settings(scrap)
    seed_auto_scrap_from_last_run()
    pause_control.on_resume(apply_resume_settings)   # settings changed in the Control Panel while paused
    S.loading_ctx = event_context.LoadingContext()   # event_loading_cards.json next to fo76bot.log
    # The starred friend is checked before the team is created (startup_step); with nobody starred there is
    # nothing to wait for.
    S.startup_star_pending = bool(starred_names())
    S.star_confirmed = not starred_names()
    post_rabbit("unknown", finding=bool(starred_names()))
    S.last_star_check = 0.0
    tesseract_path_init(tesseract_path)

    if [height, width, fullscreen, borderless, loc_x, loc_y] != [800, 1280, 0, 1, 0, 0]:
        close_exe()
        try:
            game_ini.set_values(ini_path, "Display", BOT_DISPLAY)
        except OSError as e:
            stop_bot(f"Couldn't set the Bot Resolution in {ini_path or 'Fallout76Prefs.ini (no path set)'}: {e}")

    failures = StepFailures()
    while True:
        pause_control.wait_if_paused()      # F7 / Pause button
        try:
            ok = step()
            failures.succeeded()
        except SystemExit:
            raise
        except Exception as e:
            if failures.failed(e):
                stop_bot(f"The bot stopped after {failures.count} errors in a row (the last: {e!r}). "
                         "The details are in fo76bot.log.")
            time.sleep(5)
            ok = True
        if ok is False and not pause_control.wait_if_paused():   # paused (F7): never close the game, look again
            close_exe()
            time.sleep(5)
        time.sleep(0.25)
