"""Collect first-party company disclosures for evidence-only cloud replay."""
import argparse
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit
from urllib.request import Request, build_opener
from xml.etree import ElementTree

from desk_model import NoRedirect

FEEDS = (
    ("Sojitz", "https://www.sojitz.com/en/news/atom_news.xml",
     ("/en/news/article/", "/news/news_file/file/")),
    ("First Hawaiian", "https://ir.fhb.com/rss/news-releases.xml",
     ("/news-releases/news-release-details/",)),
)
USER_AGENT = "GlobalNewsDigest evidence collection (https://github.com/zwphhxx/global-news-digest)"
MAX_DOCUMENT = 5_000_000
MAX_FEED = 500_000


class DocumentText(HTMLParser):
    """Extract visible text without loading linked resources."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self.skip += 1
        if tag in ("tr", "p", "li", "h1", "h2", "h3", "div", "section"):
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if self.skip and tag in ("script", "style", "noscript", "svg"):
            self.skip -= 1
        if tag in ("td", "th", "span"):
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def normalized(text):
    return re.sub(r"\s+", " ", text).strip()


def fetch(url, limit):
    """Read a bounded HTTPS response from the configured original host."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.username or parts.password or parts.port not in (None, 443):
        raise ValueError("Invalid original URL")
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with build_opener(NoRedirect()).open(request, timeout=18) as response:
        raw = response.read(limit + 1)
        mime = response.headers.get_content_type()
        charset = response.headers.get_content_charset() or "utf-8"
    if not raw or len(raw) > limit:
        raise ValueError("Invalid response size")
    return raw, mime, charset


def read_original(url):
    raw, mime, charset = fetch(url, MAX_DOCUMENT)
    if raw.startswith(b"%PDF-"):
        body = subprocess.run(
            ["pdftotext", "-layout", "-", "-"], input=raw, capture_output=True, check=True, timeout=20,
        ).stdout.decode()
    elif mime in ("text/html", "application/xhtml+xml"):
        parser = DocumentText()
        parser.feed(raw.decode(charset, "replace"))
        body = "".join(parser.parts)
    else:
        raise ValueError("Unsupported original format")
    return normalized(body), sha256(raw).hexdigest()


def candidates(feed, start, end):
    issuer, feed_url, paths = feed
    host = urlsplit(feed_url).hostname
    raw, _, _ = fetch(feed_url, MAX_FEED)
    if re.search(br"<!DOCTYPE|<!ENTITY", raw, re.I):
        raise ValueError("Feed contains a document type or entity definition")
    root = ElementTree.fromstring(raw)
    if root.tag != "rss" or root.find("channel") is None:
        raise ValueError("Expected an RSS channel")
    seen = set()
    for item in root.findall("./channel/item"):
        url = item.findtext("link", "").strip()
        title = normalized(item.findtext("title", ""))
        stamp = item.findtext("pubDate", "")
        try:
            parts = urlsplit(url)
            published = parsedate_to_datetime(stamp)
        except (TypeError, ValueError, OverflowError):
            continue
        if (parts.scheme != "https" or parts.hostname != host or parts.username or parts.password
                or parts.port not in (None, 443) or not parts.path.startswith(paths)
                or not published.tzinfo or not start <= published < end or not title or url in seen):
            continue
        seen.add(url)
        yield {"issuer": issuer, "title": title, "url": url, "feed": feed_url,
               "publishedAt": published.isoformat(), "feedDateLine": stamp}
        if len(seen) == 8:
            break


def capture(item):
    body, source_hash = read_original(item["url"])
    if len(body) < 250:
        raise ValueError("No original text")
    anchor = body.casefold().find(item["title"].casefold())
    if anchor < 0 and not urlsplit(item["url"]).path.lower().endswith(".pdf"):
        raise ValueError("Feed title missing from original")
    # Some sites repeat the title in site navigation and again just before the release.
    # A title followed by a second identical title 500+ chars away usually marks the body.
    if anchor >= 0:
        body_anchor = body.casefold().find(item["title"].casefold(), anchor + len(item["title"]))
        if anchor + 500 <= body_anchor <= anchor + 10000:
            anchor = body_anchor
    start = max(0, anchor - 130)
    return {**item, "sourceSha256": source_hash,
            "retrievedAt": datetime.now(timezone.utc).isoformat(), "excerpt": body[start:start + 6500]}


def collect(start, end):
    snapshots, status = [], []
    for feed in FEEDS:
        issuer, url, _ = feed
        row = {"issuer": issuer, "feed": url, "candidates": 0, "captured": 0, "failed": 0}
        try:
            items = list(candidates(feed, start, end))
            row["candidates"] = len(items)
        except (OSError, ValueError, ElementTree.ParseError) as exc:
            row.update(error=type(exc).__name__, httpStatus=getattr(exc, "code", None))
            items = []
        for item in items:
            try:
                snapshots.append(capture(item))
                row["captured"] += 1
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                row["failed"] += 1
                print("DOCUMENT_MISSING", item["url"], type(exc).__name__, getattr(exc, "code", ""), flush=True)
        status.append(row)
        print("FEED " + json.dumps(row, ensure_ascii=False), flush=True)
    return {"windowStart": start.isoformat(), "windowEnd": end.isoformat(),
            "sources": status, "evidence": snapshots}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hours", type=int, choices=range(1, 73), default=1)
    args = parser.parse_args()
    end = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    output = collect(end - timedelta(hours=args.hours), end)
    raw = (json.dumps(output, ensure_ascii=False, indent=2) + "\n").encode()
    with Path("company-disclosures.json").open("xb") as file:
        file.write(raw)
    print("INTAKE", len(output["evidence"]), sha256(raw).hexdigest(), flush=True)
    if all("error" in row for row in output["sources"]):
        raise SystemExit("None of the first-party feeds was readable")


if __name__ == "__main__":
    main()
