"""Tests for composer/validation.py — post-generation sanity checks."""

from __future__ import annotations

import geopandas as gpd
from shapely.geometry import Point

from composer.types import Demographics
from composer.validation import validate, validate_connector


def _make_demand_node_gdf(
    n: int = 3,
    *,
    zone_id: int = 0,
    do_dup: bool = False,
) -> gpd.GeoDataFrame:
    """Create a minimal demand nodes GeoDataFrame for testing."""
    records = []
    for i in range(n):
        records.append({
            "node_id": i if not do_dup or i == 0 else 0,  # all dup → same id
            "zone_id": zone_id,
            "road_segment_id": 0,
            "fraction_along": 0.5,
            "total_heat_load_kw": 100.0,
            "total_floor_area_m2": 500.0,
            "centroid_lon": 108.0 + i * 0.001,
            "centroid_lat": 34.0 + i * 0.001,
        })
    return gpd.GeoDataFrame(
        records,
        geometry=[Point(r["centroid_lon"], r["centroid_lat"]) for r in records],
        crs="EPSG:4326",
    )


def _make_branch_pipe_gdf(
    n: int = 3,
    *,
    do_dup: bool = False,
) -> gpd.GeoDataFrame:
    """Create a minimal branch pipes GeoDataFrame for testing."""
    records = []
    for i in range(n):
        records.append({
            "pipe_id": i if not do_dup or i == 2 else 0,
            "zone_id": 0,
            "from_node_id": -1,
            "to_node_id": i,
            "length_m": 50.0,
        })
    return gpd.GeoDataFrame(
        records,
        geometry=[Point(108.0, 34.0) for _ in range(n)],
        crs="EPSG:4326",
    )


class TestValidateConnector:
    def test_valid_connector(self):
        """Normal connector output → empty warnings."""
        nodes = _make_demand_node_gdf(3)
        pipes = _make_branch_pipe_gdf(3)
        warnings = validate_connector(nodes, pipes, zones=3)
        assert len(warnings) == 0

    def test_empty_demand_nodes(self):
        """None demand nodes → warning."""
        warnings = validate_connector(None, _make_branch_pipe_gdf(3), zones=3)
        assert any("no demand nodes" in w.lower() for w in warnings)

    def test_bad_zone_id(self):
        """Zone ID >= zones → warning."""
        nodes = _make_demand_node_gdf(3, zone_id=5)
        warnings = validate_connector(nodes, _make_branch_pipe_gdf(3), zones=3)
        assert any("zone_id" in w.lower() for w in warnings)

    def test_duplicate_node_id(self):
        """Duplicate node_id → warning."""
        nodes = _make_demand_node_gdf(3, do_dup=True)
        pipes = _make_branch_pipe_gdf(3)
        warnings = validate_connector(nodes, pipes, zones=3)
        assert any("duplicate" in w.lower() for w in warnings)

    def test_duplicate_pipe_id(self):
        """Duplicate pipe_id → warning."""
        nodes = _make_demand_node_gdf(3)
        pipes = _make_branch_pipe_gdf(3, do_dup=True)
        warnings = validate_connector(nodes, pipes, zones=3)
        assert any("duplicate" in w.lower() for w in warnings)


# ============================================================================
# validate() — per-building thermal parameter checks (2026-08-10 spec)
# ============================================================================


def _make_buildings_gdf(**overrides: object) -> gpd.GeoDataFrame:
    """Minimal buildings GeoDataFrame for :func:`validate`.

    Includes the base columns the existing checks need plus the 2026-08-10
    thermal parameters; caller may override any column value list.
    """
    base: dict[str, object] = {
        "building_id": [0],
        "building_type": ["residential"],
        "is_heated": [True],
        "floor_area_m2": [1000.0],
        "n_floors": [3],
        "era": ["2001-2015"],
        "U_wall_W_per_m2K": [0.45],
        "tn_C": [20.0],
        "thermal_mass_kJ_per_m2K": [100.0],
        "internal_gains_W_per_m2": [4.0],
        "ventilation_ratio": [0.0],
        "schedule_type": ["residential_24h"],
        "schedule_seed": [12345],
        "existing_or_planned": ["existing"],
        "connection_type": ["direct"],
        "terminal_type": ["radiator"],
        "dhw_unit_L_per_person_day": [60.0],
        "indoor_pressure_drop_kPa": [20.0],
        "radiator_exp_b": [0.3],
        "persons": [30],
    }
    base.update(overrides)
    return gpd.GeoDataFrame(
        base,
        geometry=gpd.points_from_xy([108.9], [34.2]),
        crs="EPSG:4326",
    )


class TestValidateThermalParams:
    def test_bad_ranges_rejected(self):
        """越界数值 / 非法枚举 / 非法 persons / 非法 seed → 逐项报错。"""
        bad = _make_buildings_gdf(
            tn_C=[9.0],                        # < 16 越界
            thermal_mass_kJ_per_m2K=[500.0],   # > 250 越界
            ventilation_ratio=[0.9],           # > 0.6 越界
            schedule_type=["bogus"],           # 枚举非法
            existing_or_planned=["future"],    # 枚举非法
            persons=[0],                       # < 1
            schedule_seed=[-5],                # < 0
        )
        warnings = validate(bad, Demographics(city="test", province="test"))
        assert any("tn_C" in w for w in warnings)
        assert any("thermal_mass_kJ_per_m2K" in w for w in warnings)
        assert any("ventilation_ratio" in w for w in warnings)
        assert any("schedule_type" in w for w in warnings)
        assert any("existing_or_planned" in w for w in warnings)
        assert any("persons" in w for w in warnings)
        assert any("schedule_seed" in w for w in warnings)

    def test_valid_params_pass(self):
        """合法值 → 新参数校验零告警（既有 era 空桶告警与单行夹具无关，不参与断言）。"""
        good = _make_buildings_gdf()
        warnings = validate(good, Demographics(city="test", province="test"))
        assert not any("越界" in w or "非法" in w for w in warnings)

    def test_old_gpkg_without_new_columns_passes(self):
        """旧城市 gpkg 无新列 → 新参数校验静默跳过，无新参数告警。"""
        old = gpd.GeoDataFrame(
            {
                "building_id": [0],
                "building_type": ["residential"],
                "is_heated": [True],
                "floor_area_m2": [1000.0],
                "n_floors": [3],
                "era": ["2001-2015"],
                "U_wall_W_per_m2K": [0.45],
            },
            geometry=gpd.points_from_xy([108.9], [34.2]),
            crs="EPSG:4326",
        )
        warnings = validate(old, Demographics(city="test", province="test"))
        assert not any("越界" in w or "非法" in w for w in warnings)

    def test_nan_values_skipped(self):
        """空值（NaN）→ 跳过不报错。"""
        with_nan = _make_buildings_gdf(tn_C=[float("nan")], persons=[float("nan")])
        warnings = validate(with_nan, Demographics(city="test", province="test"))
        assert not any("tn_C" in w for w in warnings)
        assert not any("persons" in w for w in warnings)
