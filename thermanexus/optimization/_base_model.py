"""_build_base_model——投资 LP、运行 LP、MPC 共享的 LP 框架。"""

import heapq
import logging
from collections.abc import Callable, Mapping, Sequence

import pyomo.environ as pyo

from contracts import Config, ModelInput
from contracts.scenario import HeatingCurve
from thermanexus.optimization.constraints import dispatch
from thermanexus.profiling import profiling

logger = logging.getLogger(__name__)


def _is_wind_source(name: str, config: Config) -> bool:
    """A source whose availability is wind-driven (S7 wind_heat).

    Detected via the techno-economic catalogue ``fuel_type == "wind"``
    (authoritative); falls back to a ``wind`` name prefix when the
    catalogue is absent.  The LP bounds such sources hour by hour with
    ``wind_capacity_factor[t]`` (implicit curtailment allowed).
    """
    te = getattr(config, "techno_economic", None)
    if te is not None:
        sp = te.source_params.get(name)
        if sp is not None and sp.fuel_type == "wind":
            return True
    return name.lower().startswith("wind")


def _is_grid_electric(name: str) -> bool:
    """A source that consumes grid electricity (vs. solar / waste-heat).

    Used to route the electricity price into ``fuel_cost`` for electric
    boilers / heat pumps (whose "fuel" is grid power).  The patterns mirror
    the dispatch logic in
    ``thermanexus.physics.heat_source.HeatSource.from_params``.
    """
    n = name.lower()
    return (
        "electric" in n
        or "eboiler" in n
        or "air_source" in n
        or "ashp" in n
        or "water_source" in n
        or "wshp" in n
    )


def _clone_parent(name: str) -> str | None:
    """克隆源（``{parent}_c{k}``）的父源名；非克隆名返回 None。

    Task 3 虚拟场景生成器（``scripts/virtual_scenario_gen._set_sources``）
    在 catalogue 耗尽后克隆条目 ``{tech}_c{k}``（k 自 0 递增）。此处按
    ``_c`` 后跟纯数字后缀识别克隆名（与
    ``orchestration/experiments/scaling_law_invest._patch_clone_economics``
    的剥离语义一致，但要求数字后缀——避免把含 ``_c`` 子串的普通名如
    ``coal_chp`` 误判）。
    """
    parent, sep, suffix = name.rpartition("_c")
    if not sep or not suffix.isdigit():
        return None
    return parent or None


def _resolve_fuel_cost(
    source_id: str,
    fuel_defaults: Mapping[str, float],
    elec_price: float,
) -> float:
    """源燃料成本 [CNY/MWh]：精确名 → 克隆父源 → 电网判定 → 0.0。

    克隆源（``{parent}_c{k}``，catalogue 耗尽后的虚拟场景条目）按父源名
    查 ``fuel_defaults`` 继承燃烧燃料语义——与
    ``scaling_law_invest._patch_clone_economics``（config 层注入父源
    catalogue 经济参数）同一剥离逻辑，把燃料路由也归位：修复前克隆名不
    匹配 → fuel=0.0（免费燃料被调度器最大化使用，N>9 档 LP 目标值失真）。
    电网电源克隆（``electric_boiler_c0`` 等）由 ``_is_grid_electric``
    子串判定天然命中，无需此处处理。非克隆源精确名路由——行为零变化。
    """
    if source_id in fuel_defaults:
        return fuel_defaults[source_id]
    parent = _clone_parent(source_id)
    if parent is not None and parent in fuel_defaults:
        return fuel_defaults[parent]
    return elec_price if _is_grid_electric(source_id) else 0.0


def _crf(r: float, n: int) -> float:
    """Capital recovery factor: r(1+r)^n / ((1+r)^n - 1)."""
    if r == 0.0:
        return 1.0 / n
    return r * (1.0 + r) ** n / ((1.0 + r) ** n - 1.0)


def _source_grade(name: str, config: Config) -> str:
    """Return the temperature grade for a source technology.

    1. Catalogue lookup takes precedence — allows user override.
    2. Fall back to naming-convention inference for well-known patterns.
    3. Default to ``"medium"``.

    Parameters
    ----------
    name : str
        Source technology identifier.
    config : Config
        Scenario configuration (may have ``techno_economic=None``).

    Returns
    -------
    str
        One of ``"high"``, ``"medium"``, ``"low"``.
    """
    n = name.lower()

    # 1. Catalogue lookup (user override or non-pattern sources).
    #    Only an explicitly-set grade overrides naming inference; the
    #    Pydantic default ("medium") must not shadow pattern detection.
    te = getattr(config, "techno_economic", None)
    if te is not None:
        sp = te.source_params.get(n) or te.source_params.get(name)
        if sp is not None and "grade" in getattr(sp, "model_fields_set", set()):
            return str(sp.grade)

    # 2. Naming-convention inference
    if "coal" in n or "gas" in n:
        return "high"
    if (
        "electric" in n
        or "solar" in n
        or "waste" in n
        or "air_source" in n
        or "water_source" in n
        or "ashp" in n
        or "wshp" in n
    ):
        return "low"

    return "medium"


def _get_heating_curve(config: Config) -> HeatingCurve:
    """Resolve the heating curve from config (thin wrapper).

    Parameters
    ----------
    config : Config
        Scenario configuration containing ``network_params``.

    Returns
    -------
    HeatingCurve
    """
    return HeatingCurve.resolve(config.network_params)


def _resolve_quality_adjust_params(
    config: Config,
) -> dict[str, Callable[[float], float]] | None:
    """Resolve quality adjustment curve parameters from config (§11 式11-16).

    Returns a dict with ``"curve"`` (the τ₁(t_w) callable) when all
    required parameters are available; ``None`` to fall back to the linear
    heating curve.

    Parameters
    ----------
    config : Config
        Scenario configuration (reads ``network_params`` +
        ``comfort_config``).
    """
    from contracts.schedule import quality_adjust_curve

    np_ = getattr(config, "network_params", None)
    if np_ is None:
        return None

    # Design indoor temperature: from comfort config or default 20°C
    comfort = getattr(config, "comfort_config", None)
    tn = getattr(comfort, "comfort_t_min_c", 20.0) if comfort else 20.0

    # Design outdoor design temperature: from network params
    tw_prime = getattr(np_, "design_outdoor_temp_C", None)
    if tw_prime is None:
        return None  # Fall back to linear heating curve

    # Design temperatures: supply/return
    tg = np_.supply_temp_C
    th = np_.return_temp_C
    dt_j = tg - th  # Design supply-return difference
    dt_s = 0.5 * (tg + th - 2 * tn)  # Design average difference

    # Radiator exponent b (default 0.3 per textbook for column radiators)
    b = getattr(np_, "radiator_exp_b", 0.3)

    # Connection type (default "direct")
    connection = getattr(np_, "connection_type", "direct")

    curve = quality_adjust_curve(tn, tw_prime, b, dt_s, dt_j, connection)
    return {"curve": curve}


@profiling.profile("build.model")
def _build_base_model(
    config: Config,
    model_input: ModelInput,
    constraint_names: list[str],
    pipe_diameter_mm: dict[int, float] | None = None,
    *,
    t_indoor_init: Sequence[float] | None = None,
    soc_init: dict[str, dict[str, float]] | None = None,
    secondary_networks: dict | None = None,
) -> pyo.ConcreteModel:
    """Create a ConcreteModel with sets, params, shared vars, and constraints.

    Does NOT add:

    - x_new (investment decision variable) — added by build_investment_model
    - x_capacity (fixed capacity param) — added by build_operation_model
    - objective — set by solve()

    Adds a default x_capacity Param (1e9 per source-zone) so constraint
    factories operate without error.  build_operation_model replaces the
    values; build_investment_model adds x_new on top (preferred at solve).

    ``pipe_diameter_mm``（S1 T5 P2-15）：投资定径管径 {p: mm}——在
    ``dispatch()`` **之前**挂到 ``m._pipe_diameter_mm``，使构建期消费的
    约束工厂（``_pipe_flow`` vel_cap）按回填管径烘焙。**必须在构建前传入**
    ——构建后设属性对已烘焙闭包无效（2026-08-06 审查 P1 缺陷）。None →
    不设属性（独立运行 LP 用场景管径）。

    Parameters
    ----------
    secondary_networks : dict[str, SecondaryNetwork] or None
        zone_id → SecondaryNetwork 映射。非 None 时赋值到
        model._secondary_networks，激活 C8 tree 约束。
    """
    m = pyo.ConcreteModel()
    m._config = config  # attach for solve()

    # -- Sets ----------------------------------------------------------------
    m.T = pyo.Set(initialize=model_input.timesteps)
    m.Z = pyo.Set(initialize=model_input.zone_ids)
    m.I = pyo.Set(initialize=model_input.source_ids)
    m.S = pyo.Set(initialize=model_input.storage_ids)

    # -- Three-level hierarchy sets (Phase 5) --------------------------------
    # Station = 原子单元（≈ 200 栋），Super-Zone = LP 单元（≈ 10000 栋）。
    # 仅当 ModelInput 注入对应字段时才创建——缺省 None → 不创建，
    # LP 保持既有 zone 层运作（向后兼容）。
    if model_input.station_ids:
        m.Station = pyo.Set(initialize=model_input.station_ids)
    if model_input.super_zone_ids:
        m.SuperZone = pyo.Set(initialize=model_input.super_zone_ids)

    # 层级映射 Param：station → zone、zone → super_zone。
    # 约束工厂（C18 等）据此跨层聚合容量 / 出力。
    if model_input.station_to_zone:
        m.station_to_zone = pyo.Param(
            m.Station, initialize=model_input.station_to_zone,
        )
    if model_input.zone_to_super_zone:
        m.zone_to_super_zone = pyo.Param(
            m.Z, initialize=model_input.zone_to_super_zone,
        )

    # Pipe set from config.spatial.network.pipes — 逐管索引（S1 D57）。
    # m.P = {0..n-1} 与 ``m._pipe_defs``（有序 PipeDef 列表）按序对齐；
    # 同 from/to 多条目合法（= 多管，backlog #2 落地）。q⁺/q⁻ 为有向流
    # 变量，节点流平衡（C2）只认管段本身，不再依赖 zone 端点假设。
    # Site→zone pipes（heat-source site nodes）没有模型节点——无法进入
    # 节点流平衡，过滤掉并告警（与历史行为一致，保持 4 城场景可跑）。
    zone_set = set(model_input.zone_ids)
    dropped = [
        p
        for p in config.spatial.network.pipes
        if p.from_zone not in zone_set or p.to_zone not in zone_set
    ]
    if dropped:
        logger.warning(
            "Dropping %d non-zone pipe(s) (endpoint has no model node): %s",
            len(dropped),
            [f"{p.from_zone}→{p.to_zone}" for p in dropped][:10],
        )
    pipe_list = [
        p
        for p in config.spatial.network.pipes
        if p.from_zone in zone_set and p.to_zone in zone_set
    ]
    m.P = pyo.Set(initialize=range(len(pipe_list)))
    m._pipe_defs = pipe_list  # 与 P 索引对齐的有序管段定义（供约束/求解器取 src/dst）

    # -- Params from ModelInput ----------------------------------------------
    m.demand = pyo.Param(
        m.T, m.Z,
        initialize={
            (t, z): float(model_input.demand[ti, zi])
            for ti, t in enumerate(model_input.timesteps)
            for zi, z in enumerate(model_input.zone_ids)
        },
    )

    # Temperature-grade demand split (C14 cascade constraint).
    # When present, demand is decomposed into high-temp (>= 90 °C) and
    # low-temp (<= 60 °C) portions that the cascade factory routes to
    # high-grade and all sources respectively.
    if model_input.demand_high_grade is not None:
        m.demand_high_grade = pyo.Param(
            m.T, m.Z,
            initialize={
                (t, z): float(model_input.demand_high_grade[ti, zi])
                for ti, t in enumerate(model_input.timesteps)
                for zi, z in enumerate(model_input.zone_ids)
            },
        )
    if model_input.demand_low_grade is not None:
        m.demand_low_grade = pyo.Param(
            m.T, m.Z,
            initialize={
                (t, z): float(model_input.demand_low_grade[ti, zi])
                for ti, t in enumerate(model_input.timesteps)
                for zi, z in enumerate(model_input.zone_ids)
            },
        )

    m.T_ambient = pyo.Param(
        m.T,
        initialize={
            t: float(model_input.T_ambient[ti])
            for ti, t in enumerate(model_input.timesteps)
        },
    )
    m.electricity_price = pyo.Param(
        m.T,
        initialize={
            t: float(model_input.electricity_price[ti])
            for ti, t in enumerate(model_input.timesteps)
        },
    )

    # -- Hourly wind availability (S7) --------------------------------------
    # wind_capacity_factor[t] in [0,1] from ERA5 wind speed (pipeline-
    # assembled).  Only attached when injected; the capacity constraint
    # factory applies it to wind sources as x_out[t] <= cf[t] * x_cap.
    if model_input.wind_capacity_factor is not None:
        m.wind_capacity_factor = pyo.Param(
            m.T,
            initialize={
                t: float(model_input.wind_capacity_factor[ti])
                for ti, t in enumerate(model_input.timesteps)
            },
        )
        m.wind_sources = pyo.Set(
            initialize=[
                i for i in model_input.source_ids if _is_wind_source(i, config)
            ]
        )

    # -- Hourly waste-heat availability for absorption chiller (2026-08-12) --
    # 仿 wind_capacity_factor：factor[t] ∈ [0,1]，外生逐时上限（工业余热白天
    # 多；intermittent 字段未接线，不依赖）。仅注入时挂载；约束工厂
    # （waste_heat_availability）按 waste_heat_sources 限定源集。
    if model_input.waste_heat_factor is not None:
        m.waste_heat_factor = pyo.Param(
            m.T,
            initialize={
                t: float(model_input.waste_heat_factor[ti])
                for ti, t in enumerate(model_input.timesteps)
            },
        )
        m.waste_heat_sources = pyo.Set(
            initialize=[
                i for i in model_input.source_ids if i == "absorption_chiller"
            ]
        )

    # Building thermal dynamics params (operation/MPC mode only)
    # 三组数组总是同时存在（上游一并组装），各自 None 检查以收窄类型。
    if model_input.building_C_MW_per_K_per_h is not None:
        m.building_C_MW_per_K_per_h = pyo.Param(
            m.Z,
            initialize={
                z: float(model_input.building_C_MW_per_K_per_h[zi])
                for zi, z in enumerate(model_input.zone_ids)
            },
        )
    if model_input.building_UA_MW_per_K is not None:
        m.building_UA_MW_per_K = pyo.Param(
            m.Z,
            initialize={
                z: float(model_input.building_UA_MW_per_K[zi])
                for zi, z in enumerate(model_input.zone_ids)
            },
        )
    if model_input.building_T_setpoint_C is not None:
        m.T_setpoint_z = pyo.Param(
            m.Z,
            initialize={
                z: float(model_input.building_T_setpoint_C[zi])
                for zi, z in enumerate(model_input.zone_ids)
            },
        )
        # B1（2026-08-07）：MPC 闭环注入当前实测室内状态（state.T_indoor）
        # 作 C7 初始条件——LP 预测从真实状态起步而非设定值（xian 欠热主
        # 修复）；缺省回退设定值（投资/运行 LP 口径不变）。
        if t_indoor_init is not None and len(t_indoor_init) != len(
            model_input.zone_ids
        ):
            raise ValueError(
                f"t_indoor_init length {len(t_indoor_init)} != "
                f"n_zones {len(model_input.zone_ids)}"
            )
        _t_indoor_init = (
            t_indoor_init
            if t_indoor_init is not None
            else model_input.building_T_setpoint_C
        )
        m.T_indoor_init = pyo.Param(
            m.Z,
            initialize={
                z: float(_t_indoor_init[zi])
                for zi, z in enumerate(model_input.zone_ids)
            },
        )

    # -- 制冷能力子集热参数（方案 A 2026-08-13：C2 制冷步切换）------------
    # 制冷数组注入时挂载制冷 C/UA/T_set [Z] Param + cooling_mask_t [T]
    # Param（from model_input.cooling_mask）。None（无制冷集/旧场景）→ 不
    # 挂载——C2 制冷步 hasattr 门控恒 False，供热步/旧场景行为逐位不变。
    # 冷却子集 = LP C2 制冷步的观测口径（zone 观测 = 制冷子集均值），
    # 动力学参数须同口径（方案 A 动机：观测与 LP 参数口径不一致 → 舒适
    # 违例 7,958/9,072——观测均值混入未制冷住宅）。
    if model_input.building_C_cooling_MW_per_K_per_h is not None:
        m.building_C_cooling_MW_per_K_per_h = pyo.Param(
            m.Z,
            initialize={
                z: float(model_input.building_C_cooling_MW_per_K_per_h[zi])
                for zi, z in enumerate(model_input.zone_ids)
            },
        )
    if model_input.building_UA_cooling_MW_per_K is not None:
        m.building_UA_cooling_MW_per_K = pyo.Param(
            m.Z,
            initialize={
                z: float(model_input.building_UA_cooling_MW_per_K[zi])
                for zi, z in enumerate(model_input.zone_ids)
            },
        )
    if model_input.building_T_setpoint_cooling_C is not None:
        m.T_setpoint_cooling_z = pyo.Param(
            m.Z,
            initialize={
                z: float(model_input.building_T_setpoint_cooling_C[zi])
                for zi, z in enumerate(model_input.zone_ids)
            },
        )
    if (
        model_input.cooling_mask is not None
        and model_input.building_C_cooling_MW_per_K_per_h is not None
    ):
        m.cooling_mask_t = pyo.Param(
            m.T,
            # 按位置对齐（enumerate(model.T)）——与 C7 comfort_cooling_mask
            # 同模式（MPC 切片 slice_time(t, t+48) 保留全局时间步，直接
            # mask[t] 会在 t>=len(mask) 时 IndexError）。
            initialize={
                t: int(model_input.cooling_mask[ti])
                for ti, t in enumerate(m.T)
            },
            within=pyo.Binary,
        )

    # -- Source temperature grade (for supply_temp + high_grade constraints) --
    # Maps each source to its maximum supply temperature [°C].
    # Used by _supply_temp.py (feasible matrix) and _high_grade.py (TCES gate).
    # Read from config.network_params.grade_temp_map, fall back to defaults.
    _grade_temp_map = getattr(config.network_params, "grade_temp_map", None) or {
        "high": 120.0,
        "medium": 75.0,
        "low": 55.0,
    }
    m.source_t_max = pyo.Param(
        m.I,
        initialize={
            i: _grade_temp_map.get(_source_grade(i, config), 90.0)
            for i in model_input.source_ids
        },
    )

    # -- Supply-temperature feasibility matrix (C6) --
    # feasible[t, i] = 1 if source i can meet the required supply temp at time t.
    # Required supply temp uses the quality adjustment curve (式11-16) when
    # parameters are available; otherwise falls back to the linear heating curve.
    _curve = _get_heating_curve(config)
    _qac_params = _resolve_quality_adjust_params(config)

    feasible_init = {}
    for ti, t in enumerate(model_input.timesteps):
        t_amb = float(model_input.T_ambient[ti])
        if _qac_params is not None:
            # Quality adjustment curve: τ₁ = t_n + Δt_s'·Q̄^(1/(1+b)) + 0.5·Δt_j'·Q̄
            t_req = _qac_params["curve"](t_amb)
        else:
            t_req = _curve.t_supply(t_amb)
        for i in model_input.source_ids:
            feasible_init[(t, i)] = (
                1.0 if pyo.value(m.source_t_max[i]) >= t_req else 0.0
            )

    m.feasible = pyo.Param(
        m.T, m.I, initialize=feasible_init, within=pyo.Binary
    )

    # -- Zone temperature derating (C13 — path-based temperature drop) --
    # Precompute per-zone temperature drop [°C] due to pipe path losses.
    # Uses Dijkstra on the pipe graph from source-hosting zones to all zones.
    # The derating is applied in _supply_temp.py to the zone-specific feasibility:
    #   feasible_by_zone[t,i,z] = 1 iff source_t_max[i] >= T_req[t] + derating[z]
    if len(pipe_list) > 0:
        _deg_per_km = config.network_params.temp_drop_degC_per_km
        # Build undirected weighted graph: zone -> [(neighbor, length_m), ...]
        _graph: dict[str, list[tuple[str, float]]] = {}
        for p in config.spatial.network.pipes:
            _graph.setdefault(p.from_zone, []).append((p.to_zone, p.length_m))
            _graph.setdefault(p.to_zone, []).append((p.from_zone, p.length_m))

        # Determine source-hosting zones from heat_source_sites.
        _source_zones: set[str] = set()
        for site in config.spatial.heat_source_sites:
            _source_zones.add(site.id)
        # Also consider all zones as potential source zones when heat_source_sites
        # is empty (the common case — sources float, not zone-tied).
        if not _source_zones:
            _source_zones = set(model_input.zone_ids)

        # Dijkstra from all source zones simultaneously (multi-source shortest path).
        _dist: dict[str, float] = {z: float("inf") for z in model_input.zone_ids}
        _pq: list[tuple[float, str]] = [(0.0, sz) for sz in _source_zones]
        for sz in _source_zones:
            _dist[sz] = 0.0
        heapq.heapify(_pq)
        while _pq:
            d, u = heapq.heappop(_pq)
            if d > _dist.get(u, float("inf")):
                continue
            for v, w in _graph.get(u, []):
                nd = d + w
                if nd < _dist.get(v, float("inf")):
                    _dist[v] = nd
                    heapq.heappush(_pq, (nd, v))

        # Convert shortest-path distance [m] to temperature derating [°C].
        _zone_derating = {
            z: _dist.get(z, 0.0) / 1000.0 * _deg_per_km
            for z in model_input.zone_ids
        }
        m.zone_temp_derating_C = pyo.Param(
            m.Z,
            initialize=_zone_derating,
        )

    # -- City type param (for city_mode constraint) ---------------------------
    _city_type_val = getattr(config, "city_type", None)
    if _city_type_val is not None:
        _city_type_str = (
            _city_type_val
            if isinstance(_city_type_val, str)
            else str(_city_type_val)
        )
        m.city_type = pyo.Param(initialize=_city_type_str, within=pyo.Any)

    # -- Legacy network temperature (for legacy_temp constraint) -------------
    _legacy_temp = None
    _legacy_net = getattr(config, "legacy_network", None)
    if _legacy_net is not None:
        _legacy_temp = _legacy_net.supply_temp_c
    if _legacy_temp is not None:
        m._legacy_network_temp = pyo.Param(initialize=_legacy_temp)

    # -- Legacy network capacity (for legacy_network constraint) -------------
    if model_input.existing_pipe_capacity is not None:
        m._legacy_capacity = pyo.Param(
            m.Z,
            initialize={
                z: float(model_input.existing_pipe_capacity[zi])
                for zi, z in enumerate(model_input.zone_ids)
            },
        )

    # -- Pipe aging capacity-decay factor (C4 — investment LP linkage) ---
    # Per-zone remaining-capacity coefficient [0,1] from C1 pipe aging:
    # effective legacy capacity = existing_pipe_capacity[z] * aging_factor[z].
    # None / not injected → no aging correction (constraint factory no-op).
    if model_input.pipe_aging_factor is not None:
        m._pipe_aging_factor = pyo.Param(
            m.Z,
            initialize={
                z: float(model_input.pipe_aging_factor[zi])
                for zi, z in enumerate(model_input.zone_ids)
            },
        )

    # -- Peak demand floor (C1 peak_demand constraint, investment LP only) ----
    # 全季逐区峰值需求 [MW]——由 pipeline 在典型日裁切前从全季 demand 注入。
    # 仅投资 LP 非 None；MPC/运行 LP 无此 Param，峰值约束自动跳过。
    if model_input.peak_demand_mw is not None:
        m.peak_demand_mw = pyo.Param(
            m.Z,
            initialize={
                z: float(model_input.peak_demand_mw[zi])
                for zi, z in enumerate(model_input.zone_ids)
            },
        )

    # -- 制冷段峰值容量（C1b 制冷口径，2026-08-14）--------------------
    # 制冷段逐区峰值需求 [MW]（非供暖季小时 max）——溴化锂时段门控的
    # 容量兜底数据源。供热峰值（peak_demand_mw）由非门控源兑付（门控源
    # 排除求和）；制冷峰值须含溴化锂（门控源）——_peak_demand.py 制冷
    # 分支用全部源。仅投资 LP 非 None；MPC/运行 LP 无此 Param 自动跳过。
    if model_input.peak_demand_cooling_mw is not None:
        m.peak_demand_cooling_mw = pyo.Param(
            m.Z,
            initialize={
                z: float(model_input.peak_demand_cooling_mw[zi])
                for zi, z in enumerate(model_input.zone_ids)
            },
        )

    # -- 高温级峰值容量（C1b 品位分级，2026-08-09，54-zone capacity 族修复）--
    # 全季逐区高温级峰值需求 [MW]（= 峰值需求 × high_temp_demand_fraction）。
    # 与 peak_demand_mw 同注入模式：仅投资 LP 非 None；MPC/运行 LP 无此
    # Param，_peak_demand.py 的 peak_demand_high_grade 约束自动跳过。
    if model_input.peak_demand_high_mw is not None:
        m.peak_demand_high_mw = pyo.Param(
            m.Z,
            initialize={
                z: float(model_input.peak_demand_high_mw[zi])
                for zi, z in enumerate(model_input.zone_ids)
            },
        )

    # -- 换热站（C18）----------------------------------------------------
    # zone 级聚合：容量 = Σ capacity_MW × delta_T_ratio；
    # 热损按容量加权平均 [0,1]。
    _substations = getattr(config, "substations", None) or []
    if _substations:
        _sub_cap: dict[str, float] = {}
        _sub_loss_num: dict[str, float] = {}
        _sub_loss_den: dict[str, float] = {}
        for _st in _substations:
            _sub_cap[_st.zone_id] = (
                _sub_cap.get(_st.zone_id, 0.0) + _st.capacity_MW * _st.delta_T_ratio
            )
            _sub_loss_num[_st.zone_id] = (
                _sub_loss_num.get(_st.zone_id, 0.0)
                + _st.heat_loss_pct * _st.capacity_MW
            )
            _sub_loss_den[_st.zone_id] = (
                _sub_loss_den.get(_st.zone_id, 0.0) + _st.capacity_MW
            )
        m._substation_capacity = pyo.Param(
            m.Z,
            initialize={z: _sub_cap.get(z, 0.0) for z in m.Z},
        )
        m._substation_loss = pyo.Param(
            m.Z,
            initialize={
                z: (
                    _sub_loss_num.get(z, 0.0) / _sub_loss_den[z]
                    if _sub_loss_den.get(z, 0.0) > 0.0
                    else 0.0
                )
                for z in m.Z
            },
        )

    # -- 换热站（C18）station 级容量（Phase 5 三级递阶）------------------
    # 当 composer 输出 station 级资产（config.spatial.stations）且模型
    # 已创建 Station 集合时，注入 station 级换热站容量 + 热损 Param。
    # C18 约束工厂优先消费 station 级（按 station_to_zone 聚合到 zone），
    # 缺省回退 zone 级 _substation_capacity（向后兼容）。
    _stations = getattr(config.spatial, "stations", None) or []
    if _stations and hasattr(m, "Station"):
        _st_cap: dict[str, float] = {}
        _st_loss: dict[str, float] = {}
        for _st in _stations:
            _st_cap[_st.id] = _st.capacity_MW * _st.delta_T_ratio
            _st_loss[_st.id] = _st.heat_loss_pct
        m._station_substation_capacity = pyo.Param(
            m.Station, initialize=_st_cap,
        )
        m._station_substation_loss = pyo.Param(
            m.Station, initialize=_st_loss,
        )

    # -- 网络扩展 CAPEX（利旧空间维度）-----------------------------------
    # 年化 [CNY/(MW·yr)] = distance_m × pipe_unit_cost_CNY_per_MW_m × CRF(lifetime)。
    # legacy_network 缺失或 unit_cost 为 None 时不激活（全零）。
    _ext_init: dict[str, float] = {}
    _lg_cfg = getattr(config, "legacy_network", None)
    _unit = getattr(_lg_cfg, "pipe_unit_cost_CNY_per_MW_m", None)
    _net_cfg = getattr(config.spatial, "network", None)
    _pipe_n = getattr(_net_cfg, "pipe_lifetime_years", 30)
    _te_cfg = getattr(config, "techno_economic", None)
    for _i in model_input.source_ids:
        _ext_init[_i] = 0.0
        if _unit is not None and _te_cfg is not None:
            _sp = _te_cfg.source_params.get(_i)
            if _sp is not None and _sp.distance_to_network_m > 0.0:
                _ann = _unit * _crf(config.economic.discount_rate, _pipe_n)
                _ext_init[_i] = _sp.distance_to_network_m * _ann
    m._network_extension_cost = pyo.Param(
        m.I,
        initialize=_ext_init,
        mutable=False,
    )

    # -- Params from Config --------------------------------------------------
    # Fuel cost mapping.  Combustion sources use their per-fuel price;
    # grid-electric sources (electric boiler, heat pumps) use the electricity
    # price since their "fuel" is grid power.  Solar / waste-heat have zero
    # fuel cost (free primary energy).  Clone sources (``{parent}_c{k}``,
    # virtual-scenario catalogue overflow) inherit the parent's fuel price —
    # see ``_resolve_fuel_cost``.
    _fuel_defaults = {
        "coal_chp": config.economic.fuel_prices.coal_CNY_per_MWh,
        "coal_boiler": config.economic.fuel_prices.coal_CNY_per_MWh,
        "gas_chp": config.economic.fuel_prices.natural_gas_CNY_per_MWh,
        "gas_boiler": config.economic.fuel_prices.natural_gas_CNY_per_MWh,
        "biomass_boiler": config.economic.fuel_prices.biomass_CNY_per_MWh,
    }
    _elec_price = config.economic.electricity_price_CNY_per_MWh
    m.fuel_cost = pyo.Param(
        m.I,
        initialize={
            i: _resolve_fuel_cost(i, _fuel_defaults, _elec_price)
            for i in model_input.source_ids
        },
    )

    # Efficiency: prefer techno-economic catalogue, fall back to 0.85
    _eff_init: dict[str, float] = {}
    _emission_init: dict[str, float] = {}
    _ramp_init: dict[str, float] = {}
    _te = config.techno_economic
    for i in model_input.source_ids:
        default_eff: float = 0.85
        default_emission: float = 0.0
        default_ramp: float = 0.03

        if _te is not None:
            sp = _te.source_params.get(i)
            if sp is not None:
                default_eff = sp.efficiency if sp.efficiency else 0.85
                ef = sp.emission_factor_tCO2_per_MWh
                default_emission = ef if ef else 0.0
                default_ramp = sp.ramp_rate_pct_per_h

        _eff_init[i] = default_eff
        _emission_init[i] = default_emission
        _ramp_init[i] = default_ramp

    m.efficiency = pyo.Param(
        m.I,
        initialize=_eff_init,
    )
    m.emission_factor = pyo.Param(
        m.I,
        initialize=_emission_init,
    )
    m.ramp_rate = pyo.Param(
        m.I,
        initialize=_ramp_init,
    )
    m.min_up_hours = pyo.Param(
        m.I,
        initialize=dict.fromkeys(model_input.source_ids, 0),
    )

    # -- CHP must-run minimum load (O8) ---------------------------------------
    # Identify must_run sources and record their minimum load fraction.
    # min_load_pct is sourced from the technology catalogue
    # (SourceParams.min_load_pct); sources not in the catalogue default to 0.
    _chp_units: list[str] = []
    _min_load_pct: dict[str, float] = {}
    _te = config.techno_economic
    if _te is not None:
        for sid in model_input.source_ids:
            sp = _te.source_params.get(sid)
            if sp is not None and sp.source_type == "must_run":
                _chp_units.append(sid)
                _min_load_pct[sid] = sp.min_load_pct
    if _chp_units:
        m._chp_units = pyo.Set(initialize=_chp_units)
        m.min_load_pct = pyo.Param(
            m.I,
            initialize={i: _min_load_pct.get(i, 0.0) for i in model_input.source_ids},
        )

    # -- Biomass supply chain cap (§5B.4) ------------------------------------
    # Identify biomass sources with an annual supply cap and record the cap.
    _biomass_caps: dict[str, float] = {}
    if _te is not None:
        for sid in model_input.source_ids:
            sp = _te.source_params.get(sid)
            if sp is not None and sp.biomass_annual_mwh is not None:
                _biomass_caps[sid] = sp.biomass_annual_mwh
    if _biomass_caps:
        m._biomass_caps = _biomass_caps

    # Storage params (if storage is enabled).
    # RTE / self-discharge / capacity come from the techno-economic catalogue
    # (StorageParams.rte / self_discharge_rate_per_h / capacity_MWh); fall back
    # to the LP historical defaults when the catalogue has no entry.
    _sp = (
        config.techno_economic.storage_params
        if config.techno_economic is not None
        else {}
    )
    _storage_rte: dict[str, float] = {}
    _storage_sigma: dict[str, float] = {}
    _storage_cap: dict[str, float] = {}
    _storage_c_rate: dict[str, float] = {}
    _charge_threshold: dict[str, float] = {}
    for s in model_input.storage_ids:
        # 变量名避开上方 SourceParams 类型的 sp（作用域内类型推断冲突）
        stp = _sp.get(s)
        # cold_storage 无 catalogue 条目时 rte 回退 0.85（spec §4.2 蓄冷四端
        # 一致；其余存储保持历史默认 0.88）。
        _storage_rte[s] = (
            stp.rte if stp is not None else (0.85 if s == "cold_storage" else 0.88)
        )
        _storage_sigma[s] = (
            stp.self_discharge_rate_per_h if stp is not None else 0.002
        )
        _storage_cap[s] = stp.capacity_MWh if stp is not None else 100.0
        # S6 T2（P2-3）：充/放功率上限 = c_rate × 容量。catalogue 缺失时
        # 回退 StorageParams 默认 0.3。约束本身在 _storage.py C3 创建——
        # 投资 LP 由 investment.py 重建到 x_new_storage。
        _storage_c_rate[s] = stp.c_rate if stp is not None else 0.3
        # C12 TCES 高品位门控：catalogue 有阈值则用，否则 TCES 回退物理层
        # 默认 150 °C（physics/storage.py ThermochemicalStorage）。
        if stp is not None and stp.charge_temp_threshold_C is not None:
            _charge_threshold[s] = stp.charge_temp_threshold_C
        elif s == "thermochemical":
            _charge_threshold[s] = 150.0

    m.storage_rte = pyo.Param(m.S, initialize=_storage_rte)
    m.storage_self_discharge = pyo.Param(m.S, initialize=_storage_sigma)
    m.storage_c_rate = pyo.Param(m.S, initialize=_storage_c_rate)
    # cold_storage 容量 = zone 聚合数组 [MWh 冷]（spec §4.2——LP 蓄冷域与
    # composer meta zone 聚合对齐）；None/非 cold_storage 走目录单值。
    m.storage_cap = pyo.Param(
        m.S, m.Z,
        initialize={
            (s, z): (
                float(model_input.zone_cold_storage_MWh[zi])
                if s == "cold_storage" and model_input.zone_cold_storage_MWh is not None
                else _storage_cap[s]
            )
            for s in model_input.storage_ids
            for zi, z in enumerate(model_input.zone_ids)
        },
    )
    # cold_storage 功率 = zone 聚合数组 [MW]（spec §4.2——C3 功率上界由
    # zone_cold_storage_power[z] 覆盖 c_rate×cap，与容量解耦）；None → 不
    # 挂载（C3 走既有 c_rate×cap 路径，向后兼容）。
    if model_input.zone_cold_storage_power_MW is not None:
        m.zone_cold_storage_power = pyo.Param(
            m.Z,
            initialize={
                z: float(model_input.zone_cold_storage_power_MW[zi])
                for zi, z in enumerate(model_input.zone_ids)
            },
        )
    if _charge_threshold:
        m.storage_charge_temp_threshold = pyo.Param(
            m.S, initialize=_charge_threshold
        )

    # Network params（按逐管索引 P 初始化——非 zone 管道已在上方剔除）。
    # 注：pipe_length / pipe_heat_loss_coef / T_supply / T_ground 当前无
    # 消费方（C4 已移除）——保留待 T3 管容 / T4 管径 CAPEX·泵耗目标复用。
    if len(pipe_list) > 0:
        m.pipe_length = pyo.Param(
            m.P,
            initialize={p: pipe_list[p].length_m for p in m.P},
        )
        m.pipe_heat_loss_coef = pyo.Param(
            m.P,
            initialize=dict.fromkeys(
                m.P,
                config.network_params.heat_loss_coefficient_W_per_mK_default,
            ),
        )
        # 管损常量 [MW]（S1 T2）：loss_p = U·L·(T_avg − T_ground)/1e6，
        # T_avg = (T_supply + T_return)/2，T_return 用固定回温（C4 公式
        # 平移；loss_p 为每管常数——spec §3.2 P0-1 单扣，扣在 src 端）。
        _loss_coef = float(
            config.network_params.heat_loss_coefficient_W_per_mK_default
        )
        _supply_c = float(config.network_params.supply_temp_C)
        _return_c = float(
            getattr(config.network_params, "return_temp_C", 45.0)
        )
        _ground_c = float(config.network_params.ground_temp_C)
        _t_avg = (_supply_c + _return_c) / 2.0
        m.pipe_loss = pyo.Param(
            m.P,
            initialize={
                p: (
                    _loss_coef
                    * pipe_list[p].length_m
                    * (_t_avg - _ground_c)
                    / 1e6
                )
                for p in m.P
            },
        )
    # -- 管道热惯性 + 传输时滞参数（C5/C6，spec 2026-08-19）-------------
    # 注入 pipe_tau_rc_h 时挂载：
    #   - T_pipe[t, p]：管壁温度变量 [°C]（热惯性递推）
    #   - R_insul[p]：保温热阻 Param [K/W]（从 τ_RC 反推——动态热损口径）
    #   - pipe_alpha[p]：离散化衰减系数 α = exp(−Δt/τ_RC)
    # pipe_delay_steps 注入时挂载 pipe_delay_param[p] = d_p（延迟阶数），
    # 供 _pipe_dynamics / _pipe_flow 约束工厂消费。
    # 两者各自 None → 不挂载——hasattr 门控，向后兼容（城市级场景无动态）。
    _n_pipes = len(pipe_list)
    if model_input.pipe_tau_rc_h is not None and _n_pipes > 0:
        # 管壁温度 [°C] —— 热惯性递推的状态变量（仅 τ_RC > 0.1h 的管段有意义，
        # 但为统一挂载到全部 P；约束工厂按阈值门控实际递推约束）。
        m.T_pipe = pyo.Var(m.T, m.P, domain=pyo.Reals)
        # 初始管壁温度 = 地温（t=0 时管壁与地壤热平衡）。
        for p in m.P:
            m.T_pipe[m.T.first(), p].fix(float(config.network_params.ground_temp_C))
        # 保温热阻 R_insul [K/W]：从 τ_RC 反推——τ_RC = C_eff / G_eff，
        # G_insul = U_loss·L；R_insul = 1 / G_insul。pipe_dynamics 的
        # compute_thermal_inertia_time_constant 用 L 约化后 τ_RC ∝ D（与 L
        # 无关），但 R_insul 本身 ∝ 1/L——此处用 tube-wall 物性直接计算
        # （与 physics/pipe_dynamics.py 同构：R_insul = 1/(U_loss*L)）。
        _loss_coef_tau = float(
            config.network_params.heat_loss_coefficient_W_per_mK_default
        )
        m.R_insul = pyo.Param(
            m.P,
            initialize={
                p: 1.0 / (_loss_coef_tau * pipe_list[p].length_m)
                if _loss_coef_tau * pipe_list[p].length_m > 0
                else 0.0
                for p in m.P
            },
        )
        # 离散化衰减系数 α = exp(−Δt/τ_RC)——Δt = 1h（模型步长）。
        # τ_RC 极大（无惯性）→ α ≈ 1（管壁温度几乎不变化）；τ_RC 极小
        # → α ≈ 0（管壁温度紧跟水温）。
        import math

        m.pipe_alpha = pyo.Param(
            m.P,
            initialize={
                p: math.exp(-1.0 / float(model_input.pipe_tau_rc_h[p]))
                if float(model_input.pipe_tau_rc_h[p]) > 1e-6
                else 0.0
                for p in m.P
            },
        )
    if model_input.pipe_delay_steps is not None and _n_pipes > 0:
        # 传输时滞延迟阶数 d_p = ceil(τ/Δt)——出口热量 = d_p 步前入口热量。
        m.pipe_delay_param = pyo.Param(
            m.P,
            initialize={
                p: int(model_input.pipe_delay_steps[p]) for p in m.P
            },
        )

    # 保留待 T3/T4 复用（泵耗/热损目标表达式需模型内温度常量）。
    m.T_supply = pyo.Param(initialize=config.network_params.supply_temp_C)
    m.T_ground = pyo.Param(initialize=config.network_params.ground_temp_C)

    # -- Return temperature variable (C14 — large ΔT heat exchange) --
    # x_return_temp[t] is the hourly return temperature [°C] at the heat source.
    # Bounded by the network's minimum/maximum return temperature constraints.
    # Only created when pipes exist.  (S1 T2: C4 已移除——管损改用固定回温的
    # 每管常量 pipe_loss；本变量保留待 T4 泵耗/热损口径复用。)
    if len(pipe_list) > 0:
        m.x_return_temp = pyo.Var(
            m.T,
            domain=pyo.NonNegativeReals,
            bounds=(
                config.network_params.return_temp_min_C,
                config.network_params.return_temp_max_C,
            ),
        )

    # Comfort params
    m.comfort_T_min = pyo.Param(initialize=config.comfort.T_min)
    m.comfort_T_max = pyo.Param(initialize=config.comfort.T_max)

    # -- Capacity param (default unbounded; refined by operation/investment) --
    # Apply first-year decay factor from SourceParams.decay_schedule when
    # present.  Full multi-year capacity tracking (per-year x_capacity
    # scaling) is deferred — this is a simplified single-year correction.
    _decay_factors: dict[str, float] = {}
    _te = config.techno_economic
    if _te is not None:
        for i in model_input.source_ids:
            sp = _te.source_params.get(i)
            if sp is not None and sp.decay_schedule:
                _decay_factors[i] = sp.decay_schedule[0]

    m.x_capacity = pyo.Param(
        m.I, m.Z,
        initialize={
            (i, z): 1e9 * _decay_factors.get(i, 1.0)
            for i in model_input.source_ids
            for z in model_input.zone_ids
        },
        mutable=True,
    )

    # -- Shared continuous variables -----------------------------------------
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    # 首步 SOC 状态 pin（2026-08-12 spec §4.4）：MPC 闭环每步注入蓄冷当前
    # SOC 作初值（仿 t_indoor_init 的 None 语义——None = 不 pin，投资/运行
    # LP 口径不变）。pin 为等式约束（求解期生效）。T16 I2：只 pin soc_init
    # 中提供的 s 键——未提供的 s（如含蓄冷场景的 water_tank）首步 SOC 保持
    # 自由初值（此前同场景被 pin 0，混合存储行为静默改变）；已提供 s 内的
    # z 级缺省沿用 .get(str(z), 0.0)（未提供 z → pin 0）。
    if soc_init is not None:
        def _soc_pin_rule(
            m: pyo.ConcreteModel, s: object, z: object
        ) -> object:
            if str(s) not in soc_init:
                return pyo.Constraint.Skip
            return (
                m.x_soc[m.T.first(), s, z]
                == soc_init[str(s)].get(str(z), 0.0)
            )

        m.soc_init_pin = pyo.Constraint(m.S, m.Z, rule=_soc_pin_rule)
    # 显式管段流（S1 D57）——逐管索引 P：
    #   q_plus[t,p]  ∈ ℝ+  [MW]  src(p) → dst(p)
    #   q_minus[t,p] ∈ ℝ+  [MW]  dst(p) → src(p)
    #   w_p[p]       ∈ ℝ+  [MW]  峰值总流量（T3 管径决策驱动变量）
    # P 空 → 空集变量（单 zone 路径保通，spec §3.4）。
    m.q_plus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.q_minus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.w_p = pyo.Var(m.P, domain=pyo.NonNegativeReals)

    # -- Grid electricity exchange (for electric boilers / heat pumps) --
    # Activated when grid-electric sources exist.  Used by _electric_balance.py
    # and objectives.py (OPEX electricity term).
    _has_grid_electric = any(
        _is_grid_electric(i) for i in model_input.source_ids
    )
    if _has_grid_electric:
        m.x_grid_import = pyo.Var(m.T, domain=pyo.NonNegativeReals)
        m.x_grid_export = pyo.Var(m.T, domain=pyo.NonNegativeReals)

    # Indoor temperature (operation/MPC mode only)
    if model_input.building_C_MW_per_K_per_h is not None:
        m.x_T_indoor = pyo.Var(m.T, m.Z, domain=pyo.NonNegativeReals)

    # -- Carbon capture unit (C9) -------------------------------------------
    # Attach a CarbonCaptureUnit when combustion sources exist.  The C9
    # constraint factory (constraints/_capture.py) guards on hasattr(model,
    # "_capture_unit") — attaching it here makes carbon capture active by
    # default for scenarios with emission sources.
    _has_combustion = any(
        pyo.value(m.emission_factor[i]) > 0 for i in m.I
    )
    if _has_combustion:
        from thermanexus.physics.capture_unit import CarbonCaptureUnit
        m._capture_unit = CarbonCaptureUnit()

    # -- Cluster weights (seasonal_storage cross-typical-day SOC) -------------
    if model_input.cluster_weights is not None:
        m.cluster_weights = pyo.Param(
            range(len(model_input.cluster_weights)),
            initialize=dict(enumerate(model_input.cluster_weights)),
        )

    # -- 投资定径管径（S1 T5 P2-15）----------------------------------------
    # 必须在 dispatch() 之前挂载——vel_cap 等构建期约束按回填管径烘焙；
    # 构建后设属性对已烘焙闭包无效（2026-08-06 审查 P1 缺陷）。
    if pipe_diameter_mm is not None:
        m._pipe_diameter_mm = pipe_diameter_mm

    # -- 二次管网（SecondaryNetwork）---------------------------------------
    # 赋值到 model._secondary_networks，供 C8 tree + C20 约束工厂消费。
    # 必须在 dispatch() 之前挂载（约束工厂读取该属性）。
    if secondary_networks is not None:
        m._secondary_networks = secondary_networks

    # -- Dispatch constraint factories ---------------------------------------
    dispatch(m, config, model_input, constraint_names)

    return m
