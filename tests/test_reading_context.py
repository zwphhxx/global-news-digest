import json
from unittest import TestCase
from unittest.mock import Mock

from backend.reading_context import apply_context, valid_entry
from backend.content_items import make_record, assign_events
from backend.voices_research import enrich_trends


class ReadingContext(TestCase):
    def test_terms_do_not_leak_between_sections_or_match_inside_acronyms(self):
        term = dict(term="人工智能", aliases=["AI"], definition="人工智能技术",
                    url="https://zh.wikipedia.org/wiki/人工智能")
        profile = dict(term="OpenAI", definition="开发人工智能的机构", url="https://openai.com/about/")
        records = [{"item": {"kind":"voice", "contentId":title, "title":title, "summary":"",
                             "legacyLocator":{"issueId":"demo"}}, "body":{}} for title in ["OpenAI", "使用AI"]]
        apply_context(records, {"glossary":[], "companies":[profile]}, {"demo":[term]})
        self.assertNotIn("glossary",records[0]["body"])
        self.assertEqual(records[0]["body"]["companies"][0]["term"], "OpenAI")
        self.assertEqual(records[1]["body"]["glossary"], [term])
        self.assertFalse(valid_entry(profile,"glossary"))
        self.assertFalse(valid_entry(term,"companies"))

    def test_voice_discussion_uses_cited_definitions_only(self):
        url = "https://en.wikipedia.org/wiki/Artificial_intelligence"
        section = dict(title="AI 讨论",kind="discussion",paragraphs=["AI"],sources=[])
        report = dict(windowEnd="2026-12-10T00:00:00Z", sections=[section])
        data = {"topics":[], "reading":[{"index":0,"glossary":[
            dict(term="AI",definition="人工智能",url=url),
            dict(term="模型",definition="没有引用",url="https://zh.wikipedia.org/wiki/模型")]}]}
        response = {"output":[{"type":"web_search_call","action":{"sources":[{"url":url}]}},
                             {"type":"message","role":"assistant","content":[
                                 {"type":"output_text","text":json.dumps(data)}]}]}
        enrich_trends(report, Mock(return_value=response), "test", "model")
        self.assertEqual([e["term"] for e in section["glossary"]], ["AI"])

    def test_cross_column_evidence_must_include_the_exact_period(self):
        url = "https://example.org/issuer/filing"
        records = []
        for i, (kind, action) in enumerate([("news","10月营收"),("company","10月营收"),("news","11月营收"),
                                           ("news","收购甲公司"),("news","收购乙公司")]):
            event = dict(subject="示例公司",action=action,date="2026-12-10",sourceUrl=url)
            records.append(make_record("row-"+str(i),kind,{},{"eventIdentity":event},{},
                                       [{"label":"公告","url":url}], title=action,summary=action,format="report",eventId="same"))
        assign_events(records, [])
        ids = [r["item"].get("eventId",r["item"]["contentId"]) for r in records]
        self.assertEqual(ids[0],ids[1])
        self.assertEqual(len(set(ids)),4)
