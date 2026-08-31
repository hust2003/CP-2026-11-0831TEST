"""zone 级 building_stats 聚合测试。"""
import pandas as pd
import pytest

from composer.pipeline import _compute_building_stats


def _mk_df() -> pd.DataFrame:
    return pd.DataFrame({
        "zone_id": [0, 0, 1, 1],
        "building_type": ["residential", "residential", "commercial", "commercial"],
        "era": ["pre-1980", "2001-2015", "pre-1980", "2001-2015"],
        "floor_area_m2": [1000.0, 1000.0, 1000.0, 1000.0],
        "is_heated": [True, True, True, True],
        "persons": [31, 31, 66, 66],
        "dhw_unit_L_per_person_day": [60.0, 60.0, 8.0, 8.0],
        "has_dhw": [True, True, True, True],
    })


def test_building_stats_structure():
    stats = _compute_building_stats(_mk_df(), climate_zone="2")
    for zid in ("zone_0", "zone_1"):
        assert zid in stats["design_heat_load_kW"]
        assert zid in stats["dhw_avg_load_kW"]
        assert zid in stats["persons"]
        assert zid in stats["heated_floor_area_m2"]
        assert zid in stats["simultaneity_factor_kr"]


def test_design_heat_load_matches_qf_table():
    from composer.constants import QF_BY_TYPE_W_PER_M2
    stats = _compute_building_stats(_mk_df(), climate_zone="2")
    # zone_0: 两栋住宅 1000 m²，pre-1980→61 W/m²，2001-2015→35 W/m²
    expected = (QF_BY_TYPE_W_PER_M2["residential"]["no_retrofit"]
                + QF_BY_TYPE_W_PER_M2["residential"]["step3"])  # kW
    assert stats["design_heat_load_kW"]["zone_0"] == pytest.approx(expected, abs=0.01)


def test_dhw_avg_load_formula():
    """dhw_avg = Σ 0.001163·m·v·(tr−tl)/T（tr=60，tl=5，T=24）。"""
    stats = _compute_building_stats(_mk_df(), climate_zone="2")
    per_building = 0.001163 * 31 * 60 * 55 / 24
    assert stats["dhw_avg_load_kW"]["zone_0"] == pytest.approx(per_building * 2, abs=0.01)


def test_dhw_T_h_override():
    """dhw_T_h 覆盖默认 24h（T=12h → 负荷 ×2）。"""
    df = pd.DataFrame({
        "zone_id": [0],
        "building_type": ["residential"],
        "era": ["2001-2015"],
        "floor_area_m2": [1000.0],
        "is_heated": [True],
        "persons": [31],
        "dhw_unit_L_per_person_day": [60.0],
        "has_dhw": [True],
    })
    stats = _compute_building_stats(df, climate_zone="2", dhw_T_h=12.0)
    expected = 0.001163 * 31 * 60 * 55 / 12
    assert stats["dhw_avg_load_kW"]["zone_0"] == pytest.approx(expected, abs=0.01)


def test_kr_three_branches():
    """kr 三分支：下钳 5.12 / 内部插值 / 上钳 2.34。"""
    base = {
        "zone_id": [0, 1, 2],
        "building_type": ["residential"] * 3,
        "era": ["2001-2015"] * 3,
        "floor_area_m2": [1000.0] * 3,
        "is_heated": [True] * 3,
        "persons": [50, 132, 10000],
        "dhw_unit_L_per_person_day": [0.0] * 3,
        "has_dhw": [False] * 3,
    }
    df = pd.DataFrame(base)
    stats = _compute_building_stats(df, climate_zone="2")
    assert stats["simultaneity_factor_kr"]["zone_0"] == 5.12   # ≤100 下钳
    # 100~150 插值
    assert stats["simultaneity_factor_kr"]["zone_1"] == pytest.approx(4.717, abs=0.001)
    assert stats["simultaneity_factor_kr"]["zone_2"] == 2.34   # ≥6000 上钳
    # 无 DHW zone：dhw_avg=0 但 persons/kr 仍填充
    assert stats["dhw_avg_load_kW"]["zone_0"] == 0.0
    assert stats["persons"]["zone_0"] == 50.0


def test_unheated_buildings_excluded():
    """is_heated=False 不参与统计。"""
    df = pd.DataFrame({
        "zone_id": [0, 0],
        "building_type": ["residential", "residential"],
        "era": ["2001-2015", "2001-2015"],
        "floor_area_m2": [1000.0, 500.0],
        "is_heated": [True, False],
        "persons": [31, 20],
        "dhw_unit_L_per_person_day": [60.0, 60.0],
        "has_dhw": [True, True],
    })
    stats = _compute_building_stats(df, climate_zone="2")
    assert stats["heated_floor_area_m2"]["zone_0"] == 1000.0
    assert stats["persons"]["zone_0"] == 31.0


def test_zone_cold_storage_aggregation():
    """蓄冷 zone 聚合：逐栋求和，None → 0（供 LP 消费，2026-08-12 spec §3.3）。"""
    df = pd.DataFrame({
        "zone_id": [0, 0, 1],
        "building_type": ["commercial", "residential", "commercial"],
        "era": ["2001-2015"] * 3,
        "floor_area_m2": [1000.0] * 3,
        "is_heated": [True] * 3,
        "persons": [66, 31, 66],
        "dhw_unit_L_per_person_day": [8.0, 60.0, 8.0],
        "has_dhw": [True] * 3,
        "cold_storage_capacity_MWh": [5.0, None, 3.0],
        "cold_storage_power_MW": [1.0, None, 0.5],
    })
    stats = _compute_building_stats(df, climate_zone="2")
    assert stats["zone_cold_storage_MWh"]["zone_0"] == 5.0
    assert stats["zone_cold_storage_power_MW"]["zone_0"] == 1.0
    assert stats["zone_cold_storage_MWh"]["zone_1"] == 3.0
    assert stats["zone_cold_storage_power_MW"]["zone_1"] == 0.5


def test_zone_cold_storage_missing_columns_zero():
    """旧 buildings（无蓄冷列）→ zone 聚合全 0，不抛异常。"""
    df = pd.DataFrame({
        "zone_id": [0],
        "building_type": ["residential"],
        "era": ["2001-2015"],
        "floor_area_m2": [1000.0],
        "is_heated": [True],
        "persons": [31],
        "dhw_unit_L_per_person_day": [60.0],
        "has_dhw": [True],
    })
    stats = _compute_building_stats(df, climate_zone="2")
    assert stats["zone_cold_storage_MWh"]["zone_0"] == 0.0
    assert stats["zone_cold_storage_power_MW"]["zone_0"] == 0.0


def test_write_meta_building_stats_block(tmp_path):
    """提供 building_stats 时写入、缺省时省略。"""
    import json

    from composer.meta_writer import write_meta
    from contracts.physical import (
        Demographics,
        EnergyPriceProfile,
        MonthlyNormals,
        OutdoorDesignParams,
        WeatherProfile,
    )

    normals = MonthlyNormals(
        temperature_day_avg=[0.0] * 12,
        temperature_day_max=[1.0] * 12,
        temperature_day_min=[-1.0] * 12,
        humidity_avg=[50.0] * 12,
        solar_daily_sum=[10.0] * 12,
        wind_speed_avg=[2.0] * 12,
    )
    weather = WeatherProfile(
        city="测试市",
        station_id=1,
        station_name="测试站",
        distance_km=10.0,
        climate_zone="2",
        monthly_normals=normals,
        typical_year_288h=None,
        outdoor_design=OutdoorDesignParams(
            temper_win_air_ct_48h=-7.0,
            temper_win_air_ct_24h=-5.0,
        ),
    )
    prices = EnergyPriceProfile(
        city="测试市",
        electricity_tou_8760h=None,
        electricity_flat=500.0,
        electricity_tou_ratio=None,
        gas_price_CNY_per_MWh=3000.0,
        coal_price_CNY_per_MWh=1500.0,
        biomass_price_CNY_per_MWh=None,
        source_note="test",
    )
    demographics = Demographics(city="测试市", province="测试省")
    stats = {
        "zone_0": {
            "design_heat_load_kW": 122.0,
            "dhw_avg_load_kW": 4.96,
            "persons": 50.0,
            "heated_floor_area_m2": 2000.0,
            "simultaneity_factor_kr": 4.7,
        }
    }
    out = str(tmp_path)

    # 提供 building_stats → 写入 meta["building_stats"]
    meta_path = write_meta(
        out_dir=out,
        city="测试市",
        weather=weather,
        prices=prices,
        demographics=demographics,
        warnings=[],
        building_stats=stats,
    )
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["building_stats"] == stats

    # 缺省 → 省略该键
    meta_path2 = write_meta(
        out_dir=out,
        city="测试市",
        weather=weather,
        prices=prices,
        demographics=demographics,
        warnings=[],
    )
    meta2 = json.loads(meta_path2.read_text(encoding="utf-8"))
    assert "building_stats" not in meta2
