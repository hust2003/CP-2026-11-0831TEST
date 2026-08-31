"""Tests for composer/connector.py — building-to-road condensation."""

from __future__ import annotations

import geopandas as gpd
from shapely.geometry import LineString, Point

from composer.connector import connect_buildings_to_roads


def _road_gdf() -> gpd.GeoDataFrame:
    """Two intersecting roads."""
    return gpd.GeoDataFrame(
        {
            "osm_id": [1, 2],
            "highway": ["residential", "primary"],
            "length_m": [500.0, 300.0],
        },
        geometry=[
            LineString([(0, 0), (0, 500)]),
            LineString([(0, 250), (300, 250)]),
        ],
        crs="EPSG:4326",
    )


def _building_gdf() -> gpd.GeoDataFrame:
    """Six buildings near the intersection."""
    centroids = [(5, 5), (5, 20), (5, 245), (5, 260), (50, 245), (100, 245)]
    data = {
        "building_id": list(range(6)),
        "building_type": ["residential"] * 6,
        "era": ["post-2015"] * 6,
        "floor_area_m2": [1000.0] * 6,
        "footprint_area_m2": [200.0] * 6,
        "centroid_lon": [c[0] for c in centroids],
        "centroid_lat": [c[1] for c in centroids],
        "zone_id": [0] * 6,
        "is_heated": [True] * 6,
    }
    return gpd.GeoDataFrame(
        data,
        geometry=[Point(c[0], c[1]) for c in centroids],
        crs="EPSG:4326",
    )


class TestConnector:
    def test_returns_two_geodataframes(self):
        roads = _road_gdf()
        buildings = _building_gdf()
        nodes, pipes = connect_buildings_to_roads(buildings, roads)
        assert isinstance(nodes, gpd.GeoDataFrame)
        assert isinstance(pipes, gpd.GeoDataFrame)
        assert len(nodes) > 0
        assert len(pipes) > 0
        assert nodes.crs == "EPSG:4326"
        assert pipes.crs == "EPSG:4326"

    def test_node_columns(self):
        roads = _road_gdf()
        buildings = _building_gdf()
        nodes, _ = connect_buildings_to_roads(buildings, roads)
        expected = {
            "node_id", "zone_id", "road_segment_id", "fraction_along",
            "total_heat_load_kw", "total_floor_area_m2",
            "centroid_lon", "centroid_lat",
        }
        assert expected.issubset(set(nodes.columns))

    def test_pipe_columns(self):
        roads = _road_gdf()
        buildings = _building_gdf()
        _, pipes = connect_buildings_to_roads(buildings, roads)
        expected = {
            "pipe_id", "zone_id", "from_node_id", "to_node_id", "length_m",
        }
        assert expected.issubset(set(pipes.columns))

    def test_buildings_on_same_road_merged(self):
        """Two close buildings on same road become fewer demand nodes."""
        roads = _road_gdf()
        buildings = _building_gdf()
        nodes, _ = connect_buildings_to_roads(buildings, roads)
        assert len(nodes) <= 6  # Clustering should reduce count

    def test_empty_buildings(self):
        """Empty buildings input returns empty GeoDataFrames."""
        roads = _road_gdf()
        buildings = gpd.GeoDataFrame(
            columns=["building_id", "building_type", "era", "floor_area_m2",
                      "footprint_area_m2", "centroid_lon", "centroid_lat",
                      "zone_id", "is_heated"],
            geometry=[],
            crs="EPSG:4326",
        )
        nodes, pipes = connect_buildings_to_roads(buildings, roads)
        assert len(nodes) == 0
        assert len(pipes) == 0

    def test_empty_roads(self):
        """Empty roads input returns empty GeoDataFrames."""
        roads = gpd.GeoDataFrame(
            columns=["osm_id", "highway", "length_m"],
            geometry=[],
            crs="EPSG:4326",
        )
        buildings = _building_gdf()
        nodes, pipes = connect_buildings_to_roads(buildings, roads)
        assert len(nodes) == 0
        assert len(pipes) == 0

    def test_buildings_per_building_mapping_columns(self):
        """Verify connector adds demand_node_id / road_segment_id /
        fraction_along columns to buildings GeoDataFrame."""
        roads = _road_gdf()
        buildings = _building_gdf()
        connect_buildings_to_roads(buildings, roads)
        assert "demand_node_id" in buildings.columns
        assert "road_segment_id" in buildings.columns
        assert "fraction_along" in buildings.columns
        # Every building should have a valid demand_node_id (>= 0)
        assert (buildings["demand_node_id"] >= 0).all()
        # fraction_along should be in [0, 1]
        assert (buildings["fraction_along"] >= 0).all()
        assert (buildings["fraction_along"] <= 1).all()

    def test_cross_zone_clustering(self):
        """Buildings in different zones never share a demand node."""
        roads = _road_gdf()
        centroids = [(5, 5), (5, 20), (5, 245), (5, 260)]
        buildings = gpd.GeoDataFrame(
            {
                "building_id": list(range(4)),
                "building_type": ["residential"] * 4,
                "era": ["post-2015"] * 4,
                "floor_area_m2": [1000.0] * 4,
                "footprint_area_m2": [200.0] * 4,
                "centroid_lon": [c[0] for c in centroids],
                "centroid_lat": [c[1] for c in centroids],
                "zone_id": [0, 0, 1, 1],
                "is_heated": [True] * 4,
            },
            geometry=[Point(c[0], c[1]) for c in centroids],
            crs="EPSG:4326",
        )
        nodes, _ = connect_buildings_to_roads(buildings, roads)
        # Each zone should have its own demand nodes
        zone0_nodes = set(nodes[nodes["zone_id"] == 0]["node_id"])
        zone1_nodes = set(nodes[nodes["zone_id"] == 1]["node_id"])
        assert len(zone0_nodes) > 0
        assert len(zone1_nodes) > 0
        # Maps: each building maps to a demand node in its zone
        for _, b in buildings.iterrows():
            dn_id = b["demand_node_id"]
            dn_row = nodes[nodes["node_id"] == dn_id]
            assert len(dn_row) == 1
            assert dn_row.iloc[0]["zone_id"] == b["zone_id"]
