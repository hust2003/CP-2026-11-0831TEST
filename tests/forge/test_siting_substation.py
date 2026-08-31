"""thermanexus.forge.siting_substation — MST 子站选址的测试。"""

import pytest

from thermanexus.forge.siting_substation import (
    RootCandidate,
    suggest_substation_location,
)


class TestRootCandidate:
    def test_creation(self):
        rc = RootCandidate(
            building_id="b01",
            total_pipe_length_m=1500.0,
            annualized_cost_CNY=12000.0,
        )
        assert rc.building_id == "b01"
        assert rc.total_pipe_length_m == 1500.0
        assert rc.annualized_cost_CNY == 12000.0

    def test_rank_ordering(self):
        """Candidates should be comparable by total_pipe_length_m for ranking."""
        a = RootCandidate("a", 1000.0, 8000.0)
        b = RootCandidate("b", 1200.0, 9600.0)
        c = RootCandidate("c", 900.0, 7200.0)
        ranked = sorted([a, b, c], key=lambda x: x.total_pipe_length_m)
        assert ranked[0].building_id == "c"
        assert ranked[1].building_id == "a"
        assert ranked[2].building_id == "b"


class TestSuggestSubstationLocation:
    @pytest.fixture
    def building_clusters(self):
        """Three clusters of 3 buildings each in a line."""
        return [
            {"id": "b1", "x": 0.0, "y": 0.0, "name": "cluster_a"},
            {"id": "b2", "x": 10.0, "y": 0.0, "name": "cluster_a"},
            {"id": "b3", "x": 30.0, "y": 0.0, "name": "cluster_b"},
            {"id": "b4", "x": 40.0, "y": 0.0, "name": "cluster_b"},
            {"id": "b5", "x": 60.0, "y": 0.0, "name": "cluster_c"},
            {"id": "b6", "x": 70.0, "y": 0.0, "name": "cluster_c"},
        ]

    def test_returns_top_3_or_fewer(self, building_clusters):
        result = suggest_substation_location(
            clusters=building_clusters,
            candidates=[b["id"] for b in building_clusters],
        )
        assert 1 <= len(result) <= 3

    def test_root_is_in_candidates(self, building_clusters):
        cand_ids = [b["id"] for b in building_clusters[:4]]  # only first 4
        result = suggest_substation_location(
            clusters=building_clusters,
            candidates=cand_ids,
        )
        for rc in result:
            assert rc.building_id in cand_ids

    def test_mst_min_edge_sum_is_best(self, building_clusters):
        """The top-ranked candidate should have the smallest MST edge sum."""
        result = suggest_substation_location(
            clusters=building_clusters,
            candidates=[b["id"] for b in building_clusters],
        )
        # Verify ordering: total_pipe_length_m should be non-decreasing
        lengths = [r.total_pipe_length_m for r in result]
        assert lengths == sorted(lengths)

    def test_explicit_candidates_all_buildings(self, building_clusters):
        """Top 3 when all buildings are candidates."""
        all_ids = [b["id"] for b in building_clusters]
        result = suggest_substation_location(
            clusters=building_clusters,
            candidates=all_ids,
        )
        assert len(result) == 3
        for rc in result:
            assert rc.building_id in all_ids, f"{rc.building_id} not in building IDs"

    def test_empty_candidates_returns_empty(self, building_clusters):
        """Empty candidate list returns empty result."""
        result = suggest_substation_location(
            clusters=building_clusters,
            candidates=[],
        )
        assert result == []
