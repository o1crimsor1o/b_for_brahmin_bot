"""
The "Your John has been updated" notice: what is owed to a Vault Dweller after an update, until they press OK.

State lives in two small files in the John76 folder (never part of an update or a push):
  last_seen_version.json   the version this John last started as
  update_notice.json       {"from": old version or null, "to": new version, "acked": bool}

A John that starts on a different version than last time has been updated: a notice is created (or, if one is still
unanswered, extended so the changelog covers every version since the first). The Control Panel shows it as a timed
window; if nobody answers, it comes back at the next real keyboard / mouse use, until OK. Pure logic, tested offline.
"""
import json
import os
import re
import time

import changelog

LAST_SEEN, NOTICE = "last_seen_version.json", "update_notice.json"


def _root(root=None):
    return os.path.abspath(root or os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def _vt(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v or "0")))


def _read(name, root=None):
    try:
        with open(os.path.join(_root(root), name), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _write(name, data, root=None):
    try:
        path = os.path.join(_root(root), name)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def sync(version, root=None, quiet=False):
    """
    Call once at start-up. Returns the pending notice {"from","to","acked"} or None.
    quiet=True (the Overseer, who did the update himself): record the version and owe nothing.
    """
    base = _root(root)
    seen = (_read(LAST_SEEN, base) or {}).get("version")
    notice = _read(NOTICE, base)
    version = str(version)
    if seen is None and notice is None:
        # no record at all: a John that ran before this feature (it has a config.json) was just updated from an
        # older version; a fresh install has none and owes nothing
        if os.path.isfile(os.path.join(base, "src", "config.json")) or os.path.isfile(os.path.join(base, "config.json")):
            seen = "?"
    if seen is not None and seen != version and not quiet:
        old = None if seen == "?" else seen
        if notice and not notice.get("acked") and _vt(notice.get("to")) <= _vt(version):
            old = notice.get("from")                       # still unanswered: keep the earliest version it covers
        notice = {"from": old, "to": version, "acked": False}
        _write(NOTICE, notice, base)
    _write(LAST_SEEN, {"version": version}, base)
    if quiet and notice and not notice.get("acked"):
        notice["acked"] = True
        _write(NOTICE, notice, base)
    return notice if notice and not notice.get("acked") else None


def ack(root=None):
    n = _read(NOTICE, root)
    if n:
        n["acked"] = True
        n["acked_t"] = time.time()
        _write(NOTICE, n, root)


def pending(root=None):
    n = _read(NOTICE, root)
    return n if n and not n.get("acked") else None


def text(notice):
    """(title, body) for the window: 'Your John has been updated' + the changelog since the version it was on."""
    new = notice.get("to")
    old = notice.get("from")
    head = f"Your John has been updated to v{new}" + (f" (from v{old})." if old else ".")
    parts = []
    for ver, lines in changelog.notes_between(old, new):
        parts.append(f"v{ver}")
        parts.extend(f"  • {ln}" for ln in lines)
    if not parts:
        parts = ["  (no notes recorded for this version)"]
    return head, "Changelog:\n" + "\n".join(parts)
