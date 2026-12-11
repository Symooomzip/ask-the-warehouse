"""Download an official project dependency to a specified path with resume support."""

import argparse
import hashlib
import os
from pathlib import Path
import time
import urllib.request


def download(url: str, output: Path, expected_size: int | None) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_name(output.name + ".part")
    offset = partial.stat().st_size if partial.exists() else 0
    if expected_size is None:
        raise ValueError("Expected size is required for checked, resumable downloads")
    chunk_size = 8 * 1024 * 1024
    while offset < expected_size:
        end = min(offset + chunk_size, expected_size) - 1
        request = urllib.request.Request(url, headers={
            "User-Agent": "ask-the-warehouse/0.1",
            "Range": f"bytes={offset}-{end}",
        })
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    if response.status != 206:
                        raise ValueError(f"Server ignored byte range: HTTP {response.status}")
                    block = response.read()
                if len(block) != end - offset + 1:
                    raise ValueError(f"Short byte range: {len(block)} bytes")
                with partial.open("ab") as target:
                    target.write(block)
                offset = end + 1
                print(f"{offset}/{expected_size} bytes", flush=True)
                break
            except (OSError, ValueError):
                if attempt == 2:
                    raise
                time.sleep(attempt + 1)
    size = partial.stat().st_size
    if expected_size is not None and size != expected_size:
        raise ValueError(f"Expected {expected_size} bytes, received {size}; partial file kept for resume")
    digest = hashlib.sha256()
    with partial.open("rb") as source:
        while block := source.read(1024 * 1024):
            digest.update(block)
    os.replace(partial, output)
    print(f"Ready: {output}\nSHA-256: {digest.hexdigest()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("output", type=Path)
    parser.add_argument("--size", type=int, help="Expected size in bytes")
    args = parser.parse_args()
    download(args.url, args.output, args.size)
