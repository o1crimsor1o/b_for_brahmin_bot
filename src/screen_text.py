"""
What the OCR words on screen say: workbench, weapon wheel, Challenges, dialogs, "too close to fast travel", the
map list, the Pay Caps prompt, loading, limbo, event completed / failed banners, respawn, Tab) CONTINUE, the
social menu tabs, event list rows, and how event kinds compare (Event Priority).
Functions of the words they are given (no screen reads); split out of testmain.py.
"""
import time
import re
import difflib


from difflib import SequenceMatcher
import menu_vision as mv    # main menu (which item is highlighted) + play select screen, without the INFO badge
from event_data import (classify_event_kind as classify_event, classify_row_kind as classify_row, norm_text,
                        seasonal_names, kind_rank)


def better(a, b):
    """True if event kind a is preferred over kind b (Event Priority order). None never wins; anything beats None."""
    return a is not None and (b is None or kind_rank(a) < kind_rank(b))


def best_kind(kinds):
    """The kind the Event Priority order puts first. Nones are ignored; None if nothing is left."""
    kinds = [k for k in kinds if k is not None]
    return min(kinds, key=kind_rank) if kinds else None


def is_top_kind(kind):
    """Nothing can beat this kind (it is first in the Event Priority order)."""
    return kind is not None and kind_rank(kind) == 0


# Text that only the map's event list shows (corroborates a lone icon match; the HUD never shows these)
MAP_LIST_MARKERS = ("public events", "head hunts", "mutated events", "nuke events", "seasonal events")


# "x1 bonus" .. "x4 bonus" in normalised text; l and i are OCR's 1.
TEAM_BONUS_RE = re.compile(r"\bx ?([1-4li]) ?bonus")


# Banner read without its verb ("Event ... Head Hunt", the word 'completed' not read): still counts, as long as the live
# tracker words (bounty / hunting) are gone. False = require a completed / complete word.
HEAD_HUNT_BANNER_LOOSE = True


SEASONAL_REJOIN_BLOCK = 600     # an event that completed / failed is not joined again for this long


seasonal_done = {}              # seasonal name -> when it completed / failed


# The event the bot is in or loading into: its name and kind, how that was found out, and when.
current_event = {"name": None, "kind": None, "how": None, "t": 0.0}


# Prompts on a workbench menu's hint bar.
WORKBENCH_HINT_WORDS = ("inspect", "extract", "craft", "modify", "repair", "scrap", "lock all", "junk")


# Text only the map (normal or SELECT RESPAWN LOCATION) shows. The map's Challenges panel lists "Scrap junk to produce
# ..." challenges and its hint bar has "TAB) EXIT", which used to read as a workbench menu: Tab then closed the respawn
# map, Space respawned, and round it went.
MAP_ONLY_WORDS = ("respawn", "photomode", "place marker", "zoom", "challenges", "mapbook", "expeditions",
                  "campslots", "c.a.m.p")


# Challenge lines that name scrap: they must not count as a workbench prompt.
CHALLENGE_SCRAP_RE = re.compile(r"scrap\s+\S*\s*to\s+produce|ultracite\s+scrap")


def workbench_text(words):
    """Hint-bar words of a workbench menu (scrap / craft / modify): 'exit' plus two more of its prompts.
    Never on the map: its challenge list ("Scrap junk to produce ...") and TAB) EXIT look the same to this test."""
    t = " ".join(words).lower() if words else ""
    if not t or "exit" not in t:
        return False
    if any(m in t for m in MAP_ONLY_WORDS) or camp_slots_text(words):
        return False
    t = CHALLENGE_SCRAP_RE.sub(" ", t)   # challenge / tracker lines naming scrap are not the hint bar
    return sum(w in t for w in WORKBENCH_HINT_WORDS) >= 2


def weapon_wheel_text(words):
    """The wheel's bottom hint bar: 'FAVORITES ... Mousewheel) SCROLL  Space) SELECT ... C) CHANGE  X) INSPECT/REPAIR'."""
    t = " ".join(words).lower() if words else ""
    hits = sum(k in t for k in ("favorites", "mousewheel", "scroll", "select", "change", "inspect/repair"))
    return "favorites" in t and hits >= 3


def challenges_screen_text(words):
    """True if the words are the full-page Challenges screen's hint bar."""
    return mv.challenges_screen_hint(words)


# (name, test on the box text, word the highlighted choice must contain before Enter)
KNOWN_DIALOGS = [
    ("Survival Tent could not be placed",
     lambda n: "survival tent" in n or "stay on this world" in n or ("tent" in n.split() and "placed" in n),
     "stay"),            # Stay On This World (NOT "Try to Find Another World", which would leave the server)
    ("Leave your current team?",
     lambda n: "leave your current team" in n or "leave your team" in n or "leave team" in n,
     "yes"),
]


def known_dialog_in_words(words):
    """Name of a KNOWN_DIALOGS message box whose text is in these OCR words (text only), else None."""
    if weapon_wheel_text(words):   # its "T) SURVIVAL TENT" hint is not the Survival Tent box
        return None
    n = norm_text(" ".join(words)) if words else ""
    return next((name for name, test, want in KNOWN_DIALOGS if test(n)), None)


def is_too_close_text(text):
    """True for the "You are too close to fast travel" box."""
    n = norm_text(text)
    return "too close" in n or ("close" in n.split() and "fast travel" in n)


def camp_slots_text(words):
    """'C.A.M.P. SLOTS' read by OCR ('c.a.m.p. slots' -> 'c a m p slots' -> 'campslots')."""
    return "campslots" in norm_text(" ".join(words)).replace(" ", "")


def map_list_words(words):
    """Map-only text is on screen: the C.A.M.P. SLOTS label, or the event list headers."""
    norm = norm_text(" ".join(words))
    return camp_slots_text(words) or "activities" in norm.split() or any(m in norm for m in MAP_LIST_MARKERS)


def is_caps_prompt_text(words):
    """
    'Pay N Caps to travel to this location?' / 'It costs N Caps. You do not have enough Caps...' read by OCR.
    Any two of pay / caps / travel, or caps with costs / enough. ('travel' alone is the normal Fast Travel banner.)
    """
    toks = {_clean(w) for w in words}
    if len(toks & {"pay", "caps", "travel"}) >= 2:
        return True
    return "caps" in toks and bool(toks & {"cost", "costs", "enough"})


def row_from_text(text):
    """(row type, kind) of one event-list row from all the text OCR'd in it."""
    norm = norm_text(text)
    toks = norm.split()
    fuzzy = lambda word: any(SequenceMatcher(None, t, word).ratio() >= 0.8 for t in toks)
    if "blast zone" in norm:
        return "nuke_zone", None
    if fuzzy("daily") and not fuzzy("public"):
        return "daily", None
    if fuzzy("activity") and not fuzzy("public"):
        return "activity", None
    kind = classify_row(text)[0]
    if kind is not None:
        return "public", kind
    if fuzzy("public") or fuzzy("event"):
        return "public", None   # a public event whose name couldn't be read
    return None, None


def is_failed(words):
    """'Failed' on screen (a Head Hunt / seasonal event was lost). Words are already lowercase."""
    return any("fail" in w for w in words)


def strip_blocked_seasonals(text):
    """Remove the names of seasonal events that already completed / failed: the map may keep listing them for a while."""
    now = time.time()
    for name, done_at in list(seasonal_done.items()):
        if now - done_at >= SEASONAL_REJOIN_BLOCK:
            del seasonal_done[name]
            continue
        text = re.sub(r"(?i)" + r"[^a-z0-9]+".join(re.escape(w) for w in name.split()), " ", text)
    return text


def seasonal_outcome(words):
    """'completed' / 'failed' next to a seasonal event name (unquoted: quoted names are the challenge list). Else None."""
    completed, failed = is_completed(words), is_failed(words)
    if not (completed or failed):
        return None
    unquoted, _quoted_only = seasonal_names(" ".join(words))
    if not unquoted:
        return None  # a "completed" toast for something else
    return "completed" if completed else "failed"


def is_tab_continue_text(words):
    """
    'Tab) CONTINUE' read by OCR, independent of screen scale. The first letter is often misread
    (the selected state reads as '‘ab) continue'), so any word ending in 'ab' plus 'continue'.
    """
    tokens = norm_text(" ".join(words)).split()
    return "continue" in tokens and any(tok.endswith("ab") for tok in tokens)


def team_bonus_multiplier(text):
    """The N of 'X<N> BONUS' (1-4) in OCR text, or None. OCR often reads the 1 as l or i."""
    m = TEAM_BONUS_RE.search(norm_text(text))
    if not m:
        return None
    return {"l": 1, "i": 1}.get(m.group(1)) or int(m.group(1))


def social_tab_from_matches(friends, team, recent, public=False):
    """
    Which social tab is SELECTED, from which tab images matched (the fallback when the selected tab's box can't be
    read). Only the selected tab shows its NAME (in its box); the others are bare icons. So the FRIENDS / PUBLIC
    TEAMS images (framed) and the TEAM / RECENT words each mean that tab is the selected one. More than one
    (mid-animation) or none -> None (unknown). Tab order: Friends, Team, Public Teams, Recent (it wraps).
    """
    hits = [name for name, hit in (("friends", friends), ("team", team), ("public", public), ("recent", recent)) if hit]
    return hits[0] if len(hits) == 1 else None


HEAD_HUNT_PHRASE = re.compile(r"\bhead ?hunt\b")   # "Head Hunt", not "Head Hunts" (the tracker's prose)


def completion_banner(words):
    """An event / Head Hunt completed banner in these words (stricter than the main loop's check: this runs on every
    screen read, so it also wants an event word or a known event name next to 'completed')."""
    try:
        if not words or map_list_words(words) or camp_slots_text(words) or is_loading(words):
            return False          # the map's lists and loading screen tips talk about events too
        if head_hunt_completed(words):
            return True
        if not is_completed(words):
            return False
        toks = norm_text(" ".join(words)).split()
        return "event" in toks or classify_event(" ".join(words))[0] is not None
    except Exception:
        return False


def _clean(word):
    """A word in lower case without the punctuation around it."""
    return word.strip().lower().strip(".:;,!?()[]")


# Real words as close to "loading" as its OCR slips are.
LOADING_LOOKALIKES = {"looking", "lodging", "loving", "locking", "logging", "lowing", "loaded", "loader", "lobbing",
                      "lofting", "lording", "lowering"}


def is_loading(words):
    """
    Any OCR word that STARTS with 'loading' after stray punctuation ('loading', 'loading...', "'loading"), or an OCR
    slip of it ('loboing..', 'loadinq'). Words that merely contain it (reloading, downloading) are not the loading
    screen. Seasonal events have their own loading card ("EVENT DETAILS" + description), which counts too.
    """
    for w in words:
        t = re.sub(r"[^a-z]", "", w.lower().replace("0", "o").replace("1", "l"))   # OCR digit slips
        if t.startswith("loading"):
            return True
        if (t.startswith("lo") and 6 <= len(t) <= 9 and t not in LOADING_LOOKALIKES
                and SequenceMatcher(None, t[:7], "loading").ratio() >= 0.7):
            return True
    return "event details" in norm_text(" ".join(words))


# First word of each team panel title ("CASUAL TEAM").
TEAM_TYPE_WORDS = {"hunting", "casual", "building", "event", "exploration", "roleplay", "pvp"}


def strip_team_labels(words):
    """
    Drop the HUD team panel's title ("HUNTING TEAM", "CASUAL TEAM" ...) from the screen words. A Hunting Team's
    title has the word 'hunting' in it, which used to make the bot think a Head Hunt was on screen.
    'team' is matched loosely (OCR: 'tean', 'teah', 'team:').
    """
    out, skip = [], False
    cleaned = [_clean(w) for w in words]
    for i, w in enumerate(words):
        if skip:
            skip = False
            continue
        nxt = cleaned[i + 1] if i + 1 < len(cleaned) else ""
        if cleaned[i] in TEAM_TYPE_WORDS and (nxt.startswith("tea") or SequenceMatcher(None, nxt, "team").ratio() >= 0.75):
            skip = True        # drop "hunting" AND "team"
            continue
        out.append(w)
    return out


def is_head_hunt(words):
    """
    'Bounty Hunting: Head Hunt' (the event tracker / banner) on screen: 'head' right before 'hunt' (an OCR slip in
    'hunt' is forgiven), after the team panel title is removed ('HUNTING TEAM' alone is a team type). Not a Head
    Hunt: 'Bounty Hunting: Grunt Hunt' and the other bounties, and a quest that mentions 'Head Hunts' ('... lurking
    near Head Hunts'), even with both in the quest tracker at once.
    """
    words = strip_team_labels(words)
    if HEAD_HUNT_PHRASE.search(norm_text(" ".join(words))):
        return True
    toks = [_clean(w) for w in words]
    return any(a == "head" and _is_hunt(b) for a, b in zip(toks, toks[1:]))


def _is_hunt(tok):
    """'hunt' / 'hunting', or one OCR slip from 'hunt' ('hunl', 'hnut'); never 'hunts' (the plural is prose)."""
    if tok in ("hunt", "hunting"):
        return True
    return len(tok) == 4 and SequenceMatcher(None, tok, "hunt").ratio() >= 0.75


# Texts of a world search that leaves the player waiting in between.
LIMBO_PHRASES = ("world full", "found world")


def in_limbo(words):
    """'World Full' / 'Found World' on screen."""
    text = " ".join(words).lower()
    return any(phrase in text for phrase in LIMBO_PHRASES)


def respawn_signals(words):
    """(give_up, respawn, select_location, dying) from the screen text."""
    norm = norm_text(" ".join(words))
    tokens = norm.split()
    respawn = any("respawn" in tok for tok in tokens)
    give_up = "give up" in norm
    select_loc = "select respawn location" in norm or (
        respawn and "select" in tokens and "location" in tokens)
    dying = "critically" in tokens or "injured" in tokens
    return give_up, respawn, select_loc, dying


def is_respawn_state(words):
    """True if the words are any part of dying or respawning."""
    return any(respawn_signals(words))


def is_select_respawn_location(words):
    """True if the words are the SELECT RESPAWN LOCATION map."""
    return respawn_signals(words)[2]


def completion_kind(tok):
    """
    'strong' = completed, including OCR slips ('compieted', 'completd'); 'weak' = a bare 'complete'; else None.
    A bare 'complete' is everywhere in the tracked challenge text ("Complete 3 Daily Ops"), so it never counts alone.
    """
    if len(tok) < 6 or tok.startswith(("completel", "completi", "complex", "compliment")):
        return None
    if tok == "complete":
        return "weak"
    if difflib.SequenceMatcher(None, tok, "completed").ratio() >= 0.82:
        return "strong"
    return None


def is_completed(words):
    """'Completed' on screen (event / head hunt finished), tolerant of OCR slips. Words are already lowercase."""
    if any("completed" in w for w in words):
        return True
    return any(completion_kind(tok) == "strong" for tok in norm_text(" ".join(words)).split())


def head_hunt_completed(words):
    """
    The "Event Completed: Head Hunt" banner, even when OCR only gets some of it. One of the banner words
    (completed / complete / event) together with a Head Hunt word (head / hunt):
        completed + head/hunt                 -> yes
        complete  + event + head/hunt         -> yes ('d' lost)
        event + head/hunt, no 'bounty' or 'hunting' on screen -> yes (verb not read; the live tracker text is gone)
    Not a banner: the live tracker ("Bounty Hunting: Head Hunt"), a challenge ("Complete 1 Head Hunt", no event word)
    or anything that says failed.
    """
    toks = norm_text(" ".join(strip_team_labels(words))).split()   # "HUNTING TEAM" is not the Head Hunt tracker
    if not any(tok in ("head", "hunt") for tok in toks):
        return False
    if any("fail" in tok for tok in toks):
        return False
    kinds = {completion_kind(tok) for tok in toks}
    event = "event" in toks
    tracker = any(tok in ("bounty", "hunting") for tok in toks)
    if "strong" in kinds:
        return True
    if "weak" in kinds and event:
        return True
    return HEAD_HUNT_BANNER_LOOSE and event and not tracker


def _has_word(tokens, word, cutoff=0.8):
    """OCR-tolerant word match ('favor' also matches 'favar', 'fav0r')."""
    return any(t == word or SequenceMatcher(None, t, word).ratio() >= cutoff for t in tokens)


def star_state_label(state):
    """Where the starred friend is, in words for the log."""
    return {"online": "online in another world", "same_server": "in our server", "visiting": "in a private world",
            None: "offline / not found"}.get(state, str(state))


def panel_public_title(panel):
    """
    The event NAME on the Public Event row of the World Activity panel: the line under 'Public Event ... 1s ago'.
    Only that row counts: the Daily Ops and Activity rows have names of their own that must not be classified.
    Returns '' when the row cannot be found.
    """
    lines = [ln.strip() for ln in panel.splitlines() if ln.strip()]
    for i, ln in enumerate(lines):
        toks = norm_text(ln).split()
        if any(SequenceMatcher(None, t, "public").ratio() >= 0.8 for t in toks) and \
           any(SequenceMatcher(None, t, "event").ratio() >= 0.8 for t in toks):
            return lines[i + 1] if i + 1 < len(lines) else ""
    return ""


def is_fast_travelling(words):
    """'Fast Travel' / 'Fast Travelling' / 'Fast Traveling' on screen."""
    return "fast travel" in norm_text(" ".join(words))


def current_event_suffix():
    """' (Free Range)' when the loading screen / join said which event this is."""
    return f" ({current_event['name']})" if current_event.get("name") else ""
