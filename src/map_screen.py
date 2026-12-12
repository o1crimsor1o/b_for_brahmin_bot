"""Reading the map and the screens around joining an event: map icons and whether the map is open, the HUD team
panel's position (masked out of icon searches), the Pay Caps prompt, the event list (rows, bars, picking the best
joinable one), the "too close to fast travel" guard, dialogs, the workbench menu, Tab) CONTINUE and the S.C.O.R.E.
readouts on the map.

Split out of testmain.py. The bot's own state is on bot_state.S; what is kept here is short-lived and only about the
map: the last scan, the team panel's position, the events we are too close to and the booster timer.
"""
import time
import threading


from difflib import SequenceMatcher
from readtext import read_region_text, read_words_fast, read_world_activity, read_text_lines
import event_stats
import live_status          # current action + boost state for the Control Panel
import score_boost          # S.C.O.R.E. booster timer + "use a booster" sequence
import scrap_vision as sv   # scrap / workbench menu reading (shared with the Scrap Bot)
import caps_vision as cvis   # the Pay Caps box read from its pixels: which button (Yes / No) is selected
from event_data import (classify_event_kind as classify_event, classify_row_kind as classify_row, norm_text,
                        KIND_LABELS as PRIORITY_LABELS)
from game import (GAME_REGION, find_any, find_icon_positions, grab_frame, icon_exists, icons_in_frame, inputs,
                  invalidate_frame, logger)
from screen_text import (KNOWN_DIALOGS, _has_word, best_kind, better, is_too_close_text, row_from_text,
                         workbench_text)
from friend_rows import HIGHLIGHT_HI, HIGHLIGHT_LO


# Map icons of public and mutated events.
EVENT_ICONS = ["icons/lowresicon.png", "icons/mutieevent.png", "icons/lowresicon1.png"]


# The S.C.O.R.E. mark of the map's challenge panel.
MAP_SCORE_ICON = "icons/scoreicon.png"


# The Daily Op icon.
MAP_OPS_ICONS = ["icons/tester.png", "icons/tester1.png", "icons/tester2.png"]


TAB_CONTINUE_ICONS = ["icons/tab_continue.png", "icons/tab_continue_selected.png"]  # "Tab) CONTINUE" prompt before the main menu


# HUD team panel ("CASUAL TEAM ... X1 BONUS!", bottom-left of your sample, 263x61 for one member).
# Its two labels are used to (a) tell whether the player is on a team and (b) find the panel so it can be
# ignored by the map detection: some map icon template false-matches inside it.
PLAYER_ON_TEAM_ICON = "icons/player_on_team.png"        # the word TEAM in the panel title (31x12)


PLAYER_TEAM_BONUS_ICON = "icons/player_team_bonus.png"  # the word BONUS! in the panel (36x11)


TEAM_PANEL_W, TEAM_PANEL_H = 263, 61                    # one member's panel


TEAM_LABEL_OFFSET, TEAM_LABEL_SIZE = (58, 2), (31, 12)  # top-left of TEAM inside the panel, and its size


# The same for BONUS!.
TEAM_BONUS_OFFSET, TEAM_BONUS_SIZE = (224, 1), (36, 11)


TEAM_PANEL_MEMBER_ROW_H = 39                            # extra height per additional member (measured: 38.5 px)


# Members a team can have, the player included.
TEAM_PANEL_MAX_MEMBERS = 4


# Team types vary (Casual, plus legacy ones such as Roleplay), and the bonus runs X1..X4. So "on a team" must not
# depend on the type name or the multiplier: the labels are matched loosely (grayscale) and an OCR fallback
# reads "X1".."X4 BONUS" from the HUD corner. ESTIMATE: bottom-left HUD block, confirm with a screenshot.
TEAM_LABEL_CONFIDENCE = 0.8


# "Pay N Caps to travel to this location?" (Yes / No) and "It costs N Caps. You do not have enough Caps..." (OK):
# the bot is fast travelling to a wrong (paid) location. NEVER pay: No (Down, Enter) or OK (Enter, Up x10).
PAY_CAPS_YESNO_ICON = "icons/PayCapsYesNo.png"      # Yes (highlighted) over No


PAY_CAPS_OK_ICON = "icons/PayCapsOk.png"            # the OK button


NOT_ENOUGH_CAPS_ICON = "icons/NotEnoughCaps.png"    # "You do not have enough"


PAY_CAPS_PROMPT_ICON = "icons/PayCapsPrompt.png"    # "Caps to travel to this location?"


CAPS_CONFIDENCE = 0.8      # grayscale: these crops include the dim map behind the dialog


_scan_cache = {"t": 0.0, "words": None, "panel": None,   # words of the last map scan (re-used instead of a second OCR)
               "result": None}                           # and what scan_map made of those very words


# Seconds that scan may be re-used.
SCAN_CACHE_MAX_AGE = 20


RESET_UP_GAP = 0.07            # seconds between the Up presses of the list reset (was 0.15)


# Where the team panel was last found (None = not on screen), and when that was looked up.
_panel_cache = {"t": 0.0, "origin": None}


# The "C.A.M.P. SLOTS" label of the map menu: it only exists on the map screen, so it is strong evidence by itself.
CAMP_SLOTS_ICON = "icons/camp_slots.png"


CAMP_SLOTS_CONFIDENCE = 0.8   # looser than the 0.9 default, matched in grayscale


# The LOADING banner.
LOADING_ICON = "icons/loading.png"


ACTIVITY_SELECTED_ICON = "icons/event_selected_is_activity.png"  # the selected list row is an Activity


PUBLIC_SELECTED_ICON = "icons/event_selected_is_public.png"      # the selected list row is a Public event


NUKE_ZONE_SELECTED_ICON = "icons/nuke_zone_selected.png"         # the selected list row is a Nuke Blast Zone (treated like an Activity)


RESET_UP_PRESSES = 10          # Up presses to guarantee the list selection is back on Daily Op


# "Your Party Favor:" on screen (seen by image or read by OCR) -> heart emote (G, wheel UP 1, left click), then carry on.
PARTY_FAVOR_ICON = "icons/YourPartyFavor.png"


PARTY_FAVOR_CONFIDENCE = 0.8     # grayscale


# S.C.O.R.E. booster (see score_boost.py). The tracker posts its state to the Control Panel.
boost = score_boost.BoostTracker(on_change=live_status.post_boost, on_timer=live_status.post_boost_timer)


def workbench_menu(words=None):
    """'scrap menu' / 'workbench menu' if one is open, else None. The pixel check is ~free; OCR only if it hits."""
    invalidate_frame()
    f = sv.to_frame(grab_frame())
    if sv.selected_tab_box(f) is not None and sv.parse_hint(sv.hint_text(f))["in_menu"]:
        return "scrap menu"
    if words is not None and workbench_text(words):
        return "workbench menu"
    return None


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


TOO_CLOSE_REGION = (240, 200, 800, 400)   # middle of the 1280x800 window, where the game's message boxes sit


TOO_CLOSE_MEMORY = 900                    # seconds an event stays "we are already here" (cleared on any loading)


TOO_CLOSE_MEMORY_SEASONAL = 120           # the seasonal followthrough re-travels on purpose: shorter memory


too_close_events = []                     # [{"kind", "name", "t"}]


last_list_names = {}                      # row index -> event name, from the last one-pass list read


def too_close_visible(words=None):
    """The 'too close to fast travel' box is on screen (from words already read, else one OCR of the middle)."""
    if words and is_too_close_text(" ".join(words)):
        return True
    invalidate_frame()
    f = sv.to_frame(grab_frame())
    return is_too_close_text(sv.ocr(f, TOO_CLOSE_REGION, psm=6, scale=2, accept=is_too_close_text))


def _same_event(a, b):
    """True if two event names are the same, allowing for OCR slips."""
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


def forget_too_close(reason):
    """Drop every "too close" event, with the reason for the log."""
    if too_close_events:
        logger.info(f"Forgetting 'too close to fast travel' events ({reason}).")
        too_close_events.clear()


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
    """Every kind of map mark on screen: {"score", "ops", "events", "camp"} -> positions. About 8 searches, ~1.5 s."""
    camp = []
    if icon_exists(CAMP_SLOTS_ICON):
        camp = find_map_icons(CAMP_SLOTS_ICON, confidence=CAMP_SLOTS_CONFIDENCE, grayscale=True)
    return {"score": find_map_icons(MAP_SCORE_ICON),
            "ops": find_map_icons(MAP_OPS_ICONS),
            "events": find_map_icons(EVENT_ICONS),
            "camp": camp}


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


def close_map():
    """Press M and wait until the map is gone, at most about 2 s."""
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
    """Forget the last map scan: the map is closing or has changed."""
    _scan_cache["words"] = None
    _scan_cache["panel"] = None
    _scan_cache["result"] = None


def caps_icons_found():
    """{'yesno','ok','notenough','prompt'} -> bool, by image (cheap: shares one screenshot)."""
    def seen(icon):
        """True if the icon ships and is on screen."""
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


def enter_is_safe():
    """A fresh look right before an Enter: no Pay Caps box (or lookalike) is up, and no 'too close' / OK box."""
    invalidate_frame()
    return not caps_prompt_visible()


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


# The open event list is NOT grouped by type: it can be sorted alphabetically ("R) SORT (ALPHABETICAL)"), so
# "Beasts of Burden" sits above "Bounty Hunting: Head Hunt". Row positions can't be predicted from event types:
# every join reads the whole list first, then goes to the best row and reads it again before Enter.
EVENT_PANE_X = (35, 245)       # x range of the World Activity pane (1280x800), where the selected row's bar is


PANE_BAR_MIN_PX = 100          # a bar row is mostly highlight colour across the pane (its dark text lowers the count)


PANE_BAR_MIN_H = 20            # the selected row bar is ~34 px tall (a map tooltip bar is ~13)


LIST_ROW_PITCH = 37            # px from one row's top to the next (bar 441-475, separators at 476 / 513 / 550)


LIST_READ_ROWS = 8             # rows below the top one that one read covers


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
    """Up x10: the event list's selection goes to its top row."""
    for _ in range(RESET_UP_PRESSES):
        inputs.arrow("up")
        time.sleep(RESET_UP_GAP)
    time.sleep(0.25)


def tab_continue_visible():
    """'Tab) CONTINUE' by image. Looser than the other icons (0.8, grayscale), but still scale-sensitive."""
    return bool(find_any(TAB_CONTINUE_ICONS, confidence=0.8, grayscale=True))


def loading_icon_present():
    """Template match on the LOADING banner (works even if OCR misses it)."""
    return bool(find_icon_positions(LOADING_ICON))


def party_favor_visible(words):
    """'Your Party Favor' on screen: the image matches, or OCR read the party and favor words."""
    if icon_exists(PARTY_FAVOR_ICON) and find_icon_positions(PARTY_FAVOR_ICON, confidence=PARTY_FAVOR_CONFIDENCE,
                                                            grayscale=True):
        return True
    toks = norm_text(" ".join(words)).split()
    return _has_word(toks, "party") and (_has_word(toks, "favor") or _has_word(toks, "favour"))


SCORE_READ_SECONDS = 60     # the S.C.O.R.E. level (map: "RANK 188/100") is read off an open map at most this often


# When the level was last read, and the level.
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


def boost_attention_due():
    """Waiting somewhere with the map closed, and the booster should be looked at / used now."""
    if not score_boost.enabled():       # tickbox off: no map opened just for a booster
        return False
    return boost.state != "unknown" and (boost.due() or boost.wants_look())


def better_event_on_screen(words, travelling_priority):
    """True if the screen text names an event of strictly higher priority than the one we're heading to."""
    p, name = classify_event(" ".join(words))
    if better(p, travelling_priority):
        logger.info(f"Better event on screen while fast travelling: {PRIORITY_LABELS[p]} ({name}).")
        return True
    return False


def analyze_map_async(frame):
    """
    Read a captured map (the words, and whether the Daily Op icon is there) in a background thread.
    Returns a function; call it to get (words, daily). This lets the map be closed while the slow part runs.
    """
    box = {}

    def work():
        """Background thread: the reads, or the exception they raised."""
        try:
            box["daily"] = icons_in_frame(frame, MAP_OPS_ICONS)
            box["words"] = read_words_fast(frame).split()
            box["panel"] = read_world_activity(frame)
        except Exception as e:
            box["error"] = e

    th = threading.Thread(target=work, daemon=True)
    th.start()

    def result():
        """Wait for the reads: (words, daily). Sets result.panel; raises what the thread raised."""
        th.join()
        if "error" in box:
            raise box["error"]
        result.panel = box.get("panel")   # the World Activity panel, read from the same captured frame
        return box["words"], box["daily"]
    return result
