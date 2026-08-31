"""峰值容量约束（DECISIONS 2026-06-15 方案 A）的测试。

C1 扩展：Sum_i x_cap[i,z] >= peak_demand_mw[z] * margin。
峰值需求来自全采暖季（非典型日）；margin 默认 1.05。
"""

import numpy as np
import pyomo.environ as pyo
import pytest

import thermanexus.optimization.constraints._peak_demand  # noqa: F401
from contracts import ModelInput
from tests.test_investment import DummyConfig
from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY


def _stub_config(margin: float | None = None):
    """Minimal config carrying only the peak margin field."""
    attrs = {"peak_capacity_margin": margin} if margin is not None else {}
    return type("Cfg", (), attrs)()


def _factory_model(peak_mw: float = 50.0):
    """Minimal model with x_new + peak_demand_mw Param (as in investment LP)."""
    m = pyo.ConcreteModel("peak_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp", "gas_boiler"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_capacity = pyo.Param(
        m.I, m.Z,
        initialize={(i, "z1"): 1e9 for i in m.I},
    )
    m.peak_demand_mw = pyo.Param(m.Z, initialize={"z1": peak_mw})
    return m


def test_peak_demand_adds_constraint_with_default_margin():
    """Factory adds peak_demand + target = peak x 1.05 (default margin)."""
    m = _factory_model(peak_mw=50.0)
    CONSTRAINT_REGISTRY["peak_demand"](m, _stub_config(), None)

    assert hasattr(m, "peak_demand")
    assert pyo.value(m.peak_demand_target["z1"]) == pytest.approx(52.5)

    # x_new fixed above target -> body - lower >= 0 (feasible).
    # Note: Pyomo stores >= constraints as body = Sum_i x_new, lower = target.
    m.x_new["coal_chp", "z1"].fix(30.0)
    m.x_new["gas_boiler", "z1"].fix(25.0)
    violation = (
        pyo.value(m.peak_demand["z1"].body)
        - pyo.value(m.peak_demand["z1"].lower)
    )
    assert violation >= -1e-9, f"violation should be >= 0, got {violation}"

    # x_new fixed below target -> violation < 0
    m.x_new["gas_boiler", "z1"].fix(5.0)
    violation = (
        pyo.value(m.peak_demand["z1"].body)
        - pyo.value(m.peak_demand["z1"].lower)
    )
    assert violation < -1e-9, f"violation should be < 0, got {violation}"


def test_peak_demand_margin_from_config():
    """peak_capacity_margin config override scales the target."""
    m = _factory_model(peak_mw=100.0)
    CONSTRAINT_REGISTRY["peak_demand"](m, _stub_config(margin=1.2), None)

    assert pyo.value(m.peak_demand_target["z1"]) == pytest.approx(120.0)


def test_peak_demand_skips_without_peak_param():
    """No peak data injected (MPC / operation / forge) -> factory no-op."""
    m = pyo.ConcreteModel("peak_skip")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)

    CONSTRAINT_REGISTRY["peak_demand"](m, _stub_config(), None)
    assert not hasattr(m, "peak_demand")
    assert not hasattr(m, "peak_demand_target")


# -- 高温级容量分级约束（2026-08-09，54-zone capacity 族修复）---------------
# C14 cascade 要求高温需求（T_max >= 90 °C）由高品位源承担——投资 LP 容量
# 约束按品位分级：Sum_{high-grade} x_cap >= peak_demand_high_mw * margin。
# 否则总容量够（Σ x_cap >= 总峰值）但高品位源容量不足 → 运行 LP 全季
# 高温级缺额 infeasible（xian-54-001 实测：zone 19 coal_chp 310 MW <
# 高温峰值 371.4 MW）。


def _factory_model_grade(
    high_peak_mw: float = 371.4, total_peak_mw: float = 1857.0
):
    """Investment-style model with total + high-grade peak params.

    coal_chp: T_max=120 °C（高品位）；air_source_hp: T_max=55 °C（低品位）。
    """
    m = pyo.ConcreteModel("peak_grade_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp", "air_source_hp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_capacity = pyo.Param(
        m.I, m.Z, initialize={(i, "z1"): 1e9 for i in m.I}
    )
    m.peak_demand_mw = pyo.Param(m.Z, initialize={"z1": total_peak_mw})
    m.peak_demand_high_mw = pyo.Param(
        m.Z, initialize={"z1": high_peak_mw}
    )
    m.source_t_max = pyo.Param(
        m.I, initialize={"coal_chp": 120.0, "air_source_hp": 55.0}
    )
    return m


def test_peak_demand_high_grade_capacity():
    """高品位源容量 >= 高温级峰值 x margin——仅低品位源够不算数。"""
    m = _factory_model_grade()
    CONSTRAINT_REGISTRY["peak_demand"](m, _stub_config(), None)

    assert hasattr(m, "peak_demand_high_grade")
    # target = 371.4 x 1.05 = 389.97（默认 margin）
    assert pyo.value(m.peak_demand_high_target["z1"]) == pytest.approx(389.97)

    # 总容量够（100 + 1850 = 1950 >= 1857x1.05=1949.85）但高品位不足（100 < 389.97）
    m.x_new["coal_chp", "z1"].fix(100.0)
    m.x_new["air_source_hp", "z1"].fix(1850.0)
    total_viol = (
        pyo.value(m.peak_demand["z1"].body)
        - pyo.value(m.peak_demand["z1"].lower)
    )
    assert total_viol >= -1e-9, f"total capacity ok, violation={total_viol}"
    high_viol = (
        pyo.value(m.peak_demand_high_grade["z1"].body)
        - pyo.value(m.peak_demand_high_grade["z1"].lower)
    )
    assert high_viol < -1e-9, f"high-grade should violate, got {high_viol}"

    # 补足高品位容量（400 >= 389.97）→ 分级约束满足
    m.x_new["coal_chp", "z1"].fix(400.0)
    high_viol = (
        pyo.value(m.peak_demand_high_grade["z1"].body)
        - pyo.value(m.peak_demand_high_grade["z1"].lower)
    )
    assert high_viol >= -1e-9, f"high-grade ok after fix, got {high_viol}"


def test_peak_demand_high_grade_absent_noop():
    """peak_demand_high_mw 未注入（或 source_t_max 缺失）→ 分级约束不激活。"""
    m = _factory_model_grade()
    del m.peak_demand_high_mw
    CONSTRAINT_REGISTRY["peak_demand"](m, _stub_config(), None)
    assert not hasattr(m, "peak_demand_high_grade")
    assert not hasattr(m, "peak_demand_high_target")

    m2 = _factory_model_grade()
    del m2.source_t_max
    CONSTRAINT_REGISTRY["peak_demand"](m2, _stub_config(), None)
    assert not hasattr(m2, "peak_demand_high_grade")

    # 无任何峰值注入 → 工厂整体 no-op（原有向后兼容语义）
    m3 = pyo.ConcreteModel("peak_skip3")
    m3.T = pyo.Set(initialize=[0])
    m3.Z = pyo.Set(initialize=["z1"])
    m3.I = pyo.Set(initialize=["coal_chp"])
    m3.x_new = pyo.Var(m3.I, m3.Z, domain=pyo.NonNegativeReals)
    CONSTRAINT_REGISTRY["peak_demand"](m3, _stub_config(), None)
    assert not hasattr(m3, "peak_demand")
    assert not hasattr(m3, "peak_demand_high_grade")


def test_peak_demand_high_grade_investment_infeasible_then_optimal():
    """投资 LP 求解：高品位源 max_capacity 不足 → infeasible；补足 → optimal。"""
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import solve

    zone_ids = ["z1"]
    source_ids = ["coal_chp", "air_source_hp"]
    storage_ids: list[str] = []
    n_t = 24
    config = DummyConfig(zone_ids, source_ids, storage_ids)
    config.technologies.sources["coal_chp"].overrides["max_capacity_mw"] = 300.0
    config.technologies.sources["air_source_hp"].overrides[
        "max_capacity_mw"
    ] = 2000.0

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100.0,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
        peak_demand_mw=np.array([1857.0]),
        peak_demand_high_mw=np.array([371.4]),
    )

    # 高温级 target = 371.4 x 1.05 = 389.97 > coal_chp 上限 300 → infeasible
    # （总容量 300 + 2000 = 2300 >= 1949.85 无碍——仅分级约束失效）。
    model = build_investment_model(config, mi)
    result = solve(model, objective="cost", solver_timeout_s=60)
    assert result.status == "infeasible", (
        f"expected infeasible, got {result.status}"
    )

    # 补足高品位容量（400 >= 389.97）→ optimal
    config.technologies.sources["coal_chp"].overrides["max_capacity_mw"] = 400.0
    model2 = build_investment_model(config, mi)
    result2 = solve(model2, objective="cost", solver_timeout_s=60)
    assert result2.status == "optimal", (
        f"expected optimal, got {result2.status}"
    )


def test_peak_demand_investment_model_rebuilds_on_x_new():
    """build_investment_model rebinds peak_demand to x_new (not x_capacity)."""
    zone_ids = ["z1"]
    source_ids = ["coal_chp", "gas_boiler"]
    n_t = 2
    config = DummyConfig(zone_ids, source_ids, [])

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=[],
        timesteps=list(range(n_t)),
        peak_demand_mw=np.array([110.0]),
    )

    from thermanexus.optimization.investment import build_investment_model

    model = build_investment_model(config, mi)
    assert hasattr(model, "peak_demand")
    assert pyo.value(model.peak_demand_target["z1"]) == pytest.approx(115.5)

    # x_capacity is 1e9 — if the constraint still referenced it, body would be
    # huge positive.  Rebound to x_new: fixing both below target must violate.
    model.x_new["coal_chp", "z1"].fix(60.0)
    model.x_new["gas_boiler", "z1"].fix(50.0)
    violation = (
        pyo.value(model.peak_demand["z1"].body)
        - pyo.value(model.peak_demand["z1"].lower)
    )
    assert violation < -1e-9, (
        f"peak_demand should bind on x_new, violation={violation}"
    )
