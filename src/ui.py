import tkinter as tk
from tkinter import filedialog

import theme as T
import live_status
import multiprocessing
import json
import logging
import logging.handlers
import time
import webbrowser
import threading
import os
import game_ini
import log_once
import paths

# Try importing pynput, handle if missing
try:
    from pynput import keyboard as pynput_keyboard
except Exception as _e:        # missing, or (Linux) no X display / python-xlib for it
    print(f"Warning: global hotkeys (F4-F7) won't work: pynput couldn't load ({_e}).")
    pynput_keyboard = None

# --- Import your bot logic ---
# If the bot can't be loaded, keep the error and show it when Start Bot is pressed (it used to be swallowed and a
# do-nothing "mock bot" ran instead).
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
from rabbit_pane import RabbitStatus            # "Rabbit Status": the starred friend's state, in the command bar
from scrap_pane import ScrapPane
import resolution as res_mod
from version import VERSION
import pause_control                              # F7 / Pause bot: the bot sends and reads nothing while paused
import autodetect                                 # finds Fallout76.exe / Prefs.ini / Tesseract on a first run
import unimap_install                             # UniMap: needed for "Walk to a scrap bench"
import console_art                                # "Happy Event Running!" in the launcher's console
from settings import (DISPLAY_FIELDS, drop_legacy_config, get_cached_data, load_config, reset_ini, save_cached_data,
                      save_config_value, save_scrap_sort, scrap_db_url)
from panel_widgets import (ActionPane, CreateToolTip, Field, HeaderBand, HintsPanel, StatusLabel, TabStrip,
                           live_state)
from window_place import (WINDOW_KEY, _parse_geometry, keep_window_fitting, place_window)


# --- Global variables ---
bot_process = None
status_label_main = None 
root_tk_instance = None 
keyboard_listener = None 
player_resolution_var = None   # dropdown value, read by the F6 hotkey
bot_mode = None                # "event" or "scrap": what bot_process is running
start_event_bot_cb = None      # Start Bot's action, so a finished Scrap Bot can start the event bot
start_scrap_bot_cb = None      # Start Scrap Bot's action (F4 switches between the two)
live_settings_cb = None        # () -> the Control Panel's settings now: handed to the bot on Resume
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

# --- ToolTip Class ---

# --- App Lifecycle ---

def terminate_bot_process():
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
    print("Closing app...")
    save_window_place(root_tk_instance)
    stop_global_f5_listener()
    terminate_bot_process()
    if root_tk_instance:
        root_tk_instance.destroy()

def check_bot_status(gen=None):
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
    """The Scrap Bot process ended on its own. Exit code 0 = nothing left to scrap -> start the event bot."""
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
    elif not pause_control.is_paused() and pause_control.set_paused(True):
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
        try:
            box["r"] = res_mod.toggle(res)
        except Exception as e:
            box["r"] = (False, f"Couldn't resize the game window: {e}")

    import threading
    threading.Thread(target=work, daemon=True).start()

    def finish():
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
    if root_tk_instance:
        root_tk_instance.after_idle(_toggle_resolution_action)

def on_global_f4_press():
    if root_tk_instance:
        root_tk_instance.after_idle(_switch_bot_action)

def on_global_f7_press():
    if root_tk_instance:
        root_tk_instance.after_idle(_toggle_pause_action)

def on_global_f5_press():
    if root_tk_instance:
        root_tk_instance.after_idle(_kill_bot_on_f5_action)

def start_global_f5_listener():
    global keyboard_listener
    if not pynput_keyboard: return

    K = pynput_keyboard.Key
    alts = {getattr(K, n) for n in ("alt", "alt_l", "alt_r", "alt_gr") if hasattr(K, n)}
    held = set()

    def on_release(key):
        held.discard(key)

    def on_press(key):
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
            elif key == pynput_keyboard.Key.f4 and not held:   # Alt+F4 closes a window: never a bot switch
                on_global_f4_press()
        except Exception:
            log_once.note(logging.getLogger("Brahmin.panel"), "hotkey", "A hotkey's action failed", exc_info=True)

    if keyboard_listener is None:
        try:
            keyboard_listener = pynput_keyboard.Listener(on_press=on_press, on_release=on_release)
            keyboard_listener.start()
        except Exception as e:     # Linux without the X RECORD extension, etc.: the buttons still work
            print(f"Warning: global hotkeys (F4-F7) won't work here: {e}")
            keyboard_listener = None

def stop_global_f5_listener():
    global keyboard_listener
    if keyboard_listener:
        keyboard_listener.stop()
        keyboard_listener = None


# --- Hints side panel ---


# --- Current Action box ---


class _ThemedMessages:
    """Same calls as tkinter.messagebox, drawn as the game's message box (theme.ask)."""

    @staticmethod
    def showerror(title, message, **kw):
        T.error(root_tk_instance, title, message)

    @staticmethod
    def showwarning(title, message, **kw):
        T.warn(root_tk_instance, title, message)

    @staticmethod
    def showinfo(title, message, **kw):
        T.info(root_tk_instance, title, message)

    @staticmethod
    def askyesno(title, message, **kw):
        return T.yesno(root_tk_instance, title, message)


messagebox = _ThemedMessages()


# --- Where the Control Terminal opens: last place it was, big enough for every tab ---


def save_window_place(root=None):
    """Remember where the window is (and its size), so it opens there next time. Skipped while minimised."""
    root = root or root_tk_instance
    try:
        if not root or not root.winfo_exists():
            return
        state = root.state()
        if state not in ("normal", "zoomed"):
            return
        old = load_config().get(WINDOW_KEY)
        place = dict(old) if isinstance(old, dict) else {}
        place["zoomed"] = state == "zoomed"
        g = _parse_geometry(root.geometry()) if state == "normal" else None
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
        pending["id"] = None
        save_window_place(root)

    def moved(e):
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
    if root_tk_instance:
        for widget in root_tk_instance.winfo_children():
            widget.destroy()


def setup_main_app_window(root_window, start_tab=0):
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
    root_window.title(f"B for Brahmin Control Terminal v{VERSION}")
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

    def start_bot_action():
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

        # Determine which game path to use
        game_path_to_use = fp1
        if use_sec and show_secondary_var.get(): 
             game_path_to_use = fp1_sec
        
        # Determine which INI path to use
        ini_path_to_use = fp3
        if use_sec and show_secondary_var.get():
            ini_path_to_use = fp3_sec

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
        # "Walk to a scrap bench" needs UniMap. Not at a bench and not installed yet? One last silent try (it may
        # already be sitting in Downloads) while the bot starts; it doesn't hold up Start, and walk_to_bench falls
        # back to the event bot by itself if UniMap still isn't there.
        if not unimap_install.status(filepath1_var.get(), filepath3_var.get()).ok:
            threading.Thread(target=lambda: unimap_install.ensure(filepath1_var.get(), filepath3_var.get(),
                             log=print), daemon=True).start()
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
                with open(paths.state("emote_scan_request.json"), "w") as fh:
                    json.dump({"asked": time.time()}, fh)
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
        f = filedialog.askopenfilename(filetypes=filetypes)
        if f: var.set(f)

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

    btns = tk.Frame(content, bg=T.P["bg"])
    btns.pack(pady=(0, 12), fill=tk.X)

    b_start = T.Button(btns, "Start event bot", command=start_bot_action, kind="primary", height=36,
                       width=180, bg=T.P["bg"])
    b_start.pack(side=tk.LEFT, padx=(0, 8))
    CreateToolTip(b_start, "Joins public events, follows your starred friend and keeps the S.C.O.R.E. boost "
                           "running. The game window is switched to Bot Resolution first.")

    start_scrap_bot_cb = start_scrap_action
    b_scrap = T.Button(btns, "Start Scrap Bot", command=start_scrap_action, height=36, width=160, bg=T.P["bg"])
    b_scrap.pack(side=tk.LEFT, padx=(0, 8))
    CreateToolTip(b_scrap, "At a workbench, or anywhere (it walks to the Whitespring Mall bench). Scraps everything "
                           "unlocked and not on the Do Not Scrap list, then starts the event bot.")

    b_res = T.Button(btns, "Resolution", command=_toggle_resolution_action, key="F6", height=36, width=150,
                     bg=T.P["bg"])
    b_res.pack(side=tk.LEFT, padx=(0, 8))
    CreateToolTip(b_res, "Switch the open game WINDOW between Bot Resolution and Player Resolution, without "
                         "restarting it. This only stretches the window: it does not change the resolution the game "
                         "renders at.")

    b_stop = T.Button(btns, "Stop bot", command=_kill_bot_on_f5_action, kind="danger", key="F5", height=36,
                      width=130, bg=T.P["bg"])
    b_stop.pack(side=tk.RIGHT)
    b_pause = T.Button(btns, "Pause bot", command=_toggle_pause_action, key="F7", height=36, width=150,
                       bg=T.P["bg"])
    b_pause.pack(side=tk.RIGHT, padx=(0, 8))
    CreateToolTip(b_pause, "Pauses the event bot or the Scrap Bot: it sends no key or mouse press and reads no "
                           "screen until you press this again (Resume). F7 works from anywhere, even while the game "
                           "has focus.")
    CreateToolTip(b_stop, "Stops the event bot or the Scrap Bot. F5 works from anywhere, even while the game has "
                          "focus.")

    # Rabbit Status: the starred friend, where he is and what the bot is doing about it. Between Resolution and Stop.
    rabbit = RabbitStatus(btns, bg=T.P["bg"])
    rabbit.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(14, 14))
    CreateToolTip(rabbit, "The starred friend the bot chases. [Online] / [Offline] / [Visiting Private] is where he is; "
                          "[Joining] / [In Server] / [Elsewhere] / [Finding] is what the bot is doing about it. "
                          "The last status stays here after the bot stops.")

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
        for j, w in enumerate(page_widgets):
            if j == i:
                w.pack(fill=tk.BOTH, expand=True) if w is friends_page else w.pack(fill=tk.X, anchor="n")
            else:
                w.pack_forget()

    def show_page(i):
        try:
            show_tab_picture(i)
        except NameError:      # first call, before the picture spot exists
            pass
        pack_page(i)

    tabs = TabStrip(left_col, tab_names, show_page)
    tabs.pack(fill=tk.X, pady=(0, 8))
    pages.pack(fill=tk.BOTH, expand=True)

    def shortcut(e, action):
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

    group_panel = T.Panel(pages, "Configuration", padx=12, pady=10)
    group = group_panel.body
    page_widgets.append(group_panel)

    import stats_pane as stats_mod
    # The open tab's picture sits at the bottom of the LEFT column, under the page (Scrap Bot, Events, ...), so the
    # right column is all Session Stats, filling down to the bottom of the window.
    tab_pic = tk.Label(left_col, bg=T.P["bg"], bd=0)
    tab_pic.pack(side=tk.BOTTOM, anchor="s", pady=(10, 0), before=pages)
    stats_pane = StatsPane(right_col, is_running=running_now,
                           history=load_config().get("stats_history", stats_mod.DEFAULT_HISTORY),
                           on_history=lambda v: save_config_value("stats_history",
                                                                  stats_mod.parse_history_choice(v)))
    stats_pane.pack(fill=tk.BOTH, expand=True, anchor="n")
    if not getattr(root_window, "_brahmin_imported", False):
        root_window._brahmin_imported = True   # once per start: sessions of other installs / versions
        threading.Thread(target=event_stats_import, daemon=True).start()
    # The open tab's picture (src/brand/tab_events.*, ...) plays in tab_pic, created above the split.
    anim = {"token": 0}

    def play(frames, k, token):
        if token != anim["token"] or not tab_pic.winfo_exists():
            return          # another tab was opened (or the window rebuilt): this animation stops
        if T.resizing[0]:           # the window is being resized: stand still, the layout needs the time
            tab_pic.after(120, play, frames, k, token)
            return
        img, ms = frames[k % len(frames)]
        if isinstance(img, T._LazyPhoto):   # each frame becomes a PhotoImage the first time it is shown
            img = img()
        tab_pic.config(image=img)
        tab_pic.image = img
        tab_pic.after(ms, play, frames, k + 1, token)

    PIC_H, PIC_W = 300, 356

    def show_tab_picture(i, token=None):
        if token is None:
            anim["token"] += 1
            token = anim["token"]
        elif token != anim["token"] or not tab_pic.winfo_exists():
            return
        name = T.TAB_PICTURES[i] if i < len(T.TAB_PICTURES) else None
        res = T.tab_picture(name, PIC_H, PIC_W) if name else None
        if res == "pending":        # still being prepared in the background: look again shortly
            tab_pic.config(image="")
            tab_pic.after(150, show_tab_picture, i, token)
            return
        if res and res[0] == "anim":
            play(res[1], 0, token)
            return
        img = res[1] if res else None
        tab_pic.config(image=img or "")
        tab_pic.image = img
    priority_pane.watch(locked_now)
    operations_pane.watch(locked_now)
    # Tab pictures are cut out / recoloured in the background (a long GIF takes seconds): the open tab's first
    order = [start_tab] + [j for j in range(len(T.TAB_PICTURES)) if j != start_tab]
    T.preload_pictures([T.TAB_PICTURES[j] for j in order if j < len(T.TAB_PICTURES)], PIC_H, PIC_W)

    tabs.select(start_tab)

    # --- Settings page ---
    T.label(group, "Game and tools", role="body_b", anchor="w").pack(fill=tk.X, pady=(0, 6))
    Field(group, "Fallout76.exe", filepath1_var, lambda: browse(filepath1_var),
          "The game you play. Steam: .../steamapps/common/Fallout76/Fallout76.exe").pack(fill=tk.X, pady=3)
    Field(group, "Tesseract", filepath2_var, lambda: browse(filepath2_var, filetypes=(("All", "*"),)),
          "Tesseract OCR, which reads the screen. Usually /usr/bin/tesseract").pack(fill=tk.X, pady=3)
    ini_types = (("INI", "*.ini"), ("All", "*.*"))
    Field(group, "Fallout76Prefs.ini", filepath3_var, lambda: browse(filepath3_var, filetypes=ini_types),
          "In the Proton prefix: .../compatdata/1151340/pfx/drive_c/users/steamuser/Documents/My Games/Fallout 76. "
          "The bot sets its window size here.").pack(fill=tk.X, pady=3)

    # --- UniMap: "Walk to a scrap bench" needs it, so the panel checks for it and offers to install it ---
    unimap_row = tk.Frame(group, bg=T.P["panel"])
    unimap_row.pack(fill=tk.X, pady=(3, 0))
    unimap_label = T.label(unimap_row, "UniMap: checking ...", fg=T.P["cream_dim"], width=17, anchor="w")
    unimap_label.pack(side=tk.LEFT)
    unimap_status = T.label(unimap_row, "", role="body", anchor="w")
    unimap_status.pack(side=tk.LEFT, fill=tk.X, expand=True)
    unimap_install_btn = T.Button(unimap_row, "Install", command=lambda: do_unimap_install(), small=True, height=26)
    unimap_nexus_btn = T.Button(unimap_row, "Get it from Nexus", command=lambda: webbrowser.open(unimap_install.NEXUS_URL),
                                small=True, height=26)

    def refresh_unimap_status():
        st = unimap_install.status(filepath1_var.get(), filepath3_var.get())
        unimap_status.config(text=st.text, fg=(T.P["green"] if st.ok else T.P["gold"]))
        for b in (unimap_install_btn, unimap_nexus_btn):
            b.pack_forget()
        if not st.ok:
            unimap_install_btn.pack(side=tk.LEFT, padx=(6, 0))
            unimap_nexus_btn.pack(side=tk.LEFT, padx=(6, 0))
        return st

    def do_unimap_install():
        def work():
            ok, text = unimap_install.ensure(filepath1_var.get(), filepath3_var.get(), log=lambda m: None)
            root_window.after(0, lambda: (refresh_unimap_status(),
                              messagebox.showinfo("UniMap", text) if ok else messagebox.showwarning("UniMap", text)))
        threading.Thread(target=work, daemon=True).start()
    CreateToolTip(unimap_label, "Uni Map - Multi Map Extender (Nexus mod 1534): \"Walk to a scrap bench\" in the "
                               "Scrap Bot box uses it to open the in-game fast travel map. Not needed otherwise.")
    refresh_unimap_status()
    # A silent check once at startup: if the archive is already sitting in Downloads or the app's mods folder (an
    # earlier manual download, or one carried over by an update), install it without being asked.
    def auto_unimap():
        st = unimap_install.status(filepath1_var.get(), filepath3_var.get())
        if not st.ok and unimap_install.find_archive():
            ok, text = unimap_install.ensure(filepath1_var.get(), filepath3_var.get(), log=lambda m: None)
            root_window.after(0, refresh_unimap_status)
            if ok:
                print("UniMap: " + text)
    threading.Thread(target=auto_unimap, daemon=True).start()

    T.rule(group, pady=(10, 8))
    T.label(group, "Window", role="body_b", anchor="w").pack(fill=tk.X, pady=(0, 6))
    row_res = tk.Frame(group, bg=T.P["panel"])
    row_res.pack(fill=tk.X, pady=3)
    T.label(row_res, "Player Resolution", fg=T.P["cream_dim"], width=17, anchor="w").pack(side=tk.LEFT)
    res_menu = T.Dropdown(row_res, player_resolution_var, res_options, width=20,
                          command=lambda v: save_config_value("player_resolution", res_mod.parse_res(v) and v.split()[0]))
    res_menu.pack(side=tk.LEFT)
    CreateToolTip(res_menu, "The size the game window goes to when you switch away from Bot Resolution "
                            f"({res_mod.format_res(*res_mod.BOT_RESOLUTION)}). Locked while the bot runs.")
    res_lock_note = T.note(row_res, "")
    res_lock_note.pack(side=tk.LEFT, padx=(10, 0))
    T.note(group, f"The bot reads the screen at {res_mod.format_res(*res_mod.BOT_RESOLUTION)}. F6 switches the open "
                  "game between the two sizes without a restart.", wraplength=520).pack(fill=tk.X, pady=(4, 0))
    T.note(group, "Note: this only stretches the game window. It does not change the resolution the game renders "
                  "at (the game keeps drawing at its own setting, so a bigger window is not sharper).",
           wraplength=520, fg=T.P["gold"]).pack(fill=tk.X, pady=(4, 0))

    T.rule(group, pady=(10, 8))
    row_toggle = tk.Frame(group, bg=T.P["panel"])
    row_toggle.pack(fill=tk.X)
    secondary_frame = tk.Frame(group, bg=T.P["panel"])

    def toggle_secondary_view():
        if show_secondary_var.get():
            secondary_frame.pack(fill=tk.X, pady=(6, 0), after=row_toggle)
            root_window.update_idletasks()     # the window grows if the opened section wouldn't fit
            keep_window_fitting(root_window, max(window_need["size"][0], root_window.winfo_reqwidth()),
                                max(window_need["size"][1], root_window.winfo_reqheight()))
        else:
            secondary_frame.pack_forget()

    toggle_btn = T.Check(row_toggle, text="Second game install (Steam and Game Pass)", variable=show_secondary_var,
                         command=toggle_secondary_view)
    toggle_btn.pack(side=tk.LEFT)
    CreateToolTip(toggle_btn, "Set up a second Fallout 76 executable, for example to run both the Steam and the "
                              "Game Pass version.")
    Field(secondary_frame, "Alt Fallout76.exe", filepath1_sec_var, lambda: browse(filepath1_sec_var)).pack(
        fill=tk.X, pady=3)
    Field(secondary_frame, "Alt Prefs.ini", filepath3_sec_var,
          lambda: browse(filepath3_sec_var, filetypes=ini_types)).pack(fill=tk.X, pady=3)
    use_row = tk.Frame(secondary_frame, bg=T.P["panel"])
    use_row.pack(fill=tk.X, pady=(4, 0))
    tk.Frame(use_row, bg=T.P["panel"], width=1).pack(side=tk.LEFT, padx=(0, 0))
    T.Check(use_row, text="Use the second install instead of the first", variable=use_secondary_var).pack(
        side=tk.LEFT)

    # --- Display colour, like the Pip-Boy's: a preset, or your own colour from the R / G / B sliders ---
    T.rule(group, pady=(10, 8))
    T.label(group, "Display colour", role="body_b", anchor="w").pack(fill=tk.X, pady=(0, 6))
    chips = tk.Frame(group, bg=T.P["panel"])
    chips.pack(fill=tk.X)

    def apply_display_colour(preset, accent=None):
        save_config_value("display_color", {"preset": preset, "accent": accent})
        T.set_palette(preset, accent)

        def rebuild():
            old = getattr(root_window, "_brahmin_scroller", None)
            where = old.scroll_state() if old is not None else None   # a new colour must not throw the view to the top
            clear_window()
            setup_main_app_window(root_window, start_tab=3)
            new = getattr(root_window, "_brahmin_scroller", None)
            if where and new is not None and new is not old:
                new.restore_scroll(where)
        root_window.after(10, rebuild)

    for name, accent in T.PRESETS:
        sel = T.current["preset"] == name
        chip = tk.Frame(chips, bg=T.P["gold"] if sel else T.P["panel_hi"], cursor="hand2", padx=8, pady=4)
        chip.pack(side=tk.LEFT, padx=(0, 6))
        sw = tk.Canvas(chip, width=12, height=12, highlightthickness=0, bd=0,
                       bg=T.P["gold"] if sel else T.P["panel_hi"])
        sw.pack(side=tk.LEFT)
        if accent is None:     # Vault-Tec: blue and gold
            sw.create_rectangle(0, 0, 12, 12, fill=T.VAULT_TEC["blue_band"], outline="")
            sw.create_rectangle(3, 3, 9, 9, fill=T.VAULT_TEC["gold"], outline="")
        else:
            sw.create_rectangle(0, 0, 12, 12, fill=accent, outline="")
        lbl = tk.Label(chip, text=name, font=T.FONT["button_s"], bg=chip.cget("bg"),
                       fg=T.P["ink"] if sel else T.P["cream"], padx=5)
        lbl.pack(side=tk.LEFT)
        for w in (chip, sw, lbl):
            w.bind("<Button-1>", lambda e, n=name: apply_display_colour(n))

    custom = tk.Frame(group, bg=T.P["panel"])
    custom.pack(fill=tk.X, pady=(8, 0))
    start = T.current["accent"] or T.VAULT_TEC["gold"]
    rgb = list(T._rgb(start))
    swatch = tk.Canvas(custom, width=46, height=46, highlightthickness=1, highlightbackground=T.P["line"], bd=0,
                       bg=start)
    swatch.pack(side=tk.LEFT, padx=(0, 12))
    sliders = tk.Frame(custom, bg=T.P["panel"])
    sliders.pack(side=tk.LEFT)

    def preview_rgb(i, v):
        rgb[i] = v
        swatch.config(bg="#%02x%02x%02x" % tuple(rgb))

    for i, (ch, col) in enumerate((("R", "#E4573F"), ("G", "#5FD068"), ("B", "#3D8BFF"))):
        r = tk.Frame(sliders, bg=T.P["panel"])
        r.pack(fill=tk.X)
        T.label(r, ch, role="small", fg=T.P["cream_dim"], width=2).pack(side=tk.LEFT)
        T.Slider(r, rgb[i], command=lambda v, i=i: preview_rgb(i, v),
                 colour=col if not T.is_monochrome() else T.P["gold"]).pack(side=tk.LEFT)
    T.Button(custom, "Use this colour", small=True, height=26,
             command=lambda: apply_display_colour("Custom", "#%02x%02x%02x" % tuple(rgb))).pack(
        side=tk.LEFT, padx=(14, 0))
    T.note(group, "Every colour but Vault-Tec turns the whole panel, its pictures included, into that one colour, "
                  "like the Pip-Boy screen.", wraplength=520).pack(fill=tk.X, pady=(6, 0))

    # --- Footer: the game's hint bar ---
    footer = tk.Frame(root_window, bg=T.P["header"], highlightthickness=0)
    footer.pack(side=tk.BOTTOM, fill=tk.X, before=scroller)
    tk.Frame(footer, bg=T.P["line"], height=1).pack(side=tk.TOP, fill=tk.X)
    bar = tk.Frame(footer, bg=T.P["header"], padx=14, pady=5)
    bar.pack(fill=tk.X)
    status_label_main = StatusLabel(bar, text="Ready.", anchor='w', bg=T.P["header"], fg=T.P["cream_dim"],
                                    font=T.FONT["small"])
    status_label_main.pack(side=tk.LEFT, fill=tk.X, expand=True)
    exit_button = T.Button(bar, "Exit", command=on_app_closing, kind="ghost", small=True, height=22,
                           bg=T.P["header"])
    exit_button.pack(side=tk.RIGHT)
    for key, what in (("H", "Hints"), ("Z / C", "Tabs"), ("F6", "Resolution"), ("F5", "Stop bot"),
                      ("F4", "Switch bot")):
        cell = tk.Frame(bar, bg=T.P["header"])
        cell.pack(side=tk.RIGHT, padx=(0, 16))
        tk.Label(cell, text=f"{key})", font=T.FONT["small"], bg=T.P["header"], fg=T.P["gold"]).pack(side=tk.LEFT)
        tk.Label(cell, text=what.upper(), font=T.FONT["button_s"], bg=T.P["header"], fg=T.P["cream"]).pack(
            side=tk.LEFT, padx=(3, 0))

    lock_state = {}

    def collect_live_settings():
        return {"friends": friends_pane.get_friends(),
                "scrap": {"tabs": scrap_pane.get_tabs(), "db_url": scrap_db_url(), "skip_mods": scrap_pane.get_mods(),
                          "sort": scrap_pane.get_sort(), "weight_limit": scrap_pane.get_weight_limit(),
                          "lock_in": scrap_pane.get_lock_in()},
                "emotes": emote_section.get_settings()}
    live_settings_cb = collect_live_settings

    def refresh_locks():
        if gen != _ui_gen or not root_window.winfo_exists():
            return
        running = running_now()
        locked = locked_now()
        if locked != lock_state.get("locked"):       # only touch the widgets when it changes
            lock_state["locked"] = locked
            if str(res_menu.cget("state")) != ("disabled" if locked else "normal"):
                res_menu.config(state=tk.DISABLED if locked else tk.NORMAL)
            res_lock_note.config(text="Locked while the bot runs" if locked else "")
            group_panel.set_locked(locked)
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

    # S.C.O.R.E. blue in every display colour (lifted just enough to read on that colour's header band)
    score_blue = T.lift(T.VAULT_TEC["blue"], T.P["blue_band"], 4.5)
    BOOST_BADGES = {"active": ("SCORE BOOST ACTIVE", score_blue), "out": ("NEED MORE BOOSTS", T.P["muted"])}

    def set_boost_badge(state):
        """[SCORE BOOST ACTIVE] (12h left): the time left counts down from the bot's last read of the timer."""
        live_state["boost"] = state
        text, color = BOOST_BADGES.get(state, ("", T.P["cream_dim"]))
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
        extra = 0 if show_secondary_var.get() else secondary_frame.winfo_reqheight() + 6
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
