import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import cloud_covers as covers


class StubImage:
    size = (2048, 1408)

    def crop(self, box):
        return box


class CloudCovers(unittest.TestCase):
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
            row, = covers.original_candidates({"url": "https://www.nasa.gov/story"})
        self.assertEqual(row[0], "https://www.nasa.gov/licensed.jpg")
        self.assertEqual(row[2]["credit"], "Photographer")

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
