import json
from io import BytesIO
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from image_origin import configure, image_manifest


class ImageOrigin(unittest.TestCase):
    def test_only_verified_files_routed(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "media").mkdir()
            app = root / "app.js"
            marker = "const imageRoute = null;"
            app.write_text(marker)
            for letter in "ab":
                (root / "media" / (letter * 64 + ".png")).write_bytes(b"test")
            remote = image_manifest(root)
            remote["media/" + "b"*64 + ".png"] = "bad"
            base = "https://example.org/site"
            configure(root, base, lambda *a, **kw: BytesIO(b"invalid"))
            self.assertEqual(app.read_text(), marker)
            configure(root, base, lambda *a, **kw: BytesIO(json.dumps(remote).encode()))
            self.assertIn("a"*64, app.read_text())
            self.assertNotIn("b"*64, app.read_text())
            with self.assertRaises(ValueError):
                configure(root, "http://example.org")
