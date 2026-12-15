"""Evaluate measured acceptance inputs without editing jobs or repository settings."""
import argparse
from datetime import timedelta
import json
from pathlib import Path

from .edition_validation import public_url, timestamp


def evaluate(report):
    hours = report.get("hours", [])
    blockers = []
    try:
        stamps = sorted(timestamp(row["hour"]) for row in hours)
        complete_day = len(stamps) == 24 and all(stamp.minute == stamp.second == stamp.microsecond == 0
                                                  for stamp in stamps) and all(
            later - earlier == timedelta(hours=1) for earlier, later in zip(stamps, stamps[1:]))
    except (KeyError, TypeError, ValueError):
        complete_day = False
    if not complete_day or any(row.get("coverageVerified") is not True for row in hours):
        blockers.append("hourly_coverage_incomplete")

    forecast_wakes = None
    if complete_day and all(type(row.get("projectedWebhookRuns")) is int and row["projectedWebhookRuns"] >= 0
                            for row in hours):
        forecast_wakes = sum(row["projectedWebhookRuns"] for row in hours)
    if forecast_wakes is None or forecast_wakes > 8:
        blockers.append("webhook_reduction_unverified")

    independent = report.get("independentReview") or {}
    expected = independent.get("knownS")
    handled = independent.get("publishedOrIndependentlyResolvedS")
    missed = None
    if public_url(independent.get("evidenceUrl")) and isinstance(expected, list) and isinstance(handled, list):
        if all(isinstance(item, str) and item for item in expected + handled):
            missed = sorted(set(expected) - set(handled))
    if missed is None or missed or independent.get("unresolvedHighRisk") != []:
        blockers.append("independent_major_coverage_unverified")

    quality = report.get("editorialQuality") or {}
    if not public_url(quality.get("evidenceUrl")) or any(quality.get(field) != [] for field in (
            "materialFactErrors", "amountErrors", "sourceIndependenceFailures", "channelAndRegionalGaps",
            "unexplainedEditorialWindows", "requiredImageFailures")):
        blockers.append("editorial_quality_unverified")

    publication = report.get("publication") or {}
    if any(publication.get(field) != [] for field in
           ("duplicateStoryIds", "overlappingWindows", "conflictingIssues", "awaitingPublic")):
        blockers.append("publication_anomalies_unresolved")
    if report.get("rollbackVerified") is not True:
        blockers.append("rollback_unverified")

    text_tokens = report.get("openaiTextTokens")
    text_target = None if not complete_day or type(text_tokens) is not int or text_tokens < 0 else text_tokens < 5000
    quota_ratio = report.get("measuredChatgptQuotaRatio")
    quota_target = (quota_ratio <= .4 if complete_day and type(quota_ratio) in (float, int)
                    and 0 <= quota_ratio <= 1 else None)
    grey_hours = report.get("verifiedGrayHours")
    gray_complete = type(grey_hours) is int and grey_hours >= 48 and report.get("day7Reviewed") is True
    return {"schema": "GND_CUTOVER_GATE_V1", "routingReady": not blockers,
            "knownSMissing": missed, "projectedWebhookRuns": forecast_wakes,
            "projectedChatgptRunsWithThreeScheduled": forecast_wakes + 3 if forecast_wakes is not None else None,
            "openaiTextTarget": text_target, "measuredChatgptQuotaTarget": quota_target,
            "postCutoverReviewComplete": gray_complete,
            "canClaimOverallTargets": not blockers and gray_complete and text_target is True and quota_target is True,
            "blockers": blockers}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    args = parser.parse_args()
    result = evaluate(json.loads(args.record.read_bytes()))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["routingReady"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
