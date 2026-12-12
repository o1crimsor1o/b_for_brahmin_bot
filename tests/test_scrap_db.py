"""The Do Not Scrap list: cleaning names, matching them, and the player's own edits (scrap_db)."""
import json
import os
import unittest

import scrap_db
from tests.helpers import TempStateCase


class Matching(unittest.TestCase):
    """Names as OCR reads them against the list."""
    def test_norm(self):
        """Accents, curly quotes, punctuation and spacing are evened out."""
        self.assertEqual(scrap_db.norm("Zweihänder!!  The"), "zweihander the")
        self.assertEqual(scrap_db.norm("Grognak’s Axe"), "grognak's axe")

    def test_clean_title(self):
        """Wiki titles lose their suffix; list and category pages aren't items."""
        self.assertEqual(scrap_db.clean_title("Grognak's Axe (Fallout 76)"), "Grognak's Axe")
        self.assertIsNone(scrap_db.clean_title("List of weapons"))
        self.assertIsNone(scrap_db.clean_title("Category:Weapons"))

    def test_name_matcher(self):
        """OCR dirt and a missing apostrophe still match; another item doesn't."""
        m = scrap_db.NameMatcher(["The Fixer", "Grognak's Axe"])
        self.assertEqual(m.match("| Fixer  10mm"), "The Fixer")
        self.assertEqual(m.match("Grognaks Axe"), "Grognak's Axe")
        self.assertIsNone(m.match("Combat Rifle"))

    def test_prefix_matcher(self):
        """A legendary prefix matches at the start of a name only."""
        m = scrap_db.PrefixMatcher(["Hunter's", "Adrenal"])
        self.assertEqual(m.match("Hunter's Handmade Rifle"), "Hunter's")
        self.assertEqual(m.match("| hunter s combat shotgun"), "Hunter's")
        self.assertIsNone(m.match("Handmade Rifle Hunter's"))


class UserFile(TempStateCase):
    """The player's add / remove file."""
    def test_user_edits_come_from_the_state_folder(self):
        """The file is read from the state folder."""
        self.write(os.path.join(self.home, scrap_db.USER_FILE),
                   json.dumps({"add": ["My Gun"], "remove": ["Junk Pipe"]}))
        self.assertEqual(scrap_db.user_file_path(), os.path.join(self.home, scrap_db.USER_FILE))
        edits = scrap_db.user_edits()
        self.assertEqual(edits, {"add": ["My Gun"], "remove": ["Junk Pipe"]})

    def test_missing_user_file_is_created_empty(self):
        """A first run writes an empty file to edit."""
        self.assertEqual(scrap_db.user_edits(), {"add": [], "remove": []})
        self.assertTrue(os.path.isfile(os.path.join(self.home, scrap_db.USER_FILE)))
