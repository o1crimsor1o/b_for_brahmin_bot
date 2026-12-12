"""
Unit tests. Run from the repo root with the bot's Python:

    runtime/venv/bin/python -m unittest discover -s tests -t .

src/ goes on sys.path, and the state folder is a fresh temp dir so no test ever reads or writes real data.
"""
import atexit
import os
import shutil
import sys
import tempfile

# The bot's modules import each other by plain name, so src/ itself goes on the path.
SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)
# The throwaway state folder, removed when the tests end.
_HOME = tempfile.mkdtemp(prefix="brahmin-tests-")
os.environ["BRAHMIN_HOME"] = _HOME
atexit.register(shutil.rmtree, _HOME, ignore_errors=True)
