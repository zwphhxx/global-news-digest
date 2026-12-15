"""Filter repeated lead metadata before requesting independent editorial review."""
import json
import re
import unicodedata

if __package__:
    from .voices_topics import link_key, utc
else:
    from voices_topics import link_key, utc


def lead_identity(row):
    try:
        url = link_key(row["url"])
    except (KeyError, TypeError, ValueError):
        return "", ""
    title = re.sub(r"[^\w]+", "", unicodedata.normalize("NFKC", row.get("title", "")).casefold())
    return url, title


def select_new(leads, seen, previous_batches, editions):
    published = set()
    for edition in editions:
        for story in edition["stories"]:
            url, title = lead_identity(story)
            if url and title:
                published.add((url, title))
            try:
                stamp = utc(story["reportedAt"])
            except (KeyError, TypeError, ValueError):
                continue
            if url:
                published.add((url, stamp))
    previous = set()
    sent_ids = set(seen)
    previous_grades = {}
    for batch in previous_batches:
        if not batch.get("test"):
            for row in batch.get("leads", []):
                previous_grades.setdefault(row["id"], set()).add(row.get("reviewPriority"))
                url, title = lead_identity(row)
                if not (url and title):
                    continue
                try:
                    previous.add((url, title, utc(row["published"])))
                except (KeyError, TypeError, ValueError):
                    continue
    selected = []
    for row in leads:
        grades = previous_grades.get(row["id"], set())
        upgraded = row.get("reviewPriority") == "S" and bool(grades) and "S" not in grades
        if row["id"] in sent_ids and not upgraded:
            continue
        url, title = lead_identity(row)
        if not (url and title):
            continue
        try:
            stamp = utc(row["published"])
        except (KeyError, TypeError, ValueError):
            continue
        if (not upgraded and ((url, title, stamp) in previous or
                (not row.get("revised") and ((url, title) in published or (url, stamp) in published)))):
            continue
        selected.append(row)
        sent_ids.add(row["id"])
        previous_grades.setdefault(row["id"], set()).add(row.get("reviewPriority"))
        previous.add((url, title, stamp))
    return selected


def recent_archives(directory, limit=48):
    return [json.loads(path.read_text()) for path in sorted(directory.glob("*.json"))[-limit:]]
