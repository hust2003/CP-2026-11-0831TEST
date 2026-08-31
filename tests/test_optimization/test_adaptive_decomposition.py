"""TDD: adaptive decomposition selection logic.

Tests that define how the system chooses between:
- "standard"  : two-stage monolithic LP (investment → operation)
- "hypergraph": 3-layer BCD + ADMM (city/zone/building multi-scale)
- "district"  : per-zone ADMM decomposition (large-scale spatial)

Selection is driven by zone count and whether multi-scale coupling is needed.
"""

from __future__ import annotations

import types

import pytest

from thermanexus.optimization.adaptive import (
    AdaptiveConfig,
    select_decomposition_strategy,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_config(
    n_zones: int,
    *,
    multi_scale: bool = False,
    has_cross_zone_pipes: bool = False,
    has_building_level: bool = False,
    adaptive: AdaptiveConfig | None = None,
) -> types.SimpleNamespace:
    """Build a minimal Config stand-in for strategy-selection tests.

    ``select_decomposition_strategy`` only uses ``getattr``, so any object
    with the right attributes works. We avoid the real ``Config`` (heavy
    Pydantic model) for unit-speed tests.
    """
    return types.SimpleNamespace(
        n_zones=n_zones,
        multi_scale=multi_scale,
        has_cross_zone_pipes=has_cross_zone_pipes,
        has_building_level=has_building_level,
        adaptive=adaptive,
    )


# ---------------------------------------------------------------------------
# RED phase — write tests first, watch them fail
# ---------------------------------------------------------------------------

class TestSelectDecompositionStrategy:
    """Core selection logic: zone count + problem structure → strategy string."""

    # -- Small problems → standard two-stage --

    def test_small_zone_count_benders_cg(self):
        """< 8 zones → Benders+CG（全局最优，小规模 LP 快速收敛）."""
        cfg = _make_config(n_zones=5)
        result = select_decomposition_strategy(cfg)
        assert result == "benders_cg"

    def test_small_zone_count_boundary_low(self):
        """1 zone (minimum) → Benders+CG."""
        cfg = _make_config(n_zones=1)
        result = select_decomposition_strategy(cfg)
        assert result == "benders_cg"

    # -- Medium zone count → Benders+CG（默认） --

    def test_medium_zone_count_benders_cg(self):
        """8–15 zones, no multi-scale → Benders+CG."""
        cfg = _make_config(n_zones=10)
        result = select_decomposition_strategy(cfg)
        assert result == "benders_cg"

    def test_medium_zone_count_with_multiscale(self):
        """8–15 zones WITH multi-scale coupling → Benders+CG."""
        cfg = _make_config(n_zones=12, multi_scale=True, has_cross_zone_pipes=True)
        result = select_decomposition_strategy(cfg)
        assert result == "benders_cg"

    # -- Large zone count → per-zone（避免 Benders Master LP 超时） --

    def test_large_zone_count_per_zone(self):
        """> 16 zones without multi-scale → per-zone（embarrassingly parallel）."""
        cfg = _make_config(n_zones=54)
        result = select_decomposition_strategy(cfg)
        assert result == "per_zone"

    def test_large_zone_count_with_multiscale_benders_cg(self):
        """> 16 zones WITH multi-scale → Benders+CG."""
        cfg = _make_config(n_zones=100, multi_scale=True, has_cross_zone_pipes=True)
        result = select_decomposition_strategy(cfg)
        assert result == "benders_cg"

    # -- Multi-scale with building level → hypergraph at smaller counts --

    def test_medium_with_building_level_benders_cg(self):
        """8–15 zones + building-level detail → Benders+CG."""
        cfg = _make_config(
            n_zones=10, multi_scale=True, has_cross_zone_pipes=True,
            has_building_level=True,
        )
        result = select_decomposition_strategy(cfg)
        assert result == "benders_cg"

    # -- AdaptiveConfig override --

    def test_config_thresholds_applied(self):
        """AdaptiveConfig.thresholds override the built-in defaults."""
        cfg = _make_config(n_zones=20)
        cfg.adaptive = AdaptiveConfig(
            per_zone_min_zones=25,  # raise the bar for per-zone
        )
        result = select_decomposition_strategy(cfg)
        assert result == "per_zone"  # 20 < 25 → per-zone threshold raised

    def test_explicit_strategy_override(self):
        """If cfg.adaptive.strategy is set explicitly, it wins."""
        cfg = _make_config(n_zones=5)
        cfg.adaptive = AdaptiveConfig(strategy="hypergraph")
        result = select_decomposition_strategy(cfg)
        assert result == "hypergraph"


class TestStrategySelectionMatchesLiterature:
    """Sanity checks that thresholds align with literature values."""

    def test_benders_cg_matches_competition_scale(self):
        """Competition scenarios (3–5 zones) → Benders+CG."""
        for n in (3, 4, 5):
            cfg = _make_config(n_zones=n)
            assert select_decomposition_strategy(cfg) == "benders_cg"

    def test_per_zone_matches_real_city_scale(self):
        """Real cities (>16 zones, no multi-scale) → per-zone."""
        for n in (17, 47, 54):
            cfg = _make_config(n_zones=n)
            assert select_decomposition_strategy(cfg) == "per_zone"

    def test_benders_cg_with_multiscale(self):
        """Real cities with multi-scale → Benders+CG."""
        for n in (17, 47, 54):
            cfg = _make_config(n_zones=n, multi_scale=True,
                           has_cross_zone_pipes=True)
            assert select_decomposition_strategy(cfg) == "benders_cg"
