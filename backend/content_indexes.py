"""Compile home and search indexes from the immutable content projection."""
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

from content_items import KIND, strings, write_json
from edition_validation import timestamp
from tracking import write_tracking
from front_page import score, sort_key
from search_partitions import write_parts

IMPORTANT = {"S": 0, "A": 1, "B": 3, "C": 4, None: 2}


def order_time(item):
    return timestamp(item["windowEnd"])


def home_grade(record, promotions):
    item, body = record["item"], record["body"]
    return item["importance"] or body.get("homepageLevel") or promotions.get(item["contentId"], {}).get("importance")


def home_priority(record, promotions):
    item, body = record["item"], record["body"]
    priority = body.get("homepagePriority")
    return (
        IMPORTANT.get(home_grade(record, promotions), IMPORTANT[None]),
        -(priority if type(priority) is int else 0),
        -order_time(item).timestamp(),
        item["contentId"],
    )


def home_eligible(record, newest, promotions):
    item, body = record["item"], record["body"]
    age = newest - order_time(item)
    if age > timedelta(days=1):
        return False
    priority = body.get("homepagePriority")
    explicit = type(priority) is int and priority >= 2
    grade = home_grade(record, promotions)
    if item["kind"] != "news":
        return bool(item["sources"]) and (grade in ("A", "S") or explicit)
    if grade in ("S", "A"):
        return True
    return grade in ("A", "B") and explicit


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


def groups_for(records, promotions):
    groups = defaultdict(list)
    for record in sorted(records, key=lambda record: home_priority(record, promotions)):
        item = record["item"]
        groups[item.get("eventId") or item["contentId"]].append(item)
    return groups


def write_indexes(output: Path, records, promotions):
    groups = groups_for(records, promotions)
    topic_counts = Counter(record["item"]["topicId"] for record in records if "topicId" in record["item"])
    data = {kind: [] for kind in KIND}
    ranked = sorted(records, key=lambda record: (-order_time(record["item"]).timestamp(), record["item"]["contentId"]))
    for record in ranked:
        item = record["item"]
        data[item["kind"]].append(searchable(record))
    files = {kind: f"search-{kind}.json" for kind in KIND}
    for kind, entries in data.items():
        write_json(output / files[kind], {"schema": "CONTENT_ITEMS_V1", "items": entries})
    write_json(output / "search-index.json", {"schema": "SEARCH_INDEX_V1", "indexes": files,
                                            "parts": write_parts(output, data)})

    items = []
    if ranked:
        newest = order_time(ranked[0]["item"])
        selected_events = set()
        for record in sorted(ranked, key=lambda r: home_grade(r, promotions) != "S"):
            item = record["item"]
            event = item.get("eventId") or item["contentId"]
            if event in selected_events or not home_eligible(record, newest, promotions):
                continue
            if record["body"].get("materialUpdate") is False:
                continue
            selected_events.add(event)
            related = [other for other in groups[event] if other["contentId"] != item["contentId"]]
            hours = (newest - order_time(item)).total_seconds() / 3600
            rank = score(record, home_grade(record, promotions), hours)
            items.append({**item, "frontRank": rank, "related": related})
        # Fill open slots from the published archive only. Never promote a brief to lead.
        for record in ranked:
            if len(items) >= 4:
                break
            item, body = record["item"], record["body"]
            event = item.get("eventId") or item["contentId"]
            if (event in selected_events or item["kind"] != "news"
                    or item.get("importance") not in ("B","C") or not item.get("sources")
                    or newest - order_time(item) > timedelta(days=1)
                    or body.get("materialUpdate") is False
                    or body.get("frontPage", {}).get("material") is False
                    or record.get("series", {}).get("followUp")):
                continue
            selected_events.add(event)
            related = [other for other in groups[event] if other["contentId"] != item["contentId"]]
            hours = (newest - order_time(item)).total_seconds() / 3600
            rank = score(record, item["importance"], hours)
            items.append({**item, "frontRank": rank, "related": related})
        items.sort(key=sort_key)
    lead = next((i for i in items if i["frontRank"]["lead"]), None)
    secondary = [i for i in items if i is not lead]
    secondary.sort(key=lambda i: (-i["frontRank"]["score"], -order_time(i).timestamp(), i["contentId"]))
    highlights = [i for i in secondary if i["frontRank"]["lead"]][:3]
    recent = sorted((i for i in secondary if i not in highlights or len(secondary)<=3),
                    key=order_time, reverse=True)[:4]
    # The complete set stays searchable. Limit homepage image and scrolling costs.
    keep = {i["contentId"] for i in highlights + recent}
    counts = Counter()
    items = [lead] if lead else []
    for i in secondary:
        kind = i["kind"]
        if i["contentId"] not in keep and i["frontRank"]["grade"] != "S":
            if counts[kind] >= (10 if kind == "news" else 4):
                continue
            counts[kind] += 1
        items.append(i)
    timelines = [sorted(group, key=order_time, reverse=True) for group in groups.values()
                 if len(group) > 1 and group[0].get("eventId")]
    timelines.sort(key=lambda group: order_time(group[0]), reverse=True)
    write_json(output / "events.json", {"schema": "EVENTS_V1", "groups": timelines})
    tracking = write_tracking(output, ranked, items[0].get("topicId") if items else None, items)
    write_json(output / "home-index.json", {
        "leadId": lead["contentId"] if lead else None,
        "secondaryIds": [i["contentId"] for i in highlights if i not in recent],
        "latestIds": [item["contentId"] for item in recent],
        "schema": "HOME_INDEX_V1", "asOf": ranked[0]["item"]["windowEnd"] if ranked else None,
        "items": items, "topicCounts": {i["topicId"]: topic_counts[i["topicId"]] for i in items if i.get("topicId")},
        "tracking": tracking,
    })
