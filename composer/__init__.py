"""Composer — physical-world data pre-processing pipeline for ThermaNexus.

Generates building stock, road networks, weather profiles, and energy price
data from external sources (OSM, weather stations, statistical yearbooks).
Runs once per city and writes output files consumed by thermanexus/forge and
thermanexus/data.

Version 0.1.0 — Phase 0: schema foundation.
"""

from composer.building_factory import (
    assign_building_types_from_raster,
    generate_buildings,
)
from composer.connector import connect_buildings_to_roads
from composer.gba_reader import read_buildings as read_gba_buildings
from composer.gpkg_writer import write_spatial
from composer.matrix_writer import write_matrices
from composer.meta_writer import write_meta
from composer.osm_reader import read_city
from composer.pipeline import compose_city, is_city_composed, rebuild_cities_json
from composer.validation import validate, validate_connector, validate_weather
from composer.weather_mapper import find_station
from composer.zone_partition import (
    aggregate_stations_to_zones,
    aggregate_zones_to_super_zones,
    generate_pipe_candidates,
    grid_downsample,
    merge_small_stations,
    merge_small_zones,
    partition_stations,
    partition_with_anchors,
    partition_zones,
    recommended_max_stations,
    zone_centroids,
)

__all__ = [
    "aggregate_stations_to_zones",
    "aggregate_zones_to_super_zones",
    "assign_building_types_from_raster",
    "compose_city",
    "connect_buildings_to_roads",
    "is_city_composed",
    "rebuild_cities_json",
    "find_station",
    "generate_buildings",
    "generate_pipe_candidates",
    "grid_downsample",
    "merge_small_stations",
    "merge_small_zones",
    "partition_stations",
    "partition_with_anchors",
    "partition_zones",
    "read_city",
    "read_gba_buildings",
    "recommended_max_stations",
    "validate",
    "validate_connector",
    "validate_weather",
    "write_matrices",
    "write_meta",
    "write_spatial",
    "zone_centroids",
]
__version__ = "0.1.0"
