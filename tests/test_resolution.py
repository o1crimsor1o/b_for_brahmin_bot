"""Reading and writing resolutions as text (resolution)."""
import unittest

import resolution


class Parse(unittest.TestCase):
    """parse_res() and format_res()."""
    def test_round_trip(self):
        """A formatted size parses back, and text after it is ignored."""
        self.assertEqual(resolution.parse_res(resolution.format_res(1920, 1080)), (1920, 1080))
        self.assertEqual(resolution.parse_res("1280x800 (full screen)"), (1280, 800))

    def test_garbage_is_none(self):
        """Anything that isn't a size gives None."""
        for bad in ("", "wide", "1920 by 1080", None):
            self.assertIsNone(resolution.parse_res(bad))
