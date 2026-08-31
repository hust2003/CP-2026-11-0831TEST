"""building_factory 蓄冷生成测试（2026-08-12 spec §3.2）。

资格：building_type ∈ {commercial, public, industrial} 且
floor_area_m2 ≥ 10,000；容量 = k×峰值冷负荷×等效满负荷小时数（10h），
功率 = 容量/充冷窗口。
"""

import pytest

from composer.building_factory import _cold_storage_fields_for


def test_cold_storage_eligibility_and_sizing():
    big = {"building_type": "commercial", "floor_area_m2": 20_000.0}
    small = {"building_type": "commercial", "floor_area_m2": 5_000.0}
    res = {"building_type": "residential", "floor_area_m2": 20_000.0}
    f = _cold_storage_fields_for(big)
    assert f["cold_storage_capacity_MWh"] is not None
    assert f["cold_storage_capacity_MWh"] > 0.0
    assert f["cold_storage_power_MW"] > 0.0
    assert f["cold_storage_rte"] == 0.85
    assert _cold_storage_fields_for(small)["cold_storage_capacity_MWh"] is None
    assert _cold_storage_fields_for(res)["cold_storage_capacity_MWh"] is None


def test_cold_storage_sizing_formula():
    """容量 = k × 峰值冷负荷 × 等效满负荷小时数；功率 = 容量 / 充冷窗口（8h）。"""
    f = _cold_storage_fields_for(
        {"building_type": "commercial", "floor_area_m2": 20_000.0}
    )
    expected_cap = 0.3 * 20_000.0 * 60.0 / 1e6 * 10.0  # 3.6 MWh
    assert f["cold_storage_capacity_MWh"] == pytest.approx(expected_cap)
    assert f["cold_storage_power_MW"] == pytest.approx(expected_cap / 8.0)
    assert f["cold_storage_cop"] is None  # 电驱扩展预留


def test_cold_storage_area_threshold_boundary():
    """面积阈值 >= 10,000 锁定：恰好 10,000 m² 有蓄冷，9,999.99 m² 无。"""
    at_threshold = _cold_storage_fields_for(
        {"building_type": "commercial", "floor_area_m2": 10_000.0}
    )
    just_below = _cold_storage_fields_for(
        {"building_type": "commercial", "floor_area_m2": 9_999.99}
    )
    assert at_threshold["cold_storage_capacity_MWh"] is not None
    assert at_threshold["cold_storage_capacity_MWh"] > 0.0
    assert just_below["cold_storage_capacity_MWh"] is None


def test_cold_storage_industrial_public_eligible():
    """industrial（数据中心归此，内热最高）与 public 同样资格。"""
    ind = _cold_storage_fields_for(
        {"building_type": "industrial", "floor_area_m2": 20_000.0}
    )
    pub = _cold_storage_fields_for(
        {"building_type": "public", "floor_area_m2": 12_000.0}
    )
    assert ind["cold_storage_capacity_MWh"] is not None
    assert ind["cold_storage_capacity_MWh"] > pub["cold_storage_capacity_MWh"]
    assert pub["cold_storage_capacity_MWh"] is not None


def test_generate_buildings_cold_storage_columns():
    """Step 6 产出 4 列：资格建筑有值、无资格建筑 None。"""
    import geopandas as gpd
    import numpy as np
    import pandas as pd
    from shapely.geometry import Polygon

    from composer.building_factory import generate_buildings
    from composer.demography import extract_demographics

    poly = Polygon([(108.9, 34.2), (108.91, 34.2), (108.91, 34.21), (108.9, 34.21)])
    # floor_area = footprint × n_floors × 0.8：商业 500×40×0.8=16000 ≥ 阈值；
    # 住宅 200×5×0.8=800 < 阈值
    gdf = gpd.GeoDataFrame(
        {"osm_id": [1, 2], "centroid_lon": [108.905, 108.906],
         "centroid_lat": [34.205, 34.206], "footprint_area_m2": [500.0, 200.0],
         "n_floors": [40, 5], "geometry": [poly, poly]}, crs="EPSG:4326")
    landuse = gpd.GeoDataFrame({"landuse": [], "geometry": []}, crs="EPSG:4326")
    out = generate_buildings(
        gdf, landuse, extract_demographics("西安"), "2", np.random.default_rng(9),
        using_gba=True, pre_sampled_types=["commercial", "residential"],
    )
    for col in ("cold_storage_capacity_MWh", "cold_storage_power_MW",
                "cold_storage_rte", "cold_storage_cop"):
        assert col in out.columns, f"missing column: {col}"

    eligible = out.iloc[0]
    assert eligible["cold_storage_capacity_MWh"] == pytest.approx(
        0.3 * 16_000.0 * 60.0 / 1e6 * 10.0, abs=0.001
    )
    assert eligible["cold_storage_power_MW"] == pytest.approx(
        eligible["cold_storage_capacity_MWh"] / 8.0, abs=0.001
    )
    assert eligible["cold_storage_rte"] == 0.85
    assert pd.isna(eligible["cold_storage_cop"])  # None（电驱扩展预留）

    # 无资格建筑：混合列 None 被 pandas 转 float NaN（gpkg NULL → bridge NaN
    # → BuildingSpec None，None 语义端到端一致）；全 None 列保持 object None。
    ineligible = out.iloc[1]
    for col in ("cold_storage_capacity_MWh", "cold_storage_power_MW",
                "cold_storage_rte", "cold_storage_cop"):
        assert pd.isna(ineligible[col]), f"{col} 应无蓄冷"
