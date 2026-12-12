"""
"Save the screen for tests" (F8 in the Control Panel): when the bot misreads a screen, one key keeps that screen
and what the bot reads on it, so the misread can become a test.

    capture.save() -> (png path, readings, problem or None)

It writes captures/<time>.png (the game window) and captures/<time>.json (what every detector in frame_replay
reads on it) in the state folder. tools/add_capture.py copies one into tests/frames/ with those readings as the
expected values, for you to correct where the bot was wrong.

Detectors run on the saved picture itself (frame_replay.showing), not on a fresh look at the game, so the readings
belong to that exact picture, and a paused bot (F7) doesn't hold it up.
"""
import json
import os
import time

import numpy as np
from PIL import Image

import desktop
import frame_replay
import paths

# Folder inside the state folder that captures are saved in.
FOLDER = "captures"


def grab_game():
    """The whole game window as an RGB array, or None if the game window isn't there."""
    if not desktop.game_window():
        return None
    return np.asarray(desktop.grab(None))


def save(frame=None, clock=time.time):
    """Save `frame` (default: the game window now) and its readings. The readings need the Bot Resolution
    (1280x800); at any other size only the picture is saved and `problem` says why."""
    if frame is None:
        frame = grab_game()
        if frame is None:
            return None, {}, "The game window isn't open."
    frame = np.ascontiguousarray(np.asarray(frame)[:, :, :3])
    h, w = frame.shape[:2]
    problem = None
    readings = {}
    if (w, h) != frame_replay.FRAME_SIZE:
        problem = (f"The game is {w}x{h}, not the Bot Resolution {frame_replay.FRAME_SIZE[0]}x"
                   f"{frame_replay.FRAME_SIZE[1]} (F6): saved the picture only.")
    else:
        with frame_replay.showing(frame):
            readings = frame_replay.read_all()
    folder = paths.state(FOLDER)
    os.makedirs(folder, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(clock()))
    png = os.path.join(folder, f"{stamp}.png")
    Image.fromarray(frame).save(png)
    paths.write_atomic(os.path.join(folder, f"{stamp}.json"),
                       json.dumps({"size": [w, h], "readings": readings, "problem": problem}, indent=1))
    return png, readings, problem
