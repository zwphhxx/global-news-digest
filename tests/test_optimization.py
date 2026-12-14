import os
from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch

from backend.editorial_gaps import gap_summary
from backend.cloud_covers import response_json, caption_schema, CoverReviewUnavailable


class OptimizationChecks(TestCase):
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

