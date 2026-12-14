from datetime import timedelta
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from company_publication import collect_due, collect_one, collect_photos, due_windows, read_public, window_id
from company_reports import CompanySearchUnavailable, ROOT, filing_document, make_report, within_window
from edition_validation import timestamp
from publication import Store


class CompanyRecovery(unittest.TestCase):
    start = timestamp("2026-12-11T05:00:00Z")
    end = timestamp("2026-12-11T06:00:00Z")
    section = json.loads((ROOT / "content/companies/companies-20261211t03z.json").read_bytes())["sections"][0]

    def test_company_recovery_fills_one_sheet_and_freezes_each_success(self):
        rows = [{"eventId": f"case-{n}"} for n in range(11)]
        report = dict(id="companies-20261211t03z", sections=rows, windowStart=self.start.isoformat(), windowEnd=self.end.isoformat())

        def fill(data, staging, secret):
            self.assertEqual(data["sections"], rows[:9])
            for row in data["sections"][::2]:
                row["photo"] = {"url": "https://example.org/" + row["eventId"]}

        with TemporaryDirectory() as temp, patch("company_publication.read_reports", return_value=[report]), patch(
                "company_publication.persist_git_state"), patch("company_publication.fill_company_photos", side_effect=fill) as render:
            store = Store(Path(temp) / "state")
            self.assertTrue(collect_photos(store, Path(temp) / "companies", "companies-20261211t03z", "test"))
            render.assert_called_once()
            self.assertEqual({p["payload"]["storyId"] for p in store.pending()},
                             {row["eventId"] for row in rows[:9:2]})

    def test_only_due_windows_are_considered_after_grace(self):
        now = timestamp("2026-12-11T06:20:00Z")
        self.assertEqual(due_windows(now, False), [(self.start, self.end)])
        self.assertEqual(due_windows(now, True)[-1][1], self.start)

    def test_event_wake_up_prioritizes_regular_scan_and_keeps_history_separate(self):
        now = timestamp("2026-12-11T06:45:00Z")
        with patch("company_publication.receipt_for", return_value={}), patch(
                "company_publication.collect_one", side_effect=[False, True]) as scan:
            self.assertTrue(collect_due(None, None, now, "recover", "test"))
        self.assertEqual(scan.call_args_list[0].args[2:4], ([(self.start, self.end)], "refresh"))
        windows, trigger = scan.call_args_list[1].args[2:4]
        self.assertEqual(trigger, "recover")
        self.assertTrue(windows)
        self.assertTrue(all(end <= self.end - timedelta(hours=1) for _, end in windows))

    def test_recovery_checks_overdue_originals_without_repeating_failed_search(self):
        now = timestamp("2026-12-11T06:45:00Z")
        with TemporaryDirectory() as temp, patch("company_publication.persist_git_state"), patch(
                "company_publication.search_window", side_effect=[CompanySearchUnavailable, (0, [])]
        ) as search:
            root = Path(temp)
            self.assertFalse(collect_due(Store(root / "state"), root, now, "recover", "test"))
        self.assertEqual(search.call_count, 2)
        self.assertFalse(search.call_args_list[0].kwargs["skip_kimi_search"])
        self.assertTrue(search.call_args_list[1].kwargs["skip_kimi_search"])
        self.assertTrue(search.call_args_list[1].kwargs["strict"])

    def test_strict_backfill_requires_timestamp_and_primary_time_source(self):
        row = {"publishedAt": "2026-12-11T13:30:00+08:00", "sources": self.section["sources"],
               "publicationTimeSource": self.section["sources"][0]["url"]}
        self.assertTrue(within_window(row, self.start, self.end))
        self.assertFalse(within_window({**row, "publishedAt": "2026-12-11"}, self.start, self.end))
        self.assertFalse(within_window({**row, "publishedAt": self.end.isoformat()}, self.start, self.end))
        self.assertFalse(within_window({**row, "publicationTimeSource": "https://example.com/other"}, self.start, self.end))

    def test_issuer_list_cannot_be_used_instead_of_the_specific_filing(self):
        self.assertFalse(filing_document("https://www.cninfo.com.cn/new/disclosure/stock?stockCode=688798"))
        self.assertFalse(filing_document("https://www.cninfo.com.cn/new/commonUrl/pageOfSearch?code=688798"))
        self.assertTrue(filing_document("https://static.cninfo.com.cn/finalpage/2026-12-11/1225719190.PDF"))

    def test_incomplete_search_is_retryable_and_frozen_issue_is_reused(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root / "state")
            windows = [(self.start, self.end)]
            directory = root / "companies"
            with patch("company_publication.persist_git_state"), patch(
                    "company_publication.search_window", side_effect=[(0, []), (1, [self.section])]) as search:
                self.assertFalse(collect_one(store, directory, windows, "schedule", "test"))
                self.assertEqual(store.run(window_id(self.end))["status"], "partial")
                self.assertTrue(collect_one(store, directory, windows, "recover", "test"))
                packet, = list(store.pending())
                self.assertEqual(packet["payload"]["sections"], [self.section])
                self.assertFalse(collect_one(store, directory, windows, "recover", "test"))
                self.assertEqual(search.call_count, 2)

    def test_search_backoff_preserves_failure_and_still_revisits_originals(self):
        with TemporaryDirectory() as temp, patch("company_publication.persist_git_state"), patch(
                "company_publication.search_window", side_effect=[CompanySearchUnavailable, (0, []), (1, [self.section])]
        ) as search:
            root = Path(temp)
            store = Store(root / "state")
            windows = [(self.start, self.end)]
            self.assertFalse(collect_one(store, root, windows, "schedule", "test"))
            self.assertFalse(collect_one(store, root, windows, "recover", "test"))
            self.assertTrue(search.call_args.kwargs["skip_kimi_search"])
            self.assertEqual(store.run(window_id(self.end))["failureStage"], "kimi-search-evidence")
            self.assertTrue(collect_one(store, root, windows, "backfill", "test"))
            self.assertFalse(search.call_args.kwargs["skip_kimi_search"])

    def test_readback_requires_archive_and_matching_independent_article(self):
        section = {key: value for key, value in self.section.items() if key != "photo"}
        report = make_report(self.start, self.end, [section])
        section["eventId"] = "one"
        archive = {**report, "sections": [{**section, "contentId": "company--one",
                                             "readingLead": "补充导语", "glossary": [], "photo": {"url": "/media/added.jpg"}}]}
        data = {
            "company-reports.json": {"reports": [archive]},
            "legacy-index.json": {"entries": {f"company/{report['id']}/1": "company--one"}},
            "articles/company--one/item.json": {"item": {"title": section["title"]}, "body": section},
        }
        packet = {"kind": "company", "payload": report, "media": {}}
        with patch("company_publication.public_bytes", side_effect=lambda key: json.dumps(data[key]).encode()):
            self.assertTrue(read_public(packet))
            data["articles/company--one/item.json"]["item"]["title"] = "stale"
            self.assertFalse(read_public(packet))


    def test_retired_company_requires_canonical_copy_and_bookmark(self):
        original = dict(self.section, eventId="retired")
        canonical = dict(self.section, eventId="canonical", title="核对过的主稿")
        report = make_report(self.start, self.end, [original])
        data = {
            "company-reports.json": {"reports": [{"id": "previous", "sections": [canonical]}]},
            "legacy-index.json": {"entries": {f"company/{report['id']}/1": "company--canonical"}},
            "articles/company--retired/item.json": {"item": {"canonicalId": "company--canonical"}, "body": canonical},
            "articles/company--canonical/item.json": {"item": {"title": canonical["title"]}, "body": dict(canonical)},
        }
        packet = {"kind": "company", "payload": report, "media": {}}
        with patch("company_publication.public_bytes", side_effect=lambda key: json.dumps(data[key]).encode()), patch(
                "company_publication.reading_aliases", return_value={"company--retired": "company--canonical"}), patch(
                "company_publication.read_reports", return_value=[{"id": "previous", "sections": [canonical]}]):
            self.assertTrue(read_public(packet))
            data["articles/company--canonical/item.json"]["body"]["sources"] = []
            self.assertFalse(read_public(packet))
            data["articles/company--canonical/item.json"]["body"] = canonical
            data["articles/company--retired/item.json"]["item"]["canonicalId"] = "other"
            self.assertFalse(read_public(packet))
