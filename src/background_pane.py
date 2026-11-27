"""
Background Mode section of the Configuration tab: run the bot on the game WINDOW so you can keep using the PC.

    sec = BackgroundSection(parent, settings=load_config().get("background"), on_change=save_fn)
    sec.watch(lambda: bot_is_running())    # locked while the bot runs (it reads these when it starts)
    sec.get_settings()                     # gamewin.DEFAULTS keys, handed to main() / scrap_main()

  Run in the background   on = the bot captures the game window itself (works behind other windows) and never
                          takes your focus except, with Borrow, for the moment it presses something.
  Input                   always: borrow the focus while you're idle (see gamewin.py)
  Idle before borrowing   how long you must have left the keyboard and mouse alone before the game gets focus
  Keep game behind        after a borrow the game window goes back behind your windows
  Game area               Pick area: drag a 1280x800 frame to where the game should sit (any monitor)
  Game window             Pick window: click the game window (a renamed window / second install)
  Test                    shows what the bot sees right now, with the game covered or not
"""
import ctypes
import sys
try:
    import ctypes.wintypes   # POINT (Pick window)
except Exception:            # not on Windows
    pass
import threading
import tkinter as tk

import gamewin
import resolution as res_mod
import theme as T

P = T.P
IDLE_CHOICES = ["1 s", "2 s", "3 s", "5 s", "10 s", "15 s", "20 s", "30 s"]
LABEL_W = 17


def _virtual_screen():
    """(left, top, right, bottom) of all monitors together."""
    try:
        m = ctypes.windll.user32.GetSystemMetrics
        x, y = m(76), m(77)
        return x, y, x + m(78), y + m(79)
    except Exception:
        return 0, 0, 1920, 1080


def apply_to_resolution(settings):
    """resolution.py (Start / F6) puts Bot Resolution where Background Mode wants it."""
    s = settings or {}
    if s.get("enabled"):
        a = s.get("area")
        res_mod.set_bot_position((a["x"], a["y"]) if isinstance(a, dict) and "x" in a else None)
        res_mod.set_window_titles(s.get("window_title") or "")
    else:
        res_mod.set_bot_position((0, 0))
        res_mod.set_window_titles("")


class BackgroundSection(tk.Frame):
    def __init__(self, master, settings=None, on_change=None):
        super().__init__(master, bg=P["panel"])
        self.on_change = on_change
        s = dict(gamewin.DEFAULTS)
        s.update({k: v for k, v in (settings or {}).items() if k in gamewin.DEFAULTS})
        self.s = s
        self._widgets = []
        self._locked = None

        T.label(self, "Background Mode", role="body_b", anchor="w").pack(fill=tk.X, pady=(0, 6))
        self.enabled_var = tk.BooleanVar(value=bool(s["enabled"]))
        c = T.Check(self, text="Run in the background (keep using your PC while the bot plays)",
                    variable=self.enabled_var, command=self._changed)
        c.pack(anchor="w")
        self._widgets.append(c)

        T.note(self, "The game gets the focus only while you're idle; move the mouse or press a key and it steps "
                     "aside (like Alt+Tab) with your cursor free to leave its window. Back after the idle time.",
               wraplength=520).pack(fill=tk.X, pady=(2, 4))

        # Idle seconds
        row = self._row("Idle before the bot plays")
        idle = f"{int(round(float(s['idle_seconds'] or 10)))} s"
        self.idle_var = tk.StringVar(value=idle if idle in IDLE_CHOICES else "10 s")
        d = T.Dropdown(row, self.idle_var, IDLE_CHOICES, width=6, command=lambda v: self._changed())
        d.pack(side=tk.LEFT)
        self._widgets.append(d)
        self.behind_var = tk.BooleanVar(value=bool(s["keep_behind"]))
        c = T.Check(row, text="Keep the game behind my windows", variable=self.behind_var, command=self._changed)
        c.pack(side=tk.LEFT, padx=(14, 0))
        self._widgets.append(c)

        # Area
        row = self._row("Game area")
        self.area_lbl = T.note(row, "", width=22)
        self.area_lbl.pack(side=tk.LEFT)
        b = T.Button(row, "Pick area", command=self.pick_area, small=True, height=24)
        b.pack(side=tk.LEFT, padx=(6, 0))
        self._widgets.append(b)
        b = T.Button(row, "Clear", command=self.clear_area, small=True, height=24, kind="ghost")
        b.pack(side=tk.LEFT, padx=(4, 0))
        self._widgets.append(b)

        # Window
        row = self._row("Game window")
        self.win_lbl = T.note(row, "", width=22)
        self.win_lbl.pack(side=tk.LEFT)
        b = T.Button(row, "Pick window", command=self.pick_window, small=True, height=24)
        b.pack(side=tk.LEFT, padx=(6, 0))
        self._widgets.append(b)
        b = T.Button(row, "Default", command=self.clear_window, small=True, height=24, kind="ghost")
        b.pack(side=tk.LEFT, padx=(4, 0))
        self._widgets.append(b)

        row = tk.Frame(self, bg=P["panel"])
        row.pack(fill=tk.X, pady=(6, 0))
        b = T.Button(row, "Test: what the bot sees", command=self.test, small=True, height=26)
        b.pack(side=tk.LEFT)
        self.status = T.note(row, "", wraplength=330)
        self.status.pack(side=tk.LEFT, padx=(10, 0))

        T.note(self, "Auto sends one key straight to the game window when the bot is in game: if the game reacts, "
                     "your keyboard focus is never touched. If not, the game borrows focus only after you've been "
                     "idle, gives it straight back, and your first key or click always takes it back. Don't "
                     "minimize the game (a minimized game stops drawing); let it sit behind your windows or in "
                     "its own area / monitor.", wraplength=520).pack(fill=tk.X, pady=(6, 0))
        self._refresh_labels()
        apply_to_resolution(self.get_settings())

    # ------------------------------------------------------------ layout helpers
    def _row(self, label):
        row = tk.Frame(self, bg=P["panel"])
        row.pack(fill=tk.X, pady=3)
        T.label(row, label, fg=P["cream_dim"], width=LABEL_W, anchor="w").pack(side=tk.LEFT)
        return row

    def _refresh_labels(self):
        a = self.s.get("area")
        self.area_lbl.config(text=f"{a['x']}, {a['y']} (1280x800)" if isinstance(a, dict) else "where it is now")
        t = self.s.get("window_title")
        self.win_lbl.config(text=(f"{t}" + (f" ({self.s.get('window_exe')})" if self.s.get("window_exe") else ""))
                            if t else "Fallout76 / Project76")

    # ------------------------------------------------------------ settings
    def get_settings(self):
        try:
            idle = float(self.idle_var.get().split()[0])
        except (ValueError, IndexError):
            idle = 10.0
        out = dict(self.s)
        out.update(enabled=bool(self.enabled_var.get()), input="borrow", idle_seconds=idle,
                   keep_behind=bool(self.behind_var.get()))
        return out

    def _changed(self):
        self.s = self.get_settings()
        apply_to_resolution(self.s)
        self._refresh_labels()
        if self.on_change:
            self.on_change(self.s)

    def watch(self, is_running, interval_ms=300):
        def tick():
            if not self.winfo_exists():
                return
            locked = bool(is_running())
            if locked != self._locked:
                self._locked = locked
                for w in self._widgets:
                    try:
                        w.config(state=tk.DISABLED if locked else tk.NORMAL)
                    except tk.TclError:
                        pass
            self.after(interval_ms, tick)
        tick()

    def _say(self, text):
        try:
            self.status.config(text=text)
        except tk.TclError:
            pass

    # ------------------------------------------------------------ Pick area
    def pick_area(self):
        if sys.platform != "win32":
            self._say("Picking an area needs Windows.")
            return
        w, h = gamewin.BOT_SIZE
        a = self.s.get("area")
        hwnd = gamewin.find_window()
        if isinstance(a, dict):
            x, y = int(a["x"]), int(a["y"])
        elif hwnd:
            x, y, _, _ = gamewin.client_rect(hwnd)
        else:
            x, y = 0, 0
        vl, vt, vr, vb = _virtual_screen()
        top = tk.Toplevel(self)
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        try:
            top.attributes("-alpha", 0.55)
        except tk.TclError:
            pass
        cv = tk.Canvas(top, width=w, height=h, bg=P["bg"], highlightthickness=0, cursor="fleur")
        cv.pack()
        cv.create_rectangle(2, 2, w - 3, h - 3, outline=P["gold"], width=4)
        cv.create_text(w // 2, h // 2 - 30, text="GAME AREA  (1280 x 800)", fill=P["gold"], font=T.FONT["h"])
        cv.create_text(w // 2, h // 2 + 10, fill=P["cream"], font=T.FONT["body"],
                       text="Drag this frame to where the game should sit (any monitor).\n"
                            "Arrow keys nudge it (Shift = 10 px).   Enter = OK   Esc = cancel")
        pos = {"x": x, "y": y, "dx": 0, "dy": 0}

        def place():
            pos["x"] = max(vl, min(vr - w, pos["x"]))
            pos["y"] = max(vt, min(vb - h, pos["y"]))
            top.geometry(f"{w}x{h}+{pos['x']}+{pos['y']}")
            cv.delete("pos")
            cv.create_text(w // 2, h // 2 + 60, text=f"{pos['x']}, {pos['y']}", fill=P["cream_dim"],
                           font=T.FONT["body_b"], tags="pos")

        def press(e):
            pos["dx"], pos["dy"] = e.x_root - pos["x"], e.y_root - pos["y"]

        def drag(e):
            pos["x"], pos["y"] = e.x_root - pos["dx"], e.y_root - pos["dy"]
            place()

        def nudge(dx, dy, e):
            step = 10 if (e.state & 0x1) else 1
            pos["x"] += dx * step
            pos["y"] += dy * step
            place()

        def done(ok):
            top.destroy()
            if not ok:
                return
            self.s["area"] = {"x": int(pos["x"]), "y": int(pos["y"])}
            self._changed()
            msg = f"Game area set to {pos['x']}, {pos['y']}."
            if self.enabled_var.get() and gamewin.find_window():
                ok2, m = res_mod.switch_to_bot()
                msg += " The game window moved there." if ok2 else f" {m}"
            self._say(msg)

        cv.bind("<ButtonPress-1>", press)
        cv.bind("<B1-Motion>", drag)
        for key, d in (("Left", (-1, 0)), ("Right", (1, 0)), ("Up", (0, -1)), ("Down", (0, 1))):
            top.bind(f"<{key}>", lambda e, d=d: nudge(*d, e))
        top.bind("<Return>", lambda e: done(True))
        top.bind("<Escape>", lambda e: done(False))
        place()
        top.focus_force()

    def clear_area(self):
        self.s["area"] = None
        self._changed()
        self._say("No area: the game window stays wherever it is.")

    # ------------------------------------------------------------ Pick window
    def pick_window(self):
        if sys.platform != "win32":
            self._say("Picking a window needs Windows.")
            return
        self._say("Click the game window now (5 s)...")
        me = self.winfo_toplevel().winfo_id()
        user32 = ctypes.windll.user32
        state = {"n": 0, "was_down": bool(user32.GetAsyncKeyState(0x01) & 0x8000)}

        def poll():
            state["n"] += 1
            down = bool(user32.GetAsyncKeyState(0x01) & 0x8000)
            if down and not state["was_down"]:
                pt = ctypes.wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                hwnd = gamewin.window_at(pt.x, pt.y)
                if hwnd and hwnd != user32.GetAncestor(me, 2):
                    title, exe = gamewin.window_title(hwnd), gamewin.window_exe(hwnd)
                    if title.strip():
                        self.s["window_title"], self.s["window_exe"] = title, exe
                        self._changed()
                        self._say(f"Game window: {title}" + (f" ({exe})" if exe else ""))
                        return
            state["was_down"] = down
            if state["n"] < 100:
                self.after(50, poll)
            else:
                self._say("No window picked.")
        self.after(150, poll)

    def clear_window(self):
        self.s["window_title"], self.s["window_exe"] = "", ""
        self._changed()
        self._say("Game window: Fallout76 / Project76.")

    # ------------------------------------------------------------ Test
    def test(self):
        self._say("Capturing the game window...")
        cfg = dict(self.get_settings(), enabled=True)
        out = {}

        def work():
            try:
                out["r"] = gamewin.test_capture(cfg)
            except Exception as e:
                out["r"] = (False, f"Test failed: {e}", None)

        def wait():
            if "r" not in out:
                self.after(100, wait)
                return
            ok, msg, img = out["r"]
            self._say(msg)
            if img is not None:
                self._show(img, msg, ok)
        threading.Thread(target=work, daemon=True).start()
        self.after(100, wait)

    def _show(self, img, msg, ok):
        try:
            from PIL import ImageTk
        except Exception:
            return
        top = tk.Toplevel(self)
        top.title("What the bot sees")
        top.configure(bg=P["bg"])
        pic = img.copy()
        pic.thumbnail((800, 500))
        photo = ImageTk.PhotoImage(pic)
        lbl = tk.Label(top, image=photo, bg=P["bg"])
        lbl.image = photo
        lbl.pack(padx=10, pady=(10, 6))
        T.note(top, msg, wraplength=780, fg=P["cream"] if ok else P["red"]).pack(fill=tk.X, padx=10, pady=(0, 10))
        T.Button(top, "Close", command=top.destroy, small=True, height=26).pack(pady=(0, 10))
