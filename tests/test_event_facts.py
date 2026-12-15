from datetime import datetime, timezone
import unittest
from backend.event_facts import index_editions, independent_record, overview

NOW = datetime(2026, 12, 15, 15, tzinfo=timezone.utc)
STORY = dict(id="one", level="A", title="Example", url="https://agency.example/item",
             summary="Fact", evidence="Evidence", eventIdentity={"subject": "Instrument"},
             sources=[{"url": "https://paper.example/item"}])
EDITION = dict(id="issue", windowEnd=NOW.isoformat(), stories=[STORY])


class FactIndex(unittest.TestCase):
    def test_rebuild_and_fingerprint(self):
        idx = index_editions([EDITION], NOW)
        self.assertTrue(independent_record(idx[0]))
        self.assertEqual(overview(idx)[0]["story"], "one")
        self.assertNotEqual(idx[0]["sha256"], index_editions(
            [dict(EDITION, stories=[dict(STORY, summary="Updated")])], NOW)[0]["sha256"])
        self.assertFalse(independent_record(index_editions(
            [dict(EDITION, stories=[dict(STORY, sources=[])])], NOW)[0]))

    def test_excludes_future_and_old(self):
        self.assertEqual(index_editions([dict(EDITION, windowEnd="2026-12-11T00:00:00Z"),
                                       dict(EDITION, windowEnd="2026-12-16T00:00:00Z")], NOW), [])

    def test_online_requires_identical_fact_record(self):
        from backend.event_facts import online_facts
        import json
        idx = index_editions([EDITION], NOW)
        self.assertEqual(online_facts(idx, NOW, read=lambda _: json.dumps({"editions":[EDITION]})), idx)
        changed = dict(EDITION, stories=[dict(STORY, summary="Different fact")])
        self.assertEqual(online_facts(idx, NOW, read=lambda _: json.dumps({"editions":[changed]})), [])
        self.assertEqual(online_facts(idx, NOW, read=lambda _: "{}"), [])
