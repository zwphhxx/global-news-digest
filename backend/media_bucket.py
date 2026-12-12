"""Optional R2/S3 mirror for the public media site. No credentials in the reader."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
from urllib.request import urlopen

from reader_store import Bucket, digest, verified_put

PATH = re.compile(r"media/(?:[0-9a-f]{64}\.(?:jpe?g|webp|png)|thumbs/[0-9a-f]{64}-(?:320|480)\.webp)")


def sync(root, store, publish_index, previous=None, *, public_read=None):
    files = json.loads((root / "media-index.json").read_bytes())
    if not files or not isinstance(files, dict):
        raise ValueError("No image manifest")
    tasks = []
    for name, expected in files.items():
        path = root / name
        if (not PATH.fullmatch(name) or not path.resolve().is_relative_to(root.resolve())
                or path.is_symlink() or digest(path.read_bytes()) != expected):
            raise ValueError("Invalid media object")
        if not previous or previous.get(name) != expected:
            tasks.append(name)
    def send(name):
        added = verified_put(store, name, (root / name).read_bytes())
        if public_read and digest(public_read(name)) != files[name]:
            raise ValueError(f"Incorrect public object: {name}")
        return added
    with ThreadPoolExecutor(max_workers=6) as pool:
        added = sum(pool.map(send, tasks))
    body = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    # The manifest is the only mutable key; unverified objects never enter it.
    if files != previous:
        publish_index(body)
    if store.get("media-index.json") != body:
        raise ValueError("Manifest readback failed")
    return {"total": len(files), "created": added, "verified": len(tasks)}


def main():
    import argparse
    from botocore.exceptions import ClientError
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--public", required=True)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+", args.public):
        raise ValueError("Expected HTTPS public origin")
    if not re.fullmatch(r"https://[a-f0-9]{32}(?:\.(?:eu|fedramp))?\.r2\.cloudflarestorage\.com/?", args.endpoint):
        raise ValueError("Expected Cloudflare R2 S3 endpoint")
    store = Bucket(args.bucket, args.endpoint)
    key = "media-index.json"
    try:
        previous = json.loads(store.get(key))
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in ("NoSuchKey", "404"):
            raise
        previous = None
    def commit(data):
        store.client.put_object(Bucket=args.bucket, Key=key, Body=data,
                                ContentType="application/json", CacheControl="no-cache")
    def public_read(name):
        with urlopen(args.public + "/" + name, timeout=20) as response:
            return response.read(25_000_001)
    print(sync(args.root, store, commit, None if args.full else previous, public_read=public_read))
    with urlopen(args.public + "/" + key, timeout=20) as response:
        if response.read() != store.get(key):
            raise ValueError("Public index mismatch. Do not switch origins.")


if __name__ == "__main__":
    main()
