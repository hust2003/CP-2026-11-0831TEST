"""CHP 最小出力约束（O8）的测试。"""

import pyomo.environ as pyo

import thermanexus.optimization.constraints._chp  # noqa: F401
from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY


def _build_minimal_model(chp_units: list[str] | None = None,
                         min_load_pct: dict[str, float] | None = None):
    """构建用于测试的最小模型。"""
    m = pyo.ConcreteModel("chp_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp", "gas_boiler"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_capacity = pyo.Param(
        m.I, m.Z,
        initialize={(i, z): 100.0 for i in ["coal_chp", "gas_boiler"] for z in ["z1"]},
        mutable=True,
    )
    if chp_units:
        m._chp_units = pyo.Set(initialize=chp_units)
        m.min_load_pct = pyo.Param(
            m.I,
            initialize=min_load_pct or {},
        )
    return m


def test_chp_skips_without_chp_units():
    """CHP 约束在模型无 _chp_units 时静默跳过。"""
    m = _build_minimal_model()
    CONSTRAINT_REGISTRY["chp_min_load"](m, None, None)
    assert not hasattr(m, "chp_min_load_constraint")


def test_chp_creates_constraint_for_must_run():
    """存在 must_run 热源时，约束工厂创建 chp_min_load_constraint。"""
    m = _build_minimal_model(
        chp_units=["coal_chp"],
        min_load_pct={"coal_chp": 0.40, "gas_boiler": 0.0},
    )
    CONSTRAINT_REGISTRY["chp_min_load"](m, None, None)
    assert hasattr(m, "chp_min_load_constraint")


def test_chp_constraint_body_enforces_minimum():
    """约束体正确表达 x_out >= min_load_pct * capacity。"""
    m = _build_minimal_model(
        chp_units=["coal_chp"],
        min_load_pct={"coal_chp": 0.40, "gas_boiler": 0.0},
    )
    CONSTRAINT_REGISTRY["chp_min_load"](m, None, None)
    c = m.chp_min_load_constraint[0, "coal_chp", "z1"]
    # capacity=100, min_load_pct=0.40 → 下界 = 40 MW
    assert c.lb == pytest.approx(40.0, rel=1e-6)
    # 固定 x_out=50 → body=50, slack=10
    m.x_out[0, "coal_chp", "z1"].fix(50.0)
    assert pyo.value(c.body) == pytest.approx(50.0, rel=1e-6)


def test_chp_does_not_constrain_non_chp():
    """非 CHP 热源（gas_boiler）不受 chp_min_load 约束。"""
    m = _build_minimal_model(
        chp_units=["coal_chp"],
        min_load_pct={"coal_chp": 0.40, "gas_boiler": 0.0},
    )
    CONSTRAINT_REGISTRY["chp_min_load"](m, None, None)
    # gas_boiler 不在 _chp_units 中，不应出现在约束索引里
    assert ("gas_boiler" in list(m.chp_min_load_constraint.index_set()[1])) is False


import pytest  # noqa: E402
