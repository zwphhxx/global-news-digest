"""Create one Chinese article per topic and connect high-confidence archive matches."""
from collections import Counter
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit
if __package__:
    from .voices_zh import usable_chinese
else:
    from voices_zh import usable_chinese

TREND = "地区搜索趋势"
DISCUSSION = "社区讨论"
STATEMENT_KINDS = {"官方原文", "本人公开帖"}
SIGNAL_LABELS = {"官方原文": "官方表态", "本人公开帖": "人物发言", TREND: "搜索趋势", DISCUSSION: "社区讨论"}
TEXT_TOKEN = re.compile(r"[\u3400-\u9fff]+|[a-z0-9]{3,}", re.I)


def utc(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def link_key(url):
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    path = re.sub(r"/+", "/", parsed.path).rstrip("/")
    query = urlencode(sorted(
        (key, value) for key, value in parse_qsl(parsed.query)
        if not key.lower().startswith("utm_") and key.lower() not in {"fbclid", "gclid", "ref"}
    ))
    if not path and not query:
        return ""
    host = parsed.hostname.removeprefix("www.")
    return host + path + ("?" + query if query else "")


def terms(text):
    tokens = set()
    for token in TEXT_TOKEN.findall(unicodedata.normalize("NFKC", text).lower()):
        if token.isascii():
            tokens.add(token)
        else:
            tokens.update(token[i:i + 3] for i in range(len(token) - 2))
    return tokens


def likeness(left, right):
    common = len(left & right)
    if common < 4:
        return 0.0
    overlap = common / min(len(left), len(right))
    jaccard = common / len(left | right)
    return jaccard if overlap >= .64 and jaccard >= .38 else 0.0


def same_event(left, right):
    if left[0].get("day") and right[0].get("day") and left[0]["day"] != right[0]["day"]:
        return 0.0
    if left[0]["kind"] == right[0]["kind"] == "官方原文" and left[0]["source"] == right[0]["source"]:
        return 0.0
    return likeness(left[2], right[2])


def documents(item):
    links = [reference["url"] for reference in item.get("related", [])]
    if item["kind"] == "官方原文":
        links.append(item["url"])
    return {key for link in links if (key := link_key(link))}


def article_id(value):
    return sha256(value.encode()).hexdigest()[:20]


def cluster(rows):
    groups = []
    for row in sorted(rows, key=lambda item: (utc(item["time"]), item["id"])):
        record = (row, documents(row), terms(row["titleZh"]))
        candidates = []
        for group in groups:
            if row.get("topicKey") and any(row["topicKey"] == member[0].get("topicKey") for member in group):
                candidates.append((3.0, group))
            elif any(record[1] & member[1] for member in group):
                candidates.append((2.0, group))
            else:
                confidence = min(same_event(record, member) for member in group)
                if confidence:
                    candidates.append((confidence, group))
        candidates.sort(key=lambda candidate: candidate[0], reverse=True)
        if candidates and (len(candidates) == 1 or candidates[0][0] - candidates[1][0] >= .12):
            candidates[0][1].append(record)
        else:
            groups.append([record])
    return [[record[0] for record in group] for group in groups]


def reusable_photo(original, addition):
    priority = {"editorial-illustration": 1, "reference-photo": 2, "reference": 2, "event-photo": 3}
    candidates = [photo for photo in (original, addition) if photo and photo.get("kind") in priority
                  and photo.get("credit") and photo.get("license") and photo.get("alt")
                  and re.fullmatch(r"/media/[\da-f]{64}\.(?:webp|png|jpe?g)", photo.get("url", ""), re.I)]
    if not candidates:
        return None
    chosen = max(candidates, key=lambda photo: priority[photo["kind"]])
    return {key: chosen[key] for key in ("url", "kind", "alt", "label", "credit", "creditUrl", "license", "licenseUrl") if key in chosen}


def archive_index(editions, checked, photos):
    latest = checked + timedelta(hours=48)
    cutoff = checked - timedelta(hours=72)
    entries = []
    additions = {(row["editionId"], row["storyId"]): row.get("photo") for row in photos}
    for edition in editions:
        if not cutoff <= utc(edition["windowEnd"]) <= latest:
            continue
        for story in edition["stories"]:
            urls = [story.get("url", "")]
            urls.extend(source.get("url", "") for source in story.get("sources", []) if isinstance(source, dict))
            entries.append((
                {"edition": edition["id"], "story": story["id"], "title": story["title"], "summary": story.get("summary", ""),
                 "photo": reusable_photo(story.get("photo"), additions.get((edition["id"], story["id"])))},
                {key for url in urls if (key := link_key(url))},
                terms(story["title"]),
            ))
    return entries


def related_news(group, archive):
    exact = set().union(*(documents(item) for item in group))
    titles = [terms(item["titleZh"]) for item in group]
    matches = []
    for entry, urls, tokens in archive:
        score = 2.0 if exact & urls else max(likeness(title, tokens) for title in titles)
        if score:
            matches.append((score, entry))
    matches.sort(key=lambda match: match[0], reverse=True)
    unique = {entry["story"]: (score, entry) for score, entry in reversed(matches)}
    ranked = sorted(unique.values(), key=lambda match: match[0], reverse=True)
    if len(ranked) > 1 and ranked[0][0] < 2 and ranked[0][0] - ranked[1][0] < .12:
        return []
    direct = [entry for score, entry in ranked if score == 2]
    return direct[:3] if direct else [entry for _, entry in ranked[:1]]


def summarize(group, archive):
    newest = sorted(group, key=lambda item: utc(item["time"]), reverse=True)
    statements = [item for item in newest if item["kind"] in STATEMENT_KINDS]
    trends = [item for item in newest if item["kind"] == TREND]
    discussions = sorted(
        (item for item in newest if item["kind"] == DISCUSSION),
        key=lambda item: item.get("comments", 0), reverse=True,
    )
    matched = related_news(group, archive)
    lead = (statements or discussions or trends)[0]
    title = matched[0]["title"] if matched else lead["titleZh"]
    supporting = [re.sub(r"^延伸报道[：:]", "", item.get("summaryZh", "")) for item in trends]
    supporting = [text for text in supporting if usable_chinese(text)]
    if not matched and not statements and not discussions and len(terms(title)) < 3 and supporting:
        expanded = max(supporting, key=lambda text: len(terms(text)))
        if len(terms(expanded)) >= 7:
            title = expanded
    paragraphs = []
    if matched and usable_chinese(matched[0]["summary"]):
        paragraphs.append({"label": "本站报道要点", "text": matched[0]["summary"]})
    for item in statements[:4]:
        detail = item.get("summaryZh") or (item["titleZh"] if item["titleZh"] != title else "")
        if usable_chinese(detail) and not any(part["text"] == detail for part in paragraphs):
            paragraphs.append({"label": item["source"], "text": detail})
    if trends:
        regions = {}
        for item in trends:
            regions.setdefault(item["region"], item.get("traffic", ""))
        activity = "、".join(f"{name}（约 {count} 次搜索）" if count else name for name, count in regions.items())
        paragraphs.append({"label": "各地搜索趋势", "text": f"这个议题出现在{activity}的热搜中。"})
        for detail in supporting:
            if detail != title:
                paragraphs.append({"label": "热搜相关报道", "text": detail})
                break
    if discussions:
        discussion = discussions[0]
        activity = f"Hacker News 有 {len(discussions)} 个相关讨论串，其中评论最多的一串有 {discussion.get('comments', 0)} 条评论。"
        if discussion["titleZh"] != title:
            activity += f"该讨论串关注「{discussion['titleZh']}」。"
        paragraphs.append({"label": "社区讨论", "text": activity})
    sources = {}
    for item in newest:
        label = item["source"] + (f" · {item['region']}热榜" if item["kind"] == TREND else "")
        sources.setdefault(item["url"], label)
        for reference in item.get("related", []):
            sources.setdefault(reference["url"], "关联原文")
    ids = [article_id(item.get("topicKey") or item["id"]) for item in group]
    kind = lead["kind"]
    return {
        "id": ids[0], "aliases": sorted(set(ids[1:]) - {ids[0]}), "title": title,
        "time": newest[0]["time"], "day": newest[0].get("day"),
        "section": "voices" if statements else "topics", "kind": SIGNAL_LABELS[kind],
        "summary": paragraphs[0]["text"] if paragraphs else f"{lead['source']}发布的{SIGNAL_LABELS[kind]}。",
        "paragraphs": paragraphs, "signals": len(group),
        "photo": next((entry["photo"] for entry in matched if entry["photo"]), None),
        "sources": [{"url": url, "label": label} for url, label in sources.items()],
        "relatedNews": [{key: entry[key] for key in ("edition", "story", "title")} for entry in matched],
    }


def prepare_voices(snapshot_path: Path, output_path: Path, editions, photos=()):
    data = json.loads(snapshot_path.read_text(encoding="utf-8"))
    relevant = {}
    for source in data["sources"].values():
        for item in source["items"]:
            if usable_chinese(item.get("titleZh", "")):
                relevant[item["id"]] = item
    groups = cluster(relevant.values())
    archive = archive_index(editions, utc(data["checkedAt"]), photos)
    articles = [summarize(group, archive) for group in groups]
    articles.sort(key=lambda item: (bool(item["relatedNews"]), item["signals"], utc(item["time"])), reverse=True)
    statuses = [{key: source[key] for key in ("name", "status", "updatedAt")} for source in data["sources"].values()]
    pending = sum(not usable_chinese(item.get("titleZh", "")) for source in data["sources"].values() for item in source["items"])
    output_path.write_text(json.dumps({
        "schema": "GLOBAL_VOICE_ARTICLES_V1", "checkedAt": data["checkedAt"],
        "sources": statuses, "pending": pending, "articles": articles,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
