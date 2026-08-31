"""orchestration.core.flows._shared —— 跨模块共享的常量、类型与 helper。

本模块从 ``orchestration.core.planning`` 提取，供 flows/ 各子模块共用。
包含 TypedDict 结果类型、可再生能源识别、slack → hint 映射、投资输出
提取、MPC 窗口计算与 derived 物化辅助。
"""

from __future__ import annotations

from typing import Any, NotRequired, TypedDict, cast

from orchestration.core.diagnostics import CONFLICT_HINT_KEYS
from thermanexus.data.paths import scenario_path

# ---------------------------------------------------------------------------
# TypedDict 结果类型（供各子模块 re-export / 类型注解使用）
# ---------------------------------------------------------------------------


class OptimizePipelineResult(TypedDict):
    """Type hint for ``run_full_optimize_pipeline()`` return value.

    Matches the dict shape consumed by ``OptimizeResult`` Pydantic model
    construction in the ``optimize()`` route handler.
    """

    scenario_id: str
    status: str
    objective: float | None
    solver_time_s: float
    # 方案评价（L1）：定径不动点（SLP）路径信号（SolveResult.is_local_optimum
    # 直通——可行且管成本精确，全局最优性未证明，P2-3）
    is_local_optimum: bool
    capacities: dict[str, dict[str, float]]
    storage_capacities: dict[str, dict[str, float]]
    dispatch: dict[str, dict[str, list[float]]]
    storage_soc: dict[str, dict[str, list[float]]]
    cost_breakdown: dict[str, float] | None
    total_emission_tco2: float | None
    lcoh_cny_per_mwh: float | None
    renewable_share: float | None
    pipe_capex_cny: float | None
    pump_cost_cny: float | None
    dual_values: dict[str, float] | None
    slack_report: dict[str, float] | None
    demand: list[list[float]]
    zone_ids: list[str]
    timestep_labels: list[str]
    flows: list[dict[str, Any]]
    # S10 T3：财务现金流字段 + 全量口径财务指标（SolveResult 直通；
    # 改造增量口径见 ``run_financial_analysis_pipeline``）
    capex_cny: NotRequired[float | None]
    opex_annual_cny: NotRequired[float | None]
    financials: NotRequired[dict[str, Any] | None]
    # T12：投资 LP 无解时挂诊断（status == "infeasible" 才存在）——
    # ``core.diagnostics.InfeasibleDiagnosis`` 的 asdict 结果
    diagnosis: NotRequired[dict[str, Any]]


class FullSeasonResult(TypedDict):
    """Type hint for ``run_full_season_simulation_pipeline()`` return value.

    Five-phase pipeline output（spec §2 / design doc §5.5）: investment LP →
    operation LP → LP-dispatch→thermasim mapping → thermasim full-season
    drive → post-processing.  ``status != "ok"`` 时 ``trajectory``/``oversupply``
    等物理段为空，``lp_result`` 保留供诊断。
    """

    scenario_id: str
    status: str  # "ok" | "infeasible" | "error"
    season_hours: int  # ~3648 (or 8760 for cooling_demand full-year)

    # LP 结果（复用 run_operation_pipeline 输出）
    lp_result: dict[str, Any]

    # 3648 h 轨迹（thermasim 物理响应）
    trajectory: dict[str, dict[str, list[float]]]

    # 后处理统计（纯函数，零 Pyomo）
    oversupply: dict[str, Any]  # oversupply.zone_summary 输出
    source_load_matching: dict[str, Any]  # matching.source_load_matching 输出
    supply_gap: dict[str, Any]  # supply_gap.over_under_supply_mwh 输出

    # 经济指标（缺输入字段时 None，不抛）
    cost_breakdown: dict[str, float] | None
    lcoh_cny_per_mwh: float | None

    # 性能
    lp_solver_time_s: float
    sim_wall_time_s: float  # thermasim 全季运行实测耗时


# ---------------------------------------------------------------------------
# 共享常量与 helper
# ---------------------------------------------------------------------------

# Renewable source indicators: technologies whose primary fuel is
# sunlight, ambient heat (air/water/ground), waste heat, or biomass
# (carbon-neutral per project convention).
_RENEWABLE_TECH_PREFIXES = (
    "solar", "air_source_hp", "water_source_hp", "ground_source_hp",
    "industrial_waste_heat", "biomass",
)

# slack_report 约束组件名子串 → 诊断 hint 键映射（T12）。
# 约束组件名见 ``thermanexus/optimization/constraints/``（capacity_limit /
# legacy_capacity_limit / substation_capacity_limit / pipe_flow /
# peak_demand / thermal_balance …）；budget / carbon 为通用分类键（当前
# 模型无同名约束，供后续扩充）。
#
# 匹配规则（T12 审查修正）：
# - substring 匹配要求**更具体的键在前**——legacy_capacity_limit /
#   substation_capacity_limit 均包含 "capacity_limit"，短键在前会误命中；
#   先长后短保证归属正确。
# - hint 键必须 ∈ ``core.diagnostics.CONFLICT_HINT_KEYS``（与 core 同步，
#   见 ``_infer_conflict_hints`` 内的过滤）。
# - thermal_balance（供需平衡约束）与 demand_peak 语义松散，故意不映射——
#   走 core 通用降级建议（"检查需求侧负荷与候选热源容量是否匹配"）。
_SLACK_KEY_HINT_MAP: tuple[tuple[str, str], ...] = (
    ("substation_capacity_limit", "source_capacity"),
    ("legacy_capacity_limit", "pipe_flow"),
    ("capacity_limit", "source_capacity"),
    ("peak_demand", "demand_peak"),
    ("pipe", "pipe_flow"),
    ("budget", "budget"),
    ("carbon", "carbon_cap"),
)


def _infer_conflict_hints(slack_report: dict[str, float] | None) -> list[str]:
    """把求解器 slack_report 约束键映射为诊断 hint 键。

    slack_report 键形如 ``{约束组件名}[{索引}]``（见
    ``thermanexus.optimization.solver._collect_infeasible_slacks``）；按组件名
    子串匹配到 ``diagnose_infeasible`` 的 hint 分类（map 内先长后短，避免
    capacity_limit 子串误命中 substation_/legacy_变体），并过滤掉不在
    ``core.diagnostics.CONFLICT_HINT_KEYS`` 的漂移键；去重保序。无匹配 →
    空列表（core 侧降级为通用建议）。

    Parameters
    ----------
    slack_report : dict[str, float] or None
        求解器无解诊断（infeasible 模型 Pyomo 常求不出精确松弛，可能为
        None 或仅含候选约束名）。

    Returns
    -------
    list[str]
        hint 键列表（budget / carbon_cap / source_capacity / demand_peak /
        pipe_flow）。
    """
    if not slack_report:
        return []
    hints: list[str] = []
    for key in slack_report:
        for keyword, hint in _SLACK_KEY_HINT_MAP:
            if keyword not in key or hint not in CONFLICT_HINT_KEYS:
                continue
            # 首个（最具体）命中即停——map 按先长后短排序，break 保证
            # legacy_capacity_limit 不会被后续短键 capacity_limit 抢占。
            if hint not in hints:
                hints.append(hint)
            break
    return hints


def _detect_renewable_source_ids(config: Any) -> list[str]:
    """Auto-detect renewable source IDs from config.

    Checks each source's name/ID for renewable indicators and
    reads ``techno_economic.source_params`` for explicit fuel types.
    """
    renewable: list[str] = []
    for src_id in getattr(config.technologies, "sources", {}):
        skip = False
        # Check techno_economic catalogue
        te = getattr(config, "techno_economic", None)
        sp = (te.source_params or {}).get(src_id) if te else None
        if sp:
            fuel = getattr(sp, "fuel_type", "") or ""
            if fuel in ("biomass", "solar", "geothermal", "wind"):
                renewable.append(src_id)
                continue
        # Fallback: prefix matching
        for prefix in _RENEWABLE_TECH_PREFIXES:
            if src_id.lower().startswith(prefix):
                renewable.append(src_id)
                skip = True
                break
        if skip:
            continue
    return renewable


def _estimate_total_emissions(
    flat_dispatch: dict[str, list[float]],
    config: Any,
) -> float:
    """Estimate total CO₂ emissions from dispatch and technology parameters.

    Uses emission factors from ``techno_economic.source_params``, falling
    back to defaults from physics/heat_source.py.
    """
    total = 0.0
    te = getattr(config, "techno_economic", None)
    source_params = te.source_params if te else {}

    for src_id, hourly in flat_dispatch.items():
        total_mwh = sum(max(0.0, v) for v in hourly)
        if total_mwh <= 0:
            continue
        sp = source_params.get(src_id)
        ef = float(getattr(sp, "emission_factor_tCO2_per_MWh", 0.0) or 0.0) if sp else 0.0
        total += total_mwh * ef
    return total


def _to_sankey_flows(
    dispatch: dict[str, dict[str, list[float]]],
) -> list[dict[str, Any]]:
    """Convert dispatch data to Sankey flow dicts (source → zone → total MWh)."""
    flows: list[dict[str, Any]] = []
    for i_str, zone_map in dispatch.items():
        for z_str, ts_vals in zone_map.items():
            total_mwh = sum(max(0.0, v) for v in ts_vals)
            if total_mwh > 1e-3:
                flows.append({"source": i_str, "target": z_str, "value": total_mwh})
    return flows


def _extract_investment_outputs(
    inv_model: Any,
) -> tuple[
    dict[str, dict[str, float]],
    dict[str, dict[str, float]],
    dict[str, dict[str, float]],
]:
    """从投资 LP 模型提取 capacities / storage_capacities / initial_soc。

    Parameters
    ----------
    inv_model : Any
        已求解（optimal）的投资模型（``build_investment_model`` 产物）。

    Returns
    -------
    tuple[dict[str, dict[str, float]], dict[str, dict[str, float]], dict[str, dict[str, float]]]
        ``(capacities, storage_capacities, initial_soc)``——
        capacities: {source: {zone: MW}}；storage_capacities: {storage:
        {zone: MWh}}（S6 T2）；initial_soc: {storage: {zone: MWh}}（投资
        首典型日 SOC，C13 循环链接闭合——运行 LP 固定初始 SOC 以保持与投资
        决策一致的季节 SOC 轨迹）。
    """
    import pyomo.environ as pyo

    # Extract capacities {source: {zone: MW}}
    capacities: dict[str, dict[str, float]] = {}
    for i in inv_model.I:
        zone_vals: dict[str, float] = {}
        for z in inv_model.Z:
            val = pyo.value(inv_model.x_new[i, z])
            if val is not None and val > 1e-3:
                zone_vals[str(z)] = float(val)
        if zone_vals:
            capacities[str(i)] = zone_vals

    # Extract invested storage capacities {storage: {zone: MWh}} (S6 T2) and
    # the cyclic steady-state season-start SOC (investment first typical-day
    # SOC, closed by the C13 cycle link) — the operation LP runs with fixed
    # storage capacity and pinned initial SOC, so the full-season SOC
    # trajectory is consistent with the investment decision.
    storage_capacities: dict[str, dict[str, float]] = {}
    initial_soc: dict[str, dict[str, float]] = {}
    for s in inv_model.S:
        sc_zone: dict[str, float] = {}
        soc_zone: dict[str, float] = {}
        for z in inv_model.Z:
            val = pyo.value(inv_model.x_new_storage[s, z], exception=False)
            if val is not None and val > 1e-3:
                sc_zone[str(z)] = float(val)
            soc_val = pyo.value(
                inv_model.x_soc[inv_model.T.first(), s, z], exception=False
            )
            if soc_val is not None:
                soc_zone[str(z)] = float(soc_val)
        if sc_zone:
            storage_capacities[str(s)] = sc_zone
        if soc_zone:
            initial_soc[str(s)] = soc_zone
    return capacities, storage_capacities, initial_soc


def _mpc_windows(tft_cfg: dict[str, Any] | None = None) -> tuple[int, int]:
    """MPC 历史窗口与控制时域（T16 自 api/routes/mpc.py 下沉，闭环与
    internal 模式共用）。

    取 ``training.yaml`` 的 ``tft.past_window`` / ``tft.forecast_horizon``，
    缺失键时回退 72/48（与 TFT 训练默认一致）。
    """
    if tft_cfg is None:
        from thermanexus.control.forecast import _load_training_cfg

        tft_cfg = _load_training_cfg()["tft"]
    return (
        int(tft_cfg.get("past_window", 72)),
        int(tft_cfg.get("forecast_horizon", 48)),
    )


def _ensure_derived_with_solve(scenario: Any, path: Any) -> None:
    """懒物化 derived；缺 results 时现场求解投资 LP + 落盘（同步 helper）。

    由 ``run_mpc_closed_loop_pipeline`` 经 ``asyncio.to_thread`` 调用——评审
    Important-1：投资 LP（~40-90s）+ 物化写盘不阻塞事件循环。评审 Important-2：
    /optimize 不落盘、``export_investment_result`` 零调用者——干净环境无
    results → 现场求解投资 LP + 落盘，再物化。评审 Minor-1：投资 LP 无解
    （status 非 optimal）显式 ``RuntimeError``。

    Raises
    ------
    FileNotFoundError
        缺 results / 物化失败——原样穿透（→ 404，语义与 ``ensure_derived`` 一致）。
    RuntimeError
        投资 LP 无解（status 非 optimal）——评审 Minor-1。
    """
    from orchestration.core.assemble import ensure_derived
    from thermanexus.analysis.export import export_investment_result

    try:
        ensure_derived(scenario, path.parent)
    except FileNotFoundError:

        from orchestration.core.flows.optimize import run_full_optimize_pipeline

        results_dir = path.parent / "results"
        opt_result = run_full_optimize_pipeline(
            scenario.meta.id, scenario_path=path
        )
        status = opt_result.get("status")
        if status not in ("ok", "optimal"):
            raise RuntimeError(
                f"投资 LP 无解（status={status}）——thermasim 模式需要可行的投资解"
            ) from None
        export_investment_result(
            scenario.meta.id, cast(dict[str, Any], opt_result), results_dir
        )
        ensure_derived(scenario, path.parent)


# ---------------------------------------------------------------------------
# 公开符号表
# ---------------------------------------------------------------------------

__all__ = [
    "OptimizePipelineResult",
    "FullSeasonResult",
    "_RENEWABLE_TECH_PREFIXES",
    "_SLACK_KEY_HINT_MAP",
    "_infer_conflict_hints",
    "_detect_renewable_source_ids",
    "_estimate_total_emissions",
    "_to_sankey_flows",
    "_extract_investment_outputs",
    "_mpc_windows",
    "_ensure_derived_with_solve",
    "scenario_path",
]
