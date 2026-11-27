"""
The Control Panel's settings: config.json in the state folder (read, write atomically, damaged files moved aside,
old keys dropped), the saved file paths, and writing the saved display settings back to Fallout76Prefs.ini.
Split out of ui.py.
"""
import json
import logging
import os
import paths
import configparser
CACHE_FILE = paths.state("config.json")


log = logging.getLogger("Brahmin.panel")


def get_cached_data():
    """Reads config.json and returns settings."""
    data = load_config()
    raw_settings = data.get("ini_settings")
    if isinstance(raw_settings, dict):
        # Order matters: height, width, loc_x, loc_y, fullscreen, borderless
        ini_settings = [raw_settings.get(k, 0) for k in ("height", "width", "loc_x", "loc_y", "fullscreen", "borderless")]
    elif isinstance(raw_settings, list):
        ini_settings = raw_settings
    else:
        ini_settings = []
    return (data.get("game_path", ""), data.get("tesseract_path", ""), data.get("ini_path", ""), ini_settings,
            data.get("alt_game_path", ""), data.get("use_alt_config", False), data.get("alt_ini_path", ""))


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
    _write_config(data)


def load_config():
    """config.json as a dict ({} if missing). A file that isn't valid JSON is moved aside, never saved over."""
    try:
        with open(CACHE_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except ValueError as e:
        paths.quarantine(CACHE_FILE, log, e)
        return {}
    except OSError as e:
        log.warning(f"Couldn't read {CACHE_FILE}: {e}")
        return {}
    if not isinstance(data, dict):
        paths.quarantine(CACHE_FILE, log, "not a settings object")
        return {}
    return data


LEGACY_CONFIG_KEYS = ("background", "highscores_server", "highscores_topic", "update_topic", "shipped_friends_added",
                      "stats_split")   # Background Mode, the scoreboard, auto-update, shipped friends, the stats divider


def drop_legacy_config():
    """Remove settings of features that are gone (and the scoreboard's john_id on friends). True if it changed."""
    data = load_config()
    changed = [k for k in LEGACY_CONFIG_KEYS if k in data]
    for k in changed:
        del data[k]
    friends = data.get("friends")
    if isinstance(friends, list):
        for f in friends:
            if isinstance(f, dict) and "john_id" in f:
                del f["john_id"]
                changed.append("john_id")
    if changed:
        _write_config(data)
        log.info(f"Removed old settings from {CACHE_FILE}: {', '.join(sorted(set(changed)))}")
    return bool(changed)


def _write_config(data):
    """config.json, written atomically (the bot reads it while the panel writes)."""
    try:
        paths.write_atomic(CACHE_FILE, json.dumps(data, indent=4))
        return True
    except (OSError, TypeError, ValueError) as e:
        log.error(f"Couldn't save {CACHE_FILE}: {e}")
        return False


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
    _write_config(data)


def reset_ini():
    """Writes the display settings saved in config.json back to the INI file."""
    try:
        data = load_config()
        if not data:
            print(f"Error: {CACHE_FILE} not found or unreadable.")
            return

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
