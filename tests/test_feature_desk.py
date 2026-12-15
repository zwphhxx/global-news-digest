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

        result = draft_story(self.primary, self.other, [], fetch=lambda _: source, model=model)
        validate_features({"stories": [result]})
        verdict["independent"] = False
        self.assertIsNone(draft_story(self.primary, self.other, [], fetch=lambda _: source, model=model))
        draft["independentQuote"] = "fabricated source statement"
        self.assertIsNone(draft_story(self.primary, self.other, [], fetch=lambda _: source, model=model))

    def test_feature_failure_does_not_block_ordinary_publication(self):
        now = datetime.now(timezone.utc)
        edition = {"stories": [{"id": "brief-original"}]}
        with patch("backend.feature_desk.collect_feature", side_effect=RuntimeError):
            self.assertIs(add_feature(edition, [], [], now, now), edition)
