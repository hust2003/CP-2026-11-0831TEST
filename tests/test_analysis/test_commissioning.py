"""初调节方法测试（教材§12）。"""

from __future__ import annotations

import math

import pytest

from thermanexus.analysis.commissioning import (
    CommissioningTree,
    PipeSegmentDef,
    compensation_adjustment,
    proportional_adjustment,
    return_temp_adjustment,
    simulation_analysis,
)

# ---------------------------------------------------------------------------
# 测试管网拓扑
# ---------------------------------------------------------------------------
# 枝状二次网：
#                     entry（子站）
#                    /            \
#            pipeA (100m,DN100)   pipeD (200m,DN80)
#                  /   \                |
#      pipeB(50m,DN50) pipeC(60m,DN50) b3
#               |          |
#              b1         b2
#
# 建筑用户：b1, b2, b3

def _make_tree() -> CommissioningTree:
    pipes = [
        PipeSegmentDef("entry", "n1", 100.0, 100.0),
        PipeSegmentDef("n1", "b1", 50.0, 50.0),
        PipeSegmentDef("n1", "b2", 60.0, 50.0),
        PipeSegmentDef("entry", "b3", 200.0, 80.0),
    ]
    return CommissioningTree(
        zone_id="zone_test",
        entry_nodes=["entry"],
        building_nodes=["b1", "b2", "b3"],
        pipes=pipes,
    )


TARGET_FLOWS = {"b1": 2.0, "b2": 3.0, "b3": 4.0}  # kg/s


# ---------------------------------------------------------------------------
# 1. 比例调节法
# ---------------------------------------------------------------------------

def test_proportional_flow_conservation():
    """管段流量 = 下游用户目标流量之和（流量守恒）。"""
    tree = _make_tree()
    res = proportional_adjustment(tree, TARGET_FLOWS)
    assert res.method == "proportional"
    # n1 下游 = b1 + b2 = 5 kg/s
    assert res.pipe_flows_kg_s[("entry", "n1")] == pytest.approx(5.0)
    assert res.pipe_flows_kg_s[("n1", "b1")] == pytest.approx(2.0)
    assert res.pipe_flows_kg_s[("n1", "b2")] == pytest.approx(3.0)
    assert res.pipe_flows_kg_s[("entry", "b3")] == pytest.approx(4.0)


def test_proportional_valve_drops_nonnegative():
    """阀降 >= 0（只节流不增压）。"""
    tree = _make_tree()
    res = proportional_adjustment(tree, TARGET_FLOWS)
    for k, v in res.valve_drops_pa.items():
        assert v >= 0.0, f"阀降为负: {k} = {v}"


def test_proportional_pump_head_positive():
    """泵扬程为正。"""
    res = proportional_adjustment(_make_tree(), TARGET_FLOWS)
    assert res.pump_head_m > 0.0


def test_proportional_flow_ratios_all_unity():
    """树状管网比例法流量比 = 1.0（精确达到设计）。"""
    res = proportional_adjustment(_make_tree(), TARGET_FLOWS)
    for n in _make_tree().building_nodes:
        assert res.flow_ratios[n] == pytest.approx(1.0)


def test_proportional_node_pressures_finite():
    """节点压力有限且入口最高。"""
    tree = _make_tree()
    res = proportional_adjustment(tree, TARGET_FLOWS)
    presses = res.node_pressures_bar
    assert all(math.isfinite(p) for p in presses.values())
    # 入口压力 >= 各用户（沿流向降压）
    assert presses["entry"] >= presses["b1"]
    assert presses["entry"] >= presses["b2"]
    assert presses["entry"] >= presses["b3"]


def test_proportional_critical_path_valve_zero():
    """最不利环路阀降 = 0（无需节流）。"""
    tree = _make_tree()
    res = proportional_adjustment(tree, TARGET_FLOWS)
    # 至少有一个管段阀降为 0（最不利路径）
    assert min(res.valve_drops_pa.values()) == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# 2. 补偿调节法
# ---------------------------------------------------------------------------

def test_compensation_returns_result():
    """补偿法返回结果且方法名正确。"""
    tree = _make_tree()
    res = compensation_adjustment(tree, TARGET_FLOWS, base_valve="b3")
    assert res.method == "compensation"
    assert set(res.flow_ratios.keys()) == set(tree.building_nodes)


def test_compensation_ratios_sum_to_total():
    """补偿后各终端流量之和 = 设计总流量（流量守恒）。"""
    tree = _make_tree()
    res = compensation_adjustment(tree, TARGET_FLOWS, base_valve="b3")
    total = sum(TARGET_FLOWS.values())
    actual = sum(res.flow_ratios[n] * TARGET_FLOWS[n] for n in tree.building_nodes)
    assert actual == pytest.approx(total, rel=1e-6)


def test_compensation_iterations_bounded():
    """迭代次数在合理范围。"""
    res = compensation_adjustment(_make_tree(), TARGET_FLOWS, base_valve="b1")
    assert 1 <= res.iterations <= 50


# ---------------------------------------------------------------------------
# 3. 回水温度调节法
# ---------------------------------------------------------------------------

def test_return_temp_flows_proportional_to_load():
    """回水温度相等 → 所需流量与热负荷成正比。"""
    tree = _make_tree()
    loads = {"b1": 100.0, "b2": 200.0, "b3": 300.0}  # kW
    res = return_temp_adjustment(
        tree, target_return_temp=50.0, supply_temp_c=75.0, heat_loads_kw=loads,
    )
    assert res.method == "return_temp"
    # 流量比应正比于负荷比（b2/b1 = 2, b3/b1 = 3）
    ratios = res.flow_ratios
    assert ratios["b2"] / ratios["b1"] == pytest.approx(2.0, rel=1e-6)
    assert ratios["b3"] / ratios["b1"] == pytest.approx(3.0, rel=1e-6)


def test_return_temp_equal_means_equal_return_temp():
    """等负荷 → 等流量 → 等回水温度（流量比均为 1）。"""
    tree = _make_tree()
    loads = {"b1": 100.0, "b2": 100.0, "b3": 100.0}
    res = return_temp_adjustment(
        tree, target_return_temp=50.0, supply_temp_c=75.0, heat_loads_kw=loads,
    )
    for n in tree.building_nodes:
        assert res.flow_ratios[n] == pytest.approx(1.0, rel=1e-6)


def test_return_temp_invalid_temps_raises():
    """供水温度 <= 回水目标应抛 ValueError。"""
    tree = _make_tree()
    with pytest.raises(ValueError):
        return_temp_adjustment(
            tree, target_return_temp=80.0, supply_temp_c=75.0,
            heat_loads_kw={"b1": 1.0, "b2": 1.0, "b3": 1.0},
        )


def test_return_temp_default_loads_degenerate():
    """无热负荷时退化到均匀 1 kW，不报错。"""
    tree = _make_tree()
    res = return_temp_adjustment(tree, target_return_temp=50.0, supply_temp_c=75.0)
    assert res.method == "return_temp"
    assert any("1.0 kW" in note for note in res.notes)


# ---------------------------------------------------------------------------
# 4. 模拟分析法
# ---------------------------------------------------------------------------

def test_simulation_tree_no_loops():
    """枝状管网（无回路）：节点平衡直接求解，收敛。"""
    tree = _make_tree()
    node_eqs = {"entry": 9.0, "b1": -2.0, "b2": -3.0, "b3": -4.0}
    res = simulation_analysis(tree, node_eqs, loop_eqs=[])
    assert res.method == "simulation"
    assert res.converged
    # 管段流量满足节点平衡：entry 流出 = 9
    assert res.pipe_flows_kg_s[("entry", "n1")] == pytest.approx(5.0)
    assert res.pipe_flows_kg_s[("entry", "b3")] == pytest.approx(4.0)


def test_simulation_with_loop_converges():
    """环状管网 Hardy-Cross 平差收敛。"""
    # 菱形回路：entry - n1 - b1 - n2 - entry
    pipes = [
        PipeSegmentDef("entry", "n1", 100.0, 100.0),
        PipeSegmentDef("n1", "b1", 100.0, 80.0),
        PipeSegmentDef("b1", "n2", 100.0, 80.0),
        PipeSegmentDef("n2", "entry", 100.0, 100.0),
    ]
    tree = CommissioningTree(
        zone_id="zone_loop",
        entry_nodes=["entry"],
        building_nodes=["b1"],
        pipes=pipes,
    )
    node_eqs = {"entry": 5.0, "b1": -5.0}
    loop = [("entry", "n1"), ("n1", "b1"), ("b1", "n2"), ("n2", "entry")]
    res = simulation_analysis(tree, node_eqs, loop_eqs=[loop], max_iter=200)
    assert res.method == "simulation"
    # 对称回路 → 两侧流量近似相等
    g_upper = abs(res.pipe_flows_kg_s[("entry", "n1")])
    key_lower = (
        ("entry", "n2") if ("entry", "n2") in res.pipe_flows_kg_s
        else ("n2", "entry")
    )
    g_lower = abs(res.pipe_flows_kg_s.get(key_lower, 0.0))
    assert g_upper == pytest.approx(g_lower, rel=0.2)


def test_simulation_node_pressure_propagation():
    """节点压力从定压点传播，有限且入口最高。"""
    tree = _make_tree()
    node_eqs = {"entry": 9.0, "b1": -2.0, "b2": -3.0, "b3": -4.0}
    res = simulation_analysis(tree, node_eqs, loop_eqs=[], supply_pressure_bar=3.0)
    presses = res.node_pressures_bar
    assert presses["entry"] == pytest.approx(3.0)
    assert all(math.isfinite(p) for p in presses.values())
    assert all(presses["entry"] >= presses[n] for n in ["b1", "b2", "b3"])
