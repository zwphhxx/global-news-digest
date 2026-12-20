"""Regression tests for the December 12 coverage gaps."""
from datetime import datetime, timedelta, timezone
import json
from unittest import TestCase
from unittest.mock import patch

from backend import collect_voices as voices
from backend.cloud_covers import ai_subject, panel_subjects
from backend.company_reports import dated_primary, safe_document, market_queries, repeated_event, filing_document, search_window


class Coverage(TestCase):
    def test_replacement_after_four_rejected_and_single_tail(self):
        sections = [dict(title=str(i), kind="trend", paragraphs=["正文"], evidenceKeys=[str(i)]) for i in range(9)]
        report = dict(sections=sections, headline="0", coverage={})

        def verify(batch, *_):
            for row in batch["sections"]:
                if int(row["title"]) >= 4:
                    row["trendContext"] = {"text": "核实的背景"}
            if len(batch["sections"]) == 1:
                batch["headline"] = "核实后的标题"

        with patch.object(voices, "attach_trend_context", side_effect=verify):
            voices.verify_shortlist(report, None, [])
        self.assertEqual(report["headline"], "4")
        self.assertEqual(report["coverage"]["examined"], 9)
        self.assertEqual(len(report["sections"]), 5)
        self.assertEqual(report["sections"][-1]["title"], "核实后的标题")
        self.assertNotIn("「0」", report["summary"])

    def test_watch_rotation_and_separate_market_evidence(self):
        end = datetime(2026, 12, 12, 16, tzinfo=timezone.utc)
        companies = {name for i in range(13) for _, hints in market_queries(end + timedelta(hours=i)) for name in hints}
        self.assertEqual(len(companies), 1000)
        markets = set()

        def request(endpoint, payload, secret, timeout):
            market = json.loads(payload["input"])["market"]
            markets.add(market)
            index = [m for m, _ in market_queries(end)].index(market)
            if index == 0:
                raise ValueError("one feed unavailable")
            url = f"https://example.com/filing/{index}"
            event = dict(dateLine="12 December 2026", publicationTimeSource=url, eventId=f"firm-event-{index}", title=f"公司{index}：公布新财季收入", published="2026-12-12",
                         paragraphs=["该公司在正式公告中公布了新一季收入。", "公司将在下次会议提供新的年度预期。"],
                         sources=[dict(label="原文", url=url, role="primary")])
            return {"output": [{"type": "web_search_call", "action": {"sources": [{"url": url if index != 1 else "https://example.com/filing/2"}]}},
                               {"type": "message", "content": [{"type": "output_text", "text": json.dumps({"events": [event]})}]}]}

        import sys
        from types import SimpleNamespace
        with patch.dict(sys.modules, cloud_publish=SimpleNamespace(request_openai=request)):
            count, rows = search_window([], end - timedelta(hours=1), end, "test")
        self.assertEqual((len(markets), count, len(rows)), (5, 4, 3))

    def test_semantic_rewrite_but_distinct_stage_and_target(self):
        first = dict(title="海康威视：12月12日披露终止分拆海康机器人上市，相关申请文件将撤回",
                     published="2026-12-12", transactionStage="terminated")
        second = dict(first, title="海康威视：终止分拆海康机器人上市", transactionStage="proposed")
        self.assertTrue(repeated_event(first, second))
        self.assertFalse(repeated_event(first, dict(second, title="海康威视：分拆海康机器人上市获批")))
        self.assertFalse(repeated_event(first, dict(second, title="海康威视：终止分拆其他子公司上市")))
        self.assertFalse(filing_document("https://www.cninfo.com.cn/new/snapshot/companyDetailCn?code=123"))

    def test_three_ai_stories_get_different_subjects_despite_same_model_plan(self):
        stories = [{"title": t} for t in ["加州先进 AI 模型紧急停用指引", "OpenAI发布GPT音频和视频联合处理", "OpenAI公布用电与用水估算"]]
        plans = {"panels": [dict(position=i, style="object", objects=["数据中心机房", "服务器"], scene=stories[i-1]["title"]+"的主题场景", direction="侧逆光与冷暖色块") for i in range(1, 4)]}
        with patch("backend.cloud_covers.response_json", return_value=plans):
            panels = panel_subjects(None, "", stories)
        self.assertEqual(len({p["artDirection"] for p in panels}), 3)
        self.assertEqual([p["objects"][0] for p in panels], ["空白文件夹", "麦克风", "无字电表"])
        self.assertIsNone(ai_subject({"title": "AI 数据中心新增服务器"}))

    def test_reject_index_and_crawl_date(self):
        self.assertFalse(filing_document("https://www.sgx.com/securities/company-announcements?value=Other"))
        self.assertFalse(filing_document("https://www.transurban.com/about-us"))
        url = "https://example.com/filing/2026"
        event = dict(published="2026-12-12", publicationTimeSource=url, dateLine="7 de dezembro de 2026",
                     sources=[dict(url=url, role="primary")])
        cited = {safe_document(url)}
        self.assertFalse(dated_primary(event, cited))
        self.assertFalse(dated_primary(dict(event, dateLine=""), cited))
        self.assertTrue(dated_primary(dict(event, published="2026-12-07"), cited))
        self.assertTrue(dated_primary(dict(event, dateLine="2026年12月12日"), cited))
        self.assertFalse(dated_primary(dict(event, dateLine="2026年12月12日"), set()))
