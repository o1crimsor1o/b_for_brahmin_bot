# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

John76: a Python/Tkinter bot that farms Fallout 76 public events (plus a Scrap Bot, S.C.O.R.E. booster, friend
following, emotes) by reading the screen (OpenCV template matching + Tesseract OCR) and sending keys/mouse. The code
was written for Windows; this repo is a **Linux-only (Steam/Proton) fork** that drives the game through X11 directly
(`src/desktop.py` on `src/x11.py`). The fork is deliberately offline/anonymous: no auto-update, no shared scoreboard,
nothing that identifies the player to other installs. Don't reintroduce phone-home features or Windows code paths.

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
tools/check.py                                                           # everything: compile, pyflakes, tests
runtime/venv/bin/python -m unittest discover -s tests -t .              # all unit tests (stdlib unittest)
runtime/venv/bin/python -m unittest tests.test_event_data                # one module
runtime/venv/bin/python -m unittest tests.test_paths.Migrate.test_runs_once_per_state_folder   # one test
uvx pyflakes src/*.py tests/*.py                                         # lint (keep it clean)
```

Tests cover the pure logic (paths/migration, autodetect, event classification and priority, loading-card learning,
log summaries, Do Not Scrap matching, UniMap ini edits, session stats, friend pictures). `tests/__init__.py` puts
`src/` on `sys.path` and points `JOHN76_HOME` at a temp dir; use `tests.helpers.TempStateCase` for anything that
touches state. Screen reading and input can only be checked against the running game.

## Release workflow

Work on `development`; `main` only receives PRs from it. Note every user-visible change under `## Unreleased` at
the top of `CHANGELOG.md` as you go. Then:

1. `tools/release.py X.Y` on a clean `development`: runs `tools/check.py`, turns `## Unreleased` into
   `## X.Y - <date>`, bumps `src/version.py` and the `START HERE.txt` title, commits `Release X.Y`.
2. Push, open the PR `development` → `main`, merge with **Create a merge commit** (squash cuts `main` off from
   `development`'s history and every later back-merge conflicts).
3. `tools/release.py --tag`: tags `origin/main` as `vX.Y` and pushes the tag. Then `git merge --ff-only origin/main`
   on `development`.

The pre-commit hook runs `tools/check.py`; install it once per clone with `git config core.hooksPath tools/hooks`.

## Architecture

- **Entry point / process model**: `src/ui.py` is the Control Panel (Tk). START launches the bot in a separate
  `multiprocessing` process running `testmain.main` (event bot), `scrapbot.scrap_main` (Scrap Bot) or
  `testmain.emote_scan_main`. Hotkeys via pynput: F5 stop, F4 swap event/scrap bot, F7 pause (`pause_control.py`).
  Panes (`*_pane.py`) are the UI tabs; the look is all in `theme.py`.
- **Bot core**: `src/testmain.py` (~4.4k lines) is a loop-driven state machine: read screen → classify state (map
  open, loading, in event, workbench, dialogs, caps prompt, …) → press keys. Everything the bot remembers between
  steps lives on one object, `bot_state.S` (`S.team_check_pending`, `S.events_finished`, …): testmain sets each
  starting value at import, other modules read and write `bot_state.S.<name>`. Never add a rebound module global
  (`global x`) again: put it on `S`. Change testmain surgically. Stateless parts live beside it:
  `game.py` (game process/window, shared frame, icon search, `inputs`, logger), `screen_text.py` (pure OCR-word
  classifiers, unit tested), `map_screen.py` (map, event list, Pay Caps, too-close guard), `social_menu.py` (social
  tabs, team HUD, Public Teams, main menu), `friend_rows.py` (Friends list rows and name matching), `emotes.py`
  (emote wheel plumbing). These never import `testmain`. A function can move out of `testmain` when everything it uses
  is importable (state through `S`) and it doesn't depend on its module (`settle_to_world` passes
  `sys.modules[__name__]` to `screen_guard`, so it stays). Other modules reach testmain's functions as `tm.<name>`. Specialised vision lives in `*_vision.py`, `readtext.py` (OCR), `event_context.py`/
  `event_data.py` (which event is loading), `screen_guard.py`, `walk_to_bench.py`, `score_boost.py`.
- **Desktop layer**: `x11.py` is libX11/libXtst through ctypes (no Python X package). `desktop.py` wraps it in
  what the bot needs: find/activate/move-resize the game window, decorations, screen and work area, capture
  (`grab`), OpenCV template matching (`locate_all`), keys by PC set-1 scan code (X keycode = evdev + 8, extended
  keys via `EXTENDED_EVDEV`), buttons, relative moves, wheel, and a desktop notice. Coordinates are relative to the
  **game window's** top-left, not the screen. All screenshot regions, OCR boxes and icon templates assume a 1280x800
  borderless game; `resolution.py` resizes the live window between this Bot Resolution and the player's own
  resolution rather than scaling coordinates.
- **Input / capture**: bot code presses keys through `press.InputSimulator` (named keys, `SCAN_CODES`, arrows) and
  `testmain.inputs`; everything goes out through `game_io.key/button/move/wheel`, and every screenshot through
  `game_io.screenshot`. These wait while paused (F7; releases never wait), so new input or capture code must use
  them, never `desktop`/`x11` directly. The cursor can only be moved relatively; there is no absolute "cursor to
  window point". `tests/test_input.py` checks the key/mouse mapping against a fake `x11`.
- **Files**: `src/paths.py` is the only place paths are decided. `paths.assets(...)` = shipped, read-only files in
  `src/` (`icons/`, `brand/`, seed data in `src/data/`); `testmain.resource_path` maps icon paths onto it.
  `paths.state(...)` = everything written at runtime (`config.json`, `fo76bot.log`, learned JSON, friend pictures,
  `picture_cache/`, `debug/`), in `~/.local/share/John76/` or `$JOHN76_HOME`. Never write into the repo or rely on
  the working directory. `paths.migrate()` (run by `ui.py` at start, once per state folder, marked by `.migrated`)
  copies older versions' files in and seeds from `src/data/`. Files the panel and the bot hand each other while running (pause flag,
  resume settings) go in `paths.runtime(...)`: `$XDG_RUNTIME_DIR/john76` or `<state>/run`, checked to be a real
  0700 folder owned by the user, written with `paths.write_private` (0600, atomic, no symlink following). Never
  use the shared `/tmp`.
- **Version**: `src/version.py` (`VERSION`, shown in the title bar), also in `START HERE.txt`. History in `CHANGELOG.md`.
