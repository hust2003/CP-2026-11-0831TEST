"""C11b 电网交互约束（E1）——以电定热调峰峰值需求上限。

验证 peak_demand_limit_MW 在高峰窗口对 x_grid_import 的上限约束，
以及 no-op 条件（None 限值、缺 x_grid_import、缺 electricity_price）。
"""

import pyomo.environ as pyo
import pytest

import thermanexus.optimization.constraints._grid_interaction  # noqa: F401
from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

# ==============================================================================
# Helpers
# ===============================================================================


class _Econ:
    """Minimal EconomicParams stand-in for factory dispatch."""

    peak_demand_limit_MW: float | None = None


def _dispatch_grid_interaction(
    n_t: int = 4,
    price_profile: list[float] | None = None,
    limit_mw: float | None = 50.0,
) -> pyo.ConcreteModel:
    """Build a minimal model with x_grid_import + electricity_price and dispatch."""
    if price_profile is None:
        price_profile = [50.0, 50.0, 200.0, 200.0][:n_t]

    m = pyo.ConcreteModel("grid_interaction_test")
    m.T = pyo.Set(initialize=list(range(n_t)))
    m.electricity_price = pyo.Param(
        m.T, initialize={t: price_profile[t] for t in range(n_t)}
    )
    m.x_grid_import = pyo.Var(m.T, domain=pyo.NonNegativeReals)

    econ = _Econ()
    econ.peak_demand_limit_MW = limit_mw
    cfg = type("Cfg", (), {"economic": econ})()

    CONSTRAINT_REGISTRY["grid_interaction"](m, cfg, None)
    return m


# ==============================================================================
# Registry integrity
# ==============================================================================


def test_grid_interaction_registered_in_operation_constraints():
    """grid_interaction 已注册且在 OPERATION_CONSTRAINTS 列表中。"""
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    assert "grid_interaction" in CONSTRAINT_REGISTRY
    assert "grid_interaction" in OPERATION_CONSTRAINTS


# ==============================================================================
# No-op gate tests
# ==============================================================================


def test_grid_interaction_no_op_when_limit_none():
    """peak_demand_limit_MW=None → 约束不激活（向后兼容）。"""
    m = _dispatch_grid_interaction(limit_mw=None)
    assert not hasattr(m, "grid_interaction")


def test_grid_interaction_no_op_when_limit_zero():
    """peak_demand_limit_MW=0 → 约束不激活（非正数视为禁用）。"""
    m = _dispatch_grid_interaction(limit_mw=0.0)
    assert not hasattr(m, "grid_interaction")


def test_grid_interaction_no_op_without_grid_import_var():
    """缺 x_grid_import → 约束不激活（投资 LP 场景）。"""
    m = pyo.ConcreteModel("no_grid_import")
    m.T = pyo.Set(initialize=[0, 1])
    m.electricity_price = pyo.Param(m.T, initialize={0: 100, 1: 200})

    class Econ:
        peak_demand_limit_MW = 50.0

    cfg = type("Cfg", (), {"economic": Econ()})()
    CONSTRAINT_REGISTRY["grid_interaction"](m, cfg, None)
    assert not hasattr(m, "grid_interaction")


def test_grid_interaction_no_op_without_price():
    """缺 electricity_price → 约束不激活（无法判定高峰窗口）。"""
    m = pyo.ConcreteModel("no_price")
    m.T = pyo.Set(initialize=[0, 1])
    m.x_grid_import = pyo.Var(m.T, domain=pyo.NonNegativeReals)

    class Econ:
        peak_demand_limit_MW = 50.0

    cfg = type("Cfg", (), {"economic": Econ()})()
    CONSTRAINT_REGISTRY["grid_interaction"](m, cfg, None)
    assert not hasattr(m, "grid_interaction")


# ==============================================================================
# Functional tests
# ==============================================================================


def test_grid_interactive_active_with_limit_and_price():
    """limit 存在 + electricity_price 存在 → 约束激活。"""
    m = _dispatch_grid_interaction(limit_mw=50.0)
    assert hasattr(m, "grid_interaction")


def test_grid_interaction_skips_off_peak_window():
    """非高峰窗口（价格 <= 均值）→ 约束跳过（Skip）。

    TOU [50, 50, 200, 200] → 均值 125。t=0,1（价格 50 <= 125）→ Skip；
    t=2,3（价格 200 > 125）→ 激活。

    Pyomo 跳过约束不创建对应索引——访问被跳过的索引触发 KeyError。
    因此通过索引存在性判定 Skip。
    """
    m = _dispatch_grid_interaction(limit_mw=50.0)
    # t=0,1 → Skip（索引不存在）
    assert 0 not in m.grid_interaction, "t=0 应被跳过（索引不存在）"
    assert 1 not in m.grid_interaction, "t=1 应被跳过（索引不存在）"
    # t=2,3 → active upper-bound constraint
    assert 2 in m.grid_interaction
    assert 3 in m.grid_interaction
    assert m.grid_interaction[2].active
    assert m.grid_interaction[3].active


def test_grid_interaction_upper_bound_value():
    """高峰窗口约束上界 = peak_demand_limit_MW。

    Pyomo 上界约束 ``x <= limit`` 的 body = LHS（即 x 自身），upper = limit。
    Fix x_grid_import[t] = 60 > limit 50 → body 60 > upper 50（violated）。
    Fix at 40 < 50 → body 40 < upper 50（satisfied）。
    """
    m = _dispatch_grid_interaction(limit_mw=50.0)
    # t=2 是高峰窗口 → 约束激活
    m.x_grid_import[2].fix(60.0)
    upper = pyo.value(m.grid_interaction[2].upper)
    body = pyo.value(m.grid_interaction[2].body)
    assert upper == pytest.approx(50.0)
    assert body == pytest.approx(60.0)  # body = LHS = x_grid_import[2]
    assert body > upper  # violated: 60 > 50

    # Satisfied case
    m.x_grid_import[2].fix(40.0)
    body_ok = pyo.value(m.grid_interaction[2].body)
    assert body_ok == pytest.approx(40.0)  # body = LHS
    assert body_ok < upper  # satisfied: 40 < 50


def test_grid_interaction_end_to_end_peak_shaving():
    """端到端：高峰需求上限迫使模型低谷蓄热/高峰放热。

    TOU [50,50, 200,200, 50,50] → 均值 125，高峰 t=2,3。
    需求 100 MW，电锅炉 eta=0.99，storage 200 MWh / c_rate 0.3。
    SOC 在 t=0 和 t=5 固定为 0（循环边界）——中间 4 步充/放。
    无约束：高峰 t=2,3 购电 100/0.99 ≈ 101 MW（贵电）。
    有约束（limit=50）：高峰购电 ≤ 50 MW，其余由储热放电补。
    """
    from thermanexus.optimization.constraints import (
        CONSTRAINT_REGISTRY as REG,
    )
    from thermanexus.optimization.objectives import build_cost_objective

    def _build(with_limit: bool) -> pyo.ConcreteModel:
        m = pyo.ConcreteModel("e2e")
        m.T = pyo.Set(initialize=list(range(6)))
        m.Z = pyo.Set(initialize=["z1"])
        m.I = pyo.Set(initialize=["electric_boiler"])
        m.S = pyo.Set(initialize=["water_tank"])
        m.demand = pyo.Param(
            m.T, m.Z,
            initialize={(t, "z1"): 100.0 for t in range(6)},
        )
        # valley(0,1) → peak(2,3) → valley(4,5)；均值 125
        m.electricity_price = pyo.Param(
            m.T,
            initialize={
                0: 50.0, 1: 50.0, 2: 200.0, 3: 200.0, 4: 50.0, 5: 50.0,
            },
        )
        m.efficiency = pyo.Param(m.I, initialize={"electric_boiler": 0.99})
        m.fuel_cost = pyo.Param(m.I, initialize={"electric_boiler": 0.0})
        m.emission_factor = pyo.Param(m.I, initialize={"electric_boiler": 0.0})
        m.storage_rte = pyo.Param(m.S, initialize={"water_tank": 0.88})
        m.storage_self_discharge = pyo.Param(
            m.S, initialize={"water_tank": 0.002}
        )
        m.storage_c_rate = pyo.Param(m.S, initialize={"water_tank": 0.3})
        m.storage_cap = pyo.Param(
            m.S, m.Z, initialize={("water_tank", "z1"): 200.0}
        )
        m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
        m.x_grid_import = pyo.Var(m.T, domain=pyo.NonNegativeReals)
        m.x_grid_export = pyo.Var(m.T, domain=pyo.NonNegativeReals)
        m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
        m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
        m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
        m.x_capacity = pyo.Param(
            m.I, m.Z,
            initialize={("electric_boiler", "z1"): 200.0},
            mutable=True,
        )

        # Capacity + thermal balance + storage dynamics
        def _cap_rule(m, t, i, z):
            return m.x_out[t, i, z] <= m.x_capacity[i, z]

        m.capacity = pyo.Constraint(m.T, m.I, m.Z, rule=_cap_rule)

        def _tb_rule(m, t, z):
            return (
                sum(m.x_out[t, i, z] for i in m.I)
                + sum(
                    m.x_discharge[t, s, z] - m.x_charge[t, s, z]
                    for s in m.S
                )
                == m.demand[t, z]
            )

        m.thermal_balance = pyo.Constraint(m.T, m.Z, rule=_tb_rule)
        REG["storage_dynamics"](m, None, None)

        # SOC bounds: charge at t=0 from zero must be zero; fix SOC.
        m.x_soc[0, "water_tank", "z1"].fix(0.0)
        m.x_soc[5, "water_tank", "z1"].fix(0.0)

        def _discharge_bound(m, t, s, z):
            return m.x_discharge[t, s, z] <= m.x_soc[t, s, z]

        m.soc_discharge_bound = pyo.Constraint(
            m.T, m.S, m.Z, rule=_discharge_bound
        )

        # Electric balance
        REG["electric_balance"](m, None, None)

        # Grid interaction (E1) — only when with_limit
        if with_limit:
            class Econ:
                peak_demand_limit_MW = 50.0

            cfg = type("Cfg", (), {"economic": Econ()})()
            REG["grid_interaction"](m, cfg, None)

        build_cost_objective(m, None)
        return m

    # Solve without limit
    m_free = _build(with_limit=False)
    res_free = pyo.SolverFactory("appsi_highs").solve(m_free)
    assert res_free.solver.termination_condition in (
        "optimal", "globallyOptimal"
    )
    peak_import_free = max(
        pyo.value(m_free.x_grid_import[t]) for t in [2, 3]
    )

    # Solve with limit
    m_limit = _build(with_limit=True)
    res_limit = pyo.SolverFactory("appsi_highs").solve(m_limit)
    assert res_limit.solver.termination_condition in (
        "optimal", "globallyOptimal"
    )
    peak_import_limit = max(
        pyo.value(m_limit.x_grid_import[t]) for t in [2, 3]
    )

    # With limit: peak import <= limit (50 MW) + small tolerance
    assert peak_import_limit <= 50.0 + 1e-6, (
        f"Peak import {peak_import_limit:.2f} exceeds limit 50 MW"
    )
    # Without limit: peak import should be higher (full demand / eta)
    assert peak_import_free > peak_import_limit, (
        f"Free peak {peak_import_free:.2f} should exceed "
        f"limited peak {peak_import_limit:.2f}"
    )
