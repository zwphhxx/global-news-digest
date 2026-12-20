"""Read-only 72-hour production measurement. Never estimates subscription tokens."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from io import BytesIO
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlencode
from zipfile import ZipFile, BadZipFile

from .desk_reconcile import history_receipt, public_bytes
from .edition_validation import timestamp

START = timestamp("2026-12-16T01:00:00+08:00")
END = START + timedelta(hours=72)
ZONE = timezone(timedelta(hours=8))
WORKFLOWS = ("reading-inbox.yml", "cloud-publish.yml", "collect-companies.yml",
             "collect-voices.yml", "gnd-focus-fallback.yml")
SIGNAL = re.compile(r"^GND_SIGNAL ([0-9]+)$")
USAGE = re.compile(r"^model-usage-(observe|event-review|ordinary|publisher|company|voices)-([0-9]+)-([0-9]+)$")


def hour(value):
    return timestamp(value).replace(minute=0, second=0, microsecond=0)


def gh_json(*args):
    return json.loads(subprocess.check_output(["gh", "api", *args], timeout=40))


def pages(repo, path):
    return gh_json("--paginate", "--slurp", f"repos/{repo}/{path}")


def runs(repo, start, end, errors):
    interval = (start - timedelta(hours=2)).isoformat() + ".." + end.isoformat()
    params = urlencode(dict(branch="main", created=interval, per_page=100))
    out = []
    for workflow in WORKFLOWS:
        if workflow == "gnd-focus-fallback.yml" and end <= START:
            continue
        try:
            for page in pages(repo, f"actions/workflows/{workflow}/runs?{params}"):
                for run in page["workflow_runs"]:
                    out.append(dict(run, lane=workflow))
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            errors.append(f"workflow_api:{workflow}:{type(exc).__name__}")
    return out


def zip_data(repo, artifact):
    if artifact.get("expired") or artifact.get("size_in_bytes", 0) > 12_000_000:
        raise ValueError("Artifact unavailable or too large")
    raw = subprocess.check_output(["gh", "api", f"repos/{repo}/actions/artifacts/{artifact['id']}/zip"],
                                  timeout=40)
    with ZipFile(BytesIO(raw)) as archive:
        if sum(item.file_size for item in archive.infolist()) > 32_000_000:
            raise ValueError("Artifact expands past limit")
        return {Path(name).name:archive.read(name) for name in archive.namelist() if not name.endswith("/")}


def gather_run(repo, run, cache):
    rid, attempt = run["id"], run["run_attempt"]
    key = cache / f"{rid}-{attempt}.json"
    if key.exists():
        try:
            return json.loads(key.read_bytes())
        except (ValueError, OSError):
            pass
    out = dict(id=rid, attempt=attempt, artifacts=[], usage=[], issues=[], inbox=None, publication=None,
               publisher=None, eventReview=None)
    if run["status"] != "completed":
        out["issues"].append("run_in_progress")
        return out
    # Reruns retain artifacts per attempt; collect all attempts, and count each
    # usage receipt once. The current-attempt inbox alone is routing evidence.
    try:
        artifacts = [a for p in pages(repo, f"actions/runs/{rid}/artifacts?per_page=100") for a in p["artifacts"]]
        for a in artifacts:
            name = a["name"]
            m = USAGE.fullmatch(name)
            inbox = name == f"editorial-inbox-{rid}-{attempt}" and run["event"]=="workflow_dispatch"
            event = name == f"event-review-{rid}-{attempt}"
            receipt = name == f"publication-receipt-{rid}-{attempt}" and run["event"]=="workflow_dispatch"
            publisher = name.startswith(f"cloud-news-readback-{rid}-")
            if not (m or inbox or event or receipt or publisher):
                continue
            out["artifacts"].append(name)
            try:
                files = zip_data(repo, a)
                if m:
                    if int(m[2]) != rid:
                        raise ValueError("Run mismatch")
                    for body in files.values():
                        for line in body.splitlines():
                            row = json.loads(line)
                            if (row.get("schema") != "GND_USAGE_V1" or str(row.get("run_id")) != str(rid)
                                    or str(row.get("run_attempt")) != m[3]):
                                raise ValueError("Usage provenance mismatch")
                            out["usage"].append(row)
                elif inbox:
                    body = json.loads(files["inbox.json"])
                    stamp = timestamp(body["asOf"])
                    if not timestamp(run["created_at"]) - timedelta(minutes=5) <= stamp <= timestamp(run["updated_at"]) + timedelta(minutes=5):
                        raise ValueError("Inbox timestamp mismatch")
                    out["inbox"] = dict(asOf=body["asOf"], candidates=len(body["candidates"]),
                                       checked=body["stats"].get("checked"), failed=body["stats"].get("failed"))
                elif receipt:
                    out["publication"] = json.loads(files["publication-receipt.json"])
                elif event:
                    body = json.loads(files["event-review.json"])
                    out["eventReview"] = dict(batch=body["batch"], counts=dict(Counter(r["result"] for r in body["decisions"])))
                elif publisher:
                    # The exact readback filename may evolve; only one JSON object is expected.
                    data = [json.loads(v) for k,v in files.items() if k.endswith(".json")]
                    if len(data) == 1:
                        out["publisher"] = data[0]
            except (OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError, RuntimeError, BadZipFile) as exc:
                out["issues"].append(f"{name}:{type(exc).__name__}")
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as exc:
        out["issues"].append(f"artifact_list:{type(exc).__name__}")
    # Cache only clean completed runs. A missing/failed artifact can be retried.
    if not out["issues"]:
        cache.mkdir(parents=True, exist_ok=True)
        key.write_text(json.dumps(out, ensure_ascii=False))
    return out


def signal_records(repo, start, end, *, git=subprocess.check_output):
    comments = [r for p in pages(repo, "issues/80/comments?" + urlencode(dict(since=start.isoformat(), per_page=100)))
                for r in p]
    git(["git", "fetch", "--depth=1", "origin", "refs/heads/gnd-major-review"], timeout=30)
    result = []
    for row in comments:
        match = SIGNAL.fullmatch(row.get("body", "").strip())
        if not match or row.get("user", {}).get("login") != "github-actions[bot]":
            continue
        when = timestamp(row["created_at"])
        if not start <= when < end:
            continue
        rid = match[1]
        try:
            b = json.loads(git(["git", "show", f"FETCH_HEAD:batches/{rid}.json"], timeout=10))
            if b.get("batch") != rid:
                raise ValueError("Batch mismatch")
            kind = "test" if b.get("test") is True else "combined" if b.get("focus") and b.get("leads") else (
                "focus_only" if b.get("focus") else "major" if b.get("leads") else "unknown")
            result.append(dict(batch=rid, at=row["created_at"], kind=kind, commentId=row["id"],
                               focusSlots=b.get("focus", {}).get("slots", []),
                               leadCount=len(b.get("leads", [])),
                               initialS=sum(r.get("reviewPriority") == "S" for r in b.get("leads", []))))
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            result.append(dict(batch=rid, at=row["created_at"], kind="unknown", commentId=row["id"], focusSlots=[]))
    return result


def usage_summary(receipts, start, end):
    lanes = defaultdict(lambda: dict(records=0, tokens=0, unknown=0))
    days = defaultdict(lambda: defaultdict(lambda: dict(records=0, tokens=0, unknown=0)))
    for r in receipts:
        for u in r["usage"]:
            try:
                when = timestamp(u["at"])
            except (KeyError, ValueError, TypeError):
                continue
            if not start <= when < end:
                continue
            provider, model, endpoint = u.get("provider"), str(u.get("model") or ""), u.get("endpoint")
            # Text, image generation and visual review are separate.
            if provider == "kimi":
                name = "kimi"
            elif provider == "openai":
                if endpoint in ("images/generations", "images/edits") or "image" in model.lower():
                    name = "openai_image"
                elif u.get("task") in ("cover-vision-review","vision-review","cover-vision","image-analysis"):
                    name = "openai_vision"
                elif endpoint == "responses" and model:
                    name = "openai_text"
                else:
                    name = "openai_unclassified"
            else:
                name = "unclassified"
            for item in (lanes[name], days[when.astimezone(ZONE).date().isoformat()][name]):
                item["records"] += 1
                n = u.get("total_tokens")
                if type(n) is int and n >= 0:
                    item["tokens"] += n
                else:
                    item["unknown"] += 1
    return dict(byProvider=dict(lanes), byDay={k:dict(v) for k,v in days.items()},
                runsWithUsage=sum(bool(r["usage"]) for r in receipts),
                runsWithoutUsage=sum(not r["usage"] for r in receipts),
                artifactIssues=sum(len(r["issues"]) for r in receipts),
                interpretation="observed provider receipts only; absent usage is not measured zero",
                chatgptAccountTokens=None)


def publication(start, end):
    try:
        data = json.loads(public_bytes("news-data.json"))
        current = {e["id"]:e for e in data["editions"]}
        local = [json.loads(f.read_bytes()) for f in Path("content/editions").glob("issue-*.json")]
        local = [e for e in local if start <= timestamp(e["windowEnd"]) < end]
        exact = [e for e in local if current.get(e["id"]) == e]
        counts = Counter(s["level"] for e in exact for s in e["stories"])
        hours = Counter(hour(e["windowEnd"]).isoformat() for e in exact)
        return {**history_receipt(local, current), "publishedGrades":dict(counts), "publishedHours":dict(hours),
                "exactPublicationRate":len(exact)/len(local) if local else None}
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return dict(status="unknown", reason=type(exc).__name__)


def report(start, end, now, workflow_runs, receipts, signals, public, errors=()):
    metrics = {r["id"]:r for r in receipts}
    hours = []
    tests = {str(s["batch"]) for s in signals if s["kind"]=="test"}
    cursor = start
    while cursor + timedelta(hours=1) <= end:
        dispatched = [r for r in workflow_runs if r["lane"] == "reading-inbox.yml" and r["event"] == "workflow_dispatch"
                      and str(r["id"]) not in tests and hour(r["created_at"]) == cursor]
        verified = [r["id"] for r in dispatched if r["conclusion"]=="success" and metrics.get(r["id"],{}).get("inbox")
                    and hour(metrics[r["id"]]["inbox"]["asOf"]) == cursor]
        signals_here = [s for s in signals if hour(s["at"]) == cursor and s["kind"] != "test"]
        hours.append(dict(hour=cursor.isoformat(), dispatchRuns=[r["id"] for r in dispatched],
                          successfulInboxRuns=verified, webhookSignals=len(signals_here),
                          publishedIssues=public.get("publishedHours", {}).get(cursor.isoformat(),0) if "publishedHours" in public else None,
                          independentCoverageVerified=None))
        cursor += timedelta(hours=1)
    valid = [s for s in signals if s["kind"] in ("major","combined","focus_only")]
    count = Counter(s["kind"] for s in signals)
    duplicates = sorted(k for k,v in Counter(s["batch"] for s in valid).items() if v > 1)
    focus = []
    day = start.astimezone(ZONE).replace(hour=0,minute=0,second=0,microsecond=0)
    while day <= end.astimezone(ZONE):
        for h in (16,23):
            t = day.replace(hour=h)
            if start <= t < end:
                related = [s for s in valid if t.isoformat() in s["focusSlots"]]
                focus.append(dict(slot=t.isoformat(), batches=[s["batch"] for s in related],
                                  status="queued" if related else "grace" if now-t < timedelta(minutes=60) else "missing",
                                  combined=any(s["kind"]=="combined" for s in related)))
        day += timedelta(days=1)
    days = defaultdict(Counter)
    for s in valid:
        days[timestamp(s["at"]).astimezone(ZONE).date().isoformat()][s["kind"]] += 1
    blocks = []
    for n in range(3):
        a, b = start+timedelta(days=n), start+timedelta(days=n+1)
        if a >= end:
            break
        subset = [s for s in valid if a <= timestamp(s["at"]) < min(end,b)]
        blocks.append(dict(start=a.isoformat(), end=min(end,b).isoformat(), complete=end>=b,
                           webhookSignals=len(subset), focusOnly=sum(s["kind"]=="focus_only" for s in subset),
                           combined=sum(s["kind"]=="combined" for s in subset),
                           scheduledMorningExpected=1 if end>=b else None, actualChatgptRuns=None))
    return dict(schema="GND_ACCEPTANCE_72H_V1", start=start.isoformat(), targetEnd=(start+timedelta(hours=72)).isoformat(),
                measuredThrough=end.isoformat(), generatedAt=now.isoformat(), windowComplete=end-start>=timedelta(hours=72),
                observedClosedHours=len(hours), hoursWithSuccessfulDispatchInbox=sum(bool(h["successfulInboxRuns"]) for h in hours),
                hours=hours, signals=dict(count), totalValidSignals=len(valid),
                signalsByBeijingDate={k:dict(v) for k,v in days.items()}, dailyBlocks=blocks, duplicateSignalBatches=duplicates,
                focusSlots=focus, initialSCandidateOccurrences=sum(s["initialS"] for s in valid),
                publication=public, apiUsage=usage_summary(receipts,start,end),
                evidenceReviews=[r["eventReview"] for r in receipts if r.get("eventReview")],
                observationErrors=list(errors), actualChatgptTaskRuns=None, measuredChatgptQuotaRatio=None,
                independentlyVerifiedKnownSMissing=None, qualityAcceptance=None, canClaimOverallTargets=False)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--cache", type=Path, default=Path(".acceptance-cache"))
    p.add_argument("--start", default=START.isoformat())
    p.add_argument("--end")
    args = p.parse_args()
    now = datetime.now(timezone.utc)
    repo = os.environ["GITHUB_REPOSITORY"]
    start = timestamp(args.start)
    end = min(now, timestamp(args.end) if args.end else start+timedelta(hours=72))
    errors = []
    workflow_runs, receipts, signals = [], [], []
    if end < start:
        end = start
        errors.append("window_not_started")
    else:
        try:
            workflow_runs = runs(repo,start,end,errors)
            with ThreadPoolExecutor(max_workers=5) as pool:
                receipts = list(pool.map(lambda run:gather_run(repo,run,args.cache), workflow_runs))
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            errors.append("workflow_api:"+type(exc).__name__)
        try:
            signals = signal_records(repo,start,end)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            errors.append("signal_api:"+type(exc).__name__)
    result = report(start,end,now,workflow_runs,receipts,signals,publication(start,end),errors)
    if not args.end and os.environ.get("GITHUB_REF") == "refs/heads/main":
        # Preserve the original experiment window alongside live release health.
        from .desk_reconcile import Reconcile
        try:
            result["deployment"] = Reconcile(repo, now, False).deployment()
        except (OSError, KeyError, ValueError, subprocess.SubprocessError) as exc:
            result["deployment"] = dict(status="unknown", error=type(exc).__name__)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print("GND_ACCEPTANCE",json.dumps({k:v for k,v in result.items() if k not in ("hours","evidenceReviews")},ensure_ascii=False))

    if "deployment" in result:
        deployed = result["deployment"]
        audit = deployed.get("historyAudit", {})
        if (deployed["status"] != "online" or audit.get("awaitingPublic") or
                audit.get("conflictingIssues") or result["observationErrors"] or
                result["publication"].get("exactPublicationRate") != 1):
            raise SystemExit("::error::Deployment or 72-hour publication not confirmed. See acceptance report.")


if __name__=="__main__":
    main()
