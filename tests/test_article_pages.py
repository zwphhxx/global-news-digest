from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from article_pages import company_cards, exhibit_tables


class StaticExhibits(unittest.TestCase):
    def test_legacy_and_label_value_tables_keep_exact_data_and_source(self):
        html = exhibit_tables({"exhibits": [
            {"kind": "table", "title": "资金变化", "headers": ["项目", "金额"], "rows": [["获批", "3.50"]],
             "source": {"name": "监管公告", "url": "https://regulator.example.org/report"}},
            {"kind": "table", "title": "次日变化", "unit": "股份",
             "items": [{"label": "换股比例", "value": "0.14625"}]},
        ]})
        self.assertIn('<th scope="col">金额</th>', html)
        self.assertIn('<th scope="row">获批</th><td>3.50</td>', html)
        self.assertIn('<th scope="row">换股比例</th><td>0.14625</td>', html)
        self.assertIn('aria-labelledby="article-exhibit-1" tabindex="0"', html)
        self.assertIn('href="https://regulator.example.org/report"', html)

    def test_static_company_profile_keeps_source_and_escapes_definition(self):
        entry = {"term": "公司A", "definition": "主营 <零件>", "url": "https://issuer.example.com/company"}
        html = company_cards({"companies": [entry], "sections": [{"companies": [entry]}]})
        self.assertIn("<h2>公司资料</h2>", html)
        self.assertEqual(html.count("<dt>公司A</dt>"), 1)
        self.assertIn("主营 &lt;零件&gt;", html)
        self.assertIn('href="https://issuer.example.com/company"', html)
        self.assertNotIn("名词解释", html)
