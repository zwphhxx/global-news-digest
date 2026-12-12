"""Allow only local, reviewed diagrams and finite, sourced comparisons."""
from math import isfinite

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
