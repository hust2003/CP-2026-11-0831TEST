"""MultiZoneBuilder 不定径回归测试（列生成准备，dev-CG_Benders）。

验证 forge 层只生成拓扑候选（无 DN 径），定径决策移入 optimization：
- ``_build_pipes`` 对无列候选返回 ``diameter_mm=None``（不定径）
- ``_build_pipes`` 仍尊重有列候选（composer 物化既有管网直径）
- ``_build_pipes`` 过滤悬挂端点
- ``_apply_pipe_investment_decision`` 退化为 identity（投资决策移入 optimization）
- ``backfill_pipe_delta_p_pa`` 对 ``diameter_mm=None`` 不崩溃（保持 ``delta_p_pa=None``）
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from shapely.geometry import LineString

from contracts.scenario import PipeDef
from thermanexus.forge import MultiZoneBuilder
from thermanexus.forge.scenario_builder import backfill_pipe_delta_p_pa


def _write_composer_dir(
    city_dir: Path,
    *,
    gpkg_diameters: list[float] | None = None,
) -> None:
    """写最小 composer 输出目录：npz + meta.json + 可选 pipe_candidates gpkg。"""
    city_dir.mkdir()
    centroids = np.array(
        [[108.95, 34.27], [108.96, 34.28]], dtype=np.float32,
    )
    np.savez(
        city_dir / "test_city.npz",
        centroids=centroids,
        archetype_idx=np.array([[0, 0], [0, 0]], dtype=np.int8),
        floor_area=np.array([5e5, 5e5], dtype=np.float32),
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


def _unsized_pipe() -> PipeDef:
    """待定径候选（无 diameter_mm 列的 loader 占位输出）。"""
    return PipeDef(from_zone="0", to_zone="1", length_m=1000.0, diameter_mm=0.0)


def test_build_pipes_returns_none_diameter_for_unsized_candidates() -> None:
    """无列候选 → ``_build_pipes`` 返回 ``diameter_mm=None``（不定径）。"""
    builder = MultiZoneBuilder()
    pipes = builder._build_pipes(
        _two_archetype_zones(), [_unsized_pipe()],
    )
    assert len(pipes) == 1
    assert pipes[0].diameter_mm is None, "不定径候选必须保持 None（列生成决定）"


def test_build_pipes_preserves_topology() -> None:
    """不定径候选仍保留完整拓扑信息（from/to/length/is_existing）。"""
    builder = MultiZoneBuilder()
    candidate = PipeDef(
        from_zone="0", to_zone="1", length_m=1234.5,
        diameter_mm=0.0, is_existing=True,
    )
    pipes = builder._build_pipes(_two_archetype_zones(), [candidate])
    assert len(pipes) == 1
    p = pipes[0]
    assert p.from_zone == "0"
    assert p.to_zone == "1"
    assert p.length_m == pytest.approx(1234.5)
    assert p.is_existing is True  # 保留 is_existing 属性
    assert p.diameter_mm is None  # 不定径


def test_build_pipes_honors_explicit_diameter_column() -> None:
    """有列候选（composer 物化直径）→ 尊重列值（不覆盖为 None）。"""
    builder = MultiZoneBuilder()
    candidate = PipeDef(from_zone="0", to_zone="1", length_m=1000.0, diameter_mm=700.0)
    pipes = builder._build_pipes(_two_archetype_zones(), [candidate])
    assert len(pipes) == 1
    assert pipes[0].diameter_mm == 700.0, "有列路径必须尊重 composer 物化直径"


def test_build_pipes_filters_dangling_endpoints() -> None:
    """悬挂端点（zone 不存在）→ 过滤掉。"""
    builder = MultiZoneBuilder()
    valid = PipeDef(from_zone="0", to_zone="1", length_m=1000.0, diameter_mm=0.0)
    dangling = PipeDef(from_zone="0", to_zone="99", length_m=500.0, diameter_mm=0.0)
    pipes = builder._build_pipes(_two_archetype_zones(), [valid, dangling])
    assert len(pipes) == 1
    assert pipes[0].to_zone == "1"


def test_build_pipes_empty_candidates_returns_empty() -> None:
    """无候选 → 返回空列表。"""
    builder = MultiZoneBuilder()
    assert builder._build_pipes(_two_archetype_zones(), []) == []
    assert builder._build_pipes(_two_archetype_zones(), None) == []


def test_apply_pipe_investment_decision_is_identity() -> None:
    """``_apply_pipe_investment_decision`` 退化为 identity（投资决策移入 optimization）。"""
    builder = MultiZoneBuilder()
    pipes = [PipeDef(from_zone="0", to_zone="1", length_m=1000.0, diameter_mm=None)]
    result = builder._apply_pipe_investment_decision(_two_archetype_zones(), pipes, {})
    assert result is pipes  # identity：返回同一对象


def test_backfill_delta_p_none_diameter_no_crash() -> None:
    """``diameter_mm=None`` → ``backfill_pipe_delta_p_pa`` 不崩溃，保持 ``delta_p_pa=None``。"""
    pipes = [PipeDef(from_zone="0", to_zone="1", length_m=1000.0, diameter_mm=None)]
    result = backfill_pipe_delta_p_pa(pipes)
    assert len(result) == 1
    assert result[0].delta_p_pa is None, "不定径管段无法计算 ΔP，保持 None"


def test_backfill_delta_p_none_diameter_with_peak_flow_no_crash() -> None:
    """``diameter_mm=None`` + peak_flow_mw → 不崩溃（峰值流路径需初始管径，None 时跳过）。"""
    pipes = [PipeDef(from_zone="0", to_zone="1", length_m=1000.0, diameter_mm=None)]
    result = backfill_pipe_delta_p_pa(pipes, peak_flow_mw={0: 10.0})
    assert len(result) == 1
    # 初始管径 None → 峰值流路径无法计算 → 保持 delta_p_pa=None
    assert result[0].delta_p_pa is None


def test_backfill_delta_p_none_diameter_with_investment_diameter() -> None:
    """投资解管径 dict 可覆盖 None 场景管径 → 正常计算 ΔP。"""
    pipes = [PipeDef(from_zone="0", to_zone="1", length_m=1000.0, diameter_mm=None)]
    result = backfill_pipe_delta_p_pa(pipes, diameter_mm={0: 500.0})
    assert len(result) == 1
    assert result[0].delta_p_pa is not None
    assert result[0].delta_p_pa > 0.0


def test_end_to_end_scenario_has_none_diameter_pipes(tmp_path: Path) -> None:
    """端到端：build_scenario_from_composer 产出的管网 ``diameter_mm`` 为 None。"""
    from thermanexus.forge import build_scenario_from_composer

    _write_composer_dir(tmp_path / "test_city")
    scenario = build_scenario_from_composer(
        "test_city", builder=MultiZoneBuilder, city_dir=tmp_path / "test_city",
    )
    pipes = scenario.spatial.network.pipes
    assert len(pipes) == 1
    assert pipes[0].diameter_mm is None, "端到端：不定径候选必须保持 None"
    # 拓扑完整
    assert pipes[0].from_zone == "0"
    assert pipes[0].to_zone == "1"
    assert pipes[0].length_m == pytest.approx(1000.0)


def test_end_to_end_scenario_honors_explicit_diameter(tmp_path: Path) -> None:
    """端到端：有列候选 → 场景尊重列值。"""
    from thermanexus.forge import build_scenario_from_composer

    _write_composer_dir(tmp_path / "test_city", gpkg_diameters=[700.0])
    scenario = build_scenario_from_composer(
        "test_city", builder=MultiZoneBuilder, city_dir=tmp_path / "test_city",
    )
    pipes = scenario.spatial.network.pipes
    assert len(pipes) == 1
    assert pipes[0].diameter_mm == 700.0


def _two_archetype_zones() -> list:
    """两 zone 各一条建筑 archetype 记录。"""
    from contracts.scenario import BuildingArchetypeRef, ZoneConfig

    refs = [BuildingArchetypeRef(type="residential_heavy", count=1, total_floor_area_m2=5e5)]
    return [
        ZoneConfig(id="0", name="0", building_archetypes=refs),
        ZoneConfig(id="1", name="1", building_archetypes=list(refs)),
    ]
