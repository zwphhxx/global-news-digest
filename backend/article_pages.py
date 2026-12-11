"""Pre-render shareable article pages from the same projected body used by JS."""
from html import escape
import re

from content_items import strings
from edition_validation import public_url

NAMES = {"news": "全球新闻", "voice": "全球声音", "company": "全球公司"}
MAIN = re.compile(r'<main\b[^>]*\bid="app"[^>]*>.*?</main>', re.DOTALL)


def paragraph_html(value):
    return "".join(f"<p>{escape(paragraph)}</p>" for paragraph in strings(value))


def cover_html(item):
    cover = (item.get("media") or {}).get("cover")
    if not cover:
        return ""
    url = cover.get("url", "")
    if url.startswith("/media/"):
        url = "./" + url.lstrip("/")
    elif not public_url(url):
        return ""
    alt = escape(cover.get("alt") or item["title"])
    attrs = "".join(f' {field}="{cover[field]}"' for field in ("width", "height")
                    if type(cover.get(field)) is int and cover[field] > 0)
    label = cover.get("label") or ""
    if cover.get("kind") == "editorial-illustration":
        label = "AI 插画" + (f" · {label}" if label and not label.startswith("AI") else "")
    elif cover.get("kind") in ("reference", "reference-photo"):
        label = label if label.startswith("资料图") else "资料图" + (f" · {label}" if label else "")
    caption = " · ".join(part for part in (label, cover.get("credit"), cover.get("license")) if part)
    return (f'<figure><img src="{escape(url)}" alt="{alt}"{attrs} sizes="(max-width: 1060px) 92vw, 1000px">'
            f'<figcaption>{escape(caption)}</figcaption></figure>')


def main_content(record):
    item, body = record["item"], record["body"]
    sections = body.get("sections", [])
    if sections:
        text = "".join(
            f'<section><h2>{escape(section["title"])}</h2>{paragraph_html(section.get("paragraphs"))}</section>'
            for section in sections if section.get("title")
        )
    else:
        entries = [*strings(body.get("paragraphs")), *strings(body.get("details"))]
        text = paragraph_html(list(dict.fromkeys(entry for entry in entries if entry != item["summary"])))
    context = (body.get("trendContext") or {}).get("text")
    if context and context != item["summary"]:
        text += paragraph_html(context)
    origins = "".join(
        f'<li><a href="{escape(row["url"])}" rel="noopener noreferrer">{escape(row["label"])}</a></li>'
        for row in item["sources"]
    )
    source_date = item.get("sourcePublishedAt")
    date = f'<time datetime="{escape(source_date)}">{escape(source_date[:10])}</time>' if source_date else ""
    return (
        f'<main id="app" class="shell" tabindex="-1" data-content-id="{item["contentId"]}">'
        f'<article class="article"><header><p class="range-caption">{NAMES[item["kind"]]} {date}</p>'
        f'<h1>{escape(item["title"])}</h1><p class="dek">{escape(item["summary"])}</p></header>'
        f'{cover_html(item)}<div class="body">{text}</div>'
        + (f'<section aria-label="来源"><h2>来源</h2><ul class="all-links">{origins}</ul></section>' if origins else "")
        + "</article></main>"
    )


def write_article_pages(output, template, records):
    for record in records:
        item = record["item"]
        content = main_content(record)
        title = escape(item["title"]) + " · 全球新闻动态"
        page, count = MAIN.subn(lambda match: content, template, count=1)
        if count != 1:
            raise ValueError("The article template is missing its main element")
        page = page.replace("<head>", '<head>\n<base href="../../">', 1)
        page = re.sub(r"<title>.*?</title>", lambda match: f"<title>{title}</title>", page, count=1)
        page = re.sub(
            r'<meta name="description" content="[^"]*">',
            lambda match: f'<meta name="description" content="{escape(item["summary"])}">',
            page, count=1,
        )
        page = page.replace('href="#app"', f'href="./articles/{item["contentId"]}/#app"', 1)
        target = output / item["bodyRef"]
        target.with_name("index.html").write_text(page, encoding="utf-8")
