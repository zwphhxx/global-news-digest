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

    def test_lean_export_and_new_upload(self):
        from image_origin import export_pages, MEDIA, READER
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "reader"
            (root / "media").mkdir(parents=True)
            (root / "app.js").write_text("const imageRoute = null;")
            index = root / "articles/a/index.html"
            index.parent.mkdir(parents=True)
            known, new = ["media/" + c * 64 + ".png" for c in "ab"]
            (root / known).write_bytes(b"published")
            (root / new).write_bytes(b"pending")
            index.write_text(f'<img src="./{known}"><img src="./{new}">')
            remote = image_manifest(root)
            remote.pop(new)
            def serve(url, timeout):
                return BytesIO(json.dumps(remote).encode() if url.endswith(".json") else b"published")
            ready = configure(root, MEDIA, serve, lean=True)
            target = Path(tmp) / "pages"
            export_pages(root, target, MEDIA, ready)
            self.assertEqual(ready, {known})
            self.assertFalse((target / known).exists())
            self.assertEqual((root / known).read_bytes(), b"published")
            self.assertEqual((target / new).read_bytes(), b"pending")
            self.assertEqual(json.loads((target / "media-index.json").read_bytes()), image_manifest(root))
            self.assertEqual((target / "articles/a/index.html").read_text(),
                             f'<img src="{MEDIA}/{known}"><img src="{READER}/{new}">')
            self.assertEqual(json.loads((target / "capacity.json").read_bytes())["media"], 7)

    def test_corrupt_mirror_keeps_all_files(self):
        from image_origin import MEDIA
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "media").mkdir()
            (root / "app.js").write_text("const imageRoute = null;")
            (root / "media" / ("a"*64+".webp")).write_bytes(b"correct")
            remote = image_manifest(root)
            def serve(url, timeout):
                return BytesIO(json.dumps(remote).encode() if url.endswith(".json") else b"wrong")
            self.assertFalse(configure(root, MEDIA, serve, lean=True))

    def test_publication_accepts_only_matching_bytes(self):
        from hashlib import sha256
        from image_origin import public_image_matches
        digest = sha256(b"correct").hexdigest()
        key = "media/" + digest + ".jpg"
        def missing(path):
            raise FileNotFoundError(path)
        self.assertTrue(public_image_matches(key, digest, lambda p: b"correct"))
        self.assertTrue(public_image_matches(key, digest, missing, lambda *a, **kw: BytesIO(b"correct")))
        self.assertFalse(public_image_matches(key, digest, missing, lambda *a, **kw: BytesIO(b"bad")))

    def test_r2_partial_complete_and_dual_outage(self):
        from image_origin import MEDIA, READER, export_pages
        primary = "https://photos.example.org"
        a, b, c = ["media/" + letter * 64 + ".webp" for letter in "abc"]
        for down, github_down in [(False, False), (True, False), (True, True)]:
            with self.subTest(down=down, github_down=github_down), TemporaryDirectory() as tmp:
                root = Path(tmp) / "reader"
                (root / "media").mkdir(parents=True)
                (root / "app.js").write_text("const imageRoute = null;")
                page = Path("articles/issue/index.html")
                (root / page).parent.mkdir(parents=True)
                (root / page).write_text("".join(f'<img src="./{key}">' for key in (a,b,c)))
                for key in (a,b,c):
                    (root / key).write_bytes(b"cover")
                files = image_manifest(root)

                def serve(url, timeout):
                    github = url.startswith(MEDIA + "/")
                    if (github and github_down) or (not github and down):
                        raise TimeoutError()
                    keys = (a,b) if github else (a,)
                    if url.endswith(".json"):
                        return BytesIO(json.dumps({k:files[k] for k in keys}).encode())
                    return BytesIO(b"cover")

                backup = set()
                ready = configure(root, primary, serve, lean=True, backup=backup)
                target = Path(tmp) / "site"
                export_pages(root, target, primary, ready, backup=backup)
                self.assertEqual(ready, set() if github_down else {a,b})
                self.assertEqual(backup, set() if github_down else {a,b} if down else {b})
                for key in (a,b,c):
                    self.assertEqual((target / key).exists(), key not in ready)
                    host = MEDIA if key in backup else primary if key in ready else READER
                    self.assertIn(f'src="{host}/{key}"', (target / page).read_text())
