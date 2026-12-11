"""Stage a new edition on top of a complete prior static site for preview."""
import argparse
import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit

from edition_validation import validate
from check_release import verify_media


def stage(previous, payload, output):
    """payload/edition.json plus optional media/ and keyed editorial/photo additions."""
    if output.exists():
        raise ValueError("Use a fresh output directory")
    previous = previous.resolve()
    if output.resolve().is_relative_to(previous) or output.resolve().is_relative_to(payload.resolve()):
        raise ValueError("Output must be outside both input trees")
    issue = json.loads((payload / "edition.json").read_text())
    validate(issue)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        site = Path(temp) / "site"
        copytree(previous, site)
        index = site / "news-data.json"
        archive = json.loads(index.read_text())
        if archive.get("schema") != "NEWS_MIRROR_V8":
            raise ValueError("Unsupported archive")
        validate(issue, archive["editions"])
        matches = [e for e in archive["editions"] if e["id"] == issue["id"]]
        if matches and matches != [issue]:
            raise ValueError("Conflicting frozen edition")
        if not matches:
            archive["editions"].insert(0, issue)
        rows = list(issue["stories"])
        for filename, field, schema in (
            ("news-photo-additions.json", "photos", "NEWS_PHOTO_ADDITIONS_V1"),
            ("news-editorial-additions.json", "stories", "NEWS_EDITORIAL_ADDITIONS_V1"),
        ):
            dest = site / filename
            overlay = json.loads(dest.read_text()) if dest.exists() else {"schema": schema, field: []}
            if overlay["schema"] != schema:
                raise ValueError(filename)
            incoming = payload / filename
            if incoming.exists():
                additions = json.loads(incoming.read_text())
                if additions["schema"] != schema:
                    raise ValueError(filename)
                for row in additions[field]:
                    if row["editionId"] != issue["id"] or row["storyId"] not in issue["story_ids"]:
                        raise ValueError(f"Unknown story in {filename}")
                    old = [r for r in overlay[field] if (r["editionId"], r["storyId"]) == (row["editionId"], row["storyId"])]
                    if old and old != [row]:
                        raise ValueError(f"Conflicting addition in {filename}")
                    if not old:
                        overlay[field].append(row)
                dest.write_text(json.dumps(overlay, ensure_ascii=False))
            rows.extend(row for row in overlay[field] if row["editionId"] == issue["id"])
        media = payload / "media"
        if media.exists():
            for source in media.rglob("*"):
                if source.is_file():
                    target = site / source.relative_to(payload)
                    if target.exists() and target.read_bytes() != source.read_bytes():
                        raise ValueError(f"Conflicting media: {source.name}")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(source.read_bytes())

        def present(url):
            file = (site / unquote(urlsplit(url).path).lstrip("/")).resolve()
            return file.is_relative_to(site.resolve() / "media") and file.is_file() and file.stat().st_size > 0

        count = verify_media(rows, present)
        index.write_text(json.dumps(archive, ensure_ascii=False, separators=(",", ":")))
        site.rename(output)
    return {"edition": issue["id"], "editions": len(archive["editions"]), "checkedLocalMedia": count}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("previous", "payload", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(stage(args.previous, args.payload, args.output)))
