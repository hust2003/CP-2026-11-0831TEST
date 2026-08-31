"""One-time script: derive CLIMATE_ZONE_NORMALS from xauat DB station averages.

Computes per-climate-zone monthly normals across all xauat stations,
outputs a Python dict literal ready to paste into composer/constants.py.

The xauat ``stations.monthly_json`` column is a nested JSON object::

    {
      "temperature": {"dayAvgMonthAvgList": [...12], "dayMaxMonthAvgList": [...12],
                      "dayMinMonthAvgList": [...12], ...},
      "humidity":    {"dayAvgMonthAvgList": [...12], ...},
      "solar":       {"daySumList": [...12], ...}
    }

Wind speed is NOT a 12-month series in this column (it lives in the separate
``wind_json`` direction-frequency matrix), so ``wind_speed_avg`` is emitted as
zeros — matching ``composer.weather_mapper._parse_monthly``.

Usage:
    uv run python scripts/derive-climate-normals.py
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path


# Field paths into the nested monthly_json structure, matching
# composer.weather_mapper._parse_monthly and contracts.physical.MonthlyNormals.
FIELD_PATHS: list[tuple[str, str, str]] = [
    # (MonthlyNormals field name, top-level key, inner key)
    ("temperature_day_avg", "temperature", "dayAvgMonthAvgList"),
    ("temperature_day_max", "temperature", "dayMaxMonthAvgList"),
    ("temperature_day_min", "temperature", "dayMinMonthAvgList"),
    ("humidity_avg", "humidity", "dayAvgMonthAvgList"),
    ("solar_daily_sum", "solar", "daySumList"),
]


def _get_list(parent: dict, key: str, default_len: int = 12) -> list[float]:
    """Return a 12-element float list, or zeros if missing/wrong length."""
    vals = parent.get(key, [])
    if isinstance(vals, list) and len(vals) == default_len:
        return [float(v) for v in vals]
    return [0.0] * default_len


def derive(conn: sqlite3.Connection) -> tuple[dict[str, dict[str, list[float]]], int]:
    """Compute per-zone averaged normals from the stations table."""
    rows = conn.execute("""
        SELECT climate_zone, monthly_json
        FROM stations
        WHERE climate_zone IS NOT NULL
          AND monthly_json IS NOT NULL
    """).fetchall()

    if not rows:
        print("ERROR: No stations with climate_zone + monthly_json", file=sys.stderr)
        sys.exit(1)

    # Group by climate zone prefix (first char: "1".."7").
    zone_data: dict[str, list[dict]] = {}
    n_good = 0
    for climate_zone, monthly_json in rows:
        try:
            data = json.loads(monthly_json)
        except (json.JSONDecodeError, TypeError):
            continue
        # Require at least temperature_day_avg to be a real 12-month series.
        vals = _get_list(data.get("temperature", {}), "dayAvgMonthAvgList")
        if not any(vals):  # all zeros → no real data
            continue
        zone_prefix = climate_zone[0]
        zone_data.setdefault(zone_prefix, []).append(data)
        n_good += 1

    if not zone_data:
        print("ERROR: No stations with parseable 12-month normals", file=sys.stderr)
        sys.exit(1)

    result: dict[str, dict[str, list[float]]] = {}
    for zone_prefix in sorted(zone_data):
        stations = zone_data[zone_prefix]
        n = len(stations)
        zone_fields: dict[str, list[float]] = {}
        for field_name, top_key, inner_key in FIELD_PATHS:
            monthly_avg: list[float] = []
            for month_idx in range(12):
                values = [
                    float(s[top_key][inner_key][month_idx])
                    for s in stations
                    if top_key in s
                    and inner_key in s[top_key]
                    and len(s[top_key][inner_key]) == 12
                ]
                monthly_avg.append(round(sum(values) / len(values), 2) if values else 0.0)
            zone_fields[field_name] = monthly_avg
        # wind_speed_avg: not a 12-month series in monthly_json -> zeros.
        zone_fields["wind_speed_avg"] = [0.0] * 12
        result[zone_prefix] = zone_fields

    return result, n_good


def render_literal(zone_normals: dict[str, dict[str, list[float]]], n_stations: int) -> str:
    """Render a Python dict literal ready to paste into constants.py."""
    lines: list[str] = []
    lines.append("# CLIMATE_ZONE_NORMALS — derived from xauat DB station averages")
    lines.append(f"# Stations with parseable 12-month normals: {n_stations}")
    lines.append(f"# Climate zones: {len(zone_normals)}")
    lines.append("#")
    lines.append("# Wind speed is not a 12-month series in stations.monthly_json")
    lines.append("# (it lives in the wind_json direction-frequency matrix).")
    lines.append("# wind_speed_avg is emitted as zeros — fill via")
    lines.append("# composer.weather_mapper overlay if needed.")
    lines.append("")
    lines.append("CLIMATE_ZONE_NORMALS: dict[str, MonthlyNormals] = {")

    field_order = [f[0] for f in FIELD_PATHS] + ["wind_speed_avg"]
    for zone_prefix in sorted(zone_normals):
        fields = zone_normals[zone_prefix]
        lines.append(f'    "{zone_prefix}": MonthlyNormals(')
        for field_name in field_order:
            lines.append(f"        {field_name}={fields[field_name]},")
        lines.append("    ),")
    lines.append("}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--xauat-db",
        default="data/processed/buildingdata-xauat.db",
        help="Path to xauat database",
    )
    args = parser.parse_args()

    db_path = Path(args.xauat_db)
    if not db_path.exists():
        print(f"ERROR: Database not found: {db_path}", file=sys.stderr)
        sys.exit(1)

    conn = sqlite3.connect(str(db_path))

    zone_normals, n_stations = derive(conn)
    conn.close()

    print(render_literal(zone_normals, n_stations))


if __name__ == "__main__":
    main()
