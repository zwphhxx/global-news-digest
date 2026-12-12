import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from archive_days import write_calendar


class Calendar(TestCase):
    def test_local_month_boundary_and_frozen_edition(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            editions = [{"id": key, "windowEnd": "2026-11-30T"+time+"Z",
                         "stories": [{"id": "same", "topic": "energy", "details": ["body"]}]}
                        for key, time in [("a","15:59"),("b","16:00"),("c","17:00")]]
            archive = {"schema":"NEWS_MIRROR_V8","editions":editions}
            overlays = {"photo":{"schema":"p","photos":[{"editionId":"b","storyId":"same"}]},
                        "editorial":{"schema":"e","stories":[]}}
            write_calendar(root,archive,overlays)
            rows = json.loads((root/"archive/index.json").read_text())["days"]
            self.assertEqual([r["day"] for r in rows],["2026-12-01","2026-11-30"])
            self.assertEqual(rows[0]["count"],1)
            november = json.loads((root/"archive/2026-11/30.json").read_text())
            self.assertFalse(november["photoAdditions"]["photos"])
            self.assertNotIn("details",november["editions"][0]["stories"][0])
            self.assertEqual(editions[0]["stories"][0]["details"],["body"])
