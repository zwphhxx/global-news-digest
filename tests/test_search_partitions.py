from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from search_partitions import write_parts, day


class Partitions(unittest.TestCase):
    def test_beijing_transition_and_dates(self):
        self.assertEqual(day({"sourcePublishedAt":"2026-11-30T16:00:00Z"}), "2026-12-01")
        self.assertEqual(day({"sourcePublishedAt":"2026-11-30"}), "2026-11-30")
        self.assertEqual(day({"collectedAt":"2026-11-30T15:59:59Z"}), "2026-11-30")

    def test_bounded_no_lost_records(self):
        with TemporaryDirectory() as d:
            data = [dict(kind="news", contentId=str(i), title="记录", sources=[], media="large",
                         sourcePublishedAt="2026-11-30" if i%2 else "2026-12-01") for i in range(8200)]
            root = Path(d)
            parts = write_parts(root, {"news": data})
            self.assertEqual(parts[0]["last"], "2026-12-01")
            records = [row for part in parts for row in json.loads((root/part["path"]).read_bytes())["items"]]
            self.assertTrue(all(0 < p["count"] <= 160 for p in parts))
            self.assertCountEqual([r["contentId"] for r in records], [r["contentId"] for r in data])
            self.assertTrue(all("media" not in r for r in records))
