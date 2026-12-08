"""Collect timestamped headlines from publisher feeds. Keep previous items on errors."""
import json
from http.client import HTTPException
import sys
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from xml.etree import ElementTree

FEEDS = {
    "BBC World": "https://feeds.bbci.co.uk/news/world/rss.xml",
    "NASA": "https://www.nasa.gov/feed/",
    "Federal Reserve": "https://www.federalreserve.gov/feeds/press_all.xml",
}


ARCHIVE_URL = "https://global-news-vercel.vercel.app/news-data.json"


def article_key(raw_url):
    """Keep article-identifying parameters. Exclude bare publication homepages."""
    parts = urlsplit(raw_url or "")
    if parts.scheme != "https" or not parts.hostname or parts.path in ("", "/"):
        return None
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_")]
    return urlunsplit(("https", parts.netloc.lower(), parts.path, urlencode(query), ""))


def link_reports(items, editions):
    # Only associate a wire when one distinct story cites that permalink.
    reports = {}
    for edition in editions:
        for story in edition.get("stories", []):
            if not story.get("id") or not edition.get("id"):
                continue
            for source in [story, *(story.get("sources") or [])]:
                key = article_key(source.get("url")) if isinstance(source, dict) else None
                if key:
                    reports.setdefault(key, {}).setdefault(story["id"], (edition["id"], story.get("photo")))
    for row in items:
        matches = reports.get(article_key(row["url"]), {})
        row.pop("report", None)
        row.pop("photo", None)
        if len(matches) == 1:
            story, (issue, photo) = next(iter(matches.items()))
            row["report"] = {"issue": issue, "story": story}
            if isinstance(photo, dict) and photo.get("kind") in ("event-photo", "reference-photo") and all(
                photo.get(field) for field in ("url", "credit", "license")
            ):
                row["photo"] = photo


def collect(previous):
    items = {row["url"]: row for row in previous.get("items", [])}
    checked = []
    for name, url in FEEDS.items():
        try:
            with urlopen(Request(url, headers={"User-Agent": "GlobalNewsDigest/1.0"}), timeout=20) as response:
                root = ElementTree.fromstring(response.read(3_000_000))
            found = 0
            for entry in root.findall(".//item")[:24]:
                link = (entry.findtext("link") or "").strip()
                title = (entry.findtext("title") or "").strip()
                if not title or urlsplit(link).scheme != "https":
                    continue
                try:
                    date = parsedate_to_datetime(entry.findtext("pubDate") or "").astimezone(timezone.utc)
                except (TypeError, ValueError):
                    continue
                items[link] = dict(items.get(link, {}), source=name, title=title, url=link, publishedAt=date.isoformat())
                found += 1
            if found:
                checked.append(name)
        except (OSError, HTTPException, ValueError, ElementTree.ParseError) as error:
            print(f"{name}: {error}", file=sys.stderr)
    if not checked:
        raise RuntimeError("No usable feed returned")
    recent = sorted(items.values(), key=lambda item: item["publishedAt"], reverse=True)[:90]
    try:
        with urlopen(ARCHIVE_URL, timeout=10) as response:
            archive = json.load(response)
        if archive.get("schema") == "NEWS_MIRROR_V8" and archive.get("editions"):
            link_reports(recent, archive["editions"])
    except (OSError, HTTPException, ValueError) as error:
        print(f"Editorial links retained: {error}", file=sys.stderr)
    return dict(checkedAt=datetime.now(timezone.utc).isoformat(), sources=checked,
                unavailable=sorted(set(FEEDS) - set(checked)), items=recent)


if __name__ == "__main__":
    target = Path(sys.argv[1])
    previous = json.loads(target.read_text()) if target.is_file() else {}
    body = collect(previous)
    pending = target.with_suffix(".tmp")
    pending.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n")
    pending.replace(target)
