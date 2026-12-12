"""Item names read from the scrap menu, and the Scrap Bot's settings (scrap_menu, scrapbot)."""
import unittest

import scrapbot
from scrap_menu import display_name, readable, same_name


class Names(unittest.TestCase):
    """Names as OCR reads them."""
    def test_display_name_drops_the_star_noise_ocr_reads_after_a_name(self):
        """Legendary stars read as stray letters after the name are cut."""
        self.assertEqual(display_name("Bolstering Urban Scout Armor Chest Piece * kk x"),
                         "bolstering urban scout armor chest piece")

    def test_readable_needs_six_letters(self):
        """Too few letters is a failed read, which is never scrapped on."""
        self.assertTrue(readable("Combat Rifle"))
        self.assertFalse(readable("k * ok"))

    def test_same_name_forgives_ocr_slips_but_not_another_item(self):
        """A slip is the same item; a different weapon isn't."""
        self.assertTrue(same_name("Combat Rifle * *", "Cornbat Rifle"))
        self.assertFalse(same_name("Combat Rifle", "Combat Shotgun"))


class Settings(unittest.TestCase):
    """Values from the Control Panel."""
    def test_sort_and_weight_limit_fall_back_to_defaults(self):
        """An unknown value gives the default."""
        self.assertEqual(scrapbot.clean_sort("bogus"), scrapbot.DEFAULT_SORT)
        self.assertEqual(scrapbot.clean_sort("wt"), "wt")
        self.assertEqual(scrapbot.clean_weight_limit("nope"), scrapbot.DEFAULT_WEIGHT_LIMIT)
