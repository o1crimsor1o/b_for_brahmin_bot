"""The palette stays readable in every colour the player can pick (theme)."""
import unittest

import theme as T

# (text colour, surface it is drawn on, minimum WCAG contrast)
READABLE = [("text", s, 7.0) for s in ("bg", "panel", "panel_hi", "header", "band", "field")] + \
           [("text_dim", s, 4.5) for s in ("bg", "panel", "panel_hi", "header")] + \
           [("ink", "accent", 7.0), ("ink", "accent_hi", 7.0), ("accent", "panel", 4.5), ("accent", "band", 4.5),
            ("accent", "header", 4.5), ("score", "panel", 4.5), ("score", "band", 4.5), ("muted", "panel", 3.0),
            ("off", "panel", 2.6)] + \
           [("box", s, 3.0) for s in ("bg", "panel", "panel_hi", "field")] + \
           [(role, "panel", 4.5) for role in ("red", "green", "amber")]


class Palette(unittest.TestCase):
    """Contrast and the presets."""
    def check(self, pal, name):
        """Assert that this palette meets every minimum in READABLE."""
        for fg, bg, need in READABLE:
            with self.subTest(palette=name, fg=fg, bg=bg):
                self.assertGreaterEqual(T.contrast(pal[fg], pal[bg]), need)

    def test_brahmin_colours_are_readable(self):
        """The default look is readable."""
        self.check(T.BRAHMIN, "Brahmin")

    def test_every_one_colour_display_is_readable(self):
        """So is every preset, and any custom colour from dark to light."""
        import itertools
        grid = ["#%02X%02X%02X" % c for c in itertools.product((0, 64, 128, 192, 255), repeat=3)]
        for accent in [a for _, a in T.PRESETS if a] + grid:      # every preset, and custom colours dark to light
            self.check(T.monochrome(accent), accent)

    def test_every_one_colour_preset_has_the_same_keys(self):
        """No preset lacks a role a pane asks for."""
        for name, accent in T.PRESETS:
            if accent:
                self.assertEqual(set(T.monochrome(accent)), set(T.BRAHMIN), name)

    def test_errors_never_look_like_the_pink_accent(self):
        """Red and the accent are at least 25 degrees of hue apart."""
        import colorsys

        def hue(c):
            """A colour's hue in degrees."""
            return colorsys.rgb_to_hsv(*(int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)))[0] * 360
        gap = abs(hue(T.BRAHMIN["red"]) - hue(T.BRAHMIN["accent"])) % 360
        self.assertGreaterEqual(min(gap, 360 - gap), 25)

    def test_old_vault_tec_choice_falls_back_to_brahmin(self):
        """A saved preset that no longer exists gives the default look."""
        self.addCleanup(T.set_palette, T.DEFAULT_PRESET)
        T.set_palette("Vault-Tec")
        self.assertEqual(T.current["preset"], "Brahmin")
        self.assertEqual(T.P["accent"], T.BRAHMIN["accent"])


class StandIn(unittest.TestCase):
    """The emblem drawn when its picture is missing."""
    def test_the_drawn_emblem_uses_palette_roles_and_stays_inside_its_circle(self):
        """It uses palette roles only, and nothing sticks out of the ring."""
        for kind, xy, role in T.stand_in_shapes(100, 100, 50):
            self.assertIn(role, T.BRAHMIN)
            for x, y in zip(xy[0::2], xy[1::2]):
                self.assertLessEqual(((x - 100) ** 2 + (y - 100) ** 2) ** 0.5, 50 * 2 ** 0.5 + 1e-9)
            if kind == "poly":   # everything drawn inside the ring stays inside it
                self.assertTrue(all(((x - 100) ** 2 + (y - 100) ** 2) ** 0.5 <= 43 for x, y in zip(xy[0::2], xy[1::2])))


class Alarm(unittest.TestCase):
    """The self-destruct warning's own reds."""
    def test_the_self_destruct_warning_reads(self):
        """Its texts are readable on both beats of the flash."""
        B, A = T.BRAHMIN, T.ALARM
        self.assertGreaterEqual(T.contrast(A["red_text"], B["panel"]), 4.5)    # SECONDS
        self.assertGreaterEqual(T.contrast(A["red"], B["panel"]), 3.0)         # the big countdown
        self.assertGreaterEqual(T.contrast(B["ink"], A["red"]), 4.5)           # NOOOO! and the title
        self.assertGreaterEqual(T.contrast(B["text"], A["red_dim"]), 7.0)      # the title on the off beat
