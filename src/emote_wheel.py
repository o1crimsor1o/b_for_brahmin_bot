"""
The emote wheel (G): read it, learn which emotes the player owns, and pick one with the mouse wheel.

What the bot knows about the wheel (measured on 1280x800 screenshots):

  - 12 slots round the wheel, every 30 degrees, slot 0 at the top, centre (640, 397). The highlighted slot has a
    gold / cream outline: it is found by the outline pixels lying on that slot's two edges (slot angle +-15 deg),
    where icons never are. The big icon in the middle is the emote that is selected right now; its "signature"
    (colour + edges, 48x48) tells emotes apart. The gold text under the wheel is the slot's name (Love, Misc,
    Performance ...).
  - Mouse wheel UP = counterclockwise (slot - 1), mouse wheel DOWN = clockwise (slot + 1). Learned again on every
    scan in case the game ever flips it.
  - Some slots are CATEGORIES (Misc, Performance, Hello ...): the slot shows the emote picked there last. Q on a
    category opens its SUBMENU: its emotes fan out round the outside of the wheel (the hint bar then says
    Q) COLLAPSE), and scrolling goes through THOSE emotes while the slot stays put. Q again closes the submenu
    (Tab too). So "in a submenu" = a fan is on screen.
  - Left click says the selected emote. A cursor over an icon steals the selection, so after G the cursor is
    parked in the top-left corner before anything is read or scrolled.

Learning (scan): open the wheel, close any open submenu (Q), scroll DOWN all the way round recording every slot,
then press Q on every slot: a fan appears and scrolling stays on the slot = a category, whose emotes are
scrolled through and recorded, then Q closes it again; nothing = a plain emote. Result: emote_wheel.json (next to
fo76bot.log) + one picture per emote in emote_wheel/<id>.png, which the Control Panel shows for picking.

Playing: open, park the mouse, read where we are, work out the shortest way (up or down, how many clicks) to the
target, scroll, CHECK the centre icon is the target, click. Wrong emote / wheel layout changed -> nothing is
said, the wheel is closed and the map is marked for a rescan.

Everything that touches the game goes through an `io` object (key, scroll, click, park, frame, sleep, log), so the
logic can run against a simulated wheel.
"""
import json
import os
import time

import numpy as np

try:
    import cv2
except ImportError:      # the vision needs OpenCV; the planner / map don't
    cv2 = None

# Positions and sizes below are pixels in a 1280x800 frame; R_CENTRE and the *_R pairs are distances from this centre.
CX, CY = 640, 397            # wheel centre (1280x800)
R_CENTRE = 88                # radius of the big centre icon crop
# (inner, outer) radius of the ring the 12 slots sit on.
INNER_R = (105, 168)         # the 12 slots
# (inner, outer) radius of a category's fan.
OUTER_R = (172, 282)         # category fans
SLOTS = 12
SLOT_DEG = 360 // SLOTS
EDGE_TOL = 2.5               # degrees either side of a slot edge
SLOT_MIN_SCORE = 120         # outline pixels on the highlighted slot's edges (measured 190-270; a neighbour ~100)
OUTER_MIN = 60               # outline pixels of a fan highlight within 15 degrees
LABEL_TOP = 585              # the slot name under the wheel: not part of the fan
BADGE_END = (92, 112)        # the "EMOTES" tab bottom-left ends at x=102 (FAVORITES: 122)
# Where the slot's name is read: (left, top, width, height).
LABEL_REGION = (500, 592, 280, 40)
HINT_REGION = (400, 713, 520, 34)   # "Mousewheel) SCROLL  Space) SELECT  Space) SAY  Q) EXPAND / COLLAPSE"
# White pixels that make the hint bar count as there.
HINT_MIN_PIXELS = 150
SAMPLES = 3                  # looks per position: emotes animate when selected, one frame can differ from the next
# Seconds between those looks.
SAMPLE_GAP = 0.1
SURE = 0.85                  # a match below this is 'probably the same': the next lap double-checks it
SAME = 0.78                  # signature match: same emote >= 0.85 measured, different <= 0.68

# The learned wheel, in the state folder.
MAP_FILE = "emote_wheel.json"
# Folder with one picture per learned emote, in the state folder.
THUMB_DIR = "emote_wheel"
KNOWN_DIR = os.path.join("icons", "emotes")      # named reference pictures shipped with the bot
# Names shown for the shipped reference pictures.
KNOWN_NAMES = {"love": "Love (heart)", "robot": "Robot", "werewolf": "Werewolf"}

STEP_GAP = 0.12              # seconds between scroll clicks
SETTLE = 0.3                 # after a burst of scrolls, before reading
# Seconds to wait for the wheel to show after G.
OPEN_WAIT = 2.0
MAX_MAIN_STEPS = 90          # a full turn of the wheel (with categories scrolled through) is far less
# The same limit inside one category.
MAX_SUB_STEPS = 40
# Seconds an emote is given to play before the bot goes on.
EMOTE_WAIT = 2.0


# _grid()'s cache: the same for every frame.
_geo = {}


def _grid():
    """Precomputed masks and per-pixel polar coordinates of a 1280x800 frame.

    "R" / "A" are each pixel's distance from the wheel's centre and its angle clockwise from the top, "edges" one mask per
    slot covering its two sides, "outer" the fan's ring, "disc" the round centre icon.
    """
    if not _geo:
        yy, xx = np.mgrid[0:800, 0:1280]
        dx, dy = xx - CX, yy - CY
        _geo["R"] = np.hypot(dx, dy)
        _geo["A"] = (np.degrees(np.arctan2(dx, -dy)) + 360.0) % 360.0     # clockwise from the top
        _geo["Y"] = yy
        r, a = _geo["R"], _geo["A"]
        edges = []
        for k in range(SLOTS):
            c = k * SLOT_DEG
            near = lambda e: np.abs((a - e + 180) % 360 - 180) <= EDGE_TOL
            edges.append((r >= INNER_R[0]) & (r <= INNER_R[1]) & (near(c - SLOT_DEG / 2) | near(c + SLOT_DEG / 2)))
        _geo["edges"] = edges
        _geo["outer"] = (r >= OUTER_R[0]) & (r <= OUTER_R[1]) & (yy < LABEL_TOP)
        m = np.zeros((2 * R_CENTRE, 2 * R_CENTRE), np.float32)
        cy, cx = np.mgrid[-R_CENTRE:R_CENTRE, -R_CENTRE:R_CENTRE]
        m[np.hypot(cx, cy) < R_CENTRE] = 1.0
        _geo["disc"] = m
    return _geo


# ---------------------------------------------------------------- reading one frame (RGB uint8, 800x1280)
def outline_mask(f):
    """The gold / cream pixels a highlighted slot is outlined with."""
    r, g, b = (f[..., i].astype(np.int16) for i in range(3))
    return (r >= 225) & (g >= 185) & (b >= 80) & (r - b >= 45)


def badge_visible(f):
    """The "EMOTES" tab bottom-left. The Favorites wheel has the same tab saying FAVORITES: a longer one (it ends at
    x=122, EMOTES at x=102), so the tab's length tells them apart."""
    reg = f[722:742, 0:200].astype(np.int16)
    r, g, b = reg[..., 0], reg[..., 1], reg[..., 2]
    cols = ((r > 185) & (g > 165) & (b > 90) & (r - b > 40)).mean(axis=0)
    if float(cols[:90].mean()) < 0.5:
        return False
    on = np.where(cols > 0.5)[0]
    return BADGE_END[0] <= int(on.max()) <= BADGE_END[1]


def slot_scores(f, mask=None):
    """Outline pixels on each slot's edges, slot 0 first. `mask` is outline_mask(f), if already worked out."""
    m = outline_mask(f) if mask is None else mask
    return [int((m & e).sum()) for e in _grid()["edges"]]


def inner_slot(f, mask=None):
    """Index (0 = top, clockwise) of the highlighted slot, or None."""
    s = slot_scores(f, mask)
    k = int(np.argmax(s))
    return k if s[k] >= SLOT_MIN_SCORE else None


def outer_highlight(f, mask=None):
    """Angle (degrees) of a highlighted emote in a category fan, or None. Only categories have a fan."""
    m = outline_mask(f) if mask is None else mask
    g = _grid()
    sel = m & g["outer"]
    if int(sel.sum()) < OUTER_MIN:
        return None
    hist = np.bincount((g["A"][sel] // 5).astype(int) % 72, minlength=72).astype(float)
    win = hist + np.roll(hist, 1) + np.roll(hist, -1) + np.roll(hist, 2) + np.roll(hist, -2) \
        + np.roll(hist, 3) + np.roll(hist, -3)
    i = int(np.argmax(win))
    return i * 5 + 2.5 if win[i] >= OUTER_MIN else None


def hint_visible(f):
    """White text on the hint bar under the wheel ("Mousewheel) SCROLL ..."): 300-570 pixels measured, none without it."""
    x, y, w, h = HINT_REGION
    return int((f[y:y + h, x:x + w].min(axis=2) > 200).sum()) >= HINT_MIN_PIXELS


def is_open(f):
    """The wheel is up: the EMOTES tab + the hint bar. NOT "a slot is highlighted": a freshly opened wheel (mouse
    away from it) has nothing selected until the first scroll click."""
    return badge_visible(f) and hint_visible(f)


def centre_crop(f):
    """The big icon in the middle: what is selected."""
    return np.ascontiguousarray(f[CY - R_CENTRE:CY + R_CENTRE, CX - R_CENTRE:CX + R_CENTRE])


def signature(crop):
    """Colour + edge picture of the centre icon, unit length (dot product = similarity)."""
    d = _grid()["disc"]
    c = crop.astype(np.float32) * d[..., None]
    col = cv2.resize(c, (48, 48), interpolation=cv2.INTER_AREA).ravel()
    col -= col.mean()
    col /= (np.linalg.norm(col) + 1e-6)
    g = cv2.cvtColor(np.ascontiguousarray(crop).astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
    e = np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)) * d
    e = cv2.resize(cv2.GaussianBlur(e, (5, 5), 0), (48, 48), interpolation=cv2.INTER_AREA).ravel()
    e -= e.mean()
    e /= (np.linalg.norm(e) + 1e-6)
    v = np.concatenate([col, e])
    return v / (np.linalg.norm(v) + 1e-6)


def similarity(a, b):
    """How alike two signatures are, up to 1 for the same picture. 0 when either is missing."""
    if a is None or b is None:
        return 0.0
    return float(np.dot(a, b))


def sigs_of(st):
    """Every signature kept for a State: several after look(), else its one."""
    return getattr(st, "sigs", None) or [st.sig]


def sim(a, b):
    """How alike two looks (State) are: the best match between any of their frames (an animated emote shows
    different frames each time; the same emote always shares a frame shape with itself)."""
    return max(similarity(x, y) for x in sigs_of(a) for y in sigs_of(b))


def sim_to(st, sig):
    """How alike a State is to one signature: the best of its frames."""
    return max(similarity(x, sig) for x in sigs_of(st))


def _ocr(img, psm=7):
    """Tesseract's reading of a picture, "" if it can't run. psm 7 = one line of text."""
    try:
        import pytesseract
        return str(pytesseract.image_to_string(img, config=f"--psm {psm}")).strip()
    except Exception:
        return ""


def label_text(f):
    """The gold slot name under the wheel ('Love', 'Misc', 'Performance' ...), '' if unreadable."""
    if cv2 is None:
        return ""
    x, y, w, h = LABEL_REGION
    reg = f[y:y + h, x:x + w].astype(np.int16)
    r, g, b = reg[..., 0], reg[..., 1], reg[..., 2]
    m = ((r > 200) & (g > 160) & (b < 150) & (r - b > 70)).astype(np.uint8) * 255
    if m.sum() == 0:
        return ""
    m = cv2.resize(m, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
    m = cv2.copyMakeBorder(255 - m, 10, 10, 10, 10, cv2.BORDER_CONSTANT, value=255)
    t = "".join(ch for ch in _ocr(m) if ch.isalnum() or ch in " -'!").strip()
    return t if len(t) >= 2 else ""


class State:
    """What the wheel shows right now."""

    def __init__(self, f):
        """Reads the slot, fan and centre icon from frame `f`; the label is only read when asked for (OCR is slow)."""
        m = outline_mask(f)
        self.slot = inner_slot(f, m)
        self.fan = outer_highlight(f, m)
        self.crop = centre_crop(f)
        self.sig = signature(self.crop)
        self._f = f
        self._label = None

    @property
    def label(self):
        """The slot's name under the wheel, read once. "" when it can't be read."""
        if self._label is None:
            self._label = label_text(self._f)
        return self._label

    def __repr__(self):
        """Short form for logs."""
        return f"<slot {self.slot}{' fan' if self.fan is not None else ''}>"


# ---------------------------------------------------------------- what the player owns (emote_wheel.json)
class WheelMap:
    """The learned wheel.

        emotes: id -> {"label", "slot", "sub" (index in its category, None = straight on the ring)}
        cycle:  the states one full turn of scrolling DOWN goes through: [{"slot", "id"}]
        subs:   category slot (str) -> [ids] in scroll-down order inside its submenu (Q opens it, Q closes it)
        down:   +1 if a scroll DOWN moves the selection clockwise (slot + 1), -1 if the other way
        scanned: time.time() of the scan, 0 if there hasn't been one
        stale:  the wheel on screen didn't match any more: scan it again
    """

    def __init__(self, base="."):
        """An empty map. `base` is the folder its files live in."""
        self.base = base
        self.emotes, self.cycle, self.subs = {}, [], {}
        self.down = 1
        self.scanned = 0.0
        self.stale = False
        self._sigs = {}

    # -- files
    def path(self, *parts):
        """A path inside the map's folder."""
        return os.path.join(self.base, *parts)

    def thumb(self, eid):
        """Path of an emote's picture; the file may not be there."""
        return self.path(THUMB_DIR, f"{eid}.png")

    def known(self):
        """True once a wheel has been learned."""
        return bool(self.emotes)

    @classmethod
    def load(cls, base="."):
        """The map saved in `base`, or an empty one when the file is missing or damaged."""
        m = cls(base)
        try:
            with open(m.path(MAP_FILE), encoding="utf-8") as fh:
                d = json.load(fh)
            m.emotes = {str(k): v for k, v in d.get("emotes", {}).items()}
            m.cycle = list(d.get("cycle", []))
            m.subs = {str(k): list(v) for k, v in d.get("subs", {}).items()}
            m.down = 1 if d.get("down", 1) >= 0 else -1
            m.scanned = float(d.get("scanned", 0))
            m.stale = bool(d.get("stale", False))
        except (OSError, ValueError, TypeError):
            pass
        return m

    def save(self):
        """Write emote_wheel.json atomically. Raises OSError when it can't. The pictures are saved by Driver.scan."""
        d = {"scanned": self.scanned, "stale": self.stale, "down": self.down, "emotes": self.emotes,
             "cycle": self.cycle, "subs": self.subs}
        tmp = self.path(MAP_FILE + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=2)
        os.replace(tmp, self.path(MAP_FILE))

    def mark_stale(self):
        """Ask for a new scan. Saved if possible; it holds for this run either way."""
        self.stale = True
        try:
            self.save()
        except OSError:
            pass

    def sig(self, eid):
        """An emote's signature, read from its picture once. None when the picture is missing."""
        if eid not in self._sigs:
            self._sigs[eid] = _sig_of_file(self.thumb(eid))
        return self._sigs[eid]

    def identify(self, sig, among=None):
        """(id, score) of the learned emote that looks most like sig."""
        best, best_id = 0.0, None
        for eid in (among if among is not None else self.emotes):
            s = similarity(sig, self.sig(eid))
            if s > best:
                best, best_id = s, eid
        return best_id, best

    def name(self, eid):
        """What to call an emote: its shipped name, else its slot's label, else its id."""
        e = self.emotes.get(eid) or {}
        return KNOWN_NAMES.get(eid) or e.get("label") or eid

    def summary(self):
        """"14 emotes (3 categories)"."""
        cats = len(self.subs)
        return f"{len(self.emotes)} emotes ({cats} categor{'y' if cats == 1 else 'ies'})"


def _sig_of_file(path):
    """Signature of a picture file, or None when it can't be read."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            a = np.asarray(im.convert("RGB"))
        if a.shape[:2] != (2 * R_CENTRE, 2 * R_CENTRE):
            a = cv2.resize(a, (2 * R_CENTRE, 2 * R_CENTRE), interpolation=cv2.INTER_AREA)
        return signature(a)
    except Exception:
        return None


def known_signatures(resource_path=lambda p: p):
    """Named reference pictures shipped in icons/emotes/ (love, robot, werewolf ...): name -> signature."""
    out = {}
    folder = resource_path(KNOWN_DIR)
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for fn in names:
        if fn.lower().endswith(".png"):
            s = _sig_of_file(os.path.join(folder, fn))
            if s is not None:
                out[os.path.splitext(fn)[0].lower()] = s
    return out


def ring_distance(frm, to, n=SLOTS):
    """Signed shortest number of positions from frm to to on a ring of n (+ = forward)."""
    d = (to - frm) % n
    return d if d <= n // 2 else d - n


# ---------------------------------------------------------------- the driver
class WheelError(Exception):
    """The wheel couldn't be opened or scanned. The message says where it went wrong."""
    pass


class Driver:
    """Works the wheel on screen: opening, scrolling, learning (scan) and saying an emote (play).

    io: key(name, hold=0.08), scroll(clicks: + up / - down), click(), park(), frame() -> RGB array, sleep(s), log(msg)

    Methods that look at the screen return a State, or None when the wheel isn't up.
    """

    def __init__(self, io, wmap=None, known=None):
        """`wmap` is the WheelMap learned so far, `known` the shipped signatures by name (known_signatures)."""
        self.io = io
        self.map = wmap if wmap is not None else WheelMap()
        self.known = known or {}

    # -- small steps
    def log(self, msg):
        """Log through io. A broken logger never stops the wheel."""
        try:
            self.io.log(msg)
        except Exception:
            pass

    def read(self):
        """One look at the screen: a State, or None if the wheel isn't up."""
        f = self.io.frame()
        if f is None or not is_open(f):
            return None
        return State(f)

    def look(self):
        """read() with a few frames of the centre icon kept (it animates), for comparing what is selected."""
        st = self.read()
        if st is None:
            return None
        sigs = [st.sig]
        for _ in range(SAMPLES - 1):
            self.io.sleep(SAMPLE_GAP)
            more = self.read()
            if more is None:
                break
            if more.slot == st.slot:
                sigs.append(more.sig)
        st.sigs = sigs
        return st

    open_failed = False          # the last open() never saw the wheel (something else is on screen?)

    def open(self):
        """Open the wheel (G) unless it is up, park the mouse and make sure a slot is selected.

        Returns the State, or None. `open_failed` tells a wheel that never showed from one that closed again.
        """
        self.open_failed = False
        st = self.read()
        if st is None:
            self.io.key("g", 0.08)
            end = time.time() + OPEN_WAIT
            while st is None and time.time() < end:
                self.io.sleep(0.15)
                st = self.read()
            if st is None:
                # a sim / a slow PC: a couple more looks without relying on the clock
                for _ in range(3):
                    self.io.sleep(0.2)
                    st = self.read()
                    if st is not None:
                        break
        if st is None:
            self.open_failed = True
            return None
        self.io.park()                  # a cursor over an icon would steal the selection
        self.io.sleep(0.25)
        st = self.read()
        for _ in range(2):
            if st is None or st.slot is not None:
                break
            # open but nothing selected yet (the mouse wasn't over it): one scroll click selects a slot
            self.log("Emote wheel: open, nothing selected yet. One scroll click to select a slot.")
            st = self.scroll(1)
        return st

    def close(self):
        """Close the wheel and any submenu. True if it is gone."""
        st = self.read()
        if st is not None and st.fan is not None:
            st = self.leave_submenu(st)
        for _ in range(3):
            if self.read() is None:
                return True
            self.io.key("tab", 0.06)     # closes the wheel (and would leave a submenu first)
            self.io.sleep(0.35)
        return self.read() is None

    def leave_submenu(self, st):
        """A category's submenu is open (its fan is on screen): Q closes it (Tab if Q didn't). Returns the state."""
        for key in ("q", "tab"):
            if st is None or st.fan is None:
                return st
            self.log(f"Emote wheel: in a category's submenu. {key.upper()} to close it.")
            self.io.key(key, 0.06)
            self.io.sleep(0.35)
            st = self.read()
            if st is None:                # it closed the whole wheel instead: open it again
                st = self.open()
        return st

    def enter_submenu(self, st):
        """Q on the highlighted slot. Returns the state inside its submenu, or None if it isn't a category."""
        self.io.key("q", 0.06)
        self.io.sleep(0.4)
        inside = self.read()
        if inside is None or inside.fan is None:
            return None
        return inside

    def scroll(self, n):
        """n > 0 = n clicks DOWN (clockwise), n < 0 = UP. Returns the state afterwards (None = wheel gone)."""
        for _ in range(abs(int(n))):
            self.io.scroll(-1 if n > 0 else +1)
            self.io.sleep(STEP_GAP)
        self.io.sleep(SETTLE)
        return self.look()

    def probe(self, st):
        """One click DOWN: ('ring', after) if the slot moved, ('sub', after) if only the icon changed, (None, after)."""
        after = self.scroll(1)
        if after is None or st is None:
            return None, after
        if after.slot is not None and st.slot is not None and after.slot != st.slot:
            step = (after.slot - st.slot) % SLOTS
            self.map.down = 1 if step == 1 else (-1 if step == SLOTS - 1 else self.map.down)
            return "ring", after
        if sim(after, st) < SAME:
            return "sub", after
        return None, after

    def to_main_ring(self, st):
        """Make sure scrolling moves round the ring, not inside a category (Q out of an errant submenu)."""
        st = self.leave_submenu(st)
        for _ in range(3):
            mode, after = self.probe(st)
            if mode == "ring":
                return after
            if after is None:
                return None
            if mode == "sub":
                st = self.leave_submenu(after)
                if st is not None and st.fan is None and self.read() is not None:
                    continue
                self.log("Emote wheel: scrolling stays on one slot but no submenu is showing. Tab.")
                self.io.key("tab", 0.06)
                self.io.sleep(0.35)
                st = self.read() or self.open()
                if st is None:
                    return None
            else:
                st = after
        return st

    def goto_slot(self, st, slot):
        """Scroll round the main ring to `slot` (shortest way). Returns the state there, or None."""
        for _ in range(4):
            if st is None:
                return None
            if st.slot == slot:
                return st
            if st.slot is None:
                st = self.read()
                continue
            if st.fan is not None:            # an errant submenu: scrolling would stay on its slot
                st = self.leave_submenu(st)
                continue
            d = ring_distance(st.slot, slot) * self.map.down
            before = st
            st = self.scroll(d)
            if st is not None and st.slot == before.slot and sim(st, before) < SAME:
                self.log("Emote wheel: the slot didn't move but the icon did (an errant submenu).")
                st = self.leave_submenu(st) if st.fan is not None else self.read()
        return st if st is not None and st.slot == slot else None

    # -- learning
    def _identify(self, st, among=None):
        """(id, score) of the learned emote most like any of the State's frames."""
        best, best_id = 0.0, None
        for sg in sigs_of(st):
            eid, v = self.map.identify(sg, among=among)
            if eid is not None and v > best:
                best, best_id = v, eid
        return best_id, best

    def _new_id(self, st, taken):
        """An id for a newly seen emote: a shipped name (love, robot, werewolf) or an earlier scan's id if it looks
        like one of them (and isn't used yet), else e1, e2 ..."""
        name, s = None, 0.0
        for k, ks in self.known.items():
            v = sim_to(st, ks)
            if v > s and k not in taken:
                name, s = k, v
        if name and s >= SAME:
            return name
        if self.map.known():
            old, s2 = self._identify(st)
            if old and s2 >= SAME and old not in taken:
                return old
        n = 1
        while f"e{n}" in taken or f"e{n}" in self.map.emotes:
            n += 1
        return f"e{n}"

    def walk_cycle(self, frames, what, limit):
        """Scroll DOWN, wrapping, until the selection is back where it started - and then once more round to prove it:
        the second lap must show the same things as the first. A look-alike that fooled the first lap
        (an emote that merely resembles the first one) breaks the second lap, so the walk simply carries on.
        `frames` = what was seen so far, starting at the start. Returns one lap: the list of distinct positions."""
        F = list(frames)
        while True:
            n = len(F)
            if n >= 2 and n % 2 == 0:
                N = n // 2
                ok = all(F[j].slot == F[j - N].slot and sim(F[j], F[j - N]) >= SAME for j in range(N, n))
                if ok:
                    unsure = [j for j in range(N, n) if sim(F[j], F[j - N]) < SURE]
                    if unsure:
                        self.log(f"Emote wheel: {what}: {len(unsure)} look-alike(s) double-checked on the second lap.")
                    return F[:N]
            if n >= limit:
                raise WheelError(f"{what}: couldn't find the way round (is it a very long list?)")
            nxt = self.scroll(1)
            if nxt is None:
                raise WheelError(f"the wheel closed while scanning {what}")
            F.append(nxt)

    def scan(self):
        """Learn the wheel. Returns the new WheelMap (also saved). Raises WheelError if the wheel won't work."""
        st = self.open()
        if st is None:
            raise WheelError("the emote wheel didn't open (G)")
        st = self.to_main_ring(st)
        if st is None:
            raise WheelError("couldn't get the wheel onto its main ring")

        # 1) round the ring (two laps: the second one proves the first), every position on the way
        rec = self.walk_cycle([st], "the ring", MAX_MAIN_STEPS)
        slots_seen = sorted({r.slot for r in rec if r.slot is not None})
        self.log(f"Emote wheel: {len(rec)} positions on the main ring, slots {slots_seen}.")

        # every position of a lap is its own emote - no matching by look, so look-alikes can't be merged
        taken = {}
        emotes = {}
        cycle = []
        ring_id = {}
        for r in rec:
            eid = self._new_id(r, taken)
            taken[eid] = (r.sig, r)
            cycle.append({"slot": r.slot, "id": eid})
            emotes.setdefault(eid, {"label": r.label, "slot": r.slot, "sub": None})
            ring_id.setdefault(r.slot, []).append(eid)

        # 2) Q on every slot: a submenu (fan) that scrolls in place = a category. Walk it round (two laps), Q closes it
        subs = {}
        per_slot = {}
        for r in rec:
            per_slot.setdefault(r.slot, []).append(r)
        for slot, entries in sorted(per_slot.items(), key=lambda kv: -1 if kv[0] is None else kv[0]):
            r0 = entries[0]
            if len(entries) > 1 or slot is None:
                continue
            here = self.goto_slot(self.read() or self.open(), slot)
            if here is None:
                self.log(f"Emote wheel: couldn't get back to slot {slot} to look inside it.")
                continue
            label = r0.label or f"slot {slot}"
            inside = self.enter_submenu(here)
            if inside is None:
                if self.read() is None and self.open() is None:
                    raise WheelError("the wheel didn't open again")
                continue                  # no submenu: a plain emote
            inside = self.look() or inside
            after = self.scroll(1)
            if after is None:
                raise WheelError("the wheel closed while scanning a category")
            if after.slot != inside.slot:
                self.log(f"Emote wheel: Q on '{label}' showed a fan, but scrolling left the slot: not a category.")
                self.scroll(-1)
                self.leave_submenu(self.read())
                continue
            items = self.walk_cycle([inside, after], f"'{label}'", MAX_SUB_STEPS)
            # the category replaces the plain emote the ring showed for this slot
            ring_st = r0
            for eid in ring_id.get(slot, []):
                taken.pop(eid, None)
                emotes.pop(eid, None)
            ids = []
            for it in items:
                eid = self._new_id(it, taken)
                taken[eid] = (it.sig, it)
                ids.append(eid)
                emotes[eid] = {"label": label, "slot": slot, "sub": len(ids) - 1}
            best = max(range(len(items)), key=lambda i: sim(items[i], ring_st))
            for c in cycle:
                if c["slot"] == slot:
                    c["id"] = ids[best]
            subs[str(slot)] = ids
            self.log(f"Emote wheel: '{label}' (slot {slot}) holds {len(ids)} emote{'s' if len(ids) != 1 else ''}: "
                     + ", ".join(ids) + ".")
            back = self.leave_submenu(self.read() or self.open())
            if back is None or back.fan is not None:
                raise WheelError("couldn't close a category's submenu again")
        self.close()

        # 3) save: map + one picture per emote
        m = WheelMap(self.map.base)
        m.down = self.map.down
        m.emotes, m.cycle, m.subs, m.scanned, m.stale = emotes, cycle, subs, time.time(), False
        m._sigs = {eid: sig for eid, (sig, _) in taken.items()}     # what was just seen, not re-read from disk
        try:
            from PIL import Image
            os.makedirs(m.path(THUMB_DIR), exist_ok=True)
            for eid, (_, r) in taken.items():
                Image.fromarray(r.crop).save(m.thumb(eid))
        except Exception as e:
            self.log(f"Emote wheel: couldn't save the emote pictures ({e}).")
        m.save()
        self.map = m
        owned = ", ".join(m.name(e) for e in m.emotes)
        self.log(f"Emote wheel learned: {m.summary()}. {owned}")
        return m

    # -- playing
    def _where(self, eid):
        """(slot, index in its category or None) of a learned emote, or None if it isn't on the wheel."""
        e = self.map.emotes.get(eid)
        if e is None:
            return None
        return int(e["slot"]) if e.get("slot") is not None else None, e.get("sub")

    def play(self, eid, wait=EMOTE_WAIT):
        """Say one learned emote. True if it was said (verified on screen before the click)."""
        where = self._where(eid)
        if where is None or where[0] is None:
            self.log(f"Emote wheel: '{eid}' isn't on the learned wheel.")
            return False
        slot, sub = where
        target = self.map.sig(eid)
        st = self.open()
        if st is None:
            self.log("Emote wheel: didn't open.")
            return False
        if st.fan is not None:            # it opened inside a submenu (errant): close that first
            st = self.leave_submenu(st)
            if st is None:
                return False
        self.log(f"Emote wheel: on slot {st.slot}; going to {self.map.name(eid)} (slot {slot}"
                 + (f", item {sub + 1} inside it)" if sub is not None else ")"))
        st = self.goto_slot(st, slot)
        if st is None:
            self.log("Emote wheel: couldn't reach the slot.")
            self.close()
            return False
        if sub is not None:
            ids = self.map.subs.get(str(slot), [])
            if sim_to(st, target) < SAME:              # not already its current emote: Q opens it
                st = self.enter_submenu(st)
                if st is None:
                    self.log("Emote wheel: Q didn't open the category's submenu.")
                    self.close()
                    return False
                cur, s = self._identify(st, among=ids)
                if cur is None or s < SAME:
                    cur_i = 0
                else:
                    cur_i = ids.index(cur)
                d = ring_distance(cur_i, ids.index(eid), len(ids))
                if d:
                    st = self.scroll(d)
                for _ in range(len(ids)):                      # fine-tune one click at a time, never blind
                    if st is None or sim_to(st, target) >= SAME:
                        break
                    st = self.scroll(1)
        elif sim_to(st, target) < SAME:
            # cycle model: the ring itself goes through several emotes on this slot
            same_slot = [c["id"] for c in self.map.cycle if c["slot"] == slot]
            for _ in range(len(same_slot)):
                if st is None or sim_to(st, target) >= SAME:
                    break
                st = self.scroll(1)
        if st is None or sim_to(st, target) < SAME:
            self.log(f"Emote wheel: the selected emote isn't {self.map.name(eid)} (wheel changed?). Not saying "
                     "anything; it will be learned again.")
            self.map.mark_stale()
            self.close()
            return False
        self.io.click()
        self.io.sleep(0.6)
        if self.read() is not None:
            self.log("Emote wheel: still open after the click. Closing it.")
            self.close()
            return False
        self.log(f"Emote: {self.map.name(eid)}.")
        self.io.sleep(max(0.0, wait - 0.6))
        return True
