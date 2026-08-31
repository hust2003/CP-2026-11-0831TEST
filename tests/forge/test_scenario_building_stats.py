"""forge 装配：meta.json building_stats → ScenarioModel（LP 预备，零公式消费）。

Task 6 在 contracts/scenario.py 加了 ``BuildingStats`` 块（zone 聚合静态热指标）；
composer 把该块写入 ``{city}_meta.json``。本文件验证 forge（scenario_builder）
把 meta 的 building_stats 原样装配进 ``ScenarioModel.building_stats``——
存在才装（``None`` 保持），LP 公式零改动。
"""

from __future__ import annotations

from contracts.physical import BuildingRecord
from contracts.scenario import ScenarioModel
from thermanexus.forge import SingleZoneBuilder

# composer pipeline._compute_building_stats 产出样例（zone_<id> 键 + 5 个统计字段）
_BUILDING_STATS = {
    "design_heat_load_kW": {"zone_0": 18324.5},
    "dhw_avg_load_kW": {"zone_0": 320.5},
    "persons": {"zone_0": 15000.0},
    "heated_floor_area_m2": {"zone_0": 300000.0},
    "simultaneity_factor_kr": {"zone_0": 2.9},
}


def _make_buildings() -> list[BuildingRecord]:
    """Synthetic but representative: 4 building types, all heated, known eras."""
    return [
        BuildingRecord(
            building_id=1, building_type="residential", era="pre-1980",
            floor_area_m2=120.0, footprint_area_m2=40.0, n_floors=3,
            centroid_lon=108.95, centroid_lat=34.27, is_heated=True,
        ),
        BuildingRecord(
            building_id=2, building_type="residential", era="post-2015",
            floor_area_m2=90.0, footprint_area_m2=30.0, n_floors=6,
            centroid_lon=108.96, centroid_lat=34.28, is_heated=True,
        ),
        BuildingRecord(
            building_id=3, building_type="commercial", era=None,
            floor_area_m2=5000.0, footprint_area_m2=1200.0, n_floors=8,
            centroid_lon=108.94, centroid_lat=34.26, is_heated=True,
        ),
        BuildingRecord(
            building_id=4, building_type="industrial", era="2001-2015",
            floor_area_m2=8000.0, footprint_area_m2=4000.0, n_floors=2,
            centroid_lon=108.93, centroid_lat=34.25, is_heated=True,
        ),
    ]


def _make_meta(**extra: object) -> dict[str, object]:
    """Minimal composer meta dict（与 tests/test_scenario_builder.py 同款骨架）。"""
    meta: dict[str, object] = {
        "city": "西安",
        "climate_zone": "2",
        "energy_prices": {
            "city": "西安",
            "electricity_tou_8760h": None,
            "electricity_flat": 650.0,
            "electricity_tou_ratio": None,
            "gas_price_CNY_per_MWh": 356.0,
            "coal_price_CNY_per_MWh": 138.0,
            "biomass_price_CNY_per_MWh": None,
            "source_note": "test",
        },
    }
    meta.update(extra)
    return meta


def test_scenario_model_accepts_building_stats() -> None:
    """contracts 层契约：ScenarioModel 接受 building_stats 块并逐字段可用。

    任务 snippet 的 fixture（只给 meta + building_stats）缺 ScenarioModel
    其余必填子模型，按 contracts/scenario.py 实际结构改为从 builder 装配
    出的完整模型做 model_dump → model_validate 回环校验。
    """
    scenario = SingleZoneBuilder().build(
        city="西安", buildings=_make_buildings(),
        meta=_make_meta(building_stats=_BUILDING_STATS),
    )
    roundtrip = ScenarioModel.model_validate(scenario.model_dump())

    assert roundtrip.building_stats is not None
    assert roundtrip.building_stats.design_heat_load_kW["zone_0"] == 18324.5
    assert roundtrip.building_stats.dhw_avg_load_kW["zone_0"] == 320.5
    assert roundtrip.building_stats.persons["zone_0"] == 15000.0
    assert roundtrip.building_stats.heated_floor_area_m2["zone_0"] == 300000.0
    assert roundtrip.building_stats.simultaneity_factor_kr["zone_0"] == 2.9


def test_build_assembles_building_stats_from_meta() -> None:
    """forge 装配：meta.building_stats 存在 → ScenarioModel.building_stats 原样装入。"""
    model = SingleZoneBuilder().build(
        city="西安", buildings=_make_buildings(),
        meta=_make_meta(building_stats=_BUILDING_STATS),
    )

    assert model.building_stats is not None
    assert model.building_stats.design_heat_load_kW == {"zone_0": 18324.5}
    assert model.building_stats.dhw_avg_load_kW == {"zone_0": 320.5}
    assert model.building_stats.persons == {"zone_0": 15000.0}
    assert model.building_stats.heated_floor_area_m2 == {"zone_0": 300000.0}
    assert model.building_stats.simultaneity_factor_kr == {"zone_0": 2.9}


def test_build_without_building_stats_leaves_none() -> None:
    """meta 无 building_stats（老 compose / 单 zone 城市）→ 字段保持 None。

    LP 公式零消费的装配约定：不注入空块——下游以 ``is not None``
    判断该城市是否有 zone 级静态热指标。
    """
    model = SingleZoneBuilder().build(
        city="西安", buildings=_make_buildings(), meta=_make_meta(),
    )

    assert model.building_stats is None


def test_build_passes_through_cold_storage_zone_aggregates() -> None:
    """2026-08-12 spec §3.2/3.3：蓄冷 zone 聚合两键透传（T3 composer 产出）。

    旧 meta 无这两键（现有 _BUILDING_STATS 骨架）→ 缺省空 dict（全 0 装配），
    由 test_scenario_model_accepts_building_stats 回环隐含覆盖。
    """
    stats = {
        **_BUILDING_STATS,
        "zone_cold_storage_MWh": {"zone_0": 120.0},
        "zone_cold_storage_power_MW": {"zone_0": 15.0},
    }
    model = SingleZoneBuilder().build(
        city="西安", buildings=_make_buildings(),
        meta=_make_meta(building_stats=stats),
    )

    assert model.building_stats is not None
    assert model.building_stats.zone_cold_storage_MWh == {"zone_0": 120.0}
    assert model.building_stats.zone_cold_storage_power_MW == {"zone_0": 15.0}


def test_build_with_empty_building_stats_treated_as_absent() -> None:
    """meta.building_stats 为空 dict → None（防御分支）。

    口径注记：composer 对 0 供热建筑城市实际写的是 **5 键骨架 dict（全空值）**
    （pipeline._compute_building_stats 早退，truthy）——forge 照装为全空
    BuildingStats，走不到此分支；只有空 dict / 缺块才 → None。该分支真实
    场景几乎不可达（LP 未消费）。
    """
    model = SingleZoneBuilder().build(
        city="西安", buildings=_make_buildings(),
        meta=_make_meta(building_stats={}),
    )

    assert model.building_stats is None
