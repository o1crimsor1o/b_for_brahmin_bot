"""
Who is on the team, read from the HUD of the 1280x800 game window.

Two sources:
  - the HUD team panel (bottom-left): one member per row, "Name | Title" on the first line of each row.
    Each name line is OCR'd on its own at 3x (psm 7). Reading the whole panel in one go (the old way) mixed the
    avatars, level lines and HP bars into the text and mangled names ("FriendName" -> "fnendnane").
  - the "<name> joined the team." notice (right side, white text in a dark box). The full-screen read only keeps
    yellow pixels, so it hardly ever saw this notice; it is read here from its own region.

Geometry measured on real 1280x800 screenshots: the panel's top-left is 58 px left of / 2 px above the TEAM label,
the first name line is centred 30 px below that, and each member row is 38.5 px tall.
Every function takes an RGB numpy frame of the game window, so they are tested on saved screenshots.
"""
import re

import numpy as np

try:
    import cv2
    import pytesseract
except ImportError:      # lets the module import on a machine without them (the functions then read nothing)
    cv2 = pytesseract = None


NAME_DX = 40               # name line starts this far right of the panel's left edge (after the avatar)
NAME_W = 260               # wide enough for "Name | Title"; the title is cut off at '|'
FIRST_NAME_DY = 30         # first name line centre, below the panel top
ROW_PITCH = 38.5           # px from one member row to the next
NAME_HALF_H = 9            # name line crop: centre - 9 .. centre + 8
MAX_MEMBERS = 4

NOTICE_REGION = (990, 430, 290, 270)   # left, top, width, height: where "<name> joined the team." pops up
NOTICE_BRIGHT_PX = 40      # fewer near-white pixels than this in the region = no notice text there, skip the OCR
JOINED_RE = re.compile(r"([^\s|]{3,})\s+(?:has\s+)?jo[il1]ned\s+(?:the|your)\s+tea[mn]")


def _ocr(crop, psm=7, scale=3, accept=None):
    """OCR one crop, light-on-dark first; the inverted image only if the first reading isn't accepted."""
    if pytesseract is None or crop.size == 0:
        return ""
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    text = ""
    for img in (binary, cv2.bitwise_not(binary)):
        try:
            text = str(pytesseract.image_to_string(img, lang="eng", config=f"--oem 3 --psm {int(psm)}")).strip()
        except Exception:
            text = ""
        if accept is None or accept(text):
            break
    return text


def name_row_boxes(panel_left, panel_top, rows=MAX_MEMBERS):
    """(left, top, width, height) of each member's name line."""
    boxes = []
    for k in range(rows):
        cy = int(panel_top + FIRST_NAME_DY + ROW_PITCH * k)
        boxes.append((int(panel_left + NAME_DX), cy - NAME_HALF_H, NAME_W, 2 * NAME_HALF_H - 1))
    return boxes


def name_from_row(text):
    """'FriendName | Power Patrol Protector' -> 'FriendName'. '' when the row holds no readable name."""
    first = str(text).split("|")[0].strip()
    for tok in first.split():
        if sum(c.isalnum() for c in tok) >= 3:
            return tok.strip(_EDGE_JUNK)
    return ""


_EDGE_JUNK = ".,;:'\"`~-=!?()[]{}"   # OCR specks at a name's edges ('+' and '_' are real name characters)


def _has_name(text):
    """True if a name line holds a readable name."""
    return bool(name_from_row(text))


def read_panel_names(frame, panel_left, panel_top):
    """
    Names on the HUD team panel, top to bottom. Rows are filled from the top, so reading stops at the first row
    with no name (saves the OCR of empty rows).
    """
    frame = np.asarray(frame)
    names = []
    for k, (left, top, w, h) in enumerate(name_row_boxes(panel_left, panel_top)):
        crop = frame[max(0, top):top + h, max(0, left):left + w]
        name = _cached_row(k, (left, top), crop)
        if name is None:
            name = name_from_row(_ocr(crop, psm=7, scale=3, accept=_has_name))
            _row_cache[k] = ((left, top), crop.astype(np.int16), name)
        if not name:
            break
        names.append(name)
    return names


ROW_SAME_DIFF = 6.0     # mean grey difference below which a name line counts as unchanged since the last read
_row_cache = {}


def _cached_row(k, pos, crop):
    """The name read last time from this row, if the row's pixels have barely changed; else None."""
    hit = _row_cache.get(k)
    if not hit or hit[0] != pos or hit[1].shape != crop.shape:
        return None
    return hit[2] if float(np.abs(hit[1] - crop.astype(np.int16)).mean()) < ROW_SAME_DIFF else None


def notice_worth_reading(frame):
    """Cheap pre-check: is there any near-white text where the join notice appears?"""
    if cv2 is None:
        return False
    left, top, w, h = NOTICE_REGION
    crop = np.asarray(frame)[top:top + h, left:left + w]
    if crop.size == 0:
        return False
    return int((cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY) >= 200).sum()) >= NOTICE_BRIGHT_PX


def joined_names(text):
    """Names in '<name> joined the team.' lines of an OCR reading."""
    out = []
    for line in str(text).lower().splitlines():
        m = JOINED_RE.search(line)
        if m:
            out.append(m.group(1).strip(_EDGE_JUNK))
    return out


def read_join_notices(frame):
    """Names from any '<name> joined the team.' notice on screen."""
    if not notice_worth_reading(frame):
        return []
    left, top, w, h = NOTICE_REGION
    crop = np.asarray(frame)[top:top + h, left:left + w]
    return joined_names(_ocr(crop, psm=6, scale=2, accept=lambda t: bool(joined_names(t))))


# ---------------------------------------------------------------- the social menu's PUBLIC TEAMS page
# Cards in two columns (CREATE NEW TEAM top-left, then the teams). The card under the mouse is the selected one: a
# yellow frame round it, and a panel to its LEFT lists the team's members ("580 FriendName ... BOND"), its top
# level with the card's top. Measured on real 1280x800 screenshots.
TEAM_CARD_COLS = [(964, 1110), (1114, 1260)]           # frame x range of each column
TEAM_CARD_ROWS = [(190, 315), (320, 446), (450, 576)]  # frame y range of each visible row
TEAM_CARD_FRAME_MIN = 0.6                              # fraction of a card's top + bottom edges that must be yellow
TEAM_PANEL_X = (712, 957)                              # the members panel, left of the cards
TEAM_PANEL_H = 290
TEAM_NOT_NAMES = {"base", "bonus", "bond", "bonds", "bonds", "your", "teammates"}

# The menu cursor (yellow arrow, tip top-left), as a mask: found on screen to steer the mouse onto a card.
_CURSOR_ROWS = [
    "#....................",
    "###..................",
    ".####................",
    "..#####..............",
    "..##...#.............",
    "...#.....#...........",
    "...##.....##.........",
    "....#.......##.......",
    ".....#........##.....",
    ".....#........###....",
    "......#.......#####..",
    "......##.....########",
    ".......#....#########",
    "........#.#########..",
    "........########.....",
    ".........######......",
    "..........#####......",
    "..........####.......",
    "...........###.......",
    "...........##........",
    "............#........",
]


def yellow_mask(frame):
    """The menu yellow (selection frames, the cursor)."""
    f = np.asarray(frame)[:, :, :3].astype(np.int16)
    r, g, b = f[:, :, 0], f[:, :, 1], f[:, :, 2]
    return (r > 190) & (g > 140) & (b < 150) & (r - b > 60)


def selected_team_card(frame):
    """(row, col) of the framed card on the Public Teams page, or None. (0, 0) is CREATE NEW TEAM."""
    m = yellow_mask(frame)
    best, best_frac = None, 0.0
    for r, (y0, y1) in enumerate(TEAM_CARD_ROWS):
        for c, (x0, x1) in enumerate(TEAM_CARD_COLS):
            xs = slice(x0 + 8, x1 - 8)
            top = m[max(0, y0 - 1):y0 + 3, xs].any(axis=0).mean()
            bottom = m[y1 - 2:y1 + 2, xs].any(axis=0).mean()
            frac = min(top, bottom)
            if frac >= TEAM_CARD_FRAME_MIN and frac > best_frac:
                best, best_frac = (r, c), frac
    return best


def parse_team_members(text):
    """Member names off the team panel's OCR: lines ending in BOND ('580 FriendName BOND'; the level box in
    front reads as junk, so the name is the word just before BOND). The bonus table ('1 BOND +2 INT') ends in INT."""
    out = []
    for line in str(text).splitlines():
        toks = line.split()
        if len(toks) < 2 or not re.fullmatch(r"[^a-z0-9]*b[o0]n[dn]s?[^a-z0-9]*", toks[-1].lower()):
            continue
        name = toks[-2].strip(_EDGE_JUNK)
        if len(name) >= 3 and not name.isdigit() and name.lower() not in TEAM_NOT_NAMES:
            out.append(name)
    return out


def team_panel_region(row):
    """(left, top, width, height) of the members panel when a card in `row` is selected; kept inside the window."""
    y0 = TEAM_CARD_ROWS[row][0]
    return TEAM_PANEL_X[0], y0, TEAM_PANEL_X[1] - TEAM_PANEL_X[0], min(TEAM_PANEL_H, 795 - y0)


def read_team_members(frame, row):
    """Names on the members panel of the selected card (in `row`). [] if the panel isn't there / unreadable."""
    if pytesseract is None:
        return []
    left, top, w, h = team_panel_region(row)
    crop = np.asarray(frame)[top:top + h, left:left + w]
    if crop.size == 0:
        return []
    gray = cv2.resize(cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY), None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    best = []
    for img in (255 - gray, cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]):
        try:
            names = parse_team_members(pytesseract.image_to_string(img, lang="eng", config="--oem 3 --psm 6"))
        except Exception:
            names = []
        if len(names) > len(best):
            best = names
    return best


# ---------------------------------------------------------------- team invites and "team is full"
INVITE_REGION = (900, 480, 380, 220)    # "<name> would like you to join a team." (bottom right, above the HUD)
INVITE_RE = re.compile(r"([^\s|]{3,})\s+wou[l1]d\s+[l1]ike\s+you\s+to\s+join\s+a?\s*tea[mn]", re.I)


def invite_names(text):
    """Names in "<name> would like you to join a team." lines of an OCR reading."""
    out = []
    for line in str(text).splitlines():
        m = INVITE_RE.search(line)
        if m:
            out.append(m.group(1).strip(_EDGE_JUNK))
    return out


def read_invites(frame):
    """Names from any '<name> would like you to join a team.' notice on screen."""
    if cv2 is None:
        return []
    left, top, w, h = INVITE_REGION
    crop = np.asarray(frame)[top:top + h, left:left + w]
    if crop.size == 0 or int((cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY) >= 200).sum()) < NOTICE_BRIGHT_PX:
        return []
    return invite_names(_ocr(crop, psm=6, scale=2, accept=lambda t: bool(invite_names(t))))


def team_full_text(text):
    """'Unable to join team' / 'Team is full' box text."""
    t = " ".join(str(text).lower().split())
    return "unable to join" in t or "team is full" in t or ("full" in t.split() and "team" in t)


FRIEND_MENU_REGION = (720, 150, 250, 640)   # a friend's menu (Accept team invite / Join Public Team / Fast Travel ...)


def menu_bar_text(frame, region=FRIEND_MENU_REGION):
    """Text of the highlighted (yellow bar) choice in a menu: dark text on yellow, so it is cut out and read alone."""
    left, top, w, h = region
    sub = np.asarray(frame)[top:top + h, left:left + w]
    if sub.size == 0:
        return ""
    m = yellow_mask(sub)
    on = np.where(m.mean(axis=1) > 0.5)[0]
    if len(on) < 8:
        return ""
    # the first bar: yellow rows from the first one to the last within a bar's height of it (its text rows in the
    # middle are mostly dark, so they don't count as yellow themselves)
    end = max(i for i in on if i - on[0] <= 40)
    cols = np.where(m[on[0]:end + 1].mean(axis=0) > 0.5)[0]
    if not len(cols):
        return ""
    crop = sub[on[0]:end + 1, cols[0]:cols[-1] + 1]
    return _ocr(crop, psm=7, scale=3).lower()


def is_accept_invite(text):
    """True for the "Accept team invite" choice of a friend's menu."""
    t = str(text).lower()
    return "accept" in t and ("invite" in t or "team" in t)


# ---------------------------------------------------------------- the Friends list's dots
# A small round dot in front of a name on the Friends list: a friend's TEAM INVITE, or someone's FRIEND REQUEST (the
# row's menu then offers "Accept team invite" / an accept for the request). Rows are right-aligned text ending at the
# avatar, 29.85 px apart from the first one at y=202 (1280x800). The dot: a filled ~6x6 blob, centred on the row,
# that starts the name's run of letters; '+' (cross), '.' (low) and '-' (flat) in front of a name don't count.
FRIEND_ROW0 = 202
FRIEND_ROW_PITCH = 29.85
FRIEND_ROWS = 15
FRIEND_ROW_X = (990, 1236)       # where the row text can be (it ends at the avatar)
FRIEND_ROW_HALF = 10


def friend_row_ys(rows=FRIEND_ROWS):
    """Centre y of each visible Friends row, top to bottom."""
    return [int(round(FRIEND_ROW0 + FRIEND_ROW_PITCH * k)) for k in range(rows)]


def _row_components(frame, y):
    """The blobs of text in the row at `y`, left to right, and whether the row is the selected one.

    A blob is (x, y, width, height, area), counted from the crop's top-left.
    """
    x0, x1 = FRIEND_ROW_X
    g = cv2.cvtColor(np.ascontiguousarray(np.asarray(frame)[y - FRIEND_ROW_HALF:y + FRIEND_ROW_HALF + 1, x0:x1, :3]),
                     cv2.COLOR_RGB2GRAY).astype(np.int16)
    med = float(np.median(g))
    selected = med > 110                       # the selected row is a light bar with dark text
    m = (g < med - 50) if selected else (g > max(110, med + 50))
    n, _, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), 8)
    comps = sorted([tuple(int(v) for v in st[i]) for i in range(1, n) if st[i][4] >= 3], key=lambda c: c[0])
    return comps, selected


def friend_row_dot(frame, y):
    """(dot x in the window, row selected?) if the row at y starts with the dot, else None."""
    if cv2 is None:
        return None
    comps, selected = _row_components(frame, y)
    if len(comps) < 3:
        return None
    run = [comps[-1]]                          # the name's run of letters, from the avatar end leftwards
    for c in reversed(comps[:-1]):
        if run[0][0] - (c[0] + c[2]) <= 12:
            run.insert(0, c)
        else:
            break
    if len(run) < 3:
        return None
    x, yy, w, h, area = run[0]
    nxt = run[1]
    centred = abs(yy + h / 2 - FRIEND_ROW_HALF) <= 4
    if (3 <= w <= 10 and 3 <= h <= 10 and abs(w - h) <= 3 and area >= 0.5 * w * h and centred
            and nxt[3] >= 1.4 * h and nxt[0] - (x + w) >= 3):
        return FRIEND_ROW_X[0] + x, selected
    return None


def friend_row_dots(frame, rows=FRIEND_ROWS):
    """[(row index from the top, y, dot x, selected?), ...] for every visible row with the dot."""
    out = []
    for k, y in enumerate(friend_row_ys(rows)):
        d = friend_row_dot(frame, y)
        if d:
            out.append((k, y, d[0], d[1]))
    return out


def friend_row_name(frame, y, dot_x):
    """The name after the dot (status like '(Online)' dropped)."""
    crop = np.asarray(frame)[y - FRIEND_ROW_HALF - 2:y + FRIEND_ROW_HALF + 3, dot_x + 9:FRIEND_ROW_X[1], :3]
    text = _ocr(crop, psm=7, scale=3)
    return re.split(r"\s*\(", text.strip())[0].strip(_EDGE_JUNK + " ")


def friend_row_empty(frame, y):
    """True when the Friends row at y has no text (past the end of a short list)."""
    if cv2 is None:
        return True
    comps, _ = _row_components(frame, y)
    return len(comps) < 3


def friend_row_text(frame, y, accept=None):
    """The whole text of one Friends row ('+Name (Online)'), OCR'd on its own (both polarities: the selected row is
    dark text on the yellow bar). '' when nothing could be read."""
    if cv2 is None:
        return ""
    x0, x1 = FRIEND_ROW_X
    crop = np.asarray(frame)[y - FRIEND_ROW_HALF - 3:y + FRIEND_ROW_HALF + 4, x0:x1, :3]
    return _ocr(crop, psm=7, scale=3, accept=accept).strip()


def read_friend_page(frame, accept=None, rows=FRIEND_ROWS):
    """
    Every visible row of the Friends list in one look: [(row index from the top, text)] for the rows with text,
    top to bottom, and how many rows had text. A short list stops at its first empty row.
    """
    out = []
    for k, y in enumerate(friend_row_ys(rows)):
        if friend_row_empty(frame, y):
            if k and not out:
                continue
            break
        out.append((k, friend_row_text(frame, y, accept)))
    return out


def friend_selected_row(frame, rows=FRIEND_ROWS):
    """Index (from the top) of the selected (light bar) Friends row, or None."""
    if cv2 is None:
        return None
    x0, x1 = FRIEND_ROW_X
    for k, y in enumerate(friend_row_ys(rows)):
        g = cv2.cvtColor(np.ascontiguousarray(np.asarray(frame)[y - 6:y + 7, x0:x1, :3]), cv2.COLOR_RGB2GRAY)
        if float(np.median(g)) > 110:
            return k
    return None


# ---------------------------------------------------------------- which social menu tab is selected
# The selected tab is a yellow-outlined box with its NAME in it ("FRIENDS", "PUBLIC TEAMS" ...); the other tabs are
# bare icons. Reading that box's text is exact, where matching the tab icons mixed up Team / Recent / Public Teams
# over a busy background (the map behind the menu).
SOCIAL_TAB_REGION = (950, 140, 330, 50)
TAB_BOX_MAX_H = 34


def frame_yellow_mask(frame):
    """The yellow of a selection FRAME, a little looser than yellow_mask: a frame line that falls between two pixels
    is drawn half strength ((185, 156, 75), (163, 139, 69) on the TEAM box), and the cream icons beside it are
    never this yellow."""
    f = np.asarray(frame)[:, :, :3].astype(np.int16)
    r, g, b = f[:, :, 0], f[:, :, 1], f[:, :, 2]
    return (r > 150) & (g > 120) & (b < 120) & (r - b > 70)


def social_tab_box(frame):
    """The selected tab's box in the tab bar: (x0, y0, x1, y1), or None. Measured from its top edge down, so the
    highlighted friend row just below the bar (yellow too) doesn't stretch it."""
    l, t, w, h = SOCIAL_TAB_REGION
    m = frame_yellow_mask(np.asarray(frame)[t:t + h, l:l + w])
    rows = np.where(m.sum(axis=1) >= 25)[0]
    if not len(rows):
        return None
    rows = rows[rows <= rows.min() + TAB_BOX_MAX_H]
    band = m[rows.min():rows.max() + 1]
    cols = np.where(band.sum(axis=0) >= 10)[0]
    if not len(cols):
        return None
    x0, y0, x1, y1 = l + cols.min(), t + rows.min(), l + cols.max(), t + rows.max()
    if not (18 <= y1 - y0 <= TAB_BOX_MAX_H and 50 <= x1 - x0 <= 220):
        return None
    return int(x0), int(y0), int(x1), int(y1)


def social_tab_label(frame):
    """'friends' / 'team' / 'public' / 'recent' from the selected tab's box text, or None."""
    b = social_tab_box(frame)
    if b is None:
        return None
    x0, y0, x1, y1 = b
    # Letters only, spaces dropped: "FRIENDS (24/181)" reads "F_RIENDS (24/181)" (the little marker under the F).
    t = re.sub(r"[^a-z]", "", _ocr(np.asarray(frame)[y0 + 2:y1 - 1, x0 + 2:x1 - 1], psm=7, scale=3).lower())
    if "public" in t or "pub" in t:
        return "public"
    if "friend" in t or "frien" in t or "riends" in t:
        return "friends"
    if "recent" in t or "rece" in t:
        return "recent"
    if "team" in t:
        return "team"
    return None
