"""
Health check: everything the bot depends on, one line each, without starting the bot or touching the game.

    ./brahmin.sh --doctor        (or: runtime/venv/bin/python src/doctor.py)

Each check prints OK, WARN (works, but something is off) or FAIL (the bot can't work like this). Exit code 1 if
anything failed. Nothing is changed, so it is safe to run with the game open.
"""
import importlib
import os
import shutil
import stat
import subprocess
import sys

import paths

# A check's verdict.
OK, WARN, FAIL = "OK", "WARN", "FAIL"
# Size of the game window while the bot runs.
BOT_SIZE = (1280, 800)
# (title, function) of every check, in the order they are shown.
CHECKS = []


def check(title):
    """Decorator: add a function returning (OK / WARN / FAIL, message) to CHECKS."""
    def wrap(fn):
        """Register the function and return it unchanged."""
        CHECKS.append((title, fn))
        return fn
    return wrap


@check("Python packages")
def packages():
    """Every Python package the bot needs can be imported."""
    missing = []
    for mod in ("numpy", "cv2", "PIL", "pytesseract", "psutil", "requests"):
        try:
            importlib.import_module(mod)
        except ImportError:
            missing.append(mod)
    if missing:
        return FAIL, f"missing: {', '.join(missing)} (run ./brahmin.sh --setup)"
    return OK, f"Python {sys.version.split()[0]}"


@check("X display")
def display():
    """There is an X display and it opens."""
    if not os.environ.get("DISPLAY"):
        if os.environ.get("WAYLAND_DISPLAY"):
            return FAIL, "DISPLAY is empty: enable XWayland, or log in to an X11 session"
        return FAIL, "DISPLAY is empty: run this from a desktop session"
    import x11
    if not x11.screen_size():
        return FAIL, f"can't open the X display {os.environ['DISPLAY']}"
    session = os.environ.get("XDG_SESSION_TYPE", "?")
    w, h = x11.screen_size()
    return OK, f"{os.environ['DISPLAY']}, {w}x{h}, {session} session"


@check("Keys and mouse (XTest)")
def xtest():
    """The X server can be sent keys and mouse events."""
    import x11
    if not os.environ.get("DISPLAY") or not x11.screen_size():
        return FAIL, "needs an X display (see above)"
    return (OK, "available") if x11.xtest_ok() else (FAIL, "the X server has no XTest extension (install libXtst)")


@check("Global hotkeys (F4-F7)")
def hotkeys():
    """pynput can listen for the global hotkeys."""
    try:
        importlib.import_module("pynput.keyboard")
    except Exception as e:
        reason = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        return WARN, f"pynput can't listen ({reason[:90]}); use the Control Panel's buttons"
    if os.environ.get("XDG_SESSION_TYPE") == "wayland":
        return WARN, "Wayland: hotkeys only reach B for Brahmin Bot while an X11 / XWayland window (like the game) has focus"
    return OK, "pynput can listen"


@check("Tesseract")
def tesseract():
    """Tesseract runs and has its English data."""
    import autodetect
    import settings
    path = settings.load_config().get("tesseract_path") or autodetect.tesseract()
    if not path or not (os.path.isfile(path) or shutil.which(path)):
        return FAIL, "not found (set it on the Configuration tab, or install tesseract)"
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=10)
        version = (out.stdout or out.stderr).splitlines()[0].strip()
        langs = subprocess.run([path, "--list-langs"], capture_output=True, text=True, timeout=10).stdout.split()
    except (OSError, subprocess.SubprocessError, IndexError) as e:
        return FAIL, f"{path} won't run: {e}"
    if "eng" not in langs:
        return FAIL, f"{version} at {path}, but the English language data (eng) is missing"
    return OK, f"{version} at {path}"


@check("Fallout 76 install")
def install():
    """The game and its Fallout76Prefs.ini are found."""
    import autodetect
    import settings
    cfg = settings.load_config()
    exe = cfg.get("game_path") or autodetect.fallout_exe()
    ini = cfg.get("ini_path") or autodetect.prefs_ini(exe)
    if not exe or not os.path.isfile(exe):
        return FAIL, "Fallout76.exe not found in any Steam library (set it on the Configuration tab)"
    if not ini or not os.path.isfile(ini):
        return FAIL, f"game at {exe}, but no Fallout76Prefs.ini (start the game once so it makes one)"
    return OK, f"{exe}; prefs {ini}"


@check("Steam launch option")
def steam_option():
    """The launch option that keeps the game on XWayland is set."""
    script = os.path.join(paths.PROJECT_DIR, "launcher", "linux_steam_options.py")
    rc = subprocess.run([sys.executable, script, "check"], capture_output=True, timeout=30).returncode
    if rc == 0:
        return OK, "PROTON_ENABLE_WAYLAND=0 is set"
    if rc == 1:
        return WARN, "PROTON_ENABLE_WAYLAND=0 isn't set: newer Proton may give the game a Wayland window B for Brahmin Bot can't see"
    return WARN, "couldn't find Steam's settings to check (run ./brahmin.sh --steam-options)"


@check("UniMap (Walk to a scrap bench)")
def unimap():
    """UniMap is installed (only the walk to a bench needs it)."""
    import autodetect
    import settings
    import unimap_install
    cfg = settings.load_config()
    exe = cfg.get("game_path") or autodetect.fallout_exe()
    st = unimap_install.status(exe, cfg.get("ini_path") or autodetect.prefs_ini(exe))
    return (OK, "installed") if st.ok else (WARN, "not installed: " + "; ".join(st.problems))


@check("Game Custom.ini")
def custom_ini_check():
    """The bot's Custom.ini is in place."""
    import autodetect
    import custom_ini
    import settings
    cfg = settings.load_config()
    exe = cfg.get("game_path") or autodetect.fallout_exe()
    st = custom_ini.state(cfg.get("ini_path") or autodetect.prefs_ini(exe), exe)
    return (OK if st.kind == "prepped" else WARN), st.text


@check("Game window")
def game_window():
    """The game window is there, at the bot's size."""
    import desktop
    import game
    win = desktop.find_window()
    if not win:
        return (WARN, "the game is running but its window isn't visible") if game.fo76running() else \
            (WARN, "the game isn't running (start it to check the window and capture)")
    g = desktop.geometry(win)
    size = (g[2], g[3]) if g else None
    if size != BOT_SIZE:
        return WARN, f"found, {size[0]}x{size[1]} (the bot needs 1280x800 borderless; Start sets it)" if size else \
            "found, but its size can't be read"
    return OK, "found, 1280x800"


@check("Screen capture")
def capture():
    """The game window can be captured and isn't black."""
    import desktop
    if not desktop.find_window():
        return WARN, "skipped (no game window)"
    a = desktop.grab((0, 0, 320, 200))
    if a is None or not a.size:
        return FAIL, "nothing could be captured"
    if a.max() == 0:
        return FAIL, "the capture is black: the game window can't be read (a compositor / Wayland issue)"
    return OK, f"the game window can be read ({a.shape[1]}x{a.shape[0]} test grab)"


@check("Settings and state folder")
def state():
    """The state folder is writable, the runtime folder private, and no file was found damaged."""
    import settings
    d = paths.state_dir()
    if not os.access(d, os.W_OK):
        return FAIL, f"{d} isn't writable"
    run = paths.runtime_dir()
    if stat.S_IMODE(os.stat(run).st_mode) != 0o700:
        return FAIL, f"{run} isn't private"
    corrupt = [f for f in os.listdir(d) if ".corrupt-" in f]
    cfg = "config.json" if os.path.isfile(settings.CACHE_FILE) else "no config.json yet"
    note = f"; damaged files kept aside: {', '.join(corrupt)}" if corrupt else ""
    return (WARN if corrupt else OK), f"{d} ({cfg}); runtime {run}{note}"


def results(checks=CHECKS):
    """[(title, OK / WARN / FAIL, message)] for every check. A check that crashes is a FAIL with the reason."""
    out = []
    for title, fn in checks:
        try:
            status, msg = fn()
        except Exception as e:
            status, msg = FAIL, f"the check itself failed: {type(e).__name__}: {e}"
        out.append((title, status, msg))
    return out


def run(checks=CHECKS, out=print):
    """Run every check, one line each; returns the number of FAILs."""
    found = results(checks)
    for title, status, msg in found:
        out(f"  [{status:^4}] {title}: {msg}")
    return sum(status == FAIL for _, status, _ in found)


def main():
    """Run every check and print the result. Returns the exit code."""
    print("\n  B for Brahmin Bot health check\n")
    failed = run()
    print(f"\n  {'All good.' if not failed else f'{failed} problem(s) above need fixing.'}\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
