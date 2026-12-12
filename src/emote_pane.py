"""Emotes on the Friends tab: which emote the bot says when, picked from the emotes it learned off YOUR wheel.

    sec = EmotesSection(parent, settings=load_config().get("emotes"), on_change=save_fn, on_scan=scan_fn)
    sec.watch(lambda: bot_is_running())     # choices lock while the bot runs (it reads them when it starts)
    sec.get_settings()                      # {"completed", "rules", "party_favor", "greet"} for testmain.main()

    pick_emotes(parent, chosen, title, on_done)   # the thumbnail picker (also used per friend in friends_pane.py)

The learned wheel is emote_wheel.json + emote_wheel/<id>.png, written by the bot in the state folder. Until it exists
the section says so and offers Scan.
"""
import os
import paths
import time
import tkinter as tk

import emote_wheel as ew
import log_once
import theme as T

# The live palette. set_palette updates it in place, so this stays current.
P = T.P
THUMB = 34          # px in the rows
PICK = 56           # px in the picker
# The settings on a first run. Each value is a list of emote ids; "rules" pairs them with part of an event's name.
DEFAULTS = {"completed": [], "rules": [{"when": "mischief night", "emotes": ["werewolf"]}],
            "party_favor": ["love"], "greet": ["love", "robot"]}
# (path, modified time, size) -> PhotoImage. Kept so Tk doesn't drop pictures still on screen.
_photos = {}


def wheel_base():
    """The folder the learned wheel is in."""
    return paths.state_dir()


def load_map():
    """The wheel as last learned (empty when it hasn't been)."""
    return ew.WheelMap.load(wheel_base())


def _thumb_path(m, eid):
    """An emote's learned picture, else the shipped one of that name, else None."""
    p = m.thumb(eid)
    if os.path.isfile(p):
        return p
    here = os.path.dirname(os.path.abspath(__file__))
    for base in (os.path.join(here, "icons", "emotes"), os.path.join(wheel_base(), "icons", "emotes")):
        q = os.path.join(base, f"{eid}.png")
        if os.path.isfile(q):
            return q
    return None


def photo(master, m, eid, size):
    """An emote's picture as a size x size PhotoImage, or None."""
    path = _thumb_path(m, eid)
    if not path:
        return None
    try:
        key = (path, os.path.getmtime(path), size)
        if key not in _photos:
            from PIL import Image, ImageTk
            with Image.open(path) as im:
                im = im.convert("RGB").resize((size, size), Image.LANCZOS)
            _photos[key] = ImageTk.PhotoImage(im, master=master)
        return _photos[key]
    except Exception:
        return None


def strip(parent, m, ids, size=THUMB, empty="", bg=None):
    """A row of small emote pictures (or the `empty` text)."""
    bg = bg or parent.cget("bg")
    f = tk.Frame(parent, bg=bg)
    shown = 0
    for eid in ids:
        ph = photo(f, m, eid, size)
        if ph is None:
            tk.Label(f, text=m.name(eid), font=T.FONT["small"], bg=bg, fg=P["text_dim"]).pack(side="left", padx=2)
        else:
            lbl = tk.Label(f, image=ph, bg=bg, bd=0)
            lbl.image = ph
            lbl.pack(side="left", padx=1)
        shown += 1
    if not shown and empty:
        T.note(f, empty).pack(side="left")
    return f


def pick_emotes(parent, chosen, title, on_done, single=False):
    """A window with every learned emote; click to pick (order kept). on_done(list of ids) on OK."""
    m = load_map()
    top = tk.Toplevel(parent)
    top.title(title)
    top.configure(bg=P["bg"])
    top.transient(parent.winfo_toplevel())
    sel = [e for e in chosen if e in m.emotes]
    T.label(top, title, role="body_b", bg=P["bg"]).pack(anchor="w", padx=12, pady=(10, 2))
    if not m.known():
        T.note(top, "The bot hasn't learned your emote wheel yet. Press Scan emote wheel (Friends tab), or let the "
                    "bot learn it by itself when it has nothing to do.", wraplength=420, bg=P["bg"]).pack(
            anchor="w", padx=12, pady=8)
        T.Button(top, "Close", command=top.destroy, small=True, height=26, bg=P["bg"]).pack(pady=(0, 10))
        return top
    T.note(top, ("Click the emote to use." if single else
                 "Click emotes to pick them (click again to drop one). Several = one of them at random, except "
                 "for greetings, which play in the order picked."), wraplength=520, bg=P["bg"]).pack(
        anchor="w", padx=12, pady=(0, 6))
    grid = tk.Frame(top, bg=P["bg"])
    grid.pack(padx=12, pady=4)
    cells = {}

    def paint():
        """Outline the picked emotes and number them in order."""
        for eid, (cell, num) in cells.items():
            on = eid in sel
            cell.config(highlightbackground=P["accent"] if on else P["box"], highlightthickness=3 if on else 1)
            num.config(text=str(sel.index(eid) + 1) if on and not single else "")

    def toggle(eid):
        """Pick an emote or drop it; with single=True picking replaces the last one."""
        if single:
            sel[:] = [eid]
        elif eid in sel:
            sel.remove(eid)
        else:
            sel.append(eid)
        paint()

    groups = {}
    for eid, e in m.emotes.items():
        groups.setdefault((e.get("slot") if e.get("slot") is not None else 99, e.get("label") or ""), []).append(eid)
    col = 0
    row = 0
    for (slot, label), ids in sorted(groups.items(), key=lambda kv: kv[0][0]):
        for eid in sorted(ids, key=lambda i: (m.emotes[i].get("sub") is not None, m.emotes[i].get("sub") or 0)):
            cell = tk.Frame(grid, bg=P["panel"], highlightthickness=1, highlightbackground=P["box"], cursor="hand2")
            cell.grid(row=row, column=col, padx=3, pady=3)
            ph = photo(cell, m, eid, PICK)
            pic = tk.Label(cell, image=ph, bg=P["panel"], bd=0) if ph else tk.Label(
                cell, text="?", width=6, height=3, bg=P["panel"], fg=P["text"])
            pic.image = ph
            pic.pack()
            name = m.name(eid)
            cap = tk.Label(cell, text=(name[:11] + "…") if len(name) > 12 else name, font=T.FONT["small"],
                           bg=P["panel"], fg=P["text_dim"])
            cap.pack()
            num = tk.Label(cell, text="", font=T.FONT["button_s"], bg=P["panel"], fg=P["accent"])
            num.place(x=2, y=0)
            for wdg in (cell, pic, cap, num):
                wdg.bind("<Button-1>", lambda e, i=eid: toggle(i))
            cells[eid] = (cell, num)
            col += 1
            if col >= 8:
                col, row = 0, row + 1
    paint()
    btns = tk.Frame(top, bg=P["bg"])
    btns.pack(fill="x", padx=12, pady=10)

    def ok():
        """Close and hand over the picks."""
        top.destroy()
        on_done(list(sel))
    T.Button(btns, "OK", command=ok, kind="primary", small=True, height=26, bg=P["bg"]).pack(side="right")
    T.Button(btns, "Cancel", command=top.destroy, small=True, height=26, bg=P["bg"]).pack(side="right", padx=6)
    T.Button(btns, "None", command=lambda: (sel.clear(), paint()), kind="ghost", small=True, height=26,
             bg=P["bg"]).pack(side="left")
    return top


class EmotesSection(T.Panel):
    """The Emotes box. Its settings (`self.s`) have the shape of DEFAULTS."""
    def __init__(self, master, settings=None, on_change=None, on_scan=None):
        """Missing or damaged `settings` keys use DEFAULTS. on_change(settings) runs after every change; on_scan() starts a scan and
        returns a line to show.
        """
        super().__init__(master, text="Emotes", padx=10, pady=8)
        self.on_change, self.on_scan = on_change, on_scan
        s = {k: (list(v) if k != "rules" else [dict(x) for x in v]) for k, v in DEFAULTS.items()}
        for k, v in (settings or {}).items():
            if k in s and isinstance(v, list):
                s[k] = v
        self.s = s
        self._locked = False
        self._scan_blocked = False     # the bot is paused: a scan can't run (it sends no keys while paused)
        self.scan_btn = None
        self._mtime = None
        self.body_rows = tk.Frame(self.body, bg=P["panel"])
        self.body_rows.pack(fill="x")
        self._build()
        self.after(2000, self._poll)

    # -------------------------------------------------------------- public
    def get_settings(self):
        """A copy of the settings, safe to hand to another process."""
        return {k: (list(v) if k != "rules" else [dict(x) for x in v]) for k, v in self.s.items()}

    def watch(self, is_running, interval_ms=400, scan_blocked=None):
        """is_running: settings locked. scan_blocked: Scan emote wheel greyed out (the bot is paused: a scan sends
        keys, and nothing is sent while paused)."""
        def tick():
            """Redraw when either lock changed, then look again."""
            if not self.winfo_exists():
                return
            locked = bool(is_running())
            blocked = bool(scan_blocked()) if scan_blocked else False
            if locked != self._locked or blocked != self._scan_blocked:
                self._locked = locked
                self._scan_blocked = blocked
                self.set_locked(locked)
                self._build()
            self.after(interval_ms, tick)
        tick()

    def say(self, text):
        """Show a line under the rows."""
        try:
            self.status.config(text=text)
        except tk.TclError:
            pass

    # -------------------------------------------------------------- drawing
    def _build(self):
        """Redraw everything for the settings, the learned wheel and the locks."""
        for w in self.body_rows.winfo_children():
            w.destroy()
        m = load_map()
        try:
            self._mtime = os.path.getmtime(m.path(ew.MAP_FILE))
        except OSError:
            self._mtime = None
        top = tk.Frame(self.body_rows, bg=P["panel"])
        top.pack(fill="x")
        if m.known():
            when = time.strftime("%m/%d %H:%M", time.localtime(m.scanned)) if m.scanned else "?"
            text = f"Your wheel: {m.summary()}, learned {when}." + (
                " It changed since: it will be learned again." if m.stale else "")
        else:
            text = ("Your emote wheel isn't learned yet. The bot learns it by itself when there's no event to "
                    "join, or press Scan.")
        T.note(top, text, wraplength=360).pack(side="left", fill="x", expand=True)
        self.scan_btn = T.Button(top, "Scan emote wheel", command=self._scan, small=True, height=26)
        self.scan_btn.pack(side="right")
        if self._scan_blocked:
            self.scan_btn.config(state="disabled")

        self._row("Event completed", "completed", m, "the old salute (scroll down 1)")
        self._row("Your Party Favor", "party_favor", m, "the old heart (scroll up 1)")
        self._row("Friend joins (default)", "greet", m, "heart, then robot (old keys)", ordered=True)
        T.label(self.body_rows, "Special events (the event's name contains):", role="small",
                fg=P["text_dim"], anchor="w").pack(fill="x", pady=(8, 2))
        for i, rule in enumerate(self.s["rules"]):
            self._rule_row(i, rule, m)
        add = tk.Frame(self.body_rows, bg=P["panel"])
        add.pack(fill="x", pady=(2, 0))
        self.new_rule = tk.StringVar()
        e = T.Entry(add, textvariable=self.new_rule, width=24)
        e.pack(side="left", ipady=2)
        e.bind("<Return>", lambda ev: self._add_rule())
        b = T.Button(add, "Add event", command=self._add_rule, small=True, height=24)
        b.pack(side="left", padx=(6, 0))
        if self._locked:
            e.config(state="disabled")
            b.config(state="disabled")
        note = ("Scan emote wheel is off while the bot is paused: Resume first." if self._scan_blocked else
                "Locked while the bot runs (Scan still works)." if self._locked else "")
        self.status = T.note(self.body_rows, note, wraplength=520)
        self.status.pack(fill="x", pady=(6, 0))

    def _row(self, label, key, m, empty, ordered=False):
        """One setting's row: its name, the emotes picked (or the `empty` text) and Choose."""
        r = tk.Frame(self.body_rows, bg=P["panel"])
        r.pack(fill="x", pady=2)
        T.label(r, label, fg=P["text_dim"], width=20, anchor="w").pack(side="left")
        strip(r, m, self.s[key], empty=empty).pack(side="left", fill="x", expand=True)
        b = T.Button(r, "Choose", small=True, height=24,
                     command=lambda: pick_emotes(self, self.s[key], f"{label}: which emote?",
                                                 lambda ids: self._set(key, ids)))
        b.pack(side="right")
        if self._locked:
            b.config(state="disabled")

    def _rule_row(self, i, rule, m):
        """The row of special event number `i`."""
        r = tk.Frame(self.body_rows, bg=P["panel"])
        r.pack(fill="x", pady=1)
        T.label(r, f"“{rule['when']}”", width=20, anchor="w").pack(side="left")
        strip(r, m, rule.get("emotes", []), empty="(nothing special)").pack(side="left", fill="x", expand=True)
        rm = T.Button(r, "✕", small=True, height=24, kind="ghost", command=lambda: self._drop_rule(i))
        rm.pack(side="right")
        b = T.Button(r, "Choose", small=True, height=24,
                     command=lambda: pick_emotes(self, rule.get("emotes", []), f"{rule['when']}: which emote?",
                                                 lambda ids: self._set_rule(i, ids)))
        b.pack(side="right", padx=(0, 4))
        if self._locked:
            b.config(state="disabled")
            rm.config(state="disabled")

    # -------------------------------------------------------------- changes
    def _changed(self, msg):
        """Redraw, show `msg` and save."""
        self._build()
        self.say(msg)
        if self.on_change:
            self.on_change(self.get_settings())

    def _set(self, key, ids):
        """Emotes were picked for a setting."""
        self.s[key] = ids
        self._changed("Saved. Used from the next Start.")

    def _set_rule(self, i, ids):
        """Emotes were picked for special event `i`."""
        self.s["rules"][i]["emotes"] = ids
        self._changed("Saved. Used from the next Start.")

    def _drop_rule(self, i):
        """Remove special event `i`."""
        gone = self.s["rules"].pop(i)
        self._changed(f"Removed “{gone['when']}”.")

    def _add_rule(self):
        """Add the event name typed, without emotes yet."""
        text = " ".join(self.new_rule.get().split()).lower()
        if len(text) < 3:
            self.say("Type part of the event's name first (e.g. mischief night).")
            return
        self.s["rules"].append({"when": text, "emotes": []})
        self._changed(f"Added “{text}”: press Choose on its row to pick its emote.")

    def _scan(self):
        """The Scan button: start a scan and show what on_scan says."""
        if self._scan_blocked:
            self.say("Scan emote wheel is off while the bot is paused: Resume first.")
            return
        if self.on_scan:
            msg = self.on_scan()
            if msg:
                self.say(msg)

    def _poll(self):
        """The bot writes emote_wheel.json while this window is open: redraw when it changes."""
        try:
            m = ew.WheelMap(wheel_base())
            mt = os.path.getmtime(m.path(ew.MAP_FILE)) if os.path.isfile(m.path(ew.MAP_FILE)) else None
            if mt != self._mtime:
                self._build()
        except Exception:
            log_once.note(T.log, "emote-pane-poll", "Emotes pane refresh failed", exc_info=True)
        try:
            self.after(2000, self._poll)
        except tk.TclError:
            pass
