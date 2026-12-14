import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
try:
    import source_first as route
    import voices_research as voices
    import company_reports
    import cloud_publish
finally:
    sys.path.pop(0)


class SourceFirst(unittest.TestCase):
    def setUp(self):
        settings = patch.dict(os.environ, {"GND_RESEARCH_PROVIDER": "hybrid", "GND_KIMI_API_KEY": "stub"})
        settings.start()
        self.addCleanup(settings.stop)

    def test_unsupported_numbers_or_quotes_do_not_reach_review(self):
        raw = "Issuer reports USD 35 million of sales."
        with patch.object(route, "ask") as review:
            self.assertFalse(route.supported("test", raw, "收入53", raw))
            self.assertFalse(route.supported("test", raw, "收入35", raw + "x"))
            review.assert_not_called()
            review.return_value = {"supported": "true"}
            self.assertFalse(route.supported("test", raw, "收入35", raw))
            review.return_value = {"supported": True}
            self.assertTrue(route.supported("test", raw, "收入35", raw))

    def test_only_unresolved_items_sent_to_search(self):
        rows = [{"kind":"statement", "title":name, "sources":[]} for name in ("direct", "gap")]
        report = {"sections": rows, "windowEnd":"2026-12-14T01:00:00Z"}
        call = Mock()
        with patch.object(route, "explain", side_effect=[True, ValueError()]), \
                patch("builtins.print"):
            call.return_value = {"status":"incomplete"}
            voices.enrich_trends(report, call, "stub", "model")
            request = call.call_args.args[1]
            self.assertEqual([r["index"] for r in json.loads(request["input"])["reading"]], [1])
            self.assertEqual(request["tools"][0]["search_context_size"], "low")
        with patch.object(route, "explain", return_value=True):
            voices.enrich_trends(report, self.fail, "stub", "model")

    def test_no_secret_disables_route(self):
        with patch.dict(os.environ, {"GND_KIMI_API_KEY": ""}):
            self.assertFalse(route.enabled())

    def test_draft_cannot_substitute_a_source(self):
        quote = "Issuer announces a change to the board on December 12, 2026."
        doc = {"issuer":"Example", "url":"https://example.org/news/abc", "publishedAt":"2026-12-12T12:00:00Z",
               "excerpt":quote}
        draft = {"eventId":"example-board", "title":"公司董事会调整", "paragraphs":["董事会有调整。"],
                 "published":"2026-12-12", "dateLine":"December 12, 2026", "quote":quote,
                 "sources":[{"url":"https://other.org"}]}
        with patch.object(route, "ask", side_effect=[draft, {"supported":True}]):
            self.assertEqual(route.company_event(doc, "")["sources"][0]["url"], doc["url"])
        with patch.object(route, "ask", return_value=dict(draft, published="2026-12-09")):
            self.assertIsNone(route.company_event(doc, ""))

    def test_uncovered_markets_and_exact_recovery_still_search(self):
        from datetime import datetime, timedelta, timezone
        end = datetime(2026, 12, 14, 1, tzinfo=timezone.utc)
        with patch("source_first.originals", return_value=[]) as intake, \
                patch("cloud_publish.request_openai", return_value={}) as request, \
                patch("company_reports.result_data", return_value=([], set())):
            for strict in (False, True):
                company_reports.search_window([], end-timedelta(hours=1), end, "stub", strict=strict)
            self.assertEqual(request.call_count, 2 * len(company_reports.market_queries(end)))
            intake.assert_called_once()
