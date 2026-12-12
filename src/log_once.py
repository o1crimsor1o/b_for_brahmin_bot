"""
Logging for failures that can repeat every loop: the first one is logged, the same one again only after `every`
seconds, so a broken template or a lost X connection shows up in the log without filling it.

    log_once.note(logger, ("match", icon), f"Couldn't match {icon}: {e}")
    log_once.note(logger, "pane-poll", "Friends pane refresh failed", exc_info=True)
"""
import logging
import time

# Seconds before the same failure may be logged again.
EVERY = 300.0
# key -> clock time it was last logged.
_last = {}


def note(logger, key, message, every=EVERY, level=logging.WARNING, exc_info=False, clock=time.monotonic):
    """Log `message` unless the same `key` was logged less than `every` seconds ago. Returns True if it logged."""
    now = clock()
    last = _last.get(key)
    if last is not None and now - last < every:
        return False
    _last[key] = now
    logger.log(level, message, exc_info=exc_info)
    return True


def forget(key=None):
    """Log `key` (or everything) again at its next failure: call when the thing works again."""
    if key is None:
        _last.clear()
    else:
        _last.pop(key, None)
