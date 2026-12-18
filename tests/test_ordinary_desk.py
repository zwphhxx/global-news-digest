from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch

from backend.ordinary_desk import coverage_counts, coverage_rank, write_edition


class OrdinaryDesk(TestCase):
    def test_source_diversity_uses_recently_uncovered_scopes(self):
        now = datetime(2026, 12, 15, 1, 0, tzinfo=timezone.utc)
        recent = [{"windowEnd": "2026-12-15T00:30:00Z", "stories": [
            {"channel": "科学与前沿技术", "region": "北美、欧洲"}]}]
        leads = [{"feed": "nsf"}, {"feed": "bbc-world-africa"}]
        counts = coverage_counts(recent, now)
        self.assertEqual(counts["regions"]["欧洲"], 1)
        self.assertEqual(coverage_rank(leads, counts), list(reversed(leads)))

    def test_only_reviewed_known_topic_is_attached(self):
        now = datetime(2026, 12, 15, 1, 0, tzinfo=timezone.utc)
        start = datetime(2026, 12, 15, 0, 30, tzinfo=timezone.utc)
        source = {"id": "example", "feed": "nsf", "title": "Research report", "url": "https://www.nsf.gov/report",
                  "reviewPriority": "B", "published": "2026-12-15T00:40:00Z"}
        quote = "The agency published the project results this week."
        draft = dict(index=0, title="研究团队公布项目结果", summary="研究团队发布项目报告，介绍了项目的阶段性成果及后续验证安排。"
                     "报告同时披露了观察范围和所用方法，研究团队计划在下一阶段重新核对主要发现。",
                     channel="科学与前沿技术", region="北美", quote=quote, source="NSF", topicId="existing")
        for reviewed in (True, False):
            with self.subTest(reviewed=reviewed), patch("backend.ordinary_desk.topic_catalog", return_value={
                    "existing": "既有专题"}), patch("backend.ordinary_desk.request_text", side_effect=[
                        dict(draft), dict(approved=True, reason="ok", linkTopic=reviewed)]):
                edition = write_edition([(source, quote)], [], now, start)
                self.assertEqual("topic" in edition["stories"][0], reviewed)

    def test_batch_preserves_individual_approvals(self):
        now=datetime(2026,12,15,1,tzinfo=timezone.utc)
        start=now.replace(hour=0)
        quote='A complete original report is available here.'
        sources=[(dict(id=str(i)*16,feed='nsf',url=f'https://www.nsf.gov/story/{i}',published=start.isoformat(),title='report',reviewPriority='B'),quote) for i in range(3)]
        drafts=[dict(index=i,title=f'科研项目启动第{i}期',source='NSF',channel='科学与前沿技术',region='北美',summary='研究团队已经公布了有关项目的新进展。'*5,quote=quote,topicId='') for i in range(3)]
        votes=[dict(index=i,approved=True,reason='ok',linkTopic=False) for i in (0,1,1,2)]
        with patch.dict('os.environ',GND_DESK_PROVIDER='kimi'),patch('backend.ordinary_desk.topic_catalog',return_value={}),patch('backend.ordinary_desk.request_text',side_effect=[dict(items=drafts),dict(items=votes)]):
            result=write_edition(sources,[],now,start)
            self.assertEqual(result['total'],2)
            self.assertEqual(result['story_ids'],['brief-'+'0'*16,'brief-'+'2'*16])
