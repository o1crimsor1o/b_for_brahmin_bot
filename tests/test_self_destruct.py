"""The warning before the game is restarted: a paused bot never closes the game (self_destruct, game.game_unreachable)."""
import unittest
from unittest import mock

import game
import pause_control
import self_destruct


class Countdown(unittest.TestCase):
    """The countdown itself."""
    def test_a_paused_bot_gets_no_warning_window(self):
        """Already paused: no window opens."""
        with mock.patch.object(self_destruct, "_window") as window:
            self.assertEqual(self_destruct.countdown(30, paused=lambda: True), "paused")
        window.assert_not_called()

    def test_pausing_during_the_countdown_stops_it_without_tk(self):
        """Pausing stops it even when no window could be opened."""
        checks = iter([False, False, True])
        with mock.patch.object(self_destruct, "_window", side_effect=RuntimeError("no display")):
            answer = self_destruct.countdown(30, paused=lambda: next(checks), poll=0)
        self.assertEqual(answer, "paused")

    def test_without_a_pause_it_still_runs_out(self):
        """Otherwise it ends in a restart."""
        with mock.patch.object(self_destruct, "_window", side_effect=RuntimeError("no display")):
            self.assertEqual(self_destruct.countdown(0, poll=0), "restart")


class GameUnreachable(unittest.TestCase):
    """What the bot does when the game runs but its window can't be reached."""
    def setUp(self):
        """The game runs and isn't in front."""
        for name, value in (("fo76running", True), ("game_is_foreground", False)):
            patch = mock.patch.object(game, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_paused_bot_never_counts_down(self):
        """A pause is waited out, then the window is tried again."""
        with mock.patch.object(pause_control, "wait_if_paused", return_value=True), \
                mock.patch.object(self_destruct, "countdown") as countdown:
            self.assertTrue(game.game_unreachable())
        countdown.assert_not_called()

    def test_pausing_during_the_countdown_keeps_the_game(self):
        """Pausing in the middle keeps the game open."""
        with mock.patch.object(pause_control, "wait_if_paused", return_value=False) as wait, \
                mock.patch.object(self_destruct, "countdown", return_value="paused"):
            with self.assertLogs(game.logger, "INFO"):
                self.assertTrue(game.game_unreachable())
        self.assertEqual(wait.call_count, 2, "waits out the pause before trying the window again")

    def test_a_countdown_that_runs_out_still_restarts_the_game(self):
        """Nobody paused: the game is restarted."""
        with mock.patch.object(pause_control, "wait_if_paused", return_value=False), \
                mock.patch.object(self_destruct, "countdown", return_value="restart"):
            with self.assertLogs(game.logger, "INFO"):
                self.assertFalse(game.game_unreachable())
