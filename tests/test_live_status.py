import unittest

import live_status as ls


class Summarize(unittest.TestCase):
    def test_ocr_dumps_are_hidden(self):
        self.assertIsNone(ls.summarize("INFO", "UI words: ['a', 'b']"))
        self.assertIsNone(ls.summarize("INFO", ""))

    def test_rules_rewrite_chatty_lines(self):
        self.assertEqual(ls.summarize("INFO", "World Activity panel: blah. Full panel: [x]"),
                         "Checking World Activity Panel")
        self.assertEqual(ls.summarize("INFO", "Event list read (3 rows) words: x"), "Reading the event list (3 rows)")

    def test_raw_tails_are_cut_and_long_lines_shortened(self):
        self.assertEqual(ls.summarize("INFO", "Joining event. OCR words: ['x']"), "Joining event")
        long = ls.summarize("INFO", "x" * (ls.MAX_LEN + 50))
        self.assertEqual(len(long), ls.MAX_LEN)
        self.assertTrue(long.endswith("…"))
