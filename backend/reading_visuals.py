"""Allow only local, reviewed diagrams and finite, sourced comparisons."""
from math import isfinite
from pathlib import Path
import json

ATLAS = json.loads(Path(__file__).with_name("atlas.json").read_text())

DIAGRAMS = {"radiant", "colombia-venezuela"}


def make_visual(spec, sources):
    if not spec:
        return None
    if spec.get("source") not in sources or not spec.get("title") or not spec.get("caption"):
        raise ValueError("An article visual needs a cited source and caption")
    if spec.get("diagram"):
        if spec["diagram"] not in DIAGRAMS:
            raise ValueError("Unreviewed diagram")
        return spec
    series = spec["series"]
    if not 1 <= len(series) <= 4:
        raise ValueError("Invalid chart series")
    for s in series:
        if not s.get("label") or not 2 <= len(s["bars"]) <= 8:
            raise ValueError("Invalid chart rows")
        for name,value in s["bars"]:
            if not name or type(value) not in (int,float) or not isfinite(value) or value < 0:
                raise ValueError("Invalid chart value")
        if max(v for _,v in s["bars"]) <= 0:
            raise ValueError("Empty chart")
    return spec


def add_locator(record):
    item, reading = record["item"], record["reading"]
    if not item.get("sources") or reading.get("visual") or reading.get("timeline"):
        return
    headline = item.get("displayTitle") or item["title"]
    matches = [(key, m) for key,m in ATLAS.items() if any(w in headline for w in m["match"])
               and (not m["when"] or any(w in headline for w in m["when"]))]
    if len(matches) != 1:
        return
    key, m = matches[0]
    reading["visual"] = dict(diagram="atlas-"+key, title=m["title"], source=item["sources"][0]["url"],
                             caption="、".join(m["names"])+"区位示意。颜色仅用于定位，不表示事件影响范围。")
