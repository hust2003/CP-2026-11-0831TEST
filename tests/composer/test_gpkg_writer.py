"""gpkg 输出列集测试（2026-08-10 spec）。"""
import geopandas as gpd

from composer.gpkg_writer import write_spatial


def _mk_buildings() -> gpd.GeoDataFrame:
    n = 2
    return gpd.GeoDataFrame(
        {
            "building_id": list(range(n)),
            "building_type": ["residential"] * n,
            "era": ["2001-2015"] * n,
            "climate_zone": ["2"] * n,
            "terminal_type": ["radiator"] * n,
            "design_supply_return_C": ["85/60"] * n,
            "schedule_seed": [42, 43],
            "U_wall_W_per_m2K": [0.5] * n,
            "U_roof_W_per_m2K": [0.4] * n,
            "SHGC": [0.5] * n,
            "ACH": [0.6] * n,
            "floor_area_m2": [1000.0] * n,
            "zone_id": [0, 1],
            "is_heated": [True] * n,
        },
        geometry=gpd.points_from_xy([108.9, 108.91], [34.2, 34.21]),
        crs="EPSG:4326",
    )


def _mk_roads() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {"highway": ["residential"]},
        geometry=gpd.points_from_xy([108.9], [34.2]),
        crs="EPSG:4326",
    )


def _mk_landuse() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {"landuse": ["residential"]},
        geometry=gpd.points_from_xy([108.9], [34.2]),
        crs="EPSG:4326",
    )


def test_write_spatial_includes_thermal_columns(tmp_path):
    gpkg = write_spatial(
        str(tmp_path), "test_city", _mk_buildings(), _mk_roads(), _mk_landuse(),
    )
    import pyogrio
    df = pyogrio.read_dataframe(gpkg, layer="buildings")
    assert "terminal_type" in df.columns
    assert "U_roof_W_per_m2K" in df.columns
    assert "schedule_seed" in df.columns
    assert "building_type" in df.columns      # 修复：类型列落盘
    assert "era" in df.columns                # 修复：年代列落盘
    assert "climate_zone" in df.columns       # 修复：气候区列落盘
