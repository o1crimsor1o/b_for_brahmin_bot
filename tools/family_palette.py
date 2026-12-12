#!/usr/bin/env python3
"""
Check that the other B for Brahmin apps still use this repo's Brahmin palette (src/theme.py is the reference).

    tools/family_palette.py           # compare every sibling checkout next to this repo

The apps are expected side by side in one folder (b_for_brahmin, b_for_brahmin_downloader, b_for_item_search). A
sibling that isn't checked out is skipped; a copy that can't be found in a sibling's file is reported, so a renamed
constant doesn't silently stop the check. Exit code 0 = every copy matches.
"""
import os
import re
import sys

# The repository; its sibling folders hold the other apps.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

# (repo, file, how to read it, {name in that file: key in theme.BRAHMIN})
CSS_ROLES = {"bg": "bg", "panel": "panel", "panel-hi": "panel_hi", "header": "header", "line": "line", "box": "box",
             "accent": "accent", "accent-hi": "accent_hi", "accent-dim": "accent_dim", "text": "text",
             "text-dim": "text_dim", "muted": "muted", "ink": "ink", "field": "field", "band": "band",
             "band-deep": "band_deep", "red": "red", "green": "green", "amber": "amber", "off": "off"}
WEB_THEME_ROLES = {"background": "bg", "surface": "panel", "raised": "panel_hi", "primary": "accent",
                   "accent": "accent", "text": "text", "muted": "text_dim", "border": "box", "danger": "red",
                   "success": "green", "warning": "amber", "on-primary": "ink"}
RUST_ROLES = {"BACKGROUND": "bg", "SURFACE": "panel", "RAISED": "panel_hi", "HEADER": "header", "BAND": "band",
              "FIELD": "field", "LINE": "line", "BOX": "box", "ACCENT": "accent", "ACCENT_HI": "accent_hi",
              "TEXT": "text", "TEXT_DIM": "text_dim", "INK": "ink", "DANGER": "red", "SUCCESS": "green",
              "WARNING": "amber"}
TUI_ROLES = {"ACCENT": "accent", "INK": "ink", "DIM": "text_dim", "BOX": "box"}
MANAGER_ORDER = ["bg", "panel", "panel_hi", "accent", "accent", "text", "text_dim", "box", "red", "green", "amber",
                 "ink"]   # theme.rs: background, surface, raised, primary, accent, text, muted, border, ... on_primary


def hex6(r, g, b):
    """"#RRGGBB" from three number literals as they appear in the source ("0x1F" or "31")."""
    return "#%02X%02X%02X" % (int(r, 0), int(g, 0), int(b, 0))


def css_block(text, selector):
    """{custom property: colour} of the first CSS rule with this selector ({} if there is none)."""
    m = re.search(re.escape(selector) + r"[^{]*\{([^}]*)\}", text)
    return dict((k, v.upper()) for k, v in re.findall(r"--([\w-]+):\s*(#[0-9A-Fa-f]{6})\s*;", m.group(1))) if m else {}


def rust_consts(text, pattern):
    """{constant: colour} for every match of a pattern with groups (name, r, g, b)."""
    return {name: hex6(*rgb) for name, *rgb in re.findall(pattern, text)}


def manager_theme(text):
    """The manager app's "brahmin" theme as {"index:key": colour}; its colours have no names, only an order."""
    m = re.search(r'theme\("brahmin", "Brahmin", \[(.*?)\]\)', text)
    if not m:
        return {}
    colors = [hex6(*rgb) for rgb in re.findall(r"c\((0x[0-9A-Fa-f]+), (0x[0-9A-Fa-f]+), (0x[0-9A-Fa-f]+)\)", m.group(1))]
    return {f"{index}:{key}": color for index, (key, color) in enumerate(zip(MANAGER_ORDER, colors))}


# (repo, file, reader, {name in that file: key in theme.BRAHMIN}) for every copy of the palette.
COPIES = [
    ("b_for_item_search", "ui/style.css", lambda t: css_block(t, ":root"), CSS_ROLES),
    ("b_for_item_search", "src-tauri/src/tui/render.rs",
     lambda t: rust_consts(t, r"const (\w+): Color = Color::Rgb\((0x\w+), (0x\w+), (0x\w+)\)"), TUI_ROLES),
    ("b_for_brahmin_downloader", "brahmin-core/src/palette.rs",
     lambda t: rust_consts(t, r"pub const (\w+): Rgb = \((0x\w+), (0x\w+), (0x\w+)\)"), RUST_ROLES),
    ("b_for_brahmin_downloader", "brahmin-core/assets/themes.css",
     lambda t: css_block(t, '[data-theme="brahmin"]'), WEB_THEME_ROLES),
    ("b_for_brahmin", "src/theme.rs", manager_theme, {f"{i}:{k}": k for i, k in enumerate(MANAGER_ORDER)}),
]


def problems(parent, reference):
    """Compare every copy under `parent` with `reference`. Returns (problem lines, number of files checked)."""
    found, checked = [], 0
    for repo, rel, read, roles in COPIES:
        path = os.path.join(parent, repo, rel)
        if not os.path.isdir(os.path.join(parent, repo)):
            continue
        if not os.path.isfile(path):
            found.append(f"{repo}/{rel}: file not found")
            continue
        with open(path, encoding="utf-8") as f:
            colors = read(f.read())
        checked += 1
        for name, key in roles.items():
            if name not in colors:
                found.append(f"{repo}/{rel}: {name} not found (expected {reference[key]})")
            elif colors[name] != reference[key].upper():
                found.append(f"{repo}/{rel}: {name} is {colors[name]}, theme.py {key} is {reference[key]}")
    return found, checked


def main():
    """Print the result and return the exit code."""
    import theme
    found, checked = problems(os.path.dirname(ROOT), theme.BRAHMIN)
    for line in found:
        print(line, file=sys.stderr)
    if not found:
        print(f"family palette: {checked} copies match" if checked else "family palette: no sibling checkouts")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
