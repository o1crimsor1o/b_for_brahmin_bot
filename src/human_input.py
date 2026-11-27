"""
When did a HUMAN last touch the keyboard or mouse? (Not the bot: its keys and clicks are "injected" and ignored.)

Used by the update notice: a Vault Dweller who didn't answer is assumed to be away, and the notice comes back the
next time a real key or mouse move happens. Windows: low-level hooks (the injected flag tells the bot apart from
hardware). Elsewhere: the pointer position, polled by the caller through poll_pointer().
Own DLL handles (not ctypes.windll) so this can't disturb another module's function signatures.
"""
import sys
import threading
import time

IS_WIN = sys.platform == "win32"
MOVE_MIN_PX = 6                     # a mouse move smaller than this is jitter, not a person

_state = {"last": 0.0, "ok": False, "thread": None, "pt": None}


def last_human():
    """time.time() of the last real keyboard / mouse input seen (0.0 = none yet)."""
    return _state["last"]


def running():
    return _state["ok"]


def note_human(t=None):
    _state["last"] = time.time() if t is None else t


def poll_pointer(xy):
    """Fallback without hooks (non-Windows): feed the pointer position; a real move counts as input."""
    last, _state["pt"] = _state["pt"], tuple(xy)
    if last is not None and abs(xy[0] - last[0]) + abs(xy[1] - last[1]) >= MOVE_MIN_PX:
        note_human()


def start():
    """Start watching (Windows). Safe to call twice. Returns True if the hooks are in."""
    if not IS_WIN or _state["thread"] is not None:
        return _state["ok"]
    t = threading.Thread(target=_run, name="update-notice-input", daemon=True)
    _state["thread"] = t
    t.start()
    return True


def _run():
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        LRESULT = ctypes.c_ssize_t
        HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

        class KBD(ctypes.Structure):
            _fields_ = [("vk", wintypes.DWORD), ("scan", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

        class MS(ctypes.Structure):
            _fields_ = [("pt", wintypes.POINT), ("data", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

        user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallNextHookEx.restype = LRESULT
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
        user32.SetWindowsHookExW.restype = ctypes.c_void_p
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE

        def kb(n, wp, lp):
            try:
                if n == 0 and not ctypes.cast(lp, ctypes.POINTER(KBD)).contents.flags & 0x10:   # LLKHF_INJECTED
                    note_human()
            except Exception:
                pass
            return user32.CallNextHookEx(None, n, wp, lp)

        def ms(n, wp, lp):
            try:
                if n == 0:
                    m = ctypes.cast(lp, ctypes.POINTER(MS)).contents
                    if not m.flags & 0x01:                                                      # LLMHF_INJECTED
                        if wp == 0x0200:                                                        # WM_MOUSEMOVE
                            last, _state["pt"] = _state["pt"], (m.pt.x, m.pt.y)
                            if last is None or abs(m.pt.x - last[0]) + abs(m.pt.y - last[1]) >= MOVE_MIN_PX:
                                note_human()
                        else:
                            note_human()
            except Exception:
                pass
            return user32.CallNextHookEx(None, n, wp, lp)

        procs = (HOOKPROC(kb), HOOKPROC(ms))            # keep references: the hooks must outlive this frame
        hmod = kernel32.GetModuleHandleW(None)
        h1 = user32.SetWindowsHookExW(13, procs[0], hmod, 0)    # WH_KEYBOARD_LL
        h2 = user32.SetWindowsHookExW(14, procs[1], hmod, 0)    # WH_MOUSE_LL
        _state["ok"] = bool(h1 and h2)
        if not _state["ok"]:
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
    except Exception:
        _state["ok"] = False
