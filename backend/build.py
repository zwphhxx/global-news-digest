"""Build the static site from a directory of frozen NEWS_V2 editions."""
import argparse
import json
from pathlib import Path
from shutil import copyfile, copytree
from tempfile import NamedTemporaryFile

if __package__:
    from .edition_validation import ROOT, validate
else:
    from edition_validation import ROOT, validate

def build(source, output, demo=False):
    editions = {}
    for path in sorted(source.glob("*.json")):
        try:
            edition = json.loads(path.read_text(encoding="utf-8"))
            validate(edition, editions.values())
            previous = editions.setdefault(edition["id"], edition)
            if previous != edition:
                raise ValueError("Conflicting content for frozen edition")
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise ValueError(f"{path.name}: {exc}") from exc
    if not editions:
        raise ValueError("No editions to publish")
    ordered = sorted(editions.values(), key=lambda e: e["id"], reverse=True)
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
