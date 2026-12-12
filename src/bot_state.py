"""
Everything the event bot remembers between steps, on one object: `S`.

    from bot_state import S
    S.team_check_pending = False

testmain sets every attribute's starting value at import (each where the module-level global used to be), so code
outside testmain reads and writes the same state through S instead of `tm.<name>`, and can live in its own module.
"""


class BotState:
    """A plain attribute bag: whatever testmain sets on it is the bot's memory.

    It declares no attributes itself, so each one is documented where testmain gives it its starting value. Only the
    bot process uses it, from one thread; the Control Panel never sees it.
    """
    def __repr__(self):
        """Lists the attribute names, not their values, so a log line stays short."""
        return f"BotState({', '.join(sorted(vars(self)))})"


# The one instance every module shares. Never rebind it: other modules hold a reference from `from bot_state import S`.
S = BotState()
