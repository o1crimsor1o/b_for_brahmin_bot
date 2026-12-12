"""
The emote wheel as the bot drives it: the learned wheel map, the wheel driver and its way to the game, parking the
mouse where it hovers over nothing, and the Control Panel's scan request. Split out of testmain.py (the scan and
saying an emote stay there: they first walk out of whatever is on screen).
"""
import os
import paths
import time


import scrap_vision as sv   # scrap / workbench menu reading (shared with the Scrap Bot)
import emote_wheel as ew    # the emote wheel: which emotes the player owns, and picking one by mouse wheel
from game import grab_frame, inputs, invalidate_frame, logger, resource_path


EMOTE_SCAN_REQUEST = paths.state("emote_scan_request.json")   # the Control Panel's "Scan emote wheel" button writes this


# The loaded WheelMap and shipped signatures (None until first used), and when testmain last tried a scan.
_wheel = {"map": None, "known": None, "last_try": 0.0}


def wheel_map():
    """The learned wheel, loaded on first use."""
    if _wheel["map"] is None:
        _wheel["map"] = ew.WheelMap.load(paths.state_dir())
    return _wheel["map"]


def park_mouse_top_left():
    """Emote wheel open: cursor to the game window's top-left corner, so it hovers over no emote (a hovered emote
    steals the selection). Relative pushes move the game's own cursor."""
    try:
        for _ in range(8):
            inputs.move_mouse(-80, -80)
            time.sleep(0.02)
    except Exception as e:
        logger.warning(f"Could not park the mouse: {e}")


def park_mouse_for_social_menu():
    """Social menu just opened: cursor to the top-left corner of the game window, so it can't sit on a friend's row
    (a hovered row takes the selection and can hide the friend's name / icon the bot reads). Never raises."""
    try:
        park_mouse_top_left()
    except Exception as e:
        logger.warning(f"Could not move the mouse out of the social menu's way: {e}")


class _WheelIO:
    """emote_wheel.Driver's way to the game."""
    @staticmethod
    def key(name, hold=0.08):
        """Tap a key."""
        inputs.press(name, hold)

    @staticmethod
    def scroll(clicks):
        """Turn the mouse wheel, + = up."""
        inputs.scroll(clicks)

    @staticmethod
    def click():
        """Left click where the cursor is."""
        inputs.left_click()

    # Moves the cursor off the wheel, where it would steal the selection.
    park = staticmethod(park_mouse_top_left)

    @staticmethod
    def frame():
        """A fresh screenshot as an RGB array: the shared frame would show the wheel as it was."""
        invalidate_frame()
        return sv.to_frame(grab_frame())

    # Waits and log lines, replaceable by a simulated wheel.
    sleep = staticmethod(time.sleep)
    log = staticmethod(logger.info)


def wheel_driver():
    """A Driver for the game, on the learned wheel."""
    if _wheel["known"] is None:
        _wheel["known"] = ew.known_signatures(resource_path)
    return ew.Driver(_WheelIO(), wheel_map(), known=_wheel["known"])


def emote_scan_requested():
    """True if the Control Panel's Scan button was pressed and no scan has dealt with it yet."""
    return os.path.exists(EMOTE_SCAN_REQUEST)
