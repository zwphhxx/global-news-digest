"""One combined #80 handoff per due focus slot, with a cloud-only backup."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .editorial_gaps import gap_summary
from .edition_validation import timestamp
from .review_brief import compact
from .source_radar import FEEDS

ZONE = timezone(timedelta(hours=8))
START = datetime(2026, 12, 16, tzinfo=ZONE)
BRANCH = "gnd-major-review"


def slots(now, done=()):
    local = now.astimezone(ZONE)
    if local < START:
        return []
    day = local if local.hour >= 7 else local - timedelta(days=1)
    planned = [day.replace(hour=h, minute=0, second=0, microsecond=0) for h in (16, 23)]
    # Prior-day slots are covered by the next independent 07:00 sweep. A missing
    # sweep must be flagged by acceptance, not treated as a verified interval.
    return [d.isoformat() for d in planned if START <= d <= local and d.isoformat() not in set(done)]


def request(now, previous, inbox=None, *, fallback=False):
    due = slots(now, previous.get("focusSlots", []))
    if not due:
        return None
    reasons = ["independent_incremental_check_required"]
    scope_gaps, failed, candidates = {}, {}, None
    try:
        as_of = timestamp(inbox["asOf"])
        if not timedelta() <= now - as_of <= timedelta(minutes=90):
            raise ValueError("Stale inbox")
        summary = gap_summary(inbox, FEEDS, as_of)
        scope_gaps = {group: [scope for scope, entry in scopes.items()
                             if entry["independentReviewRequired"] or not entry["feeds"]
                             or any(v != "metadata_checked" for v in entry["feeds"].values())]
                      for group, scopes in summary["sourceScopes"].items()}
        failed = summary["gaps"]
        unchecked = {group: [scope for scope, entry in scopes.items()
                            if not entry["feeds"] or any(v != "metadata_checked" for v in entry["feeds"].values())]
                     for group, scopes in summary["sourceScopes"].items()}
        if failed or any(unchecked.values()):
            reasons.append("source_coverage_gaps")
        candidates = len(summary["priorityLeadIds"])
    except (KeyError, TypeError, ValueError):
        reasons.append("inbox_missing_or_stale")
        as_of = None
        unchecked = scope_gaps
    d = timestamp(due[0]).astimezone(ZONE)
    planned_from = d.replace(hour=7 if d.hour == 16 else 16)
    return dict(schema="GND_FOCUS_V1", slots=due, plannedFrom=planned_from.isoformat(),
                asOf=now.isoformat(), inboxAsOf=as_of.isoformat() if as_of else None,
                reasons=reasons, scopes=scope_gaps, uncoveredScopes=unchecked,
                failedFeeds=failed, priorityCount=candidates, fallback=fallback,
                independentCoverageVerified=False)


def slot_ledger(previous, focus, now):
    cutoff = now - timedelta(days=14)
    saved = []
    for s in previous.get("focusSlots", []):
        try:
            if timestamp(s) >= cutoff:
                saved.append(s)
        except (TypeError, ValueError, AttributeError):
            continue
    return sorted(set(saved + (focus["slots"] if focus else [])))


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True, timeout=30).strip()


def git(*args):
    return subprocess.check_output(["git", *args], text=True, timeout=30).strip()


def verify_pr():
    pr = json.loads(gh("pr", "view", "80", "--json", "state,headRefName,baseRefName,isDraft,isCrossRepository"))
    if pr != dict(state="OPEN",headRefName=BRANCH,baseRefName="main",isDraft=True,isCrossRepository=False):
        raise RuntimeError("Review PR unavailable")


def recent_inbox(repo, now):
    try:
        data = json.loads(gh("api", f"repos/{repo}/actions/workflows/reading-inbox.yml/runs?branch=main&status=success&per_page=15"))
        for run in data["workflow_runs"]:
            if now - timestamp(run["created_at"]) > timedelta(minutes=90):
                return None
            with TemporaryDirectory() as tmp:
                try:
                    gh("run", "download", str(run["id"]), "--repo", repo,
                       "--name", f"editorial-inbox-{run['id']}-{run['run_attempt']}", "--dir", tmp)
                    return json.loads((Path(tmp)/"inbox.json").read_bytes())
                except (OSError, ValueError, subprocess.SubprocessError):
                    continue
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        pass
    return None


def fallback(now=None):
    now = now or datetime.now(timezone.utc)
    if os.getenv("GND_FOCUS_DISABLED") == "true" or not slots(now):
        print("GND_FOCUS no due slots")
        return
    repo = os.environ["GITHUB_REPOSITORY"]
    base = "https://github.com/" + repo + ".git"
    verify_pr()
    gh("auth", "setup-git")
    git("fetch", base, BRANCH)
    git("switch", "-c", BRANCH, "FETCH_HEAD")
    path = Path("major-review.json")
    previous = json.loads(path.read_bytes())
    if not slots(now, previous.get("focusSlots", [])):
        print("GND_FOCUS already queued by hourly dispatch")
        return
    focus = request(now, previous, recent_inbox(repo, now), fallback=True)
    data = dict(test=False, batch=os.environ["GITHUB_RUN_ID"], leads=[],
                seen=previous.get("seen", []), focus=focus,
                focusSlots=slot_ledger(previous, focus, now))
    packet = Path("batches") / (data["batch"] + ".json")
    if packet.exists():
        raise RuntimeError("Batch already exists")
    path.write_text(json.dumps(data, ensure_ascii=False))
    packet.parent.mkdir(exist_ok=True)
    packet.write_text(compact(data, {}, now.isoformat()))
    git("add", str(path), str(packet))
    git("-c", "user.name=github-actions[bot]", "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "commit", "-m", "Queue incremental focus review")
    git("push", base, "HEAD:refs/heads/"+BRANCH)
    print(gh("pr", "comment", "80", "--body", "GND_SIGNAL " + data["batch"]))
    print("GND_FOCUS", json.dumps(dict(slots=focus["slots"], batch=data["batch"], mode="fallback")))


if __name__ == "__main__":
    fallback()
