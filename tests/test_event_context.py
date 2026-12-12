"""Which event a loading screen belongs to (event_context): reading its card and learning from it."""
import json
import os

import event_context as ec
from tests.helpers import TempStateCase

# OCR words of a Scorched Earth loading card.
CARD = ("event details scorched earth the scorchbeast queen has arrived help defeat her before she "
        "escapes reward plans legendary").split()


class Cards(TempStateCase):
    """Loading cards, with the learned file in the scratch folder."""
    def ctx(self, clock=lambda: 1000.0):
        """A LoadingContext on this test's file, at a fixed time."""
        return ec.LoadingContext(path=os.path.join(self.tmp, "cards.json"), clock=clock)

    def test_card_window_finds_event_details(self):
        """The card's text is what follows "EVENT DETAILS"; without it there is no card."""
        ok, toks = ec.card_window(["loading", "EVENT", "DETAILS", "Scorched", "Earth"])
        self.assertTrue(ok)
        self.assertEqual(toks[:2], ["scorched", "earth"])
        self.assertEqual(ec.card_window(["nothing", "here"]), (False, []))

    def test_identify_by_title(self):
        """A card that names the event is identified by that name."""
        got = self.ctx().identify(CARD)
        self.assertEqual(got["name"], "Scorched Earth")
        self.assertEqual(got["how"], "title")

    def test_no_card_means_none(self):
        """Plain loading text is no event."""
        self.assertIsNone(self.ctx().identify(["just", "a", "loading", "screen"]))

    def test_default_path_is_the_state_folder(self):
        """What is learned is kept in the state folder."""
        self.assertEqual(ec.LoadingContext().path, os.path.join(self.home, ec.LEARN_FILE))

    def test_a_load_with_a_card_is_learned_and_saved(self):
        """Joining an event and seeing its card saves the card's words for next time."""
        c = self.ctx()
        c.note_intent(3, "Scorched Earth")
        c.observe(True, CARD)
        result = c.observe(False)
        self.assertEqual(result["event"], "Scorched Earth")
        saved = json.loads(self.read(c.path))["events"]["Scorched Earth"]
        self.assertEqual(saved["card"], 1)
        self.assertIn("scorchbeast", saved["words"])

    def test_events_never_seen_with_a_card_become_known_card_less(self):
        """Enough loads without a card mark the event as having none."""
        c = self.ctx()
        for _ in range(ec.NO_CARD_KNOWN_AFTER):
            c.note_intent(4, "Free Range")
            c.observe(True, ["loading"])
            c.observe(False)
        self.assertTrue(c.has_no_card("Free Range"))

    def test_canonical_names(self):
        """Different readings of one event give one name; nothing gives None."""
        self.assertEqual(ec.canonical("bounty hunting head hunt"), "Head Hunt")
        self.assertIsNone(ec.canonical(""))
