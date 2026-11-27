"""
Finds Fallout76.exe, Fallout76Prefs.ini and tesseract.exe on their own, so a first-time user only presses Start.

    autodetect.fallout_exe()   -> path or None   (Steam libraries, Game Pass, Bethesda.net, common drives)
    autodetect.prefs_ini(exe)  -> path or None   (Documents, also when OneDrive moved it)
    autodetect.tesseract()     -> path or None   (the launcher's own copy first, then the usual installs)

Pure path logic + a few registry reads; every candidate list is built by functions that tests can call with fake
roots (steam_library_paths / exe_candidates / ini_candidates / tesseract_candidates).
"""
import os
import re
import shutil
import string
import sys

GAME_EXES = ("Fallout76.exe", "Project76_GamePass.exe", "Project76.exe")
STEAM_APP_ID = "1151340"     # Fallout 76 on Steam (Linux: run through Proton, its files in compatdata/1151340)
IS_LINUX = sys.platform.startswith("linux")
PREFS_NAMES = ("Fallout76Prefs.ini", "Project76Prefs.ini")
HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)


def _exists(p):
    try:
        return bool(p) and os.path.isfile(p)
    except Exception:
        return False


# ---------------------------------------------------------------- registry (Windows only)
def _reg(root_name, key, value):
    try:
        import winreg
        root = getattr(winreg, root_name)
        for view in (0, getattr(winreg, "KEY_WOW64_64KEY", 0), getattr(winreg, "KEY_WOW64_32KEY", 0)):
            try:
                with winreg.OpenKey(root, key, 0, winreg.KEY_READ | view) as k:
                    return str(winreg.QueryValueEx(k, value)[0])
            except OSError:
                continue
    except Exception:
        pass
    return None


def steam_roots():
    roots = []
    for root, key, val in (("HKEY_CURRENT_USER", r"Software\Valve\Steam", "SteamPath"),
                           ("HKEY_LOCAL_MACHINE", r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                           ("HKEY_LOCAL_MACHINE", r"SOFTWARE\Valve\Steam", "InstallPath")):
        p = _reg(root, key, val)
        if p:
            roots.append(os.path.normpath(p))
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            roots.append(os.path.join(base, "Steam"))
    if IS_LINUX:
        roots += [r for r in linux_steam_roots() if os.path.isdir(r)]
    out = []
    for r in roots:
        if r.lower() not in [o.lower() for o in out]:
            out.append(r)
    return out


def linux_steam_roots(home=None):
    """Where Steam lives on Linux: the native package, the Flatpak and the Snap."""
    home = home or os.path.expanduser("~")
    return [os.path.join(home, ".steam", "steam"), os.path.join(home, ".steam", "root"),
            os.path.join(home, ".local", "share", "Steam"),
            os.path.join(home, ".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam"),
            os.path.join(home, ".var", "app", "com.valvesoftware.Steam", "data", "Steam"),
            os.path.join(home, "snap", "steam", "common", ".local", "share", "Steam")]


def proton_documents(libraries):
    """The Proton prefix's Documents folder for Fallout 76 in each Steam library (the game's settings live there)."""
    out = []
    for lib in libraries:
        users = os.path.join(lib, "steamapps", "compatdata", STEAM_APP_ID, "pfx", "drive_c", "users")
        out += [os.path.join(users, "steamuser", "Documents"), os.path.join(users, "steamuser", "My Documents")]
    return out


def all_steam_libraries():
    libs = []
    for root in steam_roots():
        for lib in steam_library_paths(root):
            real = os.path.realpath(lib)
            if real not in [os.path.realpath(x) for x in libs]:
                libs.append(lib)
    return libs


def steam_library_paths(steam_root, vdf_text=None):
    """Every Steam library a Steam install knows (steamapps/libraryfolders.vdf), the install itself first."""
    libs = [steam_root]
    if vdf_text is None:
        try:
            with open(os.path.join(steam_root, "steamapps", "libraryfolders.vdf"), encoding="utf-8",
                      errors="replace") as f:
                vdf_text = f.read()
        except OSError:
            vdf_text = ""
    for m in re.finditer(r'"path"\s+"([^"]+)"', vdf_text):
        libs.append(os.path.normpath(m.group(1).replace("\\\\", "\\")))
    for m in re.finditer(r'^\s*"\d+"\s+"([A-Za-z]:[^"]+)"', vdf_text, re.M):     # old format: "1" "D:\\Lib"
        libs.append(os.path.normpath(m.group(1).replace("\\\\", "\\")))
    out = []
    for p in libs:
        if p.lower() not in [o.lower() for o in out]:
            out.append(p)
    return out


def _drives():
    if os.name != "nt":
        return []
    return [f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]


def exe_candidates(libraries=(), drives=()):
    c = []
    for lib in libraries:
        c.append(os.path.join(lib, "steamapps", "common", "Fallout76", "Fallout76.exe"))
    for d in drives:
        c += [os.path.join(d, "SteamLibrary", "steamapps", "common", "Fallout76", "Fallout76.exe"),
              os.path.join(d, "Steam", "steamapps", "common", "Fallout76", "Fallout76.exe"),
              os.path.join(d, "Program Files (x86)", "Steam", "steamapps", "common", "Fallout76", "Fallout76.exe"),
              os.path.join(d, "Games", "Steam", "steamapps", "common", "Fallout76", "Fallout76.exe"),
              os.path.join(d, "XboxGames", "Fallout 76", "Content", "Project76_GamePass.exe"),
              os.path.join(d, "Program Files", "Bethesda.net Launcher", "games", "Fallout76", "Fallout76.exe"),
              os.path.join(d, "Program Files (x86)", "Bethesda.net Launcher", "games", "Fallout76", "Fallout76.exe")]
    return c


def fallout_exe():
    libs = []
    for root in steam_roots():
        libs += steam_library_paths(root)
    for p in exe_candidates(libs, _drives()):
        if _exists(p):
            return p
    return None


# ---------------------------------------------------------------- Fallout76Prefs.ini
def documents_dirs():
    """Documents folders, the real one first (OneDrive often moves it)."""
    out = []
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:   # CSIDL_PERSONAL
                out.append(buf.value)
        except Exception:
            pass
    home = os.path.expanduser("~")
    if IS_LINUX:                       # the game runs in Proton: its Documents are inside the Steam prefix
        for p in proton_documents(all_steam_libraries()):
            if p not in out:
                out.append(p)
    for p in (os.path.join(home, "Documents"), os.path.join(home, "OneDrive", "Documents"),
              os.path.join(os.environ.get("OneDrive", home), "Documents")):
        if p.lower() not in [o.lower() for o in out]:
            out.append(p)
    return out


def ini_candidates(docs, exe=None):
    names = PREFS_NAMES
    if exe and "gamepass" in os.path.basename(exe).lower():
        names = tuple(reversed(PREFS_NAMES))
    return [os.path.join(d, "My Games", "Fallout 76", n) for d in docs for n in names]


def prefs_ini(exe=None):
    for p in ini_candidates(documents_dirs(), exe):
        if _exists(p):
            return p
    return None


# ---------------------------------------------------------------- tesseract
def tesseract_candidates(project=PROJECT, env=None):
    env = os.environ if env is None else env
    c = []
    if env.get("JOHN76_TESSERACT"):
        c.append(env["JOHN76_TESSERACT"])
    c.append(os.path.join(project, "runtime", "tesseract", "tesseract.exe"))      # the launcher's own copy
    for base in (env.get("ProgramFiles"), env.get("ProgramFiles(x86)"),
                 os.path.join(env.get("LOCALAPPDATA", ""), "Programs") if env.get("LOCALAPPDATA") else None,
                 env.get("LOCALAPPDATA")):
        if base:
            c.append(os.path.join(base, "Tesseract-OCR", "tesseract.exe"))
    c.append(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    if IS_LINUX or os.name != "nt":      # after an explicit JOHN76_TESSERACT: the system's own tesseract
        found = shutil.which("tesseract")
        linux = ([found] if found else []) + ["/usr/bin/tesseract", "/usr/local/bin/tesseract"]
        at = 2 if env.get("JOHN76_TESSERACT") else 1          # after the launcher's own copy too
        c = c[:at] + [p for p in linux if p not in c[:at]] + c[at:]
    return c


def tesseract():
    for p in tesseract_candidates():
        if _exists(p):
            return p
    return None


def pick(current, finder):
    """current if it is a real file, else what finder() finds, else current (so the field isn't emptied)."""
    if _exists(current):
        return current
    try:
        found = finder()
    except Exception:
        found = None
    return found or current
