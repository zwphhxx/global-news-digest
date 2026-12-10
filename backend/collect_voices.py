"""Collect public source metadata for the hourly Global Voices reader."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import gzip
from html import unescape
import json
from pathlib import Path
import re
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from voices_zh import chinese_translator, localize
from voices_research import research
from voices_report import hour_id, load_news, make_report, new_items, read_report, reports

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 2_000_000
REGIONS = {"US": "美国", "GB": "英国", "JP": "日本", "IN": "印度", "BR": "巴西", "HK": "香港", "TW": "台湾"}
OFFICIAL = {
    "fed": ("美联储", "https://www.federalreserve.gov/feeds/speeches.xml"),
    "ecb": ("欧洲央行", "https://www.ecb.europa.eu/rss/press.html"),
    "boj": ("日本央行", "https://www.boj.or.jp/en/rss/whatsnew.xml"),
}
PROFILES = {
    "bruceandy.bsky.social": "Andy Bruce", "michaelstone.bsky.social": "Mike Stone",
    "pkrugman.bsky.social": "Paul Krugman",
}
MFA_URL = "https://www.fmprc.gov.cn/wjdt_674879/fyrbt_674889/index.shtml"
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


def official(name, url, key):
    rows = []
    for item in rss(url)[:30]:
        title, link = clean(item.findtext("title")), safe_url(item.findtext("link"))
        published = item.findtext("pubDate")
        if not title or not link or not published:
            continue
        if key == "ecb" and not any(segment in link for segment in ("/press/key/", "/press/inter/", "/press/pressconf/")):
            continue
        if key == "boj" and not any(segment in link for segment in ("/koen/", "/kaiken/")):
            continue
        when = date(published)
        if not within_window(when):
            continue
        rows.append({
            "id": link, "title": title, "url": link, "source": name,
            "time": when, "kind": "官方原文",
            "excerpt": excerpt(clean(item.findtext("description"))) or statement_excerpt(link, key),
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
            "time": published, "day": day, "kind": "官方原文", "excerpt": statement_excerpt(link, "mfa"),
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


def hacker_news():
    ids = json.loads(fetch(HN_URL + "topstories.json"))[:18]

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
        **{key: (name, "voices", official, (name, url, key)) for key, (name, url) in OFFICIAL.items()},
        "mfa": ("中国外交部", "voices", mfa, ()),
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "frontend/voices-data.json")
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--content", type=Path, default=ROOT / "content")
    parser.add_argument("--reports", type=Path, default=ROOT / "content" / "voices")
    arguments = parser.parse_args()
    path = arguments.output
    report_path = arguments.reports / f"{hour_id(NOW)}.json"
    if report_path.exists():
        read_report(report_path)
        print(f"{report_path.stem} already frozen")
        return
    archive = reports(arguments.reports)
    previous_report = read_report(archive[0]) if archive else None
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data = collect(previous)
    if not any(row["status"] == "ok" for row in data["sources"].values()):
        raise SystemExit("All sources failed. Previous data preserved.")
    translator = chinese_translator(arguments.model_dir)
    data = localize(data, previous, translator)
    selected = new_items(data, previous_report)
    research(selected, translator, fetch)
    editions, photos = load_news(arguments.content)
    report = make_report(data, previous_report, selected, editions, photos)
    arguments.reports.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{report_path.stem}: {len(report['sections'])} sections, {report['coverage']['followUps']} follow-up findings")


if __name__ == "__main__":
    main()
