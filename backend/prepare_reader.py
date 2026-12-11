"""Build GitHub Pages from the preserved archive and individual edition files."""
import json
from datetime import timedelta
from hashlib import sha256
from shutil import copytree, ignore_patterns

from build import ROOT, timestamp, validate
from check_release import verify_media
from company_reports import ARCHIVE_SCHEMA as COMPANY_SCHEMA, read_reports as read_company_reports
from photo_reuse import prioritize_covers
from voices_report import prepare_reports


def validate_feature_articles(edition):
    # Earlier frozen editions predate the sectioned feature format.
    if timestamp(edition["windowEnd"]) < timestamp("2026-12-08T08:59:59Z"):
        return
    for story in edition["stories"]:
        if story["level"] not in ("S", "A"):
            continue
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


def recent_news(archive, overlays):
    feed_fields = {
        "id", "title", "source", "url", "reported", "summary", "update", "why", "photo",
        "channel", "category", "region", "level", "topic", "homepagePriority",
    }
    editions = archive["editions"]
    times = {e["id"]: timestamp(e.get("publishedAt") or e["windowEnd"]) for e in editions}
    cutoff = max(times.values()) - timedelta(days=2)
    recent = [
        {
            "id": e["id"],
            "publishedAt": e.get("publishedAt"),
            "windowEnd": e["windowEnd"],
            "stories": [{k: story[k] for k in story if k in feed_fields} for story in e["stories"]],
        }
        for e in editions if times[e["id"]] >= cutoff
    ]
    issue_ids = {e["id"] for e in recent}
    topics = {}
    for edition in editions:
        for story in edition["stories"]:
            topic = story.get("topic")
            topic_id = topic.get("id") if isinstance(topic, dict) else topic
            if topic_id and story.get("id"):
                topics.setdefault(topic_id, set()).add(story["id"])
    return {
        **archive,
        "editions": recent,
        "topicCounts": {topic: len(stories) for topic, stories in topics.items()},
        "photoAdditions": {**overlays["photo"], "photos": [
            row for row in overlays["photo"]["photos"] if row["editionId"] in issue_ids
        ]},
        "editorialAdditions": {**overlays["editorial"], "stories": [
            {k: row[k] for k in ("editionId", "storyId", "why") if k in row}
            for row in overlays["editorial"]["stories"] if row["editionId"] in issue_ids and row.get("why")
        ]},
    }


def prepare(content, output):
    baseline = content / "baseline"
    copytree(ROOT / "frontend", output, dirs_exist_ok=True, ignore=ignore_patterns("voices-data.json"))
    copytree(content / "media", output / "media", dirs_exist_ok=True)
    archive = json.loads((baseline / "news-data.json").read_text())
    issues = {edition["id"]: edition for edition in archive["editions"]}
    for path in sorted((content / "editions").glob("*.json")):
        edition = json.loads(path.read_text())
        validate(edition)
        validate_feature_articles(edition)
        if path.stem != edition["id"] or edition["id"] in issues:
            raise ValueError(f"Duplicate or misnamed edition: {path.name}")
        issues[path.stem] = edition
    archive["editions"] = sorted(issues.values(), key=lambda e: timestamp(e["windowEnd"]), reverse=True)
    rows = [s for edition in issues.values() for s in edition["stories"]]
    overlays = {}
    for name, field in (("photo", "photos"), ("editorial", "stories")):
        filename = f"news-{name}-additions.json"
        overlay = json.loads((baseline / filename).read_text())
        by_story = {(r["editionId"], r["storyId"]): r for r in overlay[field]}
        for path in sorted((content / "additions" / name).glob("*/*.json")):
            row = json.loads(path.read_text())
            issue, story = row["editionId"], row["storyId"]
            if (issue, story) != (path.parent.name, path.stem) or not any(
                s["id"] == story for s in issues[issue]["stories"]
            ):
                raise ValueError(f"Unknown or misnamed addition: {path}")
            by_story[issue, story] = row
        overlay[field] = list(by_story.values())
        overlays[name] = overlay
        rows.extend(overlay[field])
        (output / filename).write_text(json.dumps(overlay, ensure_ascii=False))
    def present(url):
        path = (output / url.lstrip("/")).resolve()
        return path.is_relative_to((output / "media").resolve()) and path.is_file() and path.stat().st_size > 0
    verify_media(rows, present)
    voices_path = output / "voices-reports.json"
    prepare_reports(content / "voices", voices_path)
    voices = json.loads(voices_path.read_text(encoding="utf-8"))
    verify_media(voices["reports"], present)
    companies = read_company_reports(content / "companies")
    verify_media(companies, present)
    archive["suppressedCovers"] = prioritize_covers(
        archive["editions"], overlays["photo"]["photos"], [*voices["reports"], *companies], timestamp
    )
    (output / "company-reports.json").write_text(json.dumps(
        {"schema": COMPANY_SCHEMA, "reports": companies}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    voices_path.write_text(json.dumps(voices, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (output / "news-data.json").write_text(json.dumps(archive, ensure_ascii=False, separators=(",", ":")))
    recent = recent_news(archive, overlays)
    recent_path = output / "news-recent.json"
    recent_path.write_text(json.dumps(recent, ensure_ascii=False, separators=(",", ":")))
    page = output / "index.html"
    html = page.read_text()
    for filename in ("styles.css", "app.js", "assets.js", "voices.css", "voices.js", "favicon.ico", recent_path.name):
        version = sha256((output / filename).read_bytes()).hexdigest()[:12]
        html = html.replace(f'"./{filename}"', f'"./{filename}?v={version}"')
    page.write_text(html)


if __name__ == "__main__":
    prepare(ROOT / "content", ROOT / "reader-dist")
