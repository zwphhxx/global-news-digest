import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from reader_store import Directory, publish, restore, read_manifest


class Snapshot(unittest.TestCase):
    def test_incremental_offline_rollback_and_missing_object_fail_closed(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            site = root / "site"
            (site / "media").mkdir(parents=True)
            (site / "media/a.jpg").write_bytes(b"pixels")
            (site / "index.html").write_text('<html lang="zh"><img src="./media/a.jpg">')
            store = Directory(root / "store")
            one, added = publish(site, store)
            self.assertEqual(added, 2)
            self.assertEqual(publish(site, store, one), (one, 0))
            (site / "index.html").write_text("new")
            two, added = publish(site, store, one)
            self.assertEqual(added, 1)
            restore(store, one, root / "cold")
            self.assertEqual((root / "cold/media/a.jpg").read_bytes(), b"pixels")
            restore(store, one, root / "edge", "https://cdn.example.org")
            self.assertFalse((root / "edge/media").exists())
            self.assertIn('src="https://cdn.example.org/images/', (root / "edge/index.html").read_text())
            store.path(read_manifest(store, two)["index.html"]).write_bytes(b"wrong")
            with self.assertRaises(ValueError):
                restore(store, two, root / "broken")
            self.assertFalse((root / "broken").exists())
            with self.assertRaises(ValueError):
                store.get("../site/index.html")
