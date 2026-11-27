import json
import os

import paths
from tests.helpers import TempStateCase


class StateAndAssets(TempStateCase):
    def test_state_lives_in_john76_home(self):
        self.assertEqual(paths.state("config.json"), os.path.join(self.home, "config.json"))

    def test_state_dir_defaults_to_xdg_data_home(self):
        os.environ["JOHN76_HOME"] = ""
        old = os.environ.get("XDG_DATA_HOME")
        os.environ["XDG_DATA_HOME"] = self.tmp
        try:
            self.assertEqual(paths.state_dir(), os.path.join(self.tmp, "John76"))
            self.assertTrue(os.path.isdir(os.path.join(self.tmp, "John76")))
        finally:
            if old is None:
                os.environ.pop("XDG_DATA_HOME", None)
            else:
                os.environ["XDG_DATA_HOME"] = old

    def test_assets_are_in_src(self):
        self.assertTrue(os.path.isfile(paths.assets("icons", "ok.png")))
        self.assertTrue(os.path.isfile(paths.assets("data", "event_loading_cards.json")))


class Migrate(TempStateCase):
    def setUp(self):
        super().setUp()
        self.old = os.path.join(self.tmp, "old")
        self.seeds = os.path.join(self.tmp, "seeds")

    def test_copies_legacy_files_and_seeds_what_is_missing(self):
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
        self.write(paths.state("config.json"), '{"mine": 1}')
        legacy = self.write(os.path.join(self.old, "src", "config.json"), '{"old": 1}')
        paths.migrate(project_dir=self.old, seed_dir=self.seeds)
        self.assertEqual(json.loads(self.read(paths.state("config.json"))), {"mine": 1})
        self.assertTrue(os.path.isfile(legacy))

    def test_runs_once_per_state_folder(self):
        paths.migrate(project_dir=self.old, seed_dir=self.seeds)
        self.write(os.path.join(self.old, "event_stats.json"), "{}")
        self.assertEqual(paths.migrate(project_dir=self.old, seed_dir=self.seeds), 0)
        self.assertFalse(os.path.exists(paths.state("event_stats.json")))

    def test_shipped_seeds_are_valid(self):
        paths.migrate(project_dir=self.old)
        cards = json.loads(self.read(paths.state("event_loading_cards.json")))
        self.assertGreater(len(cards["events"]), 0)
        self.assertIn("add", json.loads(self.read(paths.state("do_not_scrap.json"))))
        self.assertFalse(os.path.exists(paths.state("icons", "friends")))     # no friend's pictures ship
