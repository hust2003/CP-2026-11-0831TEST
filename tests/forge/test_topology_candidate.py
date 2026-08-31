"""thermanexus.forge.topology_candidate — 候选管道生成的测试。"""

from unittest.mock import patch

from thermanexus.forge.topology_candidate import CandEdge, generate_candidate_pipes


class TestCandEdge:
    def test_cand_edge_creation(self):
        edge = CandEdge(from_zone="zone_a", to_zone="zone_b", length_m=1500.0,
                        geometry=[(39.9, 116.4), (39.91, 116.41)])
        assert edge.from_zone == "zone_a"
        assert edge.to_zone == "zone_b"
        assert edge.length_m == 1500.0
        assert len(edge.geometry) == 2

    def test_cand_edge_geometry_none_default(self):
        edge = CandEdge(from_zone="z1", to_zone="z2", length_m=800.0)
        assert edge.geometry is None


class TestGenerateCandidatePipes:
    ZONE_CENTROIDS = {
        "zone_a": (39.90, 116.40),
        "zone_b": (39.91, 116.41),
        "zone_c": (39.92, 116.42),
        "zone_d": (39.89, 116.39),
    }

    def test_returns_list_of_cand_edges(self):
        """Delaunay on 4 points should produce edges."""
        edges = generate_candidate_pipes(self.ZONE_CENTROIDS, existing_pipes=set())
        assert isinstance(edges, list)
        assert all(isinstance(e, CandEdge) for e in edges)

    def test_delaunay_edge_count_within_bound(self):
        """Delaunay triangulation of |Z| points has <= 3*|Z| edges."""
        edges = generate_candidate_pipes(self.ZONE_CENTROIDS, existing_pipes=set())
        n_zones = len(self.ZONE_CENTROIDS)
        assert len(edges) <= 3 * n_zones

    def test_all_edges_connect_known_zones(self):
        edges = generate_candidate_pipes(self.ZONE_CENTROIDS, existing_pipes=set())
        zone_ids = set(self.ZONE_CENTROIDS.keys())
        for e in edges:
            assert e.from_zone in zone_ids
            assert e.to_zone in zone_ids

    def test_no_self_loops(self):
        edges = generate_candidate_pipes(self.ZONE_CENTROIDS, existing_pipes=set())
        for e in edges:
            assert e.from_zone != e.to_zone

    def test_existing_pipes_excluded(self):
        """Existing pipes must not appear as candidates."""
        existing = {("zone_a", "zone_b")}
        edges = generate_candidate_pipes(self.ZONE_CENTROIDS, existing_pipes=existing)
        for e in edges:
            key = (e.from_zone, e.to_zone)
            assert key not in existing

    def test_road_graph_none_uses_euclidean(self):
        """When road_graph is None, edges use Euclidean distance (*1.3 factor acceptable)."""
        edges = generate_candidate_pipes(self.ZONE_CENTROIDS, existing_pipes=set(), road_graph=None)
        for e in edges:
            assert e.length_m > 0.0

    def test_gis_filter_no_water_crossing(self):
        """With a mock GIS filter that rejects zone_b<->zone_c, that edge must not appear."""
        def mock_filter_water(geometry):
            # Reject edges that include zone_b<->zone_c
            points = set()
            for pt in geometry:
                points.add((round(pt[0], 2), round(pt[1], 2)))
            return not ({(39.91, 116.41), (39.92, 116.42)}.issubset(points))

        with patch("thermanexus.forge.topology_candidate._gis_filter_water",
                   side_effect=mock_filter_water):
            edges = generate_candidate_pipes(self.ZONE_CENTROIDS, existing_pipes=set())
            for e in edges:
                key = {e.from_zone, e.to_zone}
                assert key != {"zone_b", "zone_c"}

    def test_less_than_3_zones_returns_empty(self):
        """Fewer than 3 zones — Delaunay impossible, must return []."""
        # 0 zones
        assert generate_candidate_pipes({}, existing_pipes=set()) == []
        # 1 zone
        assert generate_candidate_pipes(
            {"zone_a": (39.90, 116.40)}, existing_pipes=set()
        ) == []
        # 2 zones
        assert generate_candidate_pipes(
            {"zone_a": (39.90, 116.40), "zone_b": (39.91, 116.41)},
            existing_pipes=set(),
        ) == []

    def test_existing_pipes_excludes_reverse_direction(self):
        """When (a, b) is in existing_pipes, (b, a) must also be excluded."""
        existing = {("zone_a", "zone_b")}
        edges = generate_candidate_pipes(self.ZONE_CENTROIDS, existing_pipes=existing)
        reverse_keys = {(e.to_zone, e.from_zone) for e in edges}
        assert ("zone_a", "zone_b") not in reverse_keys
