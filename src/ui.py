import tkinter as tk
from tkinter import filedialog

import linux_compat  # noqa: F401  (Linux: stand-ins for win32gui / win32api / SendInput / pyautogui)
import theme as T
import live_status
import multiprocessing
import requests
import json
import time
import webbrowser
import threading
import urllib.parse
import os
import sys
import configparser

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
from friends_pane import FriendsPane, DEFAULT_FRIENDS
from emote_pane import EmotesSection              # which emote when (learned off the player's own wheel)
from stats_pane import StatsPane
from rabbit_pane import RabbitStatus            # "Rabbit Status": the starred friend's state, in the command bar
from scrap_pane import ScrapPane
import friend_images
import resolution as res_mod
from version import VERSION
from background_pane import BackgroundSection   # Background Mode: keep using the PC while the bot plays
import pause_control                              # F7 / Pause bot: the bot sends and reads nothing while paused
import autodetect                                 # finds Fallout76.exe / Prefs.ini / Tesseract on a first run
import unimap_install                             # UniMap: needed for "Walk to a scrap bench"
import console_art                                # "Happy Event Running!" in the launcher's console

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_FILE = os.path.join(SCRIPT_DIR, "config.json")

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
live_state = {"lines": [], "boost": None, "event": None, "boost_time": None, "rabbit": None, "friends": None}   # survives a rebuild (display colour change)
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
    """Parses the Fallout76Prefs.ini file to extract specific display settings."""
    config = configparser.ConfigParser()
    if not os.path.exists(ini_path):
        print(f"Error: INI file not found at '{ini_path}'")
        messagebox.showerror("INI File Error", f"The specified INI file could not be found:\n{ini_path}")
        return None
        
    config.read(ini_path)

    try:
        settings = {
            'height': config.getint('Display', 'iSize H'),
            'width': config.getint('Display', 'iSize W'),
            'loc_x': config.getint('Display', 'iLocation X'),
            'loc_y': config.getint('Display', 'iLocation Y'),
            'fullscreen': config.getint('Display', 'bFull Screen'),
            'borderless': config.getint('Display', 'bBorderless')
        }
        return settings
    except (configparser.NoSectionError, configparser.NoOptionError) as e:
        print(f"Error parsing INI file: {e}")
        messagebox.showerror("INI Parse Error", f"Could not find a required setting in '{ini_path}'.\nDetails: {e}")
        return None
    except ValueError as e:
        print(f"Error converting INI value: {e}")
        messagebox.showerror("INI Value Error", f"A setting in '{ini_path}' has an invalid value.\nDetails: {e}")
        return None

def get_cached_data():
    """Reads config.json and returns settings."""
    # Defaults
    fp1, fp2, fp3 = "", "", ""
    ini_settings = [] 
    fp1_sec, use_sec, fp3_sec = "", False, ""

    if not os.path.exists(CACHE_FILE):
        return fp1, fp2, fp3, ini_settings, fp1_sec, use_sec, fp3_sec
    
    try:
        with open(CACHE_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            
        fp1 = data.get("game_path", "")
        fp2 = data.get("tesseract_path", "")
        fp3 = data.get("ini_path", "")
        
        raw_settings = data.get("ini_settings")
        if isinstance(raw_settings, dict):
            # Convert dict to expected list format if it is a dict
            # Order matters: height, width, loc_x, loc_y, fullscreen, borderless
            ini_settings = [
                raw_settings.get("height", 0),
                raw_settings.get("width", 0),
                raw_settings.get("loc_x", 0),
                raw_settings.get("loc_y", 0),
                raw_settings.get("fullscreen", 0),
                raw_settings.get("borderless", 0)
            ]
        elif isinstance(raw_settings, list):
            ini_settings = raw_settings
        else:
             ini_settings = []

        fp1_sec = data.get("alt_game_path", "")
        use_sec = data.get("use_alt_config", False)
        fp3_sec = data.get("alt_ini_path", "")
        
        return fp1, fp2, fp3, ini_settings, fp1_sec, use_sec, fp3_sec
    except Exception as e:
        print(f"Error reading cache: {e}")
        return fp1, fp2, fp3, ini_settings, fp1_sec, use_sec, fp3_sec

def save_cached_data(fp1, fp2, fp3, ini_settings, fp1_sec, use_sec, fp3_sec):
    """Saves data to config.json."""
    data = load_config()   # keep keys this function doesn't manage (e.g. player_resolution)
    data.update({
        "game_path": fp1,
        "tesseract_path": fp2,
        "ini_path": fp3,
        "ini_settings": ini_settings,
        "alt_game_path": fp1_sec,
        "use_alt_config": use_sec,
        "alt_ini_path": fp3_sec
    })
    try:
        with open(CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=4)
    except Exception as e:
        print(f"Failed to save cache: {e}")

def load_config():
    """config.json as a dict ({} if missing or unreadable)."""
    try:
        with open(CACHE_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def save_scrap_sort(sort, weight_limit):
    """Scrap Bot box: the sort order and the weight limit Auto switches to Weight at."""
    save_config_value("scrap_sort", sort)
    save_config_value("scrap_weight_limit", weight_limit)


def scrap_db_url():
    return str(load_config().get("scrap_db_url", "") or "").strip() or None

def save_config_value(key, value):
    """Set one key in config.json without touching the others."""
    data = load_config()
    data[key] = value
    try:
        with open(CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=4)
    except Exception as e:
        print(f"Failed to save {key}: {e}")

def reset_ini():
    """
    Reads display settings from cache.txt and writes them back to the INI file.
    """
    try:
        if not os.path.exists(CACHE_FILE):
            print(f"Error: {CACHE_FILE} not found.")
            return

        with open(CACHE_FILE, 'r') as f:
            data = json.load(f)
            
        ini_path = data.get("ini_path", "")
        settings = data.get("ini_settings", [])
        
        if not ini_path or not settings or len(settings) < 6:
            print(f"Error: {CACHE_FILE} is missing required configuration data.")
            return

        if not os.path.exists(ini_path):
            print(f"Error: INI file not found at {ini_path}")
            return

        config = configparser.ConfigParser()
        config.read(ini_path)

        if not config.has_section('Display'):
            config.add_section('Display')

        if isinstance(settings, dict):
             config.set('Display', 'iSize H', str(settings.get('height', 0)))
             config.set('Display', 'iSize W', str(settings.get('width', 0)))
             config.set('Display', 'iLocation X', str(settings.get('loc_x', 0)))
             config.set('Display', 'iLocation Y', str(settings.get('loc_y', 0)))
             config.set('Display', 'bFull Screen', str(settings.get('fullscreen', 0)))
             config.set('Display', 'bBorderless', str(settings.get('borderless', 0)))
        elif isinstance(settings, list) and len(settings) >= 6:
            config.set('Display', 'iSize H', str(settings[0]))
            config.set('Display', 'iSize W', str(settings[1]))
            config.set('Display', 'iLocation X', str(settings[2]))
            config.set('Display', 'iLocation Y', str(settings[3]))
            config.set('Display', 'bFull Screen', str(settings[4]))
            config.set('Display', 'bBorderless', str(settings[5]))
        else:
             print("Error: Invalid settings format in cache.")
             return

        with open(ini_path, 'w') as configfile:
            config.write(configfile)
        print(f"Settings in [Display] section of {ini_path} have been updated from {CACHE_FILE}")

    except Exception as e:
        print(f"An unexpected error occurred during INI reset: {e}")

def cleanup():
    """Cleans up resources on application exit."""
    reset_ini()
    terminate_bot_process()
    stop_global_f5_listener()

# --- ToolTip Class ---
class CreateToolTip(object):
    """Hover help in the panel's style (theme.Tooltip). Kept under its old name."""

    def __init__(self, widget, text='widget info'):
        self.tip = T.Tooltip(widget, text)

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

DEFAULT_UPDATE_TOPIC = "john76_updates_v1_9f3k2q"
_update_watch = {"on": False}


def _ntfy_transport():
    """The public message board: only used for the tiny signed 'where is the hub' pointer, and as a fallback."""
    import update_push
    cfg = load_config()
    server = cfg.get("highscores_server") or "https://ntfy.sh"
    topic = cfg.get("update_topic") or DEFAULT_UPDATE_TOPIC
    return update_push.NtfyTransport(server, topic)


_channel = {"obj": None}


def _update_transport():
    """
    Where updates travel. Overseer: its own hub (no limits; started on first use). Vault Dweller: a hub.Channel that
    finds the Overseer's hub through the signed pointer. Neither depends on ntfy.sh's daily message limit.
    """
    import edition
    import hub
    if edition.can_push():
        rt = hub.runtime()
        rt.start(ntfy_transport=_ntfy_transport())
        return hub.LocalTransport(rt.store)
    if _channel["obj"] is None:
        _channel["obj"] = hub.Channel(_ntfy_transport(), edition.UPDATE_PUBLIC_KEY)
    return _channel["obj"]


def _board_hub():
    """(hub object for the High Scores board, is_local) for this edition."""
    import edition
    import hub
    if edition.can_push():
        rt = hub.runtime()
        rt.start(ntfy_transport=_ntfy_transport())
        return hub.LocalBoardHub(rt.store), True
    if not edition.UPDATE_PUBLIC_KEY:
        return None, False
    if _channel["obj"] is None:
        _channel["obj"] = hub.Channel(_ntfy_transport(), edition.UPDATE_PUBLIC_KEY)
    return _channel["obj"], False


def restart_control_panel():
    """Re-launch the Control Panel so freshly written code is loaded (after an update was applied)."""
    try:
        save_window_place()
    except Exception:
        pass
    try:
        stop_global_f5_listener()
    except Exception:
        pass
    try:
        if root_tk_instance:
            root_tk_instance.destroy()
    except Exception:
        pass
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        os.chdir(os.path.dirname(here))        # the John76 folder, where the bot runs from
    except OSError:
        pass
    args = [sys.executable, os.path.join(here, "ui.py")]
    if sys.platform == "win32":
        # os.execv on Windows does not quote its arguments: a folder with a space in its name (C:\Users\Some One\...)
        # split into two words, the new panel never started and the old one was already gone. Popen quotes properly.
        import subprocess
        subprocess.Popen(args, cwd=os.path.dirname(here), close_fds=True)
        os._exit(0)
    os.execv(sys.executable, args)


def apply_update_and_restart(manifest, tar):
    """A verified update arrived: stop the bot (remembering it), write the files, restart and resume. True if it
    could not be applied (the watcher then tries again later)."""
    import update_push
    global bot_mode
    running = bool(bot_process and bot_process.is_alive())
    mode = bot_mode if running else None
    try:
        if status_label_main:
            status_label_main.config(text=f"Status: Updating to v{manifest['version']} from the Overseer…")
    except Exception:
        pass
    if not update_push.attempt_allowed(manifest["version"]):
        update_push.note("error", f"v{manifest['version']} was applied twice in a row without sticking: not trying "
                                  "again (that would loop). Use the update exe.")
        return True
    terminate_bot_process()
    try:
        update_push.attempt_note(manifest["version"])
        update_push.apply_package(tar)
        update_push.write_resume_marker(running, mode)
        update_push.note("applied", f"Applied v{manifest['version']} (was v{VERSION}). Restarting.")
        print(f"Applied pushed update v{manifest['version']}. Restarting.")
    except Exception as e:
        update_push.note("error", f"Could not apply v{manifest['version']}: {e}")
        print(f"Could not apply the pushed update: {e}")
        return True
    try:
        import update_popup
        update_popup.standby(root_tk_instance or tk._default_root, manifest["version"])
    except Exception as e:
        print(f"Stand-by window: {e}")
    restart_control_panel()
    return False


def startup_update_check(root, budget=15.0):
    """
    Before the Control Terminal is drawn: quietly look for a push this John missed (it was closed, offline ...). Nothing
    is shown unless there IS one: then it is applied and John restarts (after the PLEASE STAND BY window). The look is
    capped at `budget` seconds so a bad connection can't hold the start-up. True = restarting.
    """
    import edition
    import update_push
    try:
        update_push.attempt_clear(VERSION)
        if edition.can_push() or not edition.updates_trusted():
            return False
        box = {}

        def look():
            try:
                t = _update_transport()
                t.timeout = 8
                box["got"] = update_push.fetch_update(t, VERSION, edition.UPDATE_PUBLIC_KEY)
                try:
                    names = update_push.fetch_names(t, edition.UPDATE_PUBLIC_KEY)
                    if names:
                        import highscores
                        highscores.save_known_names(names)
                except Exception:
                    pass
            except Exception as e:
                box["err"] = e
        th = threading.Thread(target=look, daemon=True)
        th.start()
        th.join(budget)
        got = box.get("got")
        if not got:
            return False
        manifest, files = got
        if not update_push.attempt_allowed(manifest["version"]):
            update_push.note("error", f"v{manifest['version']} was applied twice in a row without sticking: not trying "
                                      "again (that would loop). Use the update exe.")
            return False
        update_push.attempt_note(manifest["version"])
        update_push.apply_package(files)
        update_push.note("applied", f"Applied v{manifest['version']} at start-up (was v{VERSION}). Restarting.")
        import update_popup
        update_popup.standby(root, manifest["version"])
        restart_control_panel()
        return True
    except Exception as e:
        try:
            update_push.note("error", f"Start-up update check failed: {e}")
        except Exception:
            pass
        return False


def _someone_behind():
    """Does any other John on the scoreboard still run an older version than this one? (Their cards say so.)"""
    try:
        import highscores
        mine = highscores.player().get("id")
        from update_push import version_tuple
        return any(version_tuple(r.get("app") or "0") < version_tuple(VERSION)
                   for r in (hs_pane_ref["obj"].board.rows if hs_pane_ref["obj"] else [])
                   if r.get("id") != mine and r.get("ed") != "over")
    except Exception:
        return True


hs_pane_ref = {"obj": None}


def start_update_watcher(root):
    """
    Background: watch the update channel.
      VaultDweller: applies a newer, Overseer-signed update by itself (retrying if it fails), and notes every check
                    in update.log / update_status.json so a failure says why.
      Overseer:     while a push is live, re-sends it (the channel deletes the file after 3 h).
    """
    import edition
    if _update_watch["on"] or not edition.updates_trusted():
        return
    _update_watch["on"] = True

    def loop():
        import update_push
        time.sleep(8)
        while True:
            try:
                if edition.can_push():
                    import hub
                    hub.runtime().keepalive()                 # the tunnel address is re-announced every few hours
                    if update_push.names_due():
                        try:    # his Friends list = the right spellings, for Dwellers' misread names
                            update_push.publish_names(_update_transport(),
                                                      [f.get("name", "") for f in (load_config().get("friends") or [])
                                                       if isinstance(f, dict)])
                        except Exception as e:
                            print(f"Names list: {e}")
                else:
                    try:
                        names = update_push.fetch_names(_update_transport(), edition.UPDATE_PUBLIC_KEY)
                        if names:
                            import highscores
                            highscores.save_known_names(names)
                    except Exception:
                        pass
                    got = update_push.fetch_update(_update_transport(), VERSION, edition.UPDATE_PUBLIC_KEY)
                    if not got and not getattr(_update_transport(), "hub_ok", True):
                        # the Overseer's hub is off: re-post the update this John already has (checked, signed) so
                        # the Johns who missed it can still find it on the public channel
                        update_push.seed_if_due(_ntfy_transport(), edition.UPDATE_PUBLIC_KEY, VERSION)
                    if got and root.winfo_exists():
                        manifest, tar = got
                        done = threading.Event()
                        failed = []

                        def apply_it(m=manifest, t=tar):
                            try:
                                failed.append(apply_update_and_restart(m, t))
                            finally:
                                done.set()
                        root.after(0, apply_it)
                        done.wait(120)
            except Exception as e:
                try:
                    import update_push as _up
                    _up.note("error", f"Update check failed: {e}")
                except Exception:
                    pass
                print(f"Update check: {e}")
            time.sleep(180)
    threading.Thread(target=loop, daemon=True).start()


_update_prompt = {"obj": None}


def start_update_notice(root):
    """After an update: the timed 'Your John has been updated + changelog' window (Vault Dwellers)."""
    try:
        import edition
        from update_popup import UpdatePrompt
        prompt = UpdatePrompt(root, VERSION, bot_running=lambda: bool(bot_process and bot_process.is_alive()),
                              quiet=edition.is_overseer())
        _update_prompt["obj"] = prompt              # keep it alive
        root.after(2500, prompt.start)              # let the panel finish drawing first
    except Exception as e:
        print(f"Update notice: {e}")


def resume_after_update(root):
    """Just restarted after an update that happened mid-run: start the bot again in the mode it was in."""
    try:
        import update_push
        mode = update_push.take_resume_marker()
    except Exception:
        mode = None
    if not mode:
        return
    cb = start_scrap_bot_cb if mode == "scrap" else start_event_bot_cb
    if cb is None:
        return

    def go():
        if status_label_main:
            status_label_main.config(text="Status: Updated. Starting the bot again where it left off…")
        try:
            cb(confirm=False) if mode == "scrap" else cb()
        except TypeError:
            cb()
    root.after(4000, go)


def on_app_closing():
    global root_tk_instance, auth_server
    print("Closing app...")
    save_window_place(root_tk_instance)
    stop_global_f5_listener()
    terminate_bot_process()
    if root_tk_instance:
        root_tk_instance.destroy()

def check_bot_status(gen=None):
    global bot_process, status_label_main, root_tk_instance, bot_mode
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
    into Fallout 76. Windows only lets the window in front hand the focus over, and after F5 / F7 that is the game:
    a tap of Alt first is the standard way round that (the same thing Alt+Tab relies on). Falls back to Alt+Tab.
    """
    if root_tk_instance is None:
        return False
    try:
        root_tk_instance.deiconify()
        root_tk_instance.lift()
    except Exception:
        pass
    if sys.platform.startswith("linux"):
        try:                                    # X11 / XWayland: ask the window manager to activate our window
            import x11
            frame = int(root_tk_instance.wm_frame(), 16)
            x11.activate(frame)
            root_tk_instance.focus_force()
            return True
        except Exception as e:
            print(f"Could not bring the Control Terminal to the front: {e}")
            return False
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetAncestor(root_tk_instance.winfo_id(), 2) or root_tk_instance.winfo_id()   # GA_ROOT
        VK_MENU, KEYUP = 0x12, 0x0002
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)          # SW_RESTORE
        user32.keybd_event(VK_MENU, 0, 0, 0)
        ok = user32.SetForegroundWindow(hwnd)
        user32.keybd_event(VK_MENU, 0, KEYUP, 0)
        if not ok or user32.GetForegroundWindow() != hwnd:
            # Alt+Tab: the window that was in front before the game, usually this one after a click on it
            VK_TAB = 0x09
            user32.keybd_event(VK_MENU, 0, 0, 0)
            user32.keybd_event(VK_TAB, 0, 0, 0)
            user32.keybd_event(VK_TAB, 0, KEYUP, 0)
            user32.keybd_event(VK_MENU, 0, KEYUP, 0)
            user32.SetForegroundWindow(hwnd)
        root_tk_instance.focus_force()
        return user32.GetForegroundWindow() == hwnd
    except Exception as e:
        print(f"Could not bring the Control Terminal to the front: {e}")
        return False


def _switch_bot_action():
    """F4: event bot <-> Scrap Bot. The running one is stopped and the other started (no questions asked).
    Nothing running: the event bot starts. An Auto Scrap run inside the event bot counts as the event bot."""
    global status_label_main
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
    global status_label_main, bot_process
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
    global status_label_main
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
    global root_tk_instance
    if root_tk_instance:
        root_tk_instance.after_idle(_toggle_resolution_action)

def on_global_f4_press():
    global root_tk_instance
    if root_tk_instance:
        root_tk_instance.after_idle(_switch_bot_action)

def on_global_f7_press():
    global root_tk_instance
    if root_tk_instance:
        root_tk_instance.after_idle(_toggle_pause_action)

def on_global_f5_press():
    global root_tk_instance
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
        except: pass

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
def hint_sections():
    bot_res = res_mod.format_res(*res_mod.BOT_RESOLUTION)
    return [
        ("General", [
            "F5 stops the bot (event bot or Scrap Bot) from anywhere, even while the game has focus.",
            "F4 switches between the event bot and the Scrap Bot from anywhere: the one running is stopped and the "
            "other started (nothing running: the event bot starts).",
            "F7 pauses / resumes the bot (the Pause bot button does the same). Paused, the bot sends no key or mouse "
            "press and reads no screen, a key it was holding down is let go at once, and the Control Terminal comes to the "
            "front (so your next keys don't go into the game; F5 does the same). Resume carries on from "
            "whatever is on screen then, so you can take the game over for a moment. Scan emote wheel is greyed out "
            "while paused (a scan needs to press keys).",
            f"F6 switches the open game between Bot Resolution ({bot_res}) and your Player Resolution. Works any "
            "time without restarting the game, so you keep your server queue spot. It only stretches the game "
            "WINDOW: it does not change the resolution the game renders at.",
            "Rabbit Status (between Resolution and Stop bot): the starred friend, [Online] / [Offline] / "
            "[Visiting Private] and what the bot is doing about him: [Joining] / [In Server] / [Elsewhere] / "
            "[Finding] / [Waiting]. The last status stays up after the bot stops.",
            "The bot can't read the screen at Player Resolution. If you're taking over, press F5 first, then F6.",
            "Start Bot / Start Scrap Bot don't restart an open game; they just switch the window to Bot Resolution.",
            "Player Resolution, Event Priority, Friends and the Scrap Bot settings lock while a bot runs. "
            "Press F5 to change them.",
        ]),
        ("Event bot", [
            "Drag Event Priority rows to choose which event types the bot joins first.",
            "The HUD team panel title (HUNTING TEAM, EVENT TEAM ...) is ignored: a Hunting Team is not a Head Hunt.",
            "'Your Survival Tent could not be placed' -> Stay On This World + Enter. 'Leave your current team?' -> "
            "Yes + Enter. The bot checks the right choice is highlighted before pressing Enter.",
            "Session Stats: 'No result' = joined, but no completed / failed banner was seen (left early, or "
            "missed). Stats reset every time the bot starts; the run before shows underneath, greyed, as 'Last session' "
            "(a run that joined nothing doesn't replace it).",
            "If the bot finds itself in a workbench menu (scrap / craft), it closes it (TAB, then Esc) and carries "
            "on as normal.",
            "'You are too close to fast travel': the bot OKs it, treats that event as joined (you are already there) "
            "and won't try to travel to it again for 15 min (2 min for a seasonal event), or until it travels "
            "somewhere else. An event whose join keeps leaving the map open 3 times is treated the same way.",
            "S.C.O.R.E. booster: the bot reads the boost timer off the map. With 1 minute left (or no boost running) "
            "it presses V, then M on the Seasons screen, and Yes. [Score Boost Active] (time left) / [Need More Boosts] "
            "next to Hints shows what it last saw. The USE BOOSTERS tickbox beside it turns using boosters on or off, even "
            "while the bot runs: off, it still reads the timer but never presses a booster.",
            "Display colour (Configuration tab): pick a preset or mix your own with the R / G / B sliders, like the "
            "Pip-Boy. Everything but Vault-Tec turns the whole panel, pictures included, into one colour.",
            "Current Action (under the buttons) shows what the bot is doing now: level colour, then the action. "
            "The full detail is still in fo76bot.log.",
        ]),
        ("Friends", [
            "\u2605 = join first (the higher one in the list wins; one already in your server means stay). "
            "\u2665 = when no \u2605 friend is online, join a \u2665 friend before anyone else.",
            "Pictures\u2026 (or a friend's \u25a3): drop crops of their Friends-list row and Confirm. The bot then "
            "checks that starred friend by picture, like +Homelander.",
            "FOLLOW FROM MAIN MENU? (the ON / OFF switch on the top \u2605 friend): ON = on the main menu the bot "
            "opens the social menu (Ctrl+Tab) and joins him if he's Online, instead of PLAY / Adventure. Not online: "
            "PLAY as usual (looked for again a minute later).",
            "When a \u2665 or a \u2605 friend joins your team, the bot does the heart emote, then the robot emote. "
            "One who is already in the party when the bot starts gets the heart and robot too.",
            "Emotes box: the bot learns YOUR emote wheel (by itself when there's nothing to join, or Scan emote "
            "wheel), then you pick by picture which emote it says for an event completed (several = random), "
            "special events (Mischief Night -> Werewolf), Party Favor and friends joining. The smiley on a friend's "
            "row gives that friend their own emote.",
            "+Homelander is checked from saved images. Other starred names are read off the list, so those checks "
            "take a few seconds longer.",
        ]),
        ("Scrap Bot", [
            "Press F5, then Start Scrap Bot. Not at a workbench? It fast travels to the Whitespring Mall with "
            "UniMap and walks to the power armor station. If it can't get there, the event bot runs instead.",
            "It goes Armor, then Weapons (then Apparel if ticked), puts the list in your Sort order and skips locked "
            "items, the Do Not Scrap list and your Mods to skip.",
            "Sort order: Auto (the default) sorts by Weight, heaviest first, while you carry more than 1799 (the "
            "first number of 1799/380 under the item list; change the limit in the box), so the weight drops "
            "fastest, and by Lock otherwise. Lock, Weight, Stack weight, Value or Plain SORT can be forced.",
            "When only those are left it closes the menu and starts the event bot with the panel's settings. "
            "If you stop it with F5 the event bot is NOT started.",
            "Mods to skip: items whose name STARTS with one of these (Adrenal, Hunter's ...) are never scrapped. "
            "Commas add several at once; double-click or Delete removes.",
            "Edit list\u2026 opens do_not_scrap.json: \"add\" = always protect, \"remove\" = scrap even if a "
            "downloaded list protects it.",
            "Every item is checked again by the name in the SCRAP THIS ITEM? box before Space) SCRAP; protected "
            "ones get Tab) CANCEL. A box already open (from before) is decided the same way first.",
            "Auto Scrap Bot: while the event bot runs, a \u2605 friend read as private / offline starts the Scrap Bot "
            "(with these tabs and lists). It looks for him after the Whitespring Mall load, at every walk "
            "checkpoint and every 7 s while scrapping. Online = it stops and joins him; in your server = it stops. "
            "Then events as normal until he is away again (or an hour has passed). No tabs ticked = off.",
        ]),
        ("Background Mode", [
            "Configuration > Background Mode > Run in the background: the bot captures the game window itself, so "
            "it still sees the game behind your other windows. Keep using the PC while it plays.",
            "Don't minimize the game: a minimized game stops drawing. Let it sit behind your windows, or give it "
            "its own spot with Pick area (drag the 1280x800 frame anywhere, any monitor).",
            "The game gets the focus only after you've left the keyboard and mouse alone for the idle time "
            "(10 s by default), and your window gets it back as soon as the bot is done.",
            "Move the mouse or press a key while the game is in front and it steps aside like Alt+Tab: your cursor "
            "is free to leave the game window, nothing to Alt+Tab yourself. The bot carries on after the idle time. "
            "Paused (F7), it leaves the game alone.",
            "Test: what the bot sees shows the captured game window. Pure black = install "
            "Windows Graphics Capture support (pip install windows-capture) and test again.",
            "Pick window: click the game window if it has another title (a second install). Default = "
            "Fallout76 / Project76.",
        ]),
    ]


class HintsPanel:
    """Hints in a side window docked to the Control Panel's right edge (left edge if there is no room)."""
    WIDTH = 400

    def __init__(self, root, button):
        self.root, self.button, self.win = root, button, None
        root._john76_hints = self     # the window's newest panel (it is rebuilt on a colour change)
        if not getattr(root, "_john76_hints_bound", False):   # one binding per window, not one per rebuild
            root._john76_hints_bound = True
            root.bind("<Configure>", lambda e: root._john76_hints._place() if e.widget is root else None, add="+")

    def toggle(self):
        if self.win and self.win.winfo_exists():
            self.close()
        else:
            self.open()

    def open(self):
        self.win = tk.Toplevel(self.root, bg=T.P["bg"])
        self.win.title("Hints")
        self.win.transient(self.root)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.win.bind("<Escape>", lambda e: self.close())
        T.dark_title_bar(self.win)
        panel = T.Panel(self.win, "Field manual", padx=4, pady=6)
        panel.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        text = tk.Text(panel.body, wrap="word", relief="flat", bg=T.P["panel"], fg=T.P["cream"],
                       font=T.FONT["body"], padx=8, pady=2, cursor="arrow", highlightthickness=0, bd=0,
                       spacing1=1, spacing3=2)
        sb = T.Scrollbar(panel.body, orient="vertical", command=text.yview)
        text.config(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        text.tag_configure("head", font=T.FONT["h"], foreground=T.P["gold"], spacing1=12, spacing3=5)
        text.tag_configure("bullet", foreground=T.P["gold_dim"])
        text.tag_configure("item", lmargin1=4, lmargin2=18, spacing3=6, foreground=T.P["cream"])
        for title, items in hint_sections():
            text.insert("end", title.upper() + "\n", "head")
            for item in items:
                text.insert("end", "▪  ", ("item", "bullet"))
                text.insert("end", item + "\n", "item")
        text.config(state=tk.DISABLED)
        self.button.config(text="Hide hints")
        self._place()

    def close(self):
        if self.win and self.win.winfo_exists():
            self.win.destroy()
        self.win = None
        self.button.config(text="Hints")

    def _place(self):
        """Follow the main window (once per burst of moves: dragging sends dozens a second)."""
        if not (self.win and self.win.winfo_exists()) or getattr(self, "_place_due", False):
            return
        self._place_due = True
        self.root.after_idle(self._do_place)

    def _do_place(self):
        self._place_due = False
        if not (self.win and self.win.winfo_exists()):
            return
        x = self.root.winfo_rootx() + self.root.winfo_width() + 8
        if x + self.WIDTH > self.root.winfo_screenwidth():
            x = max(0, self.root.winfo_rootx() - self.WIDTH - 16)
        y = self.root.winfo_rooty()
        self.win.geometry(f"{self.WIDTH}x{max(300, self.root.winfo_height())}+{x}+{y}")


# --- Current Action box ---
class ActionPane(T.Panel):
    """
    The bot's current action on top (bright), the few before it underneath (dimmed). Each line: the level
    (INFO / WARNING / ERROR ...) in its colour, then the action, already summarised by the bot (live_status.py).
    The event the bot last loaded into sits on the right of the title strip.
    """
    HISTORY = 4      # lines shown: the current one + 3 before it

    def __init__(self, master):
        super().__init__(master, text="Current action", padx=10, pady=6)
        self.LEVEL_COLORS = {"DEBUG": T.P["muted"], "INFO": T.P["blue"], "WARNING": T.P["amber"],
                             "ERROR": T.P["red"], "CRITICAL": T.mix(T.P["red"], "#D46BFF", 0.5)}
        self.event_lbl = tk.Label(self.head_right, text="", font=T.FONT["body_b"], bg=T.P["header"],
                                  fg=T.P["gold"])
        self.event_lbl.pack(side="right")
        self.text = tk.Text(self.body, height=self.HISTORY, wrap="none", relief="flat", font=T.FONT["body"],
                            bg=T.P["panel"], fg=T.P["cream"], cursor="arrow", padx=0, pady=0,
                            highlightthickness=0, bd=0, spacing1=1, spacing3=1)
        self.text.pack(fill=tk.X, expand=True)
        for lvl, color in self.LEVEL_COLORS.items():
            self.text.tag_configure(f"lvl_{lvl}", foreground=color, font=T.FONT["mono_b"])
            self.text.tag_configure(f"old_{lvl}", foreground=T.P["muted"], font=T.FONT["mono"])
        self.text.tag_configure("now", font=T.FONT["body_b"], foreground=T.P["cream"])
        self.text.tag_configure("old", foreground=T.P["cream_dim"])
        self.text.tag_configure("idle", foreground=T.P["muted"])
        self.lines = list(live_state["lines"])   # [(level, text)], newest last (kept across a rebuild)
        self._running = None
        self._render()

    def push(self, level, text):
        level = str(level or "INFO").upper()
        if self.lines and self.lines[-1] == (level, text):
            return
        self.lines = (self.lines + [(level, text)])[-self.HISTORY:]
        live_state["lines"] = list(self.lines)
        self._render()

    def set_event(self, name, label=""):
        """The event the bot last loaded into (from the loading screen card / the join), right of the title."""
        live_state["event"] = (name, label) if name else None
        self.event_lbl.config(text=(f"{name}  ({label.lower()})" if label else name) if name else "")

    def set_running(self, running):
        if running == self._running:
            return
        self._running = running
        if not running:
            self.set_event(None)
        if not running and self.lines and self.lines[-1] != ("INFO", "Bot is not running."):
            self.lines = (self.lines + [("INFO", "Bot is not running.")])[-self.HISTORY:]
            live_state["lines"] = list(self.lines)
        self._render()

    def _render(self):
        t = self.text
        t.config(state=tk.NORMAL)
        t.delete("1.0", "end")
        if not self.lines:
            t.insert("end", "Nothing yet. Start the event bot or the Scrap Bot and its actions show here.", "idle")
        for i, (level, msg) in enumerate(reversed(self.lines)):
            lvl = level if level in self.LEVEL_COLORS else "INFO"
            if i:
                t.insert("end", "\n")
            t.insert("end", f"{level:<8}", (f"lvl_{lvl}" if i == 0 else f"old_{lvl}"))
            t.insert("end", " " + msg, "now" if i == 0 else "old")
        t.config(state=tk.DISABLED)


USE_BOOSTERS_KEY = "use_boosters"   # config.json: the header tickbox (score_boost.CONFIG_KEY reads the same key)


class HeaderBand(tk.Canvas):
    """
    The product band across the top: Vault blue, the gear emblem, the name, and on the right what the bot is doing
    (STANDBY / EVENT BOT RUNNING / SCRAP BOT RUNNING), the S.C.O.R.E. badge and the Hints button.
    """
    HEIGHT = 86

    def __init__(self, master):
        super().__init__(master, height=self.HEIGHT, bg=T.P["blue_band"], highlightthickness=0, bd=0)
        self.state_text, self.state_on = "STANDBY", False
        self.boost_text, self.boost_color = "", T.P["cream_dim"]
        self.use_boosters = load_config().get(USE_BOOSTERS_KEY, True) is not False   # the tickbox next to it
        self._pulse = 0
        self.right = tk.Frame(self, bg=T.P["blue_deep"])
        self.hints_btn = T.Button(self.right, "Hints", kind="default", key="H", small=True, height=26,
                                  bg=T.P["blue_deep"])
        self.hints_btn.pack(side="right")
        self._drawn_w, self._redraw_id = None, None
        self.bind("<Configure>", self._on_configure)
        self.after(600, self._tick)

    def _on_configure(self, e):
        """Redraw once the width stops changing (a drag sends dozens of these; the band is ~90 canvas items)."""
        if e.width == self._drawn_w:
            return
        if self._redraw_id:
            self.after_cancel(self._redraw_id)
        self._redraw_id = self.after(60, self.draw)

    def set_state(self, text, on):
        if (text, on) != (self.state_text, self.state_on):
            self.state_text, self.state_on = text, on
            self.draw()

    def set_boost(self, text, color):
        self.boost_text, self.boost_color = text, color
        self.draw()

    def toggle_boosters(self, _e=None):
        """The "Use boosters" tickbox: saved at once; the running bot picks it up within a couple of seconds."""
        self.use_boosters = not self.use_boosters
        save_config_value(USE_BOOSTERS_KEY, self.use_boosters)
        self.draw()

    def _tick(self):
        """The status light breathes while a bot runs; nothing moves otherwise."""
        if not self.winfo_exists():
            return
        if self.state_on:
            self._pulse = (self._pulse + 1) % 12
            lit = self._pulse < 7
            self.itemconfigure("light", fill=T.P["gold"] if lit else T.P["gold_dim"])
        self.after(140, self._tick)

    def draw(self):
        self._redraw_id = None
        if not self.winfo_exists():
            return
        self.delete("all")
        self._drawn_w = self.winfo_width()
        w, h = max(self.winfo_width(), 400), self.HEIGHT
        top, bot = T.P["blue_band"], T.P["blue_deep"]
        mix = lambda a, b, t: "#" + "".join(f"{int(int(a[i:i + 2], 16) * (1 - t) + int(b[i:i + 2], 16) * t):02x}"
                                           for i in (1, 3, 5))
        for y in range(0, h, 2):
            self.create_rectangle(0, y, w, y + 2, fill=mix(top, bot, y / h), outline="")
        # the gold rule the band sits on, and a thin cream line above it
        self.create_rectangle(0, h - 3, w, h, fill=T.P["gold"], outline="")
        self.create_line(0, h - 5, w, h - 5, fill=mix(T.P["cream"], bot, 0.75))
        emblem = T.brand_image("emblem", height=60)      # your own picture in src/brand/, else the drawn gear
        if emblem:
            self.create_image(46, h / 2 - 2, image=emblem)
        else:
            T.draw_emblem(self, 46, h / 2 - 2, 27)
        self.create_text(88, h / 2 - 12, text="JOHN76", font=T.FONT["brand"], fill=T.P["cream"], anchor="w")
        x = 88 + T.FONT["brand"].measure("JOHN76") + 10
        self.create_text(x, h / 2 - 9, text="CONTROL TERMINAL", font=T.FONT["h"], fill=T.P["gold"], anchor="w")
        self.create_text(89, h / 2 + 15, text="Automated events, scrapping and S.C.O.R.E. boosts for Fallout 76",
                         font=T.FONT["brand_sub"], fill=mix(T.P["cream"], bot, 0.25), anchor="w")
        # right side: status light + state, boost badge under it, Hints button
        rx = w - 20
        logo = T.brand_image("logo", height=60)        # maker's mark between the name and the status
        if logo:
            self.create_image(rx - 300, h / 2 - 2, image=logo, anchor="e")
        self.create_window(rx, 18, window=self.right, anchor="ne")
        sx = rx - self.hints_btn.winfo_reqwidth() - 22
        light = T.P["gold"] if self.state_on else T.P["muted"]
        self.create_oval(sx - 9, 24, sx - 1, 32, fill=light, outline="", tags="light")
        self.create_text(sx - 16, 28, text=self.state_text, font=T.FONT["body_b"],
                         fill=T.P["cream"] if self.state_on else T.P["cream_dim"], anchor="e")
        badge_w = T.FONT["body_b"].measure(self.boost_text) if self.boost_text else 0
        if self.boost_text:
            self.create_text(rx, 60, text=self.boost_text, font=T.FONT["body_b"], fill=self.boost_color, anchor="e")
        self._draw_booster_tickbox(rx, badge_w, left_limit=89 + T.FONT["brand_sub"].measure(
            "Automated events, scrapping and S.C.O.R.E. boosts for Fallout 76") + 24)

    def _draw_booster_tickbox(self, rx, badge_w, left_limit):
        """[x] USE BOOSTERS, just left of the boost readout (on the line under it when the window is too narrow)."""
        label = "USE BOOSTERS"
        font = T.FONT["button_s"]
        box = 14
        total = box + 6 + font.measure(label)
        gap = 16 if badge_w else 0
        if rx - badge_w - gap - total >= left_limit:
            x1, cy = rx - badge_w - gap, 60
        else:
            x1, cy = rx, 75
        x0 = x1 - total
        on = self.use_boosters
        col = T.P["gold"] if on else T.P["cream_dim"]
        self.create_rectangle(x0, cy - box / 2, x0 + box, cy + box / 2, outline=col, width=2,
                              fill=T.P["gold"] if on else T.P["blue_deep"], tags="boostchk")
        if on:   # the tick, dark on the gold
            self.create_line(x0 + 3, cy, x0 + 6, cy + 3, x0 + 11, cy - 3, fill=T.P["blue_deep"], width=2,
                             tags="boostchk")
        self.create_text(x0 + box + 6, cy, text=label, font=font, anchor="w",
                         fill=T.P["cream"] if on else T.P["cream_dim"], tags="boostchk")
        self.create_rectangle(x0 - 4, cy - 10, x1 + 4, cy + 10, outline="", fill="", tags="boostchk")  # whole click area
        self.tag_bind("boostchk", "<Button-1>", self.toggle_boosters)
        self.tag_bind("boostchk", "<Enter>", lambda e: self.config(cursor="hand2"))
        self.tag_bind("boostchk", "<Leave>", lambda e: self.config(cursor=""))


class Field(tk.Frame):
    """One Configuration row: label, path field, Browse button."""

    def __init__(self, master, label, var, browse=None, tip=None):
        super().__init__(master, bg=T.P["panel"])
        lbl = T.label(self, label, role="body", fg=T.P["cream_dim"], width=17, anchor="w")
        lbl.pack(side="left")
        self.entry = T.Entry(self, textvariable=var)
        self.entry.pack(side="left", fill="x", expand=True, ipady=3)
        if browse:
            T.Button(self, "Browse", command=browse, small=True, height=26).pack(side="left", padx=(6, 0))
        if tip:
            T.Tooltip(lbl, tip)


class TabStrip(tk.Frame):
    """
    The game's menu tabs: Z) on the left, C) on the right, the open tab boxed in yellow. Z / C (outside a text
    field) and clicks switch tabs.
    """

    def __init__(self, master, names, on_select):
        super().__init__(master, bg=T.P["bg"])
        self.names, self.on_select, self.current = names, on_select, 0
        self.labels = []
        T.label(self, "Z)", role="small", fg=T.P["gold_dim"], bg=T.P["bg"]).pack(side="left", padx=(2, 10))
        for i, n in enumerate(names):
            lbl = tk.Label(self, text=n.upper(), font=T.FONT["h"], bg=T.P["bg"], fg=T.P["cream_dim"], padx=12,
                           pady=4, cursor="hand2")
            lbl.pack(side="left", padx=1)
            lbl.bind("<Button-1>", lambda e, i=i: self.select(i))
            lbl.bind("<Enter>", lambda e, i=i: self._hover(i, True))
            lbl.bind("<Leave>", lambda e, i=i: self._hover(i, False))
            self.labels.append(lbl)
        T.label(self, "C)", role="small", fg=T.P["gold_dim"], bg=T.P["bg"]).pack(side="left", padx=(10, 0))
        self.paint()

    def _hover(self, i, on):
        if i != self.current:
            self.labels[i].config(fg=T.P["cream"] if on else T.P["cream_dim"])

    def paint(self):
        for i, lbl in enumerate(self.labels):
            sel = i == self.current
            lbl.config(bg=T.P["gold"] if sel else T.P["bg"], fg=T.P["ink"] if sel else T.P["cream_dim"])

    def select(self, i):
        self.current = i % len(self.names)
        self.paint()
        self.on_select(self.current)

    def step(self, d):
        self.select(self.current + d)


class StatusLabel(tk.Label):
    """The footer status line. The rest of the panel writes 'Status: ...'; the footer shows the message itself."""

    def configure(self, cnf=None, **kw):
        kw = dict(cnf or {}, **kw)
        if "text" in kw and isinstance(kw["text"], str) and kw["text"].startswith("Status: "):
            kw["text"] = kw["text"][len("Status: "):]
        return tk.Label.configure(self, **kw)

    config = configure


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
WINDOW_KEY = "window"     # config.json: {"x", "y", "w", "h", "zoomed"} from the last time it was closed / moved
FRAME_EXTRA = 40          # the title bar and borders Windows adds round the window's inside size
MIN_WINDOW = (720, 480)   # the window can be dragged this small (the panel scrolls); it opens big enough for every tab


def _parse_geometry(text):
    """'1040x964+120+-8' -> (1040, 964, 120, -8), or None."""
    import re
    m = re.match(r"^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$", str(text).strip())
    return tuple(int(v) for v in m.groups()) if m else None


def _work_area_at(root, x, y):
    """Work area (left, top, right, bottom: the monitor minus its taskbar) of the monitor that has the point
    (x, y) on it, or None if no monitor does (it was unplugged since). Without Windows: the whole screen."""
    try:
        import win32api, win32con
        mon = win32api.MonitorFromPoint((int(x), int(y)), getattr(win32con, "MONITOR_DEFAULTTONULL", 0))
        if not mon:
            return None
        area = tuple(int(v) for v in win32api.GetMonitorInfo(mon)["Work"])
        if len(area) == 4 and area[2] > area[0] and area[3] > area[1]:
            return area
    except Exception:
        pass
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    return (0, 0, sw, sh) if 0 <= x < sw and 0 <= y < sh else None


def _primary_work_area(root):
    try:
        area = tuple(int(v) for v in res_mod._work_area())
        if len(area) == 4 and area[2] > area[0] and area[3] > area[1]:
            return area
    except Exception:
        pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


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


def place_window(root, need_w, need_h, roomy_h):
    """
    Size and place the window when it first opens. Never smaller than the tallest tab needs (need_w x need_h;
    roomy_h = with every optional section open, aimed for when the screen has room), and back where it was last
    time if that spot is still on a monitor, else centred on the main monitor. Kept inside that monitor.
    """
    saved = load_config().get(WINDOW_KEY)
    saved = saved if isinstance(saved, dict) else {}
    try:
        sx, sy = int(saved["x"]), int(saved["y"])
        area = _work_area_at(root, sx + 80, sy + 12)       # the title bar's spot must be on a monitor
    except (KeyError, TypeError, ValueError):
        sx = sy = None
        area = None
    if area is None:
        sx = sy = None
        area = _primary_work_area(root)
    left, top, right, bottom = area
    max_w, max_h = right - left - 16, bottom - top - FRAME_EXTRA
    w = max(need_w + 48, 1040)
    h = max(roomy_h + 16, need_h)
    try:
        w, h = max(w, int(saved.get("w", 0))), max(h, int(saved.get("h", 0)))
    except (TypeError, ValueError):
        pass
    w, h = min(w, max_w), min(h, max_h)
    if sx is None:
        sx, sy = left + (right - left - w) // 2, top + max(0, (bottom - top - h - FRAME_EXTRA) // 2)
    sx = min(max(sx, left), right - w - 8)              # pulled fully onto that monitor
    sy = min(max(sy, top), bottom - h - FRAME_EXTRA)
    root.minsize(min(need_w, max_w, MIN_WINDOW[0]), min(need_h, max_h, MIN_WINDOW[1]))
    root.geometry(f"{w}x{h}+{sx}+{sy}")
    if saved.get("zoomed"):
        try:
            root.state("zoomed")
        except tk.TclError:
            pass


def keep_window_fitting(root, need_w, need_h):
    """After a section opens (or the window is rebuilt): grow the window if what it shows no longer fits."""
    try:
        if root.state() != "normal":
            return
        root.update_idletasks()
        g = _parse_geometry(root.geometry())
        if not g:
            return
        w, h, x, y = g
        area = _work_area_at(root, x + 80, y + 12) or _primary_work_area(root)
        max_w, max_h = area[2] - area[0] - 16, area[3] - area[1] - FRAME_EXTRA
        nw, nh = min(max(w, need_w), max_w), min(max(h, need_h), max_h)
        root.minsize(min(need_w, max_w, MIN_WINDOW[0]), min(need_h, max_h, MIN_WINDOW[1]))
        if (nw, nh) != (w, h):
            y = min(y, area[3] - nh - FRAME_EXTRA)
            x = min(x, area[2] - nw - 8)
            root.geometry(f"{nw}x{nh}+{max(x, area[0])}+{max(y, area[1])}")
    except Exception:
        pass


def _watch_window_moves(root):
    """Save the window's place a moment after it stops moving / resizing (once per window, not per rebuild)."""
    if getattr(root, "_john76_watching", False):
        return
    root._john76_watching = True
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


# --- Friends that ship with a version: added ONCE to a list the player already saved ---
SHIPPED_FRIENDS = [{"name": "+LuxDafuqs", "star": True, "heart": True}]    # new in v1.05
SHIPPED_FRIENDS_KEY = "shipped_friends_added"   # config.json: which of them were already offered (never re-added)


def add_shipped_friends(saved):
    """A saved friends list gets each SHIPPED_FRIENDS entry once (starred / hearted as shipped), unless it is already
    in the list. After that the player's choice stands: remove or change one and it is not put back. No saved list
    yet (None): the defaults apply and the entries are just marked as offered."""
    try:
        cfg = load_config()
        done = [str(n) for n in (cfg.get(SHIPPED_FRIENDS_KEY) or [])]
        todo = [f for f in SHIPPED_FRIENDS if friend_images.norm(f["name"]) not in done]
        if not todo:
            return saved
        if isinstance(saved, list):
            saved = [dict(f) for f in saved if isinstance(f, dict)]
            have = {friend_images.norm(f.get("name", "")) for f in saved}
            for f in todo:
                if friend_images.norm(f["name"]) not in have:
                    saved.append(dict(f))
            save_config_value("friends", saved)
        save_config_value(SHIPPED_FRIENDS_KEY, done + [friend_images.norm(f["name"]) for f in todo])
    except Exception as e:
        print(f"Could not add the shipped friends: {e}")
    return saved


def event_stats_import():
    """Background, once per start: earlier sessions kept by other John76 folders (older versions unpacked
    elsewhere, this folder from before v1.14) go into the per-user archive the Session Stats box reads."""
    try:
        import event_stats
        n = event_stats.import_installs()
        if n:
            print(f"Session Stats: {n} earlier session(s) read from John76 folders on this PC.")
    except Exception as e:
        print(f"Session Stats: couldn't read other John76 folders: {e}")


# --- UI Setup ---

def clear_window():
    global root_tk_instance
    if root_tk_instance:
        for widget in root_tk_instance.winfo_children():
            widget.destroy()


def setup_main_app_window(root_window, start_tab=0):
    global status_label_main, bot_process, root_tk_instance, player_resolution_var, start_event_bot_cb, \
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
    root_window.title(f"John76 Control Terminal v{VERSION}")
    first_build = not getattr(root_window, "_john76_placed", False)
    window_need = {"size": (0, 0)}

    # --- Load cache for FilePaths ---
    cached_fp1, cached_fp2, cached_fp3, cached_ini, cached_fp1_sec, cached_use_sec, cached_fp3_sec = get_cached_data()
    
    # Defaults
    fp1_val = cached_fp1 if cached_fp1 else "C:\\Program Files\\Fallout76\\Fallout76.exe"
    fp2_val = cached_fp2 if cached_fp2 else "C:\\Program Files\\Tesseract-OCR\\tesseract.exe"
    user_docs = os.path.expanduser("~\\Documents")
    fp3_val = cached_fp3 if cached_fp3 else os.path.join(user_docs, "My Games", "Fallout 76", "Fallout76Prefs.ini")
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

        if status_label_main: status_label_main.config(text=f"Status: Starting...")
        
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
        # Background Mode: the window goes to the picked Game area instead of the top-left corner.
        background = bg_section.get_settings()
        bot_ini = list(res_mod.BOT_INI_SETTINGS)
        if background.get("enabled") and isinstance(background.get("area"), dict):
            bot_ini[2], bot_ini[3] = int(background["area"]["x"]), int(background["area"]["y"])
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
            # Pass the selected game path as fp1 (the game executable)
            # main(fp2, fp1, fp3, h, w, x, y, fs, bl)
            # The bot values are passed because the game is already set up above; main() closes and relaunches
            # the game whenever these differ from the bot resolution.
            bot_process = multiprocessing.Process(
                target=main, 
                args=(
                    fp2, 
                    game_path_to_use, # Use the selected path
                    ini_path_to_use, # Use the selected INI path 
                    bot_h, bot_w, bot_x, bot_y, bot_fs, bot_bl
                ),
                kwargs={"friends": friends_pane.get_friends(),   # starred / hearted friends from the Friends box
                        # Auto Scrap Bot (starred friend away) uses the Scrap Bot box's settings
                        "scrap": {"tabs": scrap_pane.get_tabs(), "db_url": scrap_db_url(),
                                  "skip_mods": scrap_pane.get_mods(), "sort": scrap_pane.get_sort(),
                                  "weight_limit": scrap_pane.get_weight_limit(),
                                  "lock_in": scrap_pane.get_lock_in()},
                        "live": new_live_queue(),
                        "background": background,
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
                             log=lambda m: logger.info(m)), daemon=True).start()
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
            os.remove(os.path.join(os.path.abspath("."), "scrap_status.json"))   # no stale result from a past run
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
                                                          "live": new_live_queue(),
                                                          "background": bg_section.get_settings()})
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
                with open(os.path.join(os.path.abspath("."), "emote_scan_request.json"), "w") as fh:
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
                                                  kwargs={"background": bg_section.get_settings(),
                                                          "live": new_live_queue()})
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
    root_window._john76_scroller = scroller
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
    saved_friends = add_shipped_friends(load_config().get("friends"))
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

    # Session Stats over High S.C.O.R.E.S, split by a draggable divider: drag it to give High S.C.O.R.E.S more or
    # less room; the bottom of Session Stats sits right on the top of High S.C.O.R.E.S.
    import stats_pane as stats_mod
    from highscores_pane import HighScoresPane
    cfg_now = load_config()
    # The open tab's picture sits at the bottom of the LEFT column, under the page (Scrap Bot, Events, ...), so the
    # right column is all Session Stats + High S.C.O.R.E.S, filling down to the bottom of the window.
    tab_pic = tk.Label(left_col, bg=T.P["bg"], bd=0)
    tab_pic.pack(side=tk.BOTTOM, anchor="s", pady=(10, 0), before=pages)
    # opaqueresize off: dragging moves only the divider line and the panes re-lay out once, on release (the live
    # re-layout of both boxes on every pixel was the flicker).
    split = tk.PanedWindow(right_col, orient=tk.VERTICAL, bg=T.P["bg"], bd=0, sashwidth=7, sashpad=0,
                           sashrelief="flat", opaqueresize=False, showhandle=False)
    split.pack(fill=tk.BOTH, expand=True, anchor="n")
    try:
        split.config(sashcursor="sb_v_double_arrow")
    except tk.TclError:
        pass
    stats_pane = StatsPane(split, is_running=running_now,
                           history=load_config().get("stats_history", stats_mod.DEFAULT_HISTORY),
                           on_history=lambda v: save_config_value("stats_history",
                                                                  stats_mod.parse_history_choice(v)))
    hs_pane = HighScoresPane(split, is_running=running_now, version=VERSION,
                             server=cfg_now.get("highscores_server"), topic=cfg_now.get("highscores_topic"),
                             update_factory=_update_transport,
                             on_board=lambda rows: friends_pane.sync_johns(rows, hs_pane.player.get("id")))
    split.add(stats_pane, stretch="always", minsize=160)
    split.add(hs_pane, stretch="always", minsize=120)
    hs_pane_ref["obj"] = hs_pane
    try:                                  # the scoreboard rides the Overseer's hub (ntfy.sh only as the fallback)
        hs_pane.board.hub, hs_pane.board.hub_is_local = _board_hub()
    except Exception as e:
        print(f"Hub for the board: {e}")

    fit = {"busy": False, "last": None}

    def _fit_split(_e=None):
        import split_fit
        split_fit.fit(split, stats_pane, hs_pane, fit, stats_mod.HIST_VIEW_H)

    def _fit_later(_e=None):
        root_window.after_cancel(fit["job"]) if fit.get("job") else None
        fit["job"] = root_window.after(120, _fit_split)       # debounced: one pass after the layout settles
    split.bind("<Configure>", _fit_later, add="+")
    stats_pane.bind("<Configure>", _fit_later, add="+")
    hs_pane.bind("<Configure>", _fit_later, add="+")

    def _place_sash():
        try:
            saved = load_config().get("stats_split")
            total = split.winfo_height()
            if total > 60:
                y = int(saved) if isinstance(saved, int) else int(total * 0.55)
                split.sash_place(0, 1, max(160, min(total - 120, y)))
        except tk.TclError:
            pass
        _fit_split()

    def _save_sash(_e=None):
        try:
            _fit_split()
            save_config_value("stats_split", int(split.sash_coord(0)[1]))
        except (tk.TclError, IndexError):
            pass
    split.bind("<ButtonRelease-1>", _save_sash, add="+")
    root_window.after(300, _place_sash)
    if not getattr(root_window, "_john76_imported", False):
        root_window._john76_imported = True   # once per start: sessions of other John76 folders / versions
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
          "The game you play. Steam: ...\\steamapps\\common\\Fallout76\\Fallout76.exe").pack(fill=tk.X, pady=3)
    Field(group, "tesseract.exe", filepath2_var, lambda: browse(filepath2_var),
          "Tesseract OCR, which reads the screen. Usually C:\\Program Files\\Tesseract-OCR\\tesseract.exe"
          ).pack(fill=tk.X, pady=3)
    ini_types = (("INI", "*.ini"), ("All", "*.*"))
    Field(group, "Fallout76Prefs.ini", filepath3_var, lambda: browse(filepath3_var, filetypes=ini_types),
          "In Documents\\My Games\\Fallout 76. The bot sets its window size here.").pack(fill=tk.X, pady=3)

    # --- UniMap: "Walk to a scrap bench" needs it, so John checks for it and offers to install it ---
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
    # A silent check once at startup: if the archive is already sitting in Downloads or John's mods folder (an
    # earlier manual download, or one carried over by an update), install it without being asked.
    def auto_unimap():
        st = unimap_install.status(filepath1_var.get(), filepath3_var.get())
        if not st.ok and unimap_install.find_archive():
            ok, text = unimap_install.ensure(filepath1_var.get(), filepath3_var.get(), log=lambda m: None)
            root_window.after(0, refresh_unimap_status)
            if ok:
                logger.info("UniMap: " + text)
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

    # --- Background Mode: the bot plays in the game window while you keep using the PC ---
    T.rule(group, pady=(10, 8))
    saved_bg = load_config().get("background")
    bg_section = BackgroundSection(group, settings=saved_bg if isinstance(saved_bg, dict) else None,
                                   on_change=lambda v: save_config_value("background", v))
    if sys.platform.startswith("linux"):       # it relies on Windows-only tricks: the bot plays in the front
        T.label(group, "Background Mode", role="body_b", anchor="w").pack(fill=tk.X, pady=(0, 4))
        T.note(group, "Windows only. On Linux the game window comes to the front while the bot plays it.",
               wraplength=520).pack(fill=tk.X)
    else:
        bg_section.pack(fill=tk.X)
    bg_section.watch(locked_now)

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
            old = getattr(root_window, "_john76_scroller", None)
            where = old.scroll_state() if old is not None else None   # a new colour must not throw the view to the top
            clear_window()
            setup_main_app_window(root_window, start_tab=3)
            new = getattr(root_window, "_john76_scroller", None)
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
                "emotes": emote_section.get_settings(),
                "background": bg_section.get_settings()}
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
        root_window._john76_placed = True
        if root_window.state() == "withdrawn":
            root_window.deiconify()
    else:
        keep_window_fitting(root_window, need_w, need_h)
    _watch_window_moves(root_window)

    start_global_f5_listener()
    root_window.after(2000, lambda: check_bot_status(gen))
    root_window.after(150, poll_live)
    if first_build:
        start_update_watcher(root_window)      # VaultDwellers apply an Overseer-signed update by themselves
        start_update_notice(root_window)       # ... and see what changed, until they press OK
        resume_after_update(root_window)       # if this start followed an update mid-run, carry on

if __name__ == "__main__":
    multiprocessing.freeze_support()
    if sys.platform.startswith("linux"):
        try:                       # like Windows: the bot process starts fresh (no copy of the panel's X / Tk state)
            multiprocessing.set_start_method("spawn")
        except RuntimeError:
            pass
    root = tk.Tk()
    root.withdraw()            # shown once it is sized and back where it was last time (no jump on screen)
    T.init(root)
    root_tk_instance = root
    if startup_update_check(root):        # a push was missed: it is installed before anything is drawn
        sys.exit(0)
    setup_main_app_window(root)
    root.protocol("WM_DELETE_WINDOW", on_app_closing)
    root.mainloop()
    cleanup()
