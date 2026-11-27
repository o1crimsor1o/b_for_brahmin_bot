"""
The divider between Session Stats (top) and High S.C.O.R.E.S (bottom).

Neither box may ever hide the other's text: each box's minimum is what it NEEDS (its requested height), the divider is
kept inside those limits, and when the column is simply too short the earlier-sessions list in Session Stats is squeezed
first (it scrolls) so the "Session since / Last" lines under it stay visible. Dragging moves only the divider line
(opaqueresize off) and one fit pass runs after the layout settles: the live re-layout of both boxes on every pixel was
the flicker.
"""
import tkinter as tk

GAP = 7          # the divider's own thickness
BOTTOM_MIN = 120


def fit(split, top, bottom, state, hist_default):
    """One fit pass. `state` is a dict kept between calls. Returns True if it moved the divider."""
    if state.get("busy"):
        return False
    state["busy"] = True
    moved = False
    try:
        total = split.winfo_height()
        if total < 120:
            return False
        avail = total - GAP
        # What each box asks for NOW, and how that changes with the two things that can give: the earlier-sessions
        # list (top) and the number of Johns listed (bottom). Solve once, apply once: no back-and-forth.
        cur_h = int(top.hist_canvas.cget("height"))
        top_now, bot_now = top.winfo_reqheight(), bottom.winfo_reqheight()
        row_h, data, cur_shown = bottom.row_height(), bottom.data_rows(), bottom.shown_rows()
        h = hist_default
        n = min(60, data) if data else 0       # every John is listed; none is ever dropped to make room
        need_top = lambda hh: top_now + (hh - cur_h)
        need_bot = lambda nn: bot_now + (nn - cur_shown) * row_h
        deficit = need_top(h) + need_bot(n) - avail
        if deficit > 0:                       # 1. squeeze the earlier sessions (they scroll)
            h = max(top.HIST_MIN_H if hasattr(top, "HIST_MIN_H") else 44, h - deficit)
            deficit = need_top(h) + need_bot(n) - avail
        top.set_hist_height(h)
        # a window very much too short: also trim the Overseer's roster and drop the update line, in that order
        if state.get("compact", 0) and total >= state.get("compact_total", 0) + 60:
            bottom.set_compact(0)
            state["compact"] = 0
        top.update_idletasks()
        bottom.update_idletasks()
        need_t, need_b = top.winfo_reqheight(), bottom.winfo_reqheight()
        while need_t + need_b + GAP > total and state.get("compact", 0) < 2:
            state["compact"] = state.get("compact", 0) + 1
            state["compact_total"] = total
            bottom.set_compact(state["compact"])
            bottom.update_idletasks()
            need_b = bottom.winfo_reqheight()
        bottom_min = need_b                   # High S.C.O.R.E.S always keeps room for every John
        split.paneconfigure(top, minsize=need_t)
        split.paneconfigure(bottom, minsize=bottom_min)
        key = (total, need_t, need_b)
        if key != state.get("last"):
            state["last"] = key
            y = split.sash_coord(0)[1]
            lo, hi = need_t, max(need_t, total - bottom_min - GAP)
            if y < lo or y > hi:
                split.sash_place(0, 1, max(lo, min(hi, y)))
                moved = True
    except tk.TclError:
        pass
    finally:
        state["busy"] = False
    return moved
