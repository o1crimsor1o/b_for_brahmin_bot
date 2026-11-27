# John76

A Python-based event automation bot for Fallout 76 (a fork of Fo76Bot).

## Features

-   **Automated Event Farming**: Detects and joins public events. It serverhops in a loop looking for the public event icon on the map, then fast travels there and waits until the event is over, this provides a modest but decent amount of loot even though you just afked.  
-   **Game Management**: Can close and relaunch the game on a crash.
-   **Stuck-screen guards**: leaves any workbench menu it finds itself in; on "You are too close to fast travel" it
    remembers that event for a while (it is already there) instead of trying to join it again and again.
-   **Scrap Bot**: Scraps your armor and weapons at a workbench, skipping locked items and a Do Not Scrap list, then starts the event bot.
-   **Auto Scrap Bot**: while the starred friend is private / offline, the event bot scraps at the Whitespring Mall and
    goes back to events (joining him) as soon as he is online again.
-   **S.C.O.R.E. booster**: uses a booster when the running one has 1 minute left.
-   **Current Action**: the Control Panel shows what the bot is doing right now.
-   **Background Mode**: the bot plays in the game window while you keep using the PC (other windows on top of
    the game, the same monitor). See below.

## Disclaimer

This bot interacts with the game client and will violate the terms of service of Fallout 76. Use at your own risk. I am not responsible for any consequences that may arise from using this bot. 

## Developer Disclaimer

The bot has badly doc'd and unmanaged code. It was written as a personal project initially and I dont intend to address the issues.
It's a state machine, effectively just a spaghetti code mealy state machine. When testing and coding it I treated it as if it is stochastic in nature due to how annoying it is to debug its edge cases.
It does work. If you want new features, fork and make them yourself, I will merge if I approve. I will not be adding new features. 

## For players: one double-click (John76.exe)

Give players **dist/John76.zip** (made by `python launcher/make_release.py`). They extract it and double-click
**John76.exe**. That's all:

1.  A console opens in blue with yellow text (the bot's log for the whole session) and shows the vault door.
2.  **First run only**, `launcher/bootstrap.ps1` sets everything up by itself, with a line for each step:
    -   a private Python 3.12 in `runtime/python` (unpacked from python.org's official packages; nothing is
        installed on the rest of the PC, nothing is added to PATH),
    -   the packages in `requirements.txt` (plus `windows-capture` for Background Mode, if it installs),
    -   Tesseract OCR (the official Windows installer, silent; Windows asks once "allow changes?" -> Yes).
    Later runs skip all of that and open the Control Panel at once. Packages are installed again only when
    `requirements.txt` changes.
3.  The Control Panel opens and finds Fallout76.exe (Steam libraries, Game Pass, Bethesda.net), its
    Fallout76Prefs.ini (Documents, OneDrive too) and Tesseract by itself. The player presses **Start event bot**
    and the console shows **HAPPY EVENT RUNNING!**.

QuickEdit is switched off in that console (one stray click there would otherwise pause the log, and the bot with
it). If a step fails (no internet, say), the console says what to do and waits; running John76.exe again carries on
where it stopped. Details go to `runtime/setup.log`.

Windows SmartScreen will warn about John76.exe the first time ("Windows protected your PC": More info -> Run
anyway) because it isn't code-signed. START HERE.txt in the zip says so too.

**Updates: one double-click.** `python launcher/make_update.py` builds `dist/John76_Update_v<version>.exe`
(build the stub once with `launcher/build_update.sh`). A player downloads it anywhere and double-clicks it: it finds
their John76 folder by itself (the folder it is in or next to, Desktop / Downloads / Documents / OneDrive, the top of
every drive; several installs = it asks which; none = drag the folder into its window) and writes only the files
that changed, like unzipping over the folder. It carries every file of the release, so it brings any older version
up to date. Never touched: config.json, logs, the learned emote wheel, stats. Kept if the player has them: the Event
Priority order, the Do Not Scrap lists, the learned loading cards, the friend pictures. A John76.exe that is open is
renamed to John76.exe.old and replaced.

Rebuilding the exe (only after changing `launcher/John76.c`): `launcher/build_launcher.sh` (clang + lld, Linux or
Windows; the exe imports kernel32 only, no C runtime).

## Linux (Steam / Proton)

`python launcher/make_linux_release.py` builds `dist/John76_Linux_v<version>.tar.gz`. Players unpack it and run
**John76.sh** (in a terminal, or double-click > Run in Terminal). The first run sets up Python 3 with Tk, Tesseract
and the X11 test library (it shows the one `sudo` command it would run for apt / dnf / pacman / zypper and asks
first; no, or SteamOS / an immutable distro, = a private copy from conda-forge via micromamba inside `runtime/`),
installs `requirements-linux.txt` into `runtime/`, and adds a John76 app-menu entry. Start Event Bot launches the
game through Steam (app 1151340) when it isn't running.

How it works: `src/linux_compat.py` is imported first by the modules that use Windows calls and, on Linux only,
stands in for `win32gui` / `win32api` / `win32con`, `ctypes.windll` (every SendInput goes to XTest) and `pyautogui`
(screenshots + OpenCV template matching), all on top of `src/x11.py` (libX11 / libXtst through ctypes, no extra
package). Proton gives the game an X11 window, so the same code drives it on an X11 desktop and under XWayland on
Wayland. On Linux the bot's coordinates are the game window's own (its top-left = 0, 0) wherever the desktop put it,
so a top panel or a second monitor doesn't shift anything. Fallout76Prefs.ini is found in the Proton prefix
(`steamapps/compatdata/1151340/pfx/.../Documents/My Games/Fallout 76`). Background Mode is Windows only.
`tests/test_linux_x11.py` runs the backend against a stand-in game window on Xvfb.

## Requirements

-   Windows 10/11
-   Python 3.x
-   Tesseract OCR (Installed and added to PATH or configured in UI)
-   Fallout 76 (Steam or Game Pass)

## Installation

1.  Clone this repository.
2.  Install dependencies:
    ```bash
    pip install -r requirements.txt
    ```
3.  Ensure Tesseract OCR is installed.

## Usage

1.  Run the control panel:
    ```bash
    python src/ui.py
    ```
2.  **Configuration**:
    -   Select your `Fallout76.exe` path.
    -   Select your `tesseract.exe` path.
    -   Select your `Fallout76Prefs.ini` file.
3.  Click **Start Bot**.
4.  Press **F5** to stop the bot.
    Press **F4** to switch between the event bot and the Scrap Bot (the running one stops, the other starts;
    nothing running: the event bot starts). Alt+F4 is ignored.
5.  Press **F7** (or the **Pause bot** button) to pause the bot, and again to resume. Paused, the bot sends no key or
    mouse press and reads no screen, and a key it was holding (a walk leg) is let go at once; a timed hold picks up
    for the time it had left. It carries on from whatever is on screen when you resume.
    While paused the settings are unlocked (friends, Event Priority, Scrap Bot box, emotes, Background Mode,
    Player Resolution): change what you like, and Resume hands the new settings to the running bot (a Scrap Bot
    run picks up new tabs / sort / weight limit / Mods to skip / Lock In from the next row or tab).
6.  **Hints** (top right, or H) opens the field manual in a side panel docked to the Control Panel.

The Control Panel uses Fallout 76's own menu language: black panels, cream text, the yellow selection bar, and
`KEY) LABEL` hints. Its settings sit on tabs (Events, Friends, Scrap Bot, Configuration; Z / C switch them, like the
game), with the Current Action box and Session Stats always in view. Message boxes are drawn like the game's
(Up / Down, Enter, Tab to cancel). The look lives in `src/theme.py`; on Windows 10/11 it uses Bahnschrift and a
dark title bar.

The window opens big enough for its tallest tab (Configuration, with the second-install section open), kept inside
the monitor, and back where it was when you last closed or moved it (`window` in config.json). If that monitor is
gone it opens centred on the main one.

**Your own branding:** put pictures in `src/brand/` as `emblem.*` (header emblem + window icon), `logo.*` (maker's
mark in the header) and `tab_events.*`, `tab_friends.*`, `tab_scrap.*`, `tab_configuration.*` (under Session Stats,
one per open tab; an animated GIF plays). White, black or checkerboard backgrounds, frame lines and small watermarks are cut away automatically
(`src/brand/README.txt`). Cutting a long GIF out takes a few seconds, so it is done once, in the background, and
kept in `picture_cache/` (next to config.json); after that, starting up or changing the display colour is instant.
Replace a picture and it is cut again by itself; deleting `picture_cache/` is always safe.

**Display colour** (Configuration tab), like the Pip-Boy's: Vault-Tec (blue and gold), Pip-Boy Green, Amber, Blue, White,
Red, or your own from the R / G / B sliders. Every colour but Vault-Tec turns the whole panel into that one colour,
the brand pictures included (the emblem and logo are drawn as marks in it; the tab pictures become shades of it,
stretched over five tones so their parts stay distinct). Text colours are lifted until they read on the panel, so a
dark custom colour still gives readable text. The
choice is saved in config.json (`display_color`) and the panel redraws straight away.

### Follow from Main Menu

The Friends tab has a Pip-Boy **ON / OFF** switch on the top starred friend's row: **FOLLOW FROM MAIN MENU?**
ON: when the bot is on the main menu it presses Ctrl+Tab, goes to the Friends tab and, if that friend is Online,
selects him and joins his world (Enter, Enter) instead of PLAY / Adventure. If he is private, offline or the join
doesn't load, the social menu is closed and PLAY / Adventure runs as usual (he is looked for again from the main
menu a minute later). OFF (the default): PLAY / Adventure, as before. Saved with the friends in config.json.

Whenever the bot opens the social menu (Friends / Team / Public Teams, the Follow from Main Menu check, the respawn
pick, the Auto Scrap Bot's friend checks) it moves the mouse to the top-left corner of the game window as soon as the
menu is up, so the cursor can't hover over a friend's row and hide or select it.

**Friends' teams.** Off a team, or on one with no hearted / starred friend on it (checked at start-up before a team
is created, then every 5 min, `FRIEND_TEAM_SEEK_SECONDS`), the bot looks through the PUBLIC TEAMS page with the
arrow keys (a snake through the two columns, Down past the bottom row scrolls the list, to its end) and reads the
members panel beside each selected card. The page is always two columns and the selected card is read back after
every press, so Left is never pressed in the left column nor Right in the right one (past either edge the social
menu moves to the next TAB); if a press ever lands on another tab anyway, the opposite key brings it straight back.
The selected social menu tab itself is read off its yellow box label (FRIENDS, PUBLIC TEAMS ...), which no longer
mixes the tabs up over the map. A team with a friend on it and fewer than 4 people is joined with Enter
("Leave your current team?" is answered Yes). "Unable to join team / Team is full" (the count can be stale): OK, once
more, then the normal team process. Once on a friend's team: heart, then robot.

**Dots on the Friends list.** Every time the bot opens the Friends tab it looks for a dot in front of a name: by a
friend it is a team invite, by anyone else a friend request. The row's menu is opened and its *Accept ...* choice
taken (a team invite only while no hearted / starred friend is on our team; hearted / starred friends are greeted
after). The "<name> would like you to join a team." notice is acted on the same way.

### Friend icons

Each friend in the Friends box shows their latest in-game icon (the small square picture at the right end of their row
on the in-game Friends list) next to their name. The bot cuts it out of a screenshot of the row (selected or not) and
keeps it in `friend_icons/<name>.png`, next to fo76bot.log. When it sees that friend again it only replaces the saved
icon if the new one is clearly different. Friends are looked at while the bot scans the Friends list anyway, plus one
pass down the list every 30 minutes (10 minutes while a friend has no icon yet). None of it happens while the bot is
starting up (starred friend check, team), and the pass only runs when a map scan found no event to join, so joining an
event always comes first. The first row cut out for each friend per run is also kept in `debug/` (`friend_row_<name>.png`,
`friend_icon_<name>.png`) to check the crop. Set `FRIEND_ICONS_ENABLED = False` in testmain.py to switch it off.

### Start-up order: starred friend first, then the team

When the bot starts (in game or from the title screen) it checks the starred friend (+Homelander) on the Friends
list **before** creating a team:

-   **In our world:** the team is created straight away (if you are not already on one).
-   **Online in another world:** the bot joins him, waits for the load, and confirms he is in our world. Only then
    does it create the team.
-   **Private or offline:** no team yet. The bot runs as normal and looks again every 90 s
    (`STAR_RECHECK_SECONDS`), creating the team once he is confirmed here. From the title screen, offline still
    means the friend world join protocol (a hearted friend's world).
-   **Nobody starred:** the team is created at once.

### Reading the Friends list: the whole list, a page at a time

Whenever the bot checks who is online (a starred friend not found by picture or icon, the friend world join), it
reads the WHOLE Friends list instead of pressing Down and reading one row at a time: one look reads every row on
screen (15), the selection goes to the bottom row, Down is pressed a page's worth (one new friend scrolls in per
press) and the next page is read, until a page brings no new name (the list wrapped), a page isn't full, or the
selection jumps back to the top (the end of the list: Up once and the last page is read). Every friend read updates
their status on the Friends tab. Joining then goes straight to the friend's row (hearted friends first). A read is
reused while the social menu stays open.

### Finished events are noticed on every screen read

Every time the bot reads the screen, whatever it is doing (waiting after a join, a loading check, a menu), it looks
for an "Event Completed" banner (it wants an event word or a known event name next to "completed", and ignores the
map's lists and loading screen tips). One seen is handled at the start of the next loop: stats, the completed emote,
the map for the next event. Waits look at the screen at least every 5 s (`WAIT_SCAN_SECONDS`) instead of sleeping
half the wait blind.

### Session Stats: S.C.O.R.E. level and earlier sessions

Under this session's Total: the S.C.O.R.E. level, read off the map's Challenges panel ("RANK 188/100",
"S.C.O.R.E. 2631/3500", at most once a minute while the map is open), and how many levels this session has made
(parts of a level count: "+2.4 levels"). Under that, the earlier sessions (up to 20, newest first), one totals row
each with its date, length and levels made, fading the older they are. The **Show:** drop-down picks how many
(Off, 1, 3, 5, 10, 15, 20; saved in config.json). A session that did nothing isn't kept.

### Editions and "Push update to all Johns"

Two editions ship: **Overseer** (the one you keep) and **Vault Dweller** (the ones you hand to friends). The
edition is set by `src/edition.json`. Only the Overseer has the signing key (`src/overseer_key.pem`) and the
**PUSH UPDATE TO ALL JOHNS** button in the High S.C.O.R.E.S box, next to a roster showing the Overseer's version
and every connected John's version with an online / offline dot.

Pushing signs a package of the current code with the Overseer's Ed25519 key and posts it on an update channel.
Every Vault Dweller verifies that signature against the public key baked into both editions (`UPDATE_PUBLIC_KEY`),
checks the hash, refuses anything not newer, then pauses its bot, writes the new files (never its config, logs,
lists, stats, pictures or edition), restarts and carries on where it left off. The channel is public, so the
signature is what matters: a package applies only when it is signed by the Overseer's key, so no one who merely
knows the channel can push code. Keep the Overseer edition (and its key) private; if the key leaks, anyone could
push to every Vault Dweller. Build the two editions with `launcher/make_editions.py`.

### High Scores (every John76, any version, any PC)

The High Scores box (under Session Stats) shows every John76 player as **John <name>**: their S.C.O.R.E. level
(live), levels and events completed this session, events completed all time, and a dot when they are running now
(hover a name: when they were last seen, version, Windows / Linux). Type your Fallout 76 name in the box to join;
**Share** off = only you see your row. Each Control Panel posts a small card (name, level, event counts: nothing
else) at most once a minute when something changed, else every 5 minutes, and reads everyone's every 90 seconds,
through a topic on ntfy.sh (free, no account). ntfy.sh keeps messages about a day, so every Control Panel also keeps
the latest card of every John it has seen (`highscores_cache.json` in the per-user John76 folder). The server and
topic can be changed in config.json (`highscores_server`, `highscores_topic`). Anyone who knows the topic can read
the cards.

### Earlier sessions from other opens, folders and versions

Every finished session is also kept in a per-user John76 folder that every install and version shares
(Windows `%APPDATA%\John76\sessions_archive.json`, Linux `~/.local/share/John76/`). At each start the Control Panel
reads the `event_stats.json` of other John76 folders on the PC (Desktop, Downloads, Documents, OneDrive, a few levels
deep; any version, any folder name) into it, so Session Stats' earlier sessions include runs from older versions
unpacked elsewhere.

### Friend statuses on the Friends tab

Each friend on the Friends tab shows what the bot last saw of them, like Rabbit Status does for the starred friend:
**[On Team]**, **[In Server]**, **[Online]** (another world), **[Visiting Private]** or **[Offline]**, and how long
ago ("now", "3m", "2h"). It comes from what the bot reads anyway: the starred friend checks, walking the Friends list,
friend icons, the friend world join, and the HUD team panel. A friend it hasn't looked at yet shows nothing (nothing
is guessed). Offline is only shown for a starred friend that was looked for and not found.

### Greeting friends who join the team

A greeted friend (anyone hearted or starred in the Friends box) joining the team gets a heart, then a robot
emote. This happens **before** any event logic. The join is seen two ways:

-   The "*name* joined the team." notice.
-   A new name on the HUD team panel, read one name line at a time (`src/team_vision.py`).

The map hides the team panel. If the map has been open 15 s or more without the panel being checked
(`TEAM_MAP_PEEK_SECONDS`), the bot closes it to look, emotes if someone joined, then carries on. A join seen during
a loading screen or fast travel is greeted as soon as the normal game view is back. Greeted friends who are
**already in the party** when the bot starts get the heart and robot too (to show we love them, and that we can't
answer because it's a bot). A friend who leaves and rejoins (after 3 minutes) is greeted again.

### Control Panel: Rabbit Status, faster tabs, resolution note

- **Rabbit Status** sits between Resolution and Stop bot: `Rabbit Status:` / `* +Homelander [Online] [Joining]`.
  First badge = where the starred friend is: Online, Offline, Visiting Private (Unknown before the first read).
  Second = what the bot is doing: Joining, In Server, Elsewhere (he's online in another server), Finding (reading
  the list), Waiting (he's away). The colours are the same in every display colour (green good, red away, gold in
  progress / private, blue elsewhere). The last status stays up after the bot stops.
- **Resolution** only stretches the game window; it does not change the resolution the game renders at (said on
  the button's tip, the Configuration tab and in the Hints).
- **Resizing:** while the window is being dragged the tab animation stands still, the header band redraws once
  the drag stops, buttons redraw only when their size changed, and the F6 / Resolution switch runs on its own
  thread (the game is asked to resize without waiting for it, then looked at for up to 3 s), so the panel never
  freezes while a busy game resizes.
- **Rabbit picture:** light grey fur is held down to the display colour's tone instead of washing out to white
  (real whites like teeth and shine stay pale).
- **Friends / Configuration tabs:** the tab pictures are cut out once and kept in `picture_cache/` (shipped in the
  update, so the first start no longer cuts the 84-frame Configuration picture); the picture of the tab you open
  jumps the queue; the Friends list asks "does this friend have pictures?" from ONE folder listing instead of one
  per friend and picture slot; the window is measured once at start instead of twice.

### The bot never spends Caps (`src/caps_vision.py`)

"Pay 5287 Caps to travel to this location?" opens with **Yes** selected, and a mouse over a button selects it. The
bot reads which button is the selected (yellow) one from the screen's pixels, so it needs no picture files:
- **Join Enters:** a fresh look BEFORE every Enter of the 4x join (the first too), and a look for ~1 s after each,
  so a box that draws late (the event ended just as it was picked) is caught before the next Enter.
- **Answering:** mouse parked; Yes selected -> ONE Down, look again; Enter only on a fresh look that shows
  **No** selected. A box it can't read gets nothing pressed. Esc / Tab / M are never pressed on it (they do nothing
  there). Other Yes/No boxes (Leave team, travel point) are told apart by the title line.

### Started on the wrong screen? (screen guard, `src/screen_guard.py`)

Start the Scrap Bot, scan the emote wheel or say an emote while the game shows a loading screen, the title
screen, a menu, a prompt or anything else, and the bot first walks out of it to the normal game view (and waits
out loading screens, however long). The event bot does the same when it meets a screen it doesn't recognise.
It reuses the event bot's screen knowledge: title screen > PLAY > ADVENTURE, World Full, respawn, OK boxes,
known message boxes, workbench / social / weapon / emote wheel menus, the map. A Pay Caps prompt is always
answered No (never Yes, Esc, Tab or M). A screen it has never seen first gets the **map test**: M. If the map
opens, that screen was the game view with a HUD the bot can't read (the vanilla HUD, another HUD colour: the
bot's HUD words come from a HUD mod), so it closes the map and carries on. Only if M opens nothing does it try
Esc / Tab, one key at a time, looking after each (never Enter / Space / a click). The keys it presses for
unknown screens are capped (14), so it can never loop: before v1.07, Tab in the game view opened the Pip-Boy on
its MAP tab, the map was closed, the game view still wasn't recognised, Tab again ... for ever. If nothing
works it saves a screenshot to `debug/` and carries on instead of hanging. The Seasons screen is closed with
Tab (M there would use a booster). The log line is "Screen guard (...): ...".

### Emotes: learned off YOUR wheel (Friends tab > Emotes)

The bot reads the emote wheel instead of counting blind scroll clicks (`src/emote_wheel.py`):

-   **What it sees:** whether the wheel is open (the EMOTES tab bottom-left, not the look-alike Favorites wheel),
    which of the 12 slots is highlighted (the gold outline on that slot's edges), whether that slot is a category
    (Misc, Performance, Hello ...: a fan of emotes round the outside), the slot's name, and the big icon in the
    middle, which tells emotes apart.
-   **How it moves:** mouse wheel UP = counterclockwise, DOWN = clockwise. **Q** on a category opens its
    submenu (its emotes fan out round the wheel and scrolling goes through them); Q again closes it (Tab if Q
    didn't), also an errant one it finds open. Left click says the emote. Right after G it parks the cursor in the game window's top-left corner,
    because a cursor over an icon steals the selection.
-   **Learning (scan):** it scrolls round the wheel and round every category TWICE: it only stops when the
    second lap shows the same emotes as the first (so a look-alike can't end a lap early, and an emote that
    animates when selected isn't counted twice: each position is looked at a few times). It presses Q on every
    slot (a fan that scrolls in place = a category, even one with a single emote: its emotes are recorded, then
    Q closes it), and logs what it found
    ("Emote wheel learned: 23 emotes (4 categories) ..."). Saved as `emote_wheel.json` + `emote_wheel/<id>.png`.
    It happens by itself the first time the map shows nothing to join, again if the wheel ever looks different
    from what was learned, or when you press **Scan emote wheel** (bot running: at its next quiet moment; not
    running: a short scan on its own, with the game open in the game world).
-   **Playing:** it reads where the wheel is, works out the fewest clicks and the direction to the emote, scrolls,
    **checks the centre icon is that emote**, then clicks. Not the right one: it says nothing, closes the wheel and
    learns it again later.

Which emote when (Friends tab > Emotes, picked from pictures of your own emotes):

| When | Default |
|---|---|
| Event completed | none: pick one or several (one at random each time) |
| Special events (the event's name contains ...) | "mischief night" -> Werewolf; add your own |
| Your Party Favor | Love (heart) |
| Friend joins the team | Love, then Robot |
| A friend's own emote (the smiley on their row) | instead of Love + Robot, for that friend |

Love, Robot and Werewolf are recognised by name from `src/icons/emotes/`. Every emote is said through the learned
wheel: the bot reads where the wheel is, goes the short way to the emote and checks the centre icon IS that emote
before it clicks. The wheel not learned yet (or changed since): it is learned first, right then. An emote that isn't
on your wheel is simply not said. The old blind "G, scroll N, click" keys are gone.

## Background Mode: keep using your PC while the bot plays

Configuration tab > **Background Mode** > *Run in the background*. Off = the classic bot (game at 0,0, the bot owns
the keyboard and mouse), unchanged.

**Seeing.** The bot captures the game window itself instead of the screen, so your windows can sit on top of the
game and it still sees it. It tries PrintWindow (full DirectX content) first, then Windows Graphics Capture if the
optional `windows-capture` package is installed (`pip install windows-capture`), then a plain screen grab (only
right while nothing covers the game). The 1280x800 game window can be anywhere, on any monitor: **Pick area** shows a
1280x800 frame you drag to where the game should sit (Enter = OK, arrows nudge it). **Don't minimize the game**: a
minimized game stops drawing (the bot restores it, without taking focus, if it finds it minimized).

**Pressing.** Windows sends keys to the window that has focus, and Fallout 76 ignores keys posted to its window, so
Background Mode always works one way (the old "Window messages" and "Auto" choices are gone):

-   **Borrow focus when I'm idle**: the game gets focus only after you've left the keyboard and mouse alone for the
    idle time (1 to 30 s, default 10 s), the bot presses what it needs, and your window (and cursor) get the focus back about
    1.5 s after the bot's last key. The moment you touch the keyboard or mouse during a borrow, the bot lets go of
    any keys it holds and gives the focus straight back, and that first key / click of yours is not passed to the
    game. Sequences (emote wheel, Ctrl+Tab, walking to the bench) keep one borrow from start to end. *Keep the game
    behind my windows* sends it back under your windows after each borrow; parking it in its own area or on a
    second monitor means a borrow changes nothing you can see.
    Whenever the GAME is in front (the bot put it there, or you clicked it) and you move the mouse or press a key,
    it steps aside like Alt+Tab: keys the bot holds are let go, the cursor is freed (no sticking at the game's
    border), and the window behind it gets the focus. Once you have been idle for the idle time the game gets the
    focus back and the bot carries on where it was. Paused (F7) it leaves the game alone, so you can play yourself.

Mouse actions (emote wheel clicks, the UniMap click) always borrow the focus for a moment: games read the mouse as
raw input. **Pick window** (click the game) is for a game window with another title, e.g. a second install.
**Test: what the bot sees** shows the captured game window.

The only way to share NOTHING with the bot (not even a borrowed second) is to run the game in its own Windows
session, e.g. a virtual machine with GPU passthrough or a second user session. In there, run the bot with
Background Mode off. (`src/gamewin.py`, `src/background_pane.py`)

## When the game window won't come to the front

An open game is never closed straight away. The bot tries 10 times to bring the Fallout 76 window to the front
(working round Windows refusing the switch now and then). If it still can't, the **JOHN76 IS SELF DESTRUCTING**
warning pops up on top with a 30 second countdown:

- **NOOOO!** (or Enter / Space / Esc) stops it; then click the game window and the bot carries on (it waits up to
  2 minutes, then tries again, and the warning comes back if it still can't).
- Clicking the game window during the countdown stops it too.
- Let it run out and John rebirths the 76 universe: the game client is closed and started again.

If the game isn't running at all it is simply started, as before. (`SELF_DESTRUCT_SECONDS`, `FOCUS_TRIES` in
`src/testmain.py`; the warning is `src/self_destruct.py`.)

## Scrap Bot

1.  Press **F5** to stop the event bot. If you're at a workbench you can press **R** (Scrap Items), but you don't
    have to: see *Walk to a scrap bench* below.
2.  Click **Start Scrap Bot**. The game is switched to Bot Resolution (1280x800) like Start Bot does.
3.  For each ticked tab, in the order set with the Up / Down buttons in the Scrap Bot box (default Armor, then
    Weapons, then Apparel if ticked) the bot:
    -   moves to the tab with Z / C (the menu opens on NEW; it reads which tab is highlighted),
    -   presses Q until the hint bar shows the **Sort order** from the Scrap Bot box (see below). The default, Auto,
        is `Q) SORT (WT)` while the character carries more than 1799 and `Q) SORT (LOCK)` otherwise,
    -   starts from the top row (the bot only ever goes down). Switching tab puts the selection on the top row by
        itself, so arriving by Z / C needs no scrolling. If Q moved the highlight, or the tab was already open, the
        bot presses Z then C to get back to the top (Up presses are only a fallback),
    -   skips (Down) every item that is locked (`L) UNLOCK` in the hint bar) or on the Do Not Scrap list. A run of
        them is skipped in one burst: the rows below the selection are looked at in the same picture (a padlock
        needs no OCR; a protected name is read off its row) and Down is pressed once per row, straight onto the
        first row that may be scrapped. With Sort LOCK the locked block is jumped 10 rows at a time while the row
        landed on still shows the padlock, then back up to its end,
    -   presses Space on everything else and reads the item name in the SCRAP THIS ITEM? box (the list row can
        be half hidden by the HUD team panel). Protected -> Tab) CANCEL and Down; otherwise Space) SCRAP. A box
        already open when the bot starts or between steps is decided the same way before anything else.
4.  If Space brings up no confirm box, the bot looks again before blaming the table: after every scrap it waits for
    the list to finish redrawing, and a locked row (which never opens a box) is simply skipped. Only when the same
    unlocked item still gives no box is the table bugged: Esc, R, check the scrap menu is back and which tab
    it's on, return to the same tab and carry on. An item that does this twice is skipped for the rest of the run.
    A box that is slow to close (a laggy table) is not "stuck": the bot looks again for 3 s, and a box that closed
    late, or the next item's box already in its place, just carries on. The run only gives up (and the Auto Scrap
    Bot goes back to events) after 6 reopens IN A ROW with nothing scrapped in between, not 12 over the whole run.
5.  When only locked / protected items are left in every ticked tab, it closes the menu and the Control Panel
    starts the event bot with the settings currently in the panel. Stopping the Scrap Bot with F5 does not start
    the event bot. (The event bot can start the Scrap Bot by itself: see *Auto Scrap Bot* below.)

**Walk to a scrap bench** (`src/walk_to_bench.py`, needs the UniMap mod). Not at a bench when the Scrap Bot starts?

1.  It opens the map, moves the mouse to the bottom-right corner and left clicks, which opens UniMap's Quick FT
    panel (it never opens without the click). The cursor is held inside the game window for this (ClipCursor) and
    placed relative to where the window really is, then pushed into the corner with relative moves. It used to
    land one pixel outside the window (or anywhere, with the game not at 0,0), so the click hit the desktop. That
    only ever worked while Steam streaming captured the cursor.
    -   Panel doesn't open, map closed: it opens the map and tries again.
    -   Panel doesn't open, map still open: Tab, close the map, run one event, then try again (up to 5 rounds).
2.  It presses Down x15 to The Whitespring North Entrance. The highlighted row is read and corrected if it's a
    row or two off. Then Enter.
3.  In "Choose a travel point", it picks Whitespring Mall (Down, Enter). This fast travel is free. The bot never
    spends caps: before every Enter it checks for a Pay Caps prompt. If one appears, it answers No and gives up
    the walk, and the event bot runs.
4.  It waits for the load, then 2 s, then walks: W 17 s, then on in short steps until the view is the end of the hallway
    (opposite Artisan's Corner, the second door on the right; not Studio 58, the first), then D 12.7 s, W 3.3 s,
    D 2.2 s, to the power armor station.
    The end of the hallway is found by the view (`icons/walk/ws_hallway_end.png`, the exact spot cut from a walk
    that reached the bench, compared without a scale search so a spot 1 s short already scores far lower): W in
    0.4 s steps while the view gets closer, stop on the best one (S back a step or two if it went past). A timed
    leg alone came up ~3 s short after a slow load-in and turned into Studio 58 instead of Artisan's Corner.
5.  The SCRAP ITEMS prompt on screen means success: R, then the normal scrap run. The last two legs watch for the
    prompt while walking and stop the moment it shows; after the walk it is looked for for 2.5 s (it fades in)
    before any small step, and no small step is ever taken while it is up.
    Loaded in with someone standing right in front of the camera (the view can't be matched): the HUD text (LVL,
    Stimpaks, Treasury notes, Local time) says we're in the world, so the walk goes ahead anyway; and if the hallway
    view never matches, the hallway leg goes by the human walk's 19.5 s.

Each checkpoint (hallway, workroom, chemistry station, power armor station) is logged as confirmed or not, using
the reference crops in `src/icons/walk/`. They never stop the walk, since lag and enemies change the view. If the
prompt isn't there at the end, a few small steps around the station are tried.

Anything else that fails ends the Scrap Bot with exit code 3, and the Control Panel starts the event bot instead.
A screenshot of a walk that ended without the prompt is saved as `debug/walk_no_prompt.png`.

**Scrap anyway** (Scrap Bot box > *Scrap anyway…*): every name on the Do Not Scrap list with a tick box, a
search field and a *Ticked only* switch. A ticked item is scrapped even though the list protects it (saved at once as
do_not_scrap.json "remove"; a paused bot picks it up on Resume, a new run straight away). Locked items are still never
scrapped.

**Auto Scrap Bot** (while the event bot runs). When the starred friend (+Homelander) is read as anything other
than *Online* or *In our server* (private world, offline), the event bot runs the Scrap Bot itself, with the tabs,
Do Not Scrap list and Mods to skip in the Scrap Bot box (no tabs ticked = off). It waits for a Head Hunt or a
seasonal event to finish first, and doesn't do a friend world hop while the scrap run is waiting.

**Events beat scrapping.** The scrap run only starts from the open map, after the event list has been read: if any
event is listed, the bot joins it first and the scrap run stays pending until the list is empty. While scrapping it
also looks at the event list every 60 s (`SCRAP_EVENT_CHECK_SECONDS`): the scrap menu is closed, the map opened, and
a running event ends the scrap run with the map left open for the event bot to join; no event = back to the bench
and on with scrapping. (It used to scrap whenever the starred friend was away, whatever was running.)

-   It looks for him on the Friends list once the Whitespring Mall has loaded, at every walk checkpoint (hallway,
    workroom, chemistry station, power armor station), and every 7 s while scrapping (Ctrl+Tab opens and closes
    the social menu over the scrap menu; `SCRAP_FRIEND_CHECK_SECONDS`).
-   Still private / offline: scrapping carries on. Online in another world: it closes the scrap menu and joins
    him. In our server: it closes the scrap menu. Either way, events run as normal afterwards.
-   It runs again the next time he is read away after having been back, or after an hour
    (`AUTO_SCRAP_REARM_SECONDS`) if he never came back. A Scrap Bot run that finished less than an hour before
    the event bot starts counts as the last run.

**Do Not Scrap list** (`src/scrap_db.py`): a built-in list of unique weapons, plus the Fallout Wiki's unique
weapon / armor / apparel categories (downloaded at most once a day, cached in `do_not_scrap_cache.json` for offline
use), plus an optional hosted list (`"scrap_db_url"` in config.json, a JSON array of names). Your own changes go in
`do_not_scrap.json` (**Edit list…** in the Scrap Bot box): `"add"` always protects a name, `"remove"` scraps it
even if a list protects it. Legendary stars alone never protect an item.

**Sort order** (Scrap Bot box). *Auto* (the default) reads the carry weight under the item list (the first number
of `2314/380`) when it starts each tab: more than the limit (1799, editable in the box) -> `SORT (WT)`, so the
heaviest items are scrapped first and the weight drops fastest; otherwise `SORT (LOCK)`, which groups locked items so
they are skipped quickly. The choice is made once per tab (a table reopen doesn't flip it). If the weight can't be
read, LOCK is used. You can also force *Lock*, *Weight*, *Stack weight*, *Value* or *Plain SORT*; a forced sort
ignores the weight. Saved in config.json (`scrap_sort`, `scrap_weight_limit`) and used by the Auto Scrap Bot too.

**Lock In?** (Scrap Bot box): the Scrap Bot does nothing but scrap. No event checks, no friend checks (so no
joining the starred friend or a team), no event run while the walk waits for UniMap, and as the Auto Scrap Bot it
starts even with an event on the map. It stops when nothing unprotected is left. Saved in config.json
(`scrap_lock_in`).

**Mods to skip** (Scrap Bot box): type a legendary / mod name such as `Adrenal` or `Hunter's` and press Add (or
Enter; several at once with commas). Any item whose name STARTS with one of them is skipped. Double-click or Delete
removes one. Saved in config.json (`scrap_skip_mods`), editable only while no bot is running.

Progress is in the Scrap Bot box and `fo76bot.log`. Tests: `python tests/test_scrap_vision.py` (screen reading,
against the reference screenshots in `tests/screens/`) and `python tests/test_scrapbot_sim.py` (control flow).

## S.C.O.R.E. booster

The event bot keeps the S.C.O.R.E. Boost running (`src/score_boost.py`). It reads the boost timer ("(4h)",
"(43m)") on the map's Challenges panel when it first sees the map, every few minutes after that, and on every map
opening once the booster is close to ending. Waiting in an event, it opens the map on purpose 1 minute before it
expects to need a booster. When the timer shows 1 minute or less (or no booster is running):

1.  On the map: V opens the Seasons screen.
2.  M) REFRESH must read (1m) or less (no time, or USE / BOOST instead of REFRESH: M is pressed anyway). More
    than a minute: it notes the time and goes back to the map.
3.  M, then the USE A S.C.O.R.E. BOOSTER? box: Yes is checked to be the highlighted choice, then Enter.
4.  No Yes / No in the box (or no box): out of boosters. The box is answered (Enter on its button, else Tab), and
    the sequence is tried again after 30 min.
5.  Tab) CANCEL back to the map, and events carry on.

Under the Hints button: **[Score Boost Active] (12h left)** (blue) or **[Need More Boosts]** (grey). The time left is the last timer the bot read on the map, counted down (whole hours, then minutes, as the game shows it).

## Which event is loading?

The bot works out which event it is joining from the loading screen (`src/event_context.py`):

-   Most events load on an **EVENT DETAILS** card. The bot reads the event name off it (OCR-tolerant), or, if the
    name doesn't read, a phrase of its description (built in from real cards, e.g. "moonshiner Ned", "Buck's Den
    beer house", "Arktos Pharma"), or card text it learned from earlier loads.
-   No card: it is the event the bot was joining (if it joined one in the last ~2.5 min). After a friend join,
    respawn, title screen join or the Whitespring walk, a card-less load is **not an event**.
-   The card naming a different event than the one it meant to join wins: the joined event type, seasonal
    followthrough and Head Hunt tracking follow the card.
-   It learns per event how often it loaded with and without a card (`event_loading_cards.json`, next to
    `fo76bot.log`). An event seen 3+ times and never with a card is known to have no special loading screen.

The event shows in the log ("Loading screen card: joining Free Range ..."), in "Already in a Other Public Event (Free
Range), waiting.", and in the Current Action box's title.

## Current Action

The box under the buttons shows what the bot is doing right now: the level (INFO / WARNING / ERROR, colour
coded), then the action, with the three before it underneath. OCR word dumps and timestamps are left out, and
chatty lines are summarised ("World Activity panel: ... Full panel: ..." -> "Checking World Activity Panel"). The
full detail is still in `fo76bot.log`. (`src/live_status.py`)

## Project Structure

-   `src/ui.py`: Main entry point and configuration UI. The most readable code because AI wrote most of it.
-   `src/testmain.py`: Core bot logic, its highly redundant and unoptimized.
-   `src/press.py`, `stc/input.py`: Input simulation helpers that do the same thing lol you refactor it.
-   `src/readtext.py`: OCR helpers.
-   `John76.exe`, `launcher/`: the double-click launcher (`John76.c`), its setup script (`bootstrap.ps1`) and
    `make_release.py` (the player zip). `src/autodetect.py` finds the game / ini / Tesseract, `src/console_art.py`
    is the console art.
-   `src/emote_wheel.py`, `src/emote_pane.py`: the emote wheel (reading, learning, picking) and the Friends tab's
    Emotes box. Named emote pictures: `icons/emotes/`.
-   `src/gamewin.py`, `src/background_pane.py`: Background Mode (window capture, input routing / focus borrowing,
    and its Control Panel section).
-   `src/scrapbot.py`, `src/scrap_vision.py`, `src/scrap_db.py`, `src/scrap_pane.py`: the Scrap Bot (loop, screen
    reading, Do Not Scrap list, Control Panel box).
-   `src/team_vision.py`: HUD team panel names and the "joined the team" notice (team greeting).
-   `src/walk_to_bench.py`: the Scrap Bot's walk to the Whitespring Mall scrap bench.
-   `src/score_boost.py`: the S.C.O.R.E. boost timer and the "use a booster" sequence.
-   `src/theme.py`: the Control Panel's look (palette, type, buttons, tabs, message boxes).
-   `src/event_context.py`: which event a loading screen belongs to.
-   `src/live_status.py`: the Control Panel's Current Action box and boost badge (log lines summarised).

Tests (run from the project root, set `TESSERACT_CMD` if Tesseract isn't on PATH): `tests/test_eventbot_guards.py`,
`tests/test_team_and_startup.py`, `tests/test_walk_to_bench.py`, `tests/test_scrap_vision.py`,
`tests/test_scrapbot_sim.py`, `tests/test_auto_scrap.py`, `tests/test_score_boost.py`, `tests/test_live_status.py`, `tests/test_event_context.py`.

