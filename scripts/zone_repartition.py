"""S3 T4 — substation-anchored re-partition + quality diagnostics.

Reads a composed city's ``{city}.gpkg`` (buildings layer) and
``{city}_legacy_meta.json`` (substation anchors), runs
``grid_downsample → partition_with_anchors`` at the S3 granularity band,
and writes the S3 §3.3 diagnostics report with measured partition time.

Usage::

    # 全量 54 万点（硬约束：走 sbatch，见 scripts/sbatch_zone_repartition.sh）
    uv run python scripts/zone_repartition.py --city 西安 --full

    # 降采样 ≤ 10 万点（调试直跑允许，spec v2 §4.3）
    uv run python scripts/zone_repartition.py --city 西安

    # 自定义粒度上限（SLURM 实验变量）
    uv run python scripts/zone_repartition.py --city 西安 --max-zones 80

Output: ``data/derived/zone_report/{city}/zone_report.json``
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

# ``scripts/`` is not a package — make the project root importable.
# All project imports are deferred to function scope (repo convention,
# see scripts/zone_count_sweep.py) so ruff E402 stays silent.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

_DEFAULT_CITY = "西安"
_DEFAULT_CITY_DIR = Path("data/composed/city")  # contains one dir per city


def _centroids_wgs84(
    gdf: Any,  # geopandas GeoDataFrame
) -> tuple[Any, Any]:
    """Building centroids computed in the city's UTM zone → WGS84.

    Shapely centroids in a geographic CRS are only approximate — project
    to the city's UTM zone first, then transform the centroids back.
    Returns ``(lon, lat)`` float ndarrays (WGS84).
    """
    import numpy as np
    import pyproj

    # UTM zone from the geometry bounds (no centroid on a geographic CRS).
    bounds = gdf.geometry.total_bounds  # minx, miny, maxx, maxy
    mean_lon = float((bounds[0] + bounds[2]) / 2.0)
    zone = int((mean_lon + 180.0) / 6.0) + 1
    epsg = 32600 + zone  # northern hemisphere (all project cities)
    gdf_utm = gdf.to_crs(epsg)
    centroid = gdf_utm.geometry.centroid
    to_wgs84 = pyproj.Transformer.from_crs(
        epsg, "EPSG:4326", always_xy=True,
    )
    lon, lat = to_wgs84.transform(
        centroid.x.to_numpy(dtype=float), centroid.y.to_numpy(dtype=float),
    )
    return np.asarray(lon), np.asarray(lat)


def _load_building_centroids(
    city_dir: Path, city: str,
) -> tuple[Any, Any, Any]:
    """Buildings layer centroids (WGS84) + floor areas from the composed gpkg.

    Returns ``(lon, lat, floor_area_m2)`` float ndarrays.
    """
    import geopandas as gpd

    gpkg = city_dir / f"{city}.gpkg"
    if not gpkg.exists():
        raise FileNotFoundError(f"composed city gpkg not found: {gpkg}")
    gdf = gpd.read_file(gpkg, layer="buildings")
    if gdf.crs is None or gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs(4326)
    lon, lat = _centroids_wgs84(gdf)
    floor_area = gdf["floor_area_m2"].to_numpy(dtype=float)
    return lon, lat, floor_area


def _load_anchors(city_dir: Path, city: str) -> tuple[Any, Any]:
    """Substation centroids from the legacy meta (the S3 anchor set).

    Returns ``(lon, lat)`` float ndarrays.
    """
    import numpy as np

    meta_path = city_dir / f"{city}_legacy_meta.json"
    if not meta_path.exists():
        raise FileNotFoundError(f"no legacy meta (anchors) at {meta_path}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    substations = meta.get("substations", [])
    if not substations:
        raise ValueError(f"{meta_path}: 'substations' empty — no anchors")
    lon = np.array([s["centroid_lon"] for s in substations], dtype=float)
    lat = np.array([s["centroid_lat"] for s in substations], dtype=float)
    return lon, lat


def repartition(
    city: str,
    city_dir: Path,
    *,
    full: bool = False,
    max_zones: int | None = None,
) -> dict[str, Any]:
    """Run the anchored re-partition and return the report dict."""
    import numpy as np

    from composer.zone_diagnostics import (
        ANCHOR_BOUND_M,
        assign_stations_to_zones,
        build_diagnostics_report,
        zone_area_m2,
    )
    from composer.zone_partition import (
        grid_downsample,
        partition_with_anchors,
        recommended_max_zones,
    )

    t_total = time.perf_counter()
    lon, lat, floor_area = _load_building_centroids(city_dir, city)
    anchor_lon, anchor_lat = _load_anchors(city_dir, city)
    n_buildings = len(lon)
    n_anchors = len(anchor_lon)
    if max_zones is None:
        max_zones = recommended_max_zones(n_buildings)

    # ---- partition ---------------------------------------------------------
    t0 = time.perf_counter()
    if full:
        sample_lon, sample_lat, cell_of = lon, lat, np.arange(n_buildings)
        downsample_s = 0.0
        partition_input = f"full {n_buildings:,}"
    else:
        sample_lon, sample_lat, cell_of = grid_downsample(lon, lat)
        downsample_s = time.perf_counter() - t0
        partition_input = (
            f"downsampled {len(sample_lon):,} of {n_buildings:,} "
            f"({downsample_s:.1f}s)"
        )
    t1 = time.perf_counter()
    result = partition_with_anchors(
        sample_lon, sample_lat, anchor_lon, anchor_lat, max_zones=max_zones,
    )
    partition_s = time.perf_counter() - t1
    labels = result.labels[cell_of]  # per-building zone labels

    # ---- diagnostics -------------------------------------------------------
    centroid_lon = np.array([z.centroid_lon for z in result.zones])
    centroid_lat = np.array([z.centroid_lat for z in result.zones])
    station_zone_id = assign_stations_to_zones(
        centroid_lon, centroid_lat, anchor_lon, anchor_lat,
    )
    area_per_zone = zone_area_m2(lon, lat, labels)
    report = build_diagnostics_report(
        zone_labels=labels,
        zone_distance_m=np.array([z.distance_m for z in result.zones]),
        station_zone_id=station_zone_id,
        floor_area_m2=floor_area,
        zone_area_m2=area_per_zone,
    )

    # ---- envelope ----------------------------------------------------------
    report.update({
        "city": city,
        "n_buildings": n_buildings,
        "n_anchors": n_anchors,
        "partition_input": partition_input,
        "n_sampled": int(len(sample_lon)),
        "max_zones": int(max_zones),
        "timing_s": {
            "downsample": round(downsample_s, 2),
            "partition": round(partition_s, 2),
            "total": round(time.perf_counter() - t_total, 2),
        },
        "acceptance": {
            "zone_count_in_50_100": 50 <= result.n_zones <= 100,
            "n_zones": result.n_zones,
            "n_over_bound": result.n_over_bound,
            "anchor_bound_m": ANCHOR_BOUND_M,
        },
    })
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", default=_DEFAULT_CITY)
    parser.add_argument(
        "--city-dir", type=Path, default=None,
        help="city directory holding {city}.gpkg + {city}_legacy_meta.json "
        "(default data/composed/city/{city})",
    )
    parser.add_argument(
        "--full", action="store_true",
        help="full point set — no downsampling (sbatch only, spec v2 §4.3)",
    )
    parser.add_argument(
        "--max-zones", type=int, default=None,
        help="zone-count cap (default: recommended_max_zones)",
    )
    args = parser.parse_args()
    city_dir = args.city_dir or _DEFAULT_CITY_DIR / args.city

    report = repartition(
        args.city, city_dir, full=args.full, max_zones=args.max_zones,
    )
    name = "zone_report_full.json" if args.full else "zone_report.json"
    out_path = Path("data/derived/zone_report") / args.city / name
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Wrote {out_path}")
    print(
        f"city={report['city']} n_buildings={report['n_buildings']:,} "
        f"n_anchors={report['n_anchors']:,} "
        f"input={report['partition_input']} "
        f"n_zones={report['acceptance']['n_zones']} "
        f"over_bound={report['acceptance']['n_over_bound']} "
        f"zone_count_in_50_100={report['acceptance']['zone_count_in_50_100']} "
        f"timing_s={report['timing_s']}"
    )


if __name__ == "__main__":
    main()
