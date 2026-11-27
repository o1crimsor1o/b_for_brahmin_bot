"""
High Scores box in the Control Panel: every John76 player's S.C.O.R.E. level and session stats, live (see
highscores.py for where the cards come from).

    pane = HighScoresPane(parent, is_running=lambda: bot_is_running(), version="1.14", server=None, topic=None)
"""
import time
import tkinter as tk

import edition
import event_stats
import highscores as hs
import theme as T
import update_push

P = T.P
ROWS = 60      # every John is listed: this is only how many rows are built, not a limit anyone will meet
TICK_MS = 3000             # a round of posting / polling is considered this often (highscores decides if it's due)
DRAW_MS = 2000
COLS = ("John", "Level", "Session", "Events")


def level_text(r):
    if r.get("rank") is None:
        return "?"
    if r.get("points") is not None and r.get("needed"):
        return f"{r['rank']} ({int(100 * r['points'] / r['needed'])}%)"
    return str(r["rank"])


def session_text(r):
    s = r.get("session") or {}
    lv = s.get("levels")
    lv = "" if lv is None else (f"+{lv:.1f} lv" if abs(lv - round(lv)) >= 0.05 else f"+{int(round(lv))} lv")
    done = s.get("completed") or 0
    return " • ".join(x for x in (lv, f"{done} done") if x)


def events_text(r):
    return f"{(r.get('all') or {}).get('completed', 0)} all time"


def seen_text(r, now=None):
    if r.get("running"):
        return "running now"
    s = max(0, int((time.time() if now is None else now) - (r.get("seen") or 0)))
    if s < 3600:
        return f"seen {max(1, s // 60)}m ago"
    if s < 86400:
        return f"seen {s // 3600}h ago"
    return f"seen {s // 86400}d ago"


class HighScoresPane(T.Panel):
    def __init__(self, master, is_running=None, version="", server=None, topic=None,
                 update_factory=None, text="High S.C.O.R.E.S", on_board=None):
        super().__init__(master, text=text, padx=10, pady=8)
        self.is_running = is_running or (lambda: False)
        self.version = version
        self.update_factory = update_factory
        self.on_board = on_board          # called with the board rows as they change (the Friends list follows names)
        self._board_sig = None
        self.board = hs.Board(server, topic)
        self._pushing = False
        self.player = hs.player()
        self._loaded_name = self.player.get("name", "")
        bg = P["panel"]

        top = tk.Frame(self.body, bg=bg)
        top.pack(fill="x")
        tk.Label(top, text="You:  John", font=T.FONT["body_b"], bg=bg, fg=P["gold"]).pack(side="left")
        self.name_var = tk.StringVar(value=self.player["name"])
        self.entry = T.Entry(top, textvariable=self.name_var, width=16)
        self.entry.pack(side="left", padx=(4, 6), fill="x", expand=True, ipady=2)
        self.entry.bind("<Return>", lambda e: self._save_name())
        self.entry.bind("<FocusOut>", lambda e: self._save_name())
        self.share_var = tk.BooleanVar(value=self.player["share"])
        T.Check(top, text="Share", variable=self.share_var, command=self._save_name).pack(side="left")
        self.hint = T.note(self.body, "", wraplength=330)
        self.hint.pack(fill="x", pady=(2, 4))

        if edition.can_push():     # Overseer only: push this version to every other John
            box = tk.Frame(self.body, bg=P["panel_hi"], highlightthickness=1, highlightbackground=P["gold_dim"])
            box.pack(fill="x", pady=(0, 6))
            inner = tk.Frame(box, bg=P["panel_hi"], padx=8, pady=6)
            inner.pack(fill="x")
            self.push_btn = T.Button(inner, "⬆ PUSH UPDATE TO ALL JOHNS", command=self._push, kind="primary",
                                     height=30, bg=P["panel_hi"])
            self.push_btn.pack(fill="x")
            self.roster = tk.Label(inner, text="", font=T.FONT["small"], bg=P["panel_hi"], fg=P["cream_dim"],
                                   anchor="w", justify="left")
            self.roster.pack(fill="x", pady=(5, 0))
        else:
            self.push_btn = self.roster = None

        g = tk.Frame(self.body, bg=bg)
        g.pack(fill="x")
        g.columnconfigure(0, weight=1)
        self._below_hint = box if self.push_btn is not None else g      # the widget the hint sits above
        for c, name in enumerate(COLS):
            tk.Label(g, text=name, font=T.FONT["small"], bg=bg, fg=P["cream_dim"],
                     anchor="w" if c == 0 else "e").grid(row=0, column=c, sticky="w" if c == 0 else "e",
                                                         padx=(0 if c == 0 else 8, 0))
        tk.Frame(g, bg=P["line"], height=1).grid(row=1, column=0, columnspan=len(COLS), sticky="ew", pady=(2, 3))
        self.cells = []
        for i in range(ROWS):
            row = []
            for c in range(len(COLS)):
                lbl = tk.Label(g, text="", font=T.FONT["body_b" if c == 0 else "small"], bg=bg, fg=P["cream"],
                               anchor="w" if c == 0 else "e")
                lbl.grid(row=2 + i, column=c, sticky="w" if c == 0 else "e", padx=(0 if c == 0 else 8, 0))
                row.append(lbl)
            self.cells.append(row)
        self.tips = [T.Tooltip(r[0], "") for r in self.cells]   # text set as the board changes
        self.max_rows = ROWS            # how many Johns fit (the window sets it: see split_fit)
        self.compact = 0                # 1: fewer roster lines; 2: also no update line (a very short window)
        self._shown_rows = None
        self.status = T.note(self.body, "", wraplength=330)
        self.status.pack(fill="x", pady=(6, 0))
        self.update_note = T.note(self.body, "", wraplength=330)      # what the update check / push last did
        self.update_note.pack(fill="x", pady=(2, 0))
        self._hint()
        self._draw()
        self.after(1500, self._tick)

    # ------------------------------------------------------------------ room
    def data_rows(self):
        return min(len(self.board.rows), ROWS)

    def shown_rows(self):
        return min(self.data_rows(), self.max_rows)

    def row_height(self):
        try:
            return max(16, self.cells[0][0].winfo_reqheight())
        except (tk.TclError, IndexError):
            return 21

    def set_max_rows(self, n):
        """Kept for the window-fit code, but the board NEVER hides a John any more: every John is always listed."""
        return

    def set_compact(self, level):
        level = max(0, min(2, int(level)))
        if level == self.compact:
            return
        self.compact = level
        if level >= 2:                       # a very short window: the two explanatory lines make room
            self.update_note.pack_forget()
            self.hint.pack_forget()
        else:
            self.update_note.pack(fill="x", pady=(2, 0), after=self.status)
            self.hint.pack(fill="x", pady=(2, 4), before=self._below_hint)
        if self.roster is not None:
            self.roster.config(text=self._roster_text())

    def _draw_rows_now(self):
        shown = self.shown_rows()
        if shown != self._shown_rows:
            self._shown_rows = shown
            for i, cells in enumerate(self.cells):
                for c in cells:
                    c.grid() if i < shown else c.grid_remove()

    # ------------------------------------------------------------------ you
    def _save_name(self):
        name = hs.clean_name(self.name_var.get())
        if name != self.name_var.get():
            self.name_var.set(name)
        changed = (name, bool(self.share_var.get())) != (self.player["name"], self.player["share"])
        self.player.update(name=name, share=bool(self.share_var.get()))
        if name and name != self._loaded_name:
            self.player["manual"] = True        # typed here: from now on nothing read off the screen may replace it
        self._loaded_name = name
        if changed:
            hs.save_player(self.player)
            self._hint()
            self.board.last_card_sig = None          # post the new name / share choice at the next round
            self.after(200, self._tick_once)

    def _hint(self):
        if not self.player["name"]:
            text = "Type your Fallout 76 name to join the board (it shows as John <name>)."
        elif not self.player["share"]:
            text = f"{hs.display_name(self.player['name'])}: not shared (only you see your row)."
        else:
            text = f"Sharing as {hs.display_name(self.player['name'])}: level and event counts only."
        self.hint.config(text=text)

    # ------------------------------------------------------------------ rounds
    def _card(self):
        try:
            return hs.make_card(self.player, event_stats.load(), self.version, bool(self.is_running()))
        except Exception:
            return None

    def _tick_once(self):
        self.board.tick_async(self._card(), share=self.player["share"])

    def _reload_name(self):
        """The bot (another process) may have read this John's name off a team panel: show it, post it."""
        try:
            disk = hs.player()
            if disk.get("name") and disk["name"] != self.player.get("name") and disk["name"] != self._loaded_name:
                if self.focus_get() is not self.entry:
                    self.player.update(name=disk["name"], manual=bool(disk.get("manual")))
                    self._loaded_name = disk["name"]
                    self.name_var.set(disk["name"])
                    self.board.last_card_sig = None
                    self._hint()
        except Exception:
            pass

    def _tick(self):
        if not self.winfo_exists():
            return
        self._reload_name()
        self._tick_once()
        self.after(TICK_MS, self._tick)

    def _roster_text(self):
        """Overseer vX  +  each connected John's version and online / offline."""
        try:
            import hub
            lines = [f"This Overseer: v{self.version}   Hub: {hub.runtime().status()}"]
        except Exception:
            lines = [f"This Overseer: v{self.version}"]
        now = time.time()
        others = [r for r in self.board.rows if r.get("id") != self.player["id"]]
        live = [r for r in others if r["running"]]
        rest = [r for r in others if not r["running"]]
        shown = live + rest                  # every John, never "... and N more"
        for r in shown:
            on = r["running"] or (now - (r.get("seen") or 0) < hs.STALE_RUNNING)
            dot = "●" if on else "○"
            v = r.get("app") or "?"
            tag = "" if v == self.version else "  (needs update)"
            upd = f"  [{r['upd']}]" if r.get("upd") and tag else ""      # why a John that needs an update isn't getting it
            osl = {"windows": "Win", "linux": "Linux"}.get(str(r.get("os") or "").lower(), r.get("os") or "?")
            lines.append(f"  {dot} {r['name']}  [{osl}]  v{v}{tag}{upd}")
        if not others:
            lines.append("  (no other Johns seen yet)")
        return "\n".join(lines)

    def _push(self):
        if self._pushing or self.update_factory is None:
            return
        n = len([r for r in self.board.rows if r.get("id") != self.player["id"]])
        ok = T.ask(self, "Push update to all Johns?",
                   f"Send this version (v{self.version}) to every other John and have each one update itself and "
                   f"carry on?\n\n{n} other John(s) are on the board now. They download it from this PC (your hub) whenever "
                   "they open John76 or are running, whatever version they are on. No size or message limit; "
                   "keep this John open so they can reach it.", options=("Push update", "Cancel"), default=0, cancel=1) == 0
        if not ok:
            return
        self._pushing = True
        if self.push_btn:
            self.push_btn.config(text="Pushing…")
        self.status.config(text="Building and signing the update…")

        def run():
            try:
                seen = {update_push.os_of_card(r.get("os")) for r in self.board.rows if r.get("id") != self.player["id"]}
                import hub
                version, note = update_push.publish_update(self.update_factory(), oses=sorted(seen | {"windows"}),
                                                           public_check=hub.runtime().reachable)
                msg = note
            except Exception as e:
                msg = f"Push failed: {e}"

            def done():
                self._pushing = False
                if self.push_btn:
                    self.push_btn.config(text="⬆ PUSH UPDATE TO ALL JOHNS")
                self.status.config(text=msg)
            if self.winfo_exists():
                self.after(0, done)
        import threading
        threading.Thread(target=run, daemon=True).start()

    def _draw(self):
        if not self.winfo_exists():
            return
        rows = list(self.board.rows)
        if self.roster is not None:
            txt = self._roster_text()
            if self.roster.cget("text") != txt:
                self.roster.config(text=txt)
        if self.on_board is not None:
            sig = tuple((r.get("id"), r.get("ign")) for r in rows)
            if sig != self._board_sig:
                self._board_sig = sig
                try:
                    self.on_board(rows)
                except Exception:
                    pass
        me = hs.display_name(self.player["name"]).lower() if self.player["name"] else None
        now = time.time()
        shown = min(len(rows), ROWS)
        if shown != self._shown_rows:      # rows without a John take no room (they used to reserve all 15)
            self._shown_rows = shown
            for i, cells in enumerate(self.cells):
                for c in cells:
                    c.grid() if i < shown else c.grid_remove()
        for i, cells in enumerate(self.cells):
            if i >= len(rows):
                for c in cells:
                    c.config(text="")
                continue
            r = rows[i]
            mine = r["name"].lower() == me
            dot = "● " if r["running"] else "   "
            texts = (f"{i + 1}. {dot}{r['name']}", level_text(r), session_text(r), events_text(r))
            colors = (P["gold"] if mine else P["cream"], P["cream"], P["green"] if r["running"] else P["cream_dim"],
                      P["cream_dim"])
            for c, (t, col) in enumerate(zip(texts, colors)):
                if cells[c].cget("text") != t or cells[c].cget("fg") != col:
                    cells[c].config(text=t, fg=col)
            self.tips[i].text = f"{r['name']}: {seen_text(r, now)}, v{r['app'] or '?'} on {r['os'] or '?'}"
        if not rows:
            self.status.config(text="Nobody on the board yet. " + self.board.status)
        else:
            live = sum(1 for r in rows if r["running"])
            more = f" (+{len(rows) - shown} not shown: no room)" if len(rows) > shown else ""
            self.status.config(text=f"{len(rows)} John(s), {live} running now.{more} {self.board.status}")
        try:
            st = update_push.read_status()
            if st:
                shown = f"Updates ({time.strftime('%H:%M', time.localtime(st.get('t', 0)))}): {st.get('text', '')}"
                if self.update_note.cget("text") != shown:
                    self.update_note.config(text=shown)
        except Exception:
            pass
        self.after(DRAW_MS, self._draw)
