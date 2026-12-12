"""Build-time routing for verified copies. Leave frozen JSON and local files intact."""
import hashlib
import json
import re
from urllib.request import urlopen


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


def configure(root, base, fetch=urlopen):
    files = image_manifest(root)
    if not base:
        return
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?:/[a-zA-Z0-9_-]+)*", base):
        raise ValueError("Expected HTTPS image site without trailing slash")
    try:
        with fetch(base + "/media-index.json", timeout=10) as response:
            remote = json.loads(response.read(8_000_000))
        if not isinstance(remote, dict):
            raise ValueError("Invalid image index")
    except (OSError, ValueError) as error:
        print(f"::warning::Using original media after image index failure: {error}")
        return
    ready = {k for k, v in files.items() if remote.get(k) == v}
    if not ready:
        print("::warning::No verified copies, using local media")
        return
    # Keep the smaller side of the set in the JS bundle. Only hash paths are eligible.
    missing = files.keys() - ready
    allow = len(ready) <= len(missing)
    config = dict(base=base, allow=allow, paths=sorted(ready if allow else missing))
    app = root / "app.js"
    source = app.read_text()
    marker = "const imageRoute = null;"
    if marker not in source:
        raise ValueError("Missing image route marker")
    app.write_text(source.replace(marker, "const imageRoute = " + json.dumps(config) + ";", 1))
    print(f"Verified image manifest matches for {len(ready)}/{len(files)} files")
