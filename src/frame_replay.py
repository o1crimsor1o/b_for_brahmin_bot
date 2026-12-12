"""
A picture of the game stands in for the game window, so the bot's own screen readers run on it unchanged.
Used by the tests (tests/replay.py) and by the Control Panel's "save the screen for tests" (F8, capture.py).

    with frame_replay.showing(frame):        # frame: RGB array, the 1280x800 game window
        frame_replay.read_all()              # -> {"map_state": "closed", "caps_prompt_visible": False, ...}

Every screenshot goes through game_io.screenshot, so that is the one thing replaced: no X, no pause wait.
"""
import contextlib

import numpy as np
from PIL import Image

import game
import game_io

FRAME_SIZE = (1280, 800)     # the Bot Resolution every region and template assumes


def _map_state():
    """"open", "weak" or "closed": how surely the map is on the frame."""
    import testmain
    return testmain.map_state()[0]


def _caps_prompt_visible():
    """True if the Pay Caps? box is on the frame."""
    import map_screen
    return bool(map_screen.caps_prompt_visible())


def _workbench_menu():
    """"scrap menu", "workbench menu" or None."""
    import map_screen
    return map_screen.workbench_menu()


def _camp_label_found():
    """True if the map shows the player's own C.A.M.P. label."""
    import map_screen
    return bool(map_screen.camp_label_found())


def _head_hunt_on_screen():
    """True if the frame's words say a Head Hunt is running."""
    import testmain
    return bool(testmain.is_head_hunt(testmain.strip_team_labels(testmain.read_screen_words())))


def _social_tab():
    """The selected tab of the social menu, or None when it isn't open."""
    import social_menu
    return social_menu.selected_social_tab()


# What a frame can be checked for, by name (tests/frames/expected.json uses these names).
DETECTORS = {
    "map_state": _map_state,                       # "open" / "weak" / "closed"
    "caps_prompt_visible": _caps_prompt_visible,   # True / False
    "workbench_menu": _workbench_menu,             # "scrap menu" / "workbench menu" / None
    "camp_label_found": _camp_label_found,         # True / False
    "head_hunt_on_screen": _head_hunt_on_screen,   # True / False: the screen's words say a Head Hunt is on
    "social_tab": _social_tab,                     # "friends" / "team" / "public" / "recent" / None
}


@contextlib.contextmanager
def showing(frame):
    """game_io.screenshot returns (a crop of) `frame` while inside; the shared frame cache starts fresh."""
    frame = np.ascontiguousarray(np.asarray(frame)[:, :, :3])

    def screenshot(region=None):
        """Stands in for game_io.screenshot: a copy of `frame`, or of `region` in it."""
        if not region:
            return Image.fromarray(frame.copy())
        left, top, w, h = (int(v) for v in region)
        return Image.fromarray(frame[top:top + h, left:left + w].copy())

    real = game_io.screenshot
    game_io.screenshot = screenshot
    game.invalidate_frame()
    try:
        yield
    finally:
        game_io.screenshot = real
        game.invalidate_frame()


def read_all(names=None):
    """{detector name: what it reads on the frame being shown}; a detector that fails reads as its error."""
    out = {}
    for name in names or DETECTORS:
        try:
            out[name] = DETECTORS[name]()
        except Exception as e:
            out[name] = f"error: {e!r}"
    return out
