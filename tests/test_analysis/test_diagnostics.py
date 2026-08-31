"""thermanexus.analysis.diagnostics 的测试 — 能效诊断。"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from thermanexus.analysis.diagnostics import (
    Anomaly,
    DiagnosticReport,
    Violation,
    diagnose_dispatch,
)
from thermanexus.optimization.solver import SolveResult

# ---------------------------------------------------------------------------
# Synthetic fixtures
# ---------------------------------------------------------------------------


@dataclass
class _SourceParams:
    max_load_mw: float = 100.0


@dataclass
class _TechnoEconomic:
    source_params: dict[str, _SourceParams] | None = None


@dataclass
class _Scenario:
    techno_economic: _TechnoEconomic | None = None


def _make_solve_result(
    *,
    status: str = "optimal",
    slack: dict[str, float] | None = None,
) -> SolveResult:
    return SolveResult(status=status, objective=1_000_000.0, slack_report=slack)


# ---------------------------------------------------------------------------
# Constraint violations
# ---------------------------------------------------------------------------


class TestConstraintViolations:
    def test_no_violations_when_slack_is_clean(self):
        sr = _make_solve_result(slack={"thermal_balance[zone_a]": 0.0})
        report = diagnose_dispatch(sr, scenario=_Scenario())

        assert report.constraint_violations == []

    def test_detects_nonzero_slack(self):
        sr = _make_solve_result(
            slack={"thermal_balance[zone_a]": 0.5, "capacity[coal_chp]": 0.0}
        )
        report = diagnose_dispatch(sr, scenario=_Scenario())

        assert len(report.constraint_violations) == 1
        assert report.constraint_violations[0].constraint_name == "thermal_balance[zone_a]"
        assert report.constraint_violations[0].severity == pytest.approx(0.5)

    def test_no_slack_report_means_no_violations(self):
        sr = _make_solve_result(status="optimal")
        report = diagnose_dispatch(sr, scenario=_Scenario())

        assert report.constraint_violations == []

    def test_violation_dataclass_fields(self):
        sr = _make_solve_result(slack={"c1": 1e-3})
        report = diagnose_dispatch(sr, scenario=_Scenario())

        v = report.constraint_violations[0]
        assert isinstance(v, Violation)
        assert v.timestep is None
        assert v.zone is None


# ---------------------------------------------------------------------------
# Source utilization
# ---------------------------------------------------------------------------


class TestSourceUtilization:
    def test_normal_utilization_no_anomaly(self):
        scenario = _Scenario(
            techno_economic=_TechnoEconomic(
                source_params={"coal_chp": _SourceParams(max_load_mw=50.0)}
            )
        )
        sr = _make_solve_result()
        # 50 MW × 2880 h × 0.6 = 86_400 MWh
        source_output = {"coal_chp": 86_400.0}

        report = diagnose_dispatch(sr, scenario, source_output=source_output)

        assert report.source_utilization["coal_chp"] == pytest.approx(0.6)
        assert len(report.anomalies) == 0

    def test_under_utilized_detected(self):
        scenario = _Scenario(
            techno_economic=_TechnoEconomic(
                source_params={"heat_pump": _SourceParams(max_load_mw=100.0)}
            )
        )
        sr = _make_solve_result()
        # 100 MW × 2880 h × 0.1 = 28_800 MWh → 10% utilization
        source_output = {"heat_pump": 28_800.0}

        report = diagnose_dispatch(sr, scenario, source_output=source_output)

        assert report.source_utilization["heat_pump"] == pytest.approx(0.1)
        assert len(report.anomalies) == 1
        assert report.anomalies[0].anomaly_type == "under_utilized"
        assert report.anomalies[0].device_id == "heat_pump"

    def test_over_utilized_detected(self):
        scenario = _Scenario(
            techno_economic=_TechnoEconomic(
                source_params={"gas_boiler": _SourceParams(max_load_mw=50.0)}
            )
        )
        sr = _make_solve_result()
        # 50 MW × 2880 h × 0.98 = 141_120 MWh → 98% utilization
        source_output = {"gas_boiler": 141_120.0}

        report = diagnose_dispatch(sr, scenario, source_output=source_output)

        assert report.source_utilization["gas_boiler"] == pytest.approx(0.98)
        assert len(report.anomalies) == 1
        assert report.anomalies[0].anomaly_type == "over_utilized"

    def test_unknown_source_uses_default_capacity(self):
        scenario = _Scenario(techno_economic=_TechnoEconomic(source_params={}))
        sr = _make_solve_result()
        # Default cap = 100 MW → 100 × 2880 × 0.5 = 144_000 MWh
        source_output = {"unknown_src": 144_000.0}

        report = diagnose_dispatch(sr, scenario, source_output=source_output)

        assert report.source_utilization["unknown_src"] == pytest.approx(0.5)

    def test_no_source_output_skips_utilization(self):
        scenario = _Scenario()
        sr = _make_solve_result()

        report = diagnose_dispatch(sr, scenario, source_output=None)

        assert report.source_utilization == {}
        assert report.anomalies == []


# ---------------------------------------------------------------------------
# Report structure
# ---------------------------------------------------------------------------


class TestReportStructure:
    def test_report_is_dataclass(self):
        sr = _make_solve_result()
        report = diagnose_dispatch(sr, scenario=_Scenario())

        assert isinstance(report, DiagnosticReport)
        assert hasattr(report, "constraint_violations")
        assert hasattr(report, "source_utilization")
        assert hasattr(report, "network_efficiency")
        assert hasattr(report, "anomalies")

    def test_network_efficiency_placeholder(self):
        sr = _make_solve_result()
        report = diagnose_dispatch(sr, scenario=_Scenario())

        assert report.network_efficiency == pytest.approx(0.85)

    def test_anomaly_dataclass_fields(self):
        scenario = _Scenario(
            techno_economic=_TechnoEconomic(
                source_params={"hp": _SourceParams(max_load_mw=100.0)}
            )
        )
        sr = _make_solve_result()
        source_output = {"hp": 1_000.0}  # very low

        report = diagnose_dispatch(sr, scenario, source_output=source_output)

        a = report.anomalies[0]
        assert isinstance(a, Anomaly)
        assert a.device_type == "source"
        assert a.severity > 0.0


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestDiagnosticsEdge:
    def test_scenario_without_techno_economic(self):
        scenario = _Scenario(techno_economic=None)
        sr = _make_solve_result()
        source_output = {"src1": 10_000.0}

        report = diagnose_dispatch(sr, scenario, source_output=source_output)

        # Should not crash; uses default capacity
        assert "src1" in report.source_utilization

    def test_zero_capacity_handled(self):
        scenario = _Scenario(
            techno_economic=_TechnoEconomic(
                source_params={"broken": _SourceParams(max_load_mw=0.0)}
            )
        )
        sr = _make_solve_result()
        source_output = {"broken": 0.0}

        report = diagnose_dispatch(sr, scenario, source_output=source_output)

        assert report.source_utilization["broken"] == pytest.approx(0.0)
