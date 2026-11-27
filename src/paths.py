"""
Where John76's files live.

    paths.assets("icons", "ok.png")     # shipped, read-only: src/ (icons, brand pictures, seed data)
    paths.state("config.json")          # everything the Control Panel and the bot write

State lives in ~/.local/share/John76/ ($XDG_DATA_HOME/John76; JOHN76_HOME overrides it, e.g. for tests), never in
the code folder, so a git checkout stays clean and an update can replace src/ freely.

migrate() runs once per state folder (the Control Panel calls it at start): files from where older versions kept
them (the John76 folder, src/config.json) are COPIED in, and what is still missing is seeded from src/data/.
Nothing is ever overwritten or deleted.
"""
import os
import shutil

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SRC_DIR)
SEED_DIR = os.path.join(SRC_DIR, "data")
MIGRATED_MARK = ".migrated"

# (path inside the state folder, where older versions kept it, relative to the John76 folder)
LEGACY = [
    ("config.json", "src/config.json"),
    ("event_stats.json", "event_stats.json"),
    ("event_loading_cards.json", "event_loading_cards.json"),
    ("event_priority.json", "event_priority.json"),
    ("do_not_scrap.json", "do_not_scrap.json"),
    ("do_not_scrap_cache.json", "do_not_scrap_cache.json"),
    ("emote_wheel.json", "emote_wheel.json"),
    ("friend_icons", "friend_icons"),
    ("icons/friends", "icons/friends"),
]


def assets(*parts):
    return os.path.join(SRC_DIR, *parts)


def state_dir():
    """The per-user John76 folder (made if missing)."""
    base = os.environ.get("JOHN76_HOME")
    if not base:
        data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
        base = os.path.join(data_home, "John76")
    try:
        os.makedirs(base, exist_ok=True)
    except OSError:
        pass
    return base


def state(*parts):
    return os.path.join(state_dir(), *parts)


def _copy_missing(src, dst):
    """Copy a file, or a folder's files, to dst without replacing anything already there. Returns files copied."""
    if os.path.isfile(src):
        if os.path.exists(dst):
            return 0
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        return 1
    copied = 0
    if os.path.isdir(src):
        for root, _dirs, files in os.walk(src):
            for name in files:
                full = os.path.join(root, name)
                copied += _copy_missing(full, os.path.join(dst, os.path.relpath(full, src)))
    return copied


def migrate(project_dir=PROJECT_DIR, seed_dir=SEED_DIR):
    """Once per state folder: copy older versions' files in, then seed what is still missing. Returns files copied."""
    mark = state(MIGRATED_MARK)
    if os.path.exists(mark):
        return 0
    copied = 0
    for inside, legacy in LEGACY:
        copied += _copy_missing(os.path.join(project_dir, *legacy.split("/")), state(*inside.split("/")))
    if os.path.isdir(seed_dir):
        copied += _copy_missing(seed_dir, state_dir())
    with open(mark, "w", encoding="utf-8") as f:
        f.write("John76 state folder: older files copied in and seeds added once. Delete this file to redo it.\n")
    return copied
