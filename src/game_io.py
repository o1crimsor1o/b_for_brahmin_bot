"""
The bot's only way into the game: screenshots, keys and the mouse. Presses wait while the bot is paused (F7);
releases always go through, so a paused bot never leaves a key held.

    game_io.screenshot(region)          # PIL image, region = (left, top, width, height) in game coordinates
    game_io.key(scan, down, extended)   # one key, by set-1 scan code (press.SCAN_CODES)
    game_io.button(desktop.LEFT, down)  # one mouse button
    game_io.move(dx, dy)                # relative mouse move
    game_io.wheel(clicks)               # wheel notches, positive = up
"""
from PIL import Image

import desktop
import pause_control


def screenshot(region=None):
    pause_control.wait_if_paused()
    return Image.fromarray(desktop.grab(tuple(int(v) for v in region) if region else None))


def key(scan, down, extended=False):
    pause_control.gate(release=not down)
    desktop.key(scan, down, extended)


def button(n, down):
    pause_control.gate(release=not down)
    desktop.button(n, down)


def move(dx, dy):
    pause_control.gate(release=False)
    desktop.move_rel(dx, dy)


def wheel(clicks):
    pause_control.gate(release=False)
    desktop.wheel(clicks)
