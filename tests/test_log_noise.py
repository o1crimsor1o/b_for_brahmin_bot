"""The log stays readable: one scan per map read, OCR dumps at debug level, no false alarms while the game starts."""
import logging
import unittest
from unittest import mock

import game
import testmain as tm
from bot_state import S

# OCR words of a map listing Free Range.
WORDS = ["daily", "ops", "public", "events", "free", "range"]


class OneScanPerMapRead(unittest.TestCase):
    """scan_map()'s cache, with the panel read and icon search counted."""
    def setUp(self):
        """Start with an empty cache and fake the two expensive reads."""
        tm.clear_scan_cache()
        self.addCleanup(tm.clear_scan_cache)
        self.panel_reads = mock.Mock(return_value="public events\nfree range")
        self.icon_searches = mock.Mock(return_value=[(10, 10)])
        for name, fake in (("read_world_activity", self.panel_reads), ("find_map_icons", self.icon_searches)):
            p = mock.patch.object(tm, name, fake)
            p.start()
            self.addCleanup(p.stop)

    def scans_logged(self, *calls):
        """Run scan_map() for each (args, kwargs). Returns (results, number of "Map scan:" lines logged)."""
        with self.assertLogs(tm.logger, "INFO") as logs:
            results = [tm.scan_map(*a, **k) for a, k in calls]
        return results, sum("Map scan:" in r.getMessage() for r in logs.records)

    def test_the_same_words_are_scanned_once(self):
        """Asking again about one read gives the same answer with no new search or log line."""
        words = list(WORDS)
        (a, b, c), logged = self.scans_logged(((words,), {}), ((words,), {}), ((words,), {}))
        self.assertEqual(a, b)
        self.assertEqual(a, c)
        self.assertEqual((self.panel_reads.call_count, self.icon_searches.call_count, logged), (1, 1, 1))

    def test_a_repeat_gives_back_what_the_scan_set(self):
        """A cached answer also puts back the state the scan left on S."""
        words = list(WORDS)
        tm.scan_map(words)
        first = (S.last_seasonal_quoted_only, S.last_scan_seasonal_name, S.last_scan_name)
        S.last_scan_name = "something else"
        tm.scan_map(words)
        self.assertEqual((S.last_seasonal_quoted_only, S.last_scan_seasonal_name, S.last_scan_name), first)

    def test_new_words_a_cleared_cache_or_a_given_reading_scan_again(self):
        """A new read of the screen, a cleared cache, or a caller's own reading is never answered from the cache."""
        words = list(WORDS)
        tm.scan_map(words)
        tm.scan_map(list(WORDS))                 # equal, but a new read of the screen
        self.assertEqual(self.icon_searches.call_count, 2)
        words = list(WORDS)
        tm.scan_map(words)
        tm.clear_scan_cache()
        tm.scan_map(words)
        self.assertEqual(self.icon_searches.call_count, 4)
        tm.scan_map(words, daily=True)           # priority_check's own reading
        self.assertEqual(self.icon_searches.call_count, 4)
        self.assertEqual(self.panel_reads.call_count, 4)


class DumpsAreDebug(unittest.TestCase):
    """Raw screen text in the log."""
    def test_the_screen_words_are_not_in_the_log_file(self):
        """The words of every step are logged at debug level only."""
        look = tm.StepLook()
        look.words = ["&s", "§", "hgon"]
        with mock.patch.object(tm, "strip_team_labels", lambda w: w), self.assertLogs(tm.logger, "DEBUG") as logs:
            tm._rule_read_words(look)
        dumps = [r for r in logs.records if "hgon" in r.getMessage()]
        self.assertTrue(dumps)
        self.assertTrue(all(r.levelno == logging.DEBUG for r in dumps))


class StartingGame(unittest.TestCase):
    """Waiting for the game window."""
    def test_a_quiet_wait_for_the_window_warns_nobody(self):
        """While the game starts, a missing window is expected: no warning."""
        with mock.patch.object(game, "find_game_window", return_value=0), \
                mock.patch.object(game, "fo76running", return_value=True), \
                mock.patch.object(game.time, "sleep"), \
                mock.patch.object(game.pause_control, "wait_if_paused"), \
                self.assertNoLogs(game.logger, "WARNING"):
            self.assertFalse(game.switch_to_application(open_if_not_found=False, tries=1, quiet=True))

    def test_without_quiet_a_missing_window_is_still_an_error(self):
        """At any other time it is logged as an error."""
        with mock.patch.object(game, "find_game_window", return_value=0), \
                mock.patch.object(game, "fo76running", return_value=True), \
                mock.patch.object(game.time, "sleep"), \
                mock.patch.object(game.pause_control, "wait_if_paused"), \
                self.assertLogs(game.logger, "ERROR"):
            self.assertFalse(game.switch_to_application(open_if_not_found=False, tries=1))
