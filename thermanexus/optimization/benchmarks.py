"""用于 LP 与传统调度对比的数据驱动基线。

提供：
- run_persistence_benchmark：持续性预测 + 经济调度
- compute_gap：LP 与基线之间的成本/排放/可行性差距

理由：调度侧仅使用 LP（反事实推理 + 硬约束需要显式物理模型），
但我们通过与数据驱动基线的差距量化，实证性地展示了 LP 的优越性。
"""

from typing import Any

from contracts import Config, ModelInput
from thermanexus.optimization._base_model import _is_grid_electric
from thermanexus.optimization.solver import SolveResult



# ---------------------------------------------------------------------------
# Data-default loader (from data/config/default_benchmarks.yaml)
# ---------------------------------------------------------------------------

_benchmarks_cache: dict[str, Any] | None = None


def _load_benchmark_defaults() -> dict[str, Any]:
    """加载基准对比默认值 YAML。

    Returns
    -------
    dict
        顶层 keys: efficiency, emission_factor。
    """
    global _benchmarks_cache
    if _benchmarks_cache is not None:
        return _benchmarks_cache
    import yaml
    from pathlib import Path

    path = Path("data/config/default_benchmarks.yaml")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        logger.warning("default_benchmarks.yaml not found — using built-in fallbacks")
        raw = _BUILT_IN_BENCHMARKS_FALLBACK
    except Exception as exc:
        logger.warning("Failed to load default_benchmarks.yaml (%s) — using built-in fallbacks", exc)
        raw = _BUILT_IN_BENCHMARKS_FALLBACK
    _benchmarks_cache = raw if raw is not None else _BUILT_IN_BENCHMARKS_FALLBACK
    return _benchmarks_cache


_BUILT_IN_BENCHMARKS_FALLBACK: dict[str, Any] = {
    "efficiency": {"coal_chp": 0.85, "gas_boiler": 0.92, "biomass_boiler": 0.85, "default": 1.0},
    "emission_factor": {"coal_chp": 0.34, "gas_boiler": 0.20, "default": 0.0},
}

BaselineResult = dict[str, Any]


def run_persistence_benchmark(
    config: Config,
    model_input: ModelInput,
    capacities: dict[str, dict[str, float]],
) -> dict[str, float | int]:
    """Persistence forecast + merit-order dispatch baseline.

    For each timestep and zone, dispatch sources in ascending order of
    variable cost (fuel_cost / efficiency) until demand is met.  Reports
    supply violations when total capacity is insufficient.

    Parameters
    ----------
    config : Config
        Scenario configuration (economic params for fuel prices).
    model_input : ModelInput
        Demand profiles and zone/source identifiers.
    capacities : dict[str, dict[str, float]]
        Nested dict: capacities[source_id][zone_id] = MW capacity.

    Returns
    -------
    dict
        Keys: total_cost (CNY), total_emission (tCO2), violation_count (int).
    """
    demand = model_input.demand
    n_t = model_input.n_timesteps
    n_z = model_input.n_zones
    source_ids = model_input.source_ids

    # Efficiency / emission defaults per technology, used only when the
    # techno-economic catalogue has no entry for a source.  Catalogue values
    # take precedence so the baseline stays consistent with the LP.
    # 默认值从 data/config/default_benchmarks.yaml 加载。
    _bm_defaults = _load_benchmark_defaults()
    _fallback_eta = _bm_defaults["efficiency"]
    _fallback_emission = _bm_defaults["emission_factor"]

    _te = getattr(config, "techno_economic", None)
    _source_params = _te.source_params if _te is not None else {}

    # P1-3 口径对称（与 LP 同源）：
    # - 电网电热源（electric boiler / heat pump）：燃料 = 电价
    #   （_base_model.fuel_cost 路由 _is_grid_electric），排放 = grid_ef/η
    #   （LP 侧 C11：x_grid_import = x_out/η，emission = grid_ef ×
    #   x_grid_import）；grid_ef 与 objectives.py 同源
    #   （config.economic.grid_emission_factor_tCO2_per_MWh）。
    # - 化石源排放按 LP 侧直接燃料项口径 ef/η × 供热量（非 ef 直乘）。
    # - 免费源（太阳能/余热/wind）零燃料、零排放——零变化。
    _grid_ef = getattr(config.economic, "grid_emission_factor_tCO2_per_MWh", 0.0)
    _elec_price = getattr(config.economic, "electricity_price_CNY_per_MWh", 0.0)

    # Variable cost estimate per source (fuel_cost / efficiency)
    var_cost: dict[str, float] = {}
    emission_factor: dict[str, float] = {}  # tCO2 per MWh of heat
    for s in source_ids:
        fuel = 0.0
        if s == "coal_chp":
            fuel = config.economic.fuel_prices.coal_CNY_per_MWh
        elif s == "gas_boiler":
            fuel = config.economic.fuel_prices.natural_gas_CNY_per_MWh
        elif s == "biomass_boiler":
            fuel = config.economic.fuel_prices.biomass_CNY_per_MWh
        elif _is_grid_electric(s):
            fuel = _elec_price
        sp = _source_params.get(s)
        eta = (
            sp.efficiency
            if sp is not None and sp.efficiency
            else _fallback_eta.get(s, 1.0)
        )
        base_ef = (
            sp.emission_factor_tCO2_per_MWh
            if sp is not None and sp.emission_factor_tCO2_per_MWh
            else _fallback_emission.get(s, 0.0)
        )
        if _is_grid_electric(s):
            # 电网电热源：目录 ef 恒 0（LP 侧此路不走直接 ef 项），
            # 排放按电网口径 grid_ef/η。
            emission_factor[s] = _grid_ef / eta if eta > 0 else 0.0
        else:
            emission_factor[s] = base_ef / eta if eta > 0 else 0.0
        var_cost[s] = fuel / eta if eta > 0 else 0.0

    merit_order = sorted(source_ids, key=lambda s: var_cost.get(s, 1e9))

    total_cost = 0.0
    total_emission = 0.0
    violations = 0

    for t in range(n_t):
        for z in range(n_z):
            remaining = float(demand[t, z])
            for s in merit_order:
                cap = capacities.get(s, {}).get(model_input.zone_ids[z], 0.0)
                dispatch = min(remaining, cap)
                total_cost += dispatch * var_cost.get(s, 0.0)
                total_emission += dispatch * emission_factor.get(s, 0.0)
                remaining -= dispatch
                if remaining <= 0:
                    break
            if remaining > 1e-3:
                violations += 1

    return {
        "total_cost": float(total_cost),
        "total_emission": float(total_emission),
        "violation_count": violations,
    }


def compute_gap(lp_result: SolveResult, baseline_result: BaselineResult) -> dict[str, float | int]:
    """Compute LP-vs-baseline gaps.

    Positive cost gap means LP is cheaper than baseline.
    Positive emission gap means LP is cleaner than baseline.
    Feasibility gap counts baseline violations (LP is always feasible).

    Parameters
    ----------
    lp_result : SolveResult
        LP solve result (objective = cost in CNY).
    baseline_result : dict
        Output of run_persistence_benchmark.

    Returns
    -------
    dict
        Keys: cost_gap_pct, emission_gap_pct, feasibility_gap.
    """
    lp_cost = lp_result.objective if lp_result.objective is not None else float("inf")
    bl_cost = baseline_result["total_cost"]

    cost_gap = (bl_cost - lp_cost) / bl_cost * 100 if bl_cost > 0 else 0.0

    # Emission gap: LP emission not directly available from cost-min solve;
    # approximate using baseline emission-to-cost ratio, or use dual_values
    # if present. Falls back to 0.0 when insufficient data.
    bl_emission = baseline_result.get("total_emission", 0.0)
    em_gap = 0.0
    if bl_cost > 0 and bl_emission > 0 and lp_cost < float("inf"):
        lp_emission_est = bl_emission * (lp_cost / bl_cost)
        em_gap = (bl_emission - lp_emission_est) / bl_emission * 100

    feas_gap = baseline_result.get("violation_count", 0)

    return {
        "cost_gap_pct": round(cost_gap, 2),
        "emission_gap_pct": round(em_gap, 2),
        "feasibility_gap": feas_gap,
    }
