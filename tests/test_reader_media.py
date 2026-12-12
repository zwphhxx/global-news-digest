import json
from io import BytesIO
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from reader_media import add_thumbnails, capacity, optimize_cover
try:
    from PIL import Image
except ImportError:
    Image = None


class Media(unittest.TestCase):
    def test_capacity_counts_once(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "media").mkdir()
            (root / "media/demo").write_bytes(b"abc")
            self.assertEqual(capacity(root), capacity(root))
            self.assertEqual(capacity(root)["media"], 3)

    @unittest.skipUnless(Image, "Pillow required")
    def test_pixel_safe_chart_and_unchanged_originals(self):
        original = Image.new("RGBA", (960, 640), (233, 45, 3, 0))
        original.putpixel((1, 3), (0, 2, 3, 255))
        buf = BytesIO()
        original.save(buf, "PNG")
        meta = dict(kind="reference-photo", alt="地图", credit="A")
        new, data, suffix = optimize_cover(meta, buf.getvalue(), "png")
        self.assertEqual(suffix, "webp")
        self.assertEqual(Image.open(BytesIO(data)).convert("RGBA").tobytes(), original.tobytes())
        self.assertEqual(new["credit"], "A")
        self.assertNotIn("sourceDigest", meta)
        self.assertEqual(optimize_cover(new, data, suffix)[1], data)

    @unittest.skipUnless(Image, "Pillow required")
    def test_shared_thumbnails(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "media").mkdir()
            key = "media/" + "a" * 64 + ".jpg"
            Image.new("RGB", (960, 640), "red").save(root / key)
            for name in ("news-recent", "home-index", "company-reports", "voices-reports"):
                (root / (name + ".json")).write_text(json.dumps({"reports":[{"photo":{"url":"/"+key}}]}))
            add_thumbnails(root)
            for path in root.glob("*.json"):
                doc = json.loads(path.read_bytes())
                self.assertEqual(doc["thumbnails"]["/"+key]["variants"][0]["width"], 320)
                self.assertEqual(doc["reports"][0]["photo"], {"url": "/"+key})
            self.assertEqual(len(list((root / "media/thumbs").iterdir())), 2)
