"""Cross-desk ranking. Keep the evidence for every point in the home index."""
import re
from urllib.parse import urlsplit

BROAD = re.compile(r"全球|跨国|多国|全国|欧盟|联合国|G20|北约|世卫|十国|国际货币基金|央行|中央银行|美联储|联储|银行体系|全国性|\d{2,}个?(?:省|州|国)|亿人|百万人|跨境|国际航运")
SYSTEM = re.compile(r"利率决策|政策利率|货币政策|金融稳定|系统性|银行体系|准备金|主权债|全国停|全国性|大范围停|全球供应链|全国召回|跨境支付|关税|停火协议|宣战|全国大选|总统选举|国际条约|公共卫生紧急")
STRUCTURAL = re.compile(r"立法|法案|宪法|最高法院|协定|条约|改革|大选|禁令|制裁|税率|全国|长期|协议|监管规则")
ROUTINE = re.compile(r"定增|增发|回购|增持|减持|分红|股东大会|注册批复|同意注册|转股价|可转债|增资扩股|质押|解禁|月度营收|业绩预告|募集资金|关联交易")
SEVERE = re.compile(r"(?:\d{2,}|数十|上百|数百)人(?:死亡|遇难|丧生)|紧急状态|大规模撤离|重大灾害")


def score(record, grade, age_hours):
    item, body = record["item"], record["body"]
    kind = item["kind"]
    title = item.get("title", "")
    text = title + " " + str(body.get("impactScope") or item.get("summary", ""))[:280]
    hosts = set()
    for s in item.get("sources", []):
        try:
            host = (urlsplit(s.get("url") or "").hostname or "").removeprefix("www.")
        except ValueError:
            continue
        if host:
            hosts.add(host)
    signals = body.get("frontPage")
    if not isinstance(signals, dict) or not str(signals.get("reason") or "").strip():
        signals = {}
    scope = signals.get("scope")
    systemic = bool(SYSTEM.search(text))
    broad = bool(BROAD.search(text)) or systemic
    structural = bool(STRUCTURAL.search(text)) or systemic
    severe = bool(SEVERE.search(text))
    routine = kind == "company" and bool(ROUTINE.search(title))
    impact = {"global":30, "national":25, "sector":16, "local":10, "issuer":5}.get(str(scope))
    if impact is None:
        impact = 27 if broad else 21 if structural or severe else 13 if kind == "news" else 9
    if routine:
        impact = min(impact, 7)
    weight = {"S":25, "A":19, "B":11, "C":4}.get(grade, 8)
    if grade != "S" and (systemic or severe or body.get("homepagePriority") == 3):
        weight = min(24, weight+3)
    depth = sum(bool(body.get(k)) for k in ("impact", "why", "background", "glossary", "evidence"))
    parts = dict(impact=impact, significance=weight, freshness=round(max(0,15-age_hours*15/24),1),
                 lasting=10 if structural else 6 if broad or severe else 3,
                 sources=min(10, len(hosts)*3 + int(len(hosts)>=3)),
                 clarity=min(10, 2+depth*2))
    total = round(sum(parts.values()), 1)
    qualifies = grade in ("S","A") and bool(item.get("sources")) and not routine
    if kind != "news":
        qualifies = qualifies and len(hosts)>=2 and impact>=24 and (
            systemic or (grade=="S" and broad) or signals.get("systemic") is True)
    if signals.get("material") is False or record.get("series",{}).get("followUp"):
        qualifies = False
    return dict(score=total, parts=parts, lead=bool(qualifies), grade=grade)


def sort_key(item):
    rank = item["frontRank"]
    return (not (rank["lead"] and rank["grade"]=="S"), not rank["lead"], -rank["score"],
            item["contentId"])
