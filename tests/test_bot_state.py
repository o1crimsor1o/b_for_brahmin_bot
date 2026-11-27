import unittest

import testmain
from bot_state import S

STARTUP = ("team_check_pending", "startup_star_pending", "events_finished", "loading_ctx", "friends_config",
           "in_game_confirmed", "unknown_screen_count")


class State(unittest.TestCase):
    def test_testmain_sets_the_starting_state_on_S(self):
        for name in STARTUP:
            self.assertTrue(hasattr(S, name), name)

    def test_state_lives_only_on_S(self):
        for name in STARTUP:
            self.assertFalse(name in vars(testmain), f"testmain.{name} came back as a module global")
        self.assertIs(testmain.S, S)
