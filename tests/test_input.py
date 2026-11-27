import sys
import types
import unittest
from unittest import mock

import numpy as np

import desktop
import game_io
import pause_control
import press


class FakeX11:
    """Records what would reach the X server."""

    def __init__(self):
        self.events = []

    def key(self, kc, down):
        self.events.append(("key", kc, bool(down)))

    def button(self, n, down):
        self.events.append(("button", n, bool(down)))

    def move_rel(self, dx, dy):
        self.events.append(("move", dx, dy))


class InputCase(unittest.TestCase):
    def setUp(self):
        self.x = FakeX11()
        patcher = mock.patch.object(desktop, "x11", self.x)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.inputs = press.InputSimulator()


class Keys(InputCase):
    def test_scan_code_is_evdev_plus_eight(self):
        self.inputs.press("W", 0)
        self.assertEqual(self.x.events, [("key", 0x11 + 8, True), ("key", 0x11 + 8, False)])

    def test_arrows_are_the_dedicated_keys_not_the_keypad(self):
        for name, evdev in (("up", 103), ("down", 108), ("left", 105), ("right", 106)):
            self.x.events.clear()
            self.inputs.arrow(name, 0)
            self.assertEqual(self.x.events, [("key", evdev + 8, True), ("key", evdev + 8, False)], name)

    def test_unknown_extended_code_sends_nothing(self):
        desktop.key(0x01, True, extended=True)
        self.assertEqual(self.x.events, [])

    def test_every_named_key_has_a_keycode(self):
        for name, scan in press.SCAN_CODES.items():
            self.assertGreater(desktop.keycode(scan), 8, name)


class Mouse(InputCase):
    def test_click_wheel_and_move(self):
        self.inputs.left_click(0)
        self.inputs.scroll(2)
        self.inputs.scroll(-1)
        self.inputs.scroll(0)
        self.inputs.move_mouse(-80, 60)
        self.inputs.move_mouse(0, 0)
        self.assertEqual(self.x.events, [("button", 1, True), ("button", 1, False),
                                         ("button", 4, True), ("button", 4, False),
                                         ("button", 4, True), ("button", 4, False),
                                         ("button", 5, True), ("button", 5, False),
                                         ("move", -80, 60)])


class PauseGate(InputCase):
    def test_presses_wait_while_paused_releases_never_do(self):
        waits = []
        with mock.patch.object(pause_control, "is_paused", return_value=True), \
                mock.patch.object(pause_control, "wait_if_paused", side_effect=lambda *a: waits.append(1)):
            game_io.key(0x11, False)
            game_io.button(desktop.LEFT, False)
            self.assertEqual(waits, [])
            game_io.key(0x11, True)
            game_io.button(desktop.LEFT, True)
            game_io.move(1, 1)
            game_io.wheel(1)
            self.assertEqual(len(waits), 4)

    def test_not_paused_nothing_waits(self):
        with mock.patch.object(pause_control, "is_paused", return_value=False), \
                mock.patch.object(pause_control, "wait_if_paused", side_effect=AssertionError("waited")):
            game_io.key(0x11, True)
        self.assertEqual(len(self.x.events), 1)


class Locate(unittest.TestCase):
    def test_finds_a_needle_where_it_is(self):
        rng = np.random.default_rng(1)
        hay = rng.integers(0, 255, (60, 80, 3), dtype=np.uint8)
        needle = hay[20:30, 40:55].copy()
        boxes = desktop.locate_all(needle, hay, confidence=0.99)
        self.assertEqual(boxes[0], desktop.Box(40, 20, 15, 10))
        self.assertEqual(desktop.center(boxes[0]), (47, 25))

    def test_no_match_is_an_empty_list_and_region_offsets_apply(self):
        rng = np.random.default_rng(2)
        hay = rng.integers(0, 255, (60, 80, 3), dtype=np.uint8)
        other = rng.integers(0, 255, (10, 10, 3), dtype=np.uint8)
        self.assertEqual(desktop.locate_all(other, hay, confidence=0.99), [])
        needle = hay[5:15, 5:15].copy()
        self.assertEqual(desktop.locate_all(needle, hay, confidence=0.99, region=(0, 0, 40, 40))[0][:2], (5, 5))

    def test_needle_bigger_than_haystack_raises(self):
        with self.assertRaises(ValueError):
            desktop.locate_all(np.zeros((10, 10, 3), np.uint8), np.zeros((5, 5, 3), np.uint8))


class WorkArea(unittest.TestCase):
    def test_point_off_screen_has_no_work_area(self):
        fake = types.SimpleNamespace(screen_size=lambda: (1920, 1080), work_area=lambda: (0, 32, 1920, 1080))
        with mock.patch.object(desktop, "x11", fake):
            self.assertEqual(desktop.work_area_at(100, 100), (0, 32, 1920, 1080))
            self.assertIsNone(desktop.work_area_at(3000, 100))


if __name__ == "__main__":
    unittest.main()
