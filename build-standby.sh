#!/usr/bin/env bash
set -euo pipefail
# Only build a pinned public source revision. Never run a moving branch as a build script.
revision=$(cat standby-revision.txt)
[[ "$revision" =~ ^[a-f0-9]{40}$ ]]
work=$(mktemp -d)
curl -fsSL --retry 2 --max-time 120 "https://codeload.github.com/zwphhxx/global-news-digest/tar.gz/$revision" -o "$work/source.tar.gz"
tar -xzf "$work/source.tar.gz" -C "$work" --strip-components=1
(
  cd "$work"
  unset GND_IMAGE_ORIGIN
  python3 --version
  python3 backend/prepare_reader.py >build.log
  node tests/reader-scale.cjs reader-dist
)
mkdir -p public
mv "$work/reader-dist" public/standby
printf '%s\n' "$revision" >public/standby/revision.txt
printf 'Not found' >public/404.html
python3 - <<'PY'
from pathlib import Path
import json,datetime
root = Path("public/standby")
rows = json.loads((root / "news-data.json").read_bytes())["editions"]
date = max(datetime.datetime.fromisoformat((row.get("publishedAt") or row["windowEnd"]).replace("Z","+00:00")) for row in rows)
stamp = date.astimezone(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
notice = f'<aside style="text-align:center;padding:.6rem;font-size:.88rem">备用版 · 新闻截至北京时间 {stamp}　<a href="/">返回实时版</a></aside>'
for p in [root / "index.html", *root.glob("articles/*/index.html")]:
    p.write_text(p.read_text().replace("<body>", "<body>" + notice, 1))
PY
