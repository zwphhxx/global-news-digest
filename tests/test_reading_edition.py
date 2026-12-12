import json
from pathlib import Path
from unittest import TestCase

from backend.reading_edition import reading_edition
from backend.photo_reuse import incompatible_cover
from backend.reading_context import valid_entry


class ReadingEdition(TestCase):
    def setUp(self):
        self.url = "https://example.org/update"
        self.item = dict(contentId="sample", kind="news", format="article", title="消息",
                         summary="已有进展。", sources=[dict(url=self.url)])
        self.body = dict(update="跨窗口补报。已有进展。另一项决定。", why="另一项决定。",
                         contextSources={"update": [self.url]})
        self.record = dict(item=self.item, body=self.body)

    def test_clean_and_deduplicate_without_touching_source(self):
        edition = reading_edition(self.record, {})
        self.assertEqual(edition["blocks"], [{"heading":"这次有何变化",
                                              "rows":[{"text":["另一项决定。"],"refs":[self.url]}]}])
        self.assertTrue(self.body["update"].startswith("跨窗口补报"))

    def test_no_unlisted_citations_or_stale_overrides(self):
        for change in [dict(source="other"), dict(notes=[dict(text="解释",heading="背景",refs=[])]),
                       dict(leadRefs=["other"]), dict(timeline=dict(title="日期",
                            rows=[dict(text="事实",label="昨日",refs=["other"])] * 2))]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                reading_edition(self.record, {"sample": {"source":self.url, **change}})

    def test_glossary_and_cover_quality(self):
        path = Path(__file__).resolve().parents[1] / "content/identity/reading-catalog.json"
        terms = json.loads(path.read_text())["glossary"]
        self.assertTrue(all(valid_entry(term, "glossary") for term in terms))
        self.assertEqual(len(terms), len({term["term"] for term in terms}))
        self.assertTrue(incompatible_cover(dict(title="雨雪冰冻"), dict(label="中国气象局大楼")))
        self.assertTrue(incompatible_cover(dict(title="医疗补助就业核验"), dict(alt="出生占比")))
        self.assertFalse(incompatible_cover(dict(title="美国医疗补助出生占比"), dict(alt="出生占比")))

    def test_voice_context_is_not_lost_in_lead(self):
        start = "上榜词可以说明搜索兴趣发生了变化。"
        self.item.update(kind="voice", format="trend", summary=start + "公开报道列出了前后两个统计口径。" * 4)
        self.body.update(paragraphs=["原始搜索词。"], trendContext=dict(text=self.item["summary"],
                          sources=[dict(url=self.url)], association="possible"))
        edition = reading_edition(self.record, {})
        self.assertEqual(self.item["summary"], start)
        self.assertEqual(edition["blocks"][-1]["rows"][0]["text"], ["公开报道列出了前后两个统计口径。"])
        self.assertEqual(edition["leadRefs"], [self.url])
