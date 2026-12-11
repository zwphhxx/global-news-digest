import json
import sys
from datetime import datetime
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from backend.collect_voices import MAINLAND_OFFICIAL, baidu_trends, fill_topic_photos, mainland_official, official

from backend.voices_report import add_reading_aids, make_report, new_items, prepare_reports
from backend.voices_research import complete_sentences, enrich_trends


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
    def test_baidu_uses_observation_time_and_excludes_pinned_placements(self):
        card = {"data": {"cards": [{"component": "rankList", "content": [
            {"query": "置顶议题", "isTop": True}, {"query": "居民买房问什么", "desc": "房屋和贷款话题。"},
            {"query": "居民买房问什么"},
        ]}]}}
        with patch("backend.collect_voices.NOW", datetime.fromisoformat(NOW)), patch(
            "backend.collect_voices.fetch", return_value=f"<!--s-data:{json.dumps(card)}-->".encode()
        ):
            rows = baidu_trends()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["time"], NOW)
        self.assertTrue(rows[0]["observedOnly"])
        self.assertEqual(rows[0]["region"], "中国大陆")
        self.assertIn("https://www.baidu.com/s?wd=", rows[0]["url"])

    def test_mainland_statistical_release_preserves_publisher_time(self):
        article = """
        <meta name="PubDate" content="2026/12/10 20:30">
        <div class="trs_editor_view TRS_UEDITOR"><p>国家统计局公布年度统计数据，并说明统计范围和同比计算方法以方便查阅，此次公告同时附有分省明细和历史对照数据。</p></div>
        """
        listing = '<a href="./202612/t20261210_123456.html">国家统计局发布年度数据</a>'
        with patch("backend.collect_voices.NOW", datetime.fromisoformat(NOW)), patch(
            "backend.collect_voices.fetch", side_effect=[listing.encode(), article.encode()]
        ):
            rows = mainland_official(*MAINLAND_OFFICIAL["nbs"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["time"], "2026-12-10T12:30:00+00:00")
        self.assertIn("同比计算方法", rows[0]["excerpt"])

    def test_numbered_statistical_release_leads_with_headline_metric(self):
        title = "国家统计局关于2026年粮食产量数据的公告"
        listing = f'<a href="./202612/t20261210_123456.html">{title}</a>'
        article = """<div class="trs_editor_view TRS_UEDITOR">
        <p>一、全国粮食播种面积比上年增长0.2%，以下数据依据各地调查汇总计算，并已按统一统计方法核实公布。</p>
        <p>二、全国粮食单位面积产量比上年增长0.9%，该指标根据实际收获的粮食重量和相应播种面积统一计算。</p>
        <p>三、全国粮食总产量为72235万吨，比上年增长1.0%，该数据包含各地按统计口径汇总的全部粮食产量。</p></div>"""
        with patch("backend.collect_voices.NOW", datetime.fromisoformat(NOW)), patch(
            "backend.collect_voices.fetch", side_effect=[listing.encode(), article.encode()]
        ):
            [item] = mainland_official(*MAINLAND_OFFICIAL["nbs"])
        self.assertIn("72235万吨", item["excerpt"])
        self.assertEqual(len(item["statementDetails"]), 2)
        item.update(titleZh=title, summaryZh=item["excerpt"])
        [section] = make_report(snapshot(), None, [item], [])["sections"]
        self.assertEqual(len(section["paragraphs"]), 3)

    def test_substantive_baidu_interest_and_recreation_caps(self):
        def trend(key, title, source="Google Trends", region="英国"):
            return lead(key, "地区搜索趋势", title, source=source, region=region,
                        url=f"https://example.org/{key}")

        items = [
            trend("housing", "普通居民买房前关心哪些问题", "百度热搜", "中国大陆"),
            trend("horoscope", "水瓶座今日星座运势更新预测"),
            trend("sports1", "英国足球联赛公布主场赛程"),
            trend("sports2", "印度板球联赛公布比赛阵容", region="印度"),
            trend("film1", "日本电影公布最新预告片"),
            trend("film2", "澳大利亚歌手宣布巡回演唱会", region="澳大利亚"),
        ]
        result = make_report(snapshot(), None, items, [])
        self.assertEqual(len(result["sections"]), 2)
        self.assertIn("居民买房", result["sections"][0]["title"])
        self.assertEqual(result["sections"][0]["sources"][0]["label"], "百度热搜 · 中国大陆")

    def test_titled_only_video_game_trends_share_entertainment_cap(self):
        items = [
            lead(f"game-{i}", "地区搜索趋势", title, source="Google Trends", region="澳大利亚",
                 url=f"https://example.org/game-{i}", related=[{"url": f"https://{domain}/article-{i}",
                     "titleZh": "相关作品的官方网站公布新消息"}])
            for i, (title, domain) in enumerate([
                ("Cygames相关消息", "automaton-media.com"),
                ("还要两个新消息", "gematsu.com"),
                ("准备就绪新作消息", "insider-gaming.com"),
            ])
        ]
        self.assertEqual(len(make_report(snapshot(), None, items, [])["sections"]), 1)

    def test_original_excerpt_preserves_abbreviated_months_in_dates(self):
        opening = "The space agency displayed a replica spacesuit in Washington on Tuesday, Dec. 8, 2026."
        follow_up = "Officials from both space agencies signed a separate agreement at the event."
        self.assertEqual(list(complete_sentences([f"{opening} {follow_up}"])), [opening, follow_up])

    def test_recent_institutional_and_community_leads_can_carry_forward(self):
        time = "2026-12-10T09:05:00+00:00"
        official = lead("official", "官方原文", "本地新增一条公开说明", time=time)
        discussion = lead("discussion", "社区讨论", "关于新政策如何执行的讨论", time=time)
        trend = lead("trend", "地区搜索趋势", "已过时的地区热搜", time=time)
        data = snapshot(recent=("ok", [official, discussion, trend]))
        previous = {"windowEnd": START, "observedIds": ["official", "discussion"]}
        self.assertEqual([row["id"] for row in new_items(data, previous, include_recent=True)], ["official", "discussion"])
        self.assertEqual(new_items(data, previous), [])

    def test_trend_context_requires_an_actual_web_search_source(self):
        report = {"headline": "热搜｜原热搜", "windowEnd": NOW, "sections": [{
            "kind": "trend", "title": "地区搜索关注", "paragraphs": ["原热搜简介。"],
            "sources": [{"url": "https://trends.google.com/trending?geo=GB&q=city+rail"}],
        }]}
        valid = "https://city.example.org/news/rail"
        generated = {"topics": [{"index": 0, "title": "城市铁路增开列车", "urls": ["https://invented.example.org/news", valid],
                               "text": "市交通部门公布了铁路增开列车的时间表，通勤时段新增两个班次。晚高峰的线路和时刻安排可能是上榜搜索关注的内容。"}]}
        response = {"status": "completed", "output": [
            {"type": "web_search_call", "status": "completed", "action": {"sources": [{"url": valid}]}},
            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": json.dumps(generated)}]},
        ]}
        request = Mock(return_value=response)
        self.assertEqual(enrich_trends(report, request, "example", "model"), 1)
        self.assertEqual(report["headline"], "热搜｜城市铁路增开列车")
        self.assertEqual([row["url"] for row in report["sections"][0]["trendContext"]["sources"]], [valid])
        self.assertEqual(enrich_trends(report, request, "example", "model"), 0)
        request.assert_called_once()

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

    def test_media_headline_enriches_a_local_trend_without_original_source(self):
        trend = lead("trend", "地区搜索趋势", "新加坡高峰期交通安排", region="新加坡",
                     url="https://trends.google.com/trending?geo=SG&q=traffic",
                     related=[{"url": "https://news.example.com/story",
                               "titleZh": "市区多条公交线路调整高峰发车频率"}])
        report = make_report(snapshot(trends=("ok", [trend])), None, [trend], [])
        section, = report["sections"]
        self.assertEqual(section["kind"], "trend")
        self.assertIn("新加坡", report["summary"])
        self.assertIn("线路调整", section["paragraphs"][1])
        self.assertIn("https://news.example.com/story", {link["url"] for link in section["sources"]})

    def test_cross_region_search_remains_eligible_if_main_news_covered_the_event(self):
        title = "两国签署月球居住舱合作协议"
        trends = [
            lead(region, "地区搜索趋势", title, region=region, topicKey="lunar",
                 url=f"https://trends.google.com/trending?geo={geo}&q=lunar", related=[{"url": OFFICIAL}])
            for region, geo in (("英国", "GB"), ("日本", "JP"))
        ]
        data = snapshot(trends=("ok", trends))
        edition = {"windowEnd": START, "stories": [{"title": title, "url": OFFICIAL}]}
        report = make_report(data, None, trends, [edition])
        self.assertEqual(report["coverage"]["excludedNewsTopics"], 1)
        self.assertEqual(len(report["sections"]), 1)
        self.assertIn("英国", report["summary"])
        self.assertIn("日本", report["summary"])

    def test_specific_search_without_a_link_can_be_reported_as_a_search(self):
        item = lead("trend", "地区搜索趋势", "东京国际马拉松报名开放时间", region="日本",
                    url="https://trends.google.com/trending?geo=JP&q=marathon")
        report = make_report(snapshot(trends=("ok", [item])), None, [item], [])
        self.assertEqual(report["sections"][0]["kind"], "trend")
        self.assertIn("搜索热榜", report["summary"])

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


    def test_empty_run_creates_a_public_hourly_receipt(self):
        report = make_report(snapshot(), None, [], [])
        self.assertEqual(report["sections"], [])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / f"{report['id']}.json").write_text(json.dumps(report))
            output = root / "public.json"
            prepare_reports(root, output)
            [receipt] = json.loads(output.read_text())["reports"]
            self.assertEqual(receipt["id"], report["id"])
            self.assertEqual(receipt["sections"], [])
            self.assertNotIn("observedIds", receipt)

    def test_official_atom_uses_alternate_link_and_published_timestamp(self):
        feed = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
          <title>Economic indicators</title>
          <link rel="self" href="https://example.org/raw"/>
          <link rel="alternate" href="/official-release"/>
          <published>2026-12-10T14:05:00Z</published>
          <updated>2026-12-10T16:05:00Z</updated>
          <summary>Local activity expanded in November.</summary>
        </entry></feed>"""
        with patch("backend.collect_voices.fetch", return_value=feed), patch(
            "backend.collect_voices.NOW", datetime.fromisoformat(NOW)
        ):
            row, = official("Statistics agency", "https://example.org/feed", "statcan", "economy")
        self.assertEqual(row["url"], "https://example.org/official-release")
        self.assertEqual(row["time"], "2026-12-10T14:05:00+00:00")
        self.assertEqual(row["excerpt"], "Local activity expanded in November.")

    def test_shared_cover_service_only_fills_topics_missing_a_picture(self):
        earlier_photo = {"url": "https://thumb.wikimedia.org/verified"}
        new_photo = {"url": "/media/new.webp", "kind": "editorial-illustration", "alt": "示意内容"}
        report = {"id": "voices-20261210t14z", "sections": [
            {"title": "第一条", "photo": earlier_photo},
            {"title": "第二条", "paragraphs": ["第二条的原文已经核对。", "更多细节。"], "sources": [
                {"url": "https://example.org/forum"},
                {"url": "https://www.nasa.gov/news-release/example"},
            ], "trendContext": {"text": "另有报道核实了这项变化。", "sources": [
                {"url": "https://www.esa.int/verified"},
            ]}},
        ]}

        def render(root, jobs, secret, api, existing, save):
            (_, report_id, story), = jobs
            self.assertEqual(report_id, report["id"])
            self.assertEqual(story["id"], "topic-2")
            self.assertEqual(story["url"], "https://www.nasa.gov/news-release/example")
            self.assertIn({"sourceUrl": "https://www.esa.int/verified"}, story["photoCandidates"])
            self.assertEqual(existing, [earlier_photo])
            save({"storyId": story["id"], "photo": new_photo})

        renderer = Mock(side_effect=render)
        with patch.dict("os.environ", {"GND_OPENAI_API_KEY": "test"}), patch.dict(sys.modules, {
            "cloud_covers": SimpleNamespace(PUBLISHER_HOSTS={"www.nasa.gov"}, render_covers=renderer),
            "cloud_publish": SimpleNamespace(request_openai=object()),
        }):
            fill_topic_photos(report, Path("content"))
        renderer.assert_called_once()
        self.assertIs(report["sections"][0]["photo"], earlier_photo)
        self.assertEqual(report["sections"][1]["photo"], {**new_photo, "label": "示意内容"})
