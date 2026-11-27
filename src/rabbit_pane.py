"""
"Rabbit Status" in the Control Panel's command bar, between the Resolution and Stop bot buttons:

    Rabbit Status:
    ★ +Homelander  [Online] [Joining]

The starred friend (the one the bot chases), where he is, and what the bot is doing about it. The bot posts
("rabbit", name, presence, join) on its live queue (live_status.post_rabbit); this widget only draws them.

    presence: Online | Offline | Visiting Private | Unknown | (any other text, shown as it is: Private, Custom ...)
    join:     Joining | In Server | Elsewhere | Finding | Waiting | (any other text)

The colours are FIXED, the same in every display colour (like the S.C.O.R.E. badge's blue), each lifted just enough
to read on the panel: green = good news, red = away, gold = in progress / private, blue = elsewhere, dim = nothing
to do. The last status stays on
screen after the bot stops, and survives the window being rebuilt (the caller keeps it).
"""
import tkinter as tk

import theme as T

STAR = "★"
NAME_MAX = 16

# text (lowercase) -> colour role. Anything else reads as plain cream.
PRESENCE_ROLE = {"online": "green", "offline": "red", "visiting private": "gold", "private": "gold",
                 "custom": "gold", "unknown": "dim", "not running": "muted"}
JOIN_ROLE = {"joining": "gold", "in server": "green", "elsewhere": "blue", "finding": "cream",
             "waiting": "dim", "": "muted"}
FIXED = {"green": "#8BE05A", "red": "#FF6B57"}          # gold / blue come from the Vault-Tec colours


def role_of(table, text, default="cream"):
    return table.get(str(text or "").strip().lower(), default)


def colour(role):
    """The colour for a role, the same in every display colour, lifted to read on the window background."""
    P = T.P
    base = {"green": FIXED["green"], "red": FIXED["red"], "gold": T.VAULT_TEC["gold"],
            "blue": T.VAULT_TEC["blue"]}.get(role)
    if base:
        return T.lift(base, P["bg"], 4.5)
    return {"cream": P["cream"], "dim": P["cream_dim"], "muted": P["muted"]}.get(role, P["cream"])


def shorten(name, limit=NAME_MAX):
    name = str(name or "")
    return name if len(name) <= limit else name[:limit - 1] + "…"


class RabbitStatus(tk.Frame):
    def __init__(self, master, bg=None):
        bg = bg or T.P["bg"]
        super().__init__(master, bg=bg)
        self._bg = bg
        self.title = tk.Label(self, text="Rabbit Status:", font=T.FONT["small"], bg=bg, fg=T.P["cream_dim"],
                              anchor="w")
        self.title.pack(anchor="w")
        row = tk.Frame(self, bg=bg)
        row.pack(anchor="w")
        self.star = tk.Label(row, text=STAR, font=("Segoe UI Symbol", 11), bg=bg, fg=colour("gold"))
        self.star.pack(side="left")
        self.name = tk.Label(row, text="", font=T.FONT["body_b"], bg=bg, fg=T.P["cream"])
        self.name.pack(side="left", padx=(3, 8))
        self.presence = tk.Label(row, text="", font=T.FONT["body_b"], bg=bg, fg=T.P["cream_dim"])
        self.presence.pack(side="left")
        self.join = tk.Label(row, text="", font=T.FONT["body_b"], bg=bg, fg=T.P["cream_dim"])
        self.join.pack(side="left", padx=(6, 0))
        self.value = None
        self.set(None, "Not running", "")

    def set(self, name, presence, join):
        """name None = no starred friend. Redraws only when something changed."""
        value = (name, presence, join)
        if value == self.value:
            return
        self.value = value
        P = T.P
        if not name:
            self.star.config(fg=P["muted"])
            self.name.config(text="No starred friend", fg=P["cream_dim"])
            self.presence.config(text="")
            self.join.config(text="")
            return
        self.star.config(fg=colour("gold"))
        self.name.config(text=shorten(name), fg=P["cream"])
        self.presence.config(text=f"[{presence}]" if presence else "",
                             fg=colour(role_of(PRESENCE_ROLE, presence)))
        self.join.config(text=f"[{join}]" if join else "", fg=colour(role_of(JOIN_ROLE, join)))
