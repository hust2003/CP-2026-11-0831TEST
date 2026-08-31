"""Network topology endpoint — pipes, zones, heat sources, storage.

Topology (pipes connecting zones) always comes from the scenario JSON.
Geometry is *best-effort*: the route tries to read zone polygons from the
composed GeoPackage and, when that fails or is absent, returns the topology
without coordinates (the frontend "Tier C" fallback — see ``GISMapViewProps``).

Heat sources are taken from ``heat_source_sites`` when populated; otherwise
they are derived from the enabled entries in ``technologies.sources`` (so a
scenario that only declares candidate technologies still yields a non-empty
``heatSources`` list).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from contracts import ScenarioModel
from orchestration.api.routes._paths import scenario_path
from orchestration.api.schemas import (
    NetworkPipe,
    NetworkResult,
    NetworkSource,
    NetworkStorage,
    NetworkZone,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/network", tags=["network"])


# ---------------------------------------------------------------------------
# Scenario loading
# ---------------------------------------------------------------------------


def _load_scenario(scenario_id: str) -> ScenarioModel:
    """Load and validate a scenario, raising 404 when missing."""
    data = _load_json(scenario_id)
    return ScenarioModel.model_validate(data)


# ---------------------------------------------------------------------------
# Geometry resolution (best-effort from composed gpkg)
# ---------------------------------------------------------------------------


def _composed_gpks() -> list[Path]:
    """All composed GeoPackages on disk (city-level + virtual)."""
    root = Path(__file__).resolve().parents[3] / "data" / "composed"
    if not root.exists():
        return []
    return sorted(root.rglob("*.gpkg"))


def _polygon_coords(geom: Any) -> list[list[float]]:
    """Extract an exterior ring ``[[lon, lat], ...]`` from a shapely geometry."""
    try:
        exterior = geom.exterior
        return [[x, y] for x, y in exterior.coords]
    except AttributeError:
        return []


def _load_zone_geometry(zone_ids: set[str]) -> dict[str, list[list[float]]]:
    """Try to read zone polygons from any composed gpkg ``zones`` layer.

    Returns ``{zone_id: polygon}`` for whatever could be matched.  Any failure
    (no gpkg, empty file, missing layer, missing column) returns an empty dict
    so the route falls back to topology-only (Tier C).
    """
    try:
        import geopandas as gpd
    except ModuleNotFoundError:
        logger.debug("geopandas unavailable — skipping gpkg geometry")
        return {}

    for gpkg in _composed_gpks():
        try:
            gdf = gpd.read_file(gpkg, layer="zones")
        except Exception:
            continue
        if gdf is None or gdf.empty:
            continue
        # Identify the zone-id column (id or zone_id).
        id_col = "zone_id" if "zone_id" in gdf.columns else "id"
        if id_col not in gdf.columns:
            continue
        gdf = gdf.dropna(subset=["geometry"])
        return {
            str(row[id_col]): _polygon_coords(row.geometry)
            for _, row in gdf.iterrows()
            if str(row[id_col]) in zone_ids
        }
    return {}


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------


def _load_json(scenario_id: str) -> dict[str, Any]:
    """Load raw scenario JSON as a dict (for fields not in the Pydantic model)."""
    path = scenario_path(scenario_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Scenario '{scenario_id}' not found")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Invalid scenario: {exc}") from exc


def _pipe_paths(scenario_id: str) -> list[list[list[float]]]:
    """Read per-pipe polyline paths from the raw scenario JSON.

    The ``path`` key holds ``[[lon, lat], ...]`` per pipe.  ``PipeDef`` in
    ``contracts/scenario.py`` does not model this field (frontend-only concern),
    so we read it directly from the JSON and zip by index with the validated
    pipe list.
    """
    data = _load_json(scenario_id)
    pipes_raw = data.get("spatial", {}).get("network", {}).get("pipes", [])
    return [p.get("path", []) for p in pipes_raw]


def _build_pipes(scenario: ScenarioModel, paths: list[list[list[float]]]) -> list[NetworkPipe]:
    """Pipes always come from the scenario JSON."""
    return [
        NetworkPipe(
            from_zone=p.from_zone,
            to_zone=p.to_zone,
            length_m=p.length_m,
            diameter_mm=p.diameter_mm,
            level=p.level,
            path=paths[i] if i < len(paths) else [],
        )
        for i, p in enumerate(scenario.spatial.network.pipes)
    ]


def _build_zones(
    scenario: ScenarioModel,
    geometry: dict[str, list[list[float]]],
) -> list[NetworkZone]:
    """Zones with best-effort polygon geometry."""
    zones: list[NetworkZone] = []
    for z in scenario.spatial.zones:
        poly = geometry.get(z.id, [])
        zones.append(NetworkZone(id=z.id, polygon=poly, demand_mw=0.0))
    return zones


def _build_heat_sources(scenario: ScenarioModel) -> list[NetworkSource]:
    """Heat sources: explicit sites, else derived from enabled technologies."""
    sites = list(scenario.spatial.heat_source_sites)
    if sites:
        return [
            NetworkSource(id=s.id, capacity_mw=s.max_capacity_mw, type=s.technology)
            for s in sites
        ]
    # Derive one candidate source per enabled technology.
    sources_cfg = scenario.technologies.sources
    return [
        NetworkSource(id=tech_id, capacity_mw=0.0, type=tech_id)
        for tech_id, cfg in sources_cfg.items()
        if cfg.enabled
    ]


def _build_storage(scenario: ScenarioModel) -> list[NetworkStorage]:
    """One storage entry per enabled storage technology."""
    storage_cfg = scenario.technologies.storage
    return [
        NetworkStorage(id=tech_id, capacity_mwh=0.0)
        for tech_id, cfg in storage_cfg.items()
        if cfg.enabled
    ]


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------


@router.get("/{scenario_id}", response_model=NetworkResult)
async def get_network(scenario_id: str) -> NetworkResult:
    """Return network topology + best-effort geometry for a scenario.

    Geometry is resolved from the composed GeoPackage when available; the
    endpoint always returns at least the pipe topology (Tier C fallback).
    """
    scenario = _load_scenario(scenario_id)
    pipe_paths = _pipe_paths(scenario_id)

    zone_ids = {z.id for z in scenario.spatial.zones}
    geometry = _load_zone_geometry(zone_ids)

    return NetworkResult(
        scenario_id=scenario.meta.id,
        pipes=_build_pipes(scenario, pipe_paths),
        zones=_build_zones(scenario, geometry),
        heat_sources=_build_heat_sources(scenario),
        storage=_build_storage(scenario),
    )
