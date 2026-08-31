"""换热站容量约束（C18）测试——S1 T2 显式管段流语义。

覆盖场景：
  - 无 _substation_capacity → 工厂跳过
  - 无管网 P → 工厂跳过
  - 一次侧到达量受限于 zone 聚合容量（substation_capacity_limit）
  - 到达量按到达方向计（q⁺ 到 dst(p)、q⁻ 到 src(p)），与 C2 节点平衡同口径
    （含换热站热损 (1−sl_z) 折减——C18b 语义已并入到达项）

C18b 热损在 C2 节点平衡内的折减行为由 test_optimization/test_pipe_flow.py
的 test_substation_loss_factor 钉住（P1-5）。
"""

import pyomo.environ as pyo
import pytest


class _Pipe:
    def __init__(self, from_z, to_z):
        self.from_zone = from_z
        self.to_zone = to_z
        self.length_m = 1000.0
        self.diameter_mm = 500.0
        self.is_existing = False


def _run_substation(model, cfg=None):
    import thermanexus.optimization.constraints._substation  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    CONSTRAINT_REGISTRY["substation"](model, cfg, None)


def _make_model(zones, pipes, cap, sl=None):
    """最小 C18 消费模型（逐管索引 P + q±）。"""
    m = pyo.ConcreteModel("c18_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=zones)
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.S = pyo.Set(initialize=[])
    m.P = pyo.Set(initialize=range(len(pipes)))
    m._pipe_defs = pipes
    m.q_plus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.q_minus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m._substation_capacity = pyo.Param(m.Z, initialize=cap)
    if sl:
        m._substation_loss = pyo.Param(m.Z, initialize=sl)
    return m


def test_c18_skips_without_substation_capacity():
    m = pyo.ConcreteModel("c18_no_cap")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.P = pyo.Set(initialize=[0])
    m._pipe_defs = [_Pipe("z0", "z1")]
    m.q_plus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.q_minus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    # _substation_capacity 刻意缺失

    _run_substation(m)
    assert not hasattr(m, "substation_capacity_limit")


def test_c18_skips_without_pipe_pairs():
    m = _make_model(["z1"], [], cap={"z1": 60.0})

    _run_substation(m)
    assert not hasattr(m, "substation_capacity_limit")


def test_c18_limits_inflow_to_zone_capacity():
    """q⁺ 到达 dst(p)=z2 受限于 z2 聚合容量；q⁻ 到达 src(p)=z1 同理计列。"""
    m = _make_model(["z1", "z2"], [_Pipe("z1", "z2")], cap={"z1": 0.0, "z2": 60.0})

    _run_substation(m)
    assert hasattr(m, "substation_capacity_limit")

    m.q_plus[0, 0].set_value(50.0)
    m.q_minus[0, 0].set_value(0.0)
    assert pyo.value(m.substation_capacity_limit[0, "z2"].body) == pytest.approx(50.0)
    assert pyo.value(m.substation_capacity_limit[0, "z2"].upper) == pytest.approx(60.0)
    # z1 的到达量 = q⁻（src 端到达）·(1−sl) = 0 ≤ 0
    assert pyo.value(m.substation_capacity_limit[0, "z1"].body) == pytest.approx(0.0)


def test_c18_q_minus_arrival_counts_at_src():
    """q⁻（dst→src）到达 src(p)=z1，计入 z1 的到达量（同节点平衡口径）。"""
    m = _make_model(["z1", "z2"], [_Pipe("z1", "z2")], cap={"z1": 30.0, "z2": 0.0})

    _run_substation(m)

    m.q_minus[0, 0].set_value(25.0)
    body = pyo.value(m.substation_capacity_limit[0, "z1"].body)
    assert body == pytest.approx(25.0)
    assert pyo.value(m.substation_capacity_limit[0, "z1"].upper) == pytest.approx(30.0)


def test_c18_arrival_discounted_by_substation_loss():
    """到达量按 (1−sl_z) 折减（与 C2 节点平衡到达项同口径，P1-5 平移）。"""
    m = _make_model(
        ["z1", "z2"],
        [_Pipe("z1", "z2")],
        cap={"z1": 0.0, "z2": 60.0},
        sl={"z1": 0.0, "z2": 0.2},
    )

    _run_substation(m)

    # q⁺=50 到达 z2 → 50·(1−0.2) = 40 ≤ 60
    m.q_plus[0, 0].set_value(50.0)
    m.q_minus[0, 0].set_value(0.0)
    body = pyo.value(m.substation_capacity_limit[0, "z2"].body)
    assert body == pytest.approx(40.0)
    # 无换热站损（sl=0）时 q⁺=80 超过容量 60 → 违例
    m2 = _make_model(
        ["z1", "z2"],
        [_Pipe("z1", "z2")],
        cap={"z1": 0.0, "z2": 60.0},
    )
    _run_substation(m2)
    m2.q_plus[0, 0].set_value(80.0)
    m2.q_minus[0, 0].set_value(0.0)
    body_viol = pyo.value(m2.substation_capacity_limit[0, "z2"].body)
    assert body_viol > pyo.value(m2.substation_capacity_limit[0, "z2"].upper)
