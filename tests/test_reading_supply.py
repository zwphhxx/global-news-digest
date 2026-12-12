from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend.reading_brief import briefing, reserve
from backend.reading_supply import build_supply, inventory
from backend.source_radar import FEEDS, collect, init, candidates, canonical

NOW = datetime(2026, 12, 13, 1, tzinfo=timezone.utc)


def story(key, topic, title):
    return {"item": {"contentId": key, "kind": "news", "topicId": topic,
                     "title": title, "windowEnd": NOW.isoformat(),
                     "sources": [{"url": "https://example.org/" + key}]},
            "body": {"glossary": [{"term": "晶圆"}]}}


class ReadingSupplyTest(unittest.TestCase):
    def test_lead_and_archive_links(self):
        a, b = story("aaa", "chip", "芯片供应"), story("bbb", "chip", "芯片供应延期")
        c = story("ccc", "cars", "汽车出口")
        d = story("ddd", "retired", "撤回")
        d["item"]["withdrawn"] = True
        b["nextReads"] = [{"contentId": k} for k in ["aaa", "ccc", "ddd", "bbb"]]
        terms = [{"term":"晶圆","url":"https://zh.wikipedia.org/wiki/晶圓","definition":"说明"}]
        doc = inventory([a, b, c, d], "bbb", terms, {"晶圆": "举例"})
        self.assertEqual([i["id"] for i in doc["items"]], ["bbb", "ccc"])
        self.assertEqual(doc["items"][0]["links"], ["ccc"])
        self.assertEqual(doc["notes"]["晶圆"]["example"], "举例")
        self.assertEqual(doc["digest"], ["晶圆"])
        self.assertIn("贸易", doc["items"][1]["tags"])
        self.assertNotIn("notes", b)

    def test_preview_uses_only_verified_covers_and_available_thumbnails(self):
        rows = [story(key, key, key) for key in "abcdef"]
        files = {}
        for row, kind in zip(rows, ("reference-photo", "editorial-illustration", "event-photo")):
            digest = row["item"]["contentId"] * 64
            path = f"media/{digest}.webp"
            files[path] = digest
            row["item"]["media"] = {"cover": {"url": "/" + path, "kind": kind}}
        thumb = "media/thumbs/" + "a" * 64 + "-320.webp"
        files[thumb] = "1" * 64
        rows[3]["item"]["media"] = {"cover": {"url": "//example.org/photo.jpg"}}
        rows[4]["item"]["media"] = {"cover": {"url": "/media/" + "e" * 64 + ".jpg"}}
        before = json.dumps(rows)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "media-index.json").write_text(json.dumps(files))
            supply = root / "reading-supply.json"
            primary, secondary, pending = list(files)[:3]
            ready = {primary, secondary, thumb}
            build_supply(root, root, rows, origin="https://images.example.org",
                         ready=ready, backup={secondary})
            doc = json.loads(supply.read_bytes())
            a, b, c, *other = doc["items"]
            self.assertEqual([r["photoLabel"] for r in (a, b, c)], ["资料图", "AI 插画", "现场图"])
            self.assertEqual(a["photo"], "/" + primary)
            self.assertEqual(a["thumb"], "/" + thumb)
            self.assertNotIn("thumb", b)
            self.assertTrue(all("photo" not in row and "thumb" not in row for row in other))
            self.assertEqual(doc["media"]["default"], "base")
            self.assertEqual(doc["media"]["paths"], {"/" + secondary: "backup", "/" + pending: "local"})
            build_supply(root, root, rows, ready=set())
            local = json.loads(supply.read_bytes())
            self.assertNotIn("media", local)
            self.assertEqual(local["items"], doc["items"])
        self.assertEqual(json.dumps(rows), before)

    def test_preview_preserves_limit_without_image_manifest(self):
        rows = [story(str(i), str(i), str(i)) for i in range(370)]
        path = "/media/" + "0" * 64 + ".jpeg"
        rows[0]["item"]["media"] = {"cover": {"url": path}}
        doc = inventory(rows, None, [], {})
        self.assertEqual(len(doc["items"]), 360)
        self.assertEqual(doc["items"][0]["photo"], path)
        self.assertNotIn("thumb", doc["items"][0])
        self.assertNotIn("media", doc)

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        init(self.db)
        self.addCleanup(self.db.close)

    def test_inbox(self):
        self.assertEqual(len(FEEDS), 100)
        self.assertEqual(len(set(FEEDS.values())), len(FEEDS))
        self.assertTrue(all(canonical(url) for url in FEEDS.values()))
        def feed(url):
            if url == FEEDS["google"]:
                raise TimeoutError()
            return [(x, y, t, "") for x, y, t in [
                ("Example", "https://example.com/news?utm_source=a#fragment", NOW.isoformat()),
                ("Duplicate", "https://example.com/news", NOW.isoformat()),
                ("Bad", "javascript:void(0)", NOW.isoformat()),
                ("Too old", "https://example.org/old", "2026-11-30T00:00:00Z")]]
        self.assertEqual(collect(self.db,NOW,["openai","google"],feed), {"checked":1,"failed":1,"new":1})
        self.assertEqual(collect(self.db,NOW,["openai"],feed)["new"],0)
        self.assertEqual(len(candidates(self.db,NOW,set())),1)
        self.assertEqual(candidates(self.db,NOW,{"https://example.com/news"}),[])

    def test_desk_no_charge_without_key_or_candidates(self):
        with patch.dict(os.environ, {"GND_BRIEF_KEY": ""}):
            self.assertEqual(briefing(self.db, NOW, [{}], {}, self.fail)["status"], "metadata-only")
        self.assertEqual(briefing(self.db, NOW, [], {}, self.fail)["status"], "metadata-only")

    @patch.dict(os.environ, {"GND_BRIEF_KEY":"mock"})
    def test_only_review_suggestions_with_valid_source(self):
        leads = [{"id":"a","title":"Test"}]
        def api(body, key):
            self.assertNotIn("tools",json.loads(body))
            self.assertLessEqual(len(body),10000)
            cards = [{"index": i, "question": "如何理解", "check": "官方统计"} for i in [0,0,-1,1]]
            return {"status":"completed","usage":{"input_tokens":100,"output_tokens":60},
                    "output":[{"content":[{"type":"output_text","text":json.dumps({"cards":cards})}]}]}
        report = briefing(self.db,NOW,leads,{},api)
        self.assertEqual(report["status"],"review")
        self.assertEqual([i["id"] for i in report["suggestions"]],["a"])
        self.assertEqual(briefing(self.db,NOW,leads,{},self.fail)["status"],"skipped-limit")

    @patch.dict(os.environ, {"GND_BRIEF_KEY":"mock"})
    def test_uncertain_charge_never_retried(self):
        def fail(*args):
            raise TimeoutError()
        report = briefing(self.db, NOW, [{"title":"a"}], {}, fail)
        self.assertEqual(report["status"], "unavailable")
        self.assertFalse(reserve(self.db, "2026-12-13"))
        self.db.execute("UPDATE spend SET reserved=1000")
        self.db.commit()
        self.assertFalse(reserve(self.db, "2026-12-14"))
        self.assertTrue(reserve(self.db, "2027-01-01"))
