"""Emit provider-reported usage with the same provenance for all news lanes."""
from datetime import datetime, timezone
import json
import os
from threading import Lock


def record(provider, model, usage, *, task=None, endpoint=None, searches=None):
    counts = {key: usage[key] for key in ("input_tokens", "output_tokens", "total_tokens")
              if isinstance(usage, dict) and type(usage.get(key)) is int and usage[key] >= 0}
    entry = dict(schema="GND_USAGE_V1", at=datetime.now(timezone.utc).isoformat(), provider=provider,
                 model=model, task=task, endpoint=endpoint, searches=searches,
                 workflow=os.getenv("GITHUB_WORKFLOW"), job=os.getenv("GITHUB_JOB"),
                 run_id=os.getenv("GITHUB_RUN_ID"), run_attempt=os.getenv("GITHUB_RUN_ATTEMPT"), **counts)
    line = json.dumps(entry, sort_keys=True)
    print("GND_USAGE " + line, flush=True)
    if path := os.getenv("GND_MODEL_USAGE_FILE"):
        try:
            with open(path, "a", encoding="utf-8") as out:
                out.write(line + "\n")
        except OSError:
            print("::warning title=Model usage receipt::Usage is available in the Actions log", flush=True)
    return counts


class CallBudget:
    """A configured per-process ceiling includes failed provider requests."""

    def __init__(self):
        self.count = 0
        self.lock = Lock()

    def exhausted(self, cap):
        return cap is not None and self.count >= cap

    def reserve(self, cap):
        with self.lock:
            if self.exhausted(cap):
                return False
            self.count += 1
            return True


def kimi_call_limit():
    value = os.getenv("GND_KIMI_CALL_LIMIT", "").strip()
    if not value:
        return None
    if not value.isascii() or not value.isdecimal():
        raise ValueError("GND_KIMI_CALL_LIMIT must be a non-negative integer")
    return int(value)
