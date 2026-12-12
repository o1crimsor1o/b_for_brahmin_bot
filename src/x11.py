"""
Linux: the X11 calls the bot needs, straight from libX11 / libXtst with ctypes (no extra Python package).

Fallout 76 runs through Steam / Proton, which gives it an X11 window: a plain X11 desktop, or XWayland on a Wayland
desktop (GNOME, KDE). Both are driven the same way:

    find the game window ....... _NET_CLIENT_LIST / the window tree, by title ("Fallout76")
    bring it to the front ...... _NET_ACTIVE_WINDOW (EWMH), XSetInputFocus without a window manager
    move / size / borders ...... XMoveResizeWindow, _MOTIF_WM_HINTS
    see it ..................... XGetImage of the game window itself (works behind other windows when the desktop
                                 composites, and under XWayland), the screen as the fallback
    keys and mouse ............. XTest (key codes = Linux evdev codes + 8, buttons 1-5, absolute / relative motion)

Every call is safe without a display (it returns nothing / does nothing), and an X error (a window that closed a
moment ago) is noted instead of ending the program, which is what libX11 does by default.
"""
import ctypes
import ctypes.util
import os
import threading

# Serialises every Xlib call: the panel and the bot's threads share one connection. Re-entrant, since these functions
# call each other.
_lock = threading.RLock()
# The process's X connection and libraries. "tried" = loading was attempted, "error" = the last X error code (cleared
# before each call that checks it), "err_cb" = the ctypes callbacks, "pid" = the process that opened it.
_x = {"lib": None, "tst": None, "dpy": None, "tried": False, "error": 0, "err_cb": None}

# ---------------------------------------------------------------- types
# Xlib's XIDs and atoms are unsigned longs.
Window = ctypes.c_ulong
Atom = ctypes.c_ulong


class XWindowAttributes(ctypes.Structure):
    """Xlib's XWindowAttributes. Field order and types must match Xlib.h exactly."""
    # In Xlib's order: the layout has to match Xlib.h exactly.
    _fields_ = [("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_int), ("height", ctypes.c_int),
                ("border_width", ctypes.c_int), ("depth", ctypes.c_int), ("visual", ctypes.c_void_p),
                ("root", Window), ("class_", ctypes.c_int), ("bit_gravity", ctypes.c_int),
                ("win_gravity", ctypes.c_int), ("backing_store", ctypes.c_int), ("backing_planes", ctypes.c_ulong),
                ("backing_pixel", ctypes.c_ulong), ("save_under", ctypes.c_int), ("colormap", ctypes.c_ulong),
                ("map_installed", ctypes.c_int), ("map_state", ctypes.c_int), ("all_event_masks", ctypes.c_long),
                ("your_event_mask", ctypes.c_long), ("do_not_propagate_mask", ctypes.c_long),
                ("override_redirect", ctypes.c_int), ("screen", ctypes.c_void_p)]


class XImage(ctypes.Structure):
    """The public fields of Xlib's XImage. The real struct goes on after blue_mask, so only use it through the pointer that
    XGetImage returns.
    """
    # In Xlib's order: the layout has to match Xlib.h exactly.
    _fields_ = [("width", ctypes.c_int), ("height", ctypes.c_int), ("xoffset", ctypes.c_int),
                ("format", ctypes.c_int), ("data", ctypes.POINTER(ctypes.c_ubyte)), ("byte_order", ctypes.c_int),
                ("bitmap_unit", ctypes.c_int), ("bitmap_bit_order", ctypes.c_int), ("bitmap_pad", ctypes.c_int),
                ("depth", ctypes.c_int), ("bytes_per_line", ctypes.c_int), ("bits_per_pixel", ctypes.c_int),
                ("red_mask", ctypes.c_ulong), ("green_mask", ctypes.c_ulong), ("blue_mask", ctypes.c_ulong)]


class XClientMessageEvent(ctypes.Structure):
    """Xlib's XClientMessageEvent, with its data union as five longs (`l`), the form EWMH messages use."""
    # In Xlib's order: the layout has to match Xlib.h exactly.
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", Window), ("message_type", Atom), ("format", ctypes.c_int),
                ("l", ctypes.c_long * 5)]


class XEvent(ctypes.Union):
    """Xlib's XEvent union, padded to its full 24 longs because XSendEvent copies all of it."""
    # `pad` gives the union its full size: Xlib writes whole events into it.
    _fields_ = [("type", ctypes.c_int), ("xclient", XClientMessageEvent), ("pad", ctypes.c_long * 24)]


class XErrorEvent(ctypes.Structure):
    """Xlib's XErrorEvent, as handed to an error handler."""
    # In Xlib's order: the layout has to match Xlib.h exactly.
    _fields_ = [("type", ctypes.c_int), ("display", ctypes.c_void_p), ("resourceid", ctypes.c_ulong),
                ("serial", ctypes.c_ulong), ("error_code", ctypes.c_ubyte), ("request_code", ctypes.c_ubyte),
                ("minor_code", ctypes.c_ubyte)]


# C callback types for XSetErrorHandler and XSetIOErrorHandler.
ERROR_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(XErrorEvent))
IO_ERROR_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p)

# Constants from X.h / Xatom.h, under their C names.
ZPixmap = 2
AllPlanes = ctypes.c_ulong(0xFFFFFFFFFFFFFFFF)
IsViewable = 2
ClientMessage = 33
SubstructureNotifyMask = 1 << 19
SubstructureRedirectMask = 1 << 20
RevertToParent = 2
CurrentTime = 0
XA_CARDINAL, XA_WINDOW, XA_ATOM, XA_STRING = 6, 33, 4, 31


# ---------------------------------------------------------------- loading
def _load():
    """Open the X connection the first time it is needed. True if there is one.

    A failure (no DISPLAY, no library, no server) is remembered and not retried in this process. Call with _lock held.
    """
    if _x.get("pid") not in (None, os.getpid()):     # a forked child: never share the parent's X connection
        _x.update(tried=False, dpy=None)
    if _x["tried"]:
        return _x["dpy"] is not None
    _x["tried"] = True
    _x["pid"] = os.getpid()
    if not os.environ.get("DISPLAY"):
        return False
    try:
        lib = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        tst = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")
    except OSError:
        return False
    lib.XInitThreads()
    lib.XOpenDisplay.restype = ctypes.c_void_p
    lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    dpy = lib.XOpenDisplay(None)
    if not dpy:
        return False
    vp, ul, ui, i = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_uint, ctypes.c_int
    sig = {
        "XDefaultRootWindow": ([vp], ul), "XInternAtom": ([vp, ctypes.c_char_p, i], ul),
        "XGetWindowProperty": ([vp, ul, ul, ctypes.c_long, ctypes.c_long, i, ul, ctypes.POINTER(ul),
                                ctypes.POINTER(i), ctypes.POINTER(ul), ctypes.POINTER(ul),
                                ctypes.POINTER(ctypes.c_void_p)], i),
        "XFree": ([vp], i), "XQueryTree": ([vp, ul, ctypes.POINTER(ul), ctypes.POINTER(ul),
                                           ctypes.POINTER(ctypes.POINTER(ul)), ctypes.POINTER(ui)], i),
        "XGetWindowAttributes": ([vp, ul, ctypes.POINTER(XWindowAttributes)], i),
        "XTranslateCoordinates": ([vp, ul, ul, i, i, ctypes.POINTER(i), ctypes.POINTER(i), ctypes.POINTER(ul)], i),
        "XGetImage": ([vp, ul, i, i, ui, ui, ul, i], ctypes.POINTER(XImage)),
        "XDestroyImage": ([ctypes.POINTER(XImage)], i),
        "XSendEvent": ([vp, ul, i, ctypes.c_long, ctypes.POINTER(XEvent)], i),
        "XMapRaised": ([vp, ul], i), "XRaiseWindow": ([vp, ul], i),
        "XSetInputFocus": ([vp, ul, i, ul], i), "XMoveResizeWindow": ([vp, ul, i, i, ui, ui], i),
        "XMoveWindow": ([vp, ul, i, i], i),
        "XChangeProperty": ([vp, ul, ul, ul, i, i, ctypes.c_void_p, i], i),
        "XFlush": ([vp], i), "XSync": ([vp, i], i), "XDefaultScreen": ([vp], i),
        "XDisplayWidth": ([vp, i], i), "XDisplayHeight": ([vp, i], i),
        "XQueryPointer": ([vp, ul, ctypes.POINTER(ul), ctypes.POINTER(ul), ctypes.POINTER(i), ctypes.POINTER(i),
                           ctypes.POINTER(i), ctypes.POINTER(i), ctypes.POINTER(ui)], i),
        "XFetchName": ([vp, ul, ctypes.POINTER(ctypes.c_char_p)], i),
        "XKeysymToKeycode": ([vp, ul], ctypes.c_ubyte),
        "XGetInputFocus": ([vp, ctypes.POINTER(ul), ctypes.POINTER(i)], i),
        "XSetErrorHandler": ([ERROR_HANDLER], vp), "XSetIOErrorHandler": ([IO_ERROR_HANDLER], vp),
    }
    for name, (args, res) in sig.items():
        f = getattr(lib, name)
        f.argtypes, f.restype = args, res
    tsig = {"XTestFakeKeyEvent": ([vp, ui, i, ul], i), "XTestFakeButtonEvent": ([vp, ui, i, ul], i),
            "XTestFakeMotionEvent": ([vp, i, i, i, ul], i), "XTestFakeRelativeMotionEvent": ([vp, i, i, ul], i),
            "XTestQueryExtension": ([vp, ctypes.POINTER(i), ctypes.POINTER(i), ctypes.POINTER(i),
                                     ctypes.POINTER(i)], i)}
    for name, (args, res) in tsig.items():
        f = getattr(tst, name)
        f.argtypes, f.restype = args, res

    def on_error(_d, ev):
        """Note the X error instead of letting Xlib end the program. Exceptions can't cross back into C, so none may
        escape.
        """
        try:
            _x["error"] = int(ev.contents.error_code) or 1
        except Exception:
            _x["error"] = 1
        return 0

    def on_io_error(_d):
        """Mark the connection as gone when the X server goes away. Xlib still ends the process once this returns."""
        _x["dpy"] = None
        return 0

    _x["err_cb"] = (ERROR_HANDLER(on_error), IO_ERROR_HANDLER(on_io_error))   # kept alive
    lib.XSetErrorHandler(_x["err_cb"][0])
    lib.XSetIOErrorHandler(_x["err_cb"][1])
    _x.update(lib=lib, tst=tst, dpy=dpy)
    return True


def _atom(name):
    """The X atom for `name`, created if the server doesn't know it yet."""
    return _x["lib"].XInternAtom(_x["dpy"], name.encode(), 0)


def _root():
    """The default root window: the whole screen."""
    return _x["lib"].XDefaultRootWindow(_x["dpy"])


def _prop(win, name, req_type=0, max_len=4096):
    """(type, format, [items] or bytes) of a window property, or None if it is missing or the window is gone.

    `req_type` 0 accepts any type; `max_len` counts 32-bit units. Format 32 gives a list of ints, format 8 gives bytes.
    """
    lib, dpy = _x["lib"], _x["dpy"]
    at, fmt = ctypes.c_ulong(), ctypes.c_int()
    n, after = ctypes.c_ulong(), ctypes.c_ulong()
    data = ctypes.c_void_p()
    _x["error"] = 0
    ok = lib.XGetWindowProperty(dpy, win, _atom(name), 0, max_len, 0, req_type, ctypes.byref(at), ctypes.byref(fmt),
                                ctypes.byref(n), ctypes.byref(after), ctypes.byref(data))
    if ok != 0 or _x["error"] or not data.value:
        if data.value:
            lib.XFree(data)
        return None
    try:
        if fmt.value == 32:          # 32-bit items come back as C longs
            arr = ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))
            return at.value, 32, [arr[k] for k in range(n.value)]
        if fmt.value == 8:
            return at.value, 8, ctypes.string_at(data, n.value)
        return None
    finally:
        lib.XFree(data)


# ---------------------------------------------------------------- screen
def screen_size():
    """(width, height) of the X screen in pixels, across all monitors. 1920x1080 without a display."""
    with _lock:
        if not _load():
            return 1920, 1080
        lib, dpy = _x["lib"], _x["dpy"]
        s = lib.XDefaultScreen(dpy)
        return lib.XDisplayWidth(dpy, s), lib.XDisplayHeight(dpy, s)


def work_area():
    """(left, top, right, bottom) of the desktop minus panels (_NET_WORKAREA), else the whole screen."""
    with _lock:
        if _load():
            p = _prop(_root(), "_NET_WORKAREA", XA_CARDINAL)
            if p and len(p[2]) >= 4 and p[2][2] > 0 and p[2][3] > 0:
                x, y, w, h = p[2][:4]
                return int(x), int(y), int(x + w), int(y + h)
    w, h = screen_size()
    return 0, 0, w, h


# ---------------------------------------------------------------- windows
def _client_list():
    """Ids of the desktop's application windows, or every window two levels deep when no window manager lists them."""
    p = _prop(_root(), "_NET_CLIENT_LIST", XA_WINDOW)
    if p and p[2]:
        return [int(w) for w in p[2]]
    out = []                          # no EWMH window manager: the root's children and theirs

    def children(w):
        """Ids of the direct children of window `w`, bottom-most first."""
        r, parent = ctypes.c_ulong(), ctypes.c_ulong()
        kids, n = ctypes.POINTER(ctypes.c_ulong)(), ctypes.c_uint()
        if not _x["lib"].XQueryTree(_x["dpy"], w, ctypes.byref(r), ctypes.byref(parent), ctypes.byref(kids),
                                    ctypes.byref(n)):
            return []
        try:
            return [int(kids[k]) for k in range(n.value)]
        finally:
            if kids:
                _x["lib"].XFree(kids)
    for w in children(_root()):
        out.append(w)
        out.extend(children(w))
    return out


def title(win):
    """A window's title (_NET_WM_NAME, else WM_NAME), or "" when it has none or is gone."""
    with _lock:
        if not _load() or not win:
            return ""
        p = _prop(win, "_NET_WM_NAME")
        if p and p[1] == 8:
            return p[2].decode("utf-8", "replace")
        name = ctypes.c_char_p()
        if _x["lib"].XFetchName(_x["dpy"], win, ctypes.byref(name)) and name.value:
            t = name.value.decode("latin-1", "replace")
            _x["lib"].XFree(name)
            return t
        return ""


def pid(win):
    """The process id a window says it belongs to (_NET_WM_PID), or None. Under Proton this can be Wine's own id."""
    with _lock:
        if not _load() or not win:
            return None
        p = _prop(win, "_NET_WM_PID", XA_CARDINAL)
        return int(p[2][0]) if p and p[2] else None


def windows():
    """[(window id, title)] of the desktop's top-level windows."""
    with _lock:
        if not _load():
            return []
        return [(w, title(w)) for w in _client_list()]


def find(titles, exact=True):
    """The first top-level window whose title is one of `titles` (case-insensitive), or 0.

    With exact=False a title only has to contain one of them.
    """
    want = [t.lower() for t in titles if t]
    for w, t in windows():
        tl = (t or "").lower()
        if tl and (tl in want if exact else any(x in tl for x in want)):
            return w
    return 0


def _attrs(win):
    """The window's XWindowAttributes, or None if it is gone. Call with _lock held and the connection open."""
    a = XWindowAttributes()
    _x["error"] = 0
    if not _x["lib"].XGetWindowAttributes(_x["dpy"], win, ctypes.byref(a)) or _x["error"]:
        return None
    return a


def geometry(win):
    """(left, top, width, height) of the window's inside on the screen, or None."""
    with _lock:
        if not _load() or not win:
            return None
        a = _attrs(win)
        if a is None:
            return None
        x, y, child = ctypes.c_int(), ctypes.c_int(), ctypes.c_ulong()
        _x["lib"].XTranslateCoordinates(_x["dpy"], win, _root(), 0, 0, ctypes.byref(x), ctypes.byref(y),
                                        ctypes.byref(child))
        return x.value, y.value, a.width, a.height


def exists(win):
    """True while the window is still there."""
    with _lock:
        return bool(_load() and win and _attrs(win) is not None)


def is_minimized(win):
    """True if the window is hidden or unmapped. False when there is no such window."""
    with _lock:
        if not _load() or not win:
            return False
        p = _prop(win, "_NET_WM_STATE", XA_ATOM)
        if p and _atom("_NET_WM_STATE_HIDDEN") in p[2]:
            return True
        a = _attrs(win)
        return a is not None and a.map_state != IsViewable


def is_maximized(win):
    """True if the window is maximised in at least one direction."""
    with _lock:
        if not _load() or not win:
            return False
        p = _prop(win, "_NET_WM_STATE", XA_ATOM)
        return bool(p and {_atom("_NET_WM_STATE_MAXIMIZED_VERT"), _atom("_NET_WM_STATE_MAXIMIZED_HORZ")} & set(p[2]))


def active():
    """The focused top-level window (_NET_ACTIVE_WINDOW), or 0."""
    with _lock:
        if not _load():
            return 0
        p = _prop(_root(), "_NET_ACTIVE_WINDOW", XA_WINDOW)
        if p and p[2] and p[2][0]:
            return int(p[2][0])
        if _prop(_root(), "_NET_SUPPORTING_WM_CHECK", XA_WINDOW):
            return 0
        w, rev = ctypes.c_ulong(), ctypes.c_int()                    # no window manager: the X input focus
        _x["lib"].XGetInputFocus(_x["dpy"], ctypes.byref(w), ctypes.byref(rev))
        return int(w.value) if w.value > 1 else 0


def _client_message(win, name, data):
    """Send an EWMH request about `win` to the window manager, with up to five longs of `data`."""
    lib, dpy = _x["lib"], _x["dpy"]
    ev = XEvent()
    ev.xclient.type = ClientMessage
    ev.xclient.send_event = 1
    ev.xclient.window = win
    ev.xclient.message_type = _atom(name)
    ev.xclient.format = 32
    for k, v in enumerate(data[:5]):
        ev.xclient.l[k] = v
    lib.XSendEvent(dpy, _root(), 0, SubstructureRedirectMask | SubstructureNotifyMask, ctypes.byref(ev))


def activate(win):
    """Bring the window to the front with the keyboard focus (restores it when minimised)."""
    with _lock:
        if not _load() or not win:
            return False
        lib, dpy = _x["lib"], _x["dpy"]
        lib.XMapRaised(dpy, win)
        _client_message(win, "_NET_ACTIVE_WINDOW", [2, CurrentTime, 0, 0, 0])   # 2 = a pager / tool asks
        if not _prop(_root(), "_NET_SUPPORTING_WM_CHECK", XA_WINDOW):          # no window manager: focus it ourselves
            lib.XSetInputFocus(dpy, win, RevertToParent, CurrentTime)
        lib.XFlush(dpy)
        return True


def move_resize(win, x=None, y=None, w=None, h=None):
    """Move and / or resize a window's inside, in screen pixels; None keeps that value. True if the request was sent.

    The window manager has the last word, so read geometry() back to see what it did.
    """
    with _lock:
        if not _load() or not win:
            return False
        g = geometry(win)
        if g is None:
            return False
        nx, ny = (g[0] if x is None else x), (g[1] if y is None else y)
        nw, nh = (g[2] if w is None else w), (g[3] if h is None else h)
        if is_maximized(win):         # a maximised window ignores a new size: un-maximise it first
            _client_message(win, "_NET_WM_STATE", [0, _atom("_NET_WM_STATE_MAXIMIZED_VERT"),
                                                   _atom("_NET_WM_STATE_MAXIMIZED_HORZ"), 1, 0])
        _x["lib"].XMoveResizeWindow(_x["dpy"], win, int(nx), int(ny), max(1, int(nw)), max(1, int(nh)))
        _x["lib"].XFlush(_x["dpy"])
        return True


def set_decorated(win, on):
    """Window borders and title bar on / off (_MOTIF_WM_HINTS), like the game's own borderless mode."""
    with _lock:
        if not _load() or not win:
            return False
        hints = (ctypes.c_long * 5)(2, 0, 1 if on else 0, 0, 0)     # flags=decorations, decorations=0/1
        a = _atom("_MOTIF_WM_HINTS")
        _x["lib"].XChangeProperty(_x["dpy"], win, a, a, 32, 0, ctypes.cast(hints, ctypes.c_void_p), 5)
        _x["lib"].XFlush(_x["dpy"])
        return True


def is_decorated(win):
    """True if the window has borders, which is also the answer when it doesn't say."""
    with _lock:
        if not _load() or not win:
            return True
        p = _prop(win, "_MOTIF_WM_HINTS")
        if p and len(p[2]) >= 3 and p[2][0] & 2:
            return bool(p[2][2])
        return True


# ---------------------------------------------------------------- seeing
def _image_to_array(img):
    """An XImage's pixels as an RGB array of their own, or None if it isn't 32 bits per pixel."""
    import numpy as np
    xi = img.contents
    w, h, bpl, bpp = xi.width, xi.height, xi.bytes_per_line, xi.bits_per_pixel
    if bpp != 32 or w <= 0 or h <= 0:
        return None
    buf = np.ctypeslib.as_array(xi.data, shape=(h * bpl,)).copy()
    arr = buf.reshape(h, bpl)[:, :w * 4].reshape(h, w, 4)
    if xi.red_mask == 0xFF0000:       # the usual little-endian BGRX
        return arr[:, :, [2, 1, 0]].copy()
    return arr[:, :, [0, 1, 2]].copy()


def capture(win=None, region=None):
    """
    RGB numpy array of `region` (left, top, width, height) of the window's inside (win), or of the screen (win=None
    or 0). None when nothing could be grabbed. Parts outside the window are left black.
    """
    import numpy as np
    with _lock:
        if not _load():
            return None
        lib, dpy = _x["lib"], _x["dpy"]
        target = win or _root()
        a = _attrs(target)
        if a is None:
            return None
        W, H = a.width, a.height
        l, t, w, h = region if region else (0, 0, W, H)
        l, t, w, h = int(l), int(t), max(1, int(w)), max(1, int(h))
        x0, y0 = max(0, l), max(0, t)
        x1, y1 = min(W, l + w), min(H, t + h)
        out = np.zeros((h, w, 3), dtype=np.uint8)
        if x1 <= x0 or y1 <= y0:
            return out
        _x["error"] = 0
        img = lib.XGetImage(dpy, target, x0, y0, x1 - x0, y1 - y0, AllPlanes, ZPixmap)
        if not img or _x["error"]:
            return None
        try:
            part = _image_to_array(img)
        finally:
            lib.XDestroyImage(img)
        if part is None:
            return None
        out[y0 - t:y0 - t + part.shape[0], x0 - l:x0 - l + part.shape[1]] = part
        return out


def xtest_ok():
    """True if the X server has the XTest extension (how every key and click reaches the game)."""
    with _lock:
        if not _load():
            return False
        a, b, c, d = (ctypes.c_int() for _ in range(4))
        return bool(_x["tst"].XTestQueryExtension(_x["dpy"], ctypes.byref(a), ctypes.byref(b), ctypes.byref(c),
                                                  ctypes.byref(d)))


def key(keycode, down):
    """Press or release a key by X key code (evdev + 8) through XTest. Goes to whichever window has the focus."""
    with _lock:
        if _load() and keycode:
            _x["tst"].XTestFakeKeyEvent(_x["dpy"], int(keycode), 1 if down else 0, CurrentTime)
            _x["lib"].XFlush(_x["dpy"])


def button(n, down):
    """Press or release mouse button `n`: 1-3 are left / middle / right, 4 and 5 the wheel up / down."""
    with _lock:
        if _load():
            _x["tst"].XTestFakeButtonEvent(_x["dpy"], int(n), 1 if down else 0, CurrentTime)
            _x["lib"].XFlush(_x["dpy"])


def move_rel(dx, dy):
    """Move the pointer by (dx, dy) pixels."""
    with _lock:
        if _load():
            _x["tst"].XTestFakeRelativeMotionEvent(_x["dpy"], int(dx), int(dy), CurrentTime)
            _x["lib"].XFlush(_x["dpy"])


def sync():
    """Wait until the X server has handled everything sent so far."""
    with _lock:
        if _load():
            _x["lib"].XSync(_x["dpy"], 0)


