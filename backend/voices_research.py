"""Read public evidence for shortlisted Global Voices leads."""
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
import json
import re
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

if __package__:
    from .voices_report import editorial_desk
    from .voices_topics import DISCUSSION, STATEMENT_KINDS, link_key
    from .voices_zh import usable_chinese
else:
    from voices_report import editorial_desk
    from voices_topics import DISCUSSION, STATEMENT_KINDS, link_key
    from voices_zh import usable_chinese

OFFICIAL_HOSTS = {
    "www.ecb.europa.eu": "欧洲央行", "www.federalreserve.gov": "美联储",
    "www.boj.or.jp": "日本央行", "www.fmprc.gov.cn": "中国外交部", "www.gov.cn": "中国政府网",
    "www.nasa.gov": "NASA", "www.esa.int": "欧洲航天局", "www.gov.uk": "英国政府",
    "www.who.int": "世界卫生组织", "commission.europa.eu": "欧盟委员会",
    "www.fda.gov": "美国食品药品监督管理局", "www.sec.gov": "美国证券交易委员会",
    "www.bls.gov": "美国劳工统计局", "www.bea.gov": "美国经济分析局",
    "www.ungeneva.org": "联合国日内瓦办事处", "ec.europa.eu": "欧盟委员会",
    "www.rbnz.govt.nz": "新西兰储备银行", "connect.unevoc.unesco.org": "联合国教科文组织职业教育中心",
    "www150.statcan.gc.ca": "加拿大统计局", "www.noaa.gov": "美国国家海洋和大气管理局",
}
ORIGINAL_ORGANIZATIONS = {
    "blog.cloudflare.com": "Cloudflare", "deepmind.google": "Google DeepMind",
    "openai.com": "OpenAI", "www.anthropic.com": "Anthropic", "clickhouse.com": "ClickHouse",
}
READABLE_HOSTS = {**OFFICIAL_HOSTS, **ORIGINAL_ORGANIZATIONS}
HN_DATA = "https://hacker-news.firebaseio.com/v0/"
MAX_BYTES = 2_000_000


def evidence_host(url):
    try:
        parts = urlsplit(url)
        if parts.scheme == "https" and parts.netloc.lower() in READABLE_HOSTS and parts.path.strip("/"):
            return parts.hostname
    except ValueError:
        pass
    return ""


class EvidenceRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, destination):
        if not evidence_host(destination):
            raise ValueError("Redirect outside the public evidence sources")
        return super().redirect_request(request, fp, code, message, headers, destination)


class PageParagraphs(HTMLParser):
    def __init__(self, mfa=False):
        super().__init__(convert_charrefs=True)
        self.mfa = mfa
        self.body = False
        self.in_paragraph = False
        self.skip = None
        self.text = []
        self.paragraphs = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.skip = tag
        if self.skip:
            return
        if tag in {"main", "article"} or (
            self.mfa and "trs_web" in (dict(attrs).get("class") or "").lower().split()
        ):
            self.body = True
        if self.body and tag == "p":
            self.in_paragraph = True
            self.text = []

    def handle_endtag(self, tag):
        if tag == self.skip:
            self.skip = None
        if tag == "p" and self.in_paragraph:
            self.in_paragraph = False
            self.paragraphs.append(" ".join("".join(self.text).split()))
        if tag in {"article", "main"}:
            self.body = False

    def handle_data(self, data):
        if self.in_paragraph and not self.skip:
            self.text.append(data)


def complete_sentences(paragraphs):
    for paragraph in paragraphs:
        for sentence in re.findall(r"[^。！？]+[。！？]|[^。！？]+$", paragraph):
            for part in re.split(r"(?<=[.!?])\s+", sentence):
                text = part.strip()
                if (45 <= len(text) <= 165 and not re.search(r"https?://|记者[：:]|cookie|privacy", text, re.I)
                    and text.endswith((".", "。")) and len(text.split()) <= 24
                    and not re.search(r"^(thank you|welcome|this session|subscribe|read more)", text, re.I)):
                    yield text


def document_evidence(url):
    host = evidence_host(url)
    if not host:
        return None
    request = Request(url, headers={"User-Agent": "GlobalNewsDigest/1.0", "Accept": "text/html"})
    with build_opener(EvidenceRedirect()).open(request, timeout=7) as response:
        if response.headers.get_content_type() != "text/html":
            return None
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return None
        page = PageParagraphs(mfa=host == "www.fmprc.gov.cn")
        page.feed(data.decode(response.headers.get_content_charset() or "utf-8", errors="replace"))
        sentence = next(complete_sentences(page.paragraphs[:14]), "")
        if sentence:
            final_host = evidence_host(response.geturl())
            return {"url": response.geturl(), "label": READABLE_HOSTS[final_host], "text": sentence,
                    "kind": "primary"}


def discussion_evidence(item, fetch):
    parsed = urlsplit(item["url"])
    story_id = parse_qs(parsed.query).get("id", [""])[0]
    if parsed.netloc != "news.ycombinator.com" or not story_id.isdigit() or item.get("comments", 0) < 4:
        return []
    story = json.loads(fetch(f"{HN_DATA}item/{story_id}.json"))
    if not story:
        return []
    terms = set(re.findall(r"[a-z]{5,}", story.get("title", "").lower())) - {
        "about", "after", "against", "before", "being", "first", "their", "there", "these", "through", "which",
    }
    if not terms:
        return []
    findings = []
    authors = set()
    for comment_id in story.get("kids", [])[:8]:
        if type(comment_id) is not int:
            continue
        comment = json.loads(fetch(f"{HN_DATA}item/{comment_id}.json")) or {}
        if (comment.get("dead") or comment.get("deleted") or comment.get("type") != "comment"
            or not comment.get("by") or comment["by"] in authors or comment.get("parent") != int(story_id)):
            continue
        parser = PageParagraphs()
        parser.body = True
        parser.feed("<p>" + comment.get("text", ""))
        text = " ".join((*parser.paragraphs, "".join(parser.text)))
        sentence = next((part for part in complete_sentences([text])
                         if terms.intersection(re.findall(r"[a-z]{5,}", part.lower()))), "")
        if sentence:
            findings.append({"url": f"https://news.ycombinator.com/item?id={comment_id}",
                             "label": "Hacker News 评论原文", "text": sentence, "kind": "comment"})
            authors.add(comment["by"])
        if len(findings) == 2:
            break
    return findings


def research(items, translate, fetch):
    ordered = sorted((item for item in items if item["kind"] in STATEMENT_KINDS),
                     key=lambda item: (bool(evidence_host(item["url"])), item["time"]), reverse=True)
    # Reserve original-source reads for different desks before taking seconds.
    by_desk = {}
    for item in ordered:
        by_desk.setdefault(editorial_desk([item]), []).append(item)
    statements = [rows[index] for index in range(2) for rows in by_desk.values() if index < len(rows)][:12]
    discussions = sorted((item for item in items if item["kind"] == DISCUSSION and item.get("comments", 0) >= 4),
                         key=lambda item: (item["comments"], item["time"]), reverse=True)[:4]

    def read(item):
        results = []
        links = [item["url"]] if item["kind"] in STATEMENT_KINDS else [row["url"] for row in item.get("related", [])]
        document = next((url for url in links if evidence_host(url) and link_key(url)), None)
        if document:
            try:
                evidence = document_evidence(document)
                if evidence:
                    results.append(evidence)
            except (OSError, ValueError, TypeError, UnicodeError, EOFError, KeyError) as error:
                print(f"Follow-up {item['source']}: {type(error).__name__}", flush=True)
        if item["kind"] == DISCUSSION:
            try:
                results.extend(discussion_evidence(item, fetch))
            except (OSError, ValueError, TypeError, UnicodeError, EOFError, KeyError) as error:
                print(f"Follow-up {item['source']}: {type(error).__name__}", flush=True)
        return item, results

    with ThreadPoolExecutor(max_workers=6) as pool:
        readbacks = list(pool.map(read, statements + discussions))
    for item, results in readbacks:
        for result in results:
            translated = translate(result.pop("text"))
            if usable_chinese(translated):
                item.setdefault("research", []).append({**result, "text": translated})
