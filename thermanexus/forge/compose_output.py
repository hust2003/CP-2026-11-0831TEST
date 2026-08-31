"""ComposeOutput — validated container for all composer output files.

Wraps ``_load_matrices`` / ``_load_meta`` / ``_load_pipe_candidates`` from
``scenario_builder.py`` into a single dataclass with column-existence validation.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from contracts.physical import BuildingRecord
from contracts.scenario import PipeDef

# ---------------------------------------------------------------------------
# NPZ key contract
# ---------------------------------------------------------------------------

REQUIRED_NPZ_KEYS = frozenset({
    "centroids",
    "archetype_idx",
    "floor_area",
    "footprint_area",
    "is_heated",
    "zone_id",
})

OPTIONAL_NPZ_KEYS = frozenset({
    "demand_node_id",
    "road_segment_id",
    "fraction_along",
    "design_heat_load_kW",
    "dhw_avg_load_kW",
    "persons",
})


@dataclass
class ComposeOutput:
    """Validated view over all files composer writes for one city.

    Every required .npz column is guaranteed present after
    :meth:`from_directory` — consumers never see a bare ``KeyError``.
    """

    city: str
    buildings: list[BuildingRecord]

    # Raw npz arrays (preserved for downstream consumers that need them directly)
    centroids: np.ndarray           # [N, 2] float32
    archetype_idx: np.ndarray       # [N, 2] int8
    floor_area: np.ndarray          # [N] float32
    footprint_area: np.ndarray      # [N] float32
    is_heated: np.ndarray           # [N] bool
    zone_id: np.ndarray             # [N] int32

    meta: dict[str, Any]
    pipe_candidates: list[PipeDef] | None = None  # None = not available

    # Optional connector mapping columns (may be absent)
    demand_node_id: np.ndarray | None = None    # [N] int32
    road_segment_id: np.ndarray | None = None   # [N] int32
    fraction_along: np.ndarray | None = None    # [N] float32

    # 逐栋热工数组（0.1.43+，OPTIONAL——旧 npz 无此键时为 None）
    design_heat_load_kW: np.ndarray | None = None   # noqa: N815  # [N] float32 — qf 设计热负荷 [kW]
    dhw_avg_load_kW: np.ndarray | None = None       # noqa: N815  # [N] float32 — DHW 平均负荷 [kW]
    persons: np.ndarray | None = None               # [N] float32 — 人数（heated）

    # ------------------------------------------------------------------
    # Factory
    # ------------------------------------------------------------------

    @classmethod
    def from_directory(cls, city: str, city_dir: str | Path) -> ComposeOutput:
        """Load and validate all composer outputs for *city*.

        Parameters
        ----------
        city : str
            City name (used only for output paths, not for loading).
        city_dir : str or Path
            Path to the city composer output directory (e.g.
            ``data/composed/city/西安``).

        Returns
        -------
        ComposeOutput
            Validated container.

        Raises
        ------
        FileNotFoundError
            If no ``.npz`` file exists in *city_dir*.
        ValueError
            If a required key is missing from the ``.npz`` archive, or
            the ``_meta.json`` is absent.
        """
        from thermanexus.forge.scenario_builder import (
            _load_matrices,
            _load_meta,
            _load_pipe_candidates,
        )

        city_dir = Path(city_dir)
        gpkg_path = city_dir / f"{city}.gpkg"
        meta_path = city_dir / f"{city}_meta.json"

        # meta.json is loaded first so validation errors come before
        # expensive .npz loading.
        if not meta_path.exists():
            raise ValueError(
                f"ComposeOutput: meta.json not found at {meta_path.resolve()}"
            )
        meta = _load_meta(str(meta_path))

        buildings = _load_matrices(city_dir)
        npz = cls._load_npz(city_dir)

        pipe_candidates = _load_pipe_candidates(gpkg_path)

        required = cls._extract_required(npz)
        optional = cls._extract_optional(npz)
        return cls(
            city=city,
            buildings=buildings,
            centroids=required["centroids"],
            archetype_idx=required["archetype_idx"],
            floor_area=required["floor_area"],
            footprint_area=required["footprint_area"],
            is_heated=required["is_heated"],
            zone_id=required["zone_id"],
            demand_node_id=optional.get("demand_node_id"),
            road_segment_id=optional.get("road_segment_id"),
            fraction_along=optional.get("fraction_along"),
            design_heat_load_kW=optional.get("design_heat_load_kW"),
            dhw_avg_load_kW=optional.get("dhw_avg_load_kW"),
            persons=optional.get("persons"),
            meta=meta,
            pipe_candidates=pipe_candidates if pipe_candidates else None,
        )

    @staticmethod
    def _load_npz(city_dir: str | Path) -> dict[str, np.ndarray]:
        """Load the .npz file and validate required keys exist.

        Returns the loaded archive as a plain dict so callers can access
        keys without re-validating.
        """
        import numpy as np

        city_dir = Path(city_dir)
        npz_files = sorted(city_dir.glob("*.npz"))
        if not npz_files:
            raise FileNotFoundError(f"No .npz file found in {city_dir}")
        npz = np.load(npz_files[0])

        missing = REQUIRED_NPZ_KEYS - set(npz.keys())
        if missing:
            raise ValueError(
                f"ComposeOutput: .npz {npz_files[0]} missing required key(s): "
                f"{', '.join(sorted(missing))}"
            )

        return dict(npz)

    @staticmethod
    def _extract_required(data: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
        """Pull required arrays out of the loaded npz dict."""
        return {
            "centroids": data["centroids"],
            "archetype_idx": data["archetype_idx"],
            "floor_area": data["floor_area"],
            "footprint_area": data["footprint_area"],
            "is_heated": data["is_heated"],
            "zone_id": data["zone_id"],
        }

    @staticmethod
    def _extract_optional(data: dict[str, np.ndarray]) -> dict[str, np.ndarray | None]:
        """Pull optional arrays, defaulting to None."""
        return {
            "demand_node_id": data.get("demand_node_id"),
            "road_segment_id": data.get("road_segment_id"),
            "fraction_along": data.get("fraction_along"),
            "design_heat_load_kW": data.get("design_heat_load_kW"),
            "dhw_avg_load_kW": data.get("dhw_avg_load_kW"),
            "persons": data.get("persons"),
        }
