"""Resolve pre-intake originals from the verified media snapshot, never into the source tree."""
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from media_intake import NAME, checked, read_copy


@lru_cache(maxsize=8)
def inventory(content):
    path = content / "media-history.json"
    if not path.exists():
        return "", frozenset()
    doc = json.loads(path.read_bytes())
    revision, names = doc["revision"], doc["images"]
    if (not re.fullmatch("[a-f0-9]{40}", revision) or not isinstance(names, list)
            or not all(NAME.fullmatch(name) for name in names) or len(set(names)) != len(names)):
        raise ValueError("Invalid historical image inventory")
    return revision, frozenset(names)


def known(content, name):
    return name in inventory(content)[1]


def verified_file(folder, name):
    path = folder / name
    if path.is_file() and not path.is_symlink():
        data = path.read_bytes()
        if sha256(data).hexdigest() == name.split(".")[0]:
            return data
    return None


def unpack(stream, names, folder):
    # Never extract paths, links or code from the downloaded repository.
    with tarfile.open(fileobj=stream, mode="r|gz") as archive:
        for member in archive:
            parts = member.name.split("/")
            if (len(parts) == 3 and parts[1] == "media" and parts[2] in names
                    and member.isfile() and 0 < member.size <= 25_000_000):
                name = parts[2]
                data = checked(name, archive.extractfile(member).read())
                (folder / name).write_bytes(data)


@lru_cache(maxsize=2)
def snapshot(revision, names):
    temporary = TemporaryDirectory(prefix="reader-media-")
    url = "https://codeload.github.com/zwphhxx/global-news-media/tar.gz/" + revision
    try:
        with urlopen(url, timeout=45) as response:
            unpack(response, names, Path(temporary.name))
    except (OSError, tarfile.TarError) as exc:
        print(f"Media snapshot unavailable, verifying individual copies: {exc}")
    return temporary


def materialize(content, output):
    revision, names = inventory(content)
    output.mkdir(parents=True, exist_ok=True)
    if not names:
        return
    local = Path(os.environ.get("GND_MEDIA_DIR", Path(__file__).resolve().parents[2] / "global-news-media/media"))
    for name in sorted(names):
        target = output / name
        if target.is_symlink():
            raise ValueError("Unsafe image destination")
        if verified_file(output, name):
            continue
        data = verified_file(local, name)
        if data is None:
            data = verified_file(Path(snapshot(revision, names).name), name)
        if data is None:
            data = checked(name, read_copy(name))
        target.write_bytes(data)


if __name__ == "__main__":
    # Warm a job-local cache shared by tests, candidate builds and the final export.
    materialize(Path(__file__).resolve().parents[1] / "content", Path(os.environ["GND_MEDIA_DIR"]))
