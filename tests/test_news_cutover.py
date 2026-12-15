from datetime import datetime, timedelta, timezone
from unittest import TestCase

from backend.news_cutover import evaluate


class NewsCutover(TestCase):
    def record(self):
        start = datetime(2026, 12, 14, tzinfo=timezone.utc)
        return {"hours": [dict(hour=(start + timedelta(hours=i)).isoformat(), coverageVerified=True,
                               projectedWebhookRuns=int(i % 4 == 0)) for i in range(24)],
                "independentReview": dict(evidenceUrl="https://example.org/coverage-report", knownS=["event"],
                                          publishedOrIndependentlyResolvedS=["event"], unresolvedHighRisk=[]),
                "editorialQuality": dict(evidenceUrl="https://example.org/quality-report", materialFactErrors=[],
                                         amountErrors=[], sourceIndependenceFailures=[], channelAndRegionalGaps=[],
                                         unexplainedEditorialWindows=[], requiredImageFailures=[]),
                "publication": dict(duplicateStoryIds=[], overlappingWindows=[], conflictingIssues=[], awaitingPublic=[]),
                "openaiTextTokens": 2500, "rollbackVerified": True}

    def test_operational_readiness_never_implies_measured_quota_savings(self):
        result = evaluate(self.record())
        self.assertTrue(result["routingReady"])
        self.assertEqual(result["projectedChatgptRunsWithThreeScheduled"], 9)
        self.assertIsNone(result["measuredChatgptQuotaTarget"])
        self.assertFalse(result["canClaimOverallTargets"])

    def test_bad_coverage_or_lead_miss_blocks_cutover(self):
        record = self.record()
        record["hours"][4]["hour"] = record["hours"][3]["hour"]
        record["independentReview"]["publishedOrIndependentlyResolvedS"] = []
        result = evaluate(record)
        self.assertFalse(result["routingReady"])
        self.assertEqual(result["knownSMissing"], ["event"])
        self.assertIn("hourly_coverage_incomplete", result["blockers"])

    def test_failed_savings_gate_does_not_change_the_count_threshold(self):
        record = self.record()
        for hour in record["hours"]:
            hour["projectedWebhookRuns"] = 1
        result = evaluate(record)
        self.assertEqual(result["projectedChatgptRunsWithThreeScheduled"], 27)
        self.assertIn("webhook_reduction_unverified", result["blockers"])

    def test_quality_failure_blocks_routing_even_if_signal_target_is_met(self):
        record = self.record()
        record["editorialQuality"]["amountErrors"].append("company story")
        self.assertIn("editorial_quality_unverified", evaluate(record)["blockers"])
