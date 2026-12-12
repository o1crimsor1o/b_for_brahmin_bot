# Changelog

All notable changes to B for Brahmin Bot (formerly John76, Linux fork). Newest first.

## Unreleased

### Changed
- The Arch recipe clones over HTTPS, so building from GitHub no longer needs an SSH key.

## 2.7 - 2026-12-12

### Added
- `make deb`, `make rpm` and `make aur` build Debian, Fedora and Arch packages, and `make install` installs the bot
  system-wide. The installed `b-for-brahmin-bot` command keeps the bot's Python packages in
  `~/.local/share/brahmin/runtime`, since the installed files are read-only. The bot is now under the MIT license.
- Added a short Linux manual and clearer help for getting started or stopping the Bot.

### Changed
- The app-menu icon uses the shared Brahmin family badge, like the Control Panel window, with a robot in the corner so
  it stands out from the other Brahmin apps. The README banner matches.
- UniMap and Custom.ini messages on the Configuration tab use the panel's own message boxes.
- All code, tests and tools are documented, and the field guide and manual cover what they left out.

### Fixed
- Pausing (F7) stops the self-destruct warning: a paused Bot never closes or restarts the game.
- First-run setup no longer fails on a fresh install (it checked for a package the Bot stopped using).
- UniMap setup copies only UniMap's own archives, so a repacked download can never replace the game's archives.
- UniMap setup checks archive files and protects existing game files from links.
- The mouse wheel scrolls the Control Panel again: the window when it is small, the Friends list and the colour sliders
  ignored it, and so did the earlier sessions when the pointer was on their text.
- Saving pictures for a friend who wasn't on the Friends list no longer breaks the list.
- A maximised Control Panel opens maximised next time.
- Start Scrap Bot sets the Custom.ini and UniMap of the second game install when that one is in use. It always used the
  first install's.
- If the bot can't be paused, the Control Panel says so. It used to say the bot had resumed.
- A damaged Event Priority or learned loading cards file is kept as `<name>.corrupt-<time>` instead of being saved over,
  and the Event Priority is saved in one piece.
- The Emotes box says "no emote" where nothing is chosen. It still named the old fixed key presses, which the bot no
  longer uses.
- Failed saves of the Session Stats and the Event Priority are logged.

## 2.6 - 2026-12-01

### Changed
- **Clearer boxes.** Panel, field, list and dropdown outlines use a new outline colour that stands out at least 3:1
  from every surface it sits on (the old hairline was about 1.7:1, so fields nearly vanished). Thin rules inside a
  panel are unchanged. Every one-colour display gets a matching outline. This look is now shared by every
  B for Brahmin app: the mod manager, the mod downloader and B for Item Search.
- `tools/check.py` (and so the pre-commit hook) checks that the other B for Brahmin apps checked out next to
  this one still use the palette in `src/theme.py`.
- The app now uses the name **B for Brahmin Bot** across the desktop launcher, Control Panel, and documentation.
- `fo76bot.log` is about half the size and easy to read: the raw OCR word dumps (screen words, post-join words,
  the World Activity panel's full text) go to the terminal only, a starting game logs one line per wait instead of a
  warning, an error and a Todd Howard quote every few seconds, and each map read is scanned and logged once (it was
  three times: the event check, the operations check and the map step each scanned the same words).
- The README is a short front page with a picture of the Control Panel; the details moved to the field guide
  (`docs/guide.md`).
- The terminal shows a two-headed brahmin when a bot starts, instead of the old vault door.
- **A new look: Brahmin.** The Control Panel's default colours are now warm aubergine panels, bone text and a
  brahmin-pink selection bar under a deep berry band; S.C.O.R.E. shows in teal and errors in an orange red, so
  neither is mistaken for the pink. Every text colour meets WCAG contrast (body text 7:1). Brahmin replaces the
  Vault-Tec blue and gold; if you had Vault-Tec picked you get Brahmin, and the one-colour displays are unchanged.
- New tab pictures under Session Stats (a brahmin under an event flag, two brahmin face to face, a pack brahmin with
  a bag of scrap, the badge in a gear), a full-colour app icon for the app menu and window, and a banner at the top
  of the README. All original art; the Vault Boy pictures are gone.

### Added
- **Prep / Restore the game's Custom.ini (Configuration tab > Ready to run).** *Prep game* writes
  `Fallout76Custom.ini` (`Project76Custom.ini` on Game Pass) as exactly `[Archive]` / `bInvalidateOlderFiles=1` /
  `sResourceArchive2List=UniMap.ba2,UniMapSampleMap4K.ba2`; *Restore my Custom.ini* puts back exactly the file you
  had. Start event bot and Start Scrap Bot do a Prep by themselves (a start you cancel leaves the file alone). Your
  file is kept before it is replaced (`.brahminbak`, a later different one `.brahminbak-<time>`; backups are never
  deleted). Restore only puts back the backup Prep noted, checked by its SHA-256, and only over the bot's own file:
  an edited Custom.ini, a changed or missing backup, or a symlink is refused with nothing changed.
- **Health check in the Control Panel** (Configuration tab > Ready to run > *Check health*): the same checks as
  `./brahmin.sh --doctor`, now including whether the game's Custom.ini is prepped.
- **Join on a private server (Friends tab, the key next to the heart).** On by default for every friend: a starred
  friend on a private server is joined like an online one, and a hearted friend there can be picked by the friend
  world hop. Click it off for a friend and the bot never joins them on a private server: it runs events as normal
  and looks at them again every 5 minutes (instead of on every map opening), joining once they are Online in
  another world.
- **F8 saves the screen for a test**: the game window and what the bot reads on it go to `captures/` in the state
  folder. When the bot misreads a screen, press F8 while it is up; `tools/add_capture.py` turns it into a test.
- The bot stops by itself (with a desktop notice) after 20 errors in a row instead of retrying forever, and logs a
  repeated error in one line rather than a full traceback every 5 seconds.

### Fixed
- **The Friends tab is found again (and with it your ★ friends).** The game's social menu changed: the selected tab's
  box now carries counts ("FRIENDS (24/181)", "RECENT (0)"), the other tabs are bare icons, and the TEAM box's
  frame is drawn half a pixel off. The bot read Friends as unknown and Team as Recent, so it pressed through the
  tabs, gave up after 10 presses and never checked your starred friends. It also took the social menu for closed
  whenever Friends was selected. The tab box and its name are read reliably now, and all four tabs are tests,
  made from captures with only the tab bar kept (`tests/frames/social_tab_*.png`).
- **Stuck instead of opening the map.** The quest tracker's "(Seasonal) The Slasher ... lurking near Head Hunts" and
  "Bounty Hunting: Grunt Hunt" read as a Head Hunt shown on the map's list, so the bot waited for a map that wasn't
  open, for good, and never pressed M. A Head Hunt now needs "Head Hunt" itself on screen (bounties and quests
  that mention Head Hunts don't count), and map-list text with no map is only waited on for 3 looks before the
  bot carries on. The screen it got stuck on is a test now (`tests/frames/`).
- Setting the Bot Resolution and putting your own back no longer damage `Fallout76Prefs.ini`. Before, every key in
  the file could be lowercased, comments were dropped and Windows line endings changed, and a file with a BOM or a
  repeated key stopped the bot right after it had closed the game. Now only the `[Display]` values change, the first
  edit keeps a copy (`Fallout76Prefs.ini.brahminbak`) and every write is atomic (`Fallout76Custom.ini` too).
- Reading your resolution from a `Fallout76Prefs.ini` that starts with a BOM or repeats a key no longer fails.
- Every one-colour display (the presets and your own colour) is readable: text on the header and band, and dark
  text on the selection bar, were below contrast in Red and most dark custom colours. Red's bar is a little lighter.
- The self-destruct warning's small "SECONDS" was dark red on dark (unreadable); it now reads, and the warning uses
  the Brahmin colours.
- With no emblem picture, the header and window icon draw a brahmin head instead of Vault-Tec's gear and bolt.
- The Scrap Bot's status is written atomically, so the Control Panel no longer reads half a file and shows nothing.
  So are the learned loading cards.
- Failures that were silently ignored are logged (once every 5 minutes each, so a repeating one doesn't fill the
  log): focusing the game window, a picture that can't be matched on screen, a damaged friend icon, the Control
  Panel's live updates and hotkeys. Putting your resolution back when the panel closes now logs to `panel.log`.

### Changed (code)
- `scrap_menu.py` split out of `scrapbot.py` (the scrap menu without run state); `config_pane.py` out of `ui.py`
  (the Configuration tab). Palette keys are named by role (`accent`, `text`, `score`, `band`, ...).
- `testmain.step()` is an ordered table of rules (`STEP_RULES`); an error report names the rule it happened in.
  `ScrapBot.scrap_tab` is one method per part of a step. Both were checked against the old code on seeded fakes
  (identical calls, logs and state).
- `panel_widgets.CommandBar` and `TabPicture` out of `ui.setup_main_app_window`.
- One place sets the Tesseract path (`readtext.tesseract_path_init`) instead of 21.
- `tests/replay.py` runs the screen readers on frames (synthetic, and real captures in `tests/frames/`);
  `tools/panel_preview.py` renders the Control Panel to PNGs.

## 2.5 - 2026-11-27

### Changed
- **Renamed to B for Brahmin.** Start it with `./brahmin.sh` (was `./John76.sh`); the app-menu entry is replaced on
  the first run. Settings move from `~/.local/share/John76/` to `~/.local/share/brahmin/` by themselves (renamed
  once). `BRAHMIN_HOME` / `BRAHMIN_TESSERACT` replace `JOHN76_HOME` / `JOHN76_TESSERACT` (the old names still work).
- New emblem and logo: an original two-headed brahmin (drawn by `tools/brahmin_art.py`), replacing a shop's decal
  photo and the Vault-Tec logo.

### Added
- `./brahmin.sh --doctor`: one line per thing the bot needs (packages, X display, XTest, hotkeys, Tesseract, the
  game install, the Steam launch option, UniMap, the game window and capture, the state folder), OK / WARN / FAIL.
  Changes nothing, so it is safe with the game open.

### Changed (code)
- The event bot's state (61 module globals) lives on one object, `bot_state.S`, instead of `global` statements.
- `ui.py` split: `settings.py`, `panel_widgets.py`, `window_place.py`.

### Fixed
- A typo in a hand-edited Do Not Scrap list no longer replaces the list with an empty one: the file is kept as
  `do_not_scrap.json.corrupt-<time>`. Its files are written atomically.

### Removed
- Settings of features that are gone (Background Mode, the scoreboard, auto-update, shipped friends) are removed from
  `config.json` once.

## 2.4 - 2026-11-27

### Changed
- +LuxDafuqs no longer ships as a starred and hearted friend (lists you already saved are unchanged).
- The pause flag and the settings handed over on Resume live in a private per-user folder
  (`$XDG_RUNTIME_DIR/john76`), not the shared `/tmp`, where another user could pause the bot or plant settings.

### Fixed
- A damaged `config.json` no longer wipes every setting on the next save: it is kept as
  `config.json.corrupt-<time>` and John starts from defaults. The same goes for the session stats and archive.
- The UniMap installer no longer overwrites a `Fallout76Custom.ini` it can't read.
- Errors that were silently ignored in the Control Panel, Session Stats and the UniMap installer are logged; the
  Control Panel now writes `panel.log` in the state folder.

### Removed
- Dead code (about 420 lines) and four unused pictures.

### Changed (code)
- `testmain.py` (6,300 lines) is split: the stateless parts now live in `game.py`, `screen_text.py`, `map_screen.py`,
  `social_menu.py`, `friend_rows.py` and `emotes.py` (moved verbatim; no behaviour change).

### Added
- `tools/check.py` (all checks), `tools/release.py` (cut and tag releases) and a pre-commit hook.
- Unit tests for the OCR-word classifiers (94 tests in all).

## 2.3 - 2026-11-27

### Changed
- Everything John writes now lives in `~/.local/share/John76/` (or `$JOHN76_HOME`): config, log, stats, learned
  loading cards and emote wheel, Do Not Scrap lists, friend pictures, picture cache, debug shots. On first start
  the files older versions left in the John76 folder are copied there (never moved or overwritten). The John76
  folder itself is code and shipped pictures only, so `git pull` and running the bot never conflict.
- The game is driven through a direct X11 layer (`desktop.py`) instead of stand-ins for the Windows APIs. Same keys,
  clicks and window handling (checked event for event against the old path).
- Python packages are pinned to exact versions, checked on Python 3.12 and 3.14.

### Fixed
- The UniMap auto-install crashed with a NameError when it logged, which could abort the install at Start.
- A UniMap download in `.7z` or `.rar` was never found or extracted when GNU tar came before bsdtar on PATH.
- Start Event Bot raised TypeError after the 2.2 merge restored an old `main()` signature on `main`.

### Removed
- The duplicated `icons/` folder and the learned JSON files that were tracked at the repo root and in `src/`
  (their contents are merged into the seeds in `src/data/`).
- `cryptography` (only used by the removed update signing).

### Added
- 58 unit tests (`python -m unittest discover -s tests -t .`), and pyflakes is clean.

## 2.2 - 2026-11-27

### Removed
- The remaining Windows code paths: registry / drive-letter / OneDrive / Program Files lookups, `taskkill`, the
  dark title bar, repaint batching, DPI awareness, the console title, Windows focus stealing, PyInstaller paths and
  the `C:\` default paths. The game is always started through Steam (app 1151340).
- The bot's unused `fallout_path` argument (the Fallout76.exe field is still used to find the game's Data folder
  for UniMap).

### Changed
- Every screenshot, including the old OCR helper's, now goes through `game_io` (waits while paused).
- Configuration hints for the Tesseract and Fallout76Prefs.ini fields show Linux paths.

## 2.1 - 2026-11-27

### Removed
- Background Mode (Windows-only; it was already switched off on Linux) and its Configuration section and hints.
- Windows drag-and-drop for friend pictures: click a box to choose a file.
- Windows-only modules: `gamewin`, `background_pane`, `filedrop`, `console_window`, the PyInstaller build
  (`compile.py`) and the unused duplicate `input.py`.

### Changed
- Every screenshot and key / mouse event now goes through the small `game_io` module (same behaviour, pause-aware).
- README describes the Linux install only.

## 2.0 - 2026-11-27

Linux-only fork. Nothing leaves this PC about you or your John.

### Removed
- Auto-update: the Overseer push, update channel/hub (ntfy.sh, cloudflared tunnel), start-up update check,
  "Your John has been updated" popup and edition (Overseer / Vault Dweller) system.
- High S.C.O.R.E.S board: the shared scoreboard, its cards on ntfy.sh, and the Friends-list sync from it.
- Reading your own in-game name off the team panel for the scoreboard.

### Changed
- Session Stats now fills the right column on its own (no divider).

## Upstream history

Entries below are from the original John76 before the fork; several describe features removed in 2.0.

### 1.26
- UniMap (the mod "Walk to a scrap bench" needs) is checked for and installed automatically: a Configuration row shows whether it's there, with an Install button and a link to the Nexus page when it isn't. The Scrap Bot also checks for it right before it starts.

### 1.25
- High S.C.O.R.E.S: every John is always listed. The Overseer's roster no longer cuts off with "... and N more" and the board never hides a John to make room.
- The tab picture now sits under the page on the left (under the Scrap Bot box, etc.), and Session Stats / High S.C.O.R.E.S fill the right side down to the bottom of the window.

### 1.24
- Whenever the bot hits an error, or goes round the same step more than 4 times, it prints: "It just works." - Todd Howard.

### 1.23
- Scrap Bot: fixed an endless loop. After the table had locked once, the bot moved the arrow down and up over and over and never pressed Space. It now does that once before each scrap and then scraps.
- Scrap Bot: a locked item right after a scrap no longer makes it reopen the whole workbench. It waits for the list to finish redrawing after each scrap, and if Space brings no box it checks whether the item is locked (and just skips it) before it ever treats the table as stuck.
- Scrap Bot: it knows that switching tab (Z then C, or C then Z) puts the selection on the top row, so it no longer scrolls or arrows up to get there.
- Scrap Bot box: Up / Down buttons set the order the tabs are scrapped in (Weapons first, Apparel first, ...). The Auto Scrap Bot uses the same order.
- High S.C.O.R.E.S board: near real time. Changes show up on every John within a few seconds (it used to take one to five minutes) while the Overseer's hub is online.

### 1.22
- Updates have no size or message limit any more: the Overseer's push is no longer refused as 'too big'. (Fixed the bug behind it: the push baseline was read as empty, so every file counted as changed.)
- A John of ANY version updates in one go: the hub serves every file by its hash and each John downloads just the ones that differ from its own, checking every one against the Overseer's signature.
- Update downloads are never throttled by the hub.
- Operations Priority: only one operation can be locked in at a time (locking another moves the lock).

### 1.21
- Updates now reach every John even when the Overseer's PC is off: if the Overseer's hub can't be reached, John reads updates from the public channel too.
- Johns that have an update re-post it (checked and signed by the Overseer) when the channel has none, so the others can still find it. Nobody opens a port or accepts a connection; every John only makes outgoing requests and checks the Overseer's signature and every file hash before using anything.
- The hub address must now be https and signed by the Overseer.

### 1.20
- New: an Ignore tick-box on every row of the Event Priority list. Tick as many types as you like and the bot never joins them. Reset clears the ticks.

### 1.19
- No more message limits: updates and the High Scores board now run through a hub inside the Overseer's John (with a free public tunnel), so the Overseer can push any time, as often as needed. ntfy.sh only carries one tiny pointer to the hub's address. If the hub is unreachable the board falls back to the old way.
- New: Operations Priority (under Event Priority): drag Events / Follow Rabbit / Join-Create Teams / Housekeeping / Scrapping into the order the bot works in. It drops to the highest one that has work.
- New: Lock in on any operation completes it without distraction (up to 20 minutes), then back to the list.
- Events first: after joining a world the bot looks for an event before checking friends, making a team or anything else; those run only while it is inside an event or when none is up.

### 1.18
- Start-up check: John quietly looks for an update it missed and installs it before the Control Terminal opens (with a PLEASE STAND BY window if it has to restart).
- The Overseer's roster shows each John's OS, and pushes go out as the right update for Windows or Linux.
- In-game name: a John with no name set reads it off the team panel after creating a team; a name typed in the High Scores box always wins and is passed on to the scoreboard and everyone's Friends list. The Overseer's Friends list helps correct misread names.
- Scrap Bot: when it moves between a starred (legendary) and a plain item it nudges the arrow down and up first, which avoids Bethesda's locked-workbench glitch.
- New event type: Infestation (the 'Found By ...' rows in World Activity) is in the Event Priority list, starting last: drag it up to prefer it. It also has its own row in Session Stats.
- Friends list: drag a row to reorder it (same as the Event Priority list); the buttons work as before.
- Session Stats and High Scores no longer hide each other's text: the divider can't be dragged past what each box needs, it moves without flicker, and a short window squeezes the less important lines first.
- Fixed: the Overseer's High Scores card stopped posting once ntfy.sh's free 250-messages-a-day limit was used up. John76 now keeps count, slows its cards down as the day's budget is used, and says so when the limit is reached.

### 1.17.1
- Updates send faster: about 50 short messages instead of 75, so they go out in seconds without waiting on the channel's rate limit.

### 1.17
- Updates from the Overseer now travel as small messages, the same way the High Scores board works, instead of a big file download. They reach every John over the internet.
- If a John is too far behind for a push, it says so (and the Overseer's roster shows it) instead of doing nothing.

### 1.16
- Updates pushed by the Overseer now reach every John: the update file is re-sent while the Overseer's John is open, and a John that missed one picks up the newest full version in one step.
- A John that was several versions behind updates straight to the current version.
- This window: after an update you see what changed. If you are away it comes back when you next use the keyboard or mouse, until you press OK.
- Friends tab: the stars and hearts keep their colour while the bot runs.
- The Control Panel shows what the update check is doing (and update.log says why if it can't update).

### 1.15.1
- Fixed: the bot no longer gets stuck on the Challenges screen (it read the event names on it as a running event). It now recognises that screen and goes back with Tab.
