"""thermanexus.analysis.capture — 碳捕集经济性的测试。"""

import pytest

from thermanexus.analysis.capture import (
    MACCurve,
    carbon_break_even,
    heat_recovery_contribution,
    marginal_abatement_cost,
)


def _make_pareto_results():
    """Synthetic Pareto front: emission decreases, cost increases."""
    return [
        {"total_cost": 800_000, "total_emission_tco2": 10_000},
        {"total_cost": 820_000, "total_emission_tco2": 9_000},
        {"total_cost": 860_000, "total_emission_tco2": 8_000},
        {"total_cost": 920_000, "total_emission_tco2": 7_000},
        {"total_cost": 1_000_000, "total_emission_tco2": 6_000},
    ]


class TestMarginalAbatementCost:
    def test_mac_curve_length(self):
        mac = marginal_abatement_cost(_make_pareto_results())
        n = len(_make_pareto_results())
        assert len(mac.emission) == n - 1
        assert len(mac.mac) == n - 1

    def test_mac_positive(self):
        mac = marginal_abatement_cost(_make_pareto_results())
        for v in mac.mac:
            assert v > 0  # cost increases as emission decreases

    def test_mac_monotonic_increasing(self):
        """MAC should increase as we abate more (diminishing returns)."""
        mac = marginal_abatement_cost(_make_pareto_results())
        for i in range(len(mac.mac) - 1):
            assert mac.mac[i] <= mac.mac[i + 1] + 1e-9  # allow float noise

    def test_too_few_points(self):
        mac = marginal_abatement_cost([{"total_cost": 100, "total_emission_tco2": 50}])
        assert mac.emission == []
        assert mac.mac == []

    def test_dataclass_type(self):
        mac = marginal_abatement_cost(_make_pareto_results())
        assert isinstance(mac, MACCurve)


class TestCarbonBreakEven:
    def test_positive(self):
        capture_results = {
            "capex_annual": 200_000, "opex_annual": 50_000,
            "co2_captured_tpy": 5_000,
        }
        economic_params = {"discount_rate": 0.05, "lifetime_years": 20}
        result = carbon_break_even(capture_results, economic_params)
        assert result > 0

    def test_zero_capture(self):
        capture_results = {"capex_annual": 200_000, "opex_annual": 50_000, "co2_captured_tpy": 0}
        economic_params = {"discount_rate": 0.05, "lifetime_years": 20}
        result = carbon_break_even(capture_results, economic_params)
        assert result == float("inf")


class TestHeatRecoveryContribution:
    def test_decomposition(self):
        with_cc = {"heat_output_mwh": 10_000, "heat_from_capture_mwh": 800}
        without_cc = {"heat_output_mwh": 9_500, "heat_from_capture_mwh": 0}
        result = heat_recovery_contribution(with_cc, without_cc)
        assert isinstance(result, dict)
        assert "net_heat_gain_mwh" in result
        assert result["net_heat_gain_mwh"] == pytest.approx(500.0)
        assert result["capture_heat_mwh"] == pytest.approx(800.0)
