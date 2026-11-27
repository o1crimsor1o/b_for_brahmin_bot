"""
The Control Panel's look: Fallout 76's own menu language (black glass panels, cream text, the yellow selection
bar, KEY) LABEL hints) under a blue-and-gold product band. Everything visual lives here; the panes only use it.

    import theme as T
    T.init(root)                      # once, after tk.Tk(): fonts, ttk styles, window chrome
    T.Panel(parent, "Event Priority") # titled panel; put children in panel.body
    T.Button(parent, "Start bot", command=..., kind="primary", key="Enter")
    T.Check(parent, "Armor", variable=var, command=...)
    T.Entry(parent, textvariable=var)
    T.Dropdown(parent, variable=var, values=[...], command=...)
    T.Tooltip(widget, "text")
    T.ask(parent, "Title", "Message", ["Yes", "No"]) -> index | None     T.info / T.warn / T.error / T.yesno

Colours and fonts are module-level so every pane shares one palette (P) and one type scale (FONT).
"""
import math
import sys
import tkinter as tk
from tkinter import font as tkfont, ttk

# ---------------------------------------------------------------- palette
VAULT_TEC = {
    "bg":         "#0F1011",   # window: the black behind the game's menus
    "panel":      "#17181B",   # panel glass
    "panel_hi":   "#1E2024",   # rows, fields
    "header":     "#26282D",   # panel title strip
    "line":       "#3B3628",   # hairline, a gold gone dark
    "gold":       "#F7D04A",   # the selection bar (the accent)
    "gold_hi":    "#FFE070",
    "gold_dim":   "#9C8237",
    "cream":      "#F2E4AE",   # the game's text colour
    "cream_dim":  "#A69C7A",
    "muted":      "#6F6A57",
    "ink":        "#17140C",   # text on the yellow bar
    "field":      "#0B0C0D",
    "blue":       "#2F86FF",   # S.C.O.R.E. blue
    "blue_band":  "#16407F",   # the header band
    "blue_deep":  "#0B2149",
    "red":        "#E4573F",
    "green":      "#9ACD5E",
    "amber":      "#FFB547",
    "off":        "#4C4940",   # locked / disabled text
    "off_panel":  "#141517",
}
P = dict(VAULT_TEC)            # the live palette: every widget reads it when it is built

# Display colours, like the Pip-Boy's: Vault-Tec is the full blue-and-gold look; every other one turns the whole
# panel (pictures included) into one colour, the way the Pip-Boy screen does.
PRESETS = [("Vault-Tec", None), ("Pip-Boy Green", "#1AFF80"), ("Amber", "#FFB642"), ("Blue", "#2ECFFF"),
           ("White", "#E8F4FF"), ("Red", "#FF4A3D")]
DEFAULT_PRESET = "Vault-Tec"
current = {"preset": DEFAULT_PRESET, "accent": None}
_listeners = []


def _rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def mix(a, b, t):
    """Colour t of the way from a to b (hex strings)."""
    ra, rb = _rgb(a), _rgb(b)
    return "#" + "".join(f"{max(0, min(255, round(x + (y - x) * t))):02x}" for x, y in zip(ra, rb))


def luminance(c):
    """WCAG relative luminance of '#rrggbb' (0 black .. 1 white)."""
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(c)
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def lift(c, against, ratio):
    """c, mixed toward white just enough to reach `ratio` contrast against `against` (a dark background)."""
    for t in [x / 20 for x in range(21)]:
        cand = mix(c, "#FFFFFF", t)
        if contrast(cand, against) >= ratio:
            return cand
    return "#FFFFFF"


def monochrome(accent):
    """
    A one-colour Pip-Boy palette from an accent colour: dark glass tinted with it, text and bars in it. Every text
    role is lifted until it reads on the panel (WCAG ratios: body text 7:1, secondary 4.5:1, locked 2.6:1), so a
    dark accent still gives readable text; the surfaces are spaced far enough apart to tell panels, rows and
    fields apart. Failed / error keep a red cast and completed a green one, tinted toward the accent, so they stay
    distinguishable without breaking the one-colour look.
    """
    k, w = "#000000", "#FFFFFF"
    a = lift(accent, "#000000", 6.0)          # the bar colour itself must read on black
    panel = mix(k, a, 0.075)
    out = {
        "bg": mix(k, a, 0.04), "panel": panel, "panel_hi": mix(k, a, 0.13), "header": mix(k, a, 0.18),
        "line": mix(k, a, 0.34), "field": mix(k, a, 0.02),
        "gold": a, "gold_hi": mix(a, w, 0.35), "gold_dim": mix(k, a, 0.62),
        "ink": mix(k, a, 0.06),
        "blue_band": mix(k, a, 0.22), "blue_deep": mix(k, a, 0.10),
    }
    out["cream"] = lift(mix(a, w, 0.30), panel, 7.0)
    out["cream_dim"] = lift(mix(k, a, 0.80), panel, 4.5)
    out["muted"] = lift(mix(k, a, 0.55), panel, 3.0)
    out["off"] = lift(mix(k, a, 0.40), panel, 2.6)
    out["off_panel"] = mix(k, a, 0.055)
    out["blue"] = lift(mix(a, w, 0.45), panel, 7.0)
    out["green"] = lift(mix("#7CD84B", a, 0.45), panel, 4.5)
    out["red"] = lift(mix("#FF4A3D", a, 0.22), panel, 4.5)
    out["amber"] = lift(mix("#FFB238", a, 0.45), panel, 4.5)
    return out


def is_monochrome():
    return current["accent"] is not None


def set_palette(preset=None, accent=None):
    """
    Switch the display colour: a preset name from PRESETS, or preset='Custom' with an accent '#rrggbb'.
    Updates P in place (every module shares it) and tells the listeners; widgets built after this use it.
    """
    if preset is None:
        preset = DEFAULT_PRESET
    if preset != "Custom":
        accent = dict(PRESETS).get(preset, None) if preset in dict(PRESETS) else None
        if preset not in dict(PRESETS):
            preset = DEFAULT_PRESET
    elif not (isinstance(accent, str) and len(accent) == 7 and accent.startswith("#")):
        preset, accent = DEFAULT_PRESET, None
    current.update(preset=preset, accent=accent)
    P.update(VAULT_TEC if accent is None else monochrome(accent))   # same keys: no moment where P is empty
    _brand_cache.clear()
    for fn in list(_listeners):
        try:
            fn()
        except Exception:
            pass


def on_palette(fn):
    """Call fn now and after every set_palette (modules rebuild their colour tables with it)."""
    _listeners.append(fn)
    fn()


# ---------------------------------------------------------------- type
_FAMILIES = {
    "display": ["Bahnschrift SemiBold SemiConden", "Bahnschrift SemiBold Condensed", "Bahnschrift SemiCondensed",
                "Bahnschrift", "Roboto Condensed", "Arial Narrow", "DejaVu Sans Condensed", "Segoe UI"],
    "text":    ["Bahnschrift SemiCondensed", "Bahnschrift", "Roboto Condensed", "Arial Narrow",
                "DejaVu Sans Condensed", "Segoe UI"],
    "mono":    ["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Courier New"],
}
FONT = {}          # role -> tkfont.Font, filled by init()
_SCALE = [         # role, family, size, weight
    ("brand", "display", 22, "bold"), ("brand_sub", "text", 10, "normal"),
    ("h", "display", 11, "bold"), ("button", "display", 10, "bold"), ("button_s", "display", 9, "bold"),
    ("body", "text", 10, "normal"), ("body_b", "display", 10, "bold"), ("small", "text", 9, "normal"),
    ("tiny", "text", 8, "normal"), ("num", "display", 11, "bold"), ("mono", "mono", 9, "normal"),
    ("mono_b", "mono", 9, "bold"), ("dialog_title", "display", 14, "bold"), ("glyph", "text", 12, "normal"),
]


def _pick(root, role):
    have = {f.lower(): f for f in tkfont.families(root)}
    for name in _FAMILIES[role]:
        if name.lower() in have:
            return have[name.lower()]
    return "TkDefaultFont"


DESIGN_SCALING = 96 / 72   # Tk's "scaling" (pixels per point) at 96 DPI: what every size in this UI was drawn for


def lock_design_scaling(root):
    """
    Keep the layout consistent on high-DPI screens (4K at 150 % / 200 %, laptops at 125 %).
    The bot is DPI-aware (it has to be, to read the game window in real pixels), so Tk sets its "scaling" from the
    screen's DPI. That scales every FONT (they are in points) but not the pixel sizes the layout is built from
    (paddings, canvases, the tab pictures, the logo), so on a 4K screen the text grew while everything around it
    stayed put: clipped labels, cramped rows, a lopsided panel. Pinning the scaling to 96 DPI keeps fonts and
    pixels in the proportions the UI was designed in, whatever the screen. Returns the scaling it replaced (None
    when there was nothing to change).
    """
    try:
        current = float(root.tk.call("tk", "scaling"))
        if abs(current - DESIGN_SCALING) < 0.01:
            return None
        root.tk.call("tk", "scaling", DESIGN_SCALING)
        return current
    except Exception:
        return None


def init(root):
    """Fonts, ttk styles and window chrome for the Control Panel. Safe to call more than once."""
    lock_design_scaling(root)   # before any font is made
    if not FONT:
        fams = {role: _pick(root, role) for role in _FAMILIES}
        for role, fam, size, weight in _SCALE:
            family = fams[fam]
            if "bold" in family.lower():   # a named SemiBold / Bold face: asking Windows for bold again smears it
                weight = "normal"
            FONT[role] = tkfont.Font(root=root, family=family, size=size, weight=weight)
    root.configure(bg=P["bg"])
    root.option_add("*Font", FONT["body"])
    root.option_add("*Background", P["panel"])
    root.option_add("*Foreground", P["cream"])
    root.option_add("*selectBackground", P["gold"])
    root.option_add("*selectForeground", P["ink"])
    _ttk_styles(root)
    dark_title_bar(root)
    set_icon(root)


def restyle(root):
    """After set_palette: window background, option defaults, ttk styles, title bar, icon."""
    root.configure(bg=P["bg"])
    root.option_add("*Background", P["panel"])
    root.option_add("*Foreground", P["cream"])
    root.option_add("*selectBackground", P["gold"])
    root.option_add("*selectForeground", P["ink"])
    _ttk_styles(root)
    dark_title_bar(root)
    set_icon(root)


def _ttk_styles(root):
    s = ttk.Style(root)
    try:
        s.theme_use("clam")
    except tk.TclError:
        pass
    for orient in ("Vertical", "Horizontal"):
        s.configure(f"Vault.{orient}.TScrollbar", troughcolor=P["field"], background=P["header"],
                    bordercolor=P["field"], lightcolor=P["header"], darkcolor=P["header"],
                    arrowcolor=P["cream_dim"], gripcount=0, relief="flat", arrowsize=12)
        s.map(f"Vault.{orient}.TScrollbar", background=[("active", P["gold_dim"]), ("pressed", P["gold"])],
              arrowcolor=[("active", P["ink"])])
    s.configure("Vault.TCombobox", fieldbackground=P["field"], background=P["header"], foreground=P["cream"],
                arrowcolor=P["gold"], bordercolor=P["line"], lightcolor=P["field"], darkcolor=P["field"],
                selectbackground=P["field"], selectforeground=P["cream"], insertcolor=P["gold"], padding=3)
    s.map("Vault.TCombobox", fieldbackground=[("readonly", P["field"])], bordercolor=[("focus", P["gold"])])
    root.option_add("*TCombobox*Listbox.background", P["field"])
    root.option_add("*TCombobox*Listbox.foreground", P["cream"])
    root.option_add("*TCombobox*Listbox.selectBackground", P["gold"])
    root.option_add("*TCombobox*Listbox.selectForeground", P["ink"])


def dark_title_bar(win):
    """Windows 10/11: dark caption to match (Windows 11 also takes the exact colours). Silently does nothing else."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())

        def attr(key, value):
            v = ctypes.c_int(value)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, key, ctypes.byref(v), ctypes.sizeof(v))

        attr(20, 1)                                   # DWMWA_USE_IMMERSIVE_DARK_MODE
        bgr = lambda h: int(h[5:7] + h[3:5] + h[1:3], 16)
        attr(35, bgr(P["bg"]))                        # DWMWA_CAPTION_COLOR (Windows 11)
        attr(36, bgr(P["cream"]))                     # DWMWA_TEXT_COLOR
        attr(34, bgr(P["line"]))                      # DWMWA_BORDER_COLOR
    except Exception:
        pass


# ---------------------------------------------------------------- the emblem (gear + bolt, drawn, no image files)
def gear_points(cx, cy, r_out, r_in, teeth=12, flat=0.42):
    pts = []
    step = 2 * math.pi / teeth
    for i in range(teeth):
        a = i * step - math.pi / 2
        for da, r in ((-step * flat / 2, r_out), (step * flat / 2, r_out),
                      (step * (0.5 - flat / 4), r_in), (step * (0.5 + flat / 4), r_in)):
            pts += [cx + r * math.cos(a + da), cy + r * math.sin(a + da)]
    return pts


def bolt_points(cx, cy, s):
    shape = [(0.18, -1.0), (-0.52, 0.12), (-0.04, 0.12), (-0.22, 1.0), (0.52, -0.16), (0.04, -0.16), (0.26, -1.0)]
    return [v for x, y in shape for v in (cx + x * s, cy + y * s)]


def draw_emblem(canvas, cx, cy, r, tag="emblem"):
    canvas.create_polygon(gear_points(cx, cy, r, r * 0.80), fill=P["gold"], outline="", tags=tag)
    canvas.create_oval(cx - r * 0.66, cy - r * 0.66, cx + r * 0.66, cy + r * 0.66, fill=P["blue_deep"],
                       outline=P["gold_hi"], width=max(1, int(r * 0.06)), tags=tag)
    canvas.create_polygon(bolt_points(cx, cy, r * 0.48), fill=P["cream"], outline="", tags=tag)


def set_icon(win):
    """Window / taskbar icon: the emblem, rendered with Pillow when it is there."""
    try:
        from PIL import Image, ImageDraw, ImageTk
        em = brand_pil("emblem", height=128)
        if em is not None:
            side = max(em.size)
            sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
            sq.paste(em, ((side - em.width) // 2, (side - em.height) // 2))
            imgs = [ImageTk.PhotoImage(sq.resize((n, n), Image.LANCZOS)) for n in (16, 32, 48, 64)]
            win.iconphoto(True, *imgs)
            win._vault_icons = imgs
            return
        imgs = []
        for size in (16, 32, 48, 64):
            k = 4
            im = Image.new("RGBA", (size * k, size * k), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            c, r = size * k / 2, size * k / 2 - 1
            hexrgb = lambda h: tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
            pts = gear_points(c, c, r, r * 0.80)
            d.polygon(list(zip(pts[::2], pts[1::2])), fill=hexrgb(P["gold"]))
            d.ellipse([c - r * 0.66, c - r * 0.66, c + r * 0.66, c + r * 0.66], fill=hexrgb(P["blue_deep"]))
            b = bolt_points(c, c, r * 0.48)
            d.polygon(list(zip(b[::2], b[1::2])), fill=hexrgb(P["cream"]))
            imgs.append(ImageTk.PhotoImage(im.resize((size, size), Image.LANCZOS)))
        win.iconphoto(True, *imgs)
        win._vault_icons = imgs
    except Exception:
        pass


# ---------------------------------------------------------------- your own brand pictures (src/brand/)
BRAND_DIR = "brand"
BRAND_EXTS = (".png", ".webp", ".jpg", ".jpeg", ".gif", ".bmp")
_brand_cache = {}


def brand_file(name):
    """src/brand/<name>.*, or a file under one of its older names (TAB_PICTURE_ALIASES)."""
    for n in (name,) + TAB_PICTURE_ALIASES.get(name, ()):
        path = _brand_file(n)
        if path:
            return path
    return None


def _brand_file(name):
    """src/brand/<name>.<png|webp|jpg...> if you put one there (the folder next to ui.py, or the one you run the panel from)."""
    import os
    roots = [os.path.dirname(os.path.abspath(__file__)), os.path.abspath(".")]
    if getattr(sys, "_MEIPASS", None):
        roots.insert(0, sys._MEIPASS)
    for root in roots:
        for ext in BRAND_EXTS:
            path = os.path.join(root, BRAND_DIR, name + ext)
            if os.path.isfile(path):
                return path
    return None


def _keep_main_parts(fg, sat):
    """Components of a foreground mask worth keeping: big ones, and smaller colourful ones (letters of a logo).
    Small grey bits (a shop's watermark, 'DIMENSIONS: ...') go."""
    import numpy as np
    import cv2
    n, labels, stats, _ = cv2.connectedComponentsWithStats(fg.astype(np.uint8), connectivity=8)
    if n <= 1:
        return fg.astype(bool)
    areas = stats[:, cv2.CC_STAT_AREA].astype(np.float64)
    big = areas[1:].max()
    # mean saturation of every component in one pass (not one mask per component: that is seconds on a GIF)
    mean_sat = np.bincount(labels.ravel(), weights=sat.ravel(), minlength=n) / np.maximum(areas, 1)
    keep = (areas >= 0.03 * big) | ((mean_sat > 0.3) & (areas >= 0.004 * big))
    keep[0] = False
    return keep[labels]


def _chan_max(rgba):
    """Brightest of R, G, B per pixel (np.maximum is many times faster than .max(axis=2) on a 3-wide axis)."""
    import numpy as np
    return np.maximum(np.maximum(rgba[..., 0], rgba[..., 1]), rgba[..., 2])


def _chan_min(rgba):
    import numpy as np
    return np.minimum(np.minimum(rgba[..., 0], rgba[..., 1]), rgba[..., 2])


def _trim_frame(rgba, most=8):
    """Drop a thin dark frame line round a light picture (screenshots often have one): rows / columns at the edge
    that are mostly dark, as long as the picture inside them is light."""
    import numpy as np
    mx = _chan_max(rgba)
    t, b, l, r = 0, mx.shape[0], 0, mx.shape[1]
    inner = mx[most:-most, most:-most]
    if inner.size == 0 or np.median(np.concatenate([inner[0], inner[-1], inner[:, 0], inner[:, -1]])) < 180:
        return rgba
    while t < most and (mx[t, l:r] < 90).mean() > 0.6:
        t += 1
    while b > mx.shape[0] - most and (mx[b - 1, l:r] < 90).mean() > 0.6:
        b -= 1
    while l < most and (mx[t:b, l] < 90).mean() > 0.6:
        l += 1
    while r > mx.shape[1] - most and (mx[t:b, r - 1] < 90).mean() > 0.6:
        r -= 1
    pad = 3   # the line's soft (JPEG) edge would otherwise stay as a thin grey frame
    t, l = t + (pad if t else 0), l + (pad if l else 0)
    b, r = b - (pad if b < mx.shape[0] else 0), r - (pad if r < mx.shape[1] else 0)
    return rgba[t:b, l:r]


def cut_out(im, holes=False, crop=True):
    """
    A picture saved on a white / light background, or with a fake grey-and-white 'transparency' checkerboard, as a
    clean cut-out, cropped to what is left. The light, colourless pixels joined to the picture's edge become
    transparent; with holes=True every light enclosed area does too (the inside of the '76', a logo's ring).
    Small grey stray text (a shop's watermark) is dropped, and so is the pale fringe a white background leaves
    round the dark outline (anti-aliasing): no light pixel stays on the cut edge. crop=False keeps the full size
    (the frames of an animation must stay aligned).
    """
    import numpy as np
    import cv2
    from PIL import Image
    rgba = np.array(im.convert("RGBA"))
    if crop:
        rgba = _trim_frame(rgba)
    mx, mn = _chan_max(rgba).astype(np.int16), _chan_min(rgba).astype(np.int16)
    sat = (mx - mn).astype(np.float32) / np.maximum(mx, 1)
    border = np.concatenate([mx[0], mx[-1], mx[:, 0], mx[:, -1]])
    clear = rgba[..., 3] < 24
    clear_edge = np.concatenate([clear[0], clear[-1], clear[:, 0], clear[:, -1]]).mean() > 0.5
    if clear_edge:                  # already transparent round the edge (a GIF / PNG cut-out): that IS the background
        cand = clear.astype(np.uint8)
        border = np.full(4, 255)    # its pale fringe (if any) is peeled like a white background's
    elif np.median(border) < 60:    # a picture on black: the near-black joined to the edge is the background
        cand = (((mx <= 40) & (sat < 0.35)) | (rgba[..., 3] < 24)).astype(np.uint8)
        holes = False
    else:
        cand = (((mx >= 185) & (sat < 0.12)) | (rgba[..., 3] < 24)).astype(np.uint8)
    n, labels = cv2.connectedComponents(cand, connectivity=4)
    total = cand.size
    flat, mflat = labels.ravel(), mx.ravel()
    size = np.bincount(flat, minlength=n)
    white = np.bincount(flat, weights=(mflat >= 250), minlength=n)
    grey = np.bincount(flat, weights=((mflat < 248) & (mflat >= 200)), minlength=n)
    gone = np.zeros(n, bool)
    gone[np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))] = True
    gone[0] = False
    # enclosed light areas: background too if they are the checkerboard pattern, or a pale grey wall / floor
    checker = (size >= 400) & (white > 0.2 * size) & (grey > 0.2 * size)
    walls = not clear_edge and np.median(border) >= 60
    rest = ~gone
    rest[0] = False
    gone |= rest & (checker | holes)
    if walls:   # only the few big areas get here, so the per-area median stays cheap
        for l in np.nonzero(rest & ~gone & (size >= 0.002 * total))[0]:
            if 185 <= float(np.median(mx[labels == l])) < 245:
                gone[l] = True
    bg = gone[labels] & (cand == 1)
    mask = _keep_main_parts(~bg, sat) & (rgba[..., 3] >= 24)
    if np.median(border) >= 60 or (rgba[..., 3] < 24).mean() > 0.2:
        mask = _drop_light_fringe(mask, mx, sat)
    rgba *= mask[..., None].astype(np.uint8)    # no white hiding under transparent pixels (it bleeds when resized)
    if not crop:
        return Image.fromarray(rgba, "RGBA")
    ys, xs = np.where(mask)
    if not len(ys):
        return im.convert("RGBA")
    return Image.fromarray(rgba[ys.min():ys.max() + 1, xs.min():xs.max() + 1], "RGBA")


def _drop_light_fringe(mask, mx, sat, rounds=4):
    """Peel light, colourless pixels off the outside of the cut-out, a pixel ring at a time, until the edge is the
    picture's own (dark) outline. Light parts inside the outline are never touched."""
    import numpy as np
    import cv2
    kernel = np.ones((3, 3), np.uint8)
    pale = (mx >= 120) & (sat < 0.22)
    for _ in range(rounds):
        outside = cv2.dilate((~mask).astype(np.uint8), kernel).astype(bool)
        drop = mask & outside & pale
        if not drop.any():
            break
        mask = mask & ~drop
    return mask


def silhouette(im):
    """
    A one-colour logo / emblem as a pure alpha mask, with soft edges: how far each pixel is from the light
    background (white or checkerboard) is its opacity. Light areas inside it (the '76' digits, a ring's middle)
    come out see-through, so the panel colour shows there. Returns an 'L' image, cropped.
    """
    import numpy as np
    from PIL import Image
    rgba = np.array(im.convert("RGBA")).astype(np.float32)
    rgb, a0 = rgba[..., :3], rgba[..., 3] / 255.0
    mx, mn = rgb.max(axis=2), rgb.min(axis=2)
    sat = (mx - mn) / np.maximum(mx, 1)
    ink = (255.0 - mn) / 255.0 * a0                    # 0 on white, ~1 on a strong colour or black
    solid = ink[ink > 0.5]
    full = float(np.percentile(solid, 90)) if solid.size else 1.0
    alpha = np.clip((ink - 0.16) / max(0.2, full - 0.16), 0, 1)
    keep = _keep_main_parts(alpha > 0.5, sat)
    import cv2
    grow = cv2.dilate(keep.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)   # keep their soft edges
    alpha = np.where(grow, alpha, 0)
    ys, xs = np.where(alpha > 0.02)
    if not len(ys):
        return Image.new("L", (1, 1), 0)
    return Image.fromarray((alpha[ys.min():ys.max() + 1, xs.min():xs.max() + 1] * 255).astype(np.uint8), "L")


def _lum_range(images):
    """2nd / 98th percentile brightness of the visible pixels over one or more pictures (PIL or RGBA arrays)."""
    import numpy as np
    vals = []
    for im in images:
        a = im if isinstance(im, np.ndarray) else np.array(im.convert("RGBA"))
        vis = a[..., 3] > 32
        vals.append((0.299 * a[..., 0][vis] + 0.587 * a[..., 1][vis] + 0.114 * a[..., 2][vis]) / 255.0)
    v = np.concatenate(vals) if vals else np.array([])
    return (float(np.percentile(v, 2)), float(np.percentile(v, 98))) if v.size else (0.0, 1.0)


def palette_snapshot():
    """
    The display colour as it is right now, as a frozen copy. Pictures are prepared in a background thread; they
    are coloured from this copy (never from the live P, which a colour change rewrites under them) and filed under
    its key, so a picture can never come out in one colour and be shown under another.
    """
    return {"key": (current["preset"], current["accent"]), "mono": current["accent"] is not None, "P": dict(P)}


def _recolour_lut(pal):
    """256 brightness steps -> RGB in the accent: five stops (near-black outlines, a dark tone, the accent, a pale
    tone, near-white), so the parts of a picture stay distinct instead of collapsing into one flat colour."""
    import numpy as np
    k, w, acc = "#000000", "#FFFFFF", pal["P"]["gold"]
    stops = [(0.0, mix(k, acc, 0.10)), (0.30, mix(k, acc, 0.42)), (0.60, acc), (0.82, mix(acc, w, 0.45)),
             (1.0, mix(acc, w, 0.82))]
    xs = np.linspace(0, 1, 256)
    ts = [t for t, _ in stops]
    return np.stack([np.interp(xs, ts, [_rgb(c)[ch] for _, c in stops]) for ch in range(3)], axis=1).astype(np.uint8)


SKIN_PULL = 1.6     # how far light colourful parts are held down (0 = plain brightness mapping)
GREY_PULL = 0.7     # the same for light COLOURLESS parts that aren't white (grey fur: the rabbit)
GREY_FROM, GREY_TO = 0.89, 0.935    # brightness (0-1) where that pull fades out: real whites (teeth, shine) stay pale


def _recolour_array(a, rng, lut):
    """RGBA uint8 array -> the same in the accent's shades (alpha kept)."""
    import numpy as np
    lo, hi = rng
    rgb = a[..., :3].astype(np.float32)
    lum = (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]) * (1.0 / 255.0)
    t = np.clip((lum - lo) / max(0.05, hi - lo), 0, 1)
    # Light but COLOURFUL parts (skin, a tan coat) are kept down toward the accent instead of washing out to the
    # pale tones; light colourless parts (teeth, eye whites, shine) still go pale. A peach face lands on the
    # accent, not near-white.
    mx = rgb.max(axis=2)
    sat = (mx - rgb.min(axis=2)) / np.maximum(mx, 1.0)
    t = t - SKIN_PULL * np.minimum(sat, 0.6) * np.maximum(t - 0.45, 0)
    # light grey (fur) is held down too, but not near-white: a soft edge from GREY_FROM to GREY_TO
    fade = np.clip((GREY_TO - lum) / (GREY_TO - GREY_FROM), 0, 1)
    t = t - GREY_PULL * fade * (1.0 - np.minimum(sat / 0.25, 1.0)) * np.maximum(t - 0.45, 0)
    idx = np.clip(t * 255.0, 0, 255).astype(np.uint8)
    out = np.empty_like(a)
    out[..., :3] = lut[idx]
    out[..., 3] = a[..., 3]
    return out


def recolour(im, rng=None, pal=None):
    """
    A full-colour picture in the display colour (pal: a palette_snapshot, else the current one): as it is for
    Vault-Tec, else mapped to shades of the accent by brightness, like the Pip-Boy screen. The brightness is
    stretched to the picture's own range first (rng, shared by all frames of an animation so it doesn't flicker).
    """
    pal = pal or palette_snapshot()
    if not pal["mono"]:
        return im
    import numpy as np
    from PIL import Image
    a = np.array(im.convert("RGBA"))
    return Image.fromarray(_recolour_array(a, rng or _lum_range([a]), _recolour_lut(pal)), "RGBA")


# How each picture is drawn: a one-colour mark in a palette colour, or a picture kept in colour (recoloured for
# the one-colour displays).
BRAND_STYLE = {"emblem": ("mark", "gold"), "logo": ("mark", "gold")}   # anything else (tab_*) is a picture
TAB_PICTURES = ("tab_events", "tab_friends", "tab_scrap", "tab_configuration")   # one per tab, under Session Stats
TAB_PICTURE_ALIASES = {"tab_configuration": ("tab_settings",)}                      # older names still found


def _fit(im, height=None, width=None):
    """Resize keeping the aspect ratio, premultiplied so edges blend with transparency, not with a hidden colour."""
    from PIL import Image
    if height and width:
        scale = min(height / im.height, width / im.width)
    else:
        scale = (height / im.height) if height else (width / im.width if width else 1.0)
    size = (max(1, round(im.width * scale)), max(1, round(im.height * scale)))
    return im.convert("RGBa").resize(size, Image.LANCZOS).convert("RGBA")


_mask_cache = {}         # (file, modified) -> the mark's alpha mask: one cut per file, whatever the colour


def _file_stamp(path):
    import os
    try:
        st = os.stat(path)
        return path, st.st_mtime_ns, st.st_size
    except OSError:
        return path, 0, 0


def brand_pil(name, height=None, width=None, pal=None):
    """Your picture src/brand/<name>.* as a ready RGBA Pillow image in the display colour, or None."""
    path = brand_file(name)
    if not path:
        return None
    pal = pal or palette_snapshot()
    from PIL import Image
    kind, colour = BRAND_STYLE.get(name, ("picture", None))
    if kind == "mark":
        stamp = _file_stamp(path)
        mask = _mask_cache.get(stamp)
        if mask is None:
            with Image.open(path) as src:
                mask = _mask_cache[stamp] = silhouette(src)
        im = Image.new("RGBA", mask.size, _rgb(pal["P"][colour]) + (255,))
        im.putalpha(mask)
        return _fit(im, height, width)
    base = _picture_base(name, height, width)
    return _colour_base(base, pal)[1] if base and base[0] == "still" else None


# ---------------------------------------------------------------- tab pictures: cut out once, coloured per palette
# Cutting out an 84-frame GIF is seconds of work, so it is done once: the cut-out frames, already sized, are kept
# in memory and saved in picture_cache/ (next to config.json), and every later start, tab and display colour just
# colours them (a lookup table, milliseconds). The cache is redone by itself when the picture file changes.
PICTURE_CACHE_DIR = "picture_cache"
_PIPELINE = "cut3"       # bump when the cut-out changes, so old cached pictures are redone
_base_cache = {}         # (name, h, w) -> ("anim" | "still", frames [n, h, w, 4] uint8, [ms], (lo, hi)) | None
_base_lock = __import__("threading").Lock()


def _cache_path(name, height, width, path):
    """picture_cache/<name>-<tag>.npz; the tag is the picture file's content (not its date: a build unpacks its
    files fresh), the size and the cut-out version."""
    import os
    import hashlib
    h = hashlib.sha1(f"{_PIPELINE}|{height}|{width}|".encode())
    try:
        with open(path, "rb") as fh:
            h.update(fh.read())
    except OSError:
        h.update(repr(_file_stamp(path)).encode())
    tag = h.hexdigest()
    return os.path.join(os.path.abspath(PICTURE_CACHE_DIR), f"{name}-{tag[:16]}.npz")


def _load_base(file):
    import numpy as np
    try:
        with np.load(file, allow_pickle=False) as z:
            kind = "anim" if int(z["anim"]) else "still"
            return kind, z["frames"], [int(x) for x in z["ms"]], tuple(float(x) for x in z["rng"])
    except Exception:
        return None


def _save_base(file, base):
    import os
    import numpy as np
    try:
        os.makedirs(os.path.dirname(file), exist_ok=True)
        tmp = file + ".part"
        with open(tmp, "wb") as fh:
            np.savez_compressed(fh, anim=np.array(1 if base[0] == "anim" else 0), frames=base[1],
                                ms=np.array(base[2], np.int32), rng=np.array(base[3], np.float64))
        os.replace(tmp, file)
        name = os.path.basename(file).rsplit("-", 1)[0]
        for old in os.listdir(os.path.dirname(file)):     # the same picture cut for an older file / size
            if old.startswith(name + "-") and old != os.path.basename(file):
                try:
                    os.remove(os.path.join(os.path.dirname(file), old))
                except OSError:
                    pass
    except Exception:
        pass        # a read-only folder just means it is cut again next time


def _cut_frames(path, height, width):
    """Cut out every frame of the picture file, sized to fit height x width: the base for every colour."""
    import time
    import numpy as np
    from PIL import Image, ImageSequence
    with Image.open(path) as src:
        n = getattr(src, "n_frames", 1)
        if n < 2:
            im = _fit(cut_out(src), height, width)
            a = np.array(im)
            return "still", a[None], [0], _lum_range([a])
        # Cut out at about twice the shown size (smooth edges), then size down. Frame times under 20 ms are played
        # at 100 ms, as browsers do: GIF makers rely on that.
        scale = 1.0
        if height or width:
            scale = min(1.0, 2 * min((height or 1e9) / src.height, (width or 1e9) / src.width))
        size = (max(1, round(src.width * scale)), max(1, round(src.height * scale)))
        frames = []
        for f in ImageSequence.Iterator(src):
            ms = int(f.info.get("duration", 100) or 100)
            fr = f.convert("RGBA")
            if scale < 1.0:
                fr = fr.convert("RGBa").resize(size, Image.LANCZOS).convert("RGBA")
            frames.append((cut_out(fr, crop=False), ms if ms >= 20 else 100))
            time.sleep(0.002)       # let the window's own thread in between frames: it stays responsive
    alpha = np.max(np.stack([np.array(f)[..., 3] for f, _ in frames]), axis=0)
    ys, xs = np.where(alpha > 0)
    if not len(ys):
        return None
    box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)   # one box: it doesn't jitter
    arr = np.stack([np.array(_fit(f.crop(box), height, width)) for f, _ in frames])
    return "anim", arr, [d for _, d in frames], _lum_range(list(arr))


def _picture_base(name, height, width):
    """The picture cut out and sized, in its own colours (memory, then picture_cache/, then cut now); None."""
    key = (name, height, width)
    with _base_lock:
        if key in _base_cache:
            return _base_cache[key]
        path = brand_file(name)
        base = None
        if path:
            file = _cache_path(name, height, width, path)
            base = _load_base(file)
            if base is None:
                try:
                    base = _cut_frames(path, height, width)
                except Exception:
                    base = None
                if base is not None:
                    _save_base(file, base)
        _base_cache[key] = base
        return base


def _colour_base(base, pal, matte=None):
    """A base in the display colour: ("anim", [(PIL, ms)]) or ("still", PIL). matte='#rrggbb' lays it on that
    background colour (an opaque picture: much cheaper for Windows to draw 33 times a second than a see-through
    one, and it looks the same on that background)."""
    import numpy as np
    from PIL import Image
    kind, arr, ms, rng = base
    lut = _recolour_lut(pal) if pal["mono"] else None
    bg = np.array(_rgb(matte), np.uint16) if matte else None

    def one(a):
        a = _recolour_array(a, rng, lut) if lut is not None else a
        if bg is None:
            return Image.fromarray(a, "RGBA")
        al = a[..., 3:4].astype(np.uint16)
        return Image.fromarray(((a[..., :3] * al + bg * (255 - al) + 127) // 255).astype(np.uint8), "RGB")
    ims = [one(a) for a in arr]
    return ("anim", list(zip(ims, ms))) if kind == "anim" else ("still", ims[0])


def brand_frames(name, height=None, width=None, pal=None):
    """An animated picture as [(PIL frame, ms)] in the display colour, every frame cut out the same way, in one
    common box and with one brightness range. None if the file isn't animated (or isn't there)."""
    base = _picture_base(name, height, width)
    if not base or base[0] != "anim":
        return None
    return _colour_base(base, pal or palette_snapshot())[1]


class _LazyPhoto:
    """A frame's PhotoImage, made the first time the frame is shown (on the window's thread): turning 84 frames
    into PhotoImages at once froze the window for a moment."""
    __slots__ = ("pil", "photo")

    def __init__(self, pil):
        self.pil, self.photo = pil, None

    def __call__(self):
        if self.photo is None:
            from PIL import ImageTk
            self.photo = ImageTk.PhotoImage(self.pil)
            self.pil = None
        return self.photo


def brand_animation(name, height=None, width=None):
    """brand_frames as [(callable -> PhotoImage, ms)] (cached per display colour), or None."""
    pal = palette_snapshot()
    key = ("anim", name, height, width, pal["key"])
    if key in _brand_cache:
        return _brand_cache[key]
    try:
        frames = brand_frames(name, height, width, pal)
        out = [(_LazyPhoto(f), d) for f, d in frames] if frames else None
    except Exception:
        out = None
    _brand_cache[key] = out
    return out


def brand_image(name, height=None, width=None):
    """brand_pil as a PhotoImage (cached per display colour); None if the picture isn't there (or Pillow /
    OpenCV are missing): the panel then draws its own stand-in."""
    pal = palette_snapshot()
    key = (name, height, width, pal["key"])
    if key in _brand_cache:
        return _brand_cache[key]
    photo = None
    try:
        im = brand_pil(name, height, width, pal)
        if im is not None:
            from PIL import ImageTk
            photo = ImageTk.PhotoImage(im)
    except Exception:
        photo = None
    _brand_cache[key] = photo
    return photo


# ---------------------------------------------------------------- window resizing
resizing = [False]       # True while the window is being dragged / resized (and 0.2 s after): animations pause


ROOT_TAG = "John76Root"


def on_root_configure(root, fn):
    """fn(event) for the WINDOW's own <Configure> only. root.bind(...) would also run it for every one of the ~400
    widgets inside (they all carry the window's binding tag), hundreds of Python calls each time the panel is laid
    out; this tag is on the window alone."""
    if ROOT_TAG not in root.bindtags():
        root.bindtags((ROOT_TAG,) + tuple(root.bindtags()))
        root._john76_root_fns = []
        root.bind_class(ROOT_TAG, "<Configure>", lambda e: [f(e) for f in list(root._john76_root_fns)] and None)
    root._john76_root_fns.append(fn)


def watch_resize(root, quiet_ms=200):
    """Keep `resizing[0]` true while the window changes size, so the tab animation and other repeating work stand
    still during a drag instead of competing with the layout for every pixel of it. Once per window."""
    if getattr(root, "_john76_resize_watch", False):
        return
    root._john76_resize_watch = True
    st = {"size": None, "id": None}

    def done():
        st["id"] = None
        resizing[0] = False

    def on(e):
        if e.widget is not root or (e.width, e.height) == st["size"]:
            return
        st["size"] = (e.width, e.height)
        resizing[0] = True
        if st["id"]:
            root.after_cancel(st["id"])
        st["id"] = root.after(quiet_ms, done)
    on_root_configure(root, on)


class ScrollFrame(tk.Frame):
    """
    A frame whose contents (`self.inner`) scroll when the window is smaller than they are, so nothing is out of
    reach on a small screen or a laptop. Scrollbars only show when needed (a window big enough looks exactly as before);
    the inner frame is never smaller than the window (so fill / expand children still stretch) and never smaller than
    what it needs. The canvas asks for the inner frame's full size, so the window still opens big enough for every
    tab; the window is then clamped to the screen by the caller and the scrollbars take over.
    The mouse wheel scrolls it too, unless the pointer is over something that scrolls by itself (a list, a text box,
    a slider, a drop-down), which keeps its own wheel.
    """
    POLL_MS = 250

    def __init__(self, master, bg=None, **kw):
        super().__init__(master, bg=bg or P["bg"], **kw)
        self._bg = bg or P["bg"]
        self.canvas = tk.Canvas(self, bg=self._bg, highlightthickness=0, bd=0)
        self.vbar = Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.hbar = Scrollbar(self, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=self.vbar.set, xscrollcommand=self.hbar.set)
        self.inner = tk.Frame(self.canvas, bg=self._bg)
        self._win = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self._req = (0, 0)
        self._shown = (None, None)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.bind("<Configure>", lambda e: self.sync(), add="+")
        if not ScrollFrame._wheel_bound:      # once per program: the newest scroll area (the window is rebuilt now
            ScrollFrame._wheel_bound = True   # and then, e.g. for a new display colour) gets the wheel
            self.bind_all("<MouseWheel>", lambda e: ScrollFrame._to_current(e, False), add="+")
            self.bind_all("<Shift-MouseWheel>", lambda e: ScrollFrame._to_current(e, True), add="+")
        ScrollFrame._current = self
        self.after(self.POLL_MS, self._poll)

    _wheel_bound = False
    _current = None

    @staticmethod
    def _to_current(e, horizontal):
        cur = ScrollFrame._current
        try:
            if cur is not None and cur.winfo_exists():
                cur._wheel(e, horizontal)
        except tk.TclError:
            pass

    def _poll(self):
        try:
            if not self.winfo_exists():
                return
            self.sync()
            self.after(self.POLL_MS, self._poll)
        except tk.TclError:
            pass

    def sync(self):
        """Re-measure the contents: size the canvas request, the inner frame, and show / hide the scrollbars."""
        try:
            rw, rh = self.inner.winfo_reqwidth(), self.inner.winfo_reqheight()
            if (rw, rh) != self._req:
                self._req = (rw, rh)
                self.canvas.configure(width=rw, height=rh)     # the window's own size request (and so its opening size)
            avail_w, avail_h = self.winfo_width(), self.winfo_height()
            if avail_w <= 1 or avail_h <= 1:
                return                                          # not on screen yet
            bar_w = self.vbar.winfo_reqwidth() or 14
            bar_h = self.hbar.winfo_reqheight() or 14
            need_v = rh > avail_h
            need_h = rw > avail_w - (bar_w if need_v else 0)
            if need_h and not need_v:
                need_v = rh > avail_h - bar_h
            if (need_v, need_h) != self._shown:
                self._shown = (need_v, need_h)
                if need_v:
                    self.vbar.grid(row=0, column=1, sticky="ns")
                else:
                    self.vbar.grid_remove()
                if need_h:
                    self.hbar.grid(row=1, column=0, sticky="ew")
                else:
                    self.hbar.grid_remove()
                self.update_idletasks()
            cw = max(self.canvas.winfo_width(), 1)
            ch = max(self.canvas.winfo_height(), 1)
            w, h = max(cw, rw), max(ch, rh)
            self.canvas.itemconfigure(self._win, width=w, height=h)
            # The scroll position is never touched here: a quick re-measure (a page switch, the Current Action box
            # growing a line) must not throw the view back to the top. The canvas keeps the view inside the scroll
            # region by itself (confine), so when the contents really get shorter it only moves as far as it has to.
            self.canvas.configure(scrollregion=(0, 0, w, h))
        except tk.TclError:
            pass

    def scroll_state(self):
        """Where the view is, as fractions (x, y): to put it back after the window is rebuilt."""
        try:
            return self.canvas.xview()[0], self.canvas.yview()[0]
        except tk.TclError:
            return 0.0, 0.0

    def restore_scroll(self, state):
        """Put the view back where scroll_state() found it, once the new layout has settled (tried twice: the
        first layout of a rebuilt window can still be changing a moment later)."""
        x, y = state

        def put():
            try:
                self.sync()
                self.update_idletasks()
                if y > 0:
                    self.canvas.yview_moveto(y)
                if x > 0:
                    self.canvas.xview_moveto(x)
            except tk.TclError:
                pass
        for ms in (30, 200):
            self.after(ms, put)

    def _owns_wheel(self, widget):
        """True when this widget (or a parent up to this frame) scrolls by itself."""
        w = widget
        while w is not None and w is not self:
            try:
                if w.winfo_class() in ("Text", "Listbox", "TCombobox", "Spinbox", "TSpinbox", "Treeview"):
                    return True
                if w is not self.canvas and w.bind("<MouseWheel>"):
                    return True
                w = w.master
            except (tk.TclError, KeyError, AttributeError):
                return False
        return False

    def _wheel(self, e, horizontal=False):
        try:
            w = self.winfo_containing(e.x_root, e.y_root)
            if w is None or not str(w).startswith(str(self)) or self._owns_wheel(w):
                return
            steps = -1 if e.delta > 0 else 1
            if horizontal and self._shown[1]:
                self.canvas.xview_scroll(steps * 3, "units")
            elif self._shown[0]:
                self.canvas.yview_scroll(steps * 3, "units")
        except (tk.TclError, KeyError, AttributeError):
            pass


SYNC_MAX = 0.060          # a layout this quick is done RIGHT AWAY for every size the drag sends: the panel and the
                          # window edge move together, like other programs (no half-drawn strip between them)
LIVE_MIN_GAP = 0.033      # slower PCs: laid out at a pace it can keep up with, at most ~30 times a second ...
LIVE_COST_SHARE = 0.6     # ... and never more than 60% of the time (a layout that takes 45 ms runs every 75 ms)


class _PaintBatch:
    """Windows only: switch a window's drawing off (WM_SETREDRAW) while its widgets are moved, then draw it ONCE.
    Without it each of the ~60 widgets a resize step moves repaints itself and the parts it uncovered, one by one."""

    def __init__(self, widget):
        self.hwnd = None
        if sys.platform != "win32":
            return
        try:
            import ctypes
            u = ctypes.WinDLL("user32")
            u.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
            u.RedrawWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
            self.u, self.hwnd = u, widget.winfo_id()
        except Exception:
            self.hwnd = None

    def __enter__(self):
        if self.hwnd:
            try:
                self.u.SendMessageW(self.hwnd, 0x000B, 0, 0)          # WM_SETREDRAW off
            except Exception:
                self.hwnd = None
        return self

    def __exit__(self, *exc):
        if self.hwnd:
            try:
                self.u.SendMessageW(self.hwnd, 0x000B, 1, 0)          # WM_SETREDRAW on (always, even after an error)
                # RDW_INVALIDATE | RDW_ERASE | RDW_ALLCHILDREN | RDW_FRAME: everything drawn once, by Tk, as usual
                self.u.RedrawWindow(self.hwnd, None, None, 0x0001 | 0x0004 | 0x0080 | 0x0400)
            except Exception:
                pass
        return False


def fit_shell(root, shell, clock=None, batch_paint=True, report=print):
    """
    The whole panel lives in one frame (`shell`) laid over the window, and is sized by THIS function, not by Tk on
    every pixel: on Windows every Frame and Label is a window of its own (~400 here) and laying them all out for each
    of the dozens of size events a drag sends a second is what made resizing crawl. While the window is being
    resized the panel is laid out LIVE at a pace it can keep up with: as often as ~30 times a second, but spending at
    most half the time laying out (measured as it goes), so the window edge never waits on the panel. The last size
    is always laid out. On Windows the panel's drawing is switched off while its widgets move and it is drawn once
    after (batch_paint). After each resize the bot log gets one line: how many layouts, and how long they took.
    """
    import time as _t
    now = clock or _t.perf_counter
    root._john76_shell = shell
    shell.place(x=0, y=0, relwidth=1, relheight=1)
    root._john76_shell_opts = {"batch": batch_paint, "report": report}
    if getattr(root, "_john76_shell_watch", False):
        return
    root._john76_shell_watch = True
    st = {"size": None, "id": None, "cost": 0.0, "last": 0.0, "times": [], "draws": [], "end_id": None}

    def summary():
        st["end_id"] = None
        ts, ds = st["times"], st["draws"]
        if ts:
            msg = (f"Control Panel resize: {len(ts)} layouts, layout avg {1000 * sum(ts) / len(ts):.0f} ms "
                   f"(max {1000 * max(ts):.0f} ms)")
            if ds:
                msg += f", drawing after avg {1000 * sum(ds) / len(ds):.0f} ms (max {1000 * max(ds):.0f} ms)"
            try:
                root._john76_shell_opts["report"](msg + ".")
            except Exception:
                pass
        st["times"], st["draws"] = [], []

    def drawn(t1):
        st["draws"].append(now() - t1)       # how long the window's own drawing / events took after the layout

    def layout():
        st["id"] = None
        s = getattr(root, "_john76_shell", None)
        if s is None or not s.winfo_exists():
            return
        w, h = st["size"]
        t0 = now()
        batch = _PaintBatch(s) if root._john76_shell_opts["batch"] else None
        try:
            if batch:
                batch.__enter__()
            s.place_configure(relwidth=0, relheight=0, width=w, height=h)
            root.update_idletasks()
        finally:
            if batch:
                batch.__exit__(None, None, None)
        t1 = now()
        took = t1 - t0
        st["times"].append(took)
        root.after(0, drawn, t1)
        st["cost"] = took if st["cost"] == 0 else 0.6 * st["cost"] + 0.4 * took
        st["last"] = t1
        if st["end_id"]:
            root.after_cancel(st["end_id"])
        st["end_id"] = root.after(700, summary)
        if (s.winfo_width(), s.winfo_height()) != st["size"] and st["id"] is None:
            schedule()                              # the window moved on meanwhile: follow it

    def schedule():
        gap = max(LIVE_MIN_GAP, st["cost"] / LIVE_COST_SHARE)
        wait = max(0.0, st["last"] + gap - now())
        st["id"] = root.after(int(wait * 1000), layout)

    def on(e):
        if (e.width, e.height) == st["size"]:
            return
        first = st["size"] is None
        st["size"] = (e.width, e.height)
        if first:
            return
        if st["cost"] <= SYNC_MAX:
            if st["id"]:
                root.after_cancel(st["id"])
                st["id"] = None
            layout()                     # now, in step with the window edge (Windows sends the next size after)
        elif st["id"] is None:
            schedule()
    on_root_configure(root, on)


# ---------------------------------------------------------------- tab pictures, prepared off the UI thread
_pil_cache = {}          # (name, h, w, palette key) -> ("anim", [(PIL, ms)]) | ("still", PIL) | None
_pil_lock = __import__("threading").Lock()
_jobs = None             # priority queue of (priority, n, (name, h, w, palette snapshot)) for the one picture worker
_queued = set()
_worker = None
_job_n = [0]
_urgent_keys = set()      # pictures already moved to the front (the tab polls while it waits: ask once)


def _palette_key():
    return current["preset"], current["accent"]


def prepare_picture(name, height, width, pal=None):
    """Cut out (once) and colour a tab picture for one palette snapshot, on the window background colour. Pure
    Pillow / numpy work, safe in a thread."""
    pal = pal or palette_snapshot()
    key = (name, height, width, pal["key"])
    with _pil_lock:
        if key in _pil_cache:
            return _pil_cache[key]
    try:
        base = _picture_base(name, height, width)
        val = _colour_base(base, pal, matte=pal["P"]["bg"]) if base else None
    except Exception:
        val = None
    with _pil_lock:
        _pil_cache[key] = val
    return val


_latest = {"key": None}  # the display colour pictures were last asked for: jobs for an older one are dropped


def _work():
    while True:
        _, _, (name, height, width, pal) = _jobs.get()
        try:
            if pal["key"] == _latest["key"]:
                prepare_picture(name, height, width, pal)
        finally:
            with _pil_lock:
                _queued.discard((name, height, width, pal["key"]))
                _urgent_keys.discard((name, height, width, pal["key"]))


def _queue_picture(name, height, width, pal, urgent=False):
    """Hand a picture to the one background worker (started on first use); nothing if it is done or queued. An
    urgent one (the tab being looked at) jumps the queue: it is not stuck behind the other tabs' pictures."""
    global _jobs, _worker
    import queue
    import threading
    key = (name, height, width, pal["key"])
    with _pil_lock:
        _latest["key"] = pal["key"]
        if key in _pil_cache or (key in _queued and (not urgent or key in _urgent_keys)):
            return
        if urgent:
            _urgent_keys.add(key)
        # pictures coloured for another display colour aren't needed any more (an 84-frame GIF is ~35 MB)
        for k in [k for k in _pil_cache if k[3] != pal["key"]]:
            del _pil_cache[k]
        _queued.add(key)
        if _jobs is None:
            _jobs = queue.PriorityQueue()
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_work, name="tab pictures", daemon=True)
            _worker.start()
        _job_n[0] += 1
        n = _job_n[0]
    _jobs.put((0 if urgent else 1, n, (name, height, width, pal)))


def preload_pictures(names, height, width):
    """Prepare these pictures in the background, first name first, for the display colour as it is now."""
    pal = palette_snapshot()
    for n in names:
        _queue_picture(n, height, width, pal)


def tab_picture(name, height, width):
    """
    What to show for a tab, on the UI thread: ("anim", [(callable -> PhotoImage, ms)]), ("still", PhotoImage),
    None (no picture), or "pending" (still being prepared: ask again shortly).
    """
    pal = palette_snapshot()
    key = (name, height, width, pal["key"])
    if key in _brand_cache:
        return _brand_cache[key]
    with _pil_lock:
        ready = key in _pil_cache
        val = _pil_cache.get(key)
    if not ready:
        _queue_picture(name, height, width, pal, urgent=True)   # someone is looking at this tab: first in line
        return "pending"
    out = None
    try:
        if val and val[0] == "anim":
            out = ("anim", [(_LazyPhoto(f), ms) for f, ms in val[1]])
        elif val:
            from PIL import ImageTk
            out = ("still", ImageTk.PhotoImage(val[1]))
    except Exception:
        out = None
    _brand_cache[key] = out
    return out


# ---------------------------------------------------------------- Panel
class Panel(tk.Frame):
    """A titled panel: a dark title strip with a gold edge, then the body (put children in .body)."""

    def __init__(self, master, text="", padx=10, pady=8, **kw):
        super().__init__(master, bg=P["panel"], highlightthickness=1, highlightbackground=P["line"], bd=0)
        self.head = tk.Frame(self, bg=P["header"])
        self.head.pack(fill="x")
        self.edge = tk.Frame(self.head, bg=P["gold"], width=3)
        self.edge.pack(side="left", fill="y")
        self.title = tk.Label(self.head, text=str(text).upper(), font=FONT["h"], bg=P["header"], fg=P["cream"],
                              anchor="w", padx=8, pady=4)
        self.title.pack(side="left")
        self.head_right = tk.Frame(self.head, bg=P["header"])
        self.head_right.pack(side="right", padx=(0, 8))
        self.body = tk.Frame(self, bg=P["panel"], padx=padx, pady=pady)
        self.body.pack(fill="both", expand=True)

    def set_title(self, text):
        self.title.config(text=str(text).upper())

    def set_locked(self, locked):
        """A locked panel (bot running): the gold edge and title dim."""
        self.edge.config(bg=P["gold_dim"] if locked else P["gold"])
        self.title.config(fg=P["cream_dim"] if locked else P["cream"])


def label(master, text="", role="body", fg=None, **kw):
    bg = kw.pop("bg", None) or _bg(master)
    return tk.Label(master, text=text, font=FONT[role], fg=fg or P["cream"], bg=bg, **kw)


def note(master, text="", **kw):
    """Small secondary text (explanations under a control)."""
    kw.setdefault("anchor", "w")
    kw.setdefault("justify", "left")
    return label(master, text, role="small", fg=kw.pop("fg", P["cream_dim"]), **kw)


def rule(master, color=None, pady=6):
    f = tk.Frame(master, bg=color or P["line"], height=1)
    f.pack(fill="x", pady=pady)
    return f


def typing_in(widget):
    """True while the keyboard is in a text field (single-key shortcuts must not fire there)."""
    try:
        return widget.winfo_class() in ("Entry", "TEntry", "TCombobox", "Text", "Listbox", "Spinbox")
    except Exception:
        return False


def _bg(w):
    try:
        return w.cget("bg")
    except Exception:
        return P["panel"]


# ---------------------------------------------------------------- Button
class Button(tk.Canvas):
    """
    Flat, drawn button in the game's hint-bar language: 'KEY) LABEL'. Hover / focus fills it with the yellow
    selection bar, like a selected menu row.
      kind: primary (yellow, the one main action) | default | ghost (text only) | danger
    Accepts config(text=, state=, command=) like a tk.Button.
    """

    @staticmethod
    def styles():   # rest fill, rest outline, rest text, hover fill, hover text (read each draw: palette can change)
        return {
            "primary": (P["gold"], P["gold"], P["ink"], P["gold_hi"], P["ink"]),
            "default": (P["panel_hi"], P["gold_dim"], P["cream"], P["gold"], P["ink"]),
            "ghost":   (None, None, P["cream_dim"], None, P["gold"]),
            "danger":  (P["panel_hi"], P["red"], P["red"], P["red"], P["ink"]),
        }

    def __init__(self, master, text="", command=None, kind="default", key=None, width=None, height=30,
                 small=False, bg=None):
        self._bgc = bg or _bg(master)
        super().__init__(master, height=height, bg=self._bgc, highlightthickness=0, bd=0, cursor="hand2",
                         takefocus=1)
        self._text, self._key, self._cmd, self._kind = text, key, command, kind
        self._font = FONT["button_s" if small else "button"]
        self._keyfont = FONT["small"]
        self._fixed_w = width
        self._state, self._hover, self._down, self._focus = "normal", False, False, False
        self._size()
        self.bind("<Enter>", lambda e: self._set(hover=True))
        self.bind("<Leave>", lambda e: self._set(hover=False, down=False))
        self.bind("<ButtonPress-1>", lambda e: self._set(down=True))
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<FocusIn>", lambda e: self._set(focus=True))
        self.bind("<FocusOut>", lambda e: self._set(focus=False))
        self.bind("<Return>", lambda e: self.invoke())
        self.bind("<space>", lambda e: self.invoke())
        self._drawn_size = None
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, e):
        """Redraw only when the size really changed: Windows sends one for every pixel of a window drag."""
        if (e.width, e.height) != self._drawn_size:
            self._draw()

    def _label(self):
        return str(self._text).upper()

    def _size(self):
        w = self._font.measure(self._label()) + 28
        if self._key:
            w += self._keyfont.measure(f"{self._key})") + 6
        tk.Canvas.configure(self, width=self._fixed_w or w)
        self._draw()

    def _set(self, **kw):
        for k, v in kw.items():
            setattr(self, "_" + k, v)
        self._draw()

    def _release(self, e):
        inside = 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height()
        self._set(down=False)
        if inside:
            self.invoke()

    def invoke(self):
        if self._state != "disabled" and self._cmd:
            self._cmd()

    def _draw(self):
        self.delete("all")
        w = int(self.cget("width")) if not self.winfo_ismapped() else max(self.winfo_width(), 1)
        h = int(self.cget("height")) if not self.winfo_ismapped() else max(self.winfo_height(), 1)
        self._drawn_size = (w, h)
        fill, outline, fg, hfill, hfg = self.styles()[self._kind]
        if self._state == "disabled":
            fill = P["panel"] if fill else None
            outline = P["line"] if outline else None
            fg = P["off"]
        elif self._hover or self._focus:
            fill = hfill if self._kind != "ghost" else None
            fg = hfg
            if self._kind == "default":
                outline = P["gold"]
        if self._down and self._state != "disabled" and fill:
            fill = P["gold_dim"] if self._kind in ("primary", "default") else fill
        if fill or outline:
            self.create_rectangle(0, 0, w - 1, h - 1, fill=fill or "", outline=outline or "", width=1)
        x = w / 2
        label = self._label()
        if self._key:
            kw_ = self._keyfont.measure(f"{self._key})") + 6
            total = kw_ + self._font.measure(label)
            x0 = (w - total) / 2
            keyfg = fg if (self._hover or self._focus or self._kind == "primary") else P["gold"]
            if self._state == "disabled":
                keyfg = P["off"]
            self.create_text(x0, h / 2, text=f"{self._key})", font=self._keyfont, fill=keyfg, anchor="w")
            self.create_text(x0 + kw_, h / 2, text=label, font=self._font, fill=fg, anchor="w")
        else:
            self.create_text(x, h / 2, text=label, font=self._font, fill=fg)

    def configure(self, cnf=None, **kw):
        kw = dict(cnf or {}, **kw)
        changed = False
        if "text" in kw:
            self._text = kw.pop("text")
            changed = True
        if "command" in kw:
            self._cmd = kw.pop("command")
        if "state" in kw:
            st = str(kw.pop("state"))
            self._state = "disabled" if st == "disabled" else "normal"
            tk.Canvas.configure(self, cursor="arrow" if self._state == "disabled" else "hand2")
            self._draw()
        if "relief" in kw:
            kw.pop("relief")
        if kw:
            tk.Canvas.configure(self, **kw)
        if changed:
            self._size()

    config = configure

    def cget(self, key):
        if key == "text":
            return self._text
        if key == "state":
            return self._state
        return tk.Canvas.cget(self, key)


# ---------------------------------------------------------------- Check
class Check(tk.Frame):
    """A square check box (filled yellow when on) with its label. Same variable / command / state API as tk."""

    def __init__(self, master, text="", variable=None, command=None, bg=None):
        self._bgc = bg or _bg(master)
        super().__init__(master, bg=self._bgc, cursor="hand2")
        self.var = variable if variable is not None else tk.BooleanVar(value=False)
        self._cmd, self._state, self._hover = command, "normal", False
        self.box = tk.Canvas(self, width=14, height=14, bg=self._bgc, highlightthickness=0, bd=0)
        self.box.pack(side="left", pady=1)
        self.text = tk.Label(self, text=text, font=FONT["body"], bg=self._bgc, fg=P["cream"], padx=5)
        self.text.pack(side="left")
        for w in (self, self.box, self.text):
            w.bind("<Button-1>", self._toggle)
            w.bind("<Enter>", lambda e: self._set_hover(True))
            w.bind("<Leave>", lambda e: self._set_hover(False))
        self.var.trace_add("write", lambda *a: self._draw())
        self._draw()

    def _set_hover(self, h):
        self._hover = h
        self._draw()

    def _toggle(self, _e=None):
        if self._state == "disabled":
            return
        self.var.set(not self.var.get())
        if self._cmd:
            self._cmd()

    def _draw(self):
        c = self.box
        c.delete("all")
        on = bool(self.var.get())
        off = self._state == "disabled"
        edge = P["off"] if off else (P["gold"] if (self._hover or on) else P["gold_dim"])
        c.create_rectangle(1, 1, 13, 13, outline=edge, fill=P["field"])
        if on:
            c.create_rectangle(4, 4, 10, 10, fill=P["off"] if off else P["gold"], outline="")
        self.text.config(fg=P["off"] if off else P["cream"])

    def configure(self, cnf=None, **kw):
        kw = dict(cnf or {}, **kw)
        if "state" in kw:
            self._state = "disabled" if str(kw.pop("state")) == "disabled" else "normal"
            for w in (self, self.box, self.text):
                tk.Widget.configure(w, cursor="arrow" if self._state == "disabled" else "hand2")
            self._draw()
        if kw:
            tk.Frame.configure(self, **kw)

    config = configure

    def cget(self, key):
        return self._state if key == "state" else tk.Frame.cget(self, key)


# ---------------------------------------------------------------- Entry / Listbox / Text
def Entry(master, **kw):
    opts = dict(bg=P["field"], fg=P["cream"], insertbackground=P["gold"], relief="flat", bd=0,
                highlightthickness=1, highlightbackground=P["line"], highlightcolor=P["gold"],
                disabledbackground=P["panel"], disabledforeground=P["off"], selectbackground=P["gold"],
                selectforeground=P["ink"], font=FONT["body"])
    opts.update(kw)
    e = tk.Entry(master, **opts)
    return e


def style_listbox(lb):
    lb.config(bg=P["field"], fg=P["cream"], selectbackground=P["gold"], selectforeground=P["ink"],
              highlightthickness=1, highlightbackground=P["line"], highlightcolor=P["gold"], relief="flat",
              bd=0, activestyle="none", disabledforeground=P["off"], font=FONT["body"])
    return lb


def Scrollbar(master, **kw):
    orient = kw.get("orient", "vertical")
    return ttk.Scrollbar(master, style=f"Vault.{'Vertical' if orient == 'vertical' else 'Horizontal'}.TScrollbar",
                         **kw)


# ---------------------------------------------------------------- Dropdown
class Dropdown(tk.Frame):
    """A field that opens a list of choices under it (the selected one on the yellow bar)."""

    def __init__(self, master, variable, values, command=None, width=22, bg=None):
        super().__init__(master, bg=P["field"], highlightthickness=1, highlightbackground=P["line"],
                         cursor="hand2")
        self.var, self.values, self._cmd, self._state = variable, list(values), command, "normal"
        self.text = tk.Label(self, textvariable=variable, font=FONT["body"], bg=P["field"], fg=P["cream"],
                             anchor="w", width=width, padx=6, pady=3)
        self.text.pack(side="left", fill="x", expand=True)
        self.arrow = tk.Label(self, text="▾", font=FONT["body_b"], bg=P["field"], fg=P["gold"], padx=6)
        self.arrow.pack(side="right")
        self._pop = None
        for w in (self, self.text, self.arrow):
            w.bind("<Button-1>", self.open)
            w.bind("<Enter>", lambda e: self._edge(True))
            w.bind("<Leave>", lambda e: self._edge(False))

    def _edge(self, on):
        if self._state != "disabled":
            self.config(highlightbackground=P["gold"] if on else P["line"])

    def open(self, _e=None):
        if self._state == "disabled":
            return
        if self._pop is not None and self._pop.winfo_exists():
            self._close()
            return
        pop = tk.Toplevel(self)
        pop.overrideredirect(True)
        pop.configure(bg=P["gold_dim"])
        x, y = self.winfo_rootx(), self.winfo_rooty() + self.winfo_height()
        inner = tk.Frame(pop, bg=P["panel"])
        inner.pack(padx=1, pady=1, fill="both")
        for v in self.values:
            sel = v == self.var.get()
            row = tk.Label(inner, text=v, font=FONT["body"], anchor="w", padx=8, pady=3,
                           bg=P["gold"] if sel else P["panel"], fg=P["ink"] if sel else P["cream"])
            row.pack(fill="x")
            row.bind("<Enter>", lambda e, r=row: r.config(bg=P["gold"], fg=P["ink"]))
            row.bind("<Leave>", lambda e, r=row, s=sel: r.config(bg=P["gold"] if s else P["panel"],
                                                                 fg=P["ink"] if s else P["cream"]))
            row.bind("<Button-1>", lambda e, v=v: self._choose(v))
        pop.update_idletasks()
        pop.geometry(f"{max(self.winfo_width(), pop.winfo_reqwidth())}x{pop.winfo_reqheight()}+{x}+{y}")
        pop.bind("<Escape>", lambda e: self._close())

        def outside(e):   # with the grab, a click anywhere else lands here: close
            if not (0 <= e.x_root - pop.winfo_rootx() <= pop.winfo_width()
                    and 0 <= e.y_root - pop.winfo_rooty() <= pop.winfo_height()):
                self._close()
        pop.bind("<Button-1>", outside, add="+")
        pop.focus_set()
        try:
            pop.grab_set()
        except tk.TclError:
            pass
        self._pop = pop

    def _close(self):
        if self._pop is not None:
            try:
                self._pop.destroy()
            except tk.TclError:
                pass
        self._pop = None

    def _choose(self, v):
        self._close()
        self.var.set(v)
        if self._cmd:
            self._cmd(v)

    def configure(self, cnf=None, **kw):
        kw = dict(cnf or {}, **kw)
        if "state" in kw:
            self._state = "disabled" if str(kw.pop("state")) == "disabled" else "normal"
            off = self._state == "disabled"
            self.text.config(fg=P["off"] if off else P["cream"])
            self.arrow.config(fg=P["off"] if off else P["gold"])
            for w in (self, self.text, self.arrow):
                tk.Widget.configure(w, cursor="arrow" if off else "hand2")
        if kw:
            tk.Frame.configure(self, **kw)

    config = configure

    def cget(self, key):
        return self._state if key == "state" else tk.Frame.cget(self, key)


# ---------------------------------------------------------------- Slider (the Pip-Boy's colour sliders)
class Slider(tk.Canvas):
    """A flat 0-255 slider: track, filled part in the colour it controls, a square knob, the value on the right.
    Drag, click, mouse wheel or Left / Right change it; command(value) on every change."""

    def __init__(self, master, value=0, command=None, colour=None, length=190, bg=None):
        self._bgc = bg or _bg(master)
        super().__init__(master, width=length + 40, height=20, bg=self._bgc, highlightthickness=0, bd=0,
                         cursor="hand2", takefocus=1)
        self.value, self._cmd, self.colour, self.length = int(value), command, colour or P["gold"], length
        for ev in ("<Button-1>", "<B1-Motion>"):
            self.bind(ev, lambda e: self.set(round((e.x - 6) / (self.length - 12) * 255)))
        self.bind("<MouseWheel>", lambda e: self.set(self.value + (4 if e.delta > 0 else -4)))
        self.bind("<Left>", lambda e: self.set(self.value - 1))
        self.bind("<Right>", lambda e: self.set(self.value + 1))
        self.bind("<FocusIn>", lambda e: self._draw())
        self.bind("<FocusOut>", lambda e: self._draw())
        self._draw()

    def set(self, v, notify=True):
        v = max(0, min(255, int(v)))
        if v != self.value:
            self.value = v
            self._draw()
            if notify and self._cmd:
                self._cmd(v)

    def _draw(self):
        self.delete("all")
        x0, x1, y = 6, self.length - 6, 10
        x = x0 + (x1 - x0) * self.value / 255
        self.create_rectangle(x0, y - 2, x1, y + 2, fill=P["field"], outline=P["line"])
        self.create_rectangle(x0, y - 2, x, y + 2, fill=self.colour, outline="")
        focus = self.focus_get() is self
        self.create_rectangle(x - 5, y - 7, x + 5, y + 7, fill=P["gold"] if focus else P["cream"], outline="")
        self.create_text(self.length + 34, y, text=str(self.value), font=FONT["small"], fill=P["cream_dim"],
                         anchor="e")


# ---------------------------------------------------------------- Tooltip
class Tooltip:
    """Hover help: a small dark card with a gold edge, after half a second."""

    def __init__(self, widget, text, wrap=260):
        self.widget, self.text, self.wrap = widget, text, wrap
        self._id = self._tw = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _e=None):
        self._cancel()
        self._id = self.widget.after(500, self._show)

    def _cancel(self):
        if self._id:
            self.widget.after_cancel(self._id)
            self._id = None

    def _show(self):
        x = self.widget.winfo_rootx() + 12
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        tw = tk.Toplevel(self.widget)
        tw.overrideredirect(True)
        tw.configure(bg=P["gold_dim"])
        tk.Label(tw, text=self.text, justify="left", wraplength=self.wrap, font=FONT["small"], bg=P["panel"],
                 fg=P["cream"], padx=8, pady=5).pack(padx=1, pady=1)
        tw.geometry(f"+{x}+{y}")
        self._tw = tw

    def _hide(self, _e=None):
        self._cancel()
        if self._tw is not None:
            self._tw.destroy()
            self._tw = None


# ---------------------------------------------------------------- dialogs (the game's message box)
def ask(parent, title, message, options=("OK",), default=0, cancel=None, tone="info"):
    """
    Modal message box in the game's style: title, text, then the choices stacked, the selected one on the yellow
    bar. Up / Down move, Enter picks, Tab / Esc cancel (returns `cancel`, None if not given).
    """
    root = parent.winfo_toplevel() if parent is not None else tk._default_root
    win = tk.Toplevel(root)
    win.withdraw()
    win.title(title)
    win.transient(root)
    win.resizable(False, False)
    win.configure(bg=P["gold"] if tone != "error" else P["red"])
    dark_title_bar(win)
    box = tk.Frame(win, bg=P["panel"], padx=26, pady=18)
    box.pack(padx=2, pady=2)
    tk.Label(box, text=title, font=FONT["dialog_title"], bg=P["panel"],
             fg=P["red"] if tone == "error" else P["cream"]).pack()
    tk.Label(box, text=message, font=FONT["body"], bg=P["panel"], fg=P["cream"], wraplength=440,
             justify="center").pack(pady=(10, 14))
    state = {"i": default, "result": cancel}
    rows = []

    def paint():
        for i, r in enumerate(rows):
            sel = i == state["i"]
            r.config(bg=P["gold"] if sel else P["panel"], fg=P["ink"] if sel else P["cream"])

    def pick(i):
        state["result"] = i
        win.destroy()

    for i, opt in enumerate(options):
        r = tk.Label(box, text=opt, font=FONT["body_b"], bg=P["panel"], fg=P["cream"], pady=3,
                     width=max(12, max(len(o) for o in options) + 4), cursor="hand2")
        r.pack(pady=1)
        r.bind("<Enter>", lambda e, i=i: (state.__setitem__("i", i), paint()))
        r.bind("<Button-1>", lambda e, i=i: pick(i))
        rows.append(r)
    paint()
    hints = "ENTER) SELECT" + ("    TAB) CANCEL" if cancel is not None or len(options) > 1 else "")
    tk.Label(box, text=hints, font=FONT["tiny"], bg=P["panel"], fg=P["cream_dim"]).pack(pady=(14, 0))

    def move(d):
        state["i"] = (state["i"] + d) % len(options)
        paint()

    win.bind("<Up>", lambda e: move(-1))
    win.bind("<Down>", lambda e: move(1))
    win.bind("<Return>", lambda e: pick(state["i"]))
    win.bind("<Tab>", lambda e: pick(cancel) if cancel is not None else win.destroy())
    win.bind("<Escape>", lambda e: pick(cancel) if cancel is not None else win.destroy())
    win.protocol("WM_DELETE_WINDOW", lambda: pick(cancel) if cancel is not None else win.destroy())
    win.update_idletasks()
    w, h = win.winfo_reqwidth(), win.winfo_reqheight()
    try:
        px, py = root.winfo_rootx() + (root.winfo_width() - w) // 2, root.winfo_rooty() + (root.winfo_height() - h) // 3
    except Exception:
        px, py = 200, 200
    win.geometry(f"+{max(0, px)}+{max(0, py)}")
    win.deiconify()
    win.lift()
    win.focus_force()
    try:
        win.grab_set()
    except tk.TclError:
        pass
    root.wait_window(win)
    return state["result"]


def info(parent, title, message):
    ask(parent, title, message, ("OK",), cancel=0)


def warn(parent, title, message):
    ask(parent, title, message, ("OK",), cancel=0, tone="warn")


def error(parent, title, message):
    ask(parent, title, message, ("OK",), cancel=0, tone="error")


def yesno(parent, title, message):
    return ask(parent, title, message, ("Yes", "No"), default=0, cancel=1) == 0
