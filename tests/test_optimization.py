import os
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend.desk_reconcile import Reconcile, archive_receipt, history_receipt
from backend.editorial_shadow import observe
from backend.editorial_gaps import gap_summary
from backend.cloud_covers import response_json, caption_schema, CoverReviewUnavailable
from backend.major_filter import dispositions
from backend.source_radar import FEEDS, candidates, collect, init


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

    def test_shadow_requires_evidence_and_preserves_protected_leads(self):
        sentence = "The agency released a binding regulation with an effective date."
        rows = [dict(id=str(i), title=t, url=f"https://example.com/{i}", reviewPriority=grade)
                for i, (t, grade) in enumerate([("Agency announcement", "A"), ("Earthquake", "A"), ("Major news", "S")])]
        result = dispositions(rows, fetch=lambda _: sentence * 12,
                              classify=lambda _: [dict(index=0, decision="refer", quote=sentence,
                                  draft="该机构公布了一份有约束力的规定。接下来需要核对正式文本中的适用范围。",
                                  nextCheck="查阅机构发布的正式规定")])
        draft = result[0]["draft"]
        self.assertEqual(draft["quote"], sentence)
        self.assertTrue(draft["reviewRequired"])
        self.assertEqual([r["decision"] for r in result], ["refer", "protected", "protected"])
        failed = dispositions(rows, fetch=lambda _: sentence * 12, classify=lambda _: [])
        self.assertEqual(failed[0]["decision"], "review_unavailable")

    def test_shadow_counts_whole_batch_wakes_and_limits_hourly_calls(self):
        now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
        rows = [dict(id=str(i), title=f"Weekly agenda {i}", url=f"https://example.com/{i}",
                     published=now.isoformat(), reviewPriority="A") for i in range(2)]
        inbox = dict(asOf=now.isoformat(), candidates=rows)
        with sqlite3.connect(":memory:") as db:
            result = observe(db, inbox, [], assess=lambda rows: [
                dict(id=rows[0]["id"], grade="A", decision="routine_calendar",
                     excerptSha256="a" * 64, quoteSha256="b" * 64),
                dict(id=rows[1]["id"], grade="A", decision="refer"),
            ])
            self.assertEqual(result["wouldHold"], 1)
            self.assertFalse(result["wouldAvoidWake"])
            self.assertEqual(observe(db, inbox, [], assess=lambda _: self.fail("Duplicate paid call"))["status"],
                             "already_attempted")
            dispatch = observe(db, inbox, [], dispatch=True, assess=lambda rows: [
                dict(id=row["id"], grade="A", decision="refer") for row in rows
            ])
            self.assertEqual(dispatch["status"], "observed")
            self.assertTrue(dispatch["reviewDispatch"])
            self.assertEqual(observe(db, inbox, [], dispatch=True,
                                     assess=lambda _: self.fail("Duplicate dispatch call"))["status"],
                             "already_attempted")
            later = {**inbox, "asOf": (now + timedelta(hours=24)).isoformat()}
            self.assertEqual(observe(db, later, [], assess=lambda _: self.fail("Paid call after observation"))["status"],
                             "observation_ended")

    def test_source_update_survives_normalized_url_deduplication(self):
        with sqlite3.connect(":memory:") as db:
            init(db)
            now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
            feed = next(iter(FEEDS))
            url = "https://example.com/report"
            for title, stamp in [("Initial report", now - timedelta(hours=1)), ("Material update", now)]:
                collect(db, now, [feed], fetch=lambda _: [(title, url + "?utm_campaign=source", stamp.isoformat(), "")])
            revised, = candidates(db, now, {url})
            self.assertTrue(revised["revised"])
            self.assertEqual(revised["title"], "Material update")

    def test_release_receipt_detects_drift_and_keeps_missing_covers_visible(self):
        fixture = Path(__file__).resolve().parents[1] / "content/editions/issue-20261214t1617z.json"
        issue = json.loads(fixture.read_bytes())
        issue["stories"][0].pop("photo", None)
        archive = json.dumps({"editions": [issue]}).encode()
        story = issue["stories"][0]
        public = {"reader-release.json": json.dumps({"commit": "main", "sha256": {
            "news-data.json": sha256(archive).hexdigest()}}).encode(), "news-data.json": archive,
            f'articles/news--{story["id"]}/item.json': json.dumps({"body": story}).encode()}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / fixture.name).write_bytes(fixture.read_bytes())
            receipt = archive_receipt(root, "main", read=public.__getitem__)
            self.assertEqual(receipt["recentIssues"][0]["missingCovers"], [story["id"]])
            self.assertEqual(archive_receipt(root, "new", read=public.__getitem__)["status"], "deployment_pending")
            public["news-data.json"] = b"{}"
            with self.assertRaisesRegex(ValueError, "deployed manifest"):
                archive_receipt(root, "main", read=public.__getitem__)

    def test_history_receipt_distinguishes_pending_conflict_and_overlaps(self):
        first = dict(id="first", windowStart="2026-12-14T12:00:00Z", windowEnd="2026-12-14T13:00:00Z",
                     story_ids=["story-1"])
        second = dict(id="second", windowStart="2026-12-14T12:55:00Z", windowEnd="2026-12-14T14:00:00Z",
                      story_ids=["story-1"])
        third = dict(id="third", windowStart="2026-12-14T14:05:00Z", windowEnd="2026-12-14T15:00:00Z",
                     story_ids=["story-3"])
        report = history_receipt([third, first, second], {"first": first, "second": dict(second, total=2)})
        self.assertEqual(report["exactPublicIssues"], 1)
        self.assertEqual(report["awaitingPublic"], ["third"])
        self.assertEqual(report["conflictingIssues"], ["second"])
        self.assertEqual(report["duplicateStoryIds"], ["story-1"])
        self.assertEqual(report["overlappingWindows"], [["first", "second"]])
        self.assertEqual(report["uncoveredWindows"][0]["seconds"], 300)

    def test_recovery_does_not_dispatch_over_an_existing_request(self):
        now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
        watcher = Reconcile("owner/repo", now, True)
        runs = [{"status": "completed", "event": "workflow_dispatch", "created_at": now.isoformat()}]
        with patch.object(watcher, "api", side_effect=[{"tree": []}, {"workflow_runs": runs}]), \
                patch.object(watcher, "gh") as dispatch:
            self.assertEqual(watcher.missing_slot("workflow", "tree", "expected", now), "already_requested")
            dispatch.assert_not_called()

    def test_legacy_snapshot_can_identify_test_signal_without_hiding_missing_real_batch(self):
        now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
        watcher = Reconcile("owner/repo", now, False)
        with patch("backend.desk_reconcile.subprocess.run"), patch(
                "backend.desk_reconcile.subprocess.check_output",
                side_effect=["commit\n", b'{"test":true,"batch":"123","leads":[]}'],
        ):
            result = watcher.legacy_batches({"123.json", "456.json"}, now.isoformat())
        self.assertEqual(result, {"123.json": "test"})

    @patch.dict(os.environ, {"COMPANIES": "true"})
    def test_cloud_publication_checks_latest_closed_company_window(self):
        now = datetime(2026, 12, 14, 17, 9, tzinfo=timezone.utc)
        watcher = Reconcile("owner/repo", now, True)
        with patch.object(watcher, "missing_slot") as slot:
            watcher.companies(after_publication=True)
        slot.assert_called_once_with("collect-companies.yml", "gnd-publication-state:runs",
                                     "company-20261214-170000z.json", now.replace(minute=0),
                                     "-f", "recover=true", read_receipt=True)

