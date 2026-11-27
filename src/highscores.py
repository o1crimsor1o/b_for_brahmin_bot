"""
High Scores: every John76, whatever version and whatever PC (Windows or Linux), on one board.

Each Control Panel posts a short card about its player now and then, and reads everyone else's:

    {"v": 1, "id": "<install id>", "name": "+LuxDafuqs", "app": "1.14", "os": "windows",
     "rank": 190, "points": 2631, "needed": 3500,             # S.C.O.R.E. level, read off the map
     "session": {"levels": 2.4, "completed": 7, "joined": 9, "failed": 1, "minutes": 95},
     "all": {"completed": 312, "joined": 401, "sessions": 41, "best_levels": 6.2},
     "running": true, "t": 1760000000}

and shows them as "John +LuxDafuqs" rows: the S.C.O.R.E. level (live), levels made this session, events completed
this session and all time, and whether that John is running right now.

Where the cards go: a topic on ntfy.sh (a free, no-account publish / subscribe service): POST a card, GET the last
day's cards. ntfy.sh only keeps messages for about a day, so every Control Panel also keeps the latest card of
every John it has ever seen (highscores_cache.json in the per-user John76 folder): the board is the cache plus
what came in. The server and topic can be changed in config.json ("highscores_server", "highscores_topic"), for
example to a self-hosted ntfy. Posting is off until the player has set their name, and can be switched off.

Anyone who knows the topic can read the cards (names and game stats only: nothing else is sent).
"""
import json
import os
import platform
import re

import edition as _edition
import threading
import time
import uuid

import event_stats
import msg_budget

DEFAULT_SERVER = "https://ntfy.sh"
DEFAULT_TOPIC = "john76_highscores_v1_9f3k2q"
POST_EVERY = 300           # s: a card at least this often while the Control Panel is open (a change sooner)
POST_MIN_GAP = 60          # s: never more often than this
POLL_EVERY = 90            # s: everyone else's cards
# With the Overseer's hub there is no daily limit, so the board is close to real time: a changed card goes out within
# seconds, and everyone else's cards are read every few seconds (the Overseer reads its own hub, which costs nothing).
HUB_POST_MIN_GAP = 4       # s: a changed card (level, events, running / paused ...) is posted this soon
HUB_POST_EVERY = 30        # s: an unchanged card is still re-posted this often (it shows the John is alive)
HUB_POLL_EVERY = 5         # s: everyone else's cards
POLL_SINCE = "24h"
TIMEOUT = 8
STALE_RUNNING = 15 * 60    # a card that says "running" but is older than this: not running any more
CACHE_FILE = "highscores_cache.json"
PLAYER_FILE = "player.json"
NAME_MAX = 32
CARD_MAX_BYTES = 3500      # ntfy.sh takes up to 4096 bytes per message


# ---------------------------------------------------------------- the player
def _player_path():
    return os.path.join(event_stats.data_dir(), PLAYER_FILE)


def player():
    """{"id", "name", "share"}: one id per PC (shared by every install / version), the name the player typed."""
    try:
        with open(_player_path(), encoding="utf-8") as f:
            p = json.load(f)
    except (OSError, ValueError):
        p = {}
    if not isinstance(p, dict):
        p = {}
    changed = False
    if not re.fullmatch(r"[0-9a-f]{32}", str(p.get("id", ""))):
        p["id"] = uuid.uuid4().hex
        changed = True
    p["name"] = clean_name(p.get("name", ""))
    p["share"] = p.get("share", True) is not False
    p["manual"] = bool(p.get("manual"))          # True = the player typed the name: nothing else may change it
    if changed:
        save_player(p)
    return p


def save_player(p):
    try:
        path = _player_path()
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"id": p["id"], "name": clean_name(p.get("name", "")), "share": bool(p.get("share", True)),
                       "manual": bool(p.get("manual"))}, f)
        os.replace(path + ".tmp", path)
        return True
    except (OSError, KeyError):
        return False


def clean_name(name):
    """The Fallout 76 name as typed (a leading "John " is dropped: it's added on the board)."""
    n = re.sub(r"[\x00-\x1f\x7f]", "", str(name or "")).strip()
    if n.lower().startswith("john ") and len(n) > 5:
        n = n[5:].strip()
    return n[:NAME_MAX]


# ---------------------------------------------------------------- the player's in-game name: typed beats read
KNOWN_NAMES_FILE = "known_names.json"


def _known_path():
    return os.path.join(event_stats.data_dir(), KNOWN_NAMES_FILE)


def known_names():
    """In-game names the Overseer vouches for (his own Friends list, sent signed): a dictionary to snap OCR to."""
    try:
        with open(_known_path(), encoding="utf-8") as f:
            d = json.load(f)
        return [clean_name(n) for n in d.get("names", []) if clean_name(n)] if isinstance(d, dict) else []
    except (OSError, ValueError):
        return []


def save_known_names(names):
    try:
        with open(_known_path() + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"names": sorted({clean_name(n) for n in names if clean_name(n)}), "t": int(time.time())}, f)
        os.replace(_known_path() + ".tmp", _known_path())
        return True
    except OSError:
        return False


def _fold(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower().replace("0", "o").replace("1", "l").replace("5", "s"))


def snap_name(read, known, cutoff=0.74):
    """An OCR'd name -> the spelling of the closest known name (difflib), or the reading itself if nothing is close."""
    import difflib
    r = _fold(read)
    if not r:
        return clean_name(read)
    best, score = None, 0.0
    for k in known or []:
        sc = difflib.SequenceMatcher(None, r, _fold(k)).ratio()
        if sc > score:
            best, score = k, sc
    return clean_name(best) if best is not None and score >= cutoff else clean_name(read)


def auto_name(read, known=None):
    """
    A name read off the screen (the John is alone on a team he just created: the one row is himself). Fills an EMPTY
    name only; a name the player typed (manual) is never touched. Snapped to the Overseer's known names when close.
    Returns the name now in use, or None if nothing changed.
    """
    p = player()
    if p.get("manual") or p.get("name"):
        return None
    name = snap_name(read, known if known is not None else known_names())
    if len(re.sub(r"[^A-Za-z0-9]", "", name)) < 3:
        return None
    p["name"] = name
    p["manual"] = False
    return name if save_player(p) else None


def display_name(name):
    n = clean_name(name)
    return f"John {n}" if n else "John ?"


# ---------------------------------------------------------------- cards
def _int(v, lo=0, hi=10 ** 7):
    try:
        v = int(float(v))
    except (TypeError, ValueError):
        return None
    return v if lo <= v <= hi else None


def _num(v, lo=-1000.0, hi=10000.0):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return round(v, 2) if lo <= v <= hi else None


def update_status_text():
    """A few words on how this John's update check is doing, for the Overseer's roster (\"\" = nothing yet)."""
    try:
        import update_push
        st = update_push.read_status() or {}
    except Exception:
        return ""
    return {"current": "updates: ok", "found": "updating", "applied": "updated", "incomplete": "needs update exe",
            "offline": "update check offline", "error": "update error"}.get(st.get("state"), "")[:40]


def make_card(p, data, version, running):
    """This player's card from event_stats.json data (None when there's no name yet)."""
    if not p.get("name"):
        return None
    data = data or {}
    score = data.get("score") if isinstance(data.get("score"), dict) else {}
    t = event_stats.totals(data.get("kinds"))
    started = data.get("started") or time.time()
    end = time.time() if running else (data.get("updated") or started)
    card = {
        "v": 1, "id": p["id"], "name": p["name"], "app": str(version), "os": platform.system().lower()[:12],
        "ed": _edition.name()[:4],
        "rank": score.get("rank"), "points": score.get("points"), "needed": score.get("needed"),
        "session": {"levels": event_stats.levels_gained(score), "completed": t["completed"], "joined": t["joined"],
                    "failed": t["failed"], "minutes": int(max(0, end - started) // 60)},
        "all": event_stats.all_time(data), "running": bool(running), "t": int(time.time()),
        "upd": update_status_text(),
    }
    return card


def clean_card(c):
    """A card read from the board, checked field by field (anyone can post to the topic). None if unusable."""
    if not isinstance(c, dict) or c.get("v") != 1:
        return None
    cid = str(c.get("id", ""))
    name = clean_name(c.get("name", ""))
    t = _int(c.get("t"), 1_600_000_000, 4_000_000_000)
    if not re.fullmatch(r"[0-9a-f]{32}", cid) or not name or t is None:
        return None
    s = c.get("session") if isinstance(c.get("session"), dict) else {}
    a = c.get("all") if isinstance(c.get("all"), dict) else {}
    ed = str(c.get("ed", ""))[:4]
    return {
        "v": 1, "id": cid, "name": name, "app": str(c.get("app", ""))[:12], "os": str(c.get("os", ""))[:12],
        "ed": ed if ed in ("over", "vaul") else "vaul",
        "rank": _int(c.get("rank"), 0, 100000), "points": _int(c.get("points"), 0, 100000),
        "needed": _int(c.get("needed"), 0, 100000),
        "session": {"levels": _num(s.get("levels")), "completed": _int(s.get("completed")) or 0,
                    "joined": _int(s.get("joined")) or 0, "failed": _int(s.get("failed")) or 0,
                    "minutes": _int(s.get("minutes")) or 0},
        "all": {"completed": _int(a.get("completed")) or 0, "joined": _int(a.get("joined")) or 0,
                "sessions": _int(a.get("sessions")) or 0, "best_levels": _num(a.get("best_levels")) or 0.0},
        "running": bool(c.get("running")), "t": t,
        "upd": re.sub(r"[^A-Za-z0-9 :.,'()-]", "", str(c.get("upd", "")))[:40],
    }


def merge(cache, cards):
    """Newest card per install id wins. Returns the new cache dict."""
    out = dict(cache or {})
    for c in cards:
        c = clean_card(c)
        if c and (c["id"] not in out or c["t"] >= out[c["id"]].get("t", 0)):
            out[c["id"]] = c
    return out


def board(cache, now=None):
    """
    Rows for the High Scores box, best first: one per John (cards from several PCs under the same name are one row:
    the highest level, the newest session, all-time from the busiest). Sorted by S.C.O.R.E. level, then all-time
    events completed.
    """
    now = time.time() if now is None else now
    by_name = {}
    for c in (cache or {}).values():
        k = c["name"].lower()
        by_name.setdefault(k, []).append(c)
    rows = []
    for cards in by_name.values():
        newest = max(cards, key=lambda c: c["t"])
        ranked = max(cards, key=lambda c: (c["rank"] or 0, c["points"] or 0))
        busiest = max(cards, key=lambda c: c["all"]["completed"])
        running = any(c["running"] and now - c["t"] < STALE_RUNNING for c in cards)
        rows.append({"name": display_name(newest["name"]), "rank": ranked["rank"], "points": ranked["points"],
                     "needed": ranked["needed"], "session": newest["session"], "all": busiest["all"],
                     "running": running, "seen": newest["t"], "app": newest["app"], "os": newest["os"],
                     "ed": newest.get("ed", "vaul"), "id": newest["id"], "upd": newest.get("upd", ""),
                     "ign": newest["name"]})
    rows.sort(key=lambda r: (-(r["rank"] or 0), -(r["points"] or 0), -r["all"]["completed"], r["name"].lower()))
    return rows


# ---------------------------------------------------------------- cache
def _cache_path():
    return os.path.join(event_stats.data_dir(), CACHE_FILE)


def load_cache():
    try:
        with open(_cache_path(), encoding="utf-8") as f:
            data = json.load(f)
        return {k: v for k, v in data.items() if clean_card(v)} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_cache(cache):
    try:
        path = _cache_path()
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(cache, f)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


# ---------------------------------------------------------------- the network
class Board:
    """Posting and polling, in a background thread; the Control Panel reads .rows / .status."""

    def __init__(self, server=None, topic=None, session=None):
        self.server = (server or DEFAULT_SERVER).rstrip("/")
        self.topic = re.sub(r"[^A-Za-z0-9_-]", "", topic or DEFAULT_TOPIC)[:64] or DEFAULT_TOPIC
        self.http = session
        self.cache = load_cache()
        self.rows = board(self.cache)
        self.status = "Not connected yet."
        self.last_post = 0.0
        self.last_card_sig = None
        self.last_poll = 0.0
        self.lock = threading.Lock()
        self._busy = False
        self.hub = None                # the Overseer's hub (hub.Channel for a Dweller, hub.LocalBoardHub on the Overseer)
        self.hub_is_local = False      # the Overseer: it also feeds Johns that predate the hub through ntfy
        self.hub_ok = False            # the hub answered last time: cards go there, fast and without any daily limit
        self.last_ntfy_post = 0.0
        self.last_ntfy_poll = 0.0      # the Overseer reads the public channel (older Johns' cards) only this often

    def _session(self):
        if self.http is None:
            import requests
            self.http = requests.Session()
            self.http.headers["User-Agent"] = "John76-HighScores/1"
        return self.http

    def url(self, suffix=""):
        return f"{self.server}/{self.topic}{suffix}"

    def post_ntfy(self, card):
        """The public message board: shared by everyone behind one IP, 250 messages a day (see msg_budget)."""
        body = json.dumps(card, separators=(",", ":"))
        if len(body.encode()) > CARD_MAX_BYTES:
            return False
        if msg_budget.blocked():
            raise OSError(f"ntfy.sh's daily message limit is used up (back at {msg_budget.reset_time_text()})")
        r = self._session().post(self.url(), data=body.encode(), timeout=TIMEOUT,
                                 headers={"Title": "John76 score", "Tags": "john76"})
        if msg_budget.is_daily_limit(r.status_code, r.text):
            msg_budget.mark_blocked()
            raise OSError(f"ntfy.sh's daily message limit is used up (back at {msg_budget.reset_time_text()})")
        ok = 200 <= r.status_code < 300
        if ok:
            msg_budget.count(1)
        return ok

    def post(self, card):
        """Post to the hub when there is one; ntfy only as the fallback (or, on the Overseer, for older Johns)."""
        if self.hub is not None:
            try:
                self.hub_ok = bool(self.hub.post_card(card))
            except Exception:
                self.hub_ok = False
            if self.hub_ok and not self.hub_is_local:
                return True
        if self.hub_is_local and self.hub_ok:                 # the Overseer: older Johns still read ntfy, slowly
            now = time.time()
            if now - self.last_ntfy_post >= max(1800, msg_budget.card_gap(False)) and msg_budget.used() < 90:
                self.last_ntfy_post = now
                try:
                    self.post_ntfy(card)
                except Exception:
                    pass                                      # the board itself is fine: the hub has the card
            return True
        return self.post_ntfy(card)

    def poll_ntfy(self):
        r = self._session().get(self.url(f"/json?poll=1&since={POLL_SINCE}"), timeout=TIMEOUT)
        if r.status_code != 200:
            raise OSError(f"HTTP {r.status_code}")
        cards = []
        for line in r.text.splitlines():
            try:
                ev = json.loads(line)
                if ev.get("event") == "message":
                    cards.append(json.loads(ev.get("message") or "{}"))
            except (ValueError, AttributeError):
                continue
        return cards

    def poll(self):
        if self.hub is not None and not self.hub_is_local:      # a Dweller: the hub has the whole board
            try:
                cards = self.hub.cards()
                self.hub_ok = True
                return cards
            except Exception:
                self.hub_ok = False                              # the hub is out of reach: the old way
        if self.hub is not None and self.hub_is_local:           # the Overseer: older Johns' cards come in by ntfy
            cards = []
            now = time.time()
            if now - self.last_ntfy_poll >= POLL_EVERY:         # the public channel is slow and limited: not every tick
                self.last_ntfy_poll = now
                try:
                    cards = self.poll_ntfy()
                except Exception:
                    pass
            for c in cards:
                try:
                    self.hub.post_card(c)
                except Exception:
                    pass
            return list(self.hub.cards()) + cards                # the hub is this PC's own store: read it every time
        return self.poll_ntfy()

    def tick(self, card, share=True, now=None):
        """One round (call from a background thread): post this player's card when due, poll when due."""
        now = time.time() if now is None else now
        notes = []
        if card is not None:
            with self.lock:                       # our own card is on the board straight away, posted or not
                self.cache = merge(self.cache, [card])
        sig = None
        if card is not None:
            sig = json.dumps({k: v for k, v in card.items() if k != "t"}, sort_keys=True)
        changed = sig != self.last_card_sig
        if self.hub_ok:        # the hub has no limits: near real time
            gap = HUB_POST_MIN_GAP if changed else HUB_POST_EVERY
        else:
            gap = msg_budget.card_gap(changed)
        due_post = card is not None and share and now - self.last_post >= gap
        if due_post:
            try:
                if self.post(card):
                    self.last_post, self.last_card_sig = now, sig
                else:
                    notes.append("couldn't post")
            except OSError as e:
                notes.append(f"couldn't post: {e}")
                self.last_post = now                     # don't retry every tick while the channel refuses
            except Exception as e:
                notes.append(f"couldn't post ({type(e).__name__})")
        poll_gap = HUB_POLL_EVERY if self.hub_ok else POLL_EVERY
        if now - self.last_poll >= poll_gap or due_post:
            self.last_poll = now
            try:
                cards = self.poll()
                with self.lock:
                    self.cache = merge(self.cache, cards)
                notes.insert(0, f"updated {time.strftime('%H:%M')}" + (" (hub)" if self.hub_ok else ""))
            except Exception as e:
                notes.insert(0, f"offline ({type(e).__name__}): showing the last board")
        with self.lock:
            self.rows = board(self.cache, now)
            save_cache(self.cache)
        if notes:
            self.status = ", ".join(notes)
        return self.rows

    def tick_async(self, card, share=True):
        if self._busy:
            return
        self._busy = True

        def run():
            try:
                self.tick(card, share)
            finally:
                self._busy = False
        threading.Thread(target=run, daemon=True).start()
