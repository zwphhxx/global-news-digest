from datetime import datetime, timezone
import unittest

from backend.company_reports import make_sections
from backend.cloud_publish import select_cover_jobs


class CompanyReports(unittest.TestCase):
    def test_requires_cited_primary_and_deduplicates_across_issues(self):
        url = "https://example.com/investors/fiscal-results"
        item = {"eventId": "firm-fiscal-results", "published": "2026-12-11", "title": "示例公司公布新财季营收",
                "paragraphs": ["该季收入按年增加并在正式公告中披露。", "公司将在下次电话会议提供新的年度指引。"],
                "sources": [{"label": "公司财报", "url": url, "role": "primary"}]}
        end = datetime(2026, 12, 11, 4, tzinfo=timezone.utc)
        self.assertEqual(make_sections([item], set(), [], end), [])
        sections = make_sections([item, item], {"example.com/investors/fiscal-results"}, [], end)
        self.assertEqual(len(sections), 1)
        self.assertEqual(make_sections([{**item, "eventId": "same-document-retry"}],
                                       {"example.com/investors/fiscal-results"}, [{"sections": sections}], end), [])

    def test_scheduled_covers_leave_an_older_story_a_chance(self):
        now = datetime(2026, 12, 11, 4, tzinfo=timezone.utc)
        jobs = [(now, "new", {"id": "first"}), (now, "new", {"id": "second"}),
                (now.replace(hour=1), "older", {"id": "older-story"})]
        self.assertEqual([row[1] for row in select_cover_jobs(jobs, 2, "", now)], ["new", "older"])
        self.assertEqual(select_cover_jobs(jobs, 2, "new", now), jobs[:2])
