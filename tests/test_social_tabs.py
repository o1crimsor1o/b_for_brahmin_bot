"""Reading and changing the social menu's tabs, on real captures (social_menu)."""
import os
from unittest import mock

import social_menu as sm
import screen_text as st
from tests import replay
from tests.replay import ReplayCase

ORDER = ["friends", "team", "public", "recent"]           # left to right, as in the game (the tabs wrap)


def frame(tab):
    """The capture with this tab selected."""
    return replay.load(os.path.join(replay.FRAMES_DIR, f"social_tab_{tab}.png"))


class TabMenu(ReplayCase):
    """The social menu from real captures: each Right / Left press shows the next / previous tab's capture."""

    def setUp(self):
        """Load the captures and make arrow presses change the shown one."""
        super().setUp()
        self.frames = {t: frame(t) for t in ORDER}
        self.presses = []
        for target, name, fake in ((sm.inputs, "arrow", self.arrow), (sm.time, "sleep", lambda s: None)):
            p = mock.patch.object(target, name, fake)
            p.start()
            self.addCleanup(p.stop)

    def on(self, tab):
        """Show the menu with this tab selected."""
        self.tab = tab
        self.show(self.frames[tab])

    def arrow(self, key):
        """The faked arrow key: one tab left or right, wrapping at the ends."""
        self.presses.append(key)
        i = ORDER.index(self.tab) + (1 if key == "right" else -1)
        self.on(ORDER[i % len(ORDER)])

    def test_every_tab_is_read(self):
        """Each tab is recognised, and the menu counts as open on all of them."""
        for tab in ORDER:
            self.on(tab)
            self.assertEqual(sm.selected_social_tab(), tab)
            self.assertEqual(sm.find_friend_tab(), tab)      # the menu reads as open on every tab

    def test_friends_is_reached_from_every_tab_the_short_way(self):
        """Friends is never more than two presses away."""
        for start in ORDER:
            with self.subTest(start=start):
                self.presses = []
                self.on(start)
                self.assertTrue(sm.go_to_social_tab("friends"))
                self.assertEqual(self.tab, "friends")
                self.assertLessEqual(len(self.presses), 2)

    def test_any_tab_from_any_tab(self):
        """Every tab can be reached from every other."""
        for start in ORDER:
            for target in ORDER:
                self.on(start)
                self.assertTrue(sm.go_to_social_tab(target), f"{start} -> {target}")
                self.assertEqual(self.tab, target)


class NoMenu(ReplayCase):
    """The social menu isn't open."""
    def test_the_game_view_is_no_social_menu(self):
        """The plain game view has no tabs."""
        self.show(replay.load(os.path.join(replay.FRAMES_DIR, "quest_tracker_head_hunts.png")))
        self.assertIsNone(sm.find_friend_tab())
        self.assertIsNone(sm.selected_social_tab())


class Fallback(ReplayCase):
    """Telling the tab from the tab name pictures when the highlight can't be read."""
    def test_a_tab_name_image_means_that_tab_is_selected(self):
        """One match names the tab; two or none say nothing."""
        self.assertEqual(st.social_tab_from_matches(False, True, False), "team")
        self.assertEqual(st.social_tab_from_matches(False, False, True), "recent")
        self.assertEqual(st.social_tab_from_matches(True, False, False), "friends")
        self.assertIsNone(st.social_tab_from_matches(False, True, True))     # two at once: mid-animation
        self.assertIsNone(st.social_tab_from_matches(False, False, False))
