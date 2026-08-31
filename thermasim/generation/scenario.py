"""合成场景结构生成。

从参数字典生成完整的 ``ScenarioModel``，包含热力分区、管网拓扑
（Delaunay 三角剖分）、热源站点及储热装置。

不导入 thermanexus 任何模块；仅依赖 contracts.scenario + scipy。
"""

from __future__ import annotations

import math
import random
from typing import Any

import numpy as np
from scipy.spatial import Delaunay

from contracts.scenario import (
    BuildingArchetypeRef,
    ComfortConfig,
    EconomicParams,
    FuelPrices,
    HeatingSeason,
    HeatSourceSite,
    NetworkConfig,
    NetworkParams,
    OptimizationConfig,
    PipeDef,
    ScenarioMeta,
    ScenarioModel,
    SitingConstraints,
    SpatialConfig,
    TechnologyConfig,
    TechnologyOverride,
    TemporalConfig,
    ZoneConfig,
)

# ---------------------------------------------------------------------------
# Knowledge base (mirrors thermanexus.physics.building.ARCHETYPES keys)
# ---------------------------------------------------------------------------

_ARCHETYPE_NAMES: list[str] = [
    "residential_heavy",
    "residential_light",
    "commercial",
    "industrial",
    "southern_residential",
    "southern_commercial",
]

# Typical floor area per building (m2) used when synthesising counts.
_ARCHETYPE_FLOOR_AREA_M2: dict[str, float] = {
    "residential_heavy": 40_000.0,
    "residential_light": 40_000.0,
    "commercial": 150_000.0,
    "industrial": 200_000.0,
    "southern_residential": 40_000.0,
    "southern_commercial": 80_000.0,
}

# Source-type classification for per-zone baseload / peaking guarantee.
_BASELOAD_TYPES: set[str] = {
    "coal_chp",
    "biomass_boiler",
    "industrial_waste_heat",
    "geothermal",
    "water_source_hp",
}
_PEAKING_TYPES: set[str] = {
    "gas_boiler",
    "air_source_hp",
    "electric_boiler",
}
# solar_thermal is neither — it is variable / intermittent.

# Default bounding box for random zone coordinates (northern China heating belt).
_DEFAULT_LAT_RANGE: tuple[float, float] = (35.0, 50.0)
_DEFAULT_LNG_RANGE: tuple[float, float] = (110.0, 130.0)

# Earth radius factors for approximate plate-carree projection (km).
_M_PER_DEG_LAT: float = 111_320.0  # metres per degree latitude
_M_PER_DEG_LNG_EQ: float = 111_320.0  # metres per degree longitude at equator

# Default pipe diameter for synthetic pipes (mm).
_DEFAULT_PIPE_DIAMETER_MM: float = 400.0


# ---------------------------------------------------------------------------
# Coordinate helpers
# ---------------------------------------------------------------------------


def _lat_lng_to_xy(
    lat: float, lng: float
) -> tuple[float, float]:
    """Project (lat, lng) to approximate plane coordinates in metres.

    Uses an equirectangular approximation::
        x = lng * cos(lat) * M_PER_DEG_LNG_EQ
        y = lat * M_PER_DEG_LAT
    """
    cos_lat = math.cos(math.radians(lat))
    x = lng * _M_PER_DEG_LNG_EQ * cos_lat
    y = lat * _M_PER_DEG_LAT
    return x, y


def _haversine_distance_m(
    lat1: float, lng1: float, lat2: float, lng2: float
) -> float:
    """Haversine distance between two (lat, lng) points in metres."""
    radius_m = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return radius_m * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


# ---------------------------------------------------------------------------
# Sub-generators
# ---------------------------------------------------------------------------


def _generate_zones(
    zone_specs: list[dict[str, Any]], rng: random.Random
) -> list[ZoneConfig]:
    """Build ZoneConfig list from param specs.

    For each zone spec:
    - Map ``id``, ``name``.
    - Assign building archetypes weighted by ``building_mix``.
    - Assign random lat/lng if missing (used later for pipe generation).
    - Default ``SitingConstraints`` and empty ``existing_sources``.

    三级递阶（Phase 2 向后兼容）：zone_specs 可含 ``station_id`` /
    ``super_zone_id`` 标签。``ZoneConfig`` 当前 ``extra="ignore"`` 会静默
    丢弃这两个字段（三级标签传递至引擎需 contracts/scenario.py 的
    ``ZoneConfig`` 显式声明该字段——属 Phase 5 优化 LP 消费范围）；
    此处先行读取并传入，确保 ``ZoneConfig`` 一旦支持即自动贯通。
    """
    zones: list[ZoneConfig] = []
    for spec in zone_specs:
        zone_id: str = spec["id"]
        zone_name: str = spec.get("name", zone_id)
        building_mix: dict[str, float] = spec.get("building_mix", {})

        # --- three-level hierarchy tags (forward-compat, Phase 2) ---
        # station_id defaults to zone_id (one station per zone) when absent;
        # super_zone_id defaults to "0" (unassigned).  Both are silently dropped
        # by ZoneConfig.extra="ignore" until contracts/scenario.py declares them.
        station_id: str = str(spec.get("station_id", zone_id))
        super_zone_id: str = str(spec.get("super_zone_id", "0"))

        # --- building archetypes ---
        archetypes: list[BuildingArchetypeRef] = []
        if building_mix:
            # Normalise weights; pick a random total floor area 5–15 million m2.
            total_area = rng.uniform(5_000_000.0, 15_000_000.0)
            weight_sum = sum(building_mix.values())
            for arch_name, weight in building_mix.items():
                if arch_name not in _ARCHETYPE_NAMES:
                    continue  # skip unknown archetypes silently
                frac = weight / weight_sum if weight_sum > 0 else 0.0
                arch_area = total_area * frac
                floor_per_bldg = _ARCHETYPE_FLOOR_AREA_M2.get(arch_name, 50_000.0)
                count = max(1, round(arch_area / floor_per_bldg))
                archetypes.append(
                    BuildingArchetypeRef(
                        type=arch_name,
                        count=count,
                        total_floor_area_m2=arch_area,
                    )
                )
        # Ensure at least one archetype per zone.
        if not archetypes:
            default_arch = rng.choice(_ARCHETYPE_NAMES)
            archetypes.append(
                BuildingArchetypeRef(
                    type=default_arch,
                    count=100,
                    total_floor_area_m2=4_000_000.0,
                )
            )

        zones.append(
            ZoneConfig(
                id=zone_id,
                name=zone_name,
                building_archetypes=archetypes,
                siting=SitingConstraints(),
                existing_sources={},
                station_id=station_id,
                super_zone_id=super_zone_id,
            )
        )
    return zones


def _collect_zone_coords(
    zone_specs: list[dict[str, Any]], rng: random.Random
) -> tuple[list[tuple[float, float]], list[list[float]]]:
    """Return (flat_xy, lat_lng_list) for each zone.

    Zones without lat/lng get random coordinates in the default bounding box.
    Returns (xy_points, lat_lng_pairs) where xy_points is list of (x, y) in metres
    and lat_lng_pairs is list of [lat, lng] for each zone.
    """
    xy_points: list[tuple[float, float]] = []
    lat_lng_list: list[list[float]] = []

    for spec in zone_specs:
        lat = spec.get("lat")
        lng_val = spec.get("lng")
        if lat is None or lng_val is None:
            lat = rng.uniform(*_DEFAULT_LAT_RANGE)
            lng_val = rng.uniform(*_DEFAULT_LNG_RANGE)
        lat_lng_list.append([float(lat), float(lng_val)])
        xy_points.append(_lat_lng_to_xy(float(lat), float(lng_val)))

    return xy_points, lat_lng_list


def _generate_pipes(
    zone_specs: list[dict[str, Any]],
    xy_points: list[tuple[float, float]],
    lat_lng_list: list[list[float]],
    density: float,
    rng: random.Random,
) -> list[PipeDef]:
    """Build pipe network via Delaunay triangulation with edge-length filter.

    Steps:
    1. Delaunay triangulation of projected (x, y) points.
    2. Compute mean edge length across all Delaunay edges.
    3. Filter: keep edges where ``length <= density * mean_edge_length``.
    4. For each surviving undirected edge, build a ``PipeDef``.

    If fewer than 3 zones, Delaunay is degenerate — fall back to direct
    connection(s).
    """
    n = len(zone_specs)
    if n < 2:
        return []

    # Degenerate case: 2 zones — direct connection.
    if n == 2:
        lat1, lng1 = lat_lng_list[0]
        lat2, lng2 = lat_lng_list[1]
        dist_m = _haversine_distance_m(lat1, lng1, lat2, lng2)
        return [
            PipeDef(
                from_zone=zone_specs[0]["id"],
                to_zone=zone_specs[1]["id"],
                length_m=round(dist_m, 1),
                diameter_mm=_DEFAULT_PIPE_DIAMETER_MM,
            )
        ]

    points = np.array(xy_points)  # shape (n, 2)
    tri = Delaunay(points)

    # Collect unique undirected edges from triangulation.
    edges_set: set[tuple[int, int]] = set()
    for simplex in tri.simplices:
        for i in range(3):
            a, b = int(simplex[i]), int(simplex[(i + 1) % 3])
            edges_set.add((min(a, b), max(a, b)))

    # Compute edge lengths in metres (Euclidean in projected coords).
    edge_data: list[tuple[int, int, float]] = []
    lengths: list[float] = []
    for a, b in edges_set:
        dx = points[a, 0] - points[b, 0]
        dy = points[a, 1] - points[b, 1]
        d = math.hypot(dx, dy)
        edge_data.append((a, b, d))
        lengths.append(d)

    if not lengths:
        return []

    mean_len = float(np.mean(lengths))
    threshold = density * mean_len if mean_len > 0 else float("inf")

    # Filter edges.
    pipes: list[PipeDef] = []
    for a, b, d in edge_data:
        if d <= threshold:
            lat_a, lng_a = lat_lng_list[a]
            lat_b, lng_b = lat_lng_list[b]
            # Use haversine for more accurate pipe length.
            dist_m = _haversine_distance_m(lat_a, lng_a, lat_b, lng_b)
            pipes.append(
                PipeDef(
                    from_zone=zone_specs[a]["id"],
                    to_zone=zone_specs[b]["id"],
                    length_m=round(dist_m, 1),
                    diameter_mm=_DEFAULT_PIPE_DIAMETER_MM,
                )
            )

    # Safety: ensure at least one pipe per zone (prevent isolated zones).
    connected: set[str] = set()
    for p in pipes:
        connected.add(p.from_zone)
        connected.add(p.to_zone)
    all_zones = {s["id"] for s in zone_specs}
    isolated = all_zones - connected
    if isolated:
        # Connect each isolated zone to the nearest connected zone.
        for iso_id in isolated:
            iso_idx = next(i for i, s in enumerate(zone_specs) if s["id"] == iso_id)
            iso_xy = np.array(xy_points[iso_idx])
            best_idx: int | None = None
            best_dist = float("inf")
            for j, zid in enumerate(all_zones):
                if zid in isolated:
                    continue
                d = float(np.linalg.norm(np.array(xy_points[j]) - iso_xy))
                if d < best_dist:
                    best_dist = d
                    best_idx = j
            if best_idx is not None:
                lat_i, lng_i = lat_lng_list[iso_idx]
                lat_j, lng_j = lat_lng_list[best_idx]
                dist_m = _haversine_distance_m(lat_i, lng_i, lat_j, lng_j)
                pipes.append(
                    PipeDef(
                        from_zone=iso_id,
                        to_zone=zone_specs[best_idx]["id"],
                        length_m=round(dist_m, 1),
                        diameter_mm=_DEFAULT_PIPE_DIAMETER_MM,
                    )
                )

    return pipes


def _classify_source_types(
    source_types: list[str],
) -> tuple[list[str], list[str], list[str]]:
    """Partition source_types into baseload, peaking, and other."""
    baseload: list[str] = []
    peaking: list[str] = []
    other: list[str] = []
    for st in source_types:
        if st in _BASELOAD_TYPES:
            baseload.append(st)
        elif st in _PEAKING_TYPES:
            peaking.append(st)
        else:
            other.append(st)
    return baseload, peaking, other


def _generate_source_sites(
    zone_specs: list[dict[str, Any]],
    source_types: list[str],
    lat_lng_list: list[list[float]],
    rng: random.Random,
) -> tuple[list[HeatSourceSite], dict[str, TechnologyOverride]]:
    """Assign 2–4 heat source sites per zone.

    Each zone gets at least one baseload and one peaking source (if available
    in ``source_types``).  Sites are placed at the zone centroid.
    """
    baseload, peaking, other = _classify_source_types(source_types)
    all_types = baseload + peaking + other

    sites: list[HeatSourceSite] = []
    tech_overrides: dict[str, TechnologyOverride] = {}

    for i, spec in enumerate(zone_specs):
        zone_id: str = spec["id"]
        lat, lng = lat_lng_list[i]

        n_sources = rng.randint(2, 4)
        # Cap at number of available types.
        n_sources = min(n_sources, len(all_types))

        selected: list[str] = []

        # Guarantee: at least 1 baseload if available.
        if baseload and n_sources > 0:
            selected.append(rng.choice(baseload))
            n_sources -= 1
        # Guarantee: at least 1 peaking if available.
        if peaking and n_sources > 0:
            pick = rng.choice(peaking)
            # Avoid duplicate if baseload and peaking lists overlap.
            if pick not in selected:
                selected.append(pick)
                n_sources -= 1

        # Fill remaining slots from all types not yet selected.
        remaining_pool = [t for t in all_types if t not in selected]
        if remaining_pool and n_sources > 0:
            n_fill = min(n_sources, len(remaining_pool))
            selected.extend(rng.sample(remaining_pool, n_fill))

        # Create sites.
        for tech in selected:
            site_id = f"site_{zone_id}_{tech}"
            site_name = f"{zone_id}_{tech}"
            sites.append(
                HeatSourceSite(
                    id=site_id,
                    name=site_name,
                    technology=tech,
                    max_capacity_mw=100.0,
                )
            )
            if tech not in tech_overrides:
                tech_overrides[tech] = TechnologyOverride(enabled=True)

    # Ensure all source_types appear in tech_overrides even if not assigned.
    for tech in source_types:
        if tech not in tech_overrides:
            tech_overrides[tech] = TechnologyOverride(enabled=True)

    return sites, tech_overrides


def _generate_storage(
    storage_types: list[str],
    zone_specs: list[dict[str, Any]],
    lat_lng_list: list[list[float]],
    rng: random.Random,
) -> tuple[list[HeatSourceSite], dict[str, TechnologyOverride]]:
    """Assign 0–2 storage units per zone."""
    sites: list[HeatSourceSite] = []
    tech_overrides: dict[str, TechnologyOverride] = {}

    if not storage_types:
        return sites, tech_overrides

    for tech in storage_types:
        tech_overrides[tech] = TechnologyOverride(enabled=True)

    for i, spec in enumerate(zone_specs):
        zone_id: str = spec["id"]
        lat, lng = lat_lng_list[i]

        n_storage = rng.randint(0, 2)
        if n_storage == 0:
            continue

        selected = rng.choices(storage_types, k=min(n_storage, len(storage_types)))
        for st in selected:
            site_id = f"storage_{zone_id}_{st}"
            site_name = f"{zone_id}_{st}_storage"
            sites.append(
                HeatSourceSite(
                    id=site_id,
                    name=site_name,
                    technology=st,
                    max_capacity_mw=50.0,
                )
            )

    return sites, tech_overrides


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def generate_scenario(params: dict[str, Any]) -> ScenarioModel:
    """Generate a synthetic ``ScenarioModel`` from a parameter dict.

    Parameters
    ----------
    params : dict
        Parameter dictionary with the following keys:

        - ``meta``: dict with ``id``, ``name`` (and optional ``description``,
          ``base_preset``, ``created``, ``tags``).
        - ``zones``: list of zone spec dicts. Each spec has ``id``, ``name``,
          ``building_mix`` (dict of archetype name to weight), and optional
          ``lat`` / ``lng``.
        - ``tech_mix``: dict with ``source_types`` (list[str]) and
          ``storage_types`` (list[str]).
        - ``network_pipe_density``: float threshold multiplier for Delaunay
          edge filtering.
        - ``temporal``: dict with ``heating_season`` (``start``/``end``),
          optional ``time_resolution_h``, ``n_typical_days``.
        - ``comfort``: dict with optional ``T_min``, ``T_max``.
        - ``economic``: dict with ``discount_rate``, ``fuel_prices``
          (``natural_gas_CNY_per_MWh``, ``biomass_CNY_per_MWh``,
          ``coal_CNY_per_MWh``), ``electricity_price_CNY_per_MWh``,
          ``grid_emission_factor_tCO2_per_MWh``, and optional
          ``carbon_price_CNY_per_tCO2``.
        - ``network_params``: dict with optional ``supply_temp_C``,
          ``return_temp_C``, ``ground_temp_C``,
          ``heat_loss_coefficient_W_per_mK_default``.
        - ``optimization``: dict with optional ``pareto``, ``pareto_points``,
          ``solver_timeout_s``, ``dispatch_variation_penalty``.
        - ``seed``: int random seed for reproducibility.  If absent a random
          state is used.

    Returns
    -------
    ScenarioModel
        Fully validated scenario model.
    """
    seed = params.get("seed")
    rng = random.Random(seed)

    # --- Meta ---
    meta_raw = params.get("meta", {})
    meta = ScenarioMeta(
        id=meta_raw.get("id", "generated"),
        name=meta_raw.get("name", "Generated Scenario"),
        description=meta_raw.get("description", ""),
        base_preset=meta_raw.get("base_preset", ""),
        created=meta_raw.get("created", ""),
        tags=meta_raw.get("tags", []),
    )

    # --- Zones ---
    zone_specs: list[dict[str, Any]] = params.get("zones", [])
    zones = _generate_zones(zone_specs, rng)

    # --- Coordinates ---
    xy_points, lat_lng_list = _collect_zone_coords(zone_specs, rng)

    # --- Pipes (Delaunay) ---
    density: float = float(params.get("network_pipe_density", 1.0))
    pipes = _generate_pipes(zone_specs, xy_points, lat_lng_list, density, rng)

    # --- Sources ---
    tech_mix: dict[str, Any] = params.get("tech_mix", {})
    source_types: list[str] = tech_mix.get("source_types", [])
    storage_types: list[str] = tech_mix.get("storage_types", [])

    source_sites, source_overrides = _generate_source_sites(
        zone_specs, source_types, lat_lng_list, rng
    )

    # --- Storage ---
    storage_sites, storage_overrides = _generate_storage(
        storage_types, zone_specs, lat_lng_list, rng
    )

    all_heat_source_sites = source_sites + storage_sites

    # --- Network config ---
    network_params_raw = params.get("network_params", {})
    network_params = NetworkParams(
        supply_temp_C=network_params_raw.get("supply_temp_C", 75.0),
        return_temp_C=network_params_raw.get("return_temp_C", 45.0),
        ground_temp_C=network_params_raw.get("ground_temp_C", 10.0),
        heat_loss_coefficient_W_per_mK_default=network_params_raw.get(
            "heat_loss_coefficient_W_per_mK_default", 0.6
        ),
    )
    network_config = NetworkConfig(pipes=pipes)

    # --- Spatial ---
    spatial = SpatialConfig(
        zones=zones,
        network=network_config,
        heat_source_sites=all_heat_source_sites,
    )

    # --- Temporal ---
    temporal_raw = params.get("temporal", {})
    hs_raw = temporal_raw.get("heating_season", {})
    temporal = TemporalConfig(
        heating_season=HeatingSeason(
            start=hs_raw.get("start", "11-01"),
            end=hs_raw.get("end", "03-31"),
        ),
        time_resolution_h=temporal_raw.get("time_resolution_h", 1),
        n_typical_days=temporal_raw.get("n_typical_days", 12),
    )

    # --- Comfort ---
    comfort_raw = params.get("comfort", {})
    comfort = ComfortConfig(
        T_min=comfort_raw.get("T_min", 18.0),
        T_max=comfort_raw.get("T_max", 22.0),
    )

    # --- Economic ---
    economic_raw = params.get("economic", {})
    fp_raw = economic_raw.get("fuel_prices", {})
    economic = EconomicParams(
        discount_rate=economic_raw.get("discount_rate", 0.05),
        fuel_prices=FuelPrices(
            natural_gas_CNY_per_MWh=fp_raw.get("natural_gas_CNY_per_MWh", 300.0),
            biomass_CNY_per_MWh=fp_raw.get("biomass_CNY_per_MWh", 200.0),
            coal_CNY_per_MWh=fp_raw.get("coal_CNY_per_MWh", 120.0),
        ),
        electricity_price_CNY_per_MWh=economic_raw.get(
            "electricity_price_CNY_per_MWh", 650.0
        ),
        grid_emission_factor_tCO2_per_MWh=economic_raw.get(
            "grid_emission_factor_tCO2_per_MWh", 0.58
        ),
        carbon_price_CNY_per_tCO2=economic_raw.get("carbon_price_CNY_per_tCO2", 0.0),
    )

    # --- Technologies ---
    technologies = TechnologyConfig(
        sources=source_overrides,
        storage=storage_overrides,
    )

    # --- Optimization ---
    opt_raw = params.get("optimization", {})
    optimization = OptimizationConfig(
        pareto=opt_raw.get("pareto", False),
        pareto_points=opt_raw.get("pareto_points", 10),
        solver_timeout_s=opt_raw.get("solver_timeout_s", 600),
        dispatch_variation_penalty=opt_raw.get("dispatch_variation_penalty", 0.0),
    )

    return ScenarioModel(
        meta=meta,
        spatial=spatial,
        temporal=temporal,
        comfort=comfort,
        economic=economic,
        network_params=network_params,
        technologies=technologies,
        optimization=optimization,
        demand_source="physics",
    )
