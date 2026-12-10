"""Freeze one sourced Chinese Global Voices article per Beijing clock hour."""
from collections import Counter
from datetime import timedelta
import json
from pathlib import Path
import re

if __package__:
    from .voices_topics import DISCUSSION, STATEMENT_KINDS, TREND, archive_index, cluster, link_key, summarize, utc
    from .voices_zh import usable_chinese
else:
    from voices_topics import DISCUSSION, STATEMENT_KINDS, TREND, archive_index, cluster, link_key, summarize, utc
    from voices_zh import usable_chinese

REPORT_SCHEMA = "GLOBAL_VOICE_REPORT_V1"
ARCHIVE_SCHEMA = "GLOBAL_VOICE_REPORTS_V1"
ID_FORMAT = re.compile(r"voices-\d{8}t\d{2}z")
MAX_REPORTS = 72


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


def topic_section(group, article):
    statements = [item for item in group if item["kind"] in STATEMENT_KINDS]
    trends = [item for item in group if item["kind"] == TREND]
    discussions = [item for item in group if item["kind"] == DISCUSSION]
    researched = [finding for item in group for finding in item.get("research", [])]
    documents = [row for row in researched if row["kind"] in {"primary", "reporting"}]
    comments = [row for row in researched if row["kind"] == "comment"]
    story = article["relatedNews"]
    sources = []
    paragraphs = []
    if story:
        paragraphs.append(article["summary"])
        for part in article["brief"][:2]:
            if part["title"] != "这个话题在哪里受到关注":
                paragraphs.extend(part["paragraphs"][:1])
                sources.extend(part["sources"])
        context = next((part for part in article["brief"] if part["title"] in {"可能影响", "接下来关注", "为什么值得关注"}), None)
        if context:
            paragraphs.append(context["paragraphs"][0])
            sources.extend(context["sources"])
    else:
        for item in statements:
            copy = statement_copy(item)
            if copy and len(paragraphs) < 2:
                paragraphs.append(copy)
                sources.append({"label": item["source"], "url": item["url"]})
    primary = [row for row in documents if row["kind"] == "primary"]
    supporting = [row for row in documents if row["kind"] == "reporting"]
    if not story:
        for finding in primary[:1]:
            if not any(finding["text"] in paragraph for paragraph in paragraphs):
                paragraphs.append(f"{finding['label']}的公开资料提到，{finding['text']}")
                sources.append(finding)
        if len({row["label"] for row in supporting}) >= 2:
            for finding in supporting[:2]:
                paragraphs.append(f"据{finding['label']}报道，{finding['text']}")
                sources.append(finding)
    if comments and (story or statements or documents):
        finding = comments[0]
        paragraphs.append(f"Hacker News 上有一位参与者这样描述自己的看法：{finding['text']}")
        sources.append(finding)

    if not paragraphs:
        return None
    regions = list(dict.fromkeys(item["region"] for item in trends))
    if regions:
        paragraphs.append(f"同一话题也进入了{'、'.join(regions)}的搜索热榜。")
    for item in [*trends[:2], *discussions[:1]]:
        label = f"{item['region']}搜索热榜" if item["kind"] == TREND else "Hacker News 讨论串"
        sources.append({"label": label, "url": item["url"]})
    if story:
        sources.extend(article["sources"][:5])
    title = article["title"]
    if not story and discussions and not statements:
        title = title.replace("撤军", "停止提供服务")
        title = f"社区讨论聚焦{title}"
    if not story and "例行记者会" in title and statements:
        title = f"{statements[0]['source']}发布的最新消息"
    return {
        "title": title, "paragraphs": list(dict.fromkeys(paragraphs)),
        "sources": [{"label": row["label"], "url": row["url"]} for row in evidence_sources(sources)[:6]],
        "relatedNews": story[:1],
    }


def make_report(data, previous, items, editions, photos=()):
    end = utc(data["checkedAt"])
    archive = archive_index([row for row in editions if utc(row["windowEnd"]) <= end], end, photos)
    readable = [item for item in items if usable_chinese(item.get("titleZh", ""))]
    candidates = []
    for group in cluster(readable):
        article = summarize(group, archive)
        section = topic_section(group, article)
        if section:
            score = (bool(article["brief"]), bool(article["relatedNews"]),
                     any(item["kind"] in STATEMENT_KINDS for item in group),
                     len({item["kind"] for item in group}), utc(article["time"]))
            candidates.append((score, article, section))
    candidates.sort(key=lambda value: value[0], reverse=True)

    selected = []
    covered = set()
    primary_documents = set()
    for entry in candidates:
        _, article, section = entry
        first_source = section["sources"][0]["label"] if section["sources"] else ""
        identity = article["relatedNews"][0]["story"] if article["relatedNews"] else article["title"]
        if identity not in covered and (article["relatedNews"] or first_source not in primary_documents):
            selected.append(entry)
            covered.add(identity)
            primary_documents.add(first_source)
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
        },
        "photo": None, "sections": [],
        "headline": "本时段未核实到值得写入综述的新进展",
        "summary": "本时段检查了公开发言、区域热搜和社区讨论。暂时只有零散线索，或现有材料不足以确认变化。",
    }
    if selected:
        _, lead, main = selected[0]
        report.update(headline=main["title"], summary=main["paragraphs"][0], photo=lead["photo"],
                      sections=[section for _, _, section in selected])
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
    photo_rows = json.loads((baseline / "news-photo-additions.json").read_text(encoding="utf-8"))["photos"]
    photo_rows.extend(json.loads(path.read_text(encoding="utf-8")) for path in (content / "additions" / "photo").glob("*/*.json"))
    return editions, photo_rows


def prepare_reports(directory, output):
    entries = []
    for path in reports(directory)[:MAX_REPORTS]:
        report = read_report(path)
        del report["observedIds"]
        entries.append(report)
    output.write_text(json.dumps({"schema": ARCHIVE_SCHEMA, "reports": entries}, ensure_ascii=False,
                                 separators=(",", ":")), encoding="utf-8")
