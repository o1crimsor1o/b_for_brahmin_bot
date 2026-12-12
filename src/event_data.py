"""
Fallout 76 public event data for the priority fork.

Sources (checked Oct 6 2026): index76.com/events, falloutbuilds.com/fo76/events,
Fallout Fandom wiki (Blast zone, Head Hunt, Neurological Warfare, A Colossal Problem).

Priority (lower number wins):
    0 = Seasonal event (Mischief Night, Fasnacht, ...). Beats EVERYTHING, even Head Hunts.
    1 = Head Hunt
    2 = Mutated event
    3 = Nuke event
    4 = every other public event
    5 = Infestation
This is the DEFAULT order. The user can reorder the six kinds in the UI's Event Priority pane; the order is
saved to event_priority.json and classify_event / classify_row return the user's rank (lower still wins).
"""
import json
import logging
import re
from difflib import SequenceMatcher

import paths

# The bot's log.
log = logging.getLogger("Fo76Bot")

# ---------------------------------------------------------------- priority 0
# Purely seasonal public events. Matching keys are short on purpose so OCR slips and
# partial names still match ("Fasnacht Day" -> "fasnacht", "Grahm's Meat Cook" -> "meat cook").
SEASONAL_EVENTS = [
    "Mischief Night",        # Rapidan Camp, every hour (Oct 6-20, 2026)
    "Fasnacht",              # Fasnacht Day, Helvetia
    "Big Bloom",             # The Big Bloom, Skyline Valley
    "Meat Cook",             # Meat Week: Grahm's Meat Cook
    "Primal Cuts",           # Meat Week
    "Mothman Equinox",       # The Mothman Equinox, Point Pleasant
    "Invaders from Beyond",  # alien invasion, 6 possible locations
]

# ---------------------------------------------------------------- priority 1
HEAD_HUNT = ["Bounty Hunting: Head Hunt"]   # started by a wanted poster / 5000 caps, not a nuke

# ---------------------------------------------------------------- priority 3
# Only start when a nuke lands in the right place.
NUKE_EVENTS = [
    "Scorched Earth",        # nuke Fissure site Prime
    "A Colossal Problem",    # nuke Monongah Mine
    "Seismic Activity",      # nuke blast zone event
    "Neurological Warfare",  # nuke anywhere in Skyline Valley
]

# ---------------------------------------------------------------- priority 4
# Public events NOT triggered by a nuke.
OTHER_PUBLIC_EVENTS = [
    "Beasts of Burden",
    "Campfire Tales",
    "Dangerous Pastimes",        # Skyline Valley
    "Distinguished Guests",
    "Encryptid",                 # player-triggered by a quest line, but no nuke
    "Eviction Notice",
    "Feed the People",
    "Free Range",
    "Gearin' Up",                # Burning Springs
    "Guided Meditation",
    "Heart of the Swamp",
    "Line in the Sand",
    "Lode Baring",
    "Moonshine Jamboree",
    "Most Wanted",               # Nuka-World on Tour
    "One Violent Night",
    "Project Paradise",
    "Radiation Rumble",
    "Safe and Sound",
    "Sinkhole Solutions",        # Burning Springs
    "Spin the Wheel",            # Nuka-World on Tour
    "Swarm of Suitors",
    "Tea Time",
    "Test Your Metal",
    "The Path to Enlightenment",
    "Tunnel of Love",            # Nuka-World on Tour
    "Uranium Fever",
]

# Enter-the-area / quest style events (priority 4 if they ever show up)
AREA_TRIGGERED_EVENTS = [
    "Back on the Beat",
    "Breach and Clear",
    "Fertile Soil",
    "Leader of the Pack",
    "Riding Shotgun",
]

# Listed by only one source or only in older lists. Unverified, kept so they still rank as 4.
UNVERIFIED_EVENTS = [
    "Jail Break",         # in the older falloutbuilds pool, absent from index76's current list
    "Collision Course",   # index76 only
    "Battle Bot",         # index76 only
    "Patrol Duty",        # index76 only
    "Gearing Up",         # index76 only (may be the same as Gearin' Up)
]

# Mutated Public Events is a rotating weekend event: the normal events above run in mutated form.
# ASSUMPTION: the word "mutated" appears in the event text. Confirm with a screenshot.
MUTATED_WORDS = ["mutated"]

# ---------------------------------------------------------------- user priority order
# An event KIND is what an event is (fixed ids below). Its RANK is where the user put that kind in the
# Event Priority pane (0 = most wanted). classify_event / classify_row return the RANK, so "lower number
# wins" still holds everywhere in the bot; the default order equals the original fixed order.
KIND_SEASONAL, KIND_HEAD_HUNT, KIND_MUTATED, KIND_NUKE, KIND_OTHER, KIND_INFESTATION = 0, 1, 2, 3, 4, 5
KIND_LABELS = {0: "Seasonal Event", 1: "Head Hunt", 2: "Mutated Event", 3: "Nuke Event", 4: "Other Public Event",
               5: "Infestation"}
KIND_KEYS = {0: "seasonal", 1: "head_hunt", 2: "mutated", 3: "nuke", 4: "other", 5: "infestation"}   # stable names for the JSON file
KIND_DESCRIPTIONS = {
    0: "Mischief Night, Fasnacht, Meat Week, Mothman Equinox, Invaders from Beyond",
    1: "Bounty Hunting: Head Hunt",
    2: "Any public event running in mutated form",
    3: "Scorched Earth, A Colossal Problem, Seismic Activity, Neurological Warfare",
    4: "Every other public event",
    5: "Infestation: the rows in the World Activity panel that say \"Found By <player>\"",
}
DEFAULT_ORDER = [0, 1, 2, 3, 4, 5]   # Infestation starts last: drag it up to prefer it
PRIORITY_FILE = "event_priority.json"   # in the per-user state folder (paths.state)

# Kinds in the player's order, most wanted first.
_order = list(DEFAULT_ORDER)
# Kind -> its place in _order.
_rank = {}
_ignored = set()       # kinds the user ticked "Ignore" on: never reported as an event, so the bot never goes for them
PRIORITY_LABELS = {}   # rank -> label of the kind at that rank (rebuilt in place, so imports stay valid)


def _apply_order(order):
    """Use this order: refills _rank and PRIORITY_LABELS in place."""
    global _order
    _order = list(order)
    _rank.clear()
    _rank.update({k: i for i, k in enumerate(_order)})
    PRIORITY_LABELS.clear()
    PRIORITY_LABELS.update({i: KIND_LABELS[k] for i, k in enumerate(_order)})


def _valid_order(order):
    """True if `order` names every kind exactly once."""
    try:
        return sorted(int(k) for k in order) == DEFAULT_ORDER and len(order) == len(DEFAULT_ORDER)
    except (TypeError, ValueError):
        return False


def _priority_path(path=None):
    """The given path, or the one in the state folder."""
    return path or paths.state(PRIORITY_FILE)


def get_ignored():
    """Kinds the user ignores (a set of kind ids)."""
    return set(_ignored)


def _valid_ignored(kinds):
    """True if every entry is a known kind."""
    try:
        return all(int(k) in KIND_KEYS for k in kinds)
    except (TypeError, ValueError):
        return False


def set_ignored(kinds, save=True, path=None):
    """Apply a new ignore set (any subset of the kinds) and optionally save it with the order."""
    if not _valid_ignored(kinds):
        raise ValueError(f"Invalid ignore set: {kinds}")
    _ignored.clear()
    _ignored.update(int(k) for k in kinds)
    return save_priority(path=path) if save else True


def get_order():
    """Current order of kinds, most wanted first, e.g. [0, 1, 2, 3, 4]."""
    return list(_order)


def kind_rank(kind):
    """Rank (0 = most wanted) the user gave this kind."""
    return _rank[kind]


def save_priority(order=None, path=None):
    """Write the order to event_priority.json. Returns True on success."""
    order = get_order() if order is None else list(order)
    if not _valid_order(order):
        raise ValueError(f"Invalid priority order: {order}")
    try:
        paths.write_atomic(_priority_path(path), json.dumps(
            {"order": [KIND_KEYS[int(k)] for k in order],
             "ignore": [KIND_KEYS[k] for k in sorted(_ignored)]}, indent=2))
        return True
    except OSError as e:
        log.warning(f"Couldn't save the Event Priority: {e}")
        return False


def set_order(order, save=True, path=None):
    """Apply a new order (list of kinds, most wanted first) and optionally save it."""
    if not _valid_order(order):
        raise ValueError(f"Invalid priority order: {order}")
    _apply_order([int(k) for k in order])
    return save_priority(path=path) if save else True


def load_priority(path=None):
    """Load event_priority.json if present and valid, else keep/restore the default order. Returns the order."""
    order = list(DEFAULT_ORDER)
    ignore = set()
    try:
        with open(_priority_path(path), encoding="utf-8") as f:
            saved = json.load(f)
        keys = saved.get("order", [])
        by_key = {v: k for k, v in KIND_KEYS.items()}
        try:                                           # an older file has no "ignore": nothing is ignored
            ignore = {by_key[k] for k in saved.get("ignore", [])}
        except (KeyError, TypeError):
            ignore = set()
        candidate = [by_key[k] for k in keys]
        if sorted(candidate) == [0, 1, 2, 3, 4]:      # a list saved before Infestation existed: keep it, add it last
            candidate.append(KIND_INFESTATION)
        if _valid_order(candidate):
            order = candidate
    except FileNotFoundError:
        pass                                           # never changed from the default
    except ValueError as e:
        paths.quarantine(_priority_path(path), log, e)       # the next change would save over it
    except (OSError, KeyError, AttributeError, TypeError) as e:
        log.warning(f"Couldn't use the saved Event Priority: {e!r}. Using the default order.")
        ignore = set()
    _ignored.clear()
    _ignored.update(ignore)
    _apply_order(order)
    return get_order()


def reset_priority(save=True, path=None):
    """Back to DEFAULT_ORDER with nothing ignored."""
    _ignored.clear()
    return set_order(DEFAULT_ORDER, save=save, path=path)


_apply_order(DEFAULT_ORDER)


def _norm(text):
    """lowercase, punctuation -> spaces, collapse whitespace (OCR-tolerant)."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", text.lower())).strip()


# The name other modules use.
norm_text = _norm


# Normalised event names, per kind.
_HEAD = [_norm(n) for n in HEAD_HUNT] + ["head hunt"]
_SEASONAL = [_norm(n) for n in SEASONAL_EVENTS]
_NUKE = [_norm(n) for n in NUKE_EVENTS]
_OTHER = [_norm(n) for n in OTHER_PUBLIC_EVENTS + AREA_TRIGGERED_EVENTS + UNVERIFIED_EVENTS]

# ---------------------------------------------------------------- quote awareness (seasonal names)
# A seasonal name inside quotes ("Mischief Night", curly, single, guillemets ...) is text from the
# tracked-challenges list on the right of the map, NOT proof that the event is running.
_QUOTES = set("\"'`\u00b4\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u201f\u00ab\u00bb\u2039\u203a\u2032\u2033\u275b\u275c\u275d\u275e\uff02\uff07")
_APOSTROPHES = set("'\u2019\u2018\u00b4`\u2032")
_SEASONAL_RE = [
    (_norm(n), re.compile(r"(?<![a-z0-9])" + r"[^a-z0-9]+".join(re.escape(w) for w in _norm(n).split()) + r"(?![a-z0-9])"))
    for n in SEASONAL_EVENTS
]


def _is_quoted(low, start, end):
    """Is the match low[start:end] wrapped in (or touching) a quote character on either side?"""
    i = start - 1
    while i >= 0 and low[i].isspace():
        i -= 1
    if i >= 0 and low[i] in _QUOTES and (i == 0 or not low[i - 1].isalpha()):
        return True
    j = end
    while j < len(low) and low[j].isspace():
        j += 1
    if j < len(low) and low[j] in _QUOTES:
        possessive = low[j] in _APOSTROPHES and j == end and j + 1 < len(low) and low[j + 1].isalpha()
        if not possessive:  # "Mischief Night's" is a possessive, not a closing quote
            return True
    return False


def seasonal_names(text):
    """
    Returns (unquoted, quoted_only): seasonal event names found in the text.
      unquoted    - seen at least once WITHOUT quotes  -> the event itself (running / on the list)
      quoted_only - only ever seen inside quotes       -> challenge-list text, event not proven running
    """
    low = text.lower()
    unquoted, quoted_only = [], []
    for name, rx in _SEASONAL_RE:
        hits = [_is_quoted(low, m.start(), m.end()) for m in rx.finditer(low)]
        if not hits:
            continue
        (quoted_only if all(hits) else unquoted).append(name)
    return unquoted, quoted_only


def _event_candidates(text):
    """Every kind the text matches, as (kind, matched_name), first match per kind in list order."""
    t = _norm(text)
    if not t:
        return []
    found = []
    # Seasonal is matched by event NAME only, never by the word "seasonal" (the Slasher storyline
    # and the list header both put that word on screen), and only when the name appears at least
    # once WITHOUT quotes (quoted names are the tracked-challenges list).
    unquoted, _quoted_only = seasonal_names(text)
    if unquoted:
        found.append((KIND_SEASONAL, unquoted[0]))
    name = next((n for n in _HEAD if n in t), None)
    if name:
        found.append((KIND_HEAD_HUNT, name))
    if any(w in t.split() for w in MUTATED_WORDS):
        found.append((KIND_MUTATED, "mutated"))
    if "nuke events" in t:  # the map list has its own "Nuke Events" section
        found.append((KIND_NUKE, "nuke events"))
    else:
        name = next((n for n in _NUKE if n in t), None)
        if name:
            found.append((KIND_NUKE, name))
    name = next((n for n in _OTHER if n in t), None)
    if name:
        found.append((KIND_OTHER, name))
    if infestation_row(text):
        found.append((KIND_INFESTATION, "infestation"))
    return found


def infestation_row(text):
    """
    A World Activity row / list row that says "Infestation  Found By <player>". The map's own status line
    ("[INFESTATION:1]", an overlay counter) is NOT a row: an 'infestation' followed by ':<number>' never counts.
    """
    low = str(text).lower()
    for m in re.finditer(r"infest\w{0,6}", low):
        if re.match(r"\s*:\s*\d", low[m.end():m.end() + 4]):
            continue
        window = low[m.end():m.end() + 45]
        if "found" in window or re.search(r"\bby\b", window):
            return True
    return False


def _pick(candidates):
    """The candidate whose kind the user ranks highest -> (kind, name), or (None, None)."""
    candidates = [c for c in candidates or [] if c[0] not in _ignored]    # an ignored kind is not an event to us
    if not candidates:
        return None, None
    return min(candidates, key=lambda c: _rank[c[0]])


def classify_event_kind(text):
    """Like classify_event but returns (KIND, matched_name). Use KIND_LABELS[kind] for a label."""
    return _pick(_event_candidates(text))


def classify_event(text):
    """
    Returns (priority, matched_name) for OCR text, or (None, None) if no known event.
    priority is the user's rank for the event's kind (0 = most wanted; default order is
    0 Seasonal > 1 Head Hunt > 2 Mutated > 3 Nuke > 4 Other). When the text matches several kinds
    (e.g. a mutated nuke event, or a whole map list), the kind the user ranks highest wins.
    """
    kind, name = classify_event_kind(text)
    return (None, None) if kind is None else (_rank[kind], name)


# Words that make a row a Head Hunt even when the rest didn't read, and how alike a name must be to count.
_ROW_HEAD_TOKENS = ("hunt", "headhunt", "bounty")
FUZZY_CUTOFF = 0.82

# (priority, normalized name) for every known event, used for OCR-tolerant matching of a single row / panel
_ALL_NAMED = ([(0, n) for n in _SEASONAL] + [(1, n) for n in _HEAD] + [(3, n) for n in _NUKE] + [(4, n) for n in _OTHER]
              + [(KIND_INFESTATION, "infestation found by")])


def _fuzzy_score(name, text):
    """Best SequenceMatcher ratio of `name` against any window of `text` about as long as the name."""
    n = len(name)
    best = 0.0
    for w in range(max(3, n - 2), n + 3):
        for i in range(0, max(1, len(text) - w + 1)):
            sm = SequenceMatcher(None, name, text[i:i + w])
            if sm.real_quick_ratio() <= best or sm.quick_ratio() <= best:
                continue
            best = max(best, sm.ratio())
    return best


def _row_candidates(text):
    """Every kind one row's text could be, as (kind, matched name): the exact matches, else the OCR-tolerant ones."""
    found = [c for c in _event_candidates(text) if c[0] not in _ignored]
    if found:
        return found
    t = _norm(text)
    tokens = t.split()
    if KIND_HEAD_HUNT not in _ignored and any(tok.startswith(_ROW_HEAD_TOKENS) for tok in tokens):
        found.append((KIND_HEAD_HUNT, "head hunt (partial read)"))
    if KIND_MUTATED not in _ignored and any(SequenceMatcher(None, tok, "mutated").ratio() >= 0.8 for tok in tokens):
        found.append((KIND_MUTATED, "mutated (fuzzy)"))
    # Fuzzy name matching is the slow part: only try kinds the user ranks above what was already found.
    ceiling = min((_rank[k] for k, _ in found), default=len(_order))
    best = (0.0, None, None)
    for kind, nm in _ALL_NAMED:
        if _rank[kind] >= ceiling or kind in _ignored:
            continue
        sc = _fuzzy_score(nm, t)
        if sc > best[0] or (sc == best[0] and best[1] is not None and _rank[kind] < _rank[best[1]]):
            best = (sc, kind, nm)
    if best[0] >= FUZZY_CUTOFF:
        found.append((best[1], f"{best[2]} (fuzzy {best[0]:.2f})"))
    return found


def classify_row_kind(text):
    """Like classify_row but returns (KIND, matched_name)."""
    return _pick(_row_candidates(text))


def classify_row(text):
    """
    classify_event for ONE event row / the World Activity panel (short text), where OCR drops or garbles words
    (a Head Hunt row was read as 'public event hunt'). Order: exact classify_event, then a Head Hunt word
    ('hunt' / 'hunting' / 'bounty'), an OCR-tolerant 'mutated', and an OCR-tolerant match against every known
    event name (>= FUZZY_CUTOFF); of those, the kind the user ranks highest wins.
    NOT for whole-screen text: the map's list header 'Head Hunts' would match.
    Returns (user rank, matched_name) or (None, None).
    """
    kind, name = classify_row_kind(text)
    return (None, None) if kind is None else (_rank[kind], name)


# Pick up the saved order (if any) as soon as the bot imports this module.
load_priority()
