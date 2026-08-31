"""生成 100K 建筑的赛题场景城市（程序化城市生成器）。

用法::
    uv run python scripts/gen_procedural_cities_100k.py
    uv run python scripts/gen_procedural_cities_100k.py --scenarios virtual-north-001 virtual-smallcity-001 virtual-south-001
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from composer.procedural_city.config import ProceduralCityConfig  # noqa: E402

# ── 赛题场景 100K 配置 ──────────────────────────────────────────
SCENARIOS: dict[str, dict[str, Any]] = {
    "virtual-north-001": {
        "province": "黑龙江省",
        "climate_zone": "2",
        "seed": 42,
        "center_lon": 127.5,
        "center_lat": 45.8,
        "candidate_sources": [
            "coal_chp", "gas_boiler", "air_source_hp",
            "electric_boiler", "industrial_waste_heat",
        ],
        "existing_sources": {"coal_chp": 300.0, "gas_boiler": 200.0},
        "heating_season": {"start": "11-01", "end": "03-31"},
    },
    "virtual-smallcity-001": {
        "province": "河北省",
        "climate_zone": "2",
        "seed": 137,
        "center_lon": 110.0,
        "center_lat": 38.0,
        "candidate_sources": [
            "gas_boiler", "air_source_hp", "electric_boiler", "biomass_boiler",
        ],
        "existing_sources": {"gas_boiler": 100.0},
        "heating_season": {"start": "11-01", "end": "02-28"},
    },
    "virtual-south-001": {
        "province": "四川省",
        "climate_zone": "3",
        "seed": 256,
        "center_lon": 103.5,
        "center_lat": 30.5,
        "candidate_sources": [
            "air_source_hp", "water_source_hp", "electric_boiler", "solar_thermal",
        ],
        "existing_sources": {},
        "heating_season": {"start": "12-01", "end": "02-28"},
    },
}


def make_config(scenario_id: str) -> ProceduralCityConfig:
    """构建赛题场景的 100K ProceduralCityConfig。"""
    spec = SCENARIOS[scenario_id]
    grid_shape = (512, 512)
    resolution_m = 50.0
    heating_area_m2 = 3_000_000  # 3M m2 = 3000 万m2
    population_total = int(heating_area_m2 / 0.015)  # 人均 15 m2 加热

    return ProceduralCityConfig(
        city=scenario_id,
        province=spec["province"],
        climate_zone=spec["climate_zone"],
        center_lon=spec["center_lon"],
        center_lat=spec["center_lat"],
        seed=spec.get("seed", 42),
        n_buildings=100_000,
        radius_km=8.0,
        n_clusters=8,
        cluster_std_km=1.5,
        road_grid_spacing_m=200.0,
        building_type_mix={
            "residential": 0.60, "commercial": 0.25,
            "public": 0.10, "industrial": 0.05,
        },
        population_total=population_total,
        heating_area_10k_m2=3000.0,
        heating_area_residential_10k_m2=2100.0,
        heating_area_public_10k_m2=900.0,
        grid_shape=grid_shape,
        resolution_m=resolution_m,
        n_droplets=50000,
        min_elevation_m=20.0,
        max_elevation_m=300.0,
        target_building_area_m2=200.0,
        sleuth_n_years=0,
    )


def generate_scenario(scenario_id: str) -> Path:
    """生成单个赛题场景的 100K 城市。"""
    from composer.procedural_city.terrain import generate_terrain
    from composer.procedural_city.buildability import compute_buildability
    from composer.procedural_city.roads import (
        generate_road_network,
        generate_road_network_grid,
    )
    from composer.procedural_city.zoning import generate_landuse_zoning

    config = make_config(scenario_id)
    out_dir = _PROJECT_ROOT / "data" / "composed" / "virtual" / scenario_id
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"[ {scenario_id} ] 生成 100K 建筑程序化城市...", file=sys.stderr)
    t0 = time.perf_counter()

    # Stage 1-2: 地形 + 可开发性
    rng = np.random.default_rng(config.seed)
    data = generate_terrain(config, rng)
    data = compute_buildability(config, data)
    print(f"  Stage 1-2: terrain {data.heightmap.shape}", file=sys.stderr)

    # Stage 3: 道路网 (mode = config.road_mode)
    road_mode = getattr(config, "road_mode", "grid")
    if road_mode == "lsystem":
        road_segments, parcels = generate_road_network(data, config, rng)
    else:
        road_segments, parcels = generate_road_network_grid(data, config, rng)
    data.road_segments = road_segments
    data.parcels = parcels
    print(
        f"  Stage 3 ({road_mode}): "
        f"{len(road_segments)} roads, {len(parcels)} parcels",
        file=sys.stderr,
    )

    # Stage 4: 功能分区
    import geopandas as gpd
    from shapely.geometry import LineString

    roads_gdf = gpd.GeoDataFrame(
        {
            "road_id": list(range(len(road_segments))),
            "highway": [rs.road_class for rs in road_segments],
            "length_m": [float(np.hypot(rs.x1 - rs.x0, rs.y1 - rs.y0)) for rs in road_segments],
            "geometry": [LineString([(rs.x0, rs.y0), (rs.x1, rs.y1)]) for rs in road_segments],
        },
        crs="EPSG:4326",
    )
    data.roads = roads_gdf
    data.land_use_raster = generate_landuse_zoning(data, config, rng)
    print(f"  Stage 4: land_use {data.land_use_raster.shape}", file=sys.stderr)

    # Stage 5: 建筑放置（网格密度，基于土地利用分区）
    buildings_gdf = _generate_buildings_grid(data, config, rng)
    data.buildings_raw = buildings_gdf
    print(f"  Stage 5: {len(buildings_gdf)} buildings", file=sys.stderr)

    elapsed = time.perf_counter() - t0

    # 保存产物
    gpkg_path = out_dir / f"{scenario_id}.gpkg"
    if len(buildings_gdf) > 0:
        buildings_gdf.to_file(gpkg_path, driver="GPKG")

    npz_path = out_dir / f"{scenario_id}_terrain.npz"
    np.savez_compressed(
        npz_path,
        heightmap=data.heightmap,
        slope_map=data.slope_map,
        river_mask=data.river_mask,
        buildability=data.buildability,
        land_use_raster=data.land_use_raster,
    )

    meta_path = out_dir / f"{scenario_id}_meta.json"
    meta = {
        "id": scenario_id,
        "n_buildings": len(buildings_gdf),
        "n_roads": len(data.roads),
        "grid_shape": list(data.heightmap.shape),
        "resolution_m": float(data.resolution_m),
        "building_type": "procedural-grid-placement",
        "generator": "procedural-city-generator/0.1.0",
        "generation_s": round(elapsed, 2),
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"  DONE in {elapsed:.1f}s: "
        f"buildings={len(buildings_gdf)}, roads={len(data.roads)}",
        file=sys.stderr,
    )
    return out_dir


def _generate_buildings_grid(
    data, config, rng,
):
    """网格基建筑放置：在每个土地利用区内按网格放置建筑。

    基于栅格密度，不受道路网地块限制，可扩展到 100K+ 建筑。
    """
    import geopandas as gpd
    from shapely.geometry import box, Point

    land_use = data.land_use_raster
    transform = data.transform
    H, W = land_use.shape

    # 逆变换参数：world -> pixel
    inv = ~transform

    # 每个像素对应的建筑面积（基于利用类型）
    # 居住: ~150 m2, 商业: ~300 m2, 公共: ~500 m2, 工业: ~1000 m2
    # 50m 分辨率下，1 像素 = 2500 m2
    # 居住: 2500/150 ~ 17 建筑/像素, 商业: 2500/300 ~ 8 建筑/像素
    pixel_area_m2 = (config.resolution_m ** 2)
    buildings_per_pixel = {
        1: max(1, int(pixel_area_m2 / 150.0)),   # residential
        2: max(1, int(pixel_area_m2 / 300.0)),   # commercial
        3: max(1, int(pixel_area_m2 / 100.0)),   # industrial
    }

    records = []
    building_idx = 0
    lat_rad = math.radians(transform.f)  # center lat
    m_per_deg_lon = 111_320.0 * math.cos(lat_rad)
    m_per_deg_lon = max(m_per_deg_lon, 1.0)

    for py in range(H):
        # 只处理 60% 的行（避免边缘部）
        if py % 5 == 0:
            continue
        for px in range(W):
            if px % 5 == 0:
                continue
            code = land_use[py, px]
            if code <= 0 or code > 3:
                continue  # water/nodata
            n_b = buildings_per_pixel.get(code, 1)
            for _ in range(n_b):
                # 在像素内随机采样一个点
                wx = transform.c + (px + rng.uniform(-0.4, 0.4)) * transform.a
                wy = transform.f + (py + rng.uniform(-0.4, 0.4)) * transform.e
                # 建筑 footprint（正方形，边长 ~15m）
                side_m = 15.0
                half_side = side_m / 2.0
                dlon = half_side / m_per_deg_lon
                dlat = half_side / 111_320.0
                footprint = box(wx - dlon, wy - dlat, wx + dlon, wy + dlat)
                foot_centroid = Point(wx, wy)
                # 高度 + 层数
                height = _sample_height(code, rng, config)
                floor_height = 3.0
                floor_count = max(1, min(int(height / floor_height), config.max_floors))
                records.append({
                    "building_id": building_idx,
                    "building_type": {1: "residential", 2: "commercial", 3: "industrial"}.get(code, "residential"),
                    "geometry": footprint,
                    "centroid_lon": wx,
                    "centroid_lat": wy,
                    "footprint_area_m2": footprint.area * (m_per_deg_lon * 111_320.0),
                    "building": True,
                    "floor_count": floor_count,
                    "height_m": height,
                })
                building_idx += 1
                if building_idx >= 100_000:
                    break
            if building_idx >= 100_000:
                break
        if building_idx >= 100_000:
            break

    if not records:
        return gpd.GeoDataFrame(
            columns=["building_id", "building_type", "geometry", "centroid_lon", "centroid_lat", "footprint_area_m2", "building"],
            geometry="geometry",
            crs="EPSG:4326",
        )

    return gpd.GeoDataFrame(records, geometry="geometry", crs="EPSG:4326")


def _sample_height(code, rng, config):
    """Sample building height based on land use type."""
    ranges = {
        1: (15.0, 60.0),   # residential
        2: (20.0, 100.0),  # commercial
        3: (10.0, 30.0),   # industrial
    }
    lo, hi = ranges.get(code, (10.0, 50.0))
    return rng.uniform(lo, hi)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scenarios",
        nargs="+",
        default=list(SCENARIOS),
        help=f"场景 id（可选: {list(SCENARIOS)}",
    )
    args = parser.parse_args()

    for scenario_id in args.scenarios:
        generate_scenario(scenario_id)

    print("\n全部完成。", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
