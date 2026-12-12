"""Swapping Fallout76Custom.ini for the bot's and back (custom_ini): the player's file must never be lost."""
import json
import os

import custom_ini as ci
import paths
from tests.helpers import TempStateCase

# The bot's whole Fallout76Custom.ini, and a player's own.
BOT = b"[Archive]\r\nbInvalidateOlderFiles=1\r\nsResourceArchive2List=UniMap.ba2,UniMapSampleMap4K.ba2\r\n"
MINE = b"[Archive]\r\nsResourceArchive2List = SomeMod.ba2\r\n"


class Case(TempStateCase):
    """A game ini folder in the scratch folder, with a clock that moves on a minute per prep."""
    def setUp(self):
        """No ini files yet. Real path: custom_ini refuses folders reached through a link."""
        super().setUp()
        self.tmp = os.path.realpath(self.tmp)
        self.prefs = os.path.join(self.tmp, "Fallout76Prefs.ini")
        self.ini = os.path.join(self.tmp, "Fallout76Custom.ini")
        self.t = 1_800_000_000

    def clock(self):
        """A later time on every call, so dated backups never collide."""
        self.t += 60
        return self.t

    def prep(self):
        """custom_ini.prep() on this folder."""
        return ci.prep(self.prefs, clock=self.clock)

    def restore(self):
        """custom_ini.restore() on this folder."""
        return ci.restore(self.prefs)

    def put(self, data, path=None):
        """Write bytes to the Custom.ini, or to `path`."""
        with open(path or self.ini, "wb") as f:
            f.write(data)

    def raw(self, path=None):
        """The bytes of the Custom.ini, or of `path`."""
        with open(path or self.ini, "rb") as f:
            return f.read()

    def backups(self):
        """Names of the backup files in the folder."""
        return sorted(n for n in os.listdir(self.tmp) if "bak" in n)


class Prep(Case):
    """Putting the bot's Custom.ini in place."""
    def test_the_file_is_exactly_the_bots(self):
        """With no file there, prep writes the bot's bytes and reports no backup."""
        self.assertEqual(ci.bot_bytes(), BOT)
        self.assertEqual(self.prep(), (self.ini, None, True))
        self.assertEqual(self.raw(), BOT)

    def test_yours_is_kept_once_and_never_lost(self):
        """The player's file is backed up once per version, and no backup is ever overwritten."""
        self.put(MINE)
        _, backup, _ = self.prep()
        self.assertEqual(self.raw(backup), MINE)
        self.assertEqual(self.prep()[1:], (None, False))         # the bot's own: nothing to keep
        self.put(MINE)
        self.prep()                                              # yours again: already kept
        self.assertEqual(self.backups(), ["Fallout76Custom.ini.brahminbak"])
        changed = MINE + b"x=1\r\n"
        self.put(changed)
        _, second, _ = self.prep()                               # a new version of yours: kept beside it
        self.assertEqual(self.raw(second), changed)
        self.assertEqual(self.raw(self.ini + ".brahminbak"), MINE)

    def test_an_old_john76_backup_counts_as_the_first(self):
        """A backup from before the rename keeps its place: the new one gets a dated name."""
        self.put(b"old", self.ini + ".john76bak")
        self.put(MINE)
        _, backup, _ = self.prep()
        self.assertTrue(os.path.basename(backup).startswith("Fallout76Custom.ini.brahminbak-"))

    def test_no_prefs_path_or_folder_changes_nothing(self):
        """Without a prefs path, or with its folder missing, prep refuses and creates nothing."""
        with self.assertRaises(ci.Refused):
            ci.prep("")
        with self.assertRaises(ci.Refused):
            ci.prep(os.path.join(self.tmp, "gone", "Fallout76Prefs.ini"))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "gone")))

    def test_a_symlinked_or_huge_ini_is_left_alone(self):
        """A link or an absurdly large file isn't touched or backed up."""
        target = os.path.join(self.tmp, "elsewhere.ini")
        self.put(MINE, target)
        os.symlink(target, self.ini)
        with self.assertRaises(ci.Refused):
            self.prep()
        self.assertEqual(self.raw(target), MINE)
        os.remove(self.ini)
        self.put(b"x" * (ci.MAX_BYTES + 1))
        with self.assertRaises(ci.Refused):
            self.prep()
        self.assertEqual(self.backups(), [])

    def test_game_pass_name(self):
        """Next to Project76Prefs.ini the file is Project76Custom.ini."""
        self.prefs = os.path.join(self.tmp, "Project76Prefs.ini")
        self.assertEqual(os.path.basename(self.prep()[0]), "Project76Custom.ini")


class Restore(Case):
    """Putting the player's Custom.ini back."""
    def test_puts_back_exactly_yours_and_keeps_the_backup(self):
        """Restore gives the same bytes back, keeps the backup and forgets the prep."""
        self.put(MINE)
        _, backup, _ = self.prep()
        self.assertEqual(self.restore(), (self.ini, backup))
        self.assertEqual(self.raw(), MINE)
        self.assertTrue(os.path.exists(backup))
        self.assertFalse(os.path.exists(paths.state(ci.STATE_FILE)))

    def test_no_file_before_prep_means_none_after(self):
        """If there was no Custom.ini before, restore removes the bot's."""
        self.prep()
        self.assertEqual(self.restore(), (self.ini, None))
        self.assertFalse(os.path.exists(self.ini))

    def test_prep_restore_prep_restore(self):
        """Going back and forth never changes the player's file or piles up backups."""
        self.put(MINE)
        for _ in range(2):
            self.prep()
            self.assertEqual(self.raw(), BOT)
            self.restore()
            self.assertEqual(self.raw(), MINE)
        self.assertEqual(self.backups(), ["Fallout76Custom.ini.brahminbak"])

    def refused(self):
        """Assert that restore refuses and leaves the ini and the backups as they were."""
        before = (self.raw() if os.path.exists(self.ini) else None, self.backups())
        with self.assertRaises(ci.Refused):
            self.restore()
        self.assertEqual((self.raw() if os.path.exists(self.ini) else None, self.backups()), before)

    def test_an_edited_ini_is_never_replaced(self):
        """Edits made to the bot's file since prep would be lost: refused."""
        self.put(MINE)
        self.prep()
        self.put(BOT + b"; my edit\r\n")
        self.refused()

    def test_a_backup_changed_since_prep_is_refused(self):
        """A backup that no longer matches its recorded hash isn't trusted."""
        self.put(MINE)
        _, backup, _ = self.prep()
        self.put(b"tampered", backup)
        self.refused()

    def test_a_noted_path_outside_the_backups_is_refused(self):
        """A tampered note can't make restore copy some other file into place."""
        self.put(MINE)
        self.prep()
        outside = os.path.join(self.tmp, "secret.txt")
        self.put(b"secret", outside)
        rec = json.loads(paths.read_private(paths.state(ci.STATE_FILE)))
        for bad in (outside, "/etc/passwd", self.ini + ".brahminbak/../secret.txt"):
            rec["backup"] = bad
            paths.write_private(paths.state(ci.STATE_FILE), json.dumps(rec))
            self.refused()

    def test_a_symlinked_backup_is_refused(self):
        """A backup swapped for a link isn't followed."""
        self.put(MINE)
        _, backup, _ = self.prep()
        os.remove(backup)
        self.put(MINE, os.path.join(self.tmp, "other.ini"))
        os.symlink(os.path.join(self.tmp, "other.ini"), backup)
        self.refused()

    def test_without_the_note_only_a_single_backup_is_used(self):
        """With the note lost, one backup is unambiguous and used; two are not."""
        self.put(MINE)
        self.prep()
        os.remove(paths.state(ci.STATE_FILE))
        self.restore()
        self.assertEqual(self.raw(), MINE)
        self.prep()
        os.remove(paths.state(ci.STATE_FILE))
        self.put(b"another of mine", self.ini + ".brahminbak-20260101-000000")
        self.refused()


class States(Case):
    """What the panel is told about the file."""
    def test_each_state(self):
        """unknown without a path, none without a file, own for the player's, prepped (restorable) for the bot's."""
        self.assertEqual(ci.state("").kind, "unknown")
        self.assertEqual(ci.state(self.prefs).kind, "none")
        self.put(MINE)
        self.assertEqual(ci.state(self.prefs).kind, "own")
        self.prep()
        st = ci.state(self.prefs)
        self.assertEqual((st.kind, st.can_restore), ("prepped", True))
