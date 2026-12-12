"""
The "Pay 5287 Caps to travel to this location?" prompt, read from the pixels of the screen (no picture files):

    - the gold-bordered box at a fixed place of the 1280x800 window (x 368-912, y 312-488)
    - Yes (top) / No (below it): the SELECTED one is a solid yellow block, the other plain text
    - the title line says "Pay N Caps ...": other Yes/No boxes share the frame (Leave team?, Fast travel point ...)

The selected button is what Enter would press. Yes is selected when the box opens (and whenever the mouse is over
it: moving the mouse over a button selects it). So the bot may press Enter on this box ONLY after a fresh look says
No is selected. This module only looks; testmain.decline_pay_caps does the pressing.

state(frame) -> {"box": bool, "selected": "yes" | "no" | None, "caps": bool, "title": str}
    box       the gold frame is on screen
    selected  which button is the yellow block (None: neither / unreadable / the box is still fading in)
    caps      it IS a Pay Caps box: its title says caps / pay, or the title can't be read (never assume harmless)
"""
import numpy as np

try:
    import scrap_vision as sv
except ImportError:            # tests without the OCR stack
    sv = None

BOX = (368, 312, 912, 488)            # left, top, right, bottom of the gold frame
TITLE = (380, 318, 520, 30)           # left, top, width, height of the title line
# Where each button is filled when selected: y0, y1, x0, x1.
YES_BAND = (412, 446, 580, 700)       # y0, y1, x0, x1
NO_BAND = (447, 480, 580, 700)
BORDER_MIN = 380                      # gold pixels on the top / bottom border line (a full line is ~544)
FILL_MIN = 450                        # yellow pixels of a selected button (measured 1140-1310)
FILL_OTHER_MAX = 250                  # the other button is plain text (measured 0)
# Any of these in the title makes it a Pay Caps box.
TITLE_WORDS = ("caps", "cap", "pay", "travel to this")


def _gold(f, y0, y1, x0, x1):
    """The frame's gold in rows y0-y1 and columns x0-x1, as a mask."""
    r = f[y0:y1, x0:x1, 0].astype(np.int16)
    g = f[y0:y1, x0:x1, 1].astype(np.int16)
    b = f[y0:y1, x0:x1, 2].astype(np.int16)
    return (r > 150) & (g > 110) & (b < 110)


def box_visible(f):
    """The gold frame (top and bottom lines) at its fixed place. Cheap: two thin slices."""
    if f is None or f.shape[0] < 500 or f.shape[1] < 960:
        return False
    x0, y0, x1, y1 = BOX
    top = _gold(f, y0 - 2, y0 + 1, x0 - 8, x1 + 8).sum(axis=1).max()
    if top < BORDER_MIN:
        return False
    bot = _gold(f, y1 - 1, y1 + 2, x0 - 8, x1 + 8).sum(axis=1).max()
    return bot >= BORDER_MIN


def _fill(f, band):
    """Pixels of the selected button's yellow in a button's band."""
    y0, y1, x0, x1 = band
    r = f[y0:y1, x0:x1, 0].astype(np.int16)
    g = f[y0:y1, x0:x1, 1].astype(np.int16)
    b = f[y0:y1, x0:x1, 2].astype(np.int16)
    return int(((r > 225) & (g > 175) & (b < 140) & (r - b > 90)).sum())


def selected(f):
    """'yes' / 'no' / None: which button is the yellow block."""
    yes, no = _fill(f, YES_BAND), _fill(f, NO_BAND)
    if yes >= FILL_MIN and no <= FILL_OTHER_MAX:
        return "yes"
    if no >= FILL_MIN and yes <= FILL_OTHER_MAX:
        return "no"
    return None


def title_text(f):
    """The box's title line, "" when it can't be read."""
    if sv is None:
        return ""
    try:
        return sv.ocr(f, TITLE, psm=7, scale=3, accept=lambda t: len(t) >= 4)
    except Exception:
        return ""


def state(f, read_title=True):
    """Look at the box: the dict in the module docstring. read_title=False skips the OCR and calls any such box caps."""
    out = {"box": False, "selected": None, "caps": False, "title": ""}
    if not box_visible(f):
        return out
    out["box"] = True
    out["selected"] = selected(f)
    if not read_title:
        out["caps"] = True            # conservative: any such box could be the Pay Caps one
        return out
    t = title_text(f)
    out["title"] = t
    # an unreadable title counts as caps: a harmless box wrongly treated as caps costs a look, the other way costs caps
    out["caps"] = (not t.strip()) or any(w in t for w in TITLE_WORDS)
    return out


def visible(f):
    """A Pay Caps box (or one that can't be told from it) is on screen."""
    s = state(f)
    return s["box"] and s["caps"]
