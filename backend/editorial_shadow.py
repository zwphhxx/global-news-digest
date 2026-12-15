"""Record what Kimi would refer and draft without changing the live review queue."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3

from .editorial_gaps import gap_summary
from .major_filter import DISPOSITIONS, ROUTE_URGENT, can_hold, dispositions, receipt
from .major_review import recent_archives, select_new
from .source_radar import FEEDS


def observe(db, report, editions, *, assess=dispositions, dispatch=False, routing=False):
    now = datetime.fromisoformat(report["asOf"]).astimezone(timezone.utc)
    eligible = [row for row in report["candidates"]
                if row.get("reviewPriority") in ("S", "A") or ROUTE_URGENT.search(row["title"])]
    rows = select_new(eligible, [], [], editions)
    result = gap_summary(report, FEEDS, now)
    result.update(status="no_candidates", runId=os.getenv("GITHUB_RUN_ID"), inboxAsOf=report["asOf"],
                  candidateCount=len(rows), results=[], reviewDispatch=dispatch)
    hour = now.strftime("%Y-%m-%dT%H")
    # A periodic shadow run must not reserve the actual dispatch's evidence slot.
    reservation = f"{hour}-dispatch" if dispatch else hour
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS editorial_shadow(hour TEXT PRIMARY KEY)")
        db.execute("CREATE TABLE IF NOT EXISTS editorial_shadow_window(id INTEGER PRIMARY KEY, started TEXT NOT NULL)")
        db.execute("INSERT OR IGNORE INTO editorial_shadow_window VALUES (1, ?)", (now.isoformat(),))
        started, = db.execute("SELECT started FROM editorial_shadow_window WHERE id=1").fetchone()
        stop = datetime.fromisoformat(started) + timedelta(hours=24)
        result.update(windowStart=started, windowEnd=stop.isoformat())
        if now >= stop and not routing:
            return {**result, "status": "observation_ended"}
        if not rows:
            return result
        db.execute("DELETE FROM editorial_shadow WHERE hour < ?", ((now - timedelta(days=8)).isoformat()[:13],))
        reserved = db.execute("INSERT OR IGNORE INTO editorial_shadow VALUES (?)", (reservation,)).rowcount
    if not reserved:
        return {**result, "status": "already_attempted"}
    assessed = assess(rows)
    originals = {row["id"]: row for row in rows}
    for item in assessed:
        original = originals[item["id"]]
        item.update(url=original["url"], published=original["published"], title=original["title"])
    proposed = sum(can_hold(originals[row["id"]], row) for row in assessed)
    examined = sum(row["decision"] in DISPOSITIONS for row in assessed)
    unavailable = sum(row["decision"] == "review_unavailable" for row in assessed)
    result.update(status="unavailable" if unavailable else "observed", examined=examined,
                  wouldHold=proposed, wouldAvoidWake=bool(rows) and proposed == len(rows), results=receipt(assessed))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--inbox", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--dispatch", action="store_true")
    parser.add_argument("--routing", action="store_true")
    args = parser.parse_args()
    report = json.loads(args.inbox.read_bytes())
    with sqlite3.connect(args.state) as db:
        result = observe(db, report, recent_archives(Path("content/editions")),
                         dispatch=args.dispatch, routing=args.routing)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print("Editorial shadow", {key: result.get(key) for key in
                               ("status", "candidateCount", "examined", "wouldHold", "wouldAvoidWake")})


if __name__ == "__main__":
    main()
