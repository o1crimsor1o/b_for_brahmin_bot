"""
What changed in each John76 version. Shown to a Vault Dweller after an update ("Your John has been updated").
Newest last. One short plain line per change. A John that was several versions behind is shown every entry between
the version it was on and the one it is on now.
"""
CHANGELOG = {
    "1.15.1": [
        "Fixed: the bot no longer gets stuck on the Challenges screen (it read the event names on it as a running event). "
        "It now recognises that screen and goes back with Tab.",
    ],
    "1.16": [
        "Updates pushed by the Overseer now reach every John: the update file is re-sent while the Overseer's John is open, "
        "and a John that missed one picks up the newest full version in one step.",
        "A John that was several versions behind updates straight to the current version.",
        "This window: after an update you see what changed. If you are away it comes back when you next use the "
        "keyboard or mouse, until you press OK.",
        "Friends tab: the stars and hearts keep their colour while the bot runs.",
        "The Control Panel shows what the update check is doing (and update.log says why if it can't update).",
    ],
    "1.17": [
        "Updates from the Overseer now travel as small messages, the same way the High Scores board works, instead of a "
        "big file download. They reach every John over the internet.",
        "If a John is too far behind for a push, it says so (and the Overseer's roster shows it) instead of doing nothing.",
    ],
    "1.17.1": [
        "Updates send faster: about 50 short messages instead of 75, so they go out in seconds without waiting on the channel's rate limit.",
    ],
    "1.18": [
        "Start-up check: John quietly looks for an update it missed and installs it before the Control Terminal opens "
        "(with a PLEASE STAND BY window if it has to restart).",
        "The Overseer's roster shows each John's OS, and pushes go out as the right update for Windows or Linux.",
        "In-game name: a John with no name set reads it off the team panel after creating a team; a name typed in the "
        "High Scores box always wins and is passed on to the scoreboard and everyone's Friends list. The Overseer's "
        "Friends list helps correct misread names.",
        "Scrap Bot: when it moves between a starred (legendary) and a plain item it nudges the arrow down and up first, "
        "which avoids Bethesda's locked-workbench glitch.",
        "New event type: Infestation (the 'Found By ...' rows in World Activity) is in the Event Priority list, starting "
        "last: drag it up to prefer it. It also has its own row in Session Stats.",
        "Friends list: drag a row to reorder it (same as the Event Priority list); the buttons work as before.",
        "Session Stats and High Scores no longer hide each other's text: the divider can't be dragged past what each box "
        "needs, it moves without flicker, and a short window squeezes the less important lines first.",
        "Fixed: the Overseer's High Scores card stopped posting once ntfy.sh's free 250-messages-a-day limit was used up. "
        "John76 now keeps count, slows its cards down as the day's budget is used, and says so when the limit is reached.",
    ],
    "1.19": [
        "No more message limits: updates and the High Scores board now run through a hub inside the Overseer's John "
        "(with a free public tunnel), so the Overseer can push any time, as often as needed. ntfy.sh only carries one "
        "tiny pointer to the hub's address. If the hub is unreachable the board falls back to the old way.",
        "New: Operations Priority (under Event Priority): drag Events / Follow Rabbit / Join-Create Teams / Housekeeping / "
        "Scrapping into the order the bot works in. It drops to the highest one that has work.",
        "New: Lock in on any operation completes it without distraction (up to 20 minutes), then back to the list.",
        "Events first: after joining a world the bot looks for an event before checking friends, making a team or "
        "anything else; those run only while it is inside an event or when none is up.",
    ],
    "1.20": [
        "New: an Ignore tick-box on every row of the Event Priority list. Tick as many types as you like and the bot "
        "never joins them. Reset clears the ticks.",
    ],
    "1.21": [
        "Updates now reach every John even when the Overseer's PC is off: if the Overseer's hub can't be reached, John "
        "reads updates from the public channel too.",
        "Johns that have an update re-post it (checked and signed by the Overseer) when the channel has none, so the "
        "others can still find it. Nobody opens a port or accepts a connection; every John only makes outgoing "
        "requests and checks the Overseer's signature and every file hash before using anything.",
        "The hub address must now be https and signed by the Overseer.",
    ],
    "1.22": [
        "Updates have no size or message limit any more: the Overseer's push is no longer refused as 'too big'. "
        "(Fixed the bug behind it: the push baseline was read as empty, so every file counted as changed.)",
        "A John of ANY version updates in one go: the hub serves every file by its hash and each John downloads just the "
        "ones that differ from its own, checking every one against the Overseer's signature.",
        "Update downloads are never throttled by the hub.",
        "Operations Priority: only one operation can be locked in at a time (locking another moves the lock).",
    ],
    "1.23": [
        "Scrap Bot: fixed an endless loop. After the table had locked once, the bot moved the arrow down and up over "
        "and over and never pressed Space. It now does that once before each scrap and then scraps.",
        "Scrap Bot: a locked item right after a scrap no longer makes it reopen the whole workbench. It waits for the "
        "list to finish redrawing after each scrap, and if Space brings no box it checks whether the item is locked "
        "(and just skips it) before it ever treats the table as stuck.",
        "Scrap Bot: it knows that switching tab (Z then C, or C then Z) puts the selection on the top row, so it no "
        "longer scrolls or arrows up to get there.",
        "Scrap Bot box: Up / Down buttons set the order the tabs are scrapped in (Weapons first, Apparel first, ...). "
        "The Auto Scrap Bot uses the same order.",
        "High S.C.O.R.E.S board: near real time. Changes show up on every John within a few seconds (it used to "
        "take one to five minutes) while the Overseer's hub is online.",
    ],
    "1.24": [
        "Whenever the bot hits an error, or goes round the same step more than 4 times, it prints: \"It just works.\" "
        "- Todd Howard.",
    ],
    "1.25": [
        "High S.C.O.R.E.S: every John is always listed. The Overseer's roster no longer cuts off with \"... and N "
        "more\" and the board never hides a John to make room.",
        "The tab picture now sits under the page on the left (under the Scrap Bot box, etc.), and Session Stats / "
        "High S.C.O.R.E.S fill the right side down to the bottom of the window.",
    ],
    "1.26": [
        "UniMap (the mod \"Walk to a scrap bench\" needs) is checked for and installed automatically: a Configuration "
        "row shows whether it's there, with an Install button and a link to the Nexus page when it isn't. The Scrap "
        "Bot also checks for it right before it starts.",
    ],
}


def _vt(v):
    import re
    return tuple(int(x) for x in re.findall(r"\d+", str(v or "0")))


def notes_between(old, new):
    """[(version, [lines])] for every version after `old` up to and including `new`, oldest first.
    old=None means unknown (a John from before this feature): every entry up to `new`."""
    out = []
    for v in sorted(CHANGELOG, key=_vt):
        if _vt(v) <= _vt(new) and (old is None or _vt(v) > _vt(old)):
            out.append((v, list(CHANGELOG[v])))
    return out
