"""
The social menu and the game's menus: which social tab is selected and getting to one, the HUD team panel (who is
on the team, who to greet), the Public Teams cards (walking them, joining one), selecting a friend's row, and the
main menu / play select screens.

Split out of testmain.py. The bot's own state is on bot_state.S; only what these menus need is kept here: who was
greeted, the friends' last seen status and the main menu guesses.
"""
import time


from readtext import read_block_text
import live_status          # current action + boost state for the Control Panel
import friend_status        # the Friends tab's status for each friend (what the bot last saw of them)
import scrap_vision as sv   # scrap / workbench menu reading (shared with the Scrap Bot)
import team_vision as tv    # HUD team panel names + "<name> joined the team." notice
import menu_vision as mv    # main menu (which item is highlighted) + play select screen, without the INFO badge
from event_data import norm_text
from game import (GAME_REGION, _menu_frame, _needle, find_any, grab_frame, icon_exists, inputs, invalidate_frame,
                  logger, menu_frame, resource_path)
from screen_text import social_tab_from_matches, team_bonus_multiplier
from friend_rows import FRIEND_NAME_MIN_LEN, norm_friend_name, same_friend
from map_screen import (PLAYER_ON_TEAM_ICON, PLAYER_TEAM_BONUS_ICON, TEAM_LABEL_CONFIDENCE, dialog_step,
                        team_panel_origin)


# The main menu's "V) INFO" badge, as older versions of the game draw it.
MENU_ICONS = ["icons/menuicon.png", "icons/fo1menuicon.png"]


TEAM_HUD_OCR_REGION = (0, 520, 360, 280)   # left, top, width, height in the 1280x800 window


# Friend-follow feature. Each entry is a pool: drop extra variants in here if a match is flaky.
FRIEND_TAB_ICONS = {  # checked in this order
    "friends": ["icons/friends_tab.png"],
    "public": ["icons/PublicTeamTab.png"],   # PUBLIC TEAMS tab, SELECTED look (framed). Tab order: Recent, Friends, Team, Public Teams
    "team": ["icons/team_tab.png"],
    "recent": ["icons/recent_tab.png"],
}


FRIEND_ROW_STEP_WAIT = 0.4          # seconds after a Down before reading the newly selected row


TEAM_GREET_COOLDOWN = 180       # seconds before the same friend can be greeted again (a safety net)


team_greet = {"present": {}, "greeted": {}, "last_read": 0.0, "seeded": False,
              "pending": {},        # normalised name -> when the join was seen (greeted as soon as the screen allows)
              "panel_seen": 0.0,    # last time the HUD team panel was on screen and read
              "last_peek": 0.0, "peek_misses": 0}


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
            """The frame's yellow, as a mask."""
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


MAIN_MENU_UP_PRESSES = 10   # Up x10 from anywhere in the main menu lands on PLAY (the top)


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


# Wrong guesses in a row, and when the last one was.
_menu_guess = {"fails": 0, "t": 0.0}


def main_menu_guess_allowed():
    """step()'s main menu guess from the full-screen words: off for a while after it kept being wrong."""
    if _menu_guess["fails"] < MENU_GUESS_MAX:
        return True
    if time.time() - _menu_guess["t"] >= MENU_GUESS_PAUSE:
        _menu_guess["fails"] = 0
        return True
    return False


def find_friend_tab():
    """
    Is the social menu open? The selected tab's box read off the tab bar ('friends' / 'team' / 'public' /
    'recent'), else the name of the first tab IMAGE that matched, else None. (The images were made from an older
    menu: on the FRIENDS (24/181) box none of them match.)
    """
    try:
        label = tv.social_tab_label(sv.to_frame(grab_frame()))
        if label:
            return label
    except Exception as e:
        logger.debug(f"social tab label read: {e}")
    for name, icons in FRIEND_TAB_ICONS.items():
        if find_any(icons):
            return name
    return None


SOCIAL_TAB_ORDER = ["friends", "team", "public", "recent"]   # left to right in the social menu


# Tab names for the log.
SOCIAL_TAB_LABELS = {"recent": "Recent", "friends": "Friends", "team": "Team", "public": "Public Teams"}


# The tabs WRAP (Right on Recent -> Friends, Left on Friends -> Recent), so pressing one way always ends up on any
# tab. Two full laps of presses cover dropped keys and moments when the selected tab can't be read.
SOCIAL_TAB_MAX_PRESSES = 2 * len(SOCIAL_TAB_ORDER) + 2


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
    presses, tab, key, expected = 0, None, None, None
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


# What the bot last saw of each friend; every change goes to the panel's Friends tab.
friend_board = friend_status.Board(on_change=lambda snap: live_status.post("friends", snap))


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


FRIEND_TEAM_JOIN_WAIT = 5.0      # seconds after the click for a box / the join to show


TEAM_CARD_STEPS = 30          # arrow presses at most while walking the Public Teams cards (scrolling included)


# The card grid on the Public Teams page: left, top, width, height.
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
