"""Scrap Bot box in the Control Panel.

    pane = ScrapPane(parent, tabs=saved, on_change=save_fn, mods=saved_mods, on_mods_change=save_mods_fn)
    pane.watch(lambda: scrap_bot_is_running(), lambda: any_bot_is_running())
    pane.get_tabs()        # ["armor", "weapons"] in scrap order, for the Scrap Bot
    pane.get_sort()        # "auto" | "lock" | "wt" | "stack wt" | "val" | "default": Q) SORT the Scrap Bot wants
    pane.get_weight_limit()  # 1799: Auto sorts by weight when the character carries MORE than this
    pane.get_mods()        # ["Adrenal", "Hunter's"]: items whose name STARTS with one of these are skipped
    pane.get_lock_in()     # True: only scrap, no event or friend checks in between

Shows which tabs get scrapped, in the order you set with the Up / Down buttons (default Armor -> Weapons, with
Apparel unticked), the sort order (Auto = weight first when the character is heavy), how big the Do Not Scrap list is,
a button to open do_not_scrap.json (your own add / remove names), and the live progress read from scrap_status.json
while the Scrap Bot runs.
"""
import json
import os
import paths
import time
import tkinter as tk

import theme as T

# The live palette. set_palette updates it in place, so this stays current.
P = T.P
# The secondary text colour, kept current by _colors.
SUB = None


def _colors():
    """Refresh SUB. Runs again whenever the display colour changes."""
    global SUB
    SUB = P["text_dim"]


T.on_palette(_colors)
# (key the Scrap Bot uses, label) of each tab that can be scrapped, in the default order.
TAB_CHOICES = [("armor", "Armor"), ("weapons", "Weapons"), ("apparel", "Apparel")]
# Tabs ticked on a first run.
DEFAULT_TABS = ["armor", "weapons"]
# Milliseconds between looks at the locks and the progress file.
REFRESH_MS = 1000
# Sort order the Scrap Bot puts the list in (the game's Q) SORT cycle). Auto: weight when heavy, else lock.
SORT_CHOICES = [("auto", "Auto: Weight when heavy, else Lock"),
                ("lock", "Lock (locked items first)"),
                ("wt", "Weight (heaviest first)"),
                ("stack wt", "Stack weight"),
                ("val", "Value"),
                ("default", "Plain SORT (game default)")]
# Used for a sort order that isn't in SORT_CHOICES.
DEFAULT_SORT = "auto"
# Carry weight above which Auto sorts by weight.
DEFAULT_WEIGHT_LIMIT = 1799


def clean_sort(value):
    """A saved sort order as one of SORT_CHOICES' keys ("Stack_Wt" -> "stack wt"), or the default."""
    v = " ".join(str(value or "").lower().replace("_", " ").split())
    return v if v in dict(SORT_CHOICES) else DEFAULT_SORT


def clean_weight_limit(value):
    """'1799' / '1,799' -> 1799. Anything else (empty, text, negative) -> the default."""
    try:
        n = int(float(str(value).strip().replace(",", "").replace(" ", "")))
    except (TypeError, ValueError):
        return DEFAULT_WEIGHT_LIMIT
    return n if n >= 0 else DEFAULT_WEIGHT_LIMIT


def _read(name):
    """A JSON file from the state folder, or {} when it is missing or unreadable (the bot may be writing it)."""
    try:
        with open(paths.state(name), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


class ScrapPane(T.Panel):
    """The Scrap Bot box. Each setting is saved through its own on_* callback the moment it changes."""
    def __init__(self, master, tabs=None, on_change=None, mods=None, on_mods_change=None, text="Scrap Bot",
                 sort=None, weight_limit=None, on_sort_change=None, lock_in=False, on_lock_change=None, **kw):
        """`tabs`, `mods`, `sort`, `weight_limit` and `lock_in` are the saved values; None or nonsense falls back to the default.

        Callbacks: on_change(tabs), on_mods_change(mods), on_sort_change(sort, limit), on_lock_change(on).
        """
        super().__init__(master, text=text, padx=10, pady=8)
        self.on_change = on_change
        self.on_mods_change = on_mods_change
        self.on_sort_change = on_sort_change
        self.on_lock_change = on_lock_change
        chosen = [t for t in (tabs or DEFAULT_TABS) if t in dict(TAB_CHOICES)] or list(DEFAULT_TABS)
        body, bg = self.body, P["panel"]
        self.vars = {}
        T.label(body, "Scrap tabs", role="body_b", anchor="w").pack(fill="x")
        self.checks = []
        self.order_buttons = []
        # the order the tabs are scrapped in: the saved (ticked) order first, then the rest in the default order
        self.order = list(chosen) + [k for k, _ in TAB_CHOICES if k not in chosen]
        labels_by_key = dict(TAB_CHOICES)
        self.tab_rows = {}
        self.tabs_box = tk.Frame(body, bg=bg)
        self.tabs_box.pack(fill="x", pady=(2, 0))
        for key, label in TAB_CHOICES:
            v = tk.BooleanVar(value=key in chosen)
            self.vars[key] = v
            r = tk.Frame(self.tabs_box, bg=bg)
            num = T.label(r, "", role="body", width=2, anchor="e")
            num.pack(side="left", padx=(0, 6))
            c = T.Check(r, text=labels_by_key[key], variable=v, command=self._changed)
            c.pack(side="left", padx=(0, 10))
            up = T.Button(r, "Up", command=lambda k=key: self._move(k, -1), small=True, height=22)
            up.pack(side="right", padx=(4, 0))
            down = T.Button(r, "Down", command=lambda k=key: self._move(k, 1), small=True, height=22)
            down.pack(side="right", padx=(4, 0))
            self.checks.append(c)
            self.order_buttons += [up, down]
            self.tab_rows[key] = (r, num)
        self._layout_tabs()
        T.note(body, "The tabs are scrapped top to bottom: use Up / Down to put Weapons (or Apparel) first. "
                     "Locked items and the Do Not Scrap list are always skipped.",
               wraplength=540).pack(fill="x", pady=(3, 8))

        # ---- Lock In?: nothing but scrapping
        lock_row = tk.Frame(body, bg=bg)
        lock_row.pack(fill="x")
        self.lock_var = tk.BooleanVar(value=bool(lock_in))
        self.lock_check = T.Check(lock_row, text="Lock In?", variable=self.lock_var, command=self._lock_changed)
        self.lock_check.pack(side="left")
        self.checks.append(self.lock_check)
        T.note(body, "Lock In: the Scrap Bot only scraps. No event checks, no friend checks or team joins, and no "
                     "event run while it waits for UniMap on the way to the bench. It stops when nothing "
                     "unprotected is left to scrap. Used by Start Scrap Bot and the Auto Scrap Bot.",
               wraplength=540).pack(fill="x", pady=(3, 8))

        # ---- Sort order: which Q) SORT the list is put in before scrapping
        sort_row = tk.Frame(body, bg=bg)
        sort_row.pack(fill="x")
        T.label(sort_row, "Sort order", role="body_b").pack(side="left", padx=(0, 8))
        labels = dict(SORT_CHOICES)
        self.sort_var = tk.StringVar(value=labels[clean_sort(sort)])
        self.sort_menu = T.Dropdown(sort_row, self.sort_var, [lbl for _, lbl in SORT_CHOICES], width=34,
                                    command=lambda v: self._sort_changed())
        self.sort_menu.pack(side="left")
        limit_row = tk.Frame(body, bg=bg)
        limit_row.pack(fill="x", pady=(4, 0))
        T.label(limit_row, "Auto uses Weight above", role="body").pack(side="left", padx=(0, 6))
        self.limit_var = tk.StringVar(value=str(clean_weight_limit(weight_limit)))
        self.limit_entry = T.Entry(limit_row, textvariable=self.limit_var, width=7, justify="center")
        self.limit_entry.pack(side="left", ipady=3)
        self.limit_entry.bind("<Return>", lambda e: self._sort_changed())
        self.limit_entry.bind("<FocusOut>", lambda e: self._sort_changed())
        T.label(limit_row, "carried", role="body").pack(side="left", padx=(6, 0))
        T.note(body, "The Scrap Bot reads your carry weight (the 1799 in 1799/380 under the item list). Above the "
                     "limit, Auto sorts by Weight so the heaviest items go first and the weight drops fastest; "
                     "otherwise by Lock, which skips locked items quicker. Any other choice is used as it is. "
                     "Weight, Stack weight, Value and Plain SORT start from the top of the list.",
               wraplength=540).pack(fill="x", pady=(3, 8))

        # ---- Mods to skip: name prefixes (legendary / mod names) never scrapped
        T.label(body, "Mods to skip", role="body_b", anchor="w").pack(fill="x")
        add_row = tk.Frame(body, bg=bg)
        add_row.pack(fill="x", pady=(3, 4))
        self.mod_entry = T.Entry(add_row)
        self.mod_entry.pack(side="left", fill="x", expand=True, ipady=3)
        self.mod_entry.bind("<Return>", lambda e: self._add_mods())
        self.add_btn = T.Button(add_row, "Add", command=self._add_mods, small=True, height=26)
        self.add_btn.pack(side="left", padx=(6, 0))
        list_row = tk.Frame(body, bg=bg)
        list_row.pack(fill="x")
        self.mod_list = T.style_listbox(tk.Listbox(list_row, height=4, selectmode="extended",
                                                   exportselection=False))
        self.mod_list.pack(side="left", fill="x", expand=True)
        sb = T.Scrollbar(list_row, orient="vertical", command=self.mod_list.yview)
        sb.pack(side="left", fill="y")
        self.mod_list.config(yscrollcommand=sb.set)
        self.mod_list.bind("<Delete>", lambda e: self._remove_mods())
        self.mod_list.bind("<Double-Button-1>", lambda e: self._remove_mods())
        self.remove_btn = T.Button(list_row, "Remove", command=self._remove_mods, small=True, height=26)
        self.remove_btn.pack(side="left", padx=(6, 0), anchor="n")
        for m in self._clean_mods(mods or []):
            self.mod_list.insert("end", m)
        self.mods_note = T.note(body, "Items whose name starts with one of these are never scrapped (Adrenal, "
                                      "Hunter's \u2026). Commas add several. Double-click or Delete removes.",
                                wraplength=540)
        self.mods_note.pack(fill="x", pady=(3, 8))

        row2 = tk.Frame(body, bg=bg)
        row2.pack(fill="x")
        self.db_label = T.note(row2, "")
        self.db_label.pack(side="left", fill="x", expand=True)
        T.Button(row2, "Edit list", command=self._edit_list, small=True, height=24).pack(side="right")
        self.anyway_btn = T.Button(row2, "Scrap anyway\u2026", command=self._scrap_anyway, small=True, height=24)
        self.anyway_btn.pack(side="right", padx=(0, 6))
        self._anyway_dialog = None

        T.rule(body, pady=(8, 4))
        self.status_label = T.label(body, "No scrap run yet.", role="body", anchor="w", justify="left", wraplength=540,
                                    fg=P["text_dim"])
        self.status_label.pack(fill="x")
        self._scrap_running = lambda: False
        self._locked = lambda: False
        self._refresh_db_label()

    # ---------------------------------------------------------------- public
    def get_tabs(self):
        """The ticked tabs in the order they are scrapped (the order set with Up / Down)."""
        return [k for k in self.order if self.vars[k].get()]

    def get_mods(self):
        """The Mods to skip, in the order they were added."""
        return list(self.mod_list.get(0, "end"))

    def get_sort(self):
        """The sort order's key from SORT_CHOICES."""
        label = self.sort_var.get()
        return next((k for k, lbl in SORT_CHOICES if lbl == label), DEFAULT_SORT)

    def get_lock_in(self):
        """True when the Scrap Bot should do nothing but scrap."""
        return bool(self.lock_var.get())

    def get_weight_limit(self):
        """The carry weight Auto switches to Weight above. Never negative."""
        return clean_weight_limit(self.limit_var.get())

    def watch(self, scrap_running, any_running):
        """Start following the bot: progress shows while scrap_running(), settings lock while any_running()."""
        self._scrap_running = scrap_running
        self._locked = any_running
        self._tick()

    def show(self, text):
        """Show a line in the progress area."""
        self.status_label.config(text=text)

    # ---------------------------------------------------------------- internals
    def _layout_tabs(self):
        """Repack the tab rows in the scrap order, numbering the ticked ones 1, 2, 3."""
        for r, _ in self.tab_rows.values():
            r.pack_forget()
        n = 0
        for key in self.order:
            r, num = self.tab_rows[key]
            r.pack(fill="x", pady=1)
            if self.vars[key].get():
                n += 1
                num.config(text=f"{n}.")
            else:
                num.config(text="")

    def _move(self, key, delta):
        """Move a tab up (-1) or down (1) in the scrap order."""
        if self._locked():
            return
        i = self.order.index(key)
        j = i + delta
        if 0 <= j < len(self.order):
            self.order[i], self.order[j] = self.order[j], self.order[i]
            self._layout_tabs()
            self._changed()

    def _changed(self):
        """A tab was ticked or moved: renumber and save."""
        self._layout_tabs()
        if self.on_change:
            self.on_change(self.get_tabs())

    def _lock_changed(self):
        """Lock In was clicked: save it."""
        if self.on_lock_change:
            self.on_lock_change(self.get_lock_in())

    def _sort_changed(self):
        """The sort order or limit changed: tidy the limit field and save both."""
        limit = self.get_weight_limit()
        if self.limit_var.get().strip() != str(limit):
            self.limit_var.set(str(limit))      # "1,799" / empty / text: shown the way it will be used
        if self.on_sort_change:
            self.on_sort_change(self.get_sort(), limit)

    @staticmethod
    def _clean_mods(items):
        """Names split at commas, with spaces tidied and repeats (ignoring case) dropped."""
        out, seen = [], set()
        for raw in items:
            for part in str(raw).split(","):
                name = " ".join(part.split())
                if name and name.lower() not in seen:
                    seen.add(name.lower())
                    out.append(name)
        return out

    def _add_mods(self):
        """Add the names typed in the entry, skipping ones already listed."""
        if self._locked():
            return
        existing = {m.lower() for m in self.get_mods()}
        added = [m for m in self._clean_mods([self.mod_entry.get()]) if m.lower() not in existing]
        for m in added:
            self.mod_list.insert("end", m)
        self.mod_entry.delete(0, "end")
        if added and self.on_mods_change:
            self.on_mods_change(self.get_mods())

    def _remove_mods(self):
        """Remove the selected names."""
        if self._locked():
            return
        sel = list(self.mod_list.curselection())
        for i in reversed(sel):
            self.mod_list.delete(i)
        if sel and self.on_mods_change:
            self.on_mods_change(self.get_mods())

    def _edit_list(self):
        """Open do_not_scrap.json in the desktop's editor for it."""
        try:
            import scrap_db
            path = scrap_db.user_file_path()
            if hasattr(os, "startfile"):
                os.startfile(path)   # opens in the default editor for .json
            else:                    # Linux: the desktop's default app for it
                import subprocess
                subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            self.show(f"Could not open the list: {e}")

    def _scrap_anyway(self):
        """Open the Scrap anyway window, or bring it to the front."""
        if self._locked():
            return
        if self._anyway_dialog is not None and self._anyway_dialog.winfo_exists():
            self._anyway_dialog.lift()
            return
        self._anyway_dialog = ScrapAnywayDialog(self, on_change=self._refresh_db_label)

    def _refresh_db_label(self):
        """Recount the Do Not Scrap list from its files."""
        cache = _read("do_not_scrap_cache.json")
        user = _read("do_not_scrap.json")
        n_online = len(cache.get("names", [])) if isinstance(cache, dict) else 0
        added = len(user.get("add", [])) if isinstance(user, dict) else 0
        when = ""
        if isinstance(cache, dict) and cache.get("fetched"):
            when = time.strftime(" (%b %d)", time.localtime(cache["fetched"]))
        anyway = len(user.get("remove", [])) if isinstance(user, dict) else 0
        self.db_label.config(text=f"Do Not Scrap list: {n_online} downloaded{when}, {added} of yours, plus built-in."
                                  + (f" {anyway} ticked to scrap anyway." if anyway else ""))

    def _tick(self):
        """Once a second: lock or unlock the controls, and show the running Scrap Bot's progress."""
        if not self.winfo_exists():
            return
        locked = self._locked()
        state = tk.DISABLED if locked else tk.NORMAL
        for w in self.checks + self.order_buttons + [self.mod_entry, self.add_btn, self.remove_btn, self.mod_list, self.sort_menu,
                                self.limit_entry, self.anyway_btn]:
            if str(w.cget("state")) != str(state):
                w.config(state=state)
        self.set_locked(locked)
        if self._scrap_running():
            st = _read("scrap_status.json")
            if st:
                self.show(f"{(st.get('tab') or '').upper() or 'Starting'}: {st.get('scrapped', 0)} scrapped, "
                          f"{st.get('skipped', 0)} skips, {st.get('reopens', 0)} table reopens. "
                          f"{st.get('message', '')}")
            self._refresh_db_label()
        self.after(REFRESH_MS, self._tick)


class ScrapAnywayDialog(tk.Toplevel):
    """
    "Scrap anyway": every name on the Do Not Scrap list with a tick box. A ticked item is scrapped even though the
    list protects it (saved at once as do_not_scrap.json "remove"; a paused bot picks it up on Resume, a new run
    straight away). Search narrows the list; "Ticked only" shows just the ticked ones.
    """
    # The ticked and empty box in front of a name.
    ON, OFF = "\u2611", "\u2610"

    def __init__(self, pane, on_change=None):
        """on_change() runs after every save. The names are read once, when the window opens."""
        super().__init__(pane, bg=P["bg"])
        import scrap_db
        self.db = scrap_db
        self.on_change = on_change
        self.title("Scrap anyway")
        self.transient(pane.winfo_toplevel())
        self.names = scrap_db.protected_names()
        self.ticked = {scrap_db.norm(n): n for n in scrap_db.scrap_anyway()}
        for k, n in list(self.ticked.items()):              # a ticked name no longer listed still shows
            if k not in {scrap_db.norm(x) for x in self.names}:
                self.names.append(n)
        self.shown = []

        panel = T.Panel(self, "Scrap anyway", padx=14, pady=12)
        panel.pack(fill="both", expand=True, padx=10, pady=10)
        body = panel.body
        T.note(body, "Tick an item to have the Scrap Bot scrap it even though the Do Not Scrap list protects it. "
                     "Saved straight away. Locked items are still never scrapped.", wraplength=460).pack(fill="x")
        row = tk.Frame(body, bg=P["panel"])
        row.pack(fill="x", pady=(8, 4))
        T.label(row, "Search", role="body").pack(side="left")
        self.search = tk.StringVar()
        e = T.Entry(row, textvariable=self.search)
        e.pack(side="left", fill="x", expand=True, padx=(6, 8), ipady=2)
        self.only_var = tk.BooleanVar(value=False)
        T.Check(row, text="Ticked only", variable=self.only_var, command=self._fill).pack(side="left")
        self.search.trace_add("write", lambda *a: self._fill())

        lr = tk.Frame(body, bg=P["panel"])
        lr.pack(fill="both", expand=True)
        self.lb = T.style_listbox(tk.Listbox(lr, height=18, width=44, selectmode="browse", exportselection=False,
                                             activestyle="none"))
        self.lb.pack(side="left", fill="both", expand=True)
        sb = T.Scrollbar(lr, orient="vertical", command=self.lb.yview)
        sb.pack(side="left", fill="y")
        self.lb.config(yscrollcommand=sb.set)
        self.lb.bind("<ButtonRelease-1>", self._click)
        self.lb.bind("<space>", lambda ev: self._toggle_selected())
        self.lb.bind("<Return>", lambda ev: self._toggle_selected())

        bottom = tk.Frame(body, bg=P["panel"])
        bottom.pack(fill="x", pady=(8, 0))
        self.count = T.note(bottom, "")
        self.count.pack(side="left", fill="x", expand=True)
        T.Button(bottom, "Close", command=self.destroy, small=True, height=26).pack(side="right")
        T.Button(bottom, "Untick all", command=self._untick_all, small=True, height=26).pack(side="right", padx=(0, 6))
        self.bind("<Escape>", lambda ev: self.destroy())
        self._fill()
        self.update_idletasks()
        try:
            root = pane.winfo_toplevel()
            x = root.winfo_rootx() + max(0, (root.winfo_width() - self.winfo_reqwidth()) // 2)
            y = root.winfo_rooty() + 60
            self.geometry(f"+{x}+{y}")
        except tk.TclError:
            pass
        e.focus_set()

    def _fill(self):
        """Rebuild the list for the search text and "Ticked only", staying at the same scroll position."""
        q = self.db.norm(self.search.get())
        only = self.only_var.get()
        self.shown = [n for n in sorted(self.names, key=self.db.norm)
                      if (not q or q in self.db.norm(n)) and (not only or self.db.norm(n) in self.ticked)]
        top = self.lb.yview()[0] if self.lb.size() else 0.0
        self.lb.delete(0, "end")
        for n in self.shown:
            self.lb.insert("end", f"{self.ON if self.db.norm(n) in self.ticked else self.OFF}  {n}")
        self.lb.yview_moveto(top)
        t = len(self.ticked)
        self.count.config(text=f"{t} ticked to scrap anyway \u2022 {len(self.shown)} of {len(self.names)} shown")

    def _toggle(self, i):
        """Tick or untick the name on row `i`, and save."""
        if not 0 <= i < len(self.shown):
            return
        n = self.shown[i]
        k = self.db.norm(n)
        if k in self.ticked:
            del self.ticked[k]
        else:
            self.ticked[k] = n
        self._save()
        self.lb.delete(i)
        self.lb.insert(i, f"{self.ON if k in self.ticked else self.OFF}  {n}")
        self.lb.selection_clear(0, "end")
        self.lb.selection_set(i)
        if self.only_var.get() and k not in self.ticked:
            self._fill()
        else:
            self.count.config(text=f"{len(self.ticked)} ticked to scrap anyway \u2022 {len(self.shown)} of "
                                   f"{len(self.names)} shown")

    def _click(self, ev):
        """Toggle the row under the pointer; a click below the last row does nothing."""
        i = self.lb.nearest(ev.y)
        bbox = self.lb.bbox(i)
        if bbox and bbox[1] <= ev.y <= bbox[1] + bbox[3]:
            self._toggle(i)

    def _toggle_selected(self):
        """Toggle the selected row (Space / Enter)."""
        sel = self.lb.curselection()
        if sel:
            self._toggle(sel[0])

    def _untick_all(self):
        """Protect everything on the list again."""
        if not self.ticked:
            return
        self.ticked.clear()
        self._save()
        self._fill()

    def _save(self):
        """Write the ticks to do_not_scrap.json and tell on_change."""
        self.db.set_scrap_anyway(list(self.ticked.values()))
        if self.on_change:
            try:
                self.on_change()
            except Exception:
                T.log.exception("Saving the Scrap Anyway change failed")
