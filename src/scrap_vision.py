"""
Reading the Scrap menu off a screenshot of the 1280x800 game window (Bot Resolution).

Everything here takes a frame (numpy RGB array, 800 x 1280) and returns plain values, with no key presses and no
Windows calls, so it can be tested against saved screenshots (tests/test_scrap_vision.py).

Geometry, measured from the reference screenshots (tests/screens/):
  Tab bar        y 86-113. 14 tabs, NEW centred at x 127.5, one tab every 78.75 px. The selected tab is a solid
                 yellow box (~249,225,139) with dark text; Z / C move one tab left / right.
  Item list      x 92-400, rows from y 234, one row every ~28.9 px, 13 rows visible. The selected row is a yellow
                 bar (~191,192,118 -> 255,255,173 gradient) 24 px tall.
  List title     "NEW" / "MY WEAPONS" / "MY ARMOR" at y ~198-224.
  Hint bar       y ~715-748, centred, width depends on the tab:
                 "Space) SCRAP  X) INSPECT  Q) SORT (LOCK)  T) SCRAP ALL JUNK  L) UNLOCK  TAB) EXIT ..."
                 L) UNLOCK = the selected item is LOCKED (L) LOCK = it isn't). Q) SORT (...) = the sort order.
  Workbench      "R) SCRAP ITEMS" prompt at y ~430-450, right of centre, outside the menu.
  Confirm box    "SCRAP THIS ITEM?" (tests/screens/ScrapConfirmPopup.png): a box with a thin gold border
                 (~171,144,69) and a near-black inside (~17,20,20), ~x 403-875, y 240-558 (its height depends on
                 the component list). Title line 8 px below the top border, the ITEM NAME line under it, and
                 "Space) SCRAP  Tab) CANCEL" ~38 px above the bottom border.
  HUD team panel On a big team the HUD team panel (bottom left) covers part of the item list and its footer,
                 which is why the item name is read from the confirm box, not only from the list.
"""
import os
import paths
import re
from difflib import SequenceMatcher

import numpy as np

try:
    import cv2
    import pytesseract
except ImportError:   # lets the module import for geometry-only use
    cv2 = pytesseract = None

# ---------------------------------------------------------------- geometry (1280x800)
TAB_BAR_Y = (86, 113)
TAB_BAR_X = (40, 1238)
TAB_X0 = 127.5
TAB_PITCH = 78.75
TAB_NAMES = ["new", "inventory", "favorites", "weapons", "armor", "apparel", "food/drink", "aid", "misc",
             "holo", "notes", "junk", "mods", "ammo"]
TAB_MIN_COL_PX = 18          # a column of the selected tab box has at least this many highlight pixels (of 27)
TAB_BAR_DARK = 90            # the rest of the tab bar is dark grey (~60,55,45): mean brightness below this
TAB_BAR_DARK_FRAC = 0.6      # ...over at least this share of it, or this isn't the scrap menu's tab bar
TAB_MIN_W = 50               # px: the selected tab box is ~79 wide (overlaid item text is much narrower)

LIST_X = (92, 400)
LIST_Y = (228, 612)
ROW_TOP0 = 234
ROW_PITCH = 28.9
LIST_ROWS = 13
ROW_MIN_PX = 60              # a row of the selected bar has at least this many highlight pixels (the HUD team
                             # panel can cover the left ~215 px of the bar: only ~80 px of it may be visible)
ROW_MIN_H, ROW_MAX_H = 14, 30

TITLE_REGION = (92, 198, 300, 26)          # left, top, width, height
HINT_REGION = (120, 712, 1040, 40)
CONFIRM_REGION = (240, 160, 800, 500)      # where a "Confirm scrap?" box would be (no reference shot yet)
PROMPT_REGION = (560, 395, 600, 60)        # "E) CRAFT  R) SCRAP ITEMS  Space) MODIFY / REPAIR"
WEIGHT_REGION = (96, 617, 140, 22)         # list footer "2314/380 [501.8]": [ ] = total weight of this tab
SCREEN_REGIONS = ((92, 228, 308, 384), (240, 160, 800, 500), HINT_REGION)   # list, middle, hint bar

HIGHLIGHT_LO = np.array([170, 150, 60])
HIGHLIGHT_HI = np.array([255, 255, 195])
HIGHLIGHT_MIN_RB = 60        # R - B: the yellow highlight is >= 60, the cream text (~212,211,167) is ~45

SORT_ORDER = ["default", "val", "wt", "stack wt", "lock"]   # Q cycles through these and wraps
MENU_WORDS = ("scrap", "inspect", "sort", "exit", "extract", "lock")
CONFIRM_WORDS = ("confirm", "scrap?", "are you sure", "scrap this")

tesseract_cmd = None


def to_frame(img):
    """PIL image / array -> RGB uint8 array cropped or padded to exactly 800 x 1280."""
    arr = np.asarray(img.convert("RGB") if hasattr(img, "convert") else img)[:, :, :3]
    out = np.zeros((800, 1280, 3), dtype=np.uint8)
    h, w = min(800, arr.shape[0]), min(1280, arr.shape[1])
    out[:h, :w] = arr[:h, :w]
    return out


def highlight_mask(frame):
    f = frame.astype(np.int16)
    return (np.all((f >= HIGHLIGHT_LO) & (f <= HIGHLIGHT_HI), axis=2)
            & (f[:, :, 0] - f[:, :, 2] >= HIGHLIGHT_MIN_RB))


# ---------------------------------------------------------------- OCR
def ocr(frame, region, psm=7, scale=3, accept=None, save_as=None):
    """OCR one region (both polarities unless the first is accepted). Lowercased readings joined by ' | '."""
    if pytesseract is None:
        return ""
    if tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
    left, top, w, h = [int(v) for v in region]
    crop = frame[max(0, top):top + h, max(0, left):left + w]
    if crop.size == 0:
        return ""
    if save_as:
        try:
            from PIL import Image
            os.makedirs(paths.state("debug"), exist_ok=True)
            Image.fromarray(crop).save(os.path.join(paths.state("debug"), f"{save_as}.png"))
        except Exception:
            pass
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    out = []
    for img in (binary, cv2.bitwise_not(binary)):
        try:
            text = str(pytesseract.image_to_string(img, lang="eng", config=f"--oem 3 --psm {int(psm)}"))
        except Exception:
            text = ""
        text = " ".join(text.lower().split())
        out.append(text)
        if accept is not None and accept(text):
            break
    return " | ".join(t for t in out if t)


# ---------------------------------------------------------------- tabs
def selected_tab_box(frame):
    """(left, right) x of the selected (yellow) tab, or None."""
    y0, y1 = TAB_BAR_Y
    x0, x1 = TAB_BAR_X
    cols = highlight_mask(frame[y0:y1, x0:x1]).sum(axis=0) >= TAB_MIN_COL_PX
    best, x = None, 0
    while x < len(cols):
        if not cols[x]:
            x += 1
            continue
        start = x
        while x < len(cols) and cols[x]:
            x += 1
        if x - start >= TAB_MIN_W and (best is None or x - start > best[1] - best[0]):
            best = (start + x0, x + x0)
    if best is None:
        return None
    # The bar outside the box must be the dark menu strip (a yellow sky behind the HUD is not a tab)
    bar = frame[y0:y1, x0:x1].astype(np.float32).mean(axis=2)
    outside = np.ones(bar.shape[1], dtype=bool)
    outside[best[0] - x0:best[1] - x0] = False
    if (bar[:, outside] < TAB_BAR_DARK).mean() < TAB_BAR_DARK_FRAC:
        return None
    return best


def tab_index_at(x_left, x_right):
    i = int(round(((x_left + x_right) / 2.0 - TAB_X0) / TAB_PITCH))
    return max(0, min(len(TAB_NAMES) - 1, i))


def tab_name_from_text(text):
    """Best TAB_NAMES entry for an OCR reading of a tab label, or None."""
    best, score = None, 0.0
    for reading in str(text).split("|"):
        r = re.sub(r"[^a-z/]", "", reading.lower())
        if not r:
            continue
        for name in TAB_NAMES:
            s = SequenceMatcher(None, r, name.replace(" ", "")).ratio()
            if s > score:
                best, score = name, s
    return best if score >= 0.6 else None


def selected_tab(frame, read_label=True):
    """
    (name, index_by_position) of the selected tab, or (None, None) when no tab is highlighted (menu not open).
    name comes from OCR of the label inside the yellow box (None if it couldn't be read); index_by_position is
    where the box sits in the bar. They disagree only if tabs ever shift (an empty tab dropping out).
    """
    box = selected_tab_box(frame)
    if not box:
        return None, None
    idx = tab_index_at(*box)
    name = None
    if read_label:
        left, right = box
        text = ocr(frame, (left + 2, TAB_BAR_Y[0] + 1, right - left - 4, TAB_BAR_Y[1] - TAB_BAR_Y[0] - 2),
                   psm=7, scale=3, accept=lambda t: tab_name_from_text(t) is not None)
        name = tab_name_from_text(text)
    return name, idx


def title_text(frame):
    return ocr(frame, TITLE_REGION, psm=7, scale=3, accept=lambda t: len(t) >= 3)


# ---------------------------------------------------------------- item list
def selected_row_box(frame):
    """(left, top, width, height) of the selected item bar in the list, or None."""
    x0, x1 = LIST_X
    y0, y1 = LIST_Y
    rows = highlight_mask(frame[y0:y1, x0:x1]).sum(axis=1) >= ROW_MIN_PX
    best, y = None, 0
    while y < len(rows):
        if not rows[y]:
            y += 1
            continue
        start = y
        while y < len(rows) and rows[y]:
            y += 1
        h = y - start
        if start == 0 or y >= len(rows):   # touches the edge of the list area: not a row bar (sky, a banner...)
            continue
        if ROW_MIN_H <= h <= ROW_MAX_H and (best is None or h > best[1]):
            best = (start, h)
    if best is None:
        return None
    top, h = best
    return x0 + 4, y0 + top, (x1 - x0) - 10, h


LOCK_ICON_X = (94, 109)       # the padlock in front of a locked item's name (unlocked names start further right)
LOCK_ICON_MIN_PX = 10         # bright padlock pixels (a locked row shows 18-36, an unlocked one 0)


def row_box(i):
    """(left, top, width, height) of visible list row i (0 = the top row)."""
    x0, x1 = LIST_X
    return x0 + 4, int(round(ROW_TOP0 + ROW_PITCH * i)), (x1 - x0) - 10, 24


def row_locked(frame, i):
    """Visible row i (NOT the selected one) shows the padlock: a locked item. No OCR."""
    _, top, _, _ = row_box(i)
    band = np.asarray(frame)[top + 5:top + 22, LOCK_ICON_X[0]:LOCK_ICON_X[1], :3].astype(np.float32).mean(axis=2)
    return int((band > 150).sum()) >= LOCK_ICON_MIN_PX


SELECTED_LOCK_X = (97, 108)   # the padlock on the selected (yellow) row: dark on the bar
SELECTED_LOCK_MIN_PX = 10     # dark padlock pixels (locked ~20-30, unlocked 0)


def selected_row_locked(frame, box):
    """The selected row (box from selected_row_box) shows the padlock. No OCR, no hint bar."""
    _, top, _, h = box
    band = np.asarray(frame)[top + 4:top + h - 3, SELECTED_LOCK_X[0]:SELECTED_LOCK_X[1], :3]
    return int((band.astype(np.float32).mean(axis=2) < 90).sum()) >= SELECTED_LOCK_MIN_PX


def row_index(box):
    return int(round((box[1] - ROW_TOP0) / ROW_PITCH)) if box else None


def row_text(frame, box):
    """OCR of the selected row (name + lock glyph + star noise)."""
    left, top, w, h = box
    text = ocr(frame, (left, top, w, h), psm=7, scale=3, accept=lambda t: len(re.sub(r"[^a-z]", "", t)) >= 3)
    readings = [r for r in text.split(" | ") if len(re.sub(r"[^a-z]", "", r)) >= 3]
    return readings[0] if readings else text


# Legendary stars show up in the row OCR as symbol noise after the name ("&-gatling tshcvo @ k&wk&kk*"); a plain item
# reads as just its name ("&-gatling gun"). Only used to decide WHEN to reset the selection (see scrapbot).
_STAR_NOISE = set("*@#$%^~=+<>|\\/&{}[]")


def reading_has_stars(text):
    """True: the row shows legendary stars. False: a plain name. None: the reading is empty / unusable."""
    toks = str(text or "").lower().split()
    if len([t for t in toks if sum(c.isalpha() for c in t) >= 3]) == 0:
        return None
    for i, t in enumerate(toks):
        if i == 0:
            t = t.lstrip("".join(_STAR_NOISE) + "-.:'\"`")     # the lock glyph in front of the first word
        noisy = sum(c in _STAR_NOISE for c in t)
        if i > 0 and re.search(r"[a-z0-9][*@#$%^~=+<>|/{}&\\\[\]][a-z0-9]", t):     # "k&wk": a symbol inside a word
            return True
        if noisy and (noisy >= 2 or len(t) <= 3 or "*" in t):
            return True
        if len(t) <= 2 and not any(c.isalnum() for c in t):
            return True
    return False


def list_signature(frame):
    """Small grayscale copy of the item list, to tell whether a key press changed anything."""
    x0, x1 = LIST_X
    y0, y1 = LIST_Y
    gray = frame[y0:y1, x0:x1].astype(np.float32).mean(axis=2)
    return gray[::2, ::2]


def list_changed(sig_a, sig_b, threshold=1.5):
    if sig_a is None or sig_b is None or sig_a.shape != sig_b.shape:
        return True
    return float(np.abs(sig_a - sig_b).mean()) > threshold


def parse_tab_weight(text):
    """'& 2314/380 [501.8]' -> 501.8 (the bracket = total weight of the items in this tab), or None."""
    m = re.search(r"\[\s*(\d+(?:[.,]\d+)?)\s*\]", str(text))
    return float(m.group(1).replace(",", ".")) if m else None


def tab_weight(frame):
    """Total weight of the current tab from the list footer. Drops the moment an item is scrapped."""
    return parse_tab_weight(ocr(frame, WEIGHT_REGION, psm=7, scale=3,
                                accept=lambda t: parse_tab_weight(t) is not None))


CARRY_RE = re.compile(r"(\d{1,5}(?:[.,]\d+)?)\s*/\s*(\d{2,5})")


def parse_carry_weight(text):
    """'2314/380 [501.8]' -> (2314.0, 380.0): what the character carries / can carry (the list footer). None if the
    text has no 'x/y'. The bracket (this tab's weight) is not part of it, and neither is the Caps '3022/40000'
    that sits at the right end of the footer (WEIGHT_REGION stops before it)."""
    m = CARRY_RE.search(str(text))
    if not m:
        return None
    return float(m.group(1).replace(",", ".")), float(m.group(2))


def carry_weight(frame):
    """(carried, capacity) from the list footer, or None if it can't be read."""
    return parse_carry_weight(ocr(frame, WEIGHT_REGION, psm=7, scale=3,
                                  accept=lambda t: parse_carry_weight(t) is not None))


def screen_signature(frame):
    """Cheap grayscale thumbnails of the list, the middle of the screen and the hint bar."""
    out = []
    for left, top, w, h in SCREEN_REGIONS:
        out.append(frame[top:top + h, left:left + w].astype(np.float32).mean(axis=2)[::4, ::4])
    return out


def screen_changed(sig_a, sig_b, threshold=3.0):
    """True if any of the regions changed noticeably (a box popped up, the list moved...)."""
    return any(float(np.abs(a - b).mean()) > threshold for a, b in zip(sig_a, sig_b))


# ---------------------------------------------------------------- hint bar
def hint_text(frame):
    return ocr(frame, HINT_REGION, psm=7, scale=2, accept=lambda t: sum(w in t for w in MENU_WORDS) >= 3)


def parse_sort(text):
    """'q) sort (lock)' -> 'lock', 'q)sort |)' -> 'default', no 'sort' at all -> None."""
    t = str(text).lower()
    m = re.search(r"sort\s*\(\s*([a-z ]+?)\s*\)", t)
    if m:
        mode = " ".join(m.group(1).split())
        for known in SORT_ORDER:
            if SequenceMatcher(None, mode, known).ratio() >= 0.75:
                return known
        return mode
    return "default" if "sort" in t else None


def parse_hint(text):
    """{'in_menu', 'locked' (True/False/None), 'sort'} from a hint bar reading."""
    t = str(text).lower()
    in_menu = sum(w in t for w in MENU_WORDS) >= 3
    locked = None
    if re.search(r"un\s*lock", t):
        locked = True
    elif re.search(r"\)\s*lock\b", t) or "l)lock" in t.replace(" ", ""):
        locked = False
    return {"in_menu": in_menu, "locked": locked, "sort": parse_sort(t) if in_menu else None}


# ---------------------------------------------------------------- the "SCRAP THIS ITEM?" box
POPUP_X = (250, 1030)        # x range searched for the box border
POPUP_LINE_MIN_PX = 300      # a border line is at least this many px of border colour...
POPUP_LINE_THIN_PX = 100     # ...with fewer than this 3 px above and below (a line, not a patch of orange sky)
POPUP_DARK = 45              # the inside of the box is darker than this


def _border_mask(frame):
    a = frame.astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return (r >= 95) & (g >= 80) & (g <= 215) & (b >= 30) & (b <= 115) & (r - b >= 50)   # the top border can be dim (104,89,44)


def popup_box(frame):
    """(left, top, width, height) of a gold-bordered message box (the scrap confirm box), or None. Pixels only."""
    x0, x1 = POPUP_X
    m = _border_mask(frame[:, x0:x1])
    cnt = m.sum(axis=1)
    lines = [y for y in range(4, frame.shape[0] - 4)
             if cnt[y] >= POPUP_LINE_MIN_PX and cnt[y - 3] < POPUP_LINE_THIN_PX and cnt[y + 3] < POPUP_LINE_THIN_PX]
    if len(lines) < 2:
        return None
    gray = frame.astype(np.float32).mean(axis=2)
    for top in lines:
        xs = np.where(m[top])[0]
        left, right = int(xs[0]) + x0, int(xs[-1]) + x0
        inner = gray[top + 3:top + 9, left + 6:right - 6]
        if inner.size == 0 or (inner < POPUP_DARK).mean() < 0.8:
            continue
        for bottom in lines:
            if 120 <= bottom - top <= 620:
                inner_b = gray[bottom - 8:bottom - 2, left + 6:right - 6]
                if inner_b.size and (inner_b < POPUP_DARK).mean() >= 0.6:
                    return left, top, right - left, bottom - top
    return None


def scrap_popup(frame):
    """
    None if no box is up. Otherwise {"is_scrap", "title", "name", "box"}: is_scrap = it is the SCRAP THIS ITEM?
    box, name = the item it would scrap (OCR, with its star noise), read straight from the box.
    """
    box = popup_box(frame)
    if not box:
        return None
    left, top, w, h = box
    title = ocr(frame, (left + 4, top + 8, w - 8, 24), psm=7, scale=3, accept=lambda t: "scrap" in t or "item" in t)
    name = ocr(frame, (left + 4, top + 29, w - 8, 26), psm=7, scale=3,
               accept=lambda t: len(re.sub(r"[^a-z]", "", t)) >= 4).split(" | ")[0]
    is_scrap = "scrap" in title and ("item" in title or "this" in title)
    if not is_scrap:   # title unreadable: the button line says it too
        buttons = ocr(frame, (left + 4, top + h - 38, w - 8, 30), psm=7, scale=3, accept=lambda t: "cancel" in t)
        is_scrap = "scrap" in buttons and "cancel" in buttons
    return {"is_scrap": is_scrap, "title": title, "name": name, "box": box}


def highlighted_option(frame, box, min_px=40):
    """(left, top, width, height) of the yellow-highlighted choice inside a message box, or None."""
    left, top, w, h = box
    m = highlight_mask(frame[top:top + h, left:left + w])
    rows = np.where(m.sum(axis=1) >= min_px)[0]
    if not len(rows):
        return None
    runs, start, prev = [], rows[0], rows[0]
    for y in rows[1:]:
        if y != prev + 1:
            runs.append((start, prev))
            start = y
        prev = y
    runs.append((start, prev))
    a, b = max(runs, key=lambda r: r[1] - r[0])
    if b - a + 1 < 12:
        return None
    cols = np.where(m[a:b + 1].sum(axis=0) >= (b - a + 1) // 2)[0]
    if not len(cols):
        return None
    return left + int(cols[0]), top + int(a), int(cols[-1] - cols[0] + 1), int(b - a + 1)


# ---------------------------------------------------------------- popups / prompts
def confirm_visible(frame, hint=None, save_as=None):
    """True if the 'Confirm scrap?' box is up (its text in the middle of the screen, or a Yes/No hint bar)."""
    text = ocr(frame, CONFIRM_REGION, psm=6, scale=2,
               accept=lambda t: any(w in t for w in CONFIRM_WORDS), save_as=save_as)
    if any(w in text for w in CONFIRM_WORDS):
        return True
    h = str(hint if hint is not None else hint_text(frame))
    return ("yes" in h and ("no" in h.split() or "cancel" in h)) and "inspect" not in h


def workbench_prompt_visible(frame):
    text = ocr(frame, PROMPT_REGION, psm=6, scale=2, accept=lambda t: "scrap" in t)
    return "scrap item" in text or "r) scrap" in text or "r)scrap" in text
