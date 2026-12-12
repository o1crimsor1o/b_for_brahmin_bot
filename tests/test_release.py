"""The text edits of the release tool (tools/release.py); its git steps aren't run."""
import importlib.util
import os
import unittest

# tools/ isn't a package: the script is loaded from its path.
_spec = importlib.util.spec_from_file_location(
    "release", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "release.py"))
release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release)

# A changelog with something to release.
CHANGELOG = """# Changelog

## Unreleased

### Fixed
- Something.

## 2.3 - 2026-11-27

- Older.
"""


class Release(unittest.TestCase):
    """Version, title and changelog edits."""
    def test_version_bump(self):
        """The VERSION line is found and replaced."""
        text = '"""doc"""\nVERSION = "2.3"\n'
        self.assertEqual(release.current_version(text), "2.3")
        self.assertEqual(release.current_version(release.bump_version_text(text, "2.4")), "2.4")

    def test_start_here_title_and_underline(self):
        """The title gets the new version, its underline the new length, and a wrong old version raises."""
        text = "B FOR BRAHMIN BOT v2.3 - LINUX - START HERE\n=======================================\n\nbody\n"
        out = release.bump_start_here(text, "2.3", "2.10")
        title, rule = out.split("\n")[:2]
        self.assertEqual(title, "B FOR BRAHMIN BOT v2.10 - LINUX - START HERE")
        self.assertEqual(len(rule), len(title))
        with self.assertRaises(release.ReleaseError):
            release.bump_start_here(text, "9.9", "10.0")

    def test_unreleased_becomes_the_version(self):
        """"## Unreleased" becomes the dated version; older entries stay."""
        out = release.close_unreleased(CHANGELOG, "2.4", "2026-12-01")
        self.assertIn("## 2.4 - 2026-12-01\n\n### Fixed\n- Something.", out)
        self.assertNotIn("Unreleased", out)
        self.assertIn("## 2.3 - 2026-11-27", out)

    def test_unreleased_must_exist_and_have_entries(self):
        """A missing or empty section stops the release."""
        with self.assertRaises(release.ReleaseError):
            release.close_unreleased("# Changelog\n\n## 2.3 - x\n- a\n", "2.4", "d")
        with self.assertRaises(release.ReleaseError):
            release.close_unreleased("# Changelog\n\n## Unreleased\n\n## 2.3 - x\n- a\n", "2.4", "d")

    def test_versions_compare_numerically(self):
        """2.10 is newer than 2.9."""
        self.assertLess(release.version_key("2.9"), release.version_key("2.10"))
