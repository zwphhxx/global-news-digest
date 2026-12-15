"""Route only same-run, evidence-backed low-risk decisions through the optional gate."""
from .major_filter import can_hold


def partition(leads, shadow, *, run_id, as_of):
    if (not isinstance(shadow, dict) or shadow.get("status") != "observed" or shadow.get("runId") != run_id
            or shadow.get("inboxAsOf") != as_of):
        return leads, []
    rows = shadow.get("results")
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        return leads, []
    identifiers = [row.get("id") for row in rows]
    if any(not isinstance(key, str) for key in identifiers) or len(set(identifiers)) != len(identifiers):
        return leads, []
    decisions = {row["id"]: row for row in rows}
    review, routine = [], []
    for lead in leads:
        if can_hold(lead, decisions.get(lead["id"], {})):
            routine.append(lead)
        else:
            review.append(lead)
    return review, routine
