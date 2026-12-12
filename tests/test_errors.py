"""Damaged or unreadable files: the player's data is moved aside or left alone, never written over."""
import json
import os
from unittest import mock

import event_stats as es
import paths
import settings
import unimap_install
from tests.helpers import TempStateCase


class Atomic(TempStateCase):
    """The two helpers everything else relies on."""
    def test_write_atomic_replaces_whole_and_leaves_no_temp(self):
        """A rewrite replaces the file and leaves no temp file behind."""
        p = os.path.join(self.tmp, "c.json")
        paths.write_atomic(p, "one")
        paths.write_atomic(p, "two")
        self.assertEqual(self.read(p), "two")
        self.assertEqual(os.listdir(self.tmp), ["c.json"])

    def test_quarantine_moves_the_file_aside(self):
        """The damaged file keeps its contents under a new name; nothing to move gives None."""
        p = self.write(os.path.join(self.tmp, "c.json"), "{broken")
        dst = paths.quarantine(p)
        self.assertFalse(os.path.exists(p))
        self.assertEqual(self.read(dst), "{broken")
        self.assertIsNone(paths.quarantine(p))           # nothing left to move


class Config(TempStateCase):
    """config.json, in a scratch folder."""
    def setUp(self):
        """Point settings at this test's config.json."""
        super().setUp()
        patcher = mock.patch.object(settings, "CACHE_FILE", os.path.join(self.home, "config.json"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_corrupt_config_is_kept_not_wiped_by_the_next_save(self):
        """A truncated config is set aside before the next save starts a new one."""
        self.write(settings.CACHE_FILE, '{"friends": [1, 2], "game_path": "/g"')         # truncated
        with self.assertLogs("Brahmin.panel", "WARNING"):
            self.assertEqual(settings.load_config(), {})
        settings.save_config_value("display_color", "Amber")
        saved = [f for f in os.listdir(self.home) if f.startswith("config.json.corrupt-")]
        self.assertEqual(len(saved), 1)
        self.assertIn('"game_path": "/g"', self.read(os.path.join(self.home, saved[0])))
        self.assertEqual(settings.load_config(), {"display_color": "Amber"})

    def test_save_keeps_other_keys(self):
        """Saving one value keeps the others."""
        settings.save_config_value("a", 1)
        settings.save_config_value("b", 2)
        self.assertEqual(json.loads(self.read(settings.CACHE_FILE)), {"a": 1, "b": 2})

    def test_cached_paths_read_through_load_config(self):
        """get_cached_data() returns the saved paths and the display settings as a list."""
        settings.save_config_value("game_path", "/g")
        settings.save_config_value("ini_settings", {"height": 800, "width": 1280})
        got = settings.get_cached_data()
        self.assertEqual(got[0], "/g")
        self.assertEqual(got[3][:2], [800, 1280])


class StatsArchive(TempStateCase):
    """The session stats files."""
    def test_corrupt_archive_is_kept_aside_before_new_sessions_are_saved(self):
        """A damaged archive reads as empty and is set aside."""
        self.write(es._archive_path(), '{"sessions": [ {"started": 1')
        with self.assertLogs("Fo76Bot", "WARNING"):
            self.assertEqual(es.load_archive()["sessions"], [])
        self.assertTrue(any(f.startswith("sessions_archive.json.corrupt-") for f in os.listdir(self.home)))

    def test_corrupt_stats_file_is_kept_aside(self):
        """A damaged current-session file reads as none and is set aside."""
        self.write(es.stats_path(), "{nope")
        with self.assertLogs("Fo76Bot", "WARNING"):
            self.assertIsNone(es.load())
        self.assertFalse(os.path.exists(es.stats_path()))


class UnimapIni(TempStateCase):
    """UniMap's edit of the Custom.ini."""
    def test_unreadable_ini_is_not_written_over(self):
        """An ini that can't be read raises and keeps its contents."""
        ini = self.write(os.path.join(self.tmp, "Fallout76Custom.ini"), "[Archive]\nmine=1\n")
        real_open = open

        def deny(path, mode="r", *a, **k):
            """open(), except that reading the ini is refused."""
            if path == ini and "r" in mode:
                raise PermissionError("denied")
            return real_open(path, mode, *a, **k)
        with mock.patch("builtins.open", deny):
            with self.assertRaises(PermissionError):
                unimap_install.update_ini(ini, names=["UniMap.ba2"])
        self.assertEqual(self.read(ini), "[Archive]\nmine=1\n")


class LegacyConfig(TempStateCase):
    """Settings of removed features in an old config.json."""
    def setUp(self):
        """Point settings at this test's config.json."""
        super().setUp()
        patcher = mock.patch.object(settings, "CACHE_FILE", os.path.join(self.home, "config.json"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_dead_settings_are_dropped_once_and_the_rest_kept(self):
        """Old keys go, at the top level and inside friends; a second run changes nothing."""
        self.write(settings.CACHE_FILE, json.dumps({"background": {"enabled": False}, "highscores_topic": "x",
                                              "display_color": "Amber",
                                              "friends": [{"name": "+A", "star": True, "john_id": "123"}]}))
        self.assertTrue(settings.drop_legacy_config())
        self.assertEqual(settings.load_config(), {"display_color": "Amber", "friends": [{"name": "+A", "star": True}]})
        self.assertFalse(settings.drop_legacy_config())


class PanelFiles(TempStateCase):
    """Files the bot and the panel both write."""

    def kept(self, name):
        """The set-aside copies of this state file."""
        return [f for f in os.listdir(self.home) if f.startswith(name + ".corrupt-")]

    def test_damaged_loading_cards_are_kept_aside(self):
        """What was learned isn't lost to the next save when the file can't be parsed."""
        import event_context
        self.write(paths.state(event_context.LEARN_FILE), '{"events": {"Free Range"')
        with self.assertLogs("Fo76Bot", "WARNING"):
            self.assertEqual(event_context.LoadingContext().learned, {})
        self.assertEqual(len(self.kept(event_context.LEARN_FILE)), 1)

    def test_a_damaged_event_priority_is_kept_aside(self):
        """The default order is used, and the player's file survives the next change."""
        import event_data
        self.write(paths.state("event_priority.json"), '{"order": ["nuke"')
        with self.assertLogs("Fo76Bot", "WARNING"):
            self.assertEqual(event_data.load_priority(), list(event_data.DEFAULT_ORDER))
        self.assertEqual(len(self.kept("event_priority.json")), 1)

    def test_saving_the_event_priority_leaves_no_temp_file(self):
        """The bot may read it at any moment, so it is replaced whole."""
        import event_data
        self.assertTrue(event_data.save_priority())
        self.assertEqual(os.listdir(self.home), ["event_priority.json"])


class DoNotScrapList(TempStateCase):
    """The hand-edited Do Not Scrap list."""
    def test_a_typo_in_the_hand_edited_list_is_kept_not_replaced(self):
        """A list with a typo is set aside with its entries, and a fresh empty one is written."""
        import scrap_db
        path = self.write(scrap_db.user_file_path(), '{"add": ["My Gun",], "remove": []}')
        with self.assertLogs("Fo76Bot", "WARNING"):
            self.assertEqual(scrap_db.user_edits(), {"add": [], "remove": []})
        kept = [f for f in os.listdir(self.home) if f.startswith(scrap_db.USER_FILE + ".corrupt-")]
        self.assertEqual(len(kept), 1)
        self.assertIn("My Gun", self.read(os.path.join(self.home, kept[0])))
        self.assertTrue(os.path.isfile(path))          # a fresh empty list is written next to it
