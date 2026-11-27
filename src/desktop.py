"""
The desktop as the bot sees it: the game window, the screen, keys and mouse, all on X11 (x11.py, through ctypes).

Coordinates: the bot was built for a 1280x800 game at the top-left corner of the screen, so everything it reads or
points at is taken relative to the GAME WINDOW (its inside's top-left = 0, 0), wherever the desktop put it (a top
panel, another monitor). Without a game window they fall back to the screen.

Keys are given as PC set-1 scan codes (press.SCAN_CODES); for the main block they equal Linux evdev key codes, and
an X key code is evdev + 8. Arrow keys and the other "extended" keys map through EXTENDED_EVDEV.
"""
import collections
import subprocess
import sys
import time

import x11

GAME_TITLES = ("Fallout76", "Project76")
GAME_TTL = 1.0              # the game window is looked up at most this often
_game = {"win": 0, "t": 0.0}

Box = collections.namedtuple("Box", "left top width height")


# ---------------------------------------------------------------- windows
def find_window(titles=GAME_TITLES):
    """The first window titled exactly like one of `titles`, in the order given (case-insensitive), or 0."""
    for title in titles:
        w = x11.find([title])
        if w:
            return w
    return 0


def game_window():
    """The game's X window (cached for GAME_TTL), or 0."""
    now = time.time()
    if _game["win"] and now - _game["t"] < GAME_TTL:
        return _game["win"]
    _game.update(win=find_window(), t=now)
    return _game["win"]


def geometry(win):
    """(left, top, width, height) of a window's inside on the screen, or None."""
    return x11.geometry(win) if win else None


def game_origin():
    """(left, top) of the game window's inside on the screen, or (0, 0) when there is no game window."""
    g = geometry(game_window())
    return (g[0], g[1]) if g else (0, 0)


def activate(win):
    x11.activate(win)


def active_window():
    return x11.active()


def is_minimized(win):
    return bool(x11.is_minimized(win))


def is_maximized(win):
    return bool(x11.is_maximized(win))


def move_resize(win, x=None, y=None, w=None, h=None):
    x11.move_resize(win, x, y, w, h)


def is_decorated(win):
    return bool(x11.is_decorated(win))


def set_decorated(win, on):
    x11.set_decorated(win, on)


def screen_size():
    return x11.screen_size()


def work_area():
    """(left, top, right, bottom) of the screen minus panels."""
    return x11.work_area()


def work_area_at(x, y):
    """The work area if (x, y) is on the screen, else None (a monitor that was unplugged)."""
    w, h = screen_size()
    return tuple(int(v) for v in work_area()) if 0 <= int(x) < w and 0 <= int(y) < h else None


# ---------------------------------------------------------------- seeing
def grab(region=None):
    """RGB numpy array of `region` (left, top, width, height) in game coordinates, or of the screen without a game."""
    import numpy as np
    win = game_window()
    if win:
        a = x11.capture(win, region)
        if a is not None and a.size and a.max() > 0:
            return a
        # Some desktops (no compositor) can't read a hidden / GL window: read the screen where the window is.
        ox, oy = game_origin()
        if region:
            l, t, w, h = region
            r = (l + ox, t + oy, w, h)
        else:
            g = geometry(win)
            r = (ox, oy, g[2], g[3]) if g else None
        b = x11.capture(0, r)
        if b is not None:
            return b
        return a if a is not None else np.zeros((int(region[3]) if region else 800,
                                                 int(region[2]) if region else 1280, 3), np.uint8)
    a = x11.capture(0, region)
    if a is None:
        w, h = (int(region[2]), int(region[3])) if region else (1280, 800)
        a = np.zeros((h, w, 3), np.uint8)
    return a


def _as_bgr(img, gray):
    """A picture (PIL image, RGB array or file path) as a contiguous OpenCV array (BGR, or grey)."""
    import cv2
    import numpy as np
    from PIL import Image
    if isinstance(img, str):
        a = cv2.imread(img, cv2.IMREAD_GRAYSCALE if gray else cv2.IMREAD_COLOR)
        if a is None:
            raise OSError(f"Failed to read {img}")
        return a
    if isinstance(img, Image.Image):
        a = np.asarray(img.convert("RGB"))[:, :, ::-1]
    else:
        a = np.asarray(img)
        if a.ndim == 3 and a.shape[2] == 4:
            a = a[:, :, :3]
    a = np.ascontiguousarray(a)
    if gray and a.ndim == 3:
        a = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)
    return a


def locate_all(needle, haystack, confidence=0.999, grayscale=False, region=None, limit=1000):
    """Every place `needle` matches in `haystack` at or above `confidence` (normalised cross-correlation), as Boxes
    in haystack coordinates. [] when nothing matches; ValueError when the needle is bigger than where it's sought."""
    import cv2
    import numpy as np
    n, hay = _as_bgr(needle, grayscale), _as_bgr(haystack, grayscale)
    ox = oy = 0
    if region:
        ox, oy = int(region[0]), int(region[1])
        hay = hay[oy:oy + int(region[3]), ox:ox + int(region[2])]
    if n.shape[0] > hay.shape[0] or n.shape[1] > hay.shape[1]:
        raise ValueError("needle dimension(s) exceed the haystack image or region dimensions")
    res = np.nan_to_num(cv2.matchTemplate(hay, n, cv2.TM_CCOEFF_NORMED), nan=0.0, posinf=0.0, neginf=0.0)
    ys, xs = np.where(res >= confidence)
    h, w = n.shape[:2]
    return [Box(int(x) + ox, int(y) + oy, w, h) for x, y in list(zip(xs, ys))[:limit]]


def center(box):
    return int(box[0] + box[2] / 2), int(box[1] + box[3] / 2)


# ---------------------------------------------------------------- pressing
# E0-prefixed ("extended") scan codes -> evdev key codes: arrows, Home / End / PgUp / PgDn / Ins / Del, keypad
# Enter and /, right Ctrl / Alt, the Windows and menu keys.
EXTENDED_EVDEV = {0x48: 103, 0x50: 108, 0x4B: 105, 0x4D: 106, 0x1C: 96, 0x1D: 97, 0x38: 100, 0x47: 102, 0x4F: 107,
                  0x49: 104, 0x51: 109, 0x52: 110, 0x53: 111, 0x35: 98, 0x5B: 125, 0x5C: 126, 0x5D: 127}
LEFT, MIDDLE, RIGHT = 1, 2, 3
WHEEL_UP, WHEEL_DOWN = 4, 5


def keycode(scan, extended=False):
    """X key code for a set-1 scan code, or 0 if it has none."""
    evdev = EXTENDED_EVDEV.get(scan) if extended else scan
    return evdev + 8 if evdev else 0


def key(scan, down, extended=False):
    kc = keycode(scan, extended)
    if kc:
        x11.key(kc, down)


def button(n, down):
    x11.button(n, down)


def move_rel(dx, dy):
    if dx or dy:
        x11.move_rel(dx, dy)


def wheel(clicks):
    """Mouse wheel notches: positive = up, negative = down."""
    b = WHEEL_UP if clicks > 0 else WHEEL_DOWN
    for _ in range(abs(int(clicks))):
        x11.button(b, True)
        x11.button(b, False)


# ---------------------------------------------------------------- telling the player
def message_box(text, title):
    """A desktop notice (zenity, kdialog or notify-send, whichever is there); stderr if none is."""
    text, title = str(text), str(title)
    for cmd in (["zenity", "--info", "--no-wrap", f"--title={title}", f"--text={text}"],
                ["kdialog", "--title", title, "--msgbox", text], ["notify-send", title, text]):
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except (OSError, ValueError):
            continue
    print(f"[{title}] {text}", file=sys.stderr)
