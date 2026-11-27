"""
Switch the RUNNING game window between Bot Resolution and Player Resolution, without restarting the game
(restarting loses the player's place in a server queue).

Bot Resolution    = borderless 1280x800 at the top-left corner (0, 0): what the bot's screenshots, OCR regions
                    and icon templates are built for.
Player Resolution = borderless window of the size the player picks in the UI, centred on the primary monitor
                    (at the monitor's full size it covers the whole screen like full screen).

The window is resized live through the window manager. The game must be in windowed or borderless mode for this to
work; an exclusive full screen game ignores it (toggle() reports that instead of failing silently).
"""
import configparser
import os
import time

import desktop


BOT_RESOLUTION = (1280, 800)
SETTLE_MAX = 3.0            # seconds to wait for the game window to take its new size
BOT_POSITION = (0, 0)        # where Bot Resolution puts the window
# Order used by the bot's main(): height, width, loc_x, loc_y, fullscreen, borderless
BOT_INI_SETTINGS = [800, 1280, 0, 0, 0, 1]
GAME_WINDOW_TITLES = ("Fallout76", "Project76")

COMMON_RESOLUTIONS = [
    (1280, 720), (1280, 800), (1366, 768), (1440, 900), (1600, 900), (1680, 1050),
    (1920, 1080), (1920, 1200), (2560, 1080), (2560, 1440), (2560, 1600), (3440, 1440), (3840, 2160),
]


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
    """Size of the screen in pixels (1920x1080 when there is no X display)."""
    try:
        return desktop.screen_size()
    except Exception:
        return 1920, 1080


def _work_area():
    """The screen minus panels: (left, top, right, bottom)."""
    try:
        return desktop.work_area()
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


# ---------------------------------------------------------------- window
def find_game_window():
    try:
        return desktop.find_window(GAME_WINDOW_TITLES)
    except Exception:
        return 0


def game_window_rect():
    """(x, y, w, h) of the game window, or None if the game isn't open."""
    hwnd = find_game_window()
    return desktop.geometry(hwnd) if hwnd else None


RESIZE_SETTLE = 0.35        # after the move / resize: the game redoes its swap chain and HUD layout


def _place(hwnd, x, y, w, h, focus=False):
    """
    Make the window borderless and put it at x, y with size w x h. Returns True if it ended up there.

    The borders come off on their own first (no size change in the same step), so the game never lays its HUD out
    for an in-between size; then the move / resize, waiting for the window to take it (at most SETTLE_MAX).
    """
    if desktop.is_minimized(hwnd) or desktop.is_maximized(hwnd):
        desktop.activate(hwnd)
        time.sleep(0.15)
    if desktop.is_decorated(hwnd):
        desktop.set_decorated(hwnd, False)
        time.sleep(0.1)
    desktop.move_resize(hwnd, x, y, w, h)
    end = time.time() + SETTLE_MAX
    while desktop.geometry(hwnd) != (x, y, w, h) and time.time() < end:
        time.sleep(0.03)
    time.sleep(RESIZE_SETTLE)
    if focus:
        desktop.activate(hwnd)
    return desktop.geometry(hwnd) == (x, y, w, h)


def current_mode():
    """'bot', 'player', or None if the game isn't open."""
    rect = game_window_rect()
    if rect is None:
        return None
    return "bot" if rect == tuple(BOT_POSITION) + BOT_RESOLUTION else "player"


_FULLSCREEN_HINT = ("The game didn't resize. It is probably in exclusive full screen: set Display Mode to "
                    "Borderless or Windowed in the game's settings, then try again.")


def switch_to_bot():
    """Returns (ok, message)."""
    hwnd = find_game_window()
    if not hwnd:
        return False, "Fallout 76 isn't open."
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
