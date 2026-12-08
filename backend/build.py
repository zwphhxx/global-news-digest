"""Build the static site from a directory of frozen NEWS_V2 editions."""
import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from shutil import copyfile, copytree
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
LEVELS = ("S", "A", "B", "C")


def timestamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Timestamp requires a timezone")
    return dt.astimezone(timezone.utc)


def validate(edition):
    end = timestamp(edition["windowEnd"])
    if timestamp(edition["windowStart"]) >= end or timestamp(edition["publishedAt"]) < end:
        raise ValueError("Invalid window or publication time")
    if edition["schema"] != "NEWS_V2" or edition["id"] != end.strftime("issue-%Y%m%dt%H%Mz"):
        raise ValueError("Schema or edition ID does not match window")
    stories = edition["stories"]
    ids = [story["id"] for story in stories]
    counts = Counter(story["level"] for story in stories)
    if not ids or len(ids) != len(set(ids)) or edition["story_ids"] != ids:
        raise ValueError("Empty edition, duplicate or mismatched story IDs")
    if edition["total"] != len(ids) or set(counts) - set(LEVELS) or edition["counts"] != {k: counts[k] for k in LEVELS}:
        raise ValueError("Story count or grade mismatch")
    for story in stories:
        for field in ("id", "title", "source", "summary", "channel", "region"):
            if not isinstance(story[field], str) or not story[field].strip():
                raise ValueError(f"Missing story field: {field}")
        link = urlsplit(story["url"])
        if link.scheme != "https" or not link.hostname or link.username or link.password:
            raise ValueError("Original source requires a public HTTPS link")


def build(source, output, demo=False):
    editions = {}
    for path in sorted(source.glob("*.json")):
        try:
            edition = json.loads(path.read_text(encoding="utf-8"))
            validate(edition)
            previous = editions.setdefault(edition["id"], edition)
            if previous != edition:
                raise ValueError("Conflicting content for frozen edition")
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise ValueError(f"{path.name}: {exc}") from exc
    if not editions:
        raise ValueError("No editions to publish")
    ordered = sorted(editions.values(), key=lambda e: timestamp(e["windowEnd"]), reverse=True)
    archive = {"schema": "NEWS_MIRROR_V8", "editions": ordered}
    if demo:
        archive["demo"] = True
    output.mkdir(parents=True, exist_ok=True)
    for asset in ("index.html", "styles.css", "app.js", "assets.js", "corrections.json", "favicon.ico"):
        copyfile(ROOT / "frontend" / asset, output / asset)
    copytree(ROOT / "frontend" / "art", output / "art", dirs_exist_ok=True)
    for filename, body in (
        ("news-photo-additions.json", {"schema": "NEWS_PHOTO_ADDITIONS_V1", "photos": []}),
        ("news-editorial-additions.json", {"schema": "NEWS_EDITORIAL_ADDITIONS_V1", "stories": []}),
        ("news-data.json", archive),
    ):
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output, delete=False) as tmp:
            json.dump(body, tmp, ensure_ascii=False, separators=(",", ":"))
        Path(tmp.name).replace(output / filename)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--editions", type=Path, help="Directory containing all frozen editions")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    build(args.editions or ROOT / "examples/editions", args.out, demo=args.editions is None)
