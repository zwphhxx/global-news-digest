"""Calendar metadata and feed-only daily slices in Beijing time, grouped by month."""
from collections import defaultdict
from datetime import timedelta, timezone
from content_items import write_json
from edition_validation import timestamp

BEIJING = timezone(timedelta(hours=8))
FIELDS = {"id", "title", "source", "url", "reported", "summary", "update", "why", "photo",
          "channel", "category", "region", "level", "topic", "homepagePriority"}


def write_calendar(root, archive, overlays):
    days = defaultdict(list)
    topics = defaultdict(set)
    photos, editorial = defaultdict(list), defaultdict(list)
    for item in overlays["photo"]["photos"]:
        photos[item["editionId"]].append(item)
    for item in overlays["editorial"]["stories"]:
        if item.get("why"):
            editorial[item["editionId"]].append({k: item[k] for k in ("editionId", "storyId", "why")})
    def topic_id(story):
        topic = story.get("topic")
        return topic.get("id") if isinstance(topic, dict) else topic
    for edition in archive["editions"]:
        date = timestamp(edition.get("publishedAt") or edition["windowEnd"]).astimezone(BEIJING)
        days[date.date().isoformat()].append(edition)
        for story in edition["stories"]:
            if topic_id(story):
                topics[topic_id(story)].add(story["id"])
    calendar = []
    for day, editions in sorted(days.items(), reverse=True):
        ids = [e["id"] for e in editions]
        stories = [story for e in editions for story in e["stories"]]
        meta = [{k: e[k] for k in ("id", "publishedAt", "windowEnd", "label") if k in e} for e in editions]
        calendar.append({"day": day, "editions": meta, "count": len({s["id"] for s in stories})})
        doc = {
            "schema": archive["schema"], "day": day,
            "editions": [{**row, "stories": [{k: v for k, v in s.items() if k in FIELDS}
                          for s in e["stories"]]} for row, e in zip(meta, editions)],
            "topicCounts": {k: len(topics[k]) for k in sorted({topic_id(s) for s in stories if topic_id(s)})},
            "suppressedCovers": {k: archive.get("suppressedCovers", {}).get(k, []) for k in ids},
            "photoAdditions": {"schema": overlays["photo"]["schema"], "photos": [v for k in ids for v in photos[k]]},
            "editorialAdditions": {"schema": overlays["editorial"]["schema"], "stories": [v for k in ids for v in editorial[k]]},
        }
        write_json(root / "archive" / day[:7] / (day[8:] + ".json"), doc)
    write_json(root / "archive/index.json", {"schema": "GND_CALENDAR_V1", "days": calendar})
