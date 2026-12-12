"""Recognize cover images across the two public archives."""
import re
from urllib.parse import unquote, urlsplit


def photo_keys(photo):
    if not photo:
        return set()
    keys = set()
    for field in ("url", "assetUrl", "sourceUrl", "creditUrl"):
        value = photo.get(field)
        if not isinstance(value, str):
            continue
        try:
            parts = urlsplit(value)
        except ValueError:
            continue
        path = unquote(parts.path)
        host = (parts.hostname or "").lower()
        local = re.fullmatch(r"/media/([0-9a-f]{64})\.(?:png|webp|jpe?g)", path, re.I)
        if local and host in {"", "zwphhxx.github.io"}:
            keys.add(local[1].lower())
        elif host in {"upload.wikimedia.org", "thumb.wikimedia.org", "commons.wikimedia.org"}:
            if path.startswith("/wiki/File:"):
                keys.add("commons:" + path.removeprefix("/wiki/File:").replace(" ", "_"))
            elif path.startswith("/wikipedia/commons/"):
                components = path.split("/")
                name = components[-2] if components[3] == "thumb" else components[-1]
                keys.add("commons:" + name.replace(" ", "_"))
            elif field in ("url", "assetUrl"):
                keys.add(host + path)
        elif field in ("url", "assetUrl") or re.search(r"\.(?:webp|jpe?g|png|avif)$", path, re.I):
            if path:
                keys.add(host + path)
    return keys


def photo_priority(photo):
    if not photo or not all(photo.get(key) for key in ("url", "credit", "license")):
        return 0
    kind, label = photo.get("kind"), photo.get("label", "")
    if kind == "editorial-illustration" and photo.get("alt") and re.match(r"AI\s*(?:主题插画|原理示意)", label):
        return 0.5
    if re.search("数据图|海温图|图表|图解|截图|要点图|要点卡|摘要卡|信息图|文字卡|示意图", label):
        return 0
    if kind == "event-photo" or (not kind and "现场" in label and not re.search("非现场|非本", label)):
        return 2
    return 1 if kind in ("reference-photo", "reference") or (not kind and "资料图" in label) else 0


def voice_photos(report):
    yield report
    yield from report["sections"]


def incompatible_cover(row, photo):
    """Conservative vetoes. Do not infer a match just because a town has the same name."""
    title = row.get("title") or row.get("headline") or ""
    description = " ".join(str(photo.get(k, "")) for k in ("alt", "label", "sourceUrl", "creditUrl"))
    if "医疗补助" in title and "就业" in title and re.search(r"出生占比|birth.rate", description, re.I):
        return True
    if re.search(r"雨雪|冻雨|暴雪", title) and re.search(r"气象局大楼|Meteorological.Administration.headquarters", description, re.I):
        return True
    for family in ("GPT", "Claude", "Gemini"):
        pattern = rf"{family}[-_ ]?(\d+(?:\.\d+)*)"
        expected = set(re.findall(pattern, title, re.I))
        pictured = set(re.findall(pattern, description, re.I))
        if expected and pictured and expected.isdisjoint(pictured):
            return True
    return bool(re.search(r"工厂|厂房|工业园|化工厂", title) and re.search(r"爆炸|火灾|泄漏", title)
                and re.search(r"教堂|寺庙|清真寺|旅游景点", description)
                and not re.search(r"教堂|寺庙|清真寺|旅游景点", title))


def prioritize_covers(editions, overlays, reports, time_key):
    """Return suppressed news covers and remove repeated covers from the public Voices copy."""
    alternatives = {(entry["editionId"], entry["storyId"]): entry["photo"] for entry in overlays}
    entries = []
    for edition in editions:
        for story in edition["stories"]:
            owner = edition["id"], story["id"]
            original = story.get("photo")
            addition = alternatives.get(owner)
            chosen = addition if photo_priority(addition) > photo_priority(original) else original
            if photo_priority(chosen):
                entries.append((time_key(edition.get("publishedAt") or edition["windowEnd"]), owner, chosen, story))
    for report in reports:
        for row in voice_photos(report):
            if row.get("photo"):
                entries.append((time_key(report["windowEnd"]), None, row["photo"], row))
    suppressed = {}
    seen = set()
    for _, owner, photo, row in sorted(entries, key=lambda item: item[0]):
        keys = photo_keys(photo)
        if incompatible_cover(row, photo):
            if owner:
                suppressed.setdefault(owner[0], []).append(owner[1])
            else:
                row.pop("photo", None)
            continue
        if keys & seen:
            if owner:
                suppressed.setdefault(owner[0], []).append(owner[1])
            else:
                row.pop("photo")
        seen.update(keys)
    return suppressed
