#!/usr/bin/env python3
"""
Render the Control Panel to PNGs, one per tab, without touching your setup: a throwaway state folder, no path
autodetect, no automatic UniMap install, no reading other installs' stats, no global hotkeys, no bot. Needs an X display (XWayland is fine) and
ImageMagick's `import`; the window shows on screen for a few seconds.

    runtime/venv/bin/python tools/panel_preview.py OUT_DIR                     # the default colours
    runtime/venv/bin/python tools/panel_preview.py OUT_DIR "Pip-Boy Green"     # a preset
    runtime/venv/bin/python tools/panel_preview.py OUT_DIR Custom "#7FB2FF"    # your own colour
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

# The repository.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Tabs in the Control Panel.
TABS = 4
SETTLE_MS = 1500          # per tab: pictures are cut out in the background
FIRST_MS = 4000           # the first build also sizes and places the window


def main(out, preset=None, accent=None):
    """Render every tab into `out` (created if missing). Returns 1 if a picture couldn't be taken.

    preset and accent are the Display Color settings; None is the default look.
    """
    home = tempfile.mkdtemp(prefix="brahmin-preview-")
    os.environ["BRAHMIN_HOME"] = home
    sys.path.insert(0, os.path.join(ROOT, "src"))
    os.makedirs(out, exist_ok=True)
    if preset:
        with open(os.path.join(home, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"display_color": {"preset": preset, "accent": accent}}, f)

    import autodetect
    import unimap_install
    autodetect.pick = lambda current, finder: current or ""
    unimap_install.find_archive = lambda *a, **k: None
    import tkinter as tk
    import theme as T
    import ui
    ui.start_global_f5_listener = lambda: None
    ui.event_stats_import = lambda: None     # it would read other installs' stats from your home folder

    root = tk.Tk()
    root.withdraw()
    T.init(root)
    ui.root_tk_instance = root
    ui.setup_main_app_window(root)
    root.geometry("+40+40")
    failed = []

    def shoot(i):
        """Save the window, frame included, as tab<i>.png."""
        root.update()
        root.lift()
        frame = root.wm_frame()
        target = frame if frame not in ("", "0x0") else str(root.winfo_id())
        path = os.path.join(out, f"tab{i}.png")
        r = subprocess.run(["import", "-window", target, path], capture_output=True, text=True)
        print(path if r.returncode == 0 else f"{path}: {r.stderr.strip()}")
        if r.returncode:
            failed.append(path)

    def step(i):
        """Show tab `i`, take its picture once it has settled, and go on to the next; close the window after the last."""
        if i >= TABS:
            root.destroy()
            return
        if i:
            ui.clear_window()
            ui.setup_main_app_window(root, start_tab=i)
        root.after(SETTLE_MS, lambda: (shoot(i), step(i + 1)))

    root.after(FIRST_MS - SETTLE_MS, lambda: step(0))
    root.mainloop()
    shutil.rmtree(home, ignore_errors=True)
    return 1 if failed else 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:4]))
