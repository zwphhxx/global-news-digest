"""Prepare a code-only release that reads the live archive from its public origin."""
from hashlib import sha256
from pathlib import Path
from shutil import copytree
from build import ROOT

if __name__ == "__main__":
    output = ROOT / "reader-dist"
    copytree(ROOT / "frontend", output, dirs_exist_ok=True)
    page = output / "index.html"
    html = page.read_text(encoding="utf-8").replace(
        '<html lang="zh-CN">',
        '<html lang="zh-CN" data-archive-origin="https://global-news-vercel.vercel.app">',
    )
    for filename in ("styles.css", "app.js", "assets.js", "favicon.ico"):
        version = sha256((output / filename).read_bytes()).hexdigest()[:12]
        html = html.replace(f'"./{filename}"', f'"./{filename}?v={version}"')
    page.write_text(html, encoding="utf-8")
