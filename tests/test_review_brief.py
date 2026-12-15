import json
import unittest
from backend.review_brief import compact
from backend.major_filter import receipt


class Brief(unittest.TestCase):
    def test_binding_and_privacy(self):
        lead = dict(id="1", title="Budget", published="now", url="https://example.org/a", reviewPriority="A")
        data = dict(batch="123", test=False, leads=[lead], seen=["private"])
        vote = dict(lead, grade="A", decision="refer", draft=dict(text="private", nextCheck="核对金额"))
        shadow = dict(status="observed", runId="123", inboxAsOf="now", results=receipt([vote]))
        packet = compact(data, shadow, "now")
        self.assertNotIn("private", packet)
        self.assertEqual(json.loads(packet)["checkByIndex"], {"0": "figures"})
        for bad in [None, {}, dict(shadow, runId="456"), dict(shadow, results=shadow["results"] * 2),
                    dict(shadow, inboxAsOf="old"), dict(shadow, status="unavailable")]:
            self.assertNotIn("checkByIndex", compact(data, bad, "now"))
        for other in [dict(lead, reviewPriority="S"), dict(lead, revised=True), dict(lead, title="Earthquake")]:
            packet = json.loads(compact(dict(data, leads=[other]), shadow, "now"))
            self.assertEqual(packet["leads"], [other])
            self.assertNotIn("checkByIndex", packet)

    def test_related_keeps_conflicting_numbers(self):
        leads = [dict(title=f"Ukraine Russia exchange prisoners {n}", id=str(n)) for n in (300, 500)]
        packet = json.loads(compact(dict(batch="42", leads=leads, test=False), {}, "now"))
        self.assertEqual(packet["compare"], [[1, 0]])
        self.assertEqual(packet["leads"], leads)

    def test_gaps_preserve_unmonitored_scopes(self):
        from backend.editorial_gaps import gap_brief, gap_summary
        from datetime import datetime, timezone
        gaps = gap_summary({}, ["un"], datetime.now(timezone.utc))
        brief = gap_brief(gaps, "42")
        self.assertTrue(brief["independentReviewRequired"])
        self.assertIn("国际外交", brief["reviewScopes"]["分频道"])
        self.assertEqual(len(brief["reviewScopes"]["中国大陆三线"]), 3)
