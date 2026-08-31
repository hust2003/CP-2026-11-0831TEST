"""碳价敏感性 sweep（experiment="carbon-sweep"）的纯函数单元测试。

覆盖：碳价扰动（深拷贝 + 绝对值覆盖，同 sensitivity_sweep 机制）、克隆
场景 id、分源供热量占比、排放强度、LCOH、储热聚合（容量/充放净/季节
SOC 摆幅）、减排兑现碳价判定。LP 求解路径（投资 + 全季运行）不进单测
（与 financial_compare 同惯例——数值正确性由 thermanexus 层保证）。
"""

from __future__ import annotations

import pytest

from orchestration.experiments.carbon_sweep import (
    clone_id_for,
    emission_intensity,
    first_realization_price,
    lcoh_cny_per_mwh,
    perturb_carbon_price,
    source_shares_pct,
    storage_summary,
)

# ---------------------------------------------------------------------------
# 碳价扰动（深拷贝 + 绝对值覆盖，sensitivity_sweep 同机制）
# ---------------------------------------------------------------------------


def test_perturb_carbon_price_sets_value() -> None:
    data = {
        "economic": {
            "carbon_price_CNY_per_tCO2": 80.0,
            "fuel_prices": {"coal_CNY_per_MWh": 120.0},
        },
        "meta": {"id": "virtual-north-waste-001"},
    }
    out = perturb_carbon_price(data, 500.0)
    assert out["economic"]["carbon_price_CNY_per_tCO2"] == 500.0
    # 深拷贝：原 dict 不被修改，其余字段不被扰动
    assert data["economic"]["carbon_price_CNY_per_tCO2"] == 80.0
    assert out["economic"]["fuel_prices"]["coal_CNY_per_MWh"] == 120.0
    assert out["meta"]["id"] == "virtual-north-waste-001"


def test_perturb_carbon_price_missing_economic_raises() -> None:
    with pytest.raises(KeyError):
        perturb_carbon_price({"meta": {}}, 200.0)


def test_clone_id_for() -> None:
    assert (
        clone_id_for("virtual-north-waste-001", 200.0)
        == "carbon_virtual-north-waste-001_cp200"
    )
    # 整数/浮点碳价同 id（目录名稳定）
    assert clone_id_for("virtual-north-001", 200) == "carbon_virtual-north-001_cp200"


# ---------------------------------------------------------------------------
# 指标聚合（纯函数）
# ---------------------------------------------------------------------------


def test_source_shares_pct_sums_to_100() -> None:
    supply = {"coal_chp": 300.0, "gas_boiler": 100.0}
    shares = source_shares_pct(supply, 400.0)
    assert shares == {"coal_chp": 75.0, "gas_boiler": 25.0}
    assert sum(shares.values()) == pytest.approx(100.0)


def test_source_shares_pct_sorted_desc() -> None:
    supply = {"biomass_boiler": 50.0, "industrial_waste_heat": 350.0}
    shares = source_shares_pct(supply, 400.0)
    assert list(shares) == ["industrial_waste_heat", "biomass_boiler"]


def test_source_shares_pct_empty_and_zero_total() -> None:
    assert source_shares_pct({}, 0.0) == {}
    assert source_shares_pct({"coal_chp": 10.0}, 0.0) == {"coal_chp": 0.0}


def test_emission_intensity() -> None:
    assert emission_intensity(1000.0, 4000.0) == pytest.approx(0.25)
    assert emission_intensity(1000.0, 0.0) is None


def test_lcoh_cny_per_mwh() -> None:
    assert lcoh_cny_per_mwh(2_000_000.0, 4000.0) == pytest.approx(500.0)
    assert lcoh_cny_per_mwh(2_000_000.0, 0.0) is None


def test_storage_summary_aggregates() -> None:
    capacities = {"pit_storage": {"z0": 50000.0}}
    energy_flow = {
        "totals": {
            "storage_charge_mwh": 30000.0,
            "storage_discharge_mwh": 25000.0,
        }
    }
    soc_series = {
        "pit_storage": [10000.0, 50000.0, 45000.0, 20000.0],
    }
    out = storage_summary(capacities, energy_flow, soc_series)
    assert out["capacity_mwh"] == pytest.approx(50000.0)
    assert out["charge_mwh"] == pytest.approx(30000.0)
    assert out["discharge_mwh"] == pytest.approx(25000.0)
    assert out["net_mwh"] == pytest.approx(-5000.0)  # 充 > 放 → 负净
    assert out["soc_min_mwh"] == pytest.approx(10000.0)
    assert out["soc_max_mwh"] == pytest.approx(50000.0)
    assert out["soc_start_mwh"] == pytest.approx(10000.0)
    assert out["soc_end_mwh"] == pytest.approx(20000.0)
    # 季节摆幅比 = (max−min)/容量——0.8 = 跨季大幅充放（非日内小循环）
    assert out["seasonal_swing_ratio"] == pytest.approx(0.8)


def test_storage_summary_zero_capacity_swing_none() -> None:
    out = storage_summary({}, {"totals": {}}, {})
    assert out["capacity_mwh"] == 0.0
    assert out["seasonal_swing_ratio"] is None


def test_storage_summary_soc_total_across_storages() -> None:
    """SOC 首末/极值取系统总量（跨储求和），非首个储的值（回归测试）。

    场景：water_tank 在模型 S 集合序上先于 pit_storage——若按逐储展平取
    首值会错取 water_tank 的 0.0（2026-08-16 实测缺陷）。
    """
    capacities = {"water_tank": {"z0": 1352.0}, "pit_storage": {"z0": 50000.0}}
    soc_series = {
        "water_tank": [0.0, 1000.0, 500.0, 0.0],
        "pit_storage": [1824.0, 50000.0, 30000.0, 9427.0],
    }
    out = storage_summary(capacities, {"totals": {}}, soc_series)
    assert out["soc_start_mwh"] == pytest.approx(1824.0)
    assert out["soc_end_mwh"] == pytest.approx(9427.0)
    assert out["soc_min_mwh"] == pytest.approx(1824.0)
    assert out["soc_max_mwh"] == pytest.approx(51000.0)
    assert out["seasonal_swing_ratio"] == pytest.approx(
        (51000.0 - 1824.0) / 51352.0, abs=1e-4
    )


# ---------------------------------------------------------------------------
# 减排兑现碳价（north-waste 排放强度 ≤ north 基线的最小碳价）
# ---------------------------------------------------------------------------


def test_first_realization_price() -> None:
    intensity = {80.0: 0.30, 200.0: 0.26, 500.0: 0.22}
    baseline = {80.0: 0.28, 200.0: 0.27, 500.0: 0.26}
    assert first_realization_price(intensity, baseline) == 200.0


def test_first_realization_price_never_realized() -> None:
    intensity = {80.0: 0.30, 200.0: 0.29, 500.0: 0.28}
    baseline = {80.0: 0.28, 200.0: 0.27, 500.0: 0.26}
    assert first_realization_price(intensity, baseline) is None


def test_first_realization_price_missing_price_keys() -> None:
    # 基线缺该碳价（键不齐）→ 该档跳过；无共同档位 → None
    assert first_realization_price({80.0: 0.30}, {200.0: 0.27}) is None
    # 基线多出档位不影响共同档位的兑现判定
    assert first_realization_price({80.0: 0.25}, {80.0: 0.28, 200.0: 0.27}) == 80.0
