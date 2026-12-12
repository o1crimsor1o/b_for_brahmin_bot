"""When the bot gives up on errors that keep coming (testmain.StepFailures)."""
import unittest

import testmain


class StepFailures(unittest.TestCase):
    """Counting errors in a row."""
    def test_gives_up_only_after_the_limit_in_a_row(self):
        """A success starts the count again, and only a new kind of error gets a traceback."""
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

    def test_the_report_names_the_rule(self):
        """The log says which step rule failed."""
        from bot_state import S
        old = S.step_rule
        self.addCleanup(setattr, S, "step_rule", old)
        S.step_rule = "fast travel"
        with self.assertLogs(testmain.logger, "ERROR") as logs:
            testmain.StepFailures().failed(ValueError("x"))
        self.assertIn("step() (fast travel)", logs.output[0])
