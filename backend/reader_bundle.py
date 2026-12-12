"""Publish deterministic, independently verifiable chunks for the private reader."""
import hashlib
import io
import json
import lzma
import re
import sys
from pathlib import Path
from zipfile import ZipFile, ZipInfo


def build(source, destination):
    # All image references in the private reader resolve on the same host.
    old = (source / 'app.js').read_bytes()
    app = re.sub(rb'^const imageRoute = .*?;$', b'const imageRoute = null;', old, flags=re.M)
    assert b'const imageRoute = null;' in app
    prev, current = (hashlib.sha256(b).hexdigest()[:12].encode() for b in (old, app))
    buf = io.BytesIO()
    with ZipFile(buf, 'w') as package:
        for path in sorted(source.rglob('*')):
            key = path.relative_to(source).as_posix()
            if not path.is_file() or key.startswith('media/') or key in ('capacity.json', 'reader-release.json'):
                continue
            body = app if key == 'app.js' else path.read_bytes()
            if key.endswith('.html'):
                body = body.replace(b'app.js?v='+prev, b'app.js?v='+current)
            package.writestr(ZipInfo(key), body)
    compressed = lzma.compress(buf.getvalue(), preset=4)
    chunk_dir = destination.parent/'reader-chunks'
    chunk_dir.mkdir(exist_ok=True)
    parts = []
    size = 256*1024
    for offset in range(0,len(compressed),size):
        block = compressed[offset:offset+size]
        sha = hashlib.sha256(block).hexdigest()
        (chunk_dir/(sha+'.bin')).write_bytes(block)
        parts.append(sha)
    destination.write_text(json.dumps({'parts':parts,'sha256':hashlib.sha256(compressed).hexdigest()}))
    print("Mirror text bytes", len(compressed), "parts",len(parts))


if __name__ == '__main__':
    build(Path(sys.argv[1]), Path(sys.argv[2]))
