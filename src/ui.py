"""The Control Panel: the program the player starts. It owns the window, the settings, the hotkeys and the bot process.

START runs a bot in a process of its own (multiprocessing, "spawn"): testmain.main (event bot), scrapbot.scrap_main
(Scrap Bot) or testmain.emote_scan_main (learn the emote wheel). Only one runs at a time, and stopping it is a kill, so
the bot never has to cooperate. The two sides talk through:

    live_queue               bot -> panel: current action, boost, friends ... (live_status.py lists the messages)
    pause_control            panel -> bot: the pause flag, and changed settings on Resume
    state-folder files       scrap_status.json (bot -> panel), emote_scan_request.json (panel -> bot)
    the process exit code    how a Scrap Bot or an emote scan ended

Threads: everything here runs on Tk's thread. The hotkey listener and worker threads hand their work over with
root.after / after_idle.

setup_main_app_window builds the whole window, and builds it again when the display colour changes. Each build gets a
number (_ui_gen); repeating jobs started by an older build see that they're outdated and stop.
"""
import tkinter as tk
from tkinter import filedialog

import theme as T
import live_status
import multiprocessing
import json
import logging
import logging.handlers
import time
import threading
import os
import game_ini
import log_once
import paths

# Try importing pynput, handle if missing
try:
    from pynput import keyboard as pynput_keyboard
except Exception as _e:        # missing, or (Linux) no X display / python-xlib for it
    print(f"Warning: global hotkeys (F4-F8) won't work: pynput couldn't load ({_e}).")
    pynput_keyboard = None

# --- Import your bot logic ---
# If the bot can't be loaded, keep the error and show it when Start Bot is pressed (it used to be swallowed and a
# do-nothing "mock bot" ran instead).
# Traceback of a failed bot import, or None.
BOT_IMPORT_ERROR = None
try:
    from testmain import main, emote_scan_main
    from scrapbot import scrap_main, read_status as read_scrap_status
except Exception:
    import traceback
    BOT_IMPORT_ERROR = traceback.format_exc()
    print("ERROR: the bot (testmain.py / scrapbot.py) could not be loaded:\n" + BOT_IMPORT_ERROR)
    main = scrap_main = emote_scan_main = None
    read_scrap_status = lambda: {}

from priority_pane import EventPriorityPane
from operations_pane import OperationsPane
from friends_pane import FriendsPane
from emote_pane import EmotesSection              # which emote when (learned off the player's own wheel)
from stats_pane import StatsPane
from scrap_pane import ScrapPane
from config_pane import ConfigVars, ConfigurationPane
import resolution as res_mod
from version import VERSION
import pause_control                              # F7 / Pause bot: the bot sends and reads nothing while paused
import autodetect                                 # finds Fallout76.exe / Prefs.ini / Tesseract on a first run
import custom_ini                                 # the game's Custom.ini: Prep / Restore
import unimap_install                             # UniMap: needed for "Walk to a scrap bench"
import console_art                                # "Happy Event Running!" in the launcher's console
from settings import (DISPLAY_FIELDS, drop_legacy_config, get_cached_data, load_config, reset_ini, save_cached_data,
                      save_config_value, save_scrap_sort, scrap_db_url)
from panel_widgets import (ActionPane, CommandBar, CreateToolTip, HeaderBand, HintsPanel, StatusLabel, TabPicture,
                           TabStrip, live_state)
from window_place import (WINDOW_KEY, _parse_geometry, is_maximised, keep_window_fitting, place_window)


# --- Global variables ---
# The running bot's multiprocessing.Process. It stays set after a Scrap Bot or emote scan ends by itself, until
# check_bot_status has dealt with the result.
bot_process = None
# The footer's status line. Replaced at every rebuild of the window.
status_label_main = None 
# The Tk root window.
root_tk_instance = None 
# pynput's hotkey thread, or None.
keyboard_listener = None 
player_resolution_var = None   # dropdown value, read by the F6 hotkey
bot_mode = None                # "event" or "scrap": what bot_process is running
start_event_bot_cb = None      # Start Bot's action, so a finished Scrap Bot can start the event bot
start_scrap_bot_cb = None      # Start Scrap Bot's action (F4 switches between the two)
live_settings_cb = None        # () -> the Control Panel's settings now: handed to the bot on Resume
# The Scrap Bot box, for showing results from outside setup_main_app_window.
scrap_pane_ref = None
live_queue = None              # multiprocessing.Queue of the running bot: current action + boost state (new per run)
_ui_gen = 0                    # bumped on every (re)build of the window: loops of an older build stop
auto_scrap_running = False     # the event bot is running its Auto Scrap Bot right now (from the live queue)


def new_live_queue():
    """A fresh queue for each bot process: one killed by F5 mid-write can leave its queue broken."""
    global live_queue
    try:
        live_queue = multiprocessing.Queue(maxsize=500)
    except Exception as e:
        print(f"Live status queue unavailable: {e}")
        live_queue = None
    return live_queue

# --- Helper Functions ---


def parse_ini_file(ini_path):
    """The [Display] settings of Fallout76Prefs.ini as {"height", "width", "loc_x", "loc_y", "fullscreen",
    "borderless"}, or None (after telling the player why) if the file or a setting is missing or unreadable."""
    if not os.path.exists(ini_path):
        print(f"Error: INI file not found at '{ini_path}'")
        messagebox.showerror("INI File Error", f"The specified INI file could not be found:\n{ini_path}")
        return None
    try:
        values = game_ini.get_values(ini_path, "Display", game_ini.DISPLAY_KEYS)
    except OSError as e:
        print(f"Error reading INI file: {e}")
        messagebox.showerror("INI File Error", f"Could not read '{ini_path}'.\nDetails: {e}")
        return None
    missing = [k for k in game_ini.DISPLAY_KEYS if k not in values]
    if missing:
        print(f"Error parsing INI file: [Display] has no {', '.join(missing)}")
        messagebox.showerror("INI Parse Error", f"Could not find a required setting in '{ini_path}'.\n"
                                                f"Details: [Display] has no {', '.join(missing)}")
        return None
    try:
        return {field: int(values[key]) for field, key in zip(DISPLAY_FIELDS, game_ini.DISPLAY_KEYS)}
    except ValueError as e:
        print(f"Error converting INI value: {e}")
        messagebox.showerror("INI Value Error", f"A setting in '{ini_path}' has an invalid value.\nDetails: {e}")
        return None


def cleanup():
    """Cleans up resources on application exit."""
    reset_ini()
    terminate_bot_process()
    stop_global_f5_listener()

# --- App Lifecycle ---

def terminate_bot_process():
    """Kill the running bot, if any, and clear the pause. True if one was running.

    Safe at any moment: the bot keeps nothing that a kill can damage (its files are written atomically).
    """
    global bot_process, bot_mode
    bot_mode = None   # a stopped Scrap Bot (F5 / Exit / Start Bot) must never start the event bot
    pause_control.reset()
    if bot_process and bot_process.is_alive():
        bot_process.terminate()
        bot_process.join(timeout=1)
        if bot_process.is_alive():
            bot_process.kill()
        bot_process = None
        return True
    return False


def on_app_closing():
    """Exit button or window close: remember the window's place, stop everything, end the program."""
    print("Closing app...")
    save_window_place(root_tk_instance)
    stop_global_f5_listener()
    terminate_bot_process()
    if root_tk_instance:
        root_tk_instance.destroy()

def check_bot_status(gen=None):
    """Every 2 s: keep the footer's "is running" line right, and deal with a bot that ended by itself.

    `gen` is the window build that started the loop; the loop stops when a newer one exists.
    """
    global bot_mode
    if gen is not None and gen != _ui_gen: return   # an older build of the window
    if not root_tk_instance or not root_tk_instance.winfo_exists(): return
    if not status_label_main or not status_label_main.winfo_exists():
        root_tk_instance.after(2000, lambda: check_bot_status(gen))
        return

    is_running = bot_process and bot_process.is_alive()
    current_status_text = status_label_main.cget("text")

    if not is_running and bot_mode == "scrap" and bot_process is not None:
        _scrap_bot_finished()
    elif not is_running and bot_mode == "emotes" and bot_process is not None:
        code = bot_process.exitcode
        status_label_main.config(text="Status: Emote wheel learned (Friends tab)." if code == 0 else
                                 "Status: Emote wheel scan didn't finish (game open, in the game world?). See the log.")
        bot_mode = None
    elif is_running:
        pid = bot_process.pid
        label = {"scrap": "Scrap Bot", "emotes": "Emote wheel scan"}.get(bot_mode, "Bot")
        running_message = f"Status: {label} is running (PID: {pid})"
        if current_status_text != running_message:
            status_label_main.config(text=running_message)
    else:
        if "running" in current_status_text.lower():
            status_label_main.config(text="Status: Bot is not running.")

    root_tk_instance.after(2000, lambda: check_bot_status(gen))

def _scrap_bot_finished():
    """The Scrap Bot process ended on its own.

    Exit code 0 = nothing left to scrap, 3 = no bench could be reached: the event bot starts. Anything else is shown to
    the player and nothing starts.
    """
    global bot_mode, bot_process
    code = bot_process.exitcode
    st = read_scrap_status() or {}
    msg = st.get("message", "")
    bot_mode = None
    bot_process = None
    if code == 0:
        status_label_main.config(text=f"Status: Scrap Bot finished ({st.get('scrapped', 0)} scrapped). "
                                      "Starting the event bot...")
        if scrap_pane_ref:
            scrap_pane_ref.show(f"Finished: {st.get('scrapped', 0)} scrapped, {st.get('skipped', 0)} skips. "
                                "Event bot started.")
        if start_event_bot_cb:
            root_tk_instance.after(1500, start_event_bot_cb)
    elif code == 3:   # WalkToScrapBench couldn't reach a bench: run events instead
        status_label_main.config(text=f"Status: {msg or 'No scrap bench reached.'} Starting the event bot...")
        if scrap_pane_ref:
            scrap_pane_ref.show(f"{msg or 'No scrap bench reached.'} Event bot started.")
        if start_event_bot_cb:
            root_tk_instance.after(1500, start_event_bot_cb)
    else:
        why = msg or f"exit code {code}"
        status_label_main.config(text=f"Status: Scrap Bot stopped: {why}")
        if scrap_pane_ref:
            scrap_pane_ref.show(f"Stopped: {why}")
        messagebox.showwarning("Scrap Bot stopped", f"The Scrap Bot stopped and the event bot was NOT started.\n\n"
                                                    f"{why}\n\nDetails are in fo76bot.log.")


# --- Global Hotkey Logic ---
def focus_control_terminal():
    """
    Pause / Stop: take the focus off the game and put it on this window, so the keys you press next go here and not
    into Fallout 76. Asks the X11 window manager (XWayland too) to activate the Control Terminal.
    """
    if root_tk_instance is None:
        return False
    try:
        root_tk_instance.deiconify()
        root_tk_instance.lift()
    except Exception:
        pass
    try:
        import x11
        x11.activate(int(root_tk_instance.wm_frame(), 16))
        root_tk_instance.focus_force()
        return True
    except Exception as e:
        print(f"Could not bring the Control Terminal to the front: {e}")
        return False


def _switch_bot_action():
    """F4: event bot <-> Scrap Bot. The running one is stopped and the other started (no questions asked).
    Nothing running: the event bot starts. An Auto Scrap run inside the event bot counts as the event bot."""
    running = bool(bot_process and bot_process.is_alive())
    to_scrap = running and bot_mode != "scrap"
    target = start_scrap_bot_cb if to_scrap else start_event_bot_cb
    if target is None:
        return
    if status_label_main:
        status_label_main.config(text=f"Status: F4: switching to the {'Scrap Bot' if to_scrap else 'event bot'}...")
    if running:
        terminate_bot_process()
    pause_control.reset()
    # a beat for the old process to let go of the keys / window before the new one starts
    root_tk_instance.after(800, (lambda: target(confirm=False)) if to_scrap else target)


def _kill_bot_on_f5_action():
    """F5 / Stop: end the bot and bring this window to the front."""
    msg = ""
    if bot_process and bot_process.is_alive():
        terminate_bot_process()
        msg = "Status: Bot process terminated by F5."
        focus_control_terminal()      # off the game: the next keys go here
    else:
        msg = "Status: No bot running to stop."
    
    if status_label_main:
        status_label_main.config(text=msg)

def _toggle_pause_action():
    """Pause / Resume (button and F7). Paused: the bot sends no key or mouse press and reads no screen until resumed."""
    if not (bot_process and bot_process.is_alive()):
        pause_control.reset()
        msg = "Status: No bot running to pause."
    elif not pause_control.is_paused():
        if not pause_control.set_paused(True):
            if status_label_main:
                status_label_main.config(text="Status: Couldn't pause the bot (see panel.log). F5 stops it.")
            return
        msg = "Status: Bot PAUSED (settings unlocked). Press F7 or Resume to carry on."
        focus_control_terminal()      # off the game: the next keys go here
        # The bot may have been putting the game in front at that very moment (it only stops at its next step):
        # once more a moment later, after it has seen the pause.
        if root_tk_instance:
            root_tk_instance.after(700, lambda: pause_control.is_paused() and focus_control_terminal())
    else:
        # Resume: whatever was changed while paused goes to the bot first, then it carries on
        if live_settings_cb:
            try:
                pause_control.write_settings(live_settings_cb())
            except Exception as e:
                print(f"Could not collect the settings for the bot: {e}")
        pause_control.set_paused(False)
        msg = "Status: Bot resumed (with the current settings)."
    if status_label_main:
        status_label_main.config(text=msg)


# "busy" while a resize runs, so a second F6 can't start another.
_res_job = {"busy": False}


def _toggle_resolution_action():
    """Bot Resolution <-> Player Resolution on the running game. Works any time, bot running or not.
    The game is resized on its own thread: asking a busy game to resize can take seconds, and the Control Panel
    must not freeze meanwhile."""
    if _res_job["busy"] or not root_tk_instance:
        return
    _res_job["busy"] = True
    res = player_resolution_var.get() if player_resolution_var else None
    box = {}
    if status_label_main:
        status_label_main.config(text="Status: Switching the game window ...")

    def work():
        """Worker thread: resize, and leave the (ok, message) in `box`."""
        try:
            box["r"] = res_mod.toggle(res)
        except Exception as e:
            box["r"] = (False, f"Couldn't resize the game window: {e}")

    threading.Thread(target=work, daemon=True).start()

    def finish():
        """Tk thread: wait for the worker, then show what it said."""
        if "r" not in box:
            root_tk_instance.after(60, finish)
            return
        _res_job["busy"] = False
        if status_label_main:
            try:
                status_label_main.config(text=f"Status: {box['r'][1]}")
            except tk.TclError:
                pass
    root_tk_instance.after(60, finish)

def on_global_f6_press():
    """Hotkey thread: switch the resolution on Tk's thread."""
    if root_tk_instance:
        root_tk_instance.after_idle(_toggle_resolution_action)

def on_global_f4_press():
    """Hotkey thread: switch bots on Tk's thread."""
    if root_tk_instance:
        root_tk_instance.after_idle(_switch_bot_action)

def on_global_f7_press():
    """Hotkey thread: pause or resume on Tk's thread."""
    if root_tk_instance:
        root_tk_instance.after_idle(_toggle_pause_action)

def prepare_custom_ini(prefs, exe):
    """Start (event bot or Scrap Bot): the game's Fallout76Custom.ini becomes the bot's own (UniMap; the player's is
    kept as a backup first). The game reads it when it launches. A problem is shown, but never stops the start."""
    try:
        custom_ini.prep(prefs, exe)
    except (custom_ini.Refused, OSError) as e:
        logging.getLogger("Brahmin.panel").warning(f"Couldn't set the game's Custom.ini for the bot: {e}")
        if status_label_main:
            status_label_main.config(text=f"Status: Couldn't set Fallout76Custom.ini ({e}). Starting anyway.")


def _save_screen_action():
    """F8: keep the game's screen and what the bot reads on it (capture.py), for a test of a misread."""
    import capture

    def show(text):
        """Put a line in the footer."""
        if status_label_main and status_label_main.winfo_exists():
            status_label_main.config(text=text)

    def work():
        """Worker thread: save the screen (the readings take seconds) and report."""
        try:
            png, readings, problem = capture.save()
        except Exception as e:
            logging.getLogger("Brahmin.panel").warning("Saving the screen failed", exc_info=True)
            text = f"Status: Couldn't save the screen: {e}"
        else:
            if png is None:
                text = f"Status: Screen not saved. {problem}"
            else:
                text = (f"Status: Screen saved for tests: {png}" + (f" ({problem})" if problem else
                        " (tools/add_capture.py turns it into a test)"))
        if root_tk_instance:
            root_tk_instance.after(0, show, text)

    show("Status: Saving the screen ...")
    threading.Thread(target=work, daemon=True).start()


def on_global_f8_press():
    """Hotkey thread: save the screen on Tk's thread."""
    if root_tk_instance:
        root_tk_instance.after_idle(_save_screen_action)

def on_global_f5_press():
    """Hotkey thread: stop the bot on Tk's thread."""
    if root_tk_instance:
        root_tk_instance.after_idle(_kill_bot_on_f5_action)

def start_global_f5_listener():
    """Start listening for every hotkey (F4-F8), not just F5. Does nothing when pynput is missing or it is already on."""
    global keyboard_listener
    if not pynput_keyboard: return

    K = pynput_keyboard.Key
    alts = {getattr(K, n) for n in ("alt", "alt_l", "alt_r", "alt_gr") if hasattr(K, n)}
    held = set()

    def on_release(key):
        """Forget an Alt key that was let go."""
        held.discard(key)

    def on_press(key):
        """Run the key's action. Must not raise: that would end pynput's thread and every hotkey with it."""
        try:
            if key in alts:
                held.add(key)
                return
            if key == pynput_keyboard.Key.f5:
                on_global_f5_press()
            elif key == pynput_keyboard.Key.f6:
                on_global_f6_press()
            elif key == pynput_keyboard.Key.f7:
                on_global_f7_press()
            elif key == pynput_keyboard.Key.f8:
                on_global_f8_press()
            elif key == pynput_keyboard.Key.f4 and not held:   # Alt+F4 closes a window: never a bot switch
                on_global_f4_press()
        except Exception:
            log_once.note(logging.getLogger("Brahmin.panel"), "hotkey", "A hotkey's action failed", exc_info=True)

    if keyboard_listener is None:
        try:
            keyboard_listener = pynput_keyboard.Listener(on_press=on_press, on_release=on_release)
            keyboard_listener.start()
        except Exception as e:     # Linux without the X RECORD extension, etc.: the buttons still work
            print(f"Warning: global hotkeys (F4-F8) won't work here: {e}")
            keyboard_listener = None

def stop_global_f5_listener():
    """Stop listening for the hotkeys."""
    global keyboard_listener
    if keyboard_listener:
        keyboard_listener.stop()
        keyboard_listener = None



# --- Current Action box ---


class _ThemedMessages:
    """Same calls as tkinter.messagebox, drawn as the game's message box (theme.ask)."""

    @staticmethod
    def showerror(title, message, **kw):
        """An error box with OK."""
        T.error(root_tk_instance, title, message)

    @staticmethod
    def showwarning(title, message, **kw):
        """A warning box with OK."""
        T.warn(root_tk_instance, title, message)

    @staticmethod
    def showinfo(title, message, **kw):
        """An information box with OK."""
        T.info(root_tk_instance, title, message)

    @staticmethod
    def askyesno(title, message, **kw):
        """A Yes / No question; True for Yes."""
        return T.yesno(root_tk_instance, title, message)


# Named after tkinter's module, so the calls read the same.
messagebox = _ThemedMessages()


# --- Where the Control Terminal opens: last place it was, big enough for every tab ---


def save_window_place(root=None):
    """Remember where the window is (and its size), so it opens there next time. Skipped while minimised."""
    root = root or root_tk_instance
    try:
        if not root or not root.winfo_exists():
            return
        if root.state() != "normal":
            return
        zoomed = is_maximised(root)
        old = load_config().get(WINDOW_KEY)
        place = dict(old) if isinstance(old, dict) else {}
        place["zoomed"] = zoomed
        g = _parse_geometry(root.geometry()) if not zoomed else None       # keep the un-maximised size
        if g:
            place.update(w=g[0], h=g[1], x=g[2], y=g[3])
        if place != old:
            save_config_value(WINDOW_KEY, place)
    except Exception as e:
        print(f"Could not save the window position: {e}")


def _watch_window_moves(root):
    """Save the window's place a moment after it stops moving / resizing (once per window, not per rebuild)."""
    if getattr(root, "_brahmin_watching", False):
        return
    root._brahmin_watching = True
    T.watch_resize(root)
    pending = {"id": None}

    def later():
        """The window has been still for a moment: save its place."""
        pending["id"] = None
        save_window_place(root)

    def moved(e):
        """The window moved or changed size: start the wait again."""
        if e.widget is not root:
            return
        if pending["id"]:
            root.after_cancel(pending["id"])
        pending["id"] = root.after(700, later)
    root.bind("<Configure>", moved, add="+")


def event_stats_import():
    """Background, once per start: earlier sessions kept by other installs (older versions unpacked
    elsewhere, this folder from before v1.14) go into the per-user archive the Session Stats box reads."""
    try:
        import event_stats
        n = event_stats.import_installs()
        if n:
            print(f"Session Stats: {n} earlier session(s) read from other installs on this PC.")
    except Exception as e:
        print(f"Session Stats: couldn't read other installs: {e}")


# --- UI Setup ---

def clear_window():
    """Destroy everything in the window, ready for a rebuild."""
    if root_tk_instance:
        for widget in root_tk_instance.winfo_children():
            widget.destroy()


def setup_main_app_window(root_window, start_tab=0):
    """Build the whole Control Panel in `root_window` and start its repeating jobs.

    Called once at start, and again (after clear_window) when the display colour changes; `start_tab` is the tab to open.
    The nested functions share the widgets and Tk variables as closures. The few the rest of the module needs
    (start_event_bot_cb, start_scrap_bot_cb, live_settings_cb, status_label_main ...) are published as globals.
    """
    global status_label_main, root_tk_instance, player_resolution_var, start_event_bot_cb, \
        start_scrap_bot_cb, live_settings_cb
    global scrap_pane_ref
    global _ui_gen
    root_tk_instance = root_window
    _ui_gen += 1
    gen = _ui_gen

    colour = load_config().get("display_color") or {}
    if (T.current["preset"], T.current["accent"]) != (colour.get("preset", T.DEFAULT_PRESET), colour.get("accent")):
        T.set_palette(colour.get("preset"), colour.get("accent"))
    T.init(root_window)
    T.restyle(root_window)
    root_window.title(f"B for Brahmin Bot Control Terminal v{VERSION}")
    first_build = not getattr(root_window, "_brahmin_placed", False)
    window_need = {"size": (0, 0)}

    # --- Load cache for FilePaths ---
    cached_fp1, cached_fp2, cached_fp3, cached_ini, cached_fp1_sec, cached_use_sec, cached_fp3_sec = get_cached_data()
    
    # Defaults
    fp1_val = cached_fp1 or ""
    fp2_val = cached_fp2 or ""
    fp3_val = cached_fp3 or ""
    # First run (or a path that moved): find the game, its Prefs.ini and Tesseract by themselves, so a new user
    # only has to press Start. A path that exists is always kept.
    fp1_val = autodetect.pick(fp1_val, autodetect.fallout_exe)
    fp2_val = autodetect.pick(fp2_val, autodetect.tesseract)
    fp3_val = autodetect.pick(fp3_val, lambda: autodetect.prefs_ini(fp1_val))
    fp1_sec_val = cached_fp1_sec if cached_fp1_sec else ""
    fp3_sec_val = cached_fp3_sec if cached_fp3_sec else ""

    filepath1_var = tk.StringVar(value=fp1_val)
    filepath2_var = tk.StringVar(value=fp2_val)
    filepath3_var = tk.StringVar(value=fp3_val)
    filepath1_sec_var = tk.StringVar(value=fp1_sec_val)
    use_secondary_var = tk.BooleanVar(value=cached_use_sec)
    filepath3_sec_var = tk.StringVar(value=fp3_sec_val)
    show_secondary_var = tk.BooleanVar(value=False) 

    # Player Resolution: saved choice, else the size the game used before the bot (cached ini), else the monitor
    saved_res = res_mod.parse_res(load_config().get("player_resolution", ""))
    if not saved_res and cached_ini and len(cached_ini) >= 2:
        try:
            saved_res = (int(cached_ini[1]), int(cached_ini[0]))   # cached_ini is [height, width, ...]
        except (TypeError, ValueError):
            saved_res = None
        if saved_res == res_mod.BOT_RESOLUTION:
            saved_res = None
    res_options = res_mod.player_resolution_options(extra=saved_res)
    initial_res = res_mod.option_for(saved_res) if saved_res else res_options[-1]
    if initial_res not in res_options:
        initial_res = res_options[-1]
    player_resolution_var = tk.StringVar(value=initial_res)

    def install_in_use():
        """(game exe, Fallout76Prefs.ini) of the install the bot plays: the second one while it is ticked and shown."""
        if use_secondary_var.get() and show_secondary_var.get():
            return filepath1_sec_var.get(), filepath3_sec_var.get()
        return filepath1_var.get(), filepath3_var.get()

    def start_bot_action():
        """Start event bot: check the paths, save the settings, put the game at Bot Resolution and start the process.

        A bot that is running is stopped first. Anything missing is shown to the player and nothing starts.
        """
        global bot_process, bot_mode
        if main is None:
            last = BOT_IMPORT_ERROR.strip().splitlines()[-1] if BOT_IMPORT_ERROR else "unknown error"
            if status_label_main: status_label_main.config(text=f"Status: Bot could not load: {last}")
            messagebox.showerror("Bot could not load",
                                 f"testmain.py could not be loaded, so the bot can't start:\n\n{BOT_IMPORT_ERROR}")
            return
        fp1 = filepath1_var.get()
        fp2 = filepath2_var.get()
        fp3 = filepath3_var.get()
        fp1_sec = filepath1_sec_var.get()
        use_sec = use_secondary_var.get()
        fp3_sec = filepath3_sec_var.get()

        game_path_to_use, ini_path_to_use = install_in_use()

        if not game_path_to_use or not fp2 or not ini_path_to_use:
            messagebox.showwarning("Missing Info", "Please provide all required filepaths.")
            return

        if not os.path.exists(game_path_to_use):
            messagebox.showerror("File Not Found", f"Game executable not found:\n{game_path_to_use}")
            return
            
        if not os.path.exists(fp2):
            messagebox.showerror("File Not Found", f"Tesseract executable not found:\n{fp2}")
            return
            
        ini_settings = parse_ini_file(ini_path_to_use)
        
        # Fallback to cache if INI parsing fails
        if ini_settings is None:
            _, _, _, cached_ini, _, _, _ = get_cached_data()
            if cached_ini and len(cached_ini) >= 6:
                print("Warning: Failed to parse INI. Using cached settings from config.json.")
                # cached_ini is a list: [height, width, loc_x, loc_y, fullscreen, borderless]
                ini_settings = {
                    'height': cached_ini[0],
                    'width': cached_ini[1],
                    'loc_x': cached_ini[2],
                    'loc_y': cached_ini[3],
                    'fullscreen': cached_ini[4],
                    'borderless': cached_ini[5]
                }
            else:
                if status_label_main: status_label_main.config(text="Status: Error - Failed to read INI file and no cache available.")
                messagebox.showwarning(
                    "Fallout 76 settings file not found",
                    "The bot couldn't find Fallout76Prefs.ini (the game's own settings file).\n\n"
                    "Start Fallout 76 once and get to the main menu (that creates the file), close it, then press "
                    "Start again.\n\nIf it's somewhere unusual, pick it on the Configuration tab.")
                return

        if status_label_main: status_label_main.config(text="Status: Starting...")

        if bot_process and bot_process.is_alive():
            terminate_bot_process()

        # Update cache 
        _, _, _, cached_ini, _, _, _ = get_cached_data()
        
        settings_to_save = ini_settings
        # If the new settings are 1280x800, and we have valid cached settings, preserve the cached settings
        if ini_settings.get('width') == 1280 and ini_settings.get('height') == 800:
            # Check if cached_ini has valid data (it's a list of strings: [height, width, ...])
            if cached_ini and len(cached_ini) >= 2 and cached_ini[0] and cached_ini[1]:
                 settings_to_save = cached_ini

        save_cached_data(fp1, fp2, fp3, settings_to_save, fp1_sec, use_sec, fp3_sec)

        # Put the game at Bot Resolution WITHOUT restarting it (a restart loses the player's queue spot):
        # the ini gets the bot values for any future launch, and an open game window is resized live.
        bot_ini = list(res_mod.BOT_INI_SETTINGS)
        res_mod.write_ini_display(ini_path_to_use, bot_ini)
        if res_mod.find_game_window():
            ok, msg = res_mod.switch_to_bot()
            if not ok and not messagebox.askyesno(
                    "Game not at Bot Resolution",
                    f"{msg}\n\nThe bot needs {res_mod.format_res(*res_mod.BOT_RESOLUTION)} to read the screen. "
                    "Start the bot anyway?"):
                if status_label_main: status_label_main.config(text=f"Status: {msg}")
                return
        bot_h, bot_w, bot_x, bot_y, bot_fs, bot_bl = bot_ini
        prepare_custom_ini(ini_path_to_use, game_path_to_use)     # the start is going ahead now

        try:
            # The bot values are passed because the game is already set up above; main() closes and relaunches
            # the game whenever these differ from the bot resolution.
            bot_process = multiprocessing.Process(
                target=main,
                args=(fp2, ini_path_to_use, bot_h, bot_w, bot_x, bot_y, bot_fs, bot_bl),
                kwargs={"friends": friends_pane.get_friends(),   # starred / hearted friends from the Friends box
                        # Auto Scrap Bot (starred friend away) uses the Scrap Bot box's settings
                        "scrap": {"tabs": scrap_pane.get_tabs(), "db_url": scrap_db_url(),
                                  "skip_mods": scrap_pane.get_mods(), "sort": scrap_pane.get_sort(),
                                  "weight_limit": scrap_pane.get_weight_limit(),
                                  "lock_in": scrap_pane.get_lock_in()},
                        "live": new_live_queue(),
                        "emotes": emote_section.get_settings()}
            )
            live_state["rabbit"] = None          # the new run posts its own
            pause_control.reset()                # a new run never starts paused
            bot_process.start()
            bot_mode = "event"
            console_art.happy_event_running()
            if status_label_main: status_label_main.config(text=f"Status: Bot running (PID: {bot_process.pid}) using {os.path.basename(game_path_to_use)}")
        except Exception as e:
            status_label_main.config(text=f"Status: Error {e}")

    start_event_bot_cb = start_bot_action

    def start_scrap_action(confirm=True):
        """Scrap Bot: only ever started from here. When it finishes with nothing left to scrap, it starts Start Bot.
        confirm=False (F4 switch): a running bot is stopped without asking."""
        global bot_process, bot_mode
        if scrap_main is None:
            last = BOT_IMPORT_ERROR.strip().splitlines()[-1] if BOT_IMPORT_ERROR else "unknown error"
            messagebox.showerror("Scrap Bot could not load", f"The bot could not be loaded:\n\n{BOT_IMPORT_ERROR}")
            if status_label_main: status_label_main.config(text=f"Status: Bot could not load: {last}")
            return
        fp2 = filepath2_var.get()
        if not fp2 or not os.path.exists(fp2):
            messagebox.showerror("File Not Found", f"Tesseract executable not found:\n{fp2}")
            return
        tabs = scrap_pane.get_tabs()
        if not tabs:
            messagebox.showwarning("Scrap Bot", "Tick at least one tab to scrap (Armor / Weapons / Apparel).")
            return
        if bot_process and bot_process.is_alive():
            what = "Scrap Bot" if bot_mode == "scrap" else "event bot"
            if confirm and not messagebox.askyesno("Bot is running", f"The {what} is running. Stop it and start the Scrap Bot?\n\n"
                                       "Not at a workbench? It walks to the Whitespring Mall one."):
                return
            terminate_bot_process()
        if not res_mod.find_game_window():
            messagebox.showerror("Scrap Bot", "The Fallout 76 window was not found. Start the game, walk to a "
                                              "workbench and open the scrap menu (R) first.")
            return
        ok, msg = res_mod.switch_to_bot()
        if not ok and not messagebox.askyesno(
                "Game not at Bot Resolution",
                f"{msg}\n\nThe Scrap Bot needs {res_mod.format_res(*res_mod.BOT_RESOLUTION)} to read the scrap menu. "
                "Start it anyway?"):
            if status_label_main: status_label_main.config(text=f"Status: {msg}")
            return
        exe, prefs = install_in_use()
        prepare_custom_ini(prefs, exe)                                 # the start is going ahead now
        # "Walk to a scrap bench" needs UniMap. Not at a bench and not installed yet? One last silent try (it may
        # already be sitting in Downloads) while the bot starts; it doesn't hold up Start, and walk_to_bench falls
        # back to the event bot by itself if UniMap still isn't there.
        if not unimap_install.status(exe, prefs).ok:
            threading.Thread(target=lambda: unimap_install.ensure(exe, prefs, log=print), daemon=True).start()
        db_url = scrap_db_url()
        try:
            os.remove(paths.state("scrap_status.json"))   # no stale result from a past run
        except OSError:
            pass
        try:
            bot_process = multiprocessing.Process(target=scrap_main, args=(fp2,),
                                                  kwargs={"tabs": tabs, "db_url": db_url,
                                                          "skip_mods": scrap_pane.get_mods(),
                                                          "sort": scrap_pane.get_sort(),
                                                          "weight_limit": scrap_pane.get_weight_limit(),
                                                          "lock_in": scrap_pane.get_lock_in(),
                                                          "friends": friends_pane.get_friends(),
                                                          "live": new_live_queue()})
            pause_control.reset()                # a new run never starts paused
            bot_process.start()
            bot_mode = "scrap"
            console_art.happy_event_running("SCRAP BOT RUNNING!")
            scrap_pane.show("Starting...")
            if status_label_main:
                status_label_main.config(text=f"Status: Scrap Bot running (PID: {bot_process.pid}): "
                                              f"{', '.join(t.capitalize() for t in tabs)}")
        except Exception as e:
            bot_mode = None
            status_label_main.config(text=f"Status: Error {e}")

    def scan_emotes_action():
        """Friends tab > Scan emote wheel. Bot running: it scans at its next quiet moment. Not running: a short scan
        process of its own (the game must be open, in the normal game view). Returns a status line."""
        global bot_process, bot_mode
        if bot_process and bot_process.is_alive() and pause_control.is_paused():
            return "Scan emote wheel is off while the bot is paused: Resume first."
        if bot_process and bot_process.is_alive():
            try:
                paths.write_atomic(paths.state("emote_scan_request.json"), json.dumps({"asked": time.time()}))
            except OSError as e:
                return f"Couldn't ask the bot: {e}"
            return "Asked the bot: it learns the wheel at its next quiet moment (watch the log)."
        if emote_scan_main is None:
            return "The bot could not be loaded, so it can't scan."
        if not res_mod.find_game_window():
            return "Start Fallout 76 first (and stand in the game world, no menu open)."
        fp2 = filepath2_var.get()
        try:
            bot_process = multiprocessing.Process(target=emote_scan_main, args=(fp2,),
                                                  kwargs={"live": new_live_queue()})
            pause_control.reset()                # a new run never starts paused
            bot_process.start()
            bot_mode = "emotes"
        except Exception as e:
            return f"Couldn't start the scan: {e}"
        return "Learning your emote wheel: hands off the game for half a minute or so."

    def browse(var, filetypes=(("Exe", "*.exe"),("All", "*.*"))):
        """Ask for a file and put its path in `var`; cancelling leaves it."""
        f = filedialog.askopenfilename(filetypes=filetypes)
        if f: var.set(f)

    def apply_display_colour(preset, accent=None):
        """Save a display colour and rebuild the window in it, back on the Configuration tab."""
        save_config_value("display_color", {"preset": preset, "accent": accent})
        T.set_palette(preset, accent)

        def rebuild():
            """Rebuild once the click that asked for it is over: the rebuild destroys the widget that was clicked."""
            old = getattr(root_window, "_brahmin_scroller", None)
            where = old.scroll_state() if old is not None else None   # a new colour must not throw the view to the top
            clear_window()
            setup_main_app_window(root_window, start_tab=3)
            new = getattr(root_window, "_brahmin_scroller", None)
            if where and new is not None and new is not old:
                new.restore_scroll(where)
        root_window.after(10, rebuild)

    running_now = lambda: bot_process is not None and bot_process.is_alive()
    # settings are locked while a bot runs, but NOT while it is paused (F7): changes are handed over on Resume
    locked_now = lambda: running_now() and not pause_control.is_paused()

    # --- Layout ---
    # Header band (product), command bar, Current action, then the tabbed panels (left) beside Session Stats.
    header = HeaderBand(root_window)
    header.pack(side=tk.TOP, fill=tk.X)

    # Everything between the header and the footer scrolls when the window is smaller than it (small screens,
    # laptops): the header and the hint bar stay put. A big enough window looks exactly as before.
    scroller = T.ScrollFrame(root_window, bg=T.P["bg"])
    scroller.pack(fill=tk.BOTH, expand=True)
    root_window._brahmin_scroller = scroller
    content = tk.Frame(scroller.inner, bg=T.P["bg"], padx=16, pady=12)
    content.pack(fill=tk.BOTH, expand=True)

    start_scrap_bot_cb = start_scrap_action
    commands = CommandBar(content, on_start=start_bot_action, on_scrap=start_scrap_action,
                          on_resolution=_toggle_resolution_action, on_pause=_toggle_pause_action,
                          on_stop=_kill_bot_on_f5_action)
    commands.pack(pady=(0, 12), fill=tk.X)
    b_stop, b_pause, rabbit = commands.stop, commands.pause, commands.rabbit

    hints_panel = HintsPanel(root_window, header.hints_btn)
    header.hints_btn.config(command=hints_panel.toggle)
    CreateToolTip(header.hints_btn, "Show or hide the field manual beside this window.")

    # Current Action: what the bot is doing right now (summarised log lines, no OCR dumps, no timestamps)
    action_box = ActionPane(content)
    action_box.pack(fill=tk.X, pady=(0, 12))

    columns = tk.Frame(content, bg=T.P["bg"])
    columns.pack(fill=tk.BOTH, expand=True)

    right_col = tk.Frame(columns, bg=T.P["bg"], width=360)
    right_col.pack(side=tk.RIGHT, fill=tk.Y, anchor='n', padx=(12, 0))

    left_col = tk.Frame(columns, bg=T.P["bg"])
    left_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, anchor='n')

    # Tabs, like the game's menus: Events (priority), Friends, Scrap Bot, Configuration
    pages = tk.Frame(left_col, bg=T.P["bg"])
    tab_names = ["Events", "Friends", "Scrap Bot", "Configuration"]
    page_widgets = []

    def pack_page(i):
        """Show page `i` and hide the others."""
        for j, w in enumerate(page_widgets):
            if j == i:
                w.pack(fill=tk.BOTH, expand=True) if w is friends_page else w.pack(fill=tk.X, anchor="n")
            else:
                w.pack_forget()

    tab_pic = None           # the open tab's picture, made below, under the page

    def show_page(i):
        """A tab was opened: show its page and its picture."""
        if tab_pic is not None:
            tab_pic.show(i)
        pack_page(i)

    tabs = TabStrip(left_col, tab_names, show_page)
    tabs.pack(fill=tk.X, pady=(0, 8))
    pages.pack(fill=tk.BOTH, expand=True)

    def shortcut(e, action):
        """Run a single-key shortcut, unless the player is typing or the key went to another window."""
        if T.typing_in(e.widget) or e.widget.winfo_toplevel() is not root_window:
            return
        action()
    root_window.bind_all("<KeyPress-z>", lambda e: shortcut(e, lambda: tabs.step(-1)))   # replaces an older build's
    root_window.bind_all("<KeyPress-c>", lambda e: shortcut(e, lambda: tabs.step(1)))
    root_window.bind_all("<KeyPress-h>", lambda e: shortcut(e, hints_panel.toggle))

    # Event Priority: drag to reorder. Locked (greyed out) while the bot process is alive, so the
    # order can only change while the bot is stopped; the bot reads event_priority.json when it starts.
    events_page = tk.Frame(pages, bg=T.P["bg"])      # the Events tab: Event Priority, then Operations Priority under it
    priority_pane = EventPriorityPane(events_page)
    priority_pane.pack(fill=tk.X)
    operations_pane = OperationsPane(events_page)    # what the bot does first when several things are waiting
    operations_pane.pack(fill=tk.X, pady=(10, 0))
    page_widgets.append(events_page)

    # Friends: starred = join first (the +Homelander role), hearted = join if no starred friend is online.
    # Saved to config.json, handed to the bot when it starts, locked while it runs.
    saved_friends = load_config().get("friends")
    friends_page = tk.Frame(pages, bg=T.P["bg"])   # the Friends tab: the list, then the Emotes box under it
    friends_pane = FriendsPane(friends_page, friends=saved_friends if isinstance(saved_friends, list) else None,
                               on_change=lambda f: save_config_value("friends", f))
    friends_pane.watch(locked_now)
    if live_state["friends"]:
        friends_pane.set_statuses(live_state["friends"])   # survives a rebuild (display colour change)
    friends_pane.pack(fill=tk.BOTH, expand=True)
    saved_emotes = load_config().get("emotes")
    emote_section = EmotesSection(friends_page, settings=saved_emotes if isinstance(saved_emotes, dict) else None,
                                  on_change=lambda v: save_config_value("emotes", v), on_scan=scan_emotes_action)
    emote_section.pack(fill=tk.X, pady=(10, 0))
    emote_section.watch(locked_now, scan_blocked=lambda: running_now() and pause_control.is_paused())
    page_widgets.append(friends_page)

    # Scrap Bot: which tabs, Do Not Scrap list, live progress
    saved_tabs = load_config().get("scrap_tabs")
    saved_mods = load_config().get("scrap_skip_mods")
    scrap_pane = ScrapPane(pages, tabs=saved_tabs if isinstance(saved_tabs, list) else None,
                           on_change=lambda t: save_config_value("scrap_tabs", t),
                           mods=saved_mods if isinstance(saved_mods, list) else None,
                           on_mods_change=lambda m: save_config_value("scrap_skip_mods", m),
                           sort=load_config().get("scrap_sort"),
                           weight_limit=load_config().get("scrap_weight_limit"),
                           on_sort_change=save_scrap_sort,
                           lock_in=bool(load_config().get("scrap_lock_in", False)),
                           on_lock_change=lambda v: save_config_value("scrap_lock_in", bool(v)))
    scrap_pane.watch(lambda: (bot_mode == "scrap" or auto_scrap_running) and running_now(), locked_now)
    scrap_pane_ref = scrap_pane
    page_widgets.append(scrap_pane)

    config_pane = ConfigurationPane(
        pages, root_window,
        ConfigVars(game=filepath1_var, tesseract=filepath2_var, prefs=filepath3_var, alt_game=filepath1_sec_var,
                   alt_prefs=filepath3_sec_var, show_alt=show_secondary_var, use_alt=use_secondary_var,
                   resolution=player_resolution_var, res_options=res_options),
        browse, window_need, on_colour=apply_display_colour)
    page_widgets.append(config_pane)

    import stats_pane as stats_mod
    # The open tab's picture sits at the bottom of the LEFT column, under the page (Scrap Bot, Events, ...), so the
    # right column is all Session Stats, filling down to the bottom of the window.
    tab_pic = TabPicture(left_col)
    tab_pic.pack(side=tk.BOTTOM, anchor="s", pady=(10, 0), before=pages)
    stats_pane = StatsPane(right_col, is_running=running_now,
                           history=load_config().get("stats_history", stats_mod.DEFAULT_HISTORY),
                           on_history=lambda v: save_config_value("stats_history",
                                                                  stats_mod.parse_history_choice(v)))
    stats_pane.pack(fill=tk.BOTH, expand=True, anchor="n")
    if not getattr(root_window, "_brahmin_imported", False):
        root_window._brahmin_imported = True   # once per start: sessions of other installs / versions
        threading.Thread(target=event_stats_import, daemon=True).start()
    priority_pane.watch(locked_now)
    operations_pane.watch(locked_now)
    tab_pic.preload(start_tab)     # cut out / recoloured in the background (a long GIF takes seconds)

    tabs.select(start_tab)

    # --- Footer: the game's hint bar ---
    footer = tk.Frame(root_window, bg=T.P["header"], highlightthickness=0)
    footer.pack(side=tk.BOTTOM, fill=tk.X, before=scroller)
    tk.Frame(footer, bg=T.P["line"], height=1).pack(side=tk.TOP, fill=tk.X)
    bar = tk.Frame(footer, bg=T.P["header"], padx=14, pady=5)
    bar.pack(fill=tk.X)
    status_label_main = StatusLabel(bar, text="Ready.", anchor='w', bg=T.P["header"], fg=T.P["text_dim"],
                                    font=T.FONT["small"])
    status_label_main.pack(side=tk.LEFT, fill=tk.X, expand=True)
    exit_button = T.Button(bar, "Exit", command=on_app_closing, kind="ghost", small=True, height=22,
                           bg=T.P["header"])
    exit_button.pack(side=tk.RIGHT)
    for key, what in (("H", "Hints"), ("Z / C", "Tabs"), ("F8", "Save screen"), ("F6", "Resolution"),
                      ("F5", "Stop bot"),
                      ("F4", "Switch bot")):
        cell = tk.Frame(bar, bg=T.P["header"])
        cell.pack(side=tk.RIGHT, padx=(0, 16))
        tk.Label(cell, text=f"{key})", font=T.FONT["small"], bg=T.P["header"], fg=T.P["accent"]).pack(side=tk.LEFT)
        tk.Label(cell, text=what.upper(), font=T.FONT["button_s"], bg=T.P["header"], fg=T.P["text"]).pack(
            side=tk.LEFT, padx=(3, 0))

    lock_state = {}

    def collect_live_settings():
        """The settings a running bot can take over on Resume, in the form its start gets them."""
        return {"friends": friends_pane.get_friends(),
                "scrap": {"tabs": scrap_pane.get_tabs(), "db_url": scrap_db_url(), "skip_mods": scrap_pane.get_mods(),
                          "sort": scrap_pane.get_sort(), "weight_limit": scrap_pane.get_weight_limit(),
                          "lock_in": scrap_pane.get_lock_in()},
                "emotes": emote_section.get_settings()}
    live_settings_cb = collect_live_settings

    def refresh_locks():
        """Every 300 ms: lock or unlock the settings and buttons, and show the bot's state in the header."""
        if gen != _ui_gen or not root_window.winfo_exists():
            return
        running = running_now()
        locked = locked_now()
        if locked != lock_state.get("locked"):       # only touch the widgets when it changes
            lock_state["locked"] = locked
            config_pane.set_locked(locked)
        if str(b_stop.cget("state")) != ("normal" if running else "disabled"):
            b_stop.config(state=tk.NORMAL if running else tk.DISABLED)
        paused = running and pause_control.is_paused()
        if str(b_pause.cget("state")) != ("normal" if running else "disabled"):
            b_pause.config(state=tk.NORMAL if running else tk.DISABLED)
        if lock_state.get("paused") != paused:
            lock_state["paused"] = paused
            b_pause.config(text="Resume bot" if paused else "Pause bot")
        if paused:
            header.set_state("PAUSED", False)
        elif running:
            header.set_state("SCRAP BOT RUNNING" if (bot_mode == "scrap" or auto_scrap_running)
                             else "LEARNING EMOTES" if bot_mode == "emotes" else "EVENT BOT RUNNING", True)
        else:
            header.set_state("STANDBY", False)
        root_window.after(300, refresh_locks)
    refresh_locks()

    def top_star_name():
        """Name of the top starred friend, or None."""
        try:
            i = friends_pane.top_star()
            return friends_pane.friends[i]["name"] if i is not None else None
        except Exception:
            return None

    def show_rabbit_idle(running):
        """No bot message yet: the friend from the Friends tab (so the line is right before the first Start). The
        last status the bot posted stays up after it stops, as long as it is about the same friend."""
        name = top_star_name()
        last = live_state["rabbit"]
        if last and last[0] == name:
            rabbit.set(*last)
        elif running and last is None:
            return               # the bot's first message is on its way
        else:
            rabbit.set(name, "Not running", "")

    def poll_live():
        """Drain the bot's live queue: actions into the Current Action box, boost state into the badge."""
        global auto_scrap_running
        if gen != _ui_gen or not root_window.winfo_exists():
            return
        q = live_queue
        for _ in range(200):
            if q is None:
                break
            try:
                item = q.get_nowait()
            except Exception:   # Empty, or a queue broken by F5 mid-write: nothing more this round
                break
            kind = item[0] if item else None
            if kind == "action" and len(item) >= 3:
                action_box.push(item[1], item[2])
            elif kind == "boost" and len(item) >= 2:
                set_boost_badge(item[1])
            elif kind == "boost_time" and len(item) >= 3:
                live_state["boost_time"] = (item[1], item[2]) if item[1] is not None else None
                set_boost_badge(live_state["boost"])
            elif kind == "scrap" and len(item) >= 2:
                auto_scrap_running = item[1] == "running"
            elif kind == "event" and len(item) >= 3:
                action_box.set_event(item[1], item[2])
            elif kind == "friends" and len(item) >= 2:
                live_state["friends"] = item[1]
                friends_pane.set_statuses(item[1])
            elif kind == "rabbit" and len(item) >= 4:
                live_state["rabbit"] = tuple(item[1:4])
                rabbit.set(*live_state["rabbit"])
        running = bot_process is not None and bot_process.is_alive()
        if not running:
            auto_scrap_running = False
        action_box.set_running(running)
        show_rabbit_idle(running)
        if live_state["boost_time"] and live_state["boost"] == "active":
            set_boost_badge("active")          # the time left counts down (redrawn only when the text changes)
        root_window.after(150, poll_live)

    # S.C.O.R.E. teal in every display colour (lifted just enough to read on that colour's header band)
    score_colour = T.lift(T.BRAHMIN["score"], T.P["band"], 4.5)
    BOOST_BADGES = {"active": ("SCORE BOOST ACTIVE", score_colour), "out": ("NEED MORE BOOSTS", T.P["muted"])}

    def set_boost_badge(state):
        """[SCORE BOOST ACTIVE] (12h left): the time left counts down from the bot's last read of the timer."""
        live_state["boost"] = state
        text, color = BOOST_BADGES.get(state, ("", T.P["text_dim"]))
        left = live_status.time_left_text(*live_state["boost_time"]) if (state == "active" and
                                                                          live_state["boost_time"]) else None
        badge = (f"[{text}]" + (f" ({left})" if left else "")) if text else ""
        if (badge, color) != (header.boost_text, header.boost_color):
            header.set_boost(badge, color)

    if live_state["boost"]:
        set_boost_badge(live_state["boost"])
    show_rabbit_idle(running_now())
    if live_state["event"]:
        action_box.set_event(*live_state["event"])

    # How big the window must be so nothing on any tab is cut off: every page measured (Configuration also with
    # the second-install section open), before the window is shown.
    def needed_sizes():
        """(width, height, roomy height): every page measured ONCE (it used to be twice: every page laid out
        eight times before the window showed). roomy = Configuration with the second-install section open."""
        extra = 0 if show_secondary_var.get() else config_pane.secondary_frame.winfo_reqheight() + 6
        ws, hs, roomy = [], [], []
        for j in range(len(page_widgets)):
            pack_page(j)
            root_window.update_idletasks()
            scroller.sync()                    # the scroll area asks for what this page needs
            root_window.update_idletasks()
            w, h = root_window.winfo_reqwidth(), root_window.winfo_reqheight()
            ws.append(w)
            hs.append(h)
            roomy.append(h + (extra if j == 3 else 0))
        return max(ws), max(hs), max(roomy)
    need_w, need_h, roomy_h = needed_sizes()
    window_need["size"] = (need_w, need_h)
    pack_page(tabs.current)
    if first_build:
        place_window(root_window, need_w, need_h, roomy_h)
        root_window._brahmin_placed = True
        if root_window.state() == "withdrawn":
            root_window.deiconify()
    else:
        keep_window_fitting(root_window, need_w, need_h)
    _watch_window_moves(root_window)

    start_global_f5_listener()
    root_window.after(2000, lambda: check_bot_status(gen))
    root_window.after(150, poll_live)

def setup_panel_logging():
    """The Control Panel's own log: panel.log in the state folder (everything), warnings also on the terminal."""
    root_log = logging.getLogger()
    root_log.setLevel(logging.DEBUG)
    fh = logging.handlers.RotatingFileHandler(paths.state("panel.log"), maxBytes=2 * 1024 * 1024, backupCount=2,
                                              encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(name)s - %(message)s"))
    root_log.addHandler(fh)
    sh = logging.StreamHandler()
    sh.setLevel(logging.WARNING)
    sh.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    root_log.addHandler(sh)


if __name__ == "__main__":
    try:                           # the bot process starts fresh (no copy of the panel's X / Tk state)
        multiprocessing.set_start_method("spawn")
    except RuntimeError:
        pass
    setup_panel_logging()
    try:
        copied = paths.migrate()
        drop_legacy_config()
        if copied:
            print(f"Copied {copied} file(s) from older locations into {paths.state_dir()}.")
    except OSError as e:
        print(f"Could not set up {paths.state_dir()}: {e}")
    root = tk.Tk()
    root.withdraw()            # shown once it is sized and back where it was last time (no jump on screen)
    T.init(root)
    root_tk_instance = root
    setup_main_app_window(root)
    root.protocol("WM_DELETE_WINDOW", on_app_closing)
    root.mainloop()
    cleanup()
