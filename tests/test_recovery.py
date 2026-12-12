from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from recovery import pack, recover


class Recovery(TestCase):
    def test_corruption_and_existing_site(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            site = root / "site"
            site.mkdir()
            for name in ["app.js", "news-data.json", "media-index.json", "index.html"]:
                (site / name).write_text("const imageRoute = null;" if name == "app.js" else "{}")
            archive = root / "reader.zip"
            sha = pack(site, archive, "v1")
            self.assertEqual(sha, pack(site, root / "copy.zip", "v1"))
            self.assertEqual(recover(archive,sha,root / "restore"),"v1")
            with self.assertRaises(ValueError):
                recover(archive,sha,site)
            archive.write_bytes(b"broken")
            with self.assertRaises(ValueError):
                recover(archive,sha,root / "other")
            self.assertFalse((root / "other").exists())
