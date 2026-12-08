"""Prepare a code-only release that reads the live archive from its public origin."""
from pathlib import Path
from shutil import copytree
from build import ROOT

if __name__ == "__main__":
    output = ROOT / "reader-dist"
    copytree(ROOT / "frontend", output, dirs_exist_ok=True)
    page = output / "index.html"
    page.write_text(page.read_text().replace('<html lang="zh-CN">',
        '<html lang="zh-CN" data-archive-origin="https://global-news-vercel.vercel.app">'))
