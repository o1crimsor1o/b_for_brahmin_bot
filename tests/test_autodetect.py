import os

import autodetect
from tests.helpers import TempStateCase

VDF = '''"libraryfolders"
{
    "0" { "path" "/home/me/.local/share/Steam" }
    "1" { "path" "/mnt/games/SteamLibrary" }
}'''


class Autodetect(TempStateCase):
    def test_library_paths_from_vdf_install_first(self):
        libs = autodetect.steam_library_paths("/home/me/.steam/steam", vdf_text=VDF)
        self.assertEqual(libs[0], "/home/me/.steam/steam")
        self.assertIn("/mnt/games/SteamLibrary", libs)

    def test_exe_and_proton_documents_per_library(self):
        self.assertEqual(autodetect.exe_candidates(["/lib"]),
                         ["/lib/steamapps/common/Fallout76/Fallout76.exe"])
        docs = autodetect.proton_documents(["/lib"])
        self.assertIn("/lib/steamapps/compatdata/1151340/pfx/drive_c/users/steamuser/Documents", docs)

    def test_ini_candidates_prefer_gamepass_prefs_for_gamepass_exe(self):
        steam = autodetect.ini_candidates(["/d"])
        gp = autodetect.ini_candidates(["/d"], exe="/x/Project76_GamePass.exe")
        self.assertTrue(steam[0].endswith("Fallout76Prefs.ini"))
        self.assertTrue(gp[0].endswith("Project76Prefs.ini"))

    def test_tesseract_env_override_comes_first(self):
        c = autodetect.tesseract_candidates({"BRAHMIN_TESSERACT": "/opt/tess"})
        self.assertEqual(c[0], "/opt/tess")
        self.assertIn("/usr/bin/tesseract", c)
        self.assertEqual(len(c), len(set(c)))

    def test_pick_keeps_a_real_path_and_survives_a_failing_finder(self):
        real = self.write(os.path.join(self.tmp, "a.exe"), "")
        self.assertEqual(autodetect.pick(real, lambda: "/other"), real)
        self.assertEqual(autodetect.pick("/missing", lambda: "/found"), "/found")
        self.assertEqual(autodetect.pick("/missing", lambda: 1 / 0), "/missing")
