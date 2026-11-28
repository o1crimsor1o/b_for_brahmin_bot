import unittest

import testmain


class StepFailures(unittest.TestCase):
    def test_gives_up_only_after_the_limit_in_a_row(self):
        f = testmain.StepFailures(limit=3)
        with self.assertLogs(testmain.logger, "ERROR") as logs:
            self.assertFalse(f.failed(ValueError("x")))
            self.assertFalse(f.failed(ValueError("x")))
            f.succeeded()
            self.assertFalse(f.failed(ValueError("x")))
            self.assertFalse(f.failed(KeyError("y")))
            self.assertTrue(f.failed(KeyError("y")))
        with_traceback = [r for r in logs.records if r.exc_info]
        self.assertEqual(len(with_traceback), 3)     # once per new kind; repeats are one line
