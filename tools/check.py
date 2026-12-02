#!/usr/bin/env python3
"""
Every check B for Brahmin Bot has, in one go: byte-compile, pyflakes, the family palette, unit tests. Exit code 0 =
all passed. The family palette check compares the sibling apps' copies of the Brahmin palette (tools/family_palette.py).

    tools/check.py            # from anywhere in the repo
    tools/check.py --quick    # compile + pyflakes only

Tests need the bot's packages: they run with runtime/venv (or runtime/env) when ./brahmin.sh has set one up, else
with the Python running this script. pyflakes runs as `python -m pyflakes` if installed, else through `uvx`.
"""
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def python_for_tests():
    for env in ("venv", "env"):
        p = os.path.join(ROOT, "runtime", env, "bin", "python")
        if os.access(p, os.X_OK):
            return p
    return sys.executable


def sources():
    out = []
    for folder in ("src", "tests", "tools", "launcher"):
        for dirpath, _dirs, files in os.walk(os.path.join(ROOT, folder)):
            out += [os.path.join(dirpath, f) for f in files if f.endswith(".py")]
    return sorted(out)


def compile_all(files):
    bad = 0
    for f in files:
        try:
            with open(f, "rb") as fh:
                compile(fh.read(), f, "exec")
        except SyntaxError as e:
            print(f"{f}:{e.lineno}: {e.msg}", file=sys.stderr)
            bad += 1
    return bad == 0


def pyflakes(files):
    py = python_for_tests()
    if subprocess.run([py, "-c", "import pyflakes"], capture_output=True).returncode == 0:
        cmd = [py, "-m", "pyflakes"]
    elif shutil.which("uvx"):
        cmd = ["uvx", "--quiet", "pyflakes"]
    else:
        print("pyflakes: not installed and no uvx; skipped (pip install pyflakes)", file=sys.stderr)
        return True
    return subprocess.run(cmd + files).returncode == 0


def unit_tests():
    py = python_for_tests()
    if subprocess.run([py, "-c", "import numpy, cv2, PIL"], capture_output=True).returncode != 0:
        print(f"tests: {py} doesn't have the bot's packages. Run ./brahmin.sh once (it sets up runtime/), or run "
              "this script with a Python that has requirements-linux.txt installed.", file=sys.stderr)
        return False
    r = subprocess.run([py, "-W", "error::ResourceWarning", "-m", "unittest", "discover", "-q", "-s", "tests",
                        "-t", "."], cwd=ROOT, capture_output=True, text=True)
    summary = [l for l in r.stderr.splitlines() if l.startswith(("Ran ", "OK", "FAILED"))]
    if r.returncode != 0:
        sys.stderr.write(r.stderr)
    else:
        print("tests:", " ".join(summary))
    return r.returncode == 0


def family_palette():
    return subprocess.run([python_for_tests(), os.path.join(ROOT, "tools", "family_palette.py")]).returncode == 0


def main(argv):
    files = sources()
    steps = [("compile", lambda: compile_all(files)), ("pyflakes", lambda: pyflakes(files)),
             ("family palette", family_palette)]
    if "--quick" not in argv:
        steps.append(("tests", unit_tests))
    failed = [name for name, step in steps if not step()]
    if failed:
        print(f"FAILED: {', '.join(failed)}", file=sys.stderr)
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
