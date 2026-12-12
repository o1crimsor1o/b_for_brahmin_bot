"""
The self-destruct warning: the game is running but the bot can't get its window in front. Before the game client
is restarted (closed and opened again), this pops up with a countdown, so a player who is just using another window
can stop it.

    import self_destruct
    self_destruct.countdown(30, focused=game_is_foreground, paused=pause_control.is_paused)
        -> "restart" | "stopped" | "focused" | "paused"

  restart  the countdown ran out: restart the game client
  stopped  NOOOO! was pressed: don't restart (the player clicks the game window)
  focused  the game window came to the front during the countdown: carry on
  paused   the bot is paused (F7), or was paused during the countdown: never restart a paused bot's game

Runs in the bot's own process (its own little Tk window, always on top). Without Tk it just waits out the countdown,
still watching for the game window.
"""
import time

import theme as T

# The warning's texts: heading, main lines, small print.
TITLE = "THE BRAHMIN IS SELF DESTRUCTING"
LINES = ("PRESS NOOOO! TO STOP AND CLICK THE GAME WINDOW.",
         "IF YOU DON'T, THE BRAHMIN WILL REBIRTH THE 76 UNIVERSE!!!!")
SMALL = "(the game client is closed and started again)"

# The Brahmin surfaces and text with theme.ALARM's red: the same in every display colour, it is an alarm.
BG, PANEL, TEXT, TEXT_DIM, INK = (T.BRAHMIN[k] for k in ("bg", "panel", "text", "text_dim", "ink"))
RED, RED_HI, RED_DIM, RED_TEXT = (T.ALARM[k] for k in ("red", "red_hi", "red_dim", "red_text"))


def countdown(seconds=30, focused=None, poll=0.25, paused=None):
    """Show the warning for `seconds` and return how it ended (see the module docstring for the four results).

    focused() returns True when the game window is in front, paused() while the bot is paused; both are checked every
    `poll` seconds. Blocks until it is over. Without a display it waits silently.
    """
    focused = focused or (lambda: False)
    paused = paused or (lambda: False)
    if _safe(paused):
        return "paused"
    try:
        return _window(seconds, focused, poll, paused)
    except Exception:
        end = time.time() + seconds          # no Tk (or no display): wait it out, still watching the game window
        while time.time() < end:
            if _safe(paused):
                return "paused"
            if _safe(focused):
                return "focused"
            time.sleep(poll)
        return "restart"


def _safe(fn):
    """fn() as a bool; one that raises counts as False, so a broken check can't end the countdown."""
    try:
        return bool(fn())
    except Exception:
        return False


def _font(root, families, size, weight="bold"):
    """The first installed font of `families`, or Tk's default one, at `size`."""
    from tkinter import font as tkfont
    have = {f.lower(): f for f in tkfont.families(root)}
    for fam in families:
        if fam.lower() in have:
            return tkfont.Font(root=root, family=have[fam.lower()], size=size, weight=weight)
    return tkfont.Font(root=root, size=size, weight=weight)


def _window(seconds, focused, poll, paused):
    """Show the Tk window and run it to the end. Returns countdown()'s result; raises TclError without a display."""
    import tkinter as tk
    root = tk.Tk()
    root.title("B FOR BRAHMIN BOT")
    root.configure(bg=BG)
    root.attributes("-topmost", True)
    root.resizable(False, False)
    display = T._FAMILIES["display"]
    big = _font(root, display, 26)
    head = _font(root, display, 15)
    body = _font(root, display, 12)
    small = _font(root, display, 9, "normal")
    clock = _font(root, display, 64)
    result = {"value": "restart"}
    end = time.time() + seconds

    frame = tk.Frame(root, bg=PANEL, highlightthickness=2, highlightbackground=RED)
    frame.pack(fill="both", expand=True, padx=10, pady=10)
    band = tk.Frame(frame, bg=RED)
    band.pack(fill="x")
    title = tk.Label(band, text=f"⚠  {TITLE}  ⚠", font=head, bg=RED, fg=INK, padx=14, pady=8)
    title.pack()
    num = tk.Label(frame, text=str(seconds), font=clock, bg=PANEL, fg=RED)
    num.pack(pady=(10, 0))
    tk.Label(frame, text="SECONDS", font=small, bg=PANEL, fg=RED_TEXT).pack()
    for i, line in enumerate(LINES):
        tk.Label(frame, text=line, font=body, bg=PANEL, fg=TEXT, padx=18).pack(pady=(10 if i == 0 else 2, 0))
    tk.Label(frame, text=SMALL, font=small, bg=PANEL, fg=TEXT_DIM).pack(pady=(4, 0))

    def stop(_e=None):
        """The player wants the game left alone."""
        result["value"] = "stopped"
        root.destroy()

    btn = tk.Label(frame, text="NOOOO!", font=big, bg=RED, fg=INK, padx=36, pady=6, cursor="hand2")
    btn.pack(pady=(14, 16))
    btn.bind("<Button-1>", stop)
    btn.bind("<Enter>", lambda e: btn.config(bg=RED_HI))
    btn.bind("<Leave>", lambda e: btn.config(bg=RED))
    for key in ("<Return>", "<space>", "<Escape>"):
        root.bind(key, stop)
    root.protocol("WM_DELETE_WINDOW", stop)       # closing the warning stops it too

    root.update_idletasks()
    w, h = root.winfo_reqwidth(), root.winfo_reqheight()
    root.geometry(f"+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 3}")
    tick = {"n": 0}

    def update():
        """One tick: look for a reason to stop, else redraw the seconds and come back in `poll` seconds."""
        if not root.winfo_exists():
            return
        if _safe(paused):
            result["value"] = "paused"
            root.destroy()
            return
        if _safe(focused):
            result["value"] = "focused"
            root.destroy()
            return
        left = end - time.time()
        if left <= 0:
            result["value"] = "restart"
            root.destroy()
            return
        tick["n"] += 1
        num.config(text=str(int(left + 0.999)))
        flash = tick["n"] % 4 < 2                 # the band and the numbers blink, about once a second
        band.config(bg=RED if flash else RED_DIM)
        title.config(bg=RED if flash else RED_DIM, fg=INK if flash else TEXT)
        num.config(fg=RED if flash else TEXT)
        root.after(int(poll * 1000), update)

    root.after(int(poll * 1000), update)
    root.lift()
    root.mainloop()
    return result["value"]


if __name__ == "__main__":     # try it:  python self_destruct.py
    print(countdown(15))
