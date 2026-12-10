"""Read public evidence for shortlisted Global Voices leads."""
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
import json
import re
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from voices_topics import DISCUSSION, STATEMENT_KINDS, TREND, link_key, utc
from voices_zh import usable_chinese

OFFICIAL_HOSTS = {
    "www.ecb.europa.eu": "欧洲央行", "www.federalreserve.gov": "美联储",
    "www.boj.or.jp": "日本央行", "www.fmprc.gov.cn": "中国外交部", "www.gov.cn": "中国政府网",
    "www.nasa.gov": "NASA", "www.esa.int": "欧洲航天局", "www.gov.uk": "英国政府",
    "www.who.int": "世界卫生组织", "commission.europa.eu": "欧盟委员会",
    "www.fda.gov": "美国食品药品监督管理局", "www.sec.gov": "美国证券交易委员会",
    "www.bls.gov": "美国劳工统计局", "www.bea.gov": "美国经济分析局",
}
PUBLISHERS = {
    "apnews.com": "美联社", "www.bbc.com": "BBC", "www.bbc.co.uk": "BBC",
    "www.theguardian.com": "卫报", "www.cnbc.com": "CNBC", "www.reuters.com": "路透社",
    "g1.globo.com": "巴西 G1", "www.ndtv.com": "NDTV",
}
ORIGINAL_ORGANIZATIONS = {
    "blog.cloudflare.com": "Cloudflare", "deepmind.google": "Google DeepMind",
    "openai.com": "OpenAI", "www.anthropic.com": "Anthropic", "clickhouse.com": "ClickHouse",
}
READABLE_HOSTS = {**OFFICIAL_HOSTS, **ORIGINAL_ORGANIZATIONS, **PUBLISHERS}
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
                    "kind": "reporting" if final_host in PUBLISHERS else "primary"}


def discussion_evidence(item, fetch):
    parsed = urlsplit(item["url"])
    story_id = parse_qs(parsed.query).get("id", [""])[0]
    if parsed.netloc != "news.ycombinator.com" or not story_id.isdigit() or item.get("comments", 0) < 4:
        return None
    story = json.loads(fetch(f"{HN_DATA}item/{story_id}.json"))
    if not story:
        return None
    terms = set(re.findall(r"[a-z]{5,}", story.get("title", "").lower())) - {
        "about", "after", "against", "before", "being", "first", "their", "there", "these", "through", "which",
    }
    if not terms:
        return None
    for comment_id in story.get("kids", [])[:5]:
        if type(comment_id) is not int:
            continue
        comment = json.loads(fetch(f"{HN_DATA}item/{comment_id}.json")) or {}
        if (comment.get("dead") or comment.get("deleted") or comment.get("type") != "comment"
            or comment.get("parent") != int(story_id)):
            continue
        parser = PageParagraphs()
        parser.body = True
        parser.feed("<p>" + comment.get("text", ""))
        text = " ".join((*parser.paragraphs, "".join(parser.text)))
        sentence = next((part for part in complete_sentences([text])
                         if terms.intersection(re.findall(r"[a-z]{5,}", part.lower()))), "")
        if sentence:
            return {"url": f"https://news.ycombinator.com/item?id={comment_id}",
                    "label": "Hacker News 评论原文", "text": sentence, "kind": "comment"}


def research(items, translate, fetch):
    def signal_score(item):
        hosts = {evidence_host(reference["url"]) for reference in item.get("related", [])}
        traffic = re.sub(r"[^0-9]", "", item.get("traffic", ""))
        return (bool(hosts & (OFFICIAL_HOSTS.keys() | ORIGINAL_ORGANIZATIONS.keys())),
                item.get("comments", 0), int(traffic or 0), item["time"])

    statements = sorted((item for item in items if item["kind"] in STATEMENT_KINDS), key=signal_score, reverse=True)
    trends = sorted((item for item in items if item["kind"] == TREND), key=signal_score, reverse=True)
    discussions = sorted((item for item in items if item["kind"] == DISCUSSION), key=signal_score, reverse=True)
    keys = set()
    jobs = []
    for candidates in (statements, trends, discussions):
        count = 0
        for item in candidates:
            links = [row["url"] for row in item.get("related", [])]
            if item["kind"] in STATEMENT_KINDS:
                links.append(item["url"])
            documents = {}
            for url in links:
                if evidence_host(url) and (key := link_key(url)) not in keys:
                    documents[key] = url
            if documents:
                chosen = list(documents.items())[:2 if item["kind"] == TREND else 1]
                jobs.append((item, [url for _, url in chosen]))
                keys.update(key for key, _ in chosen)
                count += 1
            if count == 3:
                break

    def read(job):
        item, documents = job
        results = []
        operations = [lambda url=url: document_evidence(url) for url in documents]
        if item["kind"] == DISCUSSION:
            operations.append(lambda: discussion_evidence(item, fetch))
        for read_evidence in operations:
            try:
                result = read_evidence()
            except (OSError, ValueError, TypeError, UnicodeError, EOFError, KeyError) as error:
                print(f"Follow-up {item['source']}: {type(error).__name__}", flush=True)
                continue
            if result:
                results.append(result)
        return item, results

    with ThreadPoolExecutor(max_workers=6) as pool:
        readbacks = list(pool.map(read, jobs))
    for item, results in readbacks:
        for result in results:
            translated = translate(result.pop("text"))
            if usable_chinese(translated) and translated != item.get("summaryZh"):
                item.setdefault("research", []).append({**result, "text": translated})
