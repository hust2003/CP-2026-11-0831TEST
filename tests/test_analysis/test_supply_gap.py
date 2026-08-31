"""过供热/欠供热 MWh 指标测试。"""

import numpy as np
import pytest

from thermanexus.analysis.supply_gap import over_under_supply_mwh


def _series(n_t=24, seed=4):
    rng = np.random.default_rng(seed)
    return rng.uniform(10.0, 50.0, n_t), rng.uniform(10.0, 50.0, n_t)


def test_energy_conservation_identity():
    supply, demand = _series(n_t=48)
    res = over_under_supply_mwh(supply, demand)
    lhs = res["over_supply_mwh"] + res["under_supply_mwh"] + res["balanced_mwh"]
    assert lhs == pytest.approx(float(np.maximum(supply, demand).sum()))
    # equivalent form: over + under == sum |s - d|
    assert res["over_supply_mwh"] + res["under_supply_mwh"] == pytest.approx(
        float(np.abs(supply - demand).sum())
    )
    assert res["over_supply_mwh"] + res["balanced_mwh"] == pytest.approx(float(supply.sum()))
    assert res["under_supply_mwh"] + res["balanced_mwh"] == pytest.approx(float(demand.sum()))


def test_hour_counts_consistent():
    supply, demand = _series()
    res = over_under_supply_mwh(supply, demand)
    diff = supply - demand
    assert res["over_hours"] == int(np.count_nonzero(diff > 0))
    assert res["under_hours"] == int(np.count_nonzero(diff < 0))
    assert res["over_hours"] + res["under_hours"] <= len(supply)
    balanced_hours = len(supply) - res["over_hours"] - res["under_hours"]
    assert balanced_hours == int(np.count_nonzero(diff == 0))


def test_all_balanced():
    supply = np.array([10.0, 20.0, 30.0])
    res = over_under_supply_mwh(supply, supply.copy())
    assert res["over_supply_mwh"] == 0.0
    assert res["under_supply_mwh"] == 0.0
    assert res["balanced_mwh"] == pytest.approx(60.0)
    assert res["over_hours"] == 0
    assert res["under_hours"] == 0
    assert res["peak_gap_mw"] == 0.0


def test_all_over_supply():
    supply = np.array([50.0, 40.0, 30.0])
    demand = np.array([10.0, 20.0, 15.0])
    res = over_under_supply_mwh(supply, demand)
    assert res["under_supply_mwh"] == 0.0
    assert res["under_hours"] == 0
    assert res["over_supply_mwh"] == pytest.approx(40.0 + 20.0 + 15.0)
    assert res["over_hours"] == 3
    assert res["balanced_mwh"] == pytest.approx(10.0 + 20.0 + 15.0)
    assert res["peak_gap_mw"] == 0.0


def test_all_under_supply():
    supply = np.array([10.0, 20.0, 30.0])
    demand = np.array([50.0, 40.0, 45.0])
    res = over_under_supply_mwh(supply, demand)
    assert res["over_supply_mwh"] == 0.0
    assert res["over_hours"] == 0
    assert res["under_supply_mwh"] == pytest.approx(40.0 + 20.0 + 15.0)
    assert res["under_hours"] == 3
    assert res["balanced_mwh"] == pytest.approx(10.0 + 20.0 + 30.0)
    assert res["peak_gap_mw"] == pytest.approx(50.0 - 30.0)


def test_peak_gap_zero_when_supply_peak_covers():
    supply = np.array([60.0, 10.0])
    demand = np.array([50.0, 40.0])
    res = over_under_supply_mwh(supply, demand)
    assert res["peak_gap_mw"] == 0.0
    assert res["under_supply_mwh"] == pytest.approx(30.0)


def test_list_inputs_accepted():
    res = over_under_supply_mwh(np.array([5.0, 5.0]), np.array([3.0, 8.0]))
    assert res["over_supply_mwh"] == pytest.approx(2.0)
    assert res["under_supply_mwh"] == pytest.approx(3.0)
    assert res["balanced_mwh"] == pytest.approx(8.0)


def test_empty_inputs():
    res = over_under_supply_mwh(np.array([]), np.array([]))
    assert res["over_supply_mwh"] == 0.0
    assert res["under_supply_mwh"] == 0.0
    assert res["balanced_mwh"] == 0.0
    assert res["over_hours"] == 0
    assert res["under_hours"] == 0
    assert res["peak_gap_mw"] == 0.0


def test_length_mismatch_raises():
    with pytest.raises(ValueError, match="shape mismatch"):
        over_under_supply_mwh(np.array([1.0, 2.0]), np.array([1.0]))
