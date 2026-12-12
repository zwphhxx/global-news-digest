"""Offline or S3-compatible immutable reader snapshots and verified, reversible exports."""
import argparse
import hashlib
import json
import mimetypes
from pathlib import Path
import re
from tempfile import TemporaryDirectory

HEX = re.compile("[0-9a-f]{64}")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def safe_path(key):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", key) or any(
        part in (".", "..") for part in key.split("/")
    ):
        raise ValueError(f"Invalid reader key: {key}")
    return key


class Directory:
    def __init__(self, root):
        self.root = Path(root).resolve()

    def path(self, key):
        path = (self.root / safe_path(key)).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Object path outside store")
        return path

    def get(self, key):
        return self.path(key).read_bytes()

    def put(self, key, data):
        path = self.path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("xb") as stream:
                stream.write(data)
            return True
        except FileExistsError:
            return False


class Bucket:
    def __init__(self, name, endpoint=None):
        import boto3
        if endpoint and not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]+)?/?", endpoint):
            raise ValueError("Expected HTTPS storage endpoint")
        self.client = boto3.client("s3", endpoint_url=endpoint)
        self.name = name

    def get(self, key):
        return self.client.get_object(Bucket=self.name, Key=safe_path(key))["Body"].read()

    def put(self, key, data):
        from botocore.exceptions import ClientError
        try:
            self.client.put_object(Bucket=self.name, Key=safe_path(key), Body=data, IfNoneMatch="*",
                                   ContentType=mimetypes.guess_type(key)[0] or "application/octet-stream",
                                   Metadata={"sha256": digest(data)}, CacheControl="public,max-age=31536000,immutable")
            return True
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
                raise
            return False


def verified_put(store, key, data):
    created = store.put(key, data)
    if digest(store.get(key)) != digest(data):
        raise ValueError(f"Stored bytes differ: {key}")
    return int(created)


def read_manifest(store, version):
    if not HEX.fullmatch(version):
        raise ValueError("Invalid release ID")
    data = store.get("releases/" + version + ".json")
    if digest(data) != version:
        raise ValueError("Invalid release checksum")
    doc = json.loads(data)
    if doc["schema"] != "GND_SNAPSHOT_V1" or "index.html" not in doc["files"]:
        raise ValueError("Incomplete release")
    return doc["files"]


def publish(root, store, previous=None):
    """Write dependencies first, then a self-identifying manifest. No mutable latest pointer."""
    root = root.resolve()
    if isinstance(store, Directory) and store.root.is_relative_to(root):
        raise ValueError("Do not publish the store into itself")
    if not (root / "index.html").is_file():
        raise ValueError("Missing reader")
    prior = read_manifest(store, previous) if previous else {}
    files, added = {}, 0
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("Symlinks are not reader assets")
        if not path.is_file():
            continue
        name = safe_path(path.relative_to(root).as_posix())
        if any(part.startswith(".") for part in name.split("/")) or path.suffix.lower() not in (
            ".html", ".css", ".js", ".json", ".jpg", ".jpeg", ".png", ".webp", ".ico", ".svg"
        ):
            raise ValueError(f"Unexpected reader file {name}")
        data = path.read_bytes()
        sha = digest(data)
        # Keep extension for correct CDN content types, including old thumbnails.
        key = ("images/" if name.startswith("media/") else "objects/") + sha + path.suffix
        files[name] = key
        if prior.get(name) != key:
            added += verified_put(store, key, data)
    body = json.dumps({"schema":"GND_SNAPSHOT_V1","files":files}, sort_keys=True, separators=(",", ":")).encode()
    version = digest(body)
    verified_put(store, f"releases/{version}.json", body)
    return version, added


def restore(store, version, output, cdn=None):
    """Materialize into a fresh directory. The previous site is never edited in place."""
    if output.exists():
        raise FileExistsError(output)
    if cdn and not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?(?:/[a-zA-Z0-9_-]+)*", cdn):
        raise ValueError("Invalid public origin or prefix")
    files = read_manifest(store, version)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as scratch:
        root = Path(scratch) / "site"
        for name, key in files.items():
            path = root / safe_path(name)
            data = store.get(safe_path(key))
            if Path(key).stem != digest(data):
                raise ValueError(f"Damaged reader object {key}")
            if cdn and name.startswith("media/"):
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            if cdn and path.suffix in (".json", ".html") and name not in ("reader-release.json", "capacity.json"):
                def remote(match):
                    obj = files.get(match[2])
                    if not obj:
                        raise ValueError(f"Missing media {match[2]}")
                    return '"' + cdn + "/" + obj + '"'
                data = re.sub(r'"(\.?/)(media/[a-zA-Z0-9_./-]+)"', remote, data.decode()).encode()
                if path.suffix == ".html":
                    data = data.replace(b'<html ', ('<html data-image-base="' + cdn + '/images/" ').encode(), 1)
            if cdn and name in ("reader-release.json", "capacity.json"):
                continue
            path.write_bytes(data)
        if cdn:
            from reader_media import capacity
            capacity(root)
        root.rename(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--store", type=Path)
    where.add_argument("--bucket")
    parser.add_argument("--endpoint")
    parser.add_argument("--previous")
    parser.add_argument("--cdn")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--publish", type=Path)
    action.add_argument("--restore")
    parser.add_argument("--out", type=Path)
    opts = parser.parse_args()
    store = Directory(opts.store) if opts.store else Bucket(opts.bucket, opts.endpoint)
    if opts.publish:
        version, added = publish(opts.publish, store, opts.previous)
        print(json.dumps(dict(version=version, added=added)))
    elif opts.out:
        restore(store, opts.restore, opts.out, opts.cdn)
    else:
        parser.error("--restore requires --out")


if __name__ == "__main__":
    main()
