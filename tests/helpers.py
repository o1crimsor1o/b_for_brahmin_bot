import os
import shutil
import tempfile
import unittest


class TempStateCase(unittest.TestCase):
    """Each test gets its own empty state folder (JOHN76_HOME) and a scratch folder (self.tmp)."""

    def setUp(self):
        self._old_home = os.environ.get("JOHN76_HOME")
        self.home = tempfile.mkdtemp(prefix="john76-home-")
        self.tmp = tempfile.mkdtemp(prefix="john76-tmp-")
        os.environ["JOHN76_HOME"] = self.home

    def tearDown(self):
        os.environ["JOHN76_HOME"] = self._old_home or ""
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()
