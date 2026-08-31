"""S1b 虚拟场景生成器——档位规格与控制变量前提测试。

覆盖审查反馈（Task 3 review）：
- JSON 层核心变换：zones 裁剪（零悬挂引用）、catalogue 扩展 + siting 解锁、
  克隆路径、loop 环管（无重复边）。
- 产物级不变式：sweep 档仅热源数变化，zones/pipes 完全不变。
"""
from __future__ import annotations

from copy import deepcopy

import pytest

from scripts.virtual_scenario_gen import (
    _WASTE_HEAT_MAX_MW,
    _annotate,
    _validate_cli_list,
    apply_spec,
    loop_specs,
    medium_spec,
    sweep_specs,
)

_BASE_SOURCES = {
    "coal_chp": {"enabled": True},
    "gas_boiler": {"enabled": True},
    "air_source_hp": {"enabled": True},
    "solar_thermal": {"enabled": True},
    "biomass_boiler": {"enabled": True},
    "electric_boiler": {"enabled": True},
}
# catalogue 中基础 6 项之外可扩展的真实技术（_EXTRA_SOURCES 镜像）。
_EXTRA_NAMES = {"water_source_hp", "industrial_waste_heat", "wind_heat"}


def _raw_5_zones() -> dict:
    """5 zones 最小 raw 骨架（6 基础源 + 含跨裁剪边界/可加环的管网）。"""
    return {
        "meta": {"id": "virtual-test", "description": ""},
        "spatial": {
            "zones": [{"id": f"z{i}"} for i in range(5)],
            "network": {
                "pipes": [
                    {"from_zone": "z0", "to_zone": "z1"},
                    {"from_zone": "z1", "to_zone": "z2"},
                    {"from_zone": "z2", "to_zone": "z3"},
                    {"from_zone": "z3", "to_zone": "z4"},
                    {"from_zone": "z0", "to_zone": "z4"},  # 跨裁剪边界
                ],
            },
            "heat_source_sites": [],
        },
        "technologies": {"sources": deepcopy(_BASE_SOURCES), "storage": {}},
    }


# ============================================================================
# 档位规格（既有）
# ============================================================================


def test_medium_spec_fixed_dimensions() -> None:
    """medium 档固定 zones/sources 默认值。"""
    spec = medium_spec()
    assert 5 <= spec["max_zones"] <= 10


def test_sweep_specs_only_vary_sources() -> None:
    """sweep 档：N 变化时其余参数（zones/seed）不变——控制变量前提。"""
    specs = sweep_specs([5, 10, 15])
    fixed = {k: v for k, v in specs[0].items() if k != "n_sources"}
    for s in specs[1:]:
        assert {k: v for k, v in s.items() if k != "n_sources"} == fixed
        assert s["n_sources"] != specs[0]["n_sources"]


def test_loop_specs_only_vary_loops() -> None:
    """loop 档：仅内环数 L 变化，其余（zones/sources/seed）固定。"""
    specs = loop_specs([0, 2, 4])
    fixed = {k: v for k, v in specs[0].items() if k != "n_loops"}
    for s in specs[1:]:
        assert {k: v for k, v in s.items() if k != "n_loops"} == fixed
        assert s["n_loops"] != specs[0]["n_loops"]


def test_generate_applies_spec_at_json_layer() -> None:
    """JSON 层参数化：热源数恰好等于 spec.n_sources（控制变量在 JSON 层达成）。"""
    raw = _raw_5_zones()
    out = apply_spec(raw, {"max_zones": 4, "n_sources": 5, "seed": 42})
    assert len(out["technologies"]["sources"]) == 5
    assert len(out["spatial"]["zones"]) == 4


# ============================================================================
# JSON 层核心变换（审查补充）
# ============================================================================


def test_apply_spec_trims_zones_and_drops_dangling_pipes() -> None:
    """裁剪路径：max_zones=3 → 区数==3，pipes 仅保留两端都在保留区内（零悬挂引用）。"""
    out = apply_spec(_raw_5_zones(), {"max_zones": 3, "n_sources": 6, "seed": 42})
    zones = out["spatial"]["zones"]
    assert len(zones) == 3
    keep = {z["id"] for z in zones}
    assert keep == {"z0", "z1", "z2"}
    pipes = out["spatial"]["network"]["pipes"]
    assert [(p["from_zone"], p["to_zone"]) for p in pipes] == [("z0", "z1"), ("z1", "z2")]
    assert all(p["from_zone"] in keep and p["to_zone"] in keep for p in pipes)


def test_apply_spec_extends_to_full_catalogue_and_unlocks_siting() -> None:
    """扩展路径：n_sources=9 → catalogue 全量 9 项（含 wind_heat）+ siting 解锁生效。"""
    out = apply_spec(_raw_5_zones(), {"max_zones": 5, "n_sources": 9, "seed": 42})
    sources = out["technologies"]["sources"]
    assert len(sources) == 9
    assert set(sources) == set(_BASE_SOURCES) | _EXTRA_NAMES
    for zone in out["spatial"]["zones"]:
        assert zone["siting"]["water_source_available"] is True
        assert zone["siting"]["waste_heat_max_mw"] == _WASTE_HEAT_MAX_MW


def test_apply_spec_clones_beyond_catalogue_with_unique_names() -> None:
    """克隆路径：n_sources=12 → 克隆 3 项，克隆名唯一且遵循 {tech}_c{k} 模式。"""
    out = apply_spec(_raw_5_zones(), {"max_zones": 5, "n_sources": 12, "seed": 42})
    sources = out["technologies"]["sources"]
    assert len(sources) == 12
    # 注意不能按 "_c" 子串过滤——"coal_chp" 自身含 "_c"；克隆 = 全集 - catalogue 12 名。
    clones = [
        name for name in sources if name not in set(_BASE_SOURCES) | _EXTRA_NAMES
    ]
    assert len(clones) == 12 - 9
    assert len(set(clones)) == len(clones)  # 克隆名唯一
    for name in clones:
        base, _, k = name.rpartition("_c")
        assert base in set(_BASE_SOURCES) | _EXTRA_NAMES
        assert k.isdigit()


def test_apply_spec_loops_add_no_duplicate_edges() -> None:
    """loop 档：pipes 数 == 原 pipes + 环数，无重复边（无向视角）。"""
    raw = _raw_5_zones()
    n_pipes0 = len(raw["spatial"]["network"]["pipes"])
    out = apply_spec(
        raw, {"max_zones": 5, "n_sources": 6, "n_loops": 3, "seed": 42}
    )
    pipes = out["spatial"]["network"]["pipes"]
    assert len(pipes) == n_pipes0 + 3
    undirected = {(p["from_zone"], p["to_zone"]) for p in pipes}
    assert len(undirected) == len(pipes)  # 每条环管都是新边，无重复


def test_apply_spec_loops_zero_adds_nothing() -> None:
    """loop-0 是显式档位：n_loops=0 施加后管网逐字节不变。"""
    raw = _raw_5_zones()
    pipes0 = list(raw["spatial"]["network"]["pipes"])
    out = apply_spec(raw, {"max_zones": 5, "n_sources": 6, "n_loops": 0, "seed": 42})
    assert out["spatial"]["network"]["pipes"] == pipes0


# ============================================================================
# 产物级控制变量不变式（审查补充）
# ============================================================================


def test_sweep_specs_leave_zones_and_pipes_invariant() -> None:
    """产物级不变式：同一 raw 独立施加 sweep 档 → 仅热源数变化，zones/pipes 不变。

    "最终 JSON 只变热源数"是 C2 尺度律实验健全性的真实声明——zones 数、
    pipes 数（含管网内容）逐档一致；仅 ``technologies.sources`` 及随扩展
    触发的 siting 解锁（源相关字段）变化。
    """
    results = [
        apply_spec(deepcopy(_raw_5_zones()), spec) for spec in sweep_specs([5, 10, 15])
    ]
    assert {len(r["spatial"]["zones"]) for r in results} == {5}
    assert {len(r["spatial"]["network"]["pipes"]) for r in results} == {5}
    assert {len(r["technologies"]["sources"]) for r in results} == {5, 10, 15}
    pipes0 = results[0]["spatial"]["network"]["pipes"]
    assert all(r["spatial"]["network"]["pipes"] == pipes0 for r in results[1:])
    # zones 逐档一致——唯一允许的差异是随源扩展触发的 siting 解锁（源相关字段）。
    base = [
        {k: v for k, v in z.items() if k != "siting"}
        for z in results[0]["spatial"]["zones"]
    ]
    for r in results[1:]:
        stripped = [
            {k: v for k, v in z.items() if k != "siting"} for z in r["spatial"]["zones"]
        ]
        assert stripped == base


# ============================================================================
# 审查顺手修复的回归测试
# ============================================================================


def test_annotate_marks_loop_zero_and_actual_zones() -> None:
    """Minor 4/5：loop-0 档 description 也标注 n_loops；携带实际 zones 而非 spec 上限。"""
    desc = _annotate(
        "base",
        "virtual-loop-0",
        {"max_zones": 8, "n_sources": 8, "n_loops": 0, "seed": 42},
        actual_zones=4,
    )
    assert "n_loops=0" in desc
    assert "actual_zones=4" in desc


def test_cli_n_rejects_zero() -> None:
    """Minor 8：--n 0 拒绝（热源数下限 1）。"""
    with pytest.raises(SystemExit):
        _validate_cli_list([0, 5], "--n", min_value=1, label="热源数")


def test_cli_values_deduplicated_preserving_order() -> None:
    """Minor 8：重复 --n/--l 值保序去重（避免同 out_id 互相覆盖）。"""
    assert _validate_cli_list([5, 5, 10, 10, 15], "--n", min_value=1, label="热源数") == [
        5,
        10,
        15,
    ]
    assert _validate_cli_list([0, 0, 2], "--l", min_value=0, label="内环数") == [0, 2]


# ============================================================================
# 三档竞赛场景（批次 0，spec 2026-08-16 §4）
# ============================================================================


def _raw_with_areas() -> dict:
    """5 zones 骨架 + 逐 zone 楼面面积（1k..5k m²，占比 1/15..5/15）。"""
    raw = _raw_5_zones()
    for i, z in enumerate(raw["spatial"]["zones"]):
        z["building_archetypes"] = [{"total_floor_area_m2": float(i + 1) * 1000.0}]
    return raw


def test_tier_specs_cover_three_scenarios() -> None:
    """四档规格齐全（YAML 驱动）：north 5z/7s/既有、north-waste 5z/8s/既有+余热储热、
    smallcity 3z/4s/既有、south 4z/4s/新建。YAML 为权威源——新增/删除档位只需改 tiers.yaml。"""
    from scripts.virtual_scenario_gen import tier_specs

    specs = tier_specs()
    assert set(specs) == {
        "virtual-north-001", "virtual-north-waste-001",
        "virtual-smallcity-001", "virtual-south-001",
    }
    north = specs["virtual-north-001"]
    assert north["max_zones"] == 5 and north["n_sources"] == 7
    assert north["existing_sources"] == {"coal_chp": 300.0, "gas_boiler": 200.0}
    assert north["existing_first"] is True
    assert north["heating_season"] == {"start": "11-01", "end": "03-31"}
    assert "candidate_sources" in north  # YAML 含候选源列表
    assert specs["virtual-smallcity-001"]["existing_sources"] == {"gas_boiler": 100.0}
    assert specs["virtual-smallcity-001"]["heating_season"] == {"start": "11-01", "end": "03-31"}
    assert specs["virtual-south-001"]["existing_sources"] == {}
    assert specs["virtual-south-001"]["existing_first"] is False


def test_north_waste_spec_unlocks_waste_heat_and_storage() -> None:
    """north-waste 档（赛题点名：工业余热 + 跨季节储热）——apply_spec 后：
    industrial_waste_heat 入源集、逐 zone siting 解锁（100 MW/zone）、
    existing_first 保持 true + allow_storage_investment + include_summer_periods
    + pit_storage 容量覆盖；既有容量下限数据照写。"""
    from scripts.virtual_scenario_gen import tier_specs

    spec = tier_specs()["virtual-north-waste-001"]
    assert spec["max_zones"] == 5 and spec["n_sources"] == 8
    assert spec["existing_sources"] == {"coal_chp": 300.0, "gas_boiler": 200.0}
    assert spec["existing_first"] is True
    assert spec["include_summer_periods"] is True
    assert spec["allow_storage_investment"] is True
    assert spec["waste_heat_max_mw"] == 100.0
    assert spec["storage_overrides"] == {"pit_storage": {"capacity_MWh": 50000.0}}

    out = apply_spec(_raw_with_areas(), spec)
    sources = out["technologies"]["sources"]
    assert "industrial_waste_heat" in sources
    # 扩展源 is_existing=False（新投资选项）；既有容量下限数据照写
    for zone in out["spatial"]["zones"]:
        assert zone["siting"]["waste_heat_max_mw"] == 100.0
        assert "coal_chp" in zone["existing_sources"]
        assert "gas_boiler" in zone["existing_sources"]
    opt = out["optimization"]
    assert opt["existing_first"] is True
    assert opt["allow_storage_investment"] is True
    assert opt["include_summer_periods"] is True
    assert (
        out["technologies"]["storage"]["pit_storage"]["overrides"]["capacity_MWh"]
        == 50000.0
    )
    # 既有档位零回归：无 waste_heat_max_mw 键的 spec → 默认 _WASTE_HEAT_MAX_MW
    out2 = apply_spec(_raw_5_zones(), {"max_zones": 5, "n_sources": 9, "seed": 42})
    for zone in out2["spatial"]["zones"]:
        assert zone["siting"]["waste_heat_max_mw"] == _WASTE_HEAT_MAX_MW


def test_tier_existing_techs_subset_of_sources() -> None:
    """档位不变式：既有容量 tech 必须在裁剪后的源集内（north 7 源含 coal_chp/
    gas_boiler；smallcity 4 源 = 6 基础 − solar_thermal − electric_boiler）。"""
    from scripts.virtual_scenario_gen import tier_specs

    for out_id, spec in tier_specs().items():
        raw = apply_spec(_raw_with_areas(), spec)
        sources = set(raw["technologies"]["sources"])
        for tech in spec["existing_sources"]:
            assert tech in sources, f"{out_id}: existing {tech} 不在源集 {sources}"


def test_apply_spec_sets_heating_season() -> None:
    """heating_season 覆盖：temporal 键缺省创建（小城基座无该键时）。"""
    out = apply_spec(
        _raw_with_areas(),
        {"max_zones": 4, "n_sources": 6, "seed": 42,
         "heating_season": {"start": "12-01", "end": "02-28"}},
    )
    assert out["temporal"]["heating_season"] == {"start": "12-01", "end": "02-28"}


def test_apply_spec_distributes_existing_by_floor_share() -> None:
    """既有容量按楼面占比分布：gas_boiler 100 MW × (2+1)/15 = 20.0 MW（zone 1）。"""
    out = apply_spec(
        _raw_with_areas(),
        {"max_zones": 5, "n_sources": 6, "seed": 42,
         "existing_sources": {"gas_boiler": 100.0}},
    )
    zones = out["spatial"]["zones"]
    # 实现按 round(mw * share, 2) 写 2 位小数（JSON 整洁），容差断言占比分布。
    assert zones[0]["existing_sources"]["gas_boiler"] == pytest.approx(
        100.0 / 15.0 * 1.0, abs=0.005
    )
    assert zones[1]["existing_sources"]["gas_boiler"] == pytest.approx(
        100.0 / 15.0 * 2.0, abs=0.005
    )
    assert zones[4]["existing_sources"]["gas_boiler"] == pytest.approx(
        100.0 / 15.0 * 5.0, abs=0.005
    )
    assert sum(z["existing_sources"]["gas_boiler"] for z in zones) == 100.0


def test_apply_spec_empty_existing_writes_nothing() -> None:
    """existing_sources={}（south 新建）→ zones 无 existing_sources 字段。"""
    out = apply_spec(
        _raw_with_areas(),
        {"max_zones": 4, "n_sources": 4, "seed": 42, "existing_sources": {}},
    )
    assert all("existing_sources" not in z for z in out["spatial"]["zones"])


def test_apply_spec_sets_existing_first() -> None:
    """existing_first 写入 optimization（键缺省创建）。"""
    out = apply_spec(
        _raw_with_areas(),
        {"max_zones": 4, "n_sources": 6, "seed": 42, "existing_first": True},
    )
    assert out["optimization"]["existing_first"] is True


def test_base_composer_for_routes_tiers() -> None:
    """档位基座路由：north→medium（5 zones 需 cap 8），south/smallcity→small。"""
    from scripts.virtual_scenario_gen import _MEDIUM_ID, _SMALL_ID, _base_composer_for

    assert _base_composer_for("virtual-north-001") == _MEDIUM_ID
    assert _base_composer_for("virtual-south-001") == _SMALL_ID
    assert _base_composer_for("virtual-smallcity-001") == _SMALL_ID
