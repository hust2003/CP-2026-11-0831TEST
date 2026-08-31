"""thermanexus.config.models — Pydantic 数据模型与场景 IO 的测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from contracts import (
    BuildingArchetype,
    BuildingArchetypeRef,
    ComfortConfig,
    Config,
    EconomicParams,
    NetworkParams,
    OptimizationConfig,
    PipeDef,
    ScenarioMeta,
    ScenarioModel,
    SitingConstraints,
    SourceParams,
    SpatialConfig,
    StorageParams,
    TechnoEconomicConfig,
    TechnologyConfig,
    TechnologyOverride,
    TemporalConfig,
    ZoneConfig,
    scenario_to_config,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _load_json_scenario(name: str) -> dict:
    """Load a scenario JSON file.

    Tries multiple locations to support both new and legacy conventions:
    1. ``data/derived/{name}/scenario.json`` (new)
    2. ``data/derived/{name}-001/scenario.json`` (new, with -001 suffix)
    3. ``data/composed/{name}.json`` (legacy)
    4. ``data/composed/{name}-001.json`` (legacy)
    5. Hyphen fallback for underscored names.
    """
    candidates = [
        f"data/derived/{name}/scenario.json",
        f"data/derived/{name}-001/scenario.json",
        f"data/composed/{name}.json",
        f"data/composed/{name}-001.json",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            with open(candidate) as f:
                return json.load(f)
    # Fallback: replace underscores with hyphens
    alt = name.replace("_", "-")
    for candidate in (f"data/derived/{alt}-001/scenario.json", f"data/composed/{alt}-001.json"):
        if Path(candidate).exists():
            with open(candidate) as f:
                return json.load(f)
    raise FileNotFoundError(f"No config file found for '{name}'")


# ---------------------------------------------------------------------------
# 1. Scenario JSON validation
# ---------------------------------------------------------------------------


class TestScenarioJsons:
    """Real composer-derived scenario JSONs must pass model_validate()."""

    @pytest.mark.parametrize("name", ["xian", "chengdu", "wuhan"])
    def test_scenario_validates(self, name: str) -> None:
        data = _load_json_scenario(name)
        scenario = ScenarioModel.model_validate(data)
        assert isinstance(scenario, ScenarioModel)
        # demand_source defaults to "physics" when absent from JSON
        assert scenario.demand_source == "physics"


# ---------------------------------------------------------------------------
# 2. Round-trip serialisation
# ---------------------------------------------------------------------------


class TestRoundTrip:
    """ScenarioModel → model_dump() → ScenarioModel.model_validate() must
    produce an equivalent model."""

    def test_round_trip_xian(self) -> None:
        data = _load_json_scenario("xian")
        s1 = ScenarioModel.model_validate(data)
        s2 = ScenarioModel.model_validate(s1.model_dump())
        assert s2.meta.id == s1.meta.id
        assert len(s2.spatial.zones) == len(s1.spatial.zones)
        assert s2.economic.discount_rate == s1.economic.discount_rate

    def test_round_trip_preserves_pipe_aliases(self) -> None:
        s1 = ScenarioModel.model_validate(_load_json_scenario("xian"))
        dump = s1.model_dump()
        s2 = ScenarioModel.model_validate(dump)
        # Pipe from/to aliases should round-trip correctly
        pipe1 = s2.spatial.network.pipes[0]
        assert isinstance(pipe1.from_zone, str)
        assert isinstance(pipe1.to_zone, str)
        assert len(s2.spatial.network.pipes) == len(s1.spatial.network.pipes)


# ---------------------------------------------------------------------------
# 3. Validation errors
# ---------------------------------------------------------------------------


class TestValidationErrors:
    """Model validation must reject structurally invalid input."""

    def test_missing_required_field_raises_validation_error(self) -> None:
        """ScenarioMeta is missing required 'id'."""
        with pytest.raises(ValidationError):
            ScenarioMeta.model_validate({"name": "test"})

    def test_invalid_demand_source_rejected(self) -> None:
        """demand_source must be one of the Literal values."""
        with pytest.raises(ValidationError):
            ScenarioModel.model_validate(
                {
                    "meta": {
                        "id": "test",
                        "name": "Test Scenario",
                    },
                    "spatial": {
                        "zones": [],
                        "network": {"pipes": []},
                    },
                    "temporal": {
                        "heating_season": {"start": "11-01", "end": "03-31"},
                    },
                    "comfort": {"T_min": 18, "T_max": 22},
                    "economic": {
                        "discount_rate": 0.05,
                        "fuel_prices": {
                            "natural_gas_CNY_per_MWh": 300,
                            "biomass_CNY_per_MWh": 200,
                            "coal_CNY_per_MWh": 100,
                        },
                        "electricity_price_CNY_per_MWh": 650,
                        "grid_emission_factor_tCO2_per_MWh": 0.58,
                    },
                    "network_params": {},
                    "technologies": {"sources": {}, "storage": {}},
                    "optimization": {},
                    "demand_source": "invalid_value",
                }
            )

    def test_pipe_missing_length_rejected(self) -> None:
        """PipeDef must have 'length_m'."""
        with pytest.raises(ValidationError):
            PipeDef.model_validate({"from": "a", "to": "b", "diameter_mm": 300})

    def test_economic_missing_discount_rate_rejected(self) -> None:
        """EconomicParams must have 'discount_rate'."""
        with pytest.raises(ValidationError):
            EconomicParams.model_validate(
                {
                    "fuel_prices": {
                        "natural_gas_CNY_per_MWh": 300,
                        "biomass_CNY_per_MWh": 200,
                        "coal_CNY_per_MWh": 100,
                    },
                    "electricity_price_CNY_per_MWh": 650,
                    "grid_emission_factor_tCO2_per_MWh": 0.58,
                }
            )


# ---------------------------------------------------------------------------
# 4. Default values
# ---------------------------------------------------------------------------


class TestDefaults:
    """Model defaults must be sensible and match documentation."""

    def test_siting_constraints_all_disabled_by_default(self) -> None:
        s = SitingConstraints()
        assert s.solar_max_mw == 0.0
        assert s.water_source_available is False
        assert s.waste_heat_max_mw == 0.0
        assert s.aquifer_available is False
        assert s.borehole_available is False

    def test_comfort_defaults(self) -> None:
        c = ComfortConfig()
        assert c.T_min == 18.0
        assert c.T_max == 22.0

    def test_optimization_defaults(self) -> None:
        o = OptimizationConfig()
        assert o.pareto is False
        assert o.pareto_points == 10
        assert o.solver_timeout_s == 600
        # S1 T6 反馈环降级后该字段为历史遗留（场景 JSON 零字段变更，spec §3.4
        # 保留）；默认值钉住防回归。
        assert o.hydraulic_penalty_base_CNY == 1e6

    def test_network_params_defaults(self) -> None:
        n = NetworkParams()
        assert n.supply_temp_C == 75.0
        assert n.return_temp_C == 45.0
        assert n.ground_temp_C == 10.0

    def test_demand_source_defaults_to_physics(self) -> None:
        s = ScenarioModel.model_validate(
            {
                "meta": {"id": "t", "name": "t"},
                "spatial": {"zones": [], "network": {"pipes": []}},
                "temporal": {"heating_season": {"start": "11-01", "end": "03-31"}},
                "comfort": {"T_min": 18, "T_max": 22},
                "economic": {
                    "discount_rate": 0.05,
                    "fuel_prices": {
                        "natural_gas_CNY_per_MWh": 300,
                        "biomass_CNY_per_MWh": 200,
                        "coal_CNY_per_MWh": 100,
                    },
                    "electricity_price_CNY_per_MWh": 650,
                    "grid_emission_factor_tCO2_per_MWh": 0.58,
                },
                "network_params": {},
                "technologies": {"sources": {}, "storage": {}},
                "optimization": {},
            }
        )
        assert s.demand_source == "physics"

    def test_pipe_is_existing_defaults_to_false(self) -> None:
        p = PipeDef.model_validate(
            {"from": "a", "to": "b", "length_m": 1000, "diameter_mm": 300}
        )
        assert p.is_existing is False

    def test_technology_override_defaults(self) -> None:
        t = TechnologyOverride()
        assert t.enabled is True
        assert t.is_existing is False
        assert t.overrides == {}


# ---------------------------------------------------------------------------
# 5. PipeDef alias mapping
# ---------------------------------------------------------------------------


class TestPipeDefAlias:
    """JSON keys 'from' and 'to' must map to Python fields from_zone, to_zone."""

    def test_from_to_alias(self) -> None:
        p = PipeDef.model_validate(
            {"from": "zone_a", "to": "zone_b", "length_m": 500, "diameter_mm": 200}
        )
        assert p.from_zone == "zone_a"
        assert p.to_zone == "zone_b"

    def test_can_also_use_python_field_names(self) -> None:
        p = PipeDef.model_validate(
            {
                "from_zone": "x",
                "to_zone": "y",
                "length_m": 300,
                "diameter_mm": 150,
            }
        )
        assert p.from_zone == "x"
        assert p.to_zone == "y"


# ---------------------------------------------------------------------------
# 6. Extra fields are ignored
# ---------------------------------------------------------------------------


class TestExtraFieldsIgnored:
    """Models must silently drop JSON keys not declared as fields (e.g.
    ``_note`` comments in the scenario JSONs)."""

    def test_extra_fields_ignored_on_meta(self) -> None:
        m = ScenarioMeta.model_validate(
            {"id": "t", "name": "t", "_note": "a comment"}
        )
        assert m.id == "t"
        assert not hasattr(m, "_note")

    def test_extra_fields_ignored_on_zone(self) -> None:
        z = ZoneConfig.model_validate(
            {
                "id": "z1",
                "name": "Test Zone",
                "building_archetypes": [],
                "_custom_field": 42,
            }
        )
        assert z.id == "z1"
        assert not hasattr(z, "_custom_field")

    def test_extra_fields_ignored_on_technology_override(self) -> None:
        """capacity_MWh/power_MW appear alongside 'enabled' in storage
        overrides — they are captured by overrides or silently dropped."""
        t = TechnologyOverride.model_validate(
            {"enabled": True, "capacity_MWh": 300, "power_MW": 90, "_note": "test"}
        )
        assert t.enabled is True
        # capacity_MWh/power_MW are extras, not declared fields
        assert not hasattr(t, "capacity_MWh")


# ---------------------------------------------------------------------------
# 7. scenario_to_config
# ---------------------------------------------------------------------------


class TestScenarioToConfig:
    """scenario_to_config() must extract a Config with all sub-components."""

    def test_extracts_config_from_scenario(self) -> None:
        s = ScenarioModel.model_validate(_load_json_scenario("xian"))
        config = scenario_to_config(s)
        assert isinstance(config, Config)
        assert config.meta.id == s.meta.id
        assert config.spatial is s.spatial
        assert config.economic is s.economic
        assert config.demand_source == s.demand_source
        assert config.techno_economic is None

    def test_extracts_config_with_techno_economic(self) -> None:
        s = ScenarioModel.model_validate(_load_json_scenario("xian"))
        te = TechnoEconomicConfig(
            source_params={
                "test_hp": SourceParams(
                    name="test_hp",
                    grade="medium",
                    efficiency=3.0,
                )
            }
        )
        config = scenario_to_config(s, techno_economic=te)
        assert config.techno_economic is te
        assert config.techno_economic.source_params["test_hp"].efficiency == 3.0


# ---------------------------------------------------------------------------
# 8. Primitive model construction
# ---------------------------------------------------------------------------


class TestSourceParams:
    """SourceParams defaults and customisation."""

    def test_default_grade_is_medium(self) -> None:
        sp = SourceParams(name="test")
        assert sp.grade == "medium"
        assert sp.source_type == "new"
        assert sp.fuel_type is None

    def test_custom_source(self) -> None:
        sp = SourceParams(
            name="coal_chp",
            grade="high",
            source_type="must_run",
            capex_CNY_per_kW=5000,
            efficiency=0.35,
            fuel_type="coal",
            emission_factor_tCO2_per_MWh=0.34,
        )
        assert sp.name == "coal_chp"
        assert sp.grade == "high"
        assert sp.emission_factor_tCO2_per_MWh == 0.34


class TestStorageParams:
    """StorageParams defaults and construction."""

    def test_default_storage_type_is_water_tank(self) -> None:
        sp = StorageParams(name="test")
        assert sp.storage_type == "water_tank"
        assert 0 < sp.rte <= 1.0
        assert sp.self_discharge_rate_per_h >= 0

    def test_pit_storage_lower_self_discharge(self) -> None:
        sp = StorageParams(
            name="seasonal_pit",
            storage_type="pit_storage",
            rte=0.70,
            self_discharge_rate_per_h=0.0004,
        )
        assert sp.storage_type == "pit_storage"
        assert sp.rte == 0.70


class TestBuildingArchetype:
    """BuildingArchetype Pydantic model mirrors BuildingParams dataclass."""

    def test_default_values(self) -> None:
        ba = BuildingArchetype()
        assert ba.floor_area_m2 == 100.0
        assert ba.U_wall_W_per_m2K == 1.0
        assert 0 < ba.shgc <= 1.0

    def test_can_convert_to_building_params(self) -> None:
        """BuildingArchetype fields should be compatible with BuildingParams."""
        from thermanexus.physics.building import BuildingParams

        ba = BuildingArchetype(
            floor_area_m2=200.0,
            U_wall_W_per_m2K=0.6,
            ach_total=0.4,
            T_indoor_setpoint=20.0,
        )
        bp = BuildingParams(
            floor_area_m2=ba.floor_area_m2,
            U_wall_W_per_m2K=ba.U_wall_W_per_m2K,
            ach_total=ba.ach_total,
            T_indoor_setpoint=ba.T_indoor_setpoint,
        )
        assert bp.floor_area_m2 == 200.0
        assert bp.U_wall_W_per_m2K == 0.6


# ---------------------------------------------------------------------------
# 9. ZoneConfig with siting and existing_sources
# ---------------------------------------------------------------------------


class TestZoneConfig:
    """ZoneConfig must handle siting and existing_sources as optional."""

    def test_zone_with_siting(self) -> None:
        z = ZoneConfig.model_validate(
            {
                "id": "z1",
                "name": "Zone 1",
                "building_archetypes": [
                    {"type": "residential_heavy", "count": 10, "total_floor_area_m2": 100000}
                ],
                "siting": {
                    "solar_max_mw": 20.0,
                    "water_source_available": True,
                },
            }
        )
        assert z.siting.solar_max_mw == 20.0
        assert z.siting.water_source_available is True
        assert z.siting.borehole_available is False  # default

    def test_zone_with_existing_sources(self) -> None:
        z = ZoneConfig.model_validate(
            {
                "id": "z1",
                "name": "Zone 1",
                "building_archetypes": [],
                "existing_sources": {"coal_chp": 150.0, "gas_boiler": 80.0},
            }
        )
        assert z.existing_sources["coal_chp"] == 150.0
        assert z.existing_sources["gas_boiler"] == 80.0

    def test_zone_without_siting_gets_defaults(self) -> None:
        z = ZoneConfig.model_validate(
            {"id": "z1", "name": "Zone 1", "building_archetypes": []}
        )
        assert z.siting.solar_max_mw == 0.0
        assert z.existing_sources == {}

    def test_building_archetype_ref_construction(self) -> None:
        """BuildingArchetypeRef is a lightweight pointer."""
        ref = BuildingArchetypeRef(
            type="southern_commercial",
            count=15,
            total_floor_area_m2=3860000,
        )
        assert ref.type == "southern_commercial"
        assert ref.count == 15


# ---------------------------------------------------------------------------
# 10. EconomicParams with TOU electricity
# ---------------------------------------------------------------------------


class TestEconomicParams:
    """EconomicParams must support flat and TOU electricity pricing."""

    def test_flat_price_no_profile(self) -> None:
        e = EconomicParams.model_validate(
            {
                "discount_rate": 0.05,
                "fuel_prices": {
                    "natural_gas_CNY_per_MWh": 300,
                    "biomass_CNY_per_MWh": 200,
                    "coal_CNY_per_MWh": 100,
                },
                "electricity_price_CNY_per_MWh": 650,
                "grid_emission_factor_tCO2_per_MWh": 0.58,
            }
        )
        assert e.electricity_price_profile is None
        assert e.carbon_price_CNY_per_tCO2 == 0.0  # default

    def test_with_tou_profile(self) -> None:
        tou = [0.36] * 8 + [0.80] * 8 + [1.06] * 4 + [0.80] * 4
        e = EconomicParams.model_validate(
            {
                "discount_rate": 0.05,
                "fuel_prices": {
                    "natural_gas_CNY_per_MWh": 300,
                    "biomass_CNY_per_MWh": 200,
                    "coal_CNY_per_MWh": 100,
                },
                "electricity_price_CNY_per_MWh": 650,
                "electricity_price_profile": tou,
                "grid_emission_factor_tCO2_per_MWh": 0.58,
                "carbon_price_CNY_per_tCO2": 50.0,
            }
        )
        assert e.electricity_price_profile == tou
        assert len(e.electricity_price_profile) == 24
        assert e.carbon_price_CNY_per_tCO2 == 50.0

    def test_peak_shaving_defaults(self) -> None:
        """以电定热（批次 0.1.40）：调峰补偿默认 0、弃电字段默认 None。"""
        e = EconomicParams.model_validate(
            {
                "discount_rate": 0.05,
                "fuel_prices": {
                    "natural_gas_CNY_per_MWh": 300,
                    "biomass_CNY_per_MWh": 200,
                    "coal_CNY_per_MWh": 100,
                },
                "electricity_price_CNY_per_MWh": 650,
                "grid_emission_factor_tCO2_per_MWh": 0.58,
            }
        )
        assert e.peak_shaving_compensation_CNY_per_MWh == 0.0
        assert e.curtailment_windows is None
        assert e.curtailment_price_CNY_per_MWh is None

    def test_peak_shaving_roundtrip(self) -> None:
        """调峰/弃电字段 JSON roundtrip（弃电字段预留，随层 2 启用）。"""
        e = EconomicParams.model_validate_json(
            '{"discount_rate": 0.05,'
            ' "fuel_prices": {"natural_gas_CNY_per_MWh": 300,'
            ' "biomass_CNY_per_MWh": 200, "coal_CNY_per_MWh": 100},'
            ' "electricity_price_CNY_per_MWh": 650,'
            ' "grid_emission_factor_tCO2_per_MWh": 0.58,'
            ' "peak_shaving_compensation_CNY_per_MWh": 200.0,'
            ' "curtailment_windows": [[0, 24]],'
            ' "curtailment_price_CNY_per_MWh": 50.0}'
        )
        assert e.peak_shaving_compensation_CNY_per_MWh == 200.0
        assert e.curtailment_windows == [[0, 24]]
        assert e.curtailment_price_CNY_per_MWh == 50.0


# ---------------------------------------------------------------------------
# 11. TechnoEconomicConfig and Config
# ---------------------------------------------------------------------------


class TestTechnoEconomicConfig:
    """TechnoEconomicConfig aggregates source and storage catalogues."""

    def test_empty_catalogue(self) -> None:
        te = TechnoEconomicConfig()
        assert te.source_params == {}
        assert te.storage_params == {}

    def test_populated_catalogue(self) -> None:
        te = TechnoEconomicConfig(
            source_params={
                "coal_chp": SourceParams(
                    name="coal_chp",
                    grade="high",
                    source_type="must_run",
                    capex_CNY_per_kW=5000,
                    efficiency=0.35,
                    fuel_type="coal",
                    emission_factor_tCO2_per_MWh=0.34,
                ),
                "air_source_hp": SourceParams(
                    name="air_source_hp",
                    grade="medium",
                    efficiency=3.0,
                ),
            },
            storage_params={
                "water_tank": StorageParams(
                    name="water_tank",
                    storage_type="water_tank",
                    rte=0.88,
                ),
            },
        )
        assert len(te.source_params) == 2
        assert te.source_params["coal_chp"].grade == "high"
        assert te.storage_params["water_tank"].rte == 0.88


class TestConfigConstruction:
    """Config must be constructable from scenario_to_config()."""

    def test_config_all_fields(self) -> None:
        s = ScenarioModel.model_validate(_load_json_scenario("xian"))
        config = scenario_to_config(s)
        assert isinstance(config.meta, ScenarioMeta)
        assert isinstance(config.spatial, SpatialConfig)
        assert isinstance(config.temporal, TemporalConfig)
        assert isinstance(config.comfort, ComfortConfig)
        assert isinstance(config.economic, EconomicParams)
        assert isinstance(config.network_params, NetworkParams)
        assert isinstance(config.technologies, TechnologyConfig)
        assert isinstance(config.optimization, OptimizationConfig)
        assert config.demand_source == "physics"


# ---------------------------------------------------------------------------
# 12. OptimizationConfig.cooling_demand (制冷需求解耦，层 1)
# ---------------------------------------------------------------------------


def test_optimization_config_cooling_demand_default_false() -> None:
    from contracts import OptimizationConfig

    cfg = OptimizationConfig()
    assert cfg.cooling_demand is False


def test_optimization_config_cooling_demand_roundtrip() -> None:
    from contracts import OptimizationConfig

    cfg = OptimizationConfig.model_validate_json(
        '{"cooling_demand": true}'
    )
    assert cfg.cooling_demand is True
    # 正交：与 include_summer_periods 互不影响
    assert cfg.include_summer_periods is False
