import json
import unittest
from backend.focus_review import request, slot_ledger, slots
from backend.edition_validation import timestamp
from backend.review_brief import compact


class FocusReview(unittest.TestCase):
    def test_cutover_and_dedup(self):
        self.assertFalse(slots(timestamp("2026-12-15T23:30:00+08:00")))
        t = timestamp("2026-12-16T16:14:00+08:00")
        focus = request(t, {}, None)
        self.assertEqual(focus["slots"], ["2026-12-16T16:00:00+08:00"])
        self.assertIn("inbox_missing_or_stale", focus["reasons"])
        ledger = slot_ledger({}, focus, t)
        self.assertIsNone(request(t, {"focusSlots":ledger}))
        self.assertIsNone(request(timestamp("2026-12-16T16:35:00+08:00"), {"focusSlots":ledger}, fallback=True))
        late = request(timestamp("2026-12-16T23:35:00+08:00"), {}, fallback=True)
        self.assertEqual(len(late["slots"]), 2)
        self.assertEqual(late["plannedFrom"], "2026-12-16T07:00:00+08:00")

    def test_inbox_metadata_never_proves_independence(self):
        t = timestamp("2026-12-16T23:14:00+08:00")
        focus = request(t, {}, {"asOf":t.isoformat(),"health":[],"candidates":[]})
        self.assertFalse(focus["independentCoverageVerified"])
        self.assertEqual(len(focus["uncoveredScopes"]["中国大陆三线"]), 3)
        data = dict(test=False,batch="123",leads=[],seen=["hidden"],focus=focus)
        self.assertEqual(json.loads(compact(data, {}, t.isoformat()))["focus"], focus)
        self.assertNotIn("seen", json.loads(compact(data, {}, t.isoformat())))
        self.assertNotIn("focus",json.loads(compact(dict(data,test=True),{},t.isoformat())))

    def test_midnight_backlog_then_morning_sweep(self):
        now = timestamp("2026-12-17T00:14:00+08:00")
        self.assertEqual(len(slots(now)), 2)
        self.assertFalse(slots(timestamp("2026-12-17T07:00:00+08:00")))

    def test_fallback_is_idempotent_after_committed_normal_or_backup(self):
        from backend.focus_review import fallback
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from contextlib import chdir
        t = timestamp("2026-12-16T16:35:00+08:00")
        with TemporaryDirectory() as tmp, chdir(tmp), patch.dict("os.environ",{
            "GITHUB_REPOSITORY":"owner/repo","GITHUB_RUN_ID":"100"},clear=True):
            Path("major-review.json").write_text(json.dumps({"seen":["candidate"]}))
            with patch("backend.focus_review.verify_pr"), patch("backend.focus_review.git") as git, \
                 patch("backend.focus_review.gh") as gh, patch("backend.focus_review.recent_inbox",return_value=None):
                fallback(t)
                packet=json.loads(Path("batches/100.json").read_text())
                self.assertEqual(packet["leads"],[])
                self.assertEqual(packet["focus"]["slots"],["2026-12-16T16:00:00+08:00"])
                self.assertEqual(json.loads(Path("major-review.json").read_text())["seen"],["candidate"])
                fallback(t)
                comments=[c for c in gh.call_args_list if c.args[:2]==("pr","comment")]
                self.assertEqual(len(comments),0)
                self.assertEqual(sum(c.args[0] == "push" for c in git.call_args_list),1)
