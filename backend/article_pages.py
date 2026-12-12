"""Pre-render shareable article pages from the same projected body used by JS."""
from html import escape
import re

from content_items import strings
from reading_context import valid_entry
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
    return (f'<figure class="cover"><a class="full-image" href="{escape(url)}" target="_blank" rel="noopener noreferrer"><img src="{escape(url)}" alt="{alt}"{attrs} sizes="(max-width: 1060px) 92vw, 1000px"></a>'
            f'<figcaption>{escape(caption)}</figcaption></figure>')


def exhibit_tables(body):
    tables = []
    for position, exhibit in enumerate(body.get("exhibits") or [], start=1):
        if not exhibit.get("title"):
            continue
        headers = exhibit.get("headers")
        rows = exhibit.get("rows")
        if not headers or not rows:
            headers = ["项目", exhibit.get("unit") or "数值"]
            rows = [[row["label"], row["value"]] for row in exhibit.get("items", [])
                    if isinstance(row, dict) and row.get("label") is not None and row.get("value") is not None]
        if not rows or not all(isinstance(row, list) and len(row) == len(headers) for row in rows):
            continue
        title = escape(str(exhibit["title"]))
        marker = f"article-exhibit-{position}"
        head = "".join(f'<th scope="col">{escape(str(value))}</th>' for value in headers)
        values = "".join(
            f'<tr><th scope="row">{escape(str(row[0]))}</th>'
            + "".join(f"<td>{escape(str(value))}</td>" for value in row[1:]) + "</tr>" for row in rows
        )
        caption = paragraph_html(exhibit.get("note"))
        source = exhibit.get("source") or {}
        if isinstance(source, dict) and public_url(source.get("url")):
            caption += (f'<p><a href="{escape(source["url"])}" rel="noopener noreferrer">'
                        f'{escape(source.get("name") or source.get("label") or "图表来源")}</a></p>')
        tables.append(f'<section><h2 id="{marker}">{title}</h2>'
                      f'<div class="article-table" role="region" aria-labelledby="{marker}" tabindex="0">'
                      f'<table><thead><tr>{head}</tr></thead><tbody>{values}</tbody></table></div>{caption}</section>')
    return "".join(tables)


def teaching_html(entry):
    return "".join(f'<span class="term-example"><b>{name}</b>{escape(entry[field])}</span>'
                   for name, field in (("举个例子","example"), ("放在本文看","relevance")) if entry.get(field))


def glossary_html(body):
    entries = "".join(f'<div><dt>{escape(entry["term"])}</dt><dd>{escape(entry["definition"])}{teaching_html(entry)} <a class="term-source" href="{escape(entry["url"])}" target="_blank" rel="noopener noreferrer">维基百科 ↗</a></dd></div>'
                      for entry in body.get("glossary", []) if valid_entry(entry, "glossary"))
    return f'<h2>名词解释</h2><dl class="article-glossary">{entries}</dl>' if entries else ""


def company_cards(body):
    details = {}
    for section in (body, *body.get("sections", [])):
        for row in section.get("companies", []):
            term, definition, url = (row.get("term"), row.get("definition"), row.get("url"))
            if isinstance(term, str) and term.strip() and isinstance(definition, str) and definition.strip() and public_url(url):
                details.setdefault(term.strip(), (definition.strip(), url))
    if not details:
        return ""
    cards = "".join(f'<div><dt>{escape(term)}</dt><dd>{escape(definition)} '
                    f'<a href="{escape(url)}" rel="noopener noreferrer">资料来源</a></dd></div>'
                    for term, (definition, url) in details.items())
    return f'<section class="company-cards"><h2>公司资料</h2><dl class="article-glossary">{cards}</dl></section>'


def reading_html(reading, item):
    result = []
    numbers = {row["url"]: index for index, row in enumerate(item["sources"], 1)}

    def cite(text, row):
        refs = "".join(f'<a href="./articles/{item["contentId"]}/#source-{numbers[url]}">[{numbers[url]}]</a>'
                       for url in row["refs"] if url in numbers)
        return text + (f'<sup class="article-citations">{refs}</sup>' if refs else "")

    if primer := reading.get("primer"):
        term = f'<b>{escape(primer["term"])}</b>　' if primer.get("term") else ""
        wiki = f'<a class="primer-source" href="{escape(primer["wiki"])}">维基百科 ↗</a>' if primer.get("wiki") else ""
        result.append(f'<aside class="primer"><strong>第一次了解</strong><p>{term}{cite(escape(primer["text"]),primer)}{wiki}</p></aside>')
    if answer := reading.get("answer"):
        result.append(f'<section class="article-section explanation"><h2>{escape(answer["question"])}</h2>'
                      f'<p>{cite(escape(answer["text"]),answer)}</p></section>')
    if diagram := reading.get("diagram"):
        steps = "".join(f'<li><strong>{escape(k)}</strong><span>{escape(v)}</span></li>' for k,v in diagram["steps"])
        result.append(f'<figure class="mechanism"><figcaption>{cite(escape(diagram["title"]),diagram)}</figcaption>'
                      f'<ol class="steps-{diagram["kind"]}">{steps}</ol></figure>')
    if visual := reading.get("visual"):
        if "diagram" in visual:
            chart = f'<img src="./diagrams/{escape(visual["diagram"])}.svg" alt="{escape(visual["title"])}">'
        else:
            chart = "".join(f'<h3>{escape(s["label"])}</h3><dl>' + "".join(
                f'<div><dt>{escape(label)}</dt><dd>{value}{escape(s.get("unit",""))}</dd></div>'
                for label,value in s["bars"]) + '</dl>' for s in visual["series"])
        credit = '　<a href="https://www.naturalearthdata.com/">底图 Natural Earth</a>' if visual.get("diagram") and visual["diagram"] != "radiant" else ""
        result.append(f'<figure class="desk-figure"><h2>{escape(visual["title"])}</h2>{chart}'
                      f'<figcaption>{cite(escape(visual["caption"]), {"refs":[visual["source"]]})}{credit}</figcaption></figure>')
    if timeline := reading.get("timeline"):
        dates = "".join(f'<div><dt>{escape(row["label"])}</dt><dd>{cite(escape(row["text"]), row)}</dd></div>'
                        for row in timeline["rows"])
        result.append(f'<section class="reading-dates"><h2>{escape(timeline["title"])}</h2><dl>{dates}</dl></section>')
    for block in reading["blocks"]:
        heading = block["heading"]
        text = "".join(cite(paragraph_html(row["text"]).removesuffix("</p>"), row) + "</p>"
                       for row in block["rows"])
        if heading == "核实说明":
            result.append(f'<details class="evidence-note"><summary>核实说明</summary>{text}</details>')
        elif heading:
            result.append(f'<section class="article-section"><h2>{escape(heading)}</h2>{text}</section>')
        else:
            result.append(text)
    return "".join(result)


def next_html(record):
    choices = record.get("nextReads", [])[:3]
    if not choices:
        return ""
    links = "".join(
        f'<li><span>{escape(other["label"])}　/　{NAMES[other["kind"]]}</span>'
        f'<h3><a href="./articles/{escape(other["contentId"])}/">{escape(other["title"])}</a></h3>'
        f'<p>{escape(other["reason"])}</p></li>' for other in choices
    )
    return f'<section class="reading-next"><h2>接着读</h2><ul>{links}</ul></section>'


def sequence_html(record):
    series = record.get("series")
    if not series:
        return ""
    links = []
    for step in series["steps"]:
        label = escape(step["title"])
        if step["contentId"] == record["item"]["contentId"]:
            links.append(f'<li aria-current="step">{label}</li>')
        else:
            links.append(f'<li><a href="./articles/{escape(step["contentId"])}/">{label}</a></li>')
    extra = ""
    if follow := series.get("followUp"):
        extra = (f'<details class="follow-update"><summary>后续核验　{escape(follow["asOf"][:10])} UTC</summary>'
                 f'<p>{escape(follow["text"])}</p><a href="./articles/{escape(follow["contentId"])}/">阅读更新与来源 →</a></details>')
    return (extra + f'<nav class="series-end" aria-label="连续阅读"><h2>{escape(series["label"])}</h2>'
            f'<ol start="{series["start"]+1}">{"".join(links)}</ol></nav>')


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
    if record.get("reading"):
        text = reading_html(record["reading"], item)
    cover = "" if any(record.get("reading", {}).get(k) for k in ("visual","timeline")) else cover_html(item)
    origins = "".join(
        f'<li id="source-{index}"><a href="{escape(row["url"])}" rel="noopener noreferrer">{escape(row["label"])}</a></li>'
        for index, row in enumerate(item["sources"], 1)
    )
    source_date = item.get("sourcePublishedAt")
    date = f'<time datetime="{escape(source_date)}">{escape(source_date[:10])}</time>' if source_date else ""
    return (
        f'<main id="app" class="shell" tabindex="-1" data-content-id="{item["contentId"]}">'
        f'<article class="article"><header><p class="range-caption">{NAMES[item["kind"]]} {date}</p>'
        f'<h1>{escape(item.get("displayTitle", item["title"]))}</h1><p class="dek">{escape(item["summary"])}</p></header>'
        f'{cover}<div class="body">{text}{exhibit_tables(body)}{sequence_html(record)}{next_html(record)}{company_cards(body)}{glossary_html(body)}</div>'
        + (f'<section aria-label="来源"><h2>来源</h2><ul class="all-links">{origins}</ul></section>' if origins else "")
        + "</article></main>"
    )


def write_article_pages(output, template, records):
    for record in records:
        item = record["item"]
        content = main_content(record)
        title = escape(item.get("displayTitle", item["title"])) + " · 全球新闻动态"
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
