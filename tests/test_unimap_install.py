import os

import unimap_install as ui
from tests.helpers import TempStateCase


class UpdateIni(TempStateCase):
    def ini(self, text=None):
        p = os.path.join(self.tmp, "Fallout76Custom.ini")
        if text is not None:
            with open(p, "wb") as f:
                f.write(text.encode("utf-8"))
        return p

    def test_creates_section_and_key(self):
        p = self.ini()
        self.assertTrue(ui.update_ini(p, names=["UniMap.ba2"]))
        self.assertIn("[Archive]", self.read(p))
        self.assertIn("sResourceArchive2List = UniMap.ba2", self.read(p))

    def test_keeps_other_mods_and_order_and_is_idempotent(self):
        p = self.ini("[Archive]\r\nsResourceArchive2List = Other.ba2, Second.ba2\r\n")
        self.assertTrue(ui.update_ini(p, names=["UniMap.ba2"]))
        with open(p, "rb") as f:
            raw = f.read().decode()
        self.assertIn("Other.ba2, Second.ba2, UniMap.ba2", raw)
        self.assertIn("\r\n", raw)                                  # line endings kept
        self.assertTrue(os.path.isfile(p + ".brahminbak"))
        self.assertFalse(ui.update_ini(p, names=["unimap.BA2"]))   # already there (case-insensitive)

    def test_tar_prefers_bsdtar(self):
        import shutil
        real = shutil.which
        try:
            shutil.which = lambda name: f"/usr/bin/{name}"
            self.assertEqual(ui._tar(), "/usr/bin/bsdtar")
        finally:
            shutil.which = real
