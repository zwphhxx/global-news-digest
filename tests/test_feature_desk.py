import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from backend.edition_validation import validate_features
from backend.feature_desk import DRAFT, draft_story, pairs
from backend.ordinary_desk import add_feature


class FeatureDesk(unittest.TestCase):
    def setUp(self):
        self.primary = {"id": "1", "title": "Lunar Thermal Instrument completes calibration",
                        "published": "2026-12-15T12:00:00Z", "reviewPriority": "A",
                        "url": "https://www.esa.int/science/lunar-instrument"}
        self.other = {**self.primary, "id": "2", "url": "https://www.bbc.com/news/science/lunar"}

    def test_pairs_keep_high_risk_revisions_and_shared_sources_out(self):
        self.assertEqual(list(pairs([self.primary, self.other])), [(self.primary, self.other)])
        self.assertEqual(len(list(pairs([dict(self.primary, reviewPriority="B"),
                                         dict(self.other, reviewPriority="A")]))), 1)
        for change in ({"reviewPriority": "S"}, {"revised": True},
                       {"title": self.primary["title"] + " after explosion"}):
            with self.subTest(change=change):
                self.assertEqual(list(pairs([{**self.primary, **change}, self.other])), [])
        self.assertEqual(list(pairs([self.primary, {**self.other, "url": self.primary["url"]}])), [])

    def test_two_quotes_and_independent_review_required_for_feature(self):
        source = "The joint instrument group completed thermal calibration of the lunar camera. " * 8
        draft = {"supported": True, "title": "月球探测相机完成热学标定", "channel": "science", "region": "欧洲",
                 "summary": "欧航局公布月球探测设备完成热学标定，项目组将根据实验数据核对相机性能。",
                 "fact": "月球探测相机已完成热学标定，报告记录了仪器在不同实验条件下的响应。",
                 "context": "设备将在后续测量中记录月球表面热信号，现阶段主要进行仪器地面验证。",
                 "limits": "这批地面实验记录只针对设备标定，项目组还需使用后续数据核验真实观测性能。",
                 "primaryQuote": source[:70], "independentQuote": source[:70]}
        verdict = dict(supported=True, independent=True, lowRisk=True, novel=True)

        def model(schema, *_):
            return draft if schema is DRAFT else verdict

        result = draft_story(self.primary, self.other, [], fetch=lambda r: source + (" Independent analysis." if r == self.other else ""), model=model)
        validate_features({"stories": [result]})
        verdict["independent"] = False
        self.assertIsNone(draft_story(self.primary, self.other, [], fetch=lambda r: source + (" Independent analysis." if r == self.other else ""), model=model))
        draft["independentQuote"] = "fabricated source statement"
        self.assertIsNone(draft_story(self.primary, self.other, [], fetch=lambda r: source + (" Independent analysis." if r == self.other else ""), model=model))

    def test_feature_failure_does_not_block_ordinary_publication(self):
        now = datetime.now(timezone.utc)
        edition = {"stories": [{"id": "brief-original"}]}
        with patch("backend.feature_desk.collect_feature", side_effect=RuntimeError):
            self.assertIs(add_feature(edition, [], [], now, now), edition)

    def test_feature_can_publish_independently(self):
        from datetime import timedelta
        now = datetime(2026, 12, 15, 15, tzinfo=timezone.utc)
        feature = dict(id="feature-1", level="A", title="Test", summary="Distinct summary",
                       source="ESA", channel="科学与前沿技术", region="欧洲", url=self.primary["url"],
                       reportedAt="2026-12-15T14:45:00Z", evidence="Source fact",
                       sources=[{"url": self.primary["url"], "label":"ESA"}, {"url": self.other["url"], "label":"BBC"}],
                       sections=[{"title":"New", "paragraphs":["A fact"]},
                                 {"title":"Context", "paragraphs":["Context one", "Limit two"]}])
        with patch("backend.feature_desk.collect_feature", return_value=feature):
            result = add_feature(None, [], [], now-timedelta(minutes=30), now)
            self.assertEqual(result["story_ids"], ["feature-1"])
            self.assertEqual(result["counts"], {"S":0, "A":1, "B":0, "C":0})

    def test_discovery_requires_completed_search_and_dated_primary(self):
        from backend.feature_desk import discover_pair
        from backend.ordinary_desk import article_date
        other = dict(self.other, title="Space telescope instrument completes science calibration",
                     reviewPriority="A", revised=False)
        url = self.primary["url"]
        result = {"output":[{"type":"web_search_call","status":"completed","action":{
            "sources":[{"url":"https://invalid.example/claim"},{"url":url}]}}]}
        pair = discover_pair([other], search=lambda *_:result, get_date=lambda *a, **k:other["published"])
        self.assertEqual(pair[0]["url"], url)
        self.assertIsNone(discover_pair([other], search=lambda *_:result, get_date=lambda *a, **k:None))
        with patch("backend.ordinary_desk.source_html", return_value=
                   '<meta content="2026-12-15T12:00:00Z" property="article:published_time">'):
            self.assertEqual(article_date({"url":url}), "2026-12-15T12:00:00+00:00")
