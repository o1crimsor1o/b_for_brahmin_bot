"""The order of testmain.STEP_RULES: the orders that matter, pinned."""
import unittest

import testmain

# Rule names, in order.
NAMES = [name for name, _ in testmain.STEP_RULES]

# (comes first, then this): the orders the rules' own comments explain
MUST_PRECEDE = [
    ("Pay Caps prompt", "OK popup"),             # Enter on the Pay Caps prompt would pay
    ("map", "read the screen"),                  # the map's own text names events and head hunts
    ("read the screen", "Challenges screen"),
    ("Challenges screen", "in an event"),        # its rows say "Event": not a running event
    ("respawn map", "main menu words"),          # its labels name main menu words
    ("C.A.M.P. SLOTS text", "open the map"),     # M would close the map that is open
    ("loading screen", "map list text"),         # loading tips carry event words
    ("loading screen", "in an event"),
    ("friend joined the team", "fast travel"),   # greet first, then the event logic
    ("fast travel", "Head Hunt"),                # a Head Hunt announcement can cancel a worse travel
    ("Your Party Favor", "seasonal event"),
    ("seasonal event", "Head Hunt"),             # seasonal events beat Head Hunts
    ("event completed", "Head Hunt"),            # the banner names the event: not "still in it"
    ("event completed", "in an event"),
    ("Head Hunt", "in an event"),                # a Head Hunt overrides every other event type
    ("+Homelander join", "+Homelander private"),  # reads the loading state the next rule uses
    ("Tab) CONTINUE text", "open the map"),
]


class Order(unittest.TestCase):
    """The list as a whole."""
    def test_names_are_unique(self):
        """Names identify rules in error reports."""
        self.assertEqual(len(NAMES), len(set(NAMES)))

    def test_the_game_window_first_and_an_unknown_screen_last(self):
        """Nothing runs without the game window, and something handles every screen."""
        self.assertEqual(NAMES[0], "game window")
        self.assertEqual(NAMES[-1], "unknown screen")

    def test_rules_that_must_come_first_do(self):
        """Every pair in MUST_PRECEDE is in that order."""
        for first, then in MUST_PRECEDE:
            with self.subTest(first=first, then=then):
                self.assertLess(NAMES.index(first), NAMES.index(then))


class LastRule(unittest.TestCase):
    """The catch-all."""
    def test_the_last_rule_always_handles_the_screen(self):
        """It never passes, so step() always has a result."""
        rule = dict(testmain.STEP_RULES)["unknown screen"]
        real = testmain.note_unknown_screen
        testmain.note_unknown_screen = lambda words: None
        try:
            look = testmain.StepLook()
            look.words = []
            self.assertIs(rule(look), True)
        finally:
            testmain.note_unknown_screen = real
