import json
from pathlib import Path
from unittest import TestCase

from backend.company_reports import incremental_copy
from backend.reading_paths import attach_paths
from backend.reading_visuals import make_visual


class ReadingDepth(TestCase):
    def test_incremental_copy(self):
        self.assertFalse(incremental_copy("甲公司董事会审议相关事项", ["批准交易。"]))
        self.assertFalse(incremental_copy("甲公司提高报价", ["调高报价。", "调高报价！"]))
        self.assertTrue(incremental_copy("甲公司提高报价", ["原报价10元。", "现报价12元。"]))

    def test_visual_data(self):
        source = "https://example.org/report"
        attrs = dict(title="比较", caption="口径", source=source)
        with self.assertRaises(ValueError):
            make_visual(dict(attrs, diagram="radiant"), [])
        with self.assertRaises(ValueError):
            make_visual(dict(attrs, diagram="../unknown"), [source])
        for bad in (True, float("nan"), float("inf"), -1, "20"):
            with self.assertRaises(ValueError):
                make_visual(dict(attrs, series=[dict(label="规模", bars=[["甲", 1], ["乙", bad]])]), [source])

    def test_related(self):
        def record(k, title, event, source, desk="news"):
            return dict(item=dict(kind=desk, contentId=k, title=title, sources=[dict(url=source)],
                        windowEnd="2026-12-01", topicId="cotton", topicLabel="棉花", eventId=event), body={})
        rows = [record("a","收获季","a","a"), record("b","相同事件","a","b"),
                record("c","同一报告","c","a#p1"), record("d","期货价格","d","d","voice"),
                record("e","收获季！","e","e")]
        attach_paths(rows, {"a":[["a","深入了解","自链"],["d","换个角度","看需求"]]})
        self.assertEqual([r["contentId"] for r in rows[0]["nextReads"]], ["d"])
        self.assertEqual(rows[0]["nextReads"][0]["reason"], "看需求")

    def test_shared_country_is_not_a_story(self):
        records = [dict(item=dict(kind="news", contentId=str(i), title=title, sources=[],
                                  windowEnd="2026-12-01"), body=dict(glossary=[dict(term="哥伦比亚", url="wiki")]))
                   for i, title in enumerate(("哥伦比亚天然气管道", "哥伦比亚警方通报"))]
        attach_paths(records, {})
        self.assertFalse(any("nextReads" in r for r in records))

    def test_retired_urls(self):
        base = Path("content/identity")
        aliases = json.loads((base / "reading-aliases.json").read_text())
        edits = json.loads((base / "reading-edits.json").read_text())
        self.assertFalse(set(aliases) & set(aliases.values()))
        self.assertTrue(set(aliases.values()) <= set(edits))
