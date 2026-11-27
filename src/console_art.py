"""
ASCII art for the launcher's terminal. Plain ASCII only, so it shows the same in every terminal and locale.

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

BANNER = r"""
     ___    __           ___          _          _
    | _ )  / _|___ _ _  | _ )_ _ __ _| |_  _ __ (_)_ _
    | _ \ |  _/ _ \ '_| | _ \ '_/ _` | ' \| '  \| | ' \
    |___/ |_| \___/_|   |___/_| \__,_|_||_|_|_|_|_|_||_|
"""


def boxed(text, width=62):
    line = "+" + "=" * (width - 2) + "+"
    inner = f"*  *  *   {text}   *  *  *"
    return "\n".join([line, "|" + inner.center(width - 2) + "|", line])


def happy_event_running(text="HAPPY EVENT RUNNING!"):
    """Big friendly banner in the console. Never raises (no console = nothing happens)."""
    try:
        out = "\n".join([VAULT_DOOR.rstrip("\n"), "", "    " + boxed(text).replace("\n", "\n    "), "",
                         "    The log of what the bot does scrolls below. F5 stops the bot.", ""])
        sys.stdout.write(out + "\n")
        sys.stdout.flush()
    except Exception:
        pass


if __name__ == "__main__":
    print(BANNER)
    happy_event_running()
