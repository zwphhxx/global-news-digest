"""Build reading aids from verified article rows, reviewed notes and the existing glossary."""
from urllib.parse import urlsplit


def enrich(record, notes):
    item, body, reading = record["item"], record["body"], record["reading"]
    published = {s["url"] for s in item["sources"]}
    plan = notes.get(item["contentId"])
    blocks = reading["blocks"]
    if plan:
        for row in [plan["primer"], plan["answer"], *([plan["diagram"]] if "diagram" in plan else [])]:
            if row.get("wiki"):
                url = urlsplit(row["wiki"])
                if row is not plan["primer"] or url.scheme != "https" or url.hostname not in ("zh.wikipedia.org","en.wikipedia.org") or not url.path.startswith("/wiki/"):
                    raise ValueError("Unverified primer URL")
                continue
            if not row["refs"] or not set(row["refs"]) <= published:
                raise ValueError("Unverified explainer source for " + item["contentId"])
        reading["primer"] = plan["primer"]
        reading["answer"] = plan["answer"]
        if chart := plan.get("diagram"):
            if not 2 <= len(chart["steps"]) <= 5 or chart["kind"] not in ("flow","compare"):
                raise ValueError("Invalid explanation diagram")
            reading["diagram"] = chart
        return

    # Only move a paragraph if the identical text still exists after sentence deduplication.
    def take(predicate, limit):
        for block in list(blocks):
            for row in list(block["rows"]):
                if not row["refs"] or len(row["text"]) != 1:
                    continue
                text = row["text"][0]
                if not 20 <= len(text) <= limit or not predicate(block["heading"], text):
                    continue
                block["rows"].remove(row)
                if not block["rows"]:
                    blocks.remove(block)
                return {"text":text, "refs":row["refs"]}

    background = body.get("background")
    primer = take(lambda h,t: h == "第一次了解" or (
        not h and t == background and (body.get("contextSources") or {}).get("background")), 220)
    if primer:
        reading["primer"] = primer
    else:
        lead = item.get("displayTitle",item["title"])+" "+item["summary"]
        entries = [*(body.get("glossary") or []), *(body.get("companies") or [])]
        generic = {"美国国家航空航天局","人工智能","董事会","人质","财年","数据中心","停火","基辅"}
        for g in sorted(entries,key=lambda g:(g["term"] in generic,not g.get("relevance"),not g.get("example"))):
            if not (urlsplit(g.get("url","")).hostname or "").endswith(".wikipedia.org"):
                continue
            if not any(len(w)>=2 and w in lead for w in [g["term"],*g.get("aliases",[])]):
                continue
            text = g["definition"]
            if 18 <= len(text) <= 180 and text not in lead:
                reading["primer"] = {"term":g["term"],"text":text,"wiki":g["url"],"refs":[]}
                break

    reason = take(lambda h,t: h == "为什么会这样" or (
        not h and t == body.get("why") and (body.get("contextSources") or {}).get("why")), 420)
    if reason:
        reason["question"] = "为什么会这样" if any(
            s.get("title") == "为什么会这样" for s in body.get("sections",[]) if isinstance(s,dict)
        ) or "为什么会这样" in (body.get("paragraphHeadings") or []) else "为什么值得关注"
        reading["answer"] = reason
    elif item["kind"] == "voice":
        context = body.get("readingContext") or {}
        row = take(lambda h,t: not h and t == context.get("text"), 320)
        if row:
            reading["answer"] = dict(row,question="这番话回应了什么？" if item["format"]=="statement" else "这场讨论从何而来？")
