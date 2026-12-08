import json
import tempfile
import unittest
from pathlib import Path

from backend.build import ROOT, build


class ArchiveBuild(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = Path(temp.name) / "issues"
        self.source.mkdir()
        self.out = Path(temp.name) / "dist"
        self.issue = json.loads(next((ROOT / "examples/editions").glob("*.json")).read_text())
        self.save("first")

    def save(self, name):
        (self.source / f"{name}.json").write_text(json.dumps(self.issue))

    def test_duplicate_input_is_idempotent(self):
        self.save("retry")
        build(self.source, self.out)
        archive = json.loads((self.out / "news-data.json").read_text())
        self.assertEqual(archive["editions"], [self.issue])
        self.assertNotIn("demo", archive)

    def test_conflict_preserves_last_build(self):
        build(self.source, self.out)
        target = self.out / "news-data.json"
        before = target.read_bytes()
        self.issue["stories"][0]["title"] = "Different title"
        self.save("conflict")
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            build(self.source, self.out)
        self.assertEqual(target.read_bytes(), before)

    def test_invalid_source_and_counts(self):
        for key, value in (("url", "javascript:alert(1)"), ("level", "S")):
            with self.subTest(key=key):
                story = self.issue["stories"][0]
                original = story[key]
                story[key] = value
                self.save("first")
                with self.assertRaises(ValueError):
                    build(self.source, self.out)
                story[key] = original
