from datetime import datetime, timezone
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import cloud_covers as covers
from cloud_publish import cover_limit, cover_plan, public_status, readback_receipt, render_selected_covers, report_usage, wait_for_public


class StubImage:
    size = (2048, 1408)

    def crop(self, box):
        return box


class CloudCovers(unittest.TestCase):
    def test_bounded_commons_recovery(self):
        jobs = [(0, "issue", dict(id=str(i), level=grade, title="地球氧化", sourcePhotoOnly=True))
                for i, grade in enumerate("CBB")]
        with patch("cloud_publish.render_covers") as render:
            render_selected_covers(None, jobs, "test", [], None)
        stories = [job[2] for job in render.call_args.args[1]]
        self.assertTrue(all(s["sourcePhotoOnly"] for s in stories))
        self.assertFalse(any("_searchCommons" in job[2] for job in jobs))
        with patch.dict("os.environ", GND_COVER_TEXT_PROVIDER="kimi"), \
                patch.object(covers, "response_json", return_value={"query": "Rice University"}) as ask, \
                patch.object(covers, "wikimedia_files", return_value=[]) as search:
            for story in stories:
                list(covers.wikimedia_candidates(None, "test", story))
            ask.assert_called_once()
            self.assertEqual(search.call_count, 3)
            search.assert_any_call(query="Rice University filetype:bitmap")
            search.assert_any_call(query="地球氧化 filetype:bitmap")

    def test_public_readback_distinguishes_pending_edition_and_cover(self):
        issue = {"id": "issue-20261211t0525z", "stories": []}
        cover = {"editionId": issue["id"], "storyId": "story", "photo": {"url": "https://example.org/cover"}}
        manifest = {"edition": issue, "covers": [cover], "check_media": []}
        variants = [([], [], "awaiting_public"), ([dict(issue, stories=[{}])], [], "edition_conflict"),
                    ([issue], [], "covers_pending"), ([issue], [cover], "online")]
        for editions, photos, expected in variants:
            with self.subTest(expected=expected), patch("cloud_publish.fetch", side_effect=[
                    json.dumps({"editions": editions}), json.dumps({"photos": photos})]):
                self.assertEqual(public_status(manifest), expected)

    def test_delayed_pages_can_be_confirmed_without_resubmitting(self):
        manifest = {"edition": {"id": "issue-20261211t0525z"}, "covers": [], "check_media": []}
        with patch("cloud_publish.safe_public_status", side_effect=["awaiting_public", "online"]), patch(
                "cloud_publish.time.sleep") as sleep:
            self.assertEqual(wait_for_public(manifest, seconds=60), "online")
        sleep.assert_called_once_with(18)
        with patch("cloud_publish.safe_public_status", return_value="awaiting_public"):
            status = wait_for_public(manifest, seconds=0)
        result = readback_receipt(manifest, status, "a" * 40)
        self.assertEqual((result["acceptedCommit"], result["issue"], result["status"]),
                         ("a" * 40, "issue-20261211t0525z", "awaiting_public"))

    def test_usage_omits_prompts_and_responses(self):
        with patch("builtins.print") as log:
            report_usage("responses", {"model":"mini", "input":"private-prompt"},
                         {"usage":{"input_tokens": 20, "content":"private-output"},
                          "output":[{"type":"web_search_call"}, {"type":"message","text":"private-text"}]})
        line = log.call_args.args[0]
        self.assertNotIn("private", line)
        self.assertIn('"searches": 1', line)
        self.assertIn('"input_tokens": 20', line)

    def test_new_and_recovery_cover_limits_are_separate(self):
        with patch.dict("os.environ", {"GND_MAX_NEW_IMAGES": "5", "GND_MAX_IMAGES": "3"}):
            self.assertEqual(cover_limit({"max_images": "12"}, True), 5)
            self.assertEqual(cover_limit({}, False), 3)

    def test_usage_distinguishes_openai_image_analysis_from_text_assessment(self):
        with patch("cloud_publish.record") as write:
            report_usage("responses", {"model": "mini", "input": [{"content": [{"type": "input_image"}]}]},
                         {"usage": {"total_tokens": 40}})
        self.assertEqual(write.call_args.kwargs["task"], "image-analysis")

    def test_cover_plan_queues_missing_cover_and_retains_valid_reference(self):
        issue = "issue-20261211t0525z"
        photo = {"url": "https://example.org/cover.webp", "credit": "Photographer",
                 "license": "CC BY 4.0", "kind": "reference-photo", "label": "资料图"}
        edition = {issue: {"windowEnd": "2026-12-11T05:25:00Z", "stories": [
            {"id": "without-cover", "level": "A"},
            {"id": "with-cover", "level": "B", "photo": photo},
            {"id": "invalid id", "level": "C"},
        ]}}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "baseline").mkdir()
            (root / "baseline" / "news-photo-additions.json").write_text('{"photos": []}')
            now = datetime(2026, 12, 11, 6, tzinfo=timezone.utc)
            candidates, _, existing = cover_plan(root, edition, issue, now)
        self.assertEqual([(job[1], job[2]["id"]) for job in candidates], [(issue, "without-cover")])
        self.assertIn(photo, existing)

    def test_failed_crops_wait_for_next_batch(self):
        issue = "issue-20261211t0525z"
        jobs = [(0, issue, {"id": name, "sourcePhotoOnly": name == "source-only"})
                for name in ("first", "source-only", "retry-1", "retry-2", "retry-3", "retry-4", "retry-5")]
        saved = []

        def render(content, batch, secret, api, existing, record):
            if len(batch) == len(jobs):
                record({"editionId": issue, "storyId": "first", "photo": {"url": "/media/first.webp"}})

        with patch("cloud_publish.render_covers", side_effect=render) as render_batch:
            render_selected_covers(Path("."), jobs, "unused", [], saved.append)
        render_batch.assert_called_once()
        self.assertEqual(render_batch.call_args.args[1], jobs)
        self.assertEqual([r["storyId"] for r in saved], ["first"])

    def test_no_blind_generation_retry(self):
        from cloud_publish import request_openai
        with patch("cloud_publish.urlopen", side_effect=TimeoutError) as send:
            with self.assertRaises(ValueError):
                request_openai("images/generations", {}, "unused", 1)
            send.assert_called_once()

    @patch.dict("os.environ", {"GND_KIMI_API_KEY": "test"})
    def test_generation_is_pooled_and_bounded(self):
        for count, sizes in [(4,[4]), (9,[4,4,1]), (10,[4,4,2]), (12,[4,4,4]), (21,[4,4,4,4,2])]:
            jobs = [(0,"issue",dict(id=str(i))) for i in range(count)]
            with TemporaryDirectory() as root, patch.object(covers,"lookup_photo",return_value=None), patch.object(
                    covers,"draw_panels",side_effect=lambda api,secret,batch: [None]*len(batch)) as draw:
                covers.render_covers(Path(root), jobs+jobs[:1], "unused", None, [], Mock())
                self.assertEqual(sorted(len(c.args[2]) for c in draw.call_args_list),sorted(sizes))

    @patch.dict("os.environ", {"GND_KIMI_API_KEY": "test"})
    def test_news_batches(self):
        jobs = [(0,"issue",dict(id=str(i),level=g)) for i,g in enumerate("SABCBCC")]
        with TemporaryDirectory() as root, patch.object(covers,"lookup_photo",return_value=None), patch.object(
                covers,"draw_panels",side_effect=lambda api,secret,batch: [None]*len(batch)) as draw:
            covers.render_covers(Path(root), jobs, "unused", None, [], Mock())
            self.assertCountEqual(["".join(s["level"] for s in c.args[2]) for c in draw.call_args_list],
                                  ["S","A","BCBC","C"])

    def test_panel_crops_skip_grid_seams_and_keep_article_order(self):
        boxes = list(covers.panel_crops(StubImage(), 4))
        self.assertEqual(len(boxes), 4)
        self.assertLess(boxes[0][2], 1024)
        self.assertGreater(boxes[1][0], 1024)
        self.assertLess(boxes[1][3], 704)
        self.assertGreater(boxes[2][1], 704)
        self.assertGreater(boxes[3][0], 1024)

    def test_commons_requires_reuse_license_and_author(self):
        page = {"imageinfo": [{
            "mime": "image/jpeg",
            "url": "https://upload.wikimedia.org/fixture.jpg",
            "descriptionurl": "https://commons.wikimedia.org/wiki/File:Fixture.jpg",
            "extmetadata": {"License": {"value": "cc-by-4.0"}, "Artist": {"value": "<b>Author</b>"}},
        }]}
        self.assertEqual(covers.commons_photo(page)["credit"], "Author")
        meta = page["imageinfo"][0]["extmetadata"]
        meta["Restrictions"] = {"value": "other restrictions"}
        self.assertIsNone(covers.commons_photo(page))
        del meta["Restrictions"]
        meta["License"]["value"] = "cc-by-nc-4.0"
        self.assertIsNone(covers.commons_photo(page))

    def test_original_photo_requires_image_level_license(self):
        article = b'''<script type="application/ld+json">{
          "@type": "NewsArticle", "license": "https://creativecommons.org/licenses/by/4.0/",
          "image": [{"url": "/licenseless.jpg"},
          {"url": "/licensed.jpg", "creator": {"name": "Photographer"},
           "license": "https://creativecommons.org/licenses/by/4.0/"}]}
        </script>'''
        with patch.object(covers, "direct_download", return_value=article):
            row, = covers.original_candidates("https://www.nasa.gov/story")
        self.assertEqual(row[0], "https://www.nasa.gov/licensed.jpg")
        self.assertEqual(row[2]["credit"], "Photographer")

    def test_supporting_article_photo_is_tried_before_commons(self):
        story = {"id": "example", "url": "https://www.nasa.gov/story",
                 "sources": [{"url": "https://www.esa.int/story"}]}
        image = Mock(width=900, height=600)
        with patch.object(covers, "original_candidates", side_effect=[
            iter(()), iter([("https://www.esa.int/photo", {"www.esa.int"}, {}, "飞船")])
        ]) as originals, patch.object(covers, "photo_asset", return_value=(b"photo", image, "jpg")), patch.object(
            covers, "review_covers", return_value=["飞船停在平台上"]
        ), patch.object(covers, "wikimedia_candidates") as commons:
            photo, _, _ = covers.lookup_photo(None, "unused", story)
        self.assertEqual([call.args[0] for call in originals.call_args_list],
                         ["https://www.nasa.gov/story", "https://www.esa.int/story"])
        self.assertEqual(photo["kind"], "reference-photo")
        commons.assert_not_called()

    @patch.dict("os.environ", {"GND_KIMI_API_KEY": "test"})
    def test_source_only_rechecks_never_generate_again(self):
        with TemporaryDirectory() as tmp, patch.object(covers, "lookup_photo", return_value=None), patch.object(
            covers, "draw_panels", return_value=[None]
        ) as draw:
            covers.render_covers(Path(tmp), [
                (0, "issue", {"id": "existing-illustration", "sourcePhotoOnly": True}),
                (0, "issue", {"id": "missing"}),
            ], "unused", None, [], Mock())
        draw.assert_called_once_with(None, "unused", [{"id": "missing"}])

    def test_kimi_failure_leaves_photo_pending_without_generating(self):
        jobs = [(0, "issue", {"id": "news", "title": "飞船发射"})]
        with TemporaryDirectory() as root, patch.dict("os.environ", {"GND_KIMI_API_KEY": "test"}), patch.object(
            covers, "lookup_photo", side_effect=covers.CoverReviewUnavailable("Kimi unavailable")
        ), patch.object(covers, "draw_panels") as draw:
            save = Mock()
            covers.render_covers(Path(root), jobs, "unused", None, [], save)
        draw.assert_not_called()
        save.assert_not_called()

    def test_invalid_kimi_assessment_cannot_approve_a_photo(self):
        response = {"output": [{"type": "message", "content": [{"type": "output_text",
            "text": '{"results":[{"position":1,"approved":"true","prohibited_detail":false,"description":"飞船停在平台上"}]}'
        }]}]}
        with patch.object(covers, "preview", return_value={}), patch.object(
            covers, "kimi_response", return_value=response
        ):
            with self.assertRaisesRegex(covers.CoverReviewUnavailable, "invalid cover assessments"):
                covers.review_covers([({"title": "飞船发射"}, "飞船", Mock())], generated=False)

    def test_illustration_caption_rejects_invented_official_scenes(self):
        self.assertFalse(covers.safe_illustration_caption("韩国贸易部长在讲台上讲话，背景为国旗"))
        self.assertTrue(covers.safe_illustration_caption("硅晶圆与芯片制造设备的编辑插画"))

    def test_reference_office_must_match_covered_subject(self):
        index = {"title": "日本制造业景气调查", "url": "https://www.reuters.com/"}
        self.assertFalse(covers.grounded_photo_caption(index, "位于东京丰洲的IHI大楼外观"))
        institution = {"title": "亚洲开发银行公布经济展望", "url": "https://www.adb.org/"}
        self.assertTrue(covers.grounded_photo_caption(institution, "菲律宾马尼拉亚洲开发银行总部大门"))

    def test_duplicate_media_does_not_bind_twice(self):
        with TemporaryDirectory() as root:
            store = set()
            result = ({"sourceUrl": "https://commons.wikimedia.org/wiki/File:Fixture.jpg"}, b"one", "jpg")
            row = covers.save_cover(Path(root), "issue", {"id": "first"}, result, store)
            self.assertEqual(row["storyId"], "first")
            self.assertIsNone(covers.save_cover(Path(root), "issue", {"id": "duplicate"},
                                               (result[0], b"different bytes", "jpg"), store))


if __name__ == "__main__":
    unittest.main()

class DailyDirection(unittest.TestCase):
    def test_wrong_landmark_and_repeated_scene_are_withheld(self):
        rows = [{"title": t} for t in ["鸟鸣与语言", "雪山水源", "矿石运输"]]
        plans = [dict(position=i, objects=["树林"], style="object",
                      scene="鸟巢体育场的屋顶在落日下发亮" if i==1 else "山间细流穿过一整片深色的岩石",
                      direction="俯视构图与清冷色调") for i in (1,2,3)]
        with patch.object(covers, "response_json", return_value={"panels": plans}):
            out = covers.panel_subjects(None, "", rows)
        self.assertEqual([bool(p["objects"]) for p in out], [False,True,False])
        self.assertTrue(covers.wrong_subject(rows[0], "夕阳下的鸟巢体育场"))
        self.assertFalse(covers.wrong_subject({"title":"体育场赛事"}, "鸟巢体育场"))
