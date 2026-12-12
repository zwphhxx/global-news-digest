"""Record source coverage and stage durable, idempotent publication packages."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from shutil import copyfile, copyfileobj
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory

import media_intake
from historical_media import known
from check_release import assets
from editorial_rules import VERSION as RULES_VERSION
from edition_validation import fingerprint, public_url, read_news_archive, timestamp, validate
from company_reports import filing_document, read_reports as read_companies
from voices_report import read_report as read_voices
from prepare_reader import prepare

STATE_BRANCH = "gnd-publication-state"
RUN_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,127}")
MEDIA = re.compile(r"([a-f0-9]{64})\.(?:webp|png|jpe?g)")
PHOTO_KINDS = {"photo": "news", "company-photo": "company"}
KINDS = {"news": ("editions", r"issue-\d{8}t\d{4}z"),
         "voice": ("voices", r"voices-\d{8}t\d{2}z"),
         "company": ("companies", r"companies-\d{8}t\d{2}z")}
SOURCE_STATES = {"complete", "failed", "partial", "uncovered"}
RECEIPT_STATUS = {
    "running", "partial", "no_new", "needs_review", "frozen", "awaiting_public", "failed", "online",
}


class BaseChanged(RuntimeError):
    """The expected publication base lost a compare-and-swap race."""


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as pending:
        json.dump(value, pending, ensure_ascii=False, separators=(",", ":"))
        pending.write("\n")
    Path(pending.name).replace(path)


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def interval(record):
    start, end = (timestamp(record[key]) for key in ("start", "end"))
    if start >= end:
        raise ValueError("Invalid source window")
    return start, end


def normalized_window(value):
    interval(value)
    return {key: value[key] for key in ("start", "end")}


def safe_id(value, label):
    if not isinstance(value, str) or not RUN_ID.fullmatch(value):
        raise ValueError(f"Invalid {label}")
    return value


def normalize_checks(expected, checks):
    if not isinstance(expected, list) or not expected or any(safe_id(label, "source scope") != label for label in expected):
        raise ValueError("Register the expected source scope before recording the run")
    if len(set(expected)) != len(expected) or not isinstance(checks, dict) or set(checks) - set(expected):
        raise ValueError("Source checks must belong to the planned scope")
    result = {}
    for label in expected:
        row = checks.get(label, {"status": "uncovered"})
        status = row["status"]
        if status not in SOURCE_STATES:
            raise ValueError("Unknown source status")
        entry = {"status": status}
        if "window" in row:
            entry["window"] = normalized_window(row["window"])
        if status == "complete" and "window" not in entry:
            raise ValueError("Complete source checks require an actual window")
        for field in ("evidenceRef", "failureCode"):
            if row.get(field):
                entry[field] = safe_id(row[field], field)
        if status == "complete" and "evidenceRef" not in entry:
            raise ValueError("Complete source checks require an evidence reference")
        result[label] = entry
    return result


def receipt_status(checks, scheduled, candidates, selected, failure, finished):
    if failure:
        return "failed"
    if not finished:
        return "running"
    if selected or candidates:
        return "needs_review"
    planned_start, planned_end = interval(scheduled)
    for row in checks.values():
        if row["status"] != "complete":
            return "partial"
        actual_start, actual_end = interval(row["window"])
        if actual_start > planned_start or actual_end < planned_end:
            return "partial"
    return "no_new"


class Store:
    """A dedicated state checkout/mount. Site builds never consume this directory."""

    def __init__(self, path):
        self.path = Path(path).resolve()
        if (self.path / "content").exists() or (self.path / "frontend").exists():
            raise ValueError("Use a separate publication state checkout")

    def run(self, run_id):
        return load(self.path / "runs" / f'{safe_id(run_id, "run ID")}.json')

    def write_run(self, receipt):
        save(self.path / "runs" / f'{receipt["runId"]}.json', receipt)
        return self.run(receipt["runId"])

    def record(self, payload):
        run_id = safe_id(payload["runId"], "run ID")
        scheduled = normalized_window(payload["scheduledWindow"])
        scopes = payload.get("expectedScopes")
        checks = normalize_checks(scopes, payload["sourceChecks"])
        finished = payload.get("finished", False)
        if type(finished) is not bool:
            raise ValueError("Run completion must be a boolean")
        candidates, selected = payload.get("candidates", 0), payload.get("selected", 0)
        if type(candidates) is not int or type(selected) is not int or not 0 <= selected <= candidates:
            raise ValueError("Invalid source candidate counts")
        failure = payload.get("failureStage")
        status = receipt_status(checks, scheduled, candidates, selected, failure, finished)
        receipt = {
            "schema": "GND_RUN_V1", "runId": run_id, "status": status, "rulesVersion": RULES_VERSION,
            "scheduledWindow": scheduled, "expectedScopes": sorted(scopes), "sourceChecks": checks, "candidates": candidates,
            "selected": selected, "updatedAt": stamp(), "imageStatus": "not_requested",
        }
        receipt["scopeComplete"] = receipt_status(checks, scheduled, 0, 0, None, True) == "no_new"
        if payload.get("actualWindow"):
            receipt["actualWindow"] = normalized_window(payload["actualWindow"])
        if failure:
            receipt["failureStage"] = safe_id(failure, "failure stage")
        try:
            previous = self.run(run_id)
        except FileNotFoundError:
            return self.write_run(receipt)
        if (previous.get("packetHash") or previous["scheduledWindow"] != scheduled
            or previous.get("expectedScopes", sorted(previous["sourceChecks"])) != receipt["expectedScopes"]):
            raise ValueError("Frozen receipt or conflicting run scope")
        return self.write_run(receipt)

    def freeze(self, run_id, kind, payload, media, pending_images):
        receipt = self.run(run_id)
        if receipt["status"] not in {"needs_review", "frozen", "awaiting_public", "online"} or not receipt["selected"]:
            raise ValueError("Only a run with accepted content can freeze")
        path = package_path(kind, payload)
        accepted = payload["total"] if kind == "news" else 1 if kind in PHOTO_KINDS else len(payload["sections"])
        if accepted != receipt["selected"]:
            raise ValueError("Frozen content count does not match accepted selection")
        included = {}
        for item in sorted(media.glob("*")) if media else ():
            match = MEDIA.fullmatch(item.name)
            digest = sha256(item.read_bytes()).hexdigest() if match and item.is_file() else ""
            if not match or digest != match[1]:
                raise ValueError(f"Invalid media hash: {item.name}")
            cache = self.path / "media" / item.name
            cache.parent.mkdir(parents=True, exist_ok=True)
            if not cache.exists():
                with NamedTemporaryFile(dir=cache.parent, delete=False) as temporary, item.open("rb") as source:
                    copyfileobj(source, temporary)
                Path(temporary.name).replace(cache)
            if sha256(cache.read_bytes()).hexdigest() != digest:
                raise ValueError(f"Corrupt queued media: {item.name}")
            included[item.name] = digest
        if included and media_intake.enabled():
            media_intake.publish([self.path / "media" / name for name in included])
        image_backlog = sorted(set(pending_images))
        if any(not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,195}", value)
               for value in image_backlog):
            raise ValueError("Invalid pending image ID")
        body = {"kind": kind, "path": str(path), "payload": payload, "media": included, "pendingImages": image_backlog}
        packet_hash = fingerprint(body)
        if receipt.get("packetHash") not in (None, packet_hash):
            raise ValueError("Run already refers to a different frozen package")
        target = self.path / "queue" / f"{packet_hash}.json"
        record = {"schema": "GND_PACKET_V1", "packetHash": packet_hash, "runId": run_id, **body}
        if target.exists():
            existing = self.read_packet(target)
            if existing["runId"] != run_id:
                raise ValueError("Identical package already queued under its original run ID")
        else:
            save(target, record)
        if receipt["status"] not in ("awaiting_public", "online"):
            receipt.update(packetHash=packet_hash, status="frozen", updatedAt=stamp(),
                           imageStatus="pending" if image_backlog else "complete")
            self.write_run(receipt)
        return self.read_packet(target)

    def read_packet(self, path):
        packet = load(path)
        fields = ("kind", "path", "payload", "media", "pendingImages")
        if fingerprint({field: packet[field] for field in fields}) != path.stem or packet["packetHash"] != path.stem:
            raise ValueError(f"Frozen package no longer matches {path.name}")
        return packet

    def queue_paths(self):
        return sorted((self.path / "queue").glob("*.json"))

    def pending(self):
        for path in self.queue_paths():
            packet = self.read_packet(path)
            if self.run(packet["runId"])["status"] != "online":
                yield packet

    def image_backlog(self):
        packets = [self.read_packet(path) for path in self.queue_paths()]
        completed = {
            (packet["payload"]["editionId"], packet["payload"]["storyId"]) for packet in packets
            if packet["kind"] in PHOTO_KINDS and self.run(packet["runId"])["status"] == "online"
        }
        return [
            {"kind": packet["kind"], "issue": packet["payload"]["id"], "content": story,
             "packetHash": packet["packetHash"]}
            for packet in packets if packet["kind"] not in PHOTO_KINDS
            for story in packet["pendingImages"] if (packet["payload"]["id"], story) not in completed
        ]

    def source_progress(self):
        windows = {}
        for path in sorted((self.path / "runs").glob("*.json")):
            for scope, row in load(path)["sourceChecks"].items():
                choices = windows.setdefault(scope, set())
                if row["status"] == "complete":
                    choices.add(interval(row["window"]))
        result = {}
        for scope, periods in windows.items():
            merged = []
            for start, end in sorted(periods):
                if merged and start <= merged[-1][1]:
                    merged[-1][1] = max(end, merged[-1][1])
                else:
                    merged.append([start, end])
            result[scope] = {
                "coveredThrough": merged[0][1].isoformat() if merged else None,
                "coveredIntervals": [[start.isoformat(), end.isoformat()] for start, end in merged],
            }
        return result


def validate_report(payload, kind, path):
    if not payload.get("sections"):
        raise ValueError("No qualified sections to publish")
    for section in payload["sections"]:
        if (not isinstance(section["title"], str) or not section["title"].strip()
            or not section["paragraphs"] or not all(isinstance(part, str) and part.strip() for part in section["paragraphs"])
            or not section["sources"] or not all(public_url(row.get("url")) for row in section["sources"])):
            raise ValueError("Report sections require text and verifiable source links")
        if kind == "company" and not any(row.get("role") == "primary" and filing_document(row.get("url"))
                                         for row in section["sources"]):
            raise ValueError("Company sections require a specific primary filing")
    with TemporaryDirectory() as temp:
        file = Path(temp) / path.name
        save(file, payload)
        if kind == "voice":
            read_voices(file)
        else:
            read_companies(file.parent)


def package_path(kind, payload):
    if kind in PHOTO_KINDS:
        issue, story = payload["editionId"], payload["storyId"]
        if not re.fullmatch(KINDS[PHOTO_KINDS[kind]][1], issue) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,195}", story):
            raise ValueError("Invalid photo supplement locator")
        if not isinstance(payload.get("photo"), dict) or not payload["photo"].get("url"):
            raise ValueError("Photo supplement needs verified media")
        return Path("content/additions", kind, issue, story + ".json")
    if kind not in KINDS:
        raise ValueError("Unsupported publication kind")
    folder, pattern = KINDS[kind]
    identifier = payload["id"]
    if not re.fullmatch(pattern, identifier):
        raise ValueError("Invalid edition locator")
    path = Path("content", folder, identifier + ".json")
    if kind == "news":
        validate(payload)
    else:
        validate_report(payload, kind, path)
    return path


def apply_packet(root, store, packet):
    """Stage one frozen package in a disposable checkout of the latest base."""
    path = package_path(packet["kind"], packet["payload"])
    if str(path) != packet["path"]:
        raise ValueError("Frozen artifact path mismatch")
    target = root / path
    if target.exists() and load(target) != packet["payload"]:
        raise ValueError("Another package already occupies the stable locator")
    if packet["kind"] == "news":
        validate(packet["payload"], read_news_archive(root / "content")["editions"])
    if packet["kind"] == "photo":
        parent = packet["payload"]
        issues = read_news_archive(root / "content")["editions"]
        if not any(row["id"] == parent["editionId"] and any(s["id"] == parent["storyId"] for s in row["stories"])
                   for row in issues):
            raise ValueError("Photo supplement cannot resolve its frozen story")
    if packet["kind"] == "company-photo":
        supplement = packet["payload"]
        reports = read_companies(root / "content/companies")
        if not any(row["id"] == supplement["editionId"] and
                   any((section.get("articleId") or section["eventId"]) == supplement["storyId"]
                       for section in row["sections"]) for row in reports):
            raise ValueError("Company cover cannot resolve its frozen story")
    changed = [path]
    media_intake.hydrate(root / "content")
    for name, digest in packet["media"].items():
        medium = MEDIA.fullmatch(name)
        cached = store.path / "media" / name
        if medium and not cached.exists() and media_intake.enabled():
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_bytes(media_intake.read_copy(name))
        if not medium or medium[1] != digest or sha256(cached.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Corrupt queued media: {name}")
        if known(root / "content", name):
            continue
        relative = Path("content", "media", name)
        existing = root / relative
        if existing.exists() and sha256(existing.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Content-addressed media conflict: {name}")
        existing.parent.mkdir(parents=True, exist_ok=True)
        copyfile(cached, existing)
        if media_intake.enabled():
            media_intake.record(root / "content", [name])
            changed.append(Path("content/media-refs", name + ".json"))
        else:
            changed.append(relative)
    for url in assets(packet["payload"]):
        if not (root / "content" / url.lstrip("/")).is_file() and not known(root / "content", url.removeprefix("/media/")):
            raise ValueError("A frozen package references absent media. Record missing covers separately.")
    if not target.exists():
        save(target, packet["payload"])
    relative = Path("content/releases", packet["packetHash"] + ".json")
    save(root / relative, {"schema": "GND_RELEASE_V1", "packetHash": packet["packetHash"],
                           "artifact": str(path.relative_to(Path("content"))), "kind": packet["kind"],
                           "media": packet["media"], "payloadSha256": fingerprint(packet["payload"])})
    return [*changed, relative]


def publish_next(store, packet, transport, max_attempts=3):
    """Reopen current state on every attempt. The transport owns the write permission."""
    receipt = store.run(packet["runId"])
    receipt.update(packetHash=packet["packetHash"], imageStatus="pending" if packet["pendingImages"] else "complete")
    for attempt in range(max_attempts):
        base = transport.head()
        commit = transport.release_commit(packet["packetHash"], base)
        if commit is None:
            with transport.checkout(base) as root:
                try:
                    changed = apply_packet(root, store, packet)
                    with TemporaryDirectory() as candidate:
                        prepare(root / "content", Path(candidate), frontend=root / "frontend")
                except (OSError, ValueError):
                    receipt.update(status="failed", failureStage="candidate-validation", updatedAt=stamp())
                    store.write_run(receipt)
                    raise
                try:
                    commit = transport.commit(base, root, changed)
                except BaseChanged:
                    if attempt + 1 == max_attempts:
                        receipt.update(status="failed", failureStage="cas-conflict", updatedAt=stamp())
                        store.write_run(receipt)
                        raise
                    continue
        # This receipt is deliberately after the main commit. A missing receipt can
        # be reconstructed from the release manifest already present in main.
        receipt.update(commit=commit, status="awaiting_public", updatedAt=stamp())
        store.write_run(receipt)
        try:
            if not transport.read_public(packet):
                receipt["deployment"] = transport.deploy(commit)
            confirmed = transport.read_public(packet)
        except (OSError, RuntimeError):
            confirmed = False
            receipt["failureStage"] = "deployment-or-readback"
        receipt["publicReadback"] = {"checkedAt": stamp(), "verified": confirmed}
        if confirmed:
            receipt["status"] = "online"
            receipt.pop("failureStage", None)
        return store.write_run(receipt)
    raise RuntimeError("Publication retry exhausted")


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True, text=True).stdout.strip()


class GitPublication:
    """Opt-in Git writer. The deployment and public readback transports are supplied by the host."""

    def __init__(self, repository, deploy, read_public):
        self.repository = str(repository)
        self.deploy = deploy
        self.read_public = read_public

    def head(self):
        result = git(Path.cwd(), "ls-remote", "--exit-code", "--", self.repository, "refs/heads/main")
        return result.split()[0]

    @contextmanager
    def checkout(self, base):
        with TemporaryDirectory() as work:
            path = Path(work) / "current"
            git(Path(work), "clone", "--no-hardlinks", "--no-checkout", "--branch", "main",
                "--single-branch", "--", self.repository, str(path))
            git(path, "checkout", "--detach", base)
            yield path

    def release_commit(self, packet_hash, base):
        if not re.fullmatch(r"[a-f0-9]{64}", packet_hash):
            raise ValueError("Invalid release packet hash")
        path = f"content/releases/{packet_hash}.json"
        with self.checkout(base) as root:
            if not (root / path).is_file():
                return None
            manifest = load(root / path)
            artifact = Path(manifest["artifact"])
            if (manifest.get("schema") != "GND_RELEASE_V1" or manifest["packetHash"] != packet_hash
                or artifact.is_absolute() or ".." in artifact.parts
                or fingerprint(load(root / "content" / artifact)) != manifest["payloadSha256"]):
                raise ValueError("Release manifest does not identify the committed frozen artifact")
            return git(root, "log", "-1", "--format=%H", "--", path)

    def commit(self, base, root, paths):
        if git(root, "rev-parse", "HEAD") != base:
            raise ValueError("Writer checkout does not match the expected base")
        if self.head() != base:
            raise BaseChanged("Main advanced before publication")
        git(root, "add", "--", *(str(path) for path in paths))
        git(root, "-c", "user.name=GND Publisher", "-c", "user.email=gnd@users.noreply.github.com",
            "commit", "-m", "Publish frozen news package")
        try:
            git(root, "push", "--porcelain", "origin", "HEAD:refs/heads/main")
        except subprocess.CalledProcessError as error:
            output = (error.stdout or "") + (error.stderr or "")
            if ("non-fast-forward" in output or "fetch first" in output) and self.head() != base:
                raise BaseChanged("Main advanced during the fast-forward push") from None
            raise RuntimeError("Publication push rejected. Check writer authorization and branch rules.") from None
        return git(root, "rev-parse", "HEAD")


def verify_state_branch(path):
    if git(path, "branch", "--show-current") != STATE_BRANCH:
        raise ValueError(f"Persist only from the dedicated {STATE_BRANCH} branch")
    if Path(git(path, "rev-parse", "--show-toplevel")).resolve() != path.resolve():
        raise ValueError("State path must be the root of the dedicated checkout")


def persist_git_state(store):
    verify_state_branch(store.path)
    allowed = {"runs", "queue", "media"}
    staged = git(store.path, "diff", "--cached", "--name-only", "-z").split("\0")
    if any(Path(name).parts[0] not in allowed for name in staged if name):
        raise ValueError("Dedicated state index contains unrelated staged paths")
    entries = [name for name in ("runs", "queue", "media") if (store.path / name).exists()
               and (name != "media" or not media_intake.enabled())]
    if entries:
        git(store.path, "add", "--", *entries)
        if git(store.path, "diff", "--cached", "--name-only"):
            git(store.path, "-c", "user.name=GND State Writer", "-c", "user.email=gnd@users.noreply.github.com",
                "commit", "-m", "Record frozen publication state")
    git(store.path, "push", "origin", f"HEAD:refs/heads/{STATE_BRANCH}")
    remote = git(store.path, "ls-remote", "origin", f"refs/heads/{STATE_BRANCH}").split()
    if not remote or remote[0] != git(store.path, "rev-parse", "HEAD"):
        raise ValueError("Publication state readback did not match the recorded version")
    return remote[0]


def shadow_scan(store, repository, output):
    repository = repository.resolve()
    if output.resolve().is_relative_to(repository) or output.resolve().is_relative_to(store.path):
        raise ValueError("Choose a separate directory for candidate output")
    base = git(repository, "rev-parse", "HEAD")
    results = []
    for path in store.queue_paths():
        try:
            packet = store.read_packet(path)
            if store.run(packet["runId"])["status"] == "online":
                continue
            digest = packet["packetHash"]
            with TemporaryDirectory() as temp:
                root = Path(temp) / "repo"
                git(Path(temp), "clone", "--no-hardlinks", "--no-checkout", str(repository), str(root))
                git(root, "checkout", "--detach", base)
                changed = apply_packet(root, store, packet)
                # The same build runs without a push, deployment request or image generation.
                candidate = output / digest
                prepare(root / "content", candidate, frontend=root / "frontend")
            results.append({"status": "candidate", "packetHash": digest, "base": base, "candidate": str(candidate),
                            "changed": [str(path) for path in changed]})
        except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
            results.append({"status": "failed", "queueEntry": path.name, "base": base, "error": str(error)})
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--persist-git", action="store_true", help="Commit, push and read back the dedicated state branch")
    commands = parser.add_subparsers(dest="command", required=True)
    record = commands.add_parser("record")
    record.add_argument("input", type=Path)
    freeze = commands.add_parser("freeze")
    freeze.add_argument("run")
    freeze.add_argument("kind", choices=[*KINDS, *PHOTO_KINDS])
    freeze.add_argument("payload", type=Path)
    freeze.add_argument("--media", type=Path)
    freeze.add_argument("--pending-image", action="append", default=[])
    scan = commands.add_parser("scan")
    scan.add_argument("repository", type=Path)
    scan.add_argument("output", type=Path)
    commands.add_parser("progress")
    commands.add_parser("image-backlog")
    args = parser.parse_args()
    store = Store(args.state)
    if args.persist_git:
        if args.command not in ("record", "freeze"):
            parser.error("--persist-git only applies to record and freeze")
        verify_state_branch(store.path)
    if args.command == "record":
        result = store.record(load(args.input))
    elif args.command == "freeze":
        packet = store.freeze(args.run, args.kind, load(args.payload), args.media, args.pending_image)
        result = {key: packet[key] for key in ("kind", "runId", "packetHash")}
    elif args.command == "scan":
        result = shadow_scan(store, args.repository, args.output)
    elif args.command == "progress":
        result = store.source_progress()
    else:
        result = store.image_backlog()
    if args.persist_git:
        result["stateCommit"] = persist_git_state(store)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
