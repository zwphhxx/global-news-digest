"""Ingest one reviewed edition and restore missing covers on a hosted runner."""
import argparse
from historical_media import known
from image_origin import public_image_matches
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from edition_validation import ISSUE, LEVELS, ROOT, STORY, public_url, timestamp, validate
from cloud_covers import GENERATED, render_covers
from model_usage import record

CONTENT = ROOT / "content"
SITE = "https://zwphhxx.github.io/global-news-digest"
LOCAL_MEDIA = re.compile(r"/media/([a-f0-9]{64})\.(?:webp|jpe?g|png)")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def key(row):
    return row["editionId"], row["storyId"]


def history(content):
    editions = {e["id"]: e for e in read(content / "baseline/news-data.json")["editions"]}
    editions.update((p.stem, read(p)) for p in (content / "editions").glob("*.json"))
    return editions


def ingest(content, edition, editions, now):
    validate(edition, editions.values(), now=now)
    issue = edition["id"]
    if issue in editions:
        return
    write(content / "editions" / f"{issue}.json", edition)
    editions[issue] = edition


def photo_usable(photo, content):
    if not photo or not all(photo.get(k) for k in ("url", "credit", "license")):
        return False
    url = photo["url"]
    local = LOCAL_MEDIA.fullmatch(url)
    if local:
        asset = content / url.lstrip("/")
        if asset.is_file():
            if sha256(asset.read_bytes()).hexdigest() != local[1]:
                return False
        elif not known(content, asset.name):
            return False
    elif not public_url(url):
        return False
    label = photo.get("label", "")
    kind = photo.get("kind")
    if kind == "editorial-illustration":
        return bool(photo.get("alt") and re.match(r"AI\s*(?:主题插画|原理示意)", label))
    if re.search("数据图|海温图|图表|图解|截图|要点图|要点卡|摘要卡|信息图|文字卡|示意图", label):
        return False
    return kind in {"event-photo", "reference-photo", "reference"} or (
        not kind and ("资料图" in label or ("现场" in label and not re.search("非现场|非本", label)))
    )


def cover_plan(content, editions, target, now):
    baseline = read(content / "baseline/news-photo-additions.json")["photos"]
    overlay = {key(row): row for row in baseline}
    for path in (content / "additions/photo").glob("*/*.json"):
        row = read(path)
        overlay[key(row)] = row
    candidates = []
    expected = []
    existing = [row["photo"] for row in overlay.values()]
    for issue, edition in editions.items():
        if not ISSUE.fullmatch(issue) or (target and issue != target):
            continue
        end = timestamp(edition["windowEnd"])
        for story in edition["stories"]:
            ident = issue, story["id"]
            if not STORY.fullmatch(ident[1]):
                continue
            row = overlay.get(ident)
            if row and photo_usable(row["photo"], content):
                if (row.get("origin") == "cloud" or row["photo"].get("credit") == GENERATED) and (
                    target or end >= now - timedelta(hours=48)
                ):
                    expected.append(row)
                continue
            if photo_usable(story.get("photo"), content):
                if story["photo"].get("kind") == "editorial-illustration" and (
                    target or end >= now - timedelta(hours=2)
                ) and not row:
                    candidates.append((end, issue, {**story, "sourcePhotoOnly": True}))
                continue
            # Editorial additions are immutable. Report malformed existing rows for review.
            if row:
                print(f"Existing cover addition requires review: {issue}/{story['id']}")
                continue
            # Do not start an unbounded paid backfill of the entire historical archive.
            if target or end >= now - timedelta(hours=72):
                candidates.append((end, issue, story))
    candidates.sort(key=lambda job: (bool(job[2].get("sourcePhotoOnly")), -job[0].timestamp(),
                                     LEVELS.index(job[2]["level"])))
    existing.extend(story.get("photo") for edition in editions.values() for story in edition["stories"])
    return candidates, expected, existing


def select_cover_jobs(candidates, limit, target, now):
    selected = candidates[:limit]
    if target or limit < 2 or len(selected) < limit:
        return selected
    # Keep one slot available for earlier editions even when new stories fill the queue.
    cutoff = now - timedelta(hours=2)
    older_missing = [job for job in candidates[limit - 1:] if job[0] < cutoff and not job[2].get("sourcePhotoOnly")]
    if older_missing:
        hour = now.strftime("%Y-%m-%dT%H")
        reserved = min(older_missing, key=lambda job: sha256(f"{hour}:{job[1]}:{job[2]['id']}".encode()).digest())
        if selected[-1][0] >= cutoff or selected[-1][2].get("sourcePhotoOnly"):
            selected[-1] = reserved
    return selected


def render_selected_covers(content, selected, secret, existing, save_row):
    # Failed panels stay unbound. Let the scheduled recovery pool them with other missing covers.
    # Keep upgrades to existing illustrations photo-only.
    selected = list(selected)
    for i, (end, issue, story) in enumerate(selected):
        if story.get("level") == "B" and story.get("sourcePhotoOnly") and not story.get("photo"):
            selected[i] = end, issue, dict(story, _searchCommons=True)
            break
    render_covers(content, selected, secret, request_openai, existing, save_row)


def report_usage(endpoint, payload, data):
    """Aggregate-safe counters. Never log source prompts, header values or generated content."""
    if not isinstance(data, dict):
        return
    usage = data.get("usage") or {}
    if not isinstance(usage, dict):
        return
    rows = data.get("output")
    searches = sum(isinstance(row, dict) and row.get("type") == "web_search_call"
                   for row in rows) if isinstance(rows, list) else 0
    task = "text"
    if endpoint == "images/generations":
        task = "image-generation"
    elif isinstance(messages := payload.get("input"), list) and any(
            item.get("type") == "input_image" for message in messages if isinstance(message, dict)
            for item in (message.get("content") or []) if isinstance(item, dict)):
        task = "image-analysis"
    record("openai", payload.get("model"), usage, endpoint=endpoint, searches=searches,
           task=task)


def request_openai(endpoint, payload, secret, timeout):
    req = Request(
        "https://api.openai.com/v1/" + endpoint, method="POST",
        headers={"Authorization": "Bearer " + secret, "Content-Type": "application/json"},
        data=json.dumps(payload).encode(),
    )
    # A timed-out, non-idempotent generation may already have been billed.
    attempts = 1 if endpoint == "images/generations" else 2
    for attempt in range(attempts):
        try:
            with urlopen(req, timeout=timeout) as response:
                data = json.load(response)
                report_usage(endpoint, payload, data)
                return data
        except HTTPError as exc:
            if attempt + 1 == attempts or exc.code not in (429, 500, 502, 503, 504):
                details = ""
                if endpoint == "responses" and exc.code == 400:
                    try:
                        error = json.load(exc).get("error", {})
                        details = " " + " ".join(str(error.get(key) or "") for key in ("code", "param", "message"))[:320]
                    except (ValueError, OSError, AttributeError):
                        pass
                raise ValueError(f"{endpoint} failed with HTTP {exc.code}{details}") from None
        except (URLError, TimeoutError):
            if attempt + 1 == attempts:
                raise ValueError(f"{endpoint} timed out or was unreachable") from None
        time.sleep(8)


def fetch(path):
    req = Request(f"{SITE}/{path}?check={time.time_ns()}", headers={"Cache-Control": "no-cache"})
    with urlopen(req, timeout=12) as response:
        return response.read()


def public_status(manifest):
    if manifest["edition"]:
        archive = json.loads(fetch("news-data.json"))
        expected = manifest["edition"]
        actual = next((row for row in archive["editions"] if row["id"] == expected["id"]), None)
        if actual is None:
            return "awaiting_public"
        if actual != expected:
            return "edition_conflict"
    if not manifest["covers"]:
        return "online"
    overlay = {key(row): row for row in json.loads(fetch("news-photo-additions.json"))["photos"]}
    checked = {tuple(ident) for ident in manifest["check_media"]}
    for row in manifest["covers"]:
        if overlay.get(key(row)) != row:
            return "covers_pending"
        if key(row) in checked:
            url = row["photo"]["url"]
            stamp = LOCAL_MEDIA.fullmatch(url)
            if not stamp or not public_image_matches(url.lstrip("/"), stamp[1], fetch):
                return "covers_pending"
    return "online"


def safe_public_status(manifest):
    try:
        return public_status(manifest)
    except (OSError, ValueError, KeyError):
        return "readback_unavailable"


def wait_for_public(manifest, seconds=720):
    deadline = time.monotonic() + seconds
    while True:
        status = safe_public_status(manifest)
        remaining = deadline - time.monotonic()
        if status == "online" or remaining <= 0:
            return status
        time.sleep(min(18, remaining))


def readback_receipt(manifest, status, commit):
    edition = manifest["edition"]
    return {"schema": "GND_CLOUD_READBACK_V1", "runId": os.getenv("GITHUB_RUN_ID"),
            "recordedAt": datetime.now(timezone.utc).isoformat(), "acceptedCommit": commit,
            "issue": edition["id"] if edition else None, "status": status,
            "expectedCoverRecords": len(manifest["covers"]), "expectedImageHashes": len(manifest["check_media"])}


def cover_limit(inputs, fresh_publication):
    key, default = ("GND_MAX_NEW_IMAGES", 12) if fresh_publication else ("GND_MAX_IMAGES", 6)
    configured = os.getenv(key)
    cap = int(configured) if configured else 12
    limit = int(inputs.get("max_images") or (cap if configured else default))
    if not 1 <= cap <= 12 or not 1 <= limit <= 12:
        raise ValueError("cover limits must be from 1 to 12")
    return min(limit, cap)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("event", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--check-pending", action="store_true")
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--accepted-commit")
    args = parser.parse_args()
    if args.check_pending:
        print("false" if safe_public_status(read(args.manifest)) == "online" else "true")
        return
    if args.verify:
        if args.receipt and not re.fullmatch(r"[a-f0-9]{40}", args.accepted_commit or ""):
            parser.error("--receipt requires the accepted Git commit")
        manifest = read(args.manifest)
        status = wait_for_public(manifest)
        result = readback_receipt(manifest, status, args.accepted_commit)
        if args.receipt:
            write(args.receipt, result)
        print("GND_CLOUD_READBACK " + json.dumps(result), flush=True)
        if status == "edition_conflict" or (not args.receipt and status != "online"):
            raise SystemExit(f"Public readback: {status}")
        if status != "online":
            print(f"::warning title=Public readback pending::{status}; follow the original commit")
        return

    inputs = read(args.event).get("inputs", {})
    target = inputs.get("issue_id", "").strip()
    frozen = inputs.get("edition_json", "").strip()
    edition = json.loads(frozen) if frozen else None
    now = datetime.now(timezone.utc)
    # A new submission can attempt its whole issue up to the workflow limit.
    # The smaller hourly budget applies to recovery across the archive.
    fresh_publication = edition is not None or os.getenv("GITHUB_EVENT_NAME") == "push"
    limit = cover_limit(inputs, fresh_publication)
    if edition:
        if target and target != edition["id"]:
            raise ValueError("Requested issue differs from frozen issue")
        target = edition["id"]
    if target and not ISSUE.fullmatch(target):
        raise ValueError("Invalid issue_id")
    editions = history(CONTENT)
    if edition:
        ingest(CONTENT, edition, editions, now)
    if target and target not in editions:
        raise ValueError("Requested issue is missing from main")
    candidates, expected, existing = cover_plan(CONTENT, editions, target, now)
    # Pin each request to the exact old image. Reruns skip every successful replacement.
    requests = CONTENT / "cover-replacements.json"
    replacements = []
    if requests.exists() and not target and os.getenv("GITHUB_EVENT_NAME") == "push" and any(
            "content/cover-replacements.json" in commit.get("modified", []) + commit.get("added", [])
            for commit in read(args.event).get("commits", [])):
        for job in read(requests):
            issue, story = job["editionId"], job["storyId"]
            path = CONTENT / "additions/photo" / issue / (story + ".json")
            if not path.exists() or read(path)["photo"]["url"] != job["previous"]:
                continue
            source = next(s for s in editions[issue]["stories"] if s["id"] == story)
            replacements.append((timestamp(editions[issue]["windowEnd"]), issue,
                                 dict(source, _replacementPlan=job["plan"])))
    if replacements:
        candidates = replacements
        expected = []
    selected = candidates[:limit] if replacements else select_cover_jobs(candidates, limit, target, now)
    print(f"Missing covers: {len(candidates)}; selected: {len(selected)}")
    previous_keys = {key(row) for row in expected}
    secret = os.getenv("GND_OPENAI_API_KEY")
    if candidates and not args.preview:
        if secret or (os.getenv("GND_KIMI_API_KEY") and os.getenv("GND_COVER_TEXT_PROVIDER") == "kimi"):
            def save_row(row):
                issue, story = key(row)
                write(CONTENT / "additions/photo" / issue / (story + ".json"), row)
                expected.append(row)

            render_selected_covers(CONTENT, selected, secret, existing, save_row)
        else:
            print("Cover queue pending: repository secret GND_OPENAI_API_KEY is absent")
    covered = {key(row) for row in expected}
    pending = []
    for _, issue, story in candidates:
        if (issue, story["id"]) not in covered:
            pending.append((issue, story["id"]))
    for issue, story in pending[:limit]:
        print(f"Cover pending: {issue}/{story}")
    attempted_pending = [story["id"] for _, issue, story in selected
                         if not story.get("sourcePhotoOnly") and (issue, story["id"]) not in covered]
    if attempted_pending and not args.preview:
        print(f"::warning title=News covers pending::{len(attempted_pending)} attempted covers remain in the backlog")
    added = [row for row in expected if key(row) not in previous_keys]
    originals = sum(row["photo"]["kind"] != "editorial-illustration" for row in added)
    print(f"New covers: {len(added)} ({originals} source photographs, "
          f"{len(added) - originals} generated), {len(pending)} pending")
    write(args.manifest, {"edition": edition, "covers": expected,
                          "check_media": sorted(covered if target else covered - previous_keys)})


if __name__ == "__main__":
    main()
