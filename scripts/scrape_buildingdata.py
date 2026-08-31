#!/usr/bin/env python3
"""Scrape 建筑节能设计基础数据共享平台 (buildingdata.xauat.edu.cn).

All observed endpoints are open (no auth). Output: one JSON per station under
data/external/raw/buildingdata-xauat/stations/<id>.json plus a master index.

Usage:
    python scripts/scrape_buildingdata.py            # full scrape
    python scripts/scrape_buildingdata.py --limit 10 # smoke test (10 stations)
    python scripts/scrape_buildingdata.py --province 河南  # single province
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from threading import Lock
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

BASE = "https://buildingdata.xauat.edu.cn/apis/building"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (ThermaNexus-research; academic-use)",
    "Accept": "application/json",
}
RAW_DIR = Path("data/external/raw/buildingdata-xauat")
STATIONS_DIR = RAW_DIR / "stations"
INDEX_FILE = RAW_DIR / "index.json"

# Station-level endpoints that return per-station climate / design data.
STATION_ENDPOINTS = [
    ("station_info", "/selectcity/getstationinfo?stationid={id}"),
    ("temperature",  "/basicclimate/getttemById?id={id}"),
    ("humidity",     "/basicclimate/getbbchumidity?id={id}"),
    ("solar",        "/basicclimate/getsolarradiation?id={id}"),
    ("wind",         "/basicclimate/getwdrwsp?id={id}"),
    ("typical_year", "/meteorological/getTypicalById?id={id}"),
    ("outdoor",      "/outdoorparm/getocpMulgrpcById?id={id}"),
]

# polite delay between requests from a single worker (seconds).
# Conservative defaults — the site has fail2ban; we stay well under it
# (~1 req/s aggregate with 2 workers). Pass --delay / --workers to tune.
REQUEST_DELAY = 1.5
MAX_RETRIES = 3
TIMEOUT = 20

_stats = {"ok": 0, "err": 0, "skip": 0}
_stat_lock = Lock()


def http_get(path: str) -> dict | list:
    """GET a JSON endpoint with retries. Raises on persistent failure."""
    url = BASE + path
    last_err: Exception | None = None
    for attempt in range(MAX_RETRIES):
        try:
            req = Request(url, headers=HEADERS)
            with urlopen(req, timeout=TIMEOUT) as resp:
                raw = resp.read().decode("utf-8")
            return json.loads(raw)
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as e:
            last_err = e
            time.sleep(0.5 * (attempt + 1))
    raise RuntimeError(f"GET {url} failed after {MAX_RETRIES}: {last_err}")


def get_json(path: str) -> dict | list | None:
    try:
        return http_get(path)
    except RuntimeError as e:
        print(f"  ! {e}", file=sys.stderr)
        return None


def _is_backend_failure(data: dict[str, Any] | list[Any]) -> bool:
    """True if the response envelope reports a server-side failure.

    The API returns HTTP 200 with JSON `{success: false, errMsg: ...}` on DB
    errors (e.g. MySQL wait_timeout). These should be retried, not cached.
    """
    if isinstance(data, dict) and data.get("success") is False:
        return True
    return False


def fetch_station(station_id: int, delay: float = REQUEST_DELAY) -> dict[str, Any] | None:
    """Fetch all endpoints for one station. Returns merged dict or None.

    Strategy:
    - Network-level failures (HTTP/timeout) → return None so the station is
      retried later (transient).
    - Backend ``success: false`` on an endpoint → that endpoint is recorded as
      missing (``"_missing": [key, ...]``) but the rest are kept. This is the
      observed behaviour for ~30 stations whose typical-year data is absent on
      the server; dropping the whole station would lose 6 other good endpoints.
    """
    out: dict[str, Any] = {"station_id": station_id}
    missing: list[str] = []
    for key, tmpl in STATION_ENDPOINTS:
        path = tmpl.format(id=station_id)
        data = get_json(path)
        if data is None:
            return None
        if _is_backend_failure(data):
            missing.append(key)
            time.sleep(delay + random.uniform(0, 0.4))
            continue
        out[key] = data
        time.sleep(delay + random.uniform(0, 0.4))
    if missing:
        out["_missing"] = missing
    return out


def load_index() -> dict[str, Any]:
    if INDEX_FILE.exists():
        return json.loads(INDEX_FILE.read_text(encoding="utf-8"))
    return {"provinces": {}, "stations": {}, "scraped_at": None}


def save_index(index: dict[str, Any]) -> None:
    INDEX_FILE.write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def save_station(data: dict[str, Any]) -> None:
    sid = data["station_id"]
    path = STATIONS_DIR / f"{sid}.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _get_dict(path: str) -> dict[str, Any] | None:
    """GET and cast to dict. Returns None on failure / non-dict."""
    data = get_json(path)
    return data if isinstance(data, dict) else None


def discover_stations(province_filter: str | None = None) -> list[tuple[int, str, str]]:
    """Walk province → city → station. Returns list of (id, city, province)."""
    provinces = _get_dict("/selectcity/getprovince")
    if not provinces or "provinceList" not in provinces:
        raise RuntimeError("failed to fetch province list")
    prov_list: list[str] = provinces["provinceList"]
    if province_filter:
        prov_list = [p for p in prov_list if province_filter in p]
        if not prov_list:
            raise RuntimeError(f"province filter '{province_filter}' matched nothing")

    stations: list[tuple[int, str, str]] = []
    for prov in prov_list:
        cities = _get_dict(f"/selectcity/getcitys?province={quote(prov)}")
        if not cities or "cityList" not in cities:
            continue
        for city in cities["cityList"]:
            st = _get_dict(f"/selectcity/getstations?city={quote(city)}")
            if not st or "stationList" not in st:
                continue
            for sid in st["stationList"]:
                stations.append((int(sid), city, prov))
    return stations


def main() -> int:
    parser = argparse.ArgumentParser(description="Scrape buildingdata.xauat.edu.cn")
    parser.add_argument("--limit", type=int, help="stop after N stations (smoke test)")
    parser.add_argument("--province", type=str, help="only scrape stations in this province")
    parser.add_argument("--delay", type=float, default=None,
                        help="seconds between requests per worker (default 1.0)")
    parser.add_argument("--workers", type=int, default=2, help="concurrent threads (default 2)")
    args = parser.parse_args()

    delay = args.delay if args.delay is not None else REQUEST_DELAY

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    STATIONS_DIR.mkdir(parents=True, exist_ok=True)

    # Reuse the cached index when present (also speeds up re-runs and avoids
    # re-triggering rate limits after an interruption). Only re-discovery when
    # the index is missing, or when --province requests a subset.
    index = load_index()
    cached = (
        INDEX_FILE.exists()
        and index.get("stations")
        and not args.province
    )
    if cached:
        stations = [
            (int(sid), meta["city"], meta["province"])
            for sid, meta in index["stations"].items()
        ]
        print(f"Using cached index: {len(stations)} stations.")
    else:
        print("Discovering station index ...")
        try:
            stations = discover_stations(args.province)
        except RuntimeError as e:
            print(f"FATAL: {e}", file=sys.stderr)
            return 1
        print(f"Found {len(stations)} stations across provinces.")
        # Persist the index (province → city → [station ids]) for composer mapping.
        for sid, city, prov in stations:
            index["stations"][str(sid)] = {"city": city, "province": prov}
            index["provinces"].setdefault(prov, {})[city] = (
                index["provinces"].get(prov, {}).get(city, []) + [sid]
            )
        save_index(index)

    if args.limit:
        stations = stations[: args.limit]
        print(f"--limit {args.limit}: scraping {len(stations)} stations.")

    # Skip already-scraped stations (resume-friendly).
    pending = [(sid, c, p) for sid, c, p in stations
               if not (STATIONS_DIR / f"{sid}.json").exists()]
    done = len(stations) - len(pending)
    print(f"{done} already cached, {len(pending)} pending. Workers={args.workers}")

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(fetch_station, sid, delay): (sid, city, prov)
            for sid, city, prov in pending
        }
        for i, fut in enumerate(as_completed(futures), 1):
            sid, city, prov = futures[fut]
            try:
                data = fut.result()
            except Exception as e:
                with _stat_lock:
                    _stats["err"] += 1
                print(f"  [{i}/{len(pending)}] {sid} {city} FAILED: {e}")
                continue
            if data is None:
                with _stat_lock:
                    _stats["err"] += 1
                print(f"  [{i}/{len(pending)}] {sid} {city} partial-fail, skipped")
                continue
            save_station(data)
            with _stat_lock:
                _stats["ok"] += 1
            if i % 50 == 0 or i == len(pending):
                elapsed = time.time() - t0
                rate = i / elapsed if elapsed else 0
                print(f"  [{i}/{len(pending)}] ok={_stats['ok']} err={_stats['err']} "
                      f"({rate:.1f} st/s, {elapsed:.0f}s)")

    elapsed = time.time() - t0
    print(f"\nDone in {elapsed:.0f}s. ok={_stats['ok']} err={_stats['err']}")
    print(f"Output: {STATIONS_DIR}/   index: {INDEX_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
