import unittest
from backend.event_review import assess
from test_event_facts import EDITION, NOW, STORY
from backend.event_facts import index_editions

BODY = "The instrument team completed laboratory calibration and presented the results. " * 10
FACT = "仪器项目组完成了地面校准并公布了此次实验的相关测试结果，结果仅适用于当前校准条件。"
LEAD = dict(id="lead", title="Instrument calibration complete", reviewPriority="A", revised=False)


class EventReview(unittest.TestCase):
    def setUp(self):
        self.index = index_editions([dict(EDITION, stories=[dict(STORY, evidence=FACT)])], NOW)
        self.vote = dict(index=0, decision="duplicate", story="one", quote=BODY[:70], archiveQuote=FACT)

    def test_duplicate_requires_two_matching_grounded_votes(self):
        ready, receipts = assess([LEAD], self.index, read=lambda _:BODY, judge=lambda *_a, **_kw:[self.vote])
        self.assertEqual(ready, [])
        self.assertEqual(receipts[0]["archiveSha256"], self.index[0]["sha256"])
        for change in [dict(quote="fake"), dict(archiveQuote="fake"), dict(story="unknown"),
                       dict(decision="refer")]:
            ready, _ = assess([LEAD], self.index, read=lambda _:BODY,
                              judge=lambda *_a, **_kw:[dict(self.vote, **change)])
            self.assertEqual(ready, [LEAD])
        ready, _ = assess([LEAD], self.index, read=lambda _:BODY,
                          judge=lambda *_a, **kw:[dict(self.vote, decision="refer") if kw else self.vote])
        self.assertEqual(ready, [LEAD])

    def test_risk_revision_S_duplicate_new_numbers_failure(self):
        for row in [dict(LEAD, reviewPriority="S"), dict(LEAD, revised=True),
                    dict(LEAD, title="Emergency alert")]:
            self.assertEqual(assess([row], self.index, read=lambda _:BODY,
                                    judge=lambda *_a, **_kw:[self.vote])[0], [row])
        self.assertEqual(assess([LEAD], self.index, read=lambda _: BODY+" 37 new results",
                                judge=lambda *_a, **_kw:[self.vote])[0], [LEAD])
        self.assertEqual(assess([LEAD], self.index, read=lambda _:BODY,
                                judge=lambda *_a, **_kw:[])[0], [LEAD])

    def test_explicit_routine_false_positive_requires_two_votes(self):
        row = dict(LEAD, reviewPriority="S", title="Opinion: Instrument calibration")
        routine = dict(self.vote, decision="routine", story="", archiveQuote="")
        self.assertEqual(assess([row], [], read=lambda _:BODY,
                                judge=lambda *_a, **_kw:[routine])[0], [])
        self.assertEqual(assess([dict(row, title="New instrument calibration")], [],
                                read=lambda _:BODY, judge=lambda *_a, **_kw:[routine])[0][0]["id"], "lead")

    def test_memo_binds_source_grade_and_online_fact_hash(self):
        from datetime import timedelta
        from backend.event_review import retain_memo
        ready, receipts = assess([LEAD], self.index, read=lambda _:BODY,
                                 judge=lambda *_a, **_kw:[self.vote], now=NOW)
        memo = retain_memo({}, receipts, NOW)
        self.assertEqual(ready, [])
        self.assertEqual(assess([LEAD], self.index, read=lambda _:BODY, memo=memo, now=NOW,
                                judge=lambda *_a, **_kw:self.fail("Unchanged should reuse"))[0], [])
        for row, body, index, now in [(LEAD, BODY+" changed", self.index, NOW),
                                     (LEAD, BODY, [], NOW),
                                     (LEAD, BODY, self.index, NOW+timedelta(hours=25)),
                                     (dict(LEAD, reviewPriority="S"), BODY, self.index, NOW)]:
            self.assertEqual(assess([row], index, read=lambda _:body, memo=memo, now=now,
                                    judge=lambda *_a, **_kw:[])[0], [row])
