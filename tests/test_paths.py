"""Where files live, and bringing older versions' files along (paths)."""
import json
import os
from unittest import mock

import paths
from tests.helpers import TempStateCase


class StateAndAssets(TempStateCase):
    """The state folder and the shipped files."""
    def test_state_lives_in_brahmin_home(self):
        """BRAHMIN_HOME is the state folder."""
        self.assertEqual(paths.state("config.json"), os.path.join(self.home, "config.json"))

    def test_state_dir_defaults_to_xdg_data_home(self):
        """Without it, the state folder is "brahmin" under XDG_DATA_HOME, created on demand."""
        os.environ["BRAHMIN_HOME"] = ""
        old = os.environ.get("XDG_DATA_HOME")
        os.environ["XDG_DATA_HOME"] = self.tmp
        try:
            self.assertEqual(paths.state_dir(), os.path.join(self.tmp, "brahmin"))
            self.assertTrue(os.path.isdir(os.path.join(self.tmp, "brahmin")))
        finally:
            if old is None:
                os.environ.pop("XDG_DATA_HOME", None)
            else:
                os.environ["XDG_DATA_HOME"] = old

    def test_assets_are_in_src(self):
        """Icons and seed data are found in src/."""
        self.assertTrue(os.path.isfile(paths.assets("icons", "ok.png")))
        self.assertTrue(os.path.isfile(paths.assets("data", "event_loading_cards.json")))


class Migrate(TempStateCase):
    """Copying an old version's files in."""
    def setUp(self):
        """An old install folder and a seed folder, both still empty."""
        super().setUp()
        self.old = os.path.join(self.tmp, "old")
        self.seeds = os.path.join(self.tmp, "seeds")

    def test_copies_legacy_files_and_seeds_what_is_missing(self):
        """Old files are copied, gaps filled from the seeds, and an old file beats its seed."""
        self.write(os.path.join(self.old, "src", "config.json"), '{"a": 1}')
        self.write(os.path.join(self.old, "event_priority.json"), '{"order": []}')
        self.write(os.path.join(self.old, "friend_icons", "bob.png"), "png")
        self.write(os.path.join(self.seeds, "do_not_scrap.json"), '{"seed": true}')
        self.write(os.path.join(self.seeds, "event_priority.json"), '{"seed": true}')
        copied = paths.migrate(project_dir=self.old, seed_dir=self.seeds)
        self.assertEqual(copied, 4)
        self.assertEqual(json.loads(self.read(paths.state("config.json"))), {"a": 1})
        self.assertTrue(os.path.isfile(paths.state("friend_icons", "bob.png")))
        self.assertEqual(json.loads(self.read(paths.state("do_not_scrap.json"))), {"seed": True})
        # a legacy file wins over its seed
        self.assertEqual(json.loads(self.read(paths.state("event_priority.json"))), {"order": []})

    def test_never_overwrites_and_leaves_legacy_in_place(self):
        """A file already in the state folder wins, and the old one isn't removed."""
        self.write(paths.state("config.json"), '{"mine": 1}')
        legacy = self.write(os.path.join(self.old, "src", "config.json"), '{"old": 1}')
        paths.migrate(project_dir=self.old, seed_dir=self.seeds)
        self.assertEqual(json.loads(self.read(paths.state("config.json"))), {"mine": 1})
        self.assertTrue(os.path.isfile(legacy))

    def test_runs_once_per_state_folder(self):
        """A second run copies nothing, even files that appeared since."""
        paths.migrate(project_dir=self.old, seed_dir=self.seeds)
        self.write(os.path.join(self.old, "event_stats.json"), "{}")
        self.assertEqual(paths.migrate(project_dir=self.old, seed_dir=self.seeds), 0)
        self.assertFalse(os.path.exists(paths.state("event_stats.json")))

    def test_shipped_seeds_are_valid(self):
        """The real seed files parse, and no friend's pictures ship."""
        paths.migrate(project_dir=self.old)
        cards = json.loads(self.read(paths.state("event_loading_cards.json")))
        self.assertGreater(len(cards["events"]), 0)
        self.assertIn("add", json.loads(self.read(paths.state("do_not_scrap.json"))))
        self.assertFalse(os.path.exists(paths.state("icons", "friends")))     # no friend's pictures ship


class Rename(TempStateCase):
    """The John76 folder becoming the brahmin one."""
    def setUp(self):
        """No *_HOME set, so the folder comes from XDG_DATA_HOME."""
        super().setUp()
        self.env = mock.patch.dict(os.environ, {"BRAHMIN_HOME": "", "JOHN76_HOME": "", "XDG_DATA_HOME": self.tmp})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_the_old_john76_folder_is_renamed_once(self):
        """The old folder moves, contents and all."""
        self.write(os.path.join(self.tmp, "John76", "config.json"), '{"a": 1}')
        d = paths.state_dir()
        self.assertEqual(d, os.path.join(self.tmp, "brahmin"))
        self.assertEqual(self.read(os.path.join(d, "config.json")), '{"a": 1}')
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "John76")))

    def test_an_existing_brahmin_folder_wins_and_the_old_one_is_left(self):
        """With both folders present nothing is moved or merged."""
        self.write(os.path.join(self.tmp, "brahmin", "config.json"), "new")
        self.write(os.path.join(self.tmp, "John76", "config.json"), "old")
        self.assertEqual(self.read(os.path.join(paths.state_dir(), "config.json")), "new")
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "John76", "config.json")))

    def test_old_environment_names_still_work(self):
        """JOHN76_HOME and JOHN76_TESSERACT are still honoured."""
        with mock.patch.dict(os.environ, {"JOHN76_HOME": self.home}):
            self.assertEqual(paths.state_dir(), self.home)
        import autodetect
        self.assertEqual(autodetect.tesseract_candidates({"JOHN76_TESSERACT": "/old/tess"})[0], "/old/tess")
