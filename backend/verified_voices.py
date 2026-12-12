"""Turn selected cached leads into attributed source briefs. Never publish model copy."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta, timezone
from hashlib import sha256
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
import re
import sqlite3
from urllib.request import HTTPRedirectHandler, Request, build_opener

if __package__:
    from .editorial_rules import comparable_text, text_issues
    from .voices_report import add_reading_aids, news_topics, overlaps_news, topic_section
    from .voices_topics import likeness, link_key, terms, utc
    from .voices_zh import usable_chinese
else:
    from editorial_rules import comparable_text, text_issues
    from voices_report import add_reading_aids, news_topics, overlaps_news, topic_section
    from voices_topics import likeness, link_key, terms, utc
    from voices_zh import usable_chinese

# A feed cannot opt itself in. Only article paths from a specific publisher qualify.
PUBLISHERS = {
    "un-cn": ("news.un.org", r"/zh/story/\d{4}/\d{2}/\d+", "联合国新闻"),
    "aws": ("aws.amazon.com", r"/blogs/aws/[\w-]+/", "亚马逊云科技"),
    "aws-ml": ("aws.amazon.com", r"/blogs/machine-learning/[\w-]+/", "亚马逊云科技"),
    "azure": ("azure.microsoft.com", r"/en-us/blog/[\w-]+/", "微软 Azure"),
    "nvidia": ("blogs.nvidia.com", r"/blog/[\w-]+/", "英伟达"),
    "ms-research": ("www.microsoft.com", r"/en-us/research/blog/[\w-]+/", "微软研究院"),
    "arm": ("newsroom.arm.com", r"/(?:blog|news)/[\w-]+/?", "Arm"),
    **{f"mit-{desk}": ("news.mit.edu", r"/\d{4}/[\w-]+", "麻省理工学院")
       for desk in ("news", "ai", "climate", "energy", "transport", "chip")},
}
MAX_PAGES = 10
MAX_EXTRA = 2


def article_url(feed, value):
    if feed not in PUBLISHERS or not isinstance(value, str) or len(value) > 480:
        return ""
    host, path, _ = PUBLISHERS[feed]
    if feed == "un-cn":
        value = value.replace("https://news.un.org/feed/view/zh/story/", "https://news.un.org/zh/story/")
    if not value.startswith("https://" + host + "/") or not re.fullmatch(
            path, value[len("https://" + host):], re.ASCII):
        return ""
    return value


class DirectOnly(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("redirect")


def download(url):
    req = Request(url, headers={"User-Agent": "GlobalNewsDigest/1.0", "Accept": "text/html"})
    with build_opener(DirectOnly()).open(req, timeout=9) as response:
        if response.status != 200 or response.geturl() != url or response.headers.get_content_type() != "text/html":
            raise ValueError("unavailable")
        raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("oversized")
        return raw.decode("utf-8", errors="replace")


class Article(HTMLParser):
    def __init__(self):
        super().__init__()
        self.headings, self.paragraphs, self.dates = [], [], []
        self.meta = {}
        self.capture = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta":
            name = attrs.get("property") or attrs.get("name")
            if name and attrs.get("content"):
                self.meta.setdefault(name.lower(), unescape(attrs["content"]).strip())
        if tag == "time" and attrs.get("datetime"):
            self.dates.append(attrs["datetime"])
        if tag in ("h1", "p"):
            self.capture, self.parts = tag, []

    def handle_data(self, data):
        if self.capture:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == self.capture:
            text = " ".join("".join(self.parts).split())
            (self.headings if tag == "h1" else self.paragraphs).append(text)
            self.capture = None


def number_tokens(value):
    return re.findall(r"\d+(?:\.\d+)?%?", value.replace(",", "").replace("，", "").replace("％", "%"))


def clean_copy(text):
    return not re.search(r"[<>�]|https?://|www\.|…|\.{3}|(.{3,12})\1\1", text, re.I)


def extract(page, lead, now):
    doc = Article()
    doc.feed(page)
    title = lead["title"].strip()
    if (not 8 <= len(title) <= 160 or not clean_copy(title) or title.startswith("【") or
            comparable_text(title) not in {comparable_text(h) for h in doc.headings}):
        raise ValueError("title")
    stamp = doc.meta.get("article:published_time") or next(iter(doc.dates), "")
    try:
        published = utc(stamp)
        stated = utc(lead["published"])
        if not published.tzinfo or not stated.tzinfo:
            raise ValueError()
    except (TypeError, ValueError):
        raise ValueError("time") from None
    # UN RSS often uses noon UTC for the publication day instead of the exact time.
    if (not now - timedelta(hours=48) <= published <= now or
            not now - timedelta(hours=48) <= stated <= now or
            abs(published - stated) > timedelta(hours=12) or
            published.astimezone(timezone.utc).date() != stated.astimezone(timezone.utc).date()):
        raise ValueError("time")
    # Use a complete sentence from the publisher's own description, with subject overlap.
    desc = doc.meta.get("description") or doc.meta.get("og:description", "")
    original = next((s.strip() for s in re.split(r"(?<=[。！？])|(?<=[.!?])\s+", desc)
                     if 26 <= len(s.strip()) <= 230 and s.strip().endswith(("。", "."))
                     and clean_copy(s) and comparable_text(s) != comparable_text(title)
                     and len(terms(s) & terms(title)) >= 2
                     and not re.search(r"^(?:learn|try|explore|see how|read more|subscribe|discover)\b", s, re.I)), "")
    if not original or not any(len(terms(p) & terms(original)) >= 2 for p in doc.paragraphs if len(p) >= 24):
        raise ValueError("excerpt")
    return title, original, published.astimezone(timezone.utc).isoformat(timespec="seconds")


# Reject ambiguous machine translations instead of substituting a guessed meaning.
TECHNICAL_TERMS = (
    (r"\blatency\b", r"延迟|时延"),
    (r"\b(?:ai |voice |managed )?agents?\b|\bagentic\b", r"智能体|智能代理"),
    (r"\bdevice fleet\b", r"设备组|设备群|设备集"),
    (r"\bpreview\b", r"预览|试用"),
    (r"\bopen[- ]source\b", r"开源|开放源"),
    (r"\b(?:machine learning|deep learning)\b", r"机器学习|深度学习"),
    (r"\bquantum\b", r"量子"),
    (r"\bsemiconductors?\b", r"半导体"),
    (r"\bartificial intelligence\b", r"人工智能|\bAI\b"),
    (r"\b(?:not|never|without)\b", r"不|无|未|没|无需|免"),
)


def aligned(before, after):
    return all(not re.search(word, before, re.I) or re.search(expected, after, re.I)
               for word, expected in TECHNICAL_TERMS)


def compose(lead, verified, now, translate):
    title, original, published = verified
    feed, url = lead["feed"], lead["url"]
    source = PUBLISHERS[feed][2]
    zh = feed == "un-cn"
    # Names, titles of office, medical claims and product superlatives need editorial review.
    if not zh and re.search(r"\b(?:named|appointed|elected|resigns?|obituary|therapy|clinical|patients?|"
                            r"vaccine|treatment|diagnosis|first[- ]ever|world.s first)\b", title+" "+original, re.I):
        raise ValueError("review")
    headline, summary = (title, original) if zh else (translate(title), translate(original))
    if not headline or not summary:
        raise ValueError("translation")
    if not zh and (not terms(headline) & terms(summary) or
                   re.search(r"特工|被命名为|审查中|贝德罗克|设备车队|代理AI|制作代理|推进领导|交叉点上|\bat\b", headline+summary)):
        raise ValueError("translation")
    for before, after in ((title, headline), (original, summary)):
        if (not after or not usable_chinese(after) or not clean_copy(after)
                or number_tokens(before) != number_tokens(after) or (not zh and not aligned(before, after))):
            raise ValueError("translation")
    if (not 6 <= len(headline) <= 80 or not 20 <= len(summary) <= 200 or
            not summary.endswith(("。", ".")) or comparable_text(headline) == comparable_text(summary)):
        raise ValueError("copy")
    label = source if zh else source + "（机器翻译）"
    item = dict(id=url, url=url, titleZh=headline, summaryZh=summary, kind="官方原文",
                time=published, source=source, research=[dict(kind="primary", label=label, url=url, text=summary)])
    section = topic_section([item], headline)
    if not section or text_issues(headline, section["paragraphs"]):
        raise ValueError("editorial")
    section["paragraphs"] = [f"据{source}报道，{summary}" if zh else f"{source}（机器翻译）提到，{summary}"]
    section.update(sourcePublishedAt=published, importance="C",
                   sourceBrief=dict(feed=feed, title=title, translated=not zh, checkedAt=now.isoformat(),
                                    fingerprint=sha256((title+"\n"+original).encode()).hexdigest()))
    return item, section


def shortlist(db, now, seen):
    db.execute("PRAGMA trusted_schema=OFF")
    groups = defaultdict(list)
    since = (now-timedelta(hours=48)).isoformat()
    recent = (now-timedelta(hours=6)).isoformat()
    priority = set()
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_priority'").fetchone():
        priority = {r[0] for r in db.execute("SELECT url FROM desk_priority WHERE expires>? LIMIT 5",
                                             (now.isoformat(),))}
    for url, feed, published, title in db.execute(
            "SELECT l.url,l.feed,l.published,l.title FROM leads l JOIN health h ON h.feed=l.feed "
            "WHERE l.published>=? AND l.published<=? AND h.checked>=? AND h.checked<=? AND h.error='' "
            "ORDER BY l.published DESC,l.url LIMIT 2000", (since, now.isoformat(), recent, now.isoformat())):
        target = article_url(feed, url)
        if not target or link_key(target) in seen or link_key(url) in seen or title.startswith("【"):
            continue
        groups[PUBLISHERS[feed][2]].append(dict(url=target, feed=feed, title=title, published=published,
                                                priority=target in priority))
    batch = []
    for rows in groups.values():
        rows.sort(key=lambda r: not r["priority"])
        batch.extend((i, r) for i, r in enumerate(rows[:4]))
    batch.sort(key=lambda t: (not t[1]["priority"], t[0]))
    return [r for _, r in batch[:MAX_PAGES]]


def supplement(report, archive, editions, media, path, translate, fetch=download):
    """Stage all changes first so failed checks cannot break or partially rewrite a normal issue."""
    now = utc(report["windowEnd"]).astimezone(timezone.utc)
    room = min(MAX_EXTRA, 8-len(report["sections"]))
    if not path or not Path(path).is_file() or room <= 0 or report.get("recoveredAt"):
        return report
    news = list(news_topics(editions, now))
    seen = set().union(*(urls for urls, _ in news))
    seen.update(link_key(article_url("un-cn", "https://"+key)) for key in tuple(seen)
                if key.startswith("news.un.org/feed/view/zh/story/"))
    titles = []
    for issue in [*archive.values(), report]:
        for row in issue["sections"]:
            seen.update(link_key(s["url"]) for s in row.get("sources", []))
            if utc(issue["windowEnd"]) >= now - timedelta(hours=72):
                titles.append(terms(row["title"]))
    db = sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro&immutable=1", uri=True)
    try:
        leads = shortlist(db, now, seen)
    finally:
        db.close()

    def check(lead):
        try:
            return extract(fetch(lead["url"]), lead, now), ""
        except ValueError as exc:
            return None, str(exc) if str(exc) in {"title", "time", "excerpt", "redirect"} else "invalid"
        except Exception:
            return None, "unavailable"

    accepted, publishers, rejected = [], set(), Counter()
    with ThreadPoolExecutor(max_workers=4) as pool:
        for lead, (verified, reason) in zip(leads, pool.map(check, leads)):
            if reason:
                rejected[reason] += 1
                continue
            if len(accepted) >= room:
                continue
            publisher = PUBLISHERS[lead["feed"]][2]
            if publisher in publishers:
                continue
            try:
                item, row = compose(lead, verified, now, translate)
            except (ValueError, RuntimeError, TypeError):
                rejected["copy"] += 1
                continue
            key = terms(row["title"])
            if (overlaps_news([item], news) or link_key(item["url"]) in seen or
                    any(key == old or likeness(key, old) for old in titles)):
                rejected["duplicate"] += 1
                continue
            accepted.append(row)
            titles.append(key)
            publishers.add(publisher)
            seen.add(link_key(item["url"]))
    print(f"Reading desk: checked {len(leads)}, accepted {len(accepted)}, withheld {dict(rejected)}")
    if not accepted:
        return report
    sections = [*report["sections"], *accepted]
    if sections[0]["title"] in ("地区搜索关注", "原文与细节"):
        sections[0] = {**sections[0], "title": report["headline"]}
    result = {**report, "sections": sections, "coverage": dict(report["coverage"])}
    if not report["sections"]:
        result["headline"] = sections[0]["title"]
    result["summary"] = (sections[0]["paragraphs"][0] if len(sections)==1 else
                         "本期还关注" + "、".join("「"+s["title"]+"」" for s in sections[1:]) + "。")
    coverage = result["coverage"]
    coverage.update(accepted=len(sections), deskChecked=len(leads), deskAdded=len(accepted),
                    deskWithheld=dict(rejected))
    for k in ("statements", "followUps", "shortlisted", "examined"):
        coverage[k] = coverage.get(k, 0) + len(accepted)
    add_reading_aids(result, {**media, "photos": []} if media else None, editions)
    return result
