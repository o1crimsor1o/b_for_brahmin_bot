<p align="center"><img src="docs/banner.png" alt="B for Brahmin Bot: a pink two-headed brahmin badge beside the name" width="100%"></p>

<p align="center">
  <b>A Fallout 76 event bot for Linux.</b><br>
  It joins public events, follows your friend between worlds, keeps your team and S.C.O.R.E. boost going,<br>
  greets friends with emotes and scraps your junk, all by reading the screen.
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#hotkeys">Hotkeys</a> ·
  <a href="#the-control-panel">Control Panel</a> ·
  <a href="docs/guide.md">Field guide</a> ·
  <a href="CHANGELOG.md">Changelog</a>
</p>

> [!WARNING]
> This bot drives the game client, which is against Fallout 76's terms of service. Use it at your own risk.

<p align="center"><img src="docs/control-panel.png" alt="The Control Panel: event priority, operations priority, current action and session stats in pink on aubergine" width="88%"></p>

The full-colour Control Panel header and window icon use the shared pink badge. See the [Control Panel branding plan](docs/branding-plan.md) for the artwork rollout.

## Which Brahmin app do I need?

Use **Bot** for the in-game actions listed below. To choose mods for your own game, use [B for Brahmin Manager](https://github.com/o1crimsor1o/b_for_brahmin). To share a pack or install one a friend sent you, see [Publisher and Pack Installer](https://github.com/o1crimsor1o/b_for_brahmin_downloader). To pack loose-file mods into one BA2, use [B for Bundle](https://github.com/o1crimsor1o/b_for_bundle). To find an item across your characters, use [B for Brahmin Item Search](https://github.com/o1crimsor1o/b_for_item_search).

## What it does

| | |
|---|---|
| **Events** | Reads the map's event list and joins the kind you rank highest, then waits it out to the *Event Completed* banner. |
| **Follow a friend** | Your ★ friend is looked for on the Friends list and joined in their world (on a private server too, unless you say not to). ♥ friends come next. |
| **Teams & greetings** | Makes or joins a team (a friend's public team first) and greets friends who join with emotes from your own wheel. |
| **Scrap Bot** | Scraps armor, weapons and apparel at a workbench, skipping locked items, a Do Not Scrap list and mods you name. While your friend is away it walks to the Whitespring Mall bench by itself. |
| **S.C.O.R.E. booster** | Uses a booster when the running one has a minute left. |
| **Never stuck** | Walks out of whatever screen it lands on, always answers *Pay Caps?* with No, and brings the game back if it crashes. |

It's a Linux-only, offline fork of **John76** (itself a fork of **Fo76Bot**) and phones home to nobody: no
auto-update, no shared scoreboard, nothing that tells anyone you run it.

## Quick start

```bash
git clone https://github.com/o1crimsor1o/b_for_brahmin_bot.git && cd b_for_brahmin_bot
./brahmin.sh            # first run sets everything up, then opens the Control Panel
./brahmin.sh --doctor   # checks everything the bot needs, one line each (safe with the game open)
```

The first run installs what's missing (it shows the one `sudo` command and asks first; on SteamOS or an immutable
distro it keeps a private copy in `runtime/` instead) and adds **B for Brahmin Bot** to your app menu. Then press
**Start event bot**: the game, its settings file and Tesseract are found by themselves.

To install the Bot as a system package instead, run `make deb`, `make rpm` or `make aur` in the checkout, install the
package from `dist/`, and start **B for Brahmin Bot** from the app menu or `b-for-brahmin-bot` in a terminal. The
first start still downloads the Bot's Python packages, into `~/.local/share/brahmin/runtime`.

**You need:** Linux (X11, or Wayland with XWayland) · Fallout 76 on Steam / Proton, played once, in Borderless or
Windowed · Python 3 with Tk, Tesseract, libX11 and libXtst (`brahmin.sh` checks).

> [!TIP]
> On Wayland, Fallout 76 has to run as an X11 window. `./brahmin.sh --steam-options` sets the launch option that
> does it (`PROTON_ENABLE_WAYLAND=0 %command%`), or add it yourself in Steam › Fallout 76 › Properties.

## If you get stuck

Open **Hints** in the Control Panel for help with the selected tab. Use **Configuration → Check health** to see why the Bot is not ready. In a terminal, `./brahmin.sh --doctor` prints a short checklist. You can also read the [field guide](docs/guide.md) or run `man -l docs/b-for-brahmin-bot.1` from this folder.

## Hotkeys

| Key | Does |
|---|---|
| <kbd>F5</kbd> | Stop the bot |
| <kbd>F4</kbd> | Switch between the event bot and the Scrap Bot |
| <kbd>F6</kbd> | Switch the game window between Bot Resolution (1280×800) and yours |
| <kbd>F7</kbd> | Pause / resume: nothing is pressed or read while paused, and settings can be changed |
| <kbd>F8</kbd> | Save the screen and what the bot reads on it, to [turn a misread into a test](tests/frames/README.txt) |
| <kbd>H</kbd> · <kbd>Z</kbd> <kbd>C</kbd> | Hints · switch tabs (in the Control Panel) |

They work from anywhere, even while the game has focus. On Wayland they only reach the bot while an X11 window,
like the game, is in front; the panel's buttons always work.

## The Control Panel

| Tab | What's on it |
|---|---|
| **Events** | Drag event kinds into the order to join them (or ignore some), and order the bot's jobs: events, following, teams, housekeeping, scrapping. |
| **Friends** | ★ join first · ♥ join if no ★ friend is online · ⚿ join on a private server too (on by default) · the emote each friend gets · *Follow from main menu*. |
| **Scrap Bot** | Which tabs, sort order, mods to skip, the Do Not Scrap list and *Scrap anyway*. |
| **Configuration** | Paths, the UniMap mod for the bench walk, **Ready to run** (*Prep game* puts in the Custom.ini the bot runs with, *Restore* puts yours back, *Check health* checks everything), your resolution, a second game install, and the display colour. |

*Current Action* shows what the bot is doing right now and *Session Stats* counts events joined, completed and
failed, with your S.C.O.R.E. level. The display colour is **Brahmin** by default, or a one-colour Pip-Boy look
(green, amber, blue, white, red, or your own).

## Security check

UniMap setup checks archive contents and keeps your existing settings. See the [family security check](https://github.com/o1crimsor1o/b_for_brahmin_downloader/blob/development/docs/security-audit.md) for what was tested and what is still open.

## Learn more

- **[Field guide](docs/guide.md)**: how every part works, from the Scrap Bot's bench walk to how emotes are learned.
- **[Changelog](CHANGELOG.md)**: what changed, release by release.
- **Hints** (top right of the Control Panel): the day-to-day help.

Your settings, logs and stats live in `~/.local/share/brahmin/`, so the app folder can be replaced or `git pull`ed
freely. Contributing: run `tools/check.py` before you commit (`git config core.hooksPath tools/hooks` does it for
you), document everything you add, and see `CLAUDE.md` for the architecture notes and the documentation rules.

<p align="center"><sub>All artwork is original: the badge, icon and banner come from the B for Brahmin branding repository, the rest is drawn by <code>tools/brahmin_art.py</code>.</sub></p>
