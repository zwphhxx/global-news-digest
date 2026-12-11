"""Shared structural checks for incoming NEWS_V2 and the frozen archive."""
import json
import re
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
LEVELS = ("S", "A", "B", "C")
STORY = re.compile(r"[a-z0-9][a-z0-9-]{0,159}")
ISSUE = re.compile(r"issue-\d{8}t\d{4}z")


def timestamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Timestamp requires a timezone")
    return dt.astimezone(timezone.utc)


def fingerprint(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256(encoded).hexdigest()


def public_url(value):
    if not isinstance(value, str) or any(char.isspace() for char in value):
        return False
    try:
        link = urlsplit(value)
        return (
            link.scheme == "https" and bool(link.hostname)
            and not (link.username or link.password)
        )
    except ValueError:
        return False


def validate_features(edition):
    for story in edition["stories"]:
        if story["level"] not in ("S", "A"):
            continue
        if not story.get("evidence") or not story.get("sources"):
            raise ValueError(f'{story["id"]}: S/A requires evidence and valid supporting sources')
        seen = {story["summary"].strip()}
        headings = set()
        for section in story.get("sections", []):
            heading = section.get("title", "").strip()
            paragraphs = {
                part.strip() for part in section.get("paragraphs", [])
                if isinstance(part, str) and part.strip()
            }
            if heading and paragraphs - seen:
                headings.add(heading)
                seen.update(paragraphs)
        if len(headings) < 2 or len(seen) < 4:
            raise ValueError(f'{story["id"]}: feature requires two sections and three distinct paragraphs')


def validate(edition, previous=(), *, now=None):
    """Validate an incoming issue. This entry point never accepts legacy profiles."""
    now = now or datetime.now(timezone.utc)
    try:
        start, end, published = (timestamp(edition[field]) for field in ("windowStart", "windowEnd", "publishedAt"))
        if start >= end or published < end:
            raise ValueError("Invalid window or publication time")
        if end > now:
            raise ValueError("Editorial cutoff is in the future")
        if edition["schema"] != "NEWS_V2" or edition["id"] != end.strftime("issue-%Y%m%dt%H%Mz"):
            raise ValueError("Schema or edition ID does not match window")
        stories = edition["stories"]
        ids = [story["id"] for story in stories]
        counts = Counter(story["level"] for story in stories)
        if not ids or len(ids) != len(set(ids)) or edition["story_ids"] != ids:
            raise ValueError("Empty edition, duplicate or mismatched story IDs")
        if (
            type(edition["total"]) is not int or edition["total"] != len(ids)
            or set(counts) - set(LEVELS) or edition["counts"] != {key: counts[key] for key in LEVELS}
            or any(type(value) is not int for value in edition["counts"].values())
        ):
            raise ValueError("Story count or grade mismatch")
        marker = edition.get("end")
        if marker != {"schema": "END_NEWS_V2", "total": len(ids)} or type(marker["total"]) is not int:
            raise ValueError("Missing or mismatched END_NEWS_V2")
        for story in stories:
            for field in ("id", "title", "source", "summary", "channel", "region"):
                if not isinstance(story[field], str) or not story[field].strip():
                    raise ValueError(f"Missing story field: {field}")
            if not STORY.fullmatch(story["id"]):
                raise ValueError("Invalid story ID")
            if not public_url(story["url"]):
                raise ValueError("Original source requires a public HTTPS link")
            if any(not public_url(row.get("url")) for row in story.get("sources", [])):
                raise ValueError(f'{story["id"]}: invalid supporting source')
        if any(story.get("crossWindow") is not None and type(story["crossWindow"]) is not bool for story in stories):
            raise ValueError("Invalid cross-window flag")
        if "crossWindowCount" in edition and (
            type(edition["crossWindowCount"]) is not int
            or edition["crossWindowCount"] != sum(story.get("crossWindow") is True for story in stories)
        ):
            raise ValueError("Cross-window count does not match marked stories")
        validate_features(edition)
        for existing in previous:
            if existing["id"] == edition["id"]:
                if existing != edition:
                    raise ValueError("Conflicting content for frozen edition")
                continue
            if timestamp(existing["windowStart"]) < end and timestamp(existing["windowEnd"]) > start:
                raise ValueError(f'Edition overlaps {existing["id"]}')
            if set(ids).intersection(story["id"] for story in existing["stories"]):
                raise ValueError("Story ID has already been published")
    except (TypeError, KeyError, AttributeError) as error:
        raise ValueError(f"Malformed frozen edition: {error}") from error


@lru_cache(maxsize=1)
def historical_profiles():
    return json.loads((ROOT / "backend/frozen_editions.json").read_text(encoding="utf-8"))


def read_baseline(content):
    archive = json.loads((content / "baseline/news-data.json").read_text(encoding="utf-8"))
    if fingerprint(archive) != historical_profiles()["baselineSha256"]:
        raise ValueError("Baseline archive differs from the trusted frozen snapshot")
    return archive


def validate_archived(edition, previous=()):
    """Only the deployment snapshot can use an exact, reviewed historical exception."""
    record = historical_profiles()["editionExceptions"].get(edition.get("id"))
    if record:
        if record["sha256"] != fingerprint(edition):
            raise ValueError(f'Changed frozen historical edition: {edition["id"]}')
    else:
        validate(edition, previous)


def read_news_archive(content):
    archive = read_baseline(content)
    issues = {edition["id"]: edition for edition in archive["editions"]}
    individual = []
    for path in sorted((content / "editions").glob("*.json")):
        edition = json.loads(path.read_text(encoding="utf-8"))
        if path.stem != edition["id"] or edition["id"] in issues:
            raise ValueError(f"Duplicate or misnamed edition: {path.name}")
        issues[path.stem] = edition
        individual.append(edition)
    # Load every trusted issue before testing overlaps, including later-named frozen exceptions.
    for edition in individual:
        validate_archived(edition, issues.values())
    archive["editions"] = sorted(issues.values(), key=lambda edition: timestamp(edition["windowEnd"]), reverse=True)
    return archive
