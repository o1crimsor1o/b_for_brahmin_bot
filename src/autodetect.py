"""
Finds Fallout76.exe, Fallout76Prefs.ini and Tesseract on their own, so a first-time user only presses Start.

    autodetect.fallout_exe()   -> path or None   (every Steam library: native, Flatpak, Snap)
    autodetect.prefs_ini(exe)  -> path or None   (Documents inside the game's Proton prefix)
    autodetect.tesseract()     -> path or None   (BRAHMIN_TESSERACT, then the system's tesseract)

Pure path logic; every candidate list is built by functions that can be called with fake roots
(steam_library_paths / exe_candidates / ini_candidates / tesseract_candidates).
"""
import os
import re
import shutil

STEAM_APP_ID = "1151340"     # Fallout 76 on Steam (Linux: run through Proton, its files in compatdata/1151340)
# Steam's name first, then the Microsoft Store / Game Pass one.
PREFS_NAMES = ("Fallout76Prefs.ini", "Project76Prefs.ini")
# src/ and the folder it is in.
HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)


def _exists(p):
    """True if `p` is an existing file."""
    try:
        return bool(p) and os.path.isfile(p)
    except Exception:
        return False


def steam_roots():
    """The Steam folders that exist on this PC."""
    out = []
    for r in linux_steam_roots():
        if os.path.isdir(r) and r not in out:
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
    """Every Steam library of every Steam install, each once."""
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


def exe_candidates(libraries=()):
    """Where Fallout76.exe would be in each library."""
    return [os.path.join(lib, "steamapps", "common", "Fallout76", "Fallout76.exe") for lib in libraries]


def fallout_exe():
    """The first Fallout76.exe found in a Steam library, or None."""
    libs = []
    for root in steam_roots():
        libs += steam_library_paths(root)
    for p in exe_candidates(libs):
        if _exists(p):
            return p
    return None


# ---------------------------------------------------------------- Fallout76Prefs.ini
def documents_dirs():
    """The game runs in Proton: its Documents folder is inside the Steam prefix of each library."""
    out = []
    for p in proton_documents(all_steam_libraries()):
        if p not in out:
            out.append(p)
    return out


def ini_candidates(docs, exe=None):
    """Where the prefs file would be under each Documents folder. The Game Pass name comes first for a Game Pass exe."""
    names = PREFS_NAMES
    if exe and "gamepass" in os.path.basename(exe).lower():
        names = tuple(reversed(PREFS_NAMES))
    return [os.path.join(d, "My Games", "Fallout 76", n) for d in docs for n in names]


def prefs_ini(exe=None):
    """The first prefs file found, or None."""
    for p in ini_candidates(documents_dirs(), exe):
        if _exists(p):
            return p
    return None


# ---------------------------------------------------------------- tesseract
def tesseract_candidates(env=None):
    """BRAHMIN_TESSERACT first (brahmin.sh sets it for its conda-forge copy; JOHN76_TESSERACT is the old name),
    then the system's own."""
    env = os.environ if env is None else env
    override = env.get("BRAHMIN_TESSERACT") or env.get("JOHN76_TESSERACT")
    c = [override] if override else []
    found = shutil.which("tesseract")
    for p in ([found] if found else []) + ["/usr/bin/tesseract", "/usr/local/bin/tesseract"]:
        if p not in c:
            c.append(p)
    return c


def tesseract():
    """The first tesseract program found, or None."""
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
