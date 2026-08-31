"""orchestration/experiments/financial_compare.py 的单元测试（B2 增量财务口径）。

覆盖纯函数：既有源 merit-order 调度（do-nothing 运行成本/排放）、减排%、
增量/全量财务指标组装。IRR/回收期数值由 thermanexus.analysis.economics
保证（本测试验证包装层的符号语义与 CF0/年现金流透传）。
"""

import numpy as np
import pytest

from orchestration.experiments.financial_compare import (
    emission_reduction_pct,
    full_financials,
    incremental_financials,
    merit_order_existing_dispatch,
)

# ---------------------------------------------------------------------------
# emission_reduction_pct
# ---------------------------------------------------------------------------


def test_emission_reduction_pct_positive():
    assert emission_reduction_pct(1000.0, 800.0) == pytest.approx(20.0)


def test_emission_reduction_pct_negative():
    assert emission_reduction_pct(1000.0, 1200.0) == pytest.approx(-20.0)


def test_emission_reduction_pct_zero_baseline_is_none():
    assert emission_reduction_pct(0.0, 100.0) is None


# ---------------------------------------------------------------------------
# merit_order_existing_dispatch
# ---------------------------------------------------------------------------


def test_merit_order_dispatch_capacity_limited():
    """既有容量不足时按容量满发，缺口计入 unmet。"""
    existing = {"coal": {"0": 40.0, "1": 20.0}}
    demand = np.full((2, 2), 50.0)  # 2 时步 × 2 区，每区每小时 50 MW
    res = merit_order_existing_dispatch(
        existing, demand, {"coal": 10.0}, {"coal": 0.3}
    )
    assert res.served_heat_mwh == pytest.approx(60.0 * 2)
    assert res.unmet_heat_mwh == pytest.approx(40.0 * 2)
    assert res.opex_cny == pytest.approx(120.0 * 10.0)
    assert res.emission_tco2 == pytest.approx(120.0 * 0.3)


def test_merit_order_dispatch_cheapest_first():
    """同区多源按单位成本升序调度（merit order）。"""
    existing = {"cheap": {"0": 40.0}, "dear": {"0": 40.0}}
    demand = np.full((1, 1), 50.0)
    res = merit_order_existing_dispatch(
        existing, demand,
        {"cheap": 10.0, "dear": 20.0},
        {"cheap": 0.1, "dear": 0.2},
    )
    assert res.opex_cny == pytest.approx(40.0 * 10.0 + 10.0 * 20.0)
    assert res.emission_tco2 == pytest.approx(40.0 * 0.1 + 10.0 * 0.2)


def test_merit_order_dispatch_full_demand_no_unmet():
    existing = {"gas": {"0": 100.0}}
    demand = np.full((3, 1), 80.0)
    res = merit_order_existing_dispatch(
        existing, demand, {"gas": 5.0}, {"gas": 0.2}
    )
    assert res.unmet_heat_mwh == 0.0
    assert res.served_heat_mwh == pytest.approx(240.0)
    assert res.peak_gap_mw == pytest.approx(0.0)


def test_peak_gap_and_coverage():
    """峰值缺口 = 系统峰值负荷 − 既有总容量；覆盖% = 既有/峰值。"""
    existing = {"gas": {"0": 100.0}}
    demand = np.array([[80.0], [120.0]])
    res = merit_order_existing_dispatch(
        existing, demand, {"gas": 5.0}, {"gas": 0.2}
    )
    assert res.peak_gap_mw == pytest.approx(20.0)
    assert res.peak_coverage_pct == pytest.approx(100.0 / 120.0 * 100.0)


def test_merit_order_dispatch_empty_existing():
    """无既有源 → 全负荷 unmet，成本/排放为零（south 档退化语义）。"""
    res = merit_order_existing_dispatch({}, np.array([[100.0], [50.0]]), {}, {})
    assert res.served_heat_mwh == 0.0
    assert res.unmet_heat_mwh == pytest.approx(150.0)
    assert res.opex_cny == 0.0
    assert res.emission_tco2 == 0.0
    assert res.peak_coverage_pct == 0.0


# ---------------------------------------------------------------------------
# incremental_financials / full_financials
# ---------------------------------------------------------------------------


def test_incremental_financials_positive_annual():
    """改造年省 > 0 → IRR 有限、静态回收期 = 投入/年省。"""
    out = incremental_financials(
        capex_retrofit=100.0, opex_retrofit=50.0,
        capex_dn=0.0, opex_dn=100.0,
        discount_rate=0.05, horizon_years=30,
    )
    assert out["caliber"] == "incremental"
    assert out["cf0_cny"] == pytest.approx(-100.0)
    assert out["annual_net_cny"] == pytest.approx(50.0)
    assert out["irr"] is not None and 0.4 < out["irr"] < 0.5
    assert out["payback_years"] == pytest.approx(2.0)
    assert out["npv_cny"] == pytest.approx(
        -100.0 + sum(50.0 / 1.05**k for k in range(1, 31))
    )


def test_incremental_financials_negative_annual_no_irr():
    """改造运行成本更高（do-nothing 服务量更小）→ 纯成本流：IRR/回收期 None。"""
    out = incremental_financials(
        capex_retrofit=100.0, opex_retrofit=200.0,
        capex_dn=0.0, opex_dn=50.0,
        discount_rate=0.05, horizon_years=30,
    )
    assert out["cf0_cny"] == pytest.approx(-100.0)
    assert out["annual_net_cny"] == pytest.approx(-150.0)
    assert out["irr"] is None
    assert out["payback_years"] is None
    assert out["discounted_payback_years"] is None


def test_full_financials_pure_cost_stream():
    """全量口径（无基线）：纯成本流 → NPV 负、IRR/回收期 None。"""
    out = full_financials(100.0, 10.0, discount_rate=0.05, horizon_years=30)
    assert out["caliber"] == "full"
    assert out["cf0_cny"] == pytest.approx(-100.0)
    assert out["annual_net_cny"] == pytest.approx(-10.0)
    assert out["irr"] is None
    assert out["payback_years"] is None
    assert out["npv_cny"] < 0.0
