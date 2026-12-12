from unittest import TestCase
from backend.explain import enrich


class Explainers(TestCase):
    def setUp(self):
        self.url="https://example.org/s"
        self.record=dict(item=dict(contentId="a",title="新闻",kind="news",summary="摘要",sources=[dict(url=self.url)]),
                         body={},reading=dict(blocks=[]))

    def test_no_guess(self):
        enrich(self.record,{})
        self.assertEqual(self.record["reading"],{"blocks":[]})

    def test_single_copy(self):
        text="旧规则允许两国在每个结算期结束时重新协商分水份额。"
        self.record["reading"]["blocks"]=[dict(heading="第一次了解",rows=[dict(text=[text],refs=[self.url])])]
        enrich(self.record,{})
        self.assertEqual(self.record["reading"]["primer"]["text"],text)
        self.assertEqual(self.record["reading"]["blocks"],[])

    def test_causal_evidence(self):
        primer=dict(text="背景",refs=[self.url])
        for invalid in [dict(refs=[]),dict(refs=["https://unknown.net"]),dict(wiki="javascript:alert(1)")]:
            with self.assertRaises(ValueError):
                enrich(self.record,{"a":dict(primer=primer,answer=invalid)})
        with self.assertRaises(ValueError):
            enrich(self.record,{"a":dict(primer=dict(wiki="https://wikipedia.org.fake/wiki/A"),answer=primer)})
