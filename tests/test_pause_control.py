"""The pause flag and the private runtime folder it lives in (pause_control, paths.runtime)."""
import json
import os
import stat
import time
from unittest import mock

import pause_control
import paths
from tests.helpers import TempStateCase


def mode(path):
    """A path's permission bits, without following a link."""
    return stat.S_IMODE(os.lstat(path).st_mode)


class RuntimeDir(TempStateCase):
    """The folder must be ours alone: other users must not be able to pause or reconfigure the bot."""
    def test_private_folder_in_state_when_brahmin_home_is_set(self):
        """BRAHMIN_HOME keeps it inside that folder, mode 0700."""
        d = paths.runtime_dir()
        self.assertEqual(d, os.path.join(self.home, "run"))
        self.assertEqual(mode(d), 0o700)

    def test_uses_xdg_runtime_dir_when_it_is_private(self):
        """A private XDG_RUNTIME_DIR is used."""
        xdg = os.path.join(self.tmp, "xdg")
        os.mkdir(xdg, 0o700)
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": xdg, "BRAHMIN_HOME": ""}):
            self.assertEqual(paths.runtime_dir(), os.path.join(xdg, "brahmin"))

    def test_ignores_an_xdg_runtime_dir_others_can_use(self):
        """One that others can write to isn't: the state folder is used instead."""
        xdg = os.path.join(self.tmp, "xdg")
        os.mkdir(xdg)
        os.chmod(xdg, 0o777)
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": xdg, "BRAHMIN_HOME": ""}), \
                mock.patch.object(paths, "state_dir", return_value=self.home):
            self.assertEqual(paths.runtime_dir(), os.path.join(self.home, "run"))

    def test_tightens_loose_permissions(self):
        """Our own folder with loose permissions is made 0700."""
        d = os.path.join(self.home, "run")
        os.mkdir(d)
        os.chmod(d, 0o777)
        paths.runtime_dir()
        self.assertEqual(mode(d), 0o700)

    def test_refuses_a_symlinked_folder(self):
        """A link in its place raises."""
        os.symlink(self.tmp, os.path.join(self.home, "run"))
        with self.assertRaises(paths.UnsafeDirError):
            paths.runtime_dir()

    def test_refuses_another_users_folder(self):
        """A folder owned by someone else raises."""
        os.mkdir(os.path.join(self.home, "run"), 0o700)
        with mock.patch("os.getuid", return_value=os.getuid() + 1):
            with self.assertRaises(paths.UnsafeDirError):
                paths.runtime_dir()


class PrivateFiles(TempStateCase):
    """Files in the runtime folder."""
    def test_written_0600_and_atomically(self):
        """Files are 0600, replaced whole, and leave no temp file."""
        p = paths.runtime("x.json")
        paths.write_private(p, "one")
        paths.write_private(p, "two")
        self.assertEqual(paths.read_private(p), "two")
        self.assertEqual(mode(p), 0o600)
        self.assertEqual(os.listdir(paths.runtime_dir()), ["x.json"])      # no temp file left behind

    def test_never_follows_a_symlink(self):
        """A planted link is neither read through nor written through."""
        victim = self.write(os.path.join(self.tmp, "victim.txt"), "keep me")
        link = paths.runtime("x.json")
        os.symlink(victim, link)
        with self.assertRaises(OSError):
            paths.read_private(link)
        paths.write_private(link, "planted")              # replaces the link itself, not what it points at
        self.assertEqual(self.read(victim), "keep me")
        self.assertFalse(os.path.islink(link))


class Pause(TempStateCase):
    """The flag and the settings handed over on resume."""
    def test_flag_round_trip_in_runtime_folder(self):
        """Pause, toggle and reset all act on the flag in the runtime folder."""
        self.assertFalse(pause_control.is_paused())
        self.assertTrue(pause_control.set_paused(True))
        self.assertTrue(os.path.dirname(pause_control.flag_path()).startswith(self.home))
        self.assertTrue(pause_control.toggle() is False)
        pause_control.reset()
        self.assertFalse(pause_control.is_paused())

    def test_settings_round_trip_and_expiry(self):
        """Settings are read back while fresh and ignored once too old."""
        self.assertIsNone(pause_control.read_settings())
        self.assertTrue(pause_control.write_settings({"friends": [{"name": "x"}]}))
        self.assertEqual(pause_control.read_settings(), {"friends": [{"name": "x"}]})
        paths.write_private(pause_control.settings_path(), json.dumps({"t": time.time() - 999, "settings": {}}))
        self.assertIsNone(pause_control.read_settings(max_age=120))

    def test_garbage_settings_are_ignored(self):
        """Damaged settings are a warning and read as none."""
        paths.write_private(pause_control.settings_path(), "{not json")
        with self.assertLogs("Fo76Bot", "WARNING"):
            self.assertIsNone(pause_control.read_settings())
