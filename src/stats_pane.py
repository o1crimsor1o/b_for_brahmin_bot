"""
Session Stats box: events joined / completed / failed this run, per event type, refreshed every 2 seconds from
event_stats.json (written by the bot). Under the table:

  * the S.C.O.R.E. level (read off the map: "RANK 188/100", "S.C.O.R.E. 2631/3500") and how many levels this
    session has made so far,
  * the earlier sessions (event_stats.json "history", newest first): one totals row each, fading the older they
    are. How many are shown is picked in the box's own drop-down (up to 20), saved in config.json "stats_history".

    pane = StatsPane(parent, is_running=lambda: bot_is_running(), history=5, on_history=lambda n: save(n))
"""
import os
import time
import tkinter as tk

import event_data as ed
import event_stats
import theme as T

# The live palette. set_palette updates it in place, so this stays current.
P = T.P
# The table's columns. No result = joined, but no completed / failed banner was seen.
COLS = ("Joined", "Completed", "Failed", "No result")
# Secondary text colour, and each column's colour; kept current by _colors.
SUB, COL_COLORS = None, {}


def _colors():   # rebuilt whenever the display colour changes
    """Refresh SUB and COL_COLORS. Runs again whenever the display colour changes."""
    global SUB
    SUB = P["text_dim"]
    COL_COLORS.update({"Joined": P["text"], "Completed": P["green"], "Failed": P["red"], "No result": SUB})


T.on_palette(_colors)
# Event kind -> its name in the narrow table.
SHORT_LABELS = {0: "Seasonal", 1: "Head Hunt", 2: "Mutated", 3: "Nuke", 4: "Other public", 5: "Infestation"}
N_KINDS = len(SHORT_LABELS)       # the table has one row per kind, then the Total row
# Milliseconds between looks at the stats file.
REFRESH_MS = 2000
# How many earlier sessions can be shown.
HISTORY_CHOICES = ("Off", "1", "3", "5", "10", "15", "20")
DEFAULT_HISTORY = 5
FADE_NEWEST, FADE_OLDEST = 0.62, 0.16   # how much of a row's colour shows (the rest is the panel behind it)
HIST_VIEW_H = 128   # px of earlier-session rows shown before the list scrolls


def fade_for(i, shown):
    """Row i of `shown` earlier sessions (0 = the newest): its colour strength, fading linearly with age."""
    if shown <= 1:
        return FADE_NEWEST
    return round(FADE_NEWEST - (FADE_NEWEST - FADE_OLDEST) * i / (shown - 1), 3)


def levels_text(gained):
    """'+2.4 levels' / '+1 level' / '' for a session's S.C.O.R.E. progress."""
    if gained is None:
        return ""
    if abs(gained - round(gained)) < 0.05:
        n = int(round(gained))
        return f"+{n} level" + ("" if n == 1 else "s")
    return f"+{gained:.1f} levels"


def score_line(score):
    """The S.C.O.R.E. line under this session's table."""
    if not isinstance(score, dict) or score.get("rank") is None:
        return "S.C.O.R.E. level: not read yet (it is read off the map's Challenges panel)."
    pts = f"  ({score['points']}/{score['needed']})" if score.get("points") is not None and score.get("needed") else ""
    gained = event_stats.levels_gained(score)
    made = levels_text(gained) or "+0 levels"
    return f"S.C.O.R.E. level {score['rank']}{pts}  •  {made} this session"


def span_text(sess):
    """When a session ran and for how long: "14:05 (1h20)", with the date in front when it wasn't today."""
    started = sess.get("started") or 0
    ended = sess.get("updated") or started
    mins = int(max(0, ended - started) // 60)
    dur = f"{mins // 60}h{mins % 60:02d}" if mins >= 60 else f"{mins}m"
    lt = time.localtime(started)
    day = time.strftime("%b %d ", lt) if lt[:3] != time.localtime()[:3] else ""
    return f"{day}{time.strftime('%H:%M', lt)} ({dur})"


def parse_history_choice(v):
    """A dropdown choice ("Off", "5") or saved number as a count from 0 to HISTORY_MAX; nonsense gives the default."""
    try:
        return 0 if str(v) == "Off" else max(0, min(event_stats.HISTORY_MAX, int(v)))
    except (TypeError, ValueError):
        return DEFAULT_HISTORY


class StatsPane(T.Panel):
    """The Session Stats box. It only reads event_stats.json, and keeps refreshing until it is destroyed."""
    def __init__(self, master, is_running=None, text="Session Stats", history=DEFAULT_HISTORY, on_history=None, **kw):
        """`history` is how many earlier sessions to show; on_history(choice) runs when the player changes it."""
        super().__init__(master, text=text, padx=10, pady=8)
        self.is_running = is_running or (lambda: False)
        self.on_history = on_history
        self.history_len = parse_history_choice(history)
        self._mtime = None
        self._data = None
        bg = P["panel"]

        g = self.grid_frame = tk.Frame(self.body, bg=bg)
        g.pack(fill="x")
        tk.Label(g, text="Event", font=T.FONT["small"], anchor="w", bg=bg, fg=SUB).grid(row=0, column=0, sticky="w")
        for c, name in enumerate(COLS, start=1):
            tk.Label(g, text=name, font=T.FONT["small"], anchor="e", bg=bg, fg=SUB).grid(
                row=0, column=c, sticky="e", padx=(10, 0))
        tk.Frame(g, bg=P["line"], height=1).grid(row=1, column=0, columnspan=len(COLS) + 1, sticky="ew", pady=(2, 3))
        g.columnconfigure(0, weight=1)
        self.cells = {}   # (row index, column name) -> Label; rows 0..N_KINDS-1 = kinds in priority order, N_KINDS = total
        grid_row = {r: r + 2 for r in range(N_KINDS)}
        grid_row[N_KINDS] = N_KINDS + 3                  # the Total row, under an accent rule
        tk.Frame(g, bg=P["accent_dim"], height=1).grid(row=N_KINDS + 2, column=0, columnspan=len(COLS) + 1, sticky="ew",
                                                     pady=(4, 3))
        for r in range(N_KINDS + 1):
            total = r == N_KINDS
            name = tk.Label(g, text="", font=T.FONT["body_b" if total else "body"], anchor="w", bg=bg,
                            fg=P["text"])
            name.grid(row=grid_row[r], column=0, sticky="w")
            self.cells[(r, "name")] = name
            for c, col in enumerate(COLS, start=1):
                lbl = tk.Label(g, text="0", font=T.FONT["num" if total else "body"], anchor="e", bg=bg,
                               fg=COL_COLORS[col])
                lbl.grid(row=grid_row[r], column=c, sticky="e", padx=(10, 0))
                self.cells[(r, col)] = lbl

        # this session's S.C.O.R.E. level, right under its Total
        self.score = tk.Label(g, text="", font=T.FONT["small"], anchor="w", bg=bg, fg=P["accent"])
        self.score.grid(row=N_KINDS + 4, column=0, columnspan=len(COLS) + 1, sticky="w", pady=(4, 0))

        # earlier sessions: a header with the drop-down, then up to HISTORY_MAX fading rows
        head = tk.Frame(g, bg=bg)
        head.grid(row=N_KINDS + 5, column=0, columnspan=len(COLS) + 1, sticky="ew", pady=(8, 2))
        tk.Label(head, text="Earlier sessions", font=T.FONT["small"], anchor="w", bg=bg, fg=SUB).pack(side="left")
        self.hist_var = tk.StringVar(value="Off" if self.history_len == 0 else str(self.history_len))
        T.Dropdown(head, self.hist_var, HISTORY_CHOICES, command=self._history_changed, width=4).pack(side="right")
        tk.Label(head, text="Show:", font=T.FONT["small"], bg=bg, fg=SUB).pack(side="right", padx=(0, 4))
        # The earlier sessions scroll (more than a few, and they don't push the lines below off the bottom).
        holder = tk.Frame(self.body, bg=bg, highlightthickness=0)
        holder.pack(fill="x")
        self.hist_canvas = tk.Canvas(holder, bg=bg, highlightthickness=0, bd=0, height=HIST_VIEW_H)
        self.hist_sb = T.Scrollbar(holder, orient="vertical", command=self.hist_canvas.yview)
        self.hist_canvas.configure(yscrollcommand=self._hist_scrolled)
        self.hist_canvas.pack(side="left", fill="x", expand=True)
        inner = tk.Frame(self.hist_canvas, bg=bg)
        self._hist_win = self.hist_canvas.create_window(0, 0, window=inner, anchor="nw")
        self.hist_canvas.bind("<Configure>", lambda e: self.hist_canvas.itemconfigure(self._hist_win, width=e.width))
        inner.columnconfigure(0, weight=1)
        self.hist_rows = []
        for i in range(event_stats.HISTORY_MAX):
            row = {"name": tk.Label(inner, text="", font=T.FONT["small"], anchor="w", bg=bg, fg=SUB)}
            row["name"].grid(row=i, column=0, sticky="w")
            for c, col in enumerate(COLS, start=1):
                row[col] = tk.Label(inner, text="", font=T.FONT["small"], anchor="e", bg=bg, fg=SUB)
                row[col].grid(row=i, column=c, sticky="e", padx=(10, 0))
            self.hist_rows.append(row)
        self.hist_inner = inner
        for w in (self.hist_canvas, inner):
            w.bind("<MouseWheel>", self._hist_wheel)
            w.bind("<Button-4>", self._hist_wheel)
            w.bind("<Button-5>", self._hist_wheel)
        self.hist_note = tk.Label(self.body, text="", font=T.FONT["small"], anchor="w", bg=bg, fg=SUB)
        self.hist_note.pack(fill="x")

        self.since = tk.Label(self.body, text="", font=T.FONT["small"], anchor="w", bg=bg, fg=SUB)
        self.since.pack(fill="x", pady=(8, 0))
        self.last = tk.Label(self.body, text="", font=T.FONT["small"], anchor="w", bg=bg, fg=SUB, justify="left",
                             wraplength=300)
        self.last.pack(fill="x")
        self._shown_sig = None
        self._refresh()

    # ------------------------------------------------------------------ data
    def _load(self):
        """Read the stats file if it changed since the last look."""
        path = event_stats.stats_path()
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            self._mtime, self._data = None, None
            return
        if mtime != self._mtime:
            data = event_stats.load()
            if data is not None:   # a half-written read keeps the previous numbers
                self._mtime, self._data = mtime, data

    def _history_changed(self, v):
        """The dropdown changed: save it and redraw the earlier sessions."""
        self.history_len = parse_history_choice(v)
        self._shown_sig = None
        if self.on_history:
            try:
                self.on_history(v)
            except Exception:
                T.log.exception("Saving the history length change failed")
        self._show_history(event_stats.all_history(self._data))

    def _refresh(self):
        """Redraw everything from the file, then come back in REFRESH_MS."""
        if not self.winfo_exists():
            return
        self._load()
        data = self._data
        kinds = data["kinds"] if data else {}
        totals = dict.fromkeys(COLS, 0)
        for r, kind in enumerate(ed.get_order()):   # same order as the Event Priority box
            k = kinds.get(str(kind), {})
            joined, done, failed = k.get("joined", 0), k.get("completed", 0), k.get("failed", 0)
            vals = {"Joined": joined, "Completed": done, "Failed": failed,
                    "No result": max(0, joined - done - failed)}
            self.cells[(r, "name")].config(text=SHORT_LABELS.get(kind, ed.KIND_LABELS.get(kind, "?")))
            for col in COLS:
                self.cells[(r, col)].config(text=str(vals[col]))
                totals[col] += vals[col]
        self.cells[(N_KINDS, "name")].config(text="Total")
        for col in COLS:
            self.cells[(N_KINDS, col)].config(text=str(totals[col]))
        self.score.config(text=score_line((data or {}).get("score")))
        self._show_history(event_stats.all_history(data))

        running = bool(self.is_running())
        if not data:
            self.since.config(text="No session yet: stats start when you press Start Bot.")
            self.last.config(text="")
        else:
            started = data.get("started", time.time())
            end = time.time() if running else data.get("updated", started)
            mins = int(max(0, end - started) // 60)
            dur = f"{mins // 60}h {mins % 60:02d}m" if mins >= 60 else f"{mins}m"
            state = "running" if running else "bot stopped"
            self.since.config(text=f"Session since {time.strftime('%H:%M', time.localtime(started))} "
                                   f"({dur}, {state})")
            self.last.config(text=f"Last: {data['last']}" if data.get("last") else "Last: nothing yet")
        self.after(REFRESH_MS, self._refresh)

    def _show_history(self, hist):
        """One faded totals row per earlier session, newest (strongest) first; rows past the choice are hidden."""
        shown = hist[:self.history_len]
        sig = (self.history_len, tuple((h.get("started"), h.get("updated")) for h in shown), T.current.get("preset"),
               T.current.get("accent"))
        if sig == self._shown_sig:
            return
        self._shown_sig = sig
        for i, row in enumerate(self.hist_rows):
            widgets = [row["name"]] + [row[c] for c in COLS]
            if i >= len(shown):
                for wdg in widgets:
                    wdg.grid_remove()
                continue
            sess = shown[i]
            t = event_stats.totals(sess.get("kinds"))
            vals = {"Joined": t["joined"], "Completed": t["completed"], "Failed": t["failed"],
                    "No result": max(0, t["joined"] - t["completed"] - t["failed"])}
            strength = fade_for(i, len(shown))
            made = levels_text(event_stats.levels_gained(sess.get("score")))
            row["name"].config(text=span_text(sess) + (f"  {made}" if made else ""),
                               fg=T.mix(P["panel"], P["text"], strength))
            for col in COLS:
                row[col].config(text=str(vals[col]), fg=T.mix(P["panel"], COL_COLORS[col], strength))
            for wdg in widgets:
                wdg.grid()
        if self.history_len == 0:
            self.hist_note.config(text="")
        elif not hist:
            self.hist_note.config(text="None yet: a session shows up here once the next one starts.")
        else:
            self.hist_note.config(text="")
        self._hist_rescroll()

    def _hist_rescroll(self):
        """Let the list scroll over exactly the rows showing."""
        try:
            self.hist_canvas.update_idletasks()
            self.hist_canvas.configure(scrollregion=self.hist_canvas.bbox("all"))
        except tk.TclError:
            pass

    def _hist_scrolled(self, lo, hi):
        """Show the scrollbar only when the list is taller than the view."""
        self.hist_sb.set(lo, hi)
        try:
            if float(lo) <= 0.0 and float(hi) >= 1.0:
                self.hist_sb.pack_forget()
            elif not self.hist_sb.winfo_ismapped():
                self.hist_sb.pack(side="left", fill="y")
        except tk.TclError:
            pass

    def _hist_wheel(self, e):
        """Scroll the earlier sessions, when there are more than fit."""
        try:
            first, last = self.hist_canvas.yview()
            if first <= 0.0 and last >= 1.0:
                return
            step = -1 if getattr(e, "delta", 0) > 0 or getattr(e, "num", 0) == 4 else 1
            self.hist_canvas.yview_scroll(step, "units")
        except tk.TclError:
            pass
