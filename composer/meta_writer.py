"""Metadata writer — writes non-spatial composed data to {city}_meta.json.

Usage::

    >>> from composer.meta_writer import write_meta
    >>> meta_path = write_meta("data/composed/city", "西安", weather, prices, demographics, [])
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from contracts.physical import Demographics, EnergyPriceProfile, SystemParams, WeatherProfile


def write_meta(
    out_dir: str,
    city: str,
    weather: WeatherProfile,
    prices: EnergyPriceProfile,
    demographics: Demographics,
    warnings: list[str],
    composer_version: str = "0.1.0",
    random_seed: int = 0,
    climate_zone: str = "",
    station_id: int = 0,
    center_lat: float | None = None,
    center_lon: float | None = None,
    n_buildings: int = 0,
    n_roads: int = 0,
    n_landuse: int = 0,
    zone_partition: dict[str, Any] | None = None,
    station_partition: dict[str, Any] | None = None,
    super_zone_partition: dict[str, Any] | None = None,
    zone_stats: list[dict[str, Any]] | None = None,
    zones: list[dict[str, Any]] | None = None,
    *,
    system_params: SystemParams | None = None,
    building_stats: dict[str, dict[str, float | None]] | None = None,
    n_demand_nodes: int = 0,
    n_branch_pipes: int = 0,
) -> Path:
    """Write non-spatial data to ``{out_dir}/{city}/{city}_meta.json``.

    Parameters
    ----------
    out_dir : str
        Base output directory (e.g. ``"data/composed/city"``).
    city : str
        City name in Chinese (e.g. ``"西安"``).
    weather : WeatherProfile
        City-level climate profile from :mod:`contracts.physical`.
    prices : EnergyPriceProfile
        City-level energy price profile from :mod:`contracts.physical`.
    demographics : Demographics
        City-level demographic and heating statistics from
        :mod:`contracts.physical`.
    warnings : list[str]
        Validation warnings collected during composition.
    composer_version : str
        Composer package version.  Default ``"0.1.0"``.
    random_seed : int
        Random seed used for reproducibility.  Default ``0``.
    climate_zone : str
        GB 50736 climate sub-zone, e.g. ``"2A"``.  Default ``""``.
    station_id : int
        Weather station identifier.  Default ``0``.
    n_buildings : int
        Total number of buildings in the output.  Default ``0``.
    n_roads : int
        Total number of road segments in the output.  Default ``0``.
    n_landuse : int
        Total number of land-use polygons in the output.  Default ``0``.
    zone_partition : dict or None
        OPTICS partition summary (``n_zones``, ``n_noise``, ``params``,
        ``method``) written under the ``zone_partition`` key.  ``None``
        omits the key (legacy single-zone composes).
    station_partition : dict or None
        Station-level partition summary (``n_stations``, ``method``) written
        under the ``station_partition`` key.  ``None`` omits the key.
    super_zone_partition : dict or None
        Super-zone-level partition summary (``n_super_zones``, ``method``)
        written under the ``super_zone_partition`` key.  ``None`` omits the
        key.
    zone_stats : list of dict or None
        Per-zone aggregate statistics — one dict per zone with keys
        ``zone_id``, ``building_count``, ``avg_u_wall``, ``avg_floors``,
        ``total_floor_area_m2``, ``centroid_lon``, ``centroid_lat``.
        Written under the ``zone_stats`` key when provided and non-empty.
    zones : list of dict or None
        Per-zone detailed data — one dict per zone with keys
        ``zone_id``, ``building_data`` (dict of building_id → {lat, lon}),
        ``substations`` (list of {id, lon, lat}).
        Written under the ``zones`` key when provided and non-empty.
        Consumed by forge/scenario_builder.py for secondary network
        planning (NSGA-II optimization).
    building_stats : dict or None
        Per-zone static thermal indicators (design heat load / DHW average
        load / persons / heated floor area / simultaneity factor /
        cold storage capacity & power / area-weighted ACH & SHGC /
        volume & envelope floor-area ratios / internal gains density),
        keyed by ``"zone_<id>"``.  Written under the ``building_stats`` key
        when provided and non-empty (optimisation-layer preparation;
        2026-08-12 spec §3.3 adds ``zone_cold_storage_MWh`` /
        ``zone_cold_storage_power_MW``; 2026-08-15 cooling-loop b1 adds
        ``ach_floor_area_weighted`` / ``shgc_floor_area_weighted`` with
        ``None`` for zones without cooling-capable buildings; b1 收官 adds
        ``volume_floor_area_ratio`` / ``envelope_floor_area_ratio`` /
        ``internal_gains_W_per_m2`` with the same ``None`` semantics —
        all typed ``dict[str, float | None]``).

    Returns
    -------
    Path
        Path to the written ``_meta.json`` file.
    """
    city_dir = Path(out_dir) / city
    city_dir.mkdir(parents=True, exist_ok=True)

    meta_path = city_dir / f"{city}_meta.json"

    composed_at = datetime.now(tz=UTC).isoformat()

    meta: dict[str, object] = {
        "city": city,
        "composer_version": composer_version,
        "composed_at": composed_at,
        "random_seed": random_seed,
        "climate_zone": climate_zone,
        "station_id": station_id,
        "center_lat": center_lat,
        "center_lon": center_lon,
        "n_buildings": n_buildings,
        "n_roads": n_roads,
        "n_landuse": n_landuse,
        "weather": json.loads(weather.model_dump_json()),
        "energy_prices": json.loads(prices.model_dump_json()),
        "demographics": json.loads(demographics.model_dump_json()),
        "validation_warnings": warnings,
    }
    if system_params is not None:
        meta["system_params"] = system_params.model_dump(mode="json")
    if n_demand_nodes:
        meta["n_demand_nodes"] = n_demand_nodes
    if n_branch_pipes:
        meta["n_branch_pipes"] = n_branch_pipes
    if zone_partition is not None:
        meta["zone_partition"] = zone_partition
    if station_partition is not None:
        meta["station_partition"] = station_partition
    if super_zone_partition is not None:
        meta["super_zone_partition"] = super_zone_partition
    if zone_stats:
        meta["zone_stats"] = zone_stats
    if building_stats:
        meta["building_stats"] = building_stats
    if zones:
        meta["zones"] = zones

    meta_path.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return meta_path
