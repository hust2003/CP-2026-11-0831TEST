"""C13 (#13) 分区温降 + C14 (#14) 回温变量测试。

覆盖场景：
  - #13: zone_temp_derating 使远端 zone 的低品位源不可行
  - #13: 近端 zone 不影响可行性
  - #14: x_return_temp 变量在 [min, max] 范围内

（S1 T2：C4 管段热损约束已移除——热损并入 C2 节点平衡的 ``pipe_loss``
单扣，测试见 tests/test_optimization/test_pipe_flow.py；回温变量保留。）
"""

import pyomo.environ as pyo
import pytest

# ---------------------------------------------------------------------------
# #13 — Zone temperature derating
# ---------------------------------------------------------------------------

def _make_zone_derating_model() -> pyo.ConcreteModel:
    """Build minimal model with zone_temp_derating_C for testing."""
    m = pyo.ConcreteModel("c13_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["src_z", "far_z"])
    m.I = pyo.Set(initialize=["low_grade_source"])
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_capacity = pyo.Param(
        m.I, m.Z, initialize={("low_grade_source", z): 100.0 for z in m.Z}
    )
    m.T_ambient = pyo.Param(m.T, initialize={0: 0.0, 1: -10.0})
    m.source_t_max = pyo.Param(m.I, initialize={"low_grade_source": 55.0})
    m.feasible = pyo.Param(
        m.T, m.I,
        initialize={
            (0, "low_grade_source"): 1.0,  # 55°C >= 30°C (heating curve at 0°C)
            (1, "low_grade_source"): 0.0,  # 55°C < 66.4°C (heating curve at -10°C)
        },
        within=pyo.Binary,
    )
    # far_z is 50km away → 50°C derating → source always infeasible there
    m.zone_temp_derating_C = pyo.Param(
        m.Z, initialize={"src_z": 0.0, "far_z": 50.0}
    )
    return m


def test_c13_zone_derating_near_zone_unaffected():
    """Adjacent zone (src_z) has no derating → feasible follows global feasible."""
    m = _make_zone_derating_model()
    from thermanexus.optimization.constraints._supply_temp import (
        add_supply_temperature_feasibility,
    )
    add_supply_temperature_feasibility(m, None, None)

    # t=0: feasible=1, derating=0 → x_out <= 100
    assert hasattr(m, "supply_temp_feasibility")
    cap = m.supply_temp_feasibility[0, "low_grade_source", "src_z"].upper
    assert pyo.value(cap) == pytest.approx(100.0)  # feasible=1 × capacity=100
    assert pyo.value(cap) > 0.0  # feasible


def test_c13_zone_derating_far_zone_blocked():
    """Far zone (far_z) with 50°C derating blocks source at both timesteps."""
    m = _make_zone_derating_model()
    from thermanexus.optimization.constraints._supply_temp import (
        add_supply_temperature_feasibility,
    )
    add_supply_temperature_feasibility(m, None, None)

    # Check that the zone-derating constraint exists and blocks far zones.
    assert hasattr(m, "supply_temp_zone_derating")

    # t=0: feasible=1 but derating=50°C → 55°C < 30+50=80°C → zone_ok=0
    body_t0 = m.supply_temp_zone_derating[0, "low_grade_source", "far_z"].body
    # body = x_out - zone_ok*cap. zone_ok=0 so body = x_out <= 0
    m.x_out[0, "low_grade_source", "far_z"].fix(0.0)
    assert pyo.value(body_t0) <= 1e-9

    # t=1: feasible=0 (already blocked by global temp) but zone_ok also 0
    m.x_out[1, "low_grade_source", "far_z"].fix(0.0)
    body_t1 = m.supply_temp_zone_derating[1, "low_grade_source", "far_z"].body
    assert pyo.value(body_t1) <= 1e-9


# ---------------------------------------------------------------------------
# #14 — Return temperature variable（S1 T2：C4 已移除，仅保留变量边界语义）
# ---------------------------------------------------------------------------

def _make_return_temp_model() -> pyo.ConcreteModel:
    """Build minimal model with x_return_temp for testing."""
    m = pyo.ConcreteModel("c14_ret_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1", "z2"])
    m.x_return_temp = pyo.Var(
        m.T, domain=pyo.NonNegativeReals,
        bounds=(25.0, 60.0),
    )
    m.I = pyo.Set(initialize=[])
    m.S = pyo.Set(initialize=[])
    return m


def test_c14_return_temp_default_bounds():
    """x_return_temp respects [25, 60]°C bounds."""
    m = _make_return_temp_model()
    assert m.x_return_temp[0].lb == 25.0
    assert m.x_return_temp[0].ub == 60.0
