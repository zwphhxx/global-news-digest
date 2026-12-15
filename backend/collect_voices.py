"""Collect public source metadata for the hourly Global Voices reader."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import gzip
from html import unescape
import json
import os
from pathlib import Path
import re
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree
if __package__:
    from .verified_voices import supplement
    from .content_items import freeze_voice_identities
    from .voice_enrichment import enrich_frozen
    from .voices_zh import chinese_translator, localize
    from .voices_research import complete_sentences, enrich_trends, priority_voice, research
    from .voices_report import add_reading_aids, hour_id, lead_key, load_news, make_report, new_items, read_report, reports
    from .voices_topics import terms
else:
    from verified_voices import supplement
    from content_items import freeze_voice_identities
    from voice_enrichment import enrich_frozen
    from voices_zh import chinese_translator, localize
    from voices_research import complete_sentences, enrich_trends, priority_voice, research
    from voices_report import add_reading_aids, hour_id, lead_key, load_news, make_report, new_items, read_report, reports
    from voices_topics import terms

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 2_000_000
REGIONS = {
    "US": "美国", "GB": "英国", "JP": "日本", "IN": "印度", "BR": "巴西", "HK": "香港", "TW": "台湾",
    "DE": "德国", "FR": "法国", "KR": "韩国", "MX": "墨西哥", "CA": "加拿大",
    "SG": "新加坡", "ZA": "南非", "AU": "澳大利亚",
}
OFFICIAL = {
    "un-sg": ("联合国秘书长", "https://www.un.org/sg/en/rss.xml", "world"),
    "google": ("Google 官方博客", "https://blog.google/rss/", "technology"),
    "openai": ("OpenAI", "https://openai.com/news/rss.xml", "technology"),
    "fed": ("美联储", "https://www.federalreserve.gov/feeds/speeches.xml", "economy"),
    "fed-policy": ("美联储货币政策", "https://www.federalreserve.gov/feeds/press_monetary.xml", "economy"),
    "ecb": ("欧洲央行", "https://www.ecb.europa.eu/rss/press.html", "economy"),
    "boj": ("日本央行", "https://www.boj.or.jp/en/rss/whatsnew.xml", "economy"),
    "statcan": ("加拿大统计局", "https://www150.statcan.gc.ca/n1/rss/dai-quo/0-eng.atom", "economy"),
    "un-geneva": ("联合国日内瓦办事处", "https://www.ungeneva.org/news-media/press-releases-list/rss.xml", "world"),
    "eu": ("欧盟委员会", "https://ec.europa.eu/commission/presscorner/api/rss?language=en", "world"),
    "rbnz": ("新西兰储备银行", "https://www.rbnz.govt.nz/feeds/news", "economy"),
    "unevoc": ("联合国教科文组织职业教育中心", "https://connect.unevoc.unesco.org/unevoc_rss.xml", "society"),
    "noaa": ("美国国家海洋和大气管理局", "https://www.noaa.gov/rss.xml", "environment"),
    "nasa": ("NASA", "https://www.nasa.gov/news-release/feed/", "science"),
}
PROFILES = {
    "bruceandy.bsky.social": "Andy Bruce", "michaelstone.bsky.social": "Mike Stone",
    "pkrugman.bsky.social": "Paul Krugman",
}
MFA_URL = "https://www.fmprc.gov.cn/wjdt_674879/fyrbt_674889/index.shtml"
BAIDU_BOARD = "https://top.baidu.com/board?tab=realtime"
MAINLAND_OFFICIAL = {
    "nbs": ("国家统计局", "https://www.stats.gov.cn/sj/zxfb/", r"/sj/zxfb/\d{6}/t(\d{8})_\d+\.html", "trs_editor_view "),
    "sse": ("上海证券交易所", "https://www.sse.com.cn/aboutus/mediacenter/hotandd/",
            r"/aboutus/mediacenter/hotandd/c/c_(\d{8})_\d+\.shtml", 'class="allZoom"'),
}
HN_URL = "https://hacker-news.firebaseio.com/v0/"
NOW = datetime.now(timezone.utc)


def fetch(url):
    request = Request(url, headers={"User-Agent": "GlobalNewsDigest/1.0"})
    with urlopen(request, timeout=10) as response:
        payload = response.read(MAX_BYTES + 1)
        if len(payload) > MAX_BYTES:
            raise ValueError("Response exceeds size limit")
        if response.headers.get("Content-Encoding") == "gzip" or payload.startswith(b"\x1f\x8b"):
            payload = gzip.decompress(payload)
        if len(payload) > MAX_BYTES:
            raise ValueError("Response exceeds size limit")
        return payload


def clean(value):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", value or "")).split())


def safe_url(value):
    try:
        parsed = urlsplit(value or "")
        return value if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password else ""
    except ValueError:
        return ""


def date(value, *, epoch=False):
    if epoch:
        parsed = datetime.fromtimestamp(value, timezone.utc)
    else:
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            parsed = parsedate_to_datetime(value)
    if not parsed.tzinfo:
        raise ValueError("Missing timezone")
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def within_window(value):
    item_time = datetime.fromisoformat(value)
    return NOW - timedelta(hours=48) <= item_time <= NOW + timedelta(minutes=5)


def excerpt(text):
    words = text.split()
    if len(words) > 20:
        return " ".join(words[:20]).rstrip() + "…"
    return text[:117].rstrip() + "…" if len(text) > 120 else text


def statement_excerpt(url, key):
    hosts = {"mfa": "www.fmprc.gov.cn", "ecb": "www.ecb.europa.eu"}
    if key not in hosts or urlsplit(url).hostname != hosts[key]:
        return ""
    try:
        page = fetch(url).decode("utf-8", errors="replace")
    except (OSError, EOFError, ValueError):
        return ""
    start, stop = ('<main', '</main>') if key == "ecb" else ('trs_web">', '</div>')
    _, marker, rest = page.partition(start)
    if not marker:
        return ""
    content = rest.split(stop, 1)[0]
    for snippet in re.findall(r"<p\b[^>]*>(.*?)</p>", content, re.S | re.I):
        text = clean(snippet)
        if len(text) > 48 and not text.endswith("?") and not re.search(r"记者[：:]", text[:18]):
            return excerpt(text)
    return ""


def rss(url):
    root = ElementTree.fromstring(fetch(url))
    items = root.findall(".//item")
    if root.tag != "rss" or not root.findall("channel"):
        raise ValueError("Expected an RSS channel")
    return items


def official_entries(url):
    root = ElementTree.fromstring(fetch(url))
    if root.tag == "rss" and root.find("channel") is not None:
        for item in root.findall("channel/item")[:30]:
            yield (item.findtext("title"), item.findtext("link"), item.findtext("pubDate"),
                   item.findtext("description"))
        return
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    if root.tag != f"{{{ns['atom']}}}feed":
        raise ValueError("Expected an official RSS or Atom feed")
    for item in root.findall("atom:entry", ns)[:30]:
        link = next((node.get("href") for node in item.findall("atom:link", ns)
                     if node.get("rel", "alternate") == "alternate" and node.get("href")), "")
        published = item.findtext("atom:published", namespaces=ns) or item.findtext("atom:updated", namespaces=ns)
        yield (item.findtext("atom:title", namespaces=ns), urljoin(url, link) if link else "",
               published, item.findtext("atom:summary", namespaces=ns))


def official(name, url, key, desk):
    rows = []
    for title, link, published, description in official_entries(url):
        title, link = clean(title), safe_url(link)
        if not title or not link or not published:
            continue
        if key == "ecb" and not any(segment in link for segment in ("/press/key/", "/press/inter/", "/press/pressconf/")):
            continue
        if key == "boj" and not any(segment in link for segment in ("/koen/", "/kaiken/")):
            continue
        try:
            when = date(published)
        except (ValueError, TypeError):
            continue
        if not within_window(when):
            continue
        description = clean(description)
        rows.append({
            "id": link, "title": title, "url": link, "source": name,
            "time": when, "kind": "官方原文", "desk": desk,
            "excerpt": excerpt(description) or statement_excerpt(link, key),
        })
    return rows


def who_news():
    base = "https://www.who.int"
    query = urlencode({
        "sf_culture": "en", "$top": 24, "$orderby": "PublicationDateAndTime desc",
        "$select": "Title,ItemDefaultUrl,PublicationDateAndTime",
    })
    data = json.loads(fetch(f"{base}/api/news/newsitems?{query}"))
    entries = data["value"] if isinstance(data, dict) else data
    rows = []
    for item in entries:
        path = item.get("ItemDefaultUrl") or ""
        link = safe_url(urljoin(base, path))
        title = clean(item.get("Title"))
        published = item.get("PublicationDateAndTime")
        if not title or not published or not link.startswith(base + "/"):
            continue
        path = urlsplit(link).path
        if path.startswith("/item/"):
            link = base + "/news" + path
        elif not path.startswith("/news/item/"):
            continue
        try:
            when = date(published)
        except (ValueError, TypeError):
            continue
        if within_window(when):
            rows.append({
                "id": link, "title": title, "url": link, "source": "世界卫生组织",
                "time": when, "kind": "官方原文", "desk": "health",
            })
    return rows


def mfa():
    html = fetch(MFA_URL).decode("utf-8")
    links = re.findall(r'<a\b[^>]*href="(\./\d{6}/t\d{8}_\d+\.shtml)"[^>]*>([^<]+)</a>', html)
    if not links:
        raise ValueError("Press conference links not found")
    rows = []
    for path, label in links[:12]:
        matched = re.search(r"(\d{4}-\d{2}-\d{2})", label)
        if not matched:
            continue
        day = matched.group(1)
        published = date(day + "T00:00:00+08:00")
        if not within_window(published):
            continue
        link = urljoin(MFA_URL, path)
        rows.append({
            "id": link, "title": clean(label).split("（")[0], "url": link, "source": "中国外交部",
            "time": published, "day": day, "kind": "官方原文", "desk": "world", "excerpt": statement_excerpt(link, "mfa"),
        })
    return rows


def bluesky(handle, name):
    query = urlencode({"actor": handle, "limit": 12, "filter": "posts_no_replies"})
    data = json.loads(fetch("https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed?" + query))
    rows = []
    for entry in data["feed"]:
        post = entry["post"]
        if post["author"]["handle"] != handle or entry.get("reason"):
            continue
        rid = post["uri"].rsplit("/", 1)[-1]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", rid):
            continue
        published = date(post["record"]["createdAt"])
        body = clean(post["record"].get("text"))
        if len(body) < 100 and body.endswith(("?", "？")):
            continue
        if body and within_window(published):
            embed = post.get("embed", {}).get("external", {})
            external = safe_url(embed.get("uri"))
            rows.append({
                "id": post["uri"], "title": name, "url": f"https://bsky.app/profile/{handle}/post/{rid}",
                "source": "Bluesky", "time": published, "kind": "本人公开帖",
                "excerpt": excerpt(body),
                "related": [{"title": "", "url": external}] if external else [],
            })
    return rows


def trends(region):
    url = f"https://trends.google.com/trending/rss?geo={region}"
    rows = []
    for item in rss(url)[:15]:
        title = clean(item.findtext("title"))
        published = item.findtext("pubDate")
        if not title or not published:
            continue
        when = date(published)
        if not within_window(when):
            continue
        related = []
        for news in item.findall("{*}news_item")[:2]:
            headline = clean(news.findtext("{*}news_item_title"))
            link = safe_url(news.findtext("{*}news_item_url"))
            if headline and link:
                related.append({"title": headline, "url": link})
        query = urlencode({"geo": region, "q": title})
        rows.append({
            "id": f"trend:{region}:{title.casefold()}", "title": title,
            "url": f"https://trends.google.com/trending?{query}", "source": "Google Trends",
            "time": when, "kind": "地区搜索趋势", "region": REGIONS[region],
            "traffic": clean(item.findtext("{*}approx_traffic")), "related": related,
        })
    return rows


def baidu_trends():
    html = fetch(BAIDU_BOARD).decode("utf-8")
    match = re.search(r"<!--s-data:(.*?)-->", html, re.S)
    if not match:
        raise ValueError("Baidu ranking data not found")
    cards = json.loads(match[1])["data"]["cards"]
    ranking = next((card["content"] for card in cards if card["component"] == "rankList"), [])
    if not isinstance(ranking, list) or not ranking:
        raise ValueError("Baidu ranking list not found")
    rows = {}
    observed = NOW.isoformat(timespec="seconds")
    for row in ranking[:20]:
        title = clean(row.get("query") or row.get("word"))
        if row.get("isTop") or not title:
            continue
        identifier = "trend:baidu:" + title.casefold()
        rows.setdefault(identifier, {
            "id": identifier, "title": title, "url": "https://www.baidu.com/s?" + urlencode({"wd": title}),
            "source": "百度热搜", "time": observed, "observedOnly": True,
            "kind": "地区搜索趋势", "region": "中国大陆", "excerpt": excerpt(clean(row.get("desc"))),
        })
    return list(rows.values())


def mainland_official(name, index_url, path_pattern, body_marker):
    html = fetch(index_url).decode("utf-8")
    host = urlsplit(index_url).hostname
    rows = {}
    found_links = False
    for href, label in re.findall(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, re.S | re.I):
        link = safe_url(urljoin(index_url, href))
        parts = urlsplit(link)
        matched = re.fullmatch(path_pattern, parts.path)
        title = clean(label)
        if parts.hostname != host or not matched or not title or link in rows:
            continue
        found_links = True
        published_day = datetime.strptime(matched[1], "%Y%m%d").date().isoformat()
        published = date(published_day + "T00:00:00+08:00")
        if not within_window(published):
            continue
        try:
            article = fetch(link).decode("utf-8")
        except (OSError, EOFError, ValueError):
            continue
        meta = re.search(r'<meta\b[^>]*name="PubDate"\s+content="(\d{4}/\d{2}/\d{2}) (\d{2}:\d{2})"', article, re.I)
        if meta:
            published = date(meta[1].replace("/", "-") + "T" + meta[2] + ":00+08:00")
        if not within_window(published):
            continue
        body = article.partition(body_marker)[2].split("</div>", 1)[0]
        body = re.sub(r"<(?:style|script)\b[^>]*>.*?</(?:style|script)>", "", body, flags=re.S | re.I)
        snippets = (clean(p) for p in re.findall(r"<p\b[^>]*>(.*?)</p>", body, re.S | re.I)[:8])
        headline_terms = terms(title.replace("总产量", "产量"))
        sentences = list(complete_sentences(snippets))
        numbered = [text for text in sentences if re.match(r"^[一二三四五六七八九十]+、", text)][:3]
        candidates = numbered if len(numbered) > 1 else sentences
        ranked = sorted(candidates, key=lambda text: len(terms(text.replace("总产量", "产量")) & headline_terms),
                        reverse=True)
        if len(numbered) > 1:
            ranked = [re.sub(r"^[一二三四五六七八九十]+、\s*", "", text) for text in ranked]
        summary = ranked[0] if ranked else ""
        if not summary:
            continue
        rows[link] = {"id": link, "title": title, "url": link, "source": name, "time": published,
                      "kind": "官方原文", "desk": "economy", "region": "中国大陆", "excerpt": summary}
        if len(numbered) > 1:
            rows[link]["statementDetails"] = ranked[1:]
        if not meta:
            rows[link]["day"] = published_day
        if len(rows) == 4:
            break
    if not found_links:
        raise ValueError(f"{name} article links not found")
    return list(rows.values())


def hacker_news():
    ids = json.loads(fetch(HN_URL + "topstories.json"))[:30]

    def item(identifier):
        return json.loads(fetch(HN_URL + f"item/{int(identifier)}.json"))

    rows = []
    with ThreadPoolExecutor(max_workers=8) as workers:
        for post in workers.map(item, ids):
            if not post or post.get("type") != "story" or not post.get("title") or not post.get("time"):
                continue
            when = date(post["time"], epoch=True)
            if within_window(when):
                link = f"https://news.ycombinator.com/item?id={post['id']}"
                external = safe_url(post.get("url"))
                rows.append({
                    "id": link, "title": clean(post["title"]), "url": link,
                    "source": "Hacker News", "time": when, "kind": "社区讨论",
                    "comments": post.get("descendants", 0), "score": post.get("score", 0),
                    "related": [{"title": "", "url": external}] if external else [],
                })
    return rows


def collect(previous):
    configs = {
        **{key: (name, "voices", official, (name, url, key, desk)) for key, (name, url, desk) in OFFICIAL.items()},
        "mfa": ("中国外交部", "voices", mfa, ()),
        **{key: (args[0], "voices", mainland_official, args) for key, args in MAINLAND_OFFICIAL.items()},
        "trends-baidu": ("百度热搜 · 中国大陆", "topics", baidu_trends, ()),
        "who": ("世界卫生组织", "voices", who_news, ()),
        **{f"bsky-{handle}": (f"Bluesky · {name}", "voices", bluesky, (handle, name))
           for handle, name in PROFILES.items()},
        **{f"trends-{region}": (f"Google Trends · {name}", "topics", trends, (region,))
           for region, name in REGIONS.items()},
        "hn": ("Hacker News", "topics", hacker_news, ()),
    }

    def run(key, config):
        name, section, loader, args = config
        saved = previous.get("sources", {}).get(key, {})
        try:
            items = loader(*args)
        except (OSError, EOFError, ValueError, TypeError, KeyError, ElementTree.ParseError) as error:
            print(f"{key}: {type(error).__name__}: {error}")
            return key, {
                "name": name, "section": section, "status": "unavailable",
                "updatedAt": saved.get("updatedAt"),
                "items": [item for item in saved.get("items", []) if within_window(item["time"])],
            }
        return key, {"name": name, "section": section, "status": "ok", "updatedAt": NOW.isoformat(timespec="seconds"), "items": items}

    with ThreadPoolExecutor(max_workers=10) as worker:
        sources = dict(worker.map(lambda entry: run(*entry), configs.items()))
    print(" | ".join(f"{name}: {row['status']}/{len(row['items'])}" for name, row in sources.items()))
    return {"schema": "GLOBAL_VOICES_V1", "checkedAt": NOW.isoformat(timespec="seconds"), "sources": sources}


def fill_topic_photos(report, content):
    pending = [(index, section) for index, section in enumerate(report["sections"]) if not section.get("photo") and not section.get("sourceBrief")]
    if os.getenv("GND_VOICE_LIMITED") == "1":
        pending = [(index, section) for index, section in pending if priority_voice(section)][:1]
    if not pending:
        return
    secret = os.getenv("GND_OPENAI_API_KEY")
    if not secret:
        print(f"Voices images: {len(pending)} topics without images; shared image service is unavailable.")
        return
    from cloud_covers import PUBLISHER_HOSTS, render_covers
    from cloud_publish import request_openai

    jobs = []
    sections = {}
    for index, section in pending:
        story_id = f"topic-{index + 1}"
        research = section.get("trendContext", {})
        sources = list(dict.fromkeys(row["url"] for row in [*section["sources"], *research.get("sources", [])]))
        url = next((url for url in sources if urlsplit(url).netloc in PUBLISHER_HOSTS), sources[0] if sources else "")
        paragraphs = section["paragraphs"]
        jobs.append((0, report["id"], {
            "id": story_id, "title": section["title"], "url": url,
            "summary": paragraphs[0] if paragraphs else report["summary"],
            "update": " ".join(filter(None, [*paragraphs[1:], research.get("text")])),
            "photoCandidates": [{"sourceUrl": source} for source in sources],
        }))
        sections[story_id] = section

    def save(row):
        photo = row["photo"]
        sections[row["storyId"]]["photo"] = {**photo, "label": photo.get("alt") or photo.get("label")}

    existing = [section["photo"] for section in report["sections"] if section.get("photo")]
    render_covers(content, jobs, secret, request_openai, existing, save)
    print(f"Voices images: {sum(bool(section.get('photo')) for _, section in pending)}/{len(pending)} prepared.")


def due_hours(now, archive):
    current = now.replace(minute=0, second=0, microsecond=0)
    start = current - timedelta(hours=23)
    if archive:
        first = datetime.fromisoformat(min(row["windowEnd"] for row in archive.values()))
        first = first.replace(minute=0, second=0, microsecond=0)
        start = max(start, first + timedelta(hours=1))
    else:
        start = current
    return [end for offset in range((current - start) // timedelta(hours=1) + 1)
            if hour_id(end := start + timedelta(hours=offset)) not in archive]


def replay_snapshot(data, previous):
    sources = {}
    for key, source in data["sources"].items():
        saved = previous.get("sources", {}).get(key, {})
        items = {item["id"]: item for item in saved.get("items", [])
                 if saved.get("status") == "ok" and within_window(item["time"])}
        if source["status"] == "ok":
            items.update((item["id"], item) for item in source["items"])
        sources[key] = {**source, "items": list(items.values()),
                        "status": "ok" if items else source["status"]}
    return {**data, "sources": sources}


def limited_voice_research():
    """Share a single OpenAI supplement across all batches in this edition."""
    from cloud_publish import request_openai
    from desk_model import kimi_budget_exhausted, request_research
    available = True

    def research(endpoint, payload, secret, timeout):
        nonlocal available
        try:
            return request_research(endpoint, payload, None, min(timeout, 50))
        except (OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
            print(f"Voice Kimi search unavailable ({type(error).__name__})")
        if not available or not secret or kimi_budget_exhausted():
            return {"status": "incomplete"}
        scope = json.loads(payload["input"])
        reading = [row for row in scope["reading"] if row.get("editorialPriority")]
        if not reading:
            print("Voice OpenAI supplement skipped: no priority items")
            return {"status": "incomplete"}
        ids = {row["index"] for row in reading}
        remainder = {**scope, "reading": reading, "topics": [row for row in scope["topics"] if row["index"] in ids]}
        available = False
        print(f"Voice OpenAI supplement: {len(reading)} priority items, up to two tool calls")
        response = request_openai(endpoint, {**payload, "max_tool_calls": 2,
                                            "input": json.dumps(remainder, ensure_ascii=False)}, secret, timeout)
        # The prompt preserves batch-local indices, so regular evidence validation still applies.
        return response

    return research


def attach_trend_context(report, media, editions, research=None):
    secret = os.getenv("GND_OPENAI_API_KEY")
    if research is None and os.getenv("GND_VOICE_LIMITED") == "1":
        research = limited_voice_research()
    if (not secret and not research) or not report["sections"]:
        return 0
    from cloud_publish import request_openai
    from desk_model import request_research
    use_kimi = os.getenv("GND_RESEARCH_PROVIDER") == "kimi"
    research_call = research or (request_research if use_kimi else request_openai)

    try:
        count = enrich_trends(report, research_call, secret, os.getenv("GND_VOICES_SEARCH_MODEL") or "gpt-5.4-mini")
    except (OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        print(f"Voices web research unavailable: {error}")
        return 0
    if count:
        add_reading_aids(report, media, editions)
    print(f"Voices web research: {count} topics with source links.")
    return count


def keep_explained_topics(report):
    sections = report["sections"]
    retained = [section for section in sections if section.get("kind") != "trend" or section.get("trendContext")]
    if len(retained) == len(sections):
        return
    report["sections"] = retained
    if not retained:
        report["headline"] = "本时段暂无可收录的话题"
        report["summary"] = "本时段暂无可刊发内容。"
    else:
        if retained[0] is not sections[0]:
            report["headline"] = retained[0]["title"]
        if len(retained) == 1:
            report["summary"] = (retained[0].get("trendContext") or {}).get("text") or retained[0]["paragraphs"][0]
        else:
            topics = "、".join(f"「{section['title']}」" for section in retained[1:])
            report["summary"] = f"本期还关注{topics}。"


def verify_shortlist(report, media, editions, *, target=8):
    """Only commit independently qualified sections. Keep batch-local model indices."""
    candidates = report["sections"]
    accepted, titles, evidence = [], set(), set()
    examined = 0
    limited = os.getenv("GND_VOICE_LIMITED") == "1"
    research = limited_voice_research() if limited else None
    if limited:
        target = min(target, 4)
    review_count = min(len(candidates), 8) if limited else len(candidates)
    for offset in range(0, review_count, 4):
        batch = {**report, "sections": candidates[offset:offset+4]}
        original = batch["sections"][0]["title"]
        if len(candidates) > 1:
            batch["headline"] = original
        examined += len(batch["sections"])
        attach_trend_context(batch, media, editions, research)
        if len(batch["sections"]) == 1 and batch["sections"][0].get("trendContext"):
            batch["sections"][0]["title"] = batch["headline"]
        keep_explained_topics(batch)
        for row in batch["sections"]:
            keys = set(row.get("evidenceKeys", []))
            if row["title"] in titles or keys & evidence:
                continue
            titles.add(row["title"])
            evidence.update(keys)
            accepted.append(row)
            if len(accepted) >= target:
                break
        if len(accepted) >= target:
            break
    report["sections"] = accepted
    if not accepted:
        report.update(headline="本时段暂无可收录的话题", summary="本时段暂无可刊发内容。")
    else:
        first = accepted[0]
        if len(candidates) > 1 or first.get("trendContext"):
            report["headline"] = first["title"]
        report["summary"] = (first.get("trendContext") or {}).get("text") or first["paragraphs"][0]
        if len(accepted) > 1:
            report["summary"] = "本期还关注" + "、".join(f"「{row['title']}」" for row in accepted[1:]) + "。"
    report.pop("glossary", None)
    add_reading_aids(report, media, editions)
    regions = sorted({obs["region"] for row in accepted for obs in row.get("searchObservations", [])})
    report["coverage"].update(shortlisted=len(candidates), examined=examined, accepted=len(accepted),
                              searchRegions=regions)
    print(f"Voices shortlist {len(candidates)}, reviewed {examined}, accepted {len(accepted)}, regions {regions}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "frontend/voices-data.json")
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--content", type=Path, default=ROOT / "content")
    parser.add_argument("--reports", type=Path, default=ROOT / "content" / "voices")
    parser.add_argument("--check-due", action="store_true")
    parser.add_argument("--enrich-issue", default="")
    arguments = parser.parse_args()
    archive = {path.stem: read_report(path) for path in reports(arguments.reports)}
    if arguments.enrich_issue:
        report = archive.get(arguments.enrich_issue)
        if not report:
            parser.error("--enrich-issue must name an archived report")
        media_path = arguments.reports / "visual-references.json"
        media = json.loads(media_path.read_text(encoding="utf-8")) if media_path.exists() else None
        editions = load_news(arguments.content)
        if not enrich_frozen(report, arguments.content / "additions/voice",
                             lambda candidate: attach_trend_context(candidate, media, editions)):
            raise SystemExit("No cited trend context could be added to the requested report.")
        return
    current = NOW.replace(minute=0, second=0, microsecond=0)
    current_id = hour_id(current)
    ends = due_hours(NOW, archive)
    if arguments.check_due:
        print(f"due={str(bool(ends)).lower()}")
        return
    if not ends:
        print("No Global Voices hours awaiting publication")
        return
    if not arguments.model_dir:
        parser.error("--model-dir is required when collecting sources")
    path = arguments.output
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data = collect(previous)
    if not any(row["status"] == "ok" for row in data["sources"].values()):
        raise SystemExit("All sources failed. Previous data preserved.")
    translator = chinese_translator(arguments.model_dir)
    data = localize(data, previous, translator)
    replay = replay_snapshot(data, previous)
    editions = load_news(arguments.content)
    media_path = arguments.reports / "visual-references.json"
    media = json.loads(media_path.read_text(encoding="utf-8")) if media_path.exists() else None
    if media:
        media = {**media, "photos": []}
    arguments.reports.mkdir(parents=True, exist_ok=True)
    published_evidence = {key for report in archive.values()
                          for section in report["sections"] for key in section.get("evidenceKeys", [])}
    frozen = []
    for end in ends:
        before = archive.get(hour_id(end - timedelta(hours=1)))
        after = archive.get(hour_id(end + timedelta(hours=1)))
        start = datetime.fromisoformat(before["windowEnd"]) if before else end - timedelta(hours=1)
        if after:
            next_start = datetime.fromisoformat(after["windowStart"])
            if next_start > end and hour_id(next_start) == hour_id(end):
                end = next_start
        if start >= end:
            start = end - timedelta(hours=1)
        cursor = {"windowEnd": start.isoformat(timespec="seconds"), "observedIds": before["observedIds"] if before else []}
        recovered = hour_id(end) != hour_id(current)
        if not recovered:
            end = datetime.fromisoformat(data["checkedAt"])
        snapshot = {**(replay if recovered else data), "checkedAt": end.isoformat(timespec="seconds")}
        prior = [archive.get(hour_id(end - timedelta(hours=i))) for i in (1, 2)]
        expand = not recovered and all(row and len(row["sections"]) < 5 for row in prior)
        selected = [item for item in new_items(snapshot, cursor, include_recent=not recovered, expand=expand)
                    if lead_key(item) not in published_evidence
                    and (not recovered or not (item.get("day") or item.get("observedOnly")))]
        research(selected, translator, fetch)
        recent_titles = [section["title"] for prior in archive.values()
                         if start - timedelta(hours=12) <= datetime.fromisoformat(prior["windowEnd"]) <= end
                         for section in prior["sections"]]
        report = make_report(snapshot, cursor, selected, editions, media, recent_titles, shortlist=not recovered)
        if recovered:
            keep_explained_topics(report)
        if recovered:
            freeze_voice_identities(report)
            report["recoveredAt"] = data["checkedAt"]
            if not report["sections"]:
                report["headline"] = "本时段暂无可核实的补发内容"
                report["summary"] = "本期为事后补档。已回查有时间记录的公开来源，未能恢复足够的选题材料。"
        else:
            report["coverage"]["expandedLookback"] = expand
            verify_shortlist(report, media, editions)
            inbox = os.getenv("GND_VOICE_INBOX")
            if inbox:
                try:
                    report = supplement(report, archive, editions, media, inbox, translator)
                except Exception as error:
                    # A missing or incompatible cache must never block the primary edition.
                    print(f"::warning::Reading desk skipped ({type(error).__name__})")
            freeze_voice_identities(report)
            frozen.append(report)
        archive[report["id"]] = report
        published_evidence.update(key for section in report["sections"] for key in section.get("evidenceKeys", []))
        report_path = arguments.reports / f"{report['id']}.json"
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"{report_path.stem}: {len(report['sections'])} sections, {report['coverage']['followUps']} follow-up findings")
    latest = archive[max(archive)]
    data["reportCursor"] = {key: latest[key] for key in ("windowEnd", "observedIds")}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # Keep automatic image generation bounded while replaying a long gap.
    for report in frozen:
        try:
            fill_topic_photos(report, arguments.content)
        except (OSError, RuntimeError, ValueError) as error:
            print(f"Voices topic images unavailable: {type(error).__name__}")
        report_path = arguments.reports / f"{report['id']}.json"
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
