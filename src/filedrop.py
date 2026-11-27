"""
Drag files from Explorer onto a tkinter window, using Windows' own WM_DROPFILES message (no extra packages,
works in the PyInstaller build).

    stop = enable_file_drop(toplevel, on_drop)   # on_drop(paths, x_root, y_root), called on the Tk thread
    ...
    stop()                                       # before the window is destroyed

Returns None if drag-and-drop can't be enabled (not Windows, or the hook failed): the caller should offer
"click to choose a file" as well, which it does anyway.
"""
import ctypes
import sys

WM_DROPFILES = 0x0233
WM_COPYDATA = 0x004A
WM_COPYGLOBALDATA = 0x0049
MSGFLT_ALLOW = 1
GWL_WNDPROC = -4


def enable_file_drop(toplevel, on_drop):
    if sys.platform != "win32":
        return None
    try:
        from ctypes import wintypes
        user32, shell32 = ctypes.windll.user32, ctypes.windll.shell32
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        # 64-bit Windows exports SetWindowLongPtrW; 32-bit Python only has SetWindowLongW
        set_long = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
        set_long.restype = ctypes.c_void_p
        set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        user32.CallWindowProcW.restype = LRESULT
        user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT,
                                           wintypes.WPARAM, wintypes.LPARAM]
        shell32.DragQueryFileW.restype = wintypes.UINT
        shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, wintypes.UINT, ctypes.c_wchar_p, wintypes.UINT]
        shell32.DragFinish.argtypes = [ctypes.c_void_p]
        shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]

        toplevel.update_idletasks()
        hwnd = int(toplevel.wm_frame(), 16)   # the real top-level window, not Tk's inner child

        # Explorer can't drop onto a program running as admin unless these messages are let through
        try:
            for msg in (WM_DROPFILES, WM_COPYDATA, WM_COPYGLOBALDATA):
                user32.ChangeWindowMessageFilterEx(hwnd, msg, MSGFLT_ALLOW, None)
        except Exception:
            pass

        state = {"old": None}

        def wndproc(h, msg, wparam, lparam):
            if msg == WM_DROPFILES:
                try:
                    hdrop = ctypes.c_void_p(wparam)
                    count = shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
                    paths = []
                    for i in range(count):
                        n = shell32.DragQueryFileW(hdrop, i, None, 0)
                        buf = ctypes.create_unicode_buffer(n + 1)
                        shell32.DragQueryFileW(hdrop, i, buf, n + 1)
                        paths.append(buf.value)
                    shell32.DragFinish(hdrop)
                    pt = wintypes.POINT()
                    user32.GetCursorPos(ctypes.byref(pt))
                    # hand over to Tk: never run Tk code inside the window procedure itself
                    toplevel.after(0, lambda: on_drop(paths, pt.x, pt.y))
                except Exception:
                    pass
                return 0
            return user32.CallWindowProcW(state["old"], h, msg, wparam, lparam)

        proc = WNDPROC(wndproc)
        state["old"] = set_long(hwnd, GWL_WNDPROC, ctypes.cast(proc, ctypes.c_void_p))
        if not state["old"]:
            return None
        shell32.DragAcceptFiles(hwnd, True)
        toplevel._filedrop_proc = proc   # keep the callback alive as long as the window

        def stop():
            try:
                shell32.DragAcceptFiles(hwnd, False)
                set_long(hwnd, GWL_WNDPROC, state["old"])
            except Exception:
                pass

        return stop
    except Exception:
        return None
