"""
The main menu (PLAY / CHARACTER / ATOMIC SHOP / ...) and the play select screen (ADVENTURE / PRIVATE ADVENTURE /
HIGH RISK / CUSTOM WORLD), read from the 1280x800 game window.

Why this exists: the main menu used to be recognised ONLY by a template of the "V) INFO / Fallout 1st" badge in
the bottom-right corner. The game now draws that badge as "R) INFO" (and the V moved to the Atoms icon), so the
template stopped matching, the bot never knew it was on the main menu, and it pressed M for a map forever.
The full-screen OCR doesn't save it either: the menu sits on a bright animated background and comes out as noise.

So the screens are read here from their own small regions, which don't depend on any key label:
  - main menu: the menu column (big cream words) is OCR'd on its own, and the yellow highlight bar says which
    item is selected (its rows, measured right of the longest big word so the item's own dark text isn't in it).
  - play select: the card titles + the "T) MORE INFO  Tab) BACK" hint, and the yellow frame of the selected card.

Geometry measured on real 1280x800 screenshots. Every function takes an RGB numpy frame of the game window
(see scrap_vision.to_frame), so they are tested on saved screenshots.
"""
import re
from difflib import SequenceMatcher

import numpy as np

try:
    import cv2
    import pytesseract
except ImportError:      # lets the module import on a machine without them (the OCR then reads nothing)
    cv2 = pytesseract = None

tesseract_cmd = None

# ------------------------------------------------------------------ main menu
MAIN_MENU_ITEMS = ["PLAY", "CHARACTER", "ATOMIC SHOP", "SEASONS", "SOCIAL",
                   "PHOTO GALLERY", "CUSTOMER SUPPORT", "SETTINGS", "CREDITS", "QUIT"]
# Vertical centre of each item's highlight bar (big items 43 px apart, small ones 20 px apart).
MAIN_MENU_ITEM_Y = [268, 312, 355, 398, 441, 473, 493, 513, 533, 553]
MAIN_MENU_Y_TOLERANCE = 14
MAIN_MENU_BAR_COLS = (365, 410)        # right of "ATOMIC SHOP" (ends ~x360), inside the bar (ends ~x415-490)
MAIN_MENU_BAR_ROWS = (225, 580)        # where a highlight bar can be
MAIN_MENU_BAR_MIN_ROWS = 8             # a band thinner than this is not the bar
MAIN_MENU_TEXT_REGION = (140, 245, 260, 325)   # left, top, width, height: PLAY .. QUIT
MAIN_MENU_WORDS = ("play", "character", "atomic", "shop", "seasons", "social", "photo", "gallery",
                   "customer", "support", "settings", "credits", "quit")
MAIN_MENU_MIN_WORDS = 3                # distinct menu words needed to call it the main menu

# ------------------------------------------------------------------ play select
PLAY_SELECT_CARDS = ["ADVENTURE", "PRIVATE ADVENTURE", "HIGH RISK", "CUSTOM WORLD"]
PLAY_SELECT_CARD_X = [(60, 345), (365, 630), (660, 925), (952, 1215)]   # each card's top edge, left..right
PLAY_SELECT_FRAME_ROWS = (140, 160)    # the selected card's yellow frame runs along here
PLAY_SELECT_FRAME_MIN = 0.4            # fraction of the top edge that must be yellow
PLAY_SELECT_TITLE_REGION = (60, 225, 1160, 35)
PLAY_SELECT_HINT_REGION = (400, 715, 480, 30)
PLAY_SELECT_WORDS = ("adventure", "private", "high", "risk", "custom", "world", "worlds")


def yellow_mask(frame):
    """The menu highlight yellow: PLAY bar (254,218,102), selected card frame (245,203,91)."""
    f = np.asarray(frame)[:, :, :3].astype(np.int16)
    r, g, b = f[:, :, 0], f[:, :, 1], f[:, :, 2]
    return (r > 200) & (g > 165) & (b < 165) & (r - b > 70)


def _bands(rows_on, start):
    """Contiguous runs of True rows -> [(first_y, last_y)], in frame coordinates."""
    out, run = [], None
    for i, on in enumerate(rows_on):
        if on and run is None:
            run = i
        elif not on and run is not None:
            out.append((start + run, start + i - 1))
            run = None
    if run is not None:
        out.append((start + run, start + len(rows_on) - 1))
    return out


def highlight_band(frame):
    """(top, bottom) of the main menu's yellow highlight bar, or None."""
    y0, y1 = MAIN_MENU_BAR_ROWS
    x0, x1 = MAIN_MENU_BAR_COLS
    frac = yellow_mask(np.asarray(frame)[y0:y1, x0:x1]).mean(axis=1)
    bands = [b for b in _bands(frac > 0.6, y0) if b[1] - b[0] + 1 >= MAIN_MENU_BAR_MIN_ROWS]
    if not bands:
        return None
    return max(bands, key=lambda b: b[1] - b[0])


def selected_item(frame):
    """Index into MAIN_MENU_ITEMS of the highlighted item (0 = PLAY), or None if no bar / not at an item."""
    band = highlight_band(frame)
    if band is None:
        return None
    centre = (band[0] + band[1]) / 2
    best = min(range(len(MAIN_MENU_ITEM_Y)), key=lambda i: abs(MAIN_MENU_ITEM_Y[i] - centre))
    return best if abs(MAIN_MENU_ITEM_Y[best] - centre) <= MAIN_MENU_Y_TOLERANCE else None


def play_selected(frame):
    return selected_item(frame) == 0


def selected_label(index):
    return MAIN_MENU_ITEMS[index] if index is not None else "unknown"


def read_bright(frame, region, psm=6, scale=2):
    """OCR the light (cream / white) text in one region: list of lowercased words."""
    if pytesseract is None or cv2 is None:
        return []
    left, top, width, height = region
    crop = np.ascontiguousarray(np.asarray(frame)[top:top + height, left:left + width, :3])
    if crop.size == 0:
        return []
    if tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
    big = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    mask = cv2.inRange(big, np.array([200, 190, 120]), np.array([255, 255, 255]))   # RGB: cream + white
    try:
        text = pytesseract.image_to_string(255 - mask, lang="eng", config=f"--oem 3 --psm {int(psm)}")
    except Exception as e:
        print(f"Error during menu OCR: {e}")
        return []
    return str(text).lower().split()


def _word_hits(words, vocab):
    """Distinct vocab words found in the OCR words (exact, a 4+ letter prefix such as 'soci', or a close slip)."""
    hits = set()
    for raw in words:
        t = "".join(ch for ch in str(raw).lower() if ch.isalpha())
        if len(t) < 3:
            continue
        for w in vocab:
            if (t == w or (len(t) >= 4 and (w.startswith(t) or t.startswith(w)))
                    or (len(t) >= 5 and SequenceMatcher(None, t, w).ratio() >= 0.8)):
                hits.add(w)
    return hits


def main_menu_word_hits(words):
    return _word_hits(words, MAIN_MENU_WORDS)


def main_menu_text(frame):
    """The menu column read on its own: the set of menu words found there."""
    return main_menu_word_hits(read_bright(frame, MAIN_MENU_TEXT_REGION))


# Text the main menu never shows but the map / SELECT RESPAWN LOCATION always does. The map's own labels name
# main menu words too ("C) SOCIAL", "1) PHOTOMODE", a "...Season..." challenge): three of those used to call the
# respawn map the main menu, and the bot waited for a main menu that never came, forever.
NOT_MAIN_MENU_WORDS = ("respawn", "photomode", "zoom", "marker", "mapbook", "challenges")


def not_main_menu_words(words):
    """True if the full-screen OCR words contain text that only the map (never the main menu) shows."""
    t = " ".join(str(w).lower() for w in (words or []))
    return any(m in t for m in NOT_MAIN_MENU_WORDS)


def is_main_menu(frame, words=None):
    """
    The main menu, without the INFO badge. Cheap gate first (a highlight bar in the menu column, or the
    full-screen OCR words already naming 3+ menu items), then the menu column itself is OCR'd to confirm.
    Full-screen words can open the gate but never confirm on their own: the menu column must show at least one
    menu word itself. Map-only text on screen (respawn, photomode, zoom ...) means it is not the main menu.
    """
    if words and not_main_menu_words(words):
        return False
    full_hits = main_menu_word_hits(words) if words else set()
    if highlight_band(frame) is None and len(full_hits) < MAIN_MENU_MIN_WORDS:
        return False
    column = main_menu_text(frame)
    if len(column) >= MAIN_MENU_MIN_WORDS:
        return True
    return bool(column) and len(column | full_hits) >= MAIN_MENU_MIN_WORDS


def selected_card(frame):
    """Index into PLAY_SELECT_CARDS of the card with the yellow frame, or None."""
    y0, y1 = PLAY_SELECT_FRAME_ROWS
    mask = yellow_mask(np.asarray(frame)[y0:y1])
    fracs = [mask[:, x0:x1].any(axis=0).mean() for x0, x1 in PLAY_SELECT_CARD_X]
    best = int(np.argmax(fracs))
    return best if fracs[best] >= PLAY_SELECT_FRAME_MIN else None


def play_select_words_hint(words):
    """Cheap gate from the full-screen OCR: the play select screen reads 'worlds' / 'adventure' / 'tab) back'."""
    toks = {"".join(ch for ch in str(w).lower() if ch.isalpha()) for w in (words or [])}
    return bool(toks & {"worlds", "adventure"}) or ("back" in toks and "tab" in toks)


def is_play_select(frame):
    """ADVENTURE / PRIVATE ADVENTURE / HIGH RISK / CUSTOM WORLD cards, or the 'T) MORE INFO  Tab) BACK' hint."""
    titles = _word_hits(read_bright(frame, PLAY_SELECT_TITLE_REGION), PLAY_SELECT_WORDS)
    if len(titles) >= 2:
        return True
    hint = {"".join(ch for ch in w if ch.isalpha()) for w in read_bright(frame, PLAY_SELECT_HINT_REGION, psm=7)}
    return {"more", "info", "back"} <= hint


# ------------------------------------------------------------------ crouching (sneak)
# Crouched, the game draws "[ HIDDEN ]" (or CAUTION / DANGER / DETECTED) top centre between two tall thin brackets.
# The word is small grey text OCR can't read, but the brackets are two 1 px bright vertical bars ~19 px tall at fixed
# x (535 and 742 at 1280x800), 207 px apart whatever the word says.
SNEAK_ROWS = (78, 104)
SNEAK_LEFT_X = (527, 545)
SNEAK_RIGHT_X = (733, 752)
SNEAK_GAP = (195, 220)
SNEAK_BAR_MIN = 14          # contiguous bright rows that make a bracket bar
SNEAK_BRIGHT = 140
SNEAK_BAR_MAX_WIDTH = 3     # columns a real bracket bar spans


def _bar_columns(mask, x_range):
    """x of every column in the range holding a run of SNEAK_BAR_MIN+ bright rows."""
    out = []
    for x in range(*x_range):
        run = best = 0
        for on in mask[:, x]:
            run = run + 1 if on else 0
            best = max(best, run)
        if best >= SNEAK_BAR_MIN:
            out.append(x)
    # A bracket is a thin line: a wide bright patch (a lit wall, the bright menu backdrop) is not one.
    return out if 1 <= len(out) <= SNEAK_BAR_MAX_WIDTH else []


def is_crouched(frame):
    """True when the sneak brackets ([ HIDDEN ]) are on screen: the character is crouching."""
    y0, y1 = SNEAK_ROWS
    f = np.asarray(frame)[y0:y1, :, :3]
    mask = f.min(axis=2) > SNEAK_BRIGHT
    left = _bar_columns(mask, SNEAK_LEFT_X)
    right = _bar_columns(mask, SNEAK_RIGHT_X)
    return any(SNEAK_GAP[0] <= r - l <= SNEAK_GAP[1] for l in left for r in right)


# ------------------------------------------------------------------ challenges screen
# The Challenges screen (Seasons > Challenges): a category list (DAILY / WEEKLY / CHARACTER / SURVIVAL / COMBAT /
# SOCIAL / APPALACHIA / FISHING / BURNING SPRINGS), the challenge rows, "Re-rolls: n", "X) GO TO SEASON  Tab) BACK".
# Its rows name events ("Complete the Event: Mischief Night", "Kill a Lost during the Event") so the event bot took
# it for the HUD of a running event and waited on it for ever. Read from the words alone: no template, any scale.
CHALLENGE_CATEGORIES = ("daily", "weekly", "character", "survival", "combat", "social", "appalachia", "fishing",
                        "burning", "springs")


def challenges_screen_hint(words):
    """True if the OCR words of the screen are the Challenges screen (category list + its own footer / re-roll text)."""
    toks = [str(w).lower() for w in words or []]
    if not toks:
        return False
    text = " ".join(toks)
    letters = set(re.findall(r"[a-z]+", text))
    cats = sum(c in letters for c in CHALLENGE_CATEGORIES)
    extras = sum([
        "re-roll" in text or "reroll" in text or "rollers" in text,         # "Re-rolls: 2" / "Re-rollers: 0"
        "goto" in letters or ("go" in letters and "season" in letters),     # "X) GO TO SEASON"
        "ending" in letters,                                                  # "ENDING IN: 20 HOURS 22 MINS"
        "challenge" in letters or "challenges" in letters,
    ])
    return cats >= 5 or (cats >= 3 and extras >= 2) or (cats >= 2 and extras >= 3)
