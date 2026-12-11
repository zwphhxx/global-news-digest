from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from content_items import correct_report
from edition_validation import ROOT
from voice_enrichment import enrich_frozen
from voices_report import prepare_reports


class LegacyVoiceEnrichment(unittest.TestCase):
    def test_old_correction_survives_enrichment_of_original_stable_section(self):
        filename = "voices-20261211t03z.json"
        raw = (ROOT / "content/voices" / filename).read_bytes()
        frozen = json.loads(raw)
        pristine = deepcopy(frozen)
        original = frozen["sections"][2]

        def enrich(candidate):
            candidate["headline"] = "Model replacement of issue title"
            section = candidate["sections"][2]
            section["title"] = "Model replacement of section title"
            section["paragraphs"] = ["Model replacement of original text"]
            section["photo"] = {"url": "https://example.org/replacement-photo"}
            section["trendContext"] = {
                "text": "演员出现在新片的公开资料中，可能与这次搜索关注有关。",
                "sources": [{"label": "片方公告", "url": "https://example.org/news/filing"}],
                "association": "possible",
            }
            return 1

        with TemporaryDirectory() as temp:
            root = Path(temp)
            reports, additions, output = root / "reports", root / "additions", root / "public.json"
            reports.mkdir()
            fixture = reports / filename
            fixture.write_bytes(raw)
            self.assertTrue(enrich_frozen(frozen, additions, enrich))
            self.assertEqual(fixture.read_bytes(), raw)
            self.assertEqual(frozen, pristine)
            prepare_reports(reports, output, additions)
            [projected] = json.loads(output.read_text())["reports"]
            selected = projected["sections"][2]
            for key in ("title", "paragraphs", "photo"):
                self.assertEqual(selected.get(key), original.get(key))
            self.assertEqual(selected["trendContext"]["sources"][0]["label"], "片方公告")
            correct_report("voice", projected, [{
                "kind": "voice", "reportId": frozen["id"], "section": 3, "field": "title",
                "previous": original["title"], "replacement": "热搜｜Giancarlo Esposito",
            }])
            self.assertEqual(selected["title"], "热搜｜Giancarlo Esposito")
