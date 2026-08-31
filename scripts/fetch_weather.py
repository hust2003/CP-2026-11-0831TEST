#!/usr/bin/env python3
"""Fetch ERA5 reanalysis weather for composed cities into local parquet.

Offline injection point for runtime weather (D55 single-injection
architecture): this script pulls one full **heating year** of hourly ERA5
reanalysis data from the Open-Meteo Archive API
(``archive-api.open-meteo.com``, free, no API key) for every composed city,
and writes ``data/external/weather/{station_id}_{start_year}.parquet``.

The heating year spans ``season_start`` (default 11-01) of year N through
the same month-day of year N+1 — the heating-season segment and the
cooling (non-heating) segment share one physically consistent series,
eliminating the "calendar year + month-day re-stamp" hack for cross-year
seasons (F2 root cause, 2026-08-08).

``thermanexus.data.weather`` stays zero-network: ``load_weather()`` reads
these parquet files at runtime and only falls back to the synthetic
sinusoid when no file is within ``MAX_STATION_DISTANCE_KM`` (see
``thermanexus/data/weather.py``).

Station coordinates come from the xauat stations table
(``data/processed/buildingdata-xauat.db``), the same source the runtime
``station_registry`` uses — so the loader's coordinate match is exact.

Units: the archive API returns ``wind_speed_10m`` in **km/h** (see the
``hourly_units`` block of the response); the parquet stores m/s, matching
the ``WeatherData`` contract. All other variables already match
(°C, W/m², %, m).

Usage:
    python scripts/fetch_weather.py              # download all cities
    python scripts/fetch_weather.py --dry-run    # print plan, no network
    python scripts/fetch_weather.py --city 成都  # single city
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any

import httpx
import pandas as pd

ARCHIVE_API = "https://archive-api.open-meteo.com/v1/archive"
# 供暖年基准（供热季起始年）——产出供暖年连续序列（season_start → 次年
# 同日）：供热季段与制冷段物理小时自洽，消除"日历年 + 月-日重标"hack
# （F2 错位根因，2026-08-08）。如 2024-11-01→2025-10-31（8760h）。
YEAR = 2024
HEATING_START = "11-01"  # season_start（供暖季起始月-日）
HEATING_END = "10-31"    # season_end（次年同日——供暖年序列终点）
START_DATE = f"{YEAR}-{HEATING_START}"
END_DATE = f"{YEAR + 1}-{HEATING_END}"
MIN_ROWS = 8700  # 供暖年 8760h；anything below is truncated

# Open-Meteo archive returns wind_speed_10m in km/h; ThermaNexus stores m/s.
WIND_KMH_TO_MS = 1.0 / 3.6

HOURLY_VARIABLES = [
    "temperature_2m",
    "shortwave_radiation",
    "direct_normal_irradiance",
    "diffuse_radiation",
    "relative_humidity_2m",
    "wind_speed_10m",
    "soil_temperature_0_to_7cm",
]

# Default data root: the main repo (worktrees do not carry data/ — see
# the worktree instructions). Override via --data-root or
# THERMANEXUS_DATA_ROOT.
MAIN_DATA_DIR = Path(
    os.environ.get("THERMANEXUS_DATA_ROOT", "/home/ZWZ/ZWZ/CP-202611/data")
)
XAUAT_DB = MAIN_DATA_DIR / "processed" / "buildingdata-xauat.db"
OUTPUT_DIR = MAIN_DATA_DIR / "external" / "weather"


def _iter_city_metas(data_root: Path) -> list[tuple[str, int]]:
    """(city, station_id) pairs from all composed city meta files.

    Only meta files with a top-level ``station_id`` (positive int) are
    considered — legacy/virtual metas (e.g. ``virtual-small-001``, which
    carries station_id=0) are skipped.
    """
    pairs: list[tuple[str, int]] = []
    for path in sorted((data_root / "composed" / "city").glob("*/*_meta.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        station_id = raw.get("station_id")
        if isinstance(station_id, int) and station_id > 0:
            pairs.append((str(raw.get("city", path.parent.name)), station_id))
    return pairs


def _station_coords(station_id: int) -> tuple[float, float]:
    """(lat, lon) for a WMO station id from the xauat stations table."""
    if not XAUAT_DB.exists():
        raise FileNotFoundError(f"xauat DB not found at {XAUAT_DB}")
    conn = sqlite3.connect(XAUAT_DB)
    try:
        row = conn.execute(
            "SELECT latitude, longitude FROM stations WHERE station_id = ?",
            (station_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise ValueError(f"station_id={station_id} not found in xauat stations table")
    return float(row[0]), float(row[1])


def _fetch_payload(client: httpx.Client, lat: float, lon: float) -> dict[str, Any]:
    """One ERA5 archive request for the full year (fits in a single call)."""
    resp = client.get(
        ARCHIVE_API,
        params={
            "latitude": lat,
            "longitude": lon,
            "start_date": START_DATE,
            "end_date": END_DATE,
            "hourly": ",".join(HOURLY_VARIABLES),
            "timezone": "Asia/Shanghai",
        },
        timeout=60.0,
    )
    resp.raise_for_status()
    payload: dict[str, Any] = resp.json()
    if payload.get("error"):
        raise RuntimeError(f"Open-Meteo error: {payload.get('reason')}")
    return payload


def _payload_to_dataframe(
    payload: dict[str, Any], station_id: int, lat: float, lon: float
) -> pd.DataFrame:
    """Flatten the API payload into an ERA5-shaped hourly frame (naive CST)."""
    hourly = payload["hourly"]
    df = pd.DataFrame({name: hourly[name] for name in HOURLY_VARIABLES})
    df.insert(0, "time", pd.to_datetime(hourly["time"]))
    df["wind_speed_10m"] = df["wind_speed_10m"] * WIND_KMH_TO_MS
    df["station_id"] = station_id
    df["lat"] = lat
    df["lon"] = lon
    return df


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            f"Fetch {HEATING_START}/{YEAR}→{HEATING_END}/{YEAR+1} ERA5 heating-year "
            "weather for composed cities to parquet"
        )
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the download plan and field structure, do not download",
    )
    parser.add_argument(
        "--data-root",
        type=Path,
        default=MAIN_DATA_DIR,
        help="main repo data root (default: %(default)s)",
    )
    parser.add_argument(
        "--city", type=str, default=None, help="only this city (Chinese name)"
    )
    args = parser.parse_args(argv)

    try:
        stations = [
            (city, sid, *_station_coords(sid)) for city, sid in _iter_city_metas(args.data_root)
        ]
    except (FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.city is not None:
        stations = [s for s in stations if s[0] == args.city]
    if not stations:
        print(f"no composed city with station_id under {args.data_root / 'composed' / 'city'}")
        return 1

    # de-duplicate by station_id (keeps first occurrence, e.g. legacy metas)
    seen: set[int] = set()
    deduped: list[tuple[str, int, float, float]] = []
    for s in stations:
        if s[1] not in seen:
            seen.add(s[1])
            deduped.append(s)
    stations = deduped

    if args.dry_run:
        print(f"endpoint: {ARCHIVE_API}")
        print(
            f"period:   {START_DATE} .. {END_DATE} "
            "(heating year, timezone=Asia/Shanghai, naive)"
        )
        print(f"hourly:   {', '.join(HOURLY_VARIABLES)}")
        print("units:    °C | W/m² | W/m² (DNI/DHI) | % | m/s (converted from km/h) | °C")
        print(f"output:   {OUTPUT_DIR / '{station_id}_{YEAR}_hy.parquet'}")
        print(f"stations: {len(stations)}")
        for city, sid, lat, lon in stations:
            print(f"  {city:4s}  station={sid:5d}  lat={lat:.4f} lon={lon:.4f}")
        return 0

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with httpx.Client() as client:
        for city, sid, lat, lon in stations:
            payload = _fetch_payload(client, lat, lon)
            df = _payload_to_dataframe(payload, sid, lat, lon)
            if len(df) < MIN_ROWS:
                print(
                    f"warning: {city} ({sid}) returned only {len(df)} rows "
                    f"(expected >= {MIN_ROWS})",
                    file=sys.stderr,
                )
            out_path = OUTPUT_DIR / f"{sid}_{YEAR}_hy.parquet"
            df.to_parquet(out_path, index=False)
            print(
                f"wrote {out_path.name}  rows={len(df)}  "
                f"T_mean={df['temperature_2m'].mean():.1f} °C"
            )
    print(f"done — {len(stations)} files in {OUTPUT_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
