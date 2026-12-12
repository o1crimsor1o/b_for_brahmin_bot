"""Log lines shortened for the panel's Current Action box (live_status)."""
import unittest

import live_status as ls


class Summarize(unittest.TestCase):
    """What summarize() shows, hides and cuts."""
    def test_ocr_dumps_are_hidden(self):
        """Raw OCR words and empty lines show nothing."""
        self.assertIsNone(ls.summarize("INFO", "UI words: ['a', 'b']"))
        self.assertIsNone(ls.summarize("INFO", ""))

    def test_rules_rewrite_chatty_lines(self):
        """Known long lines become short sentences."""
        self.assertEqual(ls.summarize("INFO", "World Activity panel: blah. Full panel: [x]"),
                         "Checking World Activity Panel")
        self.assertEqual(ls.summarize("INFO", "Event list read (3 rows) words: x"), "Reading the event list (3 rows)")

    def test_raw_tails_are_cut_and_long_lines_shortened(self):
        """OCR text at the end is dropped, and a long line ends in "…" at MAX_LEN."""
        self.assertEqual(ls.summarize("INFO", "Joining event. OCR words: ['x']"), "Joining event")
        long = ls.summarize("INFO", "x" * (ls.MAX_LEN + 50))
        self.assertEqual(len(long), ls.MAX_LEN)
        self.assertTrue(long.endswith("…"))
