"""TDD: cascaded decomposition orchestration.

Hypergraph (investment, super-zone) → district (operation, super-zone).

Tests focus on orchestration LOGIC (strategy selection + super-zone cascading + result flow),
not the LP solver itself (mocked via unittest.mock).

The two decompositions play complementary roles:
- **Hypergraph 3-layer** (hypergraph.py + coupling.py): multi-scale coordination
  at the INVESTMENT layer. With zone_coords, the model populates super_zones;
  the city layer jointly optimizes all zones including cross-zone terminal pipes.
- **District** (district.py): spatial scalability at the OPERATION layer.
  With district_groups from super_zones, each super-zone subproblem covers its
  member zones + internal pipes; ADMM only coordinates cross-super-zone backbone pipes.

Combined flow:
  1. Investment: hypergraph BCD (with super_zones) → capacity solution
  2. Operation: district ADMM (grouped by super-zone) → per-super-zone dispatch
  3. Capacities flow investment → operation; results aggregated per super-zone

References
----------
algorithm/12 — hypergraph 3-layer decomposition.
algorithm/21 — BCD + ADMM.
algorithm/03 — two-stage decomposition (investment → operation).
algorithm/24 — super-zone aggregation (OPTICS + cross-zone terminal pipes).
"""

from __future__ import annotations

import types
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from contracts import ModelInput
from thermanexus.optimization.hypergraph import SuperZone
from thermanexus.optimization.orchestration import (
    CascadedDecompositionConfig,
    CascadedDecompositionResult,
    solve_cascaded_decomposition,
    solve_cascaded_decomposition_full,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_model_input(n_zones: int) -> ModelInput:
    """Build a minimal ModelInput for orchestration tests."""
    zone_ids = [f"zone_{z}" for z in range(n_zones)]
    source_ids = ["src_0", "src_1"]
    timesteps = list(range(24))
    demand = np.ones((24, n_zones)) * 10.0
    return ModelInput(
        demand=demand,
        T_ambient=np.ones(24) * 5.0,
        solar_irradiance=np.zeros(24),
        electricity_price=np.ones(24) * 650.0,
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=[],
        timesteps=timesteps,
        peak_demand_mw=np.array([10.0] * n_zones),
    )


def _make_cfg() -> types.SimpleNamespace:
    """Minimal Config stand-in."""
    return types.SimpleNamespace(
        hypergraph=types.SimpleNamespace(
            cross_zone_dispatch_cost=10.0,
            primary_network_loss_pct=0.05,
            secondary_network_loss_pct=0.03,
        ),
    )


def _make_super_zones(n_zones: int, zones_per_sz: int = 2) -> list[SuperZone]:
    """Build synthetic super-zones covering n_zones."""
    super_zones: list[SuperZone] = []
    for idx in range(0, n_zones, zones_per_sz):
        member = [f"zone_{z}" for z in range(idx, min(idx + zones_per_sz, n_zones))]
        super_zones.append(SuperZone(
            super_zone_id=f"sz_{idx // zones_per_sz}",
            zone_ids=member,
            centroid=(108.0 + idx * 0.01, 34.0 + idx * 0.01),
            peak_demand_mw=float(len(member) * 10.0),
        ))
    return super_zones


# ---------------------------------------------------------------------------
# Tests: strategy selection + orchestration flow
# ---------------------------------------------------------------------------

class TestSolveCascadedDecomposition:
    """Orchestration: hypergraph investment → district operation."""

    def test_small_problem_uses_standard_two_stage(self):
        """≤8 zones → standard two-stage (no decomposition overhead)."""
        cfg = _make_cfg()
        mi = _make_model_input(n_zones=3)

        with patch("thermanexus.optimization.orchestration."
                  "_solve_standard_two_stage_full") as mock_path:
            mock_path.return_value = CascadedDecompositionResult(
                strategy="standard",
                investment_status="optimal",
                operation_status="optimal",
                total_objective=1e6,
            )
            result = solve_cascaded_decomposition_full(cfg, mi)

        assert result.strategy == "standard"
        mock_path.assert_called_once()

    def test_medium_problem_uses_hypergraph_plus_district(self):
        """9–15 zones → hypergraph (inv) + district (op)."""
        cfg = _make_cfg()
        mi = _make_model_input(n_zones=10)

        with patch("thermanexus.optimization.orchestration."
                  "_solve_hypergraph_then_district_full") as mock_path:
            mock_path.return_value = CascadedDecompositionResult(
                strategy="hypergraph_then_district",
                investment_status="optimal",
                operation_status="optimal",
                capacities={"src_0": {"zone_0": 100.0}},
                total_objective=2e6,
            )
            result = solve_cascaded_decomposition_full(cfg, mi)

        assert result.strategy == "hypergraph_then_district"
        mock_path.assert_called_once()

    def test_large_problem_uses_hypergraph_plus_district(self):
        """> 15 zones → hypergraph (inv) + district (op, parallel)."""
        cfg = _make_cfg()
        mi = _make_model_input(n_zones=20)

        with patch("thermanexus.optimization.orchestration."
                  "_solve_hypergraph_then_district_full") as mock_path:
            mock_path.return_value = CascadedDecompositionResult(
                strategy="hypergraph_then_district",
                investment_status="optimal",
                operation_status="optimal",
                total_objective=5e6,
            )
            result = solve_cascaded_decomposition_full(cfg, mi)

        assert result.strategy == "hypergraph_then_district"
        mock_path.assert_called_once()

    def test_capacities_flow_investment_to_operation(self):
        """Investment capacities are injected into operation layer."""
        cfg = _make_cfg()
        mi = _make_model_input(n_zones=5)

        with patch("thermanexus.optimization.orchestration."
                  "_solve_standard_two_stage_full") as mock_inv:
            mock_inv.return_value = CascadedDecompositionResult(
                strategy="standard",
                investment_status="optimal",
                operation_status="optimal",
                capacities={"src_0": {"zone_0": 150.0}},
            )
            result = solve_cascaded_decomposition_full(cfg, mi)

        # Capacities should be non-negative and finite
        assert result.capacities is not None
        for source_caps in result.capacities.values():
            for cap in source_caps.values():
                assert cap >= 0
                assert cap < 1e8

    def test_two_arg_wrapper_dispatches_to_full(self):
        """solve_cascaded_decomposition (2-arg) dispatches to full entry."""
        cfg = _make_cfg()
        mi = _make_model_input(n_zones=3)

        with patch("thermanexus.optimization.orchestration."
                  "solve_cascaded_decomposition_full") as mock_full:
            mock_full.return_value = CascadedDecompositionResult(
                strategy="standard",
                investment_status="optimal",
                operation_status="optimal",
            )
            result = solve_cascaded_decomposition(cfg, mi)

        mock_full.assert_called_once_with(cfg, mi)
        assert result.strategy == "standard"


# ---------------------------------------------------------------------------
# Tests: super-zone cascading
# ---------------------------------------------------------------------------

class TestSuperZoneCascading:
    """Super-zone cascading: hypergraph builds super_zones → district groups by super-zone."""

    def test_result_exposes_super_zones(self):
        """CascadedDecompositionResult exposes super_zones field."""
        super_zones = _make_super_zones(4)
        result = CascadedDecompositionResult(
            strategy="hypergraph_then_district",
            investment_status="optimal",
            operation_status="optimal",
            super_zones=super_zones,
        )
        assert result.super_zones is not None
        assert len(result.super_zones) == 2
        assert result.super_zones[0].super_zone_id == "sz_0"
        assert result.super_zones[0].zone_ids == ["zone_0", "zone_1"]

    def test_super_zones_default_empty_list(self):
        """super_zones defaults to empty list when not provided."""
        result = CascadedDecompositionResult(
            strategy="standard",
            investment_status="optimal",
            operation_status="optimal",
        )
        assert result.super_zones == []

    def test_district_receives_super_zone_groups(self):
        """When super_zones exist, district decomposition is grouped by super-zone."""
        from thermanexus.optimization.district import DistrictDecompositionResult

        cfg = _make_cfg()
        mi = _make_model_input(n_zones=10)
        super_zones = _make_super_zones(10, zones_per_sz=2)

        # Mock hypergraph to return model with super_zones
        mock_hg = MagicMock()
        mock_hg.super_zones = super_zones
        mock_hg.city_model = MagicMock()

        captured_groups: dict = {}

        def _mock_district(config, model_input, capacities, pipe_diameter_mm,
                           **kwargs):
            captured_groups.update(kwargs)
            dr = DistrictDecompositionResult(
                status="optimal",
                objective=1e6,
            )
            return dr

        # build_hypergraph_model is imported locally inside the orchestration
        # function, so patch it at its source module.
        with (
            patch("thermanexus.optimization.hypergraph.build_hypergraph_model",
                  return_value=mock_hg),
            patch("thermanexus.optimization.orchestration.solve_bcd") as mock_bcd,
            patch("thermanexus.optimization.orchestration."
                  "solve_district_decomposition",
                  side_effect=_mock_district),
        ):
            mock_bcd.return_value = MagicMock(status="optimal", objective=1e6)
            result = solve_cascaded_decomposition_full(
                cfg, mi,
                zone_coords=np.ones((10, 2)),
                pipes=[(0, 1), (2, 3)],
            )

        # district_groups should be passed, keyed by super_zone_id
        district_groups = captured_groups.get("district_groups")
        assert district_groups is not None, "district_groups kwarg not passed"
        assert set(district_groups.keys()) == {"sz_0", "sz_1", "sz_2", "sz_3", "sz_4"}
        # Each group's zones should match the super-zone membership
        assert district_groups["sz_0"] == ["zone_0", "zone_1"]
        # Result should expose super_zones
        assert result.super_zones == super_zones

    def test_no_zone_coords_falls_back_to_per_zone_district(self):
        """Without zone_coords, super_zones empty → district groups per-zone (None)."""
        from thermanexus.optimization.district import DistrictDecompositionResult

        cfg = _make_cfg()
        mi = _make_model_input(n_zones=10)

        mock_hg = MagicMock()
        mock_hg.super_zones = []  # no aggregation without zone_coords
        mock_hg.city_model = MagicMock()

        captured_groups: dict = {}

        def _mock_district(config, model_input, capacities, pipe_diameter_mm,
                           **kwargs):
            captured_groups.update(kwargs)
            return DistrictDecompositionResult(status="optimal", objective=1e6)

        with (
            patch("thermanexus.optimization.hypergraph.build_hypergraph_model",
                  return_value=mock_hg),
            patch("thermanexus.optimization.orchestration.solve_bcd") as mock_bcd,
            patch("thermanexus.optimization.orchestration."
                  "solve_district_decomposition",
                  side_effect=_mock_district),
        ):
            mock_bcd.return_value = MagicMock(status="optimal", objective=1e6)
            solve_cascaded_decomposition_full(cfg, mi)

        # Without super_zones, district_groups should be None (per-zone fallback)
        assert captured_groups.get("district_groups") is None


# ---------------------------------------------------------------------------
# Tests: configuration + result dataclass
# ---------------------------------------------------------------------------

class TestCascadedDecompositionConfig:
    """Configuration defaults and validation."""

    def test_default_config(self):
        """Sensible defaults for cascaded decomposition."""
        cfg = CascadedDecompositionConfig()
        assert cfg.investment_max_iter == 50
        assert cfg.operation_max_iter == 50
        assert cfg.district_parallel is True

    def test_custom_config(self):
        """User can override defaults."""
        cfg = CascadedDecompositionConfig(
            investment_max_iter=10,
            operation_max_iter=20,
            district_parallel=False,
        )
        assert cfg.investment_max_iter == 10
        assert cfg.operation_max_iter == 20
        assert cfg.district_parallel is False


class TestCascadedDecompositionResult:
    """Result dataclass fields."""

    def test_result_fields(self):
        """Result exposes investment + operation + combined metrics."""
        result = CascadedDecompositionResult(
            strategy="hypergraph_then_district",
            investment_status="optimal",
            operation_status="optimal",
            capacities={"coal_chp": {"zone_0": 100.0}},
            dispatch={"sz_0": {("coal_chp", 0): 50.0}},
            total_objective=1e6,
            investment_time_s=1.0,
            operation_time_s=2.0,
        )
        assert result.strategy == "hypergraph_then_district"
        assert result.total_time_s == pytest.approx(3.0)

    def test_total_time_s_property(self):
        """total_time_s = investment + operation time."""
        result = CascadedDecompositionResult(
            strategy="standard",
            investment_status="optimal",
            operation_status="optimal",
            investment_time_s=5.0,
            operation_time_s=3.0,
        )
        assert result.total_time_s == pytest.approx(8.0)

    def test_dispatch_aggregated_per_super_zone(self):
        """Dispatch in super-zone mode is keyed by super_zone_id."""
        result = CascadedDecompositionResult(
            strategy="hypergraph_then_district",
            investment_status="optimal",
            operation_status="optimal",
            dispatch={"sz_0": {("src_0", 0): 50.0}, "sz_1": {("src_1", 1): 30.0}},
        )
        assert "sz_0" in result.dispatch
        assert "sz_1" in result.dispatch
        assert result.dispatch["sz_0"][("src_0", 0)] == pytest.approx(50.0)
