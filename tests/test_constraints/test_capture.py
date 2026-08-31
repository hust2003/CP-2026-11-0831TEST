"""C9 碳捕集约束测试。

验证从 physics/capture_unit.py 迁入的约束构建逻辑。
"""

import pyomo.environ as pyo
import pytest

import thermanexus.optimization.constraints._capture  # noqa: F401
from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
from thermanexus.physics.capture_unit import CarbonCaptureUnit


def _build_capture_model():
    """构建含排放源的最小模型。"""
    m = pyo.ConcreteModel("test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp", "gas_boiler"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.demand = pyo.Param(
        m.T, m.Z,
        initialize={(t, z): 50.0 for t in [0, 1] for z in ["z1"]},
    )
    m.emission_factor = pyo.Param(
        m.I,
        initialize={"coal_chp": 0.34, "gas_boiler": 0.20},
    )
    return m


def test_c9_skips_without_capture_unit():
    """C9 does nothing when model lacks _capture_unit."""
    m = pyo.ConcreteModel("c9_skip")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["src1"])

    CONSTRAINT_REGISTRY["carbon_capture"](m, None, None)

    assert not hasattr(m, "x_capture_rate")


def test_c9_adds_capture_variables():
    """C9 创建捕集率和热需求变量。"""
    unit = CarbonCaptureUnit()
    m = _build_capture_model()
    m._capture_unit = unit

    CONSTRAINT_REGISTRY["carbon_capture"](m, None, None)

    assert hasattr(m, "x_capture_rate")
    assert hasattr(m, "capture_heat")
    assert hasattr(m, "capture_recovered_heat")
    assert hasattr(m, "_capture_rate_limit")


def test_c9_capture_rate_indexed_correctly():
    """捕集率变量按 (T, Z) 索引。"""
    unit = CarbonCaptureUnit()
    m = _build_capture_model()
    m._capture_unit = unit

    CONSTRAINT_REGISTRY["carbon_capture"](m, None, None)

    assert (0, "z1") in m.x_capture_rate
    assert (1, "z1") in m.x_capture_rate


def test_c9_skips_without_capture_rate_attr():
    """_capture_unit 无 capture_rate 属性时静默跳过。"""
    m = _build_capture_model()
    m._capture_unit = object()  # 无 capture_rate 属性

    CONSTRAINT_REGISTRY["carbon_capture"](m, None, None)

    assert not hasattr(m, "x_capture_rate")


def test_c9_capture_limit_uses_actual_emission_factor():
    """捕集率上限应按各源实际排放因子计算，而非固定 0.3。"""
    unit = CarbonCaptureUnit(capture_rate=0.9)
    m = _build_capture_model()
    m.efficiency = pyo.Param(
        m.I, initialize={"coal_chp": 0.85, "gas_boiler": 0.92}
    )
    m._capture_unit = unit

    CONSTRAINT_REGISTRY["carbon_capture"](m, None, None)

    # 100 MW 煤出力 → 排放 0.34/0.85 × 100 = 40 tCO2/h → 上限 0.9 × 40 = 36
    m.x_out[0, "coal_chp", "z1"].fix(100.0)
    m.x_out[0, "gas_boiler", "z1"].fix(0.0)
    m.x_capture_rate[0, "z1"].fix(0.0)
    # pyo 将 `a <= b` 存为 body = a − b, upper = 0
    body = pyo.value(m._capture_rate_limit[0, "z1"].body)
    assert body == pytest.approx(-0.9 * 0.34 / 0.85 * 100.0)
