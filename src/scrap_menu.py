"""
The workbench scrap menu, read and driven without any run state: the current frame, keys, the hint bar, the selected
row, the list settling after a scrap, and the SCRAP THIS ITEM? box (read it, wait for it to close, Tab) CANCEL,
Space) SCRAP). ScrapBot (scrapbot.py) keeps everything a run remembers and decides what to do; split out of it.
"""
import logging
import re
import time
from difflib import SequenceMatcher

import game
import scrap_db
import scrap_vision as sv

# The bot's own log and input sender.
logger = logging.getLogger("Fo76Bot")
inputs = game.inputs

POPUP_CLOSE_WAIT = 3.0    # seconds to wait for the box to close after Space) SCRAP / Tab) CANCEL
POLL = 0.05               # seconds between screen checks while waiting
MENU_OPEN_WAIT = 6.0      # seconds to wait for the scrap menu after R
LATE_CLOSE_WAIT = 3.0     # a box still up after its wait: look this much longer before calling the table stuck
LIST_SETTLE_WAIT = 1.6    # after a scrap: wait at most this long for the list to show the next item (it redraws late)


def frame():
    """A fresh screenshot of the game window."""
    game.invalidate_frame()
    return sv.to_frame(game.grab_frame())


def key(name, hold=0.08, wait=0.0):
    """Tap a key, then wait `wait` seconds."""
    inputs.press(name, hold)
    if wait:
        time.sleep(wait)


def hint_now(f=None):
    """(the hint bar, parsed; the frame it was read from). Takes a new screenshot unless given one."""
    f = frame() if f is None else f
    return sv.parse_hint(sv.hint_text(f)), f


def menu_open(f=None):
    """True if the scrap menu is on screen (tab bar + its hint bar)."""
    f = frame() if f is None else f
    if sv.selected_tab_box(f) is None:
        return False
    return sv.parse_hint(sv.hint_text(f))["in_menu"]


# What OCR makes of the legendary stars after an item's name.
_STAR_NOISE = {"k", "kk", "kak", "ok", "wk", "ak", "x", "xx", "es", "s"}


def readable(reading):
    """An OCR reading with enough letters to be judged (a half-hidden row reads as a few stray letters)."""
    return len(re.sub(r"[^a-z]", "", scrap_db.norm(reading))) >= 6


def display_name(reading):
    """'bolstering urban scout armor chest piece * * *' -> 'bolstering urban scout armor chest piece'."""
    words = scrap_db.norm(reading).split()
    while words and (words[-1] in _STAR_NOISE or len(words[-1]) <= 1):
        words.pop()
    return " ".join(words) or str(reading).strip()


def same_name(a, b):
    """True if two readings are the same item, allowing for OCR slips."""
    return SequenceMatcher(None, display_name(a), display_name(b)).ratio() >= 0.85


def wait_for_menu(timeout=MENU_OPEN_WAIT):
    """True once the scrap menu is open, False after `timeout` seconds."""
    end = time.time() + timeout
    while time.time() < end:
        time.sleep(0.5)
        if menu_open():
            return True
    return False


def find_selected():
    """(row box, row index, frame) of the selected item, or (None, None, frame). No OCR (it is the cheap part)."""
    for _ in range(3):
        f = frame()
        box = sv.selected_row_box(f)
        if box:
            return box, sv.row_index(box), f
        time.sleep(0.4)
    return None, None, f


def fresh_selection():
    """(frame, row) of the selected row now, for skip_ahead (row None if nothing is selected)."""
    box, row, f = find_selected()
    return f, row


def recheck_selection(name):
    """
    Space gave no SCRAP THIS ITEM? box. Before calling the table bugged (which costs a full Esc + R + tab + sort
    reopen), look at what is selected NOW, in a fresh picture:
      'locked'  the selected row is locked (padlock / L) UNLOCK): a locked item never opens a box. Space was
                pressed on a stale picture. Just skip it.
      'changed' the selected row is a different item than the one Space was meant for: the list had moved on.
                Look at it afresh.
      'bugged'  the same unlocked item is still selected and nothing happens: the table is stuck.
    """
    time.sleep(0.3)
    box, row, f = find_selected()
    hint = sv.parse_hint(sv.hint_text(f))
    if hint["locked"] or (box is not None and sv.selected_row_locked(f, box)):
        return "locked"
    if box is not None:
        reading = sv.row_text(f, box)
        if readable(reading) and name and not same_name(reading, name):
            return "changed"
    return "bugged"


def settle_list(before=None, timeout=LIST_SETTLE_WAIT):
    """
    After a scrap the list redraws a moment AFTER the box closes: for a short while the scrapped item is still
    drawn (and the hint bar still shows ITS lock state) although the highlight is already on the next one. Reading
    the row then makes the bot press Space on whatever really is there (often a locked item, which gives no box).
    So wait until the list has changed from `before` (the picture taken before Space) and then stopped moving.
    Returns False if it never settled (the caller carries on: the checks after Space cover it).
    """
    end = time.time() + timeout
    changed = before is None
    prev = None
    while time.time() < end:
        time.sleep(POLL)
        sig = sv.list_signature(frame())
        if not changed:
            if sv.list_changed(before, sig):
                changed = True
                prev = sig
            continue
        if prev is not None and not sv.list_changed(prev, sig):
            return True
        prev = sig
    return False


def read_popup():
    """The box on screen now (see sv.scrap_popup), re-reading the item name up to twice if it came out empty."""
    pop = sv.scrap_popup(frame())
    for _ in range(2):
        if pop is None or not pop["is_scrap"] or readable(pop["name"]):
            return pop
        time.sleep(0.2)
        pop = sv.scrap_popup(frame()) or pop
    return pop


def popup_gone(timeout):
    """True once no box is on screen, False after `timeout` seconds."""
    end = time.time() + timeout
    while time.time() < end:
        time.sleep(POLL)
        if sv.popup_box(frame()) is None:
            return True
    return False


def closed_late(name=None):
    """
    The box didn't close in time. A slow table often closes it a moment later, or the next item's box is
    already up in its place: neither is a stuck table. True unless the SAME box is still there after a while.
    """
    end = time.time() + LATE_CLOSE_WAIT
    while time.time() < end:
        time.sleep(POLL)
        if sv.popup_box(frame()) is None:
            logger.info("The box closed late (slow table): not stuck, carrying on.")
            return True
    if name is not None:
        pop = read_popup()
        if pop and pop["is_scrap"] and readable(pop["name"]) and not same_name(pop["name"], name):
            logger.info(f"A box for another item ('{display_name(pop['name'])}') is up now: not stuck.")
            return True
    return False


def cancel_popup():
    """Tab) CANCEL. A second Tab only while the box is still up (a Tab without the box EXITS the menu)."""
    pop = read_popup()
    name = pop["name"] if pop else None
    for _ in range(2):
        key("TAB")
        if popup_gone(POPUP_CLOSE_WAIT):
            return True
        if closed_late(name):
            return True
    return False


def confirm_popup(name):
    """Space) SCRAP. One more Space only if the SAME item's box is still up."""
    key("SPACE")
    if popup_gone(POPUP_CLOSE_WAIT):
        return True
    if closed_late(name):
        return True
    again = read_popup()
    if again and again["is_scrap"] and same_name(again["name"], name):
        logger.info(f"Box for '{name}' still up after Space: Space once more.")
        key("SPACE")
        return popup_gone(POPUP_CLOSE_WAIT) or closed_late(name)
    return again is None
