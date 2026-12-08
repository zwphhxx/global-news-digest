"""Prepare a code-only release that reads the live archive from its public origin."""
from os import environ
from urllib.parse import urlsplit
from html import escape
from shutil import copytree
from build import ROOT

if __name__ == "__main__":
    output = ROOT / "reader-dist"
    copytree(ROOT / "frontend", output, dirs_exist_ok=True)
    page = output / "index.html"
    wire = environ.get("WIRE_ENDPOINT", "")
    if wire and (urlsplit(wire).scheme != "https" or not urlsplit(wire).hostname):
        raise ValueError("WIRE_ENDPOINT must be an HTTPS URL")
    page.write_text(page.read_text().replace('<html lang="zh-CN">',
        f'<html lang="zh-CN" data-wire-url="{escape(wire, quote=True)}" data-archive-origin="https://global-news-vercel.vercel.app">'))
