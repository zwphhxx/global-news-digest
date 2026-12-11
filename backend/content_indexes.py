"""Compile home and search indexes from the immutable content projection."""
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

from content_items import KIND, source_key, strings, write_json
from edition_validation import timestamp

IMPORTANT = {"S": 0, "A": 1, "B": 3, "C": 4, None: 2}


def order_time(item):
    return timestamp(item["windowEnd"])


def home_priority(record):
    item, body = record["item"], record["body"]
    priority = body.get("homepagePriority")
    return (
        IMPORTANT.get(item["importance"], IMPORTANT[None]),
        -(priority if type(priority) is int else 0),
        -order_time(item).timestamp(),
        item["contentId"],
    )


def home_eligible(record, newest):
    item, body = record["item"], record["body"]
    age = newest - order_time(item)
    grade = item["importance"]
    if age > timedelta(days=1):
        return False
    if grade in ("S", "A") and (grade == "S" or age <= timedelta(hours=3)):
        return True
    if item["kind"] == "news":
        priority = body.get("homepagePriority")
        return grade in ("A", "B") and type(priority) is int and priority >= 2
    if item["kind"] == "company":
        return age <= timedelta(hours=6) and any(row.get("role") == "primary" for row in item["sources"])
    if age > timedelta(hours=4):
        return False
    if item["format"] == "trend":
        sources = body.get("trendContext", {}).get("sources", [])
        return len({source_key(row["url"]) for row in sources if source_key(row["url"])}) >= 2
    return item["format"] == "statement" and len(item["sources"]) >= 2


def qualified_terms(body):
    for collection in ("glossary", "companies"):
        for entry in body.get(collection, []):
            yield from (entry.get("term"), *entry.get("aliases", []))
    yield from body.get("searchTerms", [])


def searchable(record):
    item, body = record["item"], record["body"]
    words = [*qualified_terms(body), *(row["label"] for row in item["sources"])]
    words.extend(strings(body.get("summary")))
    words.extend(strings(body.get("details")))
    words.extend(strings(body.get("paragraphs")))
    words.extend(strings(body.get("update")))
    words.extend(part for section in body.get("sections", []) for part in strings(section.get("paragraphs")))
    search_text = " ".join(dict.fromkeys(word.strip() for word in words if isinstance(word, str) and word.strip()))
    return {**item, "searchText": search_text[:2400]}


def groups_for(records):
    groups = defaultdict(list)
    for record in sorted(records, key=home_priority):
        item = record["item"]
        groups[item.get("eventId") or item["contentId"]].append(item)
    return groups


def write_indexes(output: Path, records):
    groups = groups_for(records)
    topic_counts = Counter(record["item"]["topicId"] for record in records if "topicId" in record["item"])
    data = {kind: [] for kind in KIND}
    ranked = sorted(records, key=lambda record: (-order_time(record["item"]).timestamp(), record["item"]["contentId"]))
    for record in ranked:
        item = record["item"]
        data[item["kind"]].append(searchable(record))
    files = {kind: f"search-{kind}.json" for kind in KIND}
    for kind, entries in data.items():
        write_json(output / files[kind], {"schema": "CONTENT_ITEMS_V1", "items": entries})
    write_json(output / "search-index.json", {"schema": "SEARCH_INDEX_V1", "indexes": files})

    items = []
    if ranked:
        newest = order_time(ranked[0]["item"])
        selected_events = set()
        for record in sorted(ranked, key=home_priority):
            item = record["item"]
            event = item.get("eventId") or item["contentId"]
            if event in selected_events or not home_eligible(record, newest):
                continue
            selected_events.add(event)
            related = [other for other in groups[event] if other["contentId"] != item["contentId"]]
            items.append({**item, "related": related})
    write_json(output / "home-index.json", {
        "schema": "HOME_INDEX_V1", "asOf": ranked[0]["item"]["windowEnd"] if ranked else None,
        "items": items, "topicCounts": dict(topic_counts),
    })
