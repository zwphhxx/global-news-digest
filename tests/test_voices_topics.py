import json
from pathlib import Path
import tempfile
import unittest

from backend.voices_topics import prepare_voices


CHECKED = "2026-12-10T13:44:55+00:00"
OFFICIAL = "https://www.ecb.europa.eu/press/speech/ai-bank-supervision.html"


def item(id, kind, title, url, **fields):
    return {"id": id, "kind": kind, "titleZh": title, "url": url, "source": kind, "time": CHECKED, **fields}


def snapshot(items, editions):
    data = {"checkedAt": CHECKED, "sources": {
        "test": {"name": "测试", "status": "ok", "updatedAt": CHECKED, "items": items},
    }}
    with tempfile.TemporaryDirectory() as tmp:
        original, output = Path(tmp) / "raw.json", Path(tmp) / "topics.json"
        original.write_text(json.dumps(data))
        prepare_voices(original, output, editions)
        result = json.loads(output.read_text())
        briefs = json.loads(output.with_name("voices-briefs.json").read_text())
        assert result["briefRevision"] == briefs["revision"]
        return result, briefs["briefs"]


class VoicesTopics(unittest.TestCase):
    def test_same_source_document_groups_signals_and_links_to_news(self):
        rows = [
            item("statement", "官方原文", "欧洲央行讨论银行量子安全", OFFICIAL,
                 summaryZh="欧洲央行正在审视银行的数据中心贷款。"),
            item("forum", "社区讨论", "量子计算与银行新架构", "https://news.ycombinator.com/item?id=10",
                 related=[{"url": OFFICIAL + "?utm_source=hn"}], comments=17),
            item("trend", "地区搜索趋势", "欧洲央行银行业风险报告", "https://trends.google.com/trending?geo=GB",
                 related=[{"url": OFFICIAL}], region="英国", traffic="500+"),
        ]
        editions = [{
            "id": "issue-20261210t1344z", "windowEnd": CHECKED, "stories": [
                {"id": "ecb-bank-ai", "title": "欧洲央行评估银行AI与量子安全", "url": OFFICIAL,
                 "summary": "欧洲央行计划评估银行量子安全准备情况。"},
                {"id": "unrelated", "title": "亚洲半导体设备出口增长", "url": "https://example.org/other"},
            ],
        }]
        articles = snapshot(rows, editions)[0]["articles"]
        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0]["signals"], 3)
        self.assertEqual([n["story"] for n in articles[0]["relatedNews"]], ["ecb-bank-ai"])
        self.assertEqual(len(articles[0]["aliases"]), 2)
        self.assertEqual(articles[0]["summary"], "欧洲央行计划评估银行量子安全准备情况。")
        self.assertIn("17 条评论", articles[0]["sourceNote"])
        self.assertFalse(articles[0]["hasBrief"])

    def test_sourced_archive_article_adds_a_separately_loaded_brief(self):
        rows = [item("statement", "官方原文", "欧洲央行讨论银行量子安全", OFFICIAL)]
        primary = "https://www.ecb.europa.eu/press/decision.html"
        editions = [{"id": "issue-20261210t1344z", "windowEnd": CHECKED, "stories": [{
            "id": "ecb-bank-ai", "title": "欧洲央行评估银行AI与量子安全", "url": OFFICIAL,
            "summary": "欧洲央行计划评估银行量子安全准备情况。",
            "why": "监管评估关注银行现有加密系统的升级进度，尤其是较长的设备更新周期。",
            "sources": [{"name": "欧洲央行文件", "url": primary}],
            "sections": [
                {"title": "评估的范围", "paragraphs": [
                    "欧洲央行计划了解受监管机构采用的加密工具及相关外包安排，并要求银行更新系统清单、核对第三方供应商以及梳理仍在使用旧版系统的业务流程。"
                ], "sourceUrls": [primary]},
                {"title": "银行如何准备", "paragraphs": [
                    "受监管机构需要识别数据保留周期较长的业务，还要确认在不同供应商之间进行系统迁移的工作量，以便在更换加密工具时维持账户正常服务和数据可用性。"
                ], "sourceUrls": [primary]},
                {"title": "后续核查", "paragraphs": [
                    "后续检查会了解各机构能否在不影响日常服务的情况下更新系统，并要求其指出需要在更换软件前完成硬件替换的场景。"
                ], "sourceUrls": [primary]},
            ],
        }]}]
        data, briefs = snapshot(rows, editions)
        article, = data["articles"]
        self.assertTrue(article["hasBrief"])
        self.assertNotIn("sections", article)
        sections = briefs[article["id"]]["sections"]
        self.assertEqual(sections[0]["sources"], [{"url": primary, "label": "欧洲央行文件"}])
        self.assertEqual(sections[-1]["title"], "为什么值得关注")

    def test_recurring_announcement_and_malformed_copy_do_not_merge(self):
        rows = [
            item("yesterday", "官方原文", "12月9日外交部发言人例行记者会", "https://example.org/9", day="2026-12-09"),
            item("today", "官方原文", "12月10日外交部发言人例行记者会", "https://example.org/10", day="2026-12-10"),
            item("bad-copy", "社区讨论", r"{\fn黑体}这是字幕", "https://example.org/bad"),
        ]
        result, _ = snapshot(rows, [])
        self.assertEqual(len(result["articles"]), 2)
        self.assertEqual(result["pending"], 1)
        self.assertTrue(all(not article["relatedNews"] for article in result["articles"]))

    def test_one_topic_key_merges_regions(self):
        rows = [
            item("us", "地区搜索趋势", "就业数据公布时间", "https://trends.google.com/trending?geo=US",
                 topicKey="jobs", region="美国"),
            item("gb", "地区搜索趋势", "就业报告", "https://trends.google.com/trending?geo=GB",
                 topicKey="jobs", region="英国"),
        ]
        articles = snapshot(rows, [])[0]["articles"]
        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0]["signals"], 2)
        self.assertIn("英国", articles[0]["summary"])
