"""
Which event is the bot joining? Worked out from the loading screen, cross-checked with what the bot meant to join.

Most event fast travels load on an EVENT DETAILS card: the event's name in big letters, then its description and
objectives (seen in fo76bot.log for Mischief Night, Free Range, Moonshine Jamboree, Project Paradise, One Violent
Night, Gearin' Up, Spin the Wheel, Eviction Notice, Dangerous Pastimes, Beasts of Burden, Feed the People, Safe
and Sound). Some events load on the normal loading screen (tips, no card), and a friend join / respawn / server hop
loads without being an event at all. So, per loading screen:

  card read       -> the event is the one on the card: by its NAME (fuzzy, OCR-tolerant), else by phrases of its
                     description (built-in CARD_PHRASES below + text learned from earlier cards)
  no card at all  -> it is the event the bot was joining (join intent from the last ~2 min), if it was joining one;
                     else no event (friend join, respawn, title screen, server hop)
  card != intent  -> the card wins (the list moved, or the join went to a different row)

What it learns is kept in event_loading_cards.json (next to fo76bot.log): per event, how often it loaded WITH a card
and WITHOUT one, and the card text it saw. An event that has loaded several times and never showed a card is known
to have no special loading screen, so a card-less load for it is "expected", not "missed".

Pure logic (no screen grabs / keys): testmain feeds it the words it already read (LoadingContext.observe).
"""
import json
import logging
import paths
import re
import time
from difflib import SequenceMatcher

from event_data import (SEASONAL_EVENTS, HEAD_HUNT, NUKE_EVENTS, OTHER_PUBLIC_EVENTS, AREA_TRIGGERED_EVENTS,
                        UNVERIFIED_EVENTS, classify_event_kind, KIND_MUTATED, KIND_LABELS, norm_text)

# The bot's log.
log = logging.getLogger("Fo76Bot")

# In the state folder.
LEARN_FILE = "event_loading_cards.json"
INTENT_MAX_AGE = 150          # a join intent older than this is not what a loading screen belongs to
NO_CARD_KNOWN_AFTER = 3       # loaded this many times without a card (and never with one): has no card
TITLE_WINDOW = 14             # tokens after "event details" that hold the name
NAME_MATCH = 0.84             # fuzzy cutoff for a name read off the card
LEARNED_MATCH = 0.34          # content-word overlap with learned card text that counts as the same event

# Full display names (event_data keeps short matching keys for seasonal events).
DISPLAY = {"Bounty Hunting: Head Hunt": "Head Hunt", "Fasnacht": "Fasnacht Day", "Big Bloom": "The Big Bloom",
           "Meat Cook": "Grahm's Meat Cook", "Mothman Equinox": "The Mothman Equinox"}
ALL_EVENTS = (SEASONAL_EVENTS + HEAD_HUNT + NUKE_EVENTS + OTHER_PUBLIC_EVENTS + AREA_TRIGGERED_EVENTS
              + UNVERIFIED_EVENTS)

# Distinctive phrases of each card (description / objectives / place), lower case, punctuation-free. The first
# ones were read off real cards in fo76bot.log; the others are the event's location or subject (index76.com/events,
# fallout.wiki), which the card description names. Any ONE phrase identifies the event.
CARD_PHRASES = {
    "Mischief Night": ["jes 2r", "rapidan camp", "mischief makers", "rowdy eyebot", "sow mayhem"],
    "Free Range": ["brahmin lost their", "robotic handler", "way back to the farm"],
    "Moonshine Jamboree": ["moonshiner ned", "special batch of moonshine", "sunday brothers"],
    "Project Paradise": ["arktos pharma", "biome lab", "long lost experiment", "preferred food in each habitat"],
    "One Violent Night": ["buck s den", "beer house", "sounds of partying", "louder the racket", "jukebox"],
    "Gearin' Up": ["train a deathclaw", "jackson s junkyard"],
    "Spin the Wheel": ["cappy and bottle", "spin the wheel"],
    "Eviction Notice": ["foundation outpost", "rad scrubber", "call for help"],
    "Dangerous Pastimes": ["thrill seeking", "lightning harvester", "thunder mountain"],
    "Beasts of Burden": ["help luca", "stolen goods", "deal gone wrong", "load up the brahmin"],
    "Feed the People": ["mama dolce", "food processing"],
    "Safe and Sound": ["repeller speakers", "middle mountain pitstop"],
    "Radiation Rumble": ["emmett mountain"],
    "Uranium Fever": ["blackwater mine"],
    "Line in the Sand": ["fort defiance"],
    "Campfire Tales": ["camp adams"],
    "Distinguished Guests": ["bolton greens"],
    "Encryptid": ["pylon", "sheepsquatch"],
    "Guided Meditation": ["winding path"],
    "Heart of the Swamp": ["heart of the swamp"],
    "Lode Baring": ["mine site kittery", "mine shaft elaine"],
    "Swarm of Suitors": ["grafton lake", "pioneer scout"],
    "Tea Time": ["giant teapot"],
    "Test Your Metal": ["metal dome"],
    "The Path to Enlightenment": ["landview lighthouse"],
    "Tunnel of Love": ["tunnel of love"],
    "Most Wanted": ["most wanted"],
    "Sinkhole Solutions": ["tycoon lake"],
    "Scorched Earth": ["fissure site prime", "scorchbeast queen"],
    "A Colossal Problem": ["monongah mine", "earle williams"],
    "Neurological Warfare": ["hawksbill"],
    "Fasnacht": ["helvetia"],
    "Mothman Equinox": ["point pleasant"],
    "Invaders from Beyond": ["zetan", "invaders from beyond"],
}

# Words too common to tell cards apart.
_STOP = set("a an the of to and in on at for is are be by it its your you with from as that this or into up any "
            "will when while each event details".split())


def display_name(name):
    """An event's full name."""
    return DISPLAY.get(name, name)


def _toks(text):
    """The text's words, normalised."""
    return norm_text(str(text or "")).split()


def card_window(words):
    """(True, tokens after 'event details') if the EVENT DETAILS card is on screen, else (False, [])."""
    toks = _toks(" ".join(words) if isinstance(words, (list, tuple)) else words)
    for i in range(len(toks) - 1):
        if toks[i] == "event" and SequenceMatcher(None, toks[i + 1], "details").ratio() >= 0.8:
            return True, toks[i + 2:]
    return False, []


def _name_in(tokens, name):
    """Best fuzzy ratio of the event name against same-length token windows."""
    want = norm_text(name)
    n = len(want.split())
    best = 0.0
    for size in {n, n + 1, max(1, n - 1)}:
        for i in range(0, max(1, len(tokens) - size + 1)):
            best = max(best, SequenceMatcher(None, want, " ".join(tokens[i:i + size])).ratio())
    return best


def _content(tokens):
    """The words that say something about the event."""
    return {t for t in tokens if len(t) >= 4 and t not in _STOP}


class LoadingContext:
    """The bot's notion of 'what am I loading into'. One per bot run; persists what it learns."""

    def __init__(self, path=None, clock=time.time, log=None):
        """`path`, `clock` and `log` are for tests; the bot uses the state folder and the real time."""
        self.path = path or paths.state(LEARN_FILE)
        self.clock = clock
        self.log = log
        self.intent = None          # {"kind", "name", "source", "t"}
        self.loading = False
        self.card = None            # identification from the card during the current load
        self.card_seen = False      # an EVENT DETAILS card was on screen this load (even if not identified)
        self.card_text = []         # longest card token list this load (for learning)
        self.learned = self._load()

    # ------------------------------------------------ persistence
    def _load(self):
        """What was learned before, {event name: {"card", "no_card", "words"}}; {} if there is nothing readable."""
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("events", {}), dict):
                return data.get("events", {})
            paths.quarantine(self.path, log, "not a list of learned cards")
        except FileNotFoundError:
            pass                                       # nothing learned yet
        except ValueError as e:
            paths.quarantine(self.path, log, e)        # never let the next _save() write over it
        except OSError as e:
            log.warning(f"Couldn't read the learned loading cards: {e}")
        return {}

    def _save(self):
        """Write what was learned. A failure is logged."""
        try:
            paths.write_atomic(self.path, json.dumps({"events": self.learned}, indent=1))
        except OSError as e:
            log.warning(f"Couldn't save the learned loading cards: {e}")

    def has_no_card(self, name):
        """True if this event has loaded NO_CARD_KNOWN_AFTER times or more and never showed a card."""
        e = self.learned.get(display_name(name) if name else "", {})
        return e.get("no_card", 0) >= NO_CARD_KNOWN_AFTER and e.get("card", 0) == 0

    # ------------------------------------------------ what the bot meant to do
    def note_intent(self, kind, name=None, source="event"):
        """The bot is about to travel: source 'event' (joining one), or 'friend' / 'respawn' / 'title' / 'travel'."""
        self.intent = {"kind": kind, "name": canonical(name) if name else None, "source": source,
                       "t": self.clock()}

    def current_intent(self):
        """The last note_intent, unless it is older than INTENT_MAX_AGE."""
        if self.intent and self.clock() - self.intent["t"] <= INTENT_MAX_AGE:
            return self.intent
        return None

    # ------------------------------------------------ reading a card
    def identify(self, words):
        """
        The EVENT DETAILS card in these words: None if there is no card, else {"name", "kind", "how"} with name /
        kind None when the card couldn't be matched to an event ('how' = 'title' | 'description' | 'learned' | None).
        """
        is_card, toks = card_window(words)
        if not is_card:
            return None
        title = toks[:TITLE_WINDOW]
        best = (0.0, None)
        for ev in ALL_EVENTS:
            sc = _name_in(title, ev)
            if sc > best[0]:
                best = (sc, ev)
        if best[0] >= NAME_MATCH:
            return self._result(best[1], toks, "title")
        text = " " + " ".join(toks) + " "
        for ev, phrases in CARD_PHRASES.items():
            if any(f" {p} " in text for p in phrases):
                return self._result(ev, toks, "description")
        content = _content(toks)
        best = (0.0, None)
        for ev, e in self.learned.items():
            known = set(e.get("words", []))
            if content and known:
                sc = len(content & known) / max(1, min(len(content), len(known)))
                if sc > best[0]:
                    best = (sc, ev)
        if best[0] >= LEARNED_MATCH and len(content) >= 4:
            return self._result(best[1], toks, "learned")
        return {"name": None, "kind": None, "how": None}

    @staticmethod
    def _result(event, toks, how):
        """An identify() result for `event`; a card that says "mutated" makes it a mutated event."""
        kind, _ = classify_event_kind(event)
        if "mutated" in toks[:TITLE_WINDOW + 6]:
            kind = KIND_MUTATED
        return {"name": display_name(event), "kind": kind, "how": how}

    # ------------------------------------------------ the loading screen, as the bot sees it
    def observe(self, loading, words=None):
        """
        Call with every screen read (loading = is this a loading screen). Returns an event dict when something is
        decided, else None:
          {"type": "card", ...}      the card identified the event (once per load, as soon as it is read)
          {"type": "finished", ...}  the load just ended: the final answer for this load
        """
        if loading:
            if not self.loading:
                self.loading, self.card, self.card_seen, self.card_text = True, None, False, []
            if words:
                got = self.identify(words)
                if got is not None:
                    self.card_seen = True
                    _, toks = card_window(words)
                    if len(toks) > len(self.card_text):
                        self.card_text = toks
                    if got["name"] and (self.card is None or (self.card["how"] != "title" and got["how"] == "title")):
                        first = self.card is None
                        self.card = got
                        if first:
                            return dict(self._decide(final=False), type="card")
            return None
        if not self.loading:
            return None
        self.loading = False
        result = dict(self._decide(final=True), type="finished")
        self._learn(result)
        if result["source"] == "event" or result["how"] == "card":
            self.intent = None          # this load used it up
        return result

    def finish_unseen(self):
        """A join that loaded so fast no loading screen was read: decide from the intent, learn nothing."""
        if self.loading:
            return self.observe(False)
        intent = self.current_intent()
        if not intent:
            return None
        self.card, self.card_seen = None, False
        result = dict(self._decide(final=True), type="finished", unseen=True)
        self.intent = None
        return result

    def _decide(self, final):
        """The answer for this load from the card and the intent. See the module docstring for the rules."""
        intent = self.current_intent()
        src = intent["source"] if intent else None
        want = intent["name"] if intent else None
        if self.card:
            mismatch = bool(src == "event" and want and norm_text(want) != norm_text(self.card["name"]))
            return {"event": self.card["name"], "kind": self.card["kind"], "how": "card",
                    "matched_by": self.card["how"], "intent": want, "source": src, "mismatch": mismatch,
                    "card_seen": True}
        if src == "event":
            expected = bool(want and self.has_no_card(want))
            return {"event": want, "kind": intent["kind"], "how": "intent", "matched_by": None, "intent": want,
                    "source": src, "mismatch": False, "card_seen": self.card_seen, "no_card_expected": expected}
        return {"event": None, "kind": None, "how": "none", "matched_by": None, "intent": want, "source": src,
                "mismatch": False, "card_seen": self.card_seen}

    def _learn(self, result):
        """Count the load with or without a card, and keep the longest card text."""
        name = result["event"]
        if not name:
            return
        e = self.learned.setdefault(name, {"card": 0, "no_card": 0, "words": []})
        if result["how"] == "card":
            e["card"] += 1
            words = sorted(_content(self.card_text[:60]))
            if words and len(words) > len(e.get("words", [])):
                e["words"] = words[:60]
        elif result["source"] == "event" and not result["card_seen"]:
            e["no_card"] += 1
        self._save()


def canonical(name):
    """A scanned / OCR'd event name ('gearin up', 'bounty hunting head hunt', 'mischief night (fuzzy 0.93)')
    -> the display name of the known event it is, or the cleaned text when it isn't a known one."""
    t = re.sub(r"\(.*?\)", " ", str(name or ""))
    toks = _toks(t)
    if not toks:
        return None
    best = (0.0, None)
    for ev in ALL_EVENTS:
        sc = SequenceMatcher(None, norm_text(ev), " ".join(toks)).ratio()
        if sc > best[0]:
            best = (sc, ev)
    if best[0] >= NAME_MATCH:
        return display_name(best[1])
    if "head hunt" in " ".join(toks):
        return "Head Hunt"
    return " ".join(toks)


def describe(result):
    """One log line for a decided load."""
    ev = result.get("event")
    kind = KIND_LABELS.get(result.get("kind"), "event")
    if result["how"] == "card":
        line = f"Loading screen card: joining {ev} ({kind}, read from the card's {result['matched_by']})."
        if result.get("mismatch"):
            line += f" Not {result['intent']}, which the bot meant to join: going with the card."
        return line
    if result["how"] == "intent":
        why = ("this event has no special loading screen" if result.get("no_card_expected")
               else "no event card on the loading screen" + (" (a card was there but unreadable)"
                                                              if result.get("card_seen") else ""))
        return f"Loaded in: joining {ev or 'the selected event'} ({kind}, from the join; {why})."
    src = {"friend": "a friend join", "respawn": "a respawn", "title": "the title screen join",
           "travel": "a fast travel"}.get(result.get("source"), "no join the bot made")
    return f"Loaded in: not an event (loading screen from {src}, no event card)."
