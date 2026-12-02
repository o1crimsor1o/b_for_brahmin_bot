"""
Original artwork for "B for Brahmin Bot": a two-headed cow, drawn with Pillow (no source images).

    python tools/brahmin_art.py          -> writes everything below into src/brand/ and docs/

    src/brand/emblem.png, logo.png     one-colour marks the Control Panel recolours: dark shape on white, white
                                       inside = see-through (badge, front view / side view silhouette)
    src/brand/tab_*.png                the picture under Session Stats for each tab, in the brahmin colours
    src/brand/icon.png                 the app-menu and window icon, full colour
    docs/banner.png                    the README's header
"""
import math
import os
import subprocess
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFont

SS = 4                      # supersampling: draw 4x, then shrink with a good filter for smooth edges
INK, PAPER = (34, 34, 34), (255, 255, 255)


def bezier(p0, p1, p2, n=60):
    return [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
             (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]) for t in (i / n for i in range(n + 1))]


def stroke(d, pts, w0, w1, fill):
    """A tapering stroke along points (width w0 -> w1)."""
    for i, (x, y) in enumerate(pts):
        r = (w0 + (w1 - w0) * i / max(1, len(pts) - 1)) / 2
        d.ellipse((x - r, y - r, x + r, y + r), fill=fill)


def rotate(pts, cx, cy, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return [(cx + (x - cx) * c - (y - cy) * s, cy + (x - cx) * s + (y - cy) * c) for x, y in pts]


def ellipse_pts(cx, cy, rx, ry, n=80):
    return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n)]


def head_front(d, cx, cy, s, tilt, fill, hole, inner_side):
    """One brahmin head seen from the front: long face, wide muzzle, horns (the inner one shorter, so the two heads'
    horns never cross), sideways ears, eyes and nostrils cut out."""
    def R(pts):
        return rotate(pts, cx, cy, tilt)
    for side in (-1, 1):
        inner = side == inner_side
        base = (cx + side * 0.26 * s, cy - 0.58 * s)
        if inner:
            pts = bezier(base, (cx + side * 0.55 * s, cy - 0.80 * s), (cx + side * 0.42 * s, cy - 1.10 * s))
            stroke(d, R(pts), 0.22 * s, 0.07 * s, fill)
        else:
            pts = bezier(base, (cx + side * 1.05 * s, cy - 0.70 * s), (cx + side * 0.92 * s, cy - 1.32 * s))
            stroke(d, R(pts), 0.26 * s, 0.07 * s, fill)
        ex = 0.50 if inner else 0.58
        d.polygon(R(ellipse_pts(cx + side * ex * s, cy - 0.30 * s, 0.22 * s, 0.10 * s)), fill=fill)
    face = [(cx - 0.36 * s, cy - 0.62 * s), (cx + 0.36 * s, cy - 0.62 * s), (cx + 0.29 * s, cy + 0.20 * s),
            (cx + 0.33 * s, cy + 0.55 * s), (cx - 0.33 * s, cy + 0.55 * s), (cx - 0.29 * s, cy + 0.20 * s)]
    d.polygon(R(face), fill=fill)
    d.polygon(R(ellipse_pts(cx, cy - 0.60 * s, 0.36 * s, 0.14 * s)), fill=fill)
    d.polygon(R(ellipse_pts(cx, cy + 0.64 * s, 0.40 * s, 0.27 * s)), fill=fill)
    for side in (-1, 1):
        d.polygon(R(ellipse_pts(cx + side * 0.19 * s, cy - 0.20 * s, 0.065 * s, 0.085 * s)), fill=hole)
        d.polygon(R(ellipse_pts(cx + side * 0.15 * s, cy + 0.70 * s, 0.06 * s, 0.085 * s)), fill=hole)


def emblem(size=800):
    W = size * SS
    c = W / 2
    im = Image.new("RGB", (W, W), PAPER)
    d = ImageDraw.Draw(im)
    d.ellipse((c - 0.47 * W, c - 0.47 * W, c + 0.47 * W, c + 0.47 * W), fill=INK)
    d.ellipse((c - 0.435 * W, c - 0.435 * W, c + 0.435 * W, c + 0.435 * W), fill=PAPER)
    d.ellipse((c - 0.415 * W, c - 0.415 * W, c + 0.415 * W, c + 0.415 * W), fill=INK)
    # the two heads and their shared chest, drawn white on their own layer, then kept inside the disc
    layer = Image.new("L", (W, W), 0)
    ld = ImageDraw.Draw(layer)
    s = 0.19 * W
    ld.polygon(ellipse_pts(c, c + 0.50 * W, 0.30 * W, 0.30 * W), fill=255)        # chest / shoulders
    for side in (-1, 1):                                                              # one neck per head
        hx, hy = c + side * 0.165 * W, c + 0.03 * W
        ld.polygon([(hx - 0.045 * W, hy - 0.02 * W), (hx + 0.045 * W, hy - 0.02 * W),
                    (c + side * 0.16 * W, c + 0.24 * W), (c + side * 0.02 * W, c + 0.24 * W)], fill=255)
    head_front(ld, c - 0.165 * W, c + 0.03 * W, s, -20, 255, 0, inner_side=1)
    head_front(ld, c + 0.165 * W, c + 0.03 * W, s, 20, 255, 0, inner_side=-1)
    disc = Image.new("L", (W, W), 0)
    ImageDraw.Draw(disc).ellipse((c - 0.38 * W, c - 0.38 * W, c + 0.38 * W, c + 0.38 * W), fill=255)
    im.paste(PAPER, (0, 0), ImageChops.multiply(layer, disc))
    return im.resize((size, size), Image.LANCZOS)


def logo(w=900, h=374):
    W, H = w * SS, h * SS
    im = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(im)
    u = H / 100.0
    gx, gy = W * 0.40, 50 * u

    def body(fill, grow=0.0):
        d.polygon(ellipse_pts(gx, gy, 50 * u + grow, 23 * u + grow), fill=fill)
        d.polygon(ellipse_pts(gx + 30 * u, gy - 8 * u, 24 * u + grow, 19 * u + grow), fill=fill)   # shoulders
    body(INK)
    for lx in (gx - 38 * u, gx - 24 * u, gx + 24 * u, gx + 38 * u):
        d.rounded_rectangle((lx - 5.5 * u, gy + 10 * u, lx + 5.5 * u, 92 * u), radius=3 * u, fill=INK)
        d.rounded_rectangle((lx - 6.5 * u, 88 * u, lx + 6.5 * u, 95 * u), radius=2 * u, fill=INK)
    stroke(d, bezier((gx - 48 * u, gy - 10 * u), (gx - 62 * u, gy - 2 * u), (gx - 58 * u, gy + 24 * u)), 3.4 * u, 2.4 * u, INK)
    d.polygon(ellipse_pts(gx - 58 * u, gy + 28 * u, 3.8 * u, 6.5 * u), fill=INK)

    def head(hx, hy, ang, fill, eye, neck=True):
        def L(x, y):
            return rotate([(hx + x * u, hy + y * u)], hx, hy, ang)[0]
        if neck:   # from the shoulders to the back of the head
            stroke(d, bezier((gx + 40 * u, hy + 10 * u), (hx - 10 * u, hy + 4 * u), L(-6, 0)), 22 * u, 16 * u, fill)
        d.polygon(rotate(ellipse_pts(hx + 4 * u, hy, 14 * u, 8.5 * u), hx, hy, ang), fill=fill)            # skull
        d.polygon(rotate(ellipse_pts(hx + 15 * u, hy + 1.5 * u, 6.5 * u, 6.8 * u), hx, hy, ang), fill=fill)  # muzzle
        stroke(d, bezier(L(-4, -6), L(-6, -17), L(2, -20)), 5 * u, 1.6 * u, fill)                          # horn
        ex, ey = L(-9, -1)
        d.polygon(rotate(ellipse_pts(ex - 3 * u, ey + 1 * u, 6.5 * u, 2.4 * u), ex, ey, ang + 25), fill=fill)  # ear
        if eye:
            x, y = L(4, -2.5)
            d.ellipse((x - 1.6 * u, y - 1.6 * u, x + 1.6 * u, y + 1.6 * u), fill=PAPER)
    # back head (higher), then the front head with a thin paper outline so the two read as two
    head(gx + 64 * u, gy - 28 * u, 14, INK, True)
    o = 1.8 * u
    hx, hy, ang = gx + 80 * u, gy + 1 * u, 28
    for dx, dy in ((o, 0), (-o, 0), (0, o), (0, -o), (o, o), (-o, -o), (o, -o), (-o, o)):
        head(hx + dx, hy + dy, ang, PAPER, False, neck=False)
    head(hx, hy, ang, INK, True)
    body(INK)                     # the body over the necks' roots, clean
    return im.resize((w, h), Image.LANCZOS)


# ---------------------------------------------------------------- colour pictures
# The Control Panel's Brahmin colours (src/theme.py): skin pink, its shades, berry, teal metal, horn.
PINK, PINK_HI, SPOT = (244, 163, 190), (255, 196, 215), (168, 70, 111)
BERRY, BERRY_DEEP = (91, 30, 60), (51, 16, 31)
HORN, TEAL, TEAL_DEEP, AMBER = (233, 201, 160), (95, 211, 203), (47, 140, 136), (255, 196, 107)
CLEAR = (0, 0, 0, 0)
SCENE = (640, 600)          # every tab picture; the panel fits them into 356 x 300


def mask_of(mark):
    """A one-colour mark (dark on white) as a mask: 255 where the shape is."""
    return mark.convert("L").point(lambda v: 255 if v < 128 else 0)


def clipped(layer, mask):
    """layer (RGBA) kept only where mask is set."""
    a = ImageChops.multiply(layer.getchannel("A"), mask)
    out = layer.copy()
    out.putalpha(a)
    return out


def side_brahmin(width, flip=False):
    """The logo's two-headed brahmin in colour: pink hide with darker patches, eyes see-through. Facing right."""
    m = mask_of(logo())
    m = m.crop(m.getbbox())
    fig = Image.new("RGBA", m.size, PINK + (255,))
    fig.putalpha(m)
    spots = Image.new("RGBA", m.size, CLEAR)
    d = ImageDraw.Draw(spots)
    sx, sy = m.size[0] / 900 * 1.08, m.size[1] / 374 * 1.06      # the logo's own coordinates -> the crop
    for cx, cy, rx, ry in ((250, 130, 46, 26), (345, 190, 32, 19), (170, 185, 26, 18), (430, 120, 24, 17)):
        d.ellipse(((cx - rx) * sx, (cy - ry) * sy, (cx + rx) * sx, (cy + ry) * sy), fill=SPOT + (255,))
    fig.alpha_composite(clipped(spots, m))
    h = round(fig.height * width / fig.width)
    fig = fig.convert("RGBa").resize((width, h), Image.LANCZOS).convert("RGBA")
    return fig.transpose(Image.FLIP_LEFT_RIGHT) if flip else fig


def gear(d, cx, cy, r_out, r_in, teeth, fill, hole=None, hole_r=0):
    pts = []
    for i in range(teeth * 4):
        a = 2 * math.pi * i / (teeth * 4)
        r = r_out if i % 4 in (1, 2) else r_in
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    d.polygon(pts, fill=fill)
    if hole:
        d.ellipse((cx - hole_r, cy - hole_r, cx + hole_r, cy + hole_r), fill=hole)


def star(d, cx, cy, r, fill, points=5):
    pts = []
    for i in range(points * 2):
        a = -math.pi / 2 + math.pi * i / points
        rr = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    d.polygon(pts, fill=fill)


def shadow(d, cx, y, rx, ry=None):
    ry = ry or rx * 0.09
    d.ellipse((cx - rx, y - ry, cx + rx, y + ry), fill=BERRY + (255,))


def scene():
    W, H = SCENE[0] * 2, SCENE[1] * 2
    im = Image.new("RGBA", (W, H), CLEAR)
    return im, ImageDraw.Draw(im), W, H


def done(im):
    return im.convert("RGBa").resize(SCENE, Image.LANCZOS).convert("RGBA")


def tab_events():
    """Events: a brahmin under an event flag."""
    im, d, W, H = scene()
    ground = H * 0.86
    shadow(d, W * 0.47, ground, W * 0.34)
    px = W * 0.85                                                    # the flag pole, planted behind
    d.rounded_rectangle((px - 10, H * 0.14, px + 10, ground), radius=10, fill=HORN + (255,))
    d.polygon([(px + 8, H * 0.16), (px + 8, H * 0.40), (px + W * 0.17, H * 0.28)], fill=TEAL + (255,))
    star(d, px + W * 0.065, H * 0.28, 30, AMBER + (255,))
    b = side_brahmin(round(W * 0.74))
    im.alpha_composite(b, (round(W * 0.06), round(ground - b.height + 6)))
    return done(im)


def tab_friends():
    """Friends: two brahmin face to face, a heart between them."""
    im, d, W, H = scene()
    ground = H * 0.88
    shadow(d, W * 0.5, ground, W * 0.46)
    left, right = side_brahmin(round(W * 0.48)), side_brahmin(round(W * 0.48), flip=True)
    im.alpha_composite(left, (round(W * 0.02), round(ground - left.height + 6)))
    im.alpha_composite(right, (round(W * 0.50), round(ground - right.height + 6)))
    cx, cy, r = W * 0.5, H * 0.30, W * 0.055
    d.ellipse((cx - 2 * r, cy - r, cx, cy + r), fill=PINK_HI + (255,))
    d.ellipse((cx, cy - r, cx + 2 * r, cy + r), fill=PINK_HI + (255,))
    d.polygon([(cx - 1.93 * r, cy + 0.35 * r), (cx + 1.93 * r, cy + 0.35 * r), (cx, cy + 2.3 * r)],
              fill=PINK_HI + (255,))
    return done(im)


def tab_scrap():
    """Scrap Bot: a pack brahmin, saddlebags full of gears and a wrench."""
    im, d, W, H = scene()
    ground = H * 0.86
    shadow(d, W * 0.47, ground, W * 0.36)
    b = side_brahmin(round(W * 0.80))
    bx, by = round(W * 0.04), round(ground - b.height + 6)
    bag = (W * 0.17, by + b.height * 0.16, W * 0.50, by + b.height * 0.52)   # the saddlebag over its back
    top = bag[1] - 22
    gear(d, W * 0.30, top, 70, 52, 9, TEAL + (255,), CLEAR, 20)             # sticking out of the bag
    gear(d, W * 0.43, top + 10, 52, 38, 8, TEAL_DEEP + (255,), CLEAR, 14)
    wx, wy = W * 0.21, top - 150                                             # a wrench, handle down in the bag
    d.rounded_rectangle((wx - 12, wy, wx + 12, top + 40), radius=12, fill=HORN + (255,))
    d.ellipse((wx - 34, wy - 40, wx + 34, wy + 28), fill=HORN + (255,))
    d.rectangle((wx - 12, wy - 44, wx + 12, wy - 4), fill=CLEAR)
    im.alpha_composite(b, (bx, by))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle(bag, radius=30, fill=BERRY + (255,))
    d.rounded_rectangle((bag[0] + 16, bag[1] + 16, bag[2] - 16, bag[1] + 60), radius=18, fill=SPOT + (255,))
    d.rectangle((W * 0.37 - 14, bag[1] - 6, W * 0.37 + 14, bag[3] + 6), fill=HORN + (255,))   # the strap
    return done(im)


def tab_configuration():
    """Configuration: the two-headed badge inside a gear."""
    im, d, W, H = scene()
    cx, cy = W / 2, H / 2
    gear(d, cx, cy, H * 0.47, H * 0.40, 12, TEAL + (255,), CLEAR, H * 0.34)
    size = round(H * 0.66)
    m = mask_of(emblem(size))
    badge = Image.new("RGBA", (size, size), PINK + (255,))
    badge.putalpha(m)
    im.alpha_composite(badge, (round(cx - size / 2), round(cy - size / 2)))
    return done(im)


def icon(size=256):
    """The app icon: the pink badge on a berry tile, readable on light and dark desktops."""
    W = size * SS
    im = Image.new("RGBA", (W, W), CLEAR)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, W - 1, W - 1), radius=W * 0.22, fill=BERRY + (255,))
    inner = round(W * 0.84)
    badge = Image.new("RGBA", (inner, inner), PINK + (255,))
    badge.putalpha(mask_of(emblem(inner // SS).resize((inner, inner), Image.LANCZOS)))
    im.alpha_composite(badge, ((W - inner) // 2, (W - inner) // 2))
    return im.convert("RGBa").resize((size, size), Image.LANCZOS).convert("RGBA")


def font(size):
    """Roboto Condensed Bold (the Control Panel's own face on Linux), else DejaVu Sans Condensed Bold."""
    for name in ("Roboto Condensed:style=Bold", "DejaVu Sans Condensed:style=Bold"):
        try:
            path = subprocess.run(["fc-match", "-f", "%{file}", name], capture_output=True, text=True).stdout
        except OSError:
            break
        if path and name.split(":")[0].replace(" ", "").lower() in os.path.basename(path).replace("-", "").lower():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def banner(w=1280, h=320):
    """The README header: the brahmin and the name on the Control Panel's berry band, its pink rule beneath."""
    im = Image.new("RGBA", (w, h), BERRY_DEEP + (255,))
    d = ImageDraw.Draw(im)
    for y in range(h):                                                   # the header band's top-to-bottom shade
        t = y / h
        d.line((0, y, w, y), fill=tuple(round(a + (b - a) * t) for a, b in zip(BERRY, BERRY_DEEP)) + (255,))
    d.rectangle((0, h - 8, w, h), fill=PINK + (255,))
    size = round(h * 0.70)
    badge = Image.new("RGBA", (size, size), PINK + (255,))
    badge.putalpha(mask_of(emblem(size)))
    im.alpha_composite(badge, (round(h * 0.16), round((h - 8 - size) / 2)))
    x = round(h * 0.16 + size + h * 0.12)
    side = side_brahmin(round(w * 0.20))
    side_x = w - side.width - round(h * 0.14)
    title = "B FOR BRAHMIN BOT"
    title_size = round(h * 0.30)
    title_width = d.textlength(title, font=font(title_size))
    available = max(1, side_x - x - round(h * 0.08))
    title_font = font(max(1, min(title_size, int(title_size * available / title_width))))
    d.text((x, h * 0.20), title, font=title_font, fill=(247, 232, 236))
    d.text((x + 4, h * 0.56), "Event bot for Fallout 76 on Linux", font=font(round(h * 0.11)), fill=PINK)
    im.alpha_composite(side, (side_x, h - 8 - side.height - round(h * 0.10)))
    return im


def write_all(brand, docs):
    os.makedirs(docs, exist_ok=True)
    emblem().save(os.path.join(brand, "emblem.png"))
    logo().save(os.path.join(brand, "logo.png"))
    for name, draw in (("tab_events", tab_events), ("tab_friends", tab_friends), ("tab_scrap", tab_scrap),
                       ("tab_configuration", tab_configuration)):
        draw().save(os.path.join(brand, name + ".png"), optimize=True)
    icon().save(os.path.join(brand, "icon.png"), optimize=True)
    banner().save(os.path.join(docs, "banner.png"), optimize=True)


if __name__ == "__main__":
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    brand = sys.argv[1] if len(sys.argv) > 1 else os.path.join(root, "src", "brand")
    docs = sys.argv[2] if len(sys.argv) > 2 else os.path.join(root, "docs")
    write_all(brand, docs)
    print("written", brand, docs)
