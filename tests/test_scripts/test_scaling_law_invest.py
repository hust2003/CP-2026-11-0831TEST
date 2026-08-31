"""C2 尺度律——JSON schema、斜率计算与 MILP 决策口径。

覆盖 ``orchestration/experiments/scaling_law_invest.py`` 的纯函数部分（不触发 LP/MILP 求解）：
``parse_timings`` 的 gap_pct 口径与超时行 None 守卫、``fit_loglog_slope``
双对数最小二乘斜率与 R²（零/负值守卫）、``_milp_status_from_termination``
求解器终止→status 映射、``_clamp_capacity_ub`` 容量整数化上界交集钳制、
``_row_caveat`` N>9 克隆档口径注记。
"""

from __future__ import annotations

import pyomo.environ as pyo
import pytest

from orchestration.experiments.scaling_law_invest import (
    _clamp_capacity_ub,
    _milp_status_from_termination,
    _row_caveat,
    fit_loglog_slope,
    parse_timings,
)


def test_parse_timings_schema() -> None:
    """ok 行 gap_pct = (milp_obj−lp_obj)/lp_obj×100。"""
    rows = parse_timings([
        {"n_sources": 5, "lp_sec": 0.4, "milp_sec": 0.8,
         "lp_obj": 100.0, "milp_obj": 102.0, "status": "ok"},
        {"n_sources": 10, "lp_sec": 0.9, "milp_sec": 5.0,
         "lp_obj": 98.0, "milp_obj": 101.0, "status": "ok"},
    ])
    assert len(rows) == 2
    assert rows[0]["gap_pct"] == pytest.approx(2.0)
    assert rows[1]["gap_pct"] == pytest.approx(101.0 / 98.0 * 100.0 - 100.0)


def test_parse_timings_none_guard() -> None:
    """MILP 超时行（milp_obj=None）不崩——gap_pct 记 None，行保留。"""
    rows = parse_timings([
        {"n_sources": 20, "lp_sec": 3.0, "milp_sec": 60.0,
         "lp_obj": 100.0, "milp_obj": None, "status": "milp_timeout"},
    ])
    assert len(rows) == 1
    assert rows[0]["status"] == "milp_timeout"
    assert rows[0]["gap_pct"] is None


def test_fit_loglog_slope() -> None:
    """纯线性扩展（时间 ∝ N）→ 斜率 ~1、精确拟合 R²=1。"""
    xs = [5, 10, 20]
    ys = [1.0, 2.0, 4.0]  # y = 0.2x（log 空间严格线性）
    fit = fit_loglog_slope(xs, ys)
    assert fit is not None
    slope, r2 = fit
    assert slope == pytest.approx(1.0, abs=1e-6)
    assert r2 == pytest.approx(1.0, abs=1e-9)


def test_fit_loglog_slope_guard() -> None:
    """零/负值、非有限值与样本不足 → None（不产 NaN，调用方按无拟合处理）。"""
    assert fit_loglog_slope([5, 10], [1.0, 0.0]) is None  # y=0
    assert fit_loglog_slope([5, -10], [1.0, 2.0]) is None  # x<0
    assert fit_loglog_slope([5], [1.0]) is None  # 单点
    assert fit_loglog_slope([5, 10], [1.0]) is None  # 长度不一致
    assert fit_loglog_slope([5, 10], [float("nan"), 2.0]) is None  # NaN


def test_milp_status_mapping() -> None:
    """Solver termination condition → 行 status 口径（超时族聚合）。"""
    assert _milp_status_from_termination("optimal") == "ok"
    assert _milp_status_from_termination("globallyOptimal") == "ok"
    assert _milp_status_from_termination("locallyOptimal") == "ok"
    assert _milp_status_from_termination("infeasible") == "milp_infeasible"
    assert _milp_status_from_termination("timeLimit") == "milp_timeout"
    assert _milp_status_from_termination("objectiveLimit") == "milp_timeout"
    assert _milp_status_from_termination("feasible") == "milp_timeout"
    assert _milp_status_from_termination("maxIterations") == "milp_timeout"


def test_clamp_capacity_ub_intersection() -> None:
    """容量整数化上界与生产上界取交集：不翻倍 siting 上限、钳零保持 0。"""
    # 有限 siting 上限（5 MW）> 候选 max(2×2, 1)=4 → 取交集为 4
    m = pyo.ConcreteModel()
    m.x = pyo.Var(bounds=(0, None))
    m.x.setub(5.0)
    _clamp_capacity_ub(m.x, 2.0)
    assert m.x.ub == pytest.approx(4.0)
    # 有限 siting 上限（5 MW）< 候选 max(2×8, 1)=16 → siting 侧压住
    m.y = pyo.Var(bounds=(0, None))
    m.y.setub(5.0)
    _clamp_capacity_ub(m.y, 8.0)
    assert m.y.ub == pytest.approx(5.0)
    # siting 钳零（ub=0，如 solar_max_mw=0）→ 跳过，保持 0（旧实现抬成 1 MW）
    m.z = pyo.Var(bounds=(0, None))
    m.z.setub(0.0)
    _clamp_capacity_ub(m.z, 0.0)
    assert m.z.ub == 0.0
    # 无显式上界（None，同 1e9 松弛占位）→ 钳到 max(2×cap, 1)
    m.w = pyo.Var()
    _clamp_capacity_ub(m.w, 3.0)
    assert m.w.ub == pytest.approx(6.0)
    m.v = pyo.Var()
    _clamp_capacity_ub(m.v, 0.0)
    assert m.v.ub == pytest.approx(1.0)


def test_row_caveat_thresholds() -> None:
    """rows 级 caveat：克隆源燃料路由修复后全档恒 None（schema 兼容占位）。"""
    for n in (5, 9, 10, 15, 20, 30, 50):
        assert _row_caveat(n) is None
