import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from media_bucket import sync
from reader_store import Directory, digest


class BucketMirror(TestCase):
    def test_verified_increment_and_failure_before_switch(self):
        with TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            store = Directory(Path(tmp) / "store")
            (site / "media").mkdir(parents=True)
            key = "media/" + digest(b"photo") + ".jpg"
            (site / key).write_bytes(b"photo")
            files = {key: digest(b"photo")}
            index = site / "media-index.json"
            index.write_text(json.dumps(files))
            publish = store.path(index.name).write_bytes
            with self.assertRaisesRegex(ValueError, "Incorrect public object"):
                sync(site, store, self.fail, public_read=lambda name: b"wrong")
            self.assertFalse(store.path(index.name).exists())
            self.assertEqual(sync(site, store, publish, public_read=store.get)["verified"], 1)
            self.assertEqual(sync(site, store, self.fail, files)["verified"], 0)
            store.path(key).write_bytes(b"corrupt")
            with self.assertRaises(ValueError):
                sync(site, store, self.fail)
            index.write_text('{"../unrelated":"bad"}')
            with self.assertRaises(ValueError):
                sync(site, store, self.fail)
