"""Compact public handoff. Never export drafts, free-form model text or the seen ledger."""
import json
import re

from .major_filter import CHECKS, URGENT

def related(leads):
    # Suggestions only. Keep distinct publishers, numbers and conflicting reports.
    words = [set(re.findall(r"[a-z]{5,}", lead["title"].lower())) -
             {"after", "about", "their", "could", "would", "first", "world", "says", "before", "under"}
             for lead in leads]
    return [[i, j] for i, left in enumerate(words) for j in range(i)
            if len(left & words[j]) >= 3 and len(left & words[j]) * 2 >= min(len(left), len(words[j]))]


def compact(data, shadow, as_of):
    packet = {k: data[k] for k in ("test", "batch", "leads")}
    if not data["test"] and data.get("focus"):
        packet["focus"] = data["focus"]
    if (not data["test"] and isinstance(shadow, dict) and shadow.get("status") == "observed"
            and shadow.get("runId") == data["batch"] and shadow.get("inboxAsOf") == as_of
            and isinstance(shadow.get("results"), list)):
        hints = {}
        for i, lead in enumerate(data["leads"]):
            if lead.get("reviewPriority") != "A" or lead.get("revised") or URGENT.search(lead["title"]):
                continue
            matches = [r for r in shadow["results"] if isinstance(r, dict) and r.get("id") == lead["id"]]
            if len(matches) != 1:
                continue
            row = matches[0]
            hint = row.get("check")
            if (row.get("grade") == "A" and row.get("decision") == "refer" and row.get("draftPrepared") is True
                    and hint in (*CHECKS, "new_fact")
                    and all(row.get(k) == lead[k] for k in ("title", "published", "url"))):
                hints[str(i)] = hint
        if hints:
            packet["checkByIndex"] = hints
    pairs = related(data["leads"])
    if pairs:
        packet["compare"] = pairs
    return json.dumps(packet, ensure_ascii=False, separators=(",", ":"))
