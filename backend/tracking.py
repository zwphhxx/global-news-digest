"""Compile small topic summaries and separate, source-linked timelines."""
from collections import defaultdict
from datetime import timedelta
import re

from content_items import write_json
from continuity import directory
from edition_validation import fingerprint, timestamp


def progress_key(item):
    return (item.get("eventId") or item["contentId"], item.get("updateId") or "")


def reader_text(text):
    if not isinstance(text, str):
        return ""
    text = re.sub(r"^(?:跨窗口补报|跨窗补报|独立补报)[。．，： ]*", "", text.strip())
    if re.search(r"待核|本轮取得|上一稿|补报|采编|收录窗口", text):
        return ""
    return text


def link(item):
    return {k: item[k] for k in ("kind", "contentId", "title", "format", "windowEnd", "summary", "eventId")
            if k in item} | {"source": item["sources"][0].get("label", "") if item.get("sources") else ""}


def write_tracking(output, ranked, lead, home=None):
    by_topic = defaultdict(list)
    slots = {item["contentId"]: item for item in (home or [])}
    for record in ranked:
        if topic := record["item"].get("topicId"):
            by_topic[topic].append(record)
    topics, featured = [], []
    newest = timestamp(ranked[0]["item"]["windowEnd"]) if ranked else None
    for topic, entries in by_topic.items():
        groups, voices, terms = defaultdict(list), [], {}
        for record in entries:
            item, body = record["item"], record["body"]
            if item["kind"] == "voice":
                voices.append(link(item))
            else:
                groups[progress_key(item)].append(record)
            for field in ("glossary", "companies"):
                for term in body.get(field, []):
                    terms.setdefault(term["term"], {**term, "company": field == "companies"})
        if not groups:
            continue
        # Date a change by its first appearance. A later perspective cannot bump it to the top.
        changes = sorted(groups.values(), key=lambda rows: timestamp(rows[-1]["item"]["windowEnd"]), reverse=True)
        current = changes[0][-1]
        first, body = current["item"], current["body"]
        anchor = next((r["item"] for r in entries if r["item"]["kind"] == "news"), first)
        label = anchor.get("topicLabel") or topic
        path = f'tracking/{fingerprint(topic)[:24]}.json'
        header = dict(id=topic, label=label, channel=anchor.get("channel") or "其他",
                      count=len(groups), articles=len(entries), updated=first["windowEnd"],
                      headline=first.get("title", label), version=fingerprint(sorted(rows[-1]["item"]["contentId"] for rows in changes))[:24], path=path)
        topics.append(header)
        nodes = [{"key": fingerprint(progress_key(rows[-1]["item"]))[:24],
                  "items": [link(r["item"]) for r in reversed(rows)]} for rows in changes]
        detail = {key: text for key in ("status", "watch", "background")
                  if (text := reader_text(body.get(key)))}
        comparison = next((r["item"]["comparison"] for r in changes[0] if r["item"].get("comparison")), None)
        write_json(output / path, dict(schema="TRACKING_TOPIC_V1", topic=header, nodes=nodes,
                                       voices=voices, terms=list(terms.values()), comparison=comparison, **detail))
        # A topic can span unrelated events. Match the current progress by its
        # exact content IDs, including other perspectives on that same event.
        linked = next((slots[row["item"]["contentId"]] for row in changes[0]
                       if row["item"]["contentId"] in slots), None)
        update = reader_text(body.get("update"))
        if linked is not None and len(groups) > 1:
            linked["progress"] = {"id":topic, "count":len(groups), "change":update,
                                  "version":header["version"]}
        if (not linked and len(groups) > 1 and first.get("importance") in ("S", "A", "B")
                and topic != lead and newest - timestamp(header["updated"]) <= timedelta(days=1)):
            featured.append((first["importance"], {**header, "change": update or header["headline"]}))
    topics.sort(key=lambda row: timestamp(row["updated"]), reverse=True)
    write_json(output / "tracking.json", {"schema": "TRACKING_V1", "topics": topics, "series":directory(ranked)})
    featured.sort(key=lambda pair: (("S", "A", "B").index(pair[0]), -timestamp(pair[1]["updated"]).timestamp()))
    return [row for _, row in featured[:3]]
