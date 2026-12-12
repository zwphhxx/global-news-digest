"""Curated event sequences. Only explicit single-event topics may self-start."""
from collections import defaultdict
from datetime import datetime, timedelta
from difflib import SequenceMatcher
import re


def instant(item):
    return datetime.fromisoformat(item["windowEnd"].replace("Z", "+00:00"))


def title(item):
    return item.get("displayTitle") or item["title"]


def distinct(rows, item):
    for old in rows[-12:]:
        if old.get("updateId") and item.get("updateId") == old["updateId"]:
            return False
        if item["sources"][0]["url"].split("#")[0] == old["sources"][0]["url"].split("#")[0]:
            return False
        if any(SequenceMatcher(None, a, b).ratio() > .87 for a,b in (
                (title(old), title(item)), (old["summary"], item["summary"]))):
            return False
    return True


def compile_series(records, rules):
    by_id = {r["item"]["contentId"]: r for r in records}
    topics = defaultdict(list)
    for r in records:
        i = r["item"]
        if i["kind"] == "news" and i.get("topicId") and i.get("sources") and i.get("summary"):
            topics[i["topicId"]].append(i)
    # A broad topic (e.g. public infrastructure) cannot establish a sequence.
    definitions = dict(rules)
    for topic in topics:
        if re.fullmatch(r"series-[a-z0-9-]{4,90}", topic) and topic not in definitions:
            definitions[topic] = {"label": topics[topic][0].get("topicLabel"), "nodes": [], "match":[]}
    for topic, rule in definitions.items():
        if not rule.get("label"):
            continue
        authored = {n["id"]: n for n in rule["nodes"]}
        rows = []
        for i in sorted(topics[topic], key=lambda i:(instant(i),i["contentId"])):
            cid = i["contentId"]
            if cid not in authored:
                if rule.get("through") and instant(i) <= datetime.fromisoformat(rule["through"]):
                    continue
                if authored and (not rows or instant(i) <= instant(rows[-1]) or
                        not any(w.casefold() in title(i).casefold() for w in rule["match"])):
                    continue
                if rows and instant(i)-instant(rows[-1]) > timedelta(days=60):
                    continue
                if not distinct(rows,i):
                    continue
            elif authored[cid]["source"] not in {s["url"] for s in i["sources"]}:
                raise ValueError("Review event source "+cid)
            rows.append(i)
        if len(rows) < 2:
            continue
        ids = {i["contentId"] for i in rows}
        steps = []
        for i in rows:
            cid = i["contentId"]
            note = authored.get(cid, {})
            steps.append(dict(contentId=cid, kind=i["kind"], title=note.get("delta") or title(i),
                              windowEnd=i["windowEnd"], **({"check":note["check"]} if note.get("check") else {})))
        for index,i in enumerate(rows):
            r = by_id[i["contentId"]]
            # One bounded window per article plus the latest step for long series.
            start = max(0,min(index-5,len(rows)-12))
            r["series"] = dict(id=topic, label=rule["label"], count=len(rows), start=start,
                               steps=steps[start:start+12], latest=steps[-1])
            # Old articles retain their original text. Date the supplement by the later publication.
            if index < len(rows)-1 and instant(rows[-1]) > instant(i):
                latest = rows[-1]
                text = steps[-1].get("check") or latest["summary"]
                if text and text != i["summary"]:
                    r["series"]["followUp"] = dict(text=text, asOf=latest["windowEnd"],
                                                   contentId=latest["contentId"])
            if "nextReads" in r:
                r["nextReads"] = [c for c in r["nextReads"] if c["contentId"] not in ids]


def directory(ranked):
    result = {}
    for record in ranked:
        s = record.get("series")
        if not s or s["id"] in result or s["latest"]["contentId"] != record["item"]["contentId"]:
            continue
        result[s["id"]] = {k:s[k] for k in ("id","label","count","steps")}
        if len(result) == 36:
            break
    return list(result.values())
