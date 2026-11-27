"""
Original artwork for "B for Brahmin": a two-headed cow, drawn with Pillow (no source images).

    python brahmin_art.py <out dir>     -> emblem.png (badge, front view) and logo.png (side view silhouette)

Both are one-colour marks the Control Panel recolours: dark shape on white, white inside = see-through.
"""
import math
import sys

from PIL import Image, ImageDraw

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
    from PIL import ImageChops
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


if __name__ == "__main__":
    out = sys.argv[1]
    emblem().save(f"{out}/emblem.png")
    logo().save(f"{out}/logo.png")
    print("written", out)
