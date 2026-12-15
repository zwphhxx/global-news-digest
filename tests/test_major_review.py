import unittest

from backend.major_review import select_new
from backend.review_routing import partition


class MajorReview(unittest.TestCase):
    def test_same_source_and_publication_only_signals_once(self):
        lead = {"id": "first", "title": "Quake reported", "published": "2026-12-13T21:13:00Z",
                "url": "https://example.org/report?utm_source=feed"}
        duplicate = {**lead, "id": "syndicated", "url": "https://www.example.org/report"}
        update = {**duplicate, "id": "update", "title": "New rescue toll", "published": "2026-12-14T00:55:00Z"}
        batch = {"leads": [lead], "test": False}
        self.assertEqual(select_new([duplicate, update], [], [batch], []), [update])
        self.assertEqual(select_new([lead, duplicate], [], [], []), [lead])

    def test_compares_known_source_and_timestamp_with_archive(self):
        lead = {"id": "duplicate", "title": "Quake reported", "published": "2026-12-13T21:13:00Z",
                "url": "https://example.org/report"}
        archived = {"stories": [{"title": "地震通报", "url": lead["url"], "reportedAt": lead["published"]}]}
        self.assertEqual(select_new([lead], [], [], [archived]), [])

    def test_gate_requires_bound_evidence_and_protects_material_updates(self):
        stamp = "2026-12-14T12:30:00Z"
        lead = {"id": "routine", "title": "Weekly agenda", "published": stamp,
                "url": "https://example.org/agenda", "reviewPriority": "A"}
        vote = {**lead, "grade": "A", "decision": "routine_calendar", "excerptSha256": "a" * 64,
                "quoteSha256": "b" * 64}
        result = {"status": "observed", "runId": "123", "inboxAsOf": stamp, "results": [vote]}
        self.assertEqual(partition([lead], result, run_id="123", as_of=stamp), ([], [lead]))
        rejected = [dict(lead, reviewPriority="S"), dict(lead, revised=True),
                    dict(lead, title="Weekly agenda and earthquake response"),
                    dict(lead, url="https://example.org/other"), dict(lead, title="A new law was adopted")]
        for row in rejected:
            with self.subTest(row=row):
                self.assertEqual(partition([row], result, run_id="123", as_of=stamp), ([row], []))
        self.assertEqual(partition([lead], result, run_id="124", as_of=stamp), ([lead], []))
        self.assertEqual(partition([lead], dict(result, status="unavailable"), run_id="123", as_of=stamp), ([lead], []))

    def test_revision_and_grade_upgrade(self):
        lead = {"id": "first", "title": "Same headline", "published": "2026-12-15T10:00:00Z",
                "url": "https://example.org/report", "reviewPriority": "A"}
        self.assertEqual(select_new([dict(lead, reviewPriority="S")], ["first"], [{"leads": [lead]}], []),
                         [dict(lead, reviewPriority="S")])
        revised = dict(lead, id="new", revised=True, published="2026-12-15T11:00:00Z")
        archived = {"stories": [dict(lead, reportedAt=lead["published"])]}
        self.assertEqual(select_new([revised], [], [], [archived]), [revised])
