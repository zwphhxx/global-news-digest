import json
import os
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch, Mock
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
try:
    import source_first as route
    import voices_research as voices
    import company_reports
    import cloud_publish
    import collect_voices
    import company_source_intake as intake
    import desk_model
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
            self.assertEqual(route.company_event(doc)["sources"][0]["url"], doc["url"])
        with patch.object(route, "ask", return_value=dict(draft, published="2026-12-09")):
            self.assertIsNone(route.company_event(doc))

    def test_publication_evidence_accepts_dotted_month_without_relaxing_the_date(self):
        url = "https://www.sojitz.com/en/news/article/20261211.html"
        event = {"published": "2026-12-11", "publicationTimeSource": url,
                 "sources": [{"role": "primary", "url": url}], "dateLine": "Dec. 11, 2026"}
        cited = {company_reports.safe_document(url)}
        self.assertTrue(company_reports.dated_primary(event, cited))
        self.assertFalse(company_reports.dated_primary(dict(event, dateLine="Dec. 12, 2026"), cited))

    def test_official_newsroom_date_is_usable_without_inventing_an_hour(self):
        start = datetime(2026, 12, 11, 16, tzinfo=timezone.utc)
        end = start.replace(hour=17)
        listing = (b'<p><span>December 11, 2026 - </span>'
                   b'<a href="/about-us/newsroom/2026-press-release/news-release/121126">'
                   b'<span>First Hawaiian announces regulatory approvals</span></a></p>')
        body = "First Hawaiian announces regulatory approvals. December 11, 2026. " * 5
        with patch.object(intake, "fetch", return_value=(listing, "text/html", "utf-8")), patch.object(
                intake, "read_original", return_value=(body, "digest", None)):
            item, = intake.newsroom_listing(start, end)
            self.assertEqual(item["url"], intake.FHB_NEWSROOM + "/2026-press-release/news-release/121126")
            self.assertEqual(intake.capture(item, start, end, allow_date=True)["publishedDay"], "2026-12-11")
            with self.assertRaises(ValueError):
                intake.capture(item, start, end)

    def test_edgar_selection_uses_acceptance_time_not_report_date(self):
        start = datetime.fromisoformat("2026-12-08T21:00:00+00:00")
        end = datetime.fromisoformat("2026-12-08T22:00:00+00:00")
        meta = "0001326801"
        accepted = "2026-12-08T21:38:52.000Z"
        data = {"cik": meta, "filings": {"recent": {
            "form": ["144", "8-K", "8-K", "8-K"],
            "acceptanceDateTime": [accepted, accepted, accepted, "2026-12-08T20:59:59Z"],
            "accessionNumber": ["0001628280-26-077948"] * 4,
            "primaryDocument": ["ownership.htm", "meta-20261203.htm", "../wrong.htm", "older.htm"],
            "reportDate": ["2026-12-03"] * 4}}}
        with patch.object(intake, "fetch", return_value=(json.dumps(data).encode(), "application/json", "utf-8")):
            row, = intake.edgar_candidates(meta, start, end)
        self.assertEqual(row["publishedAt"], "2026-12-08T21:38:52+00:00")
        self.assertTrue(row["url"].endswith("/000162828026077948/meta-20261203.htm"))
        self.assertTrue(row["acceptanceSource"].endswith("0001628280-26-077948-index.html"))

    def test_edgar_access_denial_stops_further_requests_in_the_run(self):
        start = datetime(2026, 12, 8, 21, tzinfo=timezone.utc)
        end = start.replace(hour=22)
        for status in (403, 429):
            failure = HTTPError("https://data.sec.gov/submissions/CIK0000789019.json",
                                status, "unavailable", {}, None)
            with self.subTest(status=status), patch.object(intake, "fetch", side_effect=failure) as fetch:
                self.assertEqual(intake.collect_edgar(start, end, set()), [])
                fetch.assert_called_once()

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

    @patch.dict(os.environ, {"GND_RESEARCH_PROVIDER": "kimi"})
    def test_company_auto_never_calls_openai(self):
        from datetime import datetime, timedelta, timezone
        end = datetime(2026, 12, 14, 1, tzinfo=timezone.utc)
        start = end - timedelta(hours=1)
        with patch.object(route, "originals", return_value=[{"title": "已核公告"}]) as intake, \
                patch.object(cloud_publish, "request_openai") as openai, \
                patch.object(desk_model, "request_research", side_effect=ValueError("no evidence")) as kimi:
            self.assertEqual(company_reports.search_window([], start, end, "")[0], 1)
            kimi.assert_not_called()
            intake.return_value = []
            for strict in (False, True):
                self.assertEqual(company_reports.search_window([], start, end, "", strict=strict, expand=True), (0, []))
            self.assertEqual(kimi.call_count, 2)
            openai.assert_not_called()

    def test_supplement_is_shared_across_batches(self):
        with patch.object(desk_model, "request_research", side_effect=ValueError("no sources")), \
                patch.object(cloud_publish, "request_openai", return_value={"status":"completed"}) as search:
            research = collect_voices.limited_voice_research()
            payload = json.dumps({"reading": [{"index": 0, "editorialPriority": False},
                                              {"index": 1, "editorialPriority": True}],
                                  "topics": [{"index": 0}, {"index": 1}]})
            for _ in range(2):
                research("responses", {"max_tool_calls": 6, "input": payload}, "stub", 105)
            search.assert_called_once()
            self.assertEqual(search.call_args.args[1]["max_tool_calls"], 2)
            self.assertEqual([r["index"] for r in json.loads(search.call_args.args[1]["input"])["topics"]], [1])

    def test_verified_kimi_search_skips_supplement(self):
        response = {"status":"completed"}
        with patch.object(desk_model, "request_research", return_value=response), \
                patch.object(cloud_publish, "request_openai") as search:
            self.assertEqual(collect_voices.limited_voice_research()("responses", {}, "stub", 105), response)
            search.assert_not_called()
