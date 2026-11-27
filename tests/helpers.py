import os
import shutil
import tempfile
import unittest


class TempStateCase(unittest.TestCase):
    """Each test gets its own empty state folder (BRAHMIN_HOME) and a scratch folder (self.tmp)."""

    def setUp(self):
        self._old_home = os.environ.get("BRAHMIN_HOME")
        self.home = tempfile.mkdtemp(prefix="brahmin-home-")
        self.tmp = tempfile.mkdtemp(prefix="brahmin-tmp-")
        os.environ["BRAHMIN_HOME"] = self.home

    def tearDown(self):
        os.environ["BRAHMIN_HOME"] = self._old_home or ""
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
