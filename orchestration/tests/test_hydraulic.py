"""POST /api/hydraulic — per-pipe hydraulic feasibility check（一次后验）。

Runs the investment LP for ``virtual-small-001`` (4 zones, 6 pipes),
extracts pipe flows, and verifies the hydraulic check returns a per-pipe
result with the camelCase fields the frontend contract requires.

S1 T6：验证层一次校核——红绿（isFeasible / per-pipe isViolating）+ 压降/
泵耗/流速报告（summary 字段）。
"""

from __future__ import annotations

import math
from pathlib import Path

import pyomo.environ as pyo
import pytest
from fastapi.testclient import TestClient

from contracts import PipeDef, v_max_dual_index
from orchestration.api.main import app
from orchestration.api.routes.hydraulic import (
    _envelope_node_imbalance,
    _extract_peak_hour_snapshot,
    _merge_hydraulic_reports,
)
from thermanexus.physics.network import (
    HydraulicInput,
    check_hydraulic_feasibility,
)

client = TestClient(app)

# 与 physics/network.py 水力校核内部常量一致（HydraulicInput 域，非
# pipe_physics 权威常量——后验引擎自有 ρ/cp，此处仅用于构造目标流速）。
_RHO = 980.0
_CP = 4184.0


def _make_hydraulic_input(
    diameter_mm: float,
    velocity_m_s: float,
    max_velocity_m_s: float | None = None,
) -> HydraulicInput:
    """构造单管（source→A）水力输入，使流速≈``velocity_m_s`` m/s。

    flow_kg_s = v·ρ·A；flows_mw = flow_kg_s·cp·ΔT/1e6（ΔT = 75−45）。
    """
    d_m = diameter_mm / 1000.0
    area_m2 = math.pi * d_m * d_m / 4.0
    flow_kg_s = velocity_m_s * _RHO * area_m2
    flows_mw = {0: flow_kg_s * _CP * (75.0 - 45.0) / 1e6}
    return HydraulicInput(
        pipes=[PipeDef(
            from_zone="source", to_zone="A", length_m=100.0, diameter_mm=diameter_mm,
        )],
        flows_mw=flows_mw,
        supply_temp_c=75.0,
        return_temp_c=45.0,
        pump_max_head_m=60.0,
        pump_efficiency=0.72,
        max_velocity_m_s=max_velocity_m_s,
    )

SCENARIO_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "data" / "derived" / "virtual-small-001" / "scenario.json"
)


@pytest.mark.skipif(
    not SCENARIO_PATH.exists(),
    reason="virtual-small-001 scenario not generated — run composer first",
)
def test_hydraulic_returns_per_pipe() -> None:
    resp = client.post("/hydraulic", json={"scenarioId": "virtual-small-001"})
    assert resp.status_code == 200
    data = resp.json()
    assert "pipes" in data
    assert len(data["pipes"]) > 0
    assert "flowMw" in data["pipes"][0]
    assert "isFeasible" in data


@pytest.mark.skipif(
    not SCENARIO_PATH.exists(),
    reason="virtual-small-001 scenario not generated — run composer first",
)
def test_hydraulic_returns_report_summary() -> None:
    """验证层报告：summary 字段齐全（压降/泵耗/流速），红绿字段为 bool。"""
    resp = client.post("/hydraulic", json={"scenarioId": "virtual-small-001"})
    assert resp.status_code == 200
    data = resp.json()

    # 报告字段（spec P1-2 红绿 + 压降/泵耗/流速报告）
    for field in (
        "requiredPumpHeadBar",
        "maxVelocityMS",
        "minNodePressureObservedBar",
        "totalHeatLossKw",
        "minReturnTempC",
        "iterations",
        "residual",
    ):
        assert field in data, f"HydraulicResult 缺 summary 字段 {field}"

    assert isinstance(data["isFeasible"], bool)
    assert data["requiredPumpHeadBar"] >= 0.0
    assert data["maxVelocityMS"] >= 0.0
    assert data["minNodePressureObservedBar"] >= 0.0
    assert data["totalHeatLossKw"] >= 0.0
    assert isinstance(data["iterations"], int)
    assert data["residual"] >= 0.0

    # 红绿：每管 isViolating 为 bool，流速/压降/泵耗逐管可读
    for row in data["pipes"]:
        assert isinstance(row["isViolating"], bool)
        assert row["velocityMS"] >= 0.0
        assert row["pressureDropBar"] >= 0.0
        assert row["outletTempC"] >= 0.0
        assert row["heatLossKw"] >= 0.0
        if row["isViolating"]:
            assert row["violationType"] is not None


def test_hydraulic_velocity_limit_uses_vmax_dual_index() -> None:
    """后验流速阈值与 LP vel_cap 同源（v_max_dual_index，DN≥400 → 3.5 m/s）。

    审查 F9（2026-08-08）：op LP 根治后原超限管停在 3.0–3.5 m/s——默认
    阈值若仍为全局 3.0 必然误报 velocity_high。判别：DN500 @ vel≈3.2
    处于 (3.0, 3.5) 区间——默认（未显式传阈值）必须按 v_max_dual_index
    （DN500 → 3.5）判定，不报 velocity_high。
    """
    inp = _make_hydraulic_input(diameter_mm=500.0, velocity_m_s=3.2)
    report = check_hydraulic_feasibility(inp)

    vel = report.pipe_velocities_m_s[0]
    assert 3.0 < vel < 3.5
    v_types = [v.violation_type for v in report.violating_pipes]
    assert "velocity_high" not in v_types
    # 阈值即 v_max_dual_index 权威源（DN≥400 → VELOCITY_LIMIT_M_PER_S）
    assert v_max_dual_index(500.0 / 1000.0) == pytest.approx(3.5)


def test_hydraulic_velocity_limit_explicit_override() -> None:
    """显式 max_velocity_m_s 仍覆盖逐管 v_max_dual_index（向后兼容）。

    旧调用方传全局常数（如 3.0）必须继续生效——同管 DN500 @ vel≈3.2
    在显式阈值 3.0 下仍报 velocity_high。
    """
    inp = _make_hydraulic_input(
        diameter_mm=500.0, velocity_m_s=3.2, max_velocity_m_s=3.0,
    )
    report = check_hydraulic_feasibility(inp)

    v_types = [v.violation_type for v in report.violating_pipes]
    assert "velocity_high" in v_types
    high = next(v for v in report.violating_pipes
                if v.violation_type == "velocity_high")
    assert high.limit_value == pytest.approx(3.0)


def test_hydraulic_velocity_limit_dn_small_backsolve() -> None:
    """DN<400 逐管阈值按 v_max_dual_index 反解（非 3.0，非 3.5）。

    判别：DN200 @ vel≈2.6——v_max_dual_index(0.2) 反解 R≤300 上限
    ≈2.23 m/s < 2.6 → 报 velocity_high；全局 3.0/3.5 均不会报——旧实现
    （全局常数）下该断言必失败。
    """
    d_m = 200.0 / 1000.0
    limit = v_max_dual_index(d_m)
    assert 2.0 < limit < 3.0

    inp = _make_hydraulic_input(diameter_mm=200.0, velocity_m_s=2.6)
    report = check_hydraulic_feasibility(inp)
    v_types = [v.violation_type for v in report.violating_pipes]
    assert "velocity_high" in v_types
    high = next(v for v in report.violating_pipes
                if v.violation_type == "velocity_high")
    assert high.limit_value == pytest.approx(limit)


# ── 水力后验口径修复（审查 2026-08-08 §2.2）：快照 vs 包络 ──────────────


def _make_q_model() -> pyo.ConcreteModel:
    """最小 q_plus/q_minus 模型——与投资 LP 同构（T/P Set + 管段定义）。

    q_plus[t,p] = src(p)→dst(p) 正向流；q_minus[t,p] = 反向流（T4 互斥）。
    """
    m = pyo.ConcreteModel()
    m.T = pyo.Set(initialize=[0, 1, 2])
    m.P = pyo.Set(initialize=[0, 1, 2])
    m.q_plus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.q_minus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m._pipe_defs = [
        PipeDef(from_zone="S", to_zone="A", length_m=1000.0, diameter_mm=300.0),
        PipeDef(from_zone="A", to_zone="B", length_m=1000.0, diameter_mm=300.0),
        PipeDef(from_zone="S", to_zone="B", length_m=1000.0, diameter_mm=200.0),
    ]
    return m


def test_snapshot_picks_peak_throughput_hour_signed_flows() -> None:
    """快照 = 峰值源出力小时（Σ q⁺+q⁻ 最大）逐管净流 q⁺−q⁻（带符号）。

    判别：t=1 吞吐最大（23 MW），且管 1（A→B）反向流 q⁻=3 → 快照值为负。
    """
    m = _make_q_model()
    for t, vals in {0: (4, 4, 4), 1: (8, 2, 10), 2: (3, 3, 3)}.items():
        for p, v in enumerate(vals):
            m.q_plus[t, p] = v
    m.q_minus[1, 1] = 3.0  # 管 1 在 t=1 反向输送

    snap = _extract_peak_hour_snapshot(m)
    assert snap == {0: 8.0, 1: -1.0, 2: 10.0}


def test_snapshot_tie_picks_smallest_hour() -> None:
    """吞吐并列峰值 → 取最小 t（确定性）。"""
    m = _make_q_model()
    for t, vals in {0: (5, 5, 5), 1: (5, 5, 5), 2: (1, 1, 1)}.items():
        for p, v in enumerate(vals):
            m.q_plus[t, p] = v
    snap = _extract_peak_hour_snapshot(m)
    assert snap == {0: 5.0, 1: 5.0, 2: 5.0}  # t=0 与 t=1 并列 → 取 t=0


def test_snapshot_empty_without_q_plus() -> None:
    """无 q_plus 变量（退化模型）→ 空快照。"""
    m = pyo.ConcreteModel()
    m.T = pyo.Set(initialize=[0])
    assert _extract_peak_hour_snapshot(m) == {}


def test_envelope_node_imbalance_quantifies_peak_mixing() -> None:
    """包络节点失衡 = 包络 vs 峰值小时快照的节点净流偏移（混叠量化）。

    t0=(10,8,2)、t1=(2,2,10)：峰值小时 t*=t0（吞吐 20>14）；包络 = 管
    0/1 取 t0、管 2 取 t1。节点净流：S 快照 12 vs 包络 20 → 偏移 8 MW
    （总吞吐 28 MW）——> 5% 阈值。
    """
    m = _make_q_model()
    for t, vals in {0: (10, 8, 2), 1: (2, 2, 10)}.items():
        for p, v in enumerate(vals):
            m.q_plus[t, p] = v
    max_imb, total = _envelope_node_imbalance(m)
    assert total == pytest.approx(28.0)
    assert max_imb == pytest.approx(8.0)
    assert max_imb / total > 0.05


def test_envelope_node_imbalance_zero_when_hours_aligned() -> None:
    """全部管同一小时峰值（无混叠）→ 节点净流偏移为 0。"""
    m = _make_q_model()
    for t, vals in {0: (10, 8, 2), 1: (5, 4, 1)}.items():
        for p, v in enumerate(vals):
            m.q_plus[t, p] = v
    max_imb, total = _envelope_node_imbalance(m)
    assert max_imb == 0.0
    assert total == pytest.approx(20.0)


class TestSnapshotVsEnvelopePressure:
    """判别测试：包络态（逐管峰值混叠）负压 vs 快照态正常。

    构造：S→A (DN300/1000m)、A→B (DN200/2000m)、S→B (DN200/2000m)，
    泵扬程 30m——包络流量 {8,6,8}（t0 与 t1 混叠：管 2 峰值在 t1）→
    B 沿 S→B 直连压降 4.2 bar 超泵压 → 负压 −0.5 bar（pressure_low）；
    快照流量 {8,6,2}（真实小时 t0）→ 压力正常（min 1.76 bar）。
    """

    _PIPES = [
        PipeDef(from_zone="S", to_zone="A", length_m=1000.0, diameter_mm=300.0),
        PipeDef(from_zone="A", to_zone="B", length_m=2000.0, diameter_mm=200.0),
        PipeDef(from_zone="S", to_zone="B", length_m=2000.0, diameter_mm=200.0),
    ]

    @pytest.fixture
    def env_report(self):
        inp = HydraulicInput(
            pipes=self._PIPES, flows_mw={0: 8.0, 1: 6.0, 2: 8.0},
            supply_temp_c=75.0, return_temp_c=45.0,
            pump_max_head_m=30.0, pump_efficiency=0.72,
        )
        return check_hydraulic_feasibility(inp)

    @pytest.fixture
    def snap_report(self):
        inp = HydraulicInput(
            pipes=self._PIPES, flows_mw={0: 8.0, 1: 6.0, 2: 2.0},
            supply_temp_c=75.0, return_temp_c=45.0,
            pump_max_head_m=30.0, pump_efficiency=0.72,
        )
        return check_hydraulic_feasibility(inp)

    def test_envelope_negative_pressure_snapshot_ok(
        self, env_report, snap_report,
    ) -> None:
        """包络态负压（pressure_low），快照态正常——两口径判别成立。"""
        assert env_report.min_node_pressure_bar < 0.0
        assert snap_report.min_node_pressure_bar > 0.0
        env_types = {v.violation_type for v in env_report.violating_pipes}
        snap_types = {v.violation_type for v in snap_report.violating_pipes}
        assert "pressure_low" in env_types
        assert "pressure_low" not in snap_types

    def test_merge_takes_snapshot_pressure_envelope_velocity(
        self, env_report, snap_report,
    ) -> None:
        """合并：压力/扬程/残差取快照；流速/流量/热损取包络（定径语义）。"""
        merged = _merge_hydraulic_reports(env_report, snap_report)
        assert merged.node_pressures_bar == snap_report.node_pressures_bar
        assert merged.min_node_pressure_bar == snap_report.min_node_pressure_bar
        assert merged.required_pump_head_bar == snap_report.required_pump_head_bar
        assert merged.critical_path == snap_report.critical_path
        assert merged.iterations == snap_report.iterations
        assert merged.residual == snap_report.residual
        assert merged.pipe_velocities_m_s == env_report.pipe_velocities_m_s
        assert merged.max_velocity_m_s == env_report.max_velocity_m_s
        assert merged.pipe_flows_kg_s == env_report.pipe_flows_kg_s
        assert merged.total_heat_loss_kw == env_report.total_heat_loss_kw
        # 包络的 pressure_low 被丢弃（节点失衡态压力无意义），快照无压力违规
        merged_types = {v.violation_type for v in merged.violating_pipes}
        assert "pressure_low" not in merged_types
        assert merged.is_feasible is True

    def test_merge_keeps_both_velocity_and_pressure_violations(self) -> None:
        """合并保留包络的 velocity_high 与快照的 head_exceeded 并集。"""
        # 包络：小管大流量 → velocity_high；快照：扬程不足 → head_exceeded
        env_inp = HydraulicInput(
            pipes=self._PIPES, flows_mw={0: 50.0, 1: 8.0, 2: 10.0},
            supply_temp_c=75.0, return_temp_c=45.0,
            pump_max_head_m=30.0, pump_efficiency=0.72,
        )
        snap_inp = HydraulicInput(
            pipes=self._PIPES, flows_mw={0: 50.0, 1: 8.0, 2: 2.0},
            supply_temp_c=75.0, return_temp_c=45.0,
            pump_max_head_m=5.0, pump_efficiency=0.72,
        )
        env = check_hydraulic_feasibility(env_inp)
        snap = check_hydraulic_feasibility(snap_inp)
        merged = _merge_hydraulic_reports(env, snap)
        merged_types = {v.violation_type for v in merged.violating_pipes}
        assert "velocity_high" in merged_types
        assert "head_exceeded" in merged_types

    def test_merge_caliber_notes(self, env_report, snap_report) -> None:
        """合并报告含口径注记（包络/快照语义）与节点失衡警告。"""
        merged = _merge_hydraulic_reports(
            env_report, snap_report, max_imbalance_mw=18.0, total_flow_mw=28.0,
        )
        assert any("快照" in n for n in merged.notes)
        assert any("失衡" in n for n in merged.notes)

    def test_merge_no_imbalance_warning_when_balanced(self) -> None:
        """节点失衡 ≤ 阈值 → 无失衡警告注记。"""
        env = check_hydraulic_feasibility(HydraulicInput(
            pipes=self._PIPES, flows_mw={0: 4.0, 1: 2.0, 2: 2.0},
            supply_temp_c=75.0, return_temp_c=45.0,
            pump_max_head_m=30.0, pump_efficiency=0.72,
        ))
        snap = check_hydraulic_feasibility(HydraulicInput(
            pipes=self._PIPES, flows_mw={0: 4.0, 1: 2.0, 2: 2.0},
            supply_temp_c=75.0, return_temp_c=45.0,
            pump_max_head_m=30.0, pump_efficiency=0.72,
        ))
        merged = _merge_hydraulic_reports(
            env, snap, max_imbalance_mw=1.0, total_flow_mw=100.0,
        )
        assert not any("失衡" in n for n in merged.notes)
        assert merged.notes  # 口径注记恒有
