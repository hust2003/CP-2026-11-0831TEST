"""thermanexus.analysis.economics 的测试 — LCOH 与成本分解。"""

import pytest

from thermanexus.analysis.economics import (
    CostBreakdown,
    cost_breakdown,
    levelized_cost_of_heat,
)

# ---------------------------------------------------------------------------
# Synthetic fixtures
# ---------------------------------------------------------------------------


def _make_result(**overrides):
    """Build a minimal result dict with defaults for all keys economics reads."""
    data = {
        "total_cost": 1_000_000.0,
        "total_heat_delivered_mwh": 10_000.0,
        "capex_annual": 300_000.0,
        "fuel_cost": 400_000.0,
        "electricity_cost": 200_000.0,
        "carbon_cost": 100_000.0,
    }
    data.update(overrides)
    return data


# ---------------------------------------------------------------------------
# levelized_cost_of_heat
# ---------------------------------------------------------------------------


class TestLevelizedCostOfHeat:
    def test_lcoh_positive(self):
        result = _make_result(total_cost=1_000_000, total_heat_delivered_mwh=10_000)
        lcoh = levelized_cost_of_heat(result, config=None)
        assert lcoh == pytest.approx(100.0)  # CNY/MWh

    def test_lcoh_zero_delivery_raises(self):
        result = _make_result(total_heat_delivered_mwh=0.0)
        with pytest.raises(ValueError, match="zero"):
            levelized_cost_of_heat(result, config=None)


# ---------------------------------------------------------------------------
# cost_breakdown
# ---------------------------------------------------------------------------


class TestCostBreakdown:
    def test_components_sum_to_total(self):
        result = _make_result(
            capex_annual=300, fuel_cost=400, electricity_cost=200, carbon_cost=100
        )
        cb = cost_breakdown(result, config=None)
        assert cb.total == pytest.approx(1000.0)
        assert cb.capex + cb.fuel + cb.electricity + cb.carbon == pytest.approx(cb.total)

    def test_all_components_nonnegative(self):
        result = _make_result()
        cb = cost_breakdown(result, config=None)
        assert cb.capex >= 0
        assert cb.fuel >= 0
        assert cb.electricity >= 0
        assert cb.carbon >= 0

    def test_cost_breakdown_dataclass_fields(self):
        result = _make_result(carbon_cost=50.0)
        cb = cost_breakdown(result, config=None)
        assert isinstance(cb, CostBreakdown)
        assert cb.carbon == pytest.approx(50.0)

    def test_lcoh_consistent_with_breakdown(self):
        """LCOH from total_cost == LCOH from breakdown total."""
        result = _make_result()
        cb = cost_breakdown(result, config=None)
        lcoh_from_total = levelized_cost_of_heat(result, config=None)
        lcoh_from_breakdown = cb.total / result["total_heat_delivered_mwh"]
        assert lcoh_from_total == pytest.approx(lcoh_from_breakdown)
