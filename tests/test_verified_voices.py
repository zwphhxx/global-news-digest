"""Exercise both sides of the read-only inbox to production report handoff."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from backend.collect_voices import fill_topic_photos
from backend.content_items import freeze_voice_identities
from backend.source_radar import init, prioritize
from backend.verified_voices import aligned, article_url, shortlist, supplement
from backend.voices_report import make_report

NOW = datetime(2026, 12, 13, 4, tzinfo=timezone.utc)
T = (NOW - timedelta(hours=2)).isoformat()
URL = "https://news.un.org/feed/view/zh/story/2026/12/12345"
ORIGIN = URL.replace("/feed/view", "")
TITLE = "联合国公布全球城市教育项目进展"
SUMMARY = "联合国公布全球城市教育项目的阶段性进展，多地学校已采用新的图书借阅方式。"


def page(title=TITLE, summary=SUMMARY, stamp=T):
    return (f'<meta property="article:published_time" content="{stamp}">'
            f'<meta name="description" content="{summary}">'
            f'<main><h1><span>{title}</span></h1><p>{summary}</p></main>')


class VerifiedVoices(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "inbox.sqlite"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        init(self.db)
        self.report = make_report({"checkedAt": NOW.isoformat(), "sources": {}}, None, [], [], shortlist=True)
        self.add("un-cn", URL, TITLE)

    def add(self, feed, url, title):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO health VALUES(?,?,?,?)", (feed, T, "", 1))
            self.db.execute("INSERT INTO leads VALUES(?,?,?,?)", (url, feed, T, title))

    def apply(self, fetch, translate=None, archive=None, editions=None):
        return supplement(self.report, archive or {}, editions or [], None, self.path, translate or self.fail, fetch)

    def test_round_trip_without_model_or_duplicate(self):
        fetch = Mock(return_value=page())
        result = self.apply(fetch)
        fetch.assert_called_once_with(ORIGIN)
        freeze_voice_identities(result)
        row, = result["sections"]
        self.assertEqual(result["headline"], TITLE)
        self.assertEqual(row["sources"][0]["url"], ORIGIN)
        self.assertEqual(row["sourcePublishedAt"], T)
        self.assertEqual(row["importance"], "C")
        self.assertEqual(len(row["sourceBrief"]["fingerprint"]), 64)
        self.assertEqual(self.report["sections"], [])
        self.assertIs(self.apply(self.fail, archive={"previous":result}), self.report)
        news = [{"windowEnd":T, "stories":[{"url":ORIGIN, "title":"其他标题"}]}]
        self.assertIs(self.apply(self.fail, editions=news), self.report)
        with patch.dict("os.environ", {"GND_OPENAI_API_KEY":"unused"}):
            fill_topic_photos(result, self.path.parent)

    def test_fail_closed(self):
        for raw in (page("其他标题"), page(summary="无关内容。"), page(stamp="2026-12-13"),
                    page(stamp=(NOW+timedelta(hours=1)).isoformat()), page().replace("<p>", "<div>"),
                    page(stamp=(NOW-timedelta(days=3)).isoformat())):
            with self.subTest(raw=raw):
                self.assertIs(self.apply(lambda _:raw),self.report)
        self.assertIs(self.apply(Mock(side_effect=TimeoutError())),self.report)
        with self.db:
            self.db.execute("UPDATE health SET checked=?", ((NOW-timedelta(hours=7)).isoformat(),))
        self.assertIs(self.apply(self.fail),self.report)
        self.path.unlink()
        self.assertIs(self.apply(self.fail),self.report)

    def test_no_automatic_access_to_unknown_destinations(self):
        for url in ("https://news.un.org.example.com/zh/story/2026/12/1", ORIGIN+"?external=1",
                    ORIGIN+"/../", "http://news.un.org/zh/story/2026/12/1"):
            self.assertFalse(article_url("un-cn",url))
        self.assertFalse(article_url("bbc-world",ORIGIN))
        self.assertEqual(article_url("un-cn",URL),ORIGIN)

    def test_editorial_priority_only_moves_ids(self):
        self.add("mit-news","https://news.mit.edu/2026/sample","Sample research")
        prioritize(self.db, NOW, [{"id":"x","url":ORIGIN}], {"status":"review",
                   "suggestions":[{"id":"x","question":"不得进入稿件"},{"id":"bogus"}]})
        self.assertTrue(shortlist(self.db,NOW,set())[0]["priority"])
        self.assertEqual(self.db.execute("SELECT url FROM desk_priority").fetchall(), [(ORIGIN,)])
        result = self.apply(lambda url:page())
        self.assertNotIn("不得进入稿件", str(result))

    def test_technical_terms_and_negations(self):
        self.assertFalse(aligned("low-latency voice agents", "低纬度语音特工"))
        self.assertTrue(aligned("low-latency voice agents", "低延迟语音智能体"))
        self.assertFalse(aligned("not open source", "开源"))
        self.assertTrue(aligned("not open source", "没有开源"))

    def test_translation_numeric_mismatch_and_publisher_limit(self):
        english = "New telescope observes 12 planets"
        summary = "The new telescope observes 12 planets in a distant region of space."
        for i in range(2):
            self.add("mit-news", "https://news.mit.edu/2026/test-"+str(i), english)
        def fetch(url):
            return page() if url == ORIGIN else page(english, summary)
        table = {english:"新望远镜发现12颗行星", summary:"这台新望远镜在遥远的太空区域观测到了12颗行星。"}
        result = self.apply(fetch, table.get)
        self.assertEqual(len(result["sections"]), 2)
        self.assertEqual(sum(s["sourceBrief"]["translated"] for s in result["sections"]),1)
        table[summary] = table[summary].replace("12","21")
        self.assertEqual(len(self.apply(fetch,table.get)["sections"]),1)

    def test_frozen_recovery_and_full_editions_untouched(self):
        self.report["recoveredAt"] = T
        self.assertIs(self.apply(self.fail),self.report)
        del self.report["recoveredAt"]
        self.report["sections"] = [{}]*8
        self.assertIs(self.apply(self.fail),self.report)
