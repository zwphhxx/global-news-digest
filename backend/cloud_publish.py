"""Ingest one reviewed edition and restore missing covers on a hosted runner."""
import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from build import ROOT, LEVELS, timestamp, validate
from cloud_covers import GENERATED, render_covers
from prepare_reader import validate_feature_articles

CONTENT = ROOT / "content"
SITE = "https://zwphhxx.github.io/global-news-digest"
ISSUE = re.compile(r"issue-\d{8}t\d{4}z")
STORY = re.compile(r"[a-z0-9][a-z0-9-]{0,159}")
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


def public_url(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.hostname and not (parts.username or parts.password)


def ingest(content, edition, editions, now):
    validate(edition)
    validate_feature_articles(edition)
    issue = edition["id"]
    if edition.get("end") != {"schema": "END_NEWS_V2", "total": edition["total"]}:
        raise ValueError("Missing or mismatched END_NEWS_V2")
    if timestamp(edition["windowEnd"]) > now:
        raise ValueError("Editorial cutoff is in the future")
    if issue in editions:
        if edition != editions[issue]:
            raise ValueError("Existing edition has different content")
        return
    start, end = (timestamp(edition[field]) for field in ("windowStart", "windowEnd"))
    for previous in editions.values():
        if "windowStart" in previous and "windowEnd" in previous:
            if timestamp(previous["windowStart"]) < end and timestamp(previous["windowEnd"]) > start:
                raise ValueError(f"Edition overlaps {previous['id']}")
    existing_ids = {s["id"] for e in editions.values() for s in e["stories"]}
    if existing_ids.intersection(edition["story_ids"]):
        raise ValueError("Story ID has already been published")
    for story in edition["stories"]:
        if not STORY.fullmatch(story["id"]):
            raise ValueError("Invalid story ID")
        if story["level"] in ("S", "A") and (
            not story.get("evidence") or not story.get("sources")
            or any(not public_url(row.get("url", "")) for row in story["sources"])
        ):
            raise ValueError(f"{story['id']}: S/A requires evidence and valid supporting sources")
    write(content / "editions" / f"{issue}.json", edition)
    editions[issue] = edition


def photo_usable(photo, content):
    if not photo or not all(photo.get(k) for k in ("url", "credit", "license")):
        return False
    url = photo["url"]
    local = LOCAL_MEDIA.fullmatch(url)
    if local:
        asset = content / url.lstrip("/")
        if not asset.is_file() or sha256(asset.read_bytes()).hexdigest() != local[1]:
            return False
    elif not public_url(url):
        return False
    label = photo.get("label", "")
    kind = photo.get("kind")
    if kind == "editorial-illustration":
        return bool(photo.get("alt") and re.match(r"AI\s*主题插画", label))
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


def request_openai(endpoint, payload, secret, timeout):
    req = Request(
        "https://api.openai.com/v1/" + endpoint, method="POST",
        headers={"Authorization": "Bearer " + secret, "Content-Type": "application/json"},
        data=json.dumps(payload).encode(),
    )
    for attempt in range(2):
        try:
            with urlopen(req, timeout=timeout) as response:
                return json.load(response)
        except HTTPError as exc:
            if attempt or exc.code not in (429, 500, 502, 503, 504):
                details = ""
                if endpoint == "responses" and exc.code == 400:
                    try:
                        error = json.load(exc).get("error", {})
                        details = " " + " ".join(str(error.get(key) or "") for key in ("code", "param", "message"))[:320]
                    except (ValueError, OSError, AttributeError):
                        pass
                raise ValueError(f"{endpoint} failed with HTTP {exc.code}{details}") from None
        except (URLError, TimeoutError):
            if attempt:
                raise ValueError(f"{endpoint} timed out or was unreachable") from None
        time.sleep(8)


def fetch(path):
    req = Request(f"{SITE}/{path}?check={time.time_ns()}", headers={"Cache-Control": "no-cache"})
    with urlopen(req, timeout=12) as response:
        return response.read()


def pending_public(manifest, verify_bytes):
    if manifest["edition"]:
        archive = json.loads(fetch("news-data.json"))
        if manifest["edition"] not in archive["editions"]:
            return True
    if not manifest["covers"]:
        return False
    overlay = {key(row): row for row in json.loads(fetch("news-photo-additions.json"))["photos"]}
    checked = {tuple(ident) for ident in manifest["check_media"]}
    for row in manifest["covers"]:
        if overlay.get(key(row)) != row:
            return True
        if verify_bytes and key(row) in checked:
            url = row["photo"]["url"]
            stamp = LOCAL_MEDIA.fullmatch(url)
            if not stamp or sha256(fetch(url.lstrip("/"))).hexdigest() != stamp[1]:
                return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("event", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--check-pending", action="store_true")
    args = parser.parse_args()
    if args.check_pending or args.verify:
        manifest = read(args.manifest)
        attempts = 20 if args.verify else 1
        for attempt in range(attempts):
            try:
                if not pending_public(manifest, verify_bytes=True):
                    if args.verify:
                        print(f"Public readback verified: {len(manifest['covers'])} cover records, "
                              f"{len(manifest['check_media'])} image hashes")
                    else:
                        print("false")
                    return
            except (OSError, ValueError, KeyError):
                pass
            if attempt + 1 < attempts:
                time.sleep(15)
        if args.verify:
            raise SystemExit("Push accepted, public readback pending or mismatched")
        print("true")
        return

    inputs = read(args.event).get("inputs", {})
    target = inputs.get("issue_id", "").strip()
    frozen = inputs.get("edition_json", "").strip()
    edition = json.loads(frozen) if frozen else None
    now = datetime.now(timezone.utc)
    # A new submission can attempt its whole issue up to the workflow limit.
    # The smaller hourly budget applies to recovery across the archive.
    default_limit = "12" if edition else os.getenv("GND_MAX_IMAGES") or "6"
    limit = int(inputs.get("max_images") or default_limit)
    if not 1 <= limit <= 12:
        raise ValueError("max_images must be from 1 to 12")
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
    selected = select_cover_jobs(candidates, limit, target, now)
    print(f"Missing covers: {len(candidates)}; selected: {len(selected)}")
    previous_keys = {key(row) for row in expected}
    secret = os.getenv("GND_OPENAI_API_KEY")
    if candidates and not args.preview:
        if secret:
            def save_row(row):
                issue, story = key(row)
                write(CONTENT / "additions/photo" / issue / (story + ".json"), row)
                expected.append(row)

            render_covers(CONTENT, selected, secret, request_openai, existing, save_row)
        else:
            print("Cover queue pending: repository secret GND_OPENAI_API_KEY is absent")
    covered = {key(row) for row in expected}
    pending = []
    for _, issue, story in candidates:
        if (issue, story["id"]) not in covered:
            pending.append((issue, story["id"]))
    for issue, story in pending[:limit]:
        print(f"Cover pending: {issue}/{story}")
    added = [row for row in expected if key(row) not in previous_keys]
    originals = sum(row["photo"]["kind"] != "editorial-illustration" for row in added)
    print(f"New covers: {len(added)} ({originals} source photographs, "
          f"{len(added) - originals} generated), {len(pending)} pending")
    write(args.manifest, {"edition": edition, "covers": expected,
                          "check_media": sorted(covered if target else covered - previous_keys)})


if __name__ == "__main__":
    main()
