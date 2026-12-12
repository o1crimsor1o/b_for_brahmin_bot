"""
Friend pictures: crops of a friend's row on the Friends list, used like +Homelander's images.

Stored as icons/friends/<name>_<slot>.png in the state folder (extra variants: <name>_<slot>_2.png, _3 ...), where
<name> is the friend's name in lowercase letters / digits only ("+Friend_Name" -> "friendname"). The UI writes them;
the bot reads them. +Homelander's built-in pictures ship in src/icons/.
"""
import os
import re

import paths

# Sub folder of the state folder.
ICON_SUBDIR = "icons/friends"

# (slot, label in the UI, what the crop should show). Same five kinds as +Homelander's images.
SLOTS = [
    ("online",             "Online",                  "Name (Online), row NOT selected"),
    ("online_selected",    "Online, selected",        "Name (Online), row selected (yellow)"),
    ("visiting",           "Visiting Private",        "Name (Visiting Private)"),
    ("in_server",          "In your server",          "Name alone, row NOT selected"),
    ("in_server_selected", "In your server, selected", "Name alone, row selected (yellow)"),
]
# Only their names.
SLOT_KEYS = [s[0] for s in SLOTS]

# +Homelander's crops are at most 225 x 30. Anything much bigger is a whole screenshot, which can never match.
MAX_W, MAX_H = 600, 80
MIN_W, MIN_H = 15, 8
# Picture files the pictures window takes.
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")


def norm(name):
    """A friend's name as a file name: lower case letters and digits only."""
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def friend_dir():
    """Where the pictures are saved."""
    return paths.state(*ICON_SUBDIR.split("/"))


def _pattern(name, slot):
    """Matches the file names of one friend's slot, every variant."""
    return re.compile(rf"{re.escape(norm(name))}_{slot}(_\d+)?\.png", re.IGNORECASE)


def slot_files(name, slot):
    """Absolute paths of the pictures saved for this friend and slot, first variant first."""
    d = friend_dir()
    if not norm(name) or not os.path.isdir(d):
        return []
    rx = _pattern(name, slot)
    files = sorted((f for f in os.listdir(d) if rx.fullmatch(f)),
                   key=lambda f: int(re.search(r"_(\d+)\.png$", f).group(1)) if re.search(r"_(\d+)\.png$", f) else 1)
    return [os.path.join(d, f) for f in files]


# +Homelander's own pictures (icons/homelander_*.png): the bot always uses them, the pictures window shows them.
BUILT_IN = {"homelander": {"online": "icons/homelander_online.png",
                           "online_selected": "icons/homelander_online_selected.png",
                           "visiting": "icons/homelander_visiting.png",
                           "in_server": "icons/homelander_in_server.png",
                           "in_server_selected": "icons/homelander_in_server_selected.png"}}


def built_in_file(name, slot):
    """Absolute path of a built-in picture for this friend and slot (only +Homelander has them), or None."""
    rel = BUILT_IN.get(norm(name), {}).get(slot)
    if not rel:
        return None
    path = paths.assets(*rel.split("/"))
    return path if os.path.isfile(path) else None


def shown_files(name, slot):
    """What the pictures window shows for a slot: the saved pictures, else the built-in one. ([paths], built_in)"""
    files = slot_files(name, slot)
    if files:
        return files, False
    b = built_in_file(name, slot)
    return ([b], True) if b else ([], False)


# _saved_index's cache: the folder's path and time, and the names found.
_index = {"stamp": None, "names": frozenset()}


def _saved_index():
    """The normalised names that have ANY saved picture, from ONE listing of the folder (redone when the folder
    changes). The Friends list asks per row: a listing + regex per friend and slot made 150 friends take seconds."""
    d = friend_dir()
    try:
        stamp = (d, os.stat(d).st_mtime_ns)
    except OSError:
        return frozenset()
    if _index["stamp"] != stamp:
        slots = "|".join(re.escape(s) for s in SLOT_KEYS)
        rx = re.compile(rf"(.+)_(?:{slots})(?:_\d+)?\.png", re.IGNORECASE)
        names = set()
        try:
            for f in os.listdir(d):
                m = rx.fullmatch(f)
                if m:
                    names.add(norm(m.group(1)))
        except OSError:
            pass
        _index["stamp"], _index["names"] = stamp, frozenset(names)
    return _index["names"]


def has_images(name):
    """True if this friend has any saved picture."""
    key = norm(name)
    return bool(key) and key in _saved_index()


def check_image(path):
    """(ok, message) for a file dropped into a slot."""
    if not os.path.isfile(path):
        return False, f"{os.path.basename(path)} is not a file."
    if not path.lower().endswith(IMAGE_EXTS):
        return False, f"{os.path.basename(path)} is not a picture (PNG, JPG, BMP)."
    try:
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
    except Exception:
        return False, f"{os.path.basename(path)} could not be opened as a picture."
    if w > MAX_W or h > MAX_H:
        return False, (f"{os.path.basename(path)} is {w}x{h}: that's a whole screenshot. Crop it to just the name "
                       f"row (like icons/homelander_online.png, 165x23).")
    if w < MIN_W or h < MIN_H:
        return False, f"{os.path.basename(path)} is only {w}x{h}: too small to match."
    return True, ""


def save_slot(name, slot, sources):
    """Replace this friend's pictures for one slot with `sources` (paths), saved as PNG under the standard names."""
    from PIL import Image
    d = friend_dir()
    os.makedirs(d, exist_ok=True)
    # read everything first: a source may be one of the files about to be replaced
    images = []
    for src in sources:
        with Image.open(src) as im:
            images.append(im.convert("RGB"))
    for old in slot_files(name, slot):
        os.remove(old)
    key = norm(name)
    for i, im in enumerate(images):
        suffix = "" if i == 0 else f"_{i + 1}"
        im.save(os.path.join(d, f"{key}_{slot}{suffix}.png"))
