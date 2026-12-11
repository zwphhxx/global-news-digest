import unittest
from backend.photo_reuse import prioritize_covers


class CoverReuse(unittest.TestCase):
    def test_first_cover_kept_across_editions_and_voices(self):
        photo = dict(kind="event-photo", credit="作者", license="CC0",
                     url="https://upload.wikimedia.org/wikipedia/commons/a/aa/Example.jpg")
        duplicate = {**photo, "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/aa/Example.jpg/400px-Example.jpg"}
        new_image = {**photo, "url": "https://example.org/new.jpg"}
        first = {"id": "first", "windowEnd": "1", "stories": [{"id": "story", "photo": photo}]}
        second = {"id": "second", "windowEnd": "3", "stories": [{"id": "story", "photo": duplicate}]}
        report = {"windowEnd": "2", "sections": [{"photo": duplicate}, {"photo": new_image}]}
        self.assertEqual(prioritize_covers([second, first], [], [report], str), {"second": ["story"]})
        self.assertNotIn("photo", report["sections"][0])
        self.assertEqual(report["sections"][1]["photo"], new_image)
