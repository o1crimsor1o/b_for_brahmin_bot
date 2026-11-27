"""
Pause / resume for the bot (event bot, Scrap Bot, emote scan), from the Control Panel button or the F7 hotkey.

The bot runs in its own process, so the pause is a small flag FILE both sides can see: the Control Panel creates or
deletes it, the bot looks at it. While it exists the bot sends nothing to the game:

  * every key / mouse event that PRESSES something waits at gamewin.send_input (releases always go through, so a
    key can never be left held),
  * a long timed hold (the Whitespring walk's W / D legs) lets the key go the moment the pause starts and presses
    it again on resume for the time that was left, so a pause never shortens a leg,
  * the main loop and the scrap loop stop between steps (no screenshots / OCR while paused).

Resuming carries on from the screen as it is NOW: the bot reads the screen again before it acts, so anything done
by hand meanwhile (closing a menu, moving) is fine.
"""
import logging
import os
import tempfile
import time

log = logging.getLogger("Fo76Bot")

FLAG_PATH = os.path.join(tempfile.gettempdir(), "fo76bot_paused.flag")
# Settings changed in the Control Panel while paused: written here just before Resume, read by the bot right after.
SETTINGS_PATH = os.path.join(tempfile.gettempdir(), "fo76bot_resume_settings.json")
_resume_hooks = []
POLL = 0.1
_logged = {"waiting": False}

# SendInput flag bits that mean "let go" (key up, mouse button up): these are never held back.
KEYEVENTF_KEYUP = 0x0002
MOUSE_UP_FLAGS = 0x0004 | 0x0010 | 0x0040          # left / right / middle up


def is_paused():
    try:
        return os.path.exists(FLAG_PATH)
    except Exception:
        return False


def set_paused(paused):
    """Create / delete the flag. Returns the new state."""
    try:
        if paused:
            with open(FLAG_PATH, "w") as f:
                f.write(str(time.time()))
        elif os.path.exists(FLAG_PATH):
            os.remove(FLAG_PATH)
    except Exception as e:
        log.warning(f"Could not {'set' if paused else 'clear'} the pause flag: {e}")
    return is_paused()


def toggle():
    return set_paused(not is_paused())


def reset():
    """A new run starts un-paused."""
    set_paused(False)


def wait_if_paused(sleep=None):
    """Block while paused. True if it had to wait."""
    if not is_paused():
        return False
    if not _logged["waiting"]:
        _logged["waiting"] = True
        log.info("Bot paused (F7 or the Resume button continues).")
    sleep = sleep or time.sleep
    while is_paused():
        sleep(POLL)
    _logged["waiting"] = False
    log.info("Bot resumed.")
    run_resume_hooks()
    return True


def write_settings(settings):
    """Control Panel, on Resume: the settings as they are now (they may have been changed while paused)."""
    import json
    try:
        with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump({"t": time.time(), "settings": settings}, f)
        return True
    except Exception as e:
        log.warning(f"Could not hand the new settings to the bot: {e}")
        return False


def read_settings(max_age=120):
    """The settings written at the last Resume (None if none / too old)."""
    import json
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if time.time() - float(data.get("t", 0)) > max_age:
            return None
        return data.get("settings")
    except Exception:
        return None


def on_resume(fn):
    """fn(settings) runs in the bot right after a resume, with the Control Panel's settings at that moment."""
    if fn not in _resume_hooks:
        _resume_hooks.append(fn)


def run_resume_hooks():
    settings = read_settings()
    if not settings:
        return
    for fn in list(_resume_hooks):
        try:
            fn(settings)
        except Exception as e:
            log.warning(f"Applying the new settings after the pause failed ({getattr(fn, '__name__', fn)}): {e}")


def is_release(inp):
    """True for a key-up / mouse-button-up INPUT struct. Anything unreadable counts as a release: a release must
    never be held back."""
    try:
        if inp.type == 1:
            return bool(inp.ii.ki.dwFlags & KEYEVENTF_KEYUP)
        if inp.type == 0:
            return bool(inp.ii.mi.dwFlags & MOUSE_UP_FLAGS)
        return True
    except Exception:
        return True


def gate(inp):
    """Called for every event leaving the bot: presses wait while paused, releases go straight through."""
    if is_paused() and not is_release(inp):
        wait_if_paused()


def hold(press_key, release_key, seconds, sleep=None, stop=None, stop_every=0.2):
    """
    Hold a key for `seconds` of un-paused time. Pausing mid-hold releases the key at once and presses it again on
    resume for what was left. press_key() / release_key() send the key down / up. stop(): looked at every
    `stop_every` seconds; True lets go early (e.g. the SCRAP ITEMS prompt came up). Returns True if stopped early.
    """
    real = sleep is None
    sleep = sleep or time.sleep
    wait_if_paused(sleep)
    left = float(seconds)
    since_look = 0.0
    press_key()
    t_prev = time.monotonic()
    try:
        while left > 0:
            step = min(0.1, left)
            sleep(step)
            if real:       # wall-clock: time spent looking (stop()) counts as held time too
                now = time.monotonic()
                step, t_prev = max(step, now - t_prev), now
            left -= step
            since_look += step
            if stop is not None and since_look >= stop_every:
                since_look = 0.0
                if stop():
                    return True
            if is_paused():
                release_key()
                wait_if_paused(sleep)
                if left > 0:
                    press_key()
                t_prev = time.monotonic()
    finally:
        release_key()
    return False
