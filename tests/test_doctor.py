import os
import unittest
from unittest import mock

import doctor


class Run(unittest.TestCase):
    def test_counts_failures_and_a_crashing_check_is_a_failure(self):
        lines = []
        checks = [("a", lambda: (doctor.OK, "fine")), ("b", lambda: (doctor.WARN, "hm")),
                  ("c", lambda: (doctor.FAIL, "bad")), ("d", lambda: 1 / 0)]
        self.assertEqual(doctor.run(checks, out=lines.append), 2)
        self.assertIn("[ OK ] a: fine", lines[0])
        self.assertIn("[FAIL] d: the check itself failed: ZeroDivisionError", lines[3])

    def test_every_check_returns_a_status_without_a_display(self):
        with mock.patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}):
            for title, fn in doctor.CHECKS:
                if title in ("Steam launch option", "Tesseract", "Fallout 76 install", "UniMap (Walk to a scrap bench)"):
                    continue                     # they look at this machine's Steam / Tesseract
                status, msg = fn()
                self.assertIn(status, (doctor.OK, doctor.WARN, doctor.FAIL), title)
                self.assertTrue(msg, title)

    def test_no_display_is_a_clear_failure(self):
        with mock.patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": "wayland-0"}):
            status, msg = doctor.display()
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("XWayland", msg)
