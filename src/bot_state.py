"""
Everything the event bot remembers between steps, on one object: `S`.

    from bot_state import S
    S.team_check_pending = False

testmain sets every attribute's starting value at import (each where the module-level global used to be), so code
outside testmain reads and writes the same state through S instead of `tm.<name>`, and can live in its own module.
"""


class BotState:
    def __repr__(self):
        return f"BotState({', '.join(sorted(vars(self)))})"


S = BotState()
