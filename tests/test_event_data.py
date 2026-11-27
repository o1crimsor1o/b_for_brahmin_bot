import json
import os

import event_data as ed
from tests.helpers import TempStateCase


class Classify(TempStateCase):
    def setUp(self):
        super().setUp()
        ed.reset_priority(save=False)

    def tearDown(self):
        ed.reset_priority(save=False)
        super().tearDown()

    def test_known_events_get_their_kind(self):
        self.assertEqual(ed.classify_event_kind("Scorched Earth")[0], ed.KIND_NUKE)
        self.assertEqual(ed.classify_event_kind("Bounty Hunting: Head Hunt")[0], ed.KIND_HEAD_HUNT)
        self.assertEqual(ed.classify_event_kind("nothing to see here"), (None, None))

    def test_user_order_decides_between_kinds(self):
        text = "Scorched Earth   Bounty Hunting: Head Hunt"
        self.assertEqual(ed.classify_event_kind(text)[0], ed.KIND_HEAD_HUNT)      # default: Head Hunt above Nuke
        order = ed.get_order()
        order.remove(ed.KIND_NUKE)
        ed.set_order([ed.KIND_NUKE] + order, save=False)
        self.assertEqual(ed.classify_event_kind(text)[0], ed.KIND_NUKE)
        self.assertEqual(ed.classify_event(text)[0], 0)                           # rank 0 = most wanted

    def test_ignored_kind_is_never_an_event(self):
        ed.set_ignored({ed.KIND_NUKE}, save=False)
        self.assertEqual(ed.classify_event_kind("Scorched Earth"), (None, None))

    def test_row_reading_tolerates_ocr_damage(self):
        self.assertEqual(ed.classify_row_kind("Scorchd Earht")[0], ed.KIND_NUKE)


class Priority(TempStateCase):
    def setUp(self):
        super().setUp()
        ed.reset_priority(save=False)

    def tearDown(self):
        ed.reset_priority(save=False)
        super().tearDown()

    def test_save_and_load_round_trip_in_state_folder(self):
        order = list(reversed(ed.get_order()))
        ed.set_order(order)
        self.assertTrue(os.path.isfile(os.path.join(self.home, "event_priority.json")))
        ed.reset_priority(save=False)
        self.assertEqual(ed.load_priority(), order)

    def test_list_saved_before_infestation_gets_it_last(self):
        path = self.write(os.path.join(self.tmp, "p.json"),
                          json.dumps({"order": ["nuke", "other", "seasonal", "head_hunt", "mutated"]}))
        order = ed.load_priority(path)
        self.assertEqual(order[:2], [ed.KIND_NUKE, ed.KIND_OTHER])
        self.assertEqual(order[-1], ed.KIND_INFESTATION)

    def test_broken_file_falls_back_to_default(self):
        path = self.write(os.path.join(self.tmp, "p.json"), "{not json")
        self.assertEqual(ed.load_priority(path), list(ed.DEFAULT_ORDER))
