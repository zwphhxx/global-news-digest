"""Coalesce explicitly non-urgent review requests, never discard them."""
from datetime import datetime, timedelta
import json
import re
import subprocess

from .major_filter import URGENT

REF = "refs/heads/gnd-review-buffer"
RISK = re.compile(
    r"breaking|urgent|dead|death|injur|blast|attack|assault|shoot|crash|rescue|trapped|"
    r"poison|contaminat|danger|warning|recall|threat|alert|public safety|cyber|breach|"
    r"sanction|invasion|coup|rate decision|central bank|default|bank run|collapse|"
    r"事故|预警|救援|召回|危机|袭击|被困|受伤|泄漏|疫情|遇袭|警报|突发", re.I)


def can_wait(row):
    return (row.get("reviewPriority") == "A" and row.get("batchSafe") is True
            and row.get("revised") is False and not URGENT.search(row["title"])
            and not RISK.search(row["title"]))


def plan(fresh, pending, seen, as_of, *, enabled=True):
    now = datetime.fromisoformat(as_of)
    sent = set(seen)
    # A prior flush is committed with its seen ledger. A failed flush leaves
    # the original buffer intact. New priority always overrides an older copy.
    waiting = {r["id"]: r for r in pending.get("leads", []) if r["id"] not in sent}
    start = datetime.fromisoformat(pending["since"]) if waiting else now
    waiting.update((r["id"], r) for r in fresh)
    rows = list(waiting.values())
    due = (not enabled or not timedelta(0) <= now - start < timedelta(hours=3)
           or len(rows) >= 20 or any(not can_wait(r) for r in rows))
    if due or not rows:
        return rows, {}
    return [], dict(since=start.isoformat(), leads=rows)


def read_buffer(remote, *, ref=REF, filename="pending.json"):
    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()
    if not git("ls-remote", "--heads", remote, ref):
        return "", {}
    git("fetch", "--no-tags", remote, ref)
    parent = git("rev-parse", "FETCH_HEAD")
    return parent, json.loads(git("show", parent + ":" + filename))


def save_buffer(remote, parent, state, *, ref=REF, filename="pending.json"):
    # A separate data-only ref avoids PR events and contains no workflow files.
    def git(*args, data=None):
        return subprocess.check_output(["git", "-c", "user.name=github-actions[bot]",
            "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com", *args],
            input=data, text=True).strip()
    blob = git("hash-object", "-w", "--stdin", data=json.dumps(state, ensure_ascii=False))
    tree = git("mktree", data=f"100644 blob {blob}\t{filename}\n")
    parents = ["-p", parent] if parent else []
    commit = git("commit-tree", tree, *parents, "-m", "Buffer nonurgent reviews")
    git("push", remote, commit + ":" + ref)
