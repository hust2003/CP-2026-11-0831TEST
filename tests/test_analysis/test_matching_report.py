"""thermanexus.analysis.matching_report 的测试——源荷匹配综合报告。

纯函数：把三组分散指标（源荷匹配矩阵、过欠供热能量、per-zone 室内温度
过欠供热）统一为单一 MatchingReport dataclass。验证综合指数（匹配度 %、
负荷峰谷差）+ 各组子指标的透传正确性。零 Pyomo 依赖。
"""

from __future__ import annotations

import numpy as np
import pytest

from thermanexus.analysis.matching_report import (
    MatchingReport,
    build_matching_report,
)


def _flat_dispatch(n_t: int = 24) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Flat dispatch: two sources whose hourly outputs sum to a known supply."""
    rng = np.random.default_rng(7)
    a = rng.uniform(5.0, 20.0, n_t)
    b = rng.uniform(5.0, 20.0, n_t)
    dispatch = {"gas_boiler": a.copy(), "ashp": b.copy()}
    return dispatch, a + b


def test_matching_degree_perfect() -> None:
    """供给完全满足需求时匹配度 == 100%。"""
    n_t = 24
    demand = np.full(n_t, 30.0)
    supply = np.full(n_t, 30.0)
    dispatch = {"gas_boiler": demand * 0.6, "ashp": demand * 0.4}
    rep = build_matching_report(dispatch, supply, demand, ["gas_boiler", "ashp"], [])
    assert rep.matching_degree_pct == pytest.approx(100.0)
    assert rep.over_supply_mwh == pytest.approx(0.0)
    assert rep.under_supply_mwh == pytest.approx(0.0)
    assert rep.balanced_mwh == pytest.approx(30.0 * n_t)


def test_matching_degree_partial_under() -> None:
    """欠供热时匹配度 < 100%，等于 balanced / total_demand。"""
    n_t = 10
    demand = np.full(n_t, 50.0)  # 500 MWh total
    supply = np.full(n_t, 30.0)  # 300 MWh total, all under
    dispatch = {"gas_boiler": supply}
    rep = build_matching_report(dispatch, supply, demand, ["gas_boiler"], [])
    assert rep.under_supply_mwh == pytest.approx(20.0 * n_t)
    assert rep.over_supply_mwh == pytest.approx(0.0)
    assert rep.matching_degree_pct == pytest.approx(60.0)  # 300/500
    assert rep.peak_gap_mw == pytest.approx(20.0)


def test_matching_degree_with_oversupply() -> None:
    """过供热不计入匹配度分子——匹配度由需求满足率决定。"""
    demand = np.array([10.0, 20.0, 30.0, 40.0])
    supply = np.array([15.0, 25.0, 35.0, 45.0])  # +5 each hour
    dispatch = {"gas_boiler": supply}
    rep = build_matching_report(dispatch, supply, demand, ["gas_boiler"], [])
    assert rep.over_supply_mwh == pytest.approx(20.0)  # 5*4
    assert rep.under_supply_mwh == pytest.approx(0.0)
    # 需求全部满足 → 匹配度 100%
    assert rep.matching_degree_pct == pytest.approx(100.0)
    assert rep.peak_gap_mw == pytest.approx(0.0)


def test_peak_valley_gap() -> None:
    """负荷峰谷差 = max(demand) − min(demand)。"""
    demand = np.array([10.0, 50.0, 30.0, 20.0])
    supply = demand.copy()
    dispatch = {"gas_boiler": supply}
    rep = build_matching_report(dispatch, supply, demand, ["gas_boiler"], [])
    assert rep.peak_valley_gap_mw == pytest.approx(40.0)


def test_peak_valley_gap_flat() -> None:
    """平坦负荷 → 峰谷差为 0。"""
    n_t = 12
    demand = np.full(n_t, 25.0)
    dispatch = {"gas_boiler": demand}
    rep = build_matching_report(dispatch, demand, demand, ["gas_boiler"], [])
    assert rep.peak_valley_gap_mw == pytest.approx(0.0)


def test_hour_counts_and_totals() -> None:
    """过欠热小时数 + 总能量守恒。"""
    demand = np.array([10.0, 50.0, 30.0, 40.0, 25.0])
    supply = np.array([15.0, 40.0, 30.0, 45.0, 20.0])
    # over: t0 (+5), t3 (+5) = 2h ; under: t1 (-10), t4 (-5) = 2h ; t2 balanced
    dispatch = {"gas_boiler": supply}
    rep = build_matching_report(dispatch, supply, demand, ["gas_boiler"], [])
    assert rep.over_hours == 2
    assert rep.under_hours == 2
    assert rep.total_hours == 5
    assert rep.total_demand_mwh == pytest.approx(float(demand.sum()))
    assert rep.total_supply_mwh == pytest.approx(float(supply.sum()))


def test_source_load_matrix_passthrough() -> None:
    """源荷匹配矩阵被透传到 report.matrix。"""
    n_t = 48
    dispatch, supply = _flat_dispatch(n_t)
    demand = supply.copy()  # perfectly matched
    rep = build_matching_report(
        dispatch, supply, demand, ["gas_boiler", "ashp"], []
    )
    assert isinstance(rep.source_load_matrix, dict)
    assert set(rep.source_load_matrix.keys()) == {"gas_boiler", "ashp"}
    # 矩阵总行当量 == total_mwh == 总供热量
    matrix_total = sum(v for row in rep.source_load_matrix.values() for v in row.values())
    assert matrix_total == pytest.approx(rep.total_mwh)
    assert rep.total_mwh == pytest.approx(float(supply.sum()))
    assert len(rep.quantile_bins) == 5  # default 4 bins → 5 boundaries


def test_custom_quantiles() -> None:
    """自定义分位边界 → bin 数正确。"""
    n_t = 100
    dispatch, supply = _flat_dispatch(n_t)
    demand = supply.copy()
    rep = build_matching_report(
        dispatch, supply, demand, ["gas_boiler"], [],
        load_quantiles=[0.0, 0.5, 1.0],
    )
    assert rep.quantile_bins == [0.0, 0.5, 1.0]
    assert len(rep.source_load_matrix["gas_boiler"]) == 2


def test_zone_oversupply_optional() -> None:
    """提供 zone_temps 时 per-zone 过欠热汇总被填充；None 时为空。"""
    n_t = 6
    demand = np.full(n_t, 30.0)
    supply = demand.copy()
    dispatch = {"gas_boiler": supply}
    zone_temps = {
        "z0": np.array([20.0, 25.0, 23.0, 19.0, 26.0, 17.0]),
        "z1": np.array([21.0, 22.0, 20.5, 21.5, 20.0, 22.0]),
    }
    rep = build_matching_report(
        dispatch, supply, demand, ["gas_boiler"], [], zone_temps=zone_temps
    )
    assert "z0" in rep.zone_oversupply["zones"]
    z0 = rep.zone_oversupply["zones"]["z0"]
    assert z0["oversupply_hours"] == 2  # 25, 26
    assert z0["undersupply_hours"] == 1  # 17
    # z0 (3/6 in-band) + z1 (6/6 in-band) → 9/12 in-band
    assert rep.zone_oversupply["total"]["in_band_ratio"] == pytest.approx(9 / 12)
    assert rep.zone_oversupply["total"]["oversupply_hours"] == 2

    # None → 跳过
    rep_no = build_matching_report(dispatch, supply, demand, ["gas_boiler"], [])
    assert rep_no.zone_oversupply == {}


def test_empty_inputs() -> None:
    """空输入 → 匹配度 0、零能量、零峰谷差，不报错。"""
    rep = build_matching_report(
        {"gas_boiler": np.array([])},
        np.array([]),
        np.array([]),
        ["gas_boiler"],
        [],
    )
    assert rep.matching_degree_pct == 0.0
    assert rep.peak_valley_gap_mw == 0.0
    assert rep.total_hours == 0
    assert rep.total_mwh == 0.0


def test_report_is_dataclass() -> None:
    """MatchingReport 是 dataclass——支持 asdict / 属性访问。"""
    from dataclasses import asdict

    n_t = 8
    demand = np.full(n_t, 20.0)
    supply = demand.copy()
    dispatch = {"gas_boiler": supply}
    rep = build_matching_report(dispatch, supply, demand, ["gas_boiler"], [])
    assert isinstance(rep, MatchingReport)
    d = asdict(rep)
    assert "matching_degree_pct" in d
    assert "source_load_matrix" in d
    assert "zone_oversupply" in d
