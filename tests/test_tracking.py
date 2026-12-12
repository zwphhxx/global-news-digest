import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from content_items import assign_topics
from content_indexes import write_indexes


class Tracking(unittest.TestCase):
    def record(self, kind, slug, hour, **fields):
        item = dict(contentId=slug, kind=kind, importance="A", title="原文", summary="事实",
                    sources=[{"label": "机构", "url": "https://issuer.example/news/december"}],
                    windowEnd=f"2026-12-12T{hour:02d}:00:00Z", format="report") | fields
        return {"item": item, "body": {}}

    def build(self, records):
        assign_topics(records)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            write_indexes(root, records, {})
            row, = json.loads((root / "tracking.json").read_bytes())["topics"]
            return json.loads((root / row["path"]).read_bytes())

    def test_new_perspective_does_not_mark_progress_but_new_month_and_update_do(self):
        source = self.record("news", "original", 1, topicId="sales", eventId="nov")
        initial = self.build([source])
        statement = self.record("company", "statement", 2, eventId="nov")
        joined = self.build([source, statement])
        self.assertEqual(joined["topic"]["version"], initial["topic"]["version"])
        self.assertEqual(len(joined["nodes"][0]["items"]), 2)
        later = self.record("news", "new-month", 3, topicId="sales", eventId="dec")
        update = self.record("news", "revision", 4, topicId="sales", eventId="dec", updateId="material")
        changed = self.build([source, statement, later, update])
        self.assertEqual(changed["topic"]["count"], 3)
        self.assertNotEqual(changed["topic"]["version"], initial["topic"]["version"])

    def test_only_explicit_trend_background_can_link_to_a_unique_news_document(self):
        original = self.record("news", "original", 1, topicId="policy")
        trend = self.record("voice", "trend", 2, format="trend")
        context = {"sources": original["item"]["sources"], "association": "possible"}
        trend["body"]["trendContext"] = context
        self.assertFalse(self.build([original, trend])["voices"])
        context["association"] = "explicit"
        joined = self.build([original, trend])
        self.assertEqual([row["contentId"] for row in joined["voices"]], ["trend"])
        self.assertEqual(joined["topic"]["count"], 1)
        self.assertNotIn("eventId", trend["item"])
        assign_topics([original, trend, self.record("news", "other", 3, topicId="another")])
        self.assertNotIn("topicId", trend["item"])

    def test_featured_update_attaches_to_exact_home_story(self):
        earlier = self.record("news","first",3,topicId="budget")
        current = self.record("news","final",4,topicId="budget")
        current["body"]["update"] = "两院表决通过。"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            write_indexes(root, [current, earlier], {})
            home = json.loads((root / "home-index.json").read_bytes())
            self.assertFalse(home["tracking"])
            self.assertEqual(home["items"][0]["progress"]["change"], "两院表决通过。")
            self.assertNotIn("progress",home["items"][1])
