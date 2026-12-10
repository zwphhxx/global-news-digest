"""Freeze one sourced Chinese Global Voices article per Beijing clock hour."""
from collections import Counter
from datetime import timedelta
import json
from pathlib import Path
import re

if __package__:
    from .voices_topics import DISCUSSION, STATEMENT_KINDS, TREND, cluster, documents, likeness, link_key, summarize, terms, utc
    from .voices_zh import usable_chinese
else:
    from voices_topics import DISCUSSION, STATEMENT_KINDS, TREND, cluster, documents, likeness, link_key, summarize, terms, utc
    from voices_zh import usable_chinese

REPORT_SCHEMA = "GLOBAL_VOICE_REPORT_V1"
ARCHIVE_SCHEMA = "GLOBAL_VOICE_REPORTS_V1"
ID_FORMAT = re.compile(r"voices-\d{8}t\d{2}z")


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
        copy = statement_copy(item)
        if copy:
            paragraphs.append(copy)
            sources.append({"label": item["source"], "url": item["url"]})
        else:
            original = next((row for row in item.get("research", []) if row["kind"] == "primary"), None)
            if original:
                paragraphs.append(f"{original['label']}在公开原文中表示，{original['text']}")
                sources.append(original)
        if len(paragraphs) == 2:
            break

    for discussion in discussions:
        research = discussion.get("research", [])
        comments = [row for row in research if row["kind"] == "comment"]
        primary = next((row for row in research if row["kind"] == "primary"), None)
        if not comments or not (paragraphs or primary or len(comments) >= 2):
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


def make_report(data, previous, items, editions):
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
            score = (len(section["paragraphs"]), len({item["kind"] for item in group}), utc(article["time"]))
            candidates.append((score, section))
    candidates.sort(key=lambda value: value[0], reverse=True)

    selected = []
    covered = set()
    for _, section in candidates:
        if section["title"] not in covered:
            selected.append(section)
            covered.add(section["title"])
        if len(selected) == 3:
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
        main = selected[0]
        report.update(headline=main["title"], summary=main["paragraphs"][0], sections=selected)
        # The lead paragraph serves as the introduction and appears only once.
        lead_paragraphs = main["paragraphs"][1:]
        if lead_paragraphs:
            main.update(title="焦点进展", paragraphs=lead_paragraphs)
        else:
            main.update(title="焦点来源", paragraphs=[])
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
        del report["observedIds"]
        entries.append(report)
    output.write_text(json.dumps({"schema": ARCHIVE_SCHEMA, "reports": entries}, ensure_ascii=False,
                                 separators=(",", ":")), encoding="utf-8")
