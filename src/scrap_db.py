"""
DO NOT SCRAP database for the Scrap Bot.

Where the names come from (merged, in this order):
  1. BUILTIN_NAMES below: a starter list of unique / named Fallout 76 weapons and armor. Always used.
  2. The Fallout Wiki (fallout.fandom.com) MediaWiki API: every page in the FANDOM_CATEGORIES categories.
     Fetched at most once every CACHE_MAX_AGE seconds and saved to do_not_scrap_cache.json, so the bot still
     works offline (or if the wiki is down / renames a category) with the last good download.
  3. An optional hosted JSON list (config.json key "scrap_db_url"), e.g. a raw GitHub file in your fork:
     either ["Name", ...] or {"names": ["Name", ...]}. Also cached.
  4. do_not_scrap.json (next to fo76bot.log), the user's own edits:
         {"add": ["My Special Gun"], "remove": ["Some Wiki Name I Do Want Scrapped"]}
     "add" always protects, "remove" un-protects a name from any of the sources above.

Matching (is_protected) works on the OCR reading of the selected row, which looks like
"&-gatling tshcvo @ k&wk&kk*" (lock glyph, name, star glyphs). A protected name matches when its words appear
in order in the reading (fuzzy for long names, exact for short ones), so legendary prefixes and the star noise
around the name don't matter: "Aristocrat's Holy Fire * * *" still matches "Holy Fire".

Legendary stars on their own never protect an item (by request): only names on the list do.
"""
import json
import logging
import re
import time
from difflib import SequenceMatcher

import paths

# Used by both the Control Panel and the Scrap Bot.
log = logging.getLogger("Fo76Bot")

# The player's own edits, and the last download. Both in the state folder.
USER_FILE = "do_not_scrap.json"
CACHE_FILE = "do_not_scrap_cache.json"
CACHE_MAX_AGE = 24 * 3600          # seconds between online refreshes
FETCH_TIMEOUT = 10                 # seconds per request
FUZZY_MIN_LEN = 6                  # names this long (letters) may match fuzzily; shorter ones must match exactly
# How alike the two must be then.
FUZZY_RATIO = 0.85

# The Fallout Wiki's MediaWiki API.
FANDOM_API = "https://fallout.fandom.com/api.php"
# Categories tried on the wiki. Ones that don't exist simply return nothing (logged with their count).
FANDOM_CATEGORIES = [
    "Fallout 76 unique weapons",
    "Fallout 76 unique armor",
    "Fallout 76 unique apparel",
    "Fallout 76 unique items",
]
# Says what is asking, and nothing about the player.
USER_AGENT = "Fo76Bot-ScrapBot/1.0 (personal tool; reads category lists only)"

# Starter list. Unique / named items (quest and event rewards, raid / expedition uniques). Being on this list only
# means "skip it", so a name here that turns out not to be special just leaves that item unscrapped.
BUILTIN_NAMES = [
    "All Rise", "Anti-Scorched Training Pistol", "Black Diamond", "Blade of Bastet", "Bunker Buster",
    "Camden Whacker", "Cold Shoulder", "Daisy Cutter", "The Dragon", "Final Word", "The Fixer",
    "Grant's Saber", "Grognak's Axe", "Holy Fire", "Meteoric Sword", "Nailer", "Perfect Storm", "Pyrolyzer",
    "Somerset Special", "Unstoppable Monster", "V.A.T.S. Unknown", "V63-Bertha", "V63-Zweihander",
]
# Kept short on purpose: the wiki download is the real list, and do_not_scrap.json "add" is for your own picks.
# Armor / apparel come from the wiki categories; whole armor families (Botsmith, Brotherhood Recon ...) are NOT
# protected, because those are exactly the pieces you usually want scrapped.


# ---------------------------------------------------------------- text helpers
def norm(text):
    """Lowercase words only: letters, digits and apostrophes kept, everything else becomes a space."""
    import unicodedata
    text = unicodedata.normalize("NFKD", str(text).replace("\u2019", "'")).encode("ascii", "ignore").decode("ascii")   # Zweihänder -> Zweihander
    text = text.lower().replace("`", "'")
    text = re.sub(r"[^a-z0-9' ]+", " ", text)
    return " ".join(w.strip("'") for w in text.split() if w.strip("'"))


def clean_title(title):
    """'Grognak's Axe (Fallout 76)' -> "Grognak's Axe". None for pages that aren't items."""
    t = re.sub(r"\s*\([^)]*\)\s*", " ", str(title)).strip()
    low = t.lower()
    if not t or low.startswith("fallout 76") or low.startswith("list of") or ":" in t:
        return None
    return t


def variants(name):
    """Every spelling of a protected name worth looking for (with and without a leading 'The')."""
    n = norm(name)
    out = {n} if n else set()
    if n.startswith("the ") and len(n) > 8:
        out.add(n[4:])
    return out


# ---------------------------------------------------------------- matching
class NameMatcher:
    """Finds a protected name in an OCR reading. `names` is the list it was built from."""
    def __init__(self, names):
        """Duplicates and empty names are dropped."""
        self.names = sorted({str(n).strip() for n in names if str(n).strip()})
        self._variants = []   # (norm words, original name)
        for name in self.names:
            for v in variants(name):
                self._variants.append((v.split(), name))

    def __len__(self):
        """Number of names."""
        return len(self.names)

    def match(self, reading):
        """The protected name found in an OCR reading of a row, or None."""
        words = norm(reading).split()
        if not words:
            return None
        for target, name in self._variants:
            n = len(target)
            if n == 0 or n > len(words):
                continue
            joined_target = " ".join(target)
            fuzzy = len(joined_target.replace(" ", "")) >= FUZZY_MIN_LEN
            for i in range(len(words) - n + 1):
                window = " ".join(words[i:i + n])
                if window == joined_target:
                    return name
                if fuzzy and SequenceMatcher(None, window, joined_target).ratio() >= FUZZY_RATIO:
                    return name
            # OCR sometimes glues two words together ("tshcvo"): try the reading with spaces removed too
            if fuzzy and joined_target.replace(" ", "") in "".join(words):
                return name
        return None


# ---------------------------------------------------------------- sources
def _get_json(url, params=None):
    """GET a URL and parse its JSON. Raises requests' errors, or ValueError when it isn't JSON."""
    import requests
    r = requests.get(url, params=params, timeout=FETCH_TIMEOUT, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    return r.json()


def fetch_fandom(log=print):
    """Titles of every page in FANDOM_CATEGORIES. Raises if NOTHING could be fetched at all."""
    names, errors, any_ok = set(), [], False
    for cat in FANDOM_CATEGORIES:
        params = {"action": "query", "list": "categorymembers", "cmtitle": f"Category:{cat}",
                  "cmlimit": "500", "cmnamespace": "0", "cmtype": "page", "format": "json"}
        found = 0
        try:
            while True:
                data = _get_json(FANDOM_API, params)
                any_ok = True
                for m in data.get("query", {}).get("categorymembers", []):
                    t = clean_title(m.get("title", ""))
                    if t:
                        names.add(t)
                        found += 1
                cont = data.get("continue", {}).get("cmcontinue")
                if not cont:
                    break
                params["cmcontinue"] = cont
            log(f"Do Not Scrap: wiki category '{cat}': {found} names.")
        except Exception as e:
            errors.append(f"{cat}: {e}")
    if not any_ok:
        raise RuntimeError("; ".join(errors) or "no response")
    return sorted(names)


def fetch_url(url):
    """Names of the hosted list at `url`. Raises like _get_json."""
    data = _get_json(url)
    items = data.get("names", []) if isinstance(data, dict) else data
    return sorted({str(x).strip() for x in items if str(x).strip()})


def _path(name):
    """Full path of a file in the state folder."""
    return paths.state(name)


def _read_json(name, default):
    """The file's JSON, or `default` when it is missing. A file that isn't valid JSON (a typo in a hand-edited list)
    is moved aside, so the default written next can't replace the player's list."""
    try:
        with open(_path(name), "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except ValueError as e:
        paths.quarantine(_path(name), log, e)
        return default
    except OSError as e:
        log.warning(f"Couldn't read {_path(name)}: {e}")
        return default


def _write_json(name, data):
    """Save a file atomically. A failure is logged; returns whether it worked."""
    try:
        paths.write_atomic(_path(name), json.dumps(data, indent=2))
        return True
    except (OSError, TypeError, ValueError) as e:
        log.error(f"Couldn't save {_path(name)}: {e}")
        return False


def user_edits():
    """{"add": [...], "remove": [...]} from do_not_scrap.json (created empty the first time)."""
    data = _read_json(USER_FILE, None)
    if not isinstance(data, dict):
        data = {"add": [], "remove": [],
                "_help": "add = always protect these names. remove = scrap these even if a list protects them."}
        _write_json(USER_FILE, data)
    return {"add": [str(x) for x in data.get("add", []) if str(x).strip()],
            "remove": [str(x) for x in data.get("remove", []) if str(x).strip()]}


def protected_names():
    """Every name the Do Not Scrap list knows (built-in, downloaded, your own adds), one spelling each, A-Z.
    The Scrap Bot box's "Scrap anyway" checklist lists these."""
    cache = _read_json(CACHE_FILE, {})
    online = cache.get("names", []) if isinstance(cache, dict) else []
    seen, out = set(), []
    for n in list(BUILTIN_NAMES) + list(online) + user_edits()["add"]:
        k = norm(n)
        if k and k not in seen:
            seen.add(k)
            out.append(str(n).strip())
    return sorted(out, key=lambda x: norm(x))


def scrap_anyway():
    """Names ticked to be scrapped even though the list protects them (do_not_scrap.json "remove")."""
    return user_edits()["remove"]


def set_scrap_anyway(names):
    """Save the ticked names as do_not_scrap.json "remove" (your "add" names are kept). True when written."""
    data = _read_json(USER_FILE, None)
    if not isinstance(data, dict):
        data = {"add": []}
    keep, seen = [], set()
    for n in names or []:
        k = norm(n)
        if k and k not in seen:
            seen.add(k)
            keep.append(str(n).strip())
    data["remove"] = sorted(keep, key=lambda x: norm(x))
    data.setdefault("add", [])
    data["_help"] = "add = always protect these names. remove = scrap these even if a list protects them."
    return _write_json(USER_FILE, data)


def user_file_path():
    """Path of do_not_scrap.json, made first if it isn't there (for the panel's Edit button)."""
    user_edits()   # make sure it exists
    return _path(USER_FILE)


def load(url=None, refresh=True, log=print):
    """
    Build the matcher. Online sources are refreshed when the cache is older than CACHE_MAX_AGE (or missing);
    any failure falls back to the cache, then to the built-in list. Returns (NameMatcher, info dict).
    """
    cache = _read_json(CACHE_FILE, {})
    if not isinstance(cache, dict):
        cache = {}
    age = time.time() - float(cache.get("fetched", 0) or 0)
    online, source = list(cache.get("names", [])), "cache" if cache.get("names") else "none"

    if refresh and (age > CACHE_MAX_AGE or not cache.get("names") or cache.get("url") != (url or "")):
        fetched, notes = set(), []
        try:
            wiki = fetch_fandom(log)
            fetched.update(wiki)
            notes.append(f"wiki {len(wiki)}")
        except Exception as e:
            log(f"Do Not Scrap: wiki download failed ({e}).")
        if url:
            try:
                hosted = fetch_url(url)
                fetched.update(hosted)
                notes.append(f"hosted list {len(hosted)}")
            except Exception as e:
                log(f"Do Not Scrap: hosted list download failed ({url}: {e}).")
        if fetched:
            online, source = sorted(fetched), "online (" + ", ".join(notes) + ")"
            _write_json(CACHE_FILE, {"fetched": time.time(), "url": url or "", "names": online})
        elif online:
            log("Do Not Scrap: using the last downloaded list (cache).")

    edits = user_edits()
    removed = {norm(x) for x in edits["remove"]}
    names = [n for n in set(BUILTIN_NAMES) | set(online) | set(edits["add"]) if norm(n) not in removed]
    matcher = NameMatcher(names)
    info = {"total": len(matcher), "builtin": len(BUILTIN_NAMES), "online": len(online), "source": source,
            "added": len(edits["add"]), "removed": len(edits["remove"])}
    log(f"Do Not Scrap list: {info['total']} names (built-in {info['builtin']}, downloaded {info['online']} "
        f"from {source}, +{info['added']} / -{info['removed']} from {USER_FILE}).")
    return matcher, info


# ---------------------------------------------------------------- mods to skip (name prefixes)
class PrefixMatcher:
    """
    Legendary / mod prefixes the player doesn't want scrapped ("Adrenal", "Hunter's"), set in the Control Panel.
    A prefix matches when it starts the item name. One leading junk token from OCR (a stray '|' or glyph) is
    allowed, and long prefixes may match fuzzily, so "hunters" or "hunter s" still match "Hunter's".
    """
    def __init__(self, prefixes):
        """Duplicates and empty prefixes are dropped; `prefixes` holds (words, the spelling the player typed)."""
        self.prefixes = []
        seen = set()
        for p in prefixes or []:
            n = norm(p)
            if n and n not in seen:
                seen.add(n)
                self.prefixes.append((n.split(), str(p).strip()))

    def __len__(self):
        """Number of prefixes."""
        return len(self.prefixes)

    def match(self, reading):
        """The prefix an item's reading starts with, as the player typed it, or None."""
        words = norm(reading).split()
        if not words:
            return None
        # one leading OCR junk token (a stray '|', '&' or glyph: no letters, or 1-2 characters) may come first
        starts = [0, 1] if len(words) > 1 and len(re.sub(r"[^a-z]", "", words[0])) <= 2 else [0]
        for target, original in self.prefixes:
            n = len(target)
            joined = " ".join(target)
            squashed = joined.replace(" ", "").replace("'", "")
            for start in starts:
                for size in (n, n + 1):     # n + 1: OCR split a word ("hunter s" for "hunter's")
                    window = words[start:start + size]
                    if len(window) < size:
                        continue
                    w_sq = "".join(window).replace("'", "")
                    if w_sq == squashed:
                        return original
                    if size == n and len(squashed) >= FUZZY_MIN_LEN and \
                            SequenceMatcher(None, w_sq, squashed).ratio() >= FUZZY_RATIO:
                        return original
        return None
