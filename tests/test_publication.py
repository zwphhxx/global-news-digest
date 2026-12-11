from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from shutil import copytree
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from edition_validation import ROOT
from publication import BaseChanged, GitPublication, STATE_BRANCH, Store, git, persist_git_state, publish_next


def window(offset=0, duration=1):
    origin = datetime(2026, 12, 10, 5, tzinfo=timezone.utc)
    return {"start": (origin + timedelta(hours=offset)).isoformat(),
            "end": (origin + timedelta(hours=offset + duration)).isoformat()}


def source_check(offset=0, status="complete"):
    return {"status": status, "window": window(offset), "evidenceRef": "source-checked"}


def receipt(id="run-a", offset=0, source=None, selected=0, stage=None):
    return {"runId": id, "scheduledWindow": window(offset), "expectedScopes": ["issuer"], "sourceChecks": {"issuer": source or source_check(offset)},
            "candidates": selected, "selected": selected, "failureStage": stage, "finished": True}


class SimulatedTransport:
    def __init__(self, root):
        self.root = root
        self.base = "head-a"
        self.writes = []
        self.prepares = []
        self.release = {}
        self.available = False
        self.interrupt = False
        self.race = True

    def head(self):
        return self.base

    def release_commit(self, packet_hash, base):
        return self.release.get(packet_hash)

    @contextmanager
    def checkout(self, base):
        self.prepares.append(base)
        yield self.root

    def commit(self, base, root, changed):
        if self.race:
            self.race = False
            self.base = "head-foreign"
            raise BaseChanged()
        assert base == self.base
        digest = changed[-1].stem
        self.writes.append(digest)
        self.release[digest] = "head-release"
        self.base = "head-release"
        return self.base

    def read_public(self, packet):
        return self.available

    def deploy(self, commit):
        if self.interrupt:
            raise OSError("simulated deployment interruption")
        self.available = True
        return "deploy-1"


class Publication(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.store = Store(self.root / "state")
        self.edition = json.loads(next((ROOT / "examples/editions").glob("*.json")).read_text())

    def test_source_progress_does_not_skip_uncovered_interval(self):
        self.assertEqual(self.store.record(receipt())["status"], "no_new")
        failed = self.store.record(receipt("run-b", 1, source_check(1, "failed"), stage="collection"))
        self.assertEqual(failed["status"], "failed")
        partial = self.store.record(receipt("run-c", 2, source_check(1)))
        self.assertEqual(partial["status"], "partial")
        self.store.record(receipt("run-d", 3))
        progress = self.store.source_progress()["issuer"]
        self.assertEqual(progress["coveredThrough"], window(1)["end"])
        self.assertEqual(len(progress["coveredIntervals"]), 2)
        self.assertEqual(self.store.record(receipt("run-e", 2))["status"], "no_new")
        self.assertEqual(self.store.source_progress()["issuer"]["coveredThrough"], window(3)["end"])

    def test_no_new_requires_the_whole_planned_scope_and_a_boolean(self):
        first = {**receipt(), "expectedScopes": ["issuer", "regional"]}
        self.assertEqual(self.store.record(first)["status"], "partial")
        self.assertEqual(self.store.run("run-a")["sourceChecks"]["regional"]["status"], "uncovered")
        with self.assertRaisesRegex(ValueError, "boolean"):
            self.store.record({**first, "finished": "false"})
        with self.assertRaisesRegex(ValueError, "conflicting run scope"):
            self.store.record(receipt())
        with self.assertRaisesRegex(ValueError, "accepted selection"):
            second = self.store.record(receipt("run-b", selected=2))
            self.store.freeze(second["runId"], "news", self.edition, None, [])

    def test_publish_replays_after_lost_notification_cas_conflict_and_deploy_failure(self):
        self.assertEqual(self.store.record(receipt(selected=1))["status"], "needs_review")
        packet = self.store.freeze("run-a", "news", self.edition, None, ["library-photo"])
        recovered = Store(self.root / "state")
        self.assertEqual(list(recovered.pending()), [packet])
        self.assertEqual(recovered.freeze("run-a", "news", self.edition, None, ["library-photo"]), packet)
        transport = SimulatedTransport(self.root)
        transport.interrupt = True
        paths = [Path("content/releases") / f'{packet["packetHash"]}.json']
        with patch("publication.apply_packet", return_value=paths), patch("publication.prepare"):
            first = publish_next(recovered, packet, transport)
            self.assertEqual(first["status"], "awaiting_public")
            self.assertFalse(first["publicReadback"]["verified"])
            self.assertEqual(first["imageStatus"], "pending")
            self.assertEqual(transport.prepares, ["head-a", "head-foreign"])
            transport.interrupt = False
            second = publish_next(recovered, packet, transport)
        self.assertEqual(second["status"], "online")
        self.assertEqual(len(transport.writes), 1)
        self.assertEqual(list(recovered.pending()), [])

    def test_remote_manifest_recovers_commit_after_receipt_write_fails(self):
        self.store.record(receipt(selected=1))
        packet = self.store.freeze("run-a", "news", self.edition, None, [])
        transport = SimulatedTransport(self.root)
        transport.race = False
        paths = [Path("content/releases") / f'{packet["packetHash"]}.json']
        with patch("publication.apply_packet", return_value=paths), patch("publication.prepare"):
            with patch.object(self.store, "write_run", side_effect=OSError("state store offline")):
                with self.assertRaises(OSError):
                    publish_next(self.store, packet, transport)
            self.assertEqual(self.store.run("run-a")["status"], "frozen")
            run = publish_next(self.store, packet, transport)
        self.assertEqual(run["status"], "online")
        self.assertEqual(len(transport.writes), 1)

    def test_bare_git_writer_commits_and_recovers_the_actual_release_manifest(self):
        remote = self.root / "publication.git"
        seed = self.root / "fixture-main"
        git(self.root, "init", "--bare", str(remote))
        git(self.root, "init", "-b", "main", str(seed))
        for name in ("content", "frontend"):
            copytree(ROOT / name, seed / name)
        git(seed, "add", "--", "content", "frontend")
        git(seed, "-c", "user.name=Publication Fixture", "-c", "user.email=fixture@users.noreply.github.com",
            "commit", "-m", "Seed fixture content and reader")
        git(seed, "push", str(remote), "HEAD:refs/heads/main")
        self.store.record(receipt(selected=1))
        packet = self.store.freeze("run-a", "news", self.edition, None, [])
        deployed = []
        writer = GitPublication(str(remote), lambda commit: deployed.append(commit) or "mock-pages-id",
                                lambda selected: bool(deployed))
        start = writer.head()
        result = publish_next(self.store, packet, writer)
        self.assertEqual(result["status"], "online")
        self.assertNotEqual(result["commit"], start)
        self.assertEqual(writer.release_commit(packet["packetHash"], writer.head()), result["commit"])
        with writer.checkout(start) as stale:
            with self.assertRaises(BaseChanged):
                writer.commit(start, stale, [])

    def test_state_survives_a_fresh_clone_and_process(self):
        origin = self.root / "state-origin.git"
        checkout = self.root / "first"
        refreshed = self.root / "second"
        git(self.root, "init", "--bare", str(origin))
        git(self.root, "init", "-b", STATE_BRANCH, str(checkout))
        git(checkout, "remote", "add", "origin", str(origin))
        command = [sys.executable, str(ROOT / "backend/publication.py"), "--state", str(checkout), "--persist-git"]
        receipt_path = self.root / "receipt.json"
        receipt_path.write_text(json.dumps(receipt(selected=1)))
        issue_path = self.root / "issue.json"
        issue_path.write_text(json.dumps(self.edition))
        subprocess.run([*command, "record", str(receipt_path)], check=True, capture_output=True, text=True)
        saved = subprocess.run([*command, "freeze", "run-a", "news", str(issue_path)],
                               check=True, capture_output=True, text=True)
        git(self.root, "clone", "--branch", STATE_BRANCH, str(origin), str(refreshed))
        packet = list(Store(refreshed).pending())[0]
        self.assertEqual(packet["packetHash"], json.loads(saved.stdout)["packetHash"])
        self.assertEqual(git(refreshed, "rev-parse", "HEAD"), json.loads(saved.stdout)["stateCommit"])
        (refreshed / "unrelated.txt").write_text("unrelated")
        git(refreshed, "add", "--", "unrelated.txt")
        with self.assertRaisesRegex(ValueError, "unrelated"):
            persist_git_state(Store(refreshed))
