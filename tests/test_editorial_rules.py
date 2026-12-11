from datetime import datetime, timezone
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.company_reports import fill_company_photos, make_sections, safe_document
from backend.editorial_rules import publication_review, text_issues, trend_evidence

KIMBERLY = "https://kimberlyclark.gcs-web.com/news-releases/news-release-details/kimberly-clark-completes-acquisition-kenvue-creating-preeminent"
TSMC = "https://pr.tsmc.com/chinese/news/3361"
CUMI = "https://nsearchives.nseindia.in/corporate/CARBORUNIV_10122026193104_reg_30_sd.pdf"


class EditorialQuality(unittest.TestCase):
    def test_bad_translation_date_currency_and_copy_are_distinct_findings(self):
        issues = text_issues("热搜｜Giancarlo 埃斯波西托语Name", ["本期统计日期为2026-02-30，按照正式公告计算。",
                                                          "本期统计日期为2026-02-30，按照正式公告计算！"])
        self.assertEqual(set(issues), {"abnormal-text", "invalid-date", "repeated-copy"})
        self.assertEqual(text_issues("风景名胜镇", []), ["ambiguous-entity"])
        row = {"value": 561907, "unit": "百万元", "currency": "TWD", "period": "2026-11", "sourceUrl": TSMC}
        item = {"title": "台积电11月合并营收", "paragraphs": ["公司披露11月合并营收5619.07亿新台币。"], "numbers": [row]}
        self.assertEqual(publication_review(item, {TSMC}), [])
        self.assertEqual(publication_review({**item, "numbers": [{**row, "currency": "NTD", "period": ""}]}, set()),
                         ["invalid-currency", "missing-statistical-period", "unsubstantiated-number"])

    def test_cumi_proposal_cannot_be_accepted_as_a_closed_transaction(self):
        item = {"title": "CUMI与英飞凌公布合作计划", "paragraphs": ["CUMI计划五年投入约1.41亿美元，仍取决于补贴与审批。"],
                "transactionStage": "proposed",
                "numbers": [{"value": "1.41", "unit": "亿元", "currency": "USD", "period": "拟议项目五年",
                             "sourceUrl": CUMI}]}
        self.assertEqual(publication_review(item, {CUMI}), [])
        self.assertIn("transaction-stage-mismatch",
                      publication_review({**item, "paragraphs": ["CUMI已完成交割。"]}, {CUMI}))

    def test_non_tech_transaction_retains_primary_and_allows_a_material_update(self):
        date = datetime(2026, 11, 2, 18, tzinfo=timezone.utc)
        item = {
            "eventId": "kimberly-clark-kenvue-close-2026-11-02", "published": "2026-11-02",
            "title": "金佰利完成收购Kenvue", "importance": "A", "transactionStage": "closed",
            "paragraphs": ["金佰利宣布已完成对消费健康企业Kenvue的收购。", "Kenvue股东每股获得3.50美元现金及0.14625股金佰利股票。"],
            "sources": [{"label": "金佰利公告", "url": KIMBERLY, "role": "primary"}],
            "searchTerms": ["金佰利", "Kenvue", "KMB", "KVUE"],
        }
        cited = {safe_document(KIMBERLY)}
        [original] = make_sections([item], cited, [], date)
        self.assertEqual(original["transactionStage"], "closed")
        self.assertEqual(original["homepagePriority"], 2)
        self.assertEqual(make_sections([item], cited, [{"sections": [original]}], date), [])
        update = {**item, "paragraphs": [*item["paragraphs"], "Kenvue股票自11月2日开市起停止交易。"],
                  "materialUpdate": {"fact": "Kenvue股票自2026年11月2日开市起停止交易。", "sourceUrl": KIMBERLY}}
        [new] = make_sections([update], cited, [{"sections": [original]}], date)
        self.assertEqual(new["eventId"], original["eventId"])
        self.assertNotEqual(new["articleId"], original["eventId"])
        self.assertEqual(make_sections([update], cited, [{"sections": [original, new]}], date), [])

    def test_company_cover_uses_independent_article_id_for_material_updates(self):
        base = {"eventId": "kimberly-clark-kenvue-close-2026-11-02", "title": "金佰利公告",
                "paragraphs": ["金佰利公告的正文。"], "sources": []}
        report = {"id": "companies-20261102t18z", "sections": [
            {**base, "articleId": "update-1"}, {**base, "articleId": "update-2"},
        ]}

        def render(content, jobs, secret, request, existing, save):
            for _, _, story in jobs:
                save({"storyId": story["id"], "photo": {"url": f"https://example.org/{story['id']}.jpg"}})

        with patch("cloud_covers.render_covers", side_effect=render):
            fill_company_photos(report, Path("."), "fixture")
        self.assertEqual([section["photo"]["url"] for section in report["sections"]], [
            "https://example.org/update-1.jpg", "https://example.org/update-2.jpg",
        ])

    def test_trend_needs_verifiable_background_and_qualified_association(self):
        text = "市交通部门公布了铁路增开列车的安排，新增班次可能与这次搜索关注有关。"
        sources = [{"url": "https://example.org/news/rail"}]
        self.assertTrue(trend_evidence("城市增加铁路班次", text, "possible", sources))
        self.assertFalse(trend_evidence("城市增加铁路班次", text, "possible", []))
        self.assertFalse(trend_evidence("城市增加铁路班次", text, "unresolved", sources))
        self.assertFalse(trend_evidence("城市增加铁路班次", text.replace("可能", "必然"), "possible", sources))
