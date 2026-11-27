"""
"Your John has been updated" window for Vault Dwellers.

  * Shows the changelog for every version since the one this John was on.
  * Timed (SHOW_S seconds). It never blocks anything: no modal grab, no focus steal (the game keeps the keyboard, so
    the bot's keys still go to the game), and it sits on the Control Panel, not over the game.
  * Not answered in time = the Dweller is away: it closes, and comes back at the next REAL keyboard / mouse use
    (the bot's own input is ignored), again and again until they press OK. OK is remembered across restarts.

    prompt = UpdatePrompt(root, VERSION, bot_running=lambda: ..., quiet=edition.is_overseer())
    prompt.start()
"""
import sys
import time
import tkinter as tk

import human_input
import theme as T
import update_notice

SHOW_S = 60
TICK_MS = 500
RESHOW_GRACE_S = 1.0          # input right as the window closes isn't "coming back"
IS_WIN = sys.platform == "win32"


def _no_activate(win):
    """Windows: a window that is shown without taking the keyboard focus from the game."""
    if not IS_WIN:
        return
    try:
        import ctypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetParent.argtypes = [ctypes.c_void_p]
        user32.GetParent.restype = ctypes.c_void_p
        user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
        win.update_idletasks()
        hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
        ex = user32.GetWindowLongW(hwnd, -20)
        user32.SetWindowLongW(hwnd, -20, ex | 0x08000000 | 0x00000080)    # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
    except Exception:
        pass


class UpdatePrompt:
    def __init__(self, root, version, bot_running=None, quiet=False, root_dir=None):
        self.root, self.version = root, str(version)
        self.bot_running = bot_running or (lambda: False)
        self.quiet = quiet
        self.root_dir = root_dir
        self.win = None
        self.deadline = 0.0
        self.closed_at = None          # set when a showing went unanswered: waiting for a person to come back
        self.shows = 0
        self.notice = None
        self._count = None

    # ------------------------------------------------------------------ life cycle
    def start(self):
        try:
            self.notice = update_notice.sync(self.version, self.root_dir, quiet=self.quiet)
        except Exception:
            self.notice = None
        if not self.notice:
            return False
        human_input.start()
        self._show()
        self.root.after(TICK_MS, self._tick)
        return True

    def _tick(self):
        try:
            if not self.root.winfo_exists():
                return
        except Exception:
            return
        try:
            if self.notice is None:
                return                                    # answered: nothing more, ever
            now = time.time()
            if self.win is not None:
                left = int(round(self.deadline - now))
                if left <= 0:
                    self._close(answered=False)
                elif self._count is not None and left != self._count_value:
                    self._count_value = left
                    self._count.config(text=f"Closes in {left}s. If you're away, it comes back when you next use the "
                                            "keyboard or mouse.")
            elif self.closed_at is not None and self._person_is_back(now):
                self._show()
        except Exception:
            pass
        self.root.after(TICK_MS, self._tick)

    def _person_is_back(self, now):
        if human_input.running():
            return human_input.last_human() > self.closed_at + RESHOW_GRACE_S
        # no hooks: the pointer only, and only while the bot isn't running (it moves the pointer itself)
        if not self.bot_running():
            try:
                human_input.poll_pointer(self.root.winfo_pointerxy())
            except Exception:
                pass
            return human_input.last_human() > self.closed_at + RESHOW_GRACE_S
        return False

    # ------------------------------------------------------------------ the window
    def _show(self):
        notice = update_notice.pending(self.root_dir) or self.notice
        if not notice:
            self.notice = None
            return
        self.notice = notice
        self.closed_at = None
        self.shows += 1
        head, body = update_notice.text(notice)
        P = T.P
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.title("John76 updated")
        win.configure(bg=P["panel"], highlightthickness=1, highlightbackground=P["gold_dim"])
        try:
            T.set_icon(win)
        except Exception:
            pass
        win.resizable(False, False)
        tk.Label(win, text=head, font=T.FONT.get("body_b"), bg=P["panel"], fg=P["gold"], anchor="w", justify="left",
                 wraplength=470).pack(fill="x", padx=16, pady=(14, 6))
        wrapped = sum(max(1, -(-len(ln) // 62)) for ln in body.split("\n"))     # lines once long ones wrap
        shown = min(20, wrapped + 1)
        holder = tk.Frame(win, bg=P["panel"])
        holder.pack(fill="both", padx=16)
        box = tk.Text(holder, width=62, height=shown, wrap="word", bg=P["field"], fg=P["cream"],
                      relief="flat", bd=0, highlightthickness=0, font=T.FONT.get("small"), padx=8, pady=6)
        box.insert("1.0", body)
        box.config(state="disabled")
        box.pack(side="left", fill="both")
        if wrapped + 1 > shown:                                  # longer than the window: scroll it
            bar = tk.Scrollbar(holder, command=box.yview)
            box.config(yscrollcommand=bar.set)
            bar.pack(side="right", fill="y")
        self._count = tk.Label(win, text="", font=T.FONT.get("small"), bg=P["panel"], fg=P["cream_dim"],
                               anchor="w", justify="left", wraplength=470)
        self._count.pack(fill="x", padx=16, pady=(8, 0))
        self._count_value = None
        tk.Button(win, text="OK", command=self.ack, font=T.FONT.get("body_b"), bg=P["gold"], fg=P["panel"],
                  activebackground=P["gold_hi"], activeforeground=P["panel"], relief="flat", bd=0, padx=26, pady=4,
                  cursor="hand2").pack(pady=(10, 14))
        win.protocol("WM_DELETE_WINDOW", self.ack)
        _no_activate(win)
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        try:
            rx, ry, rw, rh = (self.root.winfo_rootx(), self.root.winfo_rooty(),
                              self.root.winfo_width(), self.root.winfo_height())
            if rw < 200 or self.root.state() in ("withdrawn", "iconic"):
                raise ValueError
            x, y = rx + (rw - w) // 2, ry + (rh - h) // 3          # over the Control Panel, not over the game
        except Exception:
            x, y = (win.winfo_screenwidth() - w) // 2, (win.winfo_screenheight() - h) // 3
        x = max(0, min(x, win.winfo_screenwidth() - w))
        y = max(0, min(y, win.winfo_screenheight() - h))
        win.geometry(f"+{x}+{y}")
        try:
            win.attributes("-topmost", True)
        except tk.TclError:
            pass
        win.deiconify()
        self.win = win
        self.deadline = time.time() + SHOW_S

    def _close(self, answered):
        win, self.win = self.win, None
        try:
            if win is not None:
                win.destroy()
        except Exception:
            pass
        self._count = None
        if not answered:
            self.closed_at = time.time()            # away: wait for a real key / mouse movement

    def ack(self):
        """OK: remembered for good (until the next update)."""
        try:
            update_notice.ack(self.root_dir)
        except Exception:
            pass
        self.notice = None
        self._close(answered=True)


STANDBY_S = 10


def standby(root, version, seconds=STANDBY_S):
    """
    'PLEASE STAND BY - JOHN IS UPDATING': shown when an update was written and John has to restart. Returns when OK is
    pressed or after `seconds`, whichever comes first (so it can never wait on someone who walked away). Blocking, but
    it keeps the Tk event loop turning.
    """
    P = T.P
    done = {"v": False}
    win = tk.Toplevel(root)
    win.title("John76 is updating")
    win.configure(bg=P["panel"], highlightthickness=1, highlightbackground=P["gold_dim"])
    try:
        T.set_icon(win)
    except Exception:
        pass
    win.resizable(False, False)
    tk.Label(win, text="PLEASE STAND BY - JOHN IS UPDATING", font=T.FONT.get("body_b"), bg=P["panel"], fg=P["gold"],
             padx=22, pady=14).pack()
    left = tk.Label(win, text="", font=T.FONT.get("small"), bg=P["panel"], fg=P["cream"], wraplength=420, justify="center")
    left.pack(padx=22)
    tk.Button(win, text="OK", command=lambda: done.update(v=True), font=T.FONT.get("body_b"), bg=P["gold"],
              fg=P["panel"], activebackground=P["gold_hi"], activeforeground=P["panel"], relief="flat", bd=0,
              padx=26, pady=4, cursor="hand2").pack(pady=(10, 16))
    win.protocol("WM_DELETE_WINDOW", lambda: done.update(v=True))
    win.update_idletasks()
    w, h = win.winfo_reqwidth(), win.winfo_reqheight()
    win.geometry(f"+{(win.winfo_screenwidth() - w) // 2}+{(win.winfo_screenheight() - h) // 3}")
    try:
        win.attributes("-topmost", True)
    except tk.TclError:
        pass
    end = time.time() + seconds
    last = None
    while not done["v"] and time.time() < end:
        n = max(0, int(round(end - time.time())))
        if n != last:
            last = n
            left.config(text=f"John76 will restart in {n}s or if you press OK.\n"
                             "If you don't, only John can judge us.")
        try:
            root.update()
        except tk.TclError:
            break
        time.sleep(0.05)
    try:
        win.destroy()
    except tk.TclError:
        pass
