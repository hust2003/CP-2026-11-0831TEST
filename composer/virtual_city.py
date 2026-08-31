"""Virtual city generator — synthetic building stock, roads, landuse, demographics.

Produces a :class:`VirtualCityData` object that can be fed directly to
``compose_city(virtual=data)`` for testing and benchmarking without any
external data sources (GBA, OSM, xauat, CNKI).

The generator uses a Neyman-Thomas cluster process for building locations,
an orthogonal grid for roads, and Voronoi tessellation for landuse polygons.
All randomness is driven by an explicit ``numpy.random.Generator`` seeded
from the YAML configuration — no hash-based fallbacks.

Dependencies: geopandas, shapely, pyproj, scipy, numpy, yaml.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import yaml
from pyproj import Geod
from scipy.spatial import Voronoi
from shapely.affinity import rotate
from shapely.geometry import LineString, Polygon
from shapely.geometry import box as shapely_box

from composer.constants import CLIMATE_ZONE_NORMALS, FOOTPRINT_LOGNORMAL_PARAMS
from contracts.physical import (
    Demographics,
    OutdoorDesignParams,
    WeatherProfile,
)

# ============================================================================
# Scale presets — loaded from data/config/virtual/scale_presets.yaml
# ============================================================================

# Fallback hardcoded presets (mirrors YAML file) if file is not available
_DEFAULT_SCALE_PRESETS: dict[str, dict[str, list[float]]] = {
    "tiny": {
        "n_buildings": [500, 1500],
        "n_clusters": [2, 4],
        "radius_km": [1.0, 3.0],
        "population": [30000, 100000],
    },
    "small": {
        "n_buildings": [5000, 15000],
        "n_clusters": [3, 6],
        "radius_km": [3.0, 8.0],
        "population": [100000, 500000],
    },
    "medium": {
        "n_buildings": [30000, 80000],
        "n_clusters": [5, 10],
        "radius_km": [8.0, 20.0],
        "population": [500000, 2000000],
    },
    "large": {
        "n_buildings": [100000, 300000],
        "n_clusters": [8, 16],
        "radius_km": [20.0, 50.0],
        "population": [2000000, 8000000],
    },
    "xlarge": {
        "n_buildings": [300000, 600000],
        "n_clusters": [12, 24],
        "radius_km": [50.0, 100.0],
        "population": [8000000, 20000000],
    },
}


def _load_scale_presets() -> dict[str, dict[str, list[float]]]:
    """Load scale presets from YAML, falling back to hardcoded defaults.

    Returns
    -------
    dict[str, dict[str, list[float]]]
        Scale presets keyed by name.
    """
    preset_path = (
        Path(__file__).parent.parent
        / "data"
        / "config"
        / "virtual"
        / "scale_presets.yaml"
    )
    if preset_path.is_file():
        with preset_path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if isinstance(data, dict) and "scales" in data:
            scales = data["scales"]
            if isinstance(scales, dict):
                return scales
    return _DEFAULT_SCALE_PRESETS


SCALE_PRESETS: dict[str, dict[str, list[float]]] = _load_scale_presets()


# ============================================================================
# Design temperature offsets [°C] (GB 50736 non-guarantee periods)
# ============================================================================

_DESIGN_TEMP_48H_OFFSET = -5.0
_DESIGN_TEMP_24H_OFFSET = -3.0


# ============================================================================
# Dataclasses
# ============================================================================


@dataclass
class VirtualCityConfig:
    """Parsed virtual-city configuration.

    Attributes
    ----------
    city : str
        City identifier.
    province : str
        Province name.
    climate_zone : str
        GB 50736 climate-zone code (``"1"``–``"7"``).
    center_lon : float
        City centre longitude [degrees].
    center_lat : float
        City centre latitude [degrees].
    seed : int
        RNG seed for reproducibility.
    n_buildings : int
        Number of buildings to generate.
    n_clusters : int
        Number of Neyman-Thomas clusters.
    radius_km : float
        Cluster spread radius [km].
    cluster_std_km : float
        Within-cluster standard deviation [km].
    road_grid_spacing_m : float
        Road grid spacing [m].
    building_type_mix : dict[str, float]
        Relative proportions per building type (sums to ~1.0).
    population_total : int
        Total population.
    heating_area_10k_m2 : float or None
        Total heating area [10k m²].
    heating_area_residential_10k_m2 : float or None
        Residential heating area [10k m²].
    heating_area_public_10k_m2 : float or None
        Public heating area [10k m²].
    n_centers : int
        Number of urban centers.  ``1`` = single-center radial city
        (historical default); ``>1`` = multi-center 城郊结构.
    center_spread_km : float
        Sub-center spread around the main center [km] (Gaussian std).
        Only used when ``n_centers > 1``.
    """

    city: str
    province: str
    climate_zone: str
    center_lon: float
    center_lat: float
    seed: int
    n_buildings: int
    n_clusters: int
    radius_km: float
    cluster_std_km: float
    road_grid_spacing_m: float
    building_type_mix: dict[str, float]
    population_total: int
    heating_area_10k_m2: float | None = None
    heating_area_residential_10k_m2: float | None = None
    heating_area_public_10k_m2: float | None = None
    n_centers: int = 1
    center_spread_km: float = 5.0


@dataclass
class VirtualCityData:
    """All synthetic data for a virtual city.

    Attributes
    ----------
    buildings_raw : gpd.GeoDataFrame
        Building footprints with columns: building_id, building_type,
        geometry (Polygon), centroid_lon, centroid_lat, footprint_area_m2,
        building (bool, always True).
    roads : gpd.GeoDataFrame
        Road network with columns: road_id, geometry (LineString),
        highway, length_m.
    landuse : gpd.GeoDataFrame
        Landuse polygons with columns: landuse_id, geometry (Polygon),
        landuse.
    demographics : Demographics
        City-level demographic statistics.
    weather : WeatherProfile
        City-level climate profile.
    using_gba : bool
        ``True`` for virtual cities (disables synthetic infill, same as GBA).
    pre_sampled_types : list of str or None
        Pre-sampled building types from the virtual-city generator.  When
        passed to :func:`generate_buildings`, tag inference is skipped.
    center_lons : np.ndarray
        Longitudes of the urban center(s) [deg].  Length 1 for
        single-center (``n_centers=1``); length ``n_centers`` for
        multi-center.  Used by zone classification to distinguish
        urban (gas-available) from rural zones.
    center_lats : np.ndarray
        Latitudes of the urban center(s) [deg].  Same length as
        ``center_lons``.
    """

    buildings_raw: gpd.GeoDataFrame
    roads: gpd.GeoDataFrame
    landuse: gpd.GeoDataFrame
    demographics: Demographics
    weather: WeatherProfile
    using_gba: bool = True
    pre_sampled_types: list[str] | None = None
    center_lons: np.ndarray = field(default_factory=lambda: np.array([]))
    center_lats: np.ndarray = field(default_factory=lambda: np.array([]))


# ============================================================================
# Public API
# ============================================================================


def load_virtual_config(yaml_path: str | Path) -> VirtualCityConfig:
    """Parse a virtual-city YAML configuration file.

    Parameters
    ----------
    yaml_path : str or Path
        Path to the YAML configuration file.

    Returns
    -------
    VirtualCityConfig
        Fully-resolved configuration with sampled scale parameters.

    Raises
    ------
    ValueError
        If the scale preset is unknown.
    FileNotFoundError
        If the YAML file does not exist.
    """
    yaml_path = Path(yaml_path)
    with yaml_path.open("r", encoding="utf-8") as f:
        raw: dict[str, Any] = yaml.safe_load(f)

    center = raw["center"]
    scale_cfg = raw.get("scale", {})
    preset_name = scale_cfg.get("preset", "small")
    overrides = {k: v for k, v in scale_cfg.items() if k != "preset"}

    rng = np.random.default_rng(raw.get("seed", 0))
    sampled = _sample_scale_params(preset_name, overrides, rng)

    layout = raw.get("layout", {})
    demo = raw.get("demographics", {})

    return VirtualCityConfig(
        city=raw["city"],
        province=raw["province"],
        climate_zone=str(raw["climate_zone"]),
        center_lon=float(center["lon"]),
        center_lat=float(center["lat"]),
        seed=int(raw.get("seed", 0)),
        n_buildings=int(sampled["n_buildings"]),
        n_clusters=int(sampled["n_clusters"]),
        radius_km=float(sampled["radius_km"]),
        cluster_std_km=float(layout.get("cluster_std_km", 0.8)),
        road_grid_spacing_m=float(layout.get("road_grid_spacing_m", 200)),
        building_type_mix=dict(layout.get("building_type_mix", {
            "residential": 0.65,
            "commercial": 0.20,
            "public": 0.10,
            "industrial": 0.05,
        })),
        population_total=int(sampled["population"]),
        heating_area_10k_m2=demo.get("heating_area_10k_m2"),
        heating_area_residential_10k_m2=demo.get("heating_area_residential_10k_m2"),
        heating_area_public_10k_m2=demo.get("heating_area_public_10k_m2"),
    )


def generate_virtual_city(
    config: VirtualCityConfig,
    rng: np.random.Generator | None = None,
) -> VirtualCityData:
    """Generate a complete virtual city from a configuration.

    Parameters
    ----------
    config : VirtualCityConfig
        The virtual-city configuration.
    rng : numpy.random.Generator, optional
        Random number generator.  If ``None``, one is created from
        ``config.seed``.

    Returns
    -------
    VirtualCityData
        All synthetic city data.
    """
    if rng is None:
        rng = np.random.default_rng(config.seed)

    buildings, center_lons, center_lats = _generate_building_stock(config, rng)
    roads = _generate_road_network(buildings, config, rng)
    landuse = _generate_landuse(buildings, config, rng)
    demographics = _synthesize_demographics(config)
    weather = _synthesize_weather(config)

    return VirtualCityData(
        buildings_raw=buildings,
        roads=roads,
        landuse=landuse,
        demographics=demographics,
        weather=weather,
        using_gba=True,
        pre_sampled_types=buildings["building_type"].tolist(),
        center_lons=center_lons,
        center_lats=center_lats,
    )


# ============================================================================
# Internal helpers
# ============================================================================


def _km_to_deg(km: float, lat: float = 0.0) -> float:
    """Convert kilometres to degrees (latitude).

    Parameters
    ----------
    km : float
        Distance in kilometres.
    lat : float
        Latitude for longitude correction (unused here, kept for API compat).

    Returns
    -------
    float
        Approximate distance in degrees.
    """
    return km / 111.32


def _sample_scale_params(
    preset: str,
    overrides: dict[str, Any],
    rng: np.random.Generator,
) -> dict[str, float]:
    """Sample scale parameters from a named preset.

    Parameters
    ----------
    preset : str
        Preset name (``"tiny"``, ``"small"``, ``"medium"``, ``"large"``,
        ``"xlarge"``).
    overrides : dict
        User-supplied overrides applied on top of sampled values.
    rng : numpy.random.Generator
        Random number generator.

    Returns
    -------
    dict[str, float]
        Resolved scale parameters.

    Raises
    ------
    ValueError
        If ``preset`` is not a known scale preset.
    """
    if preset not in SCALE_PRESETS:
        raise ValueError(
            f"Unknown scale preset '{preset}'. "
            f"Available: {', '.join(sorted(SCALE_PRESETS))}"
        )

    result: dict[str, float] = {}
    ranges = SCALE_PRESETS[preset]
    for key, (lo, hi) in ranges.items():
        result[key] = float(rng.integers(int(lo), int(hi) + 1))

    # Apply overrides
    for key, value in overrides.items():
        if key in ranges:
            result[key] = float(value)

    return result


def _generate_footprint_polygon(
    lon: float,
    lat: float,
    area_m2: float,
    rng: np.random.Generator,
) -> Polygon:
    """Generate a single building footprint polygon.

    Creates a rectangle with random aspect ratio, rotates it slightly,
    and applies edge jitter for realism.

    Parameters
    ----------
    lon : float
        Centroid longitude [degrees].
    lat : float
        Centroid latitude [degrees].
    area_m2 : float
        Target footprint area [m²].
    rng : numpy.random.Generator
        Random number generator.

    Returns
    -------
    Polygon
        Shapely polygon in EPSG:4326 coordinates.
    """
    aspect = rng.uniform(0.5, 2.0)
    height_m = math.sqrt(area_m2 / aspect)
    width_m = aspect * height_m

    lat_rad = math.radians(lat)
    m_per_deg_lon = 111_320.0 * math.cos(lat_rad)
    m_per_deg_lat = 111_320.0

    width_deg = width_m / m_per_deg_lon
    height_deg = height_m / m_per_deg_lat
    half_w, half_h = width_deg / 2.0, height_deg / 2.0

    rect = shapely_box(lon - half_w, lat - half_h, lon + half_w, lat + half_h)
    angle = rng.uniform(-15.0, 15.0)
    rotated = rotate(rect, angle, origin="centroid", use_radians=False)

    coords = np.array(rotated.exterior.coords)
    # Additive jitter relative to building size (~5% of footprint dimension)
    jitter_scale = 0.05 * min(width_deg, height_deg)
    jitter = rng.uniform(-jitter_scale, jitter_scale, size=coords.shape)
    jittered = coords + jitter
    jittered[-1] = jittered[0]  # close ring

    return Polygon(jittered)


def _generate_building_stock(
    config: VirtualCityConfig,
    rng: np.random.Generator,
) -> tuple[gpd.GeoDataFrame, np.ndarray, np.ndarray]:
    """Generate building stock via Neyman-Thomas cluster process.

    Supports both single-center (``n_centers=1``, the historical default)
    and multi-center (``n_centers > 1``) layouts.  In multi-center
    mode, sub-centers are Gaussian-scattered around the main center
    (std = ``center_spread_km``) and buildings are distributed
    among all centers via a Pareto-weighted multinomial — producing
    a natural 城郊 structure (dense urban core + sparser
    satellite clusters).

    Parameters
    ----------
    config : VirtualCityConfig
        City configuration.
    rng : numpy.random.Generator
        Random number generator.

    Returns
    -------
    tuple of (gpd.GeoDataFrame, np.ndarray, np.ndarray)
        ``(buildings, center_lons, center_lats)`` — the building
        GeoDataFrame (Polygon geometries, EPSG:4326) plus the
        longitude/latitude of each urban center [deg].  Center
        coordinates are consumed by zone classification
        (``classify_zones_urban_rural``) to distinguish
        gas-available urban cores from rural zones.
    """
    n = config.n_buildings
    n_clusters = config.n_clusters
    center_lon = config.center_lon
    center_lat = config.center_lat

    # 1. Cluster centers: Gaussian around city center
    radius_deg = _km_to_deg(config.radius_km, center_lat)
    cluster_std_deg_lat = _km_to_deg(config.cluster_std_km, center_lat)
    # Longitude degrees are compressed by cos(lat) — divide to keep the
    # cluster isotropic in ground distance.
    cluster_std_deg_lon = cluster_std_deg_lat / math.cos(math.radians(center_lat))
    cluster_center_lon = center_lon + rng.normal(0, radius_deg / 3.0, size=n_clusters)
    cluster_center_lat = center_lat + rng.normal(0, radius_deg / 3.0, size=n_clusters)

    # 1b. Multi-center layout (n_centers > 1): scatter sub-centers around
    # the main center.  Each center becomes a Neyman-Thomas cluster group.
    n_centers = max(1, int(config.n_centers))
    if n_centers > 1:
        spread_deg = _km_to_deg(config.center_spread_km, center_lat)
        spread_deg_lon = spread_deg / math.cos(math.radians(center_lat))
        center_lons = center_lon + rng.normal(0, spread_deg_lon, size=n_centers)
        center_lats = center_lat + rng.normal(0, spread_deg, size=n_centers)
        # Distribute the n_clusters Neyman-Thomas sub-clusters among the
        # n_centers: each center gets a Gaussian cloud of sub-clusters.
        center_assign = rng.integers(0, n_centers, size=n_clusters)
        cluster_center_lon = center_lons[center_assign] + rng.normal(
            0, cluster_std_deg_lon, size=n_clusters
        )
        cluster_center_lat = center_lats[center_assign] + rng.normal(
            0, cluster_std_deg_lat, size=n_clusters
        )
    else:
        center_lons = np.array([center_lon])
        center_lats = np.array([center_lat])

    # 2. Cluster weights: Pareto distribution
    raw_weights = rng.pareto(1.5, size=n_clusters) + 1.0
    weights = raw_weights / raw_weights.sum()

    # 3. Assign buildings to clusters via multinomial
    cluster_counts = rng.multinomial(n, weights)

    # 4. Generate building coordinates
    all_lon = np.empty(n)
    all_lat = np.empty(n)
    idx = 0
    for c in range(n_clusters):
        count = int(cluster_counts[c])
        if count == 0:
            continue
        all_lon[idx:idx + count] = rng.normal(
            cluster_center_lon[c], cluster_std_deg_lon, size=count
        )
        all_lat[idx:idx + count] = rng.normal(
            cluster_center_lat[c], cluster_std_deg_lat, size=count
        )
        idx += count

    # 5. Building types from mix
    types = list(config.building_type_mix.keys())
    probs = np.array([config.building_type_mix[t] for t in types])
    probs = probs / probs.sum()  # normalise
    building_types = rng.choice(types, size=n, p=probs)

    # 6. Footprint areas from lognormal per type
    areas = np.empty(n)
    for i in range(n):
        mu, sigma = FOOTPRINT_LOGNORMAL_PARAMS[building_types[i]]
        areas[i] = rng.lognormal(mu, sigma)

    # 7. Generate footprint polygons
    geometries = [
        _generate_footprint_polygon(all_lon[i], all_lat[i], areas[i], rng)
        for i in range(n)
    ]

    gdf = gpd.GeoDataFrame(
        {
            "building_id": np.arange(n),
            "building_type": building_types,
            "centroid_lon": all_lon,
            "centroid_lat": all_lat,
            "footprint_area_m2": areas,
            "building": np.ones(n, dtype=bool),
        },
        geometry=geometries,
        crs="EPSG:4326",
    )
    return gdf, center_lons, center_lats


def _generate_road_network(
    buildings: gpd.GeoDataFrame,
    config: VirtualCityConfig,
    rng: np.random.Generator,
) -> gpd.GeoDataFrame:
    """Generate orthogonal road network.

    Creates a regular grid at ``road_grid_spacing_m`` intervals over the
    bounding box of building centroids (with 10% padding), then prunes
    segments that are more than 500 m from the nearest building.

    Parameters
    ----------
    buildings : gpd.GeoDataFrame
        Building GeoDataFrame (must have centroid_lon, centroid_lat columns).
    config : VirtualCityConfig
        City configuration.
    rng : numpy.random.Generator
        Random number generator (unused, kept for API compat).

    Returns
    -------
    gpd.GeoDataFrame
        Road segments with LineString geometries (EPSG:4326).
    """
    del rng  # unused

    # 1. Bounding box + 10% pad
    lon_min = buildings["centroid_lon"].min()
    lon_max = buildings["centroid_lon"].max()
    lat_min = buildings["centroid_lat"].min()
    lat_max = buildings["centroid_lat"].max()

    pad_x = (lon_max - lon_min) * 0.1
    pad_y = (lat_max - lat_min) * 0.1
    lon_min -= pad_x
    lon_max += pad_x
    lat_min -= pad_y
    lat_max += pad_y

    # 2. Grid spacing in degrees
    center_lat = (lat_min + lat_max) / 2.0
    lat_rad = math.radians(center_lat)
    m_per_deg_lon = 111_320.0 * math.cos(lat_rad)
    m_per_deg_lat = 111_320.0
    spacing_lon = config.road_grid_spacing_m / m_per_deg_lon
    spacing_lat = config.road_grid_spacing_m / m_per_deg_lat

    # 3. Generate grid lines
    lon_grid = np.arange(lon_min, lon_max + spacing_lon, spacing_lon)
    lat_grid = np.arange(lat_min, lat_max + spacing_lat, spacing_lat)

    segments: list[LineString] = []
    for lon in lon_grid:
        segments.append(LineString([(lon, lat_min), (lon, lat_max)]))
    for lat in lat_grid:
        segments.append(LineString([(lon_min, lat), (lon_max, lat)]))

    # 4. Prune segments > 500m from nearest building
    building_coords = np.column_stack([
        buildings["centroid_lon"].to_numpy(),
        buildings["centroid_lat"].to_numpy(),
    ])

    geod = Geod(ellps="WGS84")
    kept_segments: list[LineString] = []
    for seg in segments:
        mid_x = (seg.coords[0][0] + seg.coords[1][0]) / 2.0
        mid_y = (seg.coords[0][1] + seg.coords[1][1]) / 2.0
        # Approximate distance to nearest building centroid
        dlon = (building_coords[:, 0] - mid_x) * m_per_deg_lon
        dlat = (building_coords[:, 1] - mid_y) * m_per_deg_lat
        dist = np.sqrt(dlon ** 2 + dlat ** 2)
        if dist.min() <= 500.0:
            kept_segments.append(seg)

    # 5. Assign highway type by length and compute length_m
    records: list[dict[str, Any]] = []
    for i, seg in enumerate(kept_segments):
        length_m = geod.geometry_length(seg)
        if length_m > 2000:
            highway = "primary"
        elif length_m > 500:
            highway = "secondary"
        else:
            highway = "residential"
        records.append({
            "road_id": i,
            "highway": highway,
            "length_m": length_m,
            "geometry": seg,
        })

    if not records:
        # Fallback: return empty GeoDataFrame with correct schema
        return gpd.GeoDataFrame(
            {"road_id": [], "highway": [], "length_m": []},
            geometry=[],
            crs="EPSG:4326",
        )

    return gpd.GeoDataFrame(records, crs="EPSG:4326")


def _generate_landuse(
    buildings: gpd.GeoDataFrame,
    config: VirtualCityConfig,
    rng: np.random.Generator,
) -> gpd.GeoDataFrame:
    """Generate landuse polygons via Voronoi tessellation.

    Parameters
    ----------
    buildings : gpd.GeoDataFrame
        Building GeoDataFrame.
    config : VirtualCityConfig
        City configuration.
    rng : numpy.random.Generator
        Random number generator.

    Returns
    -------
    gpd.GeoDataFrame
        Landuse polygons (EPSG:4326).
    """
    # 1. Bounding box
    lon_min = buildings["centroid_lon"].min()
    lon_max = buildings["centroid_lon"].max()
    lat_min = buildings["centroid_lat"].min()
    lat_max = buildings["centroid_lat"].max()

    pad_x = (lon_max - lon_min) * 0.1
    pad_y = (lat_max - lat_min) * 0.1
    bbox = shapely_box(lon_min - pad_x, lat_min - pad_y, lon_max + pad_x, lat_max + pad_y)

    # 2. Random seed points for Voronoi
    n_seeds = max(20, config.n_clusters * 3)
    seed_lon = rng.uniform(lon_min - pad_x, lon_max + pad_x, size=n_seeds)
    seed_lat = rng.uniform(lat_min - pad_y, lat_max + pad_y, size=n_seeds)
    points = np.column_stack([seed_lon, seed_lat])

    # 3. Voronoi tessellation
    vor = Voronoi(points)

    # 4. Convert finite regions to polygons, clipped to bbox
    landuse_types = ["residential", "commercial", "industrial"]
    polygons: list[Polygon] = []
    ltypes: list[str] = []

    for region_idx in vor.regions:
        if not region_idx or -1 in region_idx:
            continue
        region_vertices = [vor.vertices[i] for i in region_idx]
        poly = Polygon(region_vertices)
        clipped = poly.intersection(bbox)
        if clipped.is_empty:
            continue
        # Take largest component if MultiPolygon
        if clipped.geom_type == "MultiPolygon":
            clipped = max(clipped.geoms, key=lambda g: g.area)
        if clipped.area > 0:
            polygons.append(clipped)
            ltypes.append(rng.choice(landuse_types))

    if not polygons:
        # Fallback: return bbox as single residential polygon
        polygons = [bbox]
        ltypes = ["residential"]

    return gpd.GeoDataFrame(
        {
            "landuse_id": np.arange(len(polygons)),
            "landuse": ltypes,
        },
        geometry=polygons,
        crs="EPSG:4326",
    )


def _synthesize_demographics(config: VirtualCityConfig) -> Demographics:
    """Construct Demographics from config.

    .. note::
        ``built_up_area_km2`` is deliberately left as ``None`` to disable
        the synthetic infill path in downstream consumers.

    Parameters
    ----------
    config : VirtualCityConfig
        City configuration.

    Returns
    -------
    Demographics
        City-level demographic statistics.
    """
    public = config.heating_area_public_10k_m2
    if public is None and config.heating_area_10k_m2 is not None:
        res = config.heating_area_residential_10k_m2 or 0.0
        public = max(0.0, config.heating_area_10k_m2 - res)

    return Demographics(
        city=config.city,
        province=config.province,
        population_total=config.population_total,
        built_up_area_km2=None,  # CRITICAL: disables SYNTHETIC_INFILL
        heating_area_10k_m2=config.heating_area_10k_m2,
        heating_area_residential_10k_m2=config.heating_area_residential_10k_m2,
        heating_area_public_10k_m2=public,
        year_of_data=2024,
        source_note="virtual-city-generator",
    )


def _synthesize_weather(config: VirtualCityConfig) -> WeatherProfile:
    """Synthesize a WeatherProfile from climate-zone normals.

    Design temperatures are derived from January averages:
    - 48h non-guarantee: Jan avg - 5°C
    - 24h non-guarantee: Jan avg - 3°C

    Parameters
    ----------
    config : VirtualCityConfig
        City configuration.

    Returns
    -------
    WeatherProfile
        City-level climate profile.

    Raises
    ------
    KeyError
        If ``config.climate_zone`` is not in ``CLIMATE_ZONE_NORMALS``.
    """
    # Resolve major zone code (strip sub-zone suffixes like "3A" -> "3")
    major_zone = config.climate_zone.strip().rstrip("ABCD")
    normals = CLIMATE_ZONE_NORMALS[major_zone]

    jan_avg = normals.temperature_day_avg[0]
    design_48h = jan_avg + _DESIGN_TEMP_48H_OFFSET
    design_24h = jan_avg + _DESIGN_TEMP_24H_OFFSET

    return WeatherProfile(
        city=config.city,
        station_id=0,
        station_name=f"Virtual ({config.climate_zone})",
        distance_km=0.0,
        climate_zone=config.climate_zone,
        monthly_normals=normals,
        typical_year_288h=None,
        outdoor_design=OutdoorDesignParams(
            temper_win_air_ct_48h=design_48h,
            temper_win_air_ct_24h=design_24h,
        ),
        center_lat=config.center_lat,
        center_lon=config.center_lon,
    )


def compose_virtual_city(
    config_path: str,
    *,
    seed: int | None = None,
    out_dir: str = "data/composed/virtual",
) -> list[str]:
    """End-to-end virtual city generation.

    Orchestrates: load config -> generate data -> compose_city(virtual=data).

    Parameters
    ----------
    config_path : str
        Path to virtual city YAML config.
    seed : int or None
        Override seed from YAML (for reproducibility testing).
    out_dir : str
        Output directory for composed data.

    Returns
    -------
    list[str]
        Validation warnings (empty = all checks passed).
    """
    from composer.pipeline import compose_city

    config = load_virtual_config(config_path)
    if seed is not None:
        config.seed = seed

    rng = np.random.default_rng(config.seed)
    data = generate_virtual_city(config, rng)

    return compose_city(
        config.city,
        seed=config.seed,
        out_dir=out_dir,
        virtual=data,
    )
