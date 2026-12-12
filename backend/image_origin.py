"""Build-time routing for verified copies. Leave frozen JSON and local files intact."""
import hashlib
import json
import os
import re
from pathlib import Path
from shutil import copy2
from urllib.request import urlopen
from http.client import HTTPException
from time import time_ns

MEDIA = "https://zwphhxx.github.io/global-news-media"
PROXY = "https://global-news-vercel.vercel.app"
READER = "https://zwphhxx.github.io/global-news-digest"


def public_image_matches(path, expected, local, fetch=urlopen):
    """New images remain in Pages until the independent mirror catches up."""
    if not re.fullmatch(r"media/[0-9a-f]{64}\.(?:png|webp|jpe?g)", path):
        return False
    try:
        if hashlib.sha256(local(path)).hexdigest() == expected:
            return True
    except (OSError, HTTPException):
        pass
    try:
        with fetch(f"{MEDIA}/{path}?verify={time_ns()}", timeout=12) as response:
            return hashlib.sha256(response.read()).hexdigest() == expected
    except (OSError, HTTPException):
        return False



def image_manifest(root):
    files = {}
    for path in sorted((root / "media").rglob("*")):
        if not path.is_file():
            continue
        name = path.relative_to(root).as_posix()
        if re.fullmatch(r"media/(?:[a-f0-9]{64}\.(?:jpe?g|png|webp)|thumbs/[a-f0-9]{64}-(?:320|480)\.webp)", name):
            files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    (root / "media-index.json").write_text(json.dumps(files, separators=(",", ":")))
    return files


def verified_paths(files, base, fetch, lean):
    if not base:
        return set()
    try:
        with fetch(base + "/media-index.json", timeout=10) as response:
            remote = json.loads(response.read(8_000_000))
        if not isinstance(remote, dict):
            raise ValueError("Invalid image index")
        ready = {k for k, v in files.items() if remote.get(k) == v}
        if lean and ready:
            # Probe both file classes before omitting any bytes from this build.
            for group in (sorted(k for k in ready if "/thumbs/" not in k),
                          sorted(k for k in ready if "/thumbs/" in k)):
                for key in sorted(set(group[:1] + group[-1:])):
                    with fetch(f"{base}/{key}", timeout=12) as response:
                        if hashlib.sha256(response.read()).hexdigest() != files[key]:
                            raise ValueError(f"Mismatched image: {key}")
    except (OSError, HTTPException, ValueError) as error:
        print(f"Image index unavailable, trying remaining sources: {error}")
        ready = set()
    return ready


def configure(root, base, fetch=urlopen, lean=False, *, backup=None):
    files = image_manifest(root)
    if base and not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?:/[a-zA-Z0-9_-]+)*", base):
        raise ValueError("Expected HTTPS image site without trailing slash")
    primary = verified_paths(files, base, fetch, lean)
    direct = bool(lean and base and base != MEDIA)
    secondary = set()
    if direct and backup is not None and len(primary) < len(files):
        secondary = verified_paths(files, MEDIA, fetch, lean) - primary
        backup.update(secondary)
    ready = primary | secondary
    if not ready and not lean:
        return set()
    if not ready and base:
        print("::warning::No verified copies, keeping local images")
    missing = files.keys() - ready
    allow = len(ready) <= len(missing)
    config = dict(base=base or MEDIA, allow=allow, paths=sorted(ready if allow else missing))
    if lean:
        config.update(proxy=PROXY, reader=READER, direct=direct)
    if direct:
        # Encode the smaller set even during a complete R2 outage.
        config.update(fallback=MEDIA, preferBackup=len(secondary) > len(primary),
                      exceptions=sorted(min((secondary, primary), key=len)))
    app = root / "app.js"
    source = app.read_text()
    marker = "const imageRoute = null;"
    if marker not in source:
        raise ValueError("Missing image route marker")
    app.write_text(source.replace(marker, "const imageRoute = " + json.dumps(config) + ";", 1))
    print(f"Verified image manifest matches for {len(ready)}/{len(files)} files")
    return ready


def export_pages(root, destination, base, ready, *, backup=frozenset()):
    """Copy a fresh deployment, never remove local originals or frozen data."""
    from reader_media import capacity

    files = json.loads((root / "media-index.json").read_bytes())
    if not backup.issubset(ready) or not ready.issubset(files):
        raise ValueError("Unknown media in export")
    if destination.resolve().is_relative_to(root.resolve()):
        raise ValueError("Export must be outside the build tree")
    destination.mkdir()

    def route(match):
        key = match[1]
        if key not in files:
            raise ValueError(f"Missing article image {key}")
        origin = MEDIA if key in backup else base if key in ready else READER
        return f'src="{origin}/{key}"'

    for path in root.rglob("*"):
        key = path.relative_to(root).as_posix()
        if not path.is_file() or key in ready or key in ("reader-release.json", "capacity.json"):
            continue
        target = destination / key
        target.parent.mkdir(parents=True, exist_ok=True)
        if key.startswith("articles/") and key.endswith("/index.html"):
            target.write_text(re.sub(r'src="\./(media/[^"]+)"', route, path.read_text()))
        else:
            copy2(path, target)
    info = {"origin": base, "external": len(ready), "pending": len(files) - len(ready),
            "savedBytes": sum((root / k).stat().st_size for k in ready)}
    if base and base != MEDIA:
        info.update(primary=len(ready) - len(backup), fallback=MEDIA, fallbackCount=len(backup))
    (destination / "media-status.json").write_text(json.dumps(info))
    print("Media export", info)
    history = os.getenv("GND_CAPACITY_HISTORY")
    capacity(destination, Path(history) if history else None)
