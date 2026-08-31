"""Building factory — 6-step pipeline for generating enriched building stock.

Usage::

    >>> from composer.osm_reader import read_city
    >>> from composer.demography import extract_demographics
    >>> from composer.building_factory import generate_buildings
    >>> import numpy as np
    >>> buildings, _roads, landuse = read_city("data/processed/osm/xian.osm.pbf")
    >>> demog = extract_demographics("西安")
    >>> rng = np.random.default_rng(42)
    >>> result = generate_buildings(buildings, landuse, demog, "2", rng)
"""

# ---------------------------------------------------------------------------
# Data-default loader (from data/config/default_building.yaml)
# ---------------------------------------------------------------------------

from pathlib import Path
from typing import Any as _Any

import yaml

_building_cache: _Any | None = None


def _load_building_defaults() -> dict:
    """加载建筑热工参数默认值 YAML。"""
    global _building_cache
    if _building_cache is not None:
        return _building_cache
    path = Path("data/config/default_building.yaml")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raw = _BUILT_IN_BUILDING_FALLBACK
    except Exception as exc:
        logger.warning("Failed to load default_building.yaml (%s) — using built-in fallbacks", exc)
        raw = _BUILT_IN_BUILDING_FALLBACK
    _building_cache = raw if raw is not None else _BUILT_IN_BUILDING_FALLBACK
    return _building_cache


_BUILT_IN_BUILDING_FALLBACK: dict = {
    "thermal_params": {"U_wall": 0.60, "U_roof": 0.45, "SHGC": 0.50, "ACH": 0.80},
    "height_fallback": {"min_floors": 1, "max_floors": 6},
}


import logging
import sys
from typing import cast

import geopandas as gpd
import numpy as np
import pandas as pd
from affine import Affine
from scipy.spatial import cKDTree
from shapely.geometry import MultiPoint, Point
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from composer.constants import (
    AMENITY_TO_SCHEDULE,
    AREA_PER_PERSON_M2,
    DEFAULT_AVG_BUILDING_AREA_M2,
    DEFAULT_COVERAGE_RATIO,
    DHW_UNIT_RANGES_L_PER_PERSON_DAY,
    ERA_BINS,
    ERA_DEFAULTS,
    ERA_TO_ENERGY_LEVEL,
    GB50736_TABLE,
    NET_TO_GROSS_FACTOR,
    OSM_TAG_TO_BUILDING_TYPE,
    PUBLIC_AMENITY_TAGS,
    QF_BY_TYPE_W_PER_M2,
    SCHEDULE_TYPE_BY_BUILDING_TYPE,
    TERMINAL_DEFAULTS,
    TERMINAL_TYPE_WEIGHTS,
)
from composer.gba_reader import _geodesic_area_m2
from composer.zone_partition import _project_to_utm
from contracts.physical import Demographics
from contracts.schedule import parse_design_temps

logger = logging.getLogger(__name__)

# ============================================================================
# Archetype lookup-key mappings — used in final data dict
# ============================================================================
_BUILDING_TYPE_TO_IDX: dict[str, int] = {
    "residential": 0, "commercial": 1, "industrial": 2, "public": 3,
}
_ERA_TO_IDX: dict[str, int] = {
    "pre-1980": 0, "1980-2000": 1, "2001-2015": 2, "post-2015": 3,
}

# ============================================================================
# 蓄冷生成常量（2026-08-12 spec §3.2）——资格类型 + 面积阈值 + 容量/功率公式
# ============================================================================
_COOLING_STORAGE_TYPES: frozenset[str] = frozenset(
    {"commercial", "public", "industrial"}
)
_COLD_STORAGE_AREA_THRESHOLD_M2: float = 10_000.0
_COLD_STORAGE_K: float = 0.3          # 容量 = k × 峰值冷负荷 × 等效满负荷小时数
_COLD_STORAGE_EFLH_H: float = 10.0    # 等效满负荷小时数（商业空调日等效满负荷 8-12h）
_COLD_STORAGE_CHARGE_H: float = 8.0   # 充冷窗口 → 功率
_COLD_STORAGE_RTE: float = 0.85
_COOLING_LOAD_DENSITY_BY_TYPE: dict[str, float] = {
    "commercial": 60.0, "public": 55.0, "industrial": 70.0,
}  # 峰值冷负荷密度 [W/m²]（数据中心归 industrial，内热最高）

# ============================================================================
# Stage 4 land_use_raster → building_type mapping (procedural-city path)
# ============================================================================
# The Stage 4 SLEUTH CA (:func:`composer.procedural_city.zoning.generate_landuse_zoning`)
# emits an ``int8`` raster with the encoding :data:`LAND_USE_WATER` (0),
# :data:`LAND_USE_RESIDENTIAL` (1), :data:`LAND_USE_COMMERCIAL` (2),
# :data:`LAND_USE_INDUSTRIAL` (3), :data:`LAND_USE_NO_DATA` (−1 ≡ 255).
# :data:`LAND_USE_MAP` translates the three urban codes to ``building_type``
# strings; water and nodata are excluded (building falls back to CNKI-weighted
# random in that case).  There is no ``public`` class in the raster — public
# buildings are created by reassigning a fraction of residential/commercial
# parcels (see :func:`assign_building_types_from_raster`).

LAND_USE_WATER: int = 0
LAND_USE_RESIDENTIAL: int = 1
LAND_USE_COMMERCIAL: int = 2
LAND_USE_INDUSTRIAL: int = 3
LAND_USE_NO_DATA = np.int8(-1)  # int8 bit-pattern of 255 (0xFF); see zoning.py

LAND_USE_MAP: dict[int, str] = {
    LAND_USE_RESIDENTIAL: "residential",
    LAND_USE_COMMERCIAL: "commercial",
    LAND_USE_INDUSTRIAL: "industrial",
}

# Fraction of residential/commercial parcels reassigned to "public".
_PUBLIC_REASSIGN_FRACTION: float = 0.10


# ============================================================================
# Internal helpers
# ============================================================================


def _zone_group(climate_zone: str) -> str:
    """Extract the numeric zone group from a GB 50736 climate sub-zone.

    ``"1A"`` → ``"1"``, ``"3B"`` → ``"3"``, ``"2"`` → ``"2"``.
    """
    return climate_zone[0]


def _classify_landuse(tag: object) -> str | None:
    """Map an OSM ``landuse=*`` tag to a canonical land-use category.

    Returns
    -------
    str or None
        One of ``"residential"``, ``"commercial"``, ``"industrial"``, or
        ``None`` for skipped / unrecognised tags (farmland, construction, …).
    """
    if not isinstance(tag, str):
        return None
    t = tag.strip().lower()
    if t.startswith("farm"):
        return None
    if t == "retail":
        return "commercial"
    if t in ("residential", "commercial", "industrial"):
        return t
    return None


def _get_era_distribution(zone_group: str, is_residential: bool) -> dict[str, float]:
    """Return era probability distribution for *zone_group* and use category.

    Falls back: ``(zone, "residential"/"non-residential")`` →
    ``(zone, "all")`` → uniform 25 % per era.
    """
    type_cat = "residential" if is_residential else "non-residential"
    key = (zone_group, type_cat)
    if key in ERA_DEFAULTS:
        return ERA_DEFAULTS[key]
    key_all = (zone_group, "all")
    if key_all in ERA_DEFAULTS:
        return ERA_DEFAULTS[key_all]
    return dict.fromkeys(ERA_BINS, 0.25)


def _resolve_gb50736_zone(climate_zone: str) -> str:
    """Resolve *climate_zone* to a concrete key present in ``GB50736_TABLE``.

    Tries direct lookup first, then prefix-match (e.g. ``"3"`` matches
    ``"3A"``), then falls back to ``"2"``.
    """
    if climate_zone in GB50736_TABLE:
        return climate_zone
    matching = sorted(k for k in GB50736_TABLE if k.startswith(climate_zone))
    if matching:
        return matching[0]
    if "2" in GB50736_TABLE:
        return "2"
    return next(iter(GB50736_TABLE.keys()))


def _parse_osm_numeric(value: object) -> float | None:
    """Safely parse an OSM tag value to float; return ``None`` on failure.

    Strips trailing ``"m"`` (metre) suffix and whitespace.
    """
    if value is None:
        return None
    if isinstance(value, (int, float)):
        fv = float(value)
        return fv if np.isfinite(fv) else None
    if isinstance(value, str):
        s = value.strip().rstrip("mM").strip()
        try:
            fv = float(s)
            return fv if np.isfinite(fv) else None
        except ValueError:
            return None
    return None


def _compute_far(demographics: Demographics) -> float | None:
    """City-average Floor Area Ratio from demographic data.

    FAR = gross floor area / built-up land area.
    Returns ``None`` when built_up_area data is insufficient.

    Prefers heating_area-derived estimates (CNKI statistical data) when
    available; falls back to tier-based defaults for cities where only
    built_up_area is known.
    """
    built_up = demographics.built_up_area_km2
    if built_up is None or built_up <= 0:
        return None

    heating = demographics.heating_area_10k_m2
    if heating is not None and heating > 0:
        # Estimate total floor area from heating area.
        # NET_TO_GROSS_FACTOR (0.8) converts heated → total built area.
        # This slightly overestimates FAR for cities with low heating
        # coverage (< 80 %), but stays closer to the statistical truth
        # than tier-based heuristics.  Clamped to physically plausible
        # Chinese city range [0.3, 3.0].
        total_floor_m2 = (heating * 10_000.0) / NET_TO_GROSS_FACTOR
        built_up_m2 = built_up * 1_000_000.0
        far = total_floor_m2 / built_up_m2
        return float(np.clip(far, 0.3, 3.0))

    # Tier-based default FAR (Chinese city planning norms):
    #   >500 km2 → tier 1 → FAR 1.5
    #   200-500 → tier 2 → FAR 1.2
    #   50-200 → tier 3 → FAR 1.0
    #   <50 → tier 4 → FAR 0.7
    if built_up >= 500:
        return 1.5
    elif built_up >= 200:
        return 1.2
    elif built_up >= 50:
        return 1.0
    else:
        return 0.7


def _cnki_type_weights(demographics: Demographics) -> dict[str, float]:
    """Derive building-type sampling weights from CNKI demographic data.

    Uses residential vs. public heating area to set residential weight;
    splits the non-residential remainder among commercial / industrial / public.
    Falls back to a national prior when data is missing.
    """
    res = demographics.heating_area_residential_10k_m2 or 0.0
    pub = demographics.heating_area_public_10k_m2 or 0.0
    total = res + pub
    if total > 0:
        res_w = res / total
        non_w = pub / total
        return {
            "residential": res_w,
            "commercial": non_w * 0.40,
            "industrial": non_w * 0.20,
            "public": non_w * 0.40,
        }
    # National prior — residential-dominant Chinese urban stock
    return {"residential": 0.60, "commercial": 0.20, "industrial": 0.05, "public": 0.15}


def _infer_building_type(
    row: pd.Series,
    landuse_category: str | None,
    cnki_weights: dict[str, float],
    types_list: list[str],
    rng: np.random.Generator,
) -> str:
    """Infer building type for a single OSM building row.

    Precedence (highest → lowest):

    1. ``building=*`` tag via :data:`OSM_TAG_TO_BUILDING_TYPE`
    2. Hint tags (``amenity`` in :data:`PUBLIC_AMENITY_TAGS` → public,
       ``shop`` → commercial)
    3. Land-use polygon type the centroid falls within
    4. CNKI-weighted random draw from *types_list*
    """
    # 1. Direct building tag
    building_tag = row.get("building")
    if isinstance(building_tag, str):
        btype = OSM_TAG_TO_BUILDING_TYPE.get(building_tag.strip().lower())
        if btype is not None:
            return btype

    # 2. Hint tags
    amenity = row.get("amenity")
    if isinstance(amenity, str) and amenity.strip().lower() in PUBLIC_AMENITY_TAGS:
        return "public"

    shop = row.get("shop")
    if isinstance(shop, str):
        return "commercial"

    # 3. Land-use polygon
    if landuse_category is not None:
        mapped = _classify_landuse(landuse_category)
        if mapped is not None:
            return mapped

    # 4. CNKI-weighted random
    w = np.array([max(cnki_weights.get(t, 0.0), 1e-9) for t in types_list], dtype=float)
    w /= w.sum()
    return str(rng.choice(types_list, p=w))


def _estimate_n_floors(
    row: pd.Series,
    far: float | None,
    rng: np.random.Generator,
) -> int:
    """Estimate the number of storeys for one building.

    1. ``building:levels`` tag (direct)
    2. ``height`` tag → height / 3.0
    3. Poisson(FAR / coverage_ratio) when demographic-derived FAR is available
    4. Uniform integer fallback [1, 6]
    """
    # OSM building:levels (capped at 50)
    levels = _parse_osm_numeric(row.get("building_levels"))
    if levels is not None and levels >= 1:
        return min(int(round(levels)), 50)

    # OSM height → floors ≈ height / 3.0 m per storey (capped at 50)
    height = _parse_osm_numeric(row.get("height"))
    if height is not None and height > 0:
        return min(max(1, int(round(height / 3.0))), 50)

    # Poisson(FAR / coverage_ratio)
    if far is not None and far > 0:
        mean_floors = max(far / DEFAULT_COVERAGE_RATIO, 0.5)
        return max(1, int(rng.poisson(mean_floors)))

    # Fallback: 从 default_building.yaml 读取高度范围
    _bldg_defaults = _load_building_defaults()
    _h = _bldg_defaults["height_fallback"]
    return int(rng.integers(_h["min_floors"], _h["max_floors"] + 1))


def _lookup_envelope(
    climate_zone: str,
    era: str,
    building_type: str,
    rng: np.random.Generator,
) -> dict[str, float]:
    """Look up GB 50736 envelope parameters; apply ±10 % uniform noise; clamp.

    Returns
    -------
    dict
        Keys ``U_wall``, ``U_roof``, ``SHGC``, ``ACH``.
    """
    gb_zone = _resolve_gb50736_zone(climate_zone)
    table = GB50736_TABLE.get(gb_zone, {})
    era_table = table.get(era, {})
    params = era_table.get(building_type)

    if params is None:
        # Fallback: search any era for this building type
        for e in ERA_BINS:
            e_tbl = table.get(e, {})
            if building_type in e_tbl:
                params = e_tbl[building_type]
                break

    if params is None:
        # Hard fallback: 从 default_building.yaml 读取默认热工参数
        _bldg_defaults = _load_building_defaults()
        params = dict(_bldg_defaults["thermal_params"])

    result: dict[str, float] = {}
    for key in ("U_wall", "U_roof", "SHGC", "ACH"):
        base = float(params.get(key, 0.5))
        noise = 1.0 + rng.uniform(-0.10, 0.10)
        result[key] = base * noise

    # Clamp to physically plausible ranges
    result["SHGC"] = float(np.clip(result["SHGC"], 0.1, 0.9))
    result["ACH"] = float(np.clip(result["ACH"], 0.1, 3.0))

    return result


def _sample_in_hull(
    hull: BaseGeometry,
    n: int,
    rng: np.random.Generator,
) -> list[tuple[float, float]]:
    """Rejection-sample *n* points uniformly within a shapely polygon.

    Falls back to bounding-box sampling if the hull is too narrow for
    efficient rejection.
    """
    if hull is None or hull.is_empty or n <= 0:
        return []
    minx, miny, maxx, maxy = hull.bounds
    if minx == maxx or miny == maxy:
        # Degenerate hull — just return the same point n times
        return [(minx, miny)] * n

    points: list[tuple[float, float]] = []
    max_attempts = n * 200
    attempts = 0
    while len(points) < n and attempts < max_attempts:
        pt = Point(rng.uniform(minx, maxx), rng.uniform(miny, maxy))
        if hull.contains(pt) or hull.touches(pt):
            points.append((pt.x, pt.y))
        attempts += 1

    # Fill remainder with random bbox points
    while len(points) < n:
        points.append((rng.uniform(minx, maxx), rng.uniform(miny, maxy)))

    return points


def _compute_heated_coverage(
    demographics: Demographics,
    total_non_industrial_floor_m2: float,
) -> float:
    """Fraction of non-industrial floor area served by district heating.

    Clamped to [0, 1]; defaults to 0.80 when demographic data is absent.
    """
    heating = demographics.heating_area_10k_m2
    if heating is None or total_non_industrial_floor_m2 <= 0:
        return 0.80
    coverage = (heating * 10_000.0) / total_non_industrial_floor_m2
    return float(np.clip(coverage, 0.0, 1.0))


def _cold_storage_fields_for(row: dict[str, str | float]) -> dict[str, object]:
    """资格判定 + 容量/功率生成（2026-08-12 spec §3.2）。

    资格：building_type ∈ {commercial, public, industrial} 且
    floor_area_m2 ≥ _COLD_STORAGE_AREA_THRESHOLD_M2。
    容量：k × 峰值冷负荷 × 等效满负荷小时数——峰值冷负荷 = 面积 × 冷负荷
    密度 / 1e6（MW，spec §3.2 修正：原 ×24h 与 §1.3 量化估算差 2.4×）。
    功率：容量 / 充冷窗口。rte 固定 0.85；cop 预留 None（电驱扩展）。
    无蓄冷建筑 4 字段全 None（None 语义，同 tn_C 惯例）。
    """
    bt = str(row.get("building_type", "residential"))
    area = float(row.get("floor_area_m2", 0.0) or 0.0)
    if bt not in _COOLING_STORAGE_TYPES or area < _COLD_STORAGE_AREA_THRESHOLD_M2:
        return dict.fromkeys(
            (
                "cold_storage_capacity_MWh", "cold_storage_power_MW",
                "cold_storage_rte", "cold_storage_cop",
            ),
            None,
        )
    density = _COOLING_LOAD_DENSITY_BY_TYPE.get(
        bt, _COOLING_LOAD_DENSITY_BY_TYPE["commercial"]
    )
    peak_mw = area * density / 1e6
    cap = _COLD_STORAGE_K * peak_mw * _COLD_STORAGE_EFLH_H
    return {
        "cold_storage_capacity_MWh": round(cap, 3),
        "cold_storage_power_MW": round(cap / _COLD_STORAGE_CHARGE_H, 3),
        "cold_storage_rte": _COLD_STORAGE_RTE,
        "cold_storage_cop": None,  # 电驱扩展预留
    }


# ============================================================================
# Public API
# ============================================================================


def assign_building_types_from_raster(
    land_use_raster: np.ndarray,
    centroid_lons: np.ndarray,
    centroid_lats: np.ndarray,
    transform: Affine,
    rng: np.random.Generator,
    *,
    public_reassign_fraction: float = _PUBLIC_REASSIGN_FRACTION,
) -> list[str]:
    """Map a Stage 4 ``land_use_raster`` to a ``building_type`` per building.

    For each building centroid, looks up the raster cell, maps the integer
    code through :data:`LAND_USE_MAP`, and returns the resulting
    ``building_type`` list (suitable for passing to
    :func:`generate_buildings` as ``pre_sampled_types``).

    * **Water** (0) and **nodata** (−1/255) cells are excluded — the
      building falls back to a uniform random draw over the three base types
      (such cells should not host buildings in a well-formed procedural
      city, but the fallback keeps the pipeline robust).
    * **Public** buildings do not exist in the raster: a fraction
      ``public_reassign_fraction`` of the resulting residential/commercial
      parcels are reassigned to ``"public"`` (option a).

    Parameters
    ----------
    land_use_raster : np.ndarray
        Stage 4 output raster ``(H, W)`` ``int8`` with encoding
        ``0=water, 1=residential, 2=commercial, 3=industrial, -1=nodata``.
    centroid_lons, centroid_lats : np.ndarray
        Building centroid coordinates [degrees], shape ``(n,)``.
    transform : affine.Affine
        Pixel→world affine transform (rasterio style).  Inverted to map
        centroids → pixel indices.
    rng : np.random.Generator
        RNG for the public reassignment and water/nodata fallback.
    public_reassign_fraction : float
        Fraction of residential/commercial parcels reassigned to ``"public"``.
        Default :data:`_PUBLIC_REASSIGN_FRACTION` (10 %).

    Returns
    -------
    list[str]
        ``building_type`` string per building, shape ``(n,)``.
    """
    n = len(centroid_lons)
    if n == 0:
        return []

    # Centroids (lon, lat) → pixel indices (col, row) via inverse transform.
    # Floor (not round): pixel *i* spans the half-open interval
    # ``[origin + i*px, origin + (i+1)*px)``, so the containing pixel is
    # ``floor((world - origin) / px)`` — the standard raster lookup.
    inv = ~transform
    cols, rows = inv * (centroid_lons, centroid_lats)
    cols_i = np.floor(cols).astype(int)
    rows_i = np.floor(rows).astype(int)

    h, w = land_use_raster.shape
    in_bounds = (rows_i >= 0) & (rows_i < h) & (cols_i >= 0) & (cols_i < w)

    # Raw raster value per building (0 if out of bounds → water fallback).
    raw = np.zeros(n, dtype=np.int8)
    if in_bounds.any():
        raw[in_bounds] = land_use_raster[rows_i[in_bounds], cols_i[in_bounds]]

    base_types = list(LAND_USE_MAP.values())  # [residential, commercial, industrial]
    types: list[str] = []
    for i in range(n):
        mapped = LAND_USE_MAP.get(int(raw[i]))
        if mapped is None:
            # Water (0), nodata (-1), or out-of-bounds → random base type.
            types.append(str(rng.choice(base_types)))
        else:
            types.append(mapped)

    # Reassign a fraction of residential/commercial → public.
    res_com_idx = [
        j for j, t in enumerate(types) if t in ("residential", "commercial")
    ]
    if res_com_idx and public_reassign_fraction > 0.0:
        n_public = int(round(len(res_com_idx) * public_reassign_fraction))
        if n_public > 0:
            chosen = rng.choice(res_com_idx, size=n_public, replace=False)
            for j in chosen:
                types[j] = "public"

    return types


def generate_buildings(
    buildings_gdf: gpd.GeoDataFrame,
    landuse_gdf: gpd.GeoDataFrame,
    demographics: Demographics,
    climate_zone: str,
    rng: np.random.Generator | None = None,
    *,
    using_gba: bool = False,
    osm_buildings_gdf: gpd.GeoDataFrame | None = None,
    pre_sampled_types: list[str] | None = None,
    land_use_raster: np.ndarray | None = None,
    raster_transform: Affine | None = None,
) -> gpd.GeoDataFrame:
    """Generate enriched building stock via the 6-step composer pipeline.

    Parameters
    ----------
    buildings_gdf : GeoDataFrame
        Raw OSM buildings from :func:`composer.osm_reader.read_city`.
    landuse_gdf : GeoDataFrame
        Raw OSM land-use polygons from :func:`composer.osm_reader.read_city`.
    demographics : Demographics
        City-level demographic and heating statistics from
        :func:`composer.demography.extract_demographics`.
    climate_zone : str
        GB 50736 climate sub-zone, e.g. ``"2"`` for Cold, ``"3A"`` for HSCW.
    rng : np.random.Generator or None
        Seeded NumPy generator for reproducibility; a fresh ``default_rng()``
        is created when ``None`` is passed.
    using_gba : bool
        If ``True``, buildings come from GBA (near-complete coverage,
        pre-populated ``n_floors`` and ``height_m``).  Poisson random floors
        are skipped for buildings with valid ``n_floors``, and synthetic
        infill is disabled.
    osm_buildings_gdf : GeoDataFrame or None
        OSM buildings with ``building`` and ``osm_id`` columns, used for
        tag transfer to GBA buildings via spatial join (Step 1.5).
        Only meaningful when ``using_gba=True``.
    pre_sampled_types : list of str or None
        Pre-sampled building types (one per row in *buildings_gdf*).  When
        provided, tag inference is skipped entirely and these types are
        used directly.  Used by the virtual-city generator to honour the
        configured ``building_type_mix``.
    land_use_raster : np.ndarray or None
        Stage 4 procedural ``land_use_raster`` ``(H, W)`` ``int8`` (encoding
        ``0=water, 1=residential, 2=commercial, 3=industrial, -1=nodata``).
        When provided, building types are sampled from the raster via
        :func:`assign_building_types_from_raster` and *pre_sampled_types*
        is derived from it (overriding any value passed in).  Water (0) and
        nodata (−1) cells fall back to a random base type; ~10 % of the
        residential/commercial parcels are reassigned to ``"public"``.
        Requires *raster_transform*.
    raster_transform : affine.Affine or None
        Pixel→world affine transform for *land_use_raster* (rasterio style).
        Required when *land_use_raster* is provided; maps building centroids
        to raster pixel indices.

    Returns
    -------
    GeoDataFrame
        Enriched buildings with columns matching :class:`BuildingRecord`.
        Each row is one building; the ``geometry`` column holds the OSM
        footprint polygon (``None`` for synthetic-infill buildings).

    Notes
    -----
    The pipeline steps are executed in order:

    1. **ERA_BY_LANDUSE** — classify land-use polygons; assign construction
       eras via :data:`ERA_DEFAULTS`; spatial join building centroids into
       land-use polygons to inherit eras.  Skipped entirely for the
       procedural-city path (no land-use polygons) — eras are assigned
       independently in Step 4.
    1.5. **OSM_TAG_TRANSFER** (GBA path only) — spatial join (KDTree, 50 m
       radius) GBA building centroids to OSM building centroids; transfer
       ``building=*`` → ``building_type`` for matched buildings.
    2. **TAG_INFERENCE** — determine *building_type* via tag precedence
       (OSM tag > hint tags > land-use polygon > CNKI-weighted random);
       for GBA path, transferred OSM tags take highest priority, then
       land-use polygon, then CNKI-weighted random.
    3. **FLOOR_ESTIMATION** — if ``using_gba=True`` and the building has a
       valid ``n_floors`` value, trust it as-is; otherwise fall back to OSM
       tags / demographic FAR / Poisson.  Compute *floor_area_m2*.
    4. **ENVELOPE_LOOKUP** — independently assign eras for unmatched
       buildings; look up envelope U-values, SHGC, ACH from
       :data:`GB50736_TABLE` with ±10 % noise; clamp SHGC and ACH.
    5. **SYNTHETIC_INFILL** — skipped entirely when ``using_gba=True``
       (GBA has near-complete building coverage).  When using OSM, synthetic
       buildings are generated within the convex hull of existing centroids
       if the OSM count is below the demographic estimate.
    6. **BUILDING_THERMAL_ATTRS** — per-building thermal / terminal / DHW /
       schedule / hydraulics parameters (2026-08-10 spec): terminal type
       (weighted sample per building type), design supply/return temps by
       energy level, radiator exponent, radiant reduction, indoor design
       temp, thermal mass, internal gains, ventilation ratio, DHW presence /
       persons / unit demand / storage, schedule type + seed, connection
       type, indoor pressure drop, design flow, existing/planned flag,
       metering & thermostat.  Static parameters are stored as values;
       time-varying curves are stored as seeds.
    """
    # ---- Seed -----------------------------------------------------------------
    if rng is None:
        rng = np.random.default_rng()

    zone_grp = _zone_group(climate_zone)
    far = _compute_far(demographics)
    cnki_weights = _cnki_type_weights(demographics)
    _types = ["residential", "commercial", "industrial", "public"]
    # Pre-compute normalised weight array for batch rng.choice calls
    cnki_weight_array = np.array(
        [max(cnki_weights.get(t, 0.0), 1e-9) for t in _types], dtype=float
    )
    cnki_weight_array /= cnki_weight_array.sum()
    cnki_weight_list = cnki_weight_array.tolist()

    n_osm = len(buildings_gdf)

    # ---- Procedural-city raster → pre_sampled_types ----------------------
    # When a Stage 4 land_use_raster is provided, building types are sampled
    # from it (LAND_USE_MAP + public reassignment).  This overrides any
    # pre_sampled_types passed in and bypasses tag inference in Step 2.
    if land_use_raster is not None:
        if raster_transform is None:
            raise ValueError(
                "raster_transform is required when land_use_raster is provided"
            )
        if n_osm > 0:
            pre_sampled_types = assign_building_types_from_raster(
                land_use_raster,
                buildings_gdf["centroid_lon"].to_numpy(),
                buildings_gdf["centroid_lat"].to_numpy(),
                raster_transform,
                rng,
            )

    # ---- Carry-forward columns from input (vectorized pandas access) ----------
    # Column-presence flags: synthetic infill later appends None placeholders to
    # the gba/height lists, so truthiness of the final list is NOT a valid
    # signal for "input had this column" (see assembly below).
    _has_gba_id_col = False
    _has_height_m_col = False
    _has_height_var_col = False
    if n_osm > 0:
        gdf = buildings_gdf

        if "osm_id" in gdf.columns:
            _oid_arr = gdf["osm_id"].values
            osm_ids: list[int | None] = [
                int(v) if pd.notna(v) else None for v in _oid_arr
            ]
        else:
            osm_ids = [None] * n_osm

        centroid_lons: list[float] = gdf["centroid_lon"].astype(float).tolist()
        centroid_lats: list[float] = gdf["centroid_lat"].astype(float).tolist()
        footprint_areas: list[float] = (
            gdf["footprint_area_m2"].fillna(0.0).astype(float).tolist()
        )
        geometries: list[object] = list(gdf.geometry)

        # Preserve GBA columns when present (None for synthetic infill later)
        gba_ids: list[str | None] = []
        height_m_vals: list[float | None] = []
        height_var_vals: list[float | None] = []
        if "gba_id" in gdf.columns:
            _has_gba_id_col = True
            _gid_arr = gdf["gba_id"].values
            gba_ids = [str(v) if pd.notna(v) else None for v in _gid_arr]
        if "height_m" in gdf.columns:
            _has_height_m_col = True
            _hm_arr = gdf["height_m"].values
            height_m_vals = [float(v) if pd.notna(v) else None for v in _hm_arr]
        if "height_var" in gdf.columns:
            _has_height_var_col = True
            _hv_arr = gdf["height_var"].values
            height_var_vals = [float(v) if pd.notna(v) else None for v in _hv_arr]
    else:
        osm_ids = []
        centroid_lons = []
        centroid_lats = []
        footprint_areas = []
        geometries = []
        gba_ids = []
        height_m_vals = []
        height_var_vals = []

    # ---- Source tracking for output ------------------------------------------
    if pre_sampled_types is not None:
        # Virtual city path: pre-sampled types, no GBA columns
        source_list: list[str] = ["virtual"] * n_osm
    elif using_gba:
        source_list = ["gba"] * n_osm
    else:
        source_list = ["osm"] * n_osm

    # ========================================================================
    # Step 1 — ERA_BY_LANDUSE
    # ========================================================================
    # era_by_idx[i] = era string or None (for independent assignment in Step 4)
    # lu_type_by_idx[i] = landuse category string or None
    era_by_idx: dict[int, str | None] = {}
    lu_type_by_idx: dict[int, str | None] = {}

    if n_osm > 0 and len(landuse_gdf) > 0 and "landuse" in landuse_gdf.columns:
        lu = landuse_gdf.copy()
        lu["_lu_cat"] = lu["landuse"].apply(_classify_landuse)
        lu_valid = lu[lu["_lu_cat"].notna()].copy()

        if len(lu_valid) > 0:
            # Determine era category (residential / non-residential)
            lu_valid["_era_cat"] = lu_valid["_lu_cat"].apply(
                lambda c: "residential" if c == "residential" else "non-residential"
            )

            # Vectorized era assignment — one batch rng.choice per category
            lu_valid["_assigned_era"] = None

            for era_cat, is_res in [("residential", True), ("non-residential", False)]:
                mask = lu_valid["_era_cat"] == era_cat
                n_mask = mask.sum()
                if n_mask > 0:
                    dist = _get_era_distribution(zone_grp, is_res)
                    e_list = list(dist.keys())
                    probs = np.array([dist[e] for e in e_list], dtype=float)
                    probs /= probs.sum()
                    lu_valid.loc[mask, "_assigned_era"] = rng.choice(
                        e_list, size=n_mask, p=probs
                    )

            # Spatial join: building centroids → landuse polygons
            bld_pts = gpd.GeoDataFrame(
                {"_idx": list(range(n_osm))},
                geometry=[
                    Point(float(lon), float(lat))
                    for lon, lat in zip(
                        buildings_gdf["centroid_lon"],
                        buildings_gdf["centroid_lat"],
                        strict=True,
                    )
                ],
                crs="EPSG:4326",
            )

            joined = gpd.sjoin(
                bld_pts,
                lu_valid[["geometry", "_assigned_era", "_lu_cat"]],
                how="left",
                predicate="within",
            )

            # Deduplicate: keep first land-use polygon match per building
            joined = joined.sort_values("_idx").drop_duplicates(
                subset="_idx", keep="first"
            )

            for _, jrow in joined.iterrows():
                idx = int(jrow["_idx"])
                era_val = jrow.get("_assigned_era")
                lu_val = jrow.get("_lu_cat")
                if pd.notna(era_val):
                    era_by_idx[idx] = str(era_val)
                if pd.notna(lu_val):
                    lu_type_by_idx[idx] = str(lu_val)

    # ========================================================================
    # Step 1.5 — OSM_TAG_TRANSFER (GBA path only)
    # ========================================================================
    transfer_type: list[str | None] = [None] * n_osm

    if using_gba and osm_buildings_gdf is not None and len(osm_buildings_gdf) > 0:
        # Filter OSM buildings with known building=* tags
        osm_tagged = osm_buildings_gdf[
            osm_buildings_gdf["building"].apply(
                lambda t: isinstance(t, str)
                and t.strip().lower() in OSM_TAG_TO_BUILDING_TYPE
            )
        ].copy()

        if len(osm_tagged) > 0:
            osm_pts = np.column_stack(
                [
                    osm_tagged["centroid_lon"].astype(float),
                    osm_tagged["centroid_lat"].astype(float),
                ]
            )
            gba_pts = np.column_stack(
                [np.array(centroid_lons), np.array(centroid_lats)]
            )
            tree = cKDTree(osm_pts)
            distances, indices = tree.query(gba_pts, k=1)

            # 50 m threshold (convert to degrees at mid latitude)
            mid_lat = float(np.mean(centroid_lats))
            threshold_deg = 50.0 / (111320.0 * np.cos(np.radians(mid_lat)))

            matched = distances < threshold_deg

            for i in range(n_osm):
                if matched[i]:
                    osm_row = osm_tagged.iloc[indices[i]]
                    tag = str(osm_row["building"]).strip().lower()
                    btype = OSM_TAG_TO_BUILDING_TYPE.get(tag)
                    if btype:
                        transfer_type[i] = btype
                        osm_ids[i] = int(osm_row["osm_id"])
                        source_list[i] = "osm_transfer"

            n_matched = sum(1 for t in transfer_type if t is not None)
            print(
                f"  OSM tag transfer: {n_matched:,}/{n_osm:,} "
                f"({n_matched / n_osm * 100:.1f}%)",
                file=sys.stderr,
            )

    # ========================================================================
    # Step 2 — TAG_INFERENCE
    # ========================================================================
    building_types: list[str] = []

    if pre_sampled_types is not None:
        # Virtual city path: types are pre-sampled, skip inference
        building_types = list(pre_sampled_types)
    elif using_gba:
        # GBA buildings have no OSM tags → start with CNKI-weighted random,
        # then override with transferred OSM tags (highest priority),
        # then override with land-use polygon classification where no OSM
        # transfer is available.
        building_types = rng.choice(_types, size=n_osm, p=cnki_weight_list).tolist()
        # Override with transferred OSM tags (highest priority)
        for i in range(n_osm):
            transferred_tag = transfer_type[i]
            if transferred_tag is not None:
                building_types[i] = transferred_tag
        # Override with land-use polygon type (where available and no OSM transfer)
        for i, lu_cat in lu_type_by_idx.items():
            if lu_cat is not None and transfer_type[i] is None:
                building_types[i] = lu_cat
    else:
        # OSM path — per-building tag inference (needs row-level tag access)
        for i in range(n_osm):
            row = buildings_gdf.iloc[i]
            lu_cat = lu_type_by_idx.get(i)
            bt = _infer_building_type(row, lu_cat, cnki_weights, _types, rng)
            building_types.append(bt)

    # ========================================================================
    # Step 3 — FLOOR_ESTIMATION
    # ========================================================================
    n_floors_list: list[int] = []
    floor_area_list: list[float] = []

    if using_gba and pre_sampled_types is None:
        # GBA: n_floors is pre-populated from ML height — clip to [1, 50]
        # Virtual cities (pre_sampled_types set) have no GBA columns —
        # fall through to the OSM-style per-building estimation below.
        n_floors_arr = buildings_gdf["n_floors"].fillna(0).astype(float).to_numpy()
        has_floors = n_floors_arr > 0
        n_floors_arr_final = np.ones(n_osm, dtype=int)
        n_floors_arr_final[has_floors] = np.clip(
            np.round(n_floors_arr[has_floors]).astype(int), 1, 50
        )

        # Buildings without ML height → Poisson fallback (same logic as
        # _estimate_n_floors for GBA buildings that lack OSM tags)
        needs_floors = ~has_floors
        if needs_floors.sum() > 0:
            if far is not None and far > 0:
                mean_floors = max(far / DEFAULT_COVERAGE_RATIO, 0.5)
                n_floors_arr_final[needs_floors] = np.maximum(
                    1, rng.poisson(mean_floors, size=needs_floors.sum())
                ).astype(int)
            else:
                n_floors_arr_final[needs_floors] = rng.integers(
                    1, 7, size=needs_floors.sum()
                )

        n_floors_list = n_floors_arr_final.tolist()
        foot_arr = np.array(footprint_areas)
        floor_area_list = np.maximum(
            foot_arr * n_floors_arr_final * NET_TO_GROSS_FACTOR, 1.0
        ).tolist()
    else:
        # OSM path — per-building estimation with tag lookups
        for i in range(n_osm):
            row = buildings_gdf.iloc[i]
            n_floors_val = row.get("n_floors")
            if pd.notna(n_floors_val) and n_floors_val > 0:
                nf = min(int(n_floors_val), 50)
            else:
                nf = _estimate_n_floors(row, far, rng)
            n_floors_list.append(nf)
            foot = footprint_areas[i]
            fa = foot * nf * NET_TO_GROSS_FACTOR
            floor_area_list.append(max(fa, 1.0))

    # ========================================================================
    # Step 4 — ENVELOPE_LOOKUP (vectorized)
    # ========================================================================
    building_types_arr = np.array(building_types, dtype=str)

    # ---- 4a. Collect eras; batch-assign for buildings without landuse era ----
    era_arr = np.array([era_by_idx.get(i) for i in range(n_osm)], dtype=object)
    # dtype=bool 显式指定——空输入时 np.array([]) 默认为 float64，与 bool 掩码
    # 做 & 会抛 TypeError
    needs_era = np.array([e is None for e in era_arr], dtype=bool)

    for bt in _types:
        mask = needs_era & (building_types_arr == bt)
        n_mask = mask.sum()
        if n_mask > 0:
            dist = _get_era_distribution(zone_grp, bt == "residential")
            e_list = list(dist.keys())
            probs = np.array([dist[e] for e in e_list], dtype=float)
            probs /= probs.sum()
            era_arr[mask] = rng.choice(e_list, size=n_mask, p=probs)

    eras: list[str] = era_arr.tolist()

    # ---- 4b. Vectorized GB 50736 envelope lookup with ±10 % uniform noise ----
    gb_zone = _resolve_gb50736_zone(climate_zone)
    table = GB50736_TABLE.get(gb_zone, {})
    _fallback_params = {"U_wall": 0.60, "U_roof": 0.45, "SHGC": 0.50, "ACH": 0.80}

    u_wall_arr = np.zeros(n_osm, dtype=float)
    u_roof_arr = np.zeros(n_osm, dtype=float)
    shgc_arr = np.zeros(n_osm, dtype=float)
    ach_arr = np.zeros(n_osm, dtype=float)

    for bt in _types:
        for era in ERA_BINS:
            mask = (building_types_arr == bt) & (era_arr == era)
            n_mask = mask.sum()
            if n_mask == 0:
                continue

            # Look up GB 50736 base values (same fallback logic as
            # _lookup_envelope)
            era_table = table.get(era, {})
            params = era_table.get(bt)
            if params is None:
                for e in ERA_BINS:
                    e_tbl = table.get(e, {})
                    if bt in e_tbl:
                        params = e_tbl[bt]
                        break
            if params is None:
                params = _fallback_params

            # Apply independent ±10 % uniform noise per parameter per building
            u_wall_arr[mask] = float(params["U_wall"]) * rng.uniform(
                0.90, 1.10, size=n_mask
            )
            u_roof_arr[mask] = float(params["U_roof"]) * rng.uniform(
                0.90, 1.10, size=n_mask
            )
            shgc_arr[mask] = float(params["SHGC"]) * rng.uniform(
                0.90, 1.10, size=n_mask
            )
            ach_arr[mask] = float(params["ACH"]) * rng.uniform(
                0.90, 1.10, size=n_mask
            )

    # ---- 4c. Clamp to physically plausible ranges ---------------------------
    shgc_arr = np.clip(shgc_arr, 0.1, 0.9)
    ach_arr = np.clip(ach_arr, 0.1, 3.0)

    u_wall_vals: list[float] = u_wall_arr.tolist()
    u_roof_vals: list[float] = u_roof_arr.tolist()
    shgc_vals: list[float] = shgc_arr.tolist()
    ach_vals: list[float] = ach_arr.tolist()

    # ========================================================================
    # Step 5 — SYNTHETIC_INFILL
    # ========================================================================
    # GBA has near-complete building coverage — skip synthetic infill entirely.
    # OSM fallback: infill when building count is clearly too low for the city.
    if using_gba:
        shortfall = 0
    else:
        built_up = demographics.built_up_area_km2
        if built_up is not None and built_up > 0 and n_osm > 0:
            built_up_m2 = built_up * 1_000_000.0
            coverage = 0.25
            avg_footprint_m2 = 1500.0
            estimated_n = int(built_up_m2 * coverage / avg_footprint_m2)
            # Cap synthetic fill at 3× OSM count (don't go crazy)
            estimated_n = min(estimated_n, n_osm * 3)
        else:
            estimated_n = n_osm
        shortfall = max(0, estimated_n - n_osm)

    if shortfall > 0 and n_osm > 0:
        # Convex hull of existing building centroids
        pts = [Point(lon, lat) for lon, lat in zip(centroid_lons, centroid_lats, strict=True)]
        hull = MultiPoint(pts).convex_hull
        synthetic_pts = _sample_in_hull(hull, shortfall, rng)

        for slon, slat in synthetic_pts:
            osm_ids.append(None)
            centroid_lons.append(slon)
            centroid_lats.append(slat)
            geometries.append(None)

            # Synthetic buildings have no GBA attributes
            gba_ids.append(None)
            height_m_vals.append(None)
            height_var_vals.append(None)
            source_list.append("synthetic")

            # Building type — CNKI-weighted random (reuse pre-computed weights)
            stype = str(rng.choice(_types, p=cnki_weight_list))
            building_types.append(stype)

            # Era — independent assignment
            is_res = stype == "residential"
            dist = _get_era_distribution(zone_grp, is_res)
            e_list = list(dist.keys())
            e_probs = np.array([dist[e] for e in e_list], dtype=float)
            e_probs /= e_probs.sum()
            sera = str(rng.choice(e_list, p=e_probs))
            eras.append(sera)

            # Floors (capped at 50)
            if far is not None and far > 0:
                mean_floors = max(far / DEFAULT_COVERAGE_RATIO, 0.5)
                snf = min(max(1, int(rng.poisson(mean_floors))), 50)
            else:
                snf = int(rng.integers(1, 7))
            n_floors_list.append(snf)

            # Footprint & floor area
            sfoot = max(
                DEFAULT_AVG_BUILDING_AREA_M2 / (snf * NET_TO_GROSS_FACTOR),
                10.0,
            )
            footprint_areas.append(sfoot)
            sfa = sfoot * snf * NET_TO_GROSS_FACTOR
            floor_area_list.append(max(sfa, 1.0))

            # Envelope
            senv = _lookup_envelope(climate_zone, sera, stype, rng)
            u_wall_vals.append(senv["U_wall"])
            u_roof_vals.append(senv["U_roof"])
            shgc_vals.append(senv["SHGC"])
            ach_vals.append(senv["ACH"])

    # ========================================================================
    # Step 6 — BUILDING_THERMAL_ATTRS（2026-08-10 spec）
    # 静态参数存值；时变曲线存 seed。主要向量化：6a 按类型分组批量采样 +
    # 查表去重，6g design_temps 去重解析 + rng 批量调用（6c/6e/6f/6h 的
    # 逐行 rng 亦改为批量调用）。rng 调用顺序是确定性契约的一部分——
    # 同 seed 两次运行逐列一致（与旧实现的调用序列不同属预期，spec §5 已声明）。
    # ========================================================================
    total_n = len(building_types)
    bt_arr = np.array(building_types, dtype=str)

    # ---- 6a. 末端类型（按建筑类型分组批量采样；组内顺序与行序对齐）----
    terminal_types = [""] * total_n
    design_temps = [""] * total_n
    radiator_bs = [0.0] * total_n
    radiant_reductions = [1.0] * total_n
    for bt in _types:
        idxs = np.flatnonzero(bt_arr == bt)
        if len(idxs) == 0:
            continue
        weights = TERMINAL_TYPE_WEIGHTS[bt]
        t_list = list(weights.keys())
        t_probs = np.array([weights[t] for t in t_list], dtype=float)
        t_probs /= t_probs.sum()
        chosen = rng.choice(t_list, size=len(idxs), p=t_probs)
        for j, t in zip(idxs.tolist(), chosen, strict=True):
            cfg = TERMINAL_DEFAULTS[str(t)]
            level = ERA_TO_ENERGY_LEVEL.get(str(eras[j]), "no_retrofit")
            by_era = cast(dict[str, str], cfg["supply_return_by_era"])  # object → dict cast
            terminal_types[j] = str(t)
            design_temps[j] = str(by_era[level])
            radiator_bs[j] = float(cast(float, cfg["b"]))
            radiant_reductions[j] = float(cast(float, cfg["radiant_reduction"]))

    # ---- 6b. 室内设计温度（严寒寒冷 18~24 / 夏热冬冷 16~22，类型级 + 微扰）----
    tn_base: dict[str, float] = {
        "residential": 20.0, "commercial": 20.0, "public": 20.0, "industrial": 16.0,
    }
    tn_vals = np.array([tn_base[bt] for bt in building_types], dtype=float)
    tn_vals = tn_vals + rng.uniform(-0.5, 0.5, size=total_n)
    tn_vals = np.clip(tn_vals, 16.0, 24.0)

    # ---- 6c. 热容（类型×年代查表 + ±10%）与内热（类型级 + ±15%）----
    gains_base: dict[str, float] = {
        "residential": 3.5, "commercial": 12.0, "public": 10.0, "industrial": 25.0,
    }
    mass_base: dict[str, float] = {
        "residential": 100.0, "commercial": 80.0, "public": 80.0, "industrial": 120.0,
    }
    era_mass_factor: dict[str, float] = {
        "pre-1980": 1.25, "1980-2000": 1.10, "2001-2015": 1.0, "post-2015": 0.85,
    }
    mass_base_arr = np.array([mass_base[bt] for bt in building_types], dtype=float)
    era_mass_factor_arr = np.array(
        [era_mass_factor.get(str(e), 1.0) for e in eras], dtype=float
    )
    # 保持 np 数组——输出字典处统一 .tolist()（与旧结构一致）
    thermal_mass_vals = (
        mass_base_arr * era_mass_factor_arr * rng.uniform(0.9, 1.1, size=total_n)
    )
    gains_base_arr = np.array([gains_base[bt] for bt in building_types], dtype=float)
    internal_gains_vals = gains_base_arr * rng.uniform(0.85, 1.15, size=total_n)

    # ---- 6d. 通风系数（公共/商业 0.3~0.5；住宅/工业 0）----
    vent_vals = np.zeros(total_n, dtype=float)
    vent_mask = (bt_arr == "public") | (bt_arr == "commercial")
    vent_vals[vent_mask] = rng.uniform(0.3, 0.5, size=int(vent_mask.sum()))

    # ---- 6e. 热水供应（§6.1 式 6-5 + 附录 6-2）----
    has_dhw_vals = bt_arr != "industrial"
    persons_vals = np.maximum(
        1,
        (
            np.array(floor_area_list, dtype=float)
            / np.array([AREA_PER_PERSON_M2[bt] for bt in building_types], dtype=float)
        ).astype(int),
    ).tolist()
    dhw_unit_vals = [0.0] * total_n
    for bt in _types:
        idxs = np.flatnonzero(has_dhw_vals & (bt_arr == bt))
        if len(idxs) == 0:
            continue
        lo, hi = DHW_UNIT_RANGES_L_PER_PERSON_DAY[bt]
        for j, v in zip(idxs.tolist(), rng.uniform(lo, hi, size=len(idxs)), strict=True):
            dhw_unit_vals[j] = float(v)
    # 工业无 DHW（has_dhw=False）——不采样储水箱；30% 概率仅对 has_dhw 建筑生效
    dhw_storage_vals = [
        bool(rng.random() < 0.3) if has_dhw_vals[i] else False
        for i in range(total_n)
    ]

    # ---- 6f. 时段需求（schedule_type + seed）----
    schedule_types: list[str] = []
    schedule_seeds = rng.integers(0, 2**31, size=total_n).tolist()
    for i in range(total_n):
        bt = building_types[i]
        st = SCHEDULE_TYPE_BY_BUILDING_TYPE[bt]
        if bt == "public":
            # 按 OSM amenity 提示标签细分（school/office/其余 public_24h）
            hint = buildings_gdf.iloc[i].get("amenity") if i < n_osm else None
            if isinstance(hint, str):
                st = AMENITY_TO_SCHEDULE.get(hint.strip().lower(), st)
        schedule_types.append(st)

    # ---- 6g. 水力学入口（§4/9-10 章）：design_temps 去重解析一次；rng 向量化 ----
    unique_temps = sorted(set(design_temps))
    temp_pairs = {t: parse_design_temps(t) for t in unique_temps}
    conn_pool_direct = np.array(["direct", "water_ejector"])
    conn_pool_floor = np.array(["mixing_pump", "indirect"])
    floor_mask = np.array([t == "floor_heating" for t in terminal_types], dtype=bool)
    industrial_mask = bt_arr == "industrial"
    other_mask = ~(floor_mask | industrial_mask)
    conn_choices = np.full(total_n, "direct", dtype="<U16")
    n_floor = int(floor_mask.sum())
    n_other = int(other_mask.sum())
    if n_floor > 0:
        conn_choices[floor_mask] = rng.choice(conn_pool_floor, size=n_floor, p=[0.6, 0.4])
    if n_other > 0:
        conn_choices[other_mask] = rng.choice(conn_pool_direct, size=n_other, p=[0.7, 0.3])
    connection_types = conn_choices.tolist()
    indirect_mask = conn_choices == "indirect"
    # np.where 先求值两个分支——rng.uniform 调用次数固定为 2 次 size=total_n，确定性成立
    base_drop = np.where(indirect_mask, rng.uniform(20.0, 50.0, size=total_n),
                         rng.uniform(10.0, 20.0, size=total_n))
    pressure_drops = (base_drop * 1.10).tolist()

    era_lvls = np.array([ERA_TO_ENERGY_LEVEL.get(str(e), "no_retrofit") for e in eras])
    qf_arr = np.array(
        [QF_BY_TYPE_W_PER_M2[bt][lvl]
         for bt, lvl in zip(building_types, era_lvls, strict=True)],
        dtype=float,
    )
    q_design_kw = qf_arr * np.array(floor_area_list, dtype=float) / 1000.0
    if total_n > 0:
        dts = np.array([temp_pairs[t] for t in design_temps])
        design_flows = (0.86 * q_design_kw / (dts[:, 0] - dts[:, 1])).tolist()
    else:
        design_flows = []

    # ---- 6h. 场景/策略标志 ----
    existing_vals: list[str] = [
        "existing" if src in ("gba", "osm", "osm_transfer") else "planned"
        for src in source_list
    ]
    metering_vals = (rng.random(size=total_n) < 0.4).tolist()

    # ========================================================================
    # HEATED FRACTION (vectorized)
    # ========================================================================
    total_n = len(building_types)
    types_arr = np.array(building_types, dtype=str)
    non_ind_mask = types_arr != "industrial"
    # Vectorized dot product for non-industrial floor area summation
    non_ind_floor_m2 = float(np.dot(non_ind_mask, floor_area_list))
    heated_coverage = _compute_heated_coverage(demographics, non_ind_floor_m2)

    is_heated_arr = np.zeros(total_n, dtype=bool)
    n_non_ind = non_ind_mask.sum()
    if n_non_ind > 0:
        is_heated_arr[non_ind_mask] = rng.random(size=n_non_ind) < heated_coverage
    is_heated_list: list[bool] = is_heated_arr.tolist()

    # ---- 蓄冷（2026-08-12 spec §3.2：资格 + 容量/功率；确定性，无 rng）----
    cold_storage_rows = [
        _cold_storage_fields_for({"building_type": bt, "floor_area_m2": fa})
        for bt, fa in zip(building_types, floor_area_list, strict=True)
    ]

    # ========================================================================
    # Assemble output GeoDataFrame
    # ========================================================================
    data: dict[str, object] = {
        "building_id": list(range(total_n)),
        "building_type": building_types,
        "era": eras,
        "floor_area_m2": floor_area_list,
        "footprint_area_m2": footprint_areas,
        "n_floors": n_floors_list,
        "U_wall_W_per_m2K": u_wall_vals,
        "U_roof_W_per_m2K": u_roof_vals,
        "SHGC": shgc_vals,
        "ACH": ach_vals,
        "climate_zone": [climate_zone] * total_n,
        "centroid_lon": centroid_lons,
        "centroid_lat": centroid_lats,
        "is_heated": is_heated_list,
        "source": source_list,
        "osm_id": osm_ids,
        "building_type_idx": [
            _BUILDING_TYPE_TO_IDX.get(t, 0)
            for t in building_types
        ],
        "era_idx": [
            _ERA_TO_IDX.get(e, 0)
            for e in eras
        ],
        # ---- 2026-08-10 spec 新增列 ----
        "terminal_type": terminal_types,
        "design_supply_return_C": design_temps,
        "radiator_exp_b": radiator_bs,
        "system_layout": ["double_pipe"] * total_n,
        "radiant_reduction": radiant_reductions,
        "tn_C": tn_vals.tolist(),
        "tn_range_C": [2.0] * total_n,
        "thermal_mass_kJ_per_m2K": thermal_mass_vals.tolist(),
        "internal_gains_W_per_m2": internal_gains_vals.tolist(),
        "ventilation_ratio": vent_vals.tolist(),
        "has_dhw": has_dhw_vals.tolist(),
        "persons": persons_vals,
        "dhw_unit_L_per_person_day": dhw_unit_vals,
        "dhw_storage": dhw_storage_vals,
        "schedule_type": schedule_types,
        "schedule_seed": schedule_seeds,
        "connection_type": connection_types,
        "indoor_pressure_drop_kPa": pressure_drops,
        "design_flow_t_per_h": design_flows,
        "existing_or_planned": existing_vals,
        "metering_and_thermostat": metering_vals,
        # ---- 2026-08-12 spec：蓄冷（无蓄冷建筑全 None）----
        "cold_storage_capacity_MWh": [
            r["cold_storage_capacity_MWh"] for r in cold_storage_rows
        ],
        "cold_storage_power_MW": [
            r["cold_storage_power_MW"] for r in cold_storage_rows
        ],
        "cold_storage_rte": [r["cold_storage_rte"] for r in cold_storage_rows],
        "cold_storage_cop": [r["cold_storage_cop"] for r in cold_storage_rows],
    }

    # Preserve GBA columns when present in the input (flag-based, not
    # truthiness-based — synthetic infill appends None placeholders that would
    # otherwise make the final list truthy for inputs without these columns)
    if _has_gba_id_col:
        data["gba_id"] = gba_ids
    if _has_height_m_col:
        data["height_m"] = height_m_vals
    if _has_height_var_col:
        data["height_var"] = height_var_vals

    geom_series = gpd.GeoSeries(geometries, crs="EPSG:4326")

    if total_n > 0:
        result = gpd.GeoDataFrame(data, geometry=geom_series, crs="EPSG:4326")
    else:
        # Empty case — still need the right columns and CRS
        result = gpd.GeoDataFrame(
            {**data, "geometry": geom_series},
            crs="EPSG:4326",
        )

    return result


def consolidate_small_buildings(
    gdf: gpd.GeoDataFrame,
    *,
    filter_floor_m2: float = 3.0,
    merge_floor_m2: float = 10.0,
    aspect_ratio_max: float = 6.0,
) -> gpd.GeoDataFrame:
    """Consolidate degenerate building footprints (filter noise, merge small/skinny).

    2026-08-15 制冷闭环验收根因清洗：GBA 测绘数据含病态建筑——极小 footprint
    （<3 m² 测绘噪声）与高宽比超标"柱子"（如 0.4 m²×20 m，"太阳炉"），sim 侧
    热容 c_air = footprint×height×ρcp ≈ 1 kJ/K → 对任何冷量分派极端响应
    （zone 0 过冷 6.85°C → MPC fallback）。从源头（composer）清洗规则：

    - ``footprint_area_m2`` 缺失/NaN 的行不动；
    - footprint < ``filter_floor_m2``（默认 3 m²）→ 删除（测绘噪声，负荷可忽略）；
    - footprint < ``merge_floor_m2``（默认 10 m²）或 height/√footprint
      > ``aspect_ratio_max``（默认 6）→ 并入最近主建筑（shapely union，
      不相交时 MultiPolygon，面积守恒、热容随体积正常化）；height 缺失或 ≤0
      不判高宽比病态；
    - 合并时 ``floor_area_m2`` 累加、``footprint_area_m2`` 按 union 几何 geodesic
      重算、``centroid_lon/centroid_lat`` 取 union 质心、高度保持主建筑值。

    最近匹配：质心（``centroid_lon/centroid_lat`` 列，缺失回退
    ``geometry.centroid``）投影到 UTM（复用
    :func:`composer.zone_partition._project_to_utm`，内部经 ``_infer_utm_crs``
    推断 UTM 带），scipy :class:`scipy.spatial.cKDTree` 找每个候选的最近主建筑。

    不修改传入 *gdf*（返回新 GeoDataFrame，用 ``.copy()``）；无候选或
    无主建筑时原样返回副本。

    Parameters
    ----------
    gdf : GeoDataFrame
        含 ``footprint_area_m2`` 列的建筑 GeoDataFrame（EPSG:4326）；
        ``height_m`` / ``centroid_lon`` / ``centroid_lat`` 列可选。
    filter_floor_m2 : float
        footprint 低于此值直接删除（测绘噪声）。
    merge_floor_m2 : float
        footprint 低于此值的建筑并入最近主建筑。
    aspect_ratio_max : float
        height/√footprint 超过此值的建筑并入最近主建筑。

    Returns
    -------
    GeoDataFrame
        清洗后的新 GeoDataFrame：噪声行删除、候选行并入主建筑（主建筑
        geometry/floor_area/footprint/centroid 更新），其余行原样。
    """
    if len(gdf) == 0 or "footprint_area_m2" not in gdf.columns:
        return gdf.copy()

    foot = pd.to_numeric(gdf["footprint_area_m2"], errors="coerce").to_numpy(
        dtype=float
    )
    valid = np.isfinite(foot)

    # 过滤：footprint 低于阈值的测绘噪声（缺失/NaN 行不动）
    noise = valid & (foot < filter_floor_m2)

    # 候选：小 footprint 或高宽比病态（height 缺失/≤0 不算）
    skinny = np.zeros(len(gdf), dtype=bool)
    if "height_m" in gdf.columns:
        height = pd.to_numeric(gdf["height_m"], errors="coerce").to_numpy(dtype=float)
        h_valid = valid & np.isfinite(height) & (height > 0.0)
        skinny = h_valid & (height / np.sqrt(foot) > aspect_ratio_max)
    small = valid & (foot < merge_floor_m2)
    candidates = valid & (small | skinny) & ~noise

    mains = valid & ~noise & ~candidates
    if not candidates.any() or not mains.any():
        return gdf.copy()

    # 质心：优先 centroid_lon/centroid_lat 列，缺失回退 geometry.centroid
    if "centroid_lon" in gdf.columns and "centroid_lat" in gdf.columns:
        clon = pd.to_numeric(gdf["centroid_lon"], errors="coerce").to_numpy(dtype=float)
        clat = pd.to_numeric(gdf["centroid_lat"], errors="coerce").to_numpy(dtype=float)
        centroid_ok = np.isfinite(clon) & np.isfinite(clat)
    else:
        clon = np.full(len(gdf), np.nan, dtype=float)
        clat = np.full(len(gdf), np.nan, dtype=float)
        centroid_ok = np.zeros(len(gdf), dtype=bool)
    missing_centroid = ~centroid_ok
    if missing_centroid.any():
        cents = gdf.geometry.centroid
        clon[missing_centroid] = np.array(
            [float(c.x) for c in cents.iloc[missing_centroid]], dtype=float
        )
        clat[missing_centroid] = np.array(
            [float(c.y) for c in cents.iloc[missing_centroid]], dtype=float
        )
        centroid_ok = centroid_ok | np.isfinite(clon) & np.isfinite(clat)

    main_pos = np.flatnonzero(mains & centroid_ok)
    cand_pos = np.flatnonzero(candidates & centroid_ok)
    if len(main_pos) == 0 or len(cand_pos) == 0:
        return gdf.copy()

    # UTM 投影 + cKDTree 最近主建筑匹配
    mx, my = _project_to_utm(clon[main_pos], clat[main_pos])
    cx, cy = _project_to_utm(clon[cand_pos], clat[cand_pos])
    tree = cKDTree(np.column_stack([mx, my]))
    _, idx = tree.query(np.column_stack([cx, cy]), k=1)
    idx = np.atleast_1d(idx)  # cKDTree k=1 返回 1D 索引（sklearn 为 (n, 1)）

    # 合并累加：主建筑行位置 → (部件几何列表, floor_area 总量)
    geoms = list(gdf.geometry)
    floors = (
        pd.to_numeric(gdf["floor_area_m2"], errors="coerce")
        .fillna(0.0)
        .to_numpy(dtype=float)
        if "floor_area_m2" in gdf.columns
        else np.zeros(len(gdf), dtype=float)
    )
    logger.info(
        "consolidate: %d noise, %d merge candidates, %d main buildings",
        int(noise.sum()), int(candidates.sum()), int(mains.sum()),
    )
    merged: dict[int, tuple[list[BaseGeometry], float]] = {}
    for c, k in zip(cand_pos, idx, strict=True):
        if (c + 1) % 100_000 == 0:
            logger.info("consolidate: matched %d/%d candidates", c + 1, len(cand_pos))
        m = int(main_pos[k])
        if m in merged:
            parts, floor_total = merged[m]
            parts.append(geoms[c])
            merged[m] = (parts, floor_total + float(floors[c]))
        else:
            merged[m] = ([geoms[m], geoms[c]], float(floors[m] + floors[c]))

    out = gdf.copy()
    for n_m, (m, (parts, floor_total)) in enumerate(merged.items()):
        if (n_m + 1) % 10_000 == 0:
            logger.info("consolidate: merged %d/%d mains", n_m + 1, len(merged))
        union_geom = unary_union(parts)
        out.at[m, "geometry"] = union_geom
        if "floor_area_m2" in gdf.columns:
            out.at[m, "floor_area_m2"] = floor_total
        out.at[m, "footprint_area_m2"] = _geodesic_area_m2(union_geom)
        centroid = union_geom.centroid
        out.at[m, "centroid_lon"] = float(centroid.x)
        out.at[m, "centroid_lat"] = float(centroid.y)

    drop = noise | candidates
    return out.loc[~drop].reset_index(drop=True)
