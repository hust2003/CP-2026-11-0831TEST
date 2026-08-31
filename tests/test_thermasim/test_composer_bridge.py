"""tests for thermasim.data.composer_bridge — gpkg reading with injection."""


import pandas as pd
import pytest

from contracts.sim_spec import BuildingSpec
from tests.fixtures.composer_bridge import fake_reader, make_buildings_df
from thermasim.data.composer_bridge import load_buildings_from_gpkg, load_composed


class TestLoadBuildingsFromGpkg:
    def test_maps_canonical_columns(self):
        df = make_buildings_df()
        buildings = load_buildings_from_gpkg(
            "fake.gpkg", _read_layer=fake_reader(df)
        )
        assert len(buildings) == 3
        assert buildings[0].building_id == "1"
        assert buildings[0].building_type == "residential"
        assert buildings[0].U_wall_W_per_m2K == 0.8
        assert buildings[2].is_heated is False  # is_heated 映射

    def test_missing_columns_use_defaults(self):
        """缺列时用默认值兜底。"""
        df = pd.DataFrame(
            {
                "building_id": [1],
                "floor_area_m2": [100.0],
                "footprint_area_m2": [30.0],
                "height_m": [3.0],
            }
        )
        buildings = load_buildings_from_gpkg(
            "fake.gpkg", _read_layer=fake_reader(df)
        )
        assert len(buildings) == 1
        b = buildings[0]
        assert b.U_wall_W_per_m2K == 0.8  # default
        assert b.SHGC == 0.5  # default
        assert b.zone_id == "0"  # default
        assert b.is_heated is True  # default

    def test_footprint_derived_when_column_missing(self):
        """缺 footprint 列时推导为 floor_area/n_floors，而非默认 1 m²。

        真实 composer gpkg（如西安）无 footprint_area_m2 列；旧代码默认
        1 m² 使 wall_area ≈ 4·height，围护传导被低估 ~20 倍——warm-up
        零供热自由运行室内 34–54°C 过热根因（2026-08-05 标定）。
        """
        df = pd.DataFrame(
            {
                "building_id": [1, 2],
                "floor_area_m2": [100.0, 250.0],
                "n_floors": [2, 5],
                "height_m": [6.0, 15.0],
            }
        )
        buildings = load_buildings_from_gpkg(
            "fake.gpkg", _read_layer=fake_reader(df)
        )
        assert buildings[0].footprint_area_m2 == pytest.approx(50.0)
        assert buildings[1].footprint_area_m2 == pytest.approx(50.0)

    def test_footprint_column_still_respected(self):
        """显式 footprint 列存在时不被推导覆盖。"""
        df = pd.DataFrame(
            {
                "building_id": [1],
                "floor_area_m2": [100.0],
                "footprint_area_m2": [30.0],
                "n_floors": [2],
                "height_m": [6.0],
            }
        )
        buildings = load_buildings_from_gpkg(
            "fake.gpkg", _read_layer=fake_reader(df)
        )
        assert buildings[0].footprint_area_m2 == 30.0

    def test_building_id_is_string(self):
        df = make_buildings_df()
        buildings = load_buildings_from_gpkg(
            "fake.gpkg", _read_layer=fake_reader(df)
        )
        assert isinstance(buildings[0].building_id, str)

    def test_zone_id_coerced_to_string(self):
        """gpkg zone_id 是 int（OPTICS 聚类标签）→ BuildingSpec 需 str（E2E 发现）。"""
        df = make_buildings_df()
        # 把 zone_id 列改成 int（模拟 composer gpkg 真实类型）
        df["zone_id"] = [0, 1, 2]
        buildings = load_buildings_from_gpkg(
            "fake.gpkg", _read_layer=fake_reader(df)
        )
        assert isinstance(buildings[0].zone_id, str)
        assert buildings[0].zone_id == "0"
        assert buildings[2].zone_id == "2"


class TestLoadComposed:
    def test_loads_buildings(self, tmp_path):
        """端到端：临时 composed 目录 → buildings。"""
        city = "TestCity"
        city_dir = tmp_path / "city" / city
        city_dir.mkdir(parents=True)
        gpkg_path = city_dir / f"{city}.gpkg"
        gpkg_path.write_bytes(b"fake")

        import thermasim.data.composer_bridge as bridge

        bridge._read_layer_default = lambda path, *, layer: make_buildings_df()

        buildings = load_composed(city, composed_root=tmp_path)
        assert len(buildings) == 3
        assert isinstance(buildings[0], BuildingSpec)

    def test_missing_gpkg_raises(self, tmp_path):
        city = "NoCity"
        city_dir = tmp_path / "city" / city
        city_dir.mkdir(parents=True)
        with pytest.raises(FileNotFoundError):
            load_composed(city, composed_root=tmp_path)


def test_bridge_maps_thermal_columns():
    """gpkg 新列 → BuildingSpec 字段映射。"""
    df = pd.DataFrame(
        {
            "building_id": [1],
            "building_type": ["residential"],
            "era": ["2001-2015"],
            "climate_zone": ["2"],
            "floor_area_m2": [1000.0],
            "footprint_area_m2": [250.0],
            "n_floors": [4],
            "height_m": [12.0],
            "U_wall_W_per_m2K": [0.5],
            "U_roof_W_per_m2K": [0.4],
            "SHGC": [0.45],
            "ACH": [0.6],
            "terminal_type": ["floor_heating"],
            "design_supply_return_C": ["45/35"],
            "tn_C": [20.0],
            "thermal_mass_kJ_per_m2K": [100.0],
            "internal_gains_W_per_m2": [3.5],
            "schedule_type": ["residential_24h"],
            "schedule_seed": [42],
            "existing_or_planned": ["existing"],
            "is_heated": [True],
            "zone_id": [0],
            "centroid_lon": [108.9],
            "centroid_lat": [34.2],
        }
    )
    buildings = load_buildings_from_gpkg("unused.gpkg", _read_layer=lambda path, layer: df)
    b = buildings[0]
    assert b.terminal_type == "floor_heating"
    assert b.design_supply_return_C == "45/35"
    assert b.tn_C == 20.0
    assert b.thermal_mass_kJ_per_m2K == 100.0
    assert b.internal_gains_W_per_m2 == 3.5
    assert b.schedule_type == "residential_24h"
    assert b.schedule_seed == 42
    assert b.existing_or_planned == "existing"


def test_bridge_tn_C_none_when_column_missing():
    """缺列时 tn_C/thermal_mass/internal_gains 保持 None（回退查表语义）。"""
    df = pd.DataFrame(
        {
            "building_id": [1],
            "building_type": ["residential"],
            "era": ["2001-2015"],
            "climate_zone": ["2"],
            "floor_area_m2": [1000.0],
            "footprint_area_m2": [250.0],
            "n_floors": [4],
            "height_m": [12.0],
            "U_wall_W_per_m2K": [0.5],
            "U_roof_W_per_m2K": [0.4],
            "SHGC": [0.45],
            "ACH": [0.6],
            "is_heated": [True],
            "zone_id": [0],
            "centroid_lon": [108.9],
            "centroid_lat": [34.2],
        }
    )
    buildings = load_buildings_from_gpkg("unused.gpkg", _read_layer=lambda path, layer: df)
    b = buildings[0]
    assert b.tn_C is None
    assert b.thermal_mass_kJ_per_m2K is None
    assert b.internal_gains_W_per_m2 is None
    assert b.schedule_type == "residential_24h"  # 非 None 默认仍生效
    assert b.existing_or_planned == "existing"


def test_bridge_cold_storage_none_semantics():
    """蓄冷 4 列：缺列/NaN → None（不进 _DEFAULTS），有值列 → 透传。

    与 tn_C 同规则（2026-08-12 spec §3.1）：None = 无蓄冷（零容量），
    缺列回退必须在 bridge 保持 None，绝不可被 _DEFAULTS 硬塞值。
    """
    df = pd.DataFrame(
        {
            "building_id": [1],
            "building_type": ["commercial"],
            "era": ["2001-2015"],
            "climate_zone": ["2"],
            "floor_area_m2": [1000.0],
            "footprint_area_m2": [250.0],
            "n_floors": [4],
            "height_m": [12.0],
            "U_wall_W_per_m2K": [0.5],
            "U_roof_W_per_m2K": [0.4],
            "SHGC": [0.45],
            "ACH": [0.6],
            "is_heated": [True],
            "zone_id": [0],
            "centroid_lon": [108.9],
            "centroid_lat": [34.2],
            "cold_storage_capacity_MWh": [5.0],
            "cold_storage_power_MW": [1.0],
            "cold_storage_rte": [0.85],
            "cold_storage_cop": [None],
        }
    )
    buildings = load_buildings_from_gpkg("unused.gpkg", _read_layer=lambda path, layer: df)
    b = buildings[0]
    assert b.cold_storage_capacity_MWh == 5.0
    assert b.cold_storage_power_MW == 1.0
    assert b.cold_storage_rte == 0.85
    assert b.cold_storage_cop is None

    # 整列缺失 → BuildingSpec 默认 None（零容量语义）
    df2 = df.drop(columns=["cold_storage_capacity_MWh", "cold_storage_power_MW",
                           "cold_storage_rte", "cold_storage_cop"])
    b2 = load_buildings_from_gpkg("unused.gpkg", _read_layer=lambda path, layer: df2)[0]
    assert b2.cold_storage_capacity_MWh is None
    assert b2.cold_storage_power_MW is None
    assert b2.cold_storage_rte is None
    assert b2.cold_storage_cop is None
