import unittest

from backend.wires import link_reports


class WireLinks(unittest.TestCase):
    def test_only_unique_article_permalinks_are_linked(self):
        url = "https://example.org/item?id=1"
        items = [{"url": url + "&utm_source=rss"}, {"url": "https://example.org/"}, {"url": url + "0"}]
        editions = [{"id": "e1", "stories": [{"id": "s1", "url": url, "sources": [{"url": "https://example.org/"}]}]}]
        link_reports(items, editions)
        self.assertEqual(items[0]["report"], {"issue": "e1", "story": "s1"})
        self.assertNotIn("report", items[1])
        self.assertNotIn("report", items[2])
        editions[0]["stories"].append({"id": "s2", "url": url})
        link_reports(items, editions)
        self.assertNotIn("report", items[0])
