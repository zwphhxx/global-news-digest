"""Small, release-local reading inventory. Never write into archived editions."""
from collections import Counter
from datetime import datetime, timedelta
from hashlib import sha256
import json
import re

if __package__:
    from .image_origin import MEDIA
    from .reader_media import LOCAL
else:
    from image_origin import MEDIA
    from reader_media import LOCAL

FIELDS = {
    "科技": r"芯片|半导体|人工智能|大模型|数据中心|高带宽内存|英伟达|算力|晶圆|OpenAI|Rapidus|\bAI\b",
    "商业": r"收购|增发|回购|审批|股权|上市|募资|定增|资本开支|盈利|财报|营收|并购|债券",
    "贸易": r"港口|航运|关税|出口|贸易|跨境|货运|进口|供应链|集装箱|海运",
    "经济": r"央行|利率|通胀|美联储|赤字|就业|经济|生产总值|财政|国债",
    "生活": r"医疗|医保|食品|公共交通|养老|学校|居民|住房|教育|天气|降雨|降雪",
    "科学": r"科学|研究|探测|卫星|天文|气候|发射|航天|试验|生物|物理",
}
GROUPS = {"科技": "人工智能与软件 半导体与先进制造", "商业": "商业与企业 全球资本市场",
          "科学": "科学与前沿技术 医学与生命科学 环境与气候", "经济": "宏观经济 能源与大宗商品"}
VALID = re.compile(r"[a-z0-9][a-z0-9-]{0,195}")
WINDOW = 14
LIMIT = 360
PHOTO_LABELS = {"reference": "资料图", "reference-photo": "资料图",
                "editorial-illustration": "AI 插画", "event-photo": "现场图"}


def tags(title, channel="", kind="news"):
    explicit = [k for k, v in GROUPS.items() if channel and channel in v.split()]
    matches = [k for k, pattern in FIELDS.items() if re.search(pattern, title, re.I)]
    return list(dict.fromkeys(explicit + matches + (["商业"] if kind == "company" else [])))[:3] or ["世界"]


def token(s):
    return sha256(s.encode()).hexdigest()[:16]


def stamp(item):
    return datetime.fromisoformat(item["windowEnd"].replace("Z", "+00:00"))


def preview(item, files):
    """Use the article's own cover. Never infer that a derivative exists."""
    media = item.get("media")
    cover = media.get("cover") if isinstance(media, dict) else None
    url = cover.get("url") if isinstance(cover, dict) else None
    match = LOCAL.fullmatch(url) if isinstance(url, str) else None
    if not match or (files is not None and url[1:] not in files):
        return {}
    photo = {"photo": url, "photoLabel": PHOTO_LABELS.get(cover.get("kind"), "配图")}
    thumb = f"media/thumbs/{match[1]}-320.webp"
    if files is not None and thumb in files:
        photo["thumb"] = "/" + thumb
    return photo


def inventory(records, lead, catalog, examples, *, files=None):
    if not records:
        return {"schema": 1, "items": [], "notes": {}}
    latest = max(stamp(r["item"]) for r in records)
    rows, seen = [], set()
    by_id = {r["item"]["contentId"]: r for r in records}
    terms = {g["term"]: g for g in catalog if g.get("definition") and
             re.match(r"^https://(zh|en)\.wikipedia\.org/wiki/", g.get("url", ""))}
    used = Counter()
    for r in sorted(records, key=lambda x: (x["item"]["contentId"] == lead, stamp(x["item"])), reverse=True):
        i = r["item"]
        key = i["contentId"]
        if (stamp(i) < latest - timedelta(days=WINDOW) or not VALID.fullmatch(key)
                or i.get("canonicalId") or not i.get("sources") or i.get("withdrawn")):
            continue
        title = i.get("displayTitle") or i["title"]
        refs = [s["url"].split("#")[0] for s in i["sources"] if s.get("url", "").startswith("https://")]
        if not refs or not title.strip():
            continue
        identities = {token("title:" + re.sub(r"\W+", "", title.lower())), token("url:" + refs[0])}
        for field in ("topicId", "eventId"):
            if i.get(field):
                identities.add(token(field + ":" + i[field]))
        if seen.intersection(identities):
            continue
        seen.update(identities)
        hints = [g["term"] for g in r["body"].get("glossary", []) if g.get("term") in terms]
        hints.sort(key=lambda t: (t not in examples, t not in title))
        used.update(hints[:3])
        paragraphs = (t for block in r.get("reading", {}).get("blocks", [])
                      for part in block.get("rows", []) for t in part.get("text", []) if isinstance(t, str))
        length = len(i.get("summary") or "") + sum(map(len, paragraphs))
        rows.append({"minutes": max(1, (length + 399) // 400), "id": key, "title": title, "time": i["windowEnd"], "kind": i["kind"],
                     "tags": tags(title, i.get("channel"), i["kind"]), "level": i.get("importance"),
                     "terms": hints[:3], "source": token(refs[0]), "keys": sorted(identities),
                     **preview(i, files)})
        if i["kind"] == "voice" and r["body"].get("sourceBrief"):
            rows[-1]["brief"] = True
        if len(rows) == LIMIT:
            break
    available = {r["id"] for r in rows}
    for row in rows:
        row["links"] = [x["contentId"] for x in by_id[row["id"]].get("nextReads", [])
                        if x["contentId"] in available and x["contentId"] != row["id"]][:5]
    notes = {t: {"text": terms[t]["definition"], "url": terms[t]["url"], "example": examples.get(t, "")}
             for t in used}
    # Rotate reviewed definitions with an actual article to apply each concept.
    day = (latest + timedelta(hours=8)).date().isoformat()
    digest = sorted(used, key=lambda t: (t not in examples, token(day + t)))[:7]
    return {"schema": 1, "digest": digest, "asOf": latest.isoformat(), "lead": lead if lead in available else None,
            "items": rows, "notes": notes}


def build_supply(content, output, records, *, origin=None, ready=None, backup=frozenset()):
    def read(path):
        return json.loads(path.read_bytes()) if path.exists() else {}
    home = read(output / "home-index.json")
    glossary = read(content / "identity/reading-catalog.json").get("glossary", [])
    examples = read(content / "identity/knowledge-notes.json").get("examples", {})
    files = read(output / "media-index.json") if ready is not None else None
    doc = inventory(records, home.get("leadId"), glossary, examples, files=files)
    # Follow export_pages for these covers only. Encode the most common route once.
    if origin and ready:
        routes = {}
        for row in doc["items"]:
            for field in ("photo", "thumb"):
                if path := row.get(field):
                    key = path[1:]
                    routes[path] = "backup" if key in backup else "base" if key in ready else "local"
        if routes:
            default = Counter(routes.values()).most_common(1)[0][0]
            doc["media"] = {"base": origin, "backup": MEDIA, "default": default,
                            "paths": {path: via for path, via in routes.items() if via != default}}
    (output / "reading-supply.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
    page = output / "read.html"
    if page.exists():
        html = page.read_text()
        for name in ("queue.js", "reading.js", "reading.css"):
            version = sha256((output / name).read_bytes()).hexdigest()[:12]
            html = html.replace(f'"./{name}"', f'"./{name}?v={version}"')
        page.write_text(html)
