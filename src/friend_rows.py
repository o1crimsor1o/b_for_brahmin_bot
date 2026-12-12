"""
One row of the in-game Friends list: reading a friend's name and status off it (OCR or picture), matching names
the way OCR misreads them, and the picture pools used to recognise a friend's row.
Split out of testmain.py; nothing here keeps bot state.
"""
import os
import paths
import time
import re
import difflib


from difflib import SequenceMatcher
from readtext import read_region_text
import friend_images
import friend_icons          # the small square icon on each friend's row, shown next to the name in the Control Panel
from event_data import norm_text
from game import GAME_REGION, find_any, grab_frame, logger


# +Homelander's row as shipped pictures: online, online and selected, visiting a private world.
HOMELANDER_ONLINE = ["icons/homelander_online.png", "icons/homelander_online_selected.png"]


# The online row when it is the selected one.
HOMELANDER_SELECTED = ["icons/homelander_online_selected.png"]


# The row of a friend visiting a private world.
HOMELANDER_VISITING = ["icons/homelander_visiting.png"]


# Plain "+Homelander" row (no status text) = they are in OUR server, selected or not.
HOMELANDER_SAME_SERVER = ["icons/homelander_in_server.png", "icons/homelander_in_server_selected.png"]


# Selected list row = a filled yellow bar. Its colour pulses between ~(180,157,82) and ~(254,215,100) (RGB).
HIGHLIGHT_LO, HIGHLIGHT_HI = (140, 115, 45), (255, 235, 130)


HIGHLIGHT_MIN_ROW_PX = 150          # a bar row has at least this many highlight pixels (tab frames / text have fewer)


# Height range of the selected row's bar, in pixels.
HIGHLIGHT_MIN_H, HIGHLIGHT_MAX_H = 14, 45


FRIEND_NAME_WIDTH = 280             # px of the row, left of the "(Online)" label, that holds the name


FRIEND_NAME_MATCH = 0.85            # fuzzy name match (OCR slips); 1.0 = exact only


FRIEND_NAME_MIN_LEN = 3             # an OCR reading shorter than this is noise: use the list position instead


# Friend hopping memory (wiped when +Homelander's server is reached)
friend_memory = {"joined": [], "seen": []}   # normalised names: friends joined this session / friends noted on the list


def is_homelander_name(name):
    """True for +Homelander, the friend whose pictures ship with the bot."""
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


# The rows last read off the Friends list, and when.
_friend_list_cache = {"t": 0.0, "rows": None}


def _parse_ok(text):
    """True if the text reads as a friend row."""
    return parse_friend_row(text) is not None


LISTED_SAME = 0.92   # two list rows are the same friend read twice only when this alike (friends' names can be close)


def same_listed(a, b):
    """The same row read again on another page (the OCR can differ by a stray character), not just a similar name."""
    return a == b or (len(a) >= 4 and difflib.SequenceMatcher(None, a, b).ratio() >= LISTED_SAME)


def forget_friend_list():
    """Drop the cached rows: the list is read again next time."""
    _friend_list_cache["rows"] = None


_icon_noted = {}                     # normalised friend name -> when their icon was last cut out


# Friends whose first row was saved to debug/ this run.
_icon_debug_done = set()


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
                os.makedirs(paths.state("debug"), exist_ok=True)
                row.save(os.path.join(paths.state("debug"), f"friend_row_{key}.png"))
                if icon is not None:
                    icon.save(os.path.join(paths.state("debug"), f"friend_icon_{key}.png"))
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
    """True if `name` is one of `names`, allowing for OCR slips."""
    return any(same_friend(n, name) for n in names)


def friend_row_name(pos, half_width):
    """Name on the friend row whose '(Online)' label is centred at pos (the name sits to its left)."""
    x, y = pos
    right = x - half_width - 4
    readings = read_region_text(right - FRIEND_NAME_WIDTH, y - 14, FRIEND_NAME_WIDTH, 28, as_list=True)
    names = [norm_friend_name(r) for r in readings]
    best = max(names, key=len) if names else ""
    return best if len(best) >= FRIEND_NAME_MIN_LEN else ""


def wipe_friend_memory(reason):
    """Forget which friends were joined or seen, with the reason for the log."""
    had = bool(friend_memory["joined"] or friend_memory["seen"])
    friend_memory["joined"].clear()
    friend_memory["seen"].clear()
    if had:
        logger.info(f"Friend join memory wiped ({reason}).")
