import importlib.util
import os
import tempfile
import unittest

import theme as T

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("family_palette", os.path.join(ROOT, "tools", "family_palette.py"))
family_palette = importlib.util.module_from_spec(spec)
spec.loader.exec_module(family_palette)


def rgb(key):
    c = T.BRAHMIN[key]
    return ", ".join(f"0x{c[i:i + 2]}" for i in (1, 3, 5))


class FamilyPalette(unittest.TestCase):
    def sibling(self, parent, text):
        core = os.path.join(parent, "b_for_brahmin_downloader", "brahmin-core")
        css = "".join(f"  --{name}: {T.BRAHMIN[key]};\n" for name, key in family_palette.WEB_THEME_ROLES.items())
        for rel, content in (("src/palette.rs", text), ("assets/themes.css", f':root, [data-theme="brahmin"] {{\n{css}}}\n')):
            path = os.path.join(core, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)

    def palette_rs(self, **override):
        colors = {name: rgb(key) for name, key in family_palette.RUST_ROLES.items()}
        colors.update(override)
        return "".join(f"pub const {name}: Rgb = ({value});\n" for name, value in colors.items())

    def test_a_matching_copy_passes_and_missing_siblings_are_skipped(self):
        with tempfile.TemporaryDirectory() as parent:
            self.sibling(parent, self.palette_rs())
            self.assertEqual(family_palette.problems(parent, T.BRAHMIN), ([], 2))

    def test_a_drifted_or_renamed_color_is_reported(self):
        with tempfile.TemporaryDirectory() as parent:
            text = self.palette_rs(ACCENT="0x3F, 0xDC, 0xB0").replace("pub const BOX:", "pub const OUTLINE:")
            self.sibling(parent, text)
            found, _ = family_palette.problems(parent, T.BRAHMIN)
            self.assertTrue(any("ACCENT is #3FDCB0" in line for line in found), found)
            self.assertTrue(any("BOX not found" in line for line in found), found)
