"""
Switch the RUNNING game window between Bot Resolution and Player Resolution, without restarting the game
(restarting loses the player's place in a server queue).

Bot Resolution    = borderless 1280x800 at the top-left corner (0, 0): what the bot's screenshots, OCR regions
                    and icon templates are built for. With Background Mode on, the 1280x800 window goes to the
                    area picked in the Control Panel instead (or stays where it is): set_bot_position().
Player Resolution = borderless window of the size the player picks in the UI, centred on the primary monitor
                    (at the monitor's full size it covers the whole screen like full screen).

The window is resized live with SetWindowPos. The game must be in windowed or borderless mode for this to work;
an exclusive full screen game ignores it (toggle() reports that instead of failing silently).
"""
import configparser
import ctypes
import os
import time

import linux_compat  # noqa: F401  (Linux: stand-ins for win32gui / win32api / SendInput / pyautogui)
try:
    import win32api
    import win32con
    import win32gui
except ImportError:          # lets the UI open (and the module import) on a machine without pywin32
    win32api = win32con = win32gui = None


def _make_dpi_aware():
    """Without this, Windows display scaling (125%, 150% ...) would make every size and position here wrong."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)      # per-monitor aware
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


_make_dpi_aware()

BOT_RESOLUTION = (1280, 800)
SETTLE_MAX = 3.0            # seconds to wait for the game window to take its new size
BOT_POSITION = (0, 0)        # where Bot Resolution puts the window; None = keep it where it is (Background Mode)
# Order used by the bot's main(): height, width, loc_x, loc_y, fullscreen, borderless
BOT_INI_SETTINGS = [800, 1280, 0, 0, 0, 1]
GAME_WINDOW_TITLES = ("Fallout76", "Project76")

COMMON_RESOLUTIONS = [
    (1280, 720), (1280, 800), (1366, 768), (1440, 900), (1600, 900), (1680, 1050),
    (1920, 1080), (1920, 1200), (2560, 1080), (2560, 1440), (2560, 1600), (3440, 1440), (3840, 2160),
]

_STYLE_BORDERS = 0
if win32con:
    _STYLE_BORDERS = (win32con.WS_CAPTION | win32con.WS_THICKFRAME | win32con.WS_MINIMIZEBOX
                      | win32con.WS_MAXIMIZEBOX | win32con.WS_SYSMENU)


# ---------------------------------------------------------------- helpers
def format_res(w, h):
    return f"{w}x{h}"


def parse_res(text):
    """'1920x1080' or '1920x1080 (full screen)' -> (1920, 1080), or None."""
    try:
        w, h = str(text).split()[0].lower().split("x")
        return int(w), int(h)
    except (ValueError, IndexError, AttributeError):
        return None


def monitor_size():
    """Size of the primary monitor in physical pixels."""
    if not win32api:
        return 1920, 1080
    return win32api.GetSystemMetrics(0), win32api.GetSystemMetrics(1)


def _work_area():
    """Primary monitor area minus the taskbar: (left, top, right, bottom)."""
    try:
        mon = win32api.MonitorFromPoint((0, 0), win32con.MONITOR_DEFAULTTOPRIMARY)
        return win32api.GetMonitorInfo(mon)["Work"]
    except Exception:
        w, h = monitor_size()
        return 0, 0, w, h


def player_resolution_options(extra=None):
    """Dropdown entries: common resolutions that fit the primary monitor, plus the monitor's own size."""
    mw, mh = monitor_size()
    sizes = {r for r in COMMON_RESOLUTIONS if r[0] <= mw and r[1] <= mh}
    if extra and extra[0] <= mw and extra[1] <= mh:
        sizes.add(tuple(extra))
    sizes.discard((mw, mh))
    options = [format_res(*r) for r in sorted(sizes)]
    options.append(f"{format_res(mw, mh)} (full screen)")
    return options


def option_for(res):
    """Dropdown text for a (w, h)."""
    if res == monitor_size():
        return f"{format_res(*res)} (full screen)"
    return format_res(*res)


def set_bot_position(pos):
    """(x, y) for Bot Resolution, or None = leave the window where it is. (0, 0) is the classic full-screen bot."""
    global BOT_POSITION
    BOT_POSITION = (int(pos[0]), int(pos[1])) if pos else None


def set_window_titles(picked=""):
    """A window picked in the Control Panel (Background Mode) is looked for first."""
    global GAME_WINDOW_TITLES
    base = ("Fallout76", "Project76")
    GAME_WINDOW_TITLES = ((picked,) if picked and picked not in base else ()) + base


# ---------------------------------------------------------------- window
def find_game_window():
    if not win32gui:
        return 0
    for title in GAME_WINDOW_TITLES:
        hwnd = win32gui.FindWindow(None, title)
        if hwnd:
            return hwnd
    return 0


def game_window_rect():
    """(x, y, w, h) of the game window, or None if the game isn't open."""
    hwnd = find_game_window()
    if not hwnd:
        return None
    l, t, r, b = win32gui.GetWindowRect(hwnd)
    return l, t, r - l, b - t


WM_SIZE, WM_ENTERSIZEMOVE, WM_EXITSIZEMOVE = 0x0005, 0x0231, 0x0232
SIZE_RESTORED = 0
SMTO_ABORTIFHUNG = 0x0002
MESSAGE_TIMEOUT_MS = 1500
RESIZE_SETTLE = 0.35        # after the last message: the game redoes its swap chain and HUD layout


def _send(hwnd, msg, wparam=0, lparam=0):
    """SendMessageTimeout: the game handles it now, or we give up after MESSAGE_TIMEOUT_MS (never hangs on it)."""
    try:
        res = ctypes.c_size_t(0)
        ctypes.windll.user32.SendMessageTimeoutW(int(hwnd), int(msg), ctypes.c_size_t(wparam), ctypes.c_ssize_t(lparam),
                                                 SMTO_ABORTIFHUNG, MESSAGE_TIMEOUT_MS, ctypes.byref(res))
    except Exception:
        pass


def _client_size(hwnd):
    try:
        l, t, r, b = win32gui.GetClientRect(hwnd)
        return r - l, b - t
    except Exception:
        return None


def _place(hwnd, x, y, w, h, focus=False):
    """
    Make the window borderless and put it at x, y with size w x h. Returns True if it ended up there.

    Done the way a hand-resize reaches the game, so its HUD is laid out for the new size: the borders come off on
    their own first (frame change, no size change), then WM_ENTERSIZEMOVE, the move / resize, a WM_SIZE with the
    final inside size, and WM_EXITSIZEMOVE. A bare SetWindowPos (the old way) let the game see an in-between size
    mid-change and keep its HUD laid out for it: after Player Resolution and back, the HUD sat shrunk in part of the
    window.
    """
    # pywin32's win32gui has IsIconic but no IsZoomed: ask user32 directly
    if win32gui.IsIconic(hwnd) or ctypes.windll.user32.IsZoomed(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        time.sleep(0.15)
    base = win32con.SWP_NOZORDER | win32con.SWP_NOOWNERZORDER
    style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
    if style & _STYLE_BORDERS:          # 1. borders off on their own (no size change in the same step)
        win32gui.SetWindowLong(hwnd, win32con.GWL_STYLE, style & ~_STYLE_BORDERS)
        win32gui.SetWindowPos(hwnd, 0, 0, 0, 0, 0, base | win32con.SWP_FRAMECHANGED | win32con.SWP_NOMOVE
                              | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE)
        time.sleep(0.1)
    _send(hwnd, WM_ENTERSIZEMOVE)       # 2. "a resize starts", like grabbing the window's edge
    flags = base | win32con.SWP_SHOWWINDOW
    flags |= getattr(win32con, "SWP_ASYNCWINDOWPOS", 0x4000)     # don't wait for the game to finish redrawing
    if not focus:
        flags |= win32con.SWP_NOACTIVATE
    try:
        win32gui.SetWindowPos(hwnd, 0, x, y, w, h, flags)
        # the game takes the new size a moment later: look until it has (usually the first look), at most 3 s
        end = time.time() + SETTLE_MAX
        while True:
            l, t, r, b = win32gui.GetWindowRect(hwnd)
            if (l, t, r - l, b - t) == (x, y, w, h) or time.time() >= end:
                break
            time.sleep(0.03)
        cs = _client_size(hwnd) or (w, h)  # 3. the final inside size, once more, before the resize "ends"
        _send(hwnd, WM_SIZE, SIZE_RESTORED, (cs[1] & 0xFFFF) << 16 | (cs[0] & 0xFFFF))
    finally:
        _send(hwnd, WM_EXITSIZEMOVE)    # 4. "the resize is over": the game lays its HUD out for this size
    time.sleep(RESIZE_SETTLE)
    if focus:
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass        # Windows sometimes refuses focus changes from a background app; the resize still happened
    l, t, r, b = win32gui.GetWindowRect(hwnd)
    return (l, t, r - l, b - t) == (x, y, w, h)


def current_mode():
    """'bot', 'player', or None if the game isn't open."""
    rect = game_window_rect()
    if rect is None:
        return None
    if BOT_POSITION is None:
        return "bot" if rect[2:] == BOT_RESOLUTION else "player"
    return "bot" if rect == tuple(BOT_POSITION) + BOT_RESOLUTION else "player"


_FULLSCREEN_HINT = ("The game didn't resize. It is probably in exclusive full screen: set Display Mode to "
                    "Borderless or Windowed in the game's settings, then try again.")


def switch_to_bot():
    """Returns (ok, message)."""
    if not win32gui:
        return False, "pywin32 isn't installed, so the game window can't be resized."
    hwnd = find_game_window()
    if not hwnd:
        return False, "Fallout 76 isn't open."
    if BOT_POSITION is None:          # Background Mode, no area picked: keep the window where it is
        l, t, _, _ = win32gui.GetWindowRect(hwnd)
        x, y = (l, t) if l > -10000 and t > -10000 else (0, 0)     # a minimized window sits at -32000
    else:
        x, y = BOT_POSITION
    try:
        ok = _place(hwnd, x, y, *BOT_RESOLUTION)
    except Exception as e:
        return False, f"Couldn't resize the game window: {e}"
    if ok:
        return True, f"Game switched to Bot Resolution ({format_res(*BOT_RESOLUTION)})."
    return False, _FULLSCREEN_HINT


def switch_to_player(res):
    """res: (w, h) or dropdown text. Returns (ok, message)."""
    if not win32gui:
        return False, "pywin32 isn't installed, so the game window can't be resized."
    if not isinstance(res, tuple):
        res = parse_res(res)
    if not res:
        return False, "Pick a Player Resolution first."
    hwnd = find_game_window()
    if not hwnd:
        return False, "Fallout 76 isn't open."
    w, h = res
    mw, mh = monitor_size()
    if (w, h) == (mw, mh):
        x, y = 0, 0
    else:
        l, t, r, b = _work_area()
        x = max(l, l + (r - l - w) // 2)
        y = max(t, t + (b - t - h) // 2)
    try:
        ok = _place(hwnd, x, y, w, h, focus=True)
    except Exception as e:
        return False, f"Couldn't resize the game window: {e}"
    if ok:
        return True, f"Game switched to Player Resolution ({format_res(w, h)})."
    return False, _FULLSCREEN_HINT


def toggle(player_res):
    """Bot -> Player, anything else -> Bot. Returns (ok, message)."""
    mode = current_mode()
    if mode is None:
        return False, "Fallout 76 isn't open."
    return switch_to_player(player_res) if mode == "bot" else switch_to_bot()


# ---------------------------------------------------------------- ini
def write_ini_display(ini_path, settings):
    """
    Write [Display] (height, width, loc_x, loc_y, fullscreen, borderless) to Fallout76Prefs.ini.
    Only matters for the NEXT game launch; a running game is not affected. Returns True on success.
    """
    if not ini_path or not os.path.exists(ini_path):
        return False
    config = configparser.ConfigParser(strict=False, interpolation=None)
    config.optionxform = str           # keep Bethesda's key case ("iSize H")
    try:
        config.read(ini_path)
        if not config.has_section("Display"):
            config.add_section("Display")
        for key, val in zip(("iSize H", "iSize W", "iLocation X", "iLocation Y", "bFull Screen", "bBorderless"),
                            settings):
            # the ini may already hold the key in another case (older writes lowercased it): reuse one, drop the rest
            same = [k for k in config.options("Display") if k.lower() == key.lower()]
            for extra in same[1:]:
                config.remove_option("Display", extra)
            config.set("Display", same[0] if same else key, str(val))
        with open(ini_path, "w") as f:
            config.write(f)
        return True
    except (OSError, configparser.Error):
        return False
