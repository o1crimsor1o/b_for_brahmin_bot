"""
Friend icons: the small square picture at the right end of a friend's row on the in-game Friends list, kept so the
Control Panel can show it next to the friend's name.

The bot cuts the icon out of a screenshot of the friend's row (the row can be selected / yellow or not: the icon is
found by its detail, not its background), keeps it as friend_icons/<name>.png (next to fo76bot.log, same place as
event_stats.json) and, whenever it sees that friend again, only replaces it when the new one is clearly different.
The Control Panel reads the same folder. Nothing here needs the game, so it is all testable on its own.

  friend_icons.extract_icon(row_image)          -> square RGB image, or None (nothing icon-like in the row)
  friend_icons.update(name, icon)               -> "new" | "updated" | "same" | "rejected"
  friend_icons.icon_path(name)                  -> path of the saved icon, or None

The icon is also the one FIXED landmark of a row on the new-look list: names are right-aligned and the status text
("(Online)", "(Private)", nothing = in your server) follows the name, so their x moves from row to row, but the icon
always sits at the same spot of the row and rows are one bar-height apart. So, from the selected row's bar once:

  friend_icons.icon_geometry(bar_image)                  -> (inset, top, side): where the icon is inside a row
  friend_icons.visible_row_icons(frame, bar, geom)       -> every visible row cut at those same spots
  friend_icons.candidates(icon, known)                   -> which saved friend icon(s) a row's icon is
  friend_icons.load_known(names)                         -> {normalised name: saved icon}

Two friends can share a default avatar, so candidates() may return several names: the caller settles that by reading
the row's name.
"""
import logging
import os
import paths
import re

import log_once

# Sub folder of the state folder.
ICON_DIR = "friend_icons"

# ---- where the icon sits in a row (tune here if the game's list looks different) ----
SEARCH_WIDTH_ROWS = 2.2     # the icon is looked for in the right-hand part of the row, this many row-heights wide
MIN_SIDE_ROWS = 0.45        # an icon is at least this fraction of the row height ...
MAX_SIDE_ROWS = 1.15        # ... and at most this (the row height is the icon's upper bound)
FALLBACK_SIDE_ROWS = 0.85   # nothing detected: a square this fraction of the row height, flush right
FALLBACK_INSET = 3          # px kept free at the right edge in that case
# Smallest side of an icon, in pixels.
MIN_ICON_PX = 10
MIN_ASPECT = 0.6            # width / height of a picture-like block must be within 0.6 .. 1/0.6 to be an icon
REL_DETAIL = 0.1            # a column / row is 'picture' when its detail is this fraction of the strongest one
MIN_DETAIL = 7.0            # luminance spread (0-255) a crop needs to count as a picture rather than flat colour

# ---- "significantly different" ----
COMPARE_SIZE = 32           # both pictures are shrunk to this before comparing
SAME_ABOVE = 0.65           # similarity (0-1) at or above this = the same icon (e.g. only the row background moved)
SMALL_FILE_PX = 64          # stored icons are kept at their cut-out size, shrunk only if bigger than this


def norm(name):
    """A friend's name as a file name: lower case letters and digits only."""
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def base_dir():
    """The state folder."""
    return paths.state_dir()


def icon_dir():
    """Where the icons are saved."""
    return os.path.join(base_dir(), ICON_DIR)


def icon_path(name):
    """Absolute path of this friend's saved icon, or None."""
    key = norm(name)
    if not key:
        return None
    path = os.path.join(icon_dir(), key + ".png")
    return path if os.path.isfile(path) else None


def signature(names):
    """Cheap 'did any icon change?' value for the Control Panel: [(name, mtime), ...] of the icons that exist."""
    out = []
    for n in names:
        p = icon_path(n)
        out.append((norm(n), os.path.getmtime(p) if p else 0.0))
    return tuple(out)


# ---------------------------------------------------------------------------------------------- cutting out
def _luma(img):
    """Brightness of every pixel, 0-255."""
    import numpy as np
    return np.asarray(img.convert("L"), dtype=np.float32)


def _runs(active, max_gap):
    """[(start, end)] of consecutive True entries, runs closer than max_gap + 1 merged."""
    runs, start, last = [], None, None
    for i, a in enumerate(active):
        if not a:
            continue
        if start is None:
            start = last = i
        elif i - last - 1 <= max_gap:
            last = i
        else:
            runs.append((start, last))
            start = last = i
    if start is not None:
        runs.append((start, last))
    return runs


def _fallback_box(w, h):
    """Where the icon should be when nothing could be detected."""
    side = max(MIN_ICON_PX, min(h, int(round(h * FALLBACK_SIDE_ROWS))))
    right = w - FALLBACK_INSET
    top = max(0, (h - side) // 2)
    return max(0, right - side), top, right, min(h, top + side)


def _detail(lum, axis):
    """Brightness change per column (axis=0) or per row (axis=1): how much 'picture' is in it."""
    import numpy as np
    dx = np.pad(np.abs(np.diff(lum, axis=1)), ((0, 0), (0, 1)))
    dy = np.pad(np.abs(np.diff(lum, axis=0)), ((0, 1), (0, 0)))
    return (dx + dy).mean(axis=axis)


def find_icon_box(row_image):
    """(left, top, right, bottom) of the icon inside a row screenshot, from where the picture has detail. Works for
    a selected (yellow) row and an unselected one alike: only changes in brightness count, not the background."""
    w, h = row_image.size
    win = min(w, int(h * SEARCH_WIDTH_ROWS))
    x_off = w - win
    lum = _luma(row_image)[:, x_off:]
    floor = MIN_DETAIL * 0.4
    col = _detail(lum, 0)
    if col.max() < floor:
        return None
    runs = _runs(col > max(floor, REL_DETAIL * col.max()), max_gap=max(3, h // 4))
    runs = [r for r in runs if (r[1] - r[0] + 1) >= max(3, int(h * 0.2))]
    if not runs:
        return None
    x0, x1 = runs[-1]                      # the right-most picture-like block
    x0 += 1                                # a column's detail is its change to the NEXT one: the first flagged one is the background just left of the icon
    rowd = _detail(lum[:, x0:x1 + 1], 1)
    if rowd.max() < floor:
        return None
    yr = _runs(rowd > max(floor, REL_DETAIL * rowd.max()), max_gap=max(2, h // 6))
    if not yr:
        return None
    y0, y1 = min(r[0] for r in yr) + 1, max(r[1] for r in yr)
    bw, bh = x1 - x0 + 1, y1 - y0 + 1
    if not (MIN_ASPECT <= bw / float(bh) <= 1.0 / MIN_ASPECT):
        return None                        # not square: text, a scroll bar ...
    side = max(bw, bh)
    if side < max(MIN_ICON_PX, h * MIN_SIDE_ROWS) or side > h * MAX_SIDE_ROWS + 2:
        return None
    cx, cy = x_off + (x0 + x1) / 2.0, (y0 + y1) / 2.0
    left = min(max(0, int(round(cx - side / 2.0))), max(0, w - side))
    top = min(max(0, int(round(cy - side / 2.0))), max(0, h - side))
    return left, top, min(w, left + side), min(h, top + side)


_learned = {}   # (row width, row height) -> (inset from the row's right edge, top, side): the largest icon box seen


def _use_learned(key, box):
    """The game draws every icon at the same size and spot in a row. An icon whose edge happens to match the row's
    brightness is detected a little smaller, so the biggest box seen for this row size is reused for the rest."""
    w = key[0]
    if box is not None:
        side = box[2] - box[0]
        g = _learned.get(key)
        if g is None or side > g[2]:
            _learned[key] = g = (w - box[2], box[1], side)
    g = _learned.get(key)
    if g is None:
        return box
    inset, top, side = g
    return w - inset - side, top, w - inset, top + side


def extract_icon(row_image, use_learned=True):
    """The icon cut out of a screenshot of one Friends-list row, as a square RGB image, or None when the row has no
    picture in it (blank / a loading row / a list gap). use_learned=False: always find the icon in this very picture
    (a row that was cropped by eye, not by its highlight bar)."""
    row = row_image.convert("RGB")
    w, h = row.size
    if w < MIN_ICON_PX or h < MIN_ICON_PX:
        return None
    box = find_icon_box(row)
    if use_learned:
        box = _use_learned((w, h), box)
    if box is None:
        box = _fallback_box(w, h)
    icon = row.crop(box)
    iw, ih = icon.size
    if iw < MIN_ICON_PX or ih < MIN_ICON_PX:
        return None
    if _luma(icon).std() < MIN_DETAIL:
        return None                         # flat colour: nothing to keep
    if abs(iw - ih) > 1:                    # keep it square
        s = min(iw, ih)
        icon = icon.crop((0, 0, s, s))
    return icon


# ---------------------------------------------------------------------------------------------- comparing
def _features(img):
    """(brightness, edge strength) of a picture at COMPARE_SIZE."""
    import numpy as np
    from PIL import Image
    small = img.convert("L").resize((COMPARE_SIZE, COMPARE_SIZE), Image.BILINEAR)
    a = np.asarray(small, dtype=np.float32)
    gy, gx = np.gradient(a)
    edges = np.hypot(gx, gy)
    return a, edges


def _corr(a, b):
    """Correlation of two pictures, -1 to 1. Two flat ones count as equal."""
    import numpy as np
    a, b = a.ravel() - a.mean(), b.ravel() - b.mean()
    da, db = np.linalg.norm(a), np.linalg.norm(b)
    if da < 1e-6 and db < 1e-6:
        return 1.0
    if da < 1e-6 or db < 1e-6:
        return 0.0
    return float(np.dot(a, b) / (da * db))


def similarity(a, b):
    """0-1: how alike two icons are. Compares the SHAPE (edges) and the brightness pattern after removing overall
    brightness / contrast, so the same icon on a yellow selected row and on a dark one still scores high, and a
    different icon scores low."""
    ga, ea = _features(a)
    gb, eb = _features(b)
    return max(0.0, max(_corr(ea, eb), _corr(ga, gb)))


def significantly_different(old, new):
    """True if `new` is another picture than `old`."""
    # compared without the edge: a SELECTED row draws a yellow frame round its icon, an unselected one does not, and
    # that frame alone must not make the same picture look "changed"
    return similarity(_core(old), _core(new)) < SAME_ABOVE


# ---------------------------------------------------------------------------------------------- saving
def _stored(icon):
    """The icon as it is saved: RGB, at most SMALL_FILE_PX wide."""
    from PIL import Image
    icon = icon.convert("RGB")
    if max(icon.size) > SMALL_FILE_PX:
        icon = icon.resize((SMALL_FILE_PX, SMALL_FILE_PX), Image.LANCZOS)
    return icon


def update(name, icon):
    """
    Keep `icon` for this friend. No icon saved yet -> saved ("new"). One saved -> replaced only if the new one is
    significantly different ("updated"), else left alone ("same"). Returns "rejected" for an unusable crop.
    """
    from PIL import Image
    key = norm(name)
    if not key or icon is None or min(icon.size) < MIN_ICON_PX or _luma(icon).std() < MIN_DETAIL:
        return "rejected"
    os.makedirs(icon_dir(), exist_ok=True)
    path = os.path.join(icon_dir(), key + ".png")
    new = _stored(icon)
    if os.path.isfile(path):
        try:
            with Image.open(path) as old:
                old = old.convert("RGB")
            if not significantly_different(old, new):
                return "same"
            state = "updated"
        except Exception:
            state = "updated"               # unreadable file: replace it
    else:
        state = "new"
    tmp = path + ".tmp"
    new.save(tmp, format="PNG")
    os.replace(tmp, path)                   # the Control Panel never sees a half-written file
    return state


# ---------------------------------------------------------------------------------------------- the icon column
# Every row of the list has its icon at the same spot (right-aligned, same size) and the rows are one bar-height apart.
# So once the selected row's bar (the yellow bar) and the icon inside it are measured, every other visible row can be
# cut out at fixed offsets, with no walking down the list and no searching.
IDENTIFY_MIN = 0.80         # similarity (0-1) a row's icon needs to count as 'this is a saved friend's icon'
IDENTIFY_TIE = 0.08         # saved icons scoring within this of the best are ALL candidates (shared default avatars)
MAX_ROWS_EACH_WAY = 24      # never walk further than this many rows above / below the selected one
EMPTY_ROWS_STOP = 2         # ... and stop after this many rows in a row without a picture in the icon spot


def icon_geometry(bar_image):
    """
    Where the icon sits inside a row, measured on a crop of the SELECTED row's bar: (inset, top, side) = pixels from
    the bar's right edge to the icon's right edge, from the bar's top to the icon's top, and the icon's side.
    None when no icon could be found in that crop.
    """
    box = find_icon_box(bar_image.convert("RGB"))
    if box is None:
        return None
    left, top, right, bottom = box
    return bar_image.size[0] - right, top, max(right - left, bottom - top)


def row_icon_box(row_box, geometry):
    """(left, top, right, bottom) of the icon of the row row_box = (left, top, width, height) (all in one coordinate
    system, e.g. screen pixels), from geometry = icon_geometry(...)."""
    inset, dy, side = geometry
    left, top, w, h = row_box
    right = left + w - inset
    return right - side, top + dy, right, top + dy + side


def visible_row_icons(frame, bar_box, geometry, origin=(0, 0)):
    """
    Every visible row's icon, cut at the fixed spot. frame = screenshot (PIL), bar_box = (left, top, w, h) of the
    selected row's bar in screen coordinates, origin = screen position of the frame's top-left pixel.
    Returns [(offset, row_box, icon)], offset 0 = the selected row, -1 = the row above it, +1 = below ...; ordered
    top to bottom. A spot with no picture in it ends the walk in that direction (after EMPTY_ROWS_STOP of them).
    """
    left, top, w, h = bar_box
    fw, fh = frame.size
    frame = frame.convert("RGB")
    rows = {}
    for step in (1, -1):
        empty = 0
        for k in range(0 if step == 1 else 1, MAX_ROWS_EACH_WAY + 1):
            offset = k * step
            box = (left, top + offset * h, w, h)
            il, it, ir, ib = row_icon_box(box, geometry)
            x0, y0, x1, y1 = il - origin[0], it - origin[1], ir - origin[0], ib - origin[1]
            if x0 < 0 or y0 < 0 or x1 > fw or y1 > fh:
                break                                   # the row is (partly) off the screen
            icon = frame.crop((x0, y0, x1, y1))
            if _luma(icon).std() < MIN_DETAIL:
                empty += 1
                if empty >= EMPTY_ROWS_STOP:
                    break
                continue
            empty = 0
            rows[offset] = (offset, box, icon)
    return [rows[o] for o in sorted(rows)]


def load_known(names):
    """{normalised name: saved icon (RGB)} of the friends in `names` that have a saved icon."""
    from PIL import Image
    known = {}
    for n in names:
        p = icon_path(n)
        if not p:
            continue
        try:
            with Image.open(p) as im:
                known[norm(n)] = im.convert("RGB")
        except Exception as e:
            log_once.note(logging.getLogger("Fo76Bot"), ("friend-icon", p), f"Couldn't read friend icon {p}: {e!r}")
    return known


CORE_MARGIN = 0.12          # fraction of the side ignored on every edge when identifying: the SELECTED row draws a yellow
                            # frame round its icon, which an unselected row does not have


def _core(img):
    """The picture without its edge (CORE_MARGIN), or whole when it is too small for that."""
    w, h = img.size
    m = int(round(min(w, h) * CORE_MARGIN))
    return img.crop((m, m, w - m, h - m)) if m and w - 2 * m >= 8 and h - 2 * m >= 8 else img


def candidates(icon, known):
    """
    Which saved icons a row's icon could be: [(normalised name, similarity)], best first. Only icons at or above
    IDENTIFY_MIN, and only those within IDENTIFY_TIE of the best: a friend with a unique avatar gives one name,
    friends who share a default avatar give all of them (read the row's name to tell them apart).
    """
    core = _core(icon)
    scored = sorted(((similarity(core, _core(k)), n) for n, k in known.items()), reverse=True)
    if not scored or scored[0][0] < IDENTIFY_MIN:
        return []
    best = scored[0][0]
    return [(n, round(sc, 3)) for sc, n in scored if sc >= IDENTIFY_MIN and best - sc <= IDENTIFY_TIE]
