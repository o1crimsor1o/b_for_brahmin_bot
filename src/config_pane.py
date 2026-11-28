"""
The Configuration tab: the game, Tesseract and Prefs.ini paths, UniMap (checked, installed on request or by itself
when its archive is already downloaded), the Player Resolution, a second game install, and the display colour.
Split out of ui.setup_main_app_window; the panel owns the variables and hands them in as ConfigVars.
"""
import os
import threading
import tkinter as tk
import webbrowser
from dataclasses import dataclass
from tkinter import messagebox

import custom_ini
import doctor
import resolution as res_mod
import theme as T
import unimap_install
from panel_widgets import CreateToolTip, Field
from settings import save_config_value
from window_place import keep_window_fitting

INI_TYPES = (("INI", "*.ini"), ("All", "*.*"))
LABEL_W = 17
NOTE_W = 520


@dataclass
class ConfigVars:
    """The Tk variables this tab edits (the Control Panel reads them when a bot starts)."""
    game: tk.StringVar
    tesseract: tk.StringVar
    prefs: tk.StringVar
    alt_game: tk.StringVar
    alt_prefs: tk.StringVar
    show_alt: tk.BooleanVar
    use_alt: tk.BooleanVar
    resolution: tk.StringVar
    res_options: list


class ConfigurationPane(T.Panel):
    """browse(var, filetypes=...) asks for a file; window_need["size"] is what the window must fit;
    on_colour(preset, accent=None) switches the display colour (the Control Panel rebuilds itself)."""

    def __init__(self, master, root, cfg, browse, window_need, on_colour):
        super().__init__(master, "Configuration", padx=12, pady=10)
        self.root, self.cfg, self.browse = root, cfg, browse
        self.window_need, self.on_colour = window_need, on_colour
        self._locked = False
        self._game_and_tools()
        self._unimap()
        T.rule(self.body, pady=(10, 8))
        self._ready()
        T.rule(self.body, pady=(10, 8))
        self._window()
        T.rule(self.body, pady=(10, 8))
        self._second_install()
        T.rule(self.body, pady=(10, 8))
        self._display_colour()

    def set_locked(self, locked):
        """Bot running: the resolution can't change (paths are read when a bot starts, so they stay editable)."""
        super().set_locked(locked)
        self._locked = locked
        self.refresh_custom()
        if str(self.res_menu.cget("state")) != ("disabled" if locked else "normal"):
            self.res_menu.config(state=tk.DISABLED if locked else tk.NORMAL)
        self.res_lock_note.config(text="Locked while the bot runs" if locked else "")

    def heading(self, text):
        T.label(self.body, text, role="body_b", anchor="w").pack(fill=tk.X, pady=(0, 6))

    # ------------------------------------------------ paths
    def _game_and_tools(self):
        cfg, body = self.cfg, self.body
        self.heading("Game and tools")
        Field(body, "Fallout76.exe", cfg.game, lambda: self.browse(cfg.game),
              "The game you play. Steam: .../steamapps/common/Fallout76/Fallout76.exe").pack(fill=tk.X, pady=3)
        Field(body, "Tesseract", cfg.tesseract, lambda: self.browse(cfg.tesseract, filetypes=(("All", "*"),)),
              "Tesseract OCR, which reads the screen. Usually /usr/bin/tesseract").pack(fill=tk.X, pady=3)
        Field(body, "Fallout76Prefs.ini", cfg.prefs, lambda: self.browse(cfg.prefs, filetypes=INI_TYPES),
              "In the Proton prefix: .../compatdata/1151340/pfx/drive_c/users/steamuser/Documents/My Games/"
              "Fallout 76. The bot sets its window size here.").pack(fill=tk.X, pady=3)

    # ------------------------------------------------ UniMap: "Walk to a scrap bench" needs it
    def _unimap(self):
        row = tk.Frame(self.body, bg=T.P["panel"])
        row.pack(fill=tk.X, pady=(3, 0))
        label = T.label(row, "UniMap", fg=T.P["text_dim"], width=LABEL_W, anchor="w")
        label.pack(side=tk.LEFT)
        self.unimap_status = T.label(row, "", role="body", anchor="w")
        self.unimap_status.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.unimap_buttons = (
            T.Button(row, "Install", command=self.install_unimap, small=True, height=26),
            T.Button(row, "Get it from Nexus", command=lambda: webbrowser.open(unimap_install.NEXUS_URL),
                     small=True, height=26))
        CreateToolTip(label, "Uni Map - Multi Map Extender (Nexus mod 1534): \"Walk to a scrap bench\" in the "
                             "Scrap Bot box uses it to open the in-game fast travel map. Not needed otherwise.")
        self.refresh_unimap()
        threading.Thread(target=self._auto_unimap, daemon=True).start()

    def refresh_unimap(self):
        st = unimap_install.status(self.cfg.game.get(), self.cfg.prefs.get())
        self.unimap_status.config(text=st.text, fg=(T.P["green"] if st.ok else T.P["accent"]))
        for b in self.unimap_buttons:
            b.pack_forget()
        if not st.ok:
            for b in self.unimap_buttons:
                b.pack(side=tk.LEFT, padx=(6, 0))
        return st

    def install_unimap(self):
        def work():
            ok, text = unimap_install.ensure(self.cfg.game.get(), self.cfg.prefs.get(), log=lambda m: None)
            self.root.after(0, lambda: (self.refresh_unimap(), messagebox.showinfo("UniMap", text) if ok
                                        else messagebox.showwarning("UniMap", text)))
        threading.Thread(target=work, daemon=True).start()

    def _auto_unimap(self):
        """Once at startup: an archive already sitting in Downloads or the app's mods folder (an earlier manual
        download) is installed without asking."""
        st = unimap_install.status(self.cfg.game.get(), self.cfg.prefs.get())
        if not st.ok and unimap_install.find_archive():
            ok, text = unimap_install.ensure(self.cfg.game.get(), self.cfg.prefs.get(), log=lambda m: None)
            self.root.after(0, self.refresh_unimap)
            if ok:
                print("UniMap: " + text)

    # ------------------------------------------------ ready to run: the game's Custom.ini, and the health check
    def _game_paths(self):
        """(Fallout76Prefs.ini, Fallout76.exe) the bot starts with: the second install's when it is in use."""
        cfg = self.cfg
        if cfg.use_alt.get() and cfg.show_alt.get():
            return cfg.alt_prefs.get(), cfg.alt_game.get()
        return cfg.prefs.get(), cfg.game.get()

    def _ready(self):
        body = self.body
        self.heading("Ready to run")
        row = tk.Frame(body, bg=T.P["panel"])
        row.pack(fill=tk.X, pady=3)
        label = T.label(row, "Custom.ini", fg=T.P["text_dim"], width=LABEL_W, anchor="w")
        label.pack(side=tk.LEFT)
        self.custom_status = T.label(row, "", role="body", anchor="w", justify="left", wraplength=NOTE_W - 160)
        self.custom_status.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.prep_btn = T.Button(row, "Prep game", command=self.toggle_prep, small=True, height=26, width=230)
        self.prep_btn.pack(side=tk.LEFT, padx=(6, 0))
        CreateToolTip(self.prep_btn, "Prep game: the game's Fallout76Custom.ini becomes the bot's (UniMap only); "
                                     "yours is kept as a backup first. Restore my Custom.ini: puts back exactly "
                                     "the file you had. The game reads it when it starts. Start does a Prep by "
                                     "itself; locked while a bot runs.")
        CreateToolTip(label, "The bot runs with [Archive] bInvalidateOlderFiles=1 and sResourceArchive2List="
                             "UniMap.ba2,UniMapSampleMap4K.ba2 in the game's Fallout76Custom.ini.")
        self.refresh_custom()

        hrow = tk.Frame(body, bg=T.P["panel"])
        hrow.pack(fill=tk.X, pady=(8, 0))
        self.health_btn = T.Button(hrow, "Check health", command=self.run_health, small=True, height=26)
        self.health_btn.pack(side=tk.LEFT)
        self.health_note = T.note(hrow, "The same checks as ./brahmin.sh --doctor. Nothing is changed.")
        self.health_note.pack(side=tk.LEFT, padx=(10, 0))
        self.health_box = tk.Frame(body, bg=T.P["panel"])
        self.health_box.pack(fill=tk.X, pady=(6, 0))

    def refresh_custom(self):
        st = custom_ini.state(*self._game_paths())
        self._custom = st
        self.custom_status.config(text=st.text, fg=T.P["green"] if st.kind == "prepped" else T.P["accent"])
        restoring = st.kind == "prepped"
        self.prep_btn.config(text="Restore my Custom.ini" if restoring else "Prep game")
        usable = not self._locked and st.kind != "unknown" and (st.can_restore or not restoring)
        self.prep_btn.config(state=tk.NORMAL if usable else tk.DISABLED)

    def toggle_prep(self):
        if self._locked:
            return
        prefs, exe = self._game_paths()
        try:
            if self._custom.kind == "prepped":
                ini, backup = custom_ini.restore(prefs, exe)
                done = (f"Restored from {os.path.basename(backup)}." if backup else
                        "Removed: there was no Custom.ini before Prep.")
            else:
                ini, backup, _ = custom_ini.prep(prefs, exe)
                done = "Prepped" + (f"; yours is kept as {os.path.basename(backup)}." if backup else ".")
        except (custom_ini.Refused, OSError) as e:
            messagebox.showwarning("Custom.ini", f"Nothing was changed: {e}")
            self.refresh_custom()
            return
        self.refresh_custom()
        self.refresh_unimap()
        self.custom_status.config(text=f"{self._custom.text}. {done}")

    def run_health(self):
        self.health_btn.config(state=tk.DISABLED)
        self.health_note.config(text="Checking ...")

        def work():
            found = doctor.results()
            self.root.after(0, self.show_health, found)
        threading.Thread(target=work, daemon=True).start()

    def show_health(self, found):
        if not self.winfo_exists():
            return
        for w in self.health_box.winfo_children():
            w.destroy()
        colour = {doctor.OK: T.P["green"], doctor.WARN: T.P["amber"], doctor.FAIL: T.P["red"]}
        for i, (title, status, msg) in enumerate(found):
            tk.Label(self.health_box, text=status, font=T.FONT["button_s"], bg=T.P["panel"], fg=colour[status],
                     width=5, anchor="w").grid(row=i, column=0, sticky="nw")
            T.label(self.health_box, title, role="body_b", anchor="w").grid(row=i, column=1, sticky="nw", padx=(0, 8))
            T.label(self.health_box, msg, role="small", fg=T.P["text_dim"], anchor="w", justify="left",
                    wraplength=NOTE_W - 120).grid(row=i, column=2, sticky="nw")
        bad = sum(s == doctor.FAIL for _, s, _ in found)
        warn = sum(s == doctor.WARN for _, s, _ in found)
        self.health_note.config(text="Ready to run." if not bad and not warn else
                                f"{bad} problem(s), {warn} warning(s)." if bad else f"{warn} warning(s): it can run.")
        self.health_btn.config(state=tk.NORMAL)
        self.refresh_custom()

    # ------------------------------------------------ the game window's size
    def _window(self):
        cfg, body = self.cfg, self.body
        bot_res = res_mod.format_res(*res_mod.BOT_RESOLUTION)
        self.heading("Window")
        row = tk.Frame(body, bg=T.P["panel"])
        row.pack(fill=tk.X, pady=3)
        T.label(row, "Player Resolution", fg=T.P["text_dim"], width=LABEL_W, anchor="w").pack(side=tk.LEFT)
        self.res_menu = T.Dropdown(row, cfg.resolution, cfg.res_options, width=20,
                                   command=lambda choice: save_config_value(
                                       "player_resolution", res_mod.parse_res(choice) and choice.split()[0]))
        self.res_menu.pack(side=tk.LEFT)
        CreateToolTip(self.res_menu, "The size the game window goes to when you switch away from Bot Resolution "
                                     f"({bot_res}). Locked while the bot runs.")
        self.res_lock_note = T.note(row, "")
        self.res_lock_note.pack(side=tk.LEFT, padx=(10, 0))
        T.note(body, f"The bot reads the screen at {bot_res}. F6 switches the open game between the two sizes "
                     "without a restart.", wraplength=NOTE_W).pack(fill=tk.X, pady=(4, 0))
        T.note(body, "Note: this only stretches the game window. It does not change the resolution the game renders "
                     "at (the game keeps drawing at its own setting, so a bigger window is not sharper).",
               wraplength=NOTE_W, fg=T.P["accent"]).pack(fill=tk.X, pady=(4, 0))

    # ------------------------------------------------ a second game install (Steam and Game Pass)
    def _second_install(self):
        cfg = self.cfg
        row = tk.Frame(self.body, bg=T.P["panel"])
        row.pack(fill=tk.X)
        self.secondary_frame = tk.Frame(self.body, bg=T.P["panel"])

        def toggle():
            if cfg.show_alt.get():
                self.secondary_frame.pack(fill=tk.X, pady=(6, 0), after=row)
                self.root.update_idletasks()     # the window grows if the opened section wouldn't fit
                keep_window_fitting(self.root, max(self.window_need["size"][0], self.root.winfo_reqwidth()),
                                    max(self.window_need["size"][1], self.root.winfo_reqheight()))
            else:
                self.secondary_frame.pack_forget()

        check = T.Check(row, text="Second game install (Steam and Game Pass)", variable=cfg.show_alt,
                        command=toggle)
        check.pack(side=tk.LEFT)
        CreateToolTip(check, "Set up a second Fallout 76 executable, for example to run both the Steam and the "
                             "Game Pass version.")
        Field(self.secondary_frame, "Alt Fallout76.exe", cfg.alt_game, lambda: self.browse(cfg.alt_game)).pack(
            fill=tk.X, pady=3)
        Field(self.secondary_frame, "Alt Prefs.ini", cfg.alt_prefs,
              lambda: self.browse(cfg.alt_prefs, filetypes=INI_TYPES)).pack(fill=tk.X, pady=3)
        use_row = tk.Frame(self.secondary_frame, bg=T.P["panel"])
        use_row.pack(fill=tk.X, pady=(4, 0))
        T.Check(use_row, text="Use the second install instead of the first", variable=cfg.use_alt).pack(
            side=tk.LEFT)

    # ------------------------------------------------ display colour: a preset, or your own from R / G / B
    def _display_colour(self):
        body = self.body
        self.heading("Display colour")
        chips = tk.Frame(body, bg=T.P["panel"])
        chips.pack(fill=tk.X)
        for name, accent in T.PRESETS:
            self._chip(chips, name, accent)

        custom = tk.Frame(body, bg=T.P["panel"])
        custom.pack(fill=tk.X, pady=(8, 0))
        start = T.current["accent"] or T.BRAHMIN["accent"]
        rgb = list(T._rgb(start))
        swatch = tk.Canvas(custom, width=46, height=46, highlightthickness=1, highlightbackground=T.P["line"], bd=0,
                           bg=start)
        swatch.pack(side=tk.LEFT, padx=(0, 12))
        sliders = tk.Frame(custom, bg=T.P["panel"])
        sliders.pack(side=tk.LEFT)

        def preview(i, value):
            rgb[i] = value
            swatch.config(bg="#%02x%02x%02x" % tuple(rgb))

        for i, (ch, col) in enumerate((("R", "#E4573F"), ("G", "#5FD068"), ("B", "#3D8BFF"))):
            r = tk.Frame(sliders, bg=T.P["panel"])
            r.pack(fill=tk.X)
            T.label(r, ch, role="small", fg=T.P["text_dim"], width=2).pack(side=tk.LEFT)
            T.Slider(r, rgb[i], command=lambda value, i=i: preview(i, value),
                     colour=col if not T.is_monochrome() else T.P["accent"]).pack(side=tk.LEFT)
        T.Button(custom, "Use this colour", small=True, height=26,
                 command=lambda: self.on_colour("Custom", "#%02x%02x%02x" % tuple(rgb))).pack(
            side=tk.LEFT, padx=(14, 0))
        T.note(body, "Every colour but Brahmin turns the whole panel, its pictures included, into that one colour, "
                     "like the Pip-Boy screen.", wraplength=NOTE_W).pack(fill=tk.X, pady=(6, 0))

    def _chip(self, chips, name, accent):
        sel = T.current["preset"] == name
        bg = T.P["accent"] if sel else T.P["panel_hi"]
        chip = tk.Frame(chips, bg=bg, cursor="hand2", padx=8, pady=4)
        chip.pack(side=tk.LEFT, padx=(0, 6))
        sw = tk.Canvas(chip, width=12, height=12, highlightthickness=0, bd=0, bg=bg)
        sw.pack(side=tk.LEFT)
        if accent is None:     # Brahmin: pink on berry
            sw.create_rectangle(0, 0, 12, 12, fill=T.BRAHMIN["band"], outline="")
            sw.create_rectangle(3, 3, 9, 9, fill=T.BRAHMIN["accent"], outline="")
        else:
            sw.create_rectangle(0, 0, 12, 12, fill=accent, outline="")
        lbl = tk.Label(chip, text=name, font=T.FONT["button_s"], bg=bg, fg=T.P["ink"] if sel else T.P["text"],
                       padx=5)
        lbl.pack(side=tk.LEFT)
        for w in (chip, sw, lbl):
            w.bind("<Button-1>", lambda e, n=name: self.on_colour(n))
