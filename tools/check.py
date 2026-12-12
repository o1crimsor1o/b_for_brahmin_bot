#!/usr/bin/env python3
"""
Every check B for Brahmin Bot has, in one go: byte-compile, pyflakes, the documentation, the family palette, unit
tests. Exit code 0 = all passed. The documentation check fails on code without a docstring or comment
(tools/doc_coverage.py). The family palette check compares the sibling apps' copies of the Brahmin palette
(tools/family_palette.py).

    tools/check.py            # from anywhere in the repo
    tools/check.py --quick    # everything but the tests

Tests need the bot's packages: they run with runtime/venv (or runtime/env) when ./brahmin.sh has set one up, else
with the Python running this script. pyflakes runs as `python -m pyflakes` if installed, else through `uvx`.
"""
import os
import shutil
import subprocess
import sys

import doc_coverage

# The repository.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def python_for_tests():
    """The Python with the bot's packages: runtime/venv, runtime/env, else the one running this script."""
    for env in ("venv", "env"):
        p = os.path.join(ROOT, "runtime", env, "bin", "python")
        if os.access(p, os.X_OK):
            return p
    return sys.executable


def sources():
    """Every .py file of the repository, sorted."""
    out = []
    for folder in ("src", "tests", "tools", "launcher"):
        for dirpath, _dirs, files in os.walk(os.path.join(ROOT, folder)):
            out += [os.path.join(dirpath, f) for f in files if f.endswith(".py")]
    return sorted(out)


def compile_all(files):
    """Compile each file in memory (no .pyc written). Prints syntax errors; True if there are none."""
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
    """Run pyflakes on the files. True if it is clean, or not installed (said on stderr)."""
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
    """Run the whole test suite, with unclosed files as errors. True if it passes."""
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
    """Run tools/family_palette.py. True if every copy matches."""
    return subprocess.run([python_for_tests(), os.path.join(ROOT, "tools", "family_palette.py")]).returncode == 0


def main(argv):
    """Run the checks and return the exit code. All of them run even when one fails."""
    files = sources()
    steps = [("compile", lambda: compile_all(files)), ("pyflakes", lambda: pyflakes(files)),
             ("documentation", lambda: doc_coverage.check_files(files)), ("family palette", family_palette)]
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
