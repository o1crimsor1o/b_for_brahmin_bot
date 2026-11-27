"""
Background Mode: run the bot on the game WINDOW instead of the whole screen, so you can keep using the PC.

Two halves:

  Seeing   The game window is captured on its own (PrintWindow with full DirectX content, or Windows Graphics
           Capture when the `windows-capture` package is installed, or a plain screen grab as the last resort).
           Other windows can sit on top of the game: the bot still sees it. Coordinates are the game's own
           1280x800 client area, wherever the window is on the desktop (any monitor).

  Pressing The game gets keyboard focus only while you are idle (idle_seconds, 10 s by default), for the moment the
           bot presses something, then your window gets it back (cursor too). The instant you move the mouse or touch
           a key while the game is in front, it steps aside like Alt+Tab: keys the bot holds are let go, the cursor
           is freed so it carries on out of the game window, and the window behind gets the focus. The bot carries on
           where it was once you have been idle again. (Fallout 76 ignores keys posted to its window, so there is no
           "window messages" mode, and no Auto test for it.)

With Background Mode off, everything here is a straight pass-through to the old behaviour (SendInput + full-screen
screenshots at 0,0), so nothing changes for a foreground run.

    gamewin.configure({...})          # from the Control Panel's settings (main() / scrap_main())
    gamewin.screenshot(region)        # PIL image, like pyautogui.screenshot(region=...)
    gamewin.send_input(INPUT)         # one SendInput struct (press.py builds them)
    with gamewin.hold_focus(): ...    # keep a borrowed focus for a whole sequence (emote wheel, chords, walking)
"""
import contextlib
import ctypes
import logging
import sys
import threading
import time

import linux_compat  # noqa: F401  (Linux: stand-ins for win32gui / win32api / SendInput / pyautogui)
import pause_control

log = logging.getLogger("Fo76Bot")

IS_WIN = sys.platform == "win32"
BOT_SIZE = (1280, 800)
DEFAULT_TITLES = ("Fallout76", "Project76")
INPUT_METHODS = ("borrow",)          # the only one that works with Fallout 76 (it ignores posted window messages)
INPUT_LABELS = {"borrow": "Borrow focus when I'm idle"}

DEFAULTS = {
    "enabled": False,       # Background Mode on / off
    "input": "borrow",      # always borrow (kept as a key so old config.json files load)
    "idle_seconds": 10.0,   # borrow: you must have been idle this long before the game gets focus back
    "keep_behind": True,    # borrow: after each borrow the game goes back BEHIND your windows
    "area": None,           # {"x": .., "y": ..}: where the 1280x800 game window sits (None = leave it where it is)
    "window_title": "",     # picked game window (Pick window); "" = Fallout76 / Project76
    "window_exe": "",       # its exe name, so another window with the same title is never picked
}

STEP_ASIDE_AFTER = 0.5      # the game in front this long before a move of yours sends it behind (not mid-switch)
FIND_WINDOW_TTL = 2.0       # the lease thread looks the game window up this often
RELEASE_AFTER = 1.5         # borrow: seconds with no bot input before your window gets focus back
CAPTURE_TTL = 0.08          # one capture is shared this long (any input clears it)
MOVE_IGNORE_PX = 3          # mouse moves smaller than this are not "you using the mouse"

_settings = dict(DEFAULTS)
_state = {"method": "borrow",     # input method: always borrow
          "capture": None,        # capture backend that works: "printwindow" | "wgc" | "screen"
          "capture_retry": 0.0,
          "last_set_cursor": None, "last_set_cursor_t": 0.0,
          "last_inject_tick": 0}


# ---------------------------------------------------------------- settings
def configure(cfg=None):
    """Apply the Control Panel's Background Mode settings (missing keys keep their defaults)."""
    _settings.clear()
    _settings.update(DEFAULTS)
    for k, v in (cfg or {}).items():
        if k in DEFAULTS:
            _settings[k] = v
    _settings["input"] = "borrow"          # old "auto" / "messages" settings: borrow is all that works
    try:
        _settings["idle_seconds"] = max(0.5, min(30.0, float(_settings["idle_seconds"])))
    except (TypeError, ValueError):
        _settings["idle_seconds"] = DEFAULTS["idle_seconds"]
    _state["method"] = "borrow"
    _state["capture"] = None
    if enabled():
        _make_dpi_aware()
        _watch.start()
        _lease.start()
        log.info(f"Background Mode ON: the game borrows the focus once you've been idle "
                 f"{_settings['idle_seconds']:.0f}s; move the mouse or press a key and it steps aside.")
    return settings()


def settings():
    return dict(_settings)


def enabled():
    return IS_WIN and bool(_settings.get("enabled"))


def area():
    a = _settings.get("area")
    try:
        return int(a["x"]), int(a["y"])
    except (TypeError, KeyError, ValueError):
        return None


def input_method():
    return "borrow"


# ---------------------------------------------------------------- Win32 plumbing (lazy: tests run on Linux)
if IS_WIN:
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    kernel32 = ctypes.windll.kernel32
    LRESULT = ctypes.c_ssize_t
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetDC.restype = wintypes.HDC
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, wintypes.UINT]
    for _fn in ("IsIconic", "IsWindow", "IsWindowVisible", "SetForegroundWindow", "BringWindowToTop",
                "GetWindowTextLengthW"):
        getattr(user32, _fn).argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    user32.ClipCursor.argtypes = [ctypes.POINTER(wintypes.RECT)]
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.GetShellWindow.restype = wintypes.HWND
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long
    user32.GetClipCursor.argtypes = [ctypes.POINTER(wintypes.RECT)]
    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = LRESULT
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.OpenProcess.restype = wintypes.HANDLE

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                                ctypes.POINTER(BITMAPINFOHEADER), wintypes.UINT]

    class KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class MSLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
else:
    user32 = gdi32 = kernel32 = None

WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x0100, 0x0101, 0x0104, 0x0105
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 0x0001, 0x0002, 0x0008
MOUSE_DOWN_FLAGS = {0x0002: 0x0004, 0x0008: 0x0010, 0x0020: 0x0040}   # left / right / middle down -> its up
SW_SHOWNOACTIVATE, SW_RESTORE = 4, 9
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_NOOWNERZORDER = 0x0001, 0x0002, 0x0010, 0x0200
HWND_BOTTOM = 1
PW_CLIENTONLY, PW_RENDERFULLCONTENT = 0x1, 0x2


def _make_dpi_aware():
    """Without this, display scaling (125%, 150%) would make every window size and position here wrong."""
    if not IS_WIN:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def _tick():
    return kernel32.GetTickCount() if IS_WIN else int(time.time() * 1000)


# ---------------------------------------------------------------- the game window
def window_title(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def window_exe(hwnd):
    """'Fallout76.exe' for a window, or '' if it can't be read."""
    try:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = kernel32.OpenProcess(0x1000, False, pid.value)       # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return buf.value.replace("/", "\\").rsplit("\\", 1)[-1]
        finally:
            kernel32.CloseHandle(h)
    except Exception:
        pass
    return ""


def find_window():
    """The game window: the one picked in the Control Panel, else Fallout76 / Project76. 0 if not open."""
    if not IS_WIN:
        return 0
    picked = (_settings.get("window_title") or "").strip()
    exe = (_settings.get("window_exe") or "").strip().lower()
    titles = ([picked] if picked else []) + [t for t in DEFAULT_TITLES if t != picked]
    for t in titles:
        hwnd = user32.FindWindowW(None, t)
        if hwnd and (t != picked or not exe or window_exe(hwnd).lower() == exe):
            return hwnd
    return 0


def window_at(x, y):
    """Top-level window under a screen point (Pick window)."""
    hwnd = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    return user32.GetAncestor(hwnd, 2) if hwnd else 0     # GA_ROOT


def client_rect(hwnd):
    """(x, y, w, h) of the window's client area on the desktop."""
    r = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, r.right - r.left, r.bottom - r.top


def client_to_screen(hwnd, x, y):
    pt = wintypes.POINT(int(x), int(y))
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y


def is_minimized(hwnd):
    return bool(user32.IsIconic(hwnd))


def is_foreground(hwnd):
    return bool(hwnd) and user32.GetForegroundWindow() == hwnd


def send_to_back(hwnd):
    user32.SetWindowPos(hwnd, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)


def prepare(hwnd):
    """
    Background Mode's 'switch to the game': never takes focus. A minimized game stops drawing, so it is restored
    WITHOUT activating it; it is put at Bot Resolution in the picked area (if one was picked). True if usable.
    """
    if not hwnd:
        return False
    if is_minimized(hwnd):
        log.info("Background Mode: the game was minimized (it stops drawing then). Restoring it without focus.")
        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
        time.sleep(0.3)
    x, y, w, h = client_rect(hwnd)
    want = area()
    if (w, h) != BOT_SIZE or (want and (x, y) != want):
        try:
            import resolution
            tx, ty = want if want else (x, y)
            resolution._place(hwnd, tx, ty, *BOT_SIZE, focus=False)
            invalidate()
        except Exception as e:
            log.warning(f"Background Mode: could not put the game window at {BOT_SIZE[0]}x{BOT_SIZE[1]}: {e}")
    return True


def force_foreground(hwnd):
    """Put a window in front. Windows refuses this to background processes now and then: borrowing the
    foreground window's input thread, then a tap of Alt, get round that. True if it is in front afterwards."""
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    if user32.GetForegroundWindow() == hwnd:
        return True
    for how in ("plain", "attach", "alt"):
        try:
            if how == "plain":
                user32.SetForegroundWindow(hwnd)
            elif how == "attach":
                fg = user32.GetForegroundWindow()
                fg_thread = user32.GetWindowThreadProcessId(fg, None)
                me = kernel32.GetCurrentThreadId()
                attached = fg_thread and fg_thread != me and user32.AttachThreadInput(me, fg_thread, True)
                try:
                    user32.BringWindowToTop(hwnd)
                    user32.SetForegroundWindow(hwnd)
                finally:
                    if attached:
                        user32.AttachThreadInput(me, fg_thread, False)
            else:
                user32.keybd_event(0x12, 0, 0, 0)
                user32.keybd_event(0x12, 0, 0x0002, 0)
                _state["last_inject_tick"] = _tick()     # that Alt was the bot, not you
                user32.SetForegroundWindow(hwnd)
        except Exception:
            pass
        time.sleep(0.05)
        if user32.GetForegroundWindow() == hwnd:
            return True
    return False


def list_windows():
    """[(hwnd, title, exe)] of visible top-level windows with a title (for the Control Panel)."""
    out = []
    if not IS_WIN:
        return out

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            t = window_title(hwnd)
            if t.strip():
                out.append((hwnd, t, window_exe(hwnd)))
        return True
    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


# ---------------------------------------------------------------- seeing: capture the game window on its own
def _printwindow(hwnd):
    """RGB numpy array of the client area via PrintWindow(PW_RENDERFULLCONTENT): works behind other windows."""
    import numpy as np
    _, _, w, h = client_rect(hwnd)
    if w <= 0 or h <= 0:
        return None
    hdc_win = user32.GetDC(hwnd)
    hdc = gdi32.CreateCompatibleDC(hdc_win)
    bmp = gdi32.CreateCompatibleBitmap(hdc_win, w, h)
    old = gdi32.SelectObject(hdc, bmp)
    try:
        if not user32.PrintWindow(hwnd, hdc, PW_CLIENTONLY | PW_RENDERFULLCONTENT):
            return None
        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth, bmi.biHeight = w, -h          # negative: top-down rows
        bmi.biPlanes, bmi.biBitCount, bmi.biCompression = 1, 32, 0
        buf = ctypes.create_string_buffer(w * h * 4)
        if not gdi32.GetDIBits(hdc, bmp, 0, h, buf, ctypes.byref(bmi), 0):
            return None
        a = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)
        return a[:, :, 2::-1].copy()                # BGRA -> RGB
    finally:
        gdi32.SelectObject(hdc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(hdc)
        user32.ReleaseDC(hwnd, hdc_win)


class _WGC:
    """Windows Graphics Capture through the optional `windows-capture` package (pip install windows-capture).
    Keeps the newest frame of the game window; grab() returns it if it is fresh."""

    def __init__(self):
        self.frame = None
        self.t = 0.0
        self.control = None
        self.title = None
        self.failed = False

    def available(self):
        if self.failed:
            return False
        try:
            import windows_capture  # noqa: F401
            return True
        except Exception:
            self.failed = True
            return False

    def _start(self, title):
        from windows_capture import WindowsCapture
        cap = None
        for border in (False, None):          # draw_border=False needs Windows 11; Windows 10 wants None
            try:
                cap = WindowsCapture(cursor_capture=False, draw_border=border, window_name=title)
                break
            except Exception:
                cap = None
        if cap is None:
            raise RuntimeError("WindowsCapture could not attach to the game window")
        me = self

        @cap.event
        def on_frame_arrived(frame, capture_control):
            try:
                me.frame = frame.frame_buffer.copy()
                me.t = time.time()
            except Exception:
                pass

        @cap.event
        def on_closed():
            me.control = None

        self.control = cap.start_free_threaded()
        self.title = title

    def grab(self, hwnd):
        if not self.available():
            return None
        try:
            title = window_title(hwnd)
            if self.control is None or title != self.title:
                self.stop()
                self._start(title)
                end = time.time() + 1.5
                while self.frame is None and time.time() < end:
                    time.sleep(0.05)
            if self.frame is None or time.time() - self.t > 2.0:
                return None
            _, _, w, h = client_rect(hwnd)
            f = self.frame
            return f[:h, :w, 2::-1].copy()          # BGRA -> RGB, window frame cut to the client size
        except Exception as e:
            log.warning(f"Background Mode: Windows Graphics Capture failed ({e}); not using it.")
            self.failed = True
            self.stop()
            return None

    def stop(self):
        try:
            if self.control is not None:
                self.control.stop()
        except Exception:
            pass
        self.control = None
        self.frame = None


_wgc = _WGC()


def _screen(hwnd):
    """Plain grab of where the window is on the desktop: only right while nothing covers it."""
    import numpy as np
    from PIL import ImageGrab
    x, y, w, h = client_rect(hwnd)
    return np.asarray(ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).convert("RGB"))


_BACKENDS = {"printwindow": _printwindow, "wgc": _wgc.grab, "screen": _screen}
_BACKEND_LABELS = {"printwindow": "PrintWindow (works behind other windows)",
                   "wgc": "Windows Graphics Capture (works behind other windows)",
                   "screen": "plain screen grab (keep the game window uncovered!)"}


def _blank(a):
    return a is None or a.size == 0 or int(a.max()) == 0


def capture_array(hwnd=None):
    """
    RGB numpy array of the game's client area, or None if the game isn't open. The first working backend is kept.
    A frame that is pure 0 (not even one dark-grey pixel) means that backend can't see the game: try the next one.
    A real all-black game screen looks the same, so an all-black verdict is looked at again every few seconds.
    """
    hwnd = hwnd or find_window()
    if not hwnd:
        return None
    chosen = _state["capture"]
    if chosen:
        a = _BACKENDS[chosen](hwnd)
        if a is not None:
            return a
        _state["capture"] = None                     # it failed outright: choose again
    if time.time() < _state["capture_retry"]:
        return _printwindow(hwnd)
    first = None
    for name in ("printwindow", "wgc", "screen"):
        try:
            a = _BACKENDS[name](hwnd)
        except Exception as e:
            log.debug(f"capture backend {name}: {e}")
            a = None
        if first is None and a is not None:
            first = a
        if not _blank(a):
            _state["capture"] = name
            log.info(f"Background Mode: seeing the game through {_BACKEND_LABELS[name]}.")
            return a
    _state["capture_retry"] = time.time() + 5.0
    return first


_cache = {"t": 0.0, "img": None}


def invalidate():
    _cache["t"] = 0.0


def _full_image():
    from PIL import Image
    now = time.time()
    if _cache["img"] is not None and now - _cache["t"] < CAPTURE_TTL:
        return _cache["img"]
    a = capture_array()
    img = Image.fromarray(a) if a is not None else Image.new("RGB", BOT_SIZE)
    _cache.update(t=time.time(), img=img)
    return img


def screenshot(region=None):
    """
    Drop-in for pyautogui.screenshot(region=(left, top, width, height)). Background Mode: the region is in the
    game's own client coordinates (0..1280, 0..800), wherever the window is; parts outside the window are black.
    Paused (F7): waits here, so a paused bot does no screen reading either.
    """
    pause_control.wait_if_paused()
    if not enabled():
        import pyautogui
        return pyautogui.screenshot(region=region) if region else pyautogui.screenshot()
    img = _full_image()
    if not region:
        return img.copy()
    from PIL import Image
    l, t, w, h = (int(v) for v in region)
    if l >= 0 and t >= 0 and l + w <= img.width and t + h <= img.height:
        return img.crop((l, t, l + w, t + h))
    out = Image.new("RGB", (max(1, w), max(1, h)))
    out.paste(img.crop((max(0, l), max(0, t), min(img.width, l + w), min(img.height, t + h))), (max(0, -l), max(0, -t)))
    return out


# ---------------------------------------------------------------- you, at the keyboard: who is using the PC
class _UserWatch:
    """Low-level keyboard + mouse hooks that only note when YOU (real hardware, not injected input) did something.
    If the hooks can't be installed, GetLastInputInfo is used, minus the moments the bot itself was sending."""

    def __init__(self):
        self.last_user = 0.0
        self.thread = None
        self.ok = False
        self.last_pt = None

    def start(self):
        if not IS_WIN or self.thread is not None:
            return
        self.thread = threading.Thread(target=self._run, name="gamewin-userwatch", daemon=True)
        self.thread.start()

    def _note(self):
        self.last_user = time.time()

    def _run(self):
        try:
            hmod = kernel32.GetModuleHandleW(None)

            def kb(n, wp, lp):
                if n == 0:
                    k = ctypes.cast(lp, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    if not k.flags & 0x10:                  # LLKHF_INJECTED: the bot / another tool, not you
                        self._note()
                        if wp in (WM_KEYDOWN, WM_SYSKEYDOWN) and _lease.swallow():
                            return 1                        # your first key only takes the focus back
                return user32.CallNextHookEx(None, n, wp, lp)

            def ms(n, wp, lp):
                if n == 0:
                    m = ctypes.cast(lp, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                    if not m.flags & 0x01:                  # LLMHF_INJECTED
                        if wp == 0x0200:                    # WM_MOUSEMOVE: only a real move counts
                            if self._real_move(m.pt.x, m.pt.y):
                                self._note()
                        else:
                            self._note()
                            if wp in (0x0201, 0x0204, 0x0207, 0x020A, 0x020B, 0x020E) and _lease.swallow():
                                return 1                    # a click / wheel only takes the focus back
                return user32.CallNextHookEx(None, n, wp, lp)

            self._procs = (HOOKPROC(kb), HOOKPROC(ms))       # keep references: the hooks must outlive this frame
            user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
            h1 = user32.SetWindowsHookExW(13, self._procs[0], hmod, 0)   # WH_KEYBOARD_LL
            h2 = user32.SetWindowsHookExW(14, self._procs[1], hmod, 0)   # WH_MOUSE_LL
            self.ok = bool(h1 and h2)
            if not self.ok:
                log.warning("Background Mode: couldn't watch the keyboard / mouse; using Windows' idle time instead.")
                return
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as e:
            self.ok = False
            log.warning(f"Background Mode: input watch failed ({e}); using Windows' idle time instead.")

    def _real_move(self, x, y):
        """A cursor move that is you: not where the bot put it, not a game re-centring the cursor, not a 1 px jitter."""
        last, self.last_pt = self.last_pt, (x, y)
        sc = _state["last_set_cursor"]
        if sc and abs(x - sc[0]) <= 2 and abs(y - sc[1]) <= 2 and time.time() - _state["last_set_cursor_t"] < 1.0:
            return False
        if _lease.holding and _lease.center and abs(x - _lease.center[0]) <= 2 and abs(y - _lease.center[1]) <= 2:
            return False
        gc = _state.get("game_center")   # the game warps the cursor to its centre while it is in front
        if gc and abs(x - gc[0]) <= 2 and abs(y - gc[1]) <= 2:
            return False
        return last is None or abs(x - last[0]) + abs(y - last[1]) >= MOVE_IGNORE_PX

    def idle_seconds(self):
        """Seconds since YOU last touched the keyboard or mouse."""
        if self.ok:
            return time.time() - self.last_user
        if not IS_WIN:
            return 1e9
        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not user32.GetLastInputInfo(ctypes.byref(lii)):
            return 1e9
        if lii.dwTime <= _state["last_inject_tick"] + 150:     # the last input was the bot's own
            return 1e9
        return ((_tick() - lii.dwTime) & 0xFFFFFFFF) / 1000.0


_watch = _UserWatch()


def user_idle_seconds():
    return _watch.idle_seconds()


# ---------------------------------------------------------------- borrowing the focus
class _Lease:
    """
    The game has keyboard focus 'on loan' from you. Taken only once you've been idle for idle_seconds; given back
    RELEASE_AFTER seconds after the bot's last input (your window and cursor come back), or AT ONCE when you touch
    the keyboard / mouse (any keys the bot was holding are let go first, so nothing sticks).
    """

    def __init__(self):
        self.lock = threading.RLock()
        self.holding = False
        self.hwnd = 0
        self.prev_fg = 0
        self.prev_cursor = None
        self.center = None
        self.since = 0.0
        self.last_bot = 0.0
        self.held = {}          # SendInput keys / buttons the bot holds down: id -> INPUT struct for its release
        self.pins = 0           # hold_focus() depth: don't give back between the steps of a sequence
        self.thread = None
        self._waiting_logged = 0.0
        self.user_back = False  # set from the input hook: you pressed something during the loan

    def swallow(self):
        """Called from the input hook (must be quick, no locks): during a loan from YOUR window, your key / click
        isn't passed to the game; it just hands the focus back (the lease thread does that within ~0.1 s)."""
        if self.holding and self.prev_fg and user32.GetForegroundWindow() == self.hwnd:
            self.user_back = True
            return True
        return False

    def start(self):
        if not IS_WIN or self.thread is not None:
            return
        self.thread = threading.Thread(target=self._run, name="gamewin-lease", daemon=True)
        self.thread.start()

    def acquire(self, hwnd):
        """Make sure the game has focus for the next input. Blocks while you are using the PC, and while paused."""
        pause_control.wait_if_paused()     # F7: the game is never put back in front while paused
        with self.lock:
            if self.holding and self.hwnd == hwnd and user32.GetForegroundWindow() == hwnd:
                self.last_bot = time.time()     # still in use: not given back under the next input's feet
                return True
            if self.holding:            # you clicked somewhere else meanwhile: that ended the loan
                self._forget()
        need = float(_settings["idle_seconds"])
        while user_idle_seconds() < need:
            if time.time() - self._waiting_logged > 30:
                self._waiting_logged = time.time()
                log.info(f"Background Mode: waiting for you to be idle for {need:.0f}s before the bot presses "
                         "keys in the game.")
            time.sleep(0.1)
        with self.lock:
            prev = user32.GetForegroundWindow()
            if prev == hwnd:              # you put the game in front yourself: no loan, nothing to give back
                self._take(hwnd, prev=0)
                return True
            if is_minimized(hwnd):
                user32.ShowWindow(hwnd, SW_RESTORE)
                time.sleep(0.2)
            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            if not force_foreground(hwnd):
                log.warning("Background Mode: Windows wouldn't give the game window focus this time.")
                return False
            self._take(hwnd, prev=prev if prev != hwnd else 0, cursor=(pt.x, pt.y))
            x, y, w, h = client_rect(hwnd)
            self.center = (x + w // 2, y + h // 2)
            _set_cursor(*self.center)        # the game reads the mouse inside its own window
            time.sleep(0.06)                 # let the game notice it is active
            return True

    def _take(self, hwnd, prev, cursor=None):
        self.holding, self.hwnd, self.prev_fg, self.prev_cursor = True, hwnd, prev, cursor
        self.since = time.time()
        self.last_bot = time.time()
        if not cursor:
            self.center = None

    def _forget(self):
        self.user_back = False
        self.holding = False
        self.held.clear()
        self.center = None

    def note_input(self, ident, release, is_release):
        with self.lock:
            self.last_bot = time.time()
            if ident is not None:
                if is_release:
                    self.held.pop(ident, None)
                elif release is not None:
                    self.held[ident] = release

    def _let_go_of_keys(self):
        for ident, rel in list(self.held.items()):
            try:
                user32.SendInput(1, ctypes.byref(rel), ctypes.sizeof(rel))
            except Exception:
                pass
        _state["last_inject_tick"] = _tick()
        self.held.clear()

    def give_back(self, user_took_over=False):
        with self.lock:
            if not self.holding:
                return
            hwnd = self.hwnd
            if user32.GetForegroundWindow() == hwnd:
                self._let_go_of_keys()
            _free_cursor()
            if self.prev_fg:          # the loan came from your window: back it goes
                if user32.IsWindow(self.prev_fg) and user32.IsWindowVisible(self.prev_fg):
                    force_foreground(self.prev_fg)
                if self.prev_cursor:   # your cursor back where YOU left it (the borrow had parked it in the game)
                    _set_cursor(*self.prev_cursor)
                if _settings.get("keep_behind"):
                    send_to_back(hwnd)
            self._forget()
            if user_took_over:
                log.info("Background Mode: you used the keyboard / mouse, so the game let go of the focus.")

    def step_aside(self, hwnd):
        """
        You moved the mouse / pressed a key while the GAME was in front (you put it there, or the bot did without a
        window of yours to give back to): the game goes behind, like Alt+Tab, and the cursor is let free, so it
        carries on to wherever you are going instead of sticking at the game's border. Keys the bot holds are let go
        first. The bot carries on by itself once you have been idle for idle_seconds (acquire).
        """
        with self.lock:
            if user32.GetForegroundWindow() == hwnd:
                self._let_go_of_keys()
            _free_cursor()
            target = _window_behind(hwnd)
            if target:
                force_foreground(target)
            if _settings.get("keep_behind") or not target:
                send_to_back(hwnd)
            if user32.GetForegroundWindow() == hwnd:     # nothing would take the focus: the desktop does
                shell = user32.GetShellWindow()
                if shell:
                    force_foreground(shell)
            self._forget()
            self.prev_fg = 0
        log.info(f"Background Mode: you moved the mouse / pressed a key with the game in front, so the game went "
                 f"behind. The bot carries on after {float(_settings['idle_seconds']):.0f}s of you being idle.")

    def _game_hwnd(self):
        if time.time() - _state.get("find_t", 0.0) > FIND_WINDOW_TTL:
            _state["find_t"] = time.time()
            try:
                _state["game_hwnd"] = find_window()
            except Exception:
                _state["game_hwnd"] = 0
        return _state.get("game_hwnd") or 0

    def _watch_front(self):
        """Background Mode, not paused: the game in front + you touching the keyboard / mouse -> step aside."""
        if not enabled() or pause_control.is_paused():
            _state["fg_since"] = 0.0
            return
        hwnd = self.hwnd if self.holding else self._game_hwnd()
        if not hwnd or user32.GetForegroundWindow() != hwnd:
            _state["fg_since"] = 0.0
            _state["game_center"] = None
            return
        if not _state.get("fg_since"):
            _state["fg_since"] = time.time()
            try:
                x, y, w, h = client_rect(hwnd)
                _state["game_center"] = (x + w // 2, y + h // 2)
            except Exception:
                _state["game_center"] = None
            return
        if self.holding and self.prev_fg:
            return                         # a loan from your window: give_back (below) handles that
        in_front = time.time() - _state["fg_since"]
        idle = user_idle_seconds()
        if in_front > STEP_ASIDE_AFTER and idle < 0.3 and idle < in_front - 0.2:
            self.step_aside(hwnd)
            _state["fg_since"] = 0.0

    def _run(self):
        while True:
            time.sleep(0.08)
            try:
                self._watch_front()
                with self.lock:
                    if not self.holding:
                        continue
                    if user32.GetForegroundWindow() != self.hwnd:   # you switched away yourself
                        self._forget()
                        continue
                    if not self.prev_fg:          # you had the game in front yourself: nothing to give back
                        continue
                    idle = user_idle_seconds()
                    if self.user_back or (idle < 0.5 and idle < time.time() - self.since):   # you did something
                        self.give_back(user_took_over=True)
                    elif not self.held and not self.pins and time.time() - self.last_bot > RELEASE_AFTER:
                        self.give_back()
            except Exception as e:
                log.debug(f"lease loop: {e}")


_lease = _Lease()


@contextlib.contextmanager
def hold_focus():
    """Keep a borrowed focus for a whole sequence (emote wheel: G, scroll, click). You still win: touching the
    keyboard / mouse ends the loan at once."""
    with _lease.lock:
        _lease.pins += 1
    try:
        yield
    finally:
        with _lease.lock:
            _lease.pins -= 1
            _lease.last_bot = time.time()


def _free_cursor():
    """Undo any cursor clip (the game's own, or cursor_in_game's) so the mouse can leave the game window."""
    try:
        user32.ClipCursor(None)
    except Exception:
        pass


def _window_behind(hwnd):
    """The next real window below the game in the z-order (what Alt+Tab would give you), or 0."""
    GW_HWNDNEXT, GWL_EXSTYLE, WS_EX_TOOLWINDOW = 2, -20, 0x00000080
    w = hwnd
    for _ in range(200):
        w = user32.GetWindow(w, GW_HWNDNEXT)
        if not w:
            return 0
        try:
            if (user32.IsWindowVisible(w) and not user32.IsIconic(w) and user32.GetWindowTextLengthW(w) > 0
                    and not user32.GetWindowLongW(w, GWL_EXSTYLE) & WS_EX_TOOLWINDOW):
                return w
        except Exception:
            continue
    return 0


def _set_cursor(x, y):
    _state["last_set_cursor"], _state["last_set_cursor_t"] = (int(x), int(y)), time.time()
    user32.SetCursorPos(int(x), int(y))


def _clamp_client(hwnd, x, y, margin=2):
    _, _, w, h = client_rect(hwnd)
    return max(margin, min(int(x), w - 1 - margin)), max(margin, min(int(y), h - 1 - margin))


def set_cursor_client(x, y):
    """
    Move the cursor to (x, y) of the game's client area, kept a couple of pixels INSIDE it. The old code did
    SetCursorPos(x, y) assuming the game sat at 0,0; a game anywhere else (or a 1 px nudge past the corner) put the
    cursor outside the window, and the click after it went to the desktop.
    """
    hwnd = find_window() if IS_WIN else 0
    if not hwnd:
        if IS_WIN:
            ctypes.windll.user32.SetCursorPos(int(x), int(y))
        return
    if enabled():
        _lease.acquire(hwnd)
    _set_cursor(*client_to_screen(hwnd, *_clamp_client(hwnd, x, y)))
    if enabled():
        _lease.note_input(None, None, False)


def cursor_inside_game():
    """True if the mouse cursor is over the game's client area right now."""
    if not IS_WIN:
        return True
    hwnd = find_window()
    if not hwnd:
        return False
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    x, y, w, h = client_rect(hwnd)
    return x <= pt.x < x + w and y <= pt.y < y + h


@contextlib.contextmanager
def cursor_in_game():
    """
    Keep the mouse cursor INSIDE the game window for a mouse sequence (ClipCursor), then put the old clip back.
    Relative mouse moves can then push the game's own cursor into a corner without the Windows cursor ever
    leaving the window, so a click always lands in the game.
    """
    hwnd = find_window() if IS_WIN else 0
    if not hwnd:
        yield None
        return
    old = wintypes.RECT()
    had_old = bool(user32.GetClipCursor(ctypes.byref(old)))
    x, y, w, h = client_rect(hwnd)
    clip = wintypes.RECT(x + 1, y + 1, x + w - 1, y + h - 1)
    user32.ClipCursor(ctypes.byref(clip))
    try:
        yield (x, y, w, h)
    finally:
        try:
            user32.ClipCursor(ctypes.byref(old) if had_old else None)
        except Exception:
            pass


# ---------------------------------------------------------------- pressing: one SendInput struct at a time
def _ident(inp):
    """(id, its release INPUT or None, is this a release?) for held-key bookkeeping."""
    if inp.type == 1:
        ki = inp.ii.ki
        ident = ("k", ki.wVk, ki.wScan, bool(ki.dwFlags & KEYEVENTF_EXTENDEDKEY))
        if ki.dwFlags & KEYEVENTF_KEYUP:
            return ident, None, True
        rel = type(inp)()
        rel.type = 1
        rel.ii.ki.wVk, rel.ii.ki.wScan = ki.wVk, ki.wScan
        rel.ii.ki.dwFlags = ki.dwFlags | KEYEVENTF_KEYUP
        return ident, rel, False
    if inp.type == 0:
        f = inp.ii.mi.dwFlags
        for down, up in MOUSE_DOWN_FLAGS.items():
            if f & down:
                rel = type(inp)()
                rel.type = 0
                rel.ii.mi.dwFlags = up
                return ("m", down), rel, False
            if f & up:
                return ("m", down), None, True
    return None, None, False


def send_input(inp):
    """
    THE way every key / mouse event leaves the bot (press.py, testmain._Inputs). Background Mode off: SendInput,
    exactly as before. On: sent while the game has a borrowed focus (taken only once you've been idle).
    """
    pause_control.gate(inp)       # F7 / Pause button: presses wait here while paused (releases always go through)
    invalidate()
    if not enabled():
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))
        return
    hwnd = find_window()
    if not hwnd:
        return
    ident, rel, is_rel = _ident(inp)
    if is_rel and ident not in _lease.held and not (_lease.holding and is_foreground(hwnd)):
        return                    # its press was let go already (you took over): no need to borrow focus for it
    for _ in range(3):            # the loan can end between acquire and send: then borrow again (after idle)
        if not _lease.acquire(hwnd):
            return
        with _lease.lock:
            if user32.GetForegroundWindow() != hwnd:
                continue
            user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))
            _state["last_inject_tick"] = _tick()
            _lease.note_input(ident, rel, is_rel)
            return
    log.warning("Background Mode: couldn't keep the game window in front long enough to press a key.")


def release_all():
    """Let go of everything the bot holds and give the focus back (bot stopping)."""
    try:
        _lease.give_back()
    except Exception:
        pass


# ---------------------------------------------------------------- Control Panel helpers
def test_capture(cfg=None):
    """
    For the Control Panel's Test button: (ok, message, PIL image or None). Captures the game window with
    Background Mode's own capture, so you can see what the bot will see while the game is covered.
    """
    if not IS_WIN:
        return False, "Background Mode needs Windows.", None
    old = dict(_settings)
    try:
        configure_quiet(cfg or {"enabled": True})
        hwnd = find_window()
        if not hwnd:
            return False, "The game window wasn't found. Start Fallout 76 (or Pick window) first.", None
        if is_minimized(hwnd):
            return False, ("The game is minimized: a minimized game doesn't draw anything. Restore it (it can sit "
                           "behind your other windows)."), None
        from PIL import Image
        a = capture_array(hwnd)
        if a is None:
            return False, "Couldn't capture the game window.", None
        img = Image.fromarray(a)
        x, y, w, h = client_rect(hwnd)
        size_note = "" if (w, h) == BOT_SIZE else (f" The window is {w}x{h}: Start puts it at "
                                                    f"{BOT_SIZE[0]}x{BOT_SIZE[1]}.")
        if _blank(a):
            return False, ("Captured only black. If the game is on a black screen, try again in game; otherwise "
                           "install Windows Graphics Capture support: pip install windows-capture." + size_note), img
        how = _BACKEND_LABELS.get(_state["capture"], "?")
        return True, f"Seeing the game through {how}, at {x},{y}.{size_note}", img
    finally:
        _wgc.stop()
        _settings.clear()
        _settings.update(old)
        _state["capture"] = None


def configure_quiet(cfg):
    """configure() without starting threads or logging (Control Panel use)."""
    _settings.clear()
    _settings.update(DEFAULTS)
    for k, v in (cfg or {}).items():
        if k in DEFAULTS:
            _settings[k] = v
    _settings["input"] = "borrow"
    _make_dpi_aware()
