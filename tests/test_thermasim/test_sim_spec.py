"""tests for contracts.sim_spec — envelope_to_rc, building defaults, conversions."""

import pytest

from contracts import ARCHETYPES
from contracts.scenario import (
    BuildingArchetypeRef,
    ComfortConfig,
    EconomicParams,
    FuelPrices,
    HeatingSeason,
    HeatSourceSite,
    NetworkConfig,
    NetworkParams,
    OptimizationConfig,
    PipeDef,
    ScenarioMeta,
    ScenarioModel,
    SpatialConfig,
    TechnologyConfig,
    TechnologyOverride,
    TemporalConfig,
    ZoneConfig,
)
from contracts.sim_spec import (
    BUILDING_TYPE_DEFAULTS,
    THERMAL_MASS_BY_ERA,
    BuildingSpec,
    envelope_to_rc,
    scenario_to_derived,
    scenario_to_sim_spec,
)


def _make_building(**overrides) -> BuildingSpec:
    base: dict[str, object] = {
        "building_id": "b1",
        "building_type": "residential",
        "era": "pre-1980",
        "floor_area_m2": 100.0,
        "footprint_area_m2": 30.0,
        "height_m": 3.0,
        "U_wall_W_per_m2K": 0.8,
        "U_roof_W_per_m2K": 0.5,
        "SHGC": 0.6,
        "ACH": 0.3,
    }
    base.update(overrides)
    return BuildingSpec(**base)


class TestEnvelopeToRc:
    """envelope_to_rc — 围护结构参数 → 2R1C。"""

    def test_basic_magnitudes(self):
        """典型 residential 的 RC 参数量级合理。"""
        rc = envelope_to_rc(_make_building())
        # c_air = volume * rho * cp = 90 * 1.2 * 1005 ≈ 108540
        assert 5e4 < rc.c_air < 5e6
        assert rc.c_envelope > 0
        assert rc.r_inf > 0
        assert rc.r_env_out > 0
        assert rc.r_indoor_env > 0
        assert rc.emitter_UA > 0
        assert rc.m_dot_cp > 0
        assert rc.setpoint == 20.0  # residential default

    def test_thermal_mass_by_era(self):
        """pre-1980（heavy）比 post-2015（light）热惰性大。"""
        heavy = envelope_to_rc(_make_building(era="pre-1980")).c_envelope
        light = envelope_to_rc(_make_building(era="post-2015")).c_envelope
        assert heavy > light

    def test_unknown_era_uses_default(self):
        """era=None 用 THERMAL_MASS_BY_ERA[None]。"""
        rc = envelope_to_rc(_make_building(era=None))
        # None → 200.0 kJ/(m2.K) * 100 m2 * 1000 = 2e7
        assert rc.c_envelope == pytest.approx(2e7, rel=0.01)

    def test_solar_base_uses_wwr(self):
        """solar_base 含 wwr * SHGC * wall_area。"""
        rc = envelope_to_rc(_make_building(SHGC=0.6))
        # wall_area = 4*sqrt(30)*3 ≈ 65.7, solar_base = 65.7 * 0.25 * 0.6 ≈ 9.86
        assert rc.solar_base > 0

    def test_commercial_setpoint(self):
        """commercial 默认 setpoint 20°C。"""
        rc = envelope_to_rc(_make_building(building_type="commercial"))
        assert rc.setpoint == 20.0

    def test_industrial_setpoint(self):
        """industrial 默认 setpoint 16°C。"""
        rc = envelope_to_rc(_make_building(building_type="industrial"))
        assert rc.setpoint == 16.0


class TestBuildingTypeDefaults:
    def test_all_types_present(self):
        for t in ("residential", "commercial", "industrial", "public"):
            assert t in BUILDING_TYPE_DEFAULTS

    def test_thermal_mass_table_complete(self):
        assert None in THERMAL_MASS_BY_ERA
        assert "pre-1980" in THERMAL_MASS_BY_ERA


class TestBuildingSpecColdStorage:
    """BuildingSpec 蓄冷字段（None 语义：缺省 = 无蓄冷）。"""

    def test_cold_storage_fields_none_by_default(self):
        b = _make_building()
        assert b.cold_storage_capacity_MWh is None
        assert b.cold_storage_power_MW is None
        assert b.cold_storage_rte is None
        assert b.cold_storage_cop is None

    def test_cold_storage_fields_roundtrip(self):
        b = _make_building(
            cold_storage_capacity_MWh=5.0,
            cold_storage_power_MW=1.0,
            cold_storage_rte=0.85,
            cold_storage_cop=3.0,
        )
        assert b.cold_storage_capacity_MWh == 5.0
        assert b.cold_storage_power_MW == 1.0
        assert b.cold_storage_rte == 0.85
        assert b.cold_storage_cop == 3.0


def _make_scenario() -> ScenarioModel:
    """构造一个最小 ScenarioModel 用于转换测试。"""
    return ScenarioModel(
        meta=ScenarioMeta(id="test-001", name="Test", city="TestCity"),
        spatial=SpatialConfig(
            zones=[
                ZoneConfig(
                    id="z0",
                    name="Zone 0",
                    building_archetypes=[
                        BuildingArchetypeRef(
                            type="residential_heavy",
                            count=10,
                            total_floor_area_m2=1000.0,
                        )
                    ],
                )
            ],
            network=NetworkConfig(
                pipes=[
                    PipeDef(**{"from": "z0", "to": "z1", "length_m": 100.0, "diameter_mm": 200.0})
                ]
            ),
            heat_source_sites=[
                HeatSourceSite(
                    id="site_z0_gas", name="Gas",
                    technology="gas_boiler", max_capacity_mw=50.0,
                )
            ],
        ),
        temporal=TemporalConfig(heating_season=HeatingSeason(start="11-01", end="03-01")),
        comfort=ComfortConfig(),
        economic=EconomicParams(
            discount_rate=0.05,
            fuel_prices=FuelPrices(
                natural_gas_CNY_per_MWh=300.0,
                biomass_CNY_per_MWh=200.0,
                coal_CNY_per_MWh=120.0,
            ),
            electricity_price_CNY_per_MWh=650.0,
            grid_emission_factor_tCO2_per_MWh=0.58,
        ),
        network_params=NetworkParams(),
        technologies=TechnologyConfig(
            sources={"gas_boiler": TechnologyOverride(enabled=True)},
            storage={},
        ),
        optimization=OptimizationConfig(),
    )


class TestAbsorptionChillerDefaults:
    def test_fuel_free_cop_in_catalogue(self):
        """2026-08-14 制冷闭环：溴化锂入源参数目录——fuel-free（零燃料成本，
        与 LP '免费源'口径一致）+ 热 COP（不再回退 gas_boiler 语义）。"""

        from contracts.sim_spec import _default_source_params

        p = _default_source_params("absorption_chiller")
        assert p["fuel_type"] is None
        assert p["emission_factor_tCO2_per_MWh"] == 0.0
        assert p["efficiency"] == 1.0  # 热 COP（场景 absorption_cop 覆盖优先）


class TestScenarioToDerived:
    def test_extracts_sources(self):
        d = scenario_to_derived(_make_scenario(), {"site_z0_gas": 30.0})
        assert len(d.sources) == 1
        assert d.sources[0].capacity_MW == 30.0
        assert d.sources[0].node == "z0"

    def test_extracts_pipes(self):
        d = scenario_to_derived(_make_scenario(), {})
        assert len(d.pipes) == 1
        assert d.pipes[0].from_node == "z0"
        assert d.pipes[0].to_node == "z1"

    def test_network_design_copied(self):
        d = scenario_to_derived(_make_scenario(), {})
        assert d.network.supply_temp_C == 75.0
        assert d.network.return_temp_C == 45.0

    def test_fallback_capacity(self):
        """capacities 不含某 site 时回退到 max_capacity_mw。"""
        d = scenario_to_derived(_make_scenario(), {})
        assert d.sources[0].capacity_MW == 50.0


class TestScenarioToSimSpec:
    def test_expands_archetype_histogram(self):
        spec = scenario_to_sim_spec(_make_scenario())
        # count=10 → 10 栋代表楼
        assert len(spec.buildings) == 10
        assert all(b.zone_id == "z0" for b in spec.buildings)

    def test_building_has_envelope_params(self):
        spec = scenario_to_sim_spec(_make_scenario())
        b = spec.buildings[0]
        archetype = ARCHETYPES["residential_heavy"]
        assert b.U_wall_W_per_m2K == archetype.U_wall_W_per_m2K
        assert archetype.shgc == b.SHGC

    def test_round_trip_derived(self):
        """scenario_to_sim_spec 的 derived 部分与 scenario_to_derived 一致。"""
        spec = scenario_to_sim_spec(_make_scenario(), {"site_z0_gas": 25.0})
        assert len(spec.sources) == 1
        assert spec.sources[0].capacity_MW == 25.0
        assert len(spec.pipes) == 1


class TestBuildingTotalHeight:
    """building_total_height_m——多层高度还原（2026-08-16 P1-1）。"""

    def test_default_single_story_unchanged(self):
        """n_floors=1 → 高度不变（3.0 默认）。"""
        b = _make_building()  # height_m=3.0, n_floors=1
        from contracts.sim_spec import building_total_height_m

        assert building_total_height_m(b) == 3.0

    def test_multistory_default_height_scales_by_floors(self):
        """height_m=3.0（层高语义）+ n_floors=5 → 总高 15.0。"""
        from contracts.sim_spec import building_total_height_m

        b = _make_building(n_floors=5)
        assert building_total_height_m(b) == 15.0

    def test_explicit_total_height_kept(self):
        """height_m > 3.0（真实城市总高语义）→ 直接用，不乘层数。"""
        from contracts.sim_spec import building_total_height_m

        b = _make_building(height_m=14.0, n_floors=4)
        assert building_total_height_m(b) == 14.0

    def test_envelope_uses_total_height(self):
        """envelope_to_rc 的 wall_area/volume 按还原后总高（n_floors 感知）。"""
        from contracts.sim_spec import envelope_to_rc

        rc_1f = envelope_to_rc(_make_building())  # 3.0 m
        rc_5f = envelope_to_rc(_make_building(n_floors=5))  # 15.0 m
        # 5 层楼墙面积 ≈ 5× 单层（wall_area = perimeter × height）
        assert rc_5f.c_air > 4.0 * rc_1f.c_air
        assert rc_5f.r_inf < rc_1f.r_inf / 4.0  # g_inf ≈ 5×
