"""
Edits to the game's own ini files (Fallout76Prefs.ini, Fallout76Custom.ini) that change only the lines they must.

The game's inis are not what configparser expects: keys are mixed case, keys can repeat, files may start with a BOM
and use CRLF. configparser lowercases every key, drops comments, rejects duplicates and BOMs, so it must never write
one. Here every other line, the key spellings, line endings, BOM and any bytes that aren't UTF-8 come back as they
were. The first change to a file keeps a copy of it (<ini>.brahminbak) and every write is atomic.

    game_ini.get_values(ini, "Display", ["iSize W"])           -> {"iSize W": "1920"}
    game_ini.set_values(ini, "Display", {"iSize W": "1280"})   -> True if the file changed
"""
import logging
import os
import shutil

import paths

# Used by both the Control Panel and the bot.
log = logging.getLogger("Fo76Bot")

DISPLAY_KEYS = ("iSize H", "iSize W", "iLocation X", "iLocation Y", "bFull Screen", "bBorderless")   # [Display]
BACKUP_SUFFIXES = (".brahminbak", ".john76bak")   # an older John76 backup counts: the first one is the original


class IniText:
    """A file's lines without their line endings, plus what it takes to write them back the same way."""

    def __init__(self, path):
        """Read the file. A missing one starts empty, with CRLF line endings.

        Raises OSError when the file exists but can't be read.
        """
        self.path = path
        try:
            with open(path, "rb") as f:
                self.raw = f.read()
        except FileNotFoundError:
            self.raw = b""      # any other read error raises: writing over that file would lose the player's settings
        self.bom = self.raw.startswith(b"\xef\xbb\xbf")
        text = self.raw.decode("utf-8-sig", errors="surrogateescape")
        self.eol = "\r\n" if "\r\n" in text or not text else "\n"
        self.lines = text.replace("\r\n", "\n").split("\n")
        if self.lines and self.lines[-1] == "":
            self.lines.pop()

    def save(self):
        """Back the file up once, then replace it atomically. A symlinked ini is written where the link points."""
        target = os.path.realpath(self.path)
        folder = os.path.dirname(target)
        if folder:
            os.makedirs(folder, exist_ok=True)
        if self.raw and not any(os.path.exists(target + s) for s in BACKUP_SUFFIXES):
            try:
                shutil.copyfile(target, target + BACKUP_SUFFIXES[0])
            except OSError as e:
                log.warning(f"Couldn't back up {target}: {e}")
        out = (self.eol.join(self.lines) + self.eol).encode("utf-8", errors="surrogateescape")
        paths.write_atomic_bytes(target, (b"\xef\xbb\xbf" if self.bom else b"") + out)


def section_name(line):
    """The section a "[Name]" line opens, or None for any other line."""
    s = line.strip()
    return s[1:].split("]", 1)[0].strip() if s.startswith("[") else None


def key_of(line):
    """The key of a "key = value" line (as written), or None for comments, blanks and section lines."""
    s = line.strip()
    if "=" not in s or s.startswith((";", "#", "[")):
        return None
    return s.split("=", 1)[0].strip()


def with_value(line, value):
    """The line with its value replaced, keeping the key and the spacing around "=" as written."""
    left, right = line.split("=", 1)
    return f"{left}={right[:len(right) - len(right.lstrip())]}{value}"


def get_values(path, section, keys):
    """{key: value} for the keys found in [section] (names matched case-insensitively, the returned key spelled as
    asked). A key set more than once counts its last value. A missing file reads as empty; other read errors raise."""
    wanted = {k.lower(): k for k in keys}
    found = {}
    in_sec = False
    for line in IniText(path).lines:
        name = section_name(line)
        if name is not None:
            in_sec = name.lower() == section.lower()
            continue
        key = key_of(line) if in_sec else None
        if key is not None and key.lower() in wanted:
            found[wanted[key.lower()]] = line.split("=", 1)[1].strip()
    return found


def set_values(path, section, values):
    """Set keys in [section] (names matched case-insensitively). A key that is in the section more than once is set
    everywhere, so whichever copy the game reads has the value. Missing keys go after the last key of the first
    [section]; a missing section goes at the end of the file. Returns True if the file changed."""
    ini = IniText(path)
    before = list(ini.lines)
    wanted = {k.lower(): (k, str(v)) for k, v in values.items()}
    seen = set()
    insert_at = None            # after the first [section]'s header or its last key line
    in_sec = in_first = False
    for i, line in enumerate(ini.lines):
        name = section_name(line)
        if name is not None:
            in_sec = name.lower() == section.lower()
            in_first = in_sec and insert_at is None
            if in_first:
                insert_at = i + 1
            continue
        key = key_of(line) if in_sec else None
        if key is None:
            continue
        if in_first:
            insert_at = i + 1
        if key.lower() in wanted:
            seen.add(key.lower())
            ini.lines[i] = with_value(line, wanted[key.lower()][1])
    missing = [f"{k}={v}" for low, (k, v) in wanted.items() if low not in seen]
    if insert_at is not None:
        ini.lines[insert_at:insert_at] = missing
    elif missing:
        if ini.lines and ini.lines[-1].strip():
            ini.lines.append("")
        ini.lines += [f"[{section}]"] + missing
    if ini.raw and ini.lines == before:
        return False
    ini.save()
    return True
