"""composer .npz + meta.json → ScenarioModel JSON bridge.

Builds a ``ScenarioModel`` from composer output: NumPy .npz matrices
(building geometry, archetype indices, zone assignments), a ``meta.json``
(city metadata), and an optional GPKG ``pipe_candidates`` layer.
defaults (fuel prices, discount rate, heating season, enabled technologies,
archetype-mapping thresholds) live in ``data/config/scenario_defaults.yaml``
and are injected as a validated ``ScenarioDefaults`` object.

The module exposes one public entry point:

    build_scenario_from_composer(city, builder=SingleZoneBuilder) -> ScenarioModel

Two builders are provided:

- ``SingleZoneBuilder`` — MVP.  Aggregates the whole city into a single zone,
  no pipes, no heat-source sites.
- ``MultiZoneBuilder`` — groups buildings by composer ``zone_id``, sizes
  unsized ``pipe_candidates`` by zone design load (backlog #4), filters
  dangling pipe endpoints.  OPTICS partitioning / Delaunay pipes / MILP
  siting remain future work; heat-source sites stay empty.

Architecture decision D1 (spec §3) isolates IO in ``_load_matrices`` (NumPy .npz)
and ``_load_pipe_candidates`` (geopandas GPKG) so the rest of the module — and
all unit tests — stay pure-memory.

References
----------
- 设计推导 31：分层递阶优化架构
- ``docs/superpowers/specs/2026-07-18-scenario-builder-design.md``
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Protocol

import yaml
from pydantic import BaseModel

from contracts.physical import GB50736_ZONE_NAME, BuildingRecord, gb50736_zone_name
from contracts.scenario import (
    BuildingArchetypeRef,
    BuildingStats,
    ComfortConfig,
    EconomicParams,
    FuelPrices,
    HeatingSeason,
    HeatSourceSite,
    NetworkConfig,
    NetworkParams,
    OptimizationConfig,
    PipeDef,
    ReuseScoringConfig,
    ScenarioMeta,
    ScenarioModel,
    SitingConstraints,
    SpatialConfig,
    StationDef,
    SuperZoneConfig,
    TechnologyConfig,
    TechnologyOverride,
    TemporalConfig,
    ZoneConfig,
)
from thermanexus.physics.building import ARCHETYPES, Building1R1C
from thermanexus.profiling import profiling

# 制冷能力建筑类型（方案 D，2026-08-13）——溴化锂集中供冷服务对象：
# commercial/public/industrial 全量，**无论采暖**。供热仍只服务
# ``is_heated`` 子集（``building_archetypes``）。背景：供热网时代只聚合
# 采暖建筑 → LP 制冷需求按采暖子集生成，低估 9.2×（wuhan 实测：采暖集
# 8.6M m² vs 制冷存量 78.8M m²）。
_COOLING_BUILDING_TYPES: frozenset[str] = frozenset(
    {"commercial", "public", "industrial"}
)

logger = logging.getLogger(__name__)

DEFAULTS_PATH = Path("data/config/scenario_defaults.yaml")

# ---------------------------------------------------------------------------
# YAML defaults — validated Pydantic schema (spec §7)
# ---------------------------------------------------------------------------


class _FuelPricesYAML(BaseModel):
    """Fuel-price sub-tree of ``scenario_defaults.yaml``.

    Attributes
    ----------
    natural_gas_CNY_per_MWh : float
        Natural gas price [CNY/MWh LHV].
    biomass_CNY_per_MWh : float
        Biomass fuel price [CNY/MWh LHV].
    coal_CNY_per_MWh : float
        Coal price [CNY/MWh LHV].
    """

    natural_gas_CNY_per_MWh: float
    biomass_CNY_per_MWh: float
    coal_CNY_per_MWh: float


class _ArchetypeMappingYAML(BaseModel):
    """Archetype-mapping threshold sub-tree of ``scenario_defaults.yaml``.

    Attributes
    ----------
    u_wall_threshold : float
        U-wall threshold splitting 2001-2015 residential into heavy/light.
    heavy_eras : list[str]
        Construction eras mapped to the ``residential_heavy`` archetype.
    light_eras : list[str]
        Construction eras mapped to the ``residential_light`` archetype.
    """

    u_wall_threshold: float
    heavy_eras: list[str]
    light_eras: list[str]


class _ReuseScoringYAML(BaseModel):
    """Reuse-scoring weight sub-tree of ``scenario_defaults.yaml``.

    Attributes
    ----------
    spatial_weight : float
        Spatial-match weight.  Default 0.25 (equal weights, Σw = 1).
    temporal_weight : float
        Temporal-match weight.
    temperature_weight : float
        Temperature-match weight.
    economic_weight : float
        Economic-reuse weight.
    """

    spatial_weight: float = 0.25
    temporal_weight: float = 0.25
    temperature_weight: float = 0.25
    economic_weight: float = 0.25


class ScenarioDefaults(BaseModel):
    """Validated view over ``data/config/scenario_defaults.yaml``.

    Attributes
    ----------
    discount_rate : float
        Annual discount rate fallback when meta does not provide one.
    grid_emission_factor_tCO2_per_MWh : float
        Grid-average CO₂ emission factor fallback [tCO₂/MWh].
    fuel_prices : _FuelPricesYAML
        Per-fuel price fallbacks.
    electricity_price_CNY_per_MWh : float
        Flat electricity price fallback [CNY/MWh].
    u_wall_threshold : float
        U-wall threshold (convenience alias into ``archetype_mapping``).
    heavy_eras : list[str]
        Heavy eras (convenience alias into ``archetype_mapping``).
    light_eras : list[str]
        Light eras (convenience alias into ``archetype_mapping``).
    heating_season : dict[str, dict[str, str]]
        Climate-zone name → ``{start, end}`` table.
    enabled_sources : list[str]
        Heat-source technologies enabled by default.
    enabled_storage : list[str]
        Thermal-storage technologies enabled by default.
    carbon_price_CNY_per_tCO2 : float
        Carbon price for emissions costing [CNY/tCO2].  Non-zero values
        activate the carbon-tax terms in
        ``thermanexus.optimization.objectives.build_cost_objective``
        (guarded by ``if carbon_price > 0.0``).
    default_pipe_diameter_mm : float
        Default pipe inner diameter [mm] imposed on candidate-pipe segments
        **after an explicit warning** — used only when pipe sizing cannot
        run (e.g. a pipe's zone design load cannot be derived, so no
        diameter can be sized).  It is NOT the silent no-column fallback:
        ``_load_pipe_candidates`` returns unsized candidates (placeholder
        ``0.0``) when the ``pipe_candidates`` layer lacks a ``diameter_mm``
        column, and ``MultiZoneBuilder._build_pipes`` sizes them by design
        load (backlog #4).
    reuse_scoring : _ReuseScoringYAML
        Four-dimension reuse-score weights (default equal 0.25).
    """

    discount_rate: float
    grid_emission_factor_tCO2_per_MWh: float
    fuel_prices: _FuelPricesYAML
    electricity_price_CNY_per_MWh: float
    u_wall_threshold: float
    heavy_eras: list[str]
    light_eras: list[str]
    heating_season: dict[str, dict[str, str]]
    enabled_sources: list[str]
    enabled_storage: list[str]
    carbon_price_CNY_per_tCO2: float
    default_pipe_diameter_mm: float = 300.0
    reuse_scoring: _ReuseScoringYAML = _ReuseScoringYAML()


# ---------------------------------------------------------------------------
# City name → ASCII slug
# ---------------------------------------------------------------------------
# Scenario file names and meta.id MUST be ASCII (no Chinese / spaces) to avoid
# cross-platform path issues and to keep the registry manifest clean.  Composer
# knows these 7 cities; anything else falls back to a normalised ASCII form.

_CITY_SLUG: dict[str, str] = {
    "西安": "xian",
    "成都": "chengdu",
    "济南": "jinan",
    "酒泉": "jiuquan",
    "沈阳": "shenyang",
    "乌海": "wuhai",
    "武汉": "wuhan",
}


def _city_slug(city: str) -> str:
    """Return an ASCII slug for a composer city name."""
    if city in _CITY_SLUG:
        return _CITY_SLUG[city]
    # Fallback: strip CJK, lower-case, collapse non-alphanumerics to "-"
    asciiified = re.sub(r"[^\x00-\x7F]+", "", city).strip()
    if asciiified:
        return re.sub(r"[^a-zA-Z0-9]+", "-", asciiified).lower().strip("-")
    return re.sub(r"[^a-zA-Z0-9]+", "-", city).lower().strip("-") or "city"


# ---------------------------------------------------------------------------
# Loaders
# ---------------------------------------------------------------------------


def _load_scenario_defaults(path: str | Path = DEFAULTS_PATH) -> ScenarioDefaults:
    """Load and validate the tunable-defaults YAML.

    Parameters
    ----------
    path : str or Path
        Path to the YAML file.  Defaults to ``DEFAULTS_PATH``.

    Returns
    -------
    ScenarioDefaults
        Validated defaults.

    Raises
    ------
    ValueError
        If the YAML is missing a required top-level key.
    yaml.YAMLError, pydantic.ValidationError
        If the file fails to parse or validate.
    """
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    try:
        archetype = raw["archetype_mapping"]
        technologies = raw["technologies"]
        return ScenarioDefaults(
            discount_rate=raw["discount_rate"],
            grid_emission_factor_tCO2_per_MWh=raw["grid_emission_factor_tCO2_per_MWh"],
            fuel_prices=_FuelPricesYAML(**raw["fuel_prices"]),
            electricity_price_CNY_per_MWh=raw["electricity_price_CNY_per_MWh"],
            u_wall_threshold=archetype["u_wall_threshold"],
            heavy_eras=list(archetype["heavy_eras"]),
            light_eras=list(archetype["light_eras"]),
            heating_season=raw["heating_season"],
            enabled_sources=list(technologies["default_enabled_sources"]),
            enabled_storage=list(technologies["default_enabled_storage"]),
            carbon_price_CNY_per_tCO2=raw["carbon_price_CNY_per_tCO2"],
            reuse_scoring=_ReuseScoringYAML(**raw.get("reuse_scoring", {})),
        )
    except KeyError as exc:
        raise ValueError(
            f"scenario_defaults.yaml missing required top-level key {exc!r} "
            f"— check {Path(path).resolve()}"
        ) from exc


TYPE_LABELS = ["residential", "commercial", "industrial", "public"]
ERA_LABELS = ["pre-1980", "1980-2000", "2001-2015", "post-2015"]


def _load_matrices(city_dir: str | Path) -> list[BuildingRecord]:
    """Read building data from composer .npz matrices.

    Replaces the former ``_load_buildings`` which read from GPKG via
    geopandas.  The .npz file is produced by composer and contains dense
    per-building arrays keyed by column name (see ``_columns.json`` for
    the full mapping).  Building type and construction era are decoded
    from integer indices using the hard-coded ``TYPE_LABELS`` and
    ``ERA_LABELS`` lookup tables.

    Parameters
    ----------
    city_dir : str or Path
        Path to the city composer output directory (e.g.
        ``data/composed/city/西安``).  Must contain a single ``.npz`` file.

    Returns
    -------
    list[BuildingRecord]
        One record per building row.

    Raises
    ------
    FileNotFoundError
        If no ``.npz`` file exists in ``city_dir``.
    """
    import numpy as np

    city_dir = Path(city_dir)
    npz_files = sorted(city_dir.glob("*.npz"))
    if not npz_files:
        raise FileNotFoundError(f"No .npz file found in {city_dir}")
    npz_path = npz_files[0]

    data = np.load(npz_path)
    centroids = data["centroids"]
    archetype_idx = data["archetype_idx"]
    floor_area = data["floor_area"]
    footprint_area = data["footprint_area"]
    is_heated = data["is_heated"]
    zone_id = data["zone_id"]
    # Three-level hierarchy arrays (Phase 1 composer output).  Missing for
    # legacy composes → default every row to -1 (unassigned).
    station_id = data.get("station_id")
    super_zone_id = data.get("super_zone_id")

    n = len(floor_area)
    records: list[BuildingRecord] = []
    for i in range(n):
        type_idx = int(archetype_idx[i, 0])
        era_idx = int(archetype_idx[i, 1])
        records.append(
            BuildingRecord(
                building_id=i,
                building_type=TYPE_LABELS[type_idx],
                era=ERA_LABELS[era_idx],
                floor_area_m2=float(floor_area[i]),
                footprint_area_m2=float(footprint_area[i]),
                n_floors=1,
                centroid_lon=float(centroids[i, 0]),
                centroid_lat=float(centroids[i, 1]),
                is_heated=bool(is_heated[i]),
                zone_id=int(zone_id[i]),
                station_id=int(station_id[i]) if station_id is not None else -1,
                super_zone_id=(
                    int(super_zone_id[i]) if super_zone_id is not None else -1
                ),
            )
        )
    return records


def _load_meta(meta_path: str | Path) -> dict[str, Any]:
    """Read a city ``meta.json`` into a plain dict.

    Parameters
    ----------
    meta_path : str or Path
        Path to the ``_meta.json`` file.

    Returns
    -------
    dict[str, Any]
        Parsed JSON content.
    """
    result: dict[str, Any] = json.loads(Path(meta_path).read_text(encoding="utf-8"))
    return result


def _load_pipe_candidates(gpkg_path: str | Path) -> list[PipeDef]:
    """Read the optional ``pipe_candidates`` layer from a city GeoPackage.

    Contract (backlog #4): this is a pure loader — it has only the gpkg
    path, no load input.  When the layer carries an explicit
    ``diameter_mm`` column (composer materialises real GIS existing-pipe
    diameters there) the column value is honoured verbatim; when the
    column is absent (the common case — composer writes only ``from_zone``
    / ``to_zone`` / ``length_m``) candidates are returned as **unsized**
    placeholders (``diameter_mm == 0.0``) with an explicit warning.
    **No forge-level sizing** — diameter decisions move to ``optimization``
    (column generation / investment LP).

    Parameters
    ----------
    gpkg_path : str or Path
        Path to the ``.gpkg`` file.

    Returns
    -------
    list[PipeDef]
        Candidate pipe segments.  Empty list when the layer is absent
        (legacy single-zone composes) or on read failure.
    """
    import geopandas as gpd

    if not Path(gpkg_path).exists():
        logger.warning("gpkg not found: %s", gpkg_path)
        return []
    try:
        gdf = gpd.read_file(gpkg_path, layer="pipe_candidates")
    except Exception as exc:
        logger.error("Failed to read pipe_candidates from %s: %s", gpkg_path, exc)
        return []

    # If the layer carries an explicit diameter column, honour it;
    # otherwise return unsized candidates (placeholder 0.0) with an
    # explicit warning — never a silent default diameter.
    has_diameter_col = "diameter_mm" in gdf.columns
    if not has_diameter_col:
        logger.warning(
            "pipe_candidates layer %s has no diameter_mm column — candidates "
            "are unsized (placeholder 0.0); diameter decisions move to "
            "optimization (column generation), NOT forge-level sizing",
            gpkg_path,
        )

    pipes: list[PipeDef] = []
    for row in gdf.itertuples():
        try:
            # 待定径占位 0.0（无列）或列值（有列）
            diameter_mm = (
                float(getattr(row, "diameter_mm", 0.0)) if has_diameter_col else 0.0
            )
            pipes.append(
                PipeDef(
                    from_zone=str(getattr(row, "from_zone", "")),
                    to_zone=str(getattr(row, "to_zone", "")),
                    length_m=float(getattr(row, "length_m", 0.0)),
                    diameter_mm=diameter_mm,
                )
            )
        except Exception:
            continue
    return pipes


def _load_legacy(city_dir: str | Path) -> dict[str, Any] | None:
    """Read the optional legacy_meta.json from a composer city directory.

    The composer ``legacy`` CLI writes ``{city}_legacy_meta.json``
    describing the city's 存量资产 (existing heat sources, pipes,
    substations).  Returns ``None`` when the file is absent or unreadable —
    all consumers treat ``None`` as "no legacy assets" (zero behaviour
    change).

    Parameters
    ----------
    city_dir : str or Path
        Path to the city composer output directory (e.g.
        ``data/composed/city/西安``).  Must contain at most one
        ``*_legacy_meta.json`` file.

    Returns
    -------
    dict[str, Any] or None
        Parsed legacy metadata, or ``None`` when the file is absent or
        fails to parse (JSON error or read error).
    """
    city_dir = Path(city_dir)
    for meta in city_dir.glob("*_legacy_meta.json"):
        try:
            doc: dict[str, Any] = json.loads(meta.read_text(encoding="utf-8"))
            return doc
        except (json.JSONDecodeError, OSError):
            logger.warning("Failed to parse legacy meta %s", meta)
            return None
    return None


# ---------------------------------------------------------------------------
# Zone design load (backlog #4 — pipe sizing input)
# ---------------------------------------------------------------------------

_DEFAULT_DESIGN_T_OUTDOOR_C = -5.0
"""采暖设计室外温度 [°C]（GB 50736 附录 A 寒冷区代表值，西安 ≈ -5.2°C）。

城市特定设计温度暂未从 composer meta 注入——保持默认参数，调用方
（未来可从 meta / 场景温度制度）显式覆盖。
"""

_NETWORK_PARAMS_DEFAULTS = NetworkParams()
"""NetworkParams() 默认实例——``_build_pipes`` 供回水温度默认值单一来源。

``NetworkParams`` 默认温度变更时自动跟随，避免在 ``_build_pipes``
签名与 ``build()`` 构造处重复硬编码（review 意见）。
"""


def _zone_design_load_mw(zone: ZoneConfig, t_outdoor_design_c: float) -> float:
    """推 zone 设计热负荷 [MW]（ARCHETYPES 稳态热平衡，W/m² × 面积）。

    路径：``ZoneConfig.building_archetypes``（type / count /
    ``total_floor_area_m2``）→ ``ARCHETYPES[type]`` 的 ``BuildingParams`` →
    ``Building1R1C.net_heat_demand(T_design, I_solar=0)`` 得稳态峰值
    [kW]（归一化到每 m²）→ 乘 archetype 供热面积求和 → MW。

    设计工况取无太阳得热（I_solar=0）——供热设计计算的保守口径，
    与 composer legacy 的热指标法（默认 55 W/m²）同源同量级
    （ARCHETYPES 对北方老住宅 @ -5°C 给出 ~87 W/m²，差异来自设计工况
    无太阳得热的保守处理）。未知 archetype 显式告警并跳过（该部分
    面积不计入——负荷偏保守，后续由调用方兜底）。

    Parameters
    ----------
    zone : ZoneConfig
        目标 zone（id 对应的 building_archetypes）。
    t_outdoor_design_c : float
        采暖设计室外温度 [°C]（GB 50736 附录 A）。

    Returns
    -------
    float
        Zone 设计热负荷 [MW]（≥ 0）。
    """
    total_mw = 0.0
    for ref in zone.building_archetypes:
        params = ARCHETYPES.get(ref.type)
        if params is None:
            logger.warning(
                "zone %s: unknown archetype %r — its floor area does not "
                "contribute to the design load", zone.id, ref.type,
            )
            continue
        per_m2_kw = (
            Building1R1C(params).net_heat_demand(t_outdoor_design_c)
            / params.floor_area_m2
        )
        total_mw += per_m2_kw * ref.total_floor_area_m2 / 1000.0
    return total_mw


# ---------------------------------------------------------------------------
# Mapper helpers (pure functions of meta + defaults)
# ---------------------------------------------------------------------------


def _map_building_type(
    gpkg_type: str,
    era: str | None,
    defaults: ScenarioDefaults,
    u_wall: float | None = None,
    climate_zone: str = "2",
) -> str:
    """Map a composer building record to an ``ARCHETYPES`` key (spec §6).

    Era-based residential splitting: ``pre-1980``/``1980-2000`` → heavy,
    ``post-2015`` → light, ``2001-2015`` split by the U-wall threshold
    when ``u_wall`` is available.  When ``u_wall`` is ``None`` (the common
    case after the .npz data-source migration), the ``2001-2015`` era
    defaults to the light archetype (modern construction with insulation)
    by using ``defaults.u_wall_threshold - 0.1`` as a sentinel.
    Climate zone selects the southern archetype family for southern cities.

    Parameters
    ----------
    gpkg_type : str
        Composer ``building_type`` (``residential``, ``commercial``,
        ``industrial``, ``public``).
    era : str or None
        Construction era, or ``None`` if unknown.
    defaults : ScenarioDefaults
        Provides ``u_wall_threshold``, ``heavy_eras``, ``light_eras``.
    u_wall : float or None, optional
        Area-weighted envelope U-value [W/(m²·K)].  ``None`` when building
        records come from .npz (no per-row thermal fields).
    climate_zone : str, optional
        GB 50736 climate-zone code, defaults to ``"2"`` (寒冷).

    Returns
    -------
    str
        An ``ARCHETYPES`` key.  Unknown ``gpkg_type`` falls back to
        ``"commercial"`` with a logged warning.
    """
    major = climate_zone.strip().rstrip("ABCD")
    if major not in GB50736_ZONE_NAME:
        logger.warning(
            "Unknown climate_zone %r (major %r), defaulting to 寒冷",
            climate_zone, major,
        )
    zone_name = gb50736_zone_name(climate_zone)
    is_southern = zone_name in {"夏热冬冷", "夏热冬暖", "温和"}

    if gpkg_type == "residential":
        if era in defaults.heavy_eras:
            return "southern_residential" if is_southern else "residential_heavy"
        if era in defaults.light_eras:
            return "southern_residential" if is_southern else "residential_light"
        if era in {"2001-2015"}:
            if u_wall is None:
                # npz 路径无 U 值：中间年代按现代轻质构造处理（见 docstring）
                return "southern_residential" if is_southern else "residential_light"
            heavy = u_wall > defaults.u_wall_threshold
            return "southern_residential" if is_southern else (
                "residential_heavy" if heavy else "residential_light"
            )
        # era is None → conservative default (heavy / southern_residential)
        return "southern_residential" if is_southern else "residential_heavy"
    if gpkg_type == "commercial":
        return "southern_commercial" if is_southern else "commercial"
    if gpkg_type == "industrial":
        return "industrial"
    if gpkg_type == "public":
        return "southern_commercial" if is_southern else "commercial"
    # Unknown → fallback + warning
    logger.warning("Unknown building_type %r, falling back to commercial", gpkg_type)
    return "commercial"


def _add_building_to_aggregation(
    agg: dict[str, list[float]], key: str, area: float,
) -> None:
    """Accumulate one building into an archetype bucket (count + area)."""
    entry = agg.get(key)
    if entry is None:
        agg[key] = [1.0, area]
    else:
        entry[0] += 1.0
        entry[1] += area


def _aggregate_archetypes(
    buildings: list[BuildingRecord],
    meta: dict[str, Any],
    defaults: ScenarioDefaults,
) -> dict[str, list[float]]:
    """Aggregate buildings into archetype buckets ``key -> [count, area]``.

    Shared aggregation core of the single-zone MVP partitioner——供热集与
    制冷集同款映射（``_map_building_type``，climate_zone 感知），只换
    建筑子集。
    """
    agg: dict[str, list[float]] = {}
    climate_zone = meta.get("climate_zone", "2")
    for b in buildings:
        _add_building_to_aggregation(
            agg,
            _map_building_type(
                b.building_type, b.era, defaults,
                u_wall=None, climate_zone=climate_zone,
            ),
            b.floor_area_m2,
        )
    return agg


def _archetype_refs(agg: dict[str, list[float]]) -> list[BuildingArchetypeRef]:
    """Archetype buckets → :class:`BuildingArchetypeRef` list (插入序不变)。"""
    return [
        BuildingArchetypeRef(
            type=k, count=int(c), total_floor_area_m2=round(a, 2),
        )
        for k, (c, a) in agg.items()
    ]


def _link_stations_to_zones(
    zones: list[ZoneConfig],
    stations: list[StationDef],
) -> None:
    """Populate each zone's ``stations`` field in-place (group by parent).

    Stations whose ``zone_id`` does not match any zone are silently dropped
    (defensive — should not happen for well-formed composer output).

    Parameters
    ----------
    zones : list[ZoneConfig]
        Zone configs to mutate in-place.
    stations : list[StationDef]
        All stations (flat list).
    """
    zone_ids = {z.id for z in zones}
    by_zone: dict[str, list[StationDef]] = {}
    for s in stations:
        if s.zone_id in zone_ids:
            by_zone.setdefault(s.zone_id, []).append(s)
    for z in zones:
        z.stations = by_zone.get(z.id, [])


def _full_flow_delta_p_pa(
    diameter_mm: float, length_m: float, *, delta_t: float,
) -> float:
    """管径满流压降 [Pa]：R(该管径 v_max 容量流量)·L（S1 泵耗同口径）。

    q = vel_cap_mw(d, v_max_dual_index(d))·1e6/(cp·ΔT)——该管径双指标流速
    上限下的容量流量；ΔP = specific_friction(q, d)·L。全部委托
    ``contracts.pipe_physics`` 原语，不手写第三份 R 公式（spec S2 §3.2）。
    """
    from contracts import pipe_physics as pp

    d_m = diameter_mm / 1000.0
    v_max = pp.v_max_dual_index(d_m)
    q_kg_s = (
        pp.vel_cap_mw(d_m, v_max, delta_t=delta_t) * 1e6
        / (pp.CP_J_PER_KG_K * delta_t)
    )
    return pp.specific_friction_pa_per_m(q_kg_s, d_m) * length_m


def backfill_pipe_delta_p_pa(
    pipes: list[PipeDef],
    *,
    delta_t: float = 30.0,
    peak_flow_mw: dict[int, float] | None = None,
    diameter_mm: dict[int, float] | None = None,
) -> list[PipeDef]:
    """按设计压降口径回填 ``PipeDef.delta_p_pa`` [Pa]（spec S2 §3.2）。

    公式链**显式引用 ``contracts.pipe_physics`` 单源模块**（防实现期手写
    第三份 R 公式），每管三种来源（回退链）：

    - 投资解管径 dict（``diameter_mm``，如
      ``optimization.solver.invested_pipe_diameters_mm`` 输出）：ΔP =
      specific_friction(该管径 v_max 容量流量)·L——与 S1 泵耗口径一致
      （满流压降）。
    - 投资解峰值流 dict（``peak_flow_mw``，如
      ``optimization.solver.invested_pipe_peak_flow_mw`` 输出）：w_p →
      d = diameter_for_flow_mm(w_p, v_max_dual_index(初始管径)) → ΔP =
      specific_friction(峰值流量 kg/s)·L——该管峰值流量下满流压降。
      "保守"仅相对逐时平均流口径（满流 > 平均）；w_p 超容量档时因定径
      更大、R 反而低于容量口径（如 2× 容量时约 0.65×），勿按"恒更大"
      理解。未提供 w_p 的管段回退初始管径路径。
    - 缺省（无投资解）：ΔP = specific_friction(初始管径 v_max 容量流量)·L
      ——S2 重生成落盘口径（重生成时无投资解，按初始管径计算）。

    v_max 取值：投资路径用**初始管径**的双指标流速上限（DN≥400 → 3.5 m/s；
    DN<400 → R≤300 Pa/m 反解）——与无投资路径在 w_p = 初始容量边界连续；
    不迭代求不动点（DN≥400 恒 3.5，DN<400 反解值随 d 变化 ~10% 量级，
    一次性取值足够且确定）。

    无法计算（长度 ≤ 0 / 初始管径 ≤ 0 待定径占位）的管段保持
    ``delta_p_pa=None``——不阻断回填（运行 LP 会回退初始管径计算路径）。

    Parameters
    ----------
    pipes : list[PipeDef]
        输入管段（不被就地修改——``model_copy`` 语义，与
        ``MultiZoneBuilder._build_pipes`` 一致）。
    delta_t : float, optional
        设计供回水温差 [K]，默认 30.0（75/45 场景温度制度，与
        ``pipe_physics`` 各原语默认一致）。
    peak_flow_mw : dict[int, float] or None, optional
        投资解每管峰值热流 [MW]（按 P 索引对齐；``solver``
        ``invested_pipe_peak_flow_mw`` 导出）。有值时用投资公式链。
    diameter_mm : dict[int, float] or None, optional
        投资解每管定径 [mm]（``solver.invested_pipe_diameters_mm`` 导出）。
        优先级高于 ``peak_flow_mw``（已有定径直接按定径管径容量流量口径）。

    Returns
    -------
    list[PipeDef]
        ``delta_p_pa`` 已回填的新 PipeDef 列表（长度与输入一致）。
    """
    from contracts import pipe_physics as pp

    result: list[PipeDef] = []
    for p, pipe in enumerate(pipes):
        if not (pipe.length_m > 0.0):
            result.append(pipe)
            continue
        # 优先级 1：投资解管径（S1 定径输出）——满流容量流量口径
        if diameter_mm is not None and diameter_mm.get(p, 0.0) > 0.0:
            result.append(
                pipe.model_copy(
                    update={
                        "delta_p_pa": _full_flow_delta_p_pa(
                            diameter_mm[p], pipe.length_m, delta_t=delta_t,
                        ),
                    },
                )
            )
            continue
        # 优先级 2：投资解 w_p 峰值流——定径 + 峰值流量满流口径
        # （初始管径 None 或 ≤ 0 时无 v_max 依据 → 落入缺省/跳过分支）
        if (
            peak_flow_mw is not None
            and peak_flow_mw.get(p, 0.0) > 0.0
            and pipe.diameter_mm is not None
            and pipe.diameter_mm > 0.0
        ):
            w_p = peak_flow_mw[p]
            d_m = (
                pp.diameter_for_flow_mm(
                    w_p,
                    pp.v_max_dual_index(pipe.diameter_mm / 1000.0),
                    delta_t=delta_t,
                )
                / 1000.0
            )
            q_kg_s = w_p * 1e6 / (pp.CP_J_PER_KG_K * delta_t)
            result.append(
                pipe.model_copy(
                    update={
                        "delta_p_pa": pp.specific_friction_pa_per_m(
                            q_kg_s, d_m,
                        )
                        * pipe.length_m,
                    },
                )
            )
            continue
        # 优先级 3（缺省）：初始管径 v_max 容量流量（重生成落盘口径）
        # 不定径（diameter_mm=None）→ 跳过，保持 delta_p_pa=None
        if pipe.diameter_mm is not None and pipe.diameter_mm > 0.0:
            result.append(
                pipe.model_copy(
                    update={
                        "delta_p_pa": _full_flow_delta_p_pa(
                            pipe.diameter_mm, pipe.length_m, delta_t=delta_t,
                        ),
                    },
                )
            )
            continue
        result.append(pipe)
    return result


# ---------------------------------------------------------------------------
# ScenarioBuilder — abstract Protocol + concrete build orchestration
# ---------------------------------------------------------------------------


class ScenarioBuilder(Protocol):
    """Builder that turns composer output into a validated ``ScenarioModel``.

    Subclasses override ``_partition_zones`` / ``_build_pipes`` /
    ``_build_sites`` to change spatial-layout strategy (spec §10).
    """

    defaults: ScenarioDefaults
    """Tunable defaults loaded from ``scenario_defaults.yaml`` (spec §7)."""

    def build(
        self,
        city: str,
        buildings: list[BuildingRecord],
        meta: dict[str, Any],
        catalogue: Any = None,
        pipe_candidates: list[PipeDef] | None = None,
    ) -> ScenarioModel:
        """Assemble the full scenario from composer data.

        Parameters
        ----------
        city : str
            City name, e.g. ``"西安"``.
        buildings : list[BuildingRecord]
            Building records (typically from ``_load_matrices``).
        meta : dict
            City metadata (typically from ``_load_meta``).
        catalogue : any, optional
            Reserved for a future ``TechnoEconomicConfig`` injection — unused
            in the MVP.
        pipe_candidates : list[PipeDef] or None
            Precomputed inter-zone pipe candidates (typically from
            ``_load_pipe_candidates``).  When ``None`` the builder falls
            back to an empty pipe network.

        Returns
        -------
        ScenarioModel
            Validated scenario.  Construction runs full Pydantic validation.
        """
        with profiling.timed("forge.builder.zone"):
            zones = self._partition_zones(buildings, meta)
            # Three-level hierarchy (Phase 3): stations + super-zones.
            # Base-class stubs return empty lists — MultiZoneBuilder overrides.
            stations = self._partition_stations(buildings, meta)
            super_zones = self._aggregate_zones_to_super_zones(zones, buildings)
            # Link stations into their parent zones (populate zone.stations).
            if stations:
                _link_stations_to_zones(zones, stations)
        # 温度制度在 build() 单一构造，供 pipe sizing 与 ScenarioModel 共用——
        # 未来从 meta 读温度只需改这一处。
        network_params = NetworkParams()
        with profiling.timed("forge.builder.pipe"):
            pipes = self._build_pipes(
                zones, pipe_candidates,
                supply_temp_c=network_params.supply_temp_C,
                return_temp_c=network_params.return_temp_C,
            )
            # S2 T2（spec §3.2）：重生成落盘口径——按初始管径回填每管设计压降
            # ΔP = R·L（此时无投资解；投资解路径由编排层调
            # ``backfill_pipe_delta_p_pa`` 传 solver 导出 dict 覆盖）。
            pipes = backfill_pipe_delta_p_pa(
                pipes,
                delta_t=network_params.supply_temp_C - network_params.return_temp_C,
            )
            # pipe investment decision (build/not-build): forge-level filter.
            # base class identity; MultiZoneBuilder overrides to apply decision.
            pipes = self._apply_pipe_investment_decision(zones, pipes, meta)

            # 二次网（intra-station 配热管网）：每 station 独立优化
            secondary_pipes = self._build_secondary_pipes(
                zones, meta, buildings=buildings,
            )
            pipes = pipes + secondary_pipes  # 合并一二级网
        sites: list[Any] = self._build_sites(zones)
        return ScenarioModel(
            meta=self._map_meta(city, meta),
            spatial=SpatialConfig(
                zones=zones,
                network=NetworkConfig(pipes=pipes),
                heat_source_sites=sites,
                stations=stations,
                super_zones=super_zones,
            ),
            temporal=self._map_temporal(meta),
            comfort=ComfortConfig(),
            economic=self._map_economic(meta),
            network_params=network_params,
            technologies=self._map_technologies(),
            optimization=OptimizationConfig(),
            reuse_scoring=self._map_reuse_scoring(meta),
            building_stats=self._map_building_stats(meta),
        )
    def _partition_zones(
        self, buildings: list[BuildingRecord], meta: dict[str, Any],
    ) -> list[ZoneConfig]:
        """Partition buildings into spatial zones."""
        ...

    def _partition_stations(
        self, buildings: list[BuildingRecord], meta: dict[str, Any],
    ) -> list[StationDef]:
        """Partition buildings into atomic stations (three-level hierarchy).

        Base-class stub — returns an empty list.  Override in subclasses
        that consume composer ``station_id`` (e.g. ``MultiZoneBuilder``).
        """
        return []

    @staticmethod
    def _aggregate_zones_to_super_zones(
        zones: list[ZoneConfig],
        buildings: list[BuildingRecord],
    ) -> list[SuperZoneConfig]:
        """Aggregate zones into super-zones (three-level hierarchy).

        Base-class stub — returns an empty list.  Override in subclasses
        that consume composer ``super_zone_id`` (e.g. ``MultiZoneBuilder``).
        """
        return []

    def _build_pipes(
        self,
        zones: list[ZoneConfig],
        pipe_candidates: list[PipeDef] | None = None,
        *,
        supply_temp_c: float = _NETWORK_PARAMS_DEFAULTS.supply_temp_C,
        return_temp_c: float = _NETWORK_PARAMS_DEFAULTS.return_temp_C,
        t_outdoor_design_c: float = _DEFAULT_DESIGN_T_OUTDOOR_C,
    ) -> list[PipeDef]:
        """Build the inter-zone pipe network.

        Parameters
        ----------
        zones : list[ZoneConfig]
            Partitioned zones (sized pipes are derived from their design loads).
        pipe_candidates : list[PipeDef] or None
            Composer candidate segments.  Unsized candidates (``diameter_mm``
            == 0.0, from a gpkg without a ``diameter_mm`` column) are sized
            here by zone design load; explicitly-diametered candidates are
            honoured verbatim.
        supply_temp_c : float
            Design supply temperature [°C] (scenario temperature regime;
            defaults mirror ``NetworkParams()``).
        return_temp_c : float
            Design return temperature [°C] — ΔT drives pipe sizing
            (defaults mirror ``NetworkParams()``).
        t_outdoor_design_c : float
            Design outdoor temperature [°C] for zone design-load derivation
            (GB 50736 附录 A cold-zone representative value by default).
        """
        ...

    def _build_secondary_pipes(
        self,
        zones: list[ZoneConfig],
        meta: dict[str, Any],
        buildings: list[Any] | None = None,
    ) -> list[PipeDef]:
        """生成二次管网（intra-zone / intra-station 配热管网）。

        从 composer meta 读取建筑坐标 + 换热站位置，
        调用 topology_secondary.py 的 NSGA-II 优化。
        无代理模型时退化为 MST + 经济比摩阻（快速模式）。

        三层次架构（Phase 3）：当 zone 内含 stations 且传入 buildings 时，
        按 station 粒度独立优化二次网（entry = 该 station 的换热站）；
        否则回退到 zone 粒度（向后兼容）。

        Parameters
        ----------
        zones : list[ZoneConfig]
            分区后的 zone 列表。
        meta : dict[str, Any]
            City metadata（含建筑坐标）。
        buildings : list or None
            建筑记录列表（预留，子类可覆写使用）。

        Returns
        -------
        list[PipeDef]
            二次网管段（level="secondary"）。
        """
        from thermanexus.forge.topology_secondary import (
            generate_secondary_candidates,
            optimize_secondary_network,
        )

        secondary_pipes: list[PipeDef] = []
        # 构建 building_id → station_id 映射（用于 station 粒度分组）
        bid_to_sid: dict[str, str] = {}
        if buildings is not None:
            for b in buildings:
                if b.station_id >= 0:
                    bid_to_sid[str(b.building_id)] = str(b.station_id)

        for zone in zones:
            zone_building_coords = self._extract_building_coords(meta, zone.id)
            zone_entry_nodes = self._extract_entry_nodes(meta, zone.id)

            # 判断是否可以按 station 粒度优化
            if zone.stations and bid_to_sid:
                # Station 粒度：每个 station 独立运行 NSGA-II
                pipes = self._build_station_secondary_pipes(
                    zone, zone_building_coords, zone_entry_nodes,
                )
                secondary_pipes.extend(pipes)
            else:
                # Zone 粒度（向后兼容 / 无 station 时回退）
                building_nodes = list(zone_building_coords.keys())
                if not building_nodes or not zone_entry_nodes:
                    continue
                candidates = generate_secondary_candidates(
                    building_nodes, zone_entry_nodes, zone_building_coords,
                )
                if not candidates:
                    continue
                result = optimize_secondary_network(
                    zone_id=zone.id,
                    building_nodes=building_nodes,
                    entry_nodes=zone_entry_nodes,
                    candidate_edges=candidates,
                    zone_design_load_mw=_zone_design_load_mw(zone),
                    supply_temp_C=60.0,
                    return_temp_C=40.0,
                    surrogate=None,
                    solve_fn=None,
                )
                if getattr(result, "is_feasible", False):
                    secondary_pipes.extend(getattr(result, "pipes", []))

        return secondary_pipes

    def _build_station_secondary_pipes(
        self,
        zone: ZoneConfig,
        zone_building_coords: dict[str, tuple[float, float]],
        zone_entry_nodes: list[str],
    ) -> list[PipeDef]:
        """Per-station secondary network NSGA-II optimization.

        Filters zone building coords to each station's buildings, uses the
        station centroid as the entry node, and runs NSGA-II independently.

        Parameters
        ----------
        zone : ZoneConfig
            Parent zone (must have ``stations`` populated).
        zone_building_coords : dict[str, tuple[float, float]]
            All building coords in this zone.
        zone_entry_nodes : list[str]
            Substation IDs in this zone (fallback entry).

        Returns
        -------
        list[PipeDef]
            Secondary pipes for all stations in this zone.
        """
        from thermanexus.forge.topology_secondary import (
            generate_secondary_candidates,
            optimize_secondary_network,
        )

        # 构建 building_id → station_id 映射（从 zone 的 buildings 聚合推断）
        # 这里用 station 自身坐标作为 entry，building coords 按距离分配到最近 station
        stations = zone.stations
        if not stations:
            return []

        secondary_pipes: list[PipeDef] = []
        # 每个 building 分配到最近的 station
        station_buildings: dict[str, dict[str, tuple[float, float]]] = {
            s.id: {} for s in stations
        }
        for b_id, coord in zone_building_coords.items():
            nearest = min(
                stations,
                key=lambda s: (coord[0] - s.centroid_lat) ** 2
                + (coord[1] - s.centroid_lon) ** 2,
            )
            station_buildings[nearest.id][b_id] = coord

        for station in stations:
            coords = station_buildings[station.id]
            building_nodes = list(coords.keys())
            if not building_nodes:
                continue
            # entry = station 自身（用 station id 作为 entry node）
            entry_nodes = [station.id, *zone_entry_nodes]
            candidates = generate_secondary_candidates(
                building_nodes, entry_nodes, coords,
            )
            if not candidates:
                continue
            result = optimize_secondary_network(
                zone_id=station.id,
                building_nodes=building_nodes,
                entry_nodes=entry_nodes,
                candidate_edges=candidates,
                zone_design_load_mw=_zone_design_load_mw(zone) / max(len(stations), 1),
                supply_temp_C=60.0,
                return_temp_C=40.0,
                surrogate=None,
                solve_fn=None,
            )
            if getattr(result, "is_feasible", False):
                secondary_pipes.extend(getattr(result, "pipes", []))

        return secondary_pipes

    @staticmethod
    def _extract_building_coords(
        meta: dict[str, Any],
        zone_id: str,
    ) -> dict[str, tuple[float, float]]:
        """从 composer meta 提取 zone 内建筑坐标 {node_id: (lat, lon)}。"""
        zones_list = meta.get("zones", [])
        if not zones_list:
            return {}
        for z_data in zones_list:
            if z_data.get("zone_id") == zone_id:
                buildings = z_data.get("building_data", {})
                coords: dict[str, tuple[float, float]] = {}
                for b_id, b_data in buildings.items():
                    lat = b_data.get("lat")
                    lon = b_data.get("lon")
                    if lat is not None and lon is not None:
                        coords[b_id] = (float(lat), float(lon))
                return coords
        return {}

    @staticmethod
    def _extract_entry_nodes(
        meta: dict[str, Any],
        zone_id: str,
    ) -> list[str]:
        """从 composer meta 提取 zone 内 entry node ID 列表。

        读取 ``meta["zones"][i]["substations"]``（热力站）+
        ``meta["zones"][i].get("heat_sources", [])``（热源）+
        ``meta["zones"][i].get("storage_units", [])``（储热）。

        Part B: 热源/储热与热力站同级——都作为二次网 entry_nodes。
        """
        zones_list = meta.get("zones", [])
        for z_data in zones_list:
            if str(z_data.get("zone_id")) == str(zone_id):
                entry_ids: list[str] = []
                # 热力站（substations）
                for s in z_data.get("substations", []):
                    if "id" in s:
                        entry_ids.append(s["id"])
                # 热源（heat_sources）
                for s in z_data.get("heat_sources", []):
                    if "id" in s:
                        entry_ids.append(s["id"])
                # 储热（storage_units）
                for s in z_data.get("storage_units", []):
                    if "id" in s:
                        entry_ids.append(s["id"])
                return entry_ids
        return []


    @staticmethod
    def _zone_design_load_mw(zone: ZoneConfig) -> float:
        """估算 zone 设计热负荷 [MW]。"""
        # 简化：用 zone 峰值热负荷（查表或计算）
        peak = getattr(zone, "peak_heat_load_mw", None)
        if peak is not None:
            return float(peak)
        # 回退：用 zone 建筑面积 × 热密度估算
        area_m2 = getattr(zone, "total_floor_area_m2", 0.0)
        heat_density_w_per_m2 = 50.0  # W/m²（典型值）
        return area_m2 * heat_density_w_per_m2 / 1e6

    def _build_sites(self, zones: list[ZoneConfig]) -> list[HeatSourceSite]:
        """Select heat-source sites."""
        ...

    def _map_meta(self, city: str, meta: dict[str, Any]) -> ScenarioMeta:
        """Build scenario metadata (spec Task 4 Step 4).

        ``station_id`` is carried through from the composer ``meta.json`` so
        the optimisation API can resolve ``(lat, lat)`` from the static
        station registry instead of falling back to a hard-coded Beijing
        coordinate.
        """
        zone_name = gb50736_zone_name(meta.get("climate_zone", "2"))
        return ScenarioMeta(
            id=f"{_city_slug(city)}-001",
            name=meta.get("city", city),
            description=(
                f"{meta.get('city', city)} 由 composer 产出经 scenario_builder"
                " 自动生成的单 zone 场景（供热规划寻优）。"
            ),
            tags=[zone_name],
            base_preset="",
            created="",
            station_id=meta.get("station_id"),
            center_lat=meta.get("center_lat"),
            center_lon=meta.get("center_lon"),
        )

    def _map_temporal(self, meta: dict[str, Any]) -> TemporalConfig:
        """Resolve heating-season dates from the climate zone (spec §8).

        Raises
        ------
        ValueError
            If the climate zone has ``start == "none"`` — the city has no
            district-heating season and must override ``temporal.heating_season``
            explicitly (yaml policy encoded in spec §7).
        """
        zone_name = gb50736_zone_name(meta.get("climate_zone", "2"))
        logger.info(
            "%s: heating season from defaults (zone=%s start=%s end=%s)",
            meta.get("city", ""), zone_name,
            self.defaults.heating_season[zone_name]["start"],
            self.defaults.heating_season[zone_name]["end"],
        )
        season = self.defaults.heating_season[zone_name]
        if season["start"] == "none":
            city = meta.get("city", "")
            raise ValueError(
                f"City {city!r} climate zone {zone_name!r} has no heating season"
                " — override temporal.heating_season explicitly",
            )
        return TemporalConfig(
            heating_season=HeatingSeason(start=season["start"], end=season["end"]),
            time_resolution_h=1,
            n_typical_days=12,
        )

    def _map_economic(self, meta: dict[str, Any]) -> EconomicParams:
        """Build economic parameters with meta → YAML → fallback precedence.

        Precedence per field (spec §7):

        - ``discount_rate`` / ``grid_emission_factor``: YAML only (meta never
          generates them) → hard-coded fallback if YAML also missing.
        - ``fuel_prices.natural_gas|biomass|coal``: ``meta["energy_prices"]``
          if not ``None`` → YAML → hard-coded fallback.
        - ``electricity_price``: ``meta["energy_prices"]["electricity_flat"]``
          → YAML.
        - ``carbon_price``: from ``scenario_defaults.yaml``
          (``carbon_price_CNY_per_tCO2``), non-zero default ~80 CNY/tCO2
          (spec §5, D1).  Previously hard-coded 0.0 — resolved by this change.
        - ``electricity_price_profile``: ``meta["energy_prices"].get(
          "electricity_tou_8760h")`` passed through as-is.
        """
        prices = meta.get("energy_prices") or {}
        dp = self.defaults

        def _resolve(key: str, fallback: float) -> float:
            """Pull ``key`` from meta energy_prices, fall back to YAML default."""
            val = prices.get(key)
            if val is None:
                logger.info(
                    "%s meta.energy_prices.%s is None — using YAML default %.2f",
                    meta.get("city", ""), key, fallback,
                )
                return fallback
            return float(val)

        gas = _resolve("gas_price_CNY_per_MWh", dp.fuel_prices.natural_gas_CNY_per_MWh)
        coal = _resolve("coal_price_CNY_per_MWh", dp.fuel_prices.coal_CNY_per_MWh)
        biomass = _resolve(
            "biomass_price_CNY_per_MWh", dp.fuel_prices.biomass_CNY_per_MWh
        )
        elec = _resolve("electricity_flat", dp.electricity_price_CNY_per_MWh)

        return EconomicParams(
            discount_rate=dp.discount_rate,
            fuel_prices=FuelPrices(
                natural_gas_CNY_per_MWh=gas,
                biomass_CNY_per_MWh=biomass,
                coal_CNY_per_MWh=coal,
            ),
            electricity_price_CNY_per_MWh=elec,
            grid_emission_factor_tCO2_per_MWh=dp.grid_emission_factor_tCO2_per_MWh,
            carbon_price_CNY_per_tCO2=dp.carbon_price_CNY_per_tCO2,
            electricity_price_profile=prices.get("electricity_tou_8760h"),
        )

    def _map_technologies(self) -> TechnologyConfig:
        """Build the enabled-technology set from the YAML defaults (spec §9).

        Every technology is emitted with ``enabled=True``,
        ``is_existing=False``, empty ``overrides`` — the LP decides what to
        invest in.  The builder never prunes by climate zone.
        """
        logger.debug(
            "technologies: enabled_sources=%s enabled_storage=%s (from defaults)",
            self.defaults.enabled_sources,
            self.defaults.enabled_storage,
        )
        sources = {
            sid: TechnologyOverride(enabled=True, is_existing=False, overrides={})
            for sid in self.defaults.enabled_sources
        }
        storage = {
            sid: TechnologyOverride(enabled=True, is_existing=False, overrides={})
            for sid in self.defaults.enabled_storage
        }
        return TechnologyConfig(sources=sources, storage=storage)

    def _map_reuse_scoring(self, meta: dict[str, Any]) -> ReuseScoringConfig:
        """Build reuse-scoring weights with meta → YAML default precedence.

        ``meta["reuse_scoring"]`` (dict, snake_case or camelCase keys) wins
        per-field when present; missing fields fall back to the equal 0.25
        defaults from ``scenario_defaults.yaml``.  The builder always
        materialises concrete values (never ``None``) so the produced
        scenario JSON is self-describing for the analysis layer's
        ``_resolve_weights``.
        """
        defaults = self.defaults.reuse_scoring
        explicit = ReuseScoringConfig(**(meta.get("reuse_scoring") or {}))
        return ReuseScoringConfig(
            spatial_weight=(
                explicit.spatial_weight
                if explicit.spatial_weight is not None
                else defaults.spatial_weight
            ),
            temporal_weight=(
                explicit.temporal_weight
                if explicit.temporal_weight is not None
                else defaults.temporal_weight
            ),
            temperature_weight=(
                explicit.temperature_weight
                if explicit.temperature_weight is not None
                else defaults.temperature_weight
            ),
            economic_weight=(
                explicit.economic_weight
                if explicit.economic_weight is not None
                else defaults.economic_weight
            ),
        )

    def _map_building_stats(self, meta: dict[str, Any]) -> BuildingStats | None:
        """Build zone-level static thermal indicators from composer meta.

        Assembles the ``building_stats`` block (composer pipeline
        ``_compute_building_stats``, keyed ``zone_<id>``) into the
        ``ScenarioModel`` verbatim — 存在才装：meta 无该块（老 compose / 单
        zone 城市）或块为空 dict 时返回 ``None``，与 meta_writer
        ``if building_stats`` 同口径。注意 composer 对 0 供热建筑城市写的是
        **9 键骨架 dict（全空值）**（``_compute_building_stats`` 早退，truthy）
        ——forge 照装为全空 BuildingStats 而非 ``None``；空 dict/缺块才
        → ``None``。该分支真实场景几乎不可达（LP 未消费此块）。

        LP 公式零消费（2026-08-10 spec §6.2）——该块仅为优化层预备
        （负荷校准 / 公式原型验证），下游以 ``is not None`` 判断可用性。
        例外（2026-08-15 制冷闭环 b1）：``ach_floor_area_weighted`` /
        ``shgc_floor_area_weighted`` 经此块透传并被 ``data.demand`` 冷却
        分支消费。None 语义：缺块 / 缺键 → 对应值 None（demand 回退
        archetype，旧场景零影响）——``BuildingStats(**raw)`` 自动带过
        两字段（缺键 → 空 dict），无额外映射代码。
        """
        raw = meta.get("building_stats")
        if not raw:
            return None
        return BuildingStats(**raw)


def _gas_available_from_meta(meta: dict[str, Any]) -> dict[str, bool]:
    """Extract per-zone gas availability from composer zone_stats.

    Composer writes ``gas_available`` per zone into ``zone_stats`` (produced
    by ``classify_zones_urban_rural`` for multi-center virtual cities).
    Returns ``{}`` when absent (real cities, single-center) so the default
    ``SitingConstraints(gas_available=True)`` applies.
    """
    zone_stats = meta.get("zone_stats")
    if not zone_stats:
        return {}
    return {
        str(zs["zone_id"]): bool(zs.get("gas_available", True))
        for zs in zone_stats
    }


# ---------------------------------------------------------------------------
# SingleZoneBuilder — MVP (spec §10)
# ---------------------------------------------------------------------------


class SingleZoneBuilder:
    """MVP builder: aggregate the whole city into one zone.

    Inherits the ``build`` orchestration and all seven mapping helpers from
    the :class:`ScenarioBuilder` Protocol, overriding only the three spatial
    methods — which all degenerate for the single-zone case.
    """

    def __init__(
        self,
        defaults_yaml: str | Path = DEFAULTS_PATH,
        *,
        defaults: ScenarioDefaults | None = None,
    ) -> None:
        self.defaults = defaults if defaults is not None else _load_scenario_defaults(defaults_yaml)

    # Delegate orchestration + mappings to the shared implementation.
    # ``forge`` favours functions over inheritance, so we compose explicitly.
    build = ScenarioBuilder.build
    _map_meta = ScenarioBuilder._map_meta
    _map_temporal = ScenarioBuilder._map_temporal
    _map_economic = ScenarioBuilder._map_economic
    _map_technologies = ScenarioBuilder._map_technologies
    _map_reuse_scoring = ScenarioBuilder._map_reuse_scoring

    @staticmethod
    def _extract_building_coords(meta, zone_id):
        return ScenarioBuilder._extract_building_coords(meta, zone_id)

    @staticmethod
    def _extract_entry_nodes(meta, zone_id):
        return ScenarioBuilder._extract_entry_nodes(meta, zone_id)

    @staticmethod
    def _zone_design_load_mw(zone):
        return ScenarioBuilder._zone_design_load_mw(zone)

    def _build_secondary_pipes(self, zones, meta, buildings=None):
        return ScenarioBuilder._build_secondary_pipes(
            self, zones, meta, buildings=buildings,
        )
    _map_building_stats = ScenarioBuilder._map_building_stats

    # Three-level hierarchy stubs (Phase 3): delegate to base-class no-ops.
    _partition_stations = ScenarioBuilder._partition_stations

    @staticmethod
    def _aggregate_zones_to_super_zones(zones, buildings):
        return ScenarioBuilder._aggregate_zones_to_super_zones(zones, buildings)

    def _apply_pipe_investment_decision(
        self,
        zones: list[ZoneConfig],
        pipes: list[PipeDef],
        meta: dict[str, Any],
    ) -> list[PipeDef]:
        """Pipe investment decision hook (single zone: identity, no pipes)."""
        return pipes

    def _partition_zones(
        self, buildings: list[BuildingRecord], meta: dict[str, Any],
    ) -> list[ZoneConfig]:
        """Aggregate all heated buildings into a single zone (spec §6).

        Buildings with ``is_heated == False`` are excluded from the heating
        set — they generate no heat demand.  Each archetype key becomes one
        :class:`BuildingArchetypeRef`.

        方案 D（2026-08-13）：制冷能力建筑（commercial/public/industrial
        全量，**无论采暖**——溴化锂集中供冷服务对象）另聚为
        ``cooling_building_archetypes``（与供热集同款映射）；无制冷能力
        建筑时制冷集为空列表。
        """
        heated = [b for b in buildings if b.is_heated]
        cooling = [
            b for b in buildings if b.building_type in _COOLING_BUILDING_TYPES
        ]
        city = meta.get("city", "")
        return [
            ZoneConfig(
                id=city, name=city,
                building_archetypes=_archetype_refs(
                    _aggregate_archetypes(heated, meta, self.defaults)
                ),
                cooling_building_archetypes=_archetype_refs(
                    _aggregate_archetypes(cooling, meta, self.defaults)
                ),
            )
        ]

    def _build_pipes(
        self,
        zones: list[ZoneConfig],
        pipe_candidates: list[PipeDef] | None = None,
        *,
        supply_temp_c: float = _NETWORK_PARAMS_DEFAULTS.supply_temp_C,
        return_temp_c: float = _NETWORK_PARAMS_DEFAULTS.return_temp_C,
        t_outdoor_design_c: float = _DEFAULT_DESIGN_T_OUTDOOR_C,
    ) -> list[PipeDef]:
        """Single zone → no internal pipes (sizing parameters unused)."""
        return []

    def _build_sites(self, zones: list[ZoneConfig]) -> list[HeatSourceSite]:
        """Single zone → no heat-source sites (MVP)."""
        return []


# ---------------------------------------------------------------------------
# MultiZoneBuilder — Phase 2 placeholder (spec §10)
# ---------------------------------------------------------------------------


class MultiZoneBuilder:
    """Multi-zone assembler: composer zone_ids + sized pipe candidates.

    ``_partition_zones`` groups buildings by composer ``zone_id`` (one
    ``ZoneConfig`` per zone); ``_build_pipes`` keeps candidates whose
    endpoints exist, honours explicitly-diametered candidates and sizes
    unsized ones by zone design load at the scenario temperature regime
    (backlog #4); ``_build_sites`` stays empty (MILP siting deferred, D4).
    """

    def __init__(
        self,
        defaults_yaml: str | Path = DEFAULTS_PATH,
        *,
        defaults: ScenarioDefaults | None = None,
    ) -> None:
        self.defaults = defaults if defaults is not None else _load_scenario_defaults(defaults_yaml)

    build = ScenarioBuilder.build
    _map_meta = ScenarioBuilder._map_meta
    _map_temporal = ScenarioBuilder._map_temporal
    _map_economic = ScenarioBuilder._map_economic
    _map_technologies = ScenarioBuilder._map_technologies

    @staticmethod
    def _extract_building_coords(meta, zone_id):
        return ScenarioBuilder._extract_building_coords(meta, zone_id)

    @staticmethod
    def _extract_entry_nodes(meta, zone_id):
        return ScenarioBuilder._extract_entry_nodes(meta, zone_id)

    @staticmethod
    def _zone_design_load_mw(zone):
        return ScenarioBuilder._zone_design_load_mw(zone)

    def _build_secondary_pipes(self, zones, meta, buildings=None):
        return ScenarioBuilder._build_secondary_pipes(
            self, zones, meta, buildings=buildings,
        )
    _build_station_secondary_pipes = ScenarioBuilder._build_station_secondary_pipes
    _map_reuse_scoring = ScenarioBuilder._map_reuse_scoring
    _map_building_stats = ScenarioBuilder._map_building_stats

    def _partition_zones(
        self, buildings: list[BuildingRecord], meta: dict[str, Any],
    ) -> list[ZoneConfig]:
        """Partition buildings by their composer-assigned ``zone_id``.

        Each distinct ``zone_id`` becomes one :class:`ZoneConfig` whose
        archetypes are aggregated exactly like the single-zone MVP——双集：
        供热集 ``building_archetypes``（仅采暖，供热语义不变）+ 制冷集
        ``cooling_building_archetypes``（commercial/public/industrial
        全量，**无论采暖**，方案 D 2026-08-13）。仅含未采暖制冷能力建筑
        的 zone 也产 ZoneConfig（制冷集非空、供热集为空——集中供冷服务
        对象必须有归属 zone）。

        When composer outputs ``super_zone_id`` (Phase 3 three-level
        hierarchy), each zone's ``super_zone_id`` field is set to the
        dominant super-zone among its buildings.  Legacy composes (all
        ``super_zone_id == -1``) leave the field empty (backward compatible).
        """
        heated = [b for b in buildings if b.is_heated]
        cooling = [
            b for b in buildings if b.building_type in _COOLING_BUILDING_TYPES
        ]
        # zone_id -> archetype_key -> [count, floor_area]（供热集 / 制冷集）
        zones: dict[int, dict[str, list[float]]] = {}
        cooling_zones: dict[int, dict[str, list[float]]] = {}
        # zone_id -> super_zone_id vote count (for dominant super-zone)
        zone_super_votes: dict[int, dict[int, int]] = {}
        climate_zone = meta.get("climate_zone", "2")
        for b in heated:
            _add_building_to_aggregation(
                zones.setdefault(b.zone_id, {}),
                _map_building_type(
                    b.building_type, b.era, self.defaults,
                    u_wall=None, climate_zone=climate_zone,
                ),
                b.floor_area_m2,
            )
            if b.super_zone_id >= 0:
                zone_super_votes.setdefault(b.zone_id, {})
                zone_super_votes[b.zone_id][b.super_zone_id] = (
                    zone_super_votes[b.zone_id].get(b.super_zone_id, 0) + 1
                )
        for b in cooling:
            _add_building_to_aggregation(
                cooling_zones.setdefault(b.zone_id, {}),
                _map_building_type(
                    b.building_type, b.era, self.defaults,
                    u_wall=None, climate_zone=climate_zone,
                ),
                b.floor_area_m2,
            )
            if b.super_zone_id >= 0:
                zone_super_votes.setdefault(b.zone_id, {})
                zone_super_votes[b.zone_id][b.super_zone_id] = (
                    zone_super_votes[b.zone_id].get(b.super_zone_id, 0) + 1
                )

        # 城郊分类：从 zone_stats 读取逐 zone天然气可用性（composer 产出）
        zone_gas = _gas_available_from_meta(meta)

        def _dominant_super(zid: int) -> str:
            """Return dominant super-zone id for zone, or '' if none."""
            votes = zone_super_votes.get(zid)
            if not votes:
                return ""
            return str(max(votes, key=lambda k: votes[k]))

        zone_configs: list[ZoneConfig] = []
        for zid in sorted(zones.keys() | cooling_zones.keys()):
            zone_configs.append(
                ZoneConfig(
                    id=str(zid), name=str(zid),
                    building_archetypes=_archetype_refs(zones.get(zid, {})),
                    cooling_building_archetypes=_archetype_refs(
                        cooling_zones.get(zid, {})
                    ),
                    siting=SitingConstraints(gas_available=zone_gas.get(str(zid), True)),
                    super_zone_id=_dominant_super(zid),
                )
            )
        return zone_configs

    def _partition_stations(
        self, buildings: list[BuildingRecord], meta: dict[str, Any],
    ) -> list[StationDef]:
        """Group buildings by composer-assigned ``station_id`` → StationDef list.

        Each distinct ``station_id`` (>= 0) becomes one :class:`StationDef`
        whose centroid is the mean of its buildings' centroids.  The parent
        ``zone_id`` and ``super_zone_id`` are taken from the first building
        in each station (all buildings in a station share the same parents
        by construction).

        Legacy composes where every building has ``station_id == -1`` produce
        an empty list — the scenario falls back to zone-only hierarchy
        (backward compatible).

        Returns
        -------
        list[StationDef]
            Atomic stations sorted by station id.
        """
        import numpy as np

        # station_id -> list of building indices
        station_groups: dict[int, list[int]] = {}
        for i, b in enumerate(buildings):
            if b.station_id < 0:
                continue
            station_groups.setdefault(b.station_id, []).append(i)

        if not station_groups:
            return []

        stations: list[StationDef] = []
        for sid in sorted(station_groups):
            idxs = station_groups[sid]
            b0 = buildings[idxs[0]]
            lons = [buildings[i].centroid_lon for i in idxs]
            lats = [buildings[i].centroid_lat for i in idxs]
            stations.append(
                StationDef(
                    id=str(sid),
                    zone_id=str(b0.zone_id),
                    super_zone_id=(
                        str(b0.super_zone_id) if b0.super_zone_id >= 0 else ""
                    ),
                    centroid_lon=float(np.mean(lons)),
                    centroid_lat=float(np.mean(lats)),
                )
            )
        return stations

    @staticmethod
    def _aggregate_zones_to_super_zones(
        zones: list[ZoneConfig],
        buildings: list[BuildingRecord],
    ) -> list[SuperZoneConfig]:
        """Aggregate zones into super-zones using building ``super_zone_id``.

        Groups zones by their ``super_zone_id`` field (already set to the
        dominant super-zone by ``_partition_zones``).  Each super-zone's
        centroid is the mean of its member zones' building centroids.

        Legacy composes where every zone has ``super_zone_id == ""`` produce
        an empty list — the scenario falls back to zone-only hierarchy
        (backward compatible).

        Parameters
        ----------
        zones : list[ZoneConfig]
            Partitioned zones (must have ``super_zone_id`` pre-populated).
        buildings : list[BuildingRecord]
            Building records (for centroid aggregation).

        Returns
        -------
        list[SuperZoneConfig]
            Super-zones sorted by id.
        """
        import numpy as np

        # super_zone_id -> list of zone configs
        sz_groups: dict[str, list[ZoneConfig]] = {}
        for z in zones:
            if not z.super_zone_id:
                continue
            sz_groups.setdefault(z.super_zone_id, []).append(z)

        if not sz_groups:
            return []

        # Pre-compute zone centroids from buildings for super-zone centroid
        zone_ids = {z.id for z in zones}
        zone_centroids: dict[str, tuple[float, float]] = {}
        zone_building_counts: dict[str, int] = {}
        for b in buildings:
            zid = str(b.zone_id)
            if zid not in zone_ids:
                continue
            prev = zone_centroids.get(zid)
            if prev is None:
                zone_centroids[zid] = (b.centroid_lon, b.centroid_lat)
                zone_building_counts[zid] = 1
            else:
                # Running mean to avoid storing all coordinates
                n = zone_building_counts[zid]
                zone_centroids[zid] = (
                    prev[0] + (b.centroid_lon - prev[0]) / (n + 1),
                    prev[1] + (b.centroid_lat - prev[1]) / (n + 1),
                )
                zone_building_counts[zid] = n + 1

        super_zones: list[SuperZoneConfig] = []
        for sz_id in sorted(sz_groups):
            member_zones = sz_groups[sz_id]
            # Super-zone centroid = mean of member zone centroids
            c_lon = float(np.mean([
                zone_centroids.get(z.id, (0.0, 0.0))[0] for z in member_zones
            ]))
            c_lat = float(np.mean([
                zone_centroids.get(z.id, (0.0, 0.0))[1] for z in member_zones
            ]))
            super_zones.append(
                SuperZoneConfig(
                    id=sz_id,
                    zones=member_zones,
                    centroid_lon=c_lon,
                    centroid_lat=c_lat,
                )
            )
        return super_zones

    def _build_pipes(
        self,
        zones: list[ZoneConfig],
        pipe_candidates: list[PipeDef] | None = None,
        *,
        supply_temp_c: float = _NETWORK_PARAMS_DEFAULTS.supply_temp_C,
        return_temp_c: float = _NETWORK_PARAMS_DEFAULTS.return_temp_C,
        t_outdoor_design_c: float = _DEFAULT_DESIGN_T_OUTDOOR_C,
    ) -> list[PipeDef]:
        """Return topology-only composer-produced pipe candidates (no sizing).

        Zone candidates that reference a non-existent zone id are dropped so
        the LP never sees a dangling pipe endpoint.

        **不定径**（列生成准备，dev-CG_Benders）：
        - Candidates carrying an explicit ``diameter_mm`` column value (> 0,
          composer materialised GIS existing-pipe diameters) are honoured
          verbatim.
        - Unsized candidates (placeholder 0.0 or ``None`` from a gpkg without
          the column) are returned as ``diameter_mm=None`` — **no forge-level
          sizing**.  Diameter decisions move to ``optimization`` (column
          generation / investment LP).
        - ``supply_temp_c`` / ``return_temp_c`` / ``t_outdoor_design_c`` are
          retained for API compatibility (caller ``build()`` passes them) but
          unused — sizing no longer happens here.
        """
        del supply_temp_c, return_temp_c, t_outdoor_design_c  # 不定径：参数仅保留 API 兼容
        if not pipe_candidates:
            return []
        valid_ids = {z.id for z in zones}
        pipes: list[PipeDef] = []
        for p in pipe_candidates:
            if p.from_zone not in valid_ids or p.to_zone not in valid_ids:
                continue
            if p.diameter_mm is not None and p.diameter_mm > 0.0:
                pipes.append(p)  # 有列路径：尊重 composer 物化直径
                continue
            # 不定径！列生成决定 → diameter_mm=None
            pipes.append(p.model_copy(update={"diameter_mm": None}))
        return pipes

    def _build_sites(self, zones: list[ZoneConfig]) -> list[HeatSourceSite]:
        """Heat-source site selection — MILP spec deferred (D4).

        Phase 2 leaves siting to a future spec; the candidate pipe network
        alone already enables multi-zone investment LP experiments.
        """
        return []

    def _apply_pipe_investment_decision(
        self,
        zones: list[ZoneConfig],
        pipes: list[PipeDef],
        meta: dict[str, Any],
    ) -> list[PipeDef]:
        """Pipe investment decision hook (identity — decision moved to optimization).

        列生成准备（dev-CG_Benders）：投资决策（铺管 / 否、管径选 DN）移入
        ``optimization`` 内部（列生成 / investment LP）。Forge 层只负责拓扑
        候选生成，不做 build/not-build 二元判决——此处恒等返回。
        """
        del zones, meta  # 不定径：投资决策移入 optimization，参数仅保留签名兼容
        return pipes


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def build_scenario_from_composer(
    city: str,
    builder: type[Any] = SingleZoneBuilder,
    *,
    catalogue: Any = None,
    defaults_yaml: str | Path = DEFAULTS_PATH,
    city_dir: str | Path | None = None,
) -> ScenarioModel:
    """Build a ``ScenarioModel`` straight from a city's composer output.

    The public entry point (spec §5): builds the expected file paths under
    ``data/composed/city/{city}/``, calls the loaders, and hands the data to
    the chosen builder.  This function does **not** write the output JSON —
    the caller owns IO so unit tests stay pure-memory.

    Parameters
    ----------
    city : str
        City name (must match the composer output directory name).
    builder : type, optional
        Builder class.  Defaults to ``SingleZoneBuilder``.
    catalogue : any, optional
        Reserved for a future ``TechnoEconomicConfig`` — unused in the MVP.
    defaults_yaml : str or Path, optional
        Path to the tunable-defaults YAML.
    city_dir : str or Path or None, optional
        Override the composer output directory.  When ``None`` (default),
        uses ``data/composed/city/{city}``.  Set to a cap-tagged directory
        (e.g. ``data/derived/zone_sweep/西安/cap_30``) for zone-count
        sweep experiments.

    Returns
    -------
    ScenarioModel
        Validated scenario.
    """
    from thermanexus.forge.compose_output import ComposeOutput

    city_dir = Path(city_dir) if city_dir is not None else Path("data/composed/city") / city
    with profiling.timed("forge.builder.load"):
        defaults = _load_scenario_defaults(defaults_yaml)
        output = ComposeOutput.from_directory(city, city_dir)
    scenario = builder(defaults=defaults).build(
        city=city, buildings=output.buildings, meta=output.meta,
        catalogue=catalogue, pipe_candidates=output.pipe_candidates,
    )
    with profiling.timed("forge.builder.legacy"):
        scenario = _apply_legacy(scenario, city_dir)
    return scenario


def _apply_legacy(
    scenario: ScenarioModel, city_dir: str | Path,
) -> ScenarioModel:
    """将 legacy_meta.json 填入 ScenarioModel 的存量资产字段。

    zone id 映射：legacy 使用整数（compose 0..K-1）；ScenarioModel 使用
    字符串——MultiZoneBuilder 为 ``str(zid)``，SingleZoneBuilder 为城市名。
    单 zone 时整数 0 映射到唯一 zone id（existing_sources 与 substations
    同时重映射——否则 C18 按 zone_id 聚合时 substation 容量被静默丢弃）。
    """
    from contracts.scenario import LegacyNetworkConfig, LegacyPipeDef, SubstationDef

    doc = _load_legacy(city_dir)
    if doc is None:
        return scenario
    zones = list(scenario.spatial.zones)
    existing = {str(k): v for k, v in doc["existing_sources"].items()}
    if len(zones) == 1 and len(existing) == 1 and "0" in existing:
        existing = {zones[0].id: existing["0"]}
        zone_id_map: dict[str, str] = {"0": zones[0].id}
    else:
        zone_id_map = {str(k): str(k) for k in doc["existing_sources"]}
    for z in scenario.spatial.zones:
        z.existing_sources = existing.get(z.id, {})
    net = doc["network"]
    # 单 zone 聚合剩余容量：合并 zone 的既有管网剩余输送能力 = Σ 各 composer
    # zone（_base_model 按 zone_ids 枚举消费 existing_pipe_capacity——不聚合
    # 则只取 composer zone 0，其余区容量被静默丢弃，C17 严重欠约束）。
    remaining = net.get("per_zone_remaining_capacity_mw")
    if len(zones) == 1 and remaining is not None:
        remaining = [float(sum(float(v) for v in remaining))]
    scenario.legacy_network = LegacyNetworkConfig(
        pipes=[
            LegacyPipeDef(
                from_zone=str(p["from"]), to_zone=str(p["to"]),
                length_m=p["length_m"], diameter_mm=p["diameter_mm"],
                max_capacity_mw=p["max_capacity_mw"],
            )
            for p in net["pipes"]
        ],
        max_heat_transfer_mw=net["max_heat_transfer_mw"],
        supply_temp_c=net["supply_temp_c"],
        is_looped=net["is_looped"],
        pipe_unit_cost_CNY_per_MW_m=net.get("pipe_unit_cost_CNY_per_MW_m"),
        per_zone_remaining_capacity_mw=remaining,
    )
    scenario.substations = [
        SubstationDef(
            id=s["id"], zone_id=zone_id_map.get(str(s["zoneId"]), str(s["zoneId"])),
            capacity_MW=s["capacityMW"],
            is_existing=s["isExisting"], replacement_value_CNY=s["replacementValueCNY"],
        )
        for s in doc["substations"]
    ]
    return scenario
