"""
Where the Control Panel window opens: back where it was last time, inside the screen's work area, big enough for its
tallest tab, and kept fitting as the tabs change. Split out of ui.py.
"""
import tkinter as tk
import resolution as res_mod
from settings import load_config, log


WINDOW_KEY = "window"     # config.json: {"x", "y", "w", "h", "zoomed"} from the last time it was closed / moved


FRAME_EXTRA = 40          # the title bar and borders the window manager adds round the window's inside size


MIN_WINDOW = (720, 480)   # the window can be dragged this small (the panel scrolls); it opens big enough for every tab


def _parse_geometry(text):
    """'1040x964+120+-8' -> (1040, 964, 120, -8), or None."""
    import re
    m = re.match(r"^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$", str(text).strip())
    return tuple(int(v) for v in m.groups()) if m else None


def _work_area_at(root, x, y):
    """Work area (left, top, right, bottom: the screen minus panels) if the point (x, y) is on the screen, or None
    (a monitor that was unplugged since). Without an X work area: Tk's idea of the screen."""
    try:
        import desktop
        area = desktop.work_area_at(x, y)
        if area is None:
            return None
        if len(area) == 4 and area[2] > area[0] and area[3] > area[1]:
            return area
    except Exception:
        pass
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    return (0, 0, sw, sh) if 0 <= x < sw and 0 <= y < sh else None


def _primary_work_area(root):
    """Work area (left, top, right, bottom) of the main screen, or all of it when the desktop doesn't say."""
    try:
        area = tuple(int(v) for v in res_mod._work_area())
        if len(area) == 4 and area[2] > area[0] and area[3] > area[1]:
            return area
    except Exception:
        pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def place_window(root, need_w, need_h, roomy_h):
    """
    Size and place the window when it first opens. Never smaller than the tallest tab needs (need_w x need_h;
    roomy_h = with every optional section open, aimed for when the screen has room), and back where it was last
    time if that spot is still on a monitor, else centred on the main monitor. Kept inside that monitor.
    """
    saved = load_config().get(WINDOW_KEY)
    saved = saved if isinstance(saved, dict) else {}
    try:
        sx, sy = int(saved["x"]), int(saved["y"])
        area = _work_area_at(root, sx + 80, sy + 12)       # the title bar's spot must be on a monitor
    except (KeyError, TypeError, ValueError):
        sx = sy = None
        area = None
    if area is None:
        sx = sy = None
        area = _primary_work_area(root)
    left, top, right, bottom = area
    max_w, max_h = right - left - 16, bottom - top - FRAME_EXTRA
    w = max(need_w + 48, 1040)
    h = max(roomy_h + 16, need_h)
    try:
        w, h = max(w, int(saved.get("w", 0))), max(h, int(saved.get("h", 0)))
    except (TypeError, ValueError):
        pass
    w, h = min(w, max_w), min(h, max_h)
    if sx is None:
        sx, sy = left + (right - left - w) // 2, top + max(0, (bottom - top - h - FRAME_EXTRA) // 2)
    sx = min(max(sx, left), right - w - 8)              # pulled fully onto that monitor
    sy = min(max(sy, top), bottom - h - FRAME_EXTRA)
    root.minsize(min(need_w, max_w, MIN_WINDOW[0]), min(need_h, max_h, MIN_WINDOW[1]))
    root.geometry(f"{w}x{h}+{sx}+{sy}")
    if saved.get("zoomed"):
        try:
            root.attributes("-zoomed", True)
        except tk.TclError:
            pass


def is_maximised(root):
    """True while the window is maximised. On X11 that is an attribute; root.state() says "normal" either way."""
    return root.getboolean(root.attributes("-zoomed"))


def keep_window_fitting(root, need_w, need_h):
    """After a section opens (or the window is rebuilt): grow the window if what it shows no longer fits."""
    try:
        if root.state() != "normal" or is_maximised(root):
            return
        root.update_idletasks()
        g = _parse_geometry(root.geometry())
        if not g:
            return
        w, h, x, y = g
        area = _work_area_at(root, x + 80, y + 12) or _primary_work_area(root)
        max_w, max_h = area[2] - area[0] - 16, area[3] - area[1] - FRAME_EXTRA
        nw, nh = min(max(w, need_w), max_w), min(max(h, need_h), max_h)
        root.minsize(min(need_w, max_w, MIN_WINDOW[0]), min(need_h, max_h, MIN_WINDOW[1]))
        if (nw, nh) != (w, h):
            y = min(y, area[3] - nh - FRAME_EXTRA)
            x = min(x, area[2] - nw - 8)
            root.geometry(f"{nw}x{nh}+{max(x, area[0])}+{max(y, area[1])}")
    except Exception as e:
        log.debug(f"Couldn't fit the window to the screen: {e}", exc_info=True)
