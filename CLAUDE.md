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
The upstream checkout was a player package, not the full dev tree. `README.md` mentions files that are **not here**:
`tests/`, `requirements.txt`, `launcher/make_linux_release.py`, `launcher/make_editions.py`, `launcher/make_release.py`,
the Windows `John76.exe`/`bootstrap.ps1`. Don't assume they exist.

## Running

```bash
./John76.sh                 # first run: system deps (asks first) or conda-forge fallback, venv in runtime/, app-menu entry; then the Control Panel
./John76.sh --setup         # redo setup
./John76.sh --steam-options # set/check PROTON_ENABLE_WAYLAND=0 on the game's Steam launch options (launcher/linux_steam_options.py)
runtime/venv/bin/python src/ui.py   # Control Panel directly, once runtime/ exists (conda fallback: runtime/env/bin/python)
```

Dependencies: `requirements-linux.txt` (re-installed whenever its hash changes) plus system Tk, Tesseract, libX11, libXtst.
`JOHN76_TESSERACT` / `TESSDATA_PREFIX` override the Tesseract location. The game must be an X11/XWayland window.

There is no test suite or linter config. Minimal checks: `python -m py_compile src/*.py`, `uvx pyflakes src/*.py`
(about 50 pre-existing warnings; don't add new ones), and importing every `src/` module inside a venv built from
`requirements-linux.txt`. Real behaviour can only be checked against the running game.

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
  Branch on `sys.platform` where behaviour differs; don't import win32 modules without `linux_compat` before them.
- **Input / capture**: `press.py` (`WindowsInputSimulator`) builds SendInput structs; every one goes out through
  `game_io.send_input`, and every screenshot through `game_io.screenshot`. Both wait while paused (F7), so new
  input or capture code must use them rather than `pyautogui`/`SendInput` directly. The cursor can only be moved
  relatively (`inputs.move_mouse`); there is no absolute "cursor to window point" on Linux.
  Background Mode (`gamewin.py`) is Windows-only, but `press.py`/`readtext.py`/`testmain.py` route all input and
  capture through `gamewin`, so it can't simply be deleted.
  Branch on `sys.platform` where behaviour differs; don't import win32 modules without `linux_compat` before them.
- **Input**: `press.py` (`WindowsInputSimulator`) is the live input helper. `input.py` duplicates it and nothing
  imports it.
- **Assets & learned data**: `icons/` (template images) and the `*.json` data files exist both at repo root and in
  `src/`, with different contents. `testmain.resource_path` resolves a relative path against the CWD, then `src/`,
  then the repo root, so which copy wins depends on where the bot was started. JSON files like
  `event_loading_cards.json`, `event_priority.json`, `do_not_scrap*.json` are learned/user state written at runtime.
  `config.json`, `fo76bot.log`, `picture_cache/` and `runtime/` are created at runtime (`config.json` next to `ui.py`).
- **Version**: `src/version.py` (`VERSION`, shown in the title bar), also in `START HERE.txt`. History in `CHANGELOG.md`.
- `src/compile.py` is the Windows PyInstaller build script (keeps an explicit `CUSTOM_MODULE_FILES` list; add new
  modules there if a Windows build is ever made).
