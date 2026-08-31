"""C12 高品位热源门控的测试。"""

import pyomo.environ as pyo


def test_c12_tces_charge_gated():
    m = pyo.ConcreteModel("c12_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp", "air_source_hp"])
    m.S = pyo.Set(initialize=["thermochemical"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)

    # only coal_chp can charge TCES (T_max >= 150degC)
    m.source_t_max = pyo.Param(
        m.I, initialize={"coal_chp": 180, "air_source_hp": 65}
    )
    m.storage_charge_temp_threshold = pyo.Param(
        m.S, initialize={"thermochemical": 150}
    )

    import thermanexus.optimization.constraints._high_grade  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["high_grade"](m, None, None)

    assert hasattr(m, "high_grade_source")
    # x_charge <= Sum_{i: T_max >= 150} x_out[i]
    # coal_chp has T_max=180 >= 150, air_source_hp has T_max=65 < 150
    m.x_out[0, "coal_chp", "z1"].fix(100)
    m.x_out[0, "air_source_hp", "z1"].fix(50)
    m.x_charge[0, "thermochemical", "z1"].fix(100)
    # constraint body: x_charge - sum(high_grade x_out) <= 0
    # 100 - 100 = 0 -> feasible
    body = pyo.value(m.high_grade_source[0, "z1"].body)
    assert body is not None
    assert abs(body) <= 1e-9


def test_c12_no_tces_skips():
    """No thermochemical storage -> constraint not added."""
    m = pyo.ConcreteModel("c12_no_tces")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.S = pyo.Set(initialize=["water_tank"])

    import thermanexus.optimization.constraints._high_grade  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["high_grade"](m, None, None)

    assert not hasattr(m, "high_grade_source")
