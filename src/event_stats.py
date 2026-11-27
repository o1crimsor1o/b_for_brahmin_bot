"""
Session event stats: how many events of each kind were joined, and how many of those ended with a confirmed
"completed" or "failed" banner. The bot writes event_stats.json (next to fo76bot.log); the Control Panel reads it.
A new session starts every time the bot starts. The session it replaces goes to the front of "history" (the last
HISTORY_MAX sessions, newest first: the Control Panel's fading "earlier sessions" rows; "previous" = the newest one,
kept for older Control Panels); a session that did nothing (no event, no S.C.O.R.E. level) isn't kept.
The S.C.O.R.E. level is read off the map ("RANK 188/100", "S.C.O.R.E. 2631/3500"): "score" holds the first read
of the session and the latest, so the panel can show the level and how many levels this session made.
"""
import json
import logging
import os
import time

import paths

log = logging.getLogger("Fo76Bot")

STATS_FILE = "event_stats.json"
KINDS = (0, 1, 2, 3, 4, 5)   # event kinds, same ids as event_data.KIND_LABELS
FIELDS = ("joined", "completed", "failed")
HISTORY_MAX = 20


def stats_path():
    return paths.state(STATS_FILE)


def _empty():
    now = time.time()
    return {"started": now, "updated": now, "last": "",
            "kinds": {str(k): {f: 0 for f in FIELDS} for k in KINDS}}


def load():
    """The current stats, or None if there is no (readable) stats file."""
    try:
        with open(stats_path(), encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None
    except ValueError as e:
        paths.quarantine(stats_path(), log, e)
        return None
    except OSError as e:
        log.warning(f"Couldn't read {stats_path()}: {e}")
        return None
    return data if isinstance(data, dict) and "kinds" in data else None


def _write(data):
    """Atomic write (temp file + replace). Retries briefly in case the Control Panel is reading it right now."""
    path = stats_path()
    tmp = path + ".tmp"
    for _ in range(5):
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1)
            os.replace(tmp, path)
            return True
        except OSError:
            time.sleep(0.05)
    return False


def _had_activity(data):
    if any(sum(v.get(f, 0) for f in FIELDS) for v in (data.get("kinds") or {}).values()):
        return True
    g = levels_gained(data.get("score"))
    return bool(g and g > 0)


def session_summary(data):
    """The parts of a session worth keeping in the history (no nested history)."""
    return {k: data.get(k) for k in ("started", "updated", "last", "kinds", "score")}


def history_of(data):
    """The earlier sessions, newest first (an old file's single "previous" counts as one)."""
    if not data:
        return []
    hist = data.get("history")
    if isinstance(hist, list):
        return [h for h in hist if isinstance(h, dict)][:HISTORY_MAX]
    prev = data.get("previous")
    return [prev] if isinstance(prev, dict) else []


def new_session():
    """Start a fresh session; the old one goes to the front of the history if it did anything."""
    old = load()
    data = _empty()
    if old:
        hist = history_of(old)
        if _had_activity(old):
            hist = [session_summary(old)] + hist
            archive([session_summary(old)])      # also kept outside this folder: other installs / versions see it
        hist = hist[:HISTORY_MAX]
        if hist:
            data["history"] = hist
            data["previous"] = hist[0]
    return _write(data)


def levels_gained(score):
    """How many S.C.O.R.E. levels a session made: whole levels plus the part of the next one when the points were
    read both times (2 levels and 1300 of 3500 more points = 2.37). None when the level wasn't read."""
    if not isinstance(score, dict) or score.get("rank") is None or score.get("start_rank") is None:
        return None
    gained = float(score["rank"] - score["start_rank"])
    need, p0, p1 = score.get("needed"), score.get("start_points"), score.get("points")
    if need and p0 is not None and p1 is not None:
        gained += (p1 - p0) / float(need)
    return round(gained, 2)


def note_score(rank, points=None, needed=None):
    """The S.C.O.R.E. level read off the map. The first read of a session is its starting point. Never raises."""
    try:
        if rank is None:
            return False
        data = load() or _empty()
        sc = data.get("score") if isinstance(data.get("score"), dict) else {}
        old = (sc.get("rank"), sc.get("points"))
        if sc.get("start_rank") is None or rank < sc["start_rank"]:   # a new season starts back at level 1
            sc = {"start_rank": rank, "start_points": points}
        sc.update(rank=rank, points=points if points is not None else sc.get("points"),
                  needed=needed or sc.get("needed"), read=time.time())
        if sc.get("start_points") is None and points is not None and rank == sc["start_rank"]:
            sc["start_points"] = points
        data["score"] = sc
        if (rank, sc.get("points")) != old:
            data["updated"] = time.time()
        return _write(data)
    except Exception as e:
        log.warning(f"Session Stats: couldn't note the S.C.O.R.E. level: {e}", exc_info=True)
        return False


def totals(kinds):
    """{'joined', 'completed', 'failed'} summed over all kinds."""
    out = dict.fromkeys(FIELDS, 0)
    for v in (kinds or {}).values():
        for f in FIELDS:
            out[f] += int(v.get(f, 0) or 0)
    return out


def record(kind, what, label="", detail=""):
    """kind: 0-4. what: 'joined' / 'completed' / 'failed'. Never raises: stats must not stop the bot."""
    try:
        if kind not in KINDS or what not in FIELDS:
            return False
        data = load() or _empty()
        data["kinds"].setdefault(str(kind), {f: 0 for f in FIELDS})[what] += 1
        data["updated"] = time.time()
        extra = f" ({detail})" if detail else ""
        data["last"] = f"{what.title()}: {label or 'event'}{extra} at {time.strftime('%H:%M')}"
        return _write(data)
    except Exception as e:
        log.warning(f"Session Stats: couldn't record {what}: {e}", exc_info=True)
        return False



# ---------------------------------------------------------------- every session, whatever folder / version ran it
# event_stats.json lives in the John76 folder, so a new folder (an older zip unpacked somewhere else, a fresh
# download) started with no history. Every finished session is now also kept in a per-user folder that every
# install and version shares:
#     ~/.local/share/John76/sessions_archive.json  (paths.state_dir())
# and the event_stats.json of other John76 folders on the PC (any version, any folder name) are read into it.
ARCHIVE_FILE = "sessions_archive.json"
ARCHIVE_MAX = 500
SEARCH_VISITS = 6000            # folders looked at, at most, when looking for other John76 installs
SKIP_DIRS = {"node_modules", "runtime", "tesseract", "__pycache__", "icons", "debug", "steamapps", ".git", ".cache",
             ".local", ".var", "snap", "proc", "sys", "usr", "lib"}


def data_dir():
    """The per-user John76 folder (made if missing)."""
    return paths.state_dir()


def _archive_path():
    return os.path.join(data_dir(), ARCHIVE_FILE)


_archive_cache = {"key": None, "data": None}


def load_archive():
    """The archive (re-read only when the file changed: the Session Stats box asks every 2 s)."""
    path = _archive_path()
    try:
        st = os.stat(path)
        key = (path, st.st_mtime, st.st_size)
    except OSError:
        return {"sessions": [], "imported": {}}
    if _archive_cache["key"] == key:
        d = _archive_cache["data"]
        return {"sessions": list(d["sessions"]), "imported": dict(d["imported"])}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("sessions"), list):
            data.setdefault("imported", {})
            _archive_cache.update(key=key, data=data)
            return {"sessions": list(data["sessions"]), "imported": dict(data["imported"])}
        paths.quarantine(path, log, "not a sessions archive")
    except FileNotFoundError:
        pass
    except ValueError as e:
        paths.quarantine(path, log, e)          # never let the next archive() save over earlier sessions
    except OSError as e:
        log.warning(f"Couldn't read {path}: {e}")
    return {"sessions": [], "imported": {}}


def _key(sess):
    try:
        return int(round(float(sess.get("started") or 0) * 1000))     # ms: the same session in several files
    except (TypeError, ValueError):
        return 0


def _merge(sessions):
    """One entry per session (by its start time; the most up to date copy wins), newest first."""
    best = {}
    for s in sessions:
        if not isinstance(s, dict) or not s.get("kinds") or not _key(s):
            continue
        k = _key(s)
        if k not in best or (s.get("updated") or 0) > (best[k].get("updated") or 0):
            best[k] = s
    return sorted(best.values(), key=_key, reverse=True)


def archive(sessions, imported=None):
    """Add sessions to the per-user archive. Never raises."""
    try:
        data = load_archive()
        data["sessions"] = _merge(list(data["sessions"]) + [session_summary(s) for s in sessions
                                                              if isinstance(s, dict)])[:ARCHIVE_MAX]
        if imported:
            data["imported"].update(imported)
        path = _archive_path()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, path)
        return True
    except Exception as e:
        log.warning(f"Session Stats: couldn't save the sessions archive: {e}", exc_info=True)
        return False


def sessions_in(data):
    """Every finished session an event_stats.json holds: its history (or old 'previous'), plus its own last session
    when that one did anything (a bot that ran there and was never started again)."""
    if not isinstance(data, dict):
        return []
    out = list(history_of(data))
    if _had_activity(data):
        out.append(session_summary(data))
    return out


def is_install(folder):
    return os.path.isfile(os.path.join(folder, "src", "ui.py")) and os.path.isfile(
        os.path.join(folder, "src", "testmain.py"))


def find_installs(home=None, extra=(), max_visits=SEARCH_VISITS):
    """Other John76 folders on this PC (any version, any folder name): the usual places, a few levels deep."""
    home = home or os.path.expanduser("~")
    starts = [os.path.join(home, p) for p in ("Desktop", "Downloads", "Documents", "Games")] + [home] + list(extra)
    found, seen, visits = [], set(), [0]

    def walk(d, depth):
        if visits[0] >= max_visits:
            return
        real = os.path.realpath(d)
        if real in seen:
            return
        seen.add(real)
        visits[0] += 1
        if is_install(d):
            found.append(d)
            return
        if depth <= 0:
            return
        try:
            with os.scandir(d) as it:
                subs = [e.path for e in it if e.is_dir(follow_symlinks=False)
                        and e.name.lower() not in SKIP_DIRS and not e.name.startswith(".")]
        except OSError:
            return
        for sub in subs:
            walk(sub, depth - 1)

    for s in starts:
        if os.path.isdir(s):
            walk(s, 2 if s == home else 3)
    return found


def import_installs(folders=None, here=None):
    """
    Read the event_stats.json of John76 folders (this one and the others found) into the archive. A file that hasn't
    changed since the last import is skipped. Returns how many sessions came in. Never raises.
    """
    try:
        here = os.path.abspath(here or paths.state_dir())
        folders = list(folders) if folders is not None else find_installs()
        if here not in folders:
            folders.insert(0, here)
        imported = load_archive()["imported"]
        sessions, marks = [], {}
        for folder in folders:
            for sub in ("", "src"):                    # old builds ran from src/
                p = os.path.join(folder, sub, STATS_FILE)
                try:
                    mt = os.path.getmtime(p)
                except OSError:
                    continue
                if imported.get(p) == mt:
                    continue
                try:
                    with open(p, encoding="utf-8") as f:
                        data = json.load(f)
                except (OSError, ValueError):
                    continue
                got = sessions_in(data)
                sessions += got
                marks[p] = mt
        if sessions or marks:
            archive(sessions, imported=marks)
        return len(sessions)
    except Exception as e:
        log.warning(f"Session Stats: couldn't read other John76 folders: {e}", exc_info=True)
        return 0


def all_history(data=None):
    """Earlier sessions from everywhere (this folder's history + the per-user archive), newest first, without the
    session that is running / was last run here."""
    current = _key(data) if isinstance(data, dict) else None
    merged = _merge(list(history_of(data)) + list(load_archive()["sessions"]))
    return [s for s in merged if _key(s) != current][:HISTORY_MAX]


def all_time(data=None):
    """Totals over every session known (the archive + this one): for the High Scores."""
    sessions = _merge(list(load_archive()["sessions"]) + list(history_of(data))
                      + ([session_summary(data)] if isinstance(data, dict) else []))
    sessions = [s for s in sessions if _had_activity(s)]      # a session that did nothing doesn't count
    t = dict.fromkeys(FIELDS, 0)
    best = 0.0
    for s in sessions:
        for f, v in totals(s.get("kinds")).items():
            t[f] += v
        g = levels_gained(s.get("score"))
        if g and g > best:
            best = g
    return {"sessions": len(sessions), "joined": t["joined"], "completed": t["completed"], "failed": t["failed"],
            "best_levels": round(best, 2)}
