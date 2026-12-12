"""Build GitHub Pages from the preserved archive and individual edition files."""
import argparse
import json
import re
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from shutil import copytree, ignore_patterns

from article_pages import write_article_pages
from edition_validation import ROOT, read_news_archive, timestamp
from check_release import verify_media
from content_indexes import groups_for, write_indexes
from content_items import correct_report, correction_rows, legacy_key, project, read_json, write_json
from company_reports import ARCHIVE_SCHEMA as COMPANY_SCHEMA, read_reports as read_company_reports
from photo_reuse import prioritize_covers
from voices_report import prepare_reports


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


def add_home_thumbnails(output):
    from PIL import Image, ImageOps

    index_path = output / "home-index.json"
    index = json.loads(index_path.read_bytes())
    thumbnails = output / "media/thumbs"
    thumbnails.mkdir(exist_ok=True)
    generated = {}
    for item in index["items"]:
        cover = (item.get("media") or {}).get("cover") or {}
        url = cover.get("url", "")
        match = re.fullmatch(r"/media/([0-9a-f]{64})\.(?:jpg|jpeg|png|webp)", url)
        if not match:
            continue
        if url not in generated:
            variants = []
            try:
                with Image.open(output / url.lstrip("/")) as original:
                    image = ImageOps.exif_transpose(original)
                    image = image.convert("RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB")
                    size = image.size
                    original_bytes = (output / url.lstrip("/")).stat().st_size
                    for width in (320, 480):
                        if width >= image.width:
                            continue
                        thumb = image.copy()
                        thumb.thumbnail((width, image.height), Image.Resampling.LANCZOS)
                        with BytesIO() as encoded:
                            thumb.save(encoded, format="WEBP", quality=78)
                            data = encoded.getvalue()
                        if len(data) >= original_bytes:
                            continue
                        filename = f"{match[1]}-{width}.webp"
                        (thumbnails / filename).write_bytes(data)
                        variants.append({"url": f"/media/thumbs/{filename}", "width": thumb.width, "height": thumb.height})
            except OSError as error:
                print(f"Home thumbnails unavailable for {url}: {error}")
                generated[url] = {}
            else:
                generated[url] = {"width": size[0], "height": size[1], "variants": variants} if variants else {}
        if generated[url]:
            metadata = generated[url]
            variants = {variant["width"]: variant for variant in cover.get("variants", [])}
            variants.update({variant["width"]: variant for variant in metadata["variants"]})
            cover.update(metadata, variants=list(variants.values()))
    write_json(index_path, index)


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


def prepare(content, output, *, frontend=ROOT / "frontend", thumbnails=False):
    baseline = content / "baseline"
    archive = read_news_archive(content)
    issues = {edition["id"]: edition for edition in archive["editions"]}
    copytree(frontend, output, dirs_exist_ok=True, ignore=ignore_patterns("voices-data.json"))
    copytree(content / "media", output / "media", dirs_exist_ok=True)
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
        if item["kind"] == "company" and (brief := company_brief(section, briefs)):
            section["brief"] = brief
        for field in ("companies", "glossary"):
            section[field] = record["body"].get(field, [])
    (output / "company-reports.json").write_text(json.dumps(
        {"schema": COMPANY_SCHEMA, "reports": companies}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    voices_path.write_text(json.dumps(voices, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (output / "news-data.json").write_text(json.dumps(archive, ensure_ascii=False, separators=(",", ":")))
    grouped = groups_for(records, {})
    comparisons = read_json(content / "identity/comparisons.json", {})
    for record in records:
        item = record["item"]
        comparison = comparisons.get(item["contentId"])
        if comparison and any(s["url"] == comparison["source"] for s in item["sources"]):
            item["comparison"] = comparison
        related = [{"contentId": other["contentId"], "kind": other["kind"], "title": other["title"]}
                   for other in grouped.get(item.get("eventId"), []) if other["contentId"] != item["contentId"]]
        write_json(output / item["bodyRef"], {**record, "related": related})
    write_json(output / "legacy-index.json", {
        "schema": "LEGACY_CONTENT_INDEX_V1",
        "entries": {legacy_key(record["item"]): record["item"]["contentId"] for record in records},
    })
    promotions = read_json(content / "identity/homepage-legacy.json", {"entries": {}})
    write_indexes(output, records, promotions["entries"])
    if thumbnails:
        add_home_thumbnails(output)
    if pending:
        print(f"{len(pending)} cross-column event matches need review:")
        for candidate in pending:
            print(json.dumps(candidate, ensure_ascii=False))
    recent = recent_news(archive, overlays)
    recent_path = output / "news-recent.json"
    recent_path.write_text(json.dumps(recent, ensure_ascii=False, separators=(",", ":")))
    page = output / "index.html"
    html = page.read_text()
    for filename in ("styles.css", "app.js", "assets.js", "voices.css", "voices.js", "favicon.ico", recent_path.name):
        version = sha256((output / filename).read_bytes()).hexdigest()[:12]
        html = html.replace(f'"./{filename}"', f'"./{filename}?v={version}"')
    html = html.replace('data-recent-src=', 'data-content-indexes data-recent-src=')
    page.write_text(html)
    write_article_pages(output, html, records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--thumbnails", action="store_true", help="Build responsive home covers (requires Pillow)")
    prepare(ROOT / "content", ROOT / "reader-dist", thumbnails=parser.parse_args().thumbnails)
