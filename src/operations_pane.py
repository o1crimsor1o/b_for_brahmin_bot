"""
Operations Priority pane: drag Events / Follow Rabbit / Join-Create Teams / Housekeeping / Scrapping into the order the
bot should work in, and tick "Lock in" on any of them to have it completed without distraction before the bot goes back
to the list. Same look and behaviour as the Event Priority pane above it (it is the same code), saved by operations.py.
"""
import tkinter as tk

import operations as ops
import theme as T
from priority_pane import COLORS, EventPriorityPane

# The live palette. set_palette updates it in place, so this stays current.
P = T.P


class OperationsPane(EventPriorityPane):
    """EventPriorityPane's dragging for the bot's operations, with a Lock in toggle instead of the Ignore box.

    self.locks is the locked-in operation as a set of none or one.
    """
    # The state file EventPriorityPane reads and writes for this list.
    FILE_NAME = "operations_priority.json"

    def __init__(self, master, on_change=None, text="Operations Priority", **kw):
        """on_change(order) runs after a reorder, a reset or a lock change."""
        self.locks = set(ops.load()[1])
        super().__init__(master, on_change=on_change, text=text, **kw)
        self.hint.config(text="Drag a row to reorder. The bot drops to the top operation that has work. "
                              "Lock in = finish it first, then back to the list.", wraplength=560, justify="left")

    # ----- what the list is made of
    def _load(self):
        """The saved order; also refreshes `locks`."""
        order, locks = ops.load()
        self.locks = set(locks)
        return order

    def _default(self):
        """The order Reset goes back to."""
        return ops.DEFAULT_ORDER

    def _label(self, op):
        """An operation's title."""
        return ops.LABELS[op]

    def _describe(self, op):
        """An operation's small print."""
        return ops.DESCRIPTIONS[op]

    def _save(self, order):
        """Save the order with the current lock. False if the file couldn't be written."""
        return ops.save(order, self.locks)

    # ----- this pane has no Ignore ticks (those belong to the Event Priority pane that shares the base class)
    def _ignored_now(self):
        """Always empty: operations can't be ignored."""
        return set()

    # ----- the Lock in toggle on each row
    def _row_extras(self, row, frame, op):
        """Add the Lock in toggle to a row."""
        lock = tk.Label(frame, text="", font=T.FONT["tiny"], padx=6, cursor="hand2", bg=COLORS["row"])
        lock.pack(side="right", padx=(0, 8))
        lock.bind("<ButtonPress-1>", lambda e, o=op: self._toggle_lock(o))
        row["extras"].append(lock)
        row["lock"] = lock
        row["op"] = op
        self._paint_lock(row)

    def _paint_lock(self, row):
        """Set the toggle's text for the row."""
        on = row["op"] in self.locks
        row["lock"].config(text=("\u25c9 LOCK IN" if on else "\u25cb Lock in"))     # a round 'radio' mark: one at a time

    def _paint_extras(self, row, bg, fg, sub):
        """Colour the toggle to match the row."""
        on = row["op"] in self.locks
        row["lock"].config(fg=(sub if not self._enabled else (P["accent"] if on and bg != P["accent"] else
                                                               (COLORS["sel_text"] if bg == P["accent"] else sub))),
                           cursor="hand2" if self._enabled else "arrow")
        self._paint_lock(row)

    def _toggle_lock(self, op):
        """Lock the operation in, or unlock it, and save."""
        if not self._enabled:
            return
        self.locks = set() if op in self.locks else {op}      # one at a time: locking another moves the lock
        saved = ops.save(self.order, self.locks)
        for r in self.rows:
            r["style"] = None
        self._paint()
        self._set_status("Saved" if saved else f"Applied, but {self.FILE_NAME} could not be written")
        if self.on_change:
            self.on_change(list(self.order))

    def _commit(self, order):
        super()._commit(order)

    def reset(self):
        """Go back to the default order with nothing locked in."""
        if not self._enabled:
            return
        self.locks.clear()
        self.order = list(ops.DEFAULT_ORDER)
        saved = ops.save(self.order, self.locks)
        self._build_rows()
        self._set_status("Saved" if saved else f"Applied, but {self.FILE_NAME} could not be written")
        if self.on_change:
            self.on_change(list(self.order))
