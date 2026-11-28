import json
import os
import sys

import capture
from tests import replay
from tests.helpers import TempStateCase

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import add_capture  # noqa: E402


class Save(TempStateCase):
    def test_saves_the_picture_and_what_the_bot_reads_on_it(self):
        frame = replay.with_icons(("icons/camp_slots.png", 900, 80))
        png, readings, problem = capture.save(frame, clock=lambda: 0)
        self.assertIsNone(problem)
        self.assertTrue(os.path.isfile(png))
        self.assertEqual(readings["map_state"], "open")
        self.assertIs(readings["caps_prompt_visible"], False)
        with open(png[:-4] + ".json", encoding="utf-8") as f:
            self.assertEqual(json.load(f)["readings"], readings)

    def test_another_size_keeps_the_picture_without_readings(self):
        png, readings, problem = capture.save(replay.blank()[:600, :1000], clock=lambda: 0)
        self.assertTrue(os.path.isfile(png))
        self.assertEqual(readings, {})
        self.assertIn("1000x600", problem)


class AddCapture(TempStateCase):
    def test_copies_the_picture_and_lists_its_readings(self):
        png, readings, _ = capture.save(replay.blank(), clock=lambda: 0)
        frames = os.path.join(self.tmp, "frames")
        os.makedirs(frames)
        self.write(os.path.join(frames, "expected.json"), "{}")
        name, added = add_capture.add(png, "blank_world", frames=frames)
        self.assertEqual(name, "blank_world.png")
        self.assertTrue(os.path.isfile(os.path.join(frames, name)))
        with open(os.path.join(frames, "expected.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"blank_world.png": readings})
        with self.assertRaises(SystemExit):
            add_capture.add(png, "blank_world", frames=frames)     # never listed twice
