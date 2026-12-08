"""Build GitHub Pages from the preserved archive and individual edition files."""
import json
from hashlib import sha256
from shutil import copytree

from build import ROOT, timestamp, validate
from check_release import verify_media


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


def prepare(content, output):
    baseline = content / "baseline"
    copytree(ROOT / "frontend", output, dirs_exist_ok=True)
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
        rows.extend(overlay[field])
        (output / filename).write_text(json.dumps(overlay, ensure_ascii=False))
    def present(url):
        path = (output / url.lstrip("/")).resolve()
        return path.is_relative_to((output / "media").resolve()) and path.is_file() and path.stat().st_size > 0
    verify_media(rows, present)
    (output / "news-data.json").write_text(json.dumps(archive, ensure_ascii=False, separators=(",", ":")))
    page = output / "index.html"
    html = page.read_text()
    for filename in ("styles.css", "app.js", "assets.js", "favicon.ico"):
        version = sha256((output / filename).read_bytes()).hexdigest()[:12]
        html = html.replace(f'"./{filename}"', f'"./{filename}?v={version}"')
    page.write_text(html)


if __name__ == "__main__":
    prepare(ROOT / "content", ROOT / "reader-dist")
