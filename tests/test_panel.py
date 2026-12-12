"""Control Panel logic that runs without a display: the wheel, the maximised window, the Friends list."""
import types
import unittest
from unittest import mock

import friends_pane
import theme as T
import window_place


class Wheel(unittest.TestCase):
    """Mouse wheel events, which X11 sends as buttons 4 and 5."""

    def test_both_kinds_of_wheel_event_give_a_direction(self):
        """Button 4 and a positive delta are up; button 5 and a negative delta are down."""
        for event, want in (({"num": 4, "delta": 0}, -1), ({"num": 5, "delta": 0}, 1),
                            ({"num": "??", "delta": 120}, -1), ({"num": "??", "delta": -120}, 1)):
            self.assertEqual(T.wheel_step(types.SimpleNamespace(**event)), want, event)

    def test_every_wheel_event_is_bound(self):
        """Binding <MouseWheel> alone left the wheel dead on X11."""
        widget = mock.Mock()
        T.bind_wheel(widget, print)
        self.assertEqual([c.args[0] for c in widget.bind.call_args_list], ["<MouseWheel>", "<Button-4>", "<Button-5>"])


class Maximised(unittest.TestCase):
    """The window's maximised state."""

    def test_it_is_read_from_the_attribute(self):
        """On X11 root.state() stays "normal" and state("zoomed") raises, so the attribute is what counts."""
        root = mock.Mock(getboolean=lambda v: str(v) == "1")
        for value, want in (("1", True), ("0", False)):
            root.attributes.return_value = value
            self.assertIs(window_place.is_maximised(root), want)
        root.attributes.assert_called_with("-zoomed")


class FriendAddedByPictures(unittest.TestCase):
    """Saving pictures for someone who isn't on the Friends list yet."""

    def test_the_new_friend_has_every_setting(self):
        """The rows read "private" and "emotes" of every friend: one without them broke the list."""
        pane = mock.Mock(friends=[], on_change=None)
        friends_pane.FriendsPane._pictures_saved(pane, "Rosie Tavern")
        self.assertEqual(pane.friends, [{"name": "Rosie Tavern", "star": False, "heart": True, "private": True,
                                         "emotes": []}])


if __name__ == "__main__":
    unittest.main()
