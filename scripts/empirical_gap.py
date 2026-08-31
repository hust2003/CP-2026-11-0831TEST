"""MILP-LP 紧性验证脚本（经验 gap 量化）。

构建一个小型调度问题（2 zones × 4 sources × 24h），分别以 LP 和 MILP
求解，报告整数间隙（integrality gap）。MILP 引入二元 commit 变量
:math:`u[t,i,z] \\in \\{0,1\\}`，对 must-run / CHP 机组施加最小出力
约束（O8）；LP 松弛为 :math:`u \\in [0,1]`。

整数间隙定义::

    gap% = (obj_MILP − obj_LP) / obj_LP × 100

gap% 越小，LP 松弛越紧——说明 LP 调度策略越接近整数最优，
为「LP 替代 MILP」的竞赛方法论提供实证支撑。

用法::

    uv run python scripts/empirical_gap.py
    uv run python scripts/empirical_gap.py --zones 3 --sources 5 --hours 48

参考文献
--------
Verhelst (2012) —— LP 松弛在热电协同调度中的紧性理论边界。
"""

from __future__ import annotations

import argparse
import sys

import numpy as np
import pyomo.environ as pyo
from pyomo.opt import TerminationCondition


# ---------------------------------------------------------------------------
# Synthetic problem data
# ---------------------------------------------------------------------------

ZONE_IDS = ["z1", "z2"]
SOURCE_IDS = ["coal_chp", "gas_boiler", "solar_thermal", "electric_boiler"]
STORAGE_IDS: list[str] = []

# Capacity per source-zone [MW]
CAPACITIES: dict[str, dict[str, float]] = {
    "coal_chp": {"z1": 120.0, "z2": 80.0},
    "gas_boiler": {"z1": 60.0, "z2": 60.0},
    "solar_thermal": {"z1": 30.0, "z2": 20.0},
    "electric_boiler": {"z1": 40.0, "z2": 40.0},
}

# Source characteristics
FUEL_COST = {"coal_chp": 120.0, "gas_boiler": 200.0, "solar_thermal": 0.0, "electric_boiler": 650.0}
EFFICIENCY = {"coal_chp": 0.85, "gas_boiler": 0.92, "solar_thermal": 1.0, "electric_boiler": 0.98}
MIN_LOAD_PCT = {"coal_chp": 0.40}  # must-run units only
MUST_RUN = {"coal_chp"}
RAMP_RATE = {"coal_chp": 0.50, "gas_boiler": 0.80, "solar_thermal": 1.0, "electric_boiler": 1.0}

# Demand profile: sinusoidal with peak at hour 6 (morning) and 18 (evening)
def _demand_profile(n_hours: int, n_zones: int, peak_mw: float = 150.0) -> np.ndarray:
    """Synthetic heat demand [MW] with morning + evening peaks."""
    t = np.arange(n_hours)
    # Two-peak pattern: 6am and 6pm
    base = 0.4 * peak_mw
    morning = 0.35 * peak_mw * np.exp(-0.5 * ((t - 6) / 3) ** 2)
    evening = 0.25 * peak_mw * np.exp(-0.5 * ((t - 18) / 4) ** 2)
    profile = base + morning + evening
    # Replicate across zones with slight variation
    demand = np.column_stack([profile * (0.8 + 0.4 * z / max(n_zones - 1, 1))
                              for z in range(n_zones)])
    return demand


# ---------------------------------------------------------------------------
# Model builders
# ---------------------------------------------------------------------------

def build_base_model(n_hours: int, zone_ids: list[str], source_ids: list[str],
                     capacities: dict[str, dict[str, float]]) -> pyo.ConcreteModel:
    """Build a minimal dispatch LP (no integer variables)."""
    m = pyo.ConcreteModel()
    m.T = pyo.Set(initialize=list(range(n_hours)))
    m.Z = pyo.Set(initialize=zone_ids)
    m.I = pyo.Set(initialize=source_ids)

    demand = _demand_profile(n_hours, len(zone_ids))
    m.demand = pyo.Param(m.T, m.Z,
                         initialize={(t, z): float(demand[t, zi])
                                     for t in range(n_hours)
                                     for zi, z in enumerate(zone_ids)})

    m.fuel_cost = pyo.Param(m.I, initialize={i: FUEL_COST[i] for i in source_ids})
    m.efficiency = pyo.Param(m.I, initialize={i: EFFICIENCY[i] for i in source_ids})
    m.ramp = pyo.Param(m.I, initialize={i: RAMP_RATE[i] for i in source_ids})

    m.cap = pyo.Param(m.I, m.Z,
                      initialize={(i, z): capacities.get(i, {}).get(z, 0.0)
                                  for i in source_ids for z in zone_ids})

    m.min_load = pyo.Param(m.I,
                           initialize={i: MIN_LOAD_PCT.get(i, 0.0) for i in source_ids})

    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)

    # Objective: minimise total fuel cost
    def _obj(m):
        return sum(m.fuel_cost[i] / m.efficiency[i] * m.x_out[t, i, z]
                   for t in m.T for i in m.I for z in m.Z)
    m.obj = pyo.Objective(rule=_obj, sense=pyo.minimize)

    # Thermal balance per zone per timestep
    def _balance(m, t, z):
        return sum(m.x_out[t, i, z] for i in m.I) >= m.demand[t, z]
    m.balance = pyo.Constraint(m.T, m.Z, rule=_balance)

    # Capacity limit
    def _cap(m, t, i, z):
        return m.x_out[t, i, z] <= m.cap[i, z]
    m.cap_limit = pyo.Constraint(m.T, m.I, m.Z, rule=_cap)

    # Ramp constraint
    def _ramp(m, t, i, z):
        if t == 0:
            return pyo.Constraint.Skip
        return m.x_out[t, i, z] - m.x_out[t - 1, i, z] <= m.ramp[i] * m.cap[i, z]
    m.ramp_con = pyo.Constraint(m.T, m.I, m.Z, rule=_ramp)

    def _ramp_dn(m, t, i, z):
        if t == 0:
            return pyo.Constraint.Skip
        return m.x_out[t - 1, i, z] - m.x_out[t, i, z] <= m.ramp[i] * m.cap[i, z]
    m.ramp_dn_con = pyo.Constraint(m.T, m.I, m.Z, rule=_ramp_dn)

    return m


def build_milp_model(n_hours: int, zone_ids: list[str], source_ids: list[str],
                     capacities: dict[str, dict[str, float]]) -> pyo.ConcreteModel:
    """Build the MILP variant with binary commitment variables.

    For must-run / CHP units, introduce u[t,i,z] ∈ {0, 1} and enforce:
        x_out[t,i,z] >= min_load_pct * cap[i,z] * u[t,i,z]
        x_out[t,i,z] <= cap[i,z] * u[t,i,z]
    This is the classic unit-commitment minimum-load constraint (O8).
    """
    m = build_base_model(n_hours, zone_ids, source_ids, capacities)

    # Identify units that need binary commitment
    commit_units = [i for i in source_ids if i in MUST_RUN]
    m.CU = pyo.Set(initialize=commit_units)

    # Binary commitment variable
    m.u = pyo.Var(m.T, m.CU, m.Z, domain=pyo.Binary)

    # Minimum load constraint: when committed, output >= min_load * cap
    def _min_load_con(m, t, i, z):
        return m.x_out[t, i, z] >= m.min_load[i] * m.cap[i, z] * m.u[t, i, z]
    m.min_load_con = pyo.Constraint(m.T, m.CU, m.Z, rule=_min_load_con)

    # Capacity coupling: output <= cap * u (forces u=1 when generating)
    def _cap_coupling(m, t, i, z):
        return m.x_out[t, i, z] <= m.cap[i, z] * m.u[t, i, z]
    m.cap_coupling = pyo.Constraint(m.T, m.CU, m.Z, rule=_cap_coupling)

    return m


# ---------------------------------------------------------------------------
# Solver
# ---------------------------------------------------------------------------

def solve_model(model: pyo.ConcreteModel, *, mip: bool = False) -> dict:
    """Solve the model with HiGHS and return result dict."""
    solver = pyo.SolverFactory("highs")
    solver.options["output_flag"] = False
    solver.options["mip_rel_gap"] = 1e-6
    solver.options["mip_abs_gap"] = 1e-4
    solver.options["time_limit"] = 60.0

    results = solver.solve(model, tee=False)

    status = results.solver.termination_condition
    obj_val = None
    if status == TerminationCondition.optimal:
        obj_val = pyo.value(model.obj)
    elif status == TerminationCondition.feasible:
        obj_val = pyo.value(model.obj)

    return {
        "status": str(status),
        "objective": obj_val,
        "mip": mip,
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="MILP-LP tightness gap experiment")
    parser.add_argument("--zones", type=int, default=2, help="Number of zones")
    parser.add_argument("--sources", type=int, default=4, help="Number of sources")
    parser.add_argument("--hours", type=int, default=24, help="Number of timesteps")
    args = parser.parse_args()

    zone_ids = ZONE_IDS[: args.zones]
    source_ids = SOURCE_IDS[: args.sources]
    n_hours = args.hours

    print("=" * 60)
    print("MILP-LP Tightness Gap Experiment")
    print("=" * 60)
    print(f"Zones:    {zone_ids}")
    print(f"Sources:  {source_ids}")
    print(f"Hours:    {n_hours}")
    print(f"MUST_RUN: {[s for s in source_ids if s in MUST_RUN]}")
    print()

    # Solve LP relaxation
    print("Solving LP relaxation ... ", end="", flush=True)
    lp_model = build_base_model(n_hours, zone_ids, source_ids, CAPACITIES)
    lp_result = solve_model(lp_model, mip=False)
    print(f"{lp_result['status']}, obj = {lp_result['objective']:.2f} CNY")

    # Solve MILP
    print("Solving MILP (binary commit) ... ", end="", flush=True)
    milp_model = build_milp_model(n_hours, zone_ids, source_ids, CAPACITIES)
    milp_result = solve_model(milp_model, mip=True)
    print(f"{milp_result['status']}, obj = {milp_result['objective']:.2f} CNY")

    print()
    print("-" * 60)

    if lp_result["objective"] is not None and milp_result["objective"] is not None:
        gap = milp_result["objective"] - lp_result["objective"]
        gap_pct = gap / lp_result["objective"] * 100 if lp_result["objective"] > 0 else 0.0
        print(f"LP objective:   {lp_result['objective']:>12.2f} CNY")
        print(f"MILP objective: {milp_result['objective']:>12.2f} CNY")
        print(f"Absolute gap:   {gap:>12.2f} CNY")
        print(f"Relative gap:   {gap_pct:>11.3f}%")
        print()
        if gap_pct < 1.0:
            verdict = "TIGHT — LP relaxation is near-optimal (gap < 1%)"
        elif gap_pct < 5.0:
            verdict = "ACCEPTABLE — LP is a reasonable approximation (gap < 5%)"
        else:
            verdict = "LOOSE — LP relaxation may mislead (gap >= 5%)"
        print(f"Verdict: {verdict}")
    else:
        print(f"LP status: {lp_result['status']}")
        print(f"MILP status: {milp_result['status']}")
        print("Could not compute gap (one or both infeasible/timeout).")
        sys.exit(1)

    print("-" * 60)


if __name__ == "__main__":
    main()
