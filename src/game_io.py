"""
The bot's two ways into the game: one screenshot and one input event. Both wait while the bot is paused (F7).

    game_io.screenshot(region)     # PIL image, like pyautogui.screenshot(region=...), game-window coordinates
    game_io.send_input(INPUT)      # one SendInput struct (press.py builds them); XTest underneath (linux_compat)
"""
import ctypes

import linux_compat  # noqa: F401  (Linux: stand-ins for win32gui / win32api / SendInput / pyautogui)
import pause_control


def screenshot(region=None):
    pause_control.wait_if_paused()
    import pyautogui
    return pyautogui.screenshot(region=region) if region else pyautogui.screenshot()


def send_input(inp):
    pause_control.gate(inp)       # presses wait here while paused; releases always go through
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))
