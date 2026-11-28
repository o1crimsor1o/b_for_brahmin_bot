import unittest

import event_data as ed
import screen_text as st


class Loading(unittest.TestCase):
    def test_loading_and_ocr_slips(self):
        for words in (["loading"], ["'loading..."], ["l0ading"], ["loadinq"]):
            self.assertTrue(st.is_loading(words), words)

    def test_words_that_only_contain_loading(self):
        self.assertFalse(st.is_loading(["reloading", "downloading", "weapon"]))


class Completion(unittest.TestCase):
    def test_completed_and_slips_are_strong(self):
        self.assertEqual(st.completion_kind("completed"), "strong")
        self.assertEqual(st.completion_kind("compieted"), "strong")
        self.assertTrue(st.is_completed(["event", "compieted"]))

    def test_bare_complete_never_counts(self):
        self.assertEqual(st.completion_kind("complete"), "weak")
        self.assertFalse(st.is_completed(["complete", "3", "daily", "ops"]))
        self.assertIsNone(st.completion_kind("complex"))


class Prompts(unittest.TestCase):
    def test_too_close_to_fast_travel(self):
        self.assertTrue(st.is_too_close_text("You are too close to fast travel."))
        self.assertFalse(st.is_too_close_text("Fast travel to Whitespring?"))

    def test_caps_prompt_needs_two_signals(self):
        self.assertTrue(st.is_caps_prompt_text(["Pay", "25", "Caps", "to", "travel"]))
        self.assertTrue(st.is_caps_prompt_text(["It", "costs", "40", "caps."]))
        self.assertFalse(st.is_caps_prompt_text(["fast", "travel"]))

    def test_tab_continue_tolerates_a_misread_first_letter(self):
        self.assertTrue(st.is_tab_continue_text(["‘ab)", "CONTINUE"]))
        self.assertFalse(st.is_tab_continue_text(["CONTINUE"]))

    def test_limbo(self):
        self.assertTrue(st.in_limbo(["World", "Full"]))
        self.assertFalse(st.in_limbo(["World", "Activity"]))


class HeadHunt(unittest.TestCase):
    def test_team_title_is_not_a_head_hunt(self):
        self.assertFalse(st.is_head_hunt(["HUNTING", "TEAM", "+Someone"]))
        self.assertTrue(st.is_head_hunt(["Bounty", "Hunting:", "Head", "Hunt"]))

    def test_bounties_and_quest_prose_are_not_a_head_hunt(self):
        self.assertFalse(st.is_head_hunt(["Bounty", "Hunting:", "Grunt", "Hunt"]))
        self.assertFalse(st.is_head_hunt("is lurking near Head Hunts".split()))
        tracker = ("(seasonal) the slasher finale: the reborn pint-sized slasher is lurking near head hunts "
                   "bounty hunting: grunt hunt find stealthy outlaw at athens ruins").split()
        self.assertFalse(st.is_head_hunt(tracker))       # both at once, as in the quest tracker

    def test_a_head_hunt_survives_ocr_slips(self):
        self.assertTrue(st.is_head_hunt(["BOUNTY", "HUNTING:", "HEAD", "HUNL"]))
        self.assertTrue(st.is_head_hunt(["HeadHunt"]))
        self.assertTrue(st.is_head_hunt(["Head", "Hunting"]))

    def test_strip_team_labels_keeps_the_rest(self):
        self.assertEqual(st.strip_team_labels(["CASUAL", "TEAM", "hello"]), ["hello"])


class Priority(unittest.TestCase):
    def setUp(self):
        ed.reset_priority(save=False)

    def tearDown(self):
        ed.reset_priority(save=False)

    def test_better_follows_event_priority(self):
        self.assertTrue(st.better(ed.KIND_SEASONAL, ed.KIND_NUKE))
        self.assertFalse(st.better(ed.KIND_NUKE, ed.KIND_SEASONAL))
        self.assertTrue(st.better(ed.KIND_OTHER, None))
        self.assertFalse(st.better(None, ed.KIND_OTHER))
        self.assertEqual(st.best_kind([None, ed.KIND_OTHER, ed.KIND_HEAD_HUNT]), ed.KIND_HEAD_HUNT)
