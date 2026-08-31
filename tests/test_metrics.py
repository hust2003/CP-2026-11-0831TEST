"""thermanexus.analysis.metrics 的测试 — 运行性能指标。"""

import pytest

from thermanexus.analysis.metrics import (
    capacity_factor,
    renewable_penetration,
    storage_utilization,
)

# ---------------------------------------------------------------------------
# Synthetic fixtures
# ---------------------------------------------------------------------------


def _make_dispatch():
    """Return a dispatch dict with 3 sources * 10 hours."""
    return {
        "coal_chp": [80.0, 80.0, 80.0, 80.0, 80.0, 80.0, 80.0, 80.0, 80.0, 80.0],
        "solar_thermal": [0.0, 0.0, 10.0, 20.0, 30.0, 40.0, 30.0, 20.0, 10.0, 0.0],
        "gas_boiler": [20.0, 20.0, 10.0, 0.0, 0.0, 0.0, 0.0, 0.0, 10.0, 20.0],
    }


def _make_capacities():
    return {"coal_chp": 100.0, "solar_thermal": 50.0, "gas_boiler": 100.0}


def _make_soc():
    """Return a storage SOC trajectory with 2 storages * 10 hours."""
    return {
        "ttes": [30.0, 25.0, 20.0, 15.0, 10.0, 15.0, 25.0, 35.0, 40.0, 40.0],
        "ptes": [100.0, 100.0, 98.0, 96.0, 94.0, 92.0, 90.0, 88.0, 86.0, 84.0],
    }


# ---------------------------------------------------------------------------
# capacity_factor
# ---------------------------------------------------------------------------


class TestCapacityFactor:
    def test_full_load(self):
        dispatch = {"src": [100.0] * 10}
        capacities = {"src": 100.0}
        cf = capacity_factor(dispatch, capacities)
        assert cf["src"] == pytest.approx(1.0)

    def test_half_load(self):
        dispatch = {"src": [50.0] * 10}
        capacities = {"src": 100.0}
        cf = capacity_factor(dispatch, capacities)
        assert cf["src"] == pytest.approx(0.5)

    def test_zero_capacity(self):
        dispatch = {"src": [10.0] * 10}
        capacities = {"src": 0.0}
        cf = capacity_factor(dispatch, capacities)
        assert cf["src"] == 0.0

    def test_in_range(self):
        cf = capacity_factor(_make_dispatch(), _make_capacities())
        for v in cf.values():
            assert 0.0 <= v <= 1.0

    def test_keys_match(self):
        cf = capacity_factor(_make_dispatch(), _make_capacities())
        assert set(cf.keys()) == {"coal_chp", "solar_thermal", "gas_boiler"}


# ---------------------------------------------------------------------------
# renewable_penetration
# ---------------------------------------------------------------------------


class TestRenewablePenetration:
    def test_all_renewable(self):
        dispatch = {"solar": [10.0] * 10}
        result = renewable_penetration(dispatch, renewable_ids=["solar"])
        assert result == pytest.approx(1.0)

    def test_none_renewable(self):
        dispatch = {"coal": [10.0] * 10}
        result = renewable_penetration(dispatch, renewable_ids=[])
        assert result == pytest.approx(0.0)

    def test_mixed(self):
        dispatch = {"solar": [10.0] * 5, "coal": [10.0] * 5}
        result = renewable_penetration(dispatch, renewable_ids=["solar"])
        assert result == pytest.approx(0.5)

    def test_in_range(self):
        dispatch = _make_dispatch()
        result = renewable_penetration(dispatch, renewable_ids=["solar_thermal"])
        assert 0.0 <= result <= 1.0

    def test_zero_total(self):
        dispatch = {"solar": [0.0] * 10}
        result = renewable_penetration(dispatch, renewable_ids=["solar"])
        assert result == 0.0


# ---------------------------------------------------------------------------
# storage_utilization
# ---------------------------------------------------------------------------


class TestStorageUtilization:
    def test_keys_match_input(self):
        util = storage_utilization(_make_soc())
        assert set(util.keys()) == {"ttes", "ptes"}

    def test_utilization_in_range(self):
        util = storage_utilization(_make_soc())
        for v in util.values():
            assert 0.0 <= v <= 1.0

    def test_half_duty_cycle(self):
        # Alternating full/empty gives mean=0.5 * max, so utilisation = 0.5
        soc = {"tank": [100.0, 0.0] * 5}
        util = storage_utilization(soc)
        assert util["tank"] == pytest.approx(0.5)
