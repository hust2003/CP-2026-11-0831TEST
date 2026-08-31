"""Stage 5: CGA Shape-style building placement with terrain adaptation.

Implements a simplified `CGA Shape`_ grammar (Müller et al. 2006, SIGGRAPH) for
procedural building generation.  A **Shape** is a tuple ``(scope, geometry)``;
the grammar derives buildings from parcel lots via Split / Repeat-Split /
Component-split operations until terminal shapes (floors, façades, roofs,
foundations) remain.

Pipeline (per building)
------------------------
Lot (parcel polygon from Stage 3)
  └─ Split("vertical", ratios=[1.0])  → extrude to box (footprint × height)
       └─ ComponentSplit(front, side, top, bottom)
            ├─ front/side → Repeat-Split("horizontal", floor_height) → floor bands
            │    └─ each floor band → Split("vertical", [0.3, 0.4, 0.3])
            │         → window + wall + window
            ├─ top → Substitute("roof", roof_type)
            └─ bottom → foundation (stepped if slope > threshold)

Output
------
``buildings_raw`` GeoDataFrame — schema-identical to
``virtual_city.py`` output, with **extra derived columns** (floor_count,
height_m, roof_type, glazing_ratio, foundation_type, n_floors,
street_facing) that map onto Tier-1 thermal params.

Land-use encoding
-----------------
The Stage 4 ``land_use_raster`` uses the encoding confirmed in
:mod:`~composer.procedural_city.zoning` and
:mod:`~composer.building_factory`::

    0  → water   (excluded — no buildings on water)
    1  → residential
    2  → commercial
    3  → industrial
    255 / -1 → nodata  (excluded)

``"public"`` buildings do not exist in the raster; they are created by
reassigning a configurable fraction of residential/commercial parcels
(:data:`_PUBLIC_REASSIGN_FRACTION`, default 10 %).

Unit notes
----------
* ``slope_map`` raster is in **radians** (see
  :func:`~composer.procedural_city.terrain.compute_slope_map`); the
  ``slope_threshold_deg`` config is in **degrees** — Stage 5 converts.
* Length quantities in :class:`~composer.procedural_city.config.ProceduralCityConfig`
  are in **meters**; conversion to pixels/degrees happens at the call site.

References
----------
* Stage 5-6 spec: ``docs/superpowers/specs/2026-08-25-procedural-city-stages-5-6.md``
* Müller et al., "Procedural Modeling of Buildings", SIGGRAPH 2006.

Dependencies
------------
numpy, scipy, shapely, geopandas, pyproj (via roads._geodesic_area_m2).
"""

from __future__ import annotations

import math
from collections import namedtuple
from dataclasses import dataclass, field
from typing import Any

import geopandas as gpd
import numpy as np
from affine import Affine
from scipy.spatial import cKDTree
from shapely.geometry import Point, Polygon

from composer.procedural_city.config import ProceduralCityConfig, ProceduralCityData

# ============================================================================
# Land-use encoding (confirmed — see zoning.py + building_factory.py)
# ============================================================================

LAND_USE_WATER: int = 0
LAND_USE_RESIDENTIAL: int = 1
LAND_USE_COMMERCIAL: int = 2
LAND_USE_INDUSTRIAL: int = 3
LAND_USE_NO_DATA = np.int8(-1)  # int8 bit-pattern of 255 (0xFF)

#: int (raster) → building_type (str).  Water (0) and nodata (255/-1) are
#: excluded — they have no mapping and must not host buildings.
LAND_USE_MAP: dict[int, str] = {
    LAND_USE_RESIDENTIAL: "residential",
    LAND_USE_COMMERCIAL: "commercial",
    LAND_USE_INDUSTRIAL: "industrial",
}

#: Fraction of residential/commercial parcels reassigned to "public".
_PUBLIC_REASSIGN_FRACTION: float = 0.10

# Valid building_type strings (building_factory._types).
_BUILDING_TYPES: tuple[str, ...] = ("residential", "commercial", "industrial", "public")

# Roof-type vocabulary (Table D).
_ROOF_FLAT: str = "flat"
_ROOF_GABLE: str = "gable"
_ROOF_HIP: str = "hip"
_ROOF_SETBACK_TOWER: str = "setback_tower"
ROOF_TYPES: tuple[str, ...] = (_ROOF_FLAT, _ROOF_GABLE, _ROOF_HIP, _ROOF_SETBACK_TOWER)

# Foundation types.
_FOUNDATION_SLAB: str = "slab"
_FOUNDATION_STEPPED: str = "stepped"


# ============================================================================
# Lightweight parcel/segment wrappers (when callers pass raw geometry)
# ============================================================================

#: Minimal parcel view used by the placement algorithm.
#: ``centroid`` is ``(lon, lat)`` in EPSG:4326.
Parcel = namedtuple(
    "Parcel",
    ["polygon", "land_use", "area_m2", "centroid"],
)

#: Minimal road-segment view for road-snap / street-facing classification.
#: Coordinates are ``(lon, lat)`` in EPSG:4326.
RoadSegment = namedtuple(
    "RoadSegment",
    ["x0", "y0", "x1", "y1", "road_class", "width"],
)


# ============================================================================
# Style table — per-land-use CGA parameters (spec §2.6 Tables A, B, D, H)
# ============================================================================


@dataclass
class StyleTable:
    """Per-land-use style parameters driving CGA derivation.

    Encapsulates all tunable aesthetic/geometric parameters keyed by
    land-use category.  Sampled once per city, applied to all buildings.
    Defaults mirror spec §2.6 Tables A, B, D, H.

    Attributes
    ----------
    floor_height_mean : dict[str, float]
        Mean floor-to-floor height [m] per building_type.
    floor_height_std : dict[str, float]
        Std of floor height [m] per building_type.
    setback_front_m, setback_side_m : float
        Street-facing / side-rear building setback [m] (global scalar
        override; per-land-use refinement lives in the config).
    setback_std_m : float
        Per-building setback variation [m].
    roof_probs : dict[str, dict[str, dict[str, float]]]
        ``{land_use: {height_bucket: {roof_type: prob}}}``.  Height
        buckets are ``"<12"``, ``"12-30"``, ``">30"`` (residential) etc.
    wwr_street, wwr_courtyard : dict[str, float]
        Base window-to-wall ratio for street / courtyard façades.
    wwr_std : float
        Per-building WWR variation.
    height_lognormal : dict[str, tuple[float, float]]
        ``(mu, sigma)`` of the underlying normal, keyed by land_use.
        Mean height ≈ ``exp(mu + sigma²/2)``.
    height_max_m : dict[str, float]
        Absolute height cap [m] per land_use.
    slope_threshold_deg : float
        Stepped-foundation slope threshold [°].
    step_height_m : float
        Step height for stepped foundations [m].
    road_snap_radius_m : float
        Road-snap search radius [m].
    min_river_distance_m : float
        Minimum distance from water [m].
    """

    floor_height_mean: dict[str, float] = field(default_factory=lambda: {
        "residential": 2.8,
        "commercial": 3.5,
        "industrial": 4.0,
        "public": 3.2,
    })
    floor_height_std: dict[str, float] = field(default_factory=lambda: {
        "residential": 0.3,
        "commercial": 0.5,
        "industrial": 0.8,
        "public": 0.4,
    })
    setback_front_m: float = 3.0
    setback_side_m: float = 1.5
    setback_std_m: float = 1.0

    # roof_probs[land_use][height_bucket][roof_type] = probability
    roof_probs: dict[str, dict[str, dict[str, float]]] = field(default_factory=lambda: {
        "residential": {
            "<12": {_ROOF_FLAT: 0.2, _ROOF_GABLE: 0.5, _ROOF_HIP: 0.3, _ROOF_SETBACK_TOWER: 0.0},
            "12-30": {_ROOF_FLAT: 0.4, _ROOF_GABLE: 0.3, _ROOF_HIP: 0.2, _ROOF_SETBACK_TOWER: 0.1},
            ">30": {_ROOF_FLAT: 0.6, _ROOF_GABLE: 0.1, _ROOF_HIP: 0.1, _ROOF_SETBACK_TOWER: 0.2},
        },
        "commercial": {
            "<15": {_ROOF_FLAT: 0.7, _ROOF_GABLE: 0.1, _ROOF_HIP: 0.2, _ROOF_SETBACK_TOWER: 0.0},
            "15-50": {_ROOF_FLAT: 0.8, _ROOF_GABLE: 0.0, _ROOF_HIP: 0.1, _ROOF_SETBACK_TOWER: 0.1},
            ">50": {_ROOF_FLAT: 0.7, _ROOF_GABLE: 0.0, _ROOF_HIP: 0.0, _ROOF_SETBACK_TOWER: 0.3},
        },
        "industrial": {
            "any": {_ROOF_FLAT: 0.9, _ROOF_GABLE: 0.05, _ROOF_HIP: 0.05, _ROOF_SETBACK_TOWER: 0.0},
        },
        "public": {
            "<15": {_ROOF_FLAT: 0.5, _ROOF_GABLE: 0.2, _ROOF_HIP: 0.3, _ROOF_SETBACK_TOWER: 0.0},
            "15-40": {_ROOF_FLAT: 0.6, _ROOF_GABLE: 0.1, _ROOF_HIP: 0.2, _ROOF_SETBACK_TOWER: 0.1},
            ">40": {_ROOF_FLAT: 0.5, _ROOF_GABLE: 0.0, _ROOF_HIP: 0.2, _ROOF_SETBACK_TOWER: 0.3},
        },
    })

    wwr_street: dict[str, float] = field(default_factory=lambda: {
        "residential": 0.35,
        "commercial": 0.55,
        "industrial": 0.30,
        "public": 0.45,
    })
    wwr_courtyard: dict[str, float] = field(default_factory=lambda: {
        "residential": 0.20,
        "commercial": 0.35,
        "industrial": 0.15,
        "public": 0.25,
    })
    wwr_std: float = 0.05

    # (mu, sigma) of underlying normal, keyed by land_use (Table B "medium").
    height_lognormal: dict[str, tuple[float, float]] = field(default_factory=lambda: {
        "residential": (3.4, 0.5),
        "commercial": (4.0, 0.7),
        "industrial": (3.0, 0.4),
        "public": (3.8, 0.6),
    })
    height_max_m: dict[str, float] = field(default_factory=lambda: {
        "residential": 120.0,
        "commercial": 200.0,
        "industrial": 60.0,
        "public": 150.0,
    })

    slope_threshold_deg: float = 8.0
    step_height_m: float = 1.5
    road_snap_radius_m: float = 80.0
    min_river_distance_m: float = 30.0


# ============================================================================
# Internal helpers
# ============================================================================


def _sample_raster_bilinear(
    lon: float,
    lat: float,
    raster: np.ndarray,
    transform: Affine,
) -> float:
    """Bilinear interpolation sample of a raster at world coordinates.

    Wrapper around :func:`~composer.procedural_city.terrain.sample_raster_at`
    with an out-of-bounds sentinel (``NaN``).

    Parameters
    ----------
    lon, lat : float
        World coordinates (EPSG:4326).
    raster : np.ndarray
        2D raster array ``(H, W)``.
    transform : affine.Affine
        Pixel→world affine transform.

    Returns
    -------
    float
        Interpolated value, or ``NaN`` if out of bounds.
    """
    h, w = raster.shape
    col, row = ~transform * (lon, lat)
    if col < 0 or col >= w - 1 or row < 0 or row >= h - 1:
        return float("nan")
    c0, r0 = int(col), int(row)
    c1, r1 = c0 + 1, r0 + 1
    dc, dr = col - c0, row - r0
    return float(
        raster[r0, c0] * (1 - dc) * (1 - dr)
        + raster[r0, c1] * dc * (1 - dr)
        + raster[r1, c0] * (1 - dc) * dr
        + raster[r1, c1] * dc * dr
    )


def _sample_raster_nearest(
    lon: float,
    lat: float,
    raster: np.ndarray,
    transform: Affine,
) -> float:
    """Nearest-neighbour sample of a raster at world coordinates.

    Used for categorical rasters (land_use) where interpolation is
    meaningless.  Out-of-bounds returns ``NaN``.

    Parameters
    ----------
    lon, lat : float
        World coordinates (EPSG:4326).
    raster : np.ndarray
        2D raster array ``(H, W)``.
    transform : affine.Affine
        Pixel→world affine transform.

    Returns
    -------
    float
        Nearest-cell value, or ``NaN`` if out of bounds.
    """
    h, w = raster.shape
    col, row = ~transform * (lon, lat)
    c = int(round(col))
    r = int(round(row))
    if c < 0 or c >= w or r < 0 or r >= h:
        return float("nan")
    return float(raster[r, c])


def _geodesic_area_m2(polygon: Polygon) -> float:
    """Compute the geodesic area of a polygon on the WGS84 ellipsoid.

    Delegates to :func:`~composer.procedural_city.roads._geodesic_area_m2`
    when available (avoids duplicating the pyproj import); falls back to
    an equal-area approximation otherwise.

    Parameters
    ----------
    polygon : shapely.geometry.Polygon
        Polygon in EPSG:4326 (lon/lat).

    Returns
    -------
    float
        Absolute geodesic area [m²].
    """
    try:
        from composer.procedural_city.roads import _geodesic_area_m2 as _roads_area

        return _roads_area(polygon)
    except ImportError:
        # Fallback: equal-area approximation via pyproj.
        from pyproj import Geod

        geod = Geod(ellps="WGS84")
        area, _ = geod.geometry_area_perimeter(polygon)
        return abs(float(area))


def _sample_height(
    style: StyleTable,
    building_type: str,
    rng: np.random.Generator,
    config: ProceduralCityConfig,
) -> float:
    """Sample a building height from the lognormal model (Table H).

    ``height ~ LogNormal(mu, sigma)``, clipped to
    ``[2 * floor_height_mean, height_max_m]``, with per-building Gaussian
    micro-variation.

    Parameters
    ----------
    style : StyleTable
        Style table (carries ``height_lognormal``, ``height_max_m``).
    building_type : str
        Land-use category.
    rng : np.random.Generator
        RNG.
    config : ProceduralCityConfig
        Config (carries ``height_noise_std_m``, ``min_floor_height_m``,
        ``max_floor_height_m``).

    Returns
    -------
    float
        Sampled height [m], ≥ ``2 * floor_height_mean``.
    """
    mu, sigma = style.height_lognormal.get(
        building_type, (3.4, 0.5)
    )
    height = rng.lognormal(mu, sigma)
    floor_mean = style.floor_height_mean.get(building_type, 3.0)
    h_max = style.height_max_m.get(building_type, 120.0)
    height = float(np.clip(height, 2.0 * floor_mean, h_max))
    # Per-building micro-variation.
    height += float(rng.normal(0.0, config.height_noise_std_m))
    return max(height, 2.0 * floor_mean)


def _classify_height_bucket(building_type: str, height: float) -> str:
    """Return the height bucket label for roof-type sampling (Table D).

    Parameters
    ----------
    building_type : str
        Land-use category.
    height : float
        Building height [m].

    Returns
    -------
    str
        Bucket label (``"<12"``, ``"12-30"``, ``">30"``, etc., or
        ``"any"`` for industrial).
    """
    if building_type == "industrial":
        return "any"
    if building_type == "commercial":
        if height < 15.0:
            return "<15"
        if height <= 50.0:
            return "15-50"
        return ">50"
    if building_type == "public":
        if height < 15.0:
            return "<15"
        if height <= 40.0:
            return "15-40"
        return ">40"
    # residential (default)
    if height < 12.0:
        return "<12"
    if height <= 30.0:
        return "12-30"
    return ">30"


def _sample_roof_type(
    style: StyleTable,
    building_type: str,
    height: float,
    rng: np.random.Generator,
) -> str:
    """Sample a roof type from P(roof | land_use, height_bucket) (Table D).

    Parameters
    ----------
    style : StyleTable
        Style table (carries ``roof_probs``).
    building_type : str
        Land-use category.
    height : float
        Building height [m].
    rng : np.random.Generator
        RNG.

    Returns
    -------
    str
        One of :data:`ROOF_TYPES`.
    """
    bucket = _classify_height_bucket(building_type, height)
    probs_map = style.roof_probs.get(building_type, style.roof_probs["residential"])
    probs = probs_map.get(bucket, probs_map.get("any"))
    if probs is None:
        return _ROOF_FLAT
    types = list(probs.keys())
    p = np.array([max(float(t), 1e-12) for t in probs.values()], dtype=float)
    p /= p.sum()
    return str(rng.choice(types, p=p))


def _sample_wwr(
    style: StyleTable,
    building_type: str,
    street_facing: bool,
    rng: np.random.Generator,
) -> float:
    """Sample the window-to-wall ratio for a façade (Table A).

    Street-facing façades use ``wwr_street``; courtyard/rear façades use
    ``wwr_courtyard``.  Per-building Gaussian variation is added and the
    result clipped to ``[0.05, 0.95]``.

    Parameters
    ----------
    style : StyleTable
        Style table.
    building_type : str
        Land-use category.
    street_facing : bool
        Whether the façade faces a street.
    rng : np.random.Generator
        RNG.

    Returns
    -------
    float
        Window-to-wall ratio (area-weighted), clipped to ``[0.05, 0.95]``.
    """
    base = (
        style.wwr_street.get(building_type, 0.35)
        if street_facing
        else style.wwr_courtyard.get(building_type, 0.20)
    )
    wwr = base + float(rng.normal(0.0, style.wwr_std))
    return float(np.clip(wwr, 0.05, 0.95))


def _apply_setback(
    polygon: Polygon,
    setback_front_m: float,
    setback_side_m: float,
    centroid_lat: float,
) -> Polygon:
    """Inset a parcel polygon by the building setback (CGA extrude base).

    Setback is defined in metres; we convert to degrees at the parcel
    latitude (1° lat ≈ 111 320 m; 1° lon ≈ 111 320·cos(lat) m) and
    apply a uniform negative buffer as a tractable approximation to a
    directional (front vs side) inset.

    Parameters
    ----------
    polygon : shapely.geometry.Polygon
        Parcel polygon (EPSG:4326).
    setback_front_m, setback_side_m : float
        Street-facing and side/rear setback [m].
    centroid_lat : float
        Parcel centroid latitude [deg] (for the metre→degree conversion).

    Returns
    -------
    shapely.geometry.Polygon
        Inset polygon (building footprint).  May be empty if the parcel
        is smaller than the setback.
    """
    # Average setback as a uniform inset (directional inset on irregular
    # parcels is fragile; uniform buffer is the robust CGA approximation).
    avg_setback_m = 0.5 * (setback_front_m + setback_side_m)
    if avg_setback_m <= 0.0:
        return polygon
    # Use the latitude degree length as a conservative (smaller) inset so
    # we never over-shrink in longitude.
    setback_deg = avg_setback_m / 111_320.0
    # Clamp to a fraction of the parcel extent to avoid degenerate buffers.
    bounds = polygon.bounds  # (minx, miny, maxx, maxy)
    extent_deg = max(bounds[2] - bounds[0], bounds[3] - bounds[1])
    if extent_deg <= 0.0:
        return polygon
    setback_deg = min(setback_deg, 0.25 * extent_deg)
    inset = polygon.buffer(-setback_deg)
    if inset.is_empty or inset.geom_type != "Polygon":
        # Fall back to a smaller inset.
        inset = polygon.buffer(-0.5 * setback_deg)
    if inset.is_empty or inset.geom_type != "Polygon":
        return polygon
    if inset.geom_type == "MultiPolygon":
        inset = max(inset.geoms, key=lambda g: g.area)
    return inset




def _subsample_footprint(
    polygon,
    style,
    rng,
    config,
    centroid_lat,
):
    """Sub-sample a building footprint within a parcel."""
    from shapely.geometry import box

    target_area = getattr(config, "target_building_area_m2", 200.0)
    side_m = max(5.0, target_area ** 0.5)
    lat_rad = math.radians(centroid_lat)
    m_per_deg_lon = 111_320.0 * math.cos(lat_rad)
    m_per_deg_lon = max(m_per_deg_lon, 1.0)
    minx, miny, maxx, maxy = polygon.bounds
    margin_x = side_m / m_per_deg_lon
    margin_y = side_m / 111_320.0
    if maxx - minx < 2 * margin_x or maxy - miny < 2 * margin_y:
        cx, cy = centroid.x, centroid.y
    else:
        cx = rng.uniform(minx + margin_x, maxx - margin_x)
        cy = rng.uniform(miny + margin_y, maxy - margin_y)
    half_side_x = (side_m / 2.0) / m_per_deg_lon
    half_side_y = (side_m / 2.0) / 111_320.0
    footprint = box(
        cx - half_side_x, cy - half_side_y,
        cx + half_side_x, cy + half_side_y,
    )
    try:
        clipped = polygon.intersection(footprint)
    except Exception:
        return Polygon()
    if clipped.is_empty or clipped.geom_type != "Polygon":
        return Polygon()
    return clipped

def _terrain_adaptation(
    footprint: Polygon,
    slope_map: np.ndarray,
    heightmap: np.ndarray,
    transform: Affine,
    style: StyleTable,
) -> tuple[str, int, float]:
    """Classify the foundation type from the slope under a footprint.

    Implements Algorithm 5.2 (terrain adaptation): sample the slope at
    the footprint centroid; if it exceeds ``slope_threshold_deg`` the
    foundation is ``"stepped"`` with ``ceil(elevation_range /
    step_height)`` steps, otherwise ``"slab"``.

    Parameters
    ----------
    footprint : shapely.geometry.Polygon
        Building footprint (EPSG:4326).
    slope_map : np.ndarray
        Slope angle raster ``(H, W)`` **[radians]** (see
        :func:`~composer.procedural_city.terrain.compute_slope_map`).
    heightmap : np.ndarray
        Elevation raster ``(H, W)`` [m].
    transform : affine.Affine
        Pixel→world affine transform.
    style : StyleTable
        Style table (carries ``slope_threshold_deg``, ``step_height_m``).

    Returns
    -------
    tuple[str, int, float]
        ``(foundation_type, n_steps, slope_deg)``.  ``n_steps`` is 0 for
        slab foundations.
    """
    centroid = footprint.centroid
    slope_rad = _sample_raster_bilinear(
        centroid.x, centroid.y, slope_map, transform
    )
    if math.isnan(slope_rad):
        slope_rad = 0.0
    slope_deg = math.degrees(slope_rad)

    if slope_deg <= style.slope_threshold_deg:
        return _FOUNDATION_SLAB, 0, slope_deg

    # Elevation range across the footprint bounding box.
    col0, row0 = ~transform * (footprint.bounds[0], footprint.bounds[3])
    col1, row1 = ~transform * (footprint.bounds[2], footprint.bounds[1])
    h, w = heightmap.shape
    c0c = max(0, min(w - 1, int(round(col0))))
    c1c = max(0, min(w - 1, int(round(col1))))
    r0c = max(0, min(h - 1, int(round(row0))))
    r1c = max(0, min(h - 1, int(round(row1))))
    lo_c, hi_c = min(c0c, c1c), max(c0c, c1c)
    lo_r, hi_r = min(r0c, r1c), max(r0c, r1c)
    elev_patch = heightmap[lo_r:hi_r + 1, lo_c:hi_c + 1]
    elev_range = (
        0.0 if elev_patch.size == 0
        else float(elev_patch.max() - elev_patch.min())
    )
    n_steps = int(math.ceil(elev_range / style.step_height_m))
    n_steps = max(1, min(n_steps, _MAX_STEPS))
    return _FOUNDATION_STEPPED, n_steps, slope_deg


#: Maximum number of foundation steps (Table J ``max_steps``).
_MAX_STEPS: int = 6


def _classify_street_facing(
    centroid: Point,
    road_segments: list[RoadSegment] | None,
    style: StyleTable,
    rng: np.random.Generator,
) -> bool:
    """Tag a building as street-facing if a road is within snap radius.

    Implements the road-alignment rule (spec §2.3): find the nearest
    road segment within ``road_snap_radius_m`` using a cKDTree on road
    midpoints.  Falls back to a random draw (30 % chance) when no road
    geometry is available, so the classifier is always usable.

    Parameters
    ----------
    centroid : shapely.geometry.Point
        Building centroid.
    road_segments : list of RoadSegment or None
        Road segments (world coords).  ``None`` triggers the random
        fallback.
    style : StyleTable
        Style table (carries ``road_snap_radius_m``).
    rng : np.random.Generator
        RNG (for the fallback).

    Returns
    -------
    bool
        ``True`` if the building faces a street.
    """
    if road_segments:
        midpoints = np.array(
            [((s.x0 + s.x1) / 2.0, (s.y0 + s.y1) / 2.0) for s in road_segments]
        )
        if midpoints.size > 0:
            tree = cKDTree(midpoints)
            # Convert the metric search radius to an approximate degree radius
            # at this latitude.
            m_per_deg = 111_320.0 * math.cos(math.radians(centroid.y))
            deg_radius = style.road_snap_radius_m / m_per_deg
            dist, _ = tree.query([centroid.x, centroid.y], k=1)
            if dist <= deg_radius:
                return True
    # Fallback: no road geometry — random street-facing assignment.
    return rng.random() < 0.30


def _assign_building_types(
    parcel_codes: np.ndarray,
    rng: np.random.Generator,
    public_reassign_fraction: float = _PUBLIC_REASSIGN_FRACTION,
) -> list[str | None]:
    """Map integer land-use codes to building_type strings + public reassignment.

    * Water (0) and nodata (255/-1) → ``None`` (excluded — no building).
    * Valid codes → :data:`LAND_USE_MAP` string.
    * A fraction ``public_reassign_fraction`` of the resulting
      residential/commercial parcels are reassigned to ``"public"``.

    Parameters
    ----------
    parcel_codes : np.ndarray
        Integer land-use codes (one per parcel), dtype ``int64``.
    rng : np.random.Generator
        RNG (for the public reassignment).
    public_reassign_fraction : float
        Fraction of res/com parcels reassigned to ``"public"``.

    Returns
    -------
    list[str or None]
        ``building_type`` string per parcel, or ``None`` for parcels that
        must be skipped (water / nodata).
    """
    types: list[str | None] = []
    valid_indices: list[int] = []
    for code in parcel_codes:
        c = int(code)
        # Normalise nodata: int8(-1) displays as 255 when cast to uint8.
        if c == 255:
            c = -1
        mapped = LAND_USE_MAP.get(c)
        if mapped is None:
            types.append(None)
        else:
            types.append(mapped)
            valid_indices.append(len(types) - 1)

    # Reassign a fraction of residential/commercial → public.
    res_com_idx = [
        j for j in valid_indices if types[j] in ("residential", "commercial")
    ]
    if res_com_idx and public_reassign_fraction > 0.0:
        n_public = int(round(len(res_com_idx) * public_reassign_fraction))
        n_public = min(n_public, len(res_com_idx))
        if n_public > 0:
            chosen = rng.choice(res_com_idx, size=n_public, replace=False)
            for j in chosen:
                types[j] = "public"
    return types


# ============================================================================
# Main entry point
# ============================================================================


def generate_buildings(
    data: ProceduralCityData,
    config: ProceduralCityConfig,
    parcels: list[Parcel],
    rng: np.random.Generator | None = None,
    *,
    road_segments: list[RoadSegment] | None = None,
    public_reassign_fraction: float = _PUBLIC_REASSIGN_FRACTION,
    style: StyleTable | None = None,
) -> gpd.GeoDataFrame:
    """Generate the ``buildings_raw`` GeoDataFrame (Stage 5).

    Implements the CGA Shape derivation pipeline (spec §2.2, Algorithm 5.1):
    for each parcel, look up its land-use code, map it to a
    ``building_type`` string (with public reassignment), sample a height,
    extrude to a footprint (setback-inset), split into floors, sample a
    roof type and glazing ratio, and classify the foundation from the
    terrain (Algorithm 5.2).

    Parameters
    ----------
    data : ProceduralCityData
        Stage 1-4 outputs (``land_use_raster``, ``slope_map``,
        ``heightmap``, ``river_mask``, ``buildability``, ``transform``,
        ``resolution_m``).
    config : ProceduralCityConfig
        Full parameter set (Stage 5 CGA controls).
    parcels : list of Parcel
        Land parcels from Stage 3 road-graph output (each a
        ``(polygon, land_use, area_m2, centroid)`` namedtuple).
    rng : np.random.Generator or None
        RNG.  If ``None``, one is derived from ``config.seed``.
    road_segments : list of RoadSegment or None, keyword-only
        Road segments for street-facing classification.  ``None`` falls
        back to a random assignment.
    public_reassign_fraction : float, keyword-only
        Fraction of residential/commercial parcels reassigned to
        ``"public"``.  Default :data:`_PUBLIC_REASSIGN_FRACTION` (10 %).
    style : StyleTable or None, keyword-only
        Style table.  ``None`` uses :class:`StyleTable` defaults.

    Returns
    -------
    geopandas.GeoDataFrame
        ``buildings_raw`` with REQUIRED columns: ``building_id``,
        ``building_type`` (str), ``geometry`` (Polygon, EPSG:4326),
        ``centroid_lon``, ``centroid_lat``, ``footprint_area_m2``,
        ``building`` (bool, True); PLUS derived columns ``floor_count``,
        ``height_m``, ``roof_type``, ``glazing_ratio``, ``foundation_type``,
        ``n_floors``, ``street_facing``.

    Notes
    -----
    * Parcels on water (0) or nodata (255/-1) are **excluded** — no
      building is produced for them.
    * ``building_type`` is always a string (e.g. ``"residential"``),
      never an integer — ``building_factory._types`` expects strings.
    * **No era output** — ``building_factory`` samples era itself.
    * ``slope_map`` is in radians; ``slope_threshold_deg`` is in degrees
      — the foundation classifier converts internally.
    """
    if rng is None:
        rng = np.random.default_rng(config.seed ^ 0x51ED270B)
    if style is None:
        style = StyleTable()

    land_use = data.land_use_raster
    if land_use is None:
        raise ValueError(
            "ProceduralCityData.land_use_raster is None — run Stage 4 "
            "(zoning) before Stage 5 (buildings)."
        )

    transform = data.transform
    slope_map = data.slope_map
    heightmap = data.heightmap

    # ── 1. Lookup land-use code per parcel ─────────────────────────────
    parcel_codes = np.empty(len(parcels), dtype=np.int64)
    for i, p in enumerate(parcels):
        lon, lat = p.centroid
        code = _sample_raster_nearest(lon, lat, land_use, transform)
        if math.isnan(code):
            parcel_codes[i] = -1  # treat OOB as nodata
        else:
            parcel_codes[i] = int(code)

    # → building_type strings (+ public reassignment).
    building_types = _assign_building_types(
        parcel_codes, rng, public_reassign_fraction=public_reassign_fraction
    )

    # ── 2. Derive attributes per building ──────────────────────────────
    records: list[dict[str, Any]] = []
    for i, (parcel, btype) in enumerate(
        zip(parcels, building_types, strict=False)
    ):
        if btype is None:
            continue  # water / nodata — skip

        poly = parcel.polygon
        centroid = poly.centroid
        parcel_area_m2 = parcel.area_m2  # already geodesic m2 from road network

        # Determine number of buildings for this parcel based on area.
        n_buildings = max(1, int(parcel_area_m2 / config.target_building_area_m2))
        n_buildings = min(n_buildings, 200)  # cap to avoid runaway

        for _bidx in range(n_buildings):
            # Sub-sample a building footprint within the parcel.
            footprint = _subsample_footprint(poly, style, rng, config, centroid.y)
            if footprint.is_empty or footprint.geom_type != "Polygon":
                continue
            footprint_centroid = footprint.centroid

            # Height + floors (Algorithm 5.1 step 1).
            height = _sample_height(style, btype, rng, config)
            floor_mean = style.floor_height_mean.get(btype, 3.0)
            floor_count = int(math.ceil(height / floor_mean))
            floor_count = max(1, min(floor_count, config.max_floors))
            # Exact divisible floor height (Algorithm 5.1 step 1d).
            floor_height = height / floor_count

            # Street-facing classification (road alignment).
            street_facing = _classify_street_facing(
                footprint_centroid, road_segments, style, rng
            )

            # Roof type (Algorithm 5.1 step 3).
            roof_type = _sample_roof_type(style, btype, height, rng)

            # Glazing ratio — area-weighted mix of street + courtyard facades.
            wwr_street = _sample_wwr(style, btype, street_facing=True, rng=rng)
            wwr_court = _sample_wwr(style, btype, street_facing=False, rng=rng)
            glazing_ratio = (
                (wwr_street + 3.0 * wwr_court) / 4.0
                if street_facing
                else wwr_court
            )

        # Street-facing classification (road alignment).
        street_facing = _classify_street_facing(
            centroid, road_segments, style, rng
        )

        # Roof type (Algorithm 5.1 step 3).
        roof_type = _sample_roof_type(style, btype, height, rng)

        # Glazing ratio — area-weighted mix of street + courtyard façades.
        # Approximate a 4-sided building: 1 street + 3 courtyard faces.
        wwr_street = _sample_wwr(style, btype, street_facing=True, rng=rng)
        wwr_court = _sample_wwr(style, btype, street_facing=False, rng=rng)
        glazing_ratio = (
            (wwr_street + 3.0 * wwr_court) / 4.0
            if street_facing
            else wwr_court
        )

        # Foundation (terrain adaptation, Algorithm 5.2).
        foundation_type, n_steps, _slope_deg = _terrain_adaptation(
            footprint, slope_map, heightmap, transform, style
        )

        # Geodesic footprint area.
        footprint_area_m2 = _geodesic_area_m2(footprint)

        records.append({
            "building_id": i,
            "building_type": btype,
            "geometry": footprint,
            "centroid_lon": footprint_centroid.x,
            "centroid_lat": footprint_centroid.y,
            "footprint_area_m2": footprint_area_m2,
            "building": True,
            # ── derived columns ──
            "floor_count": floor_count,
            "height_m": height,
            "roof_type": roof_type,
            "glazing_ratio": float(np.clip(glazing_ratio, 0.0, 1.0)),
            "foundation_type": foundation_type,
            "n_floors": floor_count,  # alias → building_factory Step 3
            "street_facing": street_facing,
            "floor_height_m": floor_height,
            "n_foundation_steps": n_steps,
        })

    if not records:
        return gpd.GeoDataFrame(
            columns=[
                "building_id", "building_type", "geometry", "centroid_lon",
                "centroid_lat", "footprint_area_m2", "building",
                "floor_count", "height_m", "roof_type", "glazing_ratio",
                "foundation_type", "n_floors", "street_facing",
                "floor_height_m", "n_foundation_steps",
            ],
            geometry="geometry",
            crs="EPSG:4326",
        )

    gdf = gpd.GeoDataFrame(records, geometry="geometry", crs="EPSG:4326")
    # Ensure geometry column name is exactly "geometry".
    if "geometry" not in gdf.columns:
        gdf = gdf.set_geometry("geometry")
    return gdf


# ============================================================================
# Public API
# ============================================================================

__all__ = [
    # Main entry point
    "generate_buildings",
    # Config + style
    "StyleTable",
    # Land-use encoding
    "LAND_USE_WATER",
    "LAND_USE_RESIDENTIAL",
    "LAND_USE_COMMERCIAL",
    "LAND_USE_INDUSTRIAL",
    "LAND_USE_NO_DATA",
    "LAND_USE_MAP",
    # Constants
    "_PUBLIC_REASSIGN_FRACTION",
    "ROOF_TYPES",
    "_FOUNDATION_SLAB",
    "_FOUNDATION_STEPPED",
    # Lightweight wrappers
    "Parcel",
    "RoadSegment",
]
