"""Turn frozen evidence into a reading order shared by static HTML and the reader."""
import re

if __package__:
    from .reading_visuals import make_visual
else:
    from reading_visuals import make_visual

WORKFLOW = re.compile(r"^(?:(?:跨窗口补报|跨窗补报|独立补报|跨窗口补发|补报说明)[。．，：:、\s]*)+")
END = re.compile(r"(?<=[。！？])")


def clean(text):
    if not isinstance(text, str):
        return ""
    text = WORKFLOW.sub("", text.strip())
    # In older editions these notes are also suffixes, sometimes after dated evidence.
    text = re.sub(r"本期为(\d+月\d+日)机构发布的补报", r"相关机构于\1发布消息", text)
    text = text.replace("本次补报反映", "这一情况反映").replace("在上一窗口截止前，属于本轮补报，", "")
    text = text.replace("决议时间略早于本期窗口，补报。", "").replace("本条属前窗口补报。", "")
    text = text.replace("在本窗口跟进", "随后跟进").replace("。补报，", "。")
    return re.sub(r"[；，](?:列|本次按)?(?:跨窗口)?(?:重要|科学)?补报(?=。|$)", "", text).strip()


def parts(value):
    return [v for x in (value if isinstance(value, list) else [value]) if (v := clean(x))]


def reading_edition(record, edits):
    item, body = record["item"], record["body"]
    kind = item["kind"]
    if isinstance(body.get("update"), str):
        update = clean(body["update"])
        # The update field doubles as an editor's intake reason. Keep the original in the frozen issue.
        if re.search(r"补报|跨窗口|本窗口|未入库|生产归档|补发上期|补发此前|补发上一|前一窗口", update):
            update = ""
        record["body"] = body = {**body, "update": update}
    patch = edits.get(item["contentId"], {})
    sources = [s["url"] for s in item["sources"]]
    if patch and patch["source"] not in sources:
        raise ValueError("Review changed source for " + item["contentId"])
    title = clean(item["title"])
    if kind == "voice" and item["format"] == "trend":
        title = title.removeprefix("热搜｜").strip()
    if kind == "company":
        title = re.sub(r"([：:])\d{1,2}月\d{1,2}日披露(?=.{6})", r"\1", title)
        if item["sources"] and len(item["sources"][0]["label"]) > 24:
            item["sourceLabel"] = "公司公告" if "公告" in item["sources"][0]["label"] else "披露文件"
    display = patch.get("headline", title)
    if display != item["title"]:
        item["displayTitle"] = display
    short = patch.get("short", display)
    if short != item["title"]:
        item["shortTitle"] = short

    intro = clean(patch.get("lead", item["summary"]))
    context = body.get("trendContext") or body.get("readingContext") or {}
    original = clean(context.get("text"))
    if not patch and kind != "news" and len(intro) > 60:
        first = END.split(intro)[0]
        if len(first) >= 15:
            intro = first
    full_intro = clean(item["summary"])
    item["summary"] = intro
    seen = set()
    blocks = []
    def unique(text):
        result = []
        for sentence in END.split(text):
            key = re.sub(r"\s+", "", sentence).rstrip("。！？")
            if key and key not in seen:
                seen.add(key)
                result.append(sentence)
        return "".join(result).strip()
    unique(intro)

    def add(heading, paragraphs, refs=()):
        text = [fresh for p in parts(paragraphs) if (fresh := unique(p))]
        if not text:
            return
        urls = list(dict.fromkeys(url for url in refs if url in sources))
        if not blocks or blocks[-1]["heading"] != heading:
            blocks.append({"heading": heading, "rows": []})
        blocks[-1]["rows"].append({"text": text, "refs": urls})

    lead_refs = sources[:1] if kind != "news" else []
    if patch.get("brief"):
        if kind != "voice" or not patch.get("lead") or not patch.get("leadRefs"):
            raise ValueError("A short voice requires a sourced lead")
    elif patch.get("replaceBody"):
        if not patch.get("notes") or not patch.get("leadRefs"):
            raise ValueError("Replacement requires cited notes and lead")
    elif kind == "news":
        for section in body.get("sections", []):
            add(clean(section.get("title")), section.get("paragraphs"), section.get("sourceUrls") or [])
        add("", body.get("details"), sources[:1])
        # Keep authored questions. Avoid repeating intake summaries after a full narrative.
        has_story = bool(body.get("sections") or body.get("details"))
        groups = [("", ("status",) if has_story else ("update", "status")),
                  ("", ("background",)), ("", ("why", "impactScope", "impact")), ("", ("watch",))]
        for heading, fields in groups:
            for key in fields:
                add("" if item["format"] == "brief" else heading, body.get(key),
                    (body.get("contextSources") or {}).get(key) or [])
        if body.get("evidence"):
            add("核实说明", body["evidence"], (body.get("contextSources") or {}).get("evidence") or [])
    else:
        paragraphs = parts(body.get("paragraphs"))
        if kind == "company":
            lead_refs = sources[:1]
            for i, p in enumerate(paragraphs):
                heads = body.get("paragraphHeadings") or []
                add(clean(heads[i]) if i and i < len(heads) else "", p, sources[:1])
        elif item["format"] == "trend":
            urls = [r["url"] for r in context.get("sources", []) if r.get("url") in sources]
            lead_refs = urls if original and intro in original else []
            add("", original, urls)
            add("上榜原词" if original else "", paragraphs, sources[:1])
        else:
            add("", paragraphs, sources[:1])
            add("", original, [s.get("url") for s in context.get("sources", [])])
    if not patch and kind != "news" and full_intro.startswith(intro) and full_intro != intro:
        add("", full_intro, lead_refs)
    for row in patch.get("notes", []):
        if not row["refs"] or not set(row["refs"]).issubset(sources):
            raise ValueError("Unlisted source in reading notes")
        add(row["heading"], row["text"], row["refs"])
    lead_refs = patch.get("leadRefs", lead_refs)
    if not set(lead_refs).issubset(sources):
        raise ValueError("Unlisted lead source")
    result = {"blocks": blocks, "leadRefs": lead_refs}
    if visual := make_visual(patch.get("visual"), sources):
        result["visual"] = visual
    if timeline := patch.get("timeline"):
        if not clean(timeline["title"]) or len(timeline["rows"]) < 2:
            raise ValueError("Missing timeline heading or dates")
        for row in timeline["rows"]:
            if not clean(row["text"]) or not clean(row["label"]) or not row["refs"] or not set(row["refs"]).issubset(sources):
                raise ValueError("Invalid date or unlisted timeline source")
        result["timeline"] = timeline
    return result
