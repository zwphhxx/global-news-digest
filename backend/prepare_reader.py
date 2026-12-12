"""Build GitHub Pages from the preserved archive and individual edition files."""
import argparse
import json
import os
import re
from pathlib import Path
from datetime import timedelta
from hashlib import sha256
from reader_media import add_thumbnails, capacity, covers
from shutil import copytree, ignore_patterns

from historical_media import materialize
from media_intake import hydrate
from image_origin import configure, export_pages
from archive_days import FIELDS, write_calendar
from continuity import compile_series
from reading_visuals import add_locator
from article_pages import write_article_pages
from reading_paths import attach_paths
from reading_supply import build_supply
from edition_validation import ROOT, read_news_archive, timestamp
from check_release import verify_media
from content_indexes import groups_for, write_indexes
from content_items import correct_report, correction_rows, legacy_key, project, read_json, write_json
from company_reports import ARCHIVE_SCHEMA as COMPANY_SCHEMA, read_reports as read_company_reports
from photo_reuse import prioritize_covers
from voices_report import prepare_reports


def recent_news(archive, overlays):
    editions = archive["editions"]
    times = {e["id"]: timestamp(e.get("publishedAt") or e["windowEnd"]) for e in editions}
    cutoff = max(times.values()) - timedelta(days=2)
    recent = [
        {
            "id": e["id"],
            "publishedAt": e.get("publishedAt"),
            "windowEnd": e["windowEnd"],
            "stories": [{k: story[k] for k in story if k in FIELDS} for story in e["stories"]],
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
    visible = {story["topic"].get("id") if isinstance(story.get("topic"), dict) else story.get("topic")
               for edition in recent for story in edition["stories"]}
    return {
        **archive,
        "suppressedCovers": {key: value for key, value in archive.get("suppressedCovers", {}).items() if key in issue_ids},
        "editions": recent,
        "topicCounts": {topic: len(stories) for topic, stories in topics.items() if topic in visible},
        "photoAdditions": {**overlays["photo"], "photos": [
            row for row in overlays["photo"]["photos"] if row["editionId"] in issue_ids
        ]},
        "editorialAdditions": {**overlays["editorial"], "stories": [
            {k: row[k] for k in ("editionId", "storyId", "why") if k in row}
            for row in overlays["editorial"]["stories"] if row["editionId"] in issue_ids and row.get("why")
        ]},
    }


def company_brief(section, registry):
    """Optional display metadata. Never guess a ticker from numeric search aliases."""
    terms = section.get("searchTerms", [])
    issuer = section.get("issuer")
    ticker = section.get("ticker")
    if not issuer:
        matches = [(name, code) for name, code in registry.get("symbols", {}).items()
                   if section["title"].startswith(name) and code in terms]
        if len(matches) == 1:
            issuer, ticker = matches[0]
    brief = {}
    if (isinstance(issuer, str) and issuer and section["title"].startswith(issuer)
            and isinstance(ticker, str) and ticker in terms and re.fullmatch(r"[A-Z0-9.-]{1,16}", ticker)):
        brief.update(issuer=issuer, ticker=ticker)
    primary = {row["url"] for row in section["sources"] if row.get("role") == "primary"}
    highlight = registry.get("highlights", {}).get(section["contentId"], {})
    text = " ".join(section["paragraphs"])
    if highlight.get("source") in primary and all(value in text for _, value in highlight["figures"]):
        brief["figures"] = highlight["figures"]
    else:
        figures = []
        for row in section.get("numbers") or []:
            if not isinstance(row, dict) or row.get("sourceUrl") not in primary:
                continue
            period, label, display = (row.get(key) for key in ("period", "label", "display"))
            if not all(isinstance(v, str) and v.strip() and len(v) <= 20 for v in (period, label, display)):
                continue
            # Keep the disclosed wording, including qualifications, currency and direction.
            if (period + label + display in text
                    and re.findall(r"\d+(?:\.\d+)?", display.replace(",", "")) == [str(row.get("value"))]):
                figures.append([period + label, display])
        if figures:
            brief["figures"] = figures[:3]
    return brief


def write_report_front(output, archive):
    """Keep the old archive URL for issue links, search, saved reports and publishers."""
    data = json.loads((output / (archive + ".json")).read_bytes())
    rows = [row for row in data["reports"] if row["sections"]]
    recent = rows[:12]
    images = {photo.get("url") for photo in covers(recent)}
    doc = {**data, "reports": recent,
           "totals": {"reports": len(rows), "stories": sum(len(r["sections"]) for r in rows)},
           "thumbnails": {url: thumb for url, thumb in data.get("thumbnails", {}).items() if url in images}}
    write_json(output / (archive + "-front.json"), doc)


def prepare(content, output, *, frontend=ROOT / "frontend", thumbnails=False, pages=None):
    thumbnails = thumbnails or pages is not None
    baseline = content / "baseline"
    archive = read_news_archive(content)
    issues = {edition["id"]: edition for edition in archive["editions"]}
    copytree(frontend, output, dirs_exist_ok=True, ignore=ignore_patterns("voices-data.json"))
    hydrate(content)
    if (content / "media").is_dir():
        copytree(content / "media", output / "media", dirs_exist_ok=True)
    materialize(content, output / "media")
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
    prepare_reports(content / "voices", voices_path, content / "additions/voice")
    voices = json.loads(voices_path.read_text(encoding="utf-8"))
    verify_media(voices["reports"], present)
    companies = read_company_reports(content / "companies", with_photos=True)
    company_corrections = correction_rows(frontend)
    for report in companies:
        correct_report("company", report, company_corrections)
    verify_media(companies, present)
    archive["suppressedCovers"] = prioritize_covers(
        archive["editions"], overlays["photo"]["photos"], [*voices["reports"], *companies], timestamp
    )
    records, pending = project(content, archive, overlays, voices, companies, frontend)
    # Retire duplicate entries from discovery, but serve corrected content at bookmarked URLs.
    aliases = read_json(content / "identity/reading-aliases.json", {})
    by_id = {r["item"]["contentId"]:r for r in records}
    retired = [r["item"] for r in records if r["item"]["contentId"] in aliases]
    records = [r for r in records if r["item"]["contentId"] not in aliases]
    if any(aliases[i["contentId"]] not in by_id or aliases[i["contentId"]] in aliases for i in retired):
        raise ValueError("Unresolved reading alias")
    # The old collection URLs use these derived files. Never edit the original reports.
    briefs = read_json(content / "identity/company-briefs.json", {})
    report_sections = {(r["id"], section.get("legacySection", i)): section for r in [*voices["reports"], *companies]
                       for i, section in enumerate(r["sections"], 1)}
    for record in records:
        item = record["item"]
        if item["kind"] == "news":
            continue
        locator = item["legacyLocator"]
        section = report_sections.get((locator["issueId"], locator["section"]))
        if section is None or section.get("contentId", item["contentId"]) != item["contentId"]:
            continue
        section["contentId"] = item["contentId"]
        if "shortTitle" in item:
            section["shortTitle"] = item["shortTitle"]
        if section.get("paragraphs") and item["summary"] != section["paragraphs"][0]:
            section["readingLead"] = item["summary"]
        if item["kind"] == "company" and (brief := company_brief(section, briefs)):
            section["brief"] = brief
            record["reading"]["companyBrief"] = brief
        for field in ("companies", "glossary"):
            section[field] = record["body"].get(field, [])
    hidden = {(i["legacyLocator"]["issueId"], i["legacyLocator"]["section"]) for i in retired}
    for report in companies:
        if any(issue == report["id"] for issue, _ in hidden):
            report["sections"] = [dict(section, legacySection=idx) for idx, section in enumerate(report["sections"], 1)
                                  if (report["id"], idx) not in hidden]
    companies = [r for r in companies if r["sections"]]
    (output / "company-reports.json").write_text(json.dumps(
        {"schema": COMPANY_SCHEMA, "reports": companies}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    voices_path.write_text(json.dumps(voices, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (output / "news-data.json").write_text(json.dumps(archive, ensure_ascii=False, separators=(",", ":")))
    attach_paths(records, read_json(content / "identity/reading-paths.json", {}))
    compile_series(records, read_json(content / "identity/event-series.json", {}))
    grouped = groups_for(records, {})
    comparisons = read_json(content / "identity/comparisons.json", {})
    for record in records:
        item = record["item"]
        add_locator(record)
        comparison = comparisons.get(item["contentId"])
        if comparison and any(s["url"] == comparison["source"] for s in item["sources"]):
            item["comparison"] = comparison
        related = [{"contentId": other["contentId"], "kind": other["kind"], "title": other.get("displayTitle", other["title"])}
                   for other in grouped.get(item.get("eventId"), []) if other["contentId"] != item["contentId"]]
        write_json(output / item["bodyRef"], {**record, "related": related})
    redirected = []
    for old in retired:
        canonical = by_id[aliases[old["contentId"]]]
        article = {**canonical, "item": {**canonical["item"], **{k:old[k] for k in ("contentId","bodyRef","legacyLocator")},
                                         "canonicalId":canonical["item"]["contentId"]}}
        write_json(output / old["bodyRef"], article)
        redirected.append(article)
    write_json(output / "legacy-index.json", {
        "schema": "LEGACY_CONTENT_INDEX_V1",
        "entries": {**{legacy_key(record["item"]): record["item"]["contentId"] for record in records},
                    **{legacy_key(i): aliases[i["contentId"]] for i in retired}},
    })
    promotions = read_json(content / "identity/homepage-legacy.json", {"entries": {}})
    write_indexes(output, records, promotions["entries"])
    if pending:
        print(f"{len(pending)} cross-column event matches need review:")
        for candidate in pending:
            print(json.dumps(candidate, ensure_ascii=False))
    write_calendar(output, archive, overlays)
    recent = recent_news(archive, overlays)
    recent_path = output / "news-recent.json"
    recent_path.write_text(json.dumps(recent, ensure_ascii=False, separators=(",", ":")))
    origin = ready = None
    backup = set()
    if thumbnails:
        add_thumbnails(output)
        origin = os.getenv("GND_IMAGE_ORIGIN")
        ready = configure(output, origin, lean=pages is not None, backup=backup)
    build_supply(content, output, records, origin=origin, ready=ready, backup=backup)
    for column in ("voices-reports", "company-reports"):
        write_report_front(output, column)
    page = output / "index.html"
    html = page.read_text()
    for filename in ("styles.css", "app.js", "assets.js", "voices.css", "voices.js", "favicon.ico", recent_path.name):
        version = sha256((output / filename).read_bytes()).hexdigest()[:12]
        html = html.replace(f'"./{filename}"', f'"./{filename}?v={version}"')
    html = html.replace('data-recent-src=', 'data-content-indexes data-recent-src=')
    page.write_text(html)
    write_article_pages(output, html, records + redirected)
    if pages is not None:
        export_pages(output, pages, origin, ready, backup=backup)
    elif thumbnails:
        history = os.getenv("GND_CAPACITY_HISTORY")
        capacity(output, Path(history) if history else None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--thumbnails", action="store_true", help="Build responsive home covers (requires Pillow)")
    parser.add_argument("--pages", type=Path, help="Export a lean release into a new directory")
    args = parser.parse_args()
    prepare(ROOT / "content", ROOT / "reader-dist", thumbnails=args.thumbnails, pages=args.pages)
