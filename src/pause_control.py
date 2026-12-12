"""
Pause / resume for the bot (event bot, Scrap Bot, emote scan), from the Control Panel button or the F7 hotkey.

The bot runs in its own process, so the pause is a small flag FILE both sides can see: the Control Panel creates or
deletes it, the bot looks at it. While it exists the bot sends nothing to the game:

  * every key / mouse event that PRESSES something waits in game_io (releases always go through, so a key can
    never be left held),
  * a long timed hold (the Whitespring walk's W / D legs) lets the key go the moment the pause starts and presses
    it again on resume for the time that was left, so a pause never shortens a leg,
  * the main loop and the scrap loop stop between steps (no screenshots / OCR while paused).

Resuming carries on from the screen as it is NOW: the bot reads the screen again before it acts, so anything done
by hand meanwhile (closing a menu, moving) is fine.
"""
import json
import logging
import os
import time

import paths

# Used by both the Control Panel and the bot.
log = logging.getLogger("Fo76Bot")

# The pause flag's name in the private runtime folder. Its existence is the whole message.
FLAG_FILE = "paused.flag"
# Settings changed in the Control Panel while paused: written here just before Resume, read by the bot right after.
SETTINGS_FILE = "resume_settings.json"
# Functions registered with on_resume, called in this order.
_resume_hooks = []
# Seconds between looks at the flag while paused.
POLL = 0.1
# Whether the current pause has been logged: several threads can wait on the same one.
_logged = {"waiting": False}



def flag_path():
    """Full path of the pause flag. Raises OSError when the runtime folder can't be made private."""
    return paths.runtime(FLAG_FILE)


def settings_path():
    """Full path of the settings handed over on Resume. Raises OSError like flag_path."""
    return paths.runtime(SETTINGS_FILE)


def is_paused():
    """True while the flag exists (a dangling symlink counts). False when the runtime folder can't be used."""
    try:
        return os.path.lexists(flag_path())
    except OSError:
        return False


def set_paused(paused):
    """Create / delete the flag (in the private runtime folder). Returns the new state."""
    try:
        if paused:
            paths.write_private(flag_path(), str(time.time()))
        else:
            try:
                os.remove(flag_path())
            except FileNotFoundError:
                pass
    except OSError as e:
        log.warning(f"Could not {'set' if paused else 'clear'} the pause flag: {e}")
    return is_paused()


def toggle():
    """Pause when running, resume when paused. Returns the new state."""
    return set_paused(not is_paused())


def reset():
    """A new run starts un-paused."""
    set_paused(False)


def wait_if_paused(sleep=None):
    """Block while paused. True if it had to wait.

    After the wait it runs the on_resume hooks in the calling thread, so new settings apply before anything is pressed.
    """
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
    try:
        paths.write_private(settings_path(), json.dumps({"t": time.time(), "settings": settings}))
        return True
    except (OSError, TypeError, ValueError) as e:
        log.warning(f"Could not hand the new settings to the bot: {e}")
        return False


def read_settings(max_age=120):
    """The settings written at the last Resume (None if none / too old)."""
    try:
        data = json.loads(paths.read_private(settings_path()))
        if time.time() - float(data.get("t", 0)) > max_age:
            return None
        return data.get("settings")
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError, AttributeError) as e:
        log.warning(f"Ignoring the resume settings file: {e}")
        return None


def on_resume(fn):
    """fn(settings) runs in the bot right after a resume, with the Control Panel's settings at that moment."""
    if fn not in _resume_hooks:
        _resume_hooks.append(fn)


def run_resume_hooks():
    """Hand the settings written at Resume to every hook. One that fails is logged and doesn't stop the others."""
    settings = read_settings()
    if not settings:
        return
    for fn in list(_resume_hooks):
        try:
            fn(settings)
        except Exception as e:
            log.warning(f"Applying the new settings after the pause failed ({getattr(fn, '__name__', fn)}): {e}")


def gate(release):
    """Called for every event leaving the bot: presses wait while paused, releases go straight through."""
    if is_paused() and not release:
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
