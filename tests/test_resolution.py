import unittest

import resolution


class Parse(unittest.TestCase):
    def test_round_trip(self):
        self.assertEqual(resolution.parse_res(resolution.format_res(1920, 1080)), (1920, 1080))
        self.assertEqual(resolution.parse_res("1280x800 (full screen)"), (1280, 800))

    def test_garbage_is_none(self):
        for bad in ("", "wide", "1920 by 1080", None):
            self.assertIsNone(resolution.parse_res(bad))
