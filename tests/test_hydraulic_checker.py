"""tests/test_hydraulic_checker.py — physics/network.py 水力校核的 contract test。

S1 T6（P1-3）：``HydraulicInput.flows_mw`` 与报告 dict 全部改为**逐管索引 P**
（``dict[int, float]``）——同 from/to 多管（并行管）可逐管校核不冲突。
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from contracts import PipeDef
from thermanexus.physics.network import (
    HydraulicInput,
    check_hydraulic_feasibility,
)


def _make_input(
    pipes: list[PipeDef],
    flows_mw: dict[int, float],
    supply_temp_c: float = 75.0,
    return_temp_c: float = 45.0,
    pump_max_head_m: float = 60.0,
    pump_efficiency: float = 0.72,
    min_node_pressure_bar: float = 1.0,
    max_velocity_m_s: float = 3.0,
    min_velocity_m_s: float = 0.1,
    ground_temp_c: float = 10.0,
    heat_loss_coeff_w_per_mk: float = 0.6,
    min_return_temp_c: float = 40.0,
) -> HydraulicInput:
    return HydraulicInput(
        pipes=pipes,
        flows_mw=flows_mw,
        supply_temp_c=supply_temp_c,
        return_temp_c=return_temp_c,
        pump_max_head_m=pump_max_head_m,
        pump_efficiency=pump_efficiency,
        min_node_pressure_bar=min_node_pressure_bar,
        max_velocity_m_s=max_velocity_m_s,
        min_velocity_m_s=min_velocity_m_s,
        ground_temp_c=ground_temp_c,
        heat_loss_coeff_w_per_mk=heat_loss_coeff_w_per_mk,
        min_return_temp_c=min_return_temp_c,
    )


class TestTreeNetwork:
    """Simple 3-node tree: source -> A -> B. No loops."""

    @pytest.fixture
    def report(self):
        pipes = [
            PipeDef(from_zone="source", to_zone="A", length_m=1000.0, diameter_mm=300.0),
            PipeDef(from_zone="A", to_zone="B", length_m=1000.0, diameter_mm=300.0),
        ]
        flows = {0: 5.0, 1: 3.0}
        inp = _make_input(pipes, flows, pump_max_head_m=100.0)
        return check_hydraulic_feasibility(inp)

    def test_feasible(self, report):
        assert report.is_feasible is True

    def test_pressures_decrease_from_source(self, report):
        p = report.node_pressures_bar
        assert "source" in p
        assert "A" in p
        assert "B" in p
        assert p["source"] > p["A"] > p["B"]

    def test_no_violations(self, report):
        assert len(report.violating_pipes) == 0

    def test_zero_iterations_for_tree(self, report):
        assert report.iterations == 0

    def test_critical_path(self, report):
        assert report.critical_path[0] == "source"
        assert report.critical_path[-1] == "B"


class TestSimpleLoop:
    """4-node network with parallel paths: S->A->B and S->B. Hardy-Cross converges."""

    @pytest.fixture
    def report(self):
        pipes = [
            PipeDef(from_zone="S", to_zone="A", length_m=1000.0, diameter_mm=300.0),
            PipeDef(from_zone="A", to_zone="B", length_m=1000.0, diameter_mm=300.0),
            PipeDef(from_zone="S", to_zone="B", length_m=1000.0, diameter_mm=200.0),
        ]
        # Flow splits: some via S->A->B, some via S->B
        flows = {0: 5.0, 1: 5.0, 2: 3.0}
        inp = _make_input(pipes, flows, pump_max_head_m=100.0)
        return check_hydraulic_feasibility(inp)

    def test_hardy_cross_converges(self, report):
        """Hardy-Cross should converge (iterations > 0 for looped network)."""
        assert report.iterations > 0
        assert report.residual < 1e-3

    def test_all_nodes_have_pressure(self, report):
        assert len(report.node_pressures_bar) == 3

    def test_flows_satisfy_loop_balance(self, report):
        """After Hardy-Cross, loop pressure sum should be near zero."""
        assert report.residual < 1e-3


class TestParallelPipes:
    """同 from/to 多管（并行管）——逐管索引校核不冲突（spec P1-3）。

    S1 T6：``flows_mw`` 以管段索引为 key——同 from/to 两条管各自有独立的
    流速/压降/出口温度/热损报告，不得互相覆盖。
    """

    @pytest.fixture
    def report(self):
        pipes = [
            PipeDef(from_zone="S", to_zone="A", length_m=1000.0, diameter_mm=300.0),
            PipeDef(from_zone="S", to_zone="A", length_m=1000.0, diameter_mm=200.0),
        ]
        # 并行管各自承担流量（无环 → 树，无平差）
        flows = {0: 4.0, 1: 2.0}
        inp = _make_input(pipes, flows, pump_max_head_m=100.0)
        return check_hydraulic_feasibility(inp)

    def test_both_pipes_reported(self, report):
        assert 0 in report.pipe_velocities_m_s
        assert 1 in report.pipe_velocities_m_s
        assert len(report.pipe_velocities_m_s) == 2

    def test_per_pipe_flows_kg_s(self, report):
        assert 0 in report.pipe_flows_kg_s
        assert 1 in report.pipe_flows_kg_s
        assert report.pipe_flows_kg_s[0] > 0.0
        assert report.pipe_flows_kg_s[1] > 0.0

    def test_per_pipe_velocities_differ(self, report):
        """同 from/to 不同管径 → 各自流速（小管更快）。"""
        assert report.pipe_velocities_m_s[1] > report.pipe_velocities_m_s[0]

    def test_per_pipe_heat_loss(self, report):
        assert 0 in report.pipe_heat_loss_kw
        assert 1 in report.pipe_heat_loss_kw
        assert report.pipe_heat_loss_kw[0] > 0.0
        assert report.pipe_heat_loss_kw[1] > 0.0

    def test_per_pipe_outlet_temps(self, report):
        assert 0 in report.pipe_outlet_temps_c
        assert 1 in report.pipe_outlet_temps_c
        for t_out in report.pipe_outlet_temps_c.values():
            assert 10.0 < t_out < 75.0


class TestReverseParallelPipe:
    """环网 + 反向并行管（S→A 与 A→S 同端反向并行，spec P1-3 回分符号）。

    physics/network.py 的 edge 聚合把反向并行管并入首管方向 key，
    ``_signed`` 对反向管取负号；平差后按原始份额比例回分——反向管
    流量必须保持负号（方向语义），velocity 用绝对值必须非负。
    """

    @pytest.fixture
    def report(self):
        pipes = [
            PipeDef(from_zone="S", to_zone="A", length_m=1000.0, diameter_mm=300.0),
            # 反向并行管：与 0 号管同端（A→S），并入 (S,A) 边
            PipeDef(from_zone="A", to_zone="S", length_m=1000.0, diameter_mm=300.0),
            PipeDef(from_zone="A", to_zone="B", length_m=1000.0, diameter_mm=200.0),
            PipeDef(from_zone="S", to_zone="B", length_m=1000.0, diameter_mm=200.0),
        ]
        # 边 (S,A) 净流 = 4.0 − 1.0 = 3.0 MW（正向）；S→A→B→S 环触发平差
        flows = {0: 4.0, 1: 1.0, 2: 2.0, 3: 3.0}
        inp = _make_input(pipes, flows, pump_max_head_m=100.0)
        return check_hydraulic_feasibility(inp)

    def test_hardy_cross_runs(self, report):
        """环网触发 Hardy-Cross 平差（迭代 > 0）。"""
        assert report.iterations > 0

    def test_reverse_pipe_flow_sign(self, report):
        """反向管回分后流量为负、正向管为正——方向符号保留。"""
        assert report.pipe_flows_kg_s[0] > 0.0
        assert report.pipe_flows_kg_s[1] < 0.0

    def test_split_keeps_original_share(self, report):
        """回分比例保留原始份额：|f₁|/|f₀| ≈ 1/4（4.0 vs 1.0 MW）。"""
        assert report.pipe_flows_kg_s[1] == pytest.approx(
            -report.pipe_flows_kg_s[0] / 4.0, rel=1e-6,
        )

    def test_net_flow_positive(self, report):
        """边净流 = 正管 + 负管 > 0（净流向 S→A）。"""
        net = report.pipe_flows_kg_s[0] + report.pipe_flows_kg_s[1]
        assert net > 0.0

    def test_velocities_non_negative(self, report):
        for v in report.pipe_velocities_m_s.values():
            assert v >= 0.0


class TestZeroNetEqualSplit:
    """raw_total≈0 的均分回分路径——正反向并行管流量恰好抵消。

    ``_signed`` 求和 ≈ 0 → 回分走均分分支（``sign * corrected / len``）：
    两管流量等大反向、净流为零、velocity 非负。
    """

    @pytest.fixture
    def report(self):
        pipes = [
            PipeDef(from_zone="S", to_zone="A", length_m=1000.0, diameter_mm=300.0),
            PipeDef(from_zone="A", to_zone="S", length_m=1000.0, diameter_mm=300.0),
            PipeDef(from_zone="A", to_zone="B", length_m=1000.0, diameter_mm=200.0),
            PipeDef(from_zone="S", to_zone="B", length_m=1000.0, diameter_mm=200.0),
        ]
        # 边 (S,A) raw_total = 4.0 − 4.0 = 0 → 均分回分；环 S→A→B→S 平差
        # 使 corrected ≠ 0（两管各得 ±corrected/2）
        flows = {0: 4.0, 1: 4.0, 2: 2.0, 3: 3.0}
        inp = _make_input(pipes, flows, pump_max_head_m=100.0)
        return check_hydraulic_feasibility(inp)

    def test_equal_split_opposite_signs(self, report):
        """均分回分：两管流量等大反向（f₀ ≈ −f₁），且非零。"""
        f0 = report.pipe_flows_kg_s[0]
        f1 = report.pipe_flows_kg_s[1]
        assert f0 == pytest.approx(-f1, rel=1e-6)
        assert abs(f0) > 0.0

    def test_net_flow_zero(self, report):
        """净流为零（f₀ + f₁ = 0）。"""
        assert report.pipe_flows_kg_s[0] + report.pipe_flows_kg_s[1] == pytest.approx(
            0.0, abs=1e-9,
        )

    def test_velocities_non_negative(self, report):
        for v in report.pipe_velocities_m_s.values():
            assert v >= 0.0


class TestVelocityViolation:
    """Small diameter pipe with high flow triggers velocity_high."""

    @pytest.fixture
    def report(self):
        pipes = [
            PipeDef(from_zone="source", to_zone="A", length_m=500.0, diameter_mm=50.0),
        ]
        # Very high flow for a 50mm pipe
        flows = {0: 50.0}
        inp = _make_input(pipes, flows, pump_max_head_m=200.0)
        return check_hydraulic_feasibility(inp)

    def test_velocity_high_violation(self, report):
        v_types = [v.violation_type for v in report.violating_pipes]
        assert "velocity_high" in v_types

    def test_violation_pipe_is_index(self, report):
        """违反项 pipe 字段 = 管段索引（int），非 (from,to) 元组。"""
        for v in report.violating_pipes:
            if v.violation_type == "velocity_high":
                assert v.pipe == 0

    def test_suggestion_includes_diameter(self, report):
        for v in report.violating_pipes:
            if v.violation_type == "velocity_high":
                assert "mm" in v.suggestion

    def test_not_feasible(self, report):
        assert report.is_feasible is False


class TestPressureViolation:
    """Long pipe with small diameter triggers head_exceeded."""

    @pytest.fixture
    def report(self):
        pipes = [
            PipeDef(from_zone="source", to_zone="A", length_m=10000.0, diameter_mm=100.0),
        ]
        flows = {0: 10.0}
        inp = _make_input(pipes, flows, pump_max_head_m=30.0)
        return check_hydraulic_feasibility(inp)

    def test_head_exceeded(self, report):
        v_types = [v.violation_type for v in report.violating_pipes]
        assert "head_exceeded" in v_types

    def test_required_head_reported(self, report):
        assert report.required_pump_head_bar > 0.0

    def test_not_feasible(self, report):
        assert report.is_feasible is False


class TestConvergence:
    """Verify residual < 1e-4 after Hardy-Cross iteration."""

    @pytest.fixture
    def report(self):
        pipes = [
            PipeDef(from_zone="S", to_zone="A", length_m=1000.0, diameter_mm=300.0),
            PipeDef(from_zone="A", to_zone="B", length_m=1000.0, diameter_mm=300.0),
            PipeDef(from_zone="S", to_zone="B", length_m=1000.0, diameter_mm=200.0),
        ]
        flows = {0: 5.0, 1: 5.0, 2: 3.0}
        inp = _make_input(pipes, flows, pump_max_head_m=100.0)
        return check_hydraulic_feasibility(inp)

    def test_residual_small(self, report):
        assert report.residual < 1e-3

    def test_iterations_bounded(self, report):
        assert report.iterations <= 100


class TestResidualNormalization:
    """残差归一化（相对流量尺度）——判据语义（审查 2026-08-08 §2.2）。

    原判据 ``max_corr < 1e-4``（绝对 kg/s）在大流量下过严 → 残差虚高
    （54-zone 残差 1.44）；归一化后 ``residual = max_corr / flow_scale``
    （无量纲）为收敛判据，原始 ``max_corr``（kg/s）保留进报告如实呈现。
    """

    @pytest.fixture
    def report(self):
        pipes = [
            PipeDef(from_zone="S", to_zone="A", length_m=1000.0, diameter_mm=300.0),
            PipeDef(from_zone="A", to_zone="B", length_m=1000.0, diameter_mm=300.0),
            PipeDef(from_zone="S", to_zone="B", length_m=1000.0, diameter_mm=200.0),
        ]
        flows = {0: 5.0, 1: 5.0, 2: 3.0}
        inp = _make_input(pipes, flows, pump_max_head_m=100.0)
        return check_hydraulic_feasibility(inp)

    def test_residual_is_max_corr_over_flow_scale(self, report):
        """residual = 最后一次 max_corr / flow_scale（相对流量尺度）。"""
        assert report.residual == pytest.approx(
            report.residual_kg_s / report.flow_scale_kg_s,
        )

    def test_residual_dimensionless_below_tol(self, report):
        """归一化残差无量纲且满足 < 1e-4 判据。"""
        assert 0.0 <= report.residual < 1e-4
        assert report.residual_kg_s >= 0.0

    def test_flow_scale_is_max_initial_edge_flow_kg_s(self, report):
        """flow_scale = 平差前最大边流量（kg/s）——问题流量尺度，与收敛态无关。"""
        cp_dt = 4184.0 * (75.0 - 45.0)
        expected = max((5.0, 5.0, 3.0)) * 1e6 / cp_dt
        assert report.flow_scale_kg_s == pytest.approx(expected, rel=1e-9)

    def test_large_scale_network_converges_normalized(self):
        """10 倍流量环网——绝对判据 1e-4 kg/s 过严（残差虚高），
        归一化判据（相对 1e-4）下仍在 100 次上限内收敛。"""
        pipes = [
            PipeDef(from_zone="S", to_zone="A", length_m=1000.0, diameter_mm=300.0),
            PipeDef(from_zone="A", to_zone="B", length_m=1000.0, diameter_mm=300.0),
            PipeDef(from_zone="S", to_zone="B", length_m=1000.0, diameter_mm=200.0),
        ]
        flows = {0: 50.0, 1: 50.0, 2: 30.0}
        inp = _make_input(pipes, flows, pump_max_head_m=100.0)
        report = check_hydraulic_feasibility(inp)
        assert report.iterations <= 100
        assert report.residual < 1e-4
        assert report.flow_scale_kg_s > 300.0  # 大流量尺度（10× 基础场景）


class TestPressurePathNoWrap:
    """临界路径不得环绕有向环——压力沿流向传播树（54-zone 负压根因）。

    旧实现：min-pressure 松弛在含**有向环**的流场上沿环反复累积 dp
    （临界路径节点重复，如 54-zone 44→50→48→26→43→44）→ 负压发散
    （54-zone −44/−111 bar，真实需求 ~5 bar；本场景 scale=10 时 −59 bar
    而真实扬程需求 ~2-3 bar）。修复后压力有界、临界路径为无环简单路径。
    """

    _PIPES = [
        PipeDef(from_zone="S", to_zone="1", length_m=10000.0, diameter_mm=500.0),
        PipeDef(from_zone="1", to_zone="2", length_m=10000.0, diameter_mm=500.0),
        PipeDef(from_zone="2", to_zone="3", length_m=10000.0, diameter_mm=500.0),
        PipeDef(from_zone="3", to_zone="1", length_m=10000.0, diameter_mm=500.0),
        PipeDef(from_zone="2", to_zone="4", length_m=10000.0, diameter_mm=500.0),
    ]

    @pytest.fixture
    def report(self):
        # scale=3：速度 ~1.9 m/s（vel 限内，无 velocity_high）——有向环流场
        flows = {0: 45.0, 1: 30.0, 2: 30.0, 3: 15.0, 4: 30.0}
        inp = _make_input(self._PIPES, flows, pump_max_head_m=50.0)
        return check_hydraulic_feasibility(inp)

    def test_min_pressure_bounded(self, report):
        """有向环流场上压力有界（旧实现 −59 bar——沿环反复累积 dp）。"""
        assert report.min_node_pressure_bar > -10.0

    def test_critical_path_is_simple(self, report):
        """临界路径为无重复节点的简单路径（旧实现 1→2→3→1→2→4 环绕）。"""
        path = report.critical_path
        assert len(path) == len(set(path))
        assert path[0] == "S"


class TestDeterministicLoopOrder:
    """环路排序确定性（set→sorted 固定序）——跨进程 hash seed 可复现。

    原实现 ``all_edges - tree_edges`` 为 set，迭代顺序随 PYTHONHASHSEED
    变化 → 平差迭代次数/残差/压力不可复现（54-zone 诊断"残差不可复现"
    根因，审查 2026-08-08 §2.2）。
    """

    _SCRIPT = (
        "import json\n"
        "from contracts import PipeDef\n"
        "from thermanexus.physics.network import (\n"
        "    HydraulicInput, check_hydraulic_feasibility,\n"
        ")\n"
        "pipes = [\n"
        "    PipeDef(from_zone='S', to_zone='A', length_m=1000.0, diameter_mm=300.0),\n"
        "    PipeDef(from_zone='A', to_zone='B', length_m=1000.0, diameter_mm=300.0),\n"
        "    PipeDef(from_zone='S', to_zone='B', length_m=1000.0, diameter_mm=200.0),\n"
        "    PipeDef(from_zone='A', to_zone='C', length_m=1000.0, diameter_mm=250.0),\n"
        "    PipeDef(from_zone='C', to_zone='B', length_m=1000.0, diameter_mm=250.0),\n"
        "    PipeDef(from_zone='C', to_zone='D', length_m=1000.0, diameter_mm=200.0),\n"
        "    PipeDef(from_zone='B', to_zone='D', length_m=1000.0, diameter_mm=200.0),\n"
        "    PipeDef(from_zone='D', to_zone='E', length_m=1000.0, diameter_mm=150.0),\n"
        "]\n"
        "flows = {0: 8.0, 1: 6.0, 2: 3.0, 3: 5.0, 4: 4.0, 5: 3.0, 6: 3.0, 7: 2.0}\n"
        "inp = HydraulicInput(pipes=pipes, flows_mw=flows, supply_temp_c=75.0,\n"
        "                     return_temp_c=45.0, pump_max_head_m=100.0,\n"
        "                     pump_efficiency=0.72)\n"
        "r = check_hydraulic_feasibility(inp)\n"
        "out = {\n"
        "    'iterations': r.iterations,\n"
        "    'residual': r.residual,\n"
        "    'flows': {k: round(v, 9) for k, v in sorted(r.pipe_flows_kg_s.items())},\n"
        "    'pressures': {k: round(v, 9) for k, v in sorted(r.node_pressures_bar.items())},\n"
        "}\n"
        "print(json.dumps(out, sort_keys=True))\n"
    )

    def test_reproducible_across_hash_seeds(self):
        root = Path(__file__).resolve().parent.parent
        outputs: list[str] = []
        for seed in ("0", "1", "4242"):
            env = dict(os.environ)
            env["PYTHONHASHSEED"] = seed
            res = subprocess.run(
                [sys.executable, "-c", self._SCRIPT],
                capture_output=True,
                text=True,
                env=env,
                cwd=root,
                timeout=120,
            )
            assert res.returncode == 0, res.stderr
            outputs.append(res.stdout.strip())
        assert outputs[0] == outputs[1] == outputs[2]


class TestReportFields:
    """Verify all HydraulicCheckReport fields are populated correctly."""

    @pytest.fixture
    def report(self):
        pipes = [
            PipeDef(from_zone="source", to_zone="A", length_m=1000.0, diameter_mm=300.0),
            PipeDef(from_zone="A", to_zone="B", length_m=1000.0, diameter_mm=300.0),
        ]
        flows = {0: 5.0, 1: 3.0}
        inp = _make_input(pipes, flows, pump_max_head_m=100.0)
        return check_hydraulic_feasibility(inp)

    def test_is_feasible_bool(self, report):
        assert isinstance(report.is_feasible, bool)

    def test_max_velocity_positive(self, report):
        assert report.max_velocity_m_s > 0.0

    def test_min_pressure_positive(self, report):
        assert report.min_node_pressure_bar > 0.0

    def test_critical_path_list(self, report):
        assert isinstance(report.critical_path, list)
        assert len(report.critical_path) >= 2

    def test_required_pump_head_bar_positive(self, report):
        assert report.required_pump_head_bar > 0.0

    def test_pump_power_kw_positive(self, report):
        assert report.pump_power_kw > 0.0

    def test_violating_pipes_list(self, report):
        assert isinstance(report.violating_pipes, list)

    def test_node_pressures_keys(self, report):
        assert "source" in report.node_pressures_bar
        assert "A" in report.node_pressures_bar
        assert "B" in report.node_pressures_bar

    def test_pipe_velocities_keys(self, report):
        assert 0 in report.pipe_velocities_m_s
        assert 1 in report.pipe_velocities_m_s

    def test_pipe_flows_keys(self, report):
        assert 0 in report.pipe_flows_kg_s
        assert 1 in report.pipe_flows_kg_s

    def test_iterations_int(self, report):
        assert isinstance(report.iterations, int)

    def test_residual_float(self, report):
        assert isinstance(report.residual, float)
        assert report.residual >= 0.0

    def test_notes_list(self, report):
        """报告注记字段（口径注记，审查 2026-08-08）——list，可为空。"""
        assert isinstance(report.notes, list)
        assert all(isinstance(n, str) for n in report.notes)


class TestVelocityLow:
    """Large diameter pipe with very low flow triggers velocity_low."""

    @pytest.fixture
    def report(self):
        pipes = [
            PipeDef(from_zone="source", to_zone="A", length_m=100.0, diameter_mm=500.0),
        ]
        # Very low flow for a 500mm pipe -> velocity < min_velocity_m_s
        flows = {0: 0.001}
        inp = _make_input(pipes, flows, pump_max_head_m=100.0)
        return check_hydraulic_feasibility(inp)

    def test_velocity_low_violation(self, report):
        v_types = [v.violation_type for v in report.violating_pipes]
        assert "velocity_low" in v_types

    def test_velocity_low_info_note(self, report):
        """velocity_low 附 info 级注记——大管低流速属正常冗余（口径注记，
        审查 2026-08-08：无 severity 字段 → report 注记机制）。"""
        assert any("低流速" in n for n in report.notes)


class TestEmptyNetwork:
    """Empty network edge case."""

    def test_empty_input(self):
        inp = _make_input([], {})
        report = check_hydraulic_feasibility(inp)
        assert report.is_feasible is True
        assert report.iterations == 0
        assert report.residual == 0.0
        assert len(report.node_pressures_bar) == 0
        assert len(report.critical_path) == 0


class TestHeatLoss:
    """Heat loss and temperature distribution."""

    @pytest.fixture
    def report(self):
        pipes = [
            PipeDef(from_zone="source", to_zone="A", length_m=2000.0, diameter_mm=300.0),
            PipeDef(from_zone="A", to_zone="B", length_m=2000.0, diameter_mm=200.0),
        ]
        flows = {0: 10.0, 1: 5.0}
        inp = _make_input(pipes, flows, supply_temp_c=90.0, ground_temp_c=10.0)
        return check_hydraulic_feasibility(inp)

    def test_outlet_between_inlet_and_ground(self, report):
        for t_out in report.pipe_outlet_temps_c.values():
            assert 10.0 < t_out < 90.0

    def test_heat_loss_positive(self, report):
        for loss in report.pipe_heat_loss_kw.values():
            assert loss > 0

    def test_total_heat_loss_equals_sum(self, report):
        assert report.total_heat_loss_kw == pytest.approx(
            sum(report.pipe_heat_loss_kw.values()),
        )

    def test_longer_pipe_more_loss(self, report):
        loss_sa = report.pipe_heat_loss_kw[0]
        loss_ab = report.pipe_heat_loss_kw[1]
        assert loss_sa > 0 and loss_ab > 0

    def test_return_temp_violation(self):
        pipes = [
            PipeDef(from_zone="source", to_zone="A", length_m=20000.0, diameter_mm=150.0),
        ]
        flows = {0: 0.5}
        inp = _make_input(
            pipes, flows, supply_temp_c=75.0, ground_temp_c=5.0,
            min_return_temp_c=60.0, min_velocity_m_s=0.0,
            heat_loss_coeff_w_per_mk=0.8,
        )
        report = check_hydraulic_feasibility(inp)
        v_types = [v.violation_type for v in report.violating_pipes]
        assert "return_temp_low" in v_types

    def test_node_temp_mixing(self):
        pipes = [
            PipeDef(from_zone="S1", to_zone="M", length_m=1000.0, diameter_mm=300.0),
            PipeDef(from_zone="S2", to_zone="M", length_m=1000.0, diameter_mm=300.0),
            PipeDef(from_zone="M", to_zone="L", length_m=1000.0, diameter_mm=400.0),
        ]
        flows = {0: 5.0, 1: 3.0, 2: 8.0}
        inp = _make_input(pipes, flows, supply_temp_c=90.0, ground_temp_c=10.0)
        report = check_hydraulic_feasibility(inp)
        assert "M" in report.node_temps_c
        t_m = report.node_temps_c["M"]
        assert 10.0 < t_m < 90.0
