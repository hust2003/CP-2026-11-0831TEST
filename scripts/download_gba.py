#!/usr/bin/env python3
"""Download GBA Polygon + LoD1 tiles for needed cities."""

import os
import sys
import time
import urllib.request

# ── config ──────────────────────────────────────────────────────────
PROXY_HOST = "http://localhost:17890"
OUT_DIR = "data/external/gba"
HF_BASE = "https://huggingface.co/datasets/zhu-xlab/GBA.LoD1/resolve/main"

TILES = [
    # (tile_name, region)
    ("e095_n40_e100_n35", "asiawest"),   # 酒泉
    ("e100_n35_e105_n30", "asiawest"),   # 成都
    ("e105_n35_e110_n30", "asiawest"),   # 西安
    ("e105_n40_e110_n35", "asiawest"),   # 乌海
    ("e110_n35_e115_n30", "asiaeast"),   # 武汉
    ("e115_n40_e120_n35", "asiaeast"),   # 济南
    ("e120_n45_e125_n40", "asiaeast"),   # 沈阳
]

FILES = [
    ("Polygon/{region}/{tile}.geojson", "polygon"),
    ("LoD1/{region}/{tile}.json",       "lod1"),
]


def download(url: str, dest: str) -> None:
    """Download a file with progress bar and resume support."""
    proxy = urllib.request.ProxyHandler(
        {"http": PROXY_HOST, "https": PROXY_HOST}
    )
    opener = urllib.request.build_opener(proxy)

    existing_size = 0
    if os.path.exists(dest):
        existing_size = os.path.getsize(dest)

    # Check total size on server
    req = urllib.request.Request(url, method="HEAD")
    r = opener.open(req, timeout=30)
    total = int(r.headers.get("Content-Length", 0))
    r.close()

    if existing_size >= total > 0:
        print(f"  Already complete: {dest} ({total / 1e6:.0f} MB), skipping")
        return

    # Resume from existing_size
    req2 = urllib.request.Request(url)
    if existing_size > 0:
        req2.add_header("Range", f"bytes={existing_size}-")
        mode = "ab"
        print(f"  Resuming from {existing_size / 1e6:.1f} / {total / 1e6:.1f} MB")
    else:
        mode = "wb"

    r2 = opener.open(req2, timeout=30)
    downloaded = existing_size
    t0 = time.monotonic()

    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, mode) as f:
        while True:
            chunk = r2.read(2 * 1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
            downloaded += len(chunk)
            elapsed = time.monotonic() - t0
            pct = downloaded / total * 100 if total else 0
            speed = (downloaded - existing_size) / elapsed / 1e6 if elapsed > 0 else 0
            print(
                f"\r  {downloaded / 1e6:.0f}/{total / 1e6:.0f} MB ({pct:.0f}%) "
                + f"{speed:.1f} MB/s  ",
                end="",
            )

    elapsed = time.monotonic() - t0
    print(f"\r  Done: {dest} ({total / 1e6:.0f} MB, {elapsed:.0f}s)")


def main() -> None:
    total_files = len(TILES) * len(FILES)
    print(f"Downloading {total_files} files for {len(TILES)} tiles to {OUT_DIR}/\n")

    for i, (tile, region) in enumerate(TILES):
        print(f"[{i + 1}/{len(TILES)}] {tile} ({region})")
        for path_template, label in FILES:
            path = path_template.format(region=region, tile=tile)
            url = f"{HF_BASE}/{path}"
            dest = os.path.join(OUT_DIR, path)
            print(f"  {label}: {url}")
            try:
                download(url, dest)
            except Exception as e:
                print(f"  ERROR: {e}", file=sys.stderr)

    print(f"\nAll done. Files in {OUT_DIR}/")


if __name__ == "__main__":
    main()
