"""Collect RSS/Atom metadata into a bounded editorial inbox. No publishing."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

if __package__:
    from .collect_voices import OFFICIAL, clean, date, official_entries, safe_url
    from .reading_supply import tags
    from .verified_voices import shortlist
else:
    from collect_voices import OFFICIAL, clean, date, official_entries, safe_url
    from reading_supply import tags
    from verified_voices import shortlist

ROOT = Path(__file__).resolve().parents[1]
EXTRA = json.loads((Path(__file__).with_name("radar-feeds.json")).read_text())
FEEDS = {**{k: v[1] for k, v in OFFICIAL.items() if k not in {"nasa", "statcan"}}, **EXTRA}


def canonical(url):
    if not safe_url(url) or len(url) > 1500 or re.search(r"[\s\\]", url):
        return ""
    u = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
             if not k.lower().startswith(("utm_", "fbclid", "gclid"))]
    return urlunsplit(("https", u.netloc.lower(), u.path, urlencode(query), ""))


def pull(name, now, fetch=official_entries):
    rows = []
    try:
        for title, link, published, _ in fetch(FEEDS[name]):
            try:
                when = datetime.fromisoformat(date(published))
                title = clean(title)[:220]
                link = canonical(link)
                if title and link and now-timedelta(hours=72) <= when <= now+timedelta(minutes=5):
                    rows.append((link, name, when.isoformat(), title))
            except (ValueError, TypeError, OverflowError, AttributeError):
                continue
    except Exception as exc:
        return name, [], type(exc).__name__
    return name, rows, ""


def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS leads (url TEXT PRIMARY KEY, feed TEXT, published TEXT, title TEXT);
    CREATE TABLE IF NOT EXISTS lead_revisions (
        url TEXT PRIMARY KEY, published TEXT NOT NULL, title TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS health (feed TEXT PRIMARY KEY, checked TEXT, error TEXT, found INTEGER);
    CREATE TABLE IF NOT EXISTS desk_priority (url TEXT PRIMARY KEY, expires TEXT);
    CREATE TABLE IF NOT EXISTS spend (day TEXT PRIMARY KEY, reserved INTEGER, usage_json TEXT);
    """)


def collect(db, now, names, fetch=official_entries):
    with ThreadPoolExecutor(max_workers=5) as pool, db:
        counts = Counter()
        for name, rows, error in pool.map(lambda n: pull(n, now, fetch), names):
            db.execute("INSERT OR REPLACE INTO health VALUES(?,?,?,?)",
                       (name, now.isoformat(), error, len(rows)))
            counts["failed" if error else "checked"] += 1
            for row in rows:
                inserted = db.execute("INSERT OR IGNORE INTO leads VALUES(?,?,?,?)", row).rowcount
                counts["new"] += inserted
                if not inserted:
                    url, feed, published, title = row
                    changed = db.execute(
                        "UPDATE leads SET feed=?, published=?, title=? WHERE url=? AND published<? AND title<>?",
                        (feed, published, title, url, published, title),
                    ).rowcount
                    if changed:
                        db.execute("INSERT OR REPLACE INTO lead_revisions VALUES(?,?,?)", (url, published, title))
                        counts["updated"] += 1
        cutoff = (now - timedelta(days=7)).isoformat()
        db.execute("DELETE FROM leads WHERE published < ?", (cutoff,))
        db.execute("DELETE FROM lead_revisions WHERE published < ?", (cutoff,))
    return dict(counts)


def candidates(db, now, published, limit=40, *, lookback=timedelta(hours=48)):
    known = set(published)
    out, host_count = [], Counter()
    for url, feed, stamp, title, revision in db.execute(
            """SELECT l.url,l.feed,l.published,l.title,r.url FROM leads l
               LEFT JOIN lead_revisions r ON r.url=l.url AND r.published=l.published AND r.title=l.title
               WHERE l.published >= ? ORDER BY l.published DESC,l.url LIMIT 1500""",
            ((now-lookback).isoformat(),)):
        key = re.sub(r"\W+", "", title.casefold())
        host = urlsplit(url).hostname
        if (url in known and not revision) or key in known or host_count[host] >= 4:
            continue
        host_count[host] += 1
        known.update((key, url))
        identity = f"{url}\n{stamp}\n{title}" if revision else url
        out.append(dict(feed=feed, url=url, title=title, published=stamp, revised=bool(revision),
                        id=sha256(identity.encode()).hexdigest()[:16]))
        if len(out) >= limit:
            break
    return out


def snapshot(content, now):
    """Demand proxy, not individual user analytics. Only reference archived sources."""
    known, groups = set(), Counter()
    for p in sorted((content / "editions").glob("issue-*.json"), reverse=True)[:200]:
        issue = json.loads(p.read_bytes())
        when = datetime.fromisoformat(issue["windowEnd"].replace("Z", "+00:00"))
        if not now-timedelta(days=3) <= when <= now:
            continue
        for row in issue["stories"]:
            known.add(re.sub(r"\W+", "", row["title"].casefold()))
            for source in row.get("sources", []):
                known.add(canonical(source.get("url", "")))
            for label in tags(row["title"], row.get("channel")):
                groups[label] += 1
    return known, groups


def prioritize(db, now, leads, desk):
    """Carry only source identities forward. Text and prompts never become news."""
    if desk.get("status") != "review":
        return
    urls = {lead["id"]: lead["url"] for lead in leads}
    with db:
        db.execute("DELETE FROM desk_priority")
        for item in desk.get("suggestions", [])[:5]:
            if item["id"] in urls:
                db.execute("INSERT OR IGNORE INTO desk_priority VALUES(?,?)",
                           (urls[item["id"]], (now + timedelta(hours=24)).isoformat()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--daily", action="store_true")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    args.out.mkdir(exist_ok=True, parents=True)
    args.state.parent.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(args.state)
    init(db)
    # The daily digest reuses the hourly cache, even if a feed is unavailable.
    names = list(FEEDS) if args.all else list(FEEDS)[now.hour % 4::4]
    stats = {} if args.daily and not args.all else collect(db, now, names)
    known, count = snapshot(ROOT / "content", now)
    leads = candidates(db, now, known, lookback=timedelta(hours=72 if args.daily else 48))
    report = dict(asOf=now.isoformat(), stats=stats, coverage=count, candidates=leads,
                  health=[dict(zip(("feed","checked","error","found"), row))
                          for row in db.execute("SELECT * FROM health ORDER BY feed")])
    if args.daily:
        if __package__:
            from .reading_brief import briefing
        else:
            from reading_brief import briefing
        # Reserve a few of the 20 positions for sources that support a direct check.
        review = []
        for row in shortlist(db, now, set()):
            if row["url"] not in known and re.sub(r"\W+", "", row["title"].casefold()) not in known:
                review.append({**row, "id": sha256(row["url"].encode()).hexdigest()[:16]})
        distinct = {}
        for row in [*review[:6], *leads]:
            distinct.setdefault(row["url"], row)
        report["candidates"] = leads = list(distinct.values())[:40]
        report["desk"] = briefing(db, now, leads, count)
        prioritize(db, now, leads, report["desk"])
    (args.out / "inbox.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print("Feed health:", stats, "unverified leads:", len(leads), "recent coverage:", dict(count))
    if stats and not stats.get("checked"):
        print("::warning::No feed confirmed in this window. Do not interpret as no news.")


if __name__ == "__main__":
    main()
