import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from content_indexes import write_indexes


class HomeEligibility(unittest.TestCase):
    def test_well_sourced_routine_trend_is_searchable_without_getting_home_placement(self):
        report = {
            "contentId": "voice--routine",
            "kind": "voice",
            "importance": None,
            "format": "trend",
            "title": "星座运势更新",
            "summary": "榜单摘要",
            "windowEnd": "2026-12-11T05:00:00Z",
            "sources": [{"label": label, "url": url} for label, url in (
                ("来源一", "https://a.example.org/post"), ("来源二", "https://b.example.org/post")
            )],
        }
        ordinary = {"item": report, "body": {"trendContext": {"sources": report["sources"]}}}
        promoted = {"item": {**report, "title": "中央银行公布利率决策", "contentId": "voice--important"},
                    "body": {"homepagePriority": 3}}
        with TemporaryDirectory() as directory:
            output = Path(directory)
            write_indexes(output, [ordinary, promoted], {})
            home = json.loads((output / "home-index.json").read_text())["items"]
            searchable = json.loads((output / "search-voice.json").read_text())["items"]
        self.assertEqual([item["contentId"] for item in home], ["voice--important"])
        self.assertEqual({item["contentId"] for item in searchable}, {"voice--routine", "voice--important"})

    def test_latest_and_tracking_preserve_distinct_events_and_all_perspectives(self):
        def make(key, event, hour, grade="A"):
            return {"item": dict(contentId=key, kind="news", eventId=event, topicId="issuer",
                                 importance=grade, sources=[{"label":"source"}],
                                 windowEnd=f"2026-12-11T{hour:02d}:00:00Z"), "body":{}}

        with TemporaryDirectory() as directory:
            output = Path(directory)
            write_indexes(output, [make("lead", "sale", 8, "S"), make("other", "sale", 9),
                                   make("results", "quarterly", 10)], {})
            home = json.loads((output / "home-index.json").read_text())
            groups = json.loads((output / "events.json").read_text())["groups"]
        self.assertEqual(home["latestIds"], ["results"])
        self.assertEqual([[x["contentId"] for x in group] for group in groups], [["other", "lead"]])

    def test_cross_desk_impact_and_fallback(self):
        def make(key, kind, title, hours=10, grade="A"):
            return dict(item=dict(contentId=key, kind=kind, importance=grade, title=title,
                sources=[{"label":host,"url":"https://"+host+"/x"} for host in ["example.org","wire.test"]],
                windowEnd=f"2026-12-12T{hours:02d}:00:00Z"),body={"homepagePriority":2})
        def home(*records):
            with TemporaryDirectory() as d:
                write_indexes(Path(d), list(records), {})
                return json.loads((Path(d)/"home-index.json").read_text())
        briefs = [make(str(i),"news","简讯",i,"C") for i in range(1,7)]
        for r in briefs:
            r["body"].clear()
        briefs[-1]["item"]["sources"] = []
        briefs[-2]["body"]["materialUpdate"] = False
        briefs[0]["item"]["windowEnd"] = "2026-12-10T01:00:00Z"
        fallback = home(*briefs)
        self.assertIsNone(fallback["leadId"])
        self.assertEqual(fallback["latestIds"], ["4","3","2"])
        self.assertEqual(len(home(*briefs, make("b","news","普通报道",7,"B"))["items"]),4)
        filing = make("filing","company","定增获同意注册",12)
        trend = make("trend","voice","明星节目热搜",11)
        policy = make("policy","news","央行重启准备金操作",9)
        policy["body"].clear()
        self.assertIsNone(home(filing,trend)["leadId"])
        self.assertEqual(home(filing,trend,policy)["leadId"],"policy")
        self.assertEqual(home(policy,make("s","news","重大危机",8,"S"))["leadId"],"s")
        self.assertEqual(home(make("bank","company","银行体系发生系统性危机"))["leadId"],"bank")
        before = home(policy)["items"][0]["frontRank"]
        policy["body"]["photo"]={"kind":"event-photo"}
        self.assertEqual(home(policy)["items"][0]["frontRank"],before)
        self.assertLessEqual(before["score"],100)
        policy["body"]["frontPage"]={"reason":"无新事实","material":False}
        self.assertIsNone(home(policy)["leadId"])
