"""Freeze one sourced Chinese Global Voices article per Beijing clock hour."""
from collections import Counter
from datetime import timedelta
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

if __package__:
    from .voices_topics import DISCUSSION, STATEMENT_KINDS, TREND, cluster, documents, likeness, link_key, reusable_photo, summarize, terms, utc
    from .voices_zh import usable_chinese
    from .voice_enrichment import apply_enrichment
    from .editorial_rules import VERSION, evidence_key, text_issues
else:
    from voices_topics import DISCUSSION, STATEMENT_KINDS, TREND, cluster, documents, likeness, link_key, reusable_photo, summarize, terms, utc
    from voices_zh import usable_chinese
    from voice_enrichment import apply_enrichment
    from editorial_rules import VERSION, evidence_key, text_issues

REPORT_SCHEMA = "GLOBAL_VOICE_REPORT_V1"
ARCHIVE_SCHEMA = "GLOBAL_VOICE_REPORTS_V1"
ID_FORMAT = re.compile(r"voices-\d{8}t\d{2}z")
MAX_SECTIONS = 5
MAX_SEARCH_TOPICS = 2
LOW_VALUE_SEARCH = re.compile(r"星座|星象运势|生肖运势|horoscop|rashifal|astrolog|राशिफल", re.I)
SELECTION_VERSION = 3
GENERIC_SEARCHES = {
    "bbc news", "breaking news", "cnn", "google", "latest news", "news", "sky news", "sky news uk",
    "weather", "today news", "bbc 新闻", "天空新闻", "天空新闻uk", "突发新闻", "新闻", "天气", "今日新闻",
}
DESK_KEYWORDS = (
    ("sports", r"\bNBA\b|\bNFL\b|\bvs\.?\b|英超|欧冠|板球|拳赛|拳手|联赛|俱乐部|主场|客场|赛前|赛况|对阵|阵容|进球|球迷|活塞|公鹿|暴龙|尼克斯|阿贾克斯|sports|cricket|football"),
    ("entertainment", r"电子游戏|动作游戏|年度游戏|情景喜剧|预告片|歌手|演唱会|影视|电影|电视剧|\bTGA\b|\bfilm\b|\bgaming\b|\bsitcom\b"),
    ("economy", r"央行|通胀|通货膨胀|利率|银行业|失业率|生产总值|关税|货币政策|central bank|inflation|tariff|interest rate"),
    ("health", r"疫苗|卫生|疾病|医疗|传染|病患|公共健康|营养|vaccine|outbreak|public health|nutrition"),
    ("environment", r"气候|厄尔尼诺|减排|生物多样性|野火|洪灾|海洋酸化|climate|wildfire|biodiversity"),
    ("society", r"人权|教育|劳工|移民|难民|残疾|无障碍|文化遗产|选举|human rights|disabilit|education|refugee|heritage"),
    ("science", r"科研|航天|火星|卫星|天文|spaceflight|astronom|satellite|scientist"),
    ("technology", r"半导体|数据库|人工智能|互联网|开源|\bAI\b|\bDNS\b|database|software|open source"),
    ("world", r"外交|停火|制裁|人道援助|跨境|铁路|ceasefire|diplomac|sanctions|railway|rail link"),
)
RECREATION_DESKS = {"sports", "entertainment"}
GAMES_MEDIA = {
    "automaton-media.com", "dlcompare.com", "gamebiz.jp", "gamesbeat.com", "gematsu.com",
    "ign.com", "insider-gaming.com", "kotaku.com", "pcgamer.com",
}
MAINLAND_PUBLIC_INTEREST = re.compile(
    r"买房|房贷|公积金|房地产|工作|就业|工资|失业|养老|医保|社保|教育|学校|校长|粮食|农民|"
    r"橡胶|产业|高考|医疗|洪灾|交通|春运|消费|监管|证监会|交易所|经济工作会议|股市|资本市场"
)


def editorial_desk(group):
    leads = [item for item in group if item["kind"] in STATEMENT_KINDS]
    discussions = [item for item in group if item["kind"] == DISCUSSION]
    for item in leads:
        desk = item.get("desk")
        if desk and desk != "world":
            return desk
    for item in leads or discussions or group:
        title = item.get("titleZh") or item.get("title", "")
        if item["kind"] == TREND:
            references = item.get("related", [])
            if any((urlsplit(reference["url"]).hostname or "").removeprefix("www.") in GAMES_MEDIA
                   for reference in references):
                return "entertainment"
            title += " " + (item.get("trendQuery") or "") + " " + " ".join(
                reference.get("titleZh", "") for reference in references)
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


def new_items(data, previous=None, *, include_recent=False, expand=False):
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
            if include_recent:
                lookback = {DISCUSSION: 6, **dict.fromkeys(STATEMENT_KINDS, 12)}.get(item["kind"])
                if lookback and end - timedelta(hours=lookback * (2 if expand else 1)) < published <= end:
                    items[item["id"]] = item
                    continue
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


def trend_context(trends):
    """Summarize the search feed's linked headlines without reading the linked articles."""
    summaries = []
    for item in trends:
        for index, row in enumerate(item.get("related", [])):
            headline = row.get("titleZh", "")
            if not headline and index == 0:
                old_summary = item.get("summaryZh", "")
                if old_summary.startswith("延伸报道："):
                    headline = old_summary.removeprefix("延伸报道：")
            headline = headline.strip().rstrip("。！？.")
            url = row.get("url", "")
            parts = urlsplit(url)
            if (12 <= len(headline) <= 112 and usable_chinese(headline) and parts.scheme == "https"
                and parts.hostname and not parts.username and not parts.password):
                if any(headline == known for known, _ in summaries):
                    continue
                summaries.append((headline, {"label": f"相关报道 · {parts.hostname.removeprefix('www.')}", "url": url}))
            if len(summaries) == 2:
                return summaries
    return summaries


def lead_key(item):
    """Compare the observed source, time and copy, not just the reused URL."""
    return evidence_key((link_key(item["url"]), item["time"], item.get("trendQuery") or item.get("titleZh"),
                         item.get("summaryZh")))


def observed_trend(item):
    return {
        "platform": item["source"], "region": item["region"], "url": item["url"],
        "query": item.get("trendQuery") or item.get("title") or item["titleZh"],
        "observedAt" if item.get("observedOnly") else "rankTimestamp": item["time"],
    }


def trend_section(group):
    trends = [item for item in group if item["kind"] == TREND and item.get("region")]
    if not trends:
        return None
    regions = list(dict.fromkeys(item["region"] for item in trends))
    names = []
    for item in trends:
        original = (item.get("trendQuery") or item.get("title") or "").strip()
        localized = item.get("titleZh", "").strip()
        name = localized if usable_chinese(localized) and not text_issues(localized, []) else original
        if name and len(name) <= 120 and name.casefold() not in GENERIC_SEARCHES and original.casefold() not in GENERIC_SEARCHES:
            names.append(name)
    if not names:
        return None
    title = Counter(names).most_common(1)[0][0]
    context = trend_context(trends)
    detailed_query = len(title) >= 10 and len(terms(title)) >= 5
    if len(regions) == 1 and not context and not detailed_query:
        return None
    mainland = any(item["source"] == "百度热搜" for item in trends)
    paragraphs = [f"{'、'.join(regions)}的搜索热榜出现了与「{title}」有关的搜索。"]
    if mainland:
        paragraphs = [f"「{title}」出现在百度热搜榜上。"]
        other_regions = [region for region in regions if region != "中国大陆"]
        if other_regions:
            paragraphs.append(f"同一话题也在{'、'.join(other_regions)}的搜索榜出现。")
    if context:
        headlines = "、".join(f"「{headline}」" for headline, _ in context)
        paragraphs.append(f"热榜附带报道的标题涉及{headlines}。")
    sources = [trend_reference(item) for item in trends]
    sources.extend(reference for _, reference in context)
    return {
        "kind": "trend", "title": f"热搜｜{title}", "paragraphs": paragraphs,
        "sources": evidence_sources(sources)[:8], "relatedNews": [],
        "searchObservations": [observed_trend(item) for item in trends],
        "evidenceKeys": [lead_key(item) for item in trends],
    }


def trend_reference(item):
    label = "百度热搜 · 中国大陆" if item["source"] == "百度热搜" else f"{item['region']}搜索热榜"
    return {"label": label, "url": item["url"]}


def topic_section(group, title, *, include_statements=True):
    statements = [item for item in group if include_statements and item["kind"] in STATEMENT_KINDS]
    trends = [item for item in group if item["kind"] == TREND]
    discussions = [item for item in group if item["kind"] == DISCUSSION]
    paragraphs = []
    sources = []
    public_statements = []
    community = None
    for item in statements:
        original = next((row for row in item.get("research", []) if row["kind"] == "primary"), None)
        copy = statement_copy(item)
        if original:
            paragraphs.append(f"{original['label']}在原文中写道，{original['text']}")
            sources.append(original)
        elif copy:
            paragraphs.append(copy)
            paragraphs.extend(item.get("statementDetails", ()))
            sources.append({"label": item["source"], "url": item["url"]})
        if original or copy:
            public_statements.append({"key": lead_key(item), "actor": item["titleZh"] if item["kind"] == "本人公开帖" else item["source"],
                                      "url": (original or item)["url"], "sourcePublishedAt": item["time"]})
        if len(paragraphs) >= 2:
            break

    if not paragraphs:
        statements = []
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
        community = {"threadUrl": discussion["url"], "key": lead_key(discussion),
                     "comments": [{key: row[key] for key in ("url", "actor") if key in row} for row in comments[:2]]}
        if primary:
            community["originalUrl"] = primary["url"]
        break

    if not paragraphs:
        return None
    regions = list(dict.fromkeys(item["region"] for item in trends))
    if regions:
        paragraphs.append(f"同一话题也进入了{'、'.join(regions)}的搜索热榜。")
    sources.extend(trend_reference(item) for item in trends[:2])
    if discussions and not statements:
        title = f"社区讨论聚焦{title.replace('撤军', '停止提供服务')}"
    if "例行记者会" in title and statements:
        title = f"{statements[0]['source']}记者会发言"
    if text_issues(title, list(dict.fromkeys(paragraphs))):
        return None
    evidence_keys = [row["key"] for row in public_statements]
    if community:
        evidence_keys.append(community["key"])
    statistics = any(item["source"] == "国家统计局" and item.get("statementDetails") for item in statements)
    return {
        "kind": "statement" if statements else "discussion",
        **({"homepagePriority": 2} if statistics else {}),
        "title": title, "paragraphs": list(dict.fromkeys(paragraphs)),
        "sources": [{"label": row["label"], "url": row["url"]} for row in evidence_sources(sources)[:6]],
        "relatedNews": [], "evidenceKeys": evidence_keys, "publicStatements": public_statements,
        "searchObservations": [observed_trend(item) for item in trends],
        **({"discussionEvidence": community} if community else {}),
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
        body = "\n".join(text for section in report["sections"]
                         for text in [*section["paragraphs"], section.get("trendContext", {}).get("text", "")])
        report["glossary"] = [
            {key: entry[key] for key in ("term", "url", "aliases", "definition") if key in entry}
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


def make_report(data, previous, items, editions, media=None, recent_titles=(), *, shortlist=False):
    end = utc(data["checkedAt"])
    archive = list(news_topics(editions, end))
    readable = [item for item in items if usable_chinese(item.get("titleZh", ""))]
    candidates = []
    searches = []
    excluded = 0
    for group in cluster(readable):
        duplicate = overlaps_news(group, archive)
        if duplicate:
            excluded += 1
        article = summarize(group, [])
        section = topic_section(group, article["title"], include_statements=not duplicate)
        if section:
            photo = None
            for item in group:
                photo = reusable_photo(photo, item.get("photo"))
            if photo:
                section["photo"] = photo
            statements = [item for item in group if section["kind"] == "statement" and item["kind"] in STATEMENT_KINDS]
            has_original = any(row["kind"] == "primary" for item in group for row in item.get("research", []))
            score = (bool(statements), has_original, len({item["source"] for item in statements}), utc(article["time"]))
            candidates.append((score, editorial_desk(group), not statements, section))
            continue
        section = trend_section(group)
        if section:
            desk = editorial_desk(group)
            text = " ".join(f"{item.get('titleZh', '')} {item.get('trendQuery', '')}" for item in group)
            if LOW_VALUE_SEARCH.search(text) or (desk in RECREATION_DESKS and any(
                section["title"] == title or likeness(terms(section["title"]), terms(title)) for title in recent_titles
            )):
                continue
            regions = {item["region"] for item in group if item["kind"] == TREND and item.get("region")}
            mainland_interest = any(item["source"] == "百度热搜" and MAINLAND_PUBLIC_INTEREST.search(item["titleZh"])
                                    for item in group)
            searches.append((desk, regions, utc(article["time"]), section, mainland_interest))
    candidates.sort(key=lambda value: value[0], reverse=True)

    selected = []
    covered_titles = set()
    covered_desks = set()
    community = next((section for _, _, is_community, section in candidates if is_community), None)
    verified_limit = 8 if shortlist else MAX_SECTIONS - bool(searches) - bool(community)
    for _, desk, community_only, section in candidates:
        if community_only or desk in covered_desks or section["title"] in covered_titles:
            continue
        selected.append(section)
        covered_titles.add(section["title"])
        covered_desks.add(desk)
        if len(selected) == verified_limit:
            break
    if community and community["title"] not in covered_titles:
        selected.append(community)
        covered_titles.add(community["title"])

    highlighted_regions = set()
    trend_count = sum(section["kind"] == "trend" for section in selected)
    while searches and len(selected) < (20 if shortlist else MAX_SECTIONS) and (
            shortlist or trend_count < MAX_SEARCH_TOPICS):
        best = max(searches, key=lambda entry: (
            entry[0] not in RECREATION_DESKS, entry[4] and "中国大陆" not in highlighted_regions,
            len(entry[1]) > 1, len(entry[1] - highlighted_regions), entry[0] not in covered_desks,
            len(entry[3]["paragraphs"]), entry[2],
        ))
        searches.remove(best)
        desk, regions, _, section, _ = best
        if section["title"] in covered_titles or (desk in RECREATION_DESKS and covered_desks & RECREATION_DESKS):
            continue
        selected.append(section)
        covered_titles.add(section["title"])
        covered_desks.add(desk)
        highlighted_regions.update(regions)
        trend_count += 1

    counts = Counter(item["kind"] for item in items)
    availability = Counter(source["status"] for source in data["sources"].values())
    report = {
        "schema": REPORT_SCHEMA, "id": hour_id(end), "editorialRulesVersion": VERSION,
        "windowStart": window_start(data, previous).isoformat(timespec="seconds"), "windowEnd": data["checkedAt"],
        "observedIds": list(dict.fromkeys([*(previous["observedIds"][-150:] if previous else []),
                                          *(item["id"] for item in items)])),
        "coverage": {
            "selectionVersion": 4 if shortlist else SELECTION_VERSION,
            "statements": sum(counts[kind] for kind in STATEMENT_KINDS),
            "trends": counts[TREND], "discussions": counts[DISCUSSION],
            "sourcesRead": availability["ok"], "sourcesTotal": len(data["sources"]),
            "unavailable": [source["name"] for source in data["sources"].values() if source["status"] != "ok"],
            "sourceChecks": {
                key: {"status": "observed" if row["status"] == "ok" else "unavailable",
                      "observedAt": row.get("updatedAt"), "candidates": len(row["items"]) if row["status"] == "ok" else None}
                for key, row in data["sources"].items()
            },
            "followUps": sum(len(item.get("research", [])) for item in items),
            "excludedNewsTopics": excluded,
        },
        "photo": None, "sections": [],
        "headline": "本时段暂无可收录的话题",
        "summary": "本时段暂无可刊发内容。",
    }
    mainland = {"trends-baidu", "nbs", "sse"}
    report["coverage"]["mainlandSources"] = {
        source["name"]: {"status": source["status"], "items": len(source["items"]) if source["status"] == "ok" else 0}
        for key, source in data["sources"].items() if key in mainland
    }
    if selected:
        headline = selected[0]["title"]
        if len(selected) > 1:
            summary = "本期还关注" + "、".join(f"「{section['title']}」" for section in selected[1:]) + "。"
        else:
            summary = selected[0]["paragraphs"][0]
            selected[0]["title"] = "地区搜索关注" if selected[0].get("kind") == "trend" else "原文与细节"
        report.update(headline=headline, summary=summary, sections=selected)
        add_reading_aids(report, media, editions)
    return report


def load_news(content: Path):
    baseline = content / "baseline"
    editions = json.loads((baseline / "news-data.json").read_text(encoding="utf-8"))["editions"]
    editions.extend(json.loads(path.read_text(encoding="utf-8")) for path in (content / "editions").glob("*.json"))
    return editions


def prepare_reports(directory, output, additions=None):
    catalog = directory / "visual-references.json"
    definitions = {}
    if catalog.is_file():
        definitions = {
            entry["term"]: entry
            for entry in json.loads(catalog.read_text(encoding="utf-8"))["glossary"]
            if entry.get("definition")
        }
    entries = []
    for path in reports(directory):
        report = read_report(path)
        apply_enrichment(report, additions)
        del report["observedIds"]
        for entry in report.get("glossary", []):
            if not entry.get("definition") and entry["term"] in definitions:
                definition = definitions[entry["term"]]
                entry.update(definition=definition["definition"], url=definition["url"])
        entries.append(report)
    output.write_text(json.dumps({"schema": ARCHIVE_SCHEMA, "reports": entries}, ensure_ascii=False,
                                 separators=(",", ":")), encoding="utf-8")
