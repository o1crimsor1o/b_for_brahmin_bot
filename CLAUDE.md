# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

B for Brahmin Bot: a Python/Tkinter bot that farms Fallout 76 public events (plus a Scrap Bot, S.C.O.R.E. booster, friend
following, team greetings with emotes) by reading the screen (OpenCV template matching + Tesseract OCR) and sending
keys/mouse. It is a **Linux-only (Steam/Proton) fork of John76** (itself a fork of Fo76Bot, written for Windows) and
drives the game through X11 directly (`src/desktop.py` on `src/x11.py`). The fork is deliberately offline/anonymous:
no auto-update, no shared scoreboard, nothing that identifies the player to other installs. Don't reintroduce
phone-home features or Windows code paths. `JOHN76_*` environment names and the old `~/.local/share/John76` folder are
still honoured for upgrades; don't remove that.

## Running

```bash
./brahmin.sh                  # first run: system deps (asks first) or conda-forge fallback, venv in runtime/, app-menu entry; then the Control Panel
./brahmin.sh --setup          # redo setup
./brahmin.sh --steam-options  # set/check PROTON_ENABLE_WAYLAND=0 on the game's Steam launch options (launcher/linux_steam_options.py)
./brahmin.sh --doctor         # health check (src/doctor.py): OK / WARN / FAIL per dependency, changes nothing
runtime/venv/bin/python src/ui.py   # Control Panel directly, once runtime/ exists (conda fallback: runtime/env/bin/python)
```

Dependencies: `requirements-linux.txt` (exact pins, re-installed whenever its hash changes) plus system Tk,
Tesseract, libX11, libXtst. `BRAHMIN_TESSERACT` / `TESSDATA_PREFIX` override the Tesseract location. The game must be
an X11/XWayland window. The game never runs here, so nothing can be checked against it: say so when a change needs
a real run. The Control Panel can be rendered: `tools/panel_preview.py OUT_DIR [preset]` writes one PNG per tab
(throwaway state folder, no autodetect, UniMap install or hotkeys); look at it after any UI change.

```bash
tools/check.py                                                           # everything: compile, pyflakes, documentation, family palette, tests
tools/family_palette.py                                                  # do the sibling apps still match theme.py's palette?
runtime/venv/bin/python -m unittest discover -s tests -t .              # all unit tests (stdlib unittest)
runtime/venv/bin/python -m unittest tests.test_event_data                # one module
runtime/venv/bin/python -m unittest tests.test_paths.Migrate.test_runs_once_per_state_folder   # one test
uvx pyflakes src/*.py tests/*.py tools/*.py                              # lint (keep it clean)
```

Tests cover the logic that doesn't need the game: paths, migration and the John76 -> brahmin rename, the private
runtime folder, autodetect, event classification and priority, loading-card learning, the OCR-word classifiers
(`screen_text`), Current Action summaries, Do Not Scrap matching, game ini edits (`game_ini`), the Scrap Bot status
file, session stats, friend pictures, damaged-file handling, the key/mouse mapping (against a fake `x11`), the doctor,
the release tool, the documentation check, `bot_state`, `log_once`, the step failure budget, the Scrap Bot's name matching and the palette's
contrast (`tests/test_theme.py`), and the panel logic that needs no display (`tests/test_panel.py`). Screen reading runs on frames through `tests/replay.py` (`ReplayCase` on `frame_replay.showing`: a
frame stands in for the game window): synthetic frames built from the icon templates, and real captures listed in
`tests/frames/expected.json` (see `tests/frames/README.txt`; F8 in the panel plus `tools/add_capture.py` add one
whenever the bot misreads a screen).
`tests/__init__.py` puts `src/` on `sys.path` and points `BRAHMIN_HOME` at a temp dir; use
`tests.helpers.TempStateCase` for anything that touches state. Screen reading and input can only be checked against
the running game, or on a capture in `tests/frames/`.

## Documentation

Everything is documented, and stays that way: a reader should understand any module, class or function from its docs
alone. In the same edit as the code:

- Every module, class, function and method has a docstring, private, nested and test ones included. The first line is
  one plain sentence, present tense, third person ("Returns ...", "True when ..."). Add parameters, return value,
  exceptions, units, side effects and the thread it runs on only where the names don't already say it.
- Every module or class constant, and every starting value on `S`, has a comment beside or above it (one comment may
  cover a group).
- Inline comments say why, never what. No commented-out code, no history ("used to ..."): that is `CHANGELOG.md`'s job.
- `tools/doc_coverage.py` (part of `tools/check.py`, so of the pre-commit hook) fails on a missing docstring or
  constant comment. It can't tell whether the words are right: that is the reviewer's job.
- A test's docstring states the behaviour or regression it guards. A `_rule_*` docstring also says why the rule sits
  where it does in `STEP_RULES`.
- A change the player can see also updates `CHANGELOG.md`, the Hints text and `docs/guide.md`; a new option in
  `brahmin.sh` also goes in its header and `docs/b-for-brahmin-bot.1`.

## Release workflow

Work on `development`; `main` only receives PRs from it. Note every user-visible change under `## Unreleased` at
the top of `CHANGELOG.md` as you go. Then:

1. `tools/release.py X.Y` on a clean `development`: runs `tools/check.py`, turns `## Unreleased` into
   `## X.Y - <date>`, bumps `src/version.py` and the `START HERE.txt` title, commits `Release X.Y`. It doesn't touch
   the package recipes: add the version to `debian/changelog` and `packaging/rpm/b-for-brahmin-bot.spec` and commit
   that first (`make deb` / `make rpm` refuse a mismatch).
2. Push, open the PR `development` → `main`, merge with **Create a merge commit** (squash cuts `main` off from
   `development`'s history and every later back-merge conflicts).
3. `tools/release.py --tag`: tags `origin/main` as `vX.Y` and pushes the tag. Then `git merge --ff-only origin/main`
   on `development`.

The pre-commit hook runs `tools/check.py`; install it once per clone with `git config core.hooksPath tools/hooks`.

## Architecture

- **Entry point / process model**: `src/ui.py` is the Control Panel (Tk). START launches the bot in a separate
  `multiprocessing` process (spawn) running `testmain.main` (event bot), `scrapbot.scrap_main` (Scrap Bot) or
  `testmain.emote_scan_main`. Hotkeys via pynput: F4 swap event/scrap bot, F5 stop, F6 resolution, F7 pause
  (`pause_control.py`), F8 save the screen for a test (`capture.py`). `ui.setup_main_app_window` builds the window in
  one function whose closures share state; the stateless parts are in `settings.py` (config.json), `panel_widgets.py`
  (header, `CommandBar`, `TabPicture`, hints, ...) and `window_place.py`, the boxes in
  `*_pane.py` (the Configuration tab is `config_pane.ConfigurationPane`, fed its Tk variables as `ConfigVars`), the
  look in `theme.py` (bind the mouse wheel with `T.bind_wheel`: X11 sends buttons 4 / 5, not `<MouseWheel>`). Palette keys are roles, not colours (`accent`, `text`, `text_dim`, `score`, `band`, ...): use
  `T.P[...]` (or `T.ALARM` for the self-destruct warning), never a hex literal in a pane.
- **Bot core**: `src/testmain.py` (~4.8k lines) is a loop-driven state machine: each `step()` asks the rules in
  `STEP_RULES`, in order, whether they know the screen (map open, loading, in event, workbench, dialogs, caps prompt,
  …); the first that does presses keys, the others return `PASS`. The order is the logic: add a rule where it belongs
  and pin any order it depends on in `tests/test_step_rules.py`. `S.step_rule` is the rule being asked. Everything the bot remembers between
  steps lives on one object, `bot_state.S` (`S.team_check_pending`, `S.events_finished`, …): testmain sets each
  starting value at import, other modules read and write `bot_state.S.<name>`. Never add a rebound module global
  (`global x`) again: put it on `S`. Change testmain surgically. Stateless parts live beside it: `game.py` (game
  process/window, shared frame, icon search, `inputs`, logger), `screen_text.py` (pure OCR-word classifiers),
  `map_screen.py` (map, event list, Pay Caps, too-close guard), `social_menu.py` (social tabs, team HUD, Public
  Teams, main menu), `friend_rows.py` (Friends list rows and name matching), `emotes.py` (emote wheel plumbing).
  These never import `testmain`. A function can move out of `testmain` when everything it uses is importable (state
  through `S`) and it doesn't depend on its module (`settle_to_world` passes `sys.modules[__name__]` to
  `screen_guard`, so it stays). Other modules reach testmain's functions as `tm.<name>`. Specialised vision lives in
  `*_vision.py`, `readtext.py` (OCR), `event_context.py`/`event_data.py` (which event is loading),
  `screen_guard.py`, `walk_to_bench.py`, `score_boost.py`. The Scrap Bot is `scrapbot.ScrapBot` (what a run
  remembers, the loop) on `scrap_menu.py` (the scrap menu read and driven without run state: hint bar, selected row,
  the SCRAP THIS ITEM? box). OCR's tesseract path is set once per process with `readtext.tesseract_path_init`.
  A failure that can repeat every loop is logged through `log_once.note` (once per key per 5 min), never swallowed;
  `testmain.StepFailures` stops the bot after 20 unhandled `step()` errors in a row.
- **Desktop layer**: `x11.py` is libX11/libXtst through ctypes (no Python X package). `desktop.py` wraps it in
  what the bot needs: find/activate/move-resize the game window, decorations, screen and work area, capture
  (`grab`), OpenCV template matching (`locate_all`), keys by PC set-1 scan code (X keycode = evdev + 8, extended
  keys via `EXTENDED_EVDEV`), buttons, relative moves, wheel, and a desktop notice. Coordinates are relative to the
  **game window's** top-left, not the screen. All screenshot regions, OCR boxes and icon templates assume a 1280x800
  borderless game; `resolution.py` resizes the live window between this Bot Resolution and the player's own
  resolution rather than scaling coordinates.
- **Input / capture**: bot code presses keys through `press.InputSimulator` (named keys, `SCAN_CODES`, arrows) and
  `game.inputs`; everything goes out through `game_io.key/button/move/wheel`, and every screenshot through
  `game_io.screenshot`. These wait while paused (F7; releases never wait), so new input or capture code must use
  them, never `desktop`/`x11` directly. The cursor can only be moved relatively; there is no absolute "cursor to
  window point".
- **Files**: `src/paths.py` is the only place paths are decided. `paths.assets(...)` = shipped, read-only files in
  `src/` (`icons/`, `brand/`, seed data in `src/data/`); `game.resource_path` maps icon paths onto it.
  `paths.state(...)` = everything written at runtime (`config.json`, `fo76bot.log`, `panel.log`, learned JSON, friend
  pictures, `picture_cache/`, `debug/`), in `~/.local/share/brahmin/` or `$BRAHMIN_HOME` (the old
  `~/.local/share/John76/` is renamed once). Never write into the repo or rely on the working directory.
  `paths.migrate()` (run by `ui.py` at start, once per state folder, marked by `.migrated`) copies older versions'
  in-repo files in and seeds from `src/data/`. JSON the player or the panel writes goes through
  `paths.write_atomic`, and a file that won't parse is moved aside with `paths.quarantine`, never saved over. Files
  the panel and the bot hand each other while running (pause flag, resume settings) go in `paths.runtime(...)`:
  `$XDG_RUNTIME_DIR/brahmin` or `<state>/run`, checked to be a real 0700 folder owned by the user, written with
  `paths.write_private` (0600, atomic, no symlink following). Never use the shared `/tmp`.
- **Game inis**: `game_ini.py` is the only writer of `Fallout76Prefs.ini` / `Fallout76Custom.ini`: it changes just the
  keys asked for and keeps case, comments, BOM, line endings and duplicates, backs the file up once and writes
  atomically. Never use `configparser` on a game ini.
- **Branding**: the emblem and logo marks (recoloured by `theme.py`) and the four `tab_*.png` pictures in `src/brand/`
  are original art drawn by `tools/brahmin_art.py` in the Brahmin colours (pink, berry, teal, horn). Redraw with it
  rather than editing the PNGs. `brahmin-gui-badge.png`, `icon.png` (the app-menu icon) and `docs/banner.png` are
  copies written by `tools/build_assets.py` in the sibling `b_for_brahmin_branding` repository; change them there. Don't add Bethesda or other third-party artwork.
- **Version**: `src/version.py` (`VERSION`, shown in the title bar), also in `START HERE.txt`. History in `CHANGELOG.md`.
