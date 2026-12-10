import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.voices_report import add_reading_aids, make_report, new_items, prepare_reports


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
        self.assertIn("有参与者", " ".join(report["sections"][0]["paragraphs"]))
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
        self.assertIn("暂无", report["headline"])

    def test_primary_statement_already_in_news_is_excluded(self):
        original = lead("official", "官方原文", "两国签署月球居住舱合作协议",
                        summaryZh="双方签署合作协议，将分别负责研制、集成与发射。")
        data = snapshot(official=("ok", [original]))
        edition = {"windowEnd": START, "stories": [
            {"title": "双方签署月球基地研发协议", "url": OFFICIAL + "?utm_source=old"},
        ]}
        report = make_report(data, None, [original], [edition])
        self.assertEqual(report["coverage"]["excludedNewsTopics"], 1)
        self.assertEqual(report["sections"], [])
        edition["stories"][0].update(title=original["titleZh"], url="https://example.org/other-source")
        self.assertEqual(make_report(data, None, [original], [edition])["sections"], [])

    def test_trend_with_only_media_coverage_does_not_become_a_report(self):
        trend = lead("trend", "地区搜索趋势", "地区搜索热词",
                     url="https://trends.google.com/trending?geo=JP&q=topic", region="日本",
                     research=[{"label": "新闻媒体", "url": "https://news.example.com/story",
                                "kind": "reporting", "text": "这是一篇新闻媒体先前发布的文章。"}])
        data = snapshot(trends=("ok", [trend]))
        self.assertEqual(make_report(data, None, [trend], [])["sections"], [])


    def test_multiple_verified_desks_are_selected_before_repeat_topics(self):
        statements = [
            lead("rates", "官方原文", "北美央行调整基准利率", desk="economy"),
            lead("wages", "官方原文", "劳动部门发布工资季度数据", desk="economy"),
            lead("vaccines", "官方原文", "国际组织发布疫苗供应数据", desk="health"),
            lead("reefs", "官方原文", "沿海地区公开珊瑚保护计划", desk="environment"),
            lead("scholarship", "官方原文", "地方推出职业教育奖学金", desk="society"),
        ]
        comments = [
            lead("dns", "社区讨论", "社区讨论公共 DNS 停用", source="Hacker News"),
            lead("data", "社区讨论", "社区讨论数据库恢复", source="Hacker News"),
        ]
        for item in statements:
            item.update(url=f"https://example.org/{item['id']}", summaryZh="发布机构在官网同时公布了可以核实的新数据和具体措施。")
        for item in comments:
            url = f"https://example.org/{item['id']}"
            item.update(url=f"https://news.ycombinator.com/item?id={item['id']}", research=[
                {"kind": "primary", "label": "工程团队", "url": url, "text": "工程团队发布了服务的变动安排。"},
                {"kind": "comment", "label": "社区评论", "url": url + "#comment", "text": "用户提出了恢复服务的问题。"},
            ])
        data = snapshot(official=("ok", statements), discussions=("ok", comments))
        report = make_report(data, None, new_items(data), [])
        titles = [section["title"] for section in report["sections"]]
        self.assertEqual(len(titles), 5)
        self.assertEqual(sum(title.startswith("社区讨论") for title in titles), 1)
        self.assertTrue(all(item["titleZh"] in titles for item in statements[2:]))
        self.assertEqual(sum(item["titleZh"] in titles for item in statements[:2]), 1)

    def test_discussions_without_an_original_source_are_excluded(self):
        item = lead("forum", "社区讨论", "讨论某地区通讯服务变更",
                    url="https://news.ycombinator.com/item?id=107", research=[
                        {"label": "评论", "url": "https://news.ycombinator.com/item?id=108",
                         "kind": "comment", "text": "有人猜测服务会中断。"},
                        {"label": "评论", "url": "https://news.ycombinator.com/item?id=109",
                         "kind": "comment", "text": "另一人说手头没有相关材料。"},
                    ])
        data = snapshot(discussions=("ok", [item]))
        self.assertEqual(make_report(data, None, [item], [])["sections"], [])


    def test_theme_images_respect_priority_and_are_not_repeated(self):
        reference = {"kind": "reference-photo", "url": "https://thumb.wikimedia.org/sample.jpeg"}
        event = {"kind": "event-photo", "url": "/media/event.webp"}
        illustration = {"kind": "editorial-illustration", "url": "/media/illustration.webp"}
        sections = [
            {"title": "海洋环境", "paragraphs": ["珊瑚礁监测开始。"], "photo": event},
            {"title": "海洋酸化", "paragraphs": ["海洋酸化影响珊瑚礁。"], "photo": illustration},
            {"title": "海岸保护", "paragraphs": ["珊瑚礁受到保护。"]},
        ]
        article = {"headline": "海洋环境", "sections": sections}
        definition = {"term": "海洋酸化", "url": "https://en.wikipedia.org/wiki/Ocean_acidification"}
        add_reading_aids(article, {"photos": [{"match": ["珊瑚礁"], "photo": reference}],
                                  "glossary": [definition]}, [])
        self.assertEqual(article["glossary"], [definition])
        self.assertEqual(sections[0]["photo"], event)
        self.assertEqual(sections[1]["photo"], reference)
        self.assertNotIn("photo", sections[2])


    def test_empty_run_does_not_create_a_public_edition(self):
        report = make_report(snapshot(), None, [], [])
        self.assertEqual(report["sections"], [])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / f"{report['id']}.json").write_text(json.dumps(report))
            output = root / "public.json"
            prepare_reports(root, output)
            self.assertEqual(json.loads(output.read_text())["reports"], [])
