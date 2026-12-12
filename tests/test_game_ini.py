"""Editing the game's ini files (game_ini) without disturbing anything else in them."""
import json
import os
from unittest import mock

import game_ini
import settings
from tests.helpers import TempStateCase

# A prefs file with everything that is easy to lose: BOM, CRLF, a comment, mixed case.
PREFS = ("\ufeff[Display]\r\n"
         "; the player's note\r\n"
         "iSize H=1080\r\n"
         "iSize W=1920\r\n"
         "bFull Screen=1\r\n"
         "\r\n"
         "[General]\r\n"
         "sLanguage=en\r\n")


class SetValues(TempStateCase):
    """Changing values in a file."""
    def ini(self, raw):
        """Write a Fallout76Prefs.ini with these bytes."""
        p = os.path.join(self.tmp, "Fallout76Prefs.ini")
        with open(p, "wb") as f:
            f.write(raw)
        return p

    def raw(self, p):
        """The file's bytes."""
        with open(p, "rb") as f:
            return f.read()

    def test_changes_only_the_values_and_keeps_bom_crlf_case_and_comments(self):
        """Only the numbers change, even when the key is asked for in another case."""
        p = self.ini(PREFS.encode("utf-8"))
        self.assertTrue(game_ini.set_values(p, "Display", {"isize h": "800", "iSize W": "1280"}))
        self.assertEqual(self.raw(p).decode("utf-8"), PREFS.replace("1080", "800").replace("1920", "1280"))

    def test_missing_keys_go_after_the_sections_last_key(self):
        """A new key goes after the section's last one, not after the blank line."""
        p = self.ini(PREFS.encode("utf-8"))
        game_ini.set_values(p, "Display", {"bBorderless": "1"})
        lines = self.raw(p).decode("utf-8-sig").split("\r\n")
        self.assertEqual(lines[lines.index("bFull Screen=1") + 1], "bBorderless=1")

    def test_a_repeated_key_is_set_everywhere(self):
        """Every copy of a repeated key changes, since the game may read any of them."""
        p = self.ini(b"[Display]\niSize W=1920\n[Display]\niSize W=2560\n")
        game_ini.set_values(p, "Display", {"iSize W": 1280})
        self.assertEqual(self.raw(p), b"[Display]\niSize W=1280\n[Display]\niSize W=1280\n")

    def test_spacing_around_equals_is_kept(self):
        """"key = value" keeps its spaces."""
        p = self.ini(b"[Display]\niSize W = 1920\n")
        game_ini.set_values(p, "Display", {"iSize W": "1280"})
        self.assertEqual(self.raw(p), b"[Display]\niSize W = 1280\n")

    def test_missing_section_and_missing_file(self):
        """A missing section is added at the end, and a missing file is created with CRLF."""
        p = self.ini(b"[General]\nsLanguage=en\n")
        game_ini.set_values(p, "Display", {"iSize W": "1280"})
        self.assertEqual(self.raw(p), b"[General]\nsLanguage=en\n\n[Display]\niSize W=1280\n")
        new = os.path.join(self.tmp, "sub", "new.ini")
        self.assertTrue(game_ini.set_values(new, "Display", {"iSize W": "1280"}))
        self.assertEqual(self.raw(new), b"[Display]\r\niSize W=1280\r\n")   # a new file: Windows line endings

    def test_bytes_that_are_not_utf8_survive(self):
        """Bytes in another encoding are written back unchanged."""
        p = self.ini(b"[General]\nsPath=C:\\Caf\xe9\n[Display]\niSize W=1920\n")
        game_ini.set_values(p, "Display", {"iSize W": "1280"})
        self.assertEqual(self.raw(p), b"[General]\nsPath=C:\\Caf\xe9\n[Display]\niSize W=1280\n")

    def test_no_change_no_write_and_the_backup_is_the_original(self):
        """The backup is made once, from the original, and an edit that changes nothing writes nothing."""
        p = self.ini(PREFS.encode("utf-8"))
        self.assertTrue(game_ini.set_values(p, "Display", {"iSize W": "1280"}))
        self.assertTrue(game_ini.set_values(p, "Display", {"iSize W": "800"}))
        self.assertEqual(self.raw(p + ".brahminbak"), PREFS.encode("utf-8"))
        mtime = os.stat(p).st_mtime_ns
        self.assertFalse(game_ini.set_values(p, "Display", {"iSize W": "800"}))
        self.assertEqual(os.stat(p).st_mtime_ns, mtime)

    def test_a_symlinked_ini_stays_a_link(self):
        """The file a link points at is edited; the link stays."""
        real = self.ini(b"[Display]\niSize W=1920\n")
        link = os.path.join(self.tmp, "link.ini")
        os.symlink(real, link)
        game_ini.set_values(link, "Display", {"iSize W": "1280"})
        self.assertTrue(os.path.islink(link))
        self.assertEqual(self.raw(real), b"[Display]\niSize W=1280\n")

    def test_an_unreadable_ini_is_not_written_over(self):
        """An ini that can't be read raises and keeps its contents."""
        p = self.ini(b"[Display]\niSize W=1920\n")
        real_open = open

        def deny(path, mode="r", *a, **k):
            """open(), except that reading the ini is refused."""
            if path == p and "r" in mode:
                raise PermissionError("denied")
            return real_open(path, mode, *a, **k)
        with mock.patch("builtins.open", deny), self.assertRaises(PermissionError):
            game_ini.set_values(p, "Display", {"iSize W": "1280"})
        self.assertEqual(self.raw(p), b"[Display]\niSize W=1920\n")


class ResetIni(TempStateCase):
    """Putting the player's display settings back (settings.reset_ini)."""
    def test_writes_the_saved_display_settings_back(self):
        """The saved size and mode are written, and the rest of the file stays."""
        ini = os.path.join(self.tmp, "Fallout76Prefs.ini")
        with open(ini, "wb") as f:
            f.write(PREFS.encode("utf-8"))
        cfg = self.write(os.path.join(self.home, "config.json"), json.dumps({
            "ini_path": ini, "ini_settings": {"height": 1440, "width": 2560, "loc_x": 0, "loc_y": 0,
                                              "fullscreen": 1, "borderless": 0}}))
        with mock.patch.object(settings, "CACHE_FILE", cfg):
            settings.reset_ini()
        text = self.read(ini)
        for line in ("iSize H=1440", "iSize W=2560", "bFull Screen=1", "bBorderless=0", "; the player's note",
                     "sLanguage=en"):
            self.assertIn(line, text)

    def test_problems_are_logged_not_raised(self):
        """A missing ini is a warning, not a crash."""
        cfg = self.write(os.path.join(self.home, "config.json"), json.dumps({
            "ini_path": os.path.join(self.tmp, "gone.ini"), "ini_settings": [800, 1280, 0, 0, 0, 1]}))
        with mock.patch.object(settings, "CACHE_FILE", cfg), self.assertLogs(settings.log, "WARNING"):
            settings.reset_ini()


class WriteIniDisplay(TempStateCase):
    """The panel's own display settings writer (resolution.write_ini_display)."""
    def test_keeps_the_rest_of_the_file(self):
        """BOM, line endings and comments survive."""
        import resolution
        ini = os.path.join(self.tmp, "Fallout76Prefs.ini")
        with open(ini, "wb") as f:
            f.write(PREFS.encode("utf-8"))
        self.assertTrue(resolution.write_ini_display(ini, [800, 1280, 0, 0, 0, 1]))
        with open(ini, "rb") as f:
            raw = f.read()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf[Display]\r\n; the player's note\r\niSize H=800\r\n"))
        self.assertIn(b"bBorderless=1\r\n", raw)

    def test_a_missing_ini_is_not_created(self):
        """With no ini there it reports failure and creates nothing."""
        import resolution
        self.assertFalse(resolution.write_ini_display(os.path.join(self.tmp, "none.ini"), [800] * 6))


class GetValues(TempStateCase):
    """Reading values."""
    def test_reads_case_insensitively_through_bom_crlf_and_repeats(self):
        """Case doesn't matter, the last copy of a repeated key wins, and absent keys are left out."""
        p = os.path.join(self.tmp, "Fallout76Prefs.ini")
        with open(p, "wb") as f:
            f.write((PREFS + "[Display]\r\nisize w = 2560\r\n").encode("utf-8"))
        self.assertEqual(game_ini.get_values(p, "display", ["iSize H", "iSize W", "bBorderless"]),
                         {"iSize H": "1080", "iSize W": "2560"})

    def test_a_missing_file_reads_as_empty(self):
        """No file gives no values."""
        self.assertEqual(game_ini.get_values(os.path.join(self.tmp, "none.ini"), "Display", ["iSize W"]), {})
