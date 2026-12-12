"""Quest tracker text that looks like the map's event list must not stop the bot."""
import os
import unittest
from unittest import mock

import game_io
import testmain as tm
from bot_state import S
from tests import replay
from tests.replay import ReplayCase

# A capture from such a run.
TRACKER = os.path.join(replay.FRAMES_DIR, "quest_tracker_head_hunts.png")


class MapTextGivesUp(unittest.TestCase):
    """The rule that waits for a map to finish drawing."""
    def setUp(self):
        """Every text counts as map-list text, and the streak starts at zero."""
        old = S.map_text_streak
        self.addCleanup(setattr, S, "map_text_streak", old)
        S.map_text_streak = 0
        p = mock.patch.object(tm, "map_list_words", lambda w: True)
        p.start()
        self.addCleanup(p.stop)

    def look(self, words=("event",)):
        """A StepLook that has read these words."""
        look = tm.StepLook()
        look.words = list(words)
        return look

    def test_waits_a_few_steps_for_the_map_then_carries_on(self):
        """After MAP_TEXT_MAX_STEPS the rule passes and the later rules get their turn."""
        results = [tm._rule_map_list_text(self.look()) for _ in range(tm.MAP_TEXT_MAX_STEPS + 2)]
        self.assertEqual(results[:tm.MAP_TEXT_MAX_STEPS], [True] * tm.MAP_TEXT_MAX_STEPS)
        self.assertTrue(all(r is tm.PASS for r in results[tm.MAP_TEXT_MAX_STEPS:]))

    def test_other_text_starts_the_count_again(self):
        """One step without such text gives the map its full wait again."""
        for _ in range(tm.MAP_TEXT_MAX_STEPS + 1):
            tm._rule_map_list_text(self.look())
        tm._rule_map_list_text(self.look(["nothing"]))
        self.assertIs(tm._rule_map_list_text(self.look()), True)


class QuestTrackerScreen(ReplayCase):
    """The capture from a run that looped on 'map list text' for minutes: the map is closed, the quest tracker
    says '... lurking near Head Hunts' and 'Bounty Hunting: Grunt Hunt'. The bot must open the map (M)."""

    def setUp(self):
        """Show the capture, with key presses, waits and the map opening faked."""
        super().setUp()
        if not os.path.exists(TRACKER):
            self.skipTest("capture not in tests/frames/")
        self.show(replay.load(TRACKER))
        self.open_map = mock.Mock(return_value=False)    # pressing M and waiting for the map: not on a still
        saved = {k: getattr(S, k) for k in ("team_check_pending", "startup_star_pending", "map_text_streak")}
        self.addCleanup(lambda: [setattr(S, k, v) for k, v in saved.items()])
        S.team_check_pending = S.startup_star_pending = False
        S.map_text_streak = 0
        for target, name, fake in ((game_io, "key", lambda *a, **k: None), (tm, "open_map", self.open_map),
                                   (tm, "switch_to_application", lambda *a, **k: True)):
            p = mock.patch.object(target, name, fake)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(tm.time, "sleep", lambda s: None)
        p.start()
        self.addCleanup(p.stop)

    def test_the_map_is_opened(self):
        """One step on the capture presses M."""
        tm.step()
        self.assertNotEqual(S.step_rule, "map list text")
        self.open_map.assert_called_once()
