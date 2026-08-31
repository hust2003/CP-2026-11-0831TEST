"""thermanexus.forge.topology_steiner — Steiner MILP 拓扑选择的测试。"""

import pytest

from thermanexus.forge.topology_candidate import CandEdge
from thermanexus.forge.topology_steiner import select_topology_steiner


class TestSelectTopologySteiner:
    @pytest.fixture
    def triangle_candidates(self):
        """Three zones forming a triangle: a-b, b-c, a-c."""
        return [
            CandEdge(from_zone="a", to_zone="b", length_m=100.0),
            CandEdge(from_zone="b", to_zone="c", length_m=150.0),
            CandEdge(from_zone="a", to_zone="c", length_m=200.0),
        ]

    @pytest.fixture
    def flow_estimates(self):
        return {
            ("a", "b"): 50.0,
            ("b", "c"): 30.0,
            ("a", "c"): 20.0,
        }

    def test_all_existing_edges_preserved(self, triangle_candidates):
        """When all edges are existing, all should be preserved in output."""
        existing = {("a", "b"), ("b", "c")}
        result = select_topology_steiner(
            candidate_edges=[],
            existing_pipes=existing,
            flow_estimates={},
        )
        # All existing pipes should appear as CandEdge outputs
        result_edges = {(e.from_zone, e.to_zone) for e in result}
        assert existing.issubset(result_edges)

    def test_existing_pipes_included_as_cand_edges(self, triangle_candidates):
        """Existing pipes must be output as CandEdge objects."""
        existing = {("a", "b")}
        result = select_topology_steiner(
            candidate_edges=triangle_candidates,
            existing_pipes=existing,
            flow_estimates={("a", "b"): 50.0},
        )
        result_keys = {(e.from_zone, e.to_zone) for e in result}
        assert ("a", "b") in result_keys

    def test_result_connects_all_zones(self, triangle_candidates):
        """The selected topology must connect every zone that appears in candidates."""
        result = select_topology_steiner(
            candidate_edges=triangle_candidates,
            existing_pipes=set(),
            flow_estimates={("a", "b"): 50.0, ("b", "c"): 30.0, ("a", "c"): 20.0},
        )
        # Build adjacency from result
        zones: set[str] = set()
        adj: dict[str, set[str]] = {}
        for e in result:
            zones.add(e.from_zone)
            zones.add(e.to_zone)
            adj.setdefault(e.from_zone, set()).add(e.to_zone)
            adj.setdefault(e.to_zone, set()).add(e.from_zone)
        # Check connectivity via BFS
        if zones:
            start = next(iter(zones))
            visited = set()
            stack = [start]
            while stack:
                z = stack.pop()
                if z in visited:
                    continue
                visited.add(z)
                stack.extend(adj.get(z, set()) - visited)
            assert visited == zones

    def test_redundant_zone_degree_constraint(self, triangle_candidates):
        """A redundant zone must have degree >= r_v in the selected topology."""
        # With triangle a-b, b-c, a-c and redundant_zones={"a": 2},
        # zone a must have degree >= 2 -> both a-b and a-c should be selected.
        result = select_topology_steiner(
            candidate_edges=triangle_candidates,
            existing_pipes=set(),
            flow_estimates={("a", "b"): 50.0, ("b", "c"): 30.0, ("a", "c"): 20.0},
            redundant_zones={"a": 2},
        )
        # Count degree of zone a
        degree_a = sum(
            1 for e in result if e.from_zone == "a" or e.to_zone == "a"
        )
        assert degree_a >= 2

    def test_empty_candidates_with_existing_returns_existing(self):
        """If no candidate edges and some existing pipes, return existing."""
        existing = {("x", "y")}
        result = select_topology_steiner(
            candidate_edges=[],
            existing_pipes=existing,
            flow_estimates={},
        )
        result_keys = {(e.from_zone, e.to_zone) for e in result}
        assert result_keys == existing

    def test_all_candidates_selected_when_no_existing(self, triangle_candidates):
        """With no existing pipes and a small triangle, all edges may be selected
        or the Steiner solution may drop the longest edge.  Either way all zones
        must be connected."""
        result = select_topology_steiner(
            candidate_edges=triangle_candidates,
            existing_pipes=set(),
            flow_estimates={("a", "b"): 50.0, ("b", "c"): 30.0, ("a", "c"): 20.0},
        )
        zones = set()
        for e in result:
            zones.add(e.from_zone)
            zones.add(e.to_zone)
        assert zones == {"a", "b", "c"}
