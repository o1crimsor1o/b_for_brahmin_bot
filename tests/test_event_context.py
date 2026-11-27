import json
import os

import event_context as ec
from tests.helpers import TempStateCase

CARD = ("event details scorched earth the scorchbeast queen has arrived help defeat her before she "
        "escapes reward plans legendary").split()


class Cards(TempStateCase):
    def ctx(self, clock=lambda: 1000.0):
        return ec.LoadingContext(path=os.path.join(self.tmp, "cards.json"), clock=clock)

    def test_card_window_finds_event_details(self):
        ok, toks = ec.card_window(["loading", "EVENT", "DETAILS", "Scorched", "Earth"])
        self.assertTrue(ok)
        self.assertEqual(toks[:2], ["scorched", "earth"])
        self.assertEqual(ec.card_window(["nothing", "here"]), (False, []))

    def test_identify_by_title(self):
        got = self.ctx().identify(CARD)
        self.assertEqual(got["name"], "Scorched Earth")
        self.assertEqual(got["how"], "title")

    def test_no_card_means_none(self):
        self.assertIsNone(self.ctx().identify(["just", "a", "loading", "screen"]))

    def test_default_path_is_the_state_folder(self):
        self.assertEqual(ec.LoadingContext().path, os.path.join(self.home, ec.LEARN_FILE))

    def test_a_load_with_a_card_is_learned_and_saved(self):
        c = self.ctx()
        c.note_intent(3, "Scorched Earth")
        c.observe(True, CARD)
        result = c.observe(False)
        self.assertEqual(result["event"], "Scorched Earth")
        saved = json.loads(self.read(c.path))["events"]["Scorched Earth"]
        self.assertEqual(saved["card"], 1)
        self.assertIn("scorchbeast", saved["words"])

    def test_events_never_seen_with_a_card_become_known_card_less(self):
        c = self.ctx()
        for _ in range(ec.NO_CARD_KNOWN_AFTER):
            c.note_intent(4, "Free Range")
            c.observe(True, ["loading"])
            c.observe(False)
        self.assertTrue(c.has_no_card("Free Range"))

    def test_canonical_names(self):
        self.assertEqual(ec.canonical("bounty hunting head hunt"), "Head Hunt")
        self.assertIsNone(ec.canonical(""))
