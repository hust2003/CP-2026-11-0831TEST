"""C8 树状管网流量约束测试。

验证从 physics/distribution.py 迁入的约束构建逻辑。
"""

import pyomo.environ as pyo

import thermanexus.optimization.constraints._tree  # noqa: F401
from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
from thermanexus.physics.distribution import SecondaryNetwork


def _build_basic_model():
    """构建最小 LP 模型供约束测试。"""
    m = pyo.ConcreteModel("test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["zone_a"])
    m.I = pyo.Set(initialize=["src1"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.demand = pyo.Param(
        m.T, m.Z,
        initialize={(t, z): 50.0 for t in [0, 1] for z in ["zone_a"]},
    )
    return m


def test_c8_skips_without_distribution_tree():
    """C8 does nothing when model lacks _distribution_tree."""
    m = pyo.ConcreteModel("c8_skip")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["src1"])

    CONSTRAINT_REGISTRY["tree"](m, None, None)

    assert not hasattr(m, "_secondary_entry_balance")


def test_c8_tree_adds_constraints():
    """树状管网添加流量守恒约束和管段流量变量。"""
    net = SecondaryNetwork(
        zone_id="zone_a",
        building_nodes=["b1", "b2"],
        entry_nodes=["sub"],
        pipe_defs=[("sub", "b1", 100.0, 200.0), ("sub", "b2", 150.0, 200.0)],
    )
    m = _build_basic_model()
    m._distribution_tree = net

    CONSTRAINT_REGISTRY["tree"](m, None, None)

    assert hasattr(m, "_secondary_entry_balance")
    assert hasattr(m, "_secondary_pipe_flow")


def test_c8_meshed_skips():
    """环状管网暂不添加约束（deferred）。"""
    net = SecondaryNetwork(
        zone_id="zone_a",
        building_nodes=["b1", "b2"],
        entry_nodes=["sub1", "sub2"],
        pipe_defs=[("sub1", "b1", 100.0, 200.0), ("sub2", "b2", 150.0, 200.0)],
    )
    m = _build_basic_model()
    m._distribution_tree = net

    CONSTRAINT_REGISTRY["tree"](m, None, None)

    assert not hasattr(m, "_secondary_entry_balance")


def test_c8_skips_wrong_zone():
    """zone_id 不在模型 Z 中时跳过。"""
    net = SecondaryNetwork(
        zone_id="zone_x",
        building_nodes=["b1"],
        entry_nodes=["sub"],
        pipe_defs=[("sub", "b1", 100.0, 200.0)],
    )
    m = _build_basic_model()  # Z = {"zone_a"}
    m._distribution_tree = net

    CONSTRAINT_REGISTRY["tree"](m, None, None)

    assert not hasattr(m, "_secondary_entry_balance")


def test_c8_pipe_flow_vars_for_each_segment():
    """每个管段创建流量变量（字符串键 "from>to"）。"""
    net = SecondaryNetwork(
        zone_id="zone_a",
        building_nodes=["b1", "b2"],
        entry_nodes=["sub"],
        pipe_defs=[("sub", "b1", 100.0, 200.0), ("sub", "b2", 150.0, 200.0)],
    )
    m = _build_basic_model()
    m._distribution_tree = net

    CONSTRAINT_REGISTRY["tree"](m, None, None)

    var_keys = list(m._secondary_pipe_flow.keys())
    for (u, v) in net.pipe_segments:
        assert (0, f"{u}>{v}") in var_keys
