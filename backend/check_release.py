"""Verify the public archive and latest edition's first-party media before shipping the reader."""
import json
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen
from edition_validation import validate

ORIGIN = "https://global-news-vercel.vercel.app"
READER = "https://zwphhxx.github.io"


def fetch(name):
    with urlopen(Request(urljoin(ORIGIN, name), headers={"Origin": READER}), timeout=30) as response:
        if response.headers.get("Access-Control-Allow-Origin") not in ("*", READER):
            raise ValueError(f"Reader cannot fetch {name} across origins")
        return json.load(response)


def assets(node):
    if isinstance(node, list):
        for item in node:
            yield from assets(item)
    elif isinstance(node, dict):
        for field, value in node.items():
            if field == "url" and isinstance(value, str) and value.startswith("/media/"):
                yield value
            elif isinstance(value, (list, dict)):
                yield from assets(value)


def verify_media(rows, probe):
    checked = set()
    for row in rows:
        for path in assets(row):
            if path in checked:
                continue
            try:
                present = probe(path)
            except OSError as exc:
                raise ValueError(f"Cannot read image for {row.get('storyId') or row.get('id')}: {path}") from exc
            if not present:
                raise ValueError(f"Missing image for {row.get('storyId') or row.get('id')}: {path}")
            checked.add(path)
    return len(checked)


def image_exists(path):
    url = urljoin(ORIGIN, path)
    if urlsplit(url).netloc != urlsplit(ORIGIN).netloc:
        return False
    with urlopen(Request(url, method="HEAD"), timeout=30) as response:
        return response.status == 200 and response.headers.get_content_type().startswith("image/")


if __name__ == "__main__":
    archive = fetch("/news-data.json")
    if archive.get("schema") != "NEWS_MIRROR_V8" or not archive["editions"]:
        raise ValueError("Invalid archive")
    latest = max(archive["editions"], key=lambda row: row["windowEnd"])
    validate(latest)
    rows = list(latest["stories"])
    for filename, field in (("news-photo-additions.json", "photos"), ("news-editorial-additions.json", "stories")):
        rows.extend(row for row in fetch(filename)[field] if row["editionId"] == latest["id"])
    print(latest["id"], len(latest["stories"]), "stories,", verify_media(rows, image_exists), "local images")
