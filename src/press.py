"""Keys and mouse as the bot uses them, by name ("W", "ENTER", "up"), on top of game_io."""
import time

import desktop
import game_io

SCAN_CODES = {"ESC": 0x01, "1": 0x02, "2": 0x03, "3": 0x04, "4": 0x05, "5": 0x06, "6": 0x07, "7": 0x08, "8": 0x09,
              "9": 0x0A, "0": 0x0B, "MINUS": 0x0C, "EQUAL": 0x0D, "BACKSPACE": 0x0E, "TAB": 0x0F, "Q": 0x10,
              "W": 0x11, "E": 0x12, "R": 0x13, "T": 0x14, "Y": 0x15, "U": 0x16, "I": 0x17, "O": 0x18, "P": 0x19,
              "LEFT_BRACKET": 0x1A, "RIGHT_BRACKET": 0x1B, "ENTER": 0x1C, "LEFT_CTRL": 0x1D, "A": 0x1E, "S": 0x1F,
              "D": 0x20, "F": 0x21, "G": 0x22, "H": 0x23, "J": 0x24, "K": 0x25, "L": 0x26, "SEMICOLON": 0x27,
              "APOSTROPHE": 0x28, "GRAVE": 0x29, "LEFT_SHIFT": 0x2A, "BACKSLASH": 0x2B, "Z": 0x2C, "X": 0x2D,
              "C": 0x2E, "V": 0x2F, "B": 0x30, "N": 0x31, "M": 0x32, "COMMA": 0x33, "PERIOD": 0x34, "SLASH": 0x35,
              "RIGHT_SHIFT": 0x36, "NUM_ASTERISK": 0x37, "LEFT_ALT": 0x38, "SPACE": 0x39, "CAPS_LOCK": 0x3A,
              "F1": 0x3B, "F2": 0x3C, "F3": 0x3D, "F4": 0x3E, "F5": 0x3F, "F6": 0x40, "F7": 0x41, "F8": 0x42,
              "F9": 0x43, "F10": 0x44, "NUM_LOCK": 0x45, "SCROLL_LOCK": 0x46, "NUM_7": 0x47, "NUM_8": 0x48,
              "NUM_9": 0x49, "NUM_MINUS": 0x4A, "NUM_4": 0x4B, "NUM_5": 0x4C, "NUM_6": 0x4D, "NUM_PLUS": 0x4E,
              "NUM_1": 0x4F, "NUM_2": 0x50, "NUM_3": 0x51, "NUM_0": 0x52, "NUM_PERIOD": 0x53, "F11": 0x57,
              "F12": 0x58, "ARROWD": 0x50}
# The dedicated arrow keys: extended scan codes, never numpad 8 / 2 / 4 / 6 (NumLock-independent).
ARROWS = {"up": 0x48, "down": 0x50, "left": 0x4B, "right": 0x4D}


class InputSimulator:
    scan_codes = SCAN_CODES

    def press_key(self, scan, extended=False):
        game_io.key(scan, True, extended)

    def release_key(self, scan, extended=False):
        game_io.key(scan, False, extended)

    def press(self, key, hold):
        code = SCAN_CODES[key.upper()]
        self.press_key(code)
        time.sleep(hold)
        self.release_key(code)

    def arrow(self, key, hold=0.05):
        code = ARROWS[key.lower()]
        self.press_key(code, extended=True)
        time.sleep(hold)
        self.release_key(code, extended=True)

    def move_mouse(self, dx, dy):
        game_io.move(dx, dy)

    def scroll(self, clicks=-1):
        """Mouse wheel, in clicks (negative = down)."""
        game_io.wheel(clicks)

    def left_click(self, hold=0.06):
        game_io.button(desktop.LEFT, True)
        time.sleep(hold)
        game_io.button(desktop.LEFT, False)
