"""
Event Priority pane: drag the five event kinds into the order you want the bot to prefer them.

    pane = EventPriorityPane(parent)
    pane.pack(fill="x", padx=8, pady=8)
    pane.watch(lambda: bot_is_running())   # greys out / locks while this returns True

Each row also has an "Ignore" tick-box (tick as many as you like): an ignored kind is never reported as an event, so the
bot never goes for it. The ticks are saved with the order in event_priority.json ("ignore": [...]).

The order is applied to event_data immediately and saved to event_priority.json, which event_data
loads on import, so it works whether the bot runs in a thread of the UI or as a separate process.
"""
import tkinter as tk

import event_data as ed
import theme as T

# The live palette. set_palette updates it in place, so this stays current.
P = T.P
# The game's menu rows: the hovered / grabbed row sits on the selection bar.
COLORS = {}


def _colors():   # rebuilt whenever the display colour changes
    """Fill COLORS from the palette. Runs again whenever the display colour changes."""
    COLORS.update({
        "row":        P["panel_hi"],
        "row_hover":  P["accent"],
        "row_drag":   P["accent_dim"],
        "text":       P["text"],
        "subtext":    P["text_dim"],
        "sel_text":   P["ink"],
        "indicator":  P["accent"],
        "off_panel":  P["off_panel"],
        "off_row":    P["panel"],
        "off_text":   P["off"],
        "off_sub":    P["off"],
    })


T.on_palette(_colors)


class EventPriorityPane(T.Panel):
    """A list of rows dragged into order, each with an Ignore tick-box, locked while a bot runs.

    What is listed comes from the overridable methods at the end, so OperationsPane reuses all of the dragging.
    """
    def __init__(self, master, on_change=None, text="Event Priority", **kw):
        """on_change(order) runs after every reorder, reset or Ignore tick. Other keywords are accepted and ignored."""
        super().__init__(master, text=text, padx=10, pady=8)
        self._panel_bg = P["panel"]
        self.on_change = on_change          # optional callback(order) after every reorder
        self._enabled = True
        self._drag = None                   # index being dragged
        self._target = None                 # insertion index while dragging
        self._watch_fn = None
        self._watch_ms = 300

        body = self.body
        self.hint = tk.Label(body, text="Drag a row to reorder. The top type is joined first. "
                                        "Tick Ignore on any type (as many as you like) to never join it.",
                             wraplength=560, justify="left",
                             font=T.FONT["small"], anchor="w", bg=self._panel_bg, fg=COLORS["subtext"])
        self.hint.pack(anchor="w", pady=(0, 6))     # (no fill: text that doesn't stretch costs nothing to resize)

        self.list = tk.Frame(body, bg=self._panel_bg)
        self.list.pack(fill="x")
        self.indicator = tk.Frame(self.list, height=2, bg=COLORS["indicator"])

        self.footer = tk.Frame(body, bg=self._panel_bg)
        self.footer.pack(fill="x", pady=(8, 0))
        self.status = tk.Label(self.footer, text="", font=T.FONT["small"], anchor="w",
                               bg=self._panel_bg, fg=COLORS["subtext"])
        self.status.pack(side="left")
        self.reset_btn = T.Button(self.footer, "Reset", command=self.reset, small=True, height=24)
        self.reset_btn.pack(side="right")

        self.order = self._load()
        self.rows = []
        self._build_rows()
        self._set_status("Saved")

    # ------------------------------------------------------------------ public
    def set_enabled(self, enabled):
        """Unlock (True) or grey out and lock (False). Call from the Tk thread, or use watch()."""
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        self._cancel_drag()
        self.reset_btn.config(state="normal" if enabled else "disabled")
        if enabled:
            self.order = self._load()   # pick up anything saved while locked
            self._build_rows()
            self._set_status("Saved")
        else:
            self._set_status("Locked while the bot is running")
        self._paint()

    def watch(self, is_running, interval_ms=300):
        """Poll is_running() and lock the pane while it returns True. Safe with threads and subprocesses."""
        self._watch_fn = is_running
        self._watch_ms = interval_ms
        self._poll()

    def reset(self):
        """Go back to the default order, with nothing ignored."""
        if not self._enabled:
            return
        if self._ignored_now():                       # Reset clears the Ignore ticks too
            self._set_ignored(set())
            for r in self.rows:
                r["style"] = None
            self._build_rows()
        self._commit(list(self._default()))

    # ------------------------------------------------------------------ rows
    def _build_rows(self):
        """Make the row widgets afresh, in the current order."""
        for r in self.rows:
            r["frame"].destroy()
        self.rows = []
        for i, kind in enumerate(self.order):
            f = tk.Frame(self.list, bg=COLORS["row"], padx=6, pady=4, cursor="fleur")
            f.pack(fill="x", pady=1)
            rank = tk.Label(f, text=self._rank_text(kind, i), width=2, font=T.FONT["num"], bg=COLORS["row"], fg=P["accent"])
            rank.pack(side="left", anchor="n")
            body = tk.Frame(f, bg=COLORS["row"])
            body.pack(side="left", padx=(4, 0))      # left-aligned text: only the row's own strip stretches
            name = tk.Label(body, text=self._label(kind), font=T.FONT["body_b"], anchor="w",
                            bg=COLORS["row"], fg=COLORS["text"])
            name.pack(anchor="w")
            desc = tk.Label(body, text=self._describe(kind), font=T.FONT["tiny"], anchor="w",
                            justify="left", wraplength=440, bg=COLORS["row"], fg=COLORS["subtext"])
            desc.pack(anchor="w")
            grip = tk.Label(f, text="\u2261", font=T.FONT["glyph"], bg=COLORS["row"], fg=COLORS["subtext"])
            grip.pack(side="right")
            row = {"frame": f, "rank": rank, "body": body, "name": name, "desc": desc, "grip": grip, "extras": []}
            self._row_extras(row, f, kind)          # a subclass may add its own controls (they don't start a drag)
            for w in (f, rank, body, name, desc, grip):
                w.bind("<ButtonPress-1>", lambda e, idx=i: self._press(idx))
                w.bind("<B1-Motion>", self._motion)
                w.bind("<ButtonRelease-1>", self._release)
                w.bind("<Enter>", lambda e, idx=i: self._hover(idx, True))
                w.bind("<Leave>", lambda e, idx=i: self._hover(idx, False))
            self.rows.append(row)
        self._paint()

    def _paint(self, hover=None):
        """Everything: panel, footer and every row (lock / unlock, drag start, rebuild). Hover changes use
        _paint_row on the one or two rows that changed instead: repainting the whole list on every Enter / Leave
        (six widgets a row, each with its own events) is what made hovering lag."""
        on = self._enabled
        panel = self._panel_bg if on else COLORS["off_panel"]
        self.set_locked(not on)
        for w in (self.body, self.list, self.footer):
            w.config(bg=panel)
        self.hint.config(bg=panel, fg=COLORS["subtext"] if on else COLORS["off_sub"])
        self.status.config(bg=panel, fg=COLORS["subtext"] if on else COLORS["off_sub"])
        self.reset_btn.config(bg=panel)
        self._hover_idx = hover
        cur = "fleur" if on else "arrow"
        for r in self.rows:
            r["style"] = None
            for key in ("frame", "body", "rank", "name", "desc", "grip"):
                r[key].config(cursor=cur)
        for i in range(len(self.rows)):
            self._paint_row(i)

    def _row_style(self, i):
        """(background, text, secondary text, rank number) colours for row `i` as it is now."""
        if not self._enabled:
            return COLORS["off_row"], COLORS["off_text"], COLORS["off_sub"], COLORS["off_text"]
        if i == self._drag:
            return COLORS["row_drag"], COLORS["sel_text"], COLORS["sel_text"], COLORS["sel_text"]
        if i == getattr(self, "_hover_idx", None):
            return COLORS["row_hover"], COLORS["sel_text"], COLORS["sel_text"], COLORS["sel_text"]
        return COLORS["row"], COLORS["text"], COLORS["subtext"], P["accent"]

    def _paint_row(self, i):
        """Colour one row, skipping it when nothing changed."""
        r = self.rows[i]
        style = self._row_style(i)
        if r.get("style") == style:
            return
        r["style"] = style
        bg, fg, sub, rank_fg = style
        r["frame"].config(bg=bg)
        r["body"].config(bg=bg)
        r["rank"].config(bg=bg, fg=rank_fg)
        r["name"].config(bg=bg, fg=fg)
        r["desc"].config(bg=bg, fg=sub)
        r["grip"].config(bg=bg, fg=sub)
        for w in r.get("extras", []):
            w.config(bg=bg)
        self._paint_extras(r, bg, fg, sub)

    def _hover(self, idx, inside):
        """Enter / Leave from any widget of a row: once things settle, light the row under the pointer."""
        if not self._enabled or self._drag is not None or getattr(self, "_hover_due", False):
            return
        self._hover_due = True
        self.after_idle(self._update_hover)

    def _update_hover(self):
        """Find the row under the pointer, and repaint it and the one lit before."""
        self._hover_due = False
        if not self.winfo_exists() or not self._enabled or self._drag is not None:
            return
        try:
            w = self.winfo_containing(*self.winfo_pointerxy())
        except (tk.TclError, KeyError):
            w = None
        idx = None
        frames = {str(r["frame"]): i for i, r in enumerate(self.rows)}
        while w is not None and idx is None:
            idx = frames.get(str(w))
            w = getattr(w, "master", None)
        old, self._hover_idx = getattr(self, "_hover_idx", None), idx
        for i in {old, idx} - {None}:
            if i < len(self.rows):
                self._paint_row(i)

    # ------------------------------------------------------------------ drag and drop
    def _press(self, idx):
        """Start dragging row `idx`."""
        if not self._enabled:
            return
        self._drag = idx
        self._target = idx
        self._paint()

    def _motion(self, event):
        """Show the line where the row would land."""
        if not self._enabled or self._drag is None:
            return
        y = event.y_root - self.list.winfo_rooty()
        target = sum(1 for r in self.rows
                     if r["frame"].winfo_y() + r["frame"].winfo_height() / 2 < y)
        self._target = target
        if target in (self._drag, self._drag + 1):      # dropping here would not move it
            self.indicator.place_forget()
            return
        if target < len(self.rows):
            line_y = self.rows[target]["frame"].winfo_y() - 2
        else:
            last = self.rows[-1]["frame"]
            line_y = last.winfo_y() + last.winfo_height() + 1
        self.indicator.place(x=0, y=max(0, line_y), relwidth=1)
        self.indicator.lift()

    def _release(self, _event):
        """Drop the row where the line is."""
        if self._drag is None:
            return
        src, dst = self._drag, self._target
        self._cancel_drag()
        if not self._enabled or dst is None or dst in (src, src + 1):
            return
        order = list(self.order)
        kind = order.pop(src)
        order.insert(dst - 1 if dst > src else dst, kind)
        self._commit(order)

    def _cancel_drag(self):
        """Forget the drag and clear its line and highlight."""
        self._drag = None
        self._target = None
        self.indicator.place_forget()
        self._paint()

    def _commit(self, order):
        """Take a new order: save it, rebuild the rows, tell on_change. Nothing happens when it is the same."""
        if order == self.order:
            return
        self.order = order
        saved = self._save(order)
        self._build_rows()
        self._set_status("Saved" if saved else f"Applied, but {self.FILE_NAME} could not be written")
        if self.on_change:
            self.on_change(list(order))

    # ------------------------------------------------------------------ what this list is made of (overridable)
    # Name of the file _save writes, for messages.
    FILE_NAME = "event_priority.json"

    def _load(self):
        """The saved order, as a list of row keys."""
        return ed.load_priority()

    def _default(self):
        """The order Reset goes back to."""
        return ed.DEFAULT_ORDER

    def _label(self, kind):
        """A row's title."""
        return ed.KIND_LABELS[kind]

    def _describe(self, kind):
        """A row's small print."""
        return ed.KIND_DESCRIPTIONS[kind]

    def _save(self, order):
        """Apply and save an order. False if the file couldn't be written (the order still applies)."""
        return ed.set_order(order, save=True)

    # ----- the Ignore tick-box on each row (a subclass with its own _row_extras, like OperationsPane, has none)
    def _ignored_now(self):
        """The set of keys that are ignored."""
        return ed.get_ignored()

    def _set_ignored(self, kinds):
        """Apply and save the ignored keys. False if the file couldn't be written."""
        return ed.set_ignored(kinds, save=True)

    def _rank_text(self, kind, i):
        """The number in front of a row: its place, or "-" when it is ignored."""
        return "-" if kind in self._ignored_now() else str(i + 1)

    def _row_extras(self, row, frame, kind):
        """Add controls of its own to a row. They must not start a drag."""
        box = tk.Label(frame, text="", font=T.FONT["tiny"], padx=6, cursor="hand2", bg=COLORS["row"])
        box.pack(side="right", padx=(0, 8))
        box.bind("<ButtonPress-1>", lambda e, k=kind: self._toggle_ignore(k))
        row["extras"].append(box)
        row["ignore"] = box
        row["kind"] = kind
        self._paint_ignore(row)

    def _paint_ignore(self, row):
        """Set the tick-box's text for the row."""
        on = row["kind"] in self._ignored_now()
        row["ignore"].config(text=("\u2611 IGNORED" if on else "\u2610 Ignore"))

    def _paint_extras(self, row, bg, fg, sub):
        """Colour what _row_extras added to match the row."""
        if "ignore" not in row:
            return
        on = row["kind"] in self._ignored_now()
        selected = bg == P["accent"]
        if not self._enabled:
            colour = sub
        elif selected:
            colour = COLORS["sel_text"]
        else:
            colour = P["accent"] if on else sub
        row["ignore"].config(fg=colour, cursor="hand2" if self._enabled else "arrow")
        if on and self._enabled and not selected:       # an ignored row reads dimmed
            row["name"].config(fg=sub)
        self._paint_ignore(row)

    def _toggle_ignore(self, kind):
        """Ignore the kind, or stop ignoring it, and save."""
        if not self._enabled:
            return
        ignored = self._ignored_now() ^ {kind}
        saved = self._set_ignored(ignored)
        self._build_rows()
        if len(ignored) == len(self.order):
            note = "Everything is ignored: the bot will not join any event"
        else:
            note = "Saved"
        self._set_status(note if saved else f"Applied, but {self.FILE_NAME} could not be written")
        if self.on_change:
            self.on_change(list(self.order))

    # ------------------------------------------------------------------ helpers
    def _set_status(self, text):
        """Show a short line under the list."""
        self.status.config(text=text)

    def _poll(self):
        """Follow the function given to watch(). One that fails counts as "not running"."""
        if self._watch_fn is None:
            return
        try:
            running = bool(self._watch_fn())
        except Exception:
            running = False
        self.set_enabled(not running)
        self.after(self._watch_ms, self._poll)


if __name__ == "__main__":
    # Standalone demo: the button fakes the bot starting and stopping.
    root = tk.Tk()
    T.init(root)
    root.title("Event priority demo")
    state = {"running": False}
    pane = EventPriorityPane(root, on_change=lambda o: print("new order:", [ed.KIND_LABELS[k] for k in o]))
    pane.pack(fill="x", padx=8, pady=8)
    pane.watch(lambda: state["running"])

    def toggle():
        """Fake the bot starting or stopping."""
        state["running"] = not state["running"]
        btn.config(text="Stop bot" if state["running"] else "Start bot")

    btn = T.Button(root, text="Start bot", command=toggle, bg=P["bg"])
    btn.pack(pady=(0, 8))
    root.mainloop()
