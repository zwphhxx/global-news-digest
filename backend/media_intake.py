"""Store originals before committing their references. Never accept user supplied remote URLs."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import subprocess
from time import sleep
from urllib.request import urlopen

NAME = re.compile(r"([a-f0-9]{64})\.(?:webp|png|jpe?g)")
MEDIA = "https://zwphhxx.github.io/global-news-media/media/"
RAW = "https://raw.githubusercontent.com/zwphhxx/global-news-media/main/media/"


def intake_url(name):
    return f"https://github.com/zwphhxx/global-news-digest/releases/download/images-{name[:2]}/"


def checked(name, data):
    match = NAME.fullmatch(name)
    if not match or not data or sha256(data).hexdigest() != match[1]:
        raise ValueError(f"Invalid or damaged image: {name}")
    return data


def read_copy(name, fetch=urlopen):
    if not NAME.fullmatch(name):
        raise ValueError("Unexpected media key")
    for attempt in range(3):
        for prefix in (MEDIA, RAW, intake_url(name)):
            try:
                with fetch(prefix + name, timeout=15) as response:
                    return checked(name, response.read(25_000_001))
            except (OSError, ValueError, HTTPException):
                pass
        sleep(attempt + 1)
    raise ValueError(f"Cannot restore verified original {name}")


def hydrate(root, retrieve=read_copy):
    refs = root / "media-refs"
    if not refs.exists():
        return
    dest = root / "media"
    dest.mkdir(exist_ok=True)
    def restore(ref):
        name = ref.stem
        if not NAME.fullmatch(name) or ref.is_symlink() or json.loads(ref.read_bytes()) != {"image": name}:
            raise ValueError("Invalid media reference")
        target = dest / name
        if target.is_symlink():
            raise ValueError("Unexpected media symlink")
        if target.exists():
            checked(name, target.read_bytes())
        else:
            target.write_bytes(checked(name, retrieve(name)))
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(restore, refs.glob("*.json")))


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def record(content, names):
    refs = content / "media-refs"
    refs.mkdir(exist_ok=True)
    for name in names:
        if not NAME.fullmatch(name):
            raise ValueError("Invalid media reference")
        (refs / (name + ".json")).write_text(json.dumps({"image": name}) + "\n")


def publish(files):
    if os.environ.get("GND_MEDIA_INTAKE") != "release":
        raise ValueError("No image intake configured")
    names = []
    for file in files:
        if file.is_symlink() or not file.is_file():
            raise ValueError("Expected a real image")
        name = file.name
        checked(name, file.read_bytes())
        tag = "images-" + name[:2]
        repo = ["--repo", "zwphhxx/global-news-digest"]
        def release(*args):
            return subprocess.run(["gh", "release", *args, *repo], capture_output=True).returncode
        if release("view", tag):
            if release("create", tag, "--prerelease", "--latest=false", "--title", tag, "--notes",
                       "全球新闻动态 · 图片暂存") and release("view", tag):
                raise RuntimeError("Media intake unavailable")
        release("upload", tag, str(file.resolve()))
        # A duplicate is safe only if its public bytes match.
        for attempt in range(4):
            try:
                with urlopen(intake_url(name) + name, timeout=20) as response:
                    checked(name, response.read(25_000_001))
                break
            except (OSError, HTTPException):
                if attempt == 3:
                    raise
                sleep(2 ** attempt)
        names.append(name)
    return names


def enabled():
    return os.environ.get("GND_MEDIA_INTAKE") == "release"


def externalize(root):
    untracked = git(root, "ls-files", "--others", "--exclude-standard", "--", "content/media").splitlines()
    files = [root / path for path in untracked
             if not (root / "content/media-refs" / (Path(path).name + ".json")).exists()]
    if files:
        names = publish(files)
        record(root / "content", names)
        git(root, "add", "--", "content/media-refs")
        print(f"Stored {len(names)} originals; staged references only")


if __name__ == "__main__":
    import sys
    root = Path(__file__).resolve().parents[1]
    if sys.argv[1:] == ["hydrate"]:
        hydrate(root / "content")
    elif sys.argv[1:] == ["publish"]:
        externalize(root)
    else:
        raise SystemExit("Expected hydrate or publish")
