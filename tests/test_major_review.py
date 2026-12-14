import unittest

from backend.major_review import select_new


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
