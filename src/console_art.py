"""
ASCII art for the launcher's console (John76.exe paints it blue with yellow text). Plain ASCII only, so it shows the
same in every Windows console and code page.

    console_art.happy_event_running()          # printed when Start event bot is pressed
    console_art.happy_event_running("SCRAP BOT RUNNING!")
"""
import sys

VAULT_DOOR = r"""
                     _______________
              ______|               |______
             |                             |
          ___|      .---------------.      |___
         |        .'                 '.        |
         |___    /     .---------.     \    ___|
             |  |     |  J O H N  |     |  |
          ___|  |     |    7 6    |     |  |___
         |       \     '---------'     /       |
         |___     '.                 .'     ___|
             |      '---------------'      |
             |_______               _______|
                     |_____________|
"""

JOHN76 = r"""
          _  ___  _   _ _   _ _____  __
         | |/ _ \| | | | \ | |___  |/ /_
      _  | | | | | |_| |  \| |  / /| '_ \
     | |_| | |_| |  _  | |\  | / / | (_) |
      \___/ \___/|_| |_|_| \_|/_/   \___/
"""


def boxed(text, width=62):
    line = "+" + "=" * (width - 2) + "+"
    inner = f"*  *  *   {text}   *  *  *"
    return "\n".join([line, "|" + inner.center(width - 2) + "|", line])


def _title(text):
    try:
        import ctypes
        ctypes.windll.kernel32.SetConsoleTitleW(text)
    except Exception:
        pass


def happy_event_running(text="HAPPY EVENT RUNNING!"):
    """Big friendly banner in the console. Never raises (no console = nothing happens)."""
    try:
        out = "\n".join([VAULT_DOOR.rstrip("\n"), "", "    " + boxed(text).replace("\n", "\n    "), "",
                         "    The log of what the bot does scrolls below. F5 stops the bot.", ""])
        sys.stdout.write(out + "\n")
        sys.stdout.flush()
        _title(f"John76 - {text.title()}")
    except Exception:
        pass


if __name__ == "__main__":
    print(JOHN76)
    happy_event_running()
