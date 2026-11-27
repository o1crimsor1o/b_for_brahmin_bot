"""
Linux stand-ins for the Windows-only pieces the bot was written against, so the same code runs on Linux.

Imported first by every module that touches them (a no-op on Windows). On Linux it puts small modules in their place:

    win32gui / win32api / win32con ... the handful of window, monitor and mouse calls the bot uses, on X11 (x11.py)
    ctypes.windll ...................... SendInput (every key and mouse event) -> XTest; the few other calls
                                         (DPI awareness, console title, title bar colour ...) do nothing
    pyautogui .......................... screenshot / locateAll / center, on X11 + OpenCV (no python-xlib needed)

Coordinates: the bot was built for a 1280x800 game at the top-left corner of the screen. On Linux everything it
reads or points at is taken relative to the GAME WINDOW instead (its inside's top-left = 0, 0), wherever the
desktop put it (a top panel, another monitor): screenshots are taken from the game window, and the mouse is placed
inside it. Without a game window they fall back to the screen.

A module that was already put in sys.modules (the tests' stubs) is left alone.
"""
import collections
import ctypes
import os
import subprocess
import sys
import threading
import time
import types

IS_LINUX = sys.platform.startswith("linux")

GAME_TITLES = ("Fallout76", "Project76")
_game = {"win": 0, "t": 0.0, "geo": None}
GAME_TTL = 1.0


# ---------------------------------------------------------------- the game window
def game_window():
    """The game's X window (cached for a second), or 0."""
    import x11
    now = time.time()
    if _game["win"] and now - _game["t"] < GAME_TTL:
        return _game["win"]
    w = x11.find(GAME_TITLES) or 0
    _game.update(win=w, t=now, geo=None)
    return w


def game_origin():
    """(left, top) of the game window's inside on the screen, or (0, 0) when there is no game window."""
    w = game_window()
    if not w:
        return 0, 0
    import x11
    g = x11.geometry(w)
    return (g[0], g[1]) if g else (0, 0)


def to_screen(x, y):
    ox, oy = game_origin()
    return int(x) + ox, int(y) + oy


def from_screen(x, y):
    ox, oy = game_origin()
    return int(x) - ox, int(y) - oy


def grab(region=None):
    """RGB numpy array of `region` in game coordinates (the game window), or of the screen without one."""
    import numpy as np
    import x11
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
            g = x11.geometry(win)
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


# ---------------------------------------------------------------- keys and mouse
# Windows set-1 scan codes are Linux evdev key codes for the main block (Esc=1 ... F12=88); X key code = evdev + 8.
# The E0 ("extended") scan codes map like this:
EXTENDED_EVDEV = {0x48: 103, 0x50: 108, 0x4B: 105, 0x4D: 106, 0x1C: 96, 0x1D: 97, 0x38: 100, 0x47: 102, 0x4F: 107,
                  0x49: 104, 0x51: 109, 0x52: 110, 0x53: 111, 0x35: 98, 0x5B: 125, 0x5C: 126, 0x5D: 127}
# Virtual-key codes (events sent by VK instead of scan code) -> X keysyms
VK_KEYSYM = {0x08: 0xFF08, 0x09: 0xFF09, 0x0D: 0xFF0D, 0x10: 0xFFE1, 0x11: 0xFFE3, 0x12: 0xFFE9, 0x1B: 0xFF1B,
             0x20: 0x0020, 0x25: 0xFF51, 0x26: 0xFF52, 0x27: 0xFF53, 0x28: 0xFF54, 0x2E: 0xFFFF, 0xA0: 0xFFE1,
             0xA1: 0xFFE2, 0xA2: 0xFFE3, 0xA3: 0xFFE4, 0xA4: 0xFFE9, 0xA5: 0xFFEA}
VK_KEYSYM.update({0x70 + k: 0xFFBE + k for k in range(12)})                 # F1..F12
VK_KEYSYM.update({c: c + 0x20 for c in range(0x41, 0x5B)})                  # A..Z -> a..z
VK_KEYSYM.update({c: c for c in range(0x30, 0x3A)})                          # 0..9

KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x4, 0x8
MOUSE_MOVE, MOUSE_ABSOLUTE, MOUSE_WHEEL, MOUSE_HWHEEL = 0x0001, 0x8000, 0x0800, 0x1000
MOUSE_BUTTONS = ((0x0002, 1, True), (0x0004, 1, False), (0x0008, 3, True), (0x0010, 3, False),
                 (0x0020, 2, True), (0x0040, 2, False))


def keycode_for(scan=0, vk=0, flags=0):
    """X key code for a Windows keyboard event (scan code, or virtual key when it isn't a scan-code event)."""
    import x11
    if flags & KEYEVENTF_SCANCODE or (scan and not vk):
        evdev = EXTENDED_EVDEV.get(scan) if flags & KEYEVENTF_EXTENDEDKEY else scan
        return (evdev + 8) if evdev else 0
    ks = VK_KEYSYM.get(vk)
    return x11.keysym_keycode(ks) if ks else 0


def mouse(flags, dx=0, dy=0, data=0):
    """One Windows mouse event (MOUSEEVENTF_* flags) on X11."""
    import x11
    if flags & MOUSE_MOVE:
        if flags & MOUSE_ABSOLUTE:               # 0..65535 across the (primary) screen = the bot's 0,0-based pixels
            sw, sh = 1280, 800
            try:
                sw, sh = x11.screen_size()
            except Exception:
                pass
            x11.move_abs(*to_screen(round(dx * sw / 65536), round(dy * sh / 65536)))
        elif dx or dy:
            x11.move_rel(dx, dy)
    for bit, btn, down in MOUSE_BUTTONS:
        if flags & bit:
            x11.button(btn, down)
    if flags & (MOUSE_WHEEL | MOUSE_HWHEEL):
        d = ctypes.c_int32(int(data) & 0xFFFFFFFF).value      # mouseData is a signed DWORD (+120 = one notch up)
        notches = max(1, abs(d) // 120) if d else 0
        if flags & MOUSE_WHEEL:
            btn = 4 if d > 0 else 5
        else:
            btn = 7 if d > 0 else 6
        for _ in range(notches):
            x11.button(btn, True)
            x11.button(btn, False)


def _deref(p):
    if hasattr(p, "contents"):
        return p.contents
    if hasattr(p, "_obj"):
        return p._obj
    return p


def send_input(n, p_inputs, size=0):
    """SendInput on X11: keyboard (type 1) and mouse (type 0) INPUT structs. Returns the count sent."""
    import x11
    inp = _deref(p_inputs)
    items = list(inp) if isinstance(inp, ctypes.Array) else [inp]
    sent = 0
    for one in items[:max(1, int(n))]:
        try:
            if one.type == 1:
                ki = one.ii.ki
                if ki.dwFlags & KEYEVENTF_UNICODE:
                    continue
                kc = keycode_for(ki.wScan, ki.wVk, ki.dwFlags)
                if kc:
                    x11.key(kc, not ki.dwFlags & KEYEVENTF_KEYUP)
            elif one.type == 0:
                mi = one.ii.mi
                mouse(mi.dwFlags, mi.dx, mi.dy, mi.mouseData)
            sent += 1
        except Exception:
            pass
    return sent


def set_cursor(x, y):
    import x11
    x11.move_abs(*to_screen(x, y))
    return 1


# ---------------------------------------------------------------- win32con
CONSTANTS = dict(
    INPUT_MOUSE=0, INPUT_KEYBOARD=1, MOUSEEVENTF_MOVE=0x0001, MOUSEEVENTF_LEFTDOWN=0x0002, MOUSEEVENTF_LEFTUP=0x0004,
    MOUSEEVENTF_RIGHTDOWN=0x0008, MOUSEEVENTF_RIGHTUP=0x0010, MOUSEEVENTF_MIDDLEDOWN=0x0020,
    MOUSEEVENTF_MIDDLEUP=0x0040, MOUSEEVENTF_WHEEL=0x0800, MOUSEEVENTF_HWHEEL=0x1000, MOUSEEVENTF_ABSOLUTE=0x8000,
    KEYEVENTF_EXTENDEDKEY=1, KEYEVENTF_KEYUP=2, KEYEVENTF_SCANCODE=8,
    SW_HIDE=0, SW_SHOWNORMAL=1, SW_SHOWMINIMIZED=2, SW_MAXIMIZE=3, SW_SHOWNOACTIVATE=4, SW_SHOW=5, SW_MINIMIZE=6,
    SW_RESTORE=9, GWL_STYLE=-16, GWL_EXSTYLE=-20,
    WS_CAPTION=0x00C00000, WS_THICKFRAME=0x00040000, WS_MINIMIZEBOX=0x00020000, WS_MAXIMIZEBOX=0x00010000,
    WS_SYSMENU=0x00080000, WS_POPUP=0x80000000, WS_VISIBLE=0x10000000, WS_BORDER=0x00800000,
    SWP_NOSIZE=0x1, SWP_NOMOVE=0x2, SWP_NOZORDER=0x4, SWP_NOACTIVATE=0x10, SWP_FRAMECHANGED=0x20,
    SWP_SHOWWINDOW=0x40, SWP_NOOWNERZORDER=0x200, HWND_TOP=0, HWND_TOPMOST=-1, HWND_NOTOPMOST=-2,
    MONITOR_DEFAULTTONULL=0, MONITOR_DEFAULTTOPRIMARY=1, MONITOR_DEFAULTTONEAREST=2, SM_CXSCREEN=0, SM_CYSCREEN=1,
    VK_LBUTTON=1, VK_RBUTTON=2, VK_MBUTTON=4, VK_SHIFT=0x10, VK_CONTROL=0x11, VK_MENU=0x12, VK_ESCAPE=0x1B,
    WM_CLOSE=0x10, WM_KEYDOWN=0x100, WM_KEYUP=0x101,
)
DECORATED_STYLE = (CONSTANTS["WS_CAPTION"] | CONSTANTS["WS_THICKFRAME"] | CONSTANTS["WS_MINIMIZEBOX"]
                   | CONSTANTS["WS_MAXIMIZEBOX"] | CONSTANTS["WS_SYSMENU"] | CONSTANTS["WS_VISIBLE"])


class Win32Error(Exception):
    pass


def _make_win32con():
    m = types.ModuleType("win32con")
    m.__dict__.update(CONSTANTS)
    m.__linux_stand_in__ = True
    return m


# ---------------------------------------------------------------- win32gui
def _make_win32gui():
    import x11
    m = types.ModuleType("win32gui")
    m.__linux_stand_in__ = True
    m.error = Win32Error

    def FindWindow(cls, title):
        return x11.find([title]) if title else 0

    def GetWindowRect(h):
        g = x11.geometry(h)
        if not g:
            raise Win32Error("no such window")
        return g[0], g[1], g[0] + g[2], g[1] + g[3]

    def GetClientRect(h):
        g = x11.geometry(h)
        if not g:
            raise Win32Error("no such window")
        return 0, 0, g[2], g[3]

    def ClientToScreen(h, pt):
        g = x11.geometry(h) or (0, 0, 0, 0)
        return g[0] + int(pt[0]), g[1] + int(pt[1])

    def ShowWindow(h, cmd):
        if cmd in (CONSTANTS["SW_MINIMIZE"], CONSTANTS["SW_SHOWMINIMIZED"]):
            x11.minimize(h)
        elif cmd != CONSTANTS["SW_HIDE"]:
            x11.activate(h)
        return 1

    def SetForegroundWindow(h):
        x11.activate(h)
        return 1

    def SetWindowPos(h, after, x, y, cx, cy, flags):
        nomove, nosize = flags & CONSTANTS["SWP_NOMOVE"], flags & CONSTANTS["SWP_NOSIZE"]
        x11.move_resize(h, None if nomove else x, None if nomove else y, None if nosize else cx,
                        None if nosize else cy)
        return 1

    def GetWindowLong(h, idx):
        if idx == CONSTANTS["GWL_STYLE"]:
            return DECORATED_STYLE if x11.is_decorated(h) else (CONSTANTS["WS_POPUP"] | CONSTANTS["WS_VISIBLE"])
        return 0

    def SetWindowLong(h, idx, value):
        if idx == CONSTANTS["GWL_STYLE"]:
            x11.set_decorated(h, bool(value & CONSTANTS["WS_CAPTION"]))
        return 0

    def EnumWindows(cb, extra):
        for w, _t in x11.windows():
            if cb(w, extra) is False:
                break
        return 1

    m.__dict__.update(
        FindWindow=FindWindow, GetWindowRect=GetWindowRect, GetClientRect=GetClientRect, ClientToScreen=ClientToScreen,
        ShowWindow=ShowWindow, SetForegroundWindow=SetForegroundWindow, SetWindowPos=SetWindowPos,
        GetWindowLong=GetWindowLong, SetWindowLong=SetWindowLong, EnumWindows=EnumWindows,
        IsIconic=lambda h: bool(x11.is_minimized(h)), GetForegroundWindow=lambda: x11.active(),
        GetWindowText=lambda h: x11.title(h), GetClassName=lambda h: x11.wm_class(h),
        IsWindow=lambda h: bool(x11.exists(h)),
        IsWindowVisible=lambda h: bool(x11.exists(h)) and not x11.is_minimized(h),
        BringWindowToTop=lambda h: x11.activate(h), SetActiveWindow=lambda h: x11.activate(h),
        PostMessage=lambda *a: 1, SendMessage=lambda *a: 0, GetCursorPos=lambda: from_screen(*x11.pointer()),
    )
    return m


# ---------------------------------------------------------------- win32api
def _make_win32api():
    import x11
    m = types.ModuleType("win32api")
    m.__linux_stand_in__ = True
    m.error = Win32Error

    def GetSystemMetrics(i):
        w, h = x11.screen_size()
        return {0: w, 1: h, 78: w, 79: h}.get(i, 0)

    def MonitorFromPoint(pt, flags=0):
        w, h = x11.screen_size()
        inside = 0 <= int(pt[0]) < w and 0 <= int(pt[1]) < h
        return 1 if inside or flags else 0

    def GetMonitorInfo(mon):
        w, h = x11.screen_size()
        return {"Monitor": (0, 0, w, h), "Work": x11.work_area(), "Flags": 1, "Device": "X11"}

    def mouse_event(flags, dx=0, dy=0, data=0, extra=0):
        mouse(flags, dx, dy, data)

    def SetCursorPos(pt):
        set_cursor(pt[0], pt[1])

    m.__dict__.update(
        GetSystemMetrics=GetSystemMetrics, MonitorFromPoint=MonitorFromPoint, GetMonitorInfo=GetMonitorInfo,
        mouse_event=mouse_event, SetCursorPos=SetCursorPos, GetCursorPos=lambda: from_screen(*x11.pointer()),
        keybd_event=lambda vk, scan=0, flags=0, extra=0: x11.key(keycode_for(scan, vk, flags), not flags & 2),
        GetAsyncKeyState=lambda vk: 0, GetKeyState=lambda vk: 0, Sleep=lambda ms: time.sleep(ms / 1000.0),
        GetTickCount=lambda: int(time.monotonic() * 1000) & 0xFFFFFFFF,
    )
    return m


# ---------------------------------------------------------------- ctypes.windll
def _message_box(hwnd, text, title, flags=0):
    text, title = str(text), str(title)
    for cmd in (["zenity", "--info", "--no-wrap", f"--title={title}", f"--text={text}"],
                ["kdialog", "--title", title, "--msgbox", text], ["notify-send", title, text]):
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return 1
        except (OSError, ValueError):
            continue
    print(f"[{title}] {text}", file=sys.stderr)
    return 1


def _console_title(text):
    try:
        if sys.stdout and sys.stdout.isatty():
            sys.stdout.write(f"\033]0;{text}\007")
            sys.stdout.flush()
    except Exception:
        pass
    return 1


class _Lib:
    """A DLL whose known functions do the Linux thing; anything else does nothing and returns 0."""

    def __init__(self, name, funcs):
        self._name, self._funcs = name, funcs

    def __getattr__(self, attr):
        if attr.startswith("__"):
            raise AttributeError(attr)
        f = self._funcs.get(attr)
        if f is None:
            def f(*a, **k):
                return 0
            f.argtypes, f.restype = None, None
        self.__dict__[attr] = f
        return f


def _make_windll():
    import x11

    def system_metrics(i):
        w, h = x11.screen_size()
        return {0: w, 1: h, 78: w, 79: h}.get(i, 0)

    funcs = {
        "user32": {"SendInput": send_input, "SetCursorPos": lambda x, y: set_cursor(x, y),
                   "GetSystemMetrics": system_metrics, "MessageBoxW": _message_box,
                   "IsZoomed": lambda h: int(x11.is_maximized(h)), "IsIconic": lambda h: int(x11.is_minimized(h)),
                   "GetForegroundWindow": lambda: x11.active(), "SetForegroundWindow": lambda h: x11.activate(h)},
        "kernel32": {"SetConsoleTitleW": _console_title, "GetCurrentThreadId": lambda: threading.get_native_id()},
        "shell32": {"SHGetFolderPathW": lambda *a: 1},          # "failed": callers use their Linux fallback
    }
    w = types.SimpleNamespace()
    for dll in ("user32", "kernel32", "shell32", "shcore", "gdi32", "dwmapi", "winmm", "ole32", "advapi32"):
        setattr(w, dll, _Lib(dll, funcs.get(dll, {})))
    return w


# ---------------------------------------------------------------- pyautogui
def _make_pyautogui():
    import numpy as np
    from PIL import Image
    import x11
    m = types.ModuleType("pyautogui")
    m.__linux_stand_in__ = True
    Box = collections.namedtuple("Box", "left top width height")
    Point = collections.namedtuple("Point", "x y")

    class ImageNotFoundException(Exception):
        pass

    def screenshot(imageFilename=None, region=None):
        img = Image.fromarray(grab(tuple(int(v) for v in region) if region else None))
        if imageFilename:
            img.save(imageFilename)
        return img

    def _arr(img, gray):
        import cv2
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

    def locateAll(needleImage, haystackImage, grayscale=False, limit=1000, region=None, step=1, confidence=0.999):
        import cv2
        needle, hay = _arr(needleImage, grayscale), _arr(haystackImage, grayscale)
        ox = oy = 0
        if region:
            ox, oy = int(region[0]), int(region[1])
            hay = hay[oy:oy + int(region[3]), ox:ox + int(region[2])]
        if needle.shape[0] > hay.shape[0] or needle.shape[1] > hay.shape[1]:
            raise ValueError("needle dimension(s) exceed the haystack image or region dimensions")
        res = np.nan_to_num(cv2.matchTemplate(hay, needle, cv2.TM_CCOEFF_NORMED), nan=0.0, posinf=0.0, neginf=0.0)
        ys, xs = np.where(res >= confidence)
        if len(xs) == 0:
            raise ImageNotFoundException(f"Could not locate the image (highest confidence = {res.max():.3f})")
        h, w = needle.shape[:2]
        for n, (x, y) in enumerate(zip(xs, ys)):
            if limit and n >= limit:
                break
            yield Box(int(x) + ox, int(y) + oy, w, h)

    def locate(needleImage, haystackImage, **kw):
        kw["limit"] = 1
        try:
            return next(locateAll(needleImage, haystackImage, **kw))
        except StopIteration:
            raise ImageNotFoundException("Could not locate the image")

    def locateOnScreen(image, **kw):
        return locate(image, screenshot(region=kw.pop("region", None)), **kw)

    def center(box):
        return Point(int(box[0] + box[2] / 2), int(box[1] + box[3] / 2))

    def moveTo(x=None, y=None, duration=0.0, *a, **k):
        if x is not None and y is not None:
            set_cursor(x, y)

    def click(x=None, y=None, clicks=1, interval=0.0, button="left", *a, **k):
        if x is not None and y is not None:
            set_cursor(x, y)
        b = {"left": 1, "middle": 2, "right": 3}.get(button, 1)
        for _ in range(max(1, clicks)):
            x11.button(b, True)
            x11.button(b, False)
            time.sleep(interval)

    m.__dict__.update(
        screenshot=screenshot, locateAll=locateAll, locate=locate, locateOnScreen=locateOnScreen, center=center,
        ImageNotFoundException=ImageNotFoundException, Box=Box, Point=Point, moveTo=moveTo, click=click,
        size=lambda: x11.screen_size(), position=lambda: Point(*from_screen(*x11.pointer())),
        FAILSAFE=False, PAUSE=0.0, FailSafeException=Exception,
    )
    return m


# ---------------------------------------------------------------- install
def install():
    if not IS_LINUX:
        return False
    sys.modules.setdefault("win32con", _make_win32con())
    sys.modules.setdefault("win32gui", _make_win32gui())
    sys.modules.setdefault("win32api", _make_win32api())
    sys.modules.setdefault("pyautogui", _make_pyautogui())
    if not hasattr(ctypes, "windll"):
        ctypes.windll = _make_windll()
    if not hasattr(ctypes, "WINFUNCTYPE"):
        ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE
    return True


install()
