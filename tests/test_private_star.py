"""The starred friend on a private server: joined or left alone, as their key on the Friends tab says."""
import time
import unittest
from unittest import mock

import testmain as tm
from bot_state import S


class StarCase(unittest.TestCase):
    """+Homelander starred, his 'join on a private server' key set to JOIN_PRIVATE; the social menu is faked: every
    read of him says self.state."""
    # The friend's "join on a private server" key in this class's tests.
    JOIN_PRIVATE = True

    def setUp(self):
        """Star +Homelander and fake the menu; S is put back afterwards."""
        saved = {k: getattr(S, k) for k in ("homelander_private", "last_private_watch", "_in_private_watch",
                                            "seasonal_active", "last_homelander_state", "friends_config",
                                            "star_target")}
        self.addCleanup(lambda: [setattr(S, k, v) for k, v in saved.items()])
        S.seasonal_active = None
        S._in_private_watch = False
        S.homelander_private = False
        S.friends_config = [{"name": "+Homelander", "star": True, "heart": False, "follow": False,
                             "private": self.JOIN_PRIVATE, "emotes": []}]
        S.star_target = {"name": "+Homelander"}
        self.menu_opened = 0
        self.state = "visiting"

        def open_friends_tab(*a, **k):
            """Count the opening; it always works."""
            self.menu_opened += 1
            return True
        for name, fake in (("open_friends_tab", open_friends_tab), ("close_friends_menu", lambda: None),
                           ("read_homelander_state", self.read),
                           ("select_and_join_star", mock.Mock(name="select_and_join_star"))):
            p = mock.patch.object(tm, name, fake)
            p.start()
            self.addCleanup(p.stop)

    def read(self):
        """The faked Friends list read: reports self.state the way the real one does."""
        tm.note_star_state(self.state)
        return self.state

    def seen_private(self, ago=0):
        """The friend was read as private `ago` seconds ago."""
        tm.note_star_state("visiting")
        S.last_private_watch = time.time() - ago


class PrivateJoinedByDefault(StarCase):
    """The key on (the default)."""
    def test_private_is_joined(self):
        """A private server is joined like any other world."""
        tm.join_homelander_from_open_menu("visiting", stop_if_missing=False)
        tm.select_and_join_star.assert_called_once_with(private=True)

    def test_private_and_joinable_is_no_reason_to_wait(self):
        """Reading "private" then starts no waiting period."""
        tm.note_star_state("visiting")
        self.assertFalse(S.homelander_private)
        self.assertEqual(tm.private_recheck_wait(), 0)


class PrivateNotJoined(StarCase):
    """The key off: not joined on a private server; events run and he is looked at again once per
    PRIVATE_RECHECK_SECONDS."""
    JOIN_PRIVATE = False     # the key is off

    def test_private_is_never_joined(self):
        """The friend is left alone."""
        tm.join_homelander_from_open_menu("visiting", stop_if_missing=False)
        tm.select_and_join_star.assert_not_called()

    def test_no_look_while_his_recheck_is_not_due(self):
        """Until the next look is due, no check opens the social menu."""
        self.seen_private(ago=10)
        tm.friend_join(stop_if_missing=False, hop_if_missing=True)
        self.assertEqual(self.menu_opened, 0)
        self.assertFalse(tm.private_watch_due())
        self.assertFalse(tm.star_recheck_due())
        self.assertFalse(tm.fast_travel_friend_check())

    def test_he_is_looked_at_again_once_it_is_due_and_joined_if_online(self):
        """A due look opens the menu once, and a friend now online is joined."""
        self.seen_private(ago=tm.PRIVATE_RECHECK_SECONDS + 1)
        self.assertTrue(tm.private_watch_due())
        self.state = "online"
        tm.private_homelander_watch("map opened")
        self.assertEqual(self.menu_opened, 1)
        tm.select_and_join_star.assert_called_once()
        self.assertFalse(S.homelander_private)

    def test_still_private_restarts_the_cycle(self):
        """Still private: the full wait starts again."""
        self.seen_private(ago=tm.PRIVATE_RECHECK_SECONDS + 1)
        tm.private_homelander_watch("loading finished")
        self.assertEqual(self.menu_opened, 1)
        tm.select_and_join_star.assert_not_called()
        self.assertFalse(tm.private_watch_due())
        self.assertGreater(tm.private_recheck_wait(), tm.PRIVATE_RECHECK_SECONDS - 5)

    def test_not_private_means_no_wait(self):
        """A friend read as online is never waited for."""
        tm.note_star_state("online")
        self.assertEqual(tm.private_recheck_wait(), 0)
        self.assertFalse(tm.skip_private_look("test"))


class Setting(unittest.TestCase):
    """The key itself (testmain.joins_private)."""
    def setUp(self):
        """Put the friends back afterwards."""
        old = S.friends_config
        self.addCleanup(setattr, S, "friends_config", old)

    def test_on_by_default_and_kept_off(self):
        """A friend without the setting counts as on; off stays off."""
        tm.set_friends([{"name": "+Homelander", "star": True},
                        {"name": "Rosie Tavern", "heart": True, "private": False}])
        self.assertTrue(tm.joins_private("+Homelander"))
        self.assertFalse(tm.joins_private("Rosie Tavern"))

    def test_the_friend_world_hop_joins_only_listed_friends_on_private_servers(self):
        """With listed_only, someone not on the Friends tab counts as off."""
        tm.set_friends([{"name": "Rosie Tavern", "heart": True}])
        self.assertTrue(tm.joins_private("Rosie Tavern", listed_only=True))
        self.assertFalse(tm.joins_private("Somebody Else", listed_only=True))
        self.assertTrue(tm.joins_private("Somebody Else"))
