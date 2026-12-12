"""Publish data only. The receiver never downloads or executes server code."""
import hashlib
import re
import sys
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED


def build(source, destination):
    # Match a standalone build, including article-relative media references.
    old = (source / 'app.js').read_bytes()
    app = re.sub(rb'^const imageRoute = .*?;$', b'const imageRoute = null;', old, flags=re.M)
    assert b'const imageRoute = null;' in app
    prev, current = (hashlib.sha256(b).hexdigest()[:12].encode() for b in (old, app))
    with ZipFile(destination, 'w', compression=ZIP_DEFLATED, compresslevel=6) as package:
        for path in sorted(source.rglob('*')):
            key = path.relative_to(source).as_posix()
            if not path.is_file() or key.startswith('media/') or key in ('capacity.json', 'reader-release.json'):
                continue
            body = app if key=='app.js' else path.read_bytes()
            if key.endswith('.html'):
                body = body.replace(b'app.js?v='+prev, b'app.js?v='+current)
            package.writestr(key,body)
    print("Mirror text bytes", destination.stat().st_size)


if __name__ == '__main__':
    build(Path(sys.argv[1]), Path(sys.argv[2]))
