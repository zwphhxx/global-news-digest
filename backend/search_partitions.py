"""Date-partitioned search records, in the reader's Beijing calendar."""
from collections import defaultdict
from datetime import timezone, timedelta
from content_items import write_json
from edition_validation import timestamp

LOCAL = timezone(timedelta(hours=8))
FIELDS = {"contentId", "kind", "title", "summary", "eventId", "sourcePublishedAt", "collectedAt",
          "windowEnd", "channel", "region", "importance", "searchText", "searchTerms"}


def day(item):
    value = item.get("sourcePublishedAt")
    if value and len(value) == 10:
        return value
    for field in ("sourcePublishedAt", "collectedAt", "windowEnd"):
        if item.get(field) and "T" in item[field]:
            return timestamp(item[field]).astimezone(LOCAL).date().isoformat()
    raise ValueError("Search item has no timestamp")


def write_parts(root, data):
    parts = []
    for kind, items in data.items():
        groups = defaultdict(list)
        for item in items:
            groups[day(item)[:7]].append(item)
        for month, group in sorted(groups.items(), reverse=True):
            group.sort(key=lambda row: (day(row), row["contentId"]))
            for start in range(0, len(group), 160):
                chunk = group[start:start + 160]
                rows = [{**{k: v for k, v in item.items() if k in FIELDS},
                         "sources": [{"label": row["label"]} for row in item["sources"]]} for item in chunk]
                path = f"search/{month}/{kind}-{start // 160}.json"
                write_json(root / path, {"schema": "CONTENT_ITEMS_V1", "items": rows})
                parts.append({"kind": kind, "path": path, "first": day(chunk[0]), "last": day(chunk[-1]),
                              "count": len(rows)})
    return sorted(parts, key=lambda row: (row["last"], row["first"]), reverse=True)
