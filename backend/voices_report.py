"""Freeze one sourced Chinese Global Voices article per Beijing clock hour."""
from collections import Counter
from datetime import timedelta
import json
from pathlib import Path
import re

if __package__:
    from .voices_topics import DISCUSSION, STATEMENT_KINDS, TREND, cluster, documents, likeness, link_key, reusable_photo, summarize, terms, utc
    from .voices_zh import usable_chinese
else:
    from voices_topics import DISCUSSION, STATEMENT_KINDS, TREND, cluster, documents, likeness, link_key, reusable_photo, summarize, terms, utc
    from voices_zh import usable_chinese

REPORT_SCHEMA = "GLOBAL_VOICE_REPORT_V1"
ARCHIVE_SCHEMA = "GLOBAL_VOICE_REPORTS_V1"
ID_FORMAT = re.compile(r"voices-\d{8}t\d{2}z")
MAX_SECTIONS = 5
DESK_KEYWORDS = (
    ("economy", r"央行|通胀|通货膨胀|利率|银行业|失业率|生产总值|关税|货币政策|central bank|inflation|tariff|interest rate"),
    ("health", r"疫苗|卫生|疾病|医疗|传染|病患|公共健康|营养|vaccine|outbreak|public health|nutrition"),
    ("environment", r"气候|厄尔尼诺|减排|生物多样性|野火|洪灾|海洋酸化|climate|wildfire|biodiversity"),
    ("society", r"人权|教育|劳工|移民|难民|残疾|无障碍|文化遗产|选举|human rights|disabilit|education|refugee|heritage"),
    ("science", r"科研|航天|火星|卫星|天文|spaceflight|astronom|satellite|scientist"),
    ("technology", r"半导体|数据库|人工智能|互联网|开源|\bAI\b|\bDNS\b|database|software|open source"),
    ("world", r"外交|停火|制裁|人道援助|跨境|铁路|ceasefire|diplomac|sanctions|railway|rail link"),
)


def editorial_desk(group):
    leads = [item for item in group if item["kind"] in STATEMENT_KINDS]
    discussions = [item for item in group if item["kind"] == DISCUSSION]
    for item in leads:
        desk = item.get("desk")
        if desk and desk != "world":
            return desk
    for item in leads or discussions:
        title = item.get("titleZh") or item.get("title", "")
        for desk, pattern in DESK_KEYWORDS:
            if re.search(pattern, title, re.I):
                return desk
    if not leads and discussions:
        return "technology"
    return "world" if any(item.get("desk") == "world" for item in leads) else "other"


def hour_id(time):
    return time.strftime("voices-%Y%m%dt%Hz")


def reports(directory):
    return sorted(directory.glob("voices-*.json"), reverse=True)


def read_report(path):
    value = json.loads(path.read_text(encoding="utf-8"))
    if (value["schema"] != REPORT_SCHEMA or value["id"] != path.stem or not ID_FORMAT.fullmatch(path.stem)
        or hour_id(utc(value["windowEnd"])) != path.stem or utc(value["windowStart"]) >= utc(value["windowEnd"])):
        raise ValueError(f"Invalid Global Voices report: {path.name}")
    return value


def window_start(data, previous):
    end = utc(data["checkedAt"])
    earliest = end - timedelta(hours=24)
    if not previous:
        return earliest
    return max(earliest, utc(previous["windowEnd"]))


def new_items(data, previous=None):
    start = window_start(data, previous)
    end = utc(data["checkedAt"])
    already_reported = set(previous["observedIds"]) if previous else set()
    items = {}
    for source in data["sources"].values():
        if source["status"] != "ok":
            continue
        for item in source["items"]:
            published = utc(item["time"])
            newly_discovered = item.get("day") and published >= end - timedelta(hours=24)
            if item["id"] not in already_reported and published <= end and (published > start or newly_discovered):
                items[item["id"]] = item
    return list(items.values())


def evidence_sources(sources):
    unique = {}
    for row in sources:
        if key := link_key(row["url"]):
            unique.setdefault(key, row)
    return list(unique.values())


def statement_copy(item):
    text = item.get("summaryZh", "")
    if usable_chinese(text) and len(text) >= 20 and text[-1] in "。！？.":
        speaker = item["titleZh"] if item["kind"] == "本人公开帖" else item["source"]
        return f"{speaker}公开表示，{text}"


def news_topics(editions, end):
    cutoff = end - timedelta(hours=72)
    for edition in editions:
        if not cutoff <= utc(edition["windowEnd"]) <= end:
            continue
        for story in edition["stories"]:
            urls = [story.get("url", "")]
            urls.extend(row.get("url", "") for row in story.get("sources", []) if isinstance(row, dict))
            yield {key for url in urls if (key := link_key(url))}, terms(story["title"])


def overlaps_news(group, archive):
    urls = set().union(*(documents(item) for item in group))
    urls.update(key for item in group for row in item.get("research", []) if (key := link_key(row["url"])))
    titles = [terms(item["titleZh"]) for item in group]
    titles.extend(terms(item["summaryZh"]) for item in group if item.get("summaryZh"))
    return any(urls & news_urls or any(likeness(title, news_title) for title in titles)
               for news_urls, news_title in archive)


def topic_section(group, title):
    statements = [item for item in group if item["kind"] in STATEMENT_KINDS]
    trends = [item for item in group if item["kind"] == TREND]
    discussions = [item for item in group if item["kind"] == DISCUSSION]
    paragraphs = []
    sources = []
    for item in statements:
        original = next((row for row in item.get("research", []) if row["kind"] == "primary"), None)
        copy = statement_copy(item)
        if original:
            paragraphs.append(f"{original['label']}在原文中写道，{original['text']}")
            sources.append(original)
        elif copy:
            paragraphs.append(copy)
            sources.append({"label": item["source"], "url": item["url"]})
        if len(paragraphs) == 2:
            break

    for discussion in discussions:
        research = discussion.get("research", [])
        comments = [row for row in research if row["kind"] == "comment"]
        primary = next((row for row in research if row["kind"] == "primary"), None)
        if not comments or not (paragraphs or primary):
            continue
        paragraphs.append(f"Hacker News 上有参与者提出：{comments[0]['text']}")
        if len(comments) > 1:
            paragraphs.append(f"另一位参与者的看法是：{comments[1]['text']}")
        sources.extend(comments[:2])
        if primary and not statements:
            paragraphs.append(f"讨论所引用的{primary['label']}原文提到，{primary['text']}")
            sources.append(primary)
        sources.append({"label": "Hacker News 讨论串", "url": discussion["url"]})
        break

    if not paragraphs:
        return None
    regions = list(dict.fromkeys(item["region"] for item in trends))
    if regions:
        paragraphs.append(f"同一话题也进入了{'、'.join(regions)}的搜索热榜。")
    sources.extend({"label": f"{item['region']}搜索热榜", "url": item["url"]} for item in trends[:2])
    if discussions and not statements:
        title = f"社区讨论聚焦{title.replace('撤军', '停止提供服务')}"
    if "例行记者会" in title and statements:
        title = f"{statements[0]['source']}记者会发言"
    return {
        "title": title, "paragraphs": list(dict.fromkeys(paragraphs)),
        "sources": [{"label": row["label"], "url": row["url"]} for row in evidence_sources(sources)[:6]],
        "relatedNews": [],
    }


def add_reading_aids(report, media, editions):
    shown = set()
    if report["sections"] and media:
        entries = {entry["term"]: entry for entry in media["glossary"]}
        for edition in editions:
            for story in edition["stories"]:
                for entry in story.get("glossary", []):
                    if entry.get("term") and entry.get("url"):
                        entries.setdefault(entry["term"], entry)
        body = "\n".join(paragraph for section in report["sections"] for paragraph in section["paragraphs"])
        report["glossary"] = [
            {key: entry[key] for key in ("term", "url", "aliases") if key in entry}
            for entry in entries.values()
            if any(term and term in body for term in [entry["term"], *(entry.get("aliases") or [])])
        ]
        for section in report["sections"]:
            title = report["headline"] if len(report["sections"]) == 1 else section["title"]
            text = " ".join([title, *section["paragraphs"]]).casefold()
            current = section.get("photo")
            if current and current["kind"] != "editorial-illustration":
                shown.add(current["url"])
                continue
            for reference in media["photos"]:
                photo = reference["photo"]
                if photo["url"] not in shown and any(word.casefold() in text for word in reference["match"]):
                    section["photo"] = photo
                    shown.add(photo["url"])
                    break


def make_report(data, previous, items, editions, media=None):
    end = utc(data["checkedAt"])
    archive = list(news_topics(editions, end))
    readable = [item for item in items if usable_chinese(item.get("titleZh", ""))]
    candidates = []
    excluded = 0
    for group in cluster(readable):
        if overlaps_news(group, archive):
            excluded += 1
            continue
        article = summarize(group, [])
        section = topic_section(group, article["title"])
        if section:
            photo = None
            for item in group:
                photo = reusable_photo(photo, item.get("photo"))
            if photo:
                section["photo"] = photo
            statements = [item for item in group if item["kind"] in STATEMENT_KINDS]
            has_original = any(row["kind"] == "primary" for item in group for row in item.get("research", []))
            score = (bool(statements), has_original, len({item["source"] for item in statements}), utc(article["time"]))
            candidates.append((score, editorial_desk(group), not statements, section))
    candidates.sort(key=lambda value: value[0], reverse=True)

    selected = []
    covered_titles = set()
    covered_desks = set()
    community_selected = False
    for _, desk, community_only, section in candidates:
        if desk in covered_desks or section["title"] in covered_titles or (community_only and community_selected):
            continue
        selected.append(section)
        community_selected |= community_only
        covered_titles.add(section["title"])
        covered_desks.add(desk)
        if len(selected) == MAX_SECTIONS:
            break

    counts = Counter(item["kind"] for item in items)
    availability = Counter(source["status"] for source in data["sources"].values())
    report = {
        "schema": REPORT_SCHEMA, "id": hour_id(end),
        "windowStart": window_start(data, previous).isoformat(timespec="seconds"), "windowEnd": data["checkedAt"],
        "observedIds": list(dict.fromkeys([*(previous["observedIds"][-150:] if previous else []),
                                          *(item["id"] for item in items)])),
        "coverage": {
            "statements": sum(counts[kind] for kind in STATEMENT_KINDS),
            "trends": counts[TREND], "discussions": counts[DISCUSSION],
            "sourcesRead": availability["ok"], "sourcesTotal": len(data["sources"]),
            "unavailable": [source["name"] for source in data["sources"].values() if source["status"] != "ok"],
            "followUps": sum(len(item.get("research", [])) for item in items),
            "excludedNewsTopics": excluded,
        },
        "photo": None, "sections": [],
        "headline": "本时段暂无可单独收录的公开发言或讨论",
        "summary": "本时段检查了公开发言、区域热搜和社区讨论，并与《全球新闻》已刊内容比对。",
    }
    if selected:
        headline = selected[0]["title"]
        if len(selected) > 1:
            summary = "本期还关注" + "、".join(f"「{section['title']}」" for section in selected[1:]) + "。"
        else:
            summary = selected[0]["paragraphs"][0]
            selected[0]["title"] = "原文与细节"
        report.update(headline=headline, summary=summary, sections=selected)
        add_reading_aids(report, media, editions)
    return report


def load_news(content: Path):
    baseline = content / "baseline"
    editions = json.loads((baseline / "news-data.json").read_text(encoding="utf-8"))["editions"]
    editions.extend(json.loads(path.read_text(encoding="utf-8")) for path in (content / "editions").glob("*.json"))
    return editions


def prepare_reports(directory, output):
    entries = []
    for path in reports(directory):
        report = read_report(path)
        if not report["sections"]:
            continue
        del report["observedIds"]
        entries.append(report)
    output.write_text(json.dumps({"schema": ARCHIVE_SCHEMA, "reports": entries}, ensure_ascii=False,
                                 separators=(",", ":")), encoding="utf-8")
