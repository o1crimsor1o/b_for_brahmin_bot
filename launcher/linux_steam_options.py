#!/usr/bin/env python3
"""
Make Fallout 76 (Steam app 1151340) run as an XWayland / X11 window under Proton, which B for Brahmin Bot needs to find the game.

Newer Proton builds can give the game a native Wayland window. B for Brahmin Bot drives the game through X11 (screenshots, mouse,
keys, window lookup), so it cannot see such a window. The fix is the game's Steam launch option

        PROTON_ENABLE_WAYLAND=0 %command%

This helper looks for that option in Steam's per-account localconfig.vdf and, only with your OK and only while Steam
is closed, adds it. It changes nothing else in that file (a text edit of one value; a backup is written first).

    linux_steam_options.py check    exit 0 = option is set, 1 = not set, 2 = couldn't tell (no Steam config found)
    linux_steam_options.py apply    ask, then set it (Steam must be closed; otherwise it prints what to type in Steam)
    linux_steam_options.py show     print where it looked and what it found

It lives in launcher/ so the Wayland logic stays separate from brahmin.sh.
"""
import glob
import os
import re
import shutil
import sys
import time

# Fallout 76 on Steam.
APP_ID = "1151340"
# The launch option the bot needs.
WANT = "PROTON_ENABLE_WAYLAND=0"
# The option set to 0, and the option with any value, as whole words.
SET_RE = re.compile(r"(?<![A-Za-z0-9_])PROTON_ENABLE_WAYLAND=0(?![A-Za-z0-9_])")
ANY_RE = re.compile(r"(?<![A-Za-z0-9_])PROTON_ENABLE_WAYLAND=\S*")


# ---------------------------------------------------------------- where Steam keeps the file
def steam_roots():
    """Steam's data folders on this PC (native, Flatpak, Snap), each real folder once."""
    home = os.path.expanduser("~")
    xdg = os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    roots = [os.path.join(xdg, "Steam"),
             os.path.join(home, ".steam", "steam"),
             os.path.join(home, ".steam", "root"),
             os.path.join(home, ".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam"),
             os.path.join(home, ".var", "app", "com.valvesoftware.Steam", ".steam", "steam"),
             os.path.join(home, "snap", "steam", "common", ".local", "share", "Steam")]
    seen, out = set(), []
    for r in roots:
        real = os.path.realpath(r)
        if os.path.isdir(real) and real not in seen:
            seen.add(real)
            out.append(real)
    return out


def config_files():
    """Every localconfig.vdf of this PC's Steam accounts, newest first (the newest is the account in use)."""
    files = []
    for root in steam_roots():
        files += glob.glob(os.path.join(root, "userdata", "*", "config", "localconfig.vdf"))
    files = sorted(set(files), key=lambda p: os.path.getmtime(p), reverse=True)
    return files


def steam_running():
    """True if a process named "steam" runs."""
    try:
        for pid in os.listdir("/proc"):
            if pid.isdigit():
                try:
                    with open(f"/proc/{pid}/comm", encoding="utf-8", errors="replace") as f:
                        if f.read().strip() == "steam":
                            return True
                except OSError:
                    continue
    except OSError:
        pass
    return False


# ---------------------------------------------------------------- a tiny VDF reader that keeps text positions
def tokens(text):
    """[(kind, value, start, end)] kind: 'k' (a quoted string) | '{' | '}'. Raises ValueError on a malformed file."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n":
            i += 1
        elif c == "/" and text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
        elif c in "{}":
            out.append((c, c, i, i + 1))
            i += 1
        elif c == '"':
            j, buf = i + 1, []
            while True:
                if j >= n:
                    raise ValueError("unterminated string")
                ch = text[j]
                if ch == "\\" and j + 1 < n:
                    nxt = text[j + 1]
                    buf.append({"n": "\n", "t": "\t", "\\": "\\", '"': '"'}.get(nxt, "\\" + nxt))
                    j += 2
                elif ch == '"':
                    break
                else:
                    buf.append(ch)
                    j += 1
            out.append(("k", "".join(buf), i, j + 1))
            i = j + 1
        else:
            raise ValueError(f"unexpected character {c!r} at {i}")
    return out


def parse(text):
    """Nested structure with positions: a block = {'open': tok, 'close': tok, 'items': [(key_tok, value)]},
    value = block or ('str', tok). Case of keys is kept; look-ups are case-insensitive."""
    toks = tokens(text)
    pos = 0

    def block():
        """The block that starts at the current token; leaves `pos` after its closing brace."""
        nonlocal pos
        if pos >= len(toks) or toks[pos][0] != "{":
            raise ValueError("expected {")
        open_tok = toks[pos]
        pos += 1
        items = []
        while True:
            if pos >= len(toks):
                raise ValueError("missing }")
            t = toks[pos]
            if t[0] == "}":
                pos += 1
                return {"open": open_tok, "close": t, "items": items}
            if t[0] != "k":
                raise ValueError("expected a key")
            pos += 1
            if pos >= len(toks):
                raise ValueError("key without a value")
            v = toks[pos]
            if v[0] == "{":
                items.append((t, block()))
            elif v[0] == "k":
                pos += 1
                items.append((t, ("str", v)))
            else:
                raise ValueError("bad value")

    if not toks or toks[0][0] != "k":
        raise ValueError("empty file")
    root_key = toks[0]
    pos = 1
    root = block()
    if pos != len(toks):
        raise ValueError("trailing content")
    return {"key": root_key, "block": root}


def child(blk, name):
    """The nested block with this name (case ignored), or None."""
    for k, v in blk["items"]:
        if k[1].lower() == name.lower() and isinstance(v, dict):
            return v
    return None


def string_item(blk, name):
    """(key token, value token) of the string with this name (case ignored), or None."""
    for k, v in blk["items"]:
        if k[1].lower() == name.lower() and isinstance(v, tuple):
            return k, v[1]
    return None


def app_block(tree):
    """(apps block, app block or None) or (None, None)."""
    node = tree["block"]
    for name in ("Software", "Valve", "Steam", "apps"):
        node = child(node, name)
        if node is None:
            return None, None
    return node, child(node, APP_ID)


def current_options(text):
    """The game's LaunchOptions string ('' when none), or None when the file has no apps section."""
    tree = parse(text)
    apps, app = app_block(tree)
    if apps is None:
        return None
    if app is None:
        return ""
    it = string_item(app, "LaunchOptions")
    return it[1][1] if it else ""


def wanted_options(existing):
    """The launch options with PROTON_ENABLE_WAYLAND=0 in them, keeping whatever the player already had."""
    existing = (existing or "").strip()
    if SET_RE.search(existing):
        return existing
    if ANY_RE.search(existing):
        return ANY_RE.sub(WANT, existing, count=1)
    if not existing:
        return f"{WANT} %command%"
    if "%command%" in existing:
        return f"{WANT} {existing}"
    return f"{WANT} %command% {existing}"          # plain game arguments: they go after the command


def esc(s):
    """A string escaped for a VDF value."""
    return s.replace("\\", "\\\\").replace('"', '\\"')


def edited_text(text, new_options):
    """The file with only the LaunchOptions value changed / added. Everything else stays byte for byte."""
    tree = parse(text)
    apps, app = app_block(tree)
    if apps is None:
        raise ValueError("no apps section")

    def indent_of(tok):
        """The whitespace in front of the line a token is on."""
        line_start = text.rfind("\n", 0, tok[2]) + 1
        lead = text[line_start:tok[2]]
        return lead if not lead.strip() else re.match(r"\s*", lead).group(0)

    if app is not None:
        it = string_item(app, "LaunchOptions")
        if it:
            _, vt = it
            return text[:vt[2]] + f'"{esc(new_options)}"' + text[vt[3]:]
        ind = indent_of(app["open"]) + "\t"
        ins = f'\n{ind}"LaunchOptions"\t\t"{esc(new_options)}"'
        return text[:app["open"][3]] + ins + text[app["open"][3]:]
    ind = indent_of(apps["open"]) + "\t"
    ins = (f'\n{ind}"{APP_ID}"\n{ind}{{\n{ind}\t"LaunchOptions"\t\t"{esc(new_options)}"\n{ind}}}')
    return text[:apps["open"][3]] + ins + text[apps["open"][3]:]


# ---------------------------------------------------------------- actions
def _read(path):
    """The file's text, with line endings and undecodable bytes kept so it can be written back unchanged."""
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
        return f.read()


def status():
    """('set' | 'unset' | 'unknown', detail text, path or None)"""
    files = config_files()
    if not files:
        return "unknown", "no Steam account config (localconfig.vdf) found", None
    path = files[0]
    try:
        opts = current_options(_read(path))
    except (OSError, ValueError) as e:
        return "unknown", f"couldn't read {path}: {e}", path
    if opts is None:
        return "unknown", f"{path} has no apps section yet (start Steam once)", path
    if SET_RE.search(opts):
        return "set", f"launch options: {opts}", path
    return "unset", (f"launch options: {opts}" if opts else "no launch options set"), path


def manual_text(existing=""):
    """How to set the option in Steam by hand, keeping the options already there."""
    return (f"In Steam: right-click Fallout 76 > Properties > General > Launch Options, and put\n\n"
            f"        {wanted_options(existing)}\n")


def apply(assume_yes=False):
    """Show the change, ask, and write it with a backup. Never writes while Steam runs (it would overwrite the file).

    Returns the exit code: 0 = set, 1 = not changed, 2 = couldn't read or write Steam's file.
    """
    state, detail, path = status()
    if state == "set":
        print("Fallout 76 already starts with PROTON_ENABLE_WAYLAND=0.")
        return 0
    if state == "unknown":
        print(f"Couldn't check Fallout 76's Steam launch options ({detail}).")
        print(manual_text())
        return 2
    text = _read(path)
    existing = current_options(text) or ""
    new = wanted_options(existing)
    print("B for Brahmin Bot needs Fallout 76 to run as an X11 / XWayland window (Proton's native Wayland window can't be driven).")
    print(f"Steam launch options for Fallout 76:  {existing or '(none)'}")
    print(f"They would become:                    {new}")
    if steam_running():
        print("\nSteam is running, and it would overwrite a change made now. Either close Steam completely and run")
        print("this again (./brahmin.sh --steam-options), or set it by hand:\n")
        print(manual_text(existing))
        return 1
    if not assume_yes:
        try:
            ans = input("\nSet it now? (a backup of the Steam file is kept next to it) [Y/n] ").strip().lower()
        except EOFError:
            ans = "n"
        if ans not in ("", "y", "yes"):
            print("\nOK, not changed. To do it by hand:\n")
            print(manual_text(existing))
            return 1
    try:
        out = edited_text(text, new)
        if current_options(out) != new:               # the edit must read back exactly, or nothing is written
            raise ValueError("the edited file didn't read back as expected")
        backup = f"{path}.brahmin-{time.strftime('%Y%m%d-%H%M%S')}.bak"
        shutil.copy2(path, backup)
        tmp = path + ".brahmin.tmp"
        with open(tmp, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write(out)
        shutil.copystat(path, tmp)
        os.replace(tmp, path)
    except (OSError, ValueError) as e:
        print(f"\nCouldn't change Steam's file ({e}). Nothing was changed. Set it by hand:\n")
        print(manual_text(existing))
        return 2
    print(f"\nDone. Fallout 76 will start with: {new}")
    print(f"(backup: {backup})")
    print("If the game is already running, close it and let B for Brahmin Bot start it again.")
    return 0


def main(argv):
    """Run the command in argv (check by default) and return the exit code; 64 for an unknown command."""
    cmd = argv[1] if len(argv) > 1 else "check"
    if cmd == "check":
        return {"set": 0, "unset": 1, "unknown": 2}[status()[0]]
    if cmd == "show":
        for p in config_files() or ["(no localconfig.vdf found)"]:
            print(p)
        state, detail, _ = status()
        print(f"{state}: {detail}")
        return 0
    if cmd == "apply":
        return apply(assume_yes="--yes" in argv)
    print(__doc__)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv))
