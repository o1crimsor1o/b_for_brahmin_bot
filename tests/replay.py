"""
Screen-reading tests without the game: a frame (a 1280x800 picture of the game) stands in for the window, so the
bot's own detectors (icon search, map check, Pay Caps box, workbench menu) run on it exactly as on a capture.

    class MyTest(ReplayCase):
        def test_x(self):
            self.show(self.frame_with(("icons/ok.png", 600, 300)))
            self.assertTrue(game.find_icon_positions("icons/ok.png"))

Frames come from two places: built here from the shipped icon templates (synthetic: proves the pipeline, not the
game), and real captures in tests/frames/ (see tests/frames/README.txt), which pin the detectors to the real game.
"""
import os
import unittest
from unittest import mock

import numpy as np
from PIL import Image

import desktop
import game
import paths

FRAME_W, FRAME_H = 1280, 800
FRAMES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "frames")


def blank(colour=(12, 12, 12)):
    return np.full((FRAME_H, FRAME_W, 3), colour, dtype=np.uint8)


def noise(seed=76):
    return np.random.default_rng(seed).integers(0, 256, (FRAME_H, FRAME_W, 3), dtype=np.uint8)


def load(path):
    return np.asarray(Image.open(path).convert("RGB"))


class ReplayCase(unittest.TestCase):
    """desktop.grab returns the frame shown last (cropped to the region asked for); the shared frame cache and
    team-panel lookups start fresh for every frame."""

    def setUp(self):
        self.frame = blank()
        patcher = mock.patch.object(desktop, "grab", self._grab)
        patcher.start()
        self.addCleanup(patcher.stop)
        game.invalidate_frame()

    def _grab(self, region=None):
        if not region:
            return self.frame.copy()
        left, top, w, h = (int(v) for v in region)
        return self.frame[top:top + h, left:left + w].copy()

    def show(self, frame):
        self.frame = np.ascontiguousarray(frame[:, :, :3])
        game.invalidate_frame()

    def frame_with(self, *icons, base=None):
        """base (blank) with each (icon path, left, top) pasted in at full strength."""
        f = blank() if base is None else base.copy()
        for icon, left, top in icons:
            im = load(paths.assets(icon))
            f[top:top + im.shape[0], left:left + im.shape[1]] = im
        return f
