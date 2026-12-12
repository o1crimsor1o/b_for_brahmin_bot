"""Friends pane: the names the bot follows.

  Star  = join first (the "+Homelander" role). Several can be starred; the higher one in the list wins.
  Heart = when no starred friend is online, join a hearted friend before anyone else.
  Key   = join them on a private server too (on unless clicked off).

    pane = FriendsPane(parent, friends, on_change=save_fn)
    pane.watch(lambda: bot_is_running())   # greys out / locks while this returns True
    pane.get_friends()                     # [{"name", "star", "heart", "private", "emotes", "follow"}, ...] for the bot

  Follow from Main Menu? (a Pip-Boy ON / OFF switch on the top starred friend's row): on the main menu the bot opens
  the social menu (Ctrl+Tab) and joins that friend if they're online, instead of PLAY / Adventure.

The rows are drawn on one canvas and redrawn whole (_build) after every change. FriendPicturesDialog, at the end, is
the window for a friend's Friends-list pictures.
"""
import os
import re
import time
import tkinter as tk
from tkinter import filedialog, ttk

import friend_icons
import friend_images
import friend_status
import log_once
import theme as T

# The list on a first run.
DEFAULT_FRIENDS = [{"name": "+Homelander", "star": True, "heart": False}]
MIN_NAME_CHARS = 3   # letters / digits, same rule as the bot

# Symbols drawn on a row; each one is a button.
STAR, HEART, UP, REMOVE, PICTURE, EMOTE = "\u2605", "\u2665", "\u25b2", "\u2715", "\u25a3", "\u263a"
PRIVATE = "\u26bf"      # a key: lit = joined on a private server too
# The live palette. set_palette updates it in place, so this stays current.
P = T.P
# This pane's colours by role, filled by _colors.
COLORS = {}


def _colors():   # rebuilt whenever the display colour changes
    """Fill COLORS from the palette. Runs again whenever the display colour changes."""
    COLORS.update({
        "row": P["field"], "row_hi": P["panel_hi"], "text": P["text"], "sub": P["text_dim"],
        "star_on": P["accent"], "heart_on": P["red"], "icon_off": T.mix(P["panel"], P["text_dim"], 0.35),
        "pic_on": P["score"], "private_on": P["amber"], "off_row": P["panel"], "off_text": P["off"],
    })


T.on_palette(_colors)
# Font for the symbols. Tk falls back to whatever installed font has them.
FONT_ICON = ("Segoe UI Symbol", 11)
LIST_HEIGHT = 150   # px; more friends than fit scroll
ICON_SHOWN = 22     # px; a friend's in-game icon (friend_icons/<name>.png, saved by the bot) next to the name
# Milliseconds between looks for icons the bot saved.
ICON_WATCH_MS = 2000
STATUS_ROLE = {"On Team": "green", "In Server": "green", "Online": "score", "Visiting Private": "accent",
               "Offline": "red"}   # same colours as Rabbit Status
STATUS_REDRAW_S = 30   # the "3m" after a status is redrawn this often


def _norm(name):
    """A name's letters and digits in lower case: how two names are compared."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


class FriendsPane(T.Panel):
    """The Friends box: an entry to add names, and the list with its buttons. See the module docstring for the API.

    self.friends is the list as shown, top first. Every change goes through _changed, which redraws and saves.
    """
    def __init__(self, master, friends=None, on_change=None, text="Friends", **kw):
        """friends=None shows DEFAULT_FRIENDS; an empty list stays empty. on_change(list) runs after every change."""
        super().__init__(master, text=text, padx=10, pady=8)
        self._bg = P["panel"]
        self.on_change = on_change
        self._enabled = True
        self._watch_fn = None
        self._watch_ms = 300
        src = DEFAULT_FRIENDS if friends is None else friends
        self.friends = [dict(name=str(f.get("name", "")), star=bool(f.get("star")), heart=bool(f.get("heart")),
                             private=f.get("private", True) is not False,
                             emotes=[str(e) for e in (f.get("emotes") or [])])
                        for f in src if f.get("name")]
        self.follow = any(f.get("follow") for f in src if isinstance(f, dict))   # Follow from Main Menu?

        body = self.body
        legend = tk.Frame(body, bg=self._bg)
        legend.pack(fill="x")
        tk.Label(legend, text=STAR, font=FONT_ICON, bg=self._bg, fg=COLORS["star_on"]).pack(side="left")
        T.note(legend, "join first, top wins").pack(side="left", padx=(2, 14))
        tk.Label(legend, text=HEART, font=FONT_ICON, bg=self._bg, fg=COLORS["heart_on"]).pack(side="left")
        T.note(legend, f"join if no {STAR} friend is online").pack(side="left", padx=(2, 14))
        tk.Label(legend, text=PRIVATE, font=FONT_ICON, bg=self._bg, fg=COLORS["private_on"]).pack(side="left")
        T.note(legend, "join on a private server too").pack(side="left", padx=(2, 0))
        self.hint = legend

        add = tk.Frame(body, bg=self._bg)
        add.pack(fill="x", pady=(6, 6))
        self.name_var = tk.StringVar()
        self.entry = T.Entry(add, textvariable=self.name_var)
        self.entry.pack(side="left", fill="x", expand=True, ipady=3)
        self.entry.bind("<Return>", lambda e: self.add())
        self.add_btn = T.Button(add, "Add friend", command=self.add, small=True, height=26)
        self.add_btn.pack(side="left", padx=(6, 0))
        self.pics_btn = T.Button(add, "Pictures", command=self.open_pictures, small=True, height=26)
        self.pics_btn.pack(side="left", padx=(4, 0))
        self._dialog = None

        holder = tk.Frame(body, bg=self._bg, highlightthickness=1, highlightbackground=P["box"])
        holder.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(holder, height=LIST_HEIGHT, bg=COLORS["row"], highlightthickness=0, bd=0)
        self.scroll = T.Scrollbar(holder, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scroll.set)
        self.scroll.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        # The rows are DRAWN on this canvas (not ~10 widgets per friend): resizing the window just slides the
        # right-hand buttons over, instead of moving and repainting dozens of little windows each step.
        self._drawn_w = None
        self._toggles = []
        self.canvas.bind("<Configure>", self._on_canvas_resize)
        T.bind_wheel(self.canvas, self._wheel)
        self._drag, self._rebuild_later, self._row_tops, self._row_h = None, False, [], 0
        self.canvas.bind("<ButtonPress-1>", self._drag_press, add="+")      # drag a row to reorder, like Event Priority
        self.canvas.bind("<B1-Motion>", self._drag_motion, add="+")
        self.canvas.bind("<ButtonRelease-1>", self._drag_release, add="+")
        self.canvas.bind("<Motion>", self._drag_hover, add="+")

        self.status = T.note(body, "")
        self.status.pack(fill="x", pady=(6, 0))
        self.statuses = {}       # normalised name -> what the bot last saw of them (friend_status.Board snapshot)
        self._built_at = 0.0
        self._icon_images = {}   # normalised name -> (mtime, PhotoImage): kept referenced so tk doesn't drop them
        self._icon_sig = None
        self._list_h = 0
        self._build()
        self.after(ICON_WATCH_MS, self._icon_poll)

    # ------------------------------------------------------------------ public
    def get_friends(self):
        """The list for the bot / config.json. "follow" rides on the top starred friend (the one it is about)."""
        out = [dict(f, follow=False) for f in self.friends]
        top = self.top_star()
        if top is not None:
            out[top]["follow"] = self.follow
        return out

    def top_star(self):
        """Index of the top starred friend (the one joined first), or None."""
        return next((i for i, f in enumerate(self.friends) if f["star"]), None)

    def set_follow(self, on):
        """Turn "Follow from Main Menu" on or off, as the switch does."""
        if not self._enabled:
            return
        self.follow = bool(on)
        top = self.top_star()
        name = self.friends[top]["name"] if top is not None else "the starred friend"
        self._changed(f"Follow from Main Menu {'ON' if self.follow else 'OFF'}: on the main menu the bot "
                      + (f"opens the social menu and joins {name} if he's online (else PLAY)."
                         if self.follow else "presses PLAY, Adventure."))

    def set_enabled(self, enabled):
        """Unlock the pane (True), or grey it out and lock it (False)."""
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        state = "normal" if enabled else "disabled"
        self.entry.config(state=state)
        self.add_btn.config(state=state)
        self.pics_btn.config(state=state)
        self.set_locked(not enabled)
        self.status.config(text="" if enabled else "Locked while the bot is running")
        self._build()

    def set_statuses(self, snapshot):
        """What the bot last saw of each friend (In Server / Online / Visiting Private / Offline / On Team, and how
        long ago), shown after each name like Rabbit Status. Redraws only when it changed."""
        snapshot = dict(snapshot or {})
        if snapshot != self.statuses:
            self.statuses = snapshot
            self._build()

    def watch(self, is_running, interval_ms=300):
        """Lock the pane while is_running() returns True, looking every `interval_ms`."""
        self._watch_fn = is_running
        self._watch_ms = interval_ms
        self._poll()

    def add(self):
        """Add the name typed in the entry, hearted. Says why not when it is too short or already listed."""
        if not self._enabled:
            return
        name = self.name_var.get().strip()
        if len(_norm(name)) < MIN_NAME_CHARS:
            self.status.config(text=f"Enter a name with at least {MIN_NAME_CHARS} letters or numbers.")
            return
        if any(_norm(f["name"]) == _norm(name) for f in self.friends):
            self.status.config(text=f"{name} is already on the list.")
            return
        self.friends.append({"name": name, "star": False, "heart": True, "private": True, "emotes": []})
        self.name_var.set("")
        self._changed(f"Added {name}. Click {STAR} to make them a join-first friend.")

    def open_pictures(self, name=None):
        """Open the window for a friend's Friends-list pictures."""
        if not self._enabled:
            return
        if self._dialog is not None and self._dialog.winfo_exists():
            self._dialog.lift()
            if name:
                self._dialog.load_friend(name)
            return
        if not name:
            typed = self.name_var.get().strip()
            starred = [f["name"] for f in self.friends if f["star"] and _norm(f["name"]) != "homelander"]
            name = typed or (starred[0] if starred else (self.friends[0]["name"] if self.friends else ""))
        self._dialog = FriendPicturesDialog(self, name, [f["name"] for f in self.friends], self._pictures_saved)

    def _pictures_saved(self, name):
        """The pictures window saved: add the friend, hearted, if they weren't on the list, and redraw."""
        if not any(_norm(f["name"]) == _norm(name) for f in self.friends):
            self.friends.append({"name": name, "star": False, "heart": True, "private": True, "emotes": []})
            if self.on_change:
                self.on_change(self.get_friends())
            self.name_var.set("")
        self._build()
        self.status.config(text=f"Saved pictures for {name}.")

    # ------------------------------------------------------------------ rows
    ROW_PAD = 2          # px above and below a row's tallest item
    SIDE_PAD = 4         # px from the list's edges

    def _on_canvas_resize(self, e):
        """Slide the right-hand buttons with the list's edge; the first event draws the list."""
        if self._drawn_w is None or self._drawn_w == e.width:
            if self._drawn_w is None:
                self._build()
            return
        self.canvas.move("right", e.width - self._drawn_w, 0)     # the right-hand buttons follow the edge
        self._drawn_w = e.width
        self._set_scrollregion()

    def _set_scrollregion(self):
        """Let the canvas scroll over exactly the rows drawn."""
        self.canvas.configure(scrollregion=(0, 0, max(1, self.canvas.winfo_width()), self._list_h))

    def _build(self):
        """Redraw every row. Put off until the drop while a row is being dragged."""
        import tkinter.font as tkfont
        if self._drag is not None and self._drag.get("live"):
            self._rebuild_later = True            # the icon / status polls must not wipe the list under the pointer
            return
        self._icon_sig = friend_icons.signature([f["name"] for f in self.friends])   # the icons this drawing shows
        c = self.canvas
        c.delete("all")
        for t in self._toggles:
            t.destroy()
        self._toggles = []
        on = self._enabled
        bg = COLORS["row"] if on else COLORS["off_row"]
        c.config(bg=bg)
        width = c.winfo_width() if c.winfo_ismapped() and c.winfo_width() > 1 else 300
        self._drawn_w = width
        if not self.friends:
            c.create_text(8, 8, text="No friends yet. Type a name above and press Add friend.", anchor="nw",
                          font=T.FONT["small"], fill=COLORS["sub"] if on else COLORS["off_text"])
            self._list_h = 30
            self._set_scrollregion()
            return
        f_icon = tkfont.Font(font=FONT_ICON)
        f_body, f_bold, f_btn = T.FONT["body"], T.FONT["body_b"], T.FONT["button_s"]
        row_h = max(f_icon.metrics("linespace"), f_bold.metrics("linespace"), ICON_SHOWN) + 2 * self.ROW_PAD
        y = 0
        self._row_tops, self._row_h = [], row_h
        for i, f in enumerate(self.friends):
            if i:
                c.create_line(6, y, 7680, y, fill=P["header"])          # the 1 px rule between rows
                y += 1
            self._row_tops.append(y)
            cy = y + row_h // 2
            # left: star, heart, the friend's in-game icon, the name
            x = self.SIDE_PAD
            x = self._glyph(i, "star", STAR, f["star"], COLORS["star_on"], lambda i=i: self._toggle(i, "star"),
                            x, cy, f_icon)
            x = self._glyph(i, "heart", HEART, f["heart"], COLORS["heart_on"],
                            lambda i=i: self._toggle(i, "heart"), x, cy, f_icon)
            x = self._glyph(i, "private", PRIVATE, f["private"], COLORS["private_on"],
                            lambda i=i: self._toggle(i, "private"), x, cy, f_icon)
            pic = self._friend_icon(f["name"], bg, on)
            if pic is not None:
                c.create_image(x + 4, cy, image=pic, anchor="w")
                x += 4 + ICON_SHOWN
            name_font = f_bold if f["star"] else f_body
            c.create_text(x + 6, cy, text=f["name"], anchor="w", font=name_font,
                          fill=COLORS["text"] if on else COLORS["off_text"])
            self._draw_status(f["name"], x + 6 + name_font.measure(f["name"]) + 10, cy, f_btn, T.FONT["small"])
            # right (they slide with the window's edge): remove, up, the follow switch, emote, pictures
            x = width - self.SIDE_PAD
            x = self._glyph(i, "remove", REMOVE, True, COLORS["sub"], lambda i=i: self._remove(i), x, cy, f_icon,
                            right=True)
            if i > 0:
                x = self._glyph(i, "up", UP, True, COLORS["sub"], lambda i=i: self._move_up(i), x, cy, f_icon,
                                right=True)
            if i == self.top_star():     # the Pip-Boy switch, left of the row's own buttons
                t = PipToggle(c, self.follow, self.set_follow, enabled=on)
                self._toggles.append(t)
                x -= 8
                c.create_window(x, cy, window=t, anchor="e", tags="right")
                x -= PipToggle.W + 6
                c.create_text(x, cy, text="FOLLOW FROM MAIN MENU?", anchor="e", font=f_btn, tags="right",
                              fill=COLORS["sub"] if on else COLORS["off_text"])
                x -= f_btn.measure("FOLLOW FROM MAIN MENU?") + 6
            pics = friend_images.has_images(f["name"])
            x = self._glyph(i, "emote", EMOTE, bool(f.get("emotes")), COLORS["star_on"],
                            lambda i=i: self.pick_emote(i), x, cy, f_icon, right=True)
            x = self._glyph(i, "pics", PICTURE, pics, COLORS["pic_on"],
                            lambda n=f["name"]: self.open_pictures(n), x, cy, f_icon, right=True)
            y += row_h
        self._list_h = y
        self._built_at = time.time()
        self._set_scrollregion()

    def _draw_status(self, name, x, cy, font, small):
        """[In Server] 3m after a friend's name: what the bot last saw of them, and how long ago. Nothing for a
        friend it hasn't looked at yet."""
        entry = self.statuses.get(_norm(name))
        text = friend_status.label(entry)
        if not text:
            return
        try:
            from rabbit_pane import colour
            fg = colour(STATUS_ROLE.get(text, "text"))
        except Exception:
            fg = COLORS["text"]
        c = self.canvas
        c.create_text(x, cy, text=f"[{text}]", anchor="w", font=font, fill=fg, tags="status")
        age = friend_status.age_text(entry.get("seen"))
        if age:
            c.create_text(x + font.measure(f"[{text}]") + 5, cy, text=age, anchor="w", font=small,
                          fill=COLORS["sub"], tags="status")

    def _glyph(self, i, key, glyph, active, color, command, x, cy, font, right=False):
        """One clickable symbol (star, heart, pictures ...) drawn on the list; returns the x after it (before it,
        for right=True). Same looks as before: 3 px each side, hover colour, hand cursor, dimmed when locked."""
        c = self.canvas
        on = self._enabled
        # stars, hearts and keys keep their colour while the bot runs (locked = not clickable, not greyed out)
        keep = key in ("star", "heart", "private")
        fg = (color if active else COLORS["icon_off"]) if (on or keep) else COLORS["off_text"]
        w = font.measure(glyph) + 6
        tag = f"btn_{i}_{key}"
        tags = (tag, "right") if right else (tag,)
        cx = x - w // 2 if right else x + w // 2
        item = c.create_text(cx, cy, text=glyph, font=font, fill=fg, tags=tags)
        c.tag_bind(tag, "<Button-1>", lambda e: command() if self._enabled else None)
        if on:
            hot = P["accent_hi"] if color == COLORS["sub"] else color
            c.tag_bind(tag, "<Enter>", lambda e: (c.itemconfigure(item, fill=hot), c.config(cursor="hand2")))
            c.tag_bind(tag, "<Leave>", lambda e: (c.itemconfigure(item, fill=fg), c.config(cursor="")))
        return x - w if right else x + w

    def _friend_icon(self, name, bg, enabled=True):
        """The friend's saved in-game icon as a small tk image, or None (none saved yet / unreadable)."""
        path = friend_icons.icon_path(name)
        if not path:
            return None
        try:
            mtime = os.path.getmtime(path)
            key = (_norm(name), enabled)
            have = self._icon_images.get(key)
            if have and have[0] == mtime:
                return have[1]
            from PIL import Image, ImageEnhance, ImageTk
            with Image.open(path) as im:
                im = im.convert("RGB").resize((ICON_SHOWN, ICON_SHOWN), Image.LANCZOS)
            if not enabled:     # locked while the bot runs: dimmed like the rest of the row
                im = ImageEnhance.Brightness(im).enhance(0.5)
            photo = ImageTk.PhotoImage(im, master=self)
            self._icon_images[key] = (mtime, photo)
            return photo
        except Exception:
            return None

    def _icon_poll(self):
        """The bot saves icons while it runs: redraw the rows when one appeared or changed."""
        try:
            if friend_icons.signature([f["name"] for f in self.friends]) != self._icon_sig:
                self._build()
            elif self.statuses and time.time() - self._built_at >= STATUS_REDRAW_S:
                self._build()      # the "how long ago" moves on
        except Exception:
            log_once.note(T.log, "friends-pane-poll", "Friends pane refresh failed", exc_info=True)
        try:
            self.after(ICON_WATCH_MS, self._icon_poll)
        except Exception:
            pass

    def pick_emote(self, i):
        """This friend's own greeting emote(s), from the learned emote wheel (none = heart, then robot)."""
        if not self._enabled:
            return
        from emote_pane import pick_emotes
        f = self.friends[i]

        def done(ids):
            """Save the emotes picked."""
            f["emotes"] = ids
            names = ", ".join(ids) if ids else "the default greeting"
            self._changed(f"{f['name']}: {names} when they join the team.")
        pick_emotes(self, f.get("emotes", []), f"{f['name']} joins the team: which emote?", done)

    def _toggle(self, i, key):
        """Flip one of friend `i`'s switches: "star", "heart" or "private"."""
        self.friends[i][key] = not self.friends[i][key]
        f = self.friends[i]
        what = {"star": "join first", "heart": "join if no starred friend is online",
                "private": "join on a private server too"}[key]
        self._changed(f"{f['name']}: {what} {'on' if f[key] else 'off'}.")

    # ------------------------------------------------------------------ drag and drop (like the Event Priority list)
    # Pixels the pointer must move before a press becomes a drag.
    DRAG_START_PX = 5

    def _on_button(self, x, y):
        """Is the point on a clickable symbol / the follow switch? Those keep their own click; the rest of a row drags."""
        c = self.canvas
        for item in c.find_overlapping(x - 1, y - 1, x + 1, y + 1):
            if c.type(item) == "window" or any(t.startswith("btn_") for t in c.gettags(item)):
                return True
        return False

    def _row_at(self, y):
        """Index of the row at canvas height `y`, or None."""
        for i, top in enumerate(self._row_tops):
            if top <= y < top + self._row_h + 1:
                return i
        return None

    def _drop_index(self, y):
        """Insertion slot 0..len for a pointer at canvas y: before the first row whose middle is below the pointer."""
        return sum(1 for top in self._row_tops if top + self._row_h / 2 < y)

    def _drag_hover(self, e):
        """Show the move cursor over the parts of a row that can be dragged."""
        if self._drag is not None or not self._enabled:
            return
        x, y = self.canvas.canvasx(e.x), self.canvas.canvasy(e.y)
        over_row = self._row_at(y) is not None and not self._on_button(x, y)
        self.canvas.config(cursor="fleur" if over_row else "")

    def _drag_press(self, e):
        """Remember the row pressed. It only becomes a drag once the pointer moves."""
        if not self._enabled:
            return
        x, y = self.canvas.canvasx(e.x), self.canvas.canvasy(e.y)
        i = self._row_at(y)
        if i is None or self._on_button(x, y):
            return
        self._drag = {"i": i, "y0": e.y, "live": False, "to": i}

    def _drag_motion(self, e):
        """Draw the line where the row would land, scrolling when the pointer is near an edge."""
        d = self._drag
        if d is None or not self._enabled:
            return
        c = self.canvas
        if not d["live"]:
            if abs(e.y - d["y0"]) < self.DRAG_START_PX:
                return
            d["live"] = True
            c.config(cursor="fleur")
            top = self._row_tops[d["i"]]
            c.create_rectangle(0, top, 7680, top + self._row_h, fill=P["accent_dim"], outline="", tags="dragrow")
            c.tag_lower("dragrow")                     # the row's own text stays on top of its highlight
        y = c.canvasy(e.y)
        d["to"] = self._drop_index(y)
        c.delete("dropline")
        if d["to"] not in (d["i"], d["i"] + 1):          # dropping there wouldn't move it: no line
            line_y = self._row_tops[d["to"]] - 1 if d["to"] < len(self._row_tops) else self._list_h
            c.create_line(0, line_y, 7680, line_y, fill=COLORS["star_on"], width=2, tags="dropline")
        if e.y < 14:                                     # near an edge: scroll along
            c.yview_scroll(-1, "units")
        elif e.y > c.winfo_height() - 14:
            c.yview_scroll(1, "units")

    def _drag_release(self, e):
        """Drop the row, then do the redraw that was put off, if any."""
        d, self._drag = self._drag, None
        if d is None:
            return
        self.canvas.delete("dropline", "dragrow")
        self.canvas.config(cursor="")
        src, dst = d["i"], d["to"]
        if d["live"] and self._enabled and dst not in (src, src + 1) and 0 <= src < len(self.friends):
            f = self.friends.pop(src)
            self.friends.insert(dst - 1 if dst > src else dst, f)
            self._rebuild_later = False
            self._changed(f"Moved {f['name']}.")
        elif self._rebuild_later:
            self._rebuild_later = False
            self._build()

    def _move_up(self, i):
        """Swap friend `i` with the one above."""
        self.friends[i - 1], self.friends[i] = self.friends[i], self.friends[i - 1]
        self._changed(f"Moved {self.friends[i - 1]['name']} up.")

    def _remove(self, i):
        """Take friend `i` off the list. Their saved pictures stay."""
        name = self.friends.pop(i)["name"]
        self._changed(f"Removed {name}.")

    def _changed(self, message):
        """Redraw, show `message` and hand the new list to on_change."""
        self._build()
        self.status.config(text=message)
        if self.on_change:
            self.on_change(self.get_friends())

    def _wheel(self, event):
        """Scroll the list with the mouse wheel."""
        self.canvas.yview_scroll(T.wheel_step(event), "units")

    def _poll(self):
        """Follow the function given to watch(). One that fails counts as "not running"."""
        if self._watch_fn is None:
            return
        try:
            running = bool(self._watch_fn())
        except Exception:
            running = False
        self.set_enabled(not running)
        self.after(self._watch_ms, self._poll)


class PipToggle(tk.Canvas):
    """
    An ON / OFF switch drawn like a Pip-Boy setting: two cells side by side, the chosen one lit as the
    selection bar (dark text on it), the other one dim. Click (or Space / Enter when focused) flips it.
    """
    # Size in pixels.
    W, H = 74, 20

    def __init__(self, master, value, command, enabled=True):
        """command(value) runs after every flip. It is built afresh with the row, so `enabled` never changes."""
        bg = master.cget("bg")
        super().__init__(master, width=self.W, height=self.H, bg=bg, highlightthickness=0, bd=0,
                         cursor="hand2" if enabled else "arrow", takefocus=enabled)
        self.value, self.command, self.enabled, self._hover = bool(value), command, enabled, False
        self.bind("<Button-1>", lambda e: self.flip())
        self.bind("<space>", lambda e: self.flip())
        self.bind("<Return>", lambda e: self.flip())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.draw()

    def _set_hover(self, on):
        """Brighten the switch under the pointer."""
        self._hover = on
        self.draw()

    def flip(self):
        """Switch over and tell the command."""
        if not self.enabled:
            return
        self.value = not self.value
        self.draw()
        if self.command:
            self.command(self.value)

    def draw(self):
        """Redraw both cells."""
        self.delete("all")
        w, h = self.W, self.H
        half = w // 2
        lit = P["accent_hi"] if self._hover else P["accent"]
        edge = (lit if self.enabled else P["off"])
        self.create_rectangle(0, 0, w - 1, h - 1, outline=edge, width=1)
        for k, (label, on) in enumerate((("OFF", not self.value), ("ON", self.value))):
            x0, x1 = 2 + k * half, half - 1 + k * half - (1 if k else 0)
            if on and self.enabled:
                self.create_rectangle(x0, 2, x1, h - 3, fill=lit, outline="")
                fg = P["ink"]
            elif on:
                self.create_rectangle(x0, 2, x1, h - 3, fill=P["off"], outline="")
                fg = P["off_panel"]
            else:
                fg = P["text_dim"] if self.enabled else P["off"]
            self.create_text((x0 + x1) // 2, h // 2, text=label, fill=fg, font=T.FONT["button_s"])


# ---------------------------------------------------------------------------- pictures window
class FriendPicturesDialog(tk.Toplevel):
    """
    Click a box to choose crops of a friend's row on the Friends list, one box per state. Confirm renames them
    to icons/friends/<name>_<state>.png, where the bot looks for them.
    """

    def __init__(self, pane, name, names, on_saved):
        """`name` is the friend to start with, `names` the ones offered, on_saved(name) runs after a Confirm that saved."""
        super().__init__(pane, bg=P["bg"])
        self.title("Friend pictures")
        self.transient(pane.winfo_toplevel())
        self.resizable(False, False)
        self.on_saved = on_saved
        self.pending = {}      # slot -> [absolute paths]
        self.dirty = set()
        self.built_in = set()  # slots showing +Homelander's own picture (nothing saved for it)
        self.loaded_name = None
        self._thumbs = []
        self.boxes = {}

        panel = T.Panel(self, "Friend pictures", padx=14, pady=12)
        panel.pack(fill="both", expand=True, padx=10, pady=10)
        top = panel.body
        row = tk.Frame(top, bg=P["panel"])
        row.pack(fill="x")
        T.label(row, "Friend", role="body_b").pack(side="left")
        self.name_var = tk.StringVar(value=name)
        self.combo = ttk.Combobox(row, textvariable=self.name_var, values=names, width=28, style="Brahmin.TCombobox",
                                  font=T.FONT["body"])
        self.combo.pack(side="left", padx=6)
        self.combo.bind("<<ComboboxSelected>>", lambda e: self.load_friend(self.name_var.get()))
        self.combo.bind("<Return>", lambda e: self.load_friend(self.name_var.get()))
        self.combo.bind("<FocusOut>", lambda e: self.load_friend(self.name_var.get()))

        T.note(top, wraplength=560, text=(
            "Click a box to choose a file. Each picture should be a tight "
            "crop of the friend's row on the Friends list, taken at Bot Resolution (1280x800), like the "
            "+Homelander pictures in the icons folder. Only the boxes you change are saved.")).pack(fill="x", pady=(8, 6))

        grid = tk.Frame(top, bg=P["panel"])
        grid.pack(fill="x")
        for i, (key, label, what) in enumerate(friend_images.SLOTS):
            cell = tk.Frame(grid, padx=4, pady=4, bg=P["panel"])
            cell.grid(row=i // 2, column=i % 2, sticky="nsew")
            head = tk.Frame(cell, bg=P["panel"])
            head.pack(fill="x")
            T.label(head, label, role="body_b", anchor="w").pack(side="left")
            clear = tk.Label(head, text=REMOVE, fg=COLORS["sub"], bg=P["panel"], cursor="hand2",
                             font=T.FONT["small"])
            clear.pack(side="right")
            clear.bind("<Button-1>", lambda e, k=key: self.clear_slot(k))
            box = tk.Label(cell, width=36, height=4, bg=P["field"], fg=COLORS["sub"], font=T.FONT["small"],
                           relief="flat", bd=0, highlightthickness=1, highlightbackground=P["accent_dim"],
                           cursor="hand2", justify="center")
            box.pack(fill="x")
            box._slot_key = key
            box.bind("<Button-1>", lambda e, k=key: self.choose(k))
            box.bind("<Enter>", lambda e, b=box: b.config(highlightbackground=P["accent"]))
            box.bind("<Leave>", lambda e, b=box: b.config(highlightbackground=P["accent_dim"]))
            T.note(cell, what).pack(fill="x")
            self.boxes[key] = box

        self.status = T.note(top, "", fg=P["red"], wraplength=560)
        self.status.pack(fill="x", pady=(6, 0))
        btns = tk.Frame(top, bg=P["panel"])
        btns.pack(fill="x", pady=(10, 0))
        T.Button(btns, "Confirm", command=self.confirm, kind="primary", key="Enter", width=130).pack(side="right")
        T.Button(btns, "Cancel", command=self.close, key="Tab", width=110).pack(side="right", padx=(0, 6))
        self.bind("<Escape>", lambda e: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)

        self._box_px = self._measure_box(self.boxes[friend_images.SLOT_KEYS[0]])
        self.load_friend(name, force=True)

    # ---------------------------------------------------------------- loading / showing
    def load_friend(self, name, force=False):
        """Switch to this friend. Pictures added but not saved stay (they go to the new name); the other boxes
        show what is already saved for that friend."""
        name = name.strip()
        if not force and _norm(name) == _norm(self.loaded_name or ""):
            return
        self.name_var.set(name)
        self.loaded_name = name
        for k in friend_images.SLOT_KEYS:
            if k not in self.dirty:
                files, built_in = friend_images.shown_files(name, k)
                self.pending[k] = files
                if built_in:
                    self.built_in.add(k)
                else:
                    self.built_in.discard(k)
            self._show(k)
        self._say("")

    def _measure_box(self, box):
        """The empty box's size in pixels, and what its picture area must be to keep exactly that size."""
        try:
            self.update_idletasks()
            w, h = box.winfo_reqwidth(), box.winfo_reqheight()
            probe = tk.PhotoImage(width=1, height=1)
            box.config(image=probe, compound="center", width=w, height=h)
            self.update_idletasks()
            dw, dh = box.winfo_reqwidth() - w, box.winfo_reqheight() - h
            box.config(image="", width=36, height=4)
            self._box_size = (w, h)
            return max(20, w - dw), max(10, h - dh)
        except Exception:
            return None

    def _empty(self, box):
        """Show a box's "Click to choose" text."""
        box.config(image="", text="Click to choose\na picture", compound="center", width=36,
                   height=4, fg=COLORS["sub"])

    def _show(self, key):
        """A box with pictures shows the first one, dimmed, with [Click to Replace] over it; the box keeps the
        size it has empty."""
        box, files = self.boxes[key], self.pending.get(key, [])
        if not files or not self._box_px:
            if files:
                box.config(image="", text=f"{os.path.basename(files[0])}", compound="center", width=36, height=4)
            else:
                self._empty(box)
            return
        try:
            from PIL import Image, ImageTk
            bw, bh = self._box_px
            with Image.open(files[0]) as im:
                im = im.convert("RGB")
            scale = min(2.0, (bw - 10) / im.width, (bh - 8) / im.height)
            im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))),
                           Image.NEAREST if scale >= 1 else Image.LANCZOS)
            dark = T._rgb(P["field"])
            field = Image.new("RGB", (bw, bh), dark)
            field.paste(Image.blend(im, Image.new("RGB", im.size, dark), 0.35),
                        ((bw - im.width) // 2, (bh - im.height) // 2))
            notes = []
            if len(files) > 1:
                notes.append(f"+{len(files) - 1} more")
            if key in self.dirty:
                notes.append("\u2022 not saved yet")
            elif key in self.built_in:
                notes.append("built in")
            text = "[Click to Replace]" + (f"\n{'   '.join(notes)}" if notes else "")
            # a dark plate across the middle so the prompt reads over any picture
            lines = text.count("\n") + 1
            ph = min(bh, lines * T.FONT["small"].metrics("linespace") + 6)
            pw = min(bw, max(T.FONT["small"].measure(t) for t in text.split("\n")) + 18)
            x0, y0 = (bw - pw) // 2, (bh - ph) // 2
            plate = field.crop((x0, y0, x0 + pw, y0 + ph))
            field.paste(Image.blend(plate, Image.new("RGB", plate.size, dark), 0.78), (x0, y0))
            photo = ImageTk.PhotoImage(field)
            self._thumbs.append(photo)
            box.config(image=photo, text=text, compound="center", width=bw, height=bh, fg=P["accent"])
            want = getattr(self, "_box_size", None)
            if want and not getattr(self, "_box_fixed", False):   # once: settle any pixel left over
                self._box_fixed = True
                self.update_idletasks()
                dw, dh = box.winfo_reqwidth() - want[0], box.winfo_reqheight() - want[1]
                if dw or dh:
                    self._box_px = (bw - dw, bh - dh)
                    for k in friend_images.SLOT_KEYS:
                        if self.pending.get(k):
                            self._show(k)
        except Exception:
            box.config(image="", text=f"{os.path.basename(files[0])}", compound="center", width=36, height=4)

    def _say(self, text, error=True):
        """Show a line under the boxes, in red for an error."""
        self.status.config(text=text, fg=P["red"] if error else COLORS["sub"])

    # ---------------------------------------------------------------- adding pictures
    def _add(self, key, paths):
        """Put picture files in a box, to be saved on Confirm. Ones that aren't usable are left out, with the reason
        shown.
        """
        good, problems = [], []
        for path in paths:
            ok, why = friend_images.check_image(path)
            (good if ok else problems).append(path if ok else why)
        if good:
            self.pending[key] = good
            self.dirty.add(key)
            self.built_in.discard(key)
            self._show(key)
        self._say(" ".join(problems))

    def choose(self, key):
        """Ask for the box's picture files."""
        paths = filedialog.askopenfilenames(parent=self, title="Choose picture(s)", filetypes=[
            ("Pictures", " ".join("*" + e for e in friend_images.IMAGE_EXTS)), ("All files", "*.*")])
        if paths:
            self._add(key, list(paths))

    def clear_slot(self, key):
        """Empty a box; its saved pictures are deleted on Confirm. A built-in picture can't be cleared."""
        if key in self.built_in:
            self._say("That is +Homelander's built-in picture: click it to add yours.", error=False)
            return
        if self.pending.get(key):
            self.pending[key] = []
            self.dirty.add(key)
            self._show(key)

    # ---------------------------------------------------------------- saving
    def confirm(self):
        """Save the boxes that changed under the friend's name, then close. Stays open and says why when it can't."""
        name = self.name_var.get().strip()
        self.load_friend(name)   # a name typed but not yet applied
        if not self.dirty:
            self._say("Nothing to save: add a picture to a box first.")
            return
        if len(_norm(name)) < MIN_NAME_CHARS:
            self._say(f"Enter the friend's name (at least {MIN_NAME_CHARS} letters or numbers).")
            return
        try:
            for key in self.dirty:
                friend_images.save_slot(name, key, self.pending[key])
        except Exception as e:
            self._say(f"Couldn't save the pictures: {e}")
            return
        self.dirty.clear()
        self.on_saved(name)
        self.close()

    def close(self):
        """Close without saving."""
        self.destroy()
