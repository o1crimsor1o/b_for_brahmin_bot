"""Live status from the bot process to the Control Panel, as tuples on one multiprocessing.Queue:

    ("action", level, text)                what the bot is doing: a log line, summarised
    ("boost", state)                       S.C.O.R.E. boost: "active" | "out" | "inactive" | "unknown"
    ("boost_time", seconds, read_at)       time left on the booster when it was last read
    ("rabbit", name, presence, join)       the starred friend the bot follows
    ("event", name, label)                 the event the bot loaded into
    ("friends", statuses)                  what the Friends list said about each friend
    ("scrap", "running" | other)           the event bot's own Auto Scrap run started / ended

    bot process:   live_status.attach(queue, logger)   # main() / scrap_main(), after setup_logger()
                   live_status.post_boost("active")
    Control Panel: ui.poll_live reads them

summarize() turns a raw log message into the short action shown in the panel: OCR word dumps are dropped (or cut
off), and a few chatty messages get a plain-words summary. It is a pure function (tests/test_live_status.py).

Posting never blocks or raises: a full or broken queue loses the message, not the bot.
"""
import logging
import re

# The queue attach() was given. None until then, and nothing is posted.
_queue = None
# Longest action text the panel shows, in characters.
MAX_LEN = 150

# (pattern, replacement): the first that matches wins. Replacement None = don't show this line at all (keep the
# previous action on screen). A string may use the pattern's groups (\1 ...).
RULES = [
    (r"^UI words:", None),
    (r"^Post-join OCR words:", None),
    (r"^Fo76Bot logger setup complete", "Bot started."),
    (r"^World Activity panel:", "Checking World Activity Panel"),
    (r"^Event list read in one pass \((\d+) rows?\).*", r"Reading the event list (\1 rows)"),
    (r"^Event list read \((\d+) rows?\).*", r"Reading the event list (\1 rows)"),
    (r"^Selected public row reads .*? -> (.+)$", r"Selected row: \1"),
    (r"^(.*?): halfway check, still loading=True\..*", r"\1: halfway check, still loading"),
    (r"^(.*?): halfway check, still loading=False\..*", r"\1: halfway check, loaded in"),
    (r"^Starred friends read from the list: .*", "Reading the Friends list"),
    (r"^Friends online in other worlds: .*", "Reading the Friends list (online friends)"),
    (r"^Social menu open on tab: (\w+)\.", r"Social menu open (\1 tab)"),
    (r"^Walk checkpoint '([^']+)': confirmed.*", r"Walk checkpoint: \1 confirmed"),
    (r"^Walk checkpoint '([^']+)': NOT confirmed.*", r"Walk checkpoint: \1 not confirmed, carrying on"),
]
# RULES, compiled.
_RULES = [(re.compile(p, re.S), r) for p, r in RULES]
# Tails that are raw OCR / debug dumps: everything from here on is cut off.
_CUT = re.compile(r"\s*(?:\.\s*)?(?:OCR words|Words|Full panel|Panel|Raw)\s*:\s*[\[{'\"(].*$", re.S | re.I)


def summarize(level, message):
    """Short action text for a log line, or None if the line isn't worth showing (an OCR dump)."""
    msg = str(message or "").strip()
    if not msg:
        return None
    for rx, rep in _RULES:
        if rx.search(msg):
            if rep is None:
                return None
            msg = rx.sub(rep, msg) if "\\" in rep else rep
            break
    msg = _CUT.sub("", msg)
    msg = msg.splitlines()[0].strip() if msg else ""
    if not msg:
        return None
    if len(msg) > MAX_LEN:
        msg = msg[:MAX_LEN - 1].rstrip() + "…"
    return msg


class LiveHandler(logging.Handler):
    """Sends INFO and above, summarised, to the Control Panel queue. Never blocks or raises."""

    def __init__(self, queue):
        """Sends to `queue`, a multiprocessing.Queue the Control Panel reads."""
        super().__init__(level=logging.INFO)
        self.queue = queue

    def emit(self, record):
        """Post the record's summary, unless it is one that isn't worth showing."""
        try:
            text = summarize(record.levelname, record.getMessage())
            if text is None:
                return
            self.queue.put_nowait(("action", record.levelname, text))
        except Exception:
            pass


def attach(queue, logger):
    """Hook the queue to the logger (call after setup_logger, which clears handlers). queue=None does nothing."""
    global _queue
    _queue = queue
    for h in list(logger.handlers):
        if isinstance(h, LiveHandler):
            logger.removeHandler(h)
    if queue is not None:
        logger.addHandler(LiveHandler(queue))


def post(kind, *values):
    """Send (kind, *values) to the Control Panel. Dropped when there is no queue or it is full."""
    if _queue is None:
        return
    try:
        _queue.put_nowait((kind,) + tuple(values))
    except Exception:
        pass


def post_boost(state):
    """Send the boost state: "active", "out" (no boosters left), "inactive" or "unknown"."""
    post("boost", state)


# ---- the starred friend ("rabbit"): who he is, where he is, and what the bot is doing about it
# Friends-list state -> the word the panel shows for where the friend is.
PRESENCE = {"online": "Online", "same_server": "Online", "visiting": "Visiting Private", None: "Offline",
            "unknown": "Unknown"}


def rabbit_labels(state, joining=False, finding=False):
    """
    (presence, join) texts for the Control Panel's "Rabbit Status" line.
      state:   'online' (in another server), 'same_server' (in OURS), 'visiting' (in a private world), None
               (offline / not on the list), 'unknown' (not read yet); any other text is shown as it is
      joining: the bot is joining his world right now        finding: the bot is looking for him on the list
    presence: Online, Offline, Visiting Private, Unknown (or the other text)
    join:     Joining, Finding, In Server, Elsewhere (online but not in our server), Waiting (away: nothing to join)
    """
    if state in PRESENCE:
        presence = PRESENCE[state]
    else:
        presence = str(state).replace("_", " ").title()
    if joining:
        join = "Joining"
    elif finding:
        join = "Finding"
    elif state == "same_server":
        join = "In Server"
    elif state == "online":
        join = "Elsewhere"
    else:
        join = "Waiting"
    return presence, join


# The last rabbit message sent, so an unchanged one isn't sent again.
_rabbit_last = [None]


def post_rabbit(name, state, joining=False, finding=False):
    """("rabbit", name, presence, join) to the Control Panel, only when it changed."""
    msg = (name,) + rabbit_labels(state, joining, finding)
    if msg == _rabbit_last[0]:
        return
    _rabbit_last[0] = msg
    post("rabbit", *msg)


def time_left_text(seconds, read_at, now=None):
    """
    The booster's time left for the Control Panel, counted down from the last read: '12h left', '43m left',
    '<1m left'. The game shows whole units ("(12h)" = 12h and some minutes), so this is the time it has AT LEAST.
    None when no time is known.
    """
    import time
    if seconds is None or read_at is None:
        return None
    now = time.time() if now is None else now
    left = seconds - max(0.0, now - read_at)
    if left >= 3600:
        return f"{int(left // 3600)}h left"
    if left >= 60:
        return f"{int(left // 60)}m left"
    return "<1m left"


def post_boost_timer(seconds, read_at):
    """The booster's time left as last read (seconds; None = no timer) and when it was read (time.time())."""
    post("boost_time", seconds, read_at)
