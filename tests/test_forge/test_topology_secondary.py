"""Tests for forge/topology_secondary.py — NSGA-II secondary network optimization."""

import numpy as np
import pytest

from contracts import PipeDef
from thermanexus.forge.topology_secondary import (
    SecondaryChromosome,
    SecondaryTopologyResult,
    _compute_mst_edges,
    _crowding_distance,
    _haversine_m,
    _is_connected,
    _non_dominated_sort,
    _repair_connectivity_mst,
    generate_secondary_candidates,
    optimize_secondary_network,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def simple_zone():
    """5 buildings + 1 entry node (small zone, ~100m scale)."""
    buildings = [f"b{i}" for i in range(5)]
    entries = ["sub1"]
    coords = {f"b{i}": (40.0 + 0.0005 * i, 116.0 + 0.0005 * i) for i in range(5)}
    coords["sub1"] = (40.0003, 116.0003)
    candidate_edges = generate_secondary_candidates(
        buildings, entries, coords, max_edge_length_m=500.0,
    )
    return {
        "buildings": buildings,
        "entries": entries,
        "coords": coords,
        "candidate_edges": candidate_edges,
    }


# ---------------------------------------------------------------------------
# Candidate generation
# ---------------------------------------------------------------------------

class TestGenerateSecondaryCandidates:
    def test_returns_candidates(self, simple_zone):
        candidates = simple_zone["candidate_edges"]
        assert len(candidates) > 0
        for u, v, length_m in candidates:
            assert isinstance(u, str)
            assert isinstance(v, str)
            assert 0 < length_m <= 500.0

    def test_respects_max_edge_length(self):
        buildings = [f"b{i}" for i in range(5)]
        entries = ["sub1"]
        coords = {f"b{i}": (40.0 + 0.01 * i, 116.0 + 0.01 * i) for i in range(5)}
        coords["sub1"] = (40.005, 116.005)
        candidates = generate_secondary_candidates(
            buildings, entries, coords, max_edge_length_m=200.0,
        )
        for _, _, length_m in candidates:
            assert length_m <= 200.0

    def test_few_nodes_full_connect(self):
        buildings = ["b0", "b1"]
        entries = ["sub1"]
        coords = {"b0": (40.0, 116.0), "b1": (40.001, 116.001), "sub1": (40.0005, 116.0005)}
        candidates = generate_secondary_candidates(
            buildings, entries, coords, max_edge_length_m=500.0,
        )
        assert len(candidates) > 0

    def test_empty_inputs(self):
        candidates = generate_secondary_candidates([], [], {})
        assert candidates == []


# ---------------------------------------------------------------------------
# Haversine distance
# ---------------------------------------------------------------------------

class TestHaversine:
    def test_same_point(self):
        assert _haversine_m(40.0, 116.0, 40.0, 116.0) == pytest.approx(0.0, abs=1e-3)

    def test_known_distance(self):
        # ~1 degree latitude ≈ 111 km
        dist = _haversine_m(40.0, 116.0, 41.0, 116.0)
        assert dist == pytest.approx(111000.0, rel=0.01)


# ---------------------------------------------------------------------------
# MST connectivity
# ---------------------------------------------------------------------------

class TestMSTConnectivity:
    def test_mst_connects_all(self, simple_zone):
        candidates = simple_zone["candidate_edges"]
        mst = _compute_mst_edges(
            candidates, simple_zone["entries"], simple_zone["buildings"],
        )
        # MST for N nodes has N-1 edges
        n_nodes = len(simple_zone["buildings"]) + len(simple_zone["entries"])
        assert len(mst) == n_nodes - 1

    def test_mst_guarantees_connected(self, simple_zone):
        candidates = simple_zone["candidate_edges"]
        mst = _compute_mst_edges(
            candidates, simple_zone["entries"], simple_zone["buildings"],
        )
        edge_select = np.zeros(len(candidates), dtype=bool)
        for idx in mst:
            edge_select[idx] = True
        assert _is_connected(
            edge_select, candidates, simple_zone["entries"], simple_zone["buildings"],
        )

    def test_empty_candidates(self):
        mst = _compute_mst_edges([], ["sub1"], ["b0"])
        assert len(mst) == 0


# ---------------------------------------------------------------------------
# Connectivity repair
# ---------------------------------------------------------------------------

class TestRepairConnectivity:
    def test_repair_makes_connected(self, simple_zone):
        candidates = simple_zone["candidate_edges"]
        mst = _compute_mst_edges(
            candidates, simple_zone["entries"], simple_zone["buildings"],
        )
        # Start with empty selection
        chromo = SecondaryChromosome(
            edge_select=np.zeros(len(candidates), dtype=bool),
            diameter_idx=np.zeros(len(candidates), dtype=int),
        )
        repaired = _repair_connectivity_mst(
            chromo, candidates, simple_zone["entries"], simple_zone["buildings"], mst,
        )
        assert _is_connected(
            repaired.edge_select, candidates,
            simple_zone["entries"], simple_zone["buildings"],
        )

    def test_already_connected_unchanged(self, simple_zone):
        candidates = simple_zone["candidate_edges"]
        mst = _compute_mst_edges(
            candidates, simple_zone["entries"], simple_zone["buildings"],
        )
        edge_select = np.zeros(len(candidates), dtype=bool)
        for idx in mst:
            edge_select[idx] = True
        chromo = SecondaryChromosome(
            edge_select=edge_select,
            diameter_idx=np.zeros(len(candidates), dtype=int),
        )
        repaired = _repair_connectivity_mst(
            chromo, candidates, simple_zone["entries"], simple_zone["buildings"], mst,
        )
        assert np.array_equal(repaired.edge_select, edge_select)


# ---------------------------------------------------------------------------
# NSGA-II optimization
# ---------------------------------------------------------------------------

class TestOptimizeSecondaryNetwork:
    def test_returns_result(self, simple_zone):
        result = optimize_secondary_network(
            zone_id="test_zone",
            building_nodes=simple_zone["buildings"],
            entry_nodes=simple_zone["entries"],
            candidate_edges=simple_zone["candidate_edges"],
            zone_design_load_mw=5.0,
            supply_temp_C=75.0,
            return_temp_C=45.0,
            population_size=20,
            n_generations=5,
            seed=42,
        )
        assert isinstance(result, SecondaryTopologyResult)
        assert result.zone_id == "test_zone"

    def test_reproducible_with_seed(self, simple_zone):
        args = dict(
            zone_id="test_zone",
            building_nodes=simple_zone["buildings"],
            entry_nodes=simple_zone["entries"],
            candidate_edges=simple_zone["candidate_edges"],
            zone_design_load_mw=5.0,
            supply_temp_C=75.0,
            return_temp_C=45.0,
            population_size=20,
            n_generations=5,
            seed=42,
        )
        r1 = optimize_secondary_network(**args)
        r2 = optimize_secondary_network(**args)
        assert r1.total_investment_CNY == r2.total_investment_CNY

    def test_empty_inputs(self):
        result = optimize_secondary_network(
            zone_id="empty",
            building_nodes=[],
            entry_nodes=[],
            candidate_edges=[],
            zone_design_load_mw=0.0,
            supply_temp_C=75.0,
            return_temp_C=45.0,
        )
        assert not result.is_feasible
        assert result.pipes == []

    def test_pipes_have_secondary_level(self, simple_zone):
        result = optimize_secondary_network(
            zone_id="test_zone",
            building_nodes=simple_zone["buildings"],
            entry_nodes=simple_zone["entries"],
            candidate_edges=simple_zone["candidate_edges"],
            zone_design_load_mw=5.0,
            supply_temp_C=75.0,
            return_temp_C=45.0,
            population_size=20,
            n_generations=5,
            seed=42,
        )
        for p in result.pipes:
            assert p.level == "secondary"
            assert p.diameter_mm is not None
            assert p.diameter_mm > 0


# ---------------------------------------------------------------------------
# Pareto sorting
# ---------------------------------------------------------------------------

class TestNonDominatedSort:
    def test_single_front(self):
        population = [
            SecondaryChromosome(
                edge_select=np.array([True]), diameter_idx=np.array([0]),
                fitness=(1.0, 2.0, 0.0),
            ),
        ]
        fronts = _non_dominated_sort(population)
        assert len(fronts) == 1
        assert fronts[0] == [0]

    def test_two_fronts(self):
        population = [
            SecondaryChromosome(
                edge_select=np.array([True]), diameter_idx=np.array([0]),
                fitness=(1.0, 1.0, 0.0),
            ),  # dominated by none
            SecondaryChromosome(
                edge_select=np.array([True]), diameter_idx=np.array([0]),
                fitness=(2.0, 2.0, 0.0),
            ),  # dominated by first
        ]
        fronts = _non_dominated_sort(population)
        assert len(fronts) == 2
        assert fronts[0] == [0]
        assert fronts[1] == [1]

    def test_empty(self):
        fronts = _non_dominated_sort([])
        assert fronts == []


class TestCrowdingDistance:
    def test_two_points_inf(self):
        population = [
            SecondaryChromosome(
                edge_select=np.array([True]), diameter_idx=np.array([0]),
                fitness=(1.0, 1.0, 0.0),
            ),
            SecondaryChromosome(
                edge_select=np.array([True]), diameter_idx=np.array([0]),
                fitness=(2.0, 2.0, 0.0),
            ),
        ]
        dists = _crowding_distance(population)
        assert dists[0] == float("inf")
        assert dists[1] == float("inf")


# ---------------------------------------------------------------------------
# PipeDef level field (contracts/scenario.py)
# ---------------------------------------------------------------------------

class TestPipeDefLevel:
    def test_default_primary(self):
        p = PipeDef(**{"from": "a", "to": "b", "length_m": 100})
        assert p.level == "primary"

    def test_explicit_secondary(self):
        p = PipeDef(**{"from": "a", "to": "b", "length_m": 100, "level": "secondary"})
        assert p.level == "secondary"
