"""Finding Steam libraries, the game, its ini files and Tesseract (autodetect)."""
import os

import autodetect
from tests.helpers import TempStateCase

# A libraryfolders.vdf with the install's own library and one on another disk.
VDF = '''"libraryfolders"
{
    "0" { "path" "/home/me/.local/share/Steam" }
    "1" { "path" "/mnt/games/SteamLibrary" }
}'''


class Autodetect(TempStateCase):
    """Where autodetect looks, and in what order."""
    def test_library_paths_from_vdf_install_first(self):
        """The Steam install's own library comes before the ones its vdf lists."""
        libs = autodetect.steam_library_paths("/home/me/.steam/steam", vdf_text=VDF)
        self.assertEqual(libs[0], "/home/me/.steam/steam")
        self.assertIn("/mnt/games/SteamLibrary", libs)

    def test_exe_and_proton_documents_per_library(self):
        """Each library gives the game's exe path and its Proton prefix's Documents folder."""
        self.assertEqual(autodetect.exe_candidates(["/lib"]),
                         ["/lib/steamapps/common/Fallout76/Fallout76.exe"])
        docs = autodetect.proton_documents(["/lib"])
        self.assertIn("/lib/steamapps/compatdata/1151340/pfx/drive_c/users/steamuser/Documents", docs)

    def test_ini_candidates_prefer_gamepass_prefs_for_gamepass_exe(self):
        """The Game Pass exe looks for Project76Prefs.ini first, the Steam one for Fallout76Prefs.ini."""
        steam = autodetect.ini_candidates(["/d"])
        gp = autodetect.ini_candidates(["/d"], exe="/x/Project76_GamePass.exe")
        self.assertTrue(steam[0].endswith("Fallout76Prefs.ini"))
        self.assertTrue(gp[0].endswith("Project76Prefs.ini"))

    def test_tesseract_env_override_comes_first(self):
        """BRAHMIN_TESSERACT beats the system paths, and no path is listed twice."""
        c = autodetect.tesseract_candidates({"BRAHMIN_TESSERACT": "/opt/tess"})
        self.assertEqual(c[0], "/opt/tess")
        self.assertIn("/usr/bin/tesseract", c)
        self.assertEqual(len(c), len(set(c)))

    def test_pick_keeps_a_real_path_and_survives_a_failing_finder(self):
        """A path that exists is kept, a missing one is searched for, and a crashing search changes nothing."""
        real = self.write(os.path.join(self.tmp, "a.exe"), "")
        self.assertEqual(autodetect.pick(real, lambda: "/other"), real)
        self.assertEqual(autodetect.pick("/missing", lambda: "/found"), "/found")
        self.assertEqual(autodetect.pick("/missing", lambda: 1 / 0), "/missing")
