"""thermasim.data.sim_spec_assembler 的测试 — 设计负荷累加、默认热源、SimSpec 组装。

``assemble_sim_spec`` 的 ``load_composed`` 会读真实 gpkg，这里用
``monkeypatch`` 替换模块级 ``load_composed``，避免触碰文件系统。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import thermasim.data.sim_spec_assembler as asm
from contracts.sim_spec import BuildingSpec, SourceSpec


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _heated_building(bid: str = "b1", area: float = 100.0) -> BuildingSpec:
    """一栋已采暖的默认建筑（emitter_UA > 0 → 设计负荷为正）。"""
    return BuildingSpec(
        building_id=bid,
        floor_area_m2=area,
        footprint_area_m2=50.0,
        height_m=3.0,
        is_heated=True,
    )


def _write_derived(root: Path, scenario_id: str, sources: list[SourceSpec]) -> None:
    """写入 derived 子目录（sources/pipes/storage/network.json）。"""
    scene_dir = root / scenario_id
    scene_dir.mkdir(parents=True, exist_ok=True)
    (scene_dir / "sources.json").write_text(
        json.dumps([s.model_dump() for s in sources], ensure_ascii=False),
        encoding="utf-8",
    )
    (scene_dir / "pipes.json").write_text("[]", encoding="utf-8")
    (scene_dir / "storage.json").write_text("[]", encoding="utf-8")
    (scene_dir / "network.json").write_text("{}", encoding="utf-8")


# ===========================================================================
# _total_design_load_mw
# ===========================================================================


def test_total_design_load_mw_empty():
    assert asm._total_design_load_mw([]) == 0.0


def test_total_design_load_mw_skips_unheated():
    unheated = _heated_building()
    unheated.is_heated = False
    assert asm._total_design_load_mw([unheated]) == 0.0


def test_total_design_load_mw_positive():
    load = asm._total_design_load_mw([_heated_building()])
    assert load > 0


# ===========================================================================
# default_design
# ===========================================================================


def test_default_design_capacity_floor():
    # 全部不采暖 → 总负荷 0 → 容量兜底 1.0
    design = asm.default_design([_heated_building().model_copy(update={"is_heated": False})])

    assert len(design.sources) == 1
    src = design.sources[0]
    assert src.source_id == "default_boiler"
    assert src.node == "0"
    assert src.technology == "gas_boiler"
    assert src.capacity_MW == pytest.approx(1.0)


def test_default_design_scales_with_load():
    # 设计负荷取决于围护结构面积（与 footprint/height 相关，与
    # floor_area_m2 无关），单栋太小会落在 1.0 兜底以下；用多栋累加
    # 越过兜底 → 容量 = 负荷×1.2 > 1.0。
    buildings = [_heated_building(bid=f"b{i}") for i in range(200)]
    design = asm.default_design(buildings)

    capacity = design.sources[0].capacity_MW
    assert capacity > 1.0


# ===========================================================================
# assemble_sim_spec
# ===========================================================================


def test_assemble_sim_spec_default_when_no_scenario_id(tmp_path, monkeypatch):
    """scenario_id=None → 用 default_design（单台默认锅炉）。"""
    fake = lambda city, composed_root=None: [_heated_building()]  # noqa: E731
    monkeypatch.setattr(asm, "load_composed", fake)

    spec = asm.assemble_sim_spec(
        "city", scenario_id=None, composed_root=tmp_path, derived_root=tmp_path
    )

    assert spec.city == "city"
    assert len(spec.buildings) == 1
    assert len(spec.sources) == 1
    assert spec.sources[0].source_id == "default_boiler"
    assert spec.sources[0].technology == "gas_boiler"


def test_assemble_sim_spec_uses_derived_when_present(tmp_path, monkeypatch):
    """scenario_id 存在且 derived 目录齐全 → sources 来自 derived，非 default。"""
    derived_sources = [
        SourceSpec(
            source_id="derived_hp",
            node="0",
            technology="air_source_hp",
            capacity_MW=8.0,
            cop_or_efficiency=2.5,
        )
    ]
    _write_derived(tmp_path, "scn", derived_sources)

    fake = lambda city, composed_root=None: [_heated_building()]  # noqa: E731
    monkeypatch.setattr(asm, "load_composed", fake)

    spec = asm.assemble_sim_spec(
        "city", scenario_id="scn", composed_root=tmp_path, derived_root=tmp_path
    )

    assert [s.source_id for s in spec.sources] == ["derived_hp"]
    assert spec.sources[0].technology == "air_source_hp"
    assert spec.sources[0].capacity_MW == pytest.approx(8.0)
