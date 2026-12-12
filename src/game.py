"""
The game process and window, the screen, and pressing: start / stop / focus Fallout 76, one shared screenshot
for every icon search in the same moment, icon template search, the bot's logger and `inputs`.
Split out of testmain.py; nothing here keeps bot state.
"""
import os
import paths
import sys
import time
import logging
import logging.handlers
import subprocess

import psutil
import desktop

from press import InputSimulator
import log_once
import pause_control        # F7 / Pause button: the bot sends and reads nothing while paused
import game_io               # screenshots and key / mouse events, paused-aware
import scrap_vision as sv   # scrap / workbench menu reading (shared with the Scrap Bot)
import menu_vision as mv    # main menu (which item is highlighted) + play select screen, without the INFO badge


def resource_path(relative_path):
    """A shipped file (icons/...) by its path inside src/; an absolute path is returned as it is."""
    if os.path.isabs(relative_path):
        return relative_path
    return paths.assets(*relative_path.replace("\\", "/").split("/"))


# The bot's log, in the state folder.
LOG_FILENAME = paths.state("fo76bot.log")


# The bot process's logger: every bot module logs through it. setup_logger gives it its handlers.
logger = logging.getLogger('Fo76Bot')


def setup_logger():
    """Give the bot's logger its handlers: fo76bot.log from INFO (4 files of 5 MB at most) and stdout from DEBUG.

    Safe to call again: the old handlers are dropped first.
    """
    if logger.hasHandlers():
        logger.handlers.clear()
    logger.setLevel(logging.DEBUG)
    fmt = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(funcName)s:%(lineno)d - %(message)s')

    fh = logging.handlers.RotatingFileHandler(
        LOG_FILENAME, maxBytes=5 * 1024 * 1024, backupCount=3,
        mode='a', encoding='utf-8')
    fh.setLevel(logging.INFO)
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(logging.DEBUG)
    ch.setFormatter(fmt)
    logger.addHandler(ch)

    logger.propagate = False
    import todd
    todd.install(logger, ch)       # "It just works." on an error or a loop over 4 passes
    logger.info("Fo76Bot logger setup complete.")


# Process names of the game and its test / Game Pass builds.
GAME_PROCS = ["Fallout76.exe", "Project76.exe", "Project76_GamePass.exe"]


class _Inputs(InputSimulator):
    """Same API; every key press marks the cached screenshot stale (the screen is about to change)."""
    LONG_HOLD = 0.6      # a hold this long (the walk's W / D legs) pauses and resumes mid-hold

    def press(self, key, time2):
        """Hold `key` for `time2` seconds. A long hold lets go while paused (F7) and goes on with the rest afterwards."""
        if time2 > self.LONG_HOLD:
            code = self.scan_codes[key.upper()]
            pause_control.hold(lambda: self.press_key(code), lambda: self.release_key(code), time2)
        else:
            super().press(key, time2)
        invalidate_frame()

    def arrow(self, key, hold=0.05):
        """Tap an arrow key."""
        super().arrow(key, hold)
        invalidate_frame()

    def scroll(self, clicks=-1):
        """Turn the mouse wheel: + is up."""
        super().scroll(clicks)
        invalidate_frame()

    def left_click(self, hold=0.06):
        """Left click where the cursor is."""
        super().left_click(hold)
        invalidate_frame()


# The one input sender of the bot process.
inputs = _Inputs()


LOG_ICON_MISSES = False       # True = log every "image not found" (with its best confidence) at DEBUG level


def fo76running():
    """True if a game process exists, whether or not it has a window yet."""
    for process in psutil.process_iter(['pid', 'name']):
        try:
            if process.info['name'] in GAME_PROCS:
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            pass
    return False


def close_exe():
    """Kill the game and wait until no game process is left. Unsaved progress is the server's: nothing is asked."""
    killed = False
    for proc in psutil.process_iter(['pid', 'name']):
        try:
            if proc.info['name'] in GAME_PROCS:
                proc.kill()
                killed = True
                logger.info("Game process killed via psutil.")
        except (psutil.NoSuchProcess, psutil.AccessDenied) as e:
            logger.warning(f"Could not kill game process: {e}")
    if killed:
        time.sleep(5)
    while fo76running():
        logger.info("Game still running, attempting pkill.")
        subprocess.call(["pkill", "-9", "-f", "Fallout76.exe"])
        time.sleep(2)
    logger.info("Game process closed.")


# Fallout 76 on Steam.
STEAM_APP_ID = "1151340"


def launch_game():
    """The game runs through Steam (Proton), so Steam starts it by its app id. True if a launch was asked."""
    import shutil
    flatpak_steam = os.path.isdir(os.path.expanduser("~/.var/app/com.valvesoftware.Steam"))
    for cmd in (["steam", "-applaunch", STEAM_APP_ID],
                ["flatpak", "run", "com.valvesoftware.Steam", "-applaunch", STEAM_APP_ID] if flatpak_steam else None,
                ["xdg-open", f"steam://rungameid/{STEAM_APP_ID}"]):
        if cmd and shutil.which(cmd[0]):
            logger.info(f"Launching game through Steam: {' '.join(cmd)}")
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return True
    logger.error("Could not start Fallout 76: no Steam found (steam, the Steam Flatpak or xdg-open).")
    return False


def open_exe():
    """Start the game and bring its window to the front. Takes up to about 2 minutes; False if either never happened."""
    try:
        if not launch_game():
            return False

        tries = 0
        while not fo76running() and tries < 6:
            time.sleep(10)
            tries += 1
        if not fo76running():
            logger.warning("Game did not start after 60 seconds.")
            return False

        for i in range(10):
            if switch_to_application(open_if_not_found=False, tries=1, quiet=True):
                return True
            logger.info(f"Fallout 76 is starting: no window to switch to yet (try {i + 1} of 10). Looking again in 5s.")
            time.sleep(5)
        logger.error("Failed to switch to game window after multiple tries.")
        return False
    except Exception:
        logger.exception("Exception during open_exe:")
        return False


# Window titles that are the game.
GAME_WINDOW_TITLES = ("Fallout76", "Project76")


FOCUS_TRIES = 10                 # tries to bring the game window to the front before the self-destruct warning


# Seconds between those tries.
FOCUS_RETRY_WAIT = 2.0


SELF_DESTRUCT_SECONDS = 30       # the warning's countdown before the game client is restarted


SELF_DESTRUCT_WAIT = 120         # after NOOOO!: how long to wait for the player to click the game window


def find_game_window():
    """The game's X window, or 0."""
    try:
        return desktop.find_window(GAME_WINDOW_TITLES)
    except Exception:
        return 0


def game_is_foreground():
    """True if the game window is the active one and not minimized. False when that can't be read."""
    hwnd = find_game_window()
    try:
        return bool(hwnd) and desktop.active_window() == hwnd and not desktop.is_minimized(hwnd)
    except Exception:
        return False


FOCUS_ASKS = 3        # window-manager activation requests per focus_window()


def focus_window(hwnd):
    """One go at putting the window in front: ask the window manager to activate it, a few times (a minimized
    window first has to map again). True if the window is in front afterwards."""
    for _ in range(FOCUS_ASKS):
        try:
            desktop.activate(hwnd)
        except Exception as e:
            log_once.note(logger, "focus-activate", f"Couldn't ask the window manager to focus the game: {e!r}")
        time.sleep(0.1)
        try:
            if desktop.active_window() == hwnd:
                return True
        except Exception as e:
            log_once.note(logger, "focus-read", f"Couldn't read which window is in front: {e!r}")
    return False


def switch_to_application(open_if_not_found=True, tries=FOCUS_TRIES, quiet=False):
    """
    Bring the game window to the front. Not running at all: start it (open_if_not_found). Running: up to `tries`
    goes at focusing its window (waiting for the window if the game is still starting). False if it never came to
    the front: the caller decides (the event bot asks before restarting it: game_unreachable). quiet: the caller is
    waiting for a game that is starting and logs that itself (the per-try lines go to DEBUG).
    """
    say = logger.debug if quiet else logger.warning
    pause_control.wait_if_paused()     # F7: the game is never brought back to the front while paused
    hwnd = find_game_window()
    if not hwnd:
        if fo76running():
            say("Fallout 76 is running but its window isn't there (yet). Waiting for it.")
            for _ in range(tries):
                time.sleep(FOCUS_RETRY_WAIT)
                hwnd = find_game_window()
                if hwnd:
                    break
            else:
                (logger.debug if quiet else logger.error)(
                    f"Fallout 76 is running but no game window appeared in {int(tries * FOCUS_RETRY_WAIT)}s.")
                return False
        else:
            logger.warning("Fallout 76 window not found (the game isn't running).")
            if open_if_not_found:
                time.sleep(5)
                return open_exe()
            return False

    try:
        if desktop.active_window() == hwnd and not desktop.is_minimized(hwnd):
            return True   # already focused: skip the 0.1s focus dance every step
    except Exception as e:
        log_once.note(logger, "focus-read", f"Couldn't read which window is in front: {e!r}")
    for attempt in range(tries):
        if pause_control.wait_if_paused():    # F7 puts the panel in front: tries made while paused would not count
            hwnd = find_game_window() or hwnd
        if focus_window(hwnd):
            if attempt:
                logger.info(f"Game window in front (attempt {attempt + 1}/{tries}).")
            return True
        logger.warning(f"Game window not in front yet (attempt {attempt + 1}/{tries}).")
        time.sleep(FOCUS_RETRY_WAIT)
        hwnd = find_game_window() or hwnd
    logger.error(f"Could not bring Fallout 76 to the front after {tries} tries.")
    return False


def game_unreachable():
    """
    The game window wouldn't come to the front. Not running: False (the main loop starts it). Running: never
    killed straight away. The self-destruct warning counts down first: NOOOO! stops it (then the player clicks the
    game window), clicking the game window stops it too, and only a countdown that runs out restarts the game.
    Returns False = restart the game client, True = carry on.
    """
    if not fo76running():
        return False
    if pause_control.wait_if_paused():
        return True      # paused (F7) while trying: look at the game window again now that the bot is resumed
    logger.warning(f"Fallout 76 is open but won't come to the front. Self-destruct warning: "
                   f"{SELF_DESTRUCT_SECONDS}s to stop it (NOOOO!) or click the game window.")
    import self_destruct
    answer = self_destruct.countdown(SELF_DESTRUCT_SECONDS, focused=game_is_foreground,
                                     paused=pause_control.is_paused)
    if answer == "paused":
        logger.info("Self-destruct stopped: the bot was paused. Trying the game window again after the pause.")
        pause_control.wait_if_paused()
        return True
    if answer == "focused":
        logger.info("Self-destruct stopped: the game window is in front again. Carrying on.")
        return True
    if answer == "stopped":
        logger.info(f"Self-destruct stopped (NOOOO!). Waiting up to {SELF_DESTRUCT_WAIT}s for you to click the "
                    "game window.")
        end = time.time() + SELF_DESTRUCT_WAIT
        while time.time() < end:
            if game_is_foreground():
                logger.info("Game window in front. Carrying on.")
                return True
            time.sleep(1)
        logger.info("The game window still isn't in front. Trying again (the warning comes back if it can't).")
        return True
    logger.warning("Self-destruct countdown ran out: restarting the game client.")
    return False


GAME_REGION = (0, 0, 1280, 800)   # the game is forced to 1280x800 at 0,0 by main(); no need to scan the whole monitor


FRAME_MAX_AGE = 0.35              # seconds a screenshot may be shared between icon searches


# The shared screenshot and when it was taken (0 = take a new one).
_frame = {"t": 0.0, "img": None}


# Icon path -> its loaded picture.
_needles = {}


def invalidate_frame():
    """Make the next grab_frame() take a new screenshot: the screen is about to change."""
    _frame["t"] = 0.0


def grab_frame():
    """One shared screenshot for all icon searches in the same moment (was: one full-screen grab PER icon)."""
    now = time.time()
    if _frame["img"] is None or now - _frame["t"] > FRAME_MAX_AGE:
        _frame["img"] = game_io.screenshot(region=GAME_REGION)
        _frame["t"] = time.time()
    return _frame["img"]


def _needle(path):
    """An icon picture, loaded once."""
    img = _needles.get(path)
    if img is None:
        from PIL import Image
        img = Image.open(path).convert("RGB")
        _needles[path] = img
    return img


def find_icon_positions(icon_image, confidence=0.9, grayscale=False):
    """Centres of every match of an icon on the shared frame, [(x, y)] in game-window pixels.

    `confidence` is the match score needed (0-1). A failed search is logged and counts as "not there".
    """
    try:
        path = resource_path(icon_image)
        hay = grab_frame()
        ox, oy = GAME_REGION[0], GAME_REGION[1]
        out = []
        for loc in desktop.locate_all(_needle(path), hay, confidence=confidence, grayscale=grayscale):
            cx, cy = desktop.center(loc)
            out.append((cx + ox, cy + oy))
        if not out and LOG_ICON_MISSES:
            logger.debug(f"{icon_image}: not on screen (confidence {confidence})")
        return out
    except Exception as e:
        logger.error(f"Icon search error for {icon_image}: {e}")
        return []


def find_any(icon_list, **kw):
    """Matches of every icon in the list together. `kw` goes to find_icon_positions."""
    found = []
    for icon in icon_list:
        found += find_icon_positions(icon, **kw)
    return found


def icon_exists(icon):
    """True if the icon's file ships with this version."""
    return os.path.exists(resource_path(icon))


# Ctrl presses before stand_up gives up.
CROUCH_TRIES = 3


def crouching():
    """True while the character is crouching: the [ HIDDEN ] brackets are up top."""
    try:
        return bool(mv.is_crouched(menu_frame()))
    except Exception as e:
        logger.warning(f"Could not check for crouching: {e}")
        return False


def stand_up():
    """
    Crouching ([ HIDDEN ]) makes the Whitespring walk fall short of the bench every time, so before walking the bot
    looks, and a crouching character presses Ctrl (the crouch toggle) and looks again. True once standing.
    """
    for attempt in range(1, CROUCH_TRIES + 1):
        if not crouching():
            return True
        logger.info(f"Crouching ([ HIDDEN ]): pressing Ctrl to stand up (try {attempt}/{CROUCH_TRIES}).")
        inputs.press("LEFT_CTRL", 0.1)
        time.sleep(1.0)
    standing = not crouching()
    if not standing:
        logger.warning("Still crouching after trying to stand up.")
    return standing


def menu_frame():
    """A fresh screenshot of the game window as an RGB array, for menu_vision."""
    invalidate_frame()
    return sv.to_frame(grab_frame())


def screen_is_dark(threshold=18):
    """A (nearly) black frame: the gap between the fast travel text and the loading screen, not a game view."""
    try:
        import numpy as np
        return float(np.asarray(grab_frame().convert("L")).mean()) < threshold
    except Exception:
        return False


def press_chord(*keys, hold=0.1):
    """Hold several keys together (e.g. LEFT_CTRL + TAB)."""
    codes = [inputs.scan_codes[k] for k in keys]
    for c in codes:
        inputs.press_key(c)
        time.sleep(0.05)
    time.sleep(hold)
    for c in reversed(codes):
        inputs.release_key(c)
        time.sleep(0.05)


def stop_bot(message):
    """Log why, show it on the desktop and end the bot process. Never returns (SystemExit)."""
    logger.error(message)
    try:
        desktop.message_box(message, "B for Brahmin Bot stopped")
    except Exception as e:
        logger.warning(f"Couldn't show the stop notice on the desktop: {e!r}")
    sys.exit(0)


def _menu_frame():
    invalidate_frame()
    return sv.to_frame(grab_frame())


def icons_in_frame(frame, icons):
    """True if any of the icons is in an already captured frame (no new screenshot: safe in a background thread)."""
    for icon in icons:
        if not icon_exists(icon):
            continue
        try:
            if desktop.locate_all(_needle(resource_path(icon)), frame, confidence=0.9, limit=1):
                return True
        except Exception as e:
            log_once.note(logger, ("match", icon), f"Couldn't look for {icon} on the screen: {e!r}")
    return False
