"""building_factory 逐栋热工参数生成测试（Task 3 先验表结构）。"""
from composer.constants import (
    AREA_PER_PERSON_M2,
    DHW_UNIT_RANGES_L_PER_PERSON_DAY,
    ERA_TO_ENERGY_LEVEL,
    QF_BY_TYPE_W_PER_M2,
    SCHEDULE_TYPE_BY_BUILDING_TYPE,
    TERMINAL_DEFAULTS,
)


def test_qf_table_has_all_types_and_levels():
    for btype in ("residential", "commercial", "industrial", "public"):
        assert btype in QF_BY_TYPE_W_PER_M2
        for level in ("no_retrofit", "step2", "step3"):
            assert level in QF_BY_TYPE_W_PER_M2[btype]


def test_era_to_energy_level_mapping():
    assert ERA_TO_ENERGY_LEVEL["pre-1980"] == "no_retrofit"
    assert ERA_TO_ENERGY_LEVEL["1980-2000"] == "step2"
    assert ERA_TO_ENERGY_LEVEL["2001-2015"] == "step3"
    assert ERA_TO_ENERGY_LEVEL["post-2015"] == "step3"


def test_schedule_mapping_covers_all_types():
    for btype in ("residential", "commercial", "industrial", "public"):
        assert btype in SCHEDULE_TYPE_BY_BUILDING_TYPE


def test_terminal_defaults_structure():
    for _term, cfg in TERMINAL_DEFAULTS.items():
        assert "supply_return_C" in cfg and "b" in cfg and "radiant_reduction" in cfg


def test_dhw_ranges_cover_types():
    for btype in ("residential", "commercial", "industrial", "public"):
        assert btype in DHW_UNIT_RANGES_L_PER_PERSON_DAY


def test_area_per_person_positive():
    for btype in ("residential", "commercial", "industrial", "public"):
        assert AREA_PER_PERSON_M2[btype] > 0.0


def test_generate_buildings_has_new_columns(monkeypatch):
    """真实小样本走 generate_buildings：新列齐全、值域合理。"""
    import geopandas as gpd
    import numpy as np
    from shapely.geometry import Polygon

    from composer.building_factory import generate_buildings
    from composer.demography import extract_demographics

    poly = Polygon([(108.9, 34.2), (108.91, 34.2), (108.91, 34.21), (108.9, 34.21)])
    gdf = gpd.GeoDataFrame(
        {"osm_id": [1], "centroid_lon": [108.905], "centroid_lat": [34.205],
         "footprint_area_m2": [250.0], "geometry": [poly]}, crs="EPSG:4326")
    landuse = gpd.GeoDataFrame({"landuse": ["residential"],
                                "geometry": [poly.buffer(0.01)]}, crs="EPSG:4326")
    demog = extract_demographics("西安")
    rng = np.random.default_rng(42)
    out = generate_buildings(gdf, landuse, demog, "2", rng)

    new_cols = [
        "terminal_type", "design_supply_return_C", "radiator_exp_b", "system_layout",
        "radiant_reduction", "tn_C", "tn_range_C", "thermal_mass_kJ_per_m2K",
        "internal_gains_W_per_m2", "ventilation_ratio", "has_dhw", "persons",
        "dhw_unit_L_per_person_day", "dhw_storage", "schedule_type", "schedule_seed",
        "connection_type", "indoor_pressure_drop_kPa", "design_flow_t_per_h",
        "existing_or_planned", "metering_and_thermostat",
    ]
    for col in new_cols:
        assert col in out.columns, f"missing column: {col}"

    row = out.iloc[0]
    assert 16.0 <= row["tn_C"] <= 24.0
    assert row["persons"] >= 1
    assert row["schedule_seed"] is not None
    assert row["existing_or_planned"] in ("existing", "planned")


def test_thermal_mass_range():
    """thermal_mass 落在物理合理区间（住宅 80~150 kJ/m²K 量级）。"""
    import geopandas as gpd
    import numpy as np
    from shapely.geometry import Polygon

    from composer.building_factory import generate_buildings
    from composer.demography import extract_demographics

    poly = Polygon([(108.9, 34.2), (108.91, 34.2), (108.91, 34.21), (108.9, 34.21)])
    gdf = gpd.GeoDataFrame(
        {"osm_id": [1, 2], "centroid_lon": [108.905, 108.906],
         "centroid_lat": [34.205, 34.206], "footprint_area_m2": [250.0, 300.0],
         "geometry": [poly, poly]}, crs="EPSG:4326")
    landuse = gpd.GeoDataFrame({"landuse": ["residential"],
                                "geometry": [poly.buffer(0.01)]}, crs="EPSG:4326")
    out = generate_buildings(gdf, landuse, extract_demographics("西安"), "2",
                             np.random.default_rng(7))
    vals = out["thermal_mass_kJ_per_m2K"].to_numpy(dtype=float)
    assert np.all(vals >= 30.0) and np.all(vals <= 250.0)


def test_industrial_dhw_semantics():
    """工业建筑 has_dhw=False、dhw_unit=0、dhw_storage=False。"""
    import geopandas as gpd
    import numpy as np
    from shapely.geometry import Polygon

    from composer.building_factory import generate_buildings
    from composer.demography import extract_demographics

    poly = Polygon([(108.9, 34.2), (108.91, 34.2), (108.91, 34.21), (108.9, 34.21)])
    gdf = gpd.GeoDataFrame(
        {"osm_id": [1, 2], "centroid_lon": [108.905, 108.906],
         "centroid_lat": [34.205, 34.206], "footprint_area_m2": [250.0, 300.0],
         "geometry": [poly, poly]}, crs="EPSG:4326")
    landuse = gpd.GeoDataFrame({"landuse": [], "geometry": []}, crs="EPSG:4326")
    out = generate_buildings(
        gdf, landuse, extract_demographics("西安"), "2", np.random.default_rng(3),
        using_gba=True, pre_sampled_types=["industrial", "industrial"],
    )
    assert not out["has_dhw"].any()
    assert (out["dhw_unit_L_per_person_day"] == 0.0).all()
    assert not out["dhw_storage"].any()


def test_schedule_seed_deterministic():
    """同 seed 两次运行逐列相同（seed 架构核心性质）。"""
    import geopandas as gpd
    import numpy as np
    from shapely.geometry import Polygon

    from composer.building_factory import generate_buildings
    from composer.demography import extract_demographics

    poly = Polygon([(108.9, 34.2), (108.91, 34.2), (108.91, 34.21), (108.9, 34.21)])
    types = ["residential", "commercial", "industrial", "public"] * 2
    n = len(types)
    gdf = gpd.GeoDataFrame(
        {"osm_id": list(range(n)),
         "centroid_lon": [108.9 + 1e-4 * i for i in range(n)],
         "centroid_lat": [34.2 + 1e-4 * i for i in range(n)],
         "footprint_area_m2": [250.0 + 50.0 * i for i in range(n)],
         "geometry": [poly] * n}, crs="EPSG:4326")
    landuse = gpd.GeoDataFrame({"landuse": [], "geometry": []}, crs="EPSG:4326")
    demog = extract_demographics("西安")
    out1 = generate_buildings(gdf, landuse, demog, "2", np.random.default_rng(42),
                              using_gba=True, pre_sampled_types=types)
    out2 = generate_buildings(gdf, landuse, demog, "2", np.random.default_rng(42),
                              using_gba=True, pre_sampled_types=types)
    assert out1.to_dict("list") == out2.to_dict("list")


def test_design_flow_positive_and_vent_range():
    """design_flow > 0；ventilation_ratio ∈ {0}∪[0.3,0.5]。"""
    import geopandas as gpd
    import numpy as np
    from shapely.geometry import Polygon

    from composer.building_factory import generate_buildings
    from composer.demography import extract_demographics

    poly = Polygon([(108.9, 34.2), (108.91, 34.2), (108.91, 34.21), (108.9, 34.21)])
    types = ["residential", "commercial", "public", "industrial"]
    gdf = gpd.GeoDataFrame(
        {"osm_id": list(range(4)), "centroid_lon": [108.905, 108.906, 108.907, 108.908],
         "centroid_lat": [34.205, 34.206, 34.207, 34.208],
         "footprint_area_m2": [250.0, 300.0, 200.0, 400.0],
         "geometry": [poly] * 4}, crs="EPSG:4326")
    landuse = gpd.GeoDataFrame({"landuse": [], "geometry": []}, crs="EPSG:4326")
    out = generate_buildings(gdf, landuse, extract_demographics("西安"), "2",
                             np.random.default_rng(11), using_gba=True,
                             pre_sampled_types=types)
    assert (out["design_flow_t_per_h"] > 0.0).all()
    vent = out["ventilation_ratio"]
    assert ((vent == 0.0) | ((vent >= 0.3) & (vent <= 0.5))).all()


def test_gba_columns_preserved_when_input_has_gba_cols():
    """输入含 gba_id/height_m/height_var 列时保留；无这些列时不产生 gba_id。"""
    import geopandas as gpd
    import numpy as np
    from shapely.geometry import Polygon

    from composer.building_factory import generate_buildings
    from composer.demography import extract_demographics

    poly = Polygon([(108.9, 34.2), (108.91, 34.2), (108.91, 34.21), (108.9, 34.21)])
    with_cols = gpd.GeoDataFrame(
        {"gba_id": ["gba-1", "gba-2"], "height_m": [18.0, 9.5], "height_var": [0.1, 0.2],
         "n_floors": [6, 3], "osm_id": [1, 2],
         "centroid_lon": [108.905, 108.906], "centroid_lat": [34.205, 34.206],
         "footprint_area_m2": [250.0, 300.0], "geometry": [poly, poly]},
        crs="EPSG:4326")
    landuse = gpd.GeoDataFrame({"landuse": [], "geometry": []}, crs="EPSG:4326")
    out = generate_buildings(with_cols, landuse, extract_demographics("西安"), "2",
                             np.random.default_rng(5), using_gba=True)
    assert "gba_id" in out.columns
    assert "height_m" in out.columns
    assert "height_var" in out.columns
    assert out["gba_id"].tolist() == ["gba-1", "gba-2"]

    without_cols = with_cols.drop(columns=["gba_id", "height_m", "height_var"])
    out2 = generate_buildings(without_cols, landuse, extract_demographics("西安"), "2",
                              np.random.default_rng(5), using_gba=True)
    assert "gba_id" not in out2.columns


def test_empty_input_returns_empty_gdf():
    """空 buildings + 空 landuse → generate_buildings 返回空结果不抛异常。"""
    import geopandas as gpd
    import numpy as np

    from composer.building_factory import generate_buildings
    from composer.demography import extract_demographics

    empty_b = gpd.GeoDataFrame(
        {"osm_id": [], "centroid_lon": [], "centroid_lat": [],
         "footprint_area_m2": [], "geometry": []}, crs="EPSG:4326")
    empty_lu = gpd.GeoDataFrame({"landuse": [], "geometry": []}, crs="EPSG:4326")
    out = generate_buildings(empty_b, empty_lu, extract_demographics("西安"), "2",
                             np.random.default_rng(1))
    assert len(out) == 0
