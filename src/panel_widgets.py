"""The Control Panel's building blocks: the header band, the field manual (hints) panel, the Current Action box,
labelled file fields, the tab strip, the command bar, tab pictures, the status line and tooltips. Split out of ui.py.

Widgets read theme.P when they are built, so a new display colour rebuilds the window instead of recolouring them.
What has to outlive that rebuild is kept in `live_state`.
"""
import tkinter as tk
import theme as T
import resolution as res_mod
from rabbit_pane import RabbitStatus
from settings import load_config, save_config_value


live_state = {"lines": [], "boost": None, "event": None, "boost_time": None, "rabbit": None, "friends": None}   # survives a rebuild (display colour change)


class CreateToolTip(object):
    """Hover help in the panel's style (theme.Tooltip). Kept under its old name."""

    def __init__(self, widget, text='widget info'):
        """Show `text` while the pointer rests on `widget`."""
        self.tip = T.Tooltip(widget, text)


def hint_sections():
    """The field manual's text: [(heading, [paragraph, ...])]. A function because it quotes the Bot Resolution."""
    bot_res = res_mod.format_res(*res_mod.BOT_RESOLUTION)
    return [
        ("General", [
            "F5 stops the bot (event bot or Scrap Bot) from anywhere, even while the game has focus.",
            "F4 switches between the event bot and the Scrap Bot from anywhere: the one running is stopped and the "
            "other started (nothing running: the event bot starts).",
            "F7 pauses / resumes the bot (the Pause bot button does the same). Paused, the bot sends no key or mouse "
            "press and reads no screen, a key it was holding down is let go at once, and the Control Terminal comes to the "
            "front (so your next keys don't go into the game; F5 does the same). Resume carries on from "
            "whatever is on screen then, so you can take the game over for a moment. Scan emote wheel is greyed out "
            "while paused (a scan needs to press keys).",
            f"F6 switches the open game between Bot Resolution ({bot_res}) and your Player Resolution. Works any "
            "time without restarting the game, so you keep your server queue spot. It only stretches the game "
            "WINDOW: it does not change the resolution the game renders at.",
            "Rabbit Status (between Resolution and Stop bot): the starred friend, [Online] / [Offline] / "
            "[Visiting Private] and what the bot is doing about him: [Joining] / [In Server] / [Elsewhere] / "
            "[Finding] / [Waiting]. The last status stays up after the bot stops.",
            "The bot can't read the screen at Player Resolution. If you're taking over, press F5 first, then F6.",
            "F8 saves the game's screen and what the bot reads on it (captures/ in the state folder), from anywhere. "
            "When the bot misreads a screen, press F8 while it is up: tools/add_capture.py turns the picture into a "
            "test, so the misread gets fixed and stays fixed.",
            "Start Bot / Start Scrap Bot don't restart an open game; they just switch the window to Bot Resolution.",
            "Player Resolution, Event Priority, Friends and the Scrap Bot settings lock while a bot runs. "
            "Press F5 to change them.",
        ]),
        ("Event bot", [
            "Drag Event Priority rows to choose which event types the bot joins first.",
            "The HUD team panel title (HUNTING TEAM, EVENT TEAM ...) is ignored: a Hunting Team is not a Head Hunt.",
            "'Your Survival Tent could not be placed' -> Stay On This World + Enter. 'Leave your current team?' -> "
            "Yes + Enter. The bot checks the right choice is highlighted before pressing Enter.",
            "Session Stats: 'No result' = joined, but no completed / failed banner was seen (left early, or "
            "missed). Stats reset every time the bot starts; the run before shows underneath, greyed, as 'Last session' "
            "(a run that joined nothing doesn't replace it).",
            "If the bot finds itself in a workbench menu (scrap / craft), it closes it (TAB, then Esc) and carries "
            "on as normal.",
            "'You are too close to fast travel': the bot OKs it, treats that event as joined (you are already there) "
            "and won't try to travel to it again for 15 min (2 min for a seasonal event), or until it travels "
            "somewhere else. An event whose join keeps leaving the map open 3 times is treated the same way.",
            "S.C.O.R.E. booster: the bot reads the boost timer off the map. With 1 minute left (or no boost running) "
            "it presses V, then M on the Seasons screen, and Yes. [Score Boost Active] (time left) / [Need More Boosts] "
            "next to Hints shows what it last saw. The USE BOOSTERS tickbox beside it turns using boosters on or off, even "
            "while the bot runs: off, it still reads the timer but never presses a booster.",
            "Display colour (Configuration tab): pick a preset or mix your own with the R / G / B sliders, like the "
            "Pip-Boy. Everything but Brahmin turns the whole panel, pictures included, into one colour.",
            "Current Action (under the buttons) shows what the bot is doing now: level colour, then the action. "
            "The full detail is still in fo76bot.log.",
        ]),
        ("Friends", [
            "\u2605 = join first (the higher one in the list wins; one already in your server means stay). "
            "\u2665 = when no \u2605 friend is online, join a \u2665 friend before anyone else.",
            "\u26bf = join them on a private server too (on for every friend unless you click it off). Off: a "
            "friend on a private server is not joined; the bot runs events and looks at them again every 5 "
            "minutes, and joins them once they are Online in another world.",
            "Pictures\u2026 (or a friend's \u25a3): drop crops of their Friends-list row and Confirm. The bot then "
            "checks that starred friend by picture, like +Homelander.",
            "FOLLOW FROM MAIN MENU? (the ON / OFF switch on the top \u2605 friend): ON = on the main menu the bot "
            "opens the social menu (Ctrl+Tab) and joins him if he's Online, instead of PLAY / Adventure. Not online: "
            "PLAY as usual (looked for again a minute later).",
            "When a \u2665 or a \u2605 friend joins your team, the bot does the heart emote, then the robot emote. "
            "One who is already in the party when the bot starts gets the heart and robot too.",
            "Emotes box: the bot learns YOUR emote wheel (by itself when there's nothing to join, or Scan emote "
            "wheel), then you pick by picture which emote it says for an event completed (several = random), "
            "special events (Mischief Night -> Werewolf), Party Favor and friends joining. The smiley on a friend's "
            "row gives that friend their own emote.",
            "+Homelander is checked from saved images. Other starred names are read off the list, so those checks "
            "take a few seconds longer.",
        ]),
        ("Scrap Bot", [
            "Press F5, then Start Scrap Bot. Not at a workbench? It fast travels to the Whitespring Mall with "
            "UniMap and walks to the power armor station. If it can't get there, the event bot runs instead.",
            "It goes Armor, then Weapons (then Apparel if ticked), puts the list in your Sort order and skips locked "
            "items, the Do Not Scrap list and your Mods to skip.",
            "Sort order: Auto (the default) sorts by Weight, heaviest first, while you carry more than 1799 (the "
            "first number of 1799/380 under the item list; change the limit in the box), so the weight drops "
            "fastest, and by Lock otherwise. Lock, Weight, Stack weight, Value or Plain SORT can be forced.",
            "When only those are left it closes the menu and starts the event bot with the panel's settings. "
            "If you stop it with F5 the event bot is NOT started.",
            "Mods to skip: items whose name STARTS with one of these (Adrenal, Hunter's ...) are never scrapped. "
            "Commas add several at once; double-click or Delete removes.",
            "Edit list\u2026 opens do_not_scrap.json: \"add\" = always protect, \"remove\" = scrap even if a "
            "downloaded list protects it.",
            "Every item is checked again by the name in the SCRAP THIS ITEM? box before Space) SCRAP; protected "
            "ones get Tab) CANCEL. A box already open (from before) is decided the same way first.",
            "Auto Scrap Bot: while the event bot runs, a \u2605 friend read as private / offline starts the Scrap Bot "
            "(with these tabs and lists). It looks for him after the Whitespring Mall load, at every walk "
            "checkpoint and every 7 s while scrapping. Online = it stops and joins him; in your server = it stops. "
            "Then events as normal until he is away again (or an hour has passed). No tabs ticked = off.",
        ]),
    ]


class HintsPanel:
    """Hints in a side window docked to the Control Panel's right edge (left edge if there is no room)."""
    # Width of the side window in pixels.
    WIDTH = 400

    def __init__(self, root, button):
        """`root` is the Control Panel window, `button` the Hints button whose caption follows the panel."""
        self.root, self.button, self.win = root, button, None
        root._brahmin_hints = self     # the window's newest panel (it is rebuilt on a colour change)
        if not getattr(root, "_brahmin_hints_bound", False):   # one binding per window, not one per rebuild
            root._brahmin_hints_bound = True
            root.bind("<Configure>", lambda e: root._brahmin_hints._place() if e.widget is root else None, add="+")

    def toggle(self):
        """Open the panel, or close it when it is open."""
        if self.win and self.win.winfo_exists():
            self.close()
        else:
            self.open()

    def open(self):
        """Build the side window, fill it from hint_sections() and dock it."""
        self.win = tk.Toplevel(self.root, bg=T.P["bg"])
        self.win.title("Hints")
        self.win.transient(self.root)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.win.bind("<Escape>", lambda e: self.close())
        panel = T.Panel(self.win, "Field manual", padx=4, pady=6)
        panel.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        text = tk.Text(panel.body, wrap="word", relief="flat", bg=T.P["panel"], fg=T.P["text"],
                       font=T.FONT["body"], padx=8, pady=2, cursor="arrow", highlightthickness=0, bd=0,
                       spacing1=1, spacing3=2)
        sb = T.Scrollbar(panel.body, orient="vertical", command=text.yview)
        text.config(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        text.tag_configure("head", font=T.FONT["h"], foreground=T.P["accent"], spacing1=12, spacing3=5)
        text.tag_configure("bullet", foreground=T.P["accent_dim"])
        text.tag_configure("item", lmargin1=4, lmargin2=18, spacing3=6, foreground=T.P["text"])
        for title, items in hint_sections():
            text.insert("end", title.upper() + "\n", "head")
            for item in items:
                text.insert("end", "▪  ", ("item", "bullet"))
                text.insert("end", item + "\n", "item")
        text.config(state=tk.DISABLED)
        self.button.config(text="Hide hints")
        self._place()

    def close(self):
        """Close the side window and give the button its caption back."""
        if self.win and self.win.winfo_exists():
            self.win.destroy()
        self.win = None
        self.button.config(text="Hints")

    def _place(self):
        """Follow the main window (once per burst of moves: dragging sends dozens a second)."""
        if not (self.win and self.win.winfo_exists()) or getattr(self, "_place_due", False):
            return
        self._place_due = True
        self.root.after_idle(self._do_place)

    def _do_place(self):
        """Dock the side window to whichever side of the main window has room, at the same height."""
        self._place_due = False
        if not (self.win and self.win.winfo_exists()):
            return
        x = self.root.winfo_rootx() + self.root.winfo_width() + 8
        if x + self.WIDTH > self.root.winfo_screenwidth():
            x = max(0, self.root.winfo_rootx() - self.WIDTH - 16)
        y = self.root.winfo_rooty()
        self.win.geometry(f"{self.WIDTH}x{max(300, self.root.winfo_height())}+{x}+{y}")


class ActionPane(T.Panel):
    """
    The bot's current action on top (bright), the few before it underneath (dimmed). Each line: the level
    (INFO / WARNING / ERROR ...) in its colour, then the action, already summarised by the bot (live_status.py).
    The event the bot last loaded into sits on the right of the title strip.
    """
    HISTORY = 4      # lines shown: the current one + 3 before it

    def __init__(self, master):
        """Starts with the lines kept in live_state, so a rebuild doesn't lose them."""
        super().__init__(master, text="Current action", padx=10, pady=6)
        self.LEVEL_COLORS = {"DEBUG": T.P["muted"], "INFO": T.P["score"], "WARNING": T.P["amber"],
                             "ERROR": T.P["red"], "CRITICAL": T.mix(T.P["red"], "#D46BFF", 0.5)}
        self.event_lbl = tk.Label(self.head_right, text="", font=T.FONT["body_b"], bg=T.P["header"],
                                  fg=T.P["accent"])
        self.event_lbl.pack(side="right")
        self.text = tk.Text(self.body, height=self.HISTORY, wrap="none", relief="flat", font=T.FONT["body"],
                            bg=T.P["panel"], fg=T.P["text"], cursor="arrow", padx=0, pady=0,
                            highlightthickness=0, bd=0, spacing1=1, spacing3=1)
        self.text.pack(fill=tk.X, expand=True)
        for lvl, color in self.LEVEL_COLORS.items():
            self.text.tag_configure(f"lvl_{lvl}", foreground=color, font=T.FONT["mono_b"])
            self.text.tag_configure(f"old_{lvl}", foreground=T.P["muted"], font=T.FONT["mono"])
        self.text.tag_configure("now", font=T.FONT["body_b"], foreground=T.P["text"])
        self.text.tag_configure("old", foreground=T.P["text_dim"])
        self.text.tag_configure("idle", foreground=T.P["muted"])
        self.lines = list(live_state["lines"])   # [(level, text)], newest last (kept across a rebuild)
        self._running = None
        self._render()

    def push(self, level, text):
        """Show a new action. The same one twice in a row is shown once."""
        level = str(level or "INFO").upper()
        if self.lines and self.lines[-1] == (level, text):
            return
        self.lines = (self.lines + [(level, text)])[-self.HISTORY:]
        live_state["lines"] = list(self.lines)
        self._render()

    def set_event(self, name, label=""):
        """The event the bot last loaded into (from the loading screen card / the join), right of the title."""
        live_state["event"] = (name, label) if name else None
        self.event_lbl.config(text=(f"{name}  ({label.lower()})" if label else name) if name else "")

    def set_running(self, running):
        """Tell the box whether a bot runs. When one stops, the event is cleared and the box says so."""
        if running == self._running:
            return
        self._running = running
        if not running:
            self.set_event(None)
        if not running and self.lines and self.lines[-1] != ("INFO", "Bot is not running."):
            self.lines = (self.lines + [("INFO", "Bot is not running.")])[-self.HISTORY:]
            live_state["lines"] = list(self.lines)
        self._render()

    def _render(self):
        """Redraw every line, newest first."""
        t = self.text
        t.config(state=tk.NORMAL)
        t.delete("1.0", "end")
        if not self.lines:
            t.insert("end", "Nothing yet. Start the event bot or the Scrap Bot and its actions show here.", "idle")
        for i, (level, msg) in enumerate(reversed(self.lines)):
            lvl = level if level in self.LEVEL_COLORS else "INFO"
            if i:
                t.insert("end", "\n")
            t.insert("end", f"{level:<8}", (f"lvl_{lvl}" if i == 0 else f"old_{lvl}"))
            t.insert("end", " " + msg, "now" if i == 0 else "old")
        t.config(state=tk.DISABLED)


USE_BOOSTERS_KEY = "use_boosters"   # config.json: the header tickbox (score_boost.CONFIG_KEY reads the same key)


class HeaderBand(tk.Canvas):
    """
    The product band across the top: deep berry, the brahmin emblem, the name, and on the right what the bot is doing
    (STANDBY / EVENT BOT RUNNING / SCRAP BOT RUNNING), the S.C.O.R.E. badge and the Hints button.
    """
    # Height of the band in pixels.
    HEIGHT = 86

    def __init__(self, master):
        """Draws itself on the first <Configure>, when its width is known."""
        super().__init__(master, height=self.HEIGHT, bg=T.P["band"], highlightthickness=0, bd=0)
        self.state_text, self.state_on = "STANDBY", False
        self.boost_text, self.boost_color = "", T.P["text_dim"]
        self.use_boosters = load_config().get(USE_BOOSTERS_KEY, True) is not False   # the tickbox next to it
        self._pulse = 0
        self.right = tk.Frame(self, bg=T.P["band_deep"])
        self.hints_btn = T.Button(self.right, "Hints", kind="default", key="H", small=True, height=26,
                                  bg=T.P["band_deep"])
        self.hints_btn.pack(side="right")
        self._drawn_w, self._redraw_id = None, None
        self.bind("<Configure>", self._on_configure)
        self.after(600, self._tick)

    def _on_configure(self, e):
        """Redraw once the width stops changing (a drag sends dozens of these; the band is ~90 canvas items)."""
        if e.width == self._drawn_w:
            return
        if self._redraw_id:
            self.after_cancel(self._redraw_id)
        self._redraw_id = self.after(60, self.draw)

    def set_state(self, text, on):
        """What the bot is doing (upper case), and whether the status light is on."""
        if (text, on) != (self.state_text, self.state_on):
            self.state_text, self.state_on = text, on
            self.draw()

    def set_boost(self, text, color):
        """The S.C.O.R.E. readout and its colour; "" hides it."""
        self.boost_text, self.boost_color = text, color
        self.draw()

    def toggle_boosters(self, _e=None):
        """The "Use boosters" tickbox: saved at once; the running bot picks it up within a couple of seconds."""
        self.use_boosters = not self.use_boosters
        save_config_value(USE_BOOSTERS_KEY, self.use_boosters)
        self.draw()

    def _tick(self):
        """The status light breathes while a bot runs; nothing moves otherwise."""
        if not self.winfo_exists():
            return
        if self.state_on:
            self._pulse = (self._pulse + 1) % 12
            lit = self._pulse < 7
            self.itemconfigure("light", fill=T.P["accent"] if lit else T.P["accent_dim"])
        self.after(140, self._tick)

    def draw(self):
        """Redraw the whole band for the current width."""
        self._redraw_id = None
        if not self.winfo_exists():
            return
        self.delete("all")
        self._drawn_w = self.winfo_width()
        w, h = max(self.winfo_width(), 400), self.HEIGHT
        top, bot = T.P["band"], T.P["band_deep"]
        mix = lambda a, b, t: "#" + "".join(f"{int(int(a[i:i + 2], 16) * (1 - t) + int(b[i:i + 2], 16) * t):02x}"
                                           for i in (1, 3, 5))
        for y in range(0, h, 2):
            self.create_rectangle(0, y, w, y + 2, fill=mix(top, bot, y / h), outline="")
        # the pink rule the band sits on, and a thin bone line above it
        self.create_rectangle(0, h - 3, w, h, fill=T.P["accent"], outline="")
        self.create_line(0, h - 5, w, h - 5, fill=mix(T.P["text"], bot, 0.75))
        emblem = (
            T.brand_image("brahmin-gui-badge", height=60)
            if not T.is_monochrome() else None
        ) or T.brand_image("emblem", height=60)
        if emblem:
            self.create_image(46, h / 2 - 2, image=emblem)
        else:
            T.draw_emblem(self, 46, h / 2 - 2, 27)
        title = "B FOR BRAHMIN BOT"
        subtitle = "CONTROL TERMINAL"
        self.create_text(88, h / 2 - 12, text=title, font=T.FONT["brand"], fill=T.P["text"], anchor="w")
        x = 88 + T.FONT["brand"].measure(title) + 10
        self.create_text(x, h / 2 - 9, text=subtitle, font=T.FONT["h"], fill=T.P["accent"], anchor="w")
        self.create_text(89, h / 2 + 15, text="Automated events, scrapping and S.C.O.R.E. boosts for Fallout 76",
                         font=T.FONT["brand_sub"], fill=mix(T.P["text"], bot, 0.25), anchor="w")
        # right side: status light + state, boost badge under it, Hints button
        rx = w - 20
        logo = T.brand_image("logo", height=60)        # maker's mark between the name and the status
        if logo and rx - 300 - logo.width() >= x + T.FONT["h"].measure(subtitle) + 16:
            self.create_image(rx - 300, h / 2 - 2, image=logo, anchor="e")
        self.create_window(rx, 18, window=self.right, anchor="ne")
        sx = rx - self.hints_btn.winfo_reqwidth() - 22
        light = T.P["accent"] if self.state_on else T.P["muted"]
        self.create_oval(sx - 9, 24, sx - 1, 32, fill=light, outline="", tags="light")
        self.create_text(sx - 16, 28, text=self.state_text, font=T.FONT["body_b"],
                         fill=T.P["text"] if self.state_on else T.P["text_dim"], anchor="e")
        badge_w = T.FONT["body_b"].measure(self.boost_text) if self.boost_text else 0
        if self.boost_text:
            self.create_text(rx, 60, text=self.boost_text, font=T.FONT["body_b"], fill=self.boost_color, anchor="e")
        self._draw_booster_tickbox(rx, badge_w, left_limit=89 + T.FONT["brand_sub"].measure(
            "Automated events, scrapping and S.C.O.R.E. boosts for Fallout 76") + 24)

    def _draw_booster_tickbox(self, rx, badge_w, left_limit):
        """[x] USE BOOSTERS, just left of the boost readout (on the line under it when the window is too narrow)."""
        label = "USE BOOSTERS"
        font = T.FONT["button_s"]
        box = 14
        total = box + 6 + font.measure(label)
        gap = 16 if badge_w else 0
        if rx - badge_w - gap - total >= left_limit:
            x1, cy = rx - badge_w - gap, 60
        else:
            x1, cy = rx, 75
        x0 = x1 - total
        on = self.use_boosters
        col = T.P["accent"] if on else T.P["text_dim"]
        self.create_rectangle(x0, cy - box / 2, x0 + box, cy + box / 2, outline=col, width=2,
                              fill=T.P["accent"] if on else T.P["band_deep"], tags="boostchk")
        if on:   # the tick, dark on the accent
            self.create_line(x0 + 3, cy, x0 + 6, cy + 3, x0 + 11, cy - 3, fill=T.P["band_deep"], width=2,
                             tags="boostchk")
        self.create_text(x0 + box + 6, cy, text=label, font=font, anchor="w",
                         fill=T.P["text"] if on else T.P["text_dim"], tags="boostchk")
        self.create_rectangle(x0 - 4, cy - 10, x1 + 4, cy + 10, outline="", fill="", tags="boostchk")  # whole click area
        self.tag_bind("boostchk", "<Button-1>", self.toggle_boosters)
        self.tag_bind("boostchk", "<Enter>", lambda e: self.config(cursor="hand2"))
        self.tag_bind("boostchk", "<Leave>", lambda e: self.config(cursor=""))


class Field(tk.Frame):
    """One Configuration row: label, path field, Browse button."""

    def __init__(self, master, label, var, browse=None, tip=None):
        """`var` is the StringVar the path lives in, `browse` the Browse button's command (None = no button)."""
        super().__init__(master, bg=T.P["panel"])
        lbl = T.label(self, label, role="body", fg=T.P["text_dim"], width=17, anchor="w")
        lbl.pack(side="left")
        self.entry = T.Entry(self, textvariable=var)
        self.entry.pack(side="left", fill="x", expand=True, ipady=3)
        if browse:
            T.Button(self, "Browse", command=browse, small=True, height=26).pack(side="left", padx=(6, 0))
        if tip:
            T.Tooltip(lbl, tip)


class TabStrip(tk.Frame):
    """The game's menu tabs: Z) on the left, C) on the right, the open tab on the accent colour. Z / C (outside a text
    field; bound in ui.py) and clicks switch tabs.
    """

    def __init__(self, master, names, on_select):
        """on_select(index) runs on every select(), also for the tab that is already open."""
        super().__init__(master, bg=T.P["bg"])
        self.names, self.on_select, self.current = names, on_select, 0
        self.labels = []
        T.label(self, "Z)", role="small", fg=T.P["accent_dim"], bg=T.P["bg"]).pack(side="left", padx=(2, 10))
        for i, n in enumerate(names):
            lbl = tk.Label(self, text=n.upper(), font=T.FONT["h"], bg=T.P["bg"], fg=T.P["text_dim"], padx=12,
                           pady=4, cursor="hand2")
            lbl.pack(side="left", padx=1)
            lbl.bind("<Button-1>", lambda e, i=i: self.select(i))
            lbl.bind("<Enter>", lambda e, i=i: self._hover(i, True))
            lbl.bind("<Leave>", lambda e, i=i: self._hover(i, False))
            self.labels.append(lbl)
        T.label(self, "C)", role="small", fg=T.P["accent_dim"], bg=T.P["bg"]).pack(side="left", padx=(10, 0))
        self.paint()

    def _hover(self, i, on):
        """Brighten a tab's name under the pointer; the open tab stays as it is."""
        if i != self.current:
            self.labels[i].config(fg=T.P["text"] if on else T.P["text_dim"])

    def paint(self):
        """Colour the tabs for the one that is open."""
        for i, lbl in enumerate(self.labels):
            sel = i == self.current
            lbl.config(bg=T.P["accent"] if sel else T.P["bg"], fg=T.P["ink"] if sel else T.P["text_dim"])

    def select(self, i):
        """Open tab `i`; the index wraps round at both ends."""
        self.current = i % len(self.names)
        self.paint()
        self.on_select(self.current)

    def step(self, d):
        """Move `d` tabs to the right (negative = left)."""
        self.select(self.current + d)


class StatusLabel(tk.Label):
    """The footer status line. The rest of the panel writes 'Status: ...'; the footer shows the message itself."""

    def configure(self, cnf=None, **kw):
        """tk.Label.configure, dropping a leading "Status: " from the text."""
        kw = dict(cnf or {}, **kw)
        if "text" in kw and isinstance(kw["text"], str) and kw["text"].startswith("Status: "):
            kw["text"] = kw["text"][len("Status: "):]
        return tk.Label.configure(self, **kw)

    # Tk's other name for it.
    config = configure


class CommandBar(tk.Frame):
    """Start event bot, Start Scrap Bot, Resolution (F6), Rabbit Status, Pause (F7) and Stop (F5), with their tips.
    The buttons are .start, .scrap, .resolution, .pause, .stop; the friend's status is .rabbit."""

    def __init__(self, master, on_start, on_scrap, on_resolution, on_pause, on_stop):
        """Each on_* is called without arguments when its button is pressed."""
        bg = T.P["bg"]
        super().__init__(master, bg=bg)
        self.start = T.Button(self, "Start event bot", command=on_start, kind="primary", height=36, width=180, bg=bg)
        self.start.pack(side=tk.LEFT, padx=(0, 8))
        CreateToolTip(self.start, "Joins public events, follows your starred friend and keeps the S.C.O.R.E. boost "
                                  "running. The game window is switched to Bot Resolution first.")
        self.scrap = T.Button(self, "Start Scrap Bot", command=on_scrap, height=36, width=160, bg=bg)
        self.scrap.pack(side=tk.LEFT, padx=(0, 8))
        CreateToolTip(self.scrap, "At a workbench, or anywhere (it walks to the Whitespring Mall bench). Scraps "
                                  "everything unlocked and not on the Do Not Scrap list, then starts the event bot.")
        self.resolution = T.Button(self, "Resolution", command=on_resolution, key="F6", height=36, width=150, bg=bg)
        self.resolution.pack(side=tk.LEFT, padx=(0, 8))
        CreateToolTip(self.resolution, "Switch the open game WINDOW between Bot Resolution and Player Resolution, "
                                       "without restarting it. This only stretches the window: it does not change "
                                       "the resolution the game renders at.")
        self.stop = T.Button(self, "Stop bot", command=on_stop, kind="danger", key="F5", height=36, width=130, bg=bg)
        self.stop.pack(side=tk.RIGHT)
        self.pause = T.Button(self, "Pause bot", command=on_pause, key="F7", height=36, width=150, bg=bg)
        self.pause.pack(side=tk.RIGHT, padx=(0, 8))
        CreateToolTip(self.pause, "Pauses the event bot or the Scrap Bot: it sends no key or mouse press and reads "
                                  "no screen until you press this again (Resume). F7 works from anywhere, even while "
                                  "the game has focus.")
        CreateToolTip(self.stop, "Stops the event bot or the Scrap Bot. F5 works from anywhere, even while the game "
                                 "has focus.")
        # the starred friend, where he is and what the bot is doing about it: between Resolution and Pause
        self.rabbit = RabbitStatus(self, bg=bg)
        self.rabbit.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(14, 14))
        CreateToolTip(self.rabbit, "The starred friend the bot chases. [Online] / [Offline] / [Visiting Private] is "
                                   "where he is; [Joining] / [In Server] / [Elsewhere] / [Finding] is what the bot is "
                                   "doing about it. The last status stays here after the bot stops.")


class TabPicture(tk.Label):
    """The open tab's picture (src/brand/tab_*.*) under the page. An animated one plays; opening another tab (or
    rebuilding the window) stops it. Pictures are cut out in the background: show() waits for them."""
    # Largest picture size in pixels; smaller ones aren't enlarged past it.
    HEIGHT, WIDTH = 300, 356

    def __init__(self, master):
        """`_token` counts show() calls: an animation or a wait belonging to an older one stops."""
        super().__init__(master, bg=T.P["bg"], bd=0)
        self._token = 0

    def preload(self, first):
        """Prepare every tab's picture in the background, tab `first` (the one shown) first."""
        n = len(T.TAB_PICTURES)
        order = [first] + [j for j in range(n) if j != first]
        T.preload_pictures([T.TAB_PICTURES[j] for j in order if j < n], self.HEIGHT, self.WIDTH)

    def show(self, i, token=None):
        """Show tab `i`'s picture, or nothing when it has none. `token` is only passed by the wait for a pending
        picture.
        """
        if token is None:
            self._token += 1
            token = self._token
        elif token != self._token or not self.winfo_exists():
            return
        name = T.TAB_PICTURES[i] if i < len(T.TAB_PICTURES) else None
        res = T.tab_picture(name, self.HEIGHT, self.WIDTH) if name else None
        if res == "pending":        # still being prepared in the background: look again shortly
            self.config(image="")
            self.after(150, self.show, i, token)
            return
        if res and res[0] == "anim":
            self._play(res[1], 0, token)
            return
        img = res[1] if res else None
        self.config(image=img or "")
        self.image = img

    def _play(self, frames, k, token):
        """Show frame `k` of an animation and schedule the next. `frames` is [(image, milliseconds)]."""
        if token != self._token or not self.winfo_exists():
            return          # another tab was opened (or the window rebuilt): this animation stops
        if T.resizing[0]:           # the window is being resized: stand still, the layout needs the time
            self.after(120, self._play, frames, k, token)
            return
        img, ms = frames[k % len(frames)]
        if isinstance(img, T._LazyPhoto):   # each frame becomes a PhotoImage the first time it is shown
            img = img()
        self.config(image=img)
        self.image = img
        self.after(ms, self._play, frames, k + 1, token)
