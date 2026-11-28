"""
The Configuration tab: the game, Tesseract and Prefs.ini paths, UniMap (checked, installed on request or by itself
when its archive is already downloaded), the Player Resolution, a second game install, and the display colour.
Split out of ui.setup_main_app_window; the panel owns the variables and hands them in as ConfigVars.
"""
import threading
import tkinter as tk
import webbrowser
from dataclasses import dataclass
from tkinter import messagebox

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
        self._game_and_tools()
        self._unimap()
        T.rule(self.body, pady=(10, 8))
        self._window()
        T.rule(self.body, pady=(10, 8))
        self._second_install()
        T.rule(self.body, pady=(10, 8))
        self._display_colour()

    def set_locked(self, locked):
        """Bot running: the resolution can't change (paths are read when a bot starts, so they stay editable)."""
        super().set_locked(locked)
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
        label = T.label(row, "UniMap: checking ...", fg=T.P["cream_dim"], width=LABEL_W, anchor="w")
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
        self.unimap_status.config(text=st.text, fg=(T.P["green"] if st.ok else T.P["gold"]))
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

    # ------------------------------------------------ the game window's size
    def _window(self):
        cfg, body = self.cfg, self.body
        bot_res = res_mod.format_res(*res_mod.BOT_RESOLUTION)
        self.heading("Window")
        row = tk.Frame(body, bg=T.P["panel"])
        row.pack(fill=tk.X, pady=3)
        T.label(row, "Player Resolution", fg=T.P["cream_dim"], width=LABEL_W, anchor="w").pack(side=tk.LEFT)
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
               wraplength=NOTE_W, fg=T.P["gold"]).pack(fill=tk.X, pady=(4, 0))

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
        start = T.current["accent"] or T.VAULT_TEC["gold"]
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
            T.label(r, ch, role="small", fg=T.P["cream_dim"], width=2).pack(side=tk.LEFT)
            T.Slider(r, rgb[i], command=lambda value, i=i: preview(i, value),
                     colour=col if not T.is_monochrome() else T.P["gold"]).pack(side=tk.LEFT)
        T.Button(custom, "Use this colour", small=True, height=26,
                 command=lambda: self.on_colour("Custom", "#%02x%02x%02x" % tuple(rgb))).pack(
            side=tk.LEFT, padx=(14, 0))
        T.note(body, "Every colour but Vault-Tec turns the whole panel, its pictures included, into that one colour, "
                     "like the Pip-Boy screen.", wraplength=NOTE_W).pack(fill=tk.X, pady=(6, 0))

    def _chip(self, chips, name, accent):
        sel = T.current["preset"] == name
        bg = T.P["gold"] if sel else T.P["panel_hi"]
        chip = tk.Frame(chips, bg=bg, cursor="hand2", padx=8, pady=4)
        chip.pack(side=tk.LEFT, padx=(0, 6))
        sw = tk.Canvas(chip, width=12, height=12, highlightthickness=0, bd=0, bg=bg)
        sw.pack(side=tk.LEFT)
        if accent is None:     # Vault-Tec: blue and gold
            sw.create_rectangle(0, 0, 12, 12, fill=T.VAULT_TEC["blue_band"], outline="")
            sw.create_rectangle(3, 3, 9, 9, fill=T.VAULT_TEC["gold"], outline="")
        else:
            sw.create_rectangle(0, 0, 12, 12, fill=accent, outline="")
        lbl = tk.Label(chip, text=name, font=T.FONT["button_s"], bg=bg, fg=T.P["ink"] if sel else T.P["cream"],
                       padx=5)
        lbl.pack(side=tk.LEFT)
        for w in (chip, sw, lbl):
            w.bind("<Button-1>", lambda e, n=name: self.on_colour(n))
