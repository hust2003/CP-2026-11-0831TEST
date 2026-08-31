"""Data-preparation workflow stage builders (procedural → compose → legacy → forge).

Four stage builders registered into the workflow DSL (:data:`STAGE_REGISTRY`)
via :func:`register_stage` so that a YAML workflow can drive the full
"virtual city → composed data → legacy assets → scenario JSON" pipeline::

    procedural_city → compose → legacy → forge

Data flow
---------
1. **procedural_city** — runs the 6-stage procedural generator
   (:func:`~composer.procedural_city.orchestrator.generate_procedural_city`),
   stores the resulting :class:`~composer.procedural_city.config.ProceduralCityData`
   in the module-level :data:`_procedural_data_store` (keyed by scenario id),
   and returns city-identity artifacts as strings.
2. **compose** — pulls the :class:`ProceduralCityData` from the in-memory store,
   hands it to :func:`~composer.pipeline.compose_city` via ``virtual=data``,
   and writes gpkg / npz / meta to ``data/composed/city/{city}/``.
3. **legacy** — reads the compose output arrays + meta, generates existing
   heat sources / pipes / substations
   (:func:`~composer.legacy_generator.generate_legacy`), and writes
   ``{city}_legacy_meta.json`` + ``{city}_legacy_network.gpkg`` into the
   compose output directory.
4. **forge** — builds a :class:`~thermanexus.forge.scenario_builder.ScenarioModel`
   from the composer output
   (:func:`~thermanexus.forge.scenario_builder.build_scenario_from_composer`)
   and persists it to ``data/derived/{scenario_id}/scenario.json``.

Each builder matches the DSL signature ``(ctx: StageContext, **params) -> StageResult``.
Call :func:`register_data_preparation_stages` once at import time (or lazily
from an API route) to make the stages available to YAML workflows.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import yaml

from orchestration.core.pipeline import StageContext, StageResult
from orchestration.core.workflow import register_stage

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# In-memory store for procedural city data (passed compose-stage-bound).
#
# Keys are scenario ids (str); values are ProceduralCityData instances.
# This avoids pickling large GeoDataFrames through the workflow engine while
# keeping the two stages (procedural_city → compose) loosely coupled.
# ---------------------------------------------------------------------------
_procedural_data_store: dict[str, Any] = {}

# Path to the procedural presets YAML (small / medium / large + defaults).
_PRESETS_PATH = Path("data/config/virtual/procedural_presets.yaml")

# Compose output root — compose_city writes to ``{out_dir}/{city}/``.
_COMPOSE_OUT_ROOT = Path("data/composed/city")


# ---------------------------------------------------------------------------
# Stage 1: procedural_city
# ---------------------------------------------------------------------------


def _resolve_procedural_config(params: dict[str, Any]) -> Any:
    """Build a ``ProceduralCityConfig`` from *params* + preset YAML.

    Parameters
    ----------
    params : dict
        Supported keys:

        - ``preset`` (str): ``"small"``, ``"medium"``, or ``"large"``
          (default ``"medium"``) — selects a parameter block from
          ``data/config/virtual/procedural_presets.yaml``.
        - ``seed`` (int): RNG seed override (default from YAML defaults).
        - ``city`` (str): city name (default from YAML defaults).
        - ``overrides`` (dict): flat field overrides applied **after**
          the preset, for any ``ProceduralCityConfig`` field.
        - any other key is treated as a flat field override.

    Returns
    -------
    ProceduralCityConfig
        Fully-resolved configuration ready for
        :func:`~composer.procedural_city.orchestrator.generate_procedural_city`.
    """
    from composer.procedural_city.config import ProceduralCityConfig

    # Load preset YAML (presets + defaults blocks).
    presets_yaml = yaml.safe_load(_PRESETS_PATH.read_text(encoding="utf-8"))
    preset_name = str(params.get("preset", "medium"))
    preset_block = presets_yaml.get("presets", {}).get(preset_name, {})
    defaults_block = presets_yaml.get("defaults", {})

    # Separate structured DSL keys from flat field overrides.
    explicit_overrides = dict(params.get("overrides", {}))
    flat_overrides = {
        k: v for k, v in params.items()
        if k not in {"preset", "overrides"}
    }

    # Merge precedence: defaults < preset_block < flat_overrides < explicit_overrides.
    merged: dict[str, Any] = {}
    merged.update(defaults_block)
    merged.update(preset_block)
    merged.update(flat_overrides)
    merged.update(explicit_overrides)

    # grid_shape arrives from YAML as a list ``[H, W]`` — the dataclass
    # expects a tuple.  Coerce defensively.
    if "grid_shape" in merged and isinstance(merged["grid_shape"], list):
        merged["grid_shape"] = tuple(merged["grid_shape"])  # type: ignore[assignment]

    return ProceduralCityConfig.from_request(merged)


def build_procedural_city_stage(
    ctx: StageContext,
    **params: Any,
) -> StageResult:
    """Run the 6-stage procedural city generator and cache the result in-memory.

    The generated :class:`ProceduralCityData` is stored in
    :data:`_procedural_data_store` under ``ctx.run.scenario_id`` and is
    consumed by the ``compose`` stage.

    Parameters
    ----------
    ctx : StageContext
        Workflow context (uses ``ctx.run.scenario_id`` as the cache key and
        city name).
    **params
        Forwarded to :func:`_resolve_procedural_config`.

    Returns
    -------
    StageResult
        ``status="ok"`` with artifacts ``city`` and ``n_buildings`` (as
        strings).  ``status="failed"`` on any exception.
    """
    from composer.procedural_city.config import ProceduralCityData
    from composer.procedural_city.orchestrator import generate_procedural_city

    scenario_id = ctx.run.scenario_id
    try:
        config = _resolve_procedural_config(params)
        # Ensure the city identity matches the scenario id so that downstream
        # stages (compose / legacy / forge) find the output under the same name.
        config.city = scenario_id

        logger.info(
            "[procedural_city] scenario=%s preset=%s seed=%s",
            scenario_id, params.get("preset", "medium"), config.seed,
        )
        data = generate_procedural_city(config, seed=config.seed, verbose=True)

        if not isinstance(data, ProceduralCityData):
            raise TypeError(
                f"Expected ProceduralCityData, got {type(data).__name__}"
            )

        _procedural_data_store[scenario_id] = data
        n_buildings = int(len(data.buildings_raw))
        logger.info(
            "[procedural_city] done: city=%s buildings=%d", scenario_id, n_buildings
        )
        return StageResult(
            stage="procedural_city",
            status="ok",
            artifacts={
                "city": str(scenario_id),
                "n_buildings": str(n_buildings),
                "n_roads": str(len(data.roads)),
            },
            message=f"procedural city generated ({n_buildings} buildings)",
        )
    except Exception as exc:
        logger.exception("[procedural_city] failed for scenario=%s", scenario_id)
        return StageResult(
            stage="procedural_city",
            status="failed",
            message=f"procedural_city failed: {exc}",
        )


# ---------------------------------------------------------------------------
# Stage 2: compose
# ---------------------------------------------------------------------------


def build_compose_stage(
    ctx: StageContext,
    **params: Any,
) -> StageResult:
    """Compose the cached procedural data into gpkg / npz / meta.

    Pulls the :class:`ProceduralCityData` from :data:`_procedural_data_store`
    and calls :func:`~composer.pipeline.compose_city` with ``virtual=data``.

    Parameters
    ----------
    ctx : StageContext
        Workflow context (``ctx.run.scenario_id`` is the city name and cache key).
    **params
        - ``seed`` (int): RNG seed forwarded to ``compose_city``.
        - ``force`` (bool): overwrite existing output (default ``False``).
        - ``out_dir`` (str): output root (default ``"data/composed/city"``).

    Returns
    -------
    StageResult
        ``status="ok"`` with artifacts ``city``, ``city_dir``, ``gpkg``,
        ``npz``, ``meta`` (all path values as strings).  ``status="failed"``
        if the procedural data is missing or ``compose_city`` raises.
    """
    from composer.pipeline import compose_city

    scenario_id = ctx.run.scenario_id
    data = _procedural_data_store.get(scenario_id)
    if data is None:
        return StageResult(
            stage="compose",
            status="failed",
            message=(
                f"no ProceduralCityData for '{scenario_id}' — "
                "run procedural_city stage first"
            ),
        )

    seed = int(params.get("seed", 42))
    force = bool(params.get("force", False))
    out_dir = Path(params.get("out_dir", _COMPOSE_OUT_ROOT))
    city_dir = out_dir / scenario_id

    try:
        logger.info(
            "[compose] scenario=%s seed=%s out_dir=%s", scenario_id, seed, out_dir
        )
        warnings = compose_city(
            scenario_id,
            seed=seed,
            force=force,
            out_dir=str(out_dir),
            virtual=data,
        )
        if warnings:
            logger.warning("[compose] warnings: %s", warnings)

        # Verify expected outputs exist.
        gpkg = city_dir / f"{scenario_id}.gpkg"
        npz = city_dir / f"{scenario_id}.npz"
        meta = city_dir / f"{scenario_id}_meta.json"
        missing = [
            str(p) for p in (gpkg, npz, meta) if not p.exists()
        ]
        if missing:
            raise FileNotFoundError(f"compose output missing: {missing}")

        return StageResult(
            stage="compose",
            status="ok",
            artifacts={
                "city": str(scenario_id),
                "city_dir": str(city_dir),
                "gpkg": str(gpkg),
                "npz": str(npz),
                "meta": str(meta),
            },
            message="compose finished" + (f" ({len(warnings)} warnings)" if warnings else ""),
        )
    except Exception as exc:
        logger.exception("[compose] failed for scenario=%s", scenario_id)
        return StageResult(
            stage="compose",
            status="failed",
            message=f"compose failed: {exc}",
        )


# ---------------------------------------------------------------------------
# Stage 3: legacy
# ---------------------------------------------------------------------------


def build_legacy_stage(
    ctx: StageContext,
    **params: Any,
) -> StageResult:
    """Generate legacy (existing) heat assets from composed data.

    Reads the compose arrays + meta, then runs
    :func:`~composer.legacy_generator.generate_legacy` and writes
    ``{city}_legacy_meta.json`` + ``{city}_legacy_network.gpkg`` into the
    compose output directory (``data/composed/city/{city}/``).

    Parameters
    ----------
    ctx : StageContext
        Workflow context.
    **params
        - ``seed`` (int): RNG seed for legacy generation (default ``42``).
        - ``legacy_yaml`` (str): path to ``legacy.yaml`` config
          (default ``"data/config/legacy/legacy.yaml"``).
        - ``defaults_yaml`` (str): path to ``defaults.yaml``
          (default ``"data/config/legacy/defaults.yaml"``).

    Returns
    -------
    StageResult
        ``status="ok"`` with artifacts ``city``, ``city_dir``,
        ``legacy_meta``, ``legacy_gpkg`` (paths as strings).
        ``status="failed"`` on error.
    """
    from composer.legacy_generator import (
        LegacyParams,
        build_calibration,
        generate_legacy,
        load_compose_arrays,
        load_legacy_defaults,
        resolve_heat_index,
        write_legacy_gpkg,
        write_legacy_meta,
        write_legacy_meta_summary,
    )

    scenario_id = ctx.run.scenario_id
    city_dir = _COMPOSE_OUT_ROOT / scenario_id

    try:
        arrays = load_compose_arrays(city_dir, scenario_id)
        meta_path = city_dir / f"{scenario_id}_meta.json"
        if not meta_path.exists():
            raise FileNotFoundError(f"meta.json missing: {meta_path}")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))

        seed = int(params.get("seed", 42))
        legacy_yaml = str(params.get("legacy_yaml", "data/config/legacy/legacy.yaml"))
        defaults_yaml = str(
            params.get("defaults_yaml", "data/config/legacy/defaults.yaml")
        )

        legacy_params = LegacyParams.from_yaml(legacy_yaml)
        defaults = load_legacy_defaults(defaults_yaml)
        climate_zone = str(meta.get("weather", {}).get("climate_zone", "2"))
        heat_index = resolve_heat_index(defaults, climate_zone)
        heating_area = (meta.get("demographics") or {}).get("heating_area_10k_m2")
        calibration = build_calibration(
            scenario_id, heating_area_10k_m2=heating_area
        )

        logger.info(
            "[legacy] scenario=%s seed=%s heat_index=%.0f climate=%s",
            scenario_id, seed, heat_index, climate_zone,
        )
        out = generate_legacy(
            scenario_id,
            arrays,
            meta,
            seed=seed,
            params=legacy_params,
            calibration=calibration,
            heat_index=heat_index,
        )

        # write_legacy_meta / write_legacy_gpkg take the PARENT dir and
        # construct ``{out_dir}/{city}/`` internally.
        meta_written = write_legacy_meta(str(_COMPOSE_OUT_ROOT), out)
        gpkg_written = write_legacy_gpkg(str(_COMPOSE_OUT_ROOT), out)
        write_legacy_meta_summary(str(_COMPOSE_OUT_ROOT), scenario_id)

        logger.info(
            "[legacy] done: meta=%s gpkg=%s", meta_written, gpkg_written
        )
        return StageResult(
            stage="legacy",
            status="ok",
            artifacts={
                "city": str(scenario_id),
                "city_dir": str(city_dir),
                "legacy_meta": str(meta_written),
                "legacy_gpkg": str(gpkg_written),
            },
            message="legacy assets generated",
        )
    except Exception as exc:
        logger.exception("[legacy] failed for scenario=%s", scenario_id)
        return StageResult(
            stage="legacy",
            status="failed",
            message=f"legacy failed: {exc}",
        )


# ---------------------------------------------------------------------------
# Stage 4: forge
# ---------------------------------------------------------------------------


def build_forge_stage(
    ctx: StageContext,
    **params: Any,
) -> StageResult:
    """Build a ScenarioModel from composer output and persist scenario.json.

    Calls :func:`~thermanexus.forge.scenario_builder.build_scenario_from_composer`
    and writes the result to ``data/derived/{scenario_id}/scenario.json``.

    Parameters
    ----------
    ctx : StageContext
        Workflow context.
    **params
        - ``builder`` (str): builder class name — ``"single"`` (default) or
          ``"multi"`` — selecting ``SingleZoneBuilder`` / ``MultiZoneBuilder``.
        - ``defaults_yaml`` (str): path to scenario defaults YAML
          (default ``"data/config/scenario_defaults.yaml"``).
        - ``city_dir`` (str): override composer output directory.  When
          ``None`` (default), uses ``data/composed/city/{scenario_id}``.

    Returns
    -------
    StageResult
        ``status="ok"`` with artifacts ``scenario_id``, ``scenario_path``,
        ``city`` (values as strings).  ``status="failed"`` on error.
    """
    from thermanexus.data.paths import scenario_path
    from thermanexus.forge.scenario_builder import (
        MultiZoneBuilder,
        SingleZoneBuilder,
        build_scenario_from_composer,
    )

    scenario_id = ctx.run.scenario_id
    try:
        builder_name = str(params.get("builder", "single")).lower()
        builder = MultiZoneBuilder if builder_name == "multi" else SingleZoneBuilder
        defaults_yaml = params.get("defaults_yaml", "data/config/scenario_defaults.yaml")
        city_dir = params.get("city_dir")
        if city_dir is not None:
            city_dir = str(city_dir)

        logger.info(
            "[forge] scenario=%s builder=%s", scenario_id, builder.__name__
        )
        scenario = build_scenario_from_composer(
            scenario_id,
            builder=builder,
            defaults_yaml=defaults_yaml,
            city_dir=city_dir,
        )

        out_path = scenario_path(scenario_id)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(
                json.loads(scenario.model_dump_json(by_alias=True)),
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        logger.info("[forge] wrote %s", out_path)
        return StageResult(
            stage="forge",
            status="ok",
            artifacts={
                "scenario_id": str(scenario_id),
                "scenario_path": str(out_path),
                "city": str(scenario_id),
            },
            message=f"scenario persisted ({out_path})",
        )
    except Exception as exc:
        logger.exception("[forge] failed for scenario=%s", scenario_id)
        return StageResult(
            stage="forge",
            status="failed",
            message=f"forge failed: {exc}",
        )


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def register_data_preparation_stages() -> None:
    """Register the four data-preparation builders into ``STAGE_REGISTRY``.

    Idempotent — calling multiple times simply overwrites the same keys.
    Registration order matches the canonical pipeline::

        procedural_city → compose → legacy → forge
    """
    register_stage("procedural_city", build_procedural_city_stage)
    register_stage("compose", build_compose_stage)
    register_stage("legacy", build_legacy_stage)
    register_stage("forge", build_forge_stage)
    logger.info("data-preparation stages registered (4)")


# Auto-register at import time so YAML workflows can reference the stages
# without an explicit setup call.  Guarded so that import-time failures
# (e.g. missing optional deps) do not crash unrelated imports.
try:
    register_data_preparation_stages()
except Exception as exc:  # noqa: BLE001 — best-effort auto-registration
    logger.warning(
        "data-preparation stage auto-registration skipped: %s", exc
    )
