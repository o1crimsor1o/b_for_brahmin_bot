"""
Where B for Brahmin Bot's files live.

    paths.assets("icons", "ok.png")     # shipped, read-only: src/ (icons, brand pictures, seed data)
    paths.state("config.json")          # everything the Control Panel and the bot write

State lives in ~/.local/share/brahmin/ ($XDG_DATA_HOME/brahmin; BRAHMIN_HOME overrides it, e.g. for tests), never in
the code folder, so a git checkout stays clean and an update can replace src/ freely.

migrate() runs once per state folder (the Control Panel calls it at start): files from where older versions kept
them (the app folder, src/config.json) are COPIED in, and what is still missing is seeded from src/data/.
Nothing is ever overwritten or deleted.
"""
import os
import secrets
import shutil
import stat

# The code folder, which also holds every shipped asset. Read-only at runtime.
SRC_DIR = os.path.dirname(os.path.abspath(__file__))
# The checkout (or installed app folder) around src/.
PROJECT_DIR = os.path.dirname(SRC_DIR)
# Starting data copied into a new state folder by migrate().
SEED_DIR = os.path.join(SRC_DIR, "data")
# Empty-ish marker file in the state folder: present once migrate() has run there.
MIGRATED_MARK = ".migrated"

# (path inside the state folder, where older versions kept it, relative to the app folder)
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
    """Path of a shipped, read-only file under src/, e.g. assets("icons", "ok.png")."""
    return os.path.join(SRC_DIR, *parts)


def _home_override():
    """The state folder set through the environment, or None. Tests and a second bot install use it."""
    return os.environ.get("BRAHMIN_HOME") or os.environ.get("JOHN76_HOME")      # JOHN76_HOME: the old name


def state_dir():
    """The per-user folder (made if missing). The first time, the folder older versions used (John76) is renamed."""
    base = _home_override()
    if not base:
        data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
        base = os.path.join(data_home, "brahmin")
        old = os.path.join(data_home, "John76")
        if not os.path.exists(base) and os.path.isdir(old) and not os.path.islink(old):
            try:
                os.rename(old, base)
            except OSError:
                base = old                  # couldn't rename: keep using the old folder
    try:
        os.makedirs(base, exist_ok=True)
    except OSError:
        pass
    return base


def state(*parts):
    """Path of a file the app writes, inside the state folder. The folder is made; parents inside it are not."""
    return os.path.join(state_dir(), *parts)


class UnsafeDirError(OSError):
    """A folder that is not ours alone (a symlink, someone else's, or readable / writable by others)."""


def _private_dir(path):
    """Make `path` (mode 0700) if it is missing, and make sure it is a real folder that only this user can use.

    A folder of ours that others could read is tightened to 0700. Returns `path`.

    Raises:
        UnsafeDirError: it is a symlink or file, or belongs to another user.
    """
    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        pass
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode):
        raise UnsafeDirError(f"{path} is not a folder (a symlink or a file)")
    if st.st_uid != os.getuid():
        raise UnsafeDirError(f"{path} belongs to another user")
    if st.st_mode & 0o077:
        os.chmod(path, 0o700)
    return path


def runtime_dir():
    """
    A folder only this user can read or write, for what the Control Panel and the bot hand each other while running
    (the pause flag, settings changed while paused): $XDG_RUNTIME_DIR/brahmin (per user, cleared at logout), else
    <state folder>/run. Never the shared /tmp, where another user could pause the bot or plant the files.
    """
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    if xdg and not _home_override():
        try:
            st = os.stat(xdg)
            if stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077:
                return _private_dir(os.path.join(xdg, "brahmin"))
        except OSError:
            pass
    return _private_dir(state("run"))


def runtime(*parts):
    """Path of a hand-over file inside runtime_dir(). Raises UnsafeDirError when that folder isn't private."""
    return os.path.join(runtime_dir(), *parts)


def write_private(path, text):
    """Write a file (mode 0600) atomically: a temp file next to it, then a rename. Never follows a symlink.

    Raises OSError when it can't be written; the temp file is removed and the old file is untouched.
    """
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_private(path):
    """A file's text, refusing to follow a symlink. Raises OSError if it is missing, unreadable or a symlink."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "r", encoding="utf-8") as f:
        return f.read()


def write_atomic(path, text):
    """Write a text file atomically (a temp file next to it, then a rename): a reader never sees half of it, and a crash
    mid-write leaves the old file whole. Raises OSError when it can't be written.
    """
    write_atomic_bytes(path, text.encode("utf-8"))


def write_atomic_bytes(path, data, mode=0o644):
    """write_atomic for bytes, written exactly as given. The temp file is new (never an existing file or a symlink
    planted in its place) and on disk before the rename, so a crash leaves the old file or the new one, whole."""
    tmp = f"{path}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def quarantine(path, log=None, why=""):
    """Move an unreadable file aside (<name>.corrupt-<time>) so nothing saves over it. Returns the new path or None."""
    import time
    dst = f"{path}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}"
    try:
        os.replace(path, dst)
    except OSError:
        return None
    if log:
        log.warning(f"{os.path.basename(path)} couldn't be read ({why}); kept as {os.path.basename(dst)}, "
                    "starting from defaults.")
    return dst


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
        f.write("B for Brahmin Bot state folder: older files copied in and seeds added once. Delete this file to redo it.\n")
    return copied
