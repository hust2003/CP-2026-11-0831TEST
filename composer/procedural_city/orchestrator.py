"""Top-level orchestrator for the 6-stage procedural city pipeline.

Chains the stages: terrain → buildability → roads → land use → buildings → growth.
Produces a :class:`ProceduralCityData` ready for :func:`compose_city`.
"""

from __future__ import annotations

import logging
import sys
import time

import numpy as np

from composer.procedural_city.buildability import compute_buildability
from composer.procedural_city.config import ProceduralCityConfig, ProceduralCityData
from composer.procedural_city.growth import sleuth_growth
from composer.procedural_city.roads import (
    generate_road_network,
    generate_road_network_grid,
)
from composer.procedural_city.terrain import generate_terrain
from composer.procedural_city.zoning import generate_landuse_zoning

# Dense building placement grid spacing [m] per land-use type
_DENSE_GRID_SPACING_M: dict[int, float] = {
    1: 30.0,   # residential: ~30m grid (200 m2 / 6-7 buildings per cell)
    2: 40.0,   # commercial: ~40m grid
    3: 50.0,   # industrial: ~50m grid
}

logger = logging.getLogger(__name__)


def generate_procedural_city(
    config: ProceduralCityConfig,
    *,
    seed: int | None = None,
    verbose: bool = True,
) -> ProceduralCityData:
    """Generate a complete procedural city through the 6-stage pipeline.

    Parameters
    ----------
    config : ProceduralCityConfig
        Full configuration (city identity + all stage parameters).
    seed : int or None
        Override seed (default: ``config.seed``).
    verbose : bool
        Print stage progress to stderr.

    Returns
    -------
    ProceduralCityData
        Complete city data with all raster fields, road network, land use,
        buildings, and optional growth history. Ready for
        :func:`compose_city(virtual=data)`.
    """
    if seed is not None:
        config.seed = seed

    rng = np.random.default_rng(config.seed)
    t0 = time.perf_counter()

    # ── Stage 1: Terrain ──────────────────────────────────────────────
    if verbose:
        print("[Stage 1/6] Generating procedural terrain...", file=sys.stderr)
    t1 = time.perf_counter()
    data = generate_terrain(config, rng)
    if verbose:
        print(
            f"  terrain done in {time.perf_counter() - t1:.1f}s "
            f"(heightmap={data.heightmap.shape}, "
            f"rivers={int(data.river_mask.sum())}px)",
            file=sys.stderr,
        )

    # ── Stage 2: Buildability ─────────────────────────────────────
    if verbose:
        print("[Stage 2/6] Computing buildability mask...", file=sys.stderr)
    t2 = time.perf_counter()
    data = compute_buildability(config, data)
    if verbose:
        print(
            f"  buildability done in {time.perf_counter() - t2:.1f}s "
            f"(buildable={int((data.buildability > 0.5).sum())}px)",
            file=sys.stderr,
        )

    # ── Stage 3: Road Network ────────────────────────────────────
    road_mode = getattr(config, "road_mode", "grid")
    if verbose:
        print(
            f"[Stage 3/6] Generating road network (mode={road_mode})...",
            file=sys.stderr,
        )
    t3 = time.perf_counter()
    if road_mode == "lsystem":
        road_segments, parcels = generate_road_network(data, config, rng)
    else:
        road_segments, parcels = generate_road_network_grid(data, config, rng)
    # Store roads as GeoDataFrame on data for downstream stages
    data.road_segments = road_segments
    data.parcels = parcels
    if verbose:
        print(
            f"  roads done in {time.perf_counter() - t3:.1f}s "
            f"(mode={road_mode}, segments={len(road_segments)}, "
            f"parcels={len(parcels)})",
            file=sys.stderr,
        )

    # ── Stage 4: Land Use Zoning ─────────────────────────────────
    if verbose:
        print("[Stage 4/6] Generating land use zoning (SLEUTH CA)...", file=sys.stderr)
    t4 = time.perf_counter()
    # Build roads GeoDataFrame for zoning stage
    import geopandas as gpd
    from shapely.geometry import LineString

    roads_gdf = gpd.GeoDataFrame(
        {
            "road_id": [i for i, _ in enumerate(road_segments)],
            "highway": [rs.road_class for rs in road_segments],
            "length_m": [
                float(np.hypot(rs.x1 - rs.x0, rs.y1 - rs.y0)) for rs in road_segments
            ],
            "geometry": [
                LineString([(rs.x0, rs.y0), (rs.x1, rs.y1)]) for rs in road_segments
            ],
        },
        crs="EPSG:4326",
    )
    data.roads = roads_gdf
    land_use_raster = generate_landuse_zoning(data, config, rng)
    data.land_use_raster = land_use_raster
    if verbose:
        n_urban = int((land_use_raster > 0).sum())
        print(
            f"  zoning done in {time.perf_counter() - t4:.1f}s "
            f"(urban_pixels={n_urban})",
            file=sys.stderr,
        )

    # ── Stage 5: Building Placement (dense grid) ────────────────
    if verbose:
        print("[Stage 5/6] Placing buildings (dense grid)...", file=sys.stderr)
    t5 = time.perf_counter()
    buildings_gdf = _generate_buildings_dense(data, config, rng)
    data.buildings_raw = buildings_gdf
    if verbose:
        print(
            f"  buildings done in {time.perf_counter() - t5:.1f}s "
            f"(count={len(buildings_gdf)})",
            file=sys.stderr,
        )

    # ── Stage 6: Urban Growth (optional) ─────────────────────────
    if getattr(config, "sleuth_n_years", 0) > 0:
        if verbose:
            print("[Stage 6/6] Simulating urban growth (SLEUTH CA)...", file=sys.stderr)
        t6 = time.perf_counter()
        slope_deg = np.degrees(data.slope_map)
        # Build exclusion mask from buildability + water
        exclusion_mask = np.clip(data.buildability, 0, 1).astype(np.float32)
        river_mask_f = data.river_mask.astype(np.float32)
        exclusion_mask[river_mask_f > 0.5] = 0.0
        # Urban seed: start from existing buildings
        urban_seed = (data.land_use_raster > 0).astype(bool)
        sleuth_result = sleuth_growth(
            config,
            urban_seed=urban_seed,
            slope_map=slope_deg,
            exclusion_mask=exclusion_mask,
            road_mask=data.river_mask,
            heightmap=data.heightmap,
            rng=rng,
        )
        data.growth_steps = sleuth_result.urban_masks
        if verbose:
            print(
                f"  growth done in {time.perf_counter() - t6:.1f}s "
                f"(steps={len(sleuth_result.urban_masks) if sleuth_result.urban_masks else 0})",
                file=sys.stderr,
            )
    elif verbose:
        print("[Stage 6/6] Skipped (sleuth_n_years=0)", file=sys.stderr)

    # Set pre_sampled_types so compose_city building_factory skips tag inference
    data.pre_sampled_types = data.buildings_raw["building_type"].tolist()

    # Synthesize demographics for compose_city building factory
    if data.demographics is None:
        from contracts.physical import Demographics
        data.demographics = Demographics(
            city=config.city,
            province=config.province,
            population_total=int(config.population_total),
            built_up_area_km2=None,
            heating_area_10k_m2=config.heating_area_10k_m2,
            heating_area_residential_10k_m2=config.heating_area_residential_10k_m2,
            heating_area_public_10k_m2=config.heating_area_public_10k_m2,
            year_of_data=2024,
            source_note="procedural-city-generator",
        )

    elapsed = time.perf_counter() - t0
    if verbose:
        print(
            f"Procedural city '{config.city}' generated in {elapsed:.1f}s",
            file=sys.stderr,
        )

    return data


def _generate_buildings_dense(
    data: ProceduralCityData,
    config: ProceduralCityConfig,
    rng: np.random.Generator,
) -> gpd.GeoDataFrame:
    """Dense grid-based building placement for 100K+ cities.

    Iterates over land-use cells, places multiple buildings per cell
    based on target_building_area_m2. Replaces the parcel-limited
    generate_buildings for large-scale procedural cities.
    """
    import math

    import geopandas as gpd
    from shapely.geometry import Point, box

    land_use = data.land_use_raster
    transform = data.transform
    H, W = land_use.shape

    # Inverse transform: world -> pixel
    inv = ~transform

    # Buildings per land-use type (based on target area)
    pixel_area_m2 = config.resolution_m ** 2
    buildings_per_pixel = {
        code: max(1, int(pixel_area_m2 / config.target_building_area_m2))
        for code in [1, 2, 3]
    }

    records = []
    building_idx = 0
    lat_rad = math.radians(transform.f)
    m_per_deg_lon = 111_320.0 * math.cos(lat_rad)
    m_per_deg_lon = max(m_per_deg_lon, 1.0)

    for py in range(H):
        for px in range(W):
            code = land_use[py, px]
            if code <= 0 or code > 3:
                continue  # water/nodata
            n_b = buildings_per_pixel.get(code, 1)
            for _ in range(n_b):
                # Sample a point within the pixel
                wx = transform.c + (px + rng.uniform(-0.4, 0.4)) * transform.a
                wy = transform.f + (py + rng.uniform(-0.4, 0.4)) * transform.e
                # Building footprint (square, ~15m side)
                side_m = 15.0
                half_side = side_m / 2.0
                dlon = half_side / m_per_deg_lon
                dlat = half_side / 111_320.0
                footprint = box(wx - dlon, wy - dlat, wx + dlon, wy + dlat)
                foot_centroid = Point(wx, wy)
                # Height + floors
                height = _sample_height_dense(code, rng, config)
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


def _sample_height_dense(code: int, rng: np.random.Generator, config: ProceduralCityConfig) -> float:
    """Sample building height based on land use type."""
    ranges = {
        1: (15.0, 60.0),   # residential
        2: (20.0, 100.0),  # commercial
        3: (10.0, 30.0),   # industrial
    }
    lo, hi = ranges.get(code, (10.0, 50.0))
    return rng.uniform(lo, hi)
