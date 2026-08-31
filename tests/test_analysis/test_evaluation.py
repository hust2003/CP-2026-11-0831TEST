"""方案评价指标体系（L1-L6）纯函数测试——判据契约与阈值钉死。

判据契约：每指标条目 = ``{"value": ..., "criterion": {"level", "passed",
"reason"}}``；level ∈ {"pass", "warn", "record"}（pass=达标 / warn=警告 /
record=记录性，含 not_measured 注明）。验收线来源：S4（时间预算）、S6
spec v2 P2-4（SOC）、S5（舒适校验带）、S11（能流守恒）。
"""

from __future__ import annotations

import pytest

from thermanexus.analysis.evaluation import (
    SOLVER_TIME_BUDGET_S,
    criterion,
    dynamic_comfort_metrics,
    economic_metrics,
    engineering_metrics,
    environmental_metrics,
    hydraulic_posterior_metrics,
    k_aggregation_metrics,
    pipe_diversity_metrics,
    record_note,
    solver_quality,
    storage_soc_metrics,
    summarize,
)

# ---------------------------------------------------------------------------
# 判据契约
# ---------------------------------------------------------------------------


def test_criterion_levels() -> None:
    c = criterion("pass", True, "达标")
    assert c == {"level": "pass", "passed": True, "reason": "达标"}


def test_criterion_rejects_unknown_level() -> None:
    with pytest.raises(ValueError):
        criterion("fail", False, "x")


def test_record_note() -> None:
    e = record_note(None, "未实测：xxx")
    assert e["value"] is None
    assert e["criterion"] == {
        "level": "record", "passed": True, "reason": "未实测：xxx",
    }


# ---------------------------------------------------------------------------
# L1 技术可行性
# ---------------------------------------------------------------------------


def test_solver_quality_optimal_fast() -> None:
    m = solver_quality("optimal", 3.2)
    assert m["solver_status"]["criterion"]["level"] == "pass"
    assert m["solver_time_s"]["criterion"]["level"] == "pass"
    assert m["solver_status"]["value"] == "optimal"


def test_solver_quality_non_optimal_warns() -> None:
    m = solver_quality("timeout", 600.0)
    assert m["solver_status"]["criterion"]["level"] == "warn"
    assert m["solver_status"]["criterion"]["passed"] is False


def test_solver_quality_over_budget_warns() -> None:
    m = solver_quality("optimal", 45.0, time_budget_s=20.0)
    assert m["solver_time_s"]["criterion"]["level"] == "warn"
    m2 = solver_quality("optimal", 15.0, time_budget_s=20.0)
    assert m2["solver_time_s"]["criterion"]["level"] == "pass"


def test_solver_quality_is_local_optimum_record() -> None:
    m = solver_quality("optimal", 10.0, is_local_optimum=True, wall_time_s=12.5)
    assert m["is_local_optimum"]["criterion"]["level"] == "record"
    assert m["is_local_optimum"]["value"] is True
    assert m["wall_time_s"]["criterion"]["level"] == "record"
    assert m["wall_time_s"]["value"] == 12.5


def test_hydraulic_posterior_not_measured_when_none() -> None:
    m = hydraulic_posterior_metrics(None)
    e = m["hardy_cross_posterior"]
    assert e["value"] is None
    assert e["criterion"]["level"] == "record"
    assert "未实测" in e["criterion"]["reason"]


def test_hydraulic_posterior_green() -> None:
    report = {
        "is_feasible": True,
        "violating_pipes": [],
        "max_velocity_m_s": 1.8,
        "min_node_pressure_bar": 0.35,
    }
    m = hydraulic_posterior_metrics(report, n_pipes=4)
    assert m["hardy_cross_feasible"]["criterion"]["level"] == "pass"
    assert m["hardy_cross_green_ratio"]["value"] == pytest.approx(1.0)


def test_hydraulic_posterior_violations_warn() -> None:
    report = {
        "is_feasible": False,
        "violating_pipes": [{"pipe": 1, "violation_type": "velocity"}],
        "max_velocity_m_s": 3.1,
    }
    m = hydraulic_posterior_metrics(report, n_pipes=4)
    assert m["hardy_cross_feasible"]["criterion"]["level"] == "warn"
    assert m["hardy_cross_green_ratio"]["value"] == pytest.approx(0.75)


# ---------------------------------------------------------------------------
# L2 经济性
# ---------------------------------------------------------------------------


def test_economic_metrics_full() -> None:
    result = {
        "objective": 4.2861e10,  # 元（LP 目标口径）→ 428.61 亿元
        "pipe_capex_cny": 5.44e7,
        "pump_cost_cny": 2.164e8,
        "capex_cny": 1.0e10,
        "opex_annual_cny": 3.0e9,
        "lcoh_cny_per_mwh": 120.5,
        "financials": {
            "caliber": "full",
            "npv_cny": -1.2e10,
            "irr": None,
            "payback_years": None,
            "discounted_payback_years": None,
            "total_investment_cny": 1.0e10,
            "annual_net_cny": -3.0e9,
            "horizon_years": 30,
        },
    }
    m = economic_metrics(result)
    assert m["annualized_cost_cny"]["value"] == pytest.approx(4.2861e10)
    assert m["annualized_cost_cny"]["criterion"]["level"] == "pass"
    assert m["objective_cny"]["value"] == pytest.approx(4.2861e10)
    assert m["pipe_capex_cny"]["value"] == pytest.approx(5.44e7)
    assert m["financials_caliber"]["value"] == "full"
    assert m["npv_cny"]["value"] == pytest.approx(-1.2e10)


def test_economic_metrics_missing_financials_warns() -> None:
    m = economic_metrics({"objective": 100.0})
    assert m["financials_caliber"]["criterion"]["level"] == "warn"
    assert m["npv_cny"]["value"] is None
    assert m["annualized_cost_cny"]["value"] == pytest.approx(100.0)


# ---------------------------------------------------------------------------
# L3 环境性
# ---------------------------------------------------------------------------


def test_environmental_metrics_seasonal_emissions() -> None:
    result = {
        "total_emission_tco2": 1500.0,
        "renewable_share": 0.35,
    }
    m = environmental_metrics(
        result,
        seasonal_supply_mwh={"coal_chp": 8000.0, "solar_thermal": 2000.0},
        renewable_source_ids=["solar_thermal"],
        emission_factors={"coal_chp": 0.2, "solar_thermal": 0.0},
    )
    assert m["total_emission_tco2"]["value"] == pytest.approx(1500.0)
    assert m["seasonal_emission_tco2"]["value"] == pytest.approx(1600.0)
    assert m["emission_intensity_tco2_per_mwh"]["value"] == pytest.approx(0.16)
    assert m["emission_intensity_tco2_per_mwh"]["criterion"]["level"] == "pass"
    assert m["renewable_share_seasonal"]["value"] == pytest.approx(0.2)
    assert m["renewable_share"]["criterion"]["level"] == "pass"


def test_environmental_metrics_low_renewable_warns() -> None:
    m = environmental_metrics({"renewable_share": 0.05, "total_emission_tco2": None})
    assert m["renewable_share"]["criterion"]["level"] == "warn"
    assert m["total_emission_tco2"]["criterion"]["level"] == "warn"


def test_environmental_metrics_mac_not_measured() -> None:
    m = environmental_metrics({"renewable_share": 0.5, "total_emission_tco2": 1.0})
    assert m["marginal_abatement_cost"]["criterion"]["level"] == "record"
    assert "未实测" in m["marginal_abatement_cost"]["criterion"]["reason"]


# ---------------------------------------------------------------------------
# L4 工程合理性
# ---------------------------------------------------------------------------


def test_storage_soc_metrics_bottom_top_cycles() -> None:
    # 24h 序列：前 12h 空池（≤2%），后 12h 满池（≥98%）——满幅锯齿
    soc = {"water_tank": {"z0": [0.0] * 12 + [100.0] * 12}}
    caps = {"water_tank": {"z0": 100.0}}
    m = storage_soc_metrics(soc, caps)
    z = m["water_tank"]["z0"]
    assert z["bottom_fraction"]["value"] == pytest.approx(0.5)
    assert z["top_fraction"]["value"] == pytest.approx(0.5)
    assert z["bottom_fraction"]["criterion"]["level"] == "warn"  # >5% 验收线
    # 满幅锯齿：24h 内充放 100 MWh → 1 等效全循环/天
    assert z["cycles_per_day"]["value"] == pytest.approx(1.0, abs=1e-6)
    assert z["cycles_per_day"]["criterion"]["level"] == "pass"  # ≤2/天
    assert z["first_last_deviation_fraction"]["value"] == pytest.approx(1.0)
    assert z["first_last_deviation_fraction"]["criterion"]["level"] == "warn"  # >10%


def test_storage_soc_metrics_flat_ok() -> None:
    soc = {"water_tank": {"z0": [50.0] * 24}}
    caps = {"water_tank": {"z0": 100.0}}
    m = storage_soc_metrics(soc, caps)
    z = m["water_tank"]["z0"]
    assert z["bottom_fraction"]["value"] == 0.0
    assert z["top_fraction"]["value"] == 0.0
    assert z["cycles_per_day"]["value"] == 0.0
    assert z["first_last_deviation_fraction"]["value"] == 0.0
    assert z["bottom_fraction"]["criterion"]["level"] == "pass"


def test_storage_soc_metrics_ignores_zero_capacity() -> None:
    assert storage_soc_metrics(
        {"pit": {"z0": [0.0] * 4}}, {"pit": {"z0": 0.0}}
    ) == {}


def test_pipe_diversity_metrics() -> None:
    m = pipe_diversity_metrics([100.0, 100.0, 150.0, 200.0])
    assert m["n_pipes"]["value"] == 4
    assert m["n_distinct_diameters"]["value"] == 3
    assert m["uniqueness_ratio"]["value"] == pytest.approx(0.75)
    assert m["diameters_mm"]["value"] == [100.0, 150.0, 200.0]


def test_pipe_diversity_metrics_empty() -> None:
    m = pipe_diversity_metrics([])
    assert m["n_pipes"]["value"] == 0


def test_engineering_metrics_balanced() -> None:
    energy_flow = {
        "totals": {
            "source_mwh": 1895.0,
            "demand_mwh": 1900.0,
            "pipe_loss_mwh": 30.0,
            "substation_loss_mwh": 15.0,
            "storage_charge_mwh": 100.0,
            "storage_discharge_mwh": 50.0,
            "pump_elec_mwh": 10.0,
        },
        "conservation": {"balanced": True, "residual_mwh": 0.0},
    }
    m = engineering_metrics(
        energy_flow=energy_flow,
        storage_soc={"tank": {"z0": [50.0] * 24}},
        storage_capacities={"tank": {"z0": 100.0}},
        pipe_diameters_mm=[100.0, 150.0],
    )
    assert m["energy_conservation"]["criterion"]["level"] == "pass"
    assert m["delivery_efficiency"]["value"] == pytest.approx(
        (1895.0 - 30.0 - 15.0) / 1895.0
    )
    assert m["storage_soc"]["tank"]["z0"]["cycles_per_day"]["criterion"]["level"] == "pass"
    assert m["pipe_diversity"]["n_pipes"]["value"] == 2


def test_engineering_metrics_unbalanced_warns() -> None:
    energy_flow = {
        "totals": {"source_mwh": 1000.0, "demand_mwh": 900.0,
                   "pipe_loss_mwh": 0.0, "substation_loss_mwh": 0.0,
                   "storage_charge_mwh": 0.0, "storage_discharge_mwh": 0.0,
                   "pump_elec_mwh": 0.0},
        "conservation": {"balanced": False, "residual_mwh": 100.0},
    }
    m = engineering_metrics(energy_flow=energy_flow)
    assert m["energy_conservation"]["criterion"]["level"] == "warn"


def test_engineering_metrics_no_energy_flow() -> None:
    m = engineering_metrics(energy_flow=None, pipe_diameters_mm=[])
    assert m["energy_conservation"]["criterion"]["level"] == "record"
    assert m["storage_soc"]["criterion"]["level"] == "record"  # 无储热
    assert m["pipe_diversity"]["n_pipes"]["value"] == 0


# ---------------------------------------------------------------------------
# L5 动态运行质量
# ---------------------------------------------------------------------------


def test_dynamic_comfort_metrics_in_band() -> None:
    m = dynamic_comfort_metrics({"z0": [20.0, 21.0, 22.5]})
    assert m["in_band_ratio"]["value"] == pytest.approx(1.0)
    assert m["in_band_ratio"]["criterion"]["level"] == "pass"
    assert m["oversupply_hours"]["value"] == 0


def test_dynamic_comfort_metrics_oversupply_warns() -> None:
    temps = [20.0] * 90 + [25.5] * 10  # 10% 过供热
    m = dynamic_comfort_metrics({"z0": temps})
    assert m["in_band_ratio"]["value"] == pytest.approx(0.9)
    assert m["in_band_ratio"]["criterion"]["level"] == "warn"  # <95% 且 ≥80%
    assert m["oversupply_hours"]["value"] == 10
    assert m["max_overshoot_c"]["value"] == pytest.approx(1.5)


def test_dynamic_comfort_metrics_not_measured() -> None:
    m = dynamic_comfort_metrics({})
    assert m["comfort"]["criterion"]["level"] == "record"
    assert "未实测" in m["comfort"]["criterion"]["reason"]
    m2 = dynamic_comfort_metrics({}, not_measured_reason="闭环超时（>15min）")
    assert "超时" in m2["comfort"]["criterion"]["reason"]


# ---------------------------------------------------------------------------
# L6 K 聚合误差
# ---------------------------------------------------------------------------


def test_k_aggregation_metrics() -> None:
    m = k_aggregation_metrics({3: 4000000.0, 9: 4286100.0, 12: 4286100.0})
    assert m["reference_k"]["value"] == 12
    assert m["k3"]["criterion"]["level"] == "warn"  # -6.7% > 5% 验收线
    assert m["k9"]["criterion"]["level"] == "pass"
    assert m["max_abs_error"]["value"] == pytest.approx(
        (4286100.0 - 4000000.0) / 4286100.0, abs=1e-12
    )


def test_k_aggregation_metrics_not_measured() -> None:
    m = k_aggregation_metrics({})
    assert m["k_aggregation"]["criterion"]["level"] == "record"


# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------


def test_summarize_counts_levels() -> None:
    metrics = {
        "a": {
            "value": 1,
            "criterion": {"level": "pass", "passed": True, "reason": "x"},
        },
        "b": {
            "nested": {
                "value": None,
                "criterion": {"level": "warn", "passed": False, "reason": "y"},
            },
        },
        "c": {"criterion": {"level": "record", "passed": True, "reason": "z"}},
    }
    assert summarize(metrics) == {"pass": 1, "warn": 1, "record": 1}


# ---------------------------------------------------------------------------
# 判据边界恰好命中（≤ / ≥ 语义钉死——边界值必须判定为 pass）
# ---------------------------------------------------------------------------


def test_solver_quality_exact_budget_boundary() -> None:
    """solver_time_s == 预算 20.0s → pass；刚超预算（+1e-9）→ warn。"""
    m = solver_quality("optimal", SOLVER_TIME_BUDGET_S)
    assert m["solver_time_s"]["criterion"]["level"] == "pass"
    assert m["solver_time_s"]["criterion"]["passed"] is True
    m2 = solver_quality("optimal", SOLVER_TIME_BUDGET_S + 1e-9)
    assert m2["solver_time_s"]["criterion"]["level"] == "warn"


def test_dynamic_comfort_exact_in_band_boundary() -> None:
    """舒适带命中率 == 95% 达标线 → pass（≥ 语义）。"""
    temps = [20.0] * 19 + [25.5] * 1  # 19/20 = 95% 恰好命中
    m = dynamic_comfort_metrics({"z0": temps})
    assert m["in_band_ratio"]["value"] == pytest.approx(0.95)
    assert m["in_band_ratio"]["criterion"]["level"] == "pass"
    assert m["in_band_ratio"]["criterion"]["passed"] is True


def test_storage_soc_exact_limit_boundary() -> None:
    """触底占比 == 5% 验收线 → pass（≤ 语义）。"""
    soc = {"water_tank": {"z0": [1.0] + [50.0] * 19}}  # 1/20 小时触底 = 5%
    caps = {"water_tank": {"z0": 100.0}}
    z = storage_soc_metrics(soc, caps)["water_tank"]["z0"]
    assert z["bottom_fraction"]["value"] == pytest.approx(0.05)
    assert z["bottom_fraction"]["criterion"]["level"] == "pass"


def test_k_aggregation_exact_error_limit_boundary() -> None:
    """K 聚合误差 == ±5% 验收线 → pass（≤ 语义）。"""
    # (997.5 − 1050) / 1050 = −5% 恰好命中
    m = k_aggregation_metrics({4: 997.5, 12: 1050.0})
    assert m["k4"]["criterion"]["level"] == "pass"
    assert m["max_abs_error"]["value"] == pytest.approx(0.05)
    assert m["max_abs_error"]["criterion"]["level"] == "pass"
