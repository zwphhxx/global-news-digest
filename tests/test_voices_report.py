import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.voices_report import make_report, new_items, prepare_reports


START = "2026-12-10T13:17:00+00:00"
NOW = "2026-12-10T14:17:00+00:00"
OFFICIAL = "https://www.nasa.gov/news-release/habitat/"


def snapshot(**sources):
    return {"checkedAt": NOW, "sources": {
        name: {"status": status, "name": name, "items": rows}
        for name, (status, rows) in sources.items()
    }}


def lead(id, kind, title, **fields):
    row = {"id": id, "kind": kind, "titleZh": title, "source": kind, "url": OFFICIAL,
           "time": "2026-12-10T14:05:00+00:00"}
    return {**row, **fields}


class HourlyVoicesReport(unittest.TestCase):
    def test_sources_on_the_same_topic_join_into_one_report(self):
        official = lead("official", "官方原文", "两国签署月球居住舱合作协议",
                        summaryZh="双方签署合作协议，将分别负责研制、集成与发射。")
        trend = lead("trend", "地区搜索趋势", "两国签署月球居住舱合作协议",
                     url="https://trends.google.com/trending?geo=JP&q=NASA",
                     region="日本", related=[{"url": OFFICIAL}])
        community = lead("thread", "社区讨论", "月球基地工程讨论",
                         url="https://news.ycombinator.com/item?id=27", related=[{"url": OFFICIAL}],
                         research=[{"kind": "comment", "url": "https://news.ycombinator.com/item?id=28",
                                    "label": "讨论原文", "text": "移动居住舱的设计需要优先考虑能源供给。"}])
        report_data = snapshot(nasa=("ok", [official]), trends=("ok", [trend]), hn=("ok", [community]))
        previous = {"windowEnd": START, "observedIds": []}
        report = make_report(report_data, previous, new_items(report_data, previous), [])
        self.assertEqual(report["id"], "voices-20261210t14z")
        self.assertEqual(report["windowStart"], START)
        self.assertEqual(len(report["sections"]), 1)
        self.assertIn("日本", " ".join(report["sections"][0]["paragraphs"]))
        self.assertIn("一位参与者", " ".join(report["sections"][0]["paragraphs"]))
        self.assertIn("https://news.ycombinator.com/item?id=28", {item["url"] for item in report["sections"][0]["sources"]})
        with TemporaryDirectory() as work:
            root = Path(work)
            (root / f"{report['id']}.json").write_text(json.dumps(report))
            public = root / "public.json"
            prepare_reports(root, public)
            result = json.loads(public.read_text())["reports"]
            self.assertEqual(result[0]["id"], report["id"])
            self.assertNotIn("observedIds", result[0])

    def test_old_cached_sources_and_isolated_trends_do_not_become_news(self):
        known = lead("known", "官方原文", "这条新闻已经看过")
        missed = lead("missed", "官方原文", "这个来源读取失败")
        new = lead("trend", "地区搜索趋势", "未证实的热搜词",
                   url="https://trends.google.com/trending?geo=JP&q=unknown", region="日本")
        data = snapshot(statements=("ok", [known]), official=("unavailable", [missed]), trends=("ok", [new]))
        previous = {"windowEnd": START, "observedIds": ["known"]}
        items = new_items(data, previous)
        self.assertEqual([item["id"] for item in items], ["trend"])
        report = make_report(data, previous, items, [])
        self.assertFalse(report["sections"])
        self.assertEqual(report["coverage"]["unavailable"], ["official"])
        self.assertIn("未核实", report["headline"])
