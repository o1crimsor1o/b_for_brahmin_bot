"""Repeating failures are logged once per interval (log_once)."""
import logging
import unittest

import log_once


class Note(unittest.TestCase):
    """note() with a clock the test moves."""
    def setUp(self):
        """Forget earlier notes and start the clock."""
        log_once.forget()
        self.addCleanup(log_once.forget)
        self.log = logging.getLogger("test.log_once")
        self.now = 1000.0

    def note(self, key="k"):
        """One failure with this key, at most one line a minute."""
        return log_once.note(self.log, key, f"failed {key}", every=60, clock=lambda: self.now)

    def test_once_per_interval_per_key(self):
        """A repeat is silent until the interval is over; another key has its own interval."""
        with self.assertLogs(self.log) as logs:
            self.assertTrue(self.note())
            self.assertFalse(self.note())
            self.assertTrue(self.note("other"))
            self.now += 60
            self.assertTrue(self.note())
        self.assertEqual(len(logs.records), 3)

    def test_forget_logs_the_next_failure_again(self):
        """After forget() the next failure is news again."""
        with self.assertLogs(self.log):
            self.note()
            log_once.forget("k")
            self.assertTrue(self.note())
