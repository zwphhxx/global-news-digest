"""Publish one frozen recovery edition without touching the user's checkout."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from shutil import copyfile
import subprocess
from tempfile import TemporaryDirectory
import time
from urllib.request import urlopen

from build import validate, timestamp
from prepare_reader import validate_feature_articles
from check_release import assets

REPO = "git@github.com:zwphhxx/global-news-digest.git"
SITE = "https://zwphhxx.github.io/global-news-digest"


def git(directory, *args):
    return subprocess.run(["git", "-C", str(directory), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def check_live(edition):
    for attempt in range(25):
        try:
            with urlopen(f"{SITE}/news-data.json?check={time.time_ns()}", timeout=15) as response:
                record = next((e for e in json.load(response)["editions"] if e["id"] == edition["id"]), None)
            if record == edition:
                return
        except (OSError, ValueError) as error:
            print(f"Archive read: {error}", flush=True)
        if attempt < 24:
            time.sleep(5)
    raise RuntimeError("Committed, awaiting Pages verification. Retry with the same frozen file.")


def publish(path):
    edition = json.loads(path.read_text())
    validate(edition)
    validate_feature_articles(edition)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        git(root, "clone", "--depth=1", "--branch", "main", REPO, ".")
        content = root / "content"
        target = content / "editions" / (edition["id"] + ".json")
        if target.exists():
            if json.loads(target.read_text()) != edition:
                raise ValueError("Edition ID already has different content")
        else:
            history = json.loads((content / "baseline/news-data.json").read_text())["editions"]
            history.extend(json.loads(item.read_text()) for item in target.parent.glob("*.json"))
            start, end = timestamp(edition["windowStart"]), timestamp(edition["windowEnd"])
            if any(timestamp(e["windowEnd"]) > start and timestamp(e["windowStart"]) < end for e in history
                   if "windowStart" in e and "windowEnd" in e):
                raise ValueError("Window already covered; refresh the archive before recovering")
            known = {s["id"] for e in history for s in e["stories"]}
            if known.intersection(edition["story_ids"]):
                raise ValueError("Previously published story ID; review before submitting")
            for url in set(assets(edition)):
                if not re.fullmatch(r"/media/[a-f0-9]{64}\.(webp|jpg|jpeg|png)", url):
                    raise ValueError("Local media needs a SHA-256 filename")
                destination = content / url.lstrip("/")
                if not destination.exists():
                    copyfile(path.parent / url.lstrip("/"), destination)
                if sha256(destination.read_bytes()).hexdigest() != destination.stem:
                    raise ValueError(f"Media hash mismatch: {url}")
            target.write_text(json.dumps(edition, ensure_ascii=False, indent=2) + "\n")
            git(root, "add", "content/media", str(target.relative_to(root)))
            git(root, "-c", "user.name=GND Publisher", "-c", "user.email=zwphhxx@users.noreply.github.com",
                "commit", "-m", "Publish " + edition["id"])
            git(root, "push", "origin", "HEAD:main")
        print("Git verified:", git(root, "rev-parse", "HEAD"), edition["id"], flush=True)
    check_live(edition)
    print("Public edition verified:", SITE + "/?edition=" + edition["id"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", type=Path)
    publish(parser.parse_args().edition)
