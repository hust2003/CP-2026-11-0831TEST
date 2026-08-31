"""MultiZoneBuilder 管网集成测试（backlog #4 + 列生成准备）。

覆盖：
- 伪造 gpkg（无 diameter_mm 列）→ loader 返回待定径占位（0）+ 显式告警
- 无列候选 → MultiZoneBuilder **不定径**（``diameter_mm=None``，列生成决定）
- 伪造 gpkg（有 diameter_mm 列）→ 尊重列值（composer 物化路径）
- 悬挂端点过滤 + 拓扑保留
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from shapely.geometry import LineString

from contracts.scenario import BuildingArchetypeRef, PipeDef, ZoneConfig
from thermanexus.forge import MultiZoneBuilder, build_scenario_from_composer
from thermanexus.forge.scenario_builder import (
    _load_pipe_candidates,
    _zone_design_load_mw,
)

# 2 栋 5e5 m² 的 residential_heavy（pre-1980）→ 每 zone 设计负荷
# ≈ 67.0 W/m² × 5e5 = 33.5 MW（2026-08-16 P1-1 通风单位修正 /1000→/3600
# 后：旧 86.6 W/m² 含 3.6× 高估的通风项）→ 段负荷 (Qa+Qb)/2 ≈ 33.5 MW
# → ΔT30 期望 DN500
ZONE_FLOOR_AREA_M2 = (5e5, 5e5)


def _write_composer_dir(
    city_dir: Path,
    *,
    gpkg_diameters: list[float] | None = None,
) -> None:
    """写最小 composer 输出目录：npz + meta.json + 可选 pipe_candidates gpkg。"""
    city_dir.mkdir()
    centroids = np.array(
        [[108.95, 34.27], [108.96, 34.28], [108.97, 34.29]], dtype=np.float32,
    )[:2]
    np.savez(
        city_dir / "test_city.npz",
        centroids=centroids,
        archetype_idx=np.array([[0, 0], [0, 0]], dtype=np.int8),  # residential + pre-1980
        floor_area=np.array(ZONE_FLOOR_AREA_M2, dtype=np.float32),
        footprint_area=np.array([2e4, 2e4], dtype=np.float32),
        is_heated=np.array([True, True], dtype=bool),
        zone_id=np.array([0, 1], dtype=np.int32),
    )
    (city_dir / "test_city_meta.json").write_text(
        json.dumps({"city": "test_city", "climate_zone": "2"}), encoding="utf-8",
    )

    rows = [{
        "from_zone": "0", "to_zone": "1", "length_m": 1000.0,
        "geometry": LineString([centroids[0], centroids[1]]),
    }]
    if gpkg_diameters is not None:
        for row, d in zip(rows, gpkg_diameters, strict=True):
            row["diameter_mm"] = d
    import geopandas as gpd

    gpd.GeoDataFrame(rows, crs="EPSG:4326").to_file(
        city_dir / "test_city.gpkg", layer="pipe_candidates", driver="GPKG",
    )


def test_loader_marks_missing_column_as_unsized(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    """无 diameter_mm 列 → 待定径占位（0）+ 显式告警（不静默兜底 300）。"""
    _write_composer_dir(tmp_path / "test_city")
    gpkg = tmp_path / "test_city" / "test_city.gpkg"
    with caplog.at_level("WARNING"):
        pipes = _load_pipe_candidates(gpkg)
    assert len(pipes) == 1
    assert pipes[0].diameter_mm == 0.0, "无列候选必须以占位 0 标记待定径"
    assert caplog.records, "缺列必须显式告警"


def test_zone_design_load_from_archetypes() -> None:
    """zone 设计负荷 = Σ(ARCHETYPES 稳态热指标 × 供热面积)。"""
    zone = ZoneConfig(
        id="0", name="0",
        building_archetypes=[BuildingArchetypeRef(
            type="residential_heavy", count=1, total_floor_area_m2=5e5,
        )],
    )
    # residential_heavy @ -5°C ≈ 67.0 W/m² × 5e5 m² ≈ 33.5 MW（通风 /3600）
    assert _zone_design_load_mw(zone, -5.0) == pytest.approx(33.5, abs=0.5)


def test_zone_design_load_unknown_archetype_warns(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """未知 archetype → 显式告警并跳过（不静默、不抛错）。"""
    zone = ZoneConfig(
        id="0", name="0",
        building_archetypes=[
            BuildingArchetypeRef(type="residential_heavy", count=1,
                                 total_floor_area_m2=5e5),
            BuildingArchetypeRef(type="not_an_archetype", count=1,
                                 total_floor_area_m2=5e5),
        ],
    )
    with caplog.at_level("WARNING"):
        load = _zone_design_load_mw(zone, -5.0)
    assert load == pytest.approx(33.5, abs=0.5)  # 未知 archetype 部分不计入
    assert any("not_an_archetype" in r.message for r in caplog.records)


def _unsized_pipe() -> PipeDef:
    """待定径候选（无 diameter_mm 列的 loader 占位输出）。"""
    return PipeDef(from_zone="0", to_zone="1", length_m=1000.0, diameter_mm=0.0)


def _two_archetype_zones(
    archetype_type: str, area: float,
) -> list[ZoneConfig]:
    """两 zone 各一条建筑 archetype 记录（archetype_type 可由调用方指定）。"""
    refs = [BuildingArchetypeRef(type=archetype_type, count=1,
                                 total_floor_area_m2=area)]
    return [
        ZoneConfig(id="0", name="0", building_archetypes=refs),
        ZoneConfig(id="1", name="1", building_archetypes=list(refs)),
    ]


def test_no_sizing_returns_none_diameter() -> None:
    """不定径（列生成准备）：无列候选 → ``diameter_mm=None``，即使 archetype 有效。"""
    builder = MultiZoneBuilder()
    pipes = builder._build_pipes(
        _two_archetype_zones("residential_heavy", 5e5), [_unsized_pipe()],
    )
    assert len(pipes) == 1
    assert pipes[0].diameter_mm is None, "不定径：forge 不得选径，列生成决定"


def test_no_sizing_even_with_unknown_archetype() -> None:
    """未知 archetype（zone 设计负荷不可推）→ 仍不定径（``diameter_mm=None``）。"""
    builder = MultiZoneBuilder()
    pipes = builder._build_pipes(
        _two_archetype_zones("not_an_archetype", 5e5), [_unsized_pipe()],
    )
    assert len(pipes) == 1
    assert pipes[0].diameter_mm is None, "不定径：即使负荷不可推也不兜底"


def test_no_sizing_even_with_nan_zone_load() -> None:
    """NaN zone 负荷 → 不定径（``diameter_mm=None``），不崩溃。"""
    builder = MultiZoneBuilder()
    pipes = builder._build_pipes(
        _two_archetype_zones("residential_heavy", float("nan")),
        [_unsized_pipe()],
    )
    assert len(pipes) == 1
    assert pipes[0].diameter_mm is None


def test_loader_respects_diameter_column(tmp_path: Path) -> None:
    """有 diameter_mm 列 → 尊重列值（composer 物化既有管网直径）。"""
    _write_composer_dir(tmp_path / "test_city", gpkg_diameters=[700.0])
    pipes = _load_pipe_candidates(tmp_path / "test_city" / "test_city.gpkg")
    assert pipes[0].diameter_mm == 700.0


def test_multi_zone_no_sizing_returns_none(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    """无列候选 → MultiZoneBuilder 不定径（``diameter_mm=None``，列生成决定）。"""
    _write_composer_dir(tmp_path / "test_city")
    with caplog.at_level("WARNING"):
        scenario = build_scenario_from_composer(
            "test_city", builder=MultiZoneBuilder, city_dir=tmp_path / "test_city",
        )
    pipes = scenario.spatial.network.pipes
    assert len(pipes) == 1
    assert pipes[0].diameter_mm is None, "不定径：无列路径不得选径"
    # 拓扑完整
    assert pipes[0].from_zone == "0"
    assert pipes[0].to_zone == "1"
    assert pipes[0].length_m == pytest.approx(1000.0)


def test_multi_zone_respects_column_diameters(tmp_path: Path) -> None:
    """有列候选 → MultiZoneBuilder 尊重列值（不重算）。"""
    _write_composer_dir(tmp_path / "test_city", gpkg_diameters=[700.0])
    scenario = build_scenario_from_composer(
        "test_city", builder=MultiZoneBuilder, city_dir=tmp_path / "test_city",
    )
    pipes = scenario.spatial.network.pipes
    assert len(pipes) == 1
    assert pipes[0].diameter_mm == 700.0


def test_multi_zone_skips_invalid_endpoints_with_unsized_candidates(
    tmp_path: Path,
) -> None:
    """无列 + 无效端点 → 过滤后保留拓扑（``diameter_mm=None`` 不定径）。"""
    city_dir = tmp_path / "test_city"
    _write_composer_dir(city_dir)
    # 追加一条悬挂管（to_zone=99 不存在）
    import geopandas as gpd

    gdf = gpd.read_file(city_dir / "test_city.gpkg", layer="pipe_candidates")
    gdf.loc[len(gdf)] = [
        "0", "99", 500.0, LineString([(108.95, 34.27), (108.98, 34.30)]),
    ]
    gdf.set_crs("EPSG:4326", inplace=True)
    gdf.to_file(city_dir / "test_city.gpkg", layer="pipe_candidates", driver="GPKG")

    scenario = build_scenario_from_composer(
        "test_city", builder=MultiZoneBuilder, city_dir=city_dir,
    )
    pipes = scenario.spatial.network.pipes
    assert len(pipes) == 1
    # 有效端点保留，悬挂端点过滤；不定径 → diameter_mm=None
    assert pipes[0].diameter_mm is None
    assert pipes[0].to_zone == "1"  # 非悬挂
