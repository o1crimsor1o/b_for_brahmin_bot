#!/usr/bin/env python3
"""
Cut a release on the development branch, or tag it on main once the PR is merged.

    tools/release.py 2.4      # development: CHANGELOG "## Unreleased" -> "## 2.4 - <today>", bump the version in
                              # src/version.py and START HERE.txt, run tools/check.py, commit "Release 2.4"
    tools/release.py --tag    # after the PR is merged: tag origin/main as v<the version main has> and push the tag

Between the two: git push, open the PR development -> main, merge it with "Create a merge commit".
"""
import datetime
import os
import re
import subprocess
import sys

# The repository and the files that carry the version.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSION_FILE = os.path.join(ROOT, "src", "version.py")
START_HERE = os.path.join(ROOT, "START HERE.txt")
CHANGELOG = os.path.join(ROOT, "CHANGELOG.md")
# The version line of src/version.py.
VERSION_RX = re.compile(r'^VERSION = "([^"]+)"$', re.M)
# The CHANGELOG heading that collects changes until a release.
UNRELEASED = "## Unreleased"
# How START HERE.txt's title line starts.
TITLE_NAME = "B FOR BRAHMIN BOT"


class ReleaseError(Exception):
    """A release step can't go ahead; the message says why."""
    pass


def git(*args, capture=True):
    """Run git in the repository and return its output. Raises ReleaseError when it fails."""
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=capture, text=True)
    if r.returncode != 0:
        raise ReleaseError(f"git {' '.join(args)} failed: {(r.stderr or '').strip()}")
    return (r.stdout or "").strip()


def read(path):
    """A file's text."""
    with open(path, encoding="utf-8") as f:
        return f.read()


def write(path, text):
    """Replace a file's text."""
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def current_version(text=None):
    """The version in src/version.py, or in `text` (another commit's copy of it)."""
    m = VERSION_RX.search(read(VERSION_FILE) if text is None else text)
    if not m:
        raise ReleaseError(f"no VERSION = \"...\" line in {VERSION_FILE}")
    return m.group(1)


def version_key(v):
    """A version as a tuple of numbers, so 2.10 sorts after 2.9."""
    return tuple(int(x) for x in v.split("."))


def bump_version_text(text, new):
    """src/version.py's text with the new version."""
    out, n = VERSION_RX.subn(f'VERSION = "{new}"', text)
    if n != 1:
        raise ReleaseError("src/version.py must have exactly one VERSION line")
    return out


def bump_start_here(text, old, new):
    """START HERE.txt's text with the new version in its title, and the underline as long as the title."""
    title = f"{TITLE_NAME} v{old} - LINUX - START HERE"
    if title not in text:
        raise ReleaseError(f"START HERE.txt doesn't start with {title!r}")
    new_title = f"{TITLE_NAME} v{new} - LINUX - START HERE"
    lines = text.split("\n")
    lines[0] = new_title
    if len(lines) > 1 and set(lines[1]) == {"="}:
        lines[1] = "=" * len(new_title)
    return "\n".join(lines)


def close_unreleased(text, new, date):
    """Rename the CHANGELOG's '## Unreleased' section to '## <new> - <date>'; it must exist and say something."""
    m = re.search(rf"^{re.escape(UNRELEASED)}\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not m:
        raise ReleaseError(f"CHANGELOG.md has no '{UNRELEASED}' section: add the changes under one first")
    if not re.search(r"^\s*- \S", m.group(1), re.M):
        raise ReleaseError(f"CHANGELOG.md's '{UNRELEASED}' section has no entries")
    return text[:m.start()] + f"## {new} - {date}" + text[m.start() + len(UNRELEASED):]


def cut(new):
    """Make the release commit on development. Nothing is written unless every check passes; raises ReleaseError."""
    if not re.fullmatch(r"\d+(\.\d+)+", new):
        raise ReleaseError(f"{new!r} isn't a version like 2.4 or 2.4.1")
    if git("rev-parse", "--abbrev-ref", "HEAD") != "development":
        raise ReleaseError("cut releases on the development branch")
    if git("status", "--porcelain"):
        raise ReleaseError("the working tree has uncommitted changes")
    old = current_version()
    if version_key(new) <= version_key(old):
        raise ReleaseError(f"{new} isn't newer than {old}")
    date = datetime.date.today().isoformat()
    changes = {VERSION_FILE: bump_version_text(read(VERSION_FILE), new),
               START_HERE: bump_start_here(read(START_HERE), old, new),
               CHANGELOG: close_unreleased(read(CHANGELOG), new, date)}
    if subprocess.run([sys.executable, os.path.join(ROOT, "tools", "check.py")]).returncode != 0:
        raise ReleaseError("checks failed: nothing was changed")
    for path, text in changes.items():
        write(path, text)
    git("add", *changes)
    git("commit", "-q", "-m", f"Release {new}")
    print(f"Release {new} committed. Next: git push, open the PR development -> main, merge it with a merge commit,"
          f" then: tools/release.py --tag")


def tag():
    """Tag origin/main with the version it has and push the tag. Raises ReleaseError if that tag exists."""
    git("fetch", "-q", "origin", "--tags")
    version = current_version(git("show", "origin/main:src/version.py"))
    name = f"v{version}"
    if git("tag", "--list", name):
        raise ReleaseError(f"{name} already exists")
    git("tag", "-a", name, "-m", f"B for Brahmin Bot {version}", "origin/main")
    git("push", "-q", "origin", name)
    print(f"Tagged origin/main as {name}.")


def main(argv):
    """Run the command in argv and return the exit code."""
    try:
        if argv == ["--tag"]:
            tag()
        elif len(argv) == 1 and not argv[0].startswith("-"):
            cut(argv[0])
        else:
            print(__doc__.strip())
            return 2
    except ReleaseError as e:
        print(f"release: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
