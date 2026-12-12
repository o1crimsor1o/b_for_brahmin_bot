"""The Scrap Bot's status file, read by the Control Panel (scrapbot.Status, read_status)."""
import os
from unittest import mock

import paths
import scrapbot
from tests.helpers import TempStateCase


class ScrapStatus(TempStateCase):
    """The file in a scratch state folder."""
    def test_round_trip_and_no_temp_file_left(self):
        """What is set is what is read, and no temp file stays."""
        self.assertEqual(scrapbot.read_status(), {})
        scrapbot.Status().set(state="scrapping", scrapped=3)
        st = scrapbot.read_status()
        self.assertEqual((st["state"], st["scrapped"]), ("scrapping", 3))
        self.assertEqual(os.listdir(os.path.dirname(paths.state(scrapbot.STATUS_FILE))), [scrapbot.STATUS_FILE])

    def test_a_failed_write_keeps_the_last_status(self):
        """A full disk is a warning, and the last status stays readable."""
        scrapbot.Status().set(state="scrapping")
        with mock.patch("os.replace", side_effect=OSError("disk full")), \
                self.assertLogs(scrapbot.logger, "WARNING"):
            scrapbot.Status().set(state="done")
        self.assertEqual(scrapbot.read_status()["state"], "scrapping")

    def test_a_damaged_file_reads_as_empty(self):
        """A damaged file is a warning and reads as empty."""
        self.write(paths.state(scrapbot.STATUS_FILE), '{"state": "scr')
        with self.assertLogs(scrapbot.logger, "WARNING"):
            self.assertEqual(scrapbot.read_status(), {})
