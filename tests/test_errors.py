import json
import os
from unittest import mock

import event_stats as es
import paths
import settings
import unimap_install
from tests.helpers import TempStateCase


class Atomic(TempStateCase):
    def test_write_atomic_replaces_whole_and_leaves_no_temp(self):
        p = os.path.join(self.tmp, "c.json")
        paths.write_atomic(p, "one")
        paths.write_atomic(p, "two")
        self.assertEqual(self.read(p), "two")
        self.assertEqual(os.listdir(self.tmp), ["c.json"])

    def test_quarantine_moves_the_file_aside(self):
        p = self.write(os.path.join(self.tmp, "c.json"), "{broken")
        dst = paths.quarantine(p)
        self.assertFalse(os.path.exists(p))
        self.assertEqual(self.read(dst), "{broken")
        self.assertIsNone(paths.quarantine(p))           # nothing left to move


class Config(TempStateCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(settings, "CACHE_FILE", os.path.join(self.home, "config.json"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_corrupt_config_is_kept_not_wiped_by_the_next_save(self):
        self.write(settings.CACHE_FILE, '{"friends": [1, 2], "game_path": "/g"')         # truncated
        with self.assertLogs("Brahmin.panel", "WARNING"):
            self.assertEqual(settings.load_config(), {})
        settings.save_config_value("display_color", "Amber")
        saved = [f for f in os.listdir(self.home) if f.startswith("config.json.corrupt-")]
        self.assertEqual(len(saved), 1)
        self.assertIn('"game_path": "/g"', self.read(os.path.join(self.home, saved[0])))
        self.assertEqual(settings.load_config(), {"display_color": "Amber"})

    def test_save_keeps_other_keys(self):
        settings.save_config_value("a", 1)
        settings.save_config_value("b", 2)
        self.assertEqual(json.loads(self.read(settings.CACHE_FILE)), {"a": 1, "b": 2})

    def test_cached_paths_read_through_load_config(self):
        settings.save_config_value("game_path", "/g")
        settings.save_config_value("ini_settings", {"height": 800, "width": 1280})
        got = settings.get_cached_data()
        self.assertEqual(got[0], "/g")
        self.assertEqual(got[3][:2], [800, 1280])


class StatsArchive(TempStateCase):
    def test_corrupt_archive_is_kept_aside_before_new_sessions_are_saved(self):
        self.write(es._archive_path(), '{"sessions": [ {"started": 1')
        with self.assertLogs("Fo76Bot", "WARNING"):
            self.assertEqual(es.load_archive()["sessions"], [])
        self.assertTrue(any(f.startswith("sessions_archive.json.corrupt-") for f in os.listdir(self.home)))

    def test_corrupt_stats_file_is_kept_aside(self):
        self.write(es.stats_path(), "{nope")
        with self.assertLogs("Fo76Bot", "WARNING"):
            self.assertIsNone(es.load())
        self.assertFalse(os.path.exists(es.stats_path()))


class UnimapIni(TempStateCase):
    def test_unreadable_ini_is_not_written_over(self):
        ini = self.write(os.path.join(self.tmp, "Fallout76Custom.ini"), "[Archive]\nmine=1\n")
        real_open = open

        def deny(path, mode="r", *a, **k):
            if path == ini and "r" in mode:
                raise PermissionError("denied")
            return real_open(path, mode, *a, **k)
        with mock.patch("builtins.open", deny):
            with self.assertRaises(PermissionError):
                unimap_install.update_ini(ini, names=["UniMap.ba2"])
        self.assertEqual(self.read(ini), "[Archive]\nmine=1\n")


class LegacyConfig(TempStateCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(settings, "CACHE_FILE", os.path.join(self.home, "config.json"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_dead_settings_are_dropped_once_and_the_rest_kept(self):
        self.write(settings.CACHE_FILE, json.dumps({"background": {"enabled": False}, "highscores_topic": "x",
                                              "display_color": "Amber",
                                              "friends": [{"name": "+A", "star": True, "john_id": "123"}]}))
        self.assertTrue(settings.drop_legacy_config())
        self.assertEqual(settings.load_config(), {"display_color": "Amber", "friends": [{"name": "+A", "star": True}]})
        self.assertFalse(settings.drop_legacy_config())


class DoNotScrapList(TempStateCase):
    def test_a_typo_in_the_hand_edited_list_is_kept_not_replaced(self):
        import scrap_db
        path = self.write(scrap_db.user_file_path(), '{"add": ["My Gun",], "remove": []}')
        with self.assertLogs("Fo76Bot", "WARNING"):
            self.assertEqual(scrap_db.user_edits(), {"add": [], "remove": []})
        kept = [f for f in os.listdir(self.home) if f.startswith(scrap_db.USER_FILE + ".corrupt-")]
        self.assertEqual(len(kept), 1)
        self.assertIn("My Gun", self.read(os.path.join(self.home, kept[0])))
        self.assertTrue(os.path.isfile(path))          # a fresh empty list is written next to it
