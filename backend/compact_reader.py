"""Build a compact, independent reader copy. Original files and pinned links stay intact."""
import argparse
import json
import re
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor

from reader_media import LOCAL, capacity, optimize_cover

MEDIA = re.compile(rb'(?<=")(\.?/media/)([a-f0-9]{64}\.(?:png|jpe?g|webp))(?=")')


def compact(source, out):
    source, out = source.resolve(), out.resolve()
    if out.exists() or out.is_relative_to(source):
        raise ValueError("Use a fresh sibling output for the compact reader")
    covers = {}
    protected = set()
    for kind in ("news", "company", "voice"):
        for row in json.loads((source / f"search-{kind}.json").read_bytes())["items"]:
            cover = (row.get("media") or {}).get("cover") or {}
            url = cover.get("url", "")
            if not LOCAL.fullmatch(url):
                continue
            if cover.get("kind") != "reference-photo":
                protected.add(url)
            else:
                covers[url] = cover
    for item in (source / "articles").glob("*/item.json"):
        body = json.loads(item.read_bytes())["body"]
        for field in ("sourceScreenshot", "exhibits", "charts"):
            protected.update("/media/" + m[2].decode() for m in MEDIA.finditer(json.dumps(body.get(field)).encode()))

    def encode(url):
        photo = covers[url]
        path = source / url.lstrip("/")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != path.stem:
            raise ValueError("Original checksum mismatch: " + url)
        _, encoded, suffix = optimize_cover(photo, raw, path.suffix[1:])
        if suffix == "webp" and len(encoded) < len(raw):
            return path.name, sha256(encoded).hexdigest() + ".webp", encoded
        return None

    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as staging:
        root = Path(staging) / "reader"
        (root / "media").mkdir(parents=True)
        replacements = {}
        with ThreadPoolExecutor(max_workers=4) as pool:
            for result in pool.map(encode, sorted(covers.keys() - protected)):
                if result:
                    name, target, encoded = result
                    (root / "media" / target).write_bytes(encoded)
                    replacements[name] = target

        def rewrite(match):
            name = match[2].decode()
            return match[1] + replacements.get(name, name).encode()

        for original in source.rglob("*"):
            if not original.is_file():
                continue
            relative = original.relative_to(source)
            if relative.as_posix() in ("capacity.json", "reader-release.json"):
                continue
            if relative.parent == Path("media") and original.name in replacements:
                continue
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if original.suffix in (".json", ".html"):
                target.write_bytes(MEDIA.sub(rewrite, original.read_bytes()))
            else:
                copyfile(original, target)
        (root / "media-aliases.json").write_text(json.dumps(replacements, sort_keys=True))
        result = capacity(root)
        root.rename(out)
        return {**result, "converted": len(replacements)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(compact(args.source, args.output))
