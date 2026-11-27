"""
"It just works." - Todd Howard.

Printed (console + log file + the Control Panel's action line) whenever the bot hits trouble:
  * an error: any ERROR / CRITICAL log record (logger.error, logger.exception, an unhandled exception);
  * a loop over 4 passes: the same log line (digits ignored: "reset #5", "try 3/6") coming round more than 4 times
    in a row from the same place, or a bot loop that reports it has gone round 5 times with no progress (say("loop")).
Use install(logger, console_handler) once from setup_logger(); it also covers the bot processes' uncaught exceptions.
"""
import logging
import re
import sys
import time

QUOTE = '"It just works." - Todd Howard'
LOOP_PASSES = 4          # more than this many identical passes in a row = a loop
MIN_GAP = 2.0            # s: an error storm prints the quote at most this often
_DIGITS = re.compile(r"\d+")

_log = None
_last_said = 0.0


def say(why=""):
    """Print the quote (rate limited). `why` goes to the log file only ('error', 'loop')."""
    global _last_said
    now = time.time()
    if now - _last_said < MIN_GAP:
        return False
    _last_said = now
    try:
        print(QUOTE, flush=True)                      # the console window, exactly the quote
    except Exception:
        pass
    if _log is not None:                              # the log file and the Control Panel; not the console again
        try:
            _log.info(QUOTE + (f"  [{why}]" if why else ""), extra={"todd": True})
        except Exception:
            pass
    return True


class ToddHandler(logging.Handler):
    """Watches every record the bot logs. Never blocks, never raises."""

    def __init__(self):
        super().__init__(level=logging.INFO)
        self.key, self.count, self.said = None, 0, False

    def emit(self, record):
        try:
            if getattr(record, "todd", False):
                return
            if record.levelno >= logging.ERROR:
                say("error")
                return
            key = (record.funcName, record.lineno, _DIGITS.sub("#", record.getMessage())[:160])
            if key == self.key:
                self.count += 1
            else:
                self.key, self.count, self.said = key, 1, False
            if self.count > LOOP_PASSES and not self.said:
                self.said = True                      # once per streak
                say("loop")
        except Exception:
            pass


def install(logger, console_handler=None):
    """Hook the watcher to `logger`; the quote's own log line is kept off the console (it is printed bare)."""
    global _log
    _log = logger
    for h in list(logger.handlers):
        if isinstance(h, ToddHandler):
            logger.removeHandler(h)
    logger.addHandler(ToddHandler())
    if console_handler is not None:
        console_handler.addFilter(lambda r: not getattr(r, "todd", False))
    prev = sys.excepthook

    def hook(etype, value, tb):
        if not issubclass(etype, (KeyboardInterrupt, SystemExit)):
            say("error")
        prev(etype, value, tb)
    sys.excepthook = hook
