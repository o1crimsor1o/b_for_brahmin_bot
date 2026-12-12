"""
ASCII art for the launcher's terminal. Plain ASCII only, so it shows the same in every terminal and locale.

    console_art.happy_event_running()          # the two-headed brahmin, printed when Start event bot is pressed
    console_art.happy_event_running("SCRAP BOT RUNNING!")
"""
import sys

# The two-headed brahmin shown when a bot starts.
BRAHMIN_HEADS = r"""
       \\_                    _//      \\_                    _//
         \\__              __//          \\__              __//
            \\___      ___//                \\___      ___//
         .-.   \\_.--._//   .-.          .-.   \\_.--._//   .-.
        (   '--'        '--'   )        (   '--'        '--'   )
         '--.   ()    ()   .--'          '--.   ()    ()   .--'
             |              |                |              |
             |              |                |              |
              \   .----.   /                  \   .----.   /
               | ( o  o ) |                    | ( o  o ) |
                \ '----' /                      \ '----' /
                 '------'                        '------'
                    \                              /
                     \____________    ____________/
                                  |  |
"""

# The app's name in block letters.
BANNER = r"""
     ___    __           ___          _          _
    | _ )  / _|___ _ _  | _ )_ _ __ _| |_  _ __ (_)_ _
    | _ \ |  _/ _ \ '_| | _ \ '_/ _` | ' \| '  \| | ' \
    |___/ |_| \___/_|   |___/_| \__,_|_||_|_|_|_|_|_||_|
"""


def boxed(text, width=62):
    """`text` centred in a three-line frame `width` characters wide."""
    line = "+" + "=" * (width - 2) + "+"
    inner = f"*  *  *   {text}   *  *  *"
    return "\n".join([line, "|" + inner.center(width - 2) + "|", line])


def happy_event_running(text="HAPPY EVENT RUNNING!"):
    """Big friendly banner in the console. Never raises (no console = nothing happens)."""
    try:
        out = "\n".join([BRAHMIN_HEADS.rstrip("\n"), "", "    " + boxed(text).replace("\n", "\n    "), "",
                         "    The log of what the bot does scrolls below. F5 stops the bot.", ""])
        sys.stdout.write(out + "\n")
        sys.stdout.flush()
    except Exception:
        pass


if __name__ == "__main__":
    print(BANNER)
    happy_event_running()
