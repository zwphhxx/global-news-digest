"""Read back recent reader editions and reconcile overdue publishing workflows."""
import argparse
from base64 import b64decode
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from time import time_ns
from urllib.request import urlopen

from .edition_validation import timestamp, validate
from .image_origin import public_image_matches

PAGES = "https://zwphhxx.github.io/global-news-digest"


def public_bytes(path):
    with urlopen(f"{PAGES}/{path}?desk={time_ns()}", timeout=15) as response:
        return response.read()


def history_receipt(editions, public):
    windows = sorted(editions, key=lambda item: timestamp(item["windowEnd"]))
    previous = None
    seen = set()
    duplicates, overlaps, gaps, pending, conflicts = [], [], [], [], []
    for issue in windows:
        issue_id = issue["id"]
        actual = public.get(issue_id)
        if actual is None:
            pending.append(issue_id)
        elif actual != issue:
            conflicts.append(issue_id)
        for story in issue["story_ids"]:
            if story in seen:
                duplicates.append(story)
            seen.add(story)
        start, end = timestamp(issue["windowStart"]), timestamp(issue["windowEnd"])
        if previous:
            prev_id, prev_end = previous
            if start < prev_end:
                overlaps.append([prev_id, issue_id])
            elif start > prev_end:
                gaps.append({"after": prev_id, "before": issue_id, "seconds": int((start - prev_end).total_seconds())})
        if not previous or end > previous[1]:
            previous = issue_id, end
    return {"expectedIssues": len(windows), "exactPublicIssues": len(windows) - len(pending) - len(conflicts),
            "awaitingPublic": pending, "conflictingIssues": conflicts, "duplicateStoryIds": sorted(set(duplicates)),
            "overlappingWindows": overlaps, "uncoveredWindows": gaps}


def archive_receipt(root, head, *, read=public_bytes):
    manifest = json.loads(read("reader-release.json"))
    if manifest["commit"] != head:
        return {"status": "deployment_pending", "main": head, "pages": manifest["commit"]}
    body = read("news-data.json")
    if sha256(body).hexdigest() != manifest["sha256"]["news-data.json"]:
        raise ValueError("The public news archive does not match the deployed manifest")
    last_files = sorted(root.glob("issue-*.json"))
    local = [json.loads(path.read_bytes()) for path in last_files[-3:]]
    if not local:
        raise ValueError("No local news editions")
    public = {row["id"]: row for row in json.loads(body)["editions"]}
    since = timestamp(local[-1]["windowEnd"]) - timedelta(hours=72)
    prefix = since.strftime("issue-%Y%m%dt%H%Mz")
    history = [json.loads(path.read_bytes()) for path in last_files if path.stem >= prefix]
    recent = []
    for item in local:
        validate(item)
        current = public[item["id"]]
        if any(current.get(field) != item[field] for field in
               ("windowStart", "windowEnd", "story_ids", "counts", "total", "end")):
            raise ValueError(f'Public issue metadata differs for {item["id"]}')
        if [row["id"] for row in current["stories"]] != item["story_ids"]:
            raise ValueError(f'Public story list differs for {item["id"]}')
        missing = [row["id"] for row in current["stories"] if not (row.get("photo") or {}).get("url")]
        sample = current["stories"][0]
        detail = json.loads(read(f'articles/news--{sample["id"]}/item.json'))
        if detail["body"].get("id") != sample["id"] or detail["body"].get("title") != sample["title"]:
            raise ValueError(f'Public article differs for {sample["id"]}')
        photo = (sample.get("photo") or {}).get("url", "")
        checked_image = None
        if photo.startswith("/media/"):
            key = photo.removeprefix("/")
            expected = json.loads(read("media-index.json"))[key]
            checked_image = public_image_matches(key, expected, read)
            if not checked_image:
                raise ValueError(f'Public cover differs for {sample["id"]}')
        recent.append({"issue": item["id"], "windowStart": item["windowStart"], "windowEnd": item["windowEnd"],
                       "stories": item["total"], "missingCovers": missing,
                       "verifiedDetail": sample["id"], "verifiedLocalCover": checked_image})
    return {"status": "online", "main": head, "pages": manifest["commit"], "recentIssues": recent,
            "historyAudit": history_receipt(history, public)}


class Reconcile:
    def __init__(self, repo, now, repair):
        self.repo = repo
        self.now = now
        self.repair = repair

    def gh(self, *args):
        return subprocess.check_output(["gh", *args], text=True, timeout=30)

    def api(self, path):
        return json.loads(self.gh("api", f"repos/{self.repo}/{path}"))

    def missing_slot(self, workflow, tree, target, cutoff, *inputs, read_receipt=False):
        files = self.api(f"git/trees/{tree}")["tree"]
        for entry in files:
            if entry["path"] != target:
                continue
            if not read_receipt:
                return "receipt_present"
            receipt = json.loads(b64decode(self.api(f'git/blobs/{entry["sha"]}')["content"]))
            return {key: receipt[key] for key in ("runId", "status", "attempts", "failureStage", "scopeComplete")
                    if key in receipt}
        runs = self.api(f"actions/workflows/{workflow}/runs?branch=main&per_page=30")["workflow_runs"]
        if any(run["status"] != "completed" for run in runs):
            return "in_progress"
        if any(run["event"] == "workflow_dispatch" and timestamp(run["created_at"]) >= cutoff for run in runs):
            return "already_requested"
        if not self.repair:
            return "missing_receipt"
        self.gh("workflow", "run", workflow, "--repo", self.repo, "--ref", "main", *inputs)
        return "recovery_requested"

    def voices(self):
        end = (self.now - timedelta(minutes=43)).replace(minute=0, second=0, microsecond=0)
        return self.missing_slot("collect-voices.yml", "main:content/voices",
                                 end.strftime("voices-%Y%m%dt%Hz.json"), end + timedelta(minutes=43))

    def companies(self, *, after_publication=False):
        if os.getenv("COMPANIES") != "true":
            return "disabled"
        grace = timedelta() if after_publication else timedelta(minutes=40)
        end = (self.now - grace).replace(minute=0, second=0, microsecond=0)
        return self.missing_slot("collect-companies.yml", "gnd-publication-state:runs",
                                 end.strftime("company-%Y%m%d-%H0000z.json"), end + grace,
                                 "-f", "recover=true", read_receipt=True)

    def legacy_batches(self, missing, since):
        if not missing:
            return {}
        subprocess.run(["git", "fetch", "--depth=110", "origin", "refs/heads/gnd-major-review"],
                       capture_output=True, check=True, timeout=30)
        history = subprocess.check_output(
            ["git", "log", "--format=%H", f"--since={since}", "FETCH_HEAD", "--", "major-review.json"],
            text=True, timeout=15,
        ).splitlines()
        recovered = {}
        for commit in history:
            body = subprocess.check_output(["git", "show", f"{commit}:major-review.json"], timeout=10)
            batch = json.loads(body)
            filename = f'{batch.get("batch")}.json'
            if filename in missing and (batch.get("test") is True or batch.get("leads") or batch.get("focus")):
                recovered[filename] = "test" if batch.get("test") is True else "original_snapshot"
            if recovered.keys() == missing:
                break
        return recovered

    def major_review(self):
        since = (self.now - timedelta(hours=72)).strftime("%Y-%m-%dT%H:%M:%SZ")
        comments = self.api(f"issues/80/comments?since={since}&per_page=100")
        prefix = "GND_SIGNAL "
        signals = {f"{row['body'].strip()[len(prefix):]}.json" for row in comments
                   if row.get("user", {}).get("login") == "github-actions[bot]"
                   and row.get("body", "").strip().startswith(prefix)
                   and row["body"].strip()[len(prefix):].isdigit()}
        tree = self.api("git/trees/gnd-major-review:batches")["tree"]
        batch_files = {item["path"] for item in tree if item["type"] == "blob"}
        missing = signals - batch_files
        recovered = self.legacy_batches(missing, since)
        floor = min((int(name.removesuffix(".json")) for name in signals), default=None)
        unsignalled = sorted(name for name in batch_files - signals if floor is not None
                             and name.endswith(".json") and name.removesuffix(".json").isdigit()
                             and int(name.removesuffix(".json")) >= floor)
        return {"signalsObserved": len(signals), "missingBatches": sorted(missing - recovered.keys()),
                "legacyBatches": recovered,
                "batchesWithoutObservedSignal": unsignalled if len(comments) < 100 else None,
                "coverage": "first_100_comments" if len(comments) == 100 else "rolling_72h",
                "editorialAcknowledgement": "external_task"}

    def deployment(self):
        head = self.api("commits/main")["sha"]
        runs = self.api(f"actions/workflows/check.yml/runs?head_sha={head}&branch=main&per_page=20")["workflow_runs"]
        if any(run["status"] != "completed" for run in runs):
            return {"status": "in_progress", "main": head}
        if not runs:
            return {"status": "missing_verify", "main": head}
        latest = runs[0]
        if latest["conclusion"] != "success":
            jobs = self.api(f"actions/runs/{latest['id']}/jobs")["jobs"]
            retry = latest["run_attempt"] == 1 and any(job["name"] in {"deploy", "verify"} and job["conclusion"] in {"failure", "timed_out"}
                                                       for job in jobs)
            if self.repair and retry and self.api("commits/main")["sha"] == head:
                self.gh("api", "--method", "POST", f"repos/{self.repo}/actions/runs/{latest['id']}/rerun-failed-jobs")
                return {"status": "recovery_requested", "main": head, "verifyRun": latest["id"]}
            return {"status": "verify_failed", "main": head, "verifyRun": latest["id"]}
        checkout = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, timeout=10).strip()
        if checkout != head:
            return {"status": "main_advanced", "main": head}
        return {**archive_receipt(Path("content/editions"), head), "verifyRun": latest["id"]}


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--after-publication", action="store_true")
    parser.add_argument("--repair", action="store_true")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    checker = Reconcile(os.environ["GITHUB_REPOSITORY"], now, args.repair)
    if args.after_publication:
        print("Company coverage after publication", checker.companies(after_publication=True))
        return
    result = {"asOf": now.isoformat(), "mode": "repair" if args.repair else "observe"}
    errors = []
    for check in (checker.deployment, checker.voices, checker.companies, checker.major_review):
        try:
            result[check.__name__] = check()
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            result[check.__name__] = {"status": "check_failed", "error": type(exc).__name__}
            errors.append(check.__name__)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(result, ensure_ascii=False))
    deployment = result["deployment"]
    audit = deployment.get("historyAudit", {})
    if deployment["status"] in {"verify_failed", "missing_verify", "deployment_pending"} or (
            audit.get("awaitingPublic") or audit.get("conflictingIssues")):
        print("::error title=Reader publication incomplete::Check Verify and the 72-hour publication receipt")
        errors.append("deployment")
    recent = deployment.get("recentIssues", [])
    if recent and all(r["stories"] == len(r["missingCovers"]) for r in recent):
        print("::warning title=Cover backlog::No covers on the last three issues")
    if errors:
        raise SystemExit("Unable to verify " + ", ".join(errors))


if __name__ == "__main__":
    main()
