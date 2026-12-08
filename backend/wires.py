"""Collect timestamped headlines from publisher feeds. Keep previous items on errors."""
import json
import sys
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlsplit
from xml.etree import ElementTree

FEEDS = {
    "BBC World": "https://feeds.bbci.co.uk/news/world/rss.xml",
    "NASA": "https://www.nasa.gov/feed/",
    "Federal Reserve": "https://www.federalreserve.gov/feeds/press_all.xml",
}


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
                items[link] = dict(source=name, title=title, url=link, publishedAt=date.isoformat())
                found += 1
            if found:
                checked.append(name)
        except (OSError, ValueError, ElementTree.ParseError) as error:
            print(f"{name}: {error}", file=sys.stderr)
    if not checked:
        raise RuntimeError("No usable feed returned")
    return dict(checkedAt=datetime.now(timezone.utc).isoformat(), sources=checked,
                items=sorted(items.values(), key=lambda item: item["publishedAt"], reverse=True)[:90])


if __name__ == "__main__":
    target = Path(sys.argv[1])
    previous = json.loads(target.read_text()) if target.is_file() else {}
    target.write_text(json.dumps(collect(previous), ensure_ascii=False, indent=2) + "\n")
