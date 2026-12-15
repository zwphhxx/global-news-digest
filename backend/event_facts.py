"""Rebuild a fact index from immutable editions; no queued story is evidence."""
from datetime import timedelta
import json
from urllib.parse import urlsplit
from .edition_validation import fingerprint, timestamp, public_url


def sources(story):
    urls = [story.get("url"), *(x.get("url") for x in story.get("sources", []))]
    return sorted({url for url in urls if public_url(url)})


def index_editions(editions, now):
    result = []
    for edition in sorted(editions, key=lambda e: e["windowEnd"], reverse=True):
        if not now - timedelta(hours=72) <= timestamp(edition["windowEnd"]) <= now:
            continue
        for story in edition["stories"]:
            urls = sources(story)
            record = dict(issue=edition["id"], story=story["id"], grade=story["level"],
                          title=story["title"], reported=story.get("reportedAt", ""),
                          windowEnd=edition["windowEnd"], sources=urls,
                          identity=story.get("eventIdentity"), event=story.get("event"),
                          updated=story.get("update"), topic=story.get("topic"),
                          facts={k: story[k] for k in ("summary", "evidence", "sections", "paragraphs",
                                                       "impact", "impactScope", "status", "watch")
                                 if story.get(k)})
            record["sha256"] = fingerprint(record)
            result.append(record)
    return result


def independent_record(record):
    hosts = {urlsplit(url).hostname.removeprefix("www.") for url in record["sources"]}
    # Distinct hostnames are only a prerequisite. The reviewer must assess independence.
    return (record["grade"] in ("S", "A") and record["identity"] and len(hosts) >= 2
            and record["facts"].get("summary") and record["facts"].get("evidence"))


def overview(index):
    return [{k: r[k] for k in ("story", "title", "identity", "event", "reported", "grade")}
            for r in index if independent_record(r)][:100]


def online_facts(index, now, *, read=None):
    """Only identical facts read from the public archive qualify for exemption."""
    if read is None:
        from .desk_reconcile import public_bytes
        read = public_bytes
    try:
        public = index_editions(json.loads(read("news-data.json"))["editions"], now)
        signatures = {r["sha256"] for r in public}
        return [r for r in index if r["sha256"] in signatures]
    except (OSError, TypeError, ValueError, KeyError):
        return []


def main():
    from pathlib import Path
    import argparse
    from datetime import datetime, timezone
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    entries = [json.loads(f.read_bytes()) for f in Path("content/editions").glob("issue-*.json")]
    result = index_editions(entries, datetime.now(timezone.utc))
    args.out.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    print("GND_FACT_INDEX", len(result), sum(bool(independent_record(r)) for r in result))


if __name__ == "__main__":
    main()
