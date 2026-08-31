"""composer 退化建筑清洗——consolidate_small_buildings 测试。

2026-08-15（制冷闭环验收阻塞）：GBA 数据含病态建筑——极小 footprint
（<3 m² 测绘噪声）与高宽比超标"柱子"（0.4 m²×20 m，"太阳炉"），热容
c_air ≈ 1 kJ/K → 温度响应极端（zone 0 过冷 6.85°C → MPC step 15
fallback）。清洗规则：
- footprint < ``filter_floor_m2``（默认 3）→ 直接过滤（噪声，面积可忽略）
- footprint < ``merge_floor_m2``（默认 10）或 高宽比 > ``aspect_ratio_max``
  （默认 6）→ 合并（shapely union）到最近主建筑——面积/体积守恒、
  热容随体积正常化（sim 侧 c_air = footprint×height×ρcp）
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pytest
from shapely.geometry import Polygon

from composer.building_factory import consolidate_small_buildings

# 米→度真实系数（30.6°N）：lon 随纬度收缩，lat 每米固定
LON_PER_M = 1.0 / (111320.0 * np.cos(np.radians(30.6)))
LAT_PER_M = 1.0 / 110850.0


def _mk(
    area_m2: float,
    height_m: float,
    wid: float = 1.0,
    lon: float = 114.30,
    lat: float = 30.60,
) -> tuple[Polygon, float, float, float]:
    """构造 axis-aligned 矩形（面积 area_m2、宽 wid），返回 (poly, height, lon, lat)。

    米→度换算用真实系数（LON_PER_M / LAT_PER_M，原 0.001 近似使几何偏大
    ~10⁴×）；几何锚定于 (lon, lat)，返回的 lon/lat 即锚点——与 centroid 列
    同源，天然一致。
    """
    w = wid
    h = area_m2 / w
    return (
        Polygon(
            [
                (lon, lat),
                (lon + w * LON_PER_M, lat),
                (lon + w * LON_PER_M, lat + h * LAT_PER_M),
                (lon, lat + h * LAT_PER_M),
            ]
        ),
        height_m,
        lon,
        lat,
    )


@pytest.fixture
def mixed_gdf():
    """主建筑 500 m² + 小棚屋 8 m²（近）+ 远小建筑 8 m² + 病态柱 20 m² 高 30 m
    + 噪声 0.5 m²。几何按真实米→度系数放置（LON_PER_M/LAT_PER_M），B/D
    偏移与 centroid 列一致、与 A 不相交（A 宽 20 m：B 东 30 m、D 西 20 m、
    E 东 25 m）。"""
    rows = []
    # 主建筑 A：500 m²（20×25），高 15 m，锚点 (114.30, 30.60)
    poly_a, h_a, lon_a, lat_a = _mk(500.0, 15.0, wid=20.0)
    rows.append({"id": "A", "geometry": poly_a, "height_m": h_a,
                 "centroid_lon": lon_a, "centroid_lat": lat_a,
                 "footprint_area_m2": 500.0, "floor_area_m2": 500.0 * 3})
    # 近小棚屋 B：8 m²（2×4），高 3 m，距 A 东侧 30 m（A 宽 20 m → 不相交）
    poly_b, h_b, lon_b, lat_b = _mk(
        8.0, 3.0, wid=2.0, lon=lon_a + 30.0 * LON_PER_M, lat=lat_a
    )
    rows.append({"id": "B", "geometry": poly_b, "height_m": h_b,
                 "centroid_lon": lon_b, "centroid_lat": lat_b,
                 "footprint_area_m2": 8.0, "floor_area_m2": 8.0 * 1})
    # 病态柱 D：20 m² 高 30 m（ratio = 30/√20 ≈ 6.7 > 6），距 A 西侧 20 m
    poly_d, h_d, lon_d, lat_d = _mk(
        20.0, 30.0, wid=2.0, lon=lon_a - 20.0 * LON_PER_M, lat=lat_a
    )
    rows.append({"id": "D", "geometry": poly_d, "height_m": h_d,
                 "centroid_lon": lon_d, "centroid_lat": lat_d,
                 "footprint_area_m2": 20.0, "floor_area_m2": 20.0 * 2})
    # 噪声 E：0.5 m²（0.5×1），高 2 m，距 A 东侧 25 m（不相交；被过滤不参与合并）
    poly_e, h_e, lon_e, lat_e = _mk(
        0.5, 2.0, wid=0.5, lon=lon_a + 25.0 * LON_PER_M, lat=lat_a
    )
    rows.append({"id": "E", "geometry": poly_e, "height_m": h_e,
                 "centroid_lon": lon_e, "centroid_lat": lat_e,
                 "footprint_area_m2": 0.5, "floor_area_m2": 0.5 * 1})
    gdf = gpd.GeoDataFrame(rows, crs="EPSG:4326")
    return gdf


class TestConsolidateSmallBuildings:
    def test_filters_noise_buildings(self, mixed_gdf):
        """footprint < 3 m² → 直接过滤（测绘噪声）。"""
        out = consolidate_small_buildings(mixed_gdf)
        assert "E" not in set(out["id"])
        assert len(out) < len(mixed_gdf)

    def test_merges_small_and_skinny_into_nearest_main(self, mixed_gdf):
        """3-10 m² 小棚屋与高宽比病态柱并入最近主建筑（geometry union、
        floor_area 累加、行删除）。"""
        out = consolidate_small_buildings(mixed_gdf)
        ids = set(out["id"])
        assert ids == {"A"}
        a = out[out["id"] == "A"].iloc[0]
        # footprint ≈ 500 + 8 + 20（E 被过滤）——union 面积（近似容差 2%）
        assert a["footprint_area_m2"] == pytest.approx(528.0, rel=0.02)
        # floor_area 累加：500×3 + 8×1 + 20×2
        assert a["floor_area_m2"] == pytest.approx(1548.0, rel=1e-6)
        # geometry 含全部部件——union 后面积（deg²）> A 单独面积 × 0.99
        # （deg² 与 m² 不可直接比较，用相对比较避免单位不匹配）
        a_area = mixed_gdf[mixed_gdf["id"] == "A"].iloc[0]["geometry"].area
        assert a["geometry"].area > a_area * 0.99

    def test_normal_buildings_untouched(self):
        """全部正常建筑（footprint ≥ 10、高宽比 ≤ 6）→ 原样返回。"""
        rows = []
        for i, (area, h, w) in enumerate([(120.0, 10.0, 12.0), (300.0, 20.0, 15.0)]):
            poly, hgt, lon, lat = _mk(area, h, wid=w)
            rows.append({"id": f"N{i}", "geometry": poly, "height_m": hgt,
                         "centroid_lon": lon, "centroid_lat": lat,
                         "footprint_area_m2": area, "floor_area_m2": area * 2})
        gdf = gpd.GeoDataFrame(rows, crs="EPSG:4326")
        out = consolidate_small_buildings(gdf)
        assert set(out["id"]) == {"N0", "N1"}
        assert out["floor_area_m2"].tolist() == [240.0, 600.0]

    def test_merge_thresholds_configurable(self, mixed_gdf):
        """filter/merge 阈值可配置：filter=9 时 8 m² 小建筑被过滤删除（甄别 filter 参数）。"""
        out = consolidate_small_buildings(mixed_gdf, filter_floor_m2=9.0)
        # B（8 m²）< filter 9 → 直接删除（不并入）；D（20 m²，ratio 6.7）仍按病态并入 A
        ids = set(out["id"])
        assert "B" not in ids
        assert ids == {"A"}
        a = out[out["id"] == "A"].iloc[0]
        # footprint ≈ 500 + 20（E 被过滤）——union 面积（近似容差 2%）
        assert a["footprint_area_m2"] == pytest.approx(520.0, rel=0.02)
        # floor_area 累加仅 D：500×3 + 20×2（E 0.5 m² 也被删）
        assert a["floor_area_m2"] == pytest.approx(1540.0, rel=1e-6)

    def test_empty_input_returns_empty(self):
        """空 GeoDataFrame → 空返回（早退，不抛错；返回副本不共享引用）。"""
        empty = gpd.GeoDataFrame(
            {"id": [], "geometry": [], "footprint_area_m2": []}, crs="EPSG:4326"
        )
        out = consolidate_small_buildings(empty)
        assert out is not empty
        assert len(out) == 0

    def test_all_candidates_no_mains_returns_copy(self):
        """全部小建筑（< merge 阈值、无主建筑）→ 早退返回副本（原样，不删不并）。"""
        rows = []
        for i, (area, h, w) in enumerate([(8.0, 3.0, 2.0), (9.0, 3.0, 3.0)]):
            poly, hgt, lon, lat = _mk(area, h, wid=w)
            rows.append({"id": f"S{i}", "geometry": poly, "height_m": hgt,
                         "centroid_lon": lon, "centroid_lat": lat,
                         "footprint_area_m2": area, "floor_area_m2": area * 1})
        gdf = gpd.GeoDataFrame(rows, crs="EPSG:4326")
        out = consolidate_small_buildings(gdf)
        assert out is not gdf
        assert set(out["id"]) == {"S0", "S1"}
        assert out["footprint_area_m2"].tolist() == [8.0, 9.0]
        assert out["floor_area_m2"].tolist() == [8.0, 9.0]
