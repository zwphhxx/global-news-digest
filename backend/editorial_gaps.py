"""Describe gaps in the incremental collection receipts without inferring coverage."""
from datetime import datetime, timedelta


def gap_summary(report, expected_feeds, now):
    by_feed = {row["feed"]: row for row in report.get("health", [])}
    gaps = {}
    for feed in sorted(expected_feeds):
        row = by_feed.get(feed)
        if not row:
            gaps[feed] = "unchecked"
            continue
        if row.get("error"):
            gaps[feed] = "fetch_failed"
            continue
        checked = datetime.fromisoformat(row["checked"])
        if checked < now - timedelta(hours=2) or checked > now:
            gaps[feed] = "stale_or_invalid"
    return {
        "asOf": now.isoformat(),
        "expectedFeedCount": len(expected_feeds),
        "gaps": gaps,
        "coverage": report.get("coverage", {}),
        "priorityLeadIds": [
            row["id"] for row in report.get("candidates", [])
            if row.get("reviewPriority") in ("S", "A", "unrated")
        ],
    }
