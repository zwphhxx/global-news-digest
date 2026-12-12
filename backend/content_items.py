"""Project immutable NEWS_V2 and sectioned reports to the public article contract."""
from collections import defaultdict
from datetime import date
from copy import deepcopy
import json
from pathlib import Path
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

if __package__:
    from .explain import enrich
    from .reading_edition import reading_edition
    from .reading_context import apply_context, accepted_identity
    from .edition_validation import LEVELS, fingerprint, public_url, timestamp
    from .photo_reuse import photo_priority
else:
    from explain import enrich
    from reading_edition import reading_edition
    from reading_context import apply_context, accepted_identity
    from edition_validation import LEVELS, fingerprint, public_url, timestamp
    from photo_reuse import photo_priority

ROOT = Path(__file__).resolve().parents[1]
KIND = ("news", "voice", "company")
SAFE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,195}")
TRACKING = {"fbclid", "gclid", "mc_cid", "mc_eid"}


def read_json(path, fallback):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else fallback


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def source_key(url):
    if not public_url(url):
        return ""
    parts = urlsplit(url)
    query = sorted((key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
                   if not key.lower().startswith("utm_") and key.lower() not in TRACKING)
    return urlunsplit(("https", parts.netloc.lower(), parts.path.rstrip("/") or "/", urlencode(query), ""))


def source_rows(rows):
    items = {}
    for row in rows:
        url = row.get("url")
        if key := source_key(url):
            label = row.get("label") or row.get("name") or urlsplit(url).hostname
            item = {"label": label, "url": url}
            if row.get("role"):
                item["role"] = row["role"]
            previous = items.get(key)
            if previous is None or (previous.get("role") != "primary" and item.get("role") == "primary"):
                items[key] = item
    return list(items.values())


def strings(value):
    return [part for part in (value if isinstance(value, list) else [value]) if isinstance(part, str) and part.strip()]


def documented_time(value):
    if not isinstance(value, str):
        return None
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            date.fromisoformat(value)
        else:
            timestamp(value)
    except ValueError:
        return None
    return value


def add_editorial(body, addition):
    if not addition:
        return
    for field in ("details", "background", "why", "impactScope", "impact", "watch"):
        if strings(addition.get(field)):
            body[field] = list(dict.fromkeys([*strings(body.get(field)), *strings(addition[field])]))
    for field, key in (("sources", "url"), ("exhibits", "title"), ("glossary", "term"), ("companies", "term")):
        if isinstance(addition.get(field), list):
            body[field] = list({row[key]: row for row in [*(body.get(field) or []), *addition[field]] if row.get(key)}.values())
    for key, links in addition.get("contextSources", {}).items():
        if strings(links):
            context = body.setdefault("contextSources", {})
            context[key] = list(dict.fromkeys([*strings(context.get(key)), *strings(links)]))
    if addition.get("sections"):
        body["sections"] = addition["sections"]
    if addition.get("explainerImage") and not body.get("explainerImage"):
        body["explainerImage"] = addition["explainerImage"]


def story_id(kind, own_id):
    value = f"{kind}--{own_id}"
    if not SAFE_ID.fullmatch(value):
        raise ValueError(f"Invalid content ID: {value}")
    return value


def voice_identity(report, section, position, identities):
    legacy_section = section.get("legacySection", position)
    if type(legacy_section) is not int or legacy_section < 1:
        raise ValueError(f'Invalid legacy section in {report["id"]}')
    mapped = identities.get(f'{report["id"]}/{legacy_section}')
    original = story_id("voice", f'{report["id"]}-{legacy_section}')
    identifier = section.get("contentId") or mapped or original
    if not isinstance(identifier, str) or not identifier.startswith("voice--") or not SAFE_ID.fullmatch(identifier):
        raise ValueError(f'Invalid voice ID in {report["id"]}')
    if mapped and mapped != identifier:
        raise ValueError(f'Voice identity was reassigned in {report["id"]}')
    return identifier, legacy_section


def freeze_voice_identities(report):
    """Assign once after editorial selection. Subsequent revisions preserve both fields."""
    for position, section in enumerate(report["sections"], start=1):
        identifier, legacy_section = voice_identity(report, section, position, {})
        section.setdefault("contentId", identifier)
        section.setdefault("legacySection", legacy_section)


def correction_rows(frontend):
    data = read_json(frontend / "report-corrections.json", {"schema": "REPORT_CORRECTIONS_V1", "corrections": []})
    if data["schema"] != "REPORT_CORRECTIONS_V1":
        raise ValueError("Unknown correction schema")
    return data["corrections"]


def correct_report(kind, report, rows):
    revised = defaultdict(list)
    for row in rows:
        if row["kind"] != kind or row["reportId"] != report["id"]:
            continue
        number = row.get("section")
        body = report if number is None else report["sections"][number - 1]
        field = row["field"]
        if field == "paragraphs":
            index = row["index"]
            values = body["paragraphs"]
            if values[index] == row["previous"]:
                values[index] = row["replacement"]
            elif values[index] != row["replacement"]:
                raise ValueError(f'Stale correction: {report["id"]}/{number}/{field}')
        elif body.get(field) == row["previous"]:
            body[field] = row["replacement"]
        elif body.get(field) != row["replacement"]:
            raise ValueError(f'Stale correction: {report["id"]}/{number}/{field}')
        revised[number].append(row)
    return revised


def make_record(identifier, kind, locator, body, edition, sources, revision=None, **fields):
    item = {
        "contentId": identifier, "kind": kind, "title": fields.pop("title"),
        "summary": fields.pop("summary"), "importance": fields.pop("importance", None),
        "format": fields.pop("format"), "sources": source_rows(sources),
        "media": {"cover": body["photo"]} if body.get("photo") else None,
        "bodyRef": f"articles/{identifier}/item.json", "revision": revision,
        "legacyLocator": locator,
    }
    if fields.get("eventId"):
        fields["eventId"] = f'{kind}:{fields["eventId"]}'
    for key in ("eventAt", "sourcePublishedAt", "collectedAt", "sitePublishedAt", "windowEnd"):
        if key in fields:
            fields[key] = documented_time(fields[key])
    item.update({key: value for key, value in fields.items() if value is not None and value != ""})
    return {"schema": "CONTENT_BODY_V1", "item": item, "body": body, "edition": edition}


def build_news(archive, overlays, corrections):
    photos = {(row["editionId"], row["storyId"]): row["photo"] for row in overlays["photo"]["photos"]}
    additions = {(row["editionId"], row["storyId"]): row for row in overlays["editorial"]["stories"]}
    by_story = {(row["edition"], row["story"]): row for row in corrections}
    for edition in archive["editions"]:
        meta = {key: edition[key] for key in ("id", "label", "windowEnd", "publishedAt") if key in edition}
        for original in edition["stories"]:
            body = deepcopy(original)
            key = (edition["id"], body["id"])
            addition = photos.get(key)
            if photo_priority(addition) > photo_priority(body.get("photo")):
                body["photo"] = addition
            if body["id"] in archive.get("suppressedCovers", {}).get(edition["id"], []):
                body.pop("photo", None)
            overlay = additions.get(key)
            add_editorial(body, overlay)
            revision = {"type": "supplement"} if overlay else None
            correction = by_story.get(key)
            if (correction and body.get("evidence") == correction["previous"]
                and any(row.get("source", {}).get("url") == correction["source"] for row in body.get("exhibits", []))):
                body["evidence"] = correction["replacement"]
                revision = {"type": "correction", "corrections": [correction]}
            topic = body.get("topic")
            topic_label = topic.get("label") if isinstance(topic, dict) else None
            topic = topic.get("id") if isinstance(topic, dict) else topic
            source = {"label": body.get("source"), "url": body.get("url")}
            if body.get("sourceRole"):
                source["role"] = body["sourceRole"]
            importance = body.get("level") if body.get("level") in LEVELS else None
            identifier = story_id("news", body["id"])
            yield make_record(
                identifier, "news", {"issueId": edition["id"], "storyId": body["id"]},
                body, meta, [source, *body.get("sources", [])], revision,
                title=body["title"], summary=body["summary"], importance=importance,
                format=body.get("format") or ("explainer" if body.get("explainer") else "brief" if not body.get("sections") and not body.get("details") else "report"),
                topicId=topic, topicLabel=topic_label, eventId=body.get("eventId"), updateId=body.get("updateId"),
                eventAt=body.get("eventAt"), sourcePublishedAt=body.get("reportedAt") or body.get("reported"),
                collectedAt=body.get("collectedAt") or edition.get("frozenAt"),
                sitePublishedAt=edition.get("publishedAt"), windowEnd=edition["windowEnd"],
                channel=body.get("channel") or body.get("category"), region=body.get("region"),
                whyImportant=next(iter(strings(body.get("why"))), None),
            )


def build_sections(kind, reports, identities, corrections):
    for original in reports:
        report = deepcopy(original)
        revision_rows = correct_report(kind, report, corrections)
        meta = {key: report[key] for key in ("id", "headline", "summary", "windowStart", "windowEnd") if key in report}
        for position, body in enumerate(report["sections"], start=1):
            company = kind == "company"
            if company:
                identifier = story_id(kind, body.get("articleId") or body["eventId"])
                legacy_section = position
            else:
                identifier, legacy_section = voice_identity(report, body, position, identities)
            title = body["title"]
            if len(report["sections"]) == 1 and title in ("地区搜索关注", "原文与细节"):
                title = report["headline"]
            context = body.get("trendContext") or {}
            summary = body.get("summary") or context.get("text") or next(iter(strings(body.get("paragraphs"))), "")
            sources = [*body.get("sources", []), *context.get("sources", []),
                       *(body.get("readingContext") or {}).get("sources", [])]
            revised = revision_rows.get(position, []) + (revision_rows.get(None, []) if position == 1 else [])
            revision = {"type": "correction", "revisedAt": max(row["revisedAt"] for row in revised),
                        "corrections": revised} if revised else None
            grade = body.get("importance")
            yield make_record(
                identifier, kind, {"issueId": report["id"], "section": legacy_section},
                body, meta, sources, revision, title=title, summary=summary,
                importance=grade if grade in LEVELS else None,
                format=body.get("format") or ("report" if company else body.get("kind") or "report"),
                eventId=body.get("eventId"), updateId=body.get("updateId"), topicId=body.get("topicId"),
                eventAt=body.get("eventAt"), sourcePublishedAt=body.get("sourcePublishedAt") or body.get("published"),
                collectedAt=body.get("collectedAt") or report.get("collectedAt"),
                sitePublishedAt=report.get("publishedAt"), windowEnd=report["windowEnd"],
                channel=body.get("channel"), region=body.get("region"), searchTerms=body.get("searchTerms"),
                whyImportant=body.get("whyImportant"),
            )


def verified_event_key(record):
    event = accepted_identity(record["body"].get("eventIdentity"))
    if not event:
        return None
    subject, action, when = (event[key] for key in ("subject", "action", "date"))
    item = record["item"]
    key = source_key(event.get("sourceUrl"))
    if urlsplit(key).path in ("", "/") or key not in {source_key(source["url"]) for source in item["sources"]}:
        return None
    return subject.casefold().strip(), action.casefold().strip(), when, key


def assign_events(records, reviewed):
    """An editorial match includes the shared source, actor, action, and day."""
    by_id = {record["item"]["contentId"]: record for record in records}
    reviewed_ids = set()
    reviewed_keys = defaultdict(set)
    for definition in reviewed:
        required = ("eventId", "subject", "action", "date", "sourceUrl", "contentIds")
        if any(not definition.get(field) for field in required):
            raise ValueError("Incomplete reviewed event identity")
        key = source_key(definition["sourceUrl"])
        signature = (definition["subject"].casefold().strip(), definition["action"].casefold().strip(),
                     definition["date"], key)
        reviewed_keys[signature].add(definition["eventId"])
        for identifier in definition["contentIds"]:
            if identifier not in by_id:
                continue
            item = by_id[identifier]["item"]
            known_date = str(item.get("sourcePublishedAt") or "")[:10]
            if key not in {source_key(source["url"]) for source in item["sources"]} or known_date != definition["date"]:
                raise ValueError(f"Reviewed event evidence no longer matches {identifier}")
            item["eventId"] = definition["eventId"]
            reviewed_ids.add(definition["eventId"])
    verified = defaultdict(list)
    for record in records:
        if key := verified_event_key(record):
            verified[key].append(record["item"])
    for key, items in verified.items():
        events = ({item.get("eventId") for item in items} & reviewed_ids) | reviewed_keys[key]
        if len(events) == 1 or (len(items) > 1 and not events):
            identifier = next(iter(events)) if events else "event-" + fingerprint(key)[:24]
            for item in items:
                item["eventId"] = identifier

    # A reused raw ID alone is not evidence of a common event.
    raw = defaultdict(list)
    for record in records:
        item = record["item"]
        if str(item.get("eventId", "")).startswith(("news:", "voice:", "company:")):
            raw[item["eventId"]].append(item)
    for items in raw.values():
        if len(items) > 1:
            for item in items:
                item.pop("eventId")
    # Surface possible matches for editorial review. Generic topic/title similarity never merges items.
    candidates = defaultdict(list)
    for record in records:
        item = record["item"]
        if not item.get("sourcePublishedAt"):
            continue
        day = str(item["sourcePublishedAt"])[:10]
        for source in item["sources"]:
            key = source_key(source["url"])
            if urlsplit(key).path != "/":
                candidates[(key, day)].append(item)
    return [
        {"sourceUrl": key, "date": day, "contentIds": sorted({item["contentId"] for item in items})}
        for (key, day), items in sorted(candidates.items())
        if len({item["kind"] for item in items}) > 1
        and (not all(item.get("eventId") for item in items) or len({item.get("eventId") for item in items}) > 1)
    ]


def legacy_key(item):
    locator = item["legacyLocator"]
    target = locator.get("storyId") or locator["section"]
    return f'{item["kind"]}/{locator["issueId"]}/{target}'


def project(content, archive, overlays, voices, companies, frontend=ROOT / "frontend"):
    identity = content / "identity"
    voice_ids = read_json(identity / "voice-content-ids.json", {}).get("entries", {})
    events = read_json(identity / "events.json", {}).get("events", [])
    corrections = correction_rows(frontend)
    records = [
        *build_news(archive, overlays, read_json(frontend / "corrections.json", [])),
        *build_sections("voice", voices["reports"], voice_ids, corrections),
        *build_sections("company", companies, {}, corrections),
    ]
    ids = {record["item"]["contentId"] for record in records}
    keys = {legacy_key(record["item"]) for record in records}
    if len(ids) != len(records) or len(keys) != len(records):
        raise ValueError("Duplicate content or legacy identity")
    catalog = read_json(identity / "reading-catalog.json", {"glossary": [], "companies": []})
    catalog["notes"] = read_json(identity / "knowledge-notes.json", {})
    report_terms = {report["id"]: report.get("glossary") or [] for report in voices["reports"]}
    edits = read_json(identity / "reading-edits.json", {})
    for record in records:
        record["reading"] = reading_edition(record, edits)
    apply_context(records, catalog, report_terms)
    explanations = read_json(identity / "explainers.json", {})
    for record in records:
        enrich(record, explanations)
    pending = assign_events(records, events)
    assign_topics(records)
    return records, pending


def assign_topics(records):
    """Link perspectives to topics without promoting a topical match to an event."""
    labels, source_topics, event_topics = {}, defaultdict(set), defaultdict(set)
    for record in records:
        item = record["item"]
        if item["kind"] != "news" or not (topic := item.get("topicId")):
            continue
        labels.setdefault(topic, item.get("topicLabel") or topic)
        if item.get("eventId"):
            event_topics[item["eventId"]].add(topic)
        if item["sources"]:
            url = source_key(item["sources"][0]["url"])
            if urlsplit(url).path.count("/") >= 2:
                source_topics[url].add(topic)
    for record in records:
        item, body = record["item"], record["body"]
        if item["kind"] == "news":
            continue
        choices = event_topics.get(item.get("eventId"), set()).copy()
        declared = item.pop("topicId", None)
        links = {source_key(s["url"]) for s in item["sources"]}
        if item["kind"] == "voice":
            context = body.get("trendContext") or {}
            if item["format"] == "trend":
                if context.get("association") != "explicit":
                    continue
                links &= {source_key(s["url"]) for s in context.get("sources", [])}
            # Reuse the primary document as topical evidence only. Never infer event equality.
            for url in links:
                choices.update(source_topics.get(url, ()))
        if isinstance(declared, str) and declared in labels and source_key(body.get("topicSourceUrl")) in links:
            choices.add(declared)
        if len(choices) == 1:
            topic = choices.pop()
            item.update(topicId=topic, topicLabel=labels[topic])
        elif choices:
            print("Review topic association", item["contentId"], sorted(choices))
