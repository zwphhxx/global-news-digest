import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from build import ROOT, build
from stage_edition import stage


class Release(unittest.TestCase):
    def test_missing_asset_then_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old, payload, output = [root / n for n in ("baseline", "payload", "preview")]
            build(ROOT / "examples/editions", old)
            payload.mkdir()
            index = old / "news-data.json"
            archive = json.loads(index.read_text())
            issue = archive["editions"].pop(0)
            index.write_text(json.dumps(archive))
            original = index.read_bytes()
            issue["stories"][0]["photo"] = {"url": "/media/test.webp"}
            (payload / "edition.json").write_text(json.dumps(issue))
            with self.assertRaisesRegex(ValueError, issue["stories"][0]["id"]):
                stage(old, payload, output)
            self.assertFalse(output.exists())
            self.assertEqual(index.read_bytes(), original)
            (payload / "media").mkdir()
            (payload / "media/test.webp").write_bytes(b"fixture")
            first = stage(old, payload, output)
            second = stage(output, payload, root / "retry")
            self.assertEqual(first, second)
            self.assertEqual(first["editions"], 2)
