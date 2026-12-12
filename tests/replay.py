"""
Screen-reading tests without the game: a frame (a 1280x800 picture of the game) stands in for the window
(frame_replay.showing), so the bot's own detectors (icon search, map check, Pay Caps box, workbench menu) run on it
exactly as on a capture.

    class MyTest(ReplayCase):
        def test_x(self):
            self.show(self.frame_with(("icons/ok.png", 600, 300)))
            self.assertTrue(game.find_icon_positions("icons/ok.png"))

Frames come from two places: built here from the shipped icon templates (synthetic: proves the pipeline, not the
game), and real captures in tests/frames/ (see tests/frames/README.txt), which pin the detectors to the real game.
"""
import os
import unittest

import numpy as np
from PIL import Image

import frame_replay
import paths

# Size of the game window the bot expects, and where the real captures are.
FRAME_W, FRAME_H = frame_replay.FRAME_SIZE
FRAMES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "frames")


def blank(colour=(12, 12, 12)):
    """A frame of one colour."""
    return np.full((FRAME_H, FRAME_W, 3), colour, dtype=np.uint8)


def noise(seed=76):
    """A frame of random pixels, the same ones for the same seed."""
    return np.random.default_rng(seed).integers(0, 256, (FRAME_H, FRAME_W, 3), dtype=np.uint8)


def with_icons(*icons, base=None):
    """base (blank) with each (icon path, left, top) pasted in at full strength."""
    f = blank() if base is None else base.copy()
    for icon, left, top in icons:
        im = load(paths.assets(icon))
        f[top:top + im.shape[0], left:left + im.shape[1]] = im
    return f


def load(path):
    """A picture file as an RGB array."""
    return np.asarray(Image.open(path).convert("RGB"))


class ReplayCase(unittest.TestCase):
    """The frame shown last stands in for the game window (frame_replay.showing); a blank one to start."""

    def setUp(self):
        """Start every test on a blank frame."""
        self._showing = None
        self.show(blank())
        self.addCleanup(self._stop)

    def _stop(self):
        """Take the shown frame away, so the real window functions are back."""
        if self._showing is not None:
            self._showing.__exit__(None, None, None)
            self._showing = None

    def show(self, frame):
        """Make `frame` what the game window shows from now on."""
        self._stop()
        self.frame = np.ascontiguousarray(frame[:, :, :3])
        self._showing = frame_replay.showing(self.frame)
        self._showing.__enter__()

    def frame_with(self, *icons, base=None):
        """with_icons(), as a method."""
        return with_icons(*icons, base=base)
