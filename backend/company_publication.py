"""Recover company collection windows and publish through the shared packet writer."""
import argparse
from image_origin import public_image_matches
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time_ns
from urllib.request import urlopen

from check_release import assets
from company_reports import CompanySearchUnavailable, ROOT, fill_company_photos, issue_id, make_report, read_reports, search_window
from content_items import correct_report, correction_rows
from edition_validation import timestamp
from publication import GitPublication, Store, persist_git_state, publish_next

SCOPE = "company-global-primary"
HOUR = timedelta(hours=1)
GRACE = timedelta(minutes=40)
PUBLIC = "https://zwphhxx.github.io/global-news-digest"


def due_windows(now, recover):
    end = (now - (GRACE if recover else timedelta())).replace(minute=0, second=0, microsecond=0)
    return [(end - HOUR * i - HOUR, end - HOUR * i) for i in reversed(range(4 if recover else 1))]


def window_id(end):
    return "company-" + end.strftime("%Y%m%d-%H%M%Sz")


def receipt_for(store, run_id):
    try:
        return store.run(run_id)
    except FileNotFoundError:
        return {}


def collection_record(store, run_id, start, end, trigger, attempts, *, finished=False, candidates=0,
                      selected=0, failure=None):
    window = {"start": start.isoformat(), "end": end.isoformat()}
    receipt = store.record({
        "runId": run_id, "scheduledWindow": window, "expectedScopes": [SCOPE],
        "sourceChecks": {SCOPE: {"status": "partial" if finished else "uncovered"}},
        "finished": finished, "candidates": candidates, "selected": selected, "failureStage": failure,
    })
    receipt.update(trigger=trigger, attempts=attempts, workflowRun=os.getenv("GITHUB_RUN_ID"))
    return store.write_run(receipt)


def collect_one(store, directory, windows, trigger, secret, *, pause_search=False):
    history = read_reports(directory)
    existing = {report["id"] for report in history}
    windows = sorted(windows, key=lambda window: receipt_for(store, window_id(window[1])).get("attempts", 0))
    for start, end in windows:
        run_id = window_id(end)
        receipt = receipt_for(store, run_id)
        attempts = receipt.get("attempts", 0)
        if (issue_id(end) in existing or receipt.get("packetHash") or receipt.get("scopeComplete")
                or (trigger != "backfill" and attempts >= (2 if trigger == "recover" else 1))):
            continue
        collection_record(store, run_id, start, end, trigger, attempts + 1)
        persist_git_state(store)
        print(f"Company window {start.isoformat()} to {end.isoformat()} ({trigger}, attempt {attempts + 1})", flush=True)
        try:
            recent = [receipt_for(store, window_id(end - timedelta(hours=i))) for i in (1, 2)]
            expand = all(row and (row.get("selected") or 0) < 5 for row in recent)
            # The three-hour probe interval applies only to provider evidence failures.
            # Original documents still run through the hourly collection path.
            provider_failed = any(
                row.get("failureStage") == "kimi-search-evidence" for row in [receipt, *recent]
            )
            candidates, sections = search_window(
                history, start, end, secret, strict=trigger in {"backfill", "recover"}, expand=expand,
                skip_kimi_search=(pause_search or provider_failed) and trigger != "backfill",
                report_kimi_failure=True,
            )
        except CompanySearchUnavailable:
            collection_record(store, run_id, start, end, trigger, attempts + 1, failure="kimi-search-evidence")
            persist_git_state(store)
            return False
        except Exception:
            collection_record(store, run_id, start, end, trigger, attempts + 1, failure="source-search")
            persist_git_state(store)
            raise
        failure = receipt.get("failureStage") if provider_failed and not sections and trigger != "backfill" else None
        collection_record(store, run_id, start, end, trigger, attempts + 1,
                          finished=True, candidates=candidates, selected=len(sections), failure=failure)
        if sections:
            pending = [section.get("articleId") or section["eventId"] for section in sections]
            store.freeze(run_id, "company", make_report(start, end, sections), None, pending)
        persist_git_state(store)
        print(f"Company candidates: {candidates}; accepted: {len(sections)}; full source coverage unconfirmed", flush=True)
        return bool(sections)
    print("No eligible company window to retry", flush=True)
    return False


def collect_due(store, directory, now, trigger, secret):
    latest = due_windows(now, False)
    if trigger != "recover":
        return collect_one(store, directory, latest, trigger, secret)
    # News completion is also a wake-up for the regular company scan when
    # the independent cron never arrives. Historical windows remain exact.
    if collect_one(store, directory, latest, "refresh", secret):
        return True
    overdue = [window for window in due_windows(now, True) if window != latest[0]]
    latest_receipt = receipt_for(store, window_id(latest[0][1]))
    pause_search = latest_receipt.get("failureStage") == "kimi-search-evidence"
    return collect_one(store, directory, overdue, "recover", secret, pause_search=pause_search)


def public_bytes(path):
    with urlopen(f"{PUBLIC}/{path}?readback={time_ns()}", timeout=15) as response:
        return response.read()


def reading_aliases():
    return json.loads((ROOT / "content/identity/reading-aliases.json").read_bytes())


def company_id(row):
    return "company--" + (row.get("articleId") or row["eventId"])


def matches_copy(expected, actual):
    # Reading aids, captions and photos are attached when building the reader.
    derived = {"photo", "glossary", "companies", "brief", "readingLead", "shortTitle", "legacySection", "contentId"}
    return all(actual.get(key) == value for key, value in expected.items() if key not in derived)


def verify_company_report(report, reports):
    report = deepcopy(report)
    corrections = correction_rows(ROOT / "frontend")
    correct_report("company", report, corrections)
    redirects = reading_aliases()
    index = json.loads(public_bytes("legacy-index.json"))["entries"]
    visible = [row for row in report["sections"] if company_id(row) not in redirects]
    public = next((item for item in reports if item["id"] == report["id"]), None)
    if visible:
        if not public or list(map(company_id, public["sections"])) != list(map(company_id, visible)):
            return False
        if any(public.get(k) != v for k, v in report.items() if k != "sections"):
            return False
    elif public:
        return False
    published = {company_id(row): row for item in reports for row in item["sections"]}
    originals = {}
    for position, row in enumerate(report["sections"], 1):
        old = company_id(row)
        target = redirects.get(old, old)
        identifier = index[f"company/{report['id']}/{position}"]
        if identifier != target:
            return False
        if old != target:
            if not originals:
                for original in read_reports(ROOT / "content/companies"):
                    correct_report("company", original, corrections)
                    originals.update({company_id(r): r for r in original["sections"]})
            row = originals[target]
            bookmark = json.loads(public_bytes(f"articles/{old}/item.json"))
            if bookmark["item"].get("canonicalId") != target or not matches_copy(row, bookmark["body"]):
                return False
        if not matches_copy(row, published[target]):
            return False
        article = json.loads(public_bytes(f"articles/{target}/item.json"))
        if (article["item"]["title"] != row["title"] or article["item"].get("contentId", target) != target
                or not matches_copy(row, article["body"])):
            return False
    return True


def read_public(packet):
    try:
        report = packet["payload"]
        reports = json.loads(public_bytes("company-reports.json"))["reports"]
        if packet["kind"] == "company-photo":
            section = next(row for item in reports if item["id"] == report["editionId"]
                           for row in item["sections"] if (row.get("articleId") or row["eventId"]) == report["storyId"])
            if section.get("photo") != report["photo"]:
                return False
        elif not verify_company_report(report, reports):
            return False
        for name, expected in packet["media"].items():
            if not public_image_matches(f"media/{name}", expected, public_bytes):
                return False
        return True
    except (OSError, ValueError, KeyError, StopIteration):
        return False


def publish_pending(store, origin):
    pending = [row for row in store.pending() if row["kind"] in {"company", "company-photo"}]
    for packet in pending:
        def deploy(commit):
            subprocess.run(["gh", "workflow", "run", "check.yml", "--ref", "main"], check=True,
                           capture_output=True)
            deadline = monotonic() + 240
            while monotonic() < deadline:
                if read_public(packet):
                    return {"requestedFor": commit}
                sleep(10)
            raise RuntimeError("Pages readback remains pending")

        try:
            receipt = publish_next(store, packet, GitPublication(origin, deploy, read_public))
            print(f"{packet['runId']}: {receipt['status']} {receipt.get('commit', '')}", flush=True)
        finally:
            persist_git_state(store)


def collect_photos(store, directory, issue, secret):
    reports = read_reports(directory, with_photos=True)
    report = next((row for row in reports if row["id"] == issue), None)
    if report is None:
        raise ValueError("Company issue does not exist")
    redirects = reading_aliases()
    missing = [row for row in report["sections"] if not row.get("photo") and company_id(row) not in redirects]
    missing = [row for row in missing if not receipt_for(
        store, photo_run_id(issue, row.get("articleId") or row["eventId"])).get("packetHash")]
    batch = missing[:9]  # One recovery sheet per issue, persisted before publication.
    if not batch:
        return False
    with TemporaryDirectory() as temp:
        media = Path(temp) / "media"
        staging = Path(temp)
        for name in ("baseline", "editions", "voices", "companies", "additions"):
            if (directory.parent / name).exists():
                (staging / name).symlink_to(directory.parent / name, target_is_directory=True)
        fill_company_photos({**report, "sections": batch}, staging, secret)
        for row in batch:
            if not row.get("photo"):
                continue
            story = row.get("articleId") or row["eventId"]
            packet = {"editionId": issue, "storyId": story, "photo": row["photo"]}
            run_id = photo_run_id(issue, story)
            collection_record(store, run_id, timestamp(report["windowStart"]), timestamp(report["windowEnd"]),
                              "photo", 1, finished=True, candidates=1, selected=1)
            with TemporaryDirectory() as selected:
                found = next(iter(assets(packet)), None)
                if found and (media / Path(found).name).is_file():
                    (Path(selected) / Path(found).name).write_bytes((media / Path(found).name).read_bytes())
                store.freeze(run_id, "company-photo", packet, Path(selected), [])
        persist_git_state(store)
    return any(row.get("photo") for row in batch)


def photo_run_id(issue, story):
    return "company-cover-" + sha256(f"{issue}/{story}".encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--trigger", choices=("schedule", "recover", "manual"), required=True)
    parser.add_argument("--window-start", default="")
    parser.add_argument("--window-end", default="")
    parser.add_argument("--photo-issue", default="")
    args = parser.parse_args()
    store = Store(args.state)
    directory = ROOT / "content/companies"
    publish_pending(store, args.origin)
    secret = os.getenv("GND_OPENAI_API_KEY", "")
    if args.photo_issue:
        accepted = collect_photos(store, directory, args.photo_issue, secret)
    elif args.window_start or args.window_end:
        start, end = timestamp(args.window_start), timestamp(args.window_end)
        if not timedelta() < end - start <= 2 * HOUR or end > datetime.now(timezone.utc):
            parser.error("Provide a completed backfill window of up to two hours")
        accepted = collect_one(store, directory, [(start, end)], "backfill", secret)
    else:
        accepted = collect_due(store, directory, datetime.now(timezone.utc), args.trigger, secret)
        if secret and not accepted:
            # Cover retries cannot block collecting or publishing a qualified new issue.
            redirects = reading_aliases()
            backlog = next((item for item in store.image_backlog() if item["kind"] == "company"
                            and "company--" + item["content"] not in redirects
                            and not receipt_for(store, photo_run_id(item["issue"], item["content"])).get("packetHash")), None)
            if backlog and any(report["id"] == backlog["issue"] for report in read_reports(directory)):
                accepted = collect_photos(store, directory, backlog["issue"], secret)
    if accepted:
        publish_pending(store, args.origin)


if __name__ == "__main__":
    main()
