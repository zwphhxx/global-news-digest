"""Build a bounded set of explainable follow-ups, independent of the home/search index."""
import re
from collections import defaultdict, deque
from datetime import date
from difflib import SequenceMatcher

SLOT = ("了解前因", "换个角度", "深入了解")
# A shared country or news source is not an editorial relationship.
# New glossary entries are opt-in here, never automatic recommendation signals.
SUBJECTS = {
    "采购经理指数", "数据泄露", "数据中心", "国内生产总值", "马航370号班机",
    "出口管制", "政策利率", "每日天文一图", "临时保护身份", "转股价格",
    "中央经济工作会议", "比特币", "密码学", "牛顿运动定律", "双子座流星雨",
    "法厄同小行星", "资本公积", "资产支持证券", "宪法修正案",
    "OpenAI", "Anthropic", "英伟达", "Adobe", "Grok", "Rapidus", "香料航空",
}


def key(text):
    return re.sub(r"[\W_]+", "", text.casefold())


def title(i):
    return i.get("displayTitle") or i["title"]


def day(i):
    return date.fromisoformat(i["windowEnd"][:10])


def signals(r):
    item, body = r["item"], r["body"]
    if item.get("topicId") and item.get("topicLabel"):
        yield "topic", item["topicId"], item["topicLabel"]
    for field in ("companies", "glossary"):
        for entry in body.get(field, []):
            term = entry["term"]
            if field == "glossary" and term not in SUBJECTS:
                continue
            if any(name in title(item) for name in [term, *entry.get("aliases", [])] if len(name) >= 2):
                yield field, entry["url"], term


def attach_paths(records, manual):
    lookup = {r["item"]["contentId"]: r["item"] for r in records}
    buckets = defaultdict(lambda: deque(maxlen=24))
    options = defaultdict(dict)

    def offer(a, b, label, reason, score):
        if a == b or a not in lookup or b not in lookup or label not in SLOT or not reason.strip():
            return
        left, right = lookup[a], lookup[b]
        if left.get("eventId") and left["eventId"] == right.get("eventId"):
            return
        if score <= options[a].get(b, (0,))[0]:
            return
        if SequenceMatcher(None, key(title(left)), key(title(right))).ratio() >= .8:
            return
        if score < 100 and {s["url"].split("#")[0] for s in left["sources"]} & {
                s["url"].split("#")[0] for s in right["sources"]}:
            return
        options[a][b] = score, label, reason
        if len(options[a]) > 12:
            del options[a][min(options[a], key=lambda x: options[a][x][0])]

    for r in sorted(records, key=lambda r:r["item"]["windowEnd"]):
        item = r["item"]
        for kind, identifier, text in signals(r):
            recent = buckets[kind, identifier]
            for other in reversed(recent):
                distance = (day(item)-day(other)).days
                if distance > 60:
                    break
                if kind == "topic" and re.search("其他|综合|未分类|地区动态",text):
                    continue
                for one, two in ((item,other),(other,item)):
                    cross = one["kind"] != two["kind"]
                    earlier = two["windowEnd"] < one["windowEnd"]
                    label = SLOT[1] if cross else SLOT[0] if earlier and kind == "topic" else SLOT[2]
                    if kind == "topic":
                        reason = ("回看此前报道" if earlier else "接着看后续报道") + "，对照「" + text + "」的变化。"
                    else:
                        reason = f"同样涉及「{text}」，" + {"voice":"看看相关讨论从何而来。",
                                  "company":"看看公司披露了哪些细节。","news":"对照另一篇报道的事实与背景。"}[two["kind"]]
                    offer(one["contentId"],two["contentId"],label,reason,
                          (75 if kind=="topic" else 58) + 12*cross - min(distance,45))
            recent.append(item)
    for a, rows in manual.items():
        for rank, (b, label, reason) in enumerate(rows):
            offer(a,b,label,reason,200-rank)
    for r in records:
        pool = options[r["item"]["contentId"]]
        choices, seen = [], set()
        for b in sorted(pool, key=lambda b:(-pool[b][0],b)):
            i = lookup[b]
            marker = i.get("eventId") or key(title(i))
            if marker in seen or any(SequenceMatcher(None,key(row["title"]),key(title(i))).ratio()>=.78 for row in choices):
                continue
            seen.add(marker)
            _,label,reason = pool[b]
            choices.append(dict(contentId=b,kind=i["kind"],title=title(i),label=label,reason=reason))
            if len(choices) == 5:
                break
        if choices:
            r["nextReads"] = choices
