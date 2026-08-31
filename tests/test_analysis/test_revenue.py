"""thermanexus.analysis.revenue 的测试 — 收入/利润分析。"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from thermanexus.analysis.revenue import (
    PricingModel,
    ProfitReport,
    compute_profit_report,
)
from thermanexus.optimization.solver import SolveResult

# ---------------------------------------------------------------------------
# Synthetic fixtures — 轻量级 stub 对象，不依赖 contracts Pydantic
# ---------------------------------------------------------------------------


@dataclass
class _ArchetypeRef:
    total_floor_area_m2: float = 0.0


@dataclass
class _Zone:
    building_archetypes: list[_ArchetypeRef] | None = None


@dataclass
class _Spatial:
    zones: list[_Zone] | None = None


@dataclass
class _Scenario:
    spatial: _Spatial | None = None


def _make_scenario(floor_m2: float = 100_000.0) -> _Scenario:
    """Build a minimal scenario with a single zone of given floor area."""
    return _Scenario(
        spatial=_Spatial(
            zones=[
                _Zone(
                    building_archetypes=[_ArchetypeRef(total_floor_area_m2=floor_m2)]
                )
            ]
        )
    )


def _make_solve_result(objective: float = 500_000.0) -> SolveResult:
    return SolveResult(status="optimal", objective=objective)


# ---------------------------------------------------------------------------
# compute_profit_report — area mode
# ---------------------------------------------------------------------------


class TestProfitReportArea:
    def test_area_revenue_matches_hand_calc(self):
        scenario = _make_scenario(floor_m2=100_000.0)
        pricing = PricingModel(mode="area", area_CNY_per_m2_year=25.0)
        sr = _make_solve_result(objective=500_000.0)

        report = compute_profit_report(sr, scenario, pricing)

        assert report.total_revenue_CNY == pytest.approx(2_500_000.0)
        assert report.total_cost_CNY == pytest.approx(500_000.0)
        assert report.profit_CNY == pytest.approx(2_000_000.0)
        assert report.revenue_by_type == {"area": pytest.approx(2_500_000.0)}

    def test_area_zero_floor_zero_revenue(self):
        scenario = _make_scenario(floor_m2=0.0)
        pricing = PricingModel(mode="area", area_CNY_per_m2_year=25.0)
        sr = _make_solve_result(objective=100_000.0)

        report = compute_profit_report(sr, scenario, pricing)

        assert report.total_revenue_CNY == pytest.approx(0.0)
        assert report.profit_CNY == pytest.approx(-100_000.0)


# ---------------------------------------------------------------------------
# compute_profit_report — heat mode
# ---------------------------------------------------------------------------


class TestProfitReportHeat:
    def test_heat_revenue_matches_hand_calc(self):
        scenario = _make_scenario(floor_m2=50_000.0)
        pricing = PricingModel(mode="heat", heat_CNY_per_MWh=60.0)
        sr = _make_solve_result(objective=400_000.0)

        report = compute_profit_report(sr, scenario, pricing, total_heat_mwh=10_000.0)

        assert report.total_revenue_CNY == pytest.approx(600_000.0)
        assert report.profit_CNY == pytest.approx(200_000.0)
        assert report.revenue_by_type == {"heat": pytest.approx(600_000.0)}

    def test_heat_without_total_heat_yields_zero_revenue(self):
        scenario = _make_scenario(floor_m2=50_000.0)
        pricing = PricingModel(mode="heat", heat_CNY_per_MWh=60.0)
        sr = _make_solve_result(objective=400_000.0)

        report = compute_profit_report(sr, scenario, pricing, total_heat_mwh=None)

        assert report.total_revenue_CNY == pytest.approx(0.0)
        assert report.profit_CNY == pytest.approx(-400_000.0)


# ---------------------------------------------------------------------------
# compute_profit_report — two_part mode
# ---------------------------------------------------------------------------


class TestProfitReportTwoPart:
    def test_two_part_revenue_matches_hand_calc(self):
        scenario = _make_scenario(floor_m2=80_000.0)
        pricing = PricingModel(
            mode="two_part",
            basic_charge_CNY_per_m2_year=15.0,
            metered_charge_CNY_per_MWh=40.0,
        )
        sr = _make_solve_result(objective=600_000.0)

        report = compute_profit_report(sr, scenario, pricing, total_heat_mwh=5_000.0)

        # basic = 15 * 80_000 = 1_200_000
        # metered = 40 * 5_000 = 200_000
        assert report.total_revenue_CNY == pytest.approx(1_400_000.0)
        assert report.profit_CNY == pytest.approx(800_000.0)
        assert report.revenue_by_type["basic"] == pytest.approx(1_200_000.0)
        assert report.revenue_by_type["metered"] == pytest.approx(200_000.0)

    def test_two_part_without_metered_heat(self):
        scenario = _make_scenario(floor_m2=80_000.0)
        pricing = PricingModel(
            mode="two_part",
            basic_charge_CNY_per_m2_year=15.0,
            metered_charge_CNY_per_MWh=40.0,
        )
        sr = _make_solve_result(objective=600_000.0)

        report = compute_profit_report(sr, scenario, pricing, total_heat_mwh=None)

        # Only basic charge applies
        assert report.total_revenue_CNY == pytest.approx(1_200_000.0)
        assert report.revenue_by_type == {"basic": pytest.approx(1_200_000.0)}


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestProfitReportEdge:
    def test_none_objective_treated_as_zero(self):
        scenario = _make_scenario(floor_m2=10_000.0)
        pricing = PricingModel(mode="area", area_CNY_per_m2_year=20.0)
        sr = SolveResult(status="infeasible", objective=None)

        report = compute_profit_report(sr, scenario, pricing)

        assert report.total_cost_CNY == pytest.approx(0.0)
        assert report.profit_CNY == pytest.approx(200_000.0)

    def test_scenario_without_spatial(self):
        scenario = _Scenario(spatial=None)
        pricing = PricingModel(mode="area", area_CNY_per_m2_year=25.0)
        sr = _make_solve_result(objective=100_000.0)

        report = compute_profit_report(sr, scenario, pricing)

        assert report.total_revenue_CNY == pytest.approx(0.0)

    def test_report_is_dataclass(self):
        scenario = _make_scenario(floor_m2=1_000.0)
        pricing = PricingModel(mode="area", area_CNY_per_m2_year=10.0)
        sr = _make_solve_result(objective=5_000.0)

        report = compute_profit_report(sr, scenario, pricing)

        assert isinstance(report, ProfitReport)
        assert hasattr(report, "total_revenue_CNY")
        assert hasattr(report, "total_cost_CNY")
        assert hasattr(report, "profit_CNY")
        assert hasattr(report, "revenue_by_type")
