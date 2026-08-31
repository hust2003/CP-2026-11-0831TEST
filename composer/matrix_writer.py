"""Matrix writer — writes composer arrays as .npz + _columns.json."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

# Mapping of array name → column labels
_COLUMN_LABELS: dict[str, list[str]] = {
    "centroids": ["lon", "lat"],
    "archetype_idx": ["building_type_idx", "era_idx"],
    "floor_area": ["floor_area_m2"],
    "footprint_area": ["footprint_area_m2"],
    "is_heated": ["is_heated"],
    "zone_id": ["zone_id"],
    "station_id": ["station_id"],
    "super_zone_id": ["super_zone_id"],
    "demand_node_id": ["demand_node_id"],
    "road_segment_id": ["road_segment_id"],
    "fraction_along": ["fraction_along"],
    "design_heat_load_kW": ["design_heat_load_kW"],
    "dhw_avg_load_kW": ["dhw_avg_load_kW"],
    "persons": ["persons"],
}


def write_matrices(
    out_dir: str,
    city: str,
    *,
    centroids: np.ndarray,
    archetype_idx: np.ndarray,
    floor_area: np.ndarray,
    footprint_area: np.ndarray,
    is_heated: np.ndarray,
    zone_id: np.ndarray,
    station_id: np.ndarray | None = None,
    super_zone_id: np.ndarray | None = None,
    demand_node_id: np.ndarray | None = None,
    road_segment_id: np.ndarray | None = None,
    fraction_along: np.ndarray | None = None,
    design_heat_load_kW: np.ndarray | None = None,  # noqa: N803 — 与 meta building_stats 键同名的数组名（领域单位记号）
    dhw_avg_load_kW: np.ndarray | None = None,  # noqa: N803 — 同上
    persons: np.ndarray | None = None,
) -> tuple[Path, Path]:
    """Write .npz and _columns.json to ``{out_dir}/{city}/``.

    Parameters
    ----------
    out_dir : str
        Base output directory, e.g. ``"data/composed/city"``.
    city : str
        City name in Chinese (e.g. ``"西安"``).
    centroids : np.ndarray
        (N, 2) float32 — centroid longitude and latitude.
    archetype_idx : np.ndarray
        (N, 2) int8 — building_type_idx and era_idx.
    floor_area : np.ndarray
        (N,) float32 — total floor area per building [m²].
    footprint_area : np.ndarray
        (N,) float32 — building footprint area [m²].
    is_heated : np.ndarray
        (N,) bool — whether the building participates in DHS.
    zone_id : np.ndarray
        (N,) int32 — OPTICS spatial zone identifier (0-based).
    station_id : np.ndarray or None
        (N,) int32 — atomic station identifier (0-based, ~200 buildings each),
        or None.
    super_zone_id : np.ndarray or None
        (N,) int32 — super-zone identifier (0-based, ~10 000 buildings each),
        or None.
    demand_node_id : np.ndarray or None
        (N,) int32 — demand node ID assigned by connector, or None.
    road_segment_id : np.ndarray or None
        (N,) int32 — road segment ID, or None.
    fraction_along : np.ndarray or None
        (N,) float32 — normalised position along road segment [0, 1],
        or None.
    design_heat_load_kW : np.ndarray or None
        (N,) float32 — per-building design heat load [kW]
        (qf-based, same caliber as meta building_stats), or None.
    dhw_avg_load_kW : np.ndarray or None
        (N,) float32 — per-building DHW average load [kW]
        (same caliber as meta building_stats), or None.
    persons : np.ndarray or None
        (N,) float32 — per-building occupant count (heated-only,
        same caliber as meta building_stats), or None.

    Returns
    -------
    tuple[Path, Path]
        (npz_path, columns_path).
    """
    city_dir = Path(out_dir) / city
    city_dir.mkdir(parents=True, exist_ok=True)

    npz_path = city_dir / f"{city}.npz"
    columns_path = city_dir / f"{city}_columns.json"

    arrays: dict[str, np.ndarray] = {
        "centroids": np.asarray(centroids, dtype=np.float32),
        "archetype_idx": np.asarray(archetype_idx, dtype=np.int8),
        "floor_area": np.asarray(floor_area, dtype=np.float32),
        "footprint_area": np.asarray(footprint_area, dtype=np.float32),
        "is_heated": np.asarray(is_heated, dtype=bool),
        "zone_id": np.asarray(zone_id, dtype=np.int32),
    }

    if station_id is not None:
        arrays["station_id"] = np.asarray(station_id, dtype=np.int32)
    if super_zone_id is not None:
        arrays["super_zone_id"] = np.asarray(super_zone_id, dtype=np.int32)
    if demand_node_id is not None:
        arrays["demand_node_id"] = np.asarray(demand_node_id, dtype=np.int32)
    if road_segment_id is not None:
        arrays["road_segment_id"] = np.asarray(road_segment_id, dtype=np.int32)
    if fraction_along is not None:
        arrays["fraction_along"] = np.asarray(fraction_along, dtype=np.float32)
    if design_heat_load_kW is not None:
        arrays["design_heat_load_kW"] = np.asarray(
            design_heat_load_kW, dtype=np.float32
        )
    if dhw_avg_load_kW is not None:
        arrays["dhw_avg_load_kW"] = np.asarray(dhw_avg_load_kW, dtype=np.float32)
    if persons is not None:
        arrays["persons"] = np.asarray(persons, dtype=np.float32)

    # mypy cannot verify **dict[str, ndarray] unpacking against the stub's
    # named ``allow_pickle`` param — route through a dict[str, Any] view.
    kwds: dict[str, Any] = arrays
    np.savez_compressed(npz_path, **kwds)

    columns: dict[str, list[str]] = {}
    for key in arrays:
        columns[key] = _COLUMN_LABELS.get(key, [key])
    with open(columns_path, "w") as f:
        json.dump(columns, f, indent=2, ensure_ascii=False)

    return npz_path, columns_path
