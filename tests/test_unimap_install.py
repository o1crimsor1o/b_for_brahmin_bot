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

    def test_linked_destination_is_left_alone(self):
        source = os.path.join(self.tmp, "pack")
        data = os.path.join(self.tmp, "Data")
        os.makedirs(data)
        outside = self.write(os.path.join(self.tmp, "outside"), "original")
        self.write(os.path.join(source, "UniMap.ba2"), "mod bytes")
        target = os.path.join(data, "UniMap.ba2")
        os.symlink(outside, target)
        with self.assertRaisesRegex(ValueError, "link or special file"):
            ui.copy_mod(source, data)
        self.assertEqual(self.read(outside), "original")
        self.assertTrue(os.path.islink(target))

    def test_only_unimap_archives_are_copied(self):
        source = os.path.join(self.tmp, "pack")
        data = os.path.join(self.tmp, "Data")
        self.write(os.path.join(source, "UniMap.ba2"), "mod bytes")
        self.write(os.path.join(source, "SeventySix - Interface.ba2"), "repacked")
        self.write(os.path.join(data, "SeventySix - Interface.ba2"), "game bytes")
        self.assertEqual(ui.copy_mod(source, data), ["UniMap.ba2"])
        self.assertEqual(self.read(os.path.join(data, "SeventySix - Interface.ba2")), "game bytes")

    def test_existing_player_edits_are_kept(self):
        source = os.path.join(self.tmp, "pack")
        data = os.path.join(self.tmp, "Data")
        for name in ("UniMap.ba2", "UniMapConfig.xml", "UniMap_Custom/map.txt"):
            self.write(os.path.join(source, name), "published")
            self.write(os.path.join(data, name), "local")
        ui.copy_mod(source, data)
        self.assertEqual(self.read(os.path.join(data, "UniMap.ba2")), "published")
        self.assertEqual(self.read(os.path.join(data, "UniMapConfig.xml")), "local")
        self.assertEqual(self.read(os.path.join(data, "UniMap_Custom/map.txt")), "local")
