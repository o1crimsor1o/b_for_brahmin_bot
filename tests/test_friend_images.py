"""Friends' name pictures: saving them, the ones that ship, and what is accepted (friend_images)."""
import os

import friend_images as fi
from tests.helpers import TempStateCase


class FriendPictures(TempStateCase):
    """Pictures in a scratch state folder."""
    def picture(self, name="p.png", size=(120, 20)):
        """A plain picture file of the given size."""
        from PIL import Image
        path = os.path.join(self.tmp, name)
        Image.new("RGB", size, (200, 200, 50)).save(path)
        return path

    def test_saved_pictures_go_to_the_state_folder_and_replace_the_slot(self):
        """Saving a state's pictures replaces that state's earlier ones."""
        fi.save_slot("+Some_Friend", "online", [self.picture("a.png"), self.picture("b.png")])
        files = fi.slot_files("+Some_Friend", "online")
        self.assertEqual([os.path.basename(f) for f in files], ["somefriend_online.png", "somefriend_online_2.png"])
        self.assertTrue(all(f.startswith(self.home) for f in files))
        self.assertTrue(fi.has_images("some friend"))
        fi.save_slot("+Some_Friend", "online", [self.picture("c.png")])
        self.assertEqual(len(fi.slot_files("+Some_Friend", "online")), 1)

    def test_only_the_starred_homelander_ships_as_a_friend(self):
        """The panel and the bot start with the same single default friend."""
        import friends_pane
        import testmain
        for defaults in (friends_pane.DEFAULT_FRIENDS, testmain.DEFAULT_FRIENDS):
            self.assertEqual([(f["name"], f["star"]) for f in defaults], [("+Homelander", True)])

    def test_homelander_built_ins_ship_in_src(self):
        """The default friend's pictures ship; nobody else has any."""
        path = fi.built_in_file("+Homelander", "online")
        self.assertTrue(path and os.path.isfile(path))
        self.assertIsNone(fi.built_in_file("+Nobody", "online"))

    def test_check_image_rejects_screenshots(self):
        """A name-sized picture passes; a whole screenshot is refused with a reason."""
        ok, _ = fi.check_image(self.picture(size=(120, 20)))
        self.assertTrue(ok)
        ok, why = fi.check_image(self.picture("big.png", size=(1280, 800)))
        self.assertFalse(ok)
        self.assertIn("whole screenshot", why)
