import os
from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch

from backend.major_filter import dispositions
from backend.editorial_gaps import gap_summary
from backend.cloud_covers import response_json, caption_schema, CoverReviewUnavailable


class OptimizationChecks(TestCase):
    def test_urgent_and_s_bypass_and_only_verbatim_passes(self):
        titles = ["Routine note", "Unclear note", "Earthquake update", "Other event"]
        rows = [dict(id=str(i), title=t, url="https://example.com/a", reviewPriority="S" if i == 3 else "A")
                for i, t in enumerate(titles)]
        sentence = "The routine calendar follows the normal meeting schedule."
        touched = []
        def fetch(row):
            touched.append(row["id"])
            return sentence * 14
        def model(evidence):
            return [dict(index=0, decision="routine_calendar", quote=sentence),
                    dict(index=1, decision="routine_calendar", quote="invented text that does not appear")]
        result = dispositions(rows, fetch=fetch, classify=model)
        self.assertEqual(sorted(touched), ["0", "1"])
        self.assertEqual([row["decision"] for row in result],
                         ["routine_calendar", "refer", "protected", "protected"])

    def test_missing_source_is_referred_without_a_model_call(self):
        row = dict(id="1", title="Economic update", reviewPriority="A")
        result = dispositions([row], fetch=lambda _: "", classify=lambda _: self.fail("unexpected API call"))
        self.assertEqual(result[0]["decision"], "insufficient_or_high_risk")

    def test_kimi_cover_error_does_not_trigger_openai(self):
        with patch.dict(os.environ, {"GND_COVER_TEXT_PROVIDER": "kimi"}), patch(
            "backend.cloud_covers.kimi_response", side_effect=RuntimeError
        ):
            with self.assertRaises(CoverReviewUnavailable):
                response_json(lambda *a: self.fail("unexpected fallback"), "", "query", [],
                              caption_schema({"query": {"type": "string"}}), task="cover-query")

    def test_missing_and_failed_feeds_remain_visible(self):
        now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
        report = {"health": [{"feed": "a", "error": "connection"}, {"feed": "b",
                  "checked": "2026-12-14T11:00:00+00:00"}]}
        self.assertEqual(gap_summary(report, ["a", "b", "c"], now)["gaps"],
                         {"a": "fetch_failed", "c": "unchecked"})

    def test_changed_title_and_timestamp_on_existing_url_survive_deduplication(self):
        import sqlite3
        from backend.source_radar import FEEDS, candidates, collect, init
        db = sqlite3.connect(":memory:")
        init(db)
        now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
        feed = next(iter(FEEDS))
        url = "https://example.com/report"
        for title, hour in [("Initial report", 10), ("Material update", 11)]:
            stamp = now.replace(hour=hour).isoformat()
            collect(db, now, [feed], fetch=lambda _: [(title, url, stamp, "")])
        revised, = candidates(db, now, {url})
        self.assertTrue(revised["revised"])
        self.assertEqual(revised["title"], "Material update")
