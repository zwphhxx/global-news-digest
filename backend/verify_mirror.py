"""Check the URLs readers actually open against the verified Pages manifest."""
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from time import sleep
from urllib.request import urlopen

MIRROR = "https://global-news-vercel.vercel.app/"


def read(path, expected):
    url = MIRROR + ("pending/" if path.startswith("media/") else "") + path
    with urlopen(url, timeout=12) as response:
        if response.geturl() != url:
            raise ValueError(f"Unexpected redirect for {url}")
        data = response.read()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Unexpected release bytes at {url}")
    return data


def verify(commit, digest):
    release = json.loads(read("reader-release.json", digest))
    if release["commit"] != commit:
        raise ValueError("Unexpected mirror commit")
    files = release["sha256"]
    # Check the root and trailing-slash article routes without cache-busting.
    with ThreadPoolExecutor(max_workers=4) as pool:
        checks = [pool.submit(read, path.removesuffix("index.html"), expected)
                  for path, expected in files.items()]
        for check in checks:
            check.result()
    return f"Verified {len(files)} Vercel reader URLs at {commit}"


if __name__ == "__main__":
    for attempt in range(1, 6):
        try:
            message = verify(os.environ["GITHUB_SHA"], os.environ["EXPECTED_SHA"])
        except (HTTPException, OSError, ValueError) as error:
            print(f"Mirror readback {attempt}: {error}", flush=True)
            if attempt == 5:
                print("::warning::Vercel mirror not verified. Check the origin and cache before retrying.")
                raise
            sleep(8)
        else:
            print(message)
            if "GITHUB_STEP_SUMMARY" in os.environ:
                with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
                    print(message, file=summary)
            break
