# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

John76: a Python/Tkinter bot that farms Fallout 76 public events (plus a Scrap Bot, S.C.O.R.E. booster, friend
following, emotes) by reading the screen (OpenCV template matching + Tesseract OCR) and sending keys/mouse. The code
was written for Windows; this repo is a **Linux-only (Steam/Proton) fork**, where `src/linux_compat.py` fakes the
Windows APIs on top of X11. The fork is deliberately offline/anonymous: no auto-update, no shared scoreboard, nothing
that identifies the player to other installs. Don't reintroduce phone-home features. Removing remaining Windows-only
code is ongoing (see the Architecture notes for what is still there and why).

The upstream checkout was a player package, not the full dev tree: there is no `tests/` directory, no Windows
build, and no release-packaging scripts.

## Running

```bash
./John76.sh                 # first run: system deps (asks first) or conda-forge fallback, venv in runtime/, app-menu entry; then the Control Panel
./John76.sh --setup         # redo setup
./John76.sh --steam-options # set/check PROTON_ENABLE_WAYLAND=0 on the game's Steam launch options (launcher/linux_steam_options.py)
runtime/venv/bin/python src/ui.py   # Control Panel directly, once runtime/ exists (conda fallback: runtime/env/bin/python)
```

Dependencies: `requirements-linux.txt` (re-installed whenever its hash changes) plus system Tk, Tesseract, libX11, libXtst.
`JOHN76_TESSERACT` / `TESSDATA_PREFIX` override the Tesseract location. The game must be an X11/XWayland window.

```bash
runtime/venv/bin/python -m unittest discover -s tests -t .              # all unit tests (stdlib unittest)
runtime/venv/bin/python -m unittest tests.test_event_data                # one module
runtime/venv/bin/python -m unittest tests.test_paths.Migrate.test_runs_once_per_state_folder   # one test
uvx pyflakes src/*.py tests/*.py                                         # lint
```

Tests cover the pure logic (paths/migration, autodetect, event classification and priority, loading-card learning,
log summaries, Do Not Scrap matching, UniMap ini edits, session stats, friend pictures). `tests/__init__.py` puts
`src/` on `sys.path` and points `JOHN76_HOME` at a temp dir; use `tests.helpers.TempStateCase` for anything that
touches state. Screen reading and input can only be checked against the running game.

## Release workflow

Work on `development`; `main` only receives PRs from it. Each release: add an entry at the top of `CHANGELOG.md`,
bump `VERSION` in `src/version.py` and the version in the `START HERE.txt` title, commit, tag `v<version>`, push the
branch and tag, and open a PR `development` → `main` (merge with a merge commit, not squash, so the tag stays on
`main`'s history).

## Architecture

- **Entry point / process model**: `src/ui.py` is the Control Panel (Tk). START launches the bot in a separate
  `multiprocessing` process running `testmain.main` (event bot), `scrapbot.scrap_main` (Scrap Bot) or
  `testmain.emote_scan_main`. Hotkeys via pynput: F5 stop, F4 swap event/scrap bot, F7 pause (`pause_control.py`).
  Panes (`*_pane.py`) are the UI tabs; the look is all in `theme.py`.
- **Bot core**: `src/testmain.py` (~6.5k lines) is a loop-driven state machine: read screen → classify state (map
  open, loading, in event, workbench, dialogs, caps prompt, …) → press keys. The README admits it is redundant and
  treated as stochastic; change it surgically. Specialised vision lives in `*_vision.py`, `readtext.py` (OCR),
  `event_context.py`/`event_data.py` (which event is loading), `screen_guard.py`, `walk_to_bench.py`, `score_boost.py`.
- **Platform shim**: every module touching Windows APIs does `import linux_compat` *first*. On Linux it installs
  stand-in `win32gui`/`win32api`/`win32con`, `ctypes.windll` (SendInput → XTest) and `pyautogui` (screenshot +
  OpenCV locate) in `sys.modules`, built on `x11.py` (libX11/libXtst via ctypes). It leaves already-present modules
  alone so tests can stub them. Coordinates are relative to the **game window's** top-left, not the screen. All
  screenshot regions, OCR boxes and icon templates assume a 1280x800 borderless game; `resolution.py` resizes the
  live window between this Bot Resolution and the player's own resolution rather than scaling coordinates.
  The fork is Linux-only: don't add `sys.platform` branches. Don't import win32 modules without `linux_compat`
  before them.
- **Input / capture**: `press.py` (`WindowsInputSimulator`) builds SendInput structs; every one goes out through
  `game_io.send_input`, and every screenshot through `game_io.screenshot`. Both wait while paused (F7), so new
  input or capture code must use them rather than `pyautogui`/`SendInput` directly. The cursor can only be moved
  relatively (`inputs.move_mouse`); there is no absolute "cursor to window point" on Linux.
- **Files**: `src/paths.py` is the only place paths are decided. `paths.assets(...)` = shipped, read-only files in
  `src/` (`icons/`, `brand/`, seed data in `src/data/`); `testmain.resource_path` maps icon paths onto it.
  `paths.state(...)` = everything written at runtime (`config.json`, `fo76bot.log`, learned JSON, friend pictures,
  `picture_cache/`, `debug/`), in `~/.local/share/John76/` or `$JOHN76_HOME`. Never write into the repo or rely on
  the working directory. `paths.migrate()` (run by `ui.py` at start, once per state folder, marked by `.migrated`)
  copies older versions' files in and seeds from `src/data/`.
- **Version**: `src/version.py` (`VERSION`, shown in the title bar), also in `START HERE.txt`. History in `CHANGELOG.md`.
