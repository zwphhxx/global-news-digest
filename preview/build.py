"""Build an offline design review from the existing reader output, outside Pages."""
import base64
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / "reader-dist"


def load(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def bundle():
    edition = json.loads((HERE / "edition.json").read_text(encoding="utf-8"))
    items = {item["contentId"]: item for kind in ("news", "company", "voice")
             for item in load(f"search-{kind}.json")["items"]}
    stories = []
    for key, edit in edition["selection"].items():
        item = items[key]
        body = load(item["bodyRef"])["body"]
        cover = (item["media"] or {}).get("cover") or {}
        picture = None
        if cover:
            file = (ROOT / cover["url"].lstrip("/")).resolve()
            mime = {".webp": "image/webp", ".jpg": "image/jpeg"}.get(file.suffix)
            if mime and file.is_relative_to((ROOT / "media").resolve()) and file.is_file():
                picture = dict(cover, url=f"data:{mime};base64," + base64.b64encode(file.read_bytes()).decode())
        sections = body.get("sections") or [{"paragraphs": body.get("paragraphs") or body.get("details") or []}]
        stories.append(dict(item, media=picture, sections=sections,
                            glossary=body.get("glossary", []), companies=body.get("companies", []))
                       | edit)
    data = json.dumps({"stories": stories, "features": edition["features"]},
                      ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    return ((HERE / "index.html").read_text().replace("/* STYLE */", (HERE / "style.css").read_text())
            .replace("/* SCRIPT */", (HERE / "reader.js").read_text()).replace("/* DATA */", data))


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(bundle(), encoding="utf-8")
