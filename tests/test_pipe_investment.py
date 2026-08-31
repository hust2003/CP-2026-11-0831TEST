"""Tests for thermanexus.forge.pipe_investment: simplified pipe investment cost model."""

from __future__ import annotations

import inspect

import pytest

from contracts.scenario import BuildingArchetypeRef, PipeDef, ZoneConfig
from thermanexus.forge.pipe_investment import (
    DEFAULT_FIXED_COST_CNY,
    DEFAULT_VARIABLE_COST_CNY_PER_M,
    decide_pipe_investment,
    pipe_investment_cost,
)


class TestPipeInvestmentCost:
    def test_zero_length_returns_fixed_cost(self) -> None:
        assert pipe_investment_cost(0.0) == pytest.approx(DEFAULT_FIXED_COST_CNY)

    def test_linear_growth(self) -> None:
        expected = DEFAULT_FIXED_COST_CNY + DEFAULT_VARIABLE_COST_CNY_PER_M * 1000.0
        assert pipe_investment_cost(1000.0) == pytest.approx(expected)

    def test_custom_params(self) -> None:
        cost = pipe_investment_cost(
            2000.0, fixed_cost_CNY=100_000.0, variable_cost_CNY_per_m=800.0
        )
        assert cost == pytest.approx(100_000.0 + 800.0 * 2000.0)

    def test_negative_length_raises(self) -> None:
        with pytest.raises(ValueError, match="length_m must be >= 0"):
            pipe_investment_cost(-100.0)

    def test_negative_fixed_cost_raises(self) -> None:
        with pytest.raises(ValueError, match="fixed_cost_CNY must be >= 0"):
            pipe_investment_cost(100.0, fixed_cost_CNY=-1.0)

    def test_negative_variable_cost_raises(self) -> None:
        with pytest.raises(ValueError, match="variable_cost_CNY_per_m must be >= 0"):
            pipe_investment_cost(100.0, variable_cost_CNY_per_m=-1.0)

    def test_dn_independence(self) -> None:
        cost_a = pipe_investment_cost(500.0)
        cost_b = pipe_investment_cost(500.0)
        assert cost_a == cost_b
        sig = inspect.signature(pipe_investment_cost)
        assert "diameter_mm" not in sig.parameters


def _make_zone(zone_id: str, floor_area_m2: float = 100_000.0) -> ZoneConfig:
    return ZoneConfig(
        id=zone_id,
        name=zone_id,
        building_archetypes=[
            BuildingArchetypeRef(
                type="residential_heavy",
                count=100,
                total_floor_area_m2=floor_area_m2,
            )
        ],
    )


def _make_pipe(
    from_zone: str,
    to_zone: str,
    length_m: float,
    *,
    is_existing: bool = False,
) -> PipeDef:
    return PipeDef(
        from_zone=from_zone,
        to_zone=to_zone,
        length_m=length_m,
        diameter_mm=300.0,
        is_existing=is_existing,
    )


class TestDecidePipeInvestment:
    def test_no_classification_safe_fallback(self) -> None:
        pipes = [
            _make_pipe("center", "rural1", 5000.0),
            _make_pipe("center", "rural2", 8000.0, is_existing=True),
        ]
        zones = [_make_zone("center"), _make_zone("rural1"), _make_zone("rural2")]
        result = decide_pipe_investment(pipes, zones)
        assert len(result) == 1
        assert result[0].to_zone == "rural2"
        assert result[0].is_existing is True

    def test_central_cheaper_keeps_pipe(self) -> None:
        big_zone = _make_zone("rural", floor_area_m2=1_000_000.0)
        pipes = [_make_pipe("center", "rural", 5000.0)]
        zones = [_make_zone("center"), big_zone]
        result = decide_pipe_investment(
            pipes, zones, urban_zone_ids={"center"}, rural_zone_ids={"rural"}
        )
        assert len(result) == 1
        assert result[0].to_zone == "rural"

    def test_local_cheaper_drops_pipe(self) -> None:
        tiny_zone = _make_zone("rural", floor_area_m2=100.0)
        pipes = [_make_pipe("center", "rural", 5000.0)]
        zones = [_make_zone("center"), tiny_zone]
        result = decide_pipe_investment(
            pipes, zones, urban_zone_ids={"center"}, rural_zone_ids={"rural"}
        )
        assert len(result) == 0

    def test_existing_pipes_preserved(self) -> None:
        pipes = [
            _make_pipe("center", "rural1", 5000.0, is_existing=True),
            _make_pipe("center", "rural2", 5000.0),
        ]
        zones = [
            _make_zone("center"),
            _make_zone("rural1"),
            _make_zone("rural2", floor_area_m2=100.0),
        ]
        result = decide_pipe_investment(
            pipes, zones, urban_zone_ids={"center"}, rural_zone_ids={"rural1", "rural2"}
        )
        assert len(result) == 1
        assert result[0].is_existing is True

    def test_urban_urban_pipe_preserved(self) -> None:
        pipes = [_make_pipe("center1", "center2", 3000.0)]
        zones = [_make_zone("center1"), _make_zone("center2")]
        result = decide_pipe_investment(
            pipes, zones, urban_zone_ids={"center1", "center2"}, rural_zone_ids=set()
        )
        assert len(result) == 1

    def test_rural_rural_pipe_preserved(self) -> None:
        pipes = [_make_pipe("rural1", "rural2", 3000.0)]
        zones = [_make_zone("rural1"), _make_zone("rural2")]
        result = decide_pipe_investment(
            pipes, zones, urban_zone_ids=set(), rural_zone_ids={"rural1", "rural2"}
        )
        assert len(result) == 1

    def test_bidirectional_classification(self) -> None:
        pipes = [_make_pipe("rural", "center", 5000.0)]
        zones = [_make_zone("center"), _make_zone("rural", floor_area_m2=1_000_000.0)]
        result = decide_pipe_investment(
            pipes, zones, urban_zone_ids={"center"}, rural_zone_ids={"rural"}
        )
        assert len(result) == 1

    def test_missing_rural_zone_drops_pipe(self) -> None:
        pipes = [_make_pipe("center", "ghost", 5000.0)]
        zones = [_make_zone("center")]
        result = decide_pipe_investment(
            pipes, zones, urban_zone_ids={"center"}, rural_zone_ids={"ghost"}
        )
        assert len(result) == 0

    def test_custom_cost_params(self) -> None:
        zone = _make_zone("rural", floor_area_m2=100_000.0)
        pipes = [_make_pipe("center", "rural", 5000.0)]
        zones = [_make_zone("center"), zone]
        result = decide_pipe_investment(
            pipes, zones, urban_zone_ids={"center"}, rural_zone_ids={"rural"}
        )
        assert len(result) == 1
        result2 = decide_pipe_investment(
            pipes, zones,
            urban_zone_ids={"center"},
            rural_zone_ids={"rural"},
            central_marginal_cost_CNY_per_MW=2_000_000.0,
        )
        assert len(result2) == 0

    def test_empty_inputs(self) -> None:
        result = decide_pipe_investment([], [], urban_zone_ids={"a"}, rural_zone_ids={"b"})
        assert result == []

    def test_only_urban_zones_no_rural(self) -> None:
        pipes = [_make_pipe("a", "b", 3000.0)]
        zones = [_make_zone("a"), _make_zone("b")]
        result = decide_pipe_investment(
            pipes, zones, urban_zone_ids={"a", "b"}, rural_zone_ids=set()
        )
        assert len(result) == 1
