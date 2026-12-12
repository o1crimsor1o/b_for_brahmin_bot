"""
The game's Fallout76Custom.ini (Project76Custom.ini on Game Pass) while the bot runs: Prep puts in the bot's own
(UniMap only), Restore puts back exactly the file you had before. Start does a Prep by itself.

    custom_ini.state(prefs, exe)     -> State: "prepped" / "own" / "none" / "unknown", and what Restore would do
    custom_ini.prep(prefs, exe)      -> (ini, backup or None, changed?)
    custom_ini.restore(prefs, exe)   -> (ini, the backup put back, or None when there was no file before)

Nothing here can lose your file or write somewhere else:
  * Your file is kept before the bot's goes in, and backups are never deleted: the first as <ini>.brahminbak (an
    older <ini>.john76bak counts), a later different one as <ini>.brahminbak-<time>.
  * Prep records which backup holds the file it replaced, with its SHA-256, in custom_ini.json in the state folder.
    Restore only puts back that backup, only if it still has that content, and only from a backup file beside the
    ini (the name must be one of the above; a symlink is refused).
  * Restore only replaces the bot's own file: a Custom.ini you edited since is left as it is.
  * Every write is atomic (paths.write_atomic_bytes), files larger than MAX_BYTES are never read or written, and
    no folder is created: the ini lives beside a Fallout76Prefs.ini that must exist.
"""
import hashlib
import json
import logging
import os
import re
import time
from dataclasses import dataclass

import paths
import unimap_install

# The panel's log: this module runs in the Control Panel, not in the bot.
log = logging.getLogger("Fo76Bot")

# The whole of the bot's own Custom.ini, line by line.
LINES = ("[Archive]", "bInvalidateOlderFiles=1",
         f"{unimap_install.INI_KEY}={','.join(unimap_install.BA2S)}")
# Prep's note for Restore, in the state folder.
STATE_FILE = "custom_ini.json"
# Suffix of the first backup; a later one adds "-<time>".
BACKUP = ".brahminbak"
# Suffix John76 used. Still accepted as a backup.
OLD_BACKUP = ".john76bak"
MAX_BYTES = 1 << 20          # a Custom.ini is a few lines: anything near this is not one


class Refused(Exception):
    """Restore / Prep didn't touch anything; the message says why."""


@dataclass
class State:
    """What the game's Custom.ini is right now, for the panel and the health check."""
    kind: str                # prepped / own / none / unknown
    # Its real path, or None when it couldn't be worked out.
    ini: str | None
    text: str                # one line for the panel and the health check
    # True if restore() would go through.
    can_restore: bool = False


def bot_bytes():
    """The exact bytes of the bot's Custom.ini; the file counts as prepped only when it matches them."""
    return ("\r\n".join(LINES) + "\r\n").encode("ascii")


def _sha(data):
    """Hex SHA-256 of `data`."""
    return hashlib.sha256(data).hexdigest()


def locate(prefs, exe=None):
    """The real path of the game's Custom.ini (symlinks resolved), beside an existing Fallout76Prefs.ini.

    Raises Refused when the prefs path isn't set or its folder is missing.
    """
    ini = unimap_install.custom_ini_path(prefs, exe)
    if not ini:
        raise Refused("the Fallout76Prefs.ini path isn't set (Configuration tab)")
    folder = os.path.dirname(ini)
    if not os.path.isdir(folder):
        raise Refused(f"the game's settings folder isn't there: {folder}")
    return os.path.join(os.path.realpath(folder), os.path.basename(ini))


def _read(path):
    """A file's bytes (None if it isn't there), never through a symlink, never more than MAX_BYTES."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    except OSError as e:
        if os.path.islink(path):
            raise Refused(f"{os.path.basename(path)} is a symlink; left alone") from e
        raise
    with os.fdopen(fd, "rb") as f:
        data = f.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise Refused(f"{os.path.basename(path)} is too big to be a Custom.ini; left alone")
    return data


def _backups(ini):
    """The backup files beside the ini, oldest name first (never a symlink)."""
    folder, base = os.path.split(ini)
    rx = _backup_name(base)
    names = sorted(n for n in os.listdir(folder) if rx.fullmatch(n))
    return [os.path.join(folder, n) for n in names if not os.path.islink(os.path.join(folder, n))]


def _backup_name(base):
    """Pattern that matches the full names this module gives to backups of `base`, and nothing else."""
    return re.compile(re.escape(base) + r"(?:\.brahminbak(?:-\d{8}-\d{6})?|\.john76bak)")


def _keep_copy(ini, current, clock):
    """Keep `current` (the file's bytes) beside the ini, unless a backup already holds exactly it. Its path."""
    for old in _backups(ini):
        if _read(old) == current:
            return old
    first = ini + BACKUP
    taken = os.path.exists(first) or os.path.exists(ini + OLD_BACKUP)
    target = f"{first}-{time.strftime('%Y%m%d-%H%M%S', time.localtime(clock()))}" if taken else first
    if os.path.lexists(target):
        raise Refused(f"{os.path.basename(target)} is already there; nothing was changed")
    paths.write_atomic_bytes(target, current)
    return target


def _record(ini, backup, current):
    """Note which backup (None = there was no file) holds `current`, for Restore. A failed note is logged, not raised:
    Restore then falls back to a single unambiguous backup.
    """
    data = {"ini": ini, "backup": backup, "sha256": _sha(current) if current is not None else None,
            "at": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        paths.write_private(paths.state(STATE_FILE), json.dumps(data, indent=1))
    except OSError as e:
        log.warning(f"Couldn't note which backup Restore should use: {e}")


def _recorded(ini):
    """What Prep noted for this ini, or None."""
    try:
        data = json.loads(paths.read_private(paths.state(STATE_FILE)))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("ini") != ini:
        return None
    return data


def prep(prefs, exe=None, clock=time.time):
    """Put the bot's Custom.ini in, keeping the file that was there first. (ini, backup or None, changed?).

    Raises Refused when it won't touch the file, OSError when it can't be read or written.
    """
    ini = locate(prefs, exe)
    current = _read(ini)
    want = bot_bytes()
    if current == want:
        return ini, None, False
    backup = _keep_copy(ini, current, clock) if current is not None else None
    paths.write_atomic_bytes(ini, want)
    _record(ini, backup, current)
    log.info(f"{os.path.basename(ini)} set for the bot (UniMap)"
             + (f"; yours is kept as {os.path.basename(backup)}." if backup else "."))
    return ini, backup, True


def _restore_source(ini):
    """(backup path or None for 'there was no file', its bytes) that Restore would put back. Refused if unsure."""
    rec = _recorded(ini)
    if rec is not None:
        backup = rec.get("backup")
        if backup is None:
            return None, None
        if os.path.dirname(backup) != os.path.dirname(ini) or \
                not _backup_name(os.path.basename(ini)).fullmatch(os.path.basename(backup)):
            raise Refused("the noted backup isn't one of the Custom.ini backups; nothing was changed")
        data = _read(backup)
        if data is None:
            raise Refused(f"{os.path.basename(backup)} is gone; nothing was changed")
        if _sha(data) != rec.get("sha256"):
            raise Refused(f"{os.path.basename(backup)} changed since Prep; nothing was changed")
        return backup, data
    # Prepped before Prep noted anything (or the note is gone): only an unambiguous single backup will do.
    found = [(b, _read(b)) for b in _backups(ini)]
    found = [(b, d) for b, d in found if d is not None and d != bot_bytes()]
    if len(found) == 1:
        return found[0]
    if not found:
        raise Refused("there's no backup of your Custom.ini to put back")
    raise Refused("there are several backups (" + ", ".join(os.path.basename(b) for b, _ in found)
                  + "); copy the one you want over the Custom.ini yourself")


def restore(prefs, exe=None):
    """Put back the file Prep replaced. Only replaces the bot's own file. (ini, backup used or None).

    Raises Refused when it isn't sure what to put back, OSError when a file can't be read or written.
    """
    ini = locate(prefs, exe)
    current = _read(ini)
    if current != bot_bytes():
        raise Refused(f"{os.path.basename(ini)} isn't the bot's (it's already yours, or was edited); "
                      "it's left as it is")
    backup, data = _restore_source(ini)
    if backup is None:
        os.remove(ini)                     # there was no Custom.ini before Prep
        log.info(f"{os.path.basename(ini)} removed: there wasn't one before Prep.")
    else:
        paths.write_atomic_bytes(ini, data)
        log.info(f"{os.path.basename(ini)} restored from {os.path.basename(backup)}.")
    try:
        os.remove(paths.state(STATE_FILE))
    except FileNotFoundError:
        pass
    return ini, backup


def state(prefs, exe=None):
    """The Custom.ini's State. Never raises: a problem reads as kind "unknown" with the reason as its text."""
    try:
        ini = locate(prefs, exe)
        current = _read(ini)
    except (Refused, OSError) as e:
        return State("unknown", None, str(e))
    name = os.path.basename(ini)
    if current == bot_bytes():
        try:
            _restore_source(ini)
            can = True
        except (Refused, OSError):
            can = False
        return State("prepped", ini, f"{name} is set for the bot (UniMap)"
                     + ("" if can else "; Restore can't tell which backup is yours"), can)
    if current is None:
        return State("none", ini, f"no {name}: Prep puts the bot's in")
    return State("own", ini, f"your own {name} is in place: Prep (or Start) puts the bot's in")
