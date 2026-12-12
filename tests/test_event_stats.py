"""Session stats and their history (event_stats)."""
import json
import os

import event_stats as es
from tests.helpers import TempStateCase


def session(started, joined=1, updated=None):
    """A saved session started at `started` with `joined` seasonal events."""
    kinds = {str(k): {f: 0 for f in es.FIELDS} for k in es.KINDS}
    kinds["0"]["joined"] = joined
    return {"started": started, "updated": updated or started, "last": "", "kinds": kinds}


class Stats(TempStateCase):
    """Counting, archiving, merging and importing sessions."""
    def test_record_and_new_session_keep_history(self):
        """A new session starts at zero and the old one moves to the history."""
        es.new_session()
        es.record(0, "joined", "Test")
        es.record(0, "completed", "Test")
        first = es.load()
        self.assertEqual(first["kinds"]["0"]["completed"], 1)
        self.assertEqual(es.stats_path(), os.path.join(self.home, es.STATS_FILE))
        es.new_session()
        data = es.load()
        self.assertEqual(data["kinds"]["0"]["completed"], 0)
        self.assertEqual(es.history_of(data)[0]["kinds"]["0"]["completed"], 1)

    def test_record_rejects_unknown_kind_or_field(self):
        """A wrong kind or field changes nothing and says so."""
        self.assertFalse(es.record(99, "joined"))
        self.assertFalse(es.record(0, "exploded"))

    def test_merge_keeps_one_copy_per_session_newest_update_wins(self):
        """The same session from two files counts once, as last updated."""
        merged = es._merge([session(100.0, joined=1, updated=110), session(100.0, joined=5, updated=120),
                            session(200.0)])
        self.assertEqual([es._key(s) for s in merged], [200000, 100000])
        self.assertEqual(merged[1]["kinds"]["0"]["joined"], 5)

    def test_import_from_another_install_is_counted_once(self):
        """Another install's sessions are imported, and importing again adds nothing."""
        other = os.path.join(self.tmp, "John76_old")
        for f in ("ui.py", "testmain.py"):
            self.write(os.path.join(other, "src", f), "")
        self.assertTrue(es.is_install(other))
        self.write(os.path.join(other, es.STATS_FILE),
                   json.dumps({"history": [session(50.0)], **session(60.0)}))
        self.assertEqual(es.import_installs(folders=[other]), 2)
        self.assertEqual(es.import_installs(folders=[other]), 0)      # unchanged file: skipped
        self.assertEqual(len(es.all_history()), 2)
