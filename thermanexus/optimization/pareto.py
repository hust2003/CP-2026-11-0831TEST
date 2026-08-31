"""ε-约束 Pareto 前沿——串行求解循环。

阶段 1：solve(emission) → emission_min
阶段 2：solve(cost) → emission_max（成本最优时的排放量）
阶段 3：从 emin 到 emax 的 ε 扫描，solve(cost) 且 emission_rhs = eps_k
阶段 4：filter_pareto_set() 移除非支配解。

算法：algorithm/02 epsilon-constraint Pareto。
"""

import contextlib
from typing import Any

import numpy as np
import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.solver import SolveResult
from thermanexus.profiling import profiling


def filter_pareto_set(results: list[SolveResult]) -> list[SolveResult]:
    """Remove dominated solutions.

    A dominates B if: cost_A <= cost_B AND emission_A <= emission_B
                       AND (cost_A < cost_B OR emission_A < emission_B)

    Cost comes from ``dual_values["_cost"]``; emission from
    ``dual_values["_emission"]`` when present (enriched points), else the
    ``objective`` (emission-minimisation solves).  Infeasible results are
    excluded.  Results are sorted by emission ascending.
    """
    valid = [r for r in results if r.status == "optimal" and r.objective is not None]
    if len(valid) < 2:
        return valid

    pareto: list[SolveResult] = []
    for i, ri in enumerate(valid):
        dominated = False
        for j, rj in enumerate(valid):
            if i == j:
                continue
            cost_i = _cost_of(ri)
            cost_j = _cost_of(rj)
            em_i = _emission_of(ri)
            em_j = _emission_of(rj)
            if (
                cost_j <= cost_i
                and em_j <= em_i
                and (cost_j < cost_i or em_j < em_i)
            ):
                dominated = True
                break
        if not dominated:
            pareto.append(ri)

    pareto.sort(key=_emission_of)
    return pareto


def _cost_of(result: SolveResult) -> float:
    """Extract cost from SolveResult dual_values."""
    if result.dual_values is None:
        return float("inf")
    return result.dual_values.get("_cost", float("inf"))


def _emission_of(result: SolveResult) -> float:
    """Extract emission — enriched ``dual_values["_emission"]`` or objective."""
    if result.dual_values is not None and "_emission" in result.dual_values:
        return result.dual_values["_emission"]
    return float(result.objective) if result.objective is not None else float("inf")


@profiling.profile("pareto.total")
def run_epsilon_constraint(
    config: Config,
    model_input: ModelInput,
    n_points: int = 20,
    solver_timeout_s: int = 600,
    peak_day_model_input: ModelInput | None = None,
) -> list[SolveResult]:
    """Epsilon-constraint Pareto frontier -- serial solve on the investment LP.

    1. Build investment model (capacity + dispatch decisions).
    2. solve(emission) -> emission_min
    3. solve(cost) -> emission_max (emission at the cost-optimal point)
    4. For epsilon_k in np.linspace(emin, emax, n_points):
         solve(cost) with a hard emission cap ``emission_expr <= epsilon_k``
    5. filter_pareto_set()

    Each point is enriched (``dual_values`` reserved keys): ``_cost``,
    ``_emission``, ``_capacities``, ``_renewable_share``, ``_lcoh``.

    I-1（spec 2026-08-11）：``peak_day_model_input`` 非 None 时注入全季
    峰值日流量下限——先解 cost（① 同口径，**仅作容量数据源**）→ 峰值日
    辅助 LP 提取逐管峰值（``investment._peak_day_flows``）→
    ``peak_flow_floor`` 挂载**恰好一次**（``investment._attach_peak_flow_floor``，
    激活契约）→ **重解 cost 并富化为报告的 r_cmin（评审 F1：最便宜端点
    必须携带下限——否则按典型日流量定径）**，此后每次 cost solve（含
    ε 扫描）都带下限；emission solve 无管成本目标，下限只对 w_p 下界
    （自由变量）——零目标影响、无可行性影响（下限值自同容量可行解提取）。
    None → 现状行为逐位一致。

    Parameters
    ----------
    config : Config
        Scenario configuration.
    model_input : ModelInput
        Pre-assembled data injection (typical-day sliced).
    n_points : int
        Number of epsilon grid points (default 20).
    solver_timeout_s : int
        HiGHS time limit per solve.
    peak_day_model_input : ModelInput or None
        全季 max 总需求日的 24h ModelInput（``PipelineResult.peak_day_model_input``）。
        None → 不注入下限（现状行为）。

    Returns
    -------
    list[SolveResult]
        Pareto frontier, non-dominated, sorted by emission ascending.
    """
    import pyomo.environ as pyo

    from thermanexus.optimization.investment import (
        _attach_peak_flow_floor,
        _peak_day_flows,
        build_investment_model,
    )
    from thermanexus.optimization.objectives import (
        build_cost_objective,
        build_emission_objective,
    )
    from thermanexus.optimization.solver import solve

    model = build_investment_model(config, model_input)

    # Attach cost/emission expressions once — post-solve extraction of both
    # objectives at every point (a solve only builds its own objective).
    build_cost_objective(model, config)
    build_emission_objective(model, config)

    if peak_day_model_input is not None:
        # ① 前置 cost 求解——仅作 ② 峰值日辅助 LP 的容量数据源（无地板
        # 容量，spec §2.1 ①→② 口径：``_peak_day_flows`` 经
        # ``extract_dispatch`` 直读本解 x_new）。
        r_cmin = solve(
            model, objective="cost", solver_timeout_s=solver_timeout_s,
        )
        if r_cmin.status != "optimal":
            return [r_cmin]
        w_p_peak = _peak_day_flows(
            config, model, peak_day_model_input, solver_timeout_s,
        )
        _attach_peak_flow_floor(model, config, model_input, w_p_peak)
        # 挂下限后重解 cost（评审 F1）——报告的 r_cmin（最便宜端点，成本
        # 最低不可被支配淘汰）必须携带全季峰值流量下限，否则最便宜端点按
        # 典型日流量定径（I-1 病灶）。本解兼作 phase 2 端点（emission_max
        # 数据源）——emission 域与每次 ε 扫描 cost solve 同口径（均含下限）。
        r_cmin = solve(
            model, objective="cost", solver_timeout_s=solver_timeout_s,
        )
        if r_cmin.status != "optimal":
            return [r_cmin]
        # Enrich immediately — the model is still at the cost-min state.
        r_cmin = _enrich_result(model, r_cmin, config, model_input)
    else:
        r_cmin = None

    # Phase 1: emission minimisation, cost-regularised (1e-6) so capacity
    # decisions are well-defined — the pure emission objective has no CAPEX
    # term and leaves x_new unbounded at its 1e9 default.
    r_emin = solve(
        model,
        objective="emission",
        solver_timeout_s=solver_timeout_s,
        cost_regularization=1e-6,
    )
    if r_emin.status != "optimal":
        return [r_emin]
    # Enrich immediately — the model is still at the emission-min state.
    r_emin = _enrich_result(model, r_emin, config, model_input)

    # Phase 2: cost minimisation (emission_max = emission at cost-optimal)
    if r_cmin is None:
        r_cmin = solve(model, objective="cost", solver_timeout_s=solver_timeout_s)
        if r_cmin.status != "optimal":
            return [r_emin]
        r_cmin = _enrich_result(model, r_cmin, config, model_input)

    results = [r_emin, r_cmin]
    # Emission ranges come from the ENRICHED points: the raw objective is the
    # regularised emission value (phase 1) or the COST (phase 2) — using it
    # as the sweep range would leave the emission cap ~1e9 and every sweep
    # solve at the cost-optimal point.
    emin_val = _emission_of(r_emin)
    emax_val = _emission_of(r_cmin)

    if emin_val == float("inf") or emax_val == float("inf"):
        with profiling.timed("pareto.filter"):
            return filter_pareto_set(results)
    if emax_val <= emin_val:
        with profiling.timed("pareto.filter"):
            return filter_pareto_set(results)

    # Phase 3: epsilon-constraint sweep.  The cap is a HARD constraint on the
    # emission expression (previously emission_rhs was set as a Param with no
    # consuming constraint, so every sweep solve was the cost-optimal point).
    model.emission_rhs = pyo.Param(initialize=emax_val, mutable=True)
    model.emission_cap = pyo.Constraint(
        expr=model.emission_expr <= model.emission_rhs
    )

    for i, eps in enumerate(np.linspace(emin_val, emax_val, n_points)[1:-1]):
        with profiling.timed(f"pareto.point.{i}"):
            model.emission_rhs.set_value(eps)
            try:
                r = solve(
                    model, objective="cost", solver_timeout_s=solver_timeout_s
                )
                if r.status == "optimal":
                    results.append(
                        _enrich_result(model, r, config, model_input)
                    )
            except Exception:
                continue

    with profiling.timed("pareto.filter"):
        return filter_pareto_set(results)


def _enrich_result(
    model: pyo.ConcreteModel,
    result: SolveResult,
    config: Config,
    model_input: ModelInput,
) -> SolveResult:
    """Attach cost, emission, capacities, renewable share and LCOH to a result.

    Evaluates both objective expressions on the solved model, so cost and
    emission are correct at every point regardless of which objective was
    minimised.  Stored in ``dual_values`` reserved keys (``_cost`` must stay
    for ``filter_pareto_set`` and ``tests/test_pareto.py``).
    """
    import pyomo.environ as pyo

    from thermanexus.optimization.objectives import _operating_scale
    from thermanexus.optimization.solver import extract_dispatch

    # dual_values 为 dict[str, float]，但 enriched keys（_capacities 等）注入非标量
    duals: dict[str, Any] = dict(result.dual_values or {})

    if hasattr(model, "cost_expr") and model.cost_expr is not None:
        with contextlib.suppress(Exception):
            duals["_cost"] = float(pyo.value(model.cost_expr))
    if hasattr(model, "emission_expr") and model.emission_expr is not None:
        with contextlib.suppress(Exception):
            duals["_emission"] = float(pyo.value(model.emission_expr))

    dispatch = extract_dispatch(model)
    duals["_capacities"] = dispatch.capacities
    # S6 T2：投资储热容量 {storage: {zone: MWh}}（x_new_storage 解）。
    duals["_storage_capacities"] = dispatch.storage_capacities

    renewable_ids = set(_detect_renewable_source_ids(config))
    total_cap = sum(
        cap
        for zones in dispatch.capacities.values()
        for cap in zones.values()
    )
    renewable_cap = sum(
        cap
        for src, zones in dispatch.capacities.items()
        if src in renewable_ids
        for cap in zones.values()
    )
    duals["_renewable_share"] = (
        renewable_cap / total_cap if total_cap > 0.0 else 0.0
    )

    # LCOH estimate: annual cost / annual heat supply [CNY/MWh].  Annual heat
    # scales typical-day demand by the same cluster-weight × season-day
    # factors the operating cost objective uses.
    annual_heat_mwh = 0.0
    try:
        scale = _operating_scale(model, config)
        zone_pos = {zid: zi for zi, zid in enumerate(model_input.zone_ids)}
        for ti, t in enumerate(model.T):
            s = scale[t] if scale is not None else 1.0
            for z in model.Z:
                annual_heat_mwh += s * model_input.demand[ti, zone_pos[str(z)]]
    except Exception:
        annual_heat_mwh = 0.0
    duals["_lcoh"] = (
        duals.get("_cost", 0.0) / annual_heat_mwh
        if annual_heat_mwh > 0.0
        else 0.0
    )

    # -- Exergy efficiency (η_ex) ------------------------------------------
    # System-level exergy efficiency (Lin et al. 2026 Eq. 16):
    #   Ex_in  = Σ_t Σ_i P_out[i,t] × (1 - T_amb[t] / (T_max[i] + 273.15))
    #   Ex_out = Σ_t D_total[t] × (1 - T_amb[t] / (t_req[t] + 273.15))
    #   η_ex = Ex_out / Ex_in
    # where t_req[t] = heating_curve.t_supply(T_amb[t]) is the time-varying
    # demand-side temperature.  Falls back to the old Carnot-approximation
    # proxy (fixed 10 °C ambient) when the heating curve is unavailable.
    if (
        hasattr(model, "x_out")
        and hasattr(model, "source_t_max")
        and hasattr(model, "T_ambient")
    ):
        try:
            scale = _operating_scale(model, config)
            heating_curve = getattr(
                getattr(config, "network_params", None), "heating_curve", None
            )

            if heating_curve is not None:
                # -- System-level η_ex with time-varying demand temperature --
                ex_in = 0.0
                ex_out = 0.0
                for ti, t in enumerate(model.T):
                    s = scale[ti] if scale is not None else 1.0
                    t_amb_c = pyo.value(model.T_ambient[t])
                    t_amb_k = t_amb_c + 273.15
                    t_req_c = heating_curve.t_supply(t_amb_c)
                    t_req_k = t_req_c + 273.15

                    # Input exergy: Σ_i P_out[i,t] × (1 - T_amb / T_max_i)
                    for i in model.I:
                        t_max_k = pyo.value(model.source_t_max[i]) + 273.15
                        if t_max_k <= 0.0:
                            continue
                        carnot_in = 1.0 - t_amb_k / t_max_k
                        for z in model.Z:
                            x = pyo.value(model.x_out[t, i, z])
                            ex_in += s * x * carnot_in

                    # Output exergy: D_total[t] × (1 - T_amb / t_req[t])
                    d_total = sum(
                        pyo.value(model.demand[t, z]) for z in model.Z
                    )
                    carnot_out = (
                        (1.0 - t_amb_k / t_req_k) if t_req_k > 0.0 else 0.0
                    )
                    ex_out += s * d_total * carnot_out

                duals["_exergy_efficiency"] = (
                    ex_out / ex_in if ex_in > 0.0 else 0.0
                )
                duals["_exergy_input_mwh"] = ex_in
                duals["_exergy_output_mwh"] = ex_out
            else:
                # -- Fallback: Carnot-approximation proxy (fixed 10 °C) --
                # η_ex ≈ Σ(x_out · Carnot_i) / Σ(x_out),
                # Carnot_i = 1 - T_amb_ref/T_max_i, T_amb_ref = 283.15 K.
                # Structural proxy (not true fuel-input exergy) — sufficient
                # for Pareto-point comparison and "quality dimension" reporting.
                exergy_num = 0.0   # Carnot-weighted output
                exergy_den = 0.0   # total output
                t_amb_k = 283.15   # 10 °C reference ambient [K]
                for ti, t in enumerate(model.T):
                    s = scale[ti] if scale is not None else 1.0
                    for i in model.I:
                        t_max_k = pyo.value(model.source_t_max[i]) + 273.15
                        carnot = (
                            max(0.0, 1.0 - t_amb_k / t_max_k)
                            if t_max_k > 0 else 0.0
                        )
                        for z in model.Z:
                            x = pyo.value(model.x_out[t, i, z])
                            exergy_num += s * x * carnot
                            exergy_den += s * x
                duals["_exergy_efficiency"] = (
                    exergy_num / exergy_den if exergy_den > 0.0 else 0.0
                )
        except Exception:
            duals["_exergy_efficiency"] = 0.0

    return SolveResult(
        status=result.status,
        objective=result.objective,
        solver_time_s=result.solver_time_s,
        slack_report=result.slack_report,
        dual_values=duals,
        termination_condition=result.termination_condition,
        # S1 T5 管径成本单列 + S10 T1 现金流字段——Pareto 富化点必须透传，
        # 否则批量组合排名的管径成本构成（S9 §3.2）丢失。
        is_local_optimum=result.is_local_optimum,
        pipe_capex_CNY=result.pipe_capex_CNY,
        pump_cost_CNY=result.pump_cost_CNY,
        capex_source_CNY=result.capex_source_CNY,
        capex_pipe_CNY=result.capex_pipe_CNY,
        capex_storage_CNY=result.capex_storage_CNY,
        capex_CNY=result.capex_CNY,
        opex_annual_CNY=result.opex_annual_CNY,
        crf_source=result.crf_source,
        crf_pipe=result.crf_pipe,
        crf_storage=result.crf_storage,
    )


def _detect_renewable_source_ids(config: Config | None) -> list[str]:
    """Auto-detect renewable source IDs (name/ID prefixes + fuel types).

    Mirrors the heuristic in ``orchestration/core/planning.py``
    (``_detect_renewable_source_ids``) — kept local so ``optimization/``
    stays independent of the API layer.
    """
    renewable: list[str] = []
    if config is None:
        return renewable
    prefixes = (
        "solar", "air_source_hp", "water_source_hp", "ground_source_hp",
        "industrial_waste_heat", "biomass",
    )
    for src_id in getattr(config.technologies, "sources", {}):
        te = getattr(config, "techno_economic", None)
        sp = (te.source_params or {}).get(src_id) if te else None
        if sp:
            fuel = getattr(sp, "fuel_type", "") or ""
            if fuel in ("biomass", "solar", "geothermal", "wind"):
                renewable.append(src_id)
                continue
        if any(src_id.lower().startswith(p) for p in prefixes):
            renewable.append(src_id)
    return renewable


def merge_pareto_frontiers(
    *frontiers: list[SolveResult],
) -> list[SolveResult]:
    """Merge multiple Pareto frontiers into a global non-dominated set.

    Each frontier is typically produced by an independent scenario variant
    (e.g. different technology mix, topology, or retrofit depth).  This
    function concatenates all frontiers, removes dominated solutions across
    the union, and tags each result with its source variant label.

    A solution dominates another if it is no worse in all objectives
    (cost, emission) and strictly better in at least one.

    Parameters
    ----------
    *frontiers : list[SolveResult]
        One or more Pareto frontiers (lists of SolveResult).

    Returns
    -------
    list[SolveResult]
        Global non-dominated set, sorted by emission ascending.
        Each result's ``dual_values["_variant\"]`` is preserved if present.
    """
    merged: list[SolveResult] = []
    for frontier in frontiers:
        merged.extend(frontier)
    return filter_pareto_set(merged)
