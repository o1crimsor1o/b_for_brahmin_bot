"""The bot's detectors on synthetic frames and on every real capture."""
import json
import os

import frame_replay
import game
import map_screen
import testmain
from tests import replay
from tests.replay import ReplayCase


class IconSearch(ReplayCase):
    """Finding one icon."""
    def test_finds_a_template_where_it_is(self):
        """The OK icon is found once, where it was pasted."""
        self.show(self.frame_with(("icons/ok.png", 600, 300)))
        (x, y), = game.find_icon_positions("icons/ok.png")
        self.assertTrue(600 <= x <= 680 and 300 <= y <= 360, (x, y))

    def test_finds_nothing_on_a_blank_or_noisy_screen(self):
        """No icon is found where there is none."""
        for frame in (replay.blank(), replay.noise()):
            self.show(frame)
            self.assertEqual(game.find_icon_positions("icons/ok.png"), [])


class MapState(ReplayCase):
    """Is the map open? (testmain.map_state)"""
    def test_closed_on_a_blank_screen(self):
        """Nothing on screen: closed."""
        self.assertEqual(testmain.map_state()[0], "closed")

    def test_the_camp_slots_label_alone_means_open(self):
        """The C.A.M.P. SLOTS label is proof by itself."""
        self.show(self.frame_with(("icons/camp_slots.png", 900, 80)))
        self.assertTrue(map_screen.camp_label_found())
        self.assertEqual(testmain.map_state()[0], "open")

    def test_one_icon_without_map_text_is_weak(self):
        """A single icon may be a false match, so it only counts as weak."""
        self.show(self.frame_with(("icons/scoreicon.png", 300, 300)))
        self.assertEqual(testmain.map_state()[0], "weak")

    def test_two_kinds_of_map_icon_mean_open(self):
        """Two different map icons together are proof."""
        self.show(self.frame_with(("icons/scoreicon.png", 300, 300), ("icons/lowresicon.png", 700, 450)))
        self.assertEqual(testmain.map_state()[0], "open")


class NothingOnBlank(ReplayCase):
    """Detectors that press keys when they fire."""
    def test_no_false_alarms_on_blank_or_noise(self):
        """Neither the Pay Caps prompt nor a workbench is seen where there is none."""
        for frame in (replay.blank(), replay.noise()):
            self.show(frame)
            self.assertFalse(map_screen.caps_prompt_visible())
            self.assertIsNone(map_screen.workbench_menu())


class RealFrames(ReplayCase):
    """Every capture listed in tests/frames/expected.json reads as listed."""

    def test_captures(self):
        """Run the listed detectors on each capture."""
        with open(os.path.join(replay.FRAMES_DIR, "expected.json"), encoding="utf-8") as f:
            expected = json.load(f)
        if not expected:
            self.skipTest("no real captures in tests/frames/ yet")
        for name, wants in expected.items():
            self.show(replay.load(os.path.join(replay.FRAMES_DIR, name)))
            for detector, want in wants.items():
                with self.subTest(frame=name, detector=detector):
                    self.assertEqual(frame_replay.DETECTORS[detector](), want)
