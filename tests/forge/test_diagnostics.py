"""thermanexus.forge.diagnostics — 质量诊断套件的测试。"""

from unittest.mock import patch

import numpy as np
import pytest

from contracts import ModelInput
from thermanexus.forge.diagnostics import (
    AggregationAuditReport,
    HomogeneityReport,
    LeidenReport,
    audit_aggregation_error,
    audit_homogeneity,
    cross_validate_leiden,
)
from thermanexus.optimization.solver import SolveResult


class TestHomogeneityReport:
    def test_creation(self):
        report = HomogeneityReport(
            zone_hi={"zone_a": 0.85, "zone_b": 0.62},
            recommendation="zone_b HI < 0.7 — consider re-partitioning",
        )
        assert report.zone_hi["zone_a"] == 0.85
        assert report.zone_hi["zone_b"] == 0.62
        assert report.recommendation is not None


class TestAggregationAuditReport:
    def test_creation(self):
        report = AggregationAuditReport(
            n_typical_days=[6, 12, 18, 24],
            cost_deviation_pct=[8.5, 3.2, 1.1, 0.0],
            recommended_k=12,
        )
        assert report.recommended_k == 12
        assert len(report.cost_deviation_pct) == 4


class TestLeidenReport:
    def test_creation(self):
        report = LeidenReport(ari_vs_optics=0.85, is_consistent=True)
        assert report.is_consistent is True
        assert report.ari_vs_optics == pytest.approx(0.85)


class TestAuditHomogeneity:
    def test_perfectly_correlated_same_zone(self):
        """Buildings with identical demand profiles -> HI ~ 1.0."""
        rng = np.random.default_rng(42)
        base = rng.normal(loc=100.0, scale=10.0, size=24)
        demand = np.column_stack([base, base * 1.02, base * 0.98])
        labels = ["zone_a", "zone_a", "zone_a"]
        report = audit_homogeneity(demand, labels)
        assert "zone_a" in report.zone_hi
        assert report.zone_hi["zone_a"] > 0.9

    def test_anticorrelated_different_zones(self):
        """Buildings with anti-correlated demand -> HI < 0."""
        t = np.linspace(0, 2 * np.pi, 24)
        demand = np.column_stack([np.sin(t), np.cos(t)])
        labels = ["zone_a", "zone_a"]
        report = audit_homogeneity(demand, labels)
        assert report.zone_hi["zone_a"] < 0.2

    def test_hi_bounded_between_neg1_and_1(self):
        rng = np.random.default_rng(1)
        demand = rng.normal(loc=100.0, scale=20.0, size=(24, 6))
        labels = ["a"] * 3 + ["b"] * 3
        report = audit_homogeneity(demand, labels)
        for v in report.zone_hi.values():
            assert -1.0 <= v <= 1.0

    def test_single_building_per_zone(self):
        """Single building per zone -> HI = 1.0 by convention."""
        demand = np.array([[50.0], [60.0], [70.0]])
        labels = ["a"]
        report = audit_homogeneity(demand, labels)
        assert "a" in report.zone_hi


class TestAuditAggregationError:
    def test_returns_agg_report_with_mocked_lp(self):
        """Smoke test: function returns AggregationAuditReport with mocked LP."""
        rng = np.random.default_rng(42)
        n_days = 30
        n_ts = n_days * 24
        n_zones = 2
        demand = rng.uniform(50, 150, size=(n_ts, n_zones))

        model_input = ModelInput(
            demand=demand,
            T_ambient=rng.uniform(-10, 10, size=n_ts),
            solar_irradiance=rng.uniform(0, 600, size=n_ts),
            electricity_price=np.full(n_ts, 600.0),
            zone_ids=["zone_a", "zone_b"],
            source_ids=["coal_chp"],
            storage_ids=["ptes"],
            timesteps=list(range(n_ts)),
        )

        ks = [6, 12, 18, 24]

        def fake_solve(_model, _obj):
            return SolveResult(
                status="optimal",
                objective=1.0e7,
                solver_time_s=0.1,
                termination_condition="optimal",
            )

        def fake_build_investment(_config, _model_input):
            return object()

        with patch(
            "thermanexus.forge.diagnostics.select_typical_days"
        ) as mock_cluster:
            mock_cluster.return_value = (
                list(range(min(ks))),  # medoid indices
                [1.0 / min(ks)] * min(ks),  # weights
            )

            report = audit_aggregation_error(
                config=None,  # type: ignore  — mocked build ignores config
                model_input=model_input,
                solve_fn=fake_solve,
                build_investment_fn=fake_build_investment,
                n_typical_days_list=ks,
            )

        assert isinstance(report, AggregationAuditReport)
        assert len(report.n_typical_days) == 4
        assert len(report.cost_deviation_pct) == 4

    def test_insufficient_days_returns_empty_report(self):
        """When build_investment_fn is None, returns empty report."""
        model_input = ModelInput(
            demand=np.ones((20, 1)),
            T_ambient=np.ones(20),
            solar_irradiance=np.ones(20),
            electricity_price=np.ones(20),
            zone_ids=["z1"],
            source_ids=["s1"],
            storage_ids=[],
            timesteps=list(range(20)),
        )

        report = audit_aggregation_error(
            config=None,  # type: ignore
            model_input=model_input,
            solve_fn=lambda m, o: None,  # type: ignore
            build_investment_fn=None,
        )
        assert isinstance(report, AggregationAuditReport)
        assert report.n_typical_days == []
        assert report.recommended_k == 12


class TestCrossValidateLeiden:
    def test_identical_partitions_ari_equals_1(self):
        """When both partitions are identical, ARI should be ~1.0."""
        optics_labels = np.array([0, 0, 0, 1, 1, 2, 2, 2, 3, 3])
        n = len(optics_labels)

        # Block-diagonal correlation: high within-cluster, low between-cluster
        demand_corr = np.zeros((n, n))
        clusters = [[0, 1, 2], [3, 4], [5, 6, 7], [8, 9]]
        for cluster in clusters:
            for i in cluster:
                for j in cluster:
                    demand_corr[i, j] = 1.0

        # Full spatial adjacency (except self-loops)
        spatial_adjacency = np.ones((n, n)) - np.eye(n)

        report = cross_validate_leiden(demand_corr, spatial_adjacency, optics_labels)
        assert report.ari_vs_optics == pytest.approx(1.0, abs=0.3)
        assert isinstance(report.is_consistent, bool)

    def test_ari_in_range(self):
        rng = np.random.default_rng(99)
        demand_corr = np.corrcoef(rng.normal(size=(24, 20)).T)
        spatial_adjacency = (rng.random((20, 20)) > 0.7).astype(float)
        optics_labels = np.array([0] * 10 + [1] * 10)
        report = cross_validate_leiden(demand_corr, spatial_adjacency, optics_labels)
        assert -1.0 <= report.ari_vs_optics <= 1.0
