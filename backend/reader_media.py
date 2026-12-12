"""Encode once before assigning an immutable URL. Derive small list images separately."""
from hashlib import sha256
from io import BytesIO
import json
import re

LOCAL = re.compile(r"/media/([a-f0-9]{64})\.(?:png|jpe?g|webp)")
TEXT_ART = re.compile(r"图表|图解|地图|地图集|路线图|航线|坐标|示意图|数据图|分布图|走势图|统计|曲线|折线|柱状|印章|标志|截图|屏幕|文件|公告|封面|海报|graph|chart|map\b|screenshot", re.I)


def optimize_cover(photo, data, suffix):
    """Never change evidence images, signatures, publication IDs or already encoded WebP."""
    if suffix not in ("jpg", "jpeg", "png") or photo.get("kind") != "reference-photo":
        return photo, data, suffix
    from PIL import Image, ImageOps
    try:
        with Image.open(BytesIO(data)) as source:
            if getattr(source, "is_animated", False) or source.width * source.height > 10000000:
                return photo, data, suffix
            image = ImageOps.exif_transpose(source)
            if source.format not in ("JPEG", "PNG") or image.mode not in ("RGB", "RGBA", "L", "P"):
                return photo, data, suffix
            exact = source.format == "PNG" or TEXT_ART.search(str(photo)) is not None
            image = image.convert("RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB")
            buf = BytesIO()
            image.save(buf, "WEBP", quality=80, method=4, lossless=exact, exact=True,
                       icc_profile=image.info.get("icc_profile", b""))
            encoded = buf.getvalue()
            if len(encoded) > len(data) * .90:
                return photo, data, suffix
            with Image.open(BytesIO(encoded)) as check:
                check.load()
                if check.size != image.size or (exact and check.convert(image.mode).tobytes() != image.tobytes()):
                    return photo, data, suffix
    except (OSError, ValueError, KeyError):
        return photo, data, suffix
    return {**photo, "width": image.width, "height": image.height,
            "sourceDigest": sha256(data).hexdigest(),
            "modifications": (photo.get("modifications", "") + " 等比例保留尺寸并转为 WebP。").strip()}, encoded, "webp"


def covers(value):
    if isinstance(value, list):
        for row in value:
            yield from covers(row)
    elif isinstance(value, dict):
        for name, child in value.items():
            if name in ("photo", "cover") and isinstance(child, dict):
                yield child
            elif name not in ("variants", "related"):
                yield from covers(child)


def add_thumbnails(root):
    from PIL import Image, ImageOps
    from content_items import write_json
    dest = root / "media/thumbs"
    dest.mkdir(parents=True, exist_ok=True)
    generated = {}
    names = ("home-index", "news-recent", "voices-reports", "company-reports")
    for name in names:
        path = root / (name + ".json")
        doc = json.loads(path.read_bytes())
        # Bound archive work, even if thousands of reports are published.
        collection = doc["reports"][:48] if "reports" in doc else doc
        for photo in covers(collection):
            url = photo.get("url", "")
            match = LOCAL.fullmatch(url) if isinstance(url, str) else None
            if not match:
                continue
            if url not in generated:
                generated[url] = {}
                original = root / url.lstrip("/")
                try:
                    with Image.open(original) as src:
                        if src.width * src.height > 10000000 or getattr(src, "is_animated", False):
                            continue
                        img = ImageOps.exif_transpose(src)
                        img = img.convert("RGBA" if "A" in img.getbands() or "transparency" in img.info else "RGB")
                        variants = []
                        for width in ((320, 480) if name == "home-index" else (320,)):
                            if width >= img.width:
                                continue
                            thumb = img.copy()
                            thumb.thumbnail((width, img.height), Image.Resampling.LANCZOS)
                            buf = BytesIO()
                            thumb.save(buf, "WEBP", quality=78)
                            data = buf.getvalue()
                            if len(data) >= original.stat().st_size:
                                continue
                            filename = f"{match[1]}-{width}.webp"
                            (dest / filename).write_bytes(data)
                            variants.append(dict(url="/media/thumbs/" + filename, width=thumb.width, height=thumb.height))
                        if variants:
                            generated[url] = dict(width=img.width, height=img.height, variants=variants)
                except OSError as error:
                    print(f"Skipping thumbnail {url}: {error}")
            if generated[url]:
                if "reports" in doc:
                    # Exact comparisons in the publisher must still see the original section.
                    doc.setdefault("thumbnails", {})[url] = generated[url]
                else:
                    photo.update(generated[url])
        write_json(path, doc)


def capacity(root, history=None):
    sizes = {p.relative_to(root).as_posix(): p.stat().st_size for p in root.rglob("*")
             if p.is_file() and p.name not in ("capacity.json", "reader-release.json")}
    total = sum(sizes.values())
    data = {"bytes": total, "files": len(sizes),
            "media": sum(v for k, v in sizes.items() if k.startswith("media/")),
            "thumbs": sum(v for k, v in sizes.items() if k.startswith("media/thumbs/"))}
    if history:
        from datetime import date, datetime, timezone, timedelta
        today = datetime.now(timezone(timedelta(hours=8))).date()
        samples = json.loads(history.read_bytes()) if history.exists() else {}
        samples[today.isoformat()] = total
        samples = {k: v for k, v in samples.items() if 0 <= (today - date.fromisoformat(k)).days <= 7}
        earliest = min(samples)
        days = (today - date.fromisoformat(earliest)).days
        if days:
            growth = (total - samples[earliest]) / days
            data["dailyGrowth"] = round(growth)
            if growth > 0:
                data["daysLeft"] = max(0, round((1000000000-total)/growth, 1))
        history.parent.mkdir(parents=True, exist_ok=True)
        history.write_text(json.dumps(samples))
    print("Reader capacity", data)
    if total >= 300000000 or data.get("daysLeft", 1000) < 30:
        print("::warning::Reader capacity requires review: " + json.dumps(data))
    if total >= 1000000000:
        raise ValueError("Pages size budget exhausted. Keep the previous deployment.")
    (root / "capacity.json").write_text(json.dumps(data) + "\n")
    return data
