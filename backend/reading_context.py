"""Source-preserving reading aids. No network requests during a build."""
from collections import Counter
from datetime import date
from functools import lru_cache
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

if __package__:
    from .edition_validation import public_url
else:
    from edition_validation import public_url

POLICY = json.loads(Path(__file__).with_name("reading-context.json").read_text(encoding="utf-8"))
INSTRUCTIONS = POLICY["instructions"]
FIELDS = ("glossary", "companies")


def valid_entry(row, field):
    if not isinstance(row, dict) or not public_url(row.get("url")):
        return False
    if not all(isinstance(row.get(k), str) and row[k].strip() for k in ("term", "definition")):
        return False
    url = urlsplit(row["url"])
    if field == "companies":
        return not url.hostname.endswith("wikipedia.org")
    title = unquote(url.path.removeprefix("/wiki/"))
    return (url.netloc in ("zh.wikipedia.org", "en.wikipedia.org") and url.path.startswith("/wiki/")
            and bool(title.strip("/ ")) and ":" not in title and not title.startswith("/")
            and title not in ("Main_Page", "首页", "首頁"))


def accepted_identity(event, sources=None):
    if not isinstance(event, dict) or not all(isinstance(event.get(k), str) and event[k].strip()
                                             for k in ("subject", "action", "date", "sourceUrl")):
        return None
    url = event["sourceUrl"]
    if not public_url(url) or (sources is not None and url not in sources):
        return None
    parts = urlsplit(url)
    if (parts.hostname in ("trends.google.com", "top.baidu.com") or parts.hostname.endswith("wikipedia.org")
            or parts.path.rstrip("/").lower() in ("", "/new/disclosure/stock", "/announcements", "/news")):
        return None
    try:
        if date.fromisoformat(event["date"]).isoformat() != event["date"]:
            return None
    except ValueError:
        return None
    return {key: event[key].strip() for key in ("subject", "action", "date", "sourceUrl")}


def aliases(row):
    names = row.get("aliases")
    cleaned = [x.strip() for x in names if isinstance(x, str) and x.strip()] if isinstance(names, list) else []
    return [row["term"], *cleaned]


@lru_cache(maxsize=4096)
def pattern(term):
    left = r"(?<![a-zA-Z0-9_])" if term[0].isascii() and term[0].isalnum() else ""
    right = r"(?![a-zA-Z0-9_])" if term[-1].isascii() and term[-1].isalnum() else ""
    return re.compile(left + re.escape(term) + right)


def occurs(row, text):
    return any(pattern(name).search(text) for name in aliases(row) if not name.isdecimal())


def visible(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for part in value:
            yield from visible(part)
    elif isinstance(value, dict):
        for key, part in value.items():
            if key in ("title", "summary", "text", "event", "background", "update", "why", "impact",
                       "status", "watch", "paragraphs", "details", "sections", "trendContext", "exhibits",
                       "timeline", "blocks", "heading", "rows", "columns", "headers", "label", "evidence", "impactScope"):
                yield from visible(part)


def apply_context(records, catalog, report_terms):
    # Only reviewed catalog entries are reusable globally. An article's own definitions stay local.
    notes = catalog.get("notes", {})
    totals = Counter()
    review = []
    for record in records:
        body, item = record["body"], record["item"]
        text = "\n".join([item["title"], item["summary"], item.get("displayTitle", ""), item.get("shortTitle", ""),
                          *visible(body), *visible(record.get("reading"))])
        for field in FIELDS:
            rows, taken = [], set()
            local = body.get(field)
            inherited = report_terms.get(item["legacyLocator"]["issueId"], []) if field == "glossary" else []
            for row in [*(local if isinstance(local, list) else []), *inherited, *catalog[field]]:
                if not valid_entry(row, field) or not occurs(row, text):
                    continue
                names = aliases(row)
                if taken.intersection(names):
                    # A reviewed shorthand may be absent from the original filing metadata.
                    for previous in rows:
                        if previous["term"] == row["term"] and previous["url"] == row["url"]:
                            previous["aliases"].extend(name for name in names[1:] if name not in taken)
                            taken.update(names)
                    continue
                rows.append({**row, "aliases": names[1:]})
                taken.update(names)
            for entry in rows:
                if field == "glossary":
                    for dest, collection in (("example", notes.get("examples", {})),
                                             ("relevance", notes.get("context", {}).get(item["contentId"], {}))):
                        if value := collection.get(entry["term"]):
                            entry[dest] = value
                        else:
                            entry.pop(dest, None)
            if rows or field in body:
                body[field] = rows
            if rows:
                totals[item["kind"], field] += 1
        if not body.get("companies") and (not body.get("glossary") or item["kind"] == "company"):
            review.append(item["contentId"])
    for start in range(0, len(review), 12):
        print(f"Reading context review ({len(review)}):", *review[start:start + 12])
    print("Reading context", POLICY["version"], sorted(totals.items()))


@lru_cache(maxsize=1)
def topic_catalog():
    """A bounded list of existing newsroom IDs for the hourly section prompts."""
    root = Path(__file__).resolve().parents[1] / "content"
    catalog = {}
    for path in sorted((root / "editions").glob("*.json"), reverse=True):
        for story in json.loads(path.read_bytes())["stories"]:
            topic = story.get("topic")
            if isinstance(topic, dict) and topic.get("id") and topic.get("label"):
                catalog.setdefault(topic["id"], topic["label"])
        if len(catalog) >= 120:
            break
    return catalog


def capture_topic(section, row, sources):
    topic, url = row.get("topicId"), row.get("topicSourceUrl")
    if not isinstance(topic, str) or topic not in topic_catalog() or url not in sources or not public_url(url):
        return
    parsed = urlsplit(url)
    if not parsed.path.strip("/") or parsed.hostname in ("top.baidu.com", "trends.google.com", "www.baidu.com"):
        return
    if section.get("kind") == "trend":
        context = section.get("trendContext") or {}
        if context.get("association") != "explicit" or url not in [s["url"] for s in context.get("sources", [])]:
            return
    section.update(topicId=topic, topicSourceUrl=url)
