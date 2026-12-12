"""Build and re-open a static reader snapshot without external runtime dependencies."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
from reader_store import safe_path
from tempfile import TemporaryDirectory


def pack(root, output, commit):
    if output.resolve().is_relative_to(root.resolve()) or output.exists():
        raise ValueError("Expected fresh output outside the site")
    files = {}
    with ZipFile(output, "x", compression=ZIP_DEFLATED, compresslevel=5) as archive:
        for path in sorted(root.rglob("*")):
            if path.is_symlink():
                raise ValueError("Symlink in site")
            if not path.is_file():
                continue
            name = safe_path(path.relative_to(root).as_posix())
            if any(piece.startswith(".") for piece in Path(name).parts) or path.suffix not in (
                    ".js", ".html", ".json", ".css", ".png", ".svg", ".jpg", ".jpeg", ".webp", ".ico"):
                raise ValueError(f"Not a static reader asset: {name}")
            data = path.read_bytes()
            if name == "app.js" and b"const imageRoute = null;" not in data:
                raise ValueError("Backup must use local images")
            files[name] = sha256(data).hexdigest()
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED, compresslevel=5)
        archive.writestr(ZipInfo("snapshot.json"), json.dumps({"commit": commit, "files": files}, sort_keys=True),
                         compress_type=ZIP_DEFLATED, compresslevel=5)
    return sha256(output.read_bytes()).hexdigest()


def recover(archive, expected, output):
    if output.exists() or sha256(archive.read_bytes()).hexdigest() != expected:
        raise ValueError("Output exists or checksum mismatch")
    with TemporaryDirectory(dir=output.parent) as tmp, ZipFile(archive) as z:
        root = Path(tmp) / "reader"
        manifest = json.loads(z.read("snapshot.json"))
        files = manifest["files"]
        if not {"index.html", "app.js", "media-index.json", "news-data.json"} <= files.keys():
            raise ValueError("Incomplete snapshot")
        if set(z.namelist()) != set(files) | {"snapshot.json"} or len(z.namelist()) != len(files) + 1:
            raise ValueError("Snapshot inventory mismatch")
        for name, digest in files.items():
            path = root / safe_path(name)
            data = z.read(name)
            if sha256(data).hexdigest() != digest:
                raise ValueError(f"Damaged file {name}")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        for name, digest in json.loads((root / "media-index.json").read_bytes()).items():
            if files.get(name) != digest:
                raise ValueError("Missing media in restore")
        root.rename(output)
    return manifest["commit"]


if __name__ == "__main__":
    cmd, source, target, value = sys.argv[1:]
    if cmd == "pack":
        print(pack(Path(source), Path(target), value))
    elif cmd == "recover":
        print(recover(Path(source), value, Path(target)))
    else:
        raise ValueError("Use pack or recover")
