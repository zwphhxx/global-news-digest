"""Describe gaps in the incremental collection receipts without inferring coverage."""
from datetime import datetime, timedelta


SCOPES = {
    "分频道": {
        "国际外交": ("un", "un-sg", "eu", "wto"),
        "战争安全": ("bbc-world", "un-geneva", "france24"),
        "宏观": ("census", "fed-policy", "ecb", "boj"),
        "资本市场": ("sec", "guardian-money"),
        "商业企业": ("canada-business", "bbc-business", "guardian-business"),
        "AI与软件": ("mit-ai", "aws-ml", "azure", "github"),
        "半导体与先进制造": ("arm", "semiconductor", "mit-chip", "nvidia"),
        "能源与商品": ("eia", "mit-energy", "techx-energy"),
        "科学前沿": ("nsf", "phys", "quanta", "esa"),
        "医学与生命科学": ("bbc-health", "cbc-health", "phys-biology"),
        "环境与气候": ("noaa", "phys-earth", "guardian-environment"),
        "社会与公共政策": ("bbc-education", "unevoc", "npr"),
    },
    "分地区": {
        "全球": ("un", "bbc-world", "wto"), "中国": ("un-cn",),
        "北美": ("bbc-world-us_and_canada", "canada-news", "npr"),
        "欧洲": ("bbc-world-europe", "eu-news"), "日韩": ("boj", "japan"),
        "东南亚": ("cna",), "南亚": ("UN-Asia", "bbc-world-asia"),
        "中东": ("bbc-world-middle_east",), "非洲": ("bbc-world-africa",),
        "拉美": ("bbc-world-latin_america", "france24-es"), "大洋洲": ("australia-news", "rbnz"),
    },
    "中国大陆三线": {"政策": (), "财经": (), "民生与公共安全": ()},
}


def gap_summary(report, expected_feeds, now):
    by_feed = {row["feed"]: row for row in report.get("health", [])}
    gaps = {}
    for feed in sorted(expected_feeds):
        row = by_feed.get(feed)
        if not row:
            gaps[feed] = "unchecked"
            continue
        if row.get("error"):
            gaps[feed] = "fetch_failed"
            continue
        try:
            checked = datetime.fromisoformat(row["checked"])
            if checked.tzinfo is None:
                raise ValueError("Missing timezone")
        except (KeyError, TypeError, ValueError):
            gaps[feed] = "stale_or_invalid"
            continue
        if checked < now - timedelta(hours=2) or checked > now:
            gaps[feed] = "stale_or_invalid"
    return {
        "asOf": now.isoformat(),
        "expectedFeedCount": len(expected_feeds),
        "gaps": gaps,
        "coverage": report.get("coverage", {}),
        "sourceScopes": {
            group: {scope: {"feeds": {feed: gaps.get(feed, "metadata_checked") for feed in feeds},
                            "independentReviewRequired": True} for scope, feeds in scopes.items()}
            for group, scopes in SCOPES.items()
        },
        "priorityLeadIds": [
            row["id"] for row in report.get("candidates", [])
            if row.get("reviewPriority") in ("S", "A", "unrated")
        ],
    }


def gap_brief(gaps, run_id):
    """Index only. Successful feed retrieval is never proof of editorial coverage."""
    return dict(runId=run_id, asOf=gaps["asOf"], expected=gaps["expectedFeedCount"],
                priorityCount=len(gaps["priorityLeadIds"]), failedOrUnchecked=gaps["gaps"],
                reviewScopes={group: [name for name, scope in scopes.items()
                                      if not scope["feeds"] or any(status != "metadata_checked"
                                                                  for status in scope["feeds"].values())]
                              for group, scopes in gaps["sourceScopes"].items()},
                independentReviewRequired=True)
