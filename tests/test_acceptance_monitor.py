from datetime import timedelta
import unittest
from backend.acceptance_monitor import START, report, usage_summary


class Acceptance(unittest.TestCase):
    def test_distinguish_actual_signal_from_chatgpt_usage_and_missing_hour(self):
        end = START + timedelta(hours=2)
        run = dict(id=1, lane="reading-inbox.yml", event="workflow_dispatch",
                   created_at=START.isoformat(), conclusion="success")
        receipts = [dict(id=1, inbox=dict(asOf=START.isoformat()), usage=[], issues=[])]
        signals = [dict(batch="1", at=START.isoformat(), kind="combined", focusSlots=[],
                        initialS=1), dict(batch="2", at=START.isoformat(), kind="test",focusSlots=[],initialS=0)]
        data = report(START,end,end,[run],receipts,signals,{"publishedHours":{}})
        self.assertEqual(data["observedClosedHours"],2)
        self.assertEqual(data["hoursWithSuccessfulDispatchInbox"],1)
        self.assertEqual(data["totalValidSignals"],1)
        self.assertEqual(data["hours"][0]["publishedIssues"],0)
        self.assertIsNone(data["measuredChatgptQuotaRatio"])
        self.assertFalse(data["canClaimOverallTargets"])

    def test_model_usage_separates_images_and_unknown(self):
        def row(p, task, model, tokens=None):
            r=dict(provider=p,task=task,model=model,endpoint="responses",at=START.isoformat())
            if tokens is not None:
                r["total_tokens"]=tokens
            return r
        rows=[row("kimi","draft","k3.1-pro",900),row("openai","text","gpt-6",10),
              row("openai","image-analysis","gpt-4.1-mini",100),
              row("openai","image-generation","gpt-image-2.6-flare")]
        totals=usage_summary([dict(usage=rows,issues=[])],START,START+timedelta(hours=1))["byProvider"]
        self.assertEqual(totals["openai_text"]["tokens"],10)
        self.assertEqual(totals["openai_vision"]["tokens"],100)
        self.assertEqual(totals["openai_image"]["unknown"],1)
        self.assertEqual(totals["kimi"]["tokens"],900)
