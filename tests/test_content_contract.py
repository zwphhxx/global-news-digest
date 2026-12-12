import json
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from build import ROOT, build
from cloud_publish import ingest
from content_items import assign_events, freeze_voice_identities, make_record, voice_identity
from edition_validation import read_news_archive, timestamp, validate_archived
from prepare_reader import company_brief, prepare
from stage_edition import stage


class FrozenContract(unittest.TestCase):
    def test_company_brief_requires_issuer_and_unchanged_primary_evidence(self):
        section = {"title": "甲公司披露营收", "contentId": "company--revenue", "searchTerms": ["123267", "000001"],
                   "paragraphs": ["11月营收约3亿元"], "sources": [{"role": "primary", "url": "https://issuer.test/report"}]}
        figures = [["11月营收", "约3亿元"]]
        data = {"symbols": {"甲公司": "000001"},
                "highlights": {"company--revenue": {"figures": figures, "source": "https://issuer.test/report"}}}
        self.assertEqual(company_brief(section, data), {"issuer": "甲公司", "ticker": "000001", "figures": figures})
        self.assertEqual(company_brief(dict(section, searchTerms=["123267"], sources=[]), data), {})
        self.assertNotIn("figures", company_brief(dict(section, paragraphs=["11月营收2亿元"]), data))
        self.assertNotIn("ticker", company_brief(dict(section, title="乙公司收购甲公司"), data))
        number = {"period": "11月", "label": "营收", "value": "3", "unit": "亿元", "currency": "CNY",
                  "display": "约3亿元", "sourceUrl": "https://issuer.test/report"}
        self.assertEqual(company_brief(dict(section, numbers=[number]), {}), {"figures": figures})
        self.assertEqual(company_brief(dict(section, numbers=[dict(number, display="3亿元")]), {}), {})

    def test_submission_paths_reject_missing_end_even_if_payload_declares_legacy(self):
        examples = ROOT / "examples/editions"
        edition = json.loads(next(examples.glob("*.json")).read_text())
        edition.pop("end")
        edition["profile"] = "legacy"
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            baseline, outbox, result = (root / name for name in ("baseline", "outbox", "result"))
            build(examples, baseline)
            outbox.mkdir()
            (outbox / "edition.json").write_text(json.dumps(edition))
            for submit in (
                lambda: build(outbox, result),
                lambda: stage(baseline, outbox, result),
                lambda: ingest(root, edition, {}, timestamp("2026-12-11T00:00:00Z")),
                lambda: validate_archived(edition),
            ):
                with self.assertRaisesRegex(ValueError, "END_NEWS_V2"):
                    submit()
            self.assertFalse(result.exists())

    def test_trusted_legacy_id_cannot_mask_modified_payload(self):
        verified = ROOT / "content/editions/issue-20261210t0700z.json"
        entry = json.loads(verified.read_text())
        validate_archived(entry)
        entry["coverage"] = "changed"
        with self.assertRaisesRegex(ValueError, "Changed frozen historical edition"):
            validate_archived(entry)

    def test_full_archive_rejects_overlap_with_a_later_named_pinned_edition(self):
        with TemporaryDirectory() as scratch:
            content = Path(scratch)
            copytree(ROOT / "content/baseline", content / "baseline")
            directory = content / "editions"
            directory.mkdir()
            pinned = ROOT / "content/editions/issue-20261210t0700z.json"
            (directory / pinned.name).write_bytes(pinned.read_bytes())
            edition = json.loads(next((ROOT / "examples/editions").glob("*.json")).read_text())
            edition.update(id="issue-20261210t0650z", windowStart="2026-12-10T06:40:00Z",
                           windowEnd="2026-12-10T06:50:00Z", publishedAt="2026-12-10T06:51:00Z")
            (directory / (edition["id"] + ".json")).write_text(json.dumps(edition))
            with self.assertRaisesRegex(ValueError, f"overlaps {pinned.stem}"):
                read_news_archive(content)

    def test_same_raw_event_id_different_evidence_does_not_join_columns(self):
        url = "https://example.org/company/disclosures"
        records = []
        for kind, subject, action in (("news", "Firm A", "January revenue"), ("company", "Firm B", "asset sale")):
            body = {"eventIdentity": {"subject": subject, "action": action, "date": "2026-12-10", "sourceUrl": url}}
            records.append(make_record(f"{kind}--test", kind, {}, body, {}, [{"label": "Issuer", "url": url}],
                                       title=action, summary=action, format="report", eventId="reused-id",
                                       sourcePublishedAt="2026-12-10"))
        pending = assign_events(records, [])
        self.assertEqual(len(pending), 1)
        self.assertNotEqual(records[0]["item"]["eventId"], records[1]["item"]["eventId"])

    def test_voice_identity_survives_reordering_title_and_media(self):
        report = {"id": "voices-20261210t07z", "sections": [{"title": "两家公司披露新进展"}, {"title": "国际市场"}]}
        freeze_voice_identities(report)
        titles = [section["contentId"] for section in report["sections"]]
        report["sections"][0].update(title="企业披露了新进展", photo={"url": "https://example.org/image.jpg"})
        report["sections"].reverse()
        self.assertEqual(
            [voice_identity(report, section, position, {})[0] for position, section in enumerate(report["sections"], 1)],
            titles[::-1],
        )


class ContentProjection(unittest.TestCase):
    def test_all_archive_items_are_stable_and_reviewed_links_are_specific(self):
        with TemporaryDirectory() as scratch:
            out = Path(scratch)
            left, right = out / "a", out / "b"
            prepare(ROOT / "content", left)
            prepare(ROOT / "content", right)
            aliases = json.loads((left / "legacy-index.json").read_text())["entries"]
            self.assertEqual((left / "legacy-index.json").read_bytes(), (right / "legacy-index.json").read_bytes())
            items = {}
            for key, identifier in aliases.items():
                ref = f"articles/{identifier}/item.json"
                body = (left / ref).read_bytes()
                self.assertEqual(body, (right / ref).read_bytes())
                item = json.loads(body)["item"]
                self.assertEqual(item["contentId"], identifier)
                self.assertTrue(item["sources"], key)
                items[identifier] = item
            for news, company in (
                ("tsmc-november-revenue-20261210", "tsmc-november-revenue-2026-12-10"),
                ("cumi-infineon-india-sic-wafer-partnership-20261210", "infineon-cumi-india-sic-wafer-partnership-2026-12-10"),
            ):
                news_item, company_item = items["news--" + news], items["company--" + company]
                self.assertNotEqual(news_item["contentId"], company_item["contentId"])
                self.assertEqual(news_item["eventId"], company_item["eventId"])
            different_event = items["news--tsmc-arizona-investment-clarification-20261205"]
            self.assertNotEqual(different_event.get("eventId"), items["news--tsmc-november-revenue-20261210"]["eventId"])
