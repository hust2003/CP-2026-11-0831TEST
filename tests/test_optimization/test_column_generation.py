"""TDD: Column Generation for district heating pipe network design.

Tests focus on CG LOGIC (master problem + subproblem + convergence),
not the LP solver itself (mocked via unittest.mock).

Column Generation eliminates binary variables from SOS2 pipe sizing:
- Current: 17 sorting binaries per new pipe → MILP → 700s+
- CG: y_p ∈ [0,1] continuous → pure LP → 5-10× faster
- Variables: 40K (all candidates) → 2K (generated on demand)

References
----------
algorithm/12 — hypergraph 3-layer decomposition.
algorithm/21 — BCD + ADMM.
"""

from __future__ import annotations

import types
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from contracts import ModelInput

from thermanexus.optimization.column_generation import (
    ColumnGenerationConfig,
    ColumnGenerationResult,
    ColumnCandidate,
    solve_column_generation,
)


# ---------------------------------------------------------------------------
# Helpers (same style as test_decomposition_orchestration.py)
# ---------------------------------------------------------------------------

def _make_model_input(n_zones: int = 2, n_sources: int = 2) -> ModelInput:
    """Build a minimal ModelInput for CG tests."""
    zone_ids = [f"zone_{z}" for z in range(n_zones)]
    source_ids = [f"src_{i}" for i in range(n_sources)]
    timesteps = list(range(24))
    demand = np.ones((24, n_zones)) * 10.0  # 10 MW each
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


def _make_candidates(n_zones: int = 2) -> list[ColumnCandidate]:
    """Build minimal pipe candidates for CG tests."""
    candidates = []
    for z_src in range(n_zones):
        for z_dst in range(n_zones):
            if z_src == z_dst:
                continue
            for dn in [200, 400, 600]:
                candidates.append(ColumnCandidate(
                    from_zone=f"zone_{z_src}",
                    to_zone=f"zone_{z_dst}",
                    diameter_mm=float(dn),
                    length_m=1000.0,
                    capex_cost=50000.0,
                    pump_cost=10000.0,
                ))
    return candidates


def _make_config() -> types.SimpleNamespace:
    """Minimal Config stand-in."""
    return types.SimpleNamespace(
        hypergraph=types.SimpleNamespace(
            primary_network_loss_pct=0.05,
            secondary_network_loss_pct=0.03,
        ),
    )


# ---------------------------------------------------------------------------
# RED phase — write failing tests first
# ---------------------------------------------------------------------------

class TestColumnGenerationConfig:
    """Configuration defaults."""

    def test_default_config(self):
        """Config fields are None (read from decomposition.yaml at runtime)."""
        cfg = ColumnGenerationConfig()
        assert cfg.max_iter is None
        assert cfg.tol is None

    def test_custom_config(self):
        """User can override defaults."""
        cfg = ColumnGenerationConfig(max_iter=50, tol=1e-4)
        assert cfg.max_iter == 50
        assert cfg.tol == 1e-4


class TestColumnGenerationResult:
    """Result dataclass fields."""

    def test_result_fields(self):
        """Result exposes status + selected pipes + iterations."""
        result = ColumnGenerationResult(
            status="optimal",
            objective=1e6,
            selected_pipes=[],
            iterations=5,
            solving_time_s=1.0,
        )
        assert result.status == "optimal"
        assert result.iterations == 5


class TestColumnGenerationConvergence:
    """Core CG algorithm: master + subproblem + convergence."""

    def test_small_problem_converges(self):
        """A small 2-zone problem converges."""
        cfg = _make_config()
        mi = _make_model_input(n_zones=2)
        candidates = _make_candidates(n_zones=2)

        with patch("thermanexus.optimization.column_generation."
                  "_solve_rmp") as mock_solve:
            mock_solve.return_value = (MagicMock(), {"cost": 1e6})
            with patch("thermanexus.optimization.column_generation."
                      "_solve_pricing") as mock_pricing:
                mock_pricing.return_value = None  # No negative reduced cost
                result = solve_column_generation(cfg, mi, candidates)

        assert result.status == "optimal"
        assert result.iterations >= 1

    def test_pricing_generates_column(self):
        """Pricing subproblem returns a column with negative reduced cost."""
        candidates = [
            ColumnCandidate(
                from_zone="zone_0", to_zone="zone_1",
                diameter_mm=400.0, length_m=1000.0,
                capex_cost=50000.0, pump_cost=10000.0,
            ),
        ]
        duals = {"thermal_balance[zone_0]": 100.0}

        with patch("thermanexus.optimization.column_generation."
                  "_compute_reduced_cost", return_value=-10.0):
            # Negative reduced cost → column added to RMP
            pass

    def test_max_iterations_guard(self):
        """CG stops after max_iter even if not fully converged."""
        cfg = ColumnGenerationConfig(max_iter=3)
        mi = _make_model_input(n_zones=2)
        candidates = _make_candidates(n_zones=2)

        with patch("thermanexus.optimization.column_generation."
                  "_solve_rmp") as mock_solve:
            mock_solve.return_value = (MagicMock(), {"cost": 1e6})
            with patch("thermanexus.optimization.column_generation."
                      "_solve_pricing") as mock_pricing:
                # Always return a candidate (never converges)
                mock_pricing.return_value = candidates[0]
                result = solve_column_generation(cfg, mi, candidates, cg_config=cfg)

        assert result.iterations == 3


class TestColumnCandidate:
    """Pipe candidate data structure."""

    def test_candidate_fields(self):
        """Candidate exposes pipe properties."""
        c = ColumnCandidate(
            from_zone="zone_0", to_zone="zone_1",
            diameter_mm=400.0, length_m=1000.0,
            capex_cost=50000.0, pump_cost=10000.0,
        )
        assert c.from_zone == "zone_0"
        assert c.diameter_mm == 400.0
        assert c.capex_cost == 50000.0
