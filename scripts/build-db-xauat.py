#!/usr/bin/env python3
"""Convert scraped buildingdata-xauat JSON stations into a SQLite DB (blob layout).

Reads every ``data/external/raw/buildingdata-xauat/stations/*.json`` plus the index, and
writes ``data/processed/buildingdata-xauat.db``.

Layout (Plan B — whole-station reads):
    stations
        station_id | city | province | longitude | latitude | altitude_m
        | climate_zone | monthly_json | wind_json | typical_year_json
        | outdoor_json
    missing_endpoints
        station_id | endpoint

Each station is one row; the four *_json columns hold the original endpoint
payloads verbatim. The composer reads a single row and ``json.loads()`` the
blobs — identical to reading the original per-station JSON file.

Usage:
    python scripts/build-db-xauat.py              # build / rebuild the DB
    python scripts/build-db-xauat.py --inspect     # print schema + row counts
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

RAW_DIR = Path("data/external/raw/buildingdata-xauat")
STATIONS_DIR = RAW_DIR / "stations"
INDEX_FILE = RAW_DIR / "index.json"
DB_PATH = Path("data/processed/buildingdata-xauat.db")

SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS stations (
        station_id        INTEGER PRIMARY KEY,
        city              TEXT NOT NULL,
        province          TEXT NOT NULL,
        longitude         REAL NOT NULL,
        latitude          REAL NOT NULL,
        altitude_m        REAL,
        climate_zone      TEXT,
        monthly_json      TEXT NOT NULL,
        wind_json         TEXT NOT NULL,
        typical_year_json TEXT,
        outdoor_json      TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS missing_endpoints (
        station_id INTEGER NOT NULL,
        endpoint   TEXT NOT NULL,
        FOREIGN KEY (station_id) REFERENCES stations(station_id),
        PRIMARY KEY (station_id, endpoint)
    )
    """,
]


def _load_index() -> dict:
    if not INDEX_FILE.exists():
        raise FileNotFoundError(f"index.json not found at {INDEX_FILE}")
    return json.loads(INDEX_FILE.read_text(encoding="utf-8"))


def _open_db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    for stmt in SCHEMA:
        conn.execute(stmt)
    return conn


def build() -> int:
    index = _load_index()
    files = list(STATIONS_DIR.glob("*.json"))
    if not files:
        print(f"no station JSON files in {STATIONS_DIR}", file=sys.stderr)
        return 1

    conn = _open_db()
    n_stations = 0
    n_missing = 0
    missing_typical = 0

    for path in files:
        d = json.loads(path.read_text(encoding="utf-8"))
        sid = d["station_id"]

        si = d.get("station_info", {}).get("stationinfo", {})
        city = si.get("cityName") or index["stations"].get(str(sid), {}).get("city", "")
        prov = si.get("province") or index["stations"].get(str(sid), {}).get("province", "")

        # Pack each endpoint's original payload into a JSON blob.
        monthly_json = json.dumps(d.get("temperature", {}), ensure_ascii=False) + \
            "|" + json.dumps(d.get("humidity", {}), ensure_ascii=False) + \
            "|" + json.dumps(d.get("solar", {}), ensure_ascii=False)
        # Simpler: store the three climate endpoints as one combined object.
        climate_blob = {
            "temperature": d.get("temperature", {}),
            "humidity": d.get("humidity", {}),
            "solar": d.get("solar", {}),
        }
        monthly_json = json.dumps(climate_blob, ensure_ascii=False)
        wind_json = json.dumps(d.get("wind", {}), ensure_ascii=False)
        outdoor_json = json.dumps(d.get("outdoor", {}), ensure_ascii=False)

        ty = d.get("typical_year", {}).get("typicalList", {}).get("result", [])
        typical_year_json = json.dumps(d.get("typical_year", {}), ensure_ascii=False) if ty else None
        if not ty:
            missing_typical += 1

        conn.execute(
            "INSERT INTO stations VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                sid, city, prov,
                si.get("longitude"), si.get("latitude"), si.get("altitude"),
                si.get("climates"),
                monthly_json, wind_json, typical_year_json, outdoor_json,
            ),
        )
        n_stations += 1

        missing = d.get("_missing", [])
        if missing:
            conn.executemany(
                "INSERT INTO missing_endpoints VALUES (?,?)",
                [(sid, ep) for ep in missing],
            )
            n_missing += len(missing)

    conn.commit()
    conn.execute("CREATE INDEX IF NOT EXISTS idx_stations_city ON stations(city)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_stations_province ON stations(province)")
    conn.commit()
    conn.close()

    size_kb = DB_PATH.stat().st_size / 1024
    print(f"built {DB_PATH} ({size_kb:.0f} KB)")
    print(f"  stations:            {n_stations}")
    print(f"  missing-endpoint:    {n_missing} ({missing_typical} stations lack typical_year)")
    return 0


def inspect() -> int:
    if not DB_PATH.exists():
        print(f"DB not found: {DB_PATH} (run without --inspect first)", file=sys.stderr)
        return 1
    conn = sqlite3.connect(DB_PATH)
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    print("tables:")
    for t in tables:
        n = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        print(f"  {t:28s} {n:>10,} rows")
    print("\nsample — Zhengzhou (57083):")
    row = conn.execute(
        "SELECT city, climate_zone, typical_year_json IS NOT NULL AS has_ty "
        "FROM stations WHERE station_id = 57083").fetchone()
    print(f"  {row}")
    # show how to unpack
    blob = conn.execute(
        "SELECT monthly_json FROM stations WHERE station_id = 57083").fetchone()[0]
    climate = json.loads(blob)
    print(f"  Jan temp_avg = {climate['temperature']['dayAvgMonthAvgList'][0]}")
    conn.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Build buildingdata-xauat SQLite DB")
    parser.add_argument("--inspect", action="store_true",
                        help="print schema + row counts (no rebuild)")
    args = parser.parse_args()
    if args.inspect:
        return inspect()
    return build()


if __name__ == "__main__":
    sys.exit(main())
