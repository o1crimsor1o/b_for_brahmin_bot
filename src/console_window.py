"""
The bot log: the launcher's console window (John76.exe). It remembers where it was put and how big it was, and goes
back there the next time the Control Panel opens.

    console_window.restore(load, save)     # once at start: puts the console back where it was last time
    console_window.watch(root, load, save) # saves it a moment after it stops moving / resizing, and when called last

load() -> the config dict, save(key, value) stores one key (ui.load_config / ui.save_config_value).
Stored as config.json "console_window": {"x", "y", "w", "h"} (screen pixels of the whole window).
Only the classic Windows console (conhost, what John76.exe opens) can be moved this way. Windows Terminal hosts its
tabs itself and doesn't let a program move them: there nothing is saved or changed. Never raises.
"""
import ctypes
import sys

KEY = "console_window"
MIN_W, MIN_H = 200, 100
SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010
MONITOR_DEFAULTTONULL = 0


class _Rect(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class WinApi:
    """The few Windows calls used (replaced in the tests)."""

    def __init__(self):
        from ctypes import wintypes
        self.u = ctypes.WinDLL("user32", use_last_error=True)
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        H = ctypes.c_void_p                     # window handles are 64-bit: the default int would cut them
        self.k.GetConsoleWindow.restype, self.k.GetConsoleWindow.argtypes = H, []
        for name in ("IsWindowVisible", "IsIconic", "IsZoomed"):
            f = getattr(self.u, name)
            f.restype, f.argtypes = wintypes.BOOL, [H]
        self.u.GetWindowRect.restype, self.u.GetWindowRect.argtypes = wintypes.BOOL, [H, ctypes.POINTER(_Rect)]
        self.u.SetWindowPos.restype = wintypes.BOOL
        self.u.SetWindowPos.argtypes = [H, H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        self.u.MonitorFromPoint.restype, self.u.MonitorFromPoint.argtypes = H, [_Pt, wintypes.DWORD]

    def window(self):
        hwnd = self.k.GetConsoleWindow()
        # Windows Terminal: the console window is an invisible stand-in with no size of its own
        return hwnd if hwnd and self.u.IsWindowVisible(hwnd) else 0

    def minimised(self, hwnd):
        return bool(self.u.IsIconic(hwnd) or self.u.IsZoomed(hwnd))

    def rect(self, hwnd):
        r = _Rect()
        if not self.u.GetWindowRect(hwnd, ctypes.byref(r)):
            return None
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def on_a_monitor(self, x, y):
        return bool(self.u.MonitorFromPoint(_Pt(int(x), int(y)), MONITOR_DEFAULTTONULL))

    def place(self, hwnd, x, y, w, h):
        return bool(self.u.SetWindowPos(hwnd, 0, int(x), int(y), int(w), int(h), SWP_NOZORDER | SWP_NOACTIVATE))


class _Pt(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def _api():
    if sys.platform != "win32":
        return None
    try:
        return WinApi()
    except Exception:
        return None


def _valid(saved):
    try:
        x, y, w, h = (int(saved[k]) for k in ("x", "y", "w", "h"))
    except (KeyError, TypeError, ValueError):
        return None
    return (x, y, w, h) if w >= MIN_W and h >= MIN_H else None


def restore(load, save=None, api=None):
    """Put the console where it was. True if it was moved. The title bar's spot has to be on a monitor (a screen
    that was unplugged since would hide the window): otherwise it is left where Windows opened it."""
    try:
        api = api or _api()
        if api is None:
            return False
        hwnd = api.window()
        if not hwnd:
            return False
        want = _valid((load() or {}).get(KEY))
        if want is None:
            return False
        x, y, w, h = want
        if not api.on_a_monitor(x + 40, y + 10):
            return False
        return bool(api.place(hwnd, x, y, w, h))
    except Exception:
        return False


def save_now(save, load=None, api=None, last=None):
    """Store the console's place if it changed. Returns the (x, y, w, h) stored / seen, or `last`."""
    try:
        api = api or _api()
        hwnd = api.window() if api else 0
        if not hwnd or api.minimised(hwnd):
            return last
        rect = api.rect(hwnd)
        if rect is None or rect[2] < MIN_W or rect[3] < MIN_H or rect[0] <= -30000:
            return last
        if rect != last:
            old = _valid((load() or {}).get(KEY)) if load else None
            if rect != old:
                save(KEY, {"x": rect[0], "y": rect[1], "w": rect[2], "h": rect[3]})
        return rect
    except Exception:
        return last


def watch(root, load, save, api=None, every_ms=1500):
    """Look every 1.5 s; the place is stored once it has stopped changing (not on every pixel of a drag)."""
    api = api or _api()
    if api is None or getattr(root, "_john76_console_watch", False):
        return
    root._john76_console_watch = True
    st = {"last": None, "seen": None}

    def tick():
        try:
            if not root.winfo_exists():
                return
            hwnd = api.window()
            rect = None if (not hwnd or api.minimised(hwnd)) else api.rect(hwnd)
            if rect is not None and rect == st["seen"]:            # same as a moment ago: it has stopped
                st["last"] = save_now(save, load, api, st["last"])
            st["seen"] = rect
            root.after(every_ms, tick)
        except Exception:
            pass
    root.after(every_ms, tick)
