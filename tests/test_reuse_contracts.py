"""利旧评分 + 换热站合约模型测试。"""

from contracts import (
    ComfortConfig,
    EconomicParams,
    FuelPrices,
    HeatingSeason,
    LegacyNetworkConfig,
    NetworkConfig,
    NetworkParams,
    OptimizationConfig,
    ReuseScoringConfig,
    ScenarioMeta,
    ScenarioModel,
    SourceParams,
    SpatialConfig,
    SubstationDef,
    TechnologyConfig,
    TemporalConfig,
    ZoneConfig,
    scenario_to_config,
)


def _make_minimal_scenario(
    substations: list[SubstationDef] | None = None,
    reuse_scoring: ReuseScoringConfig | None = None,
) -> ScenarioModel:
    """Build a minimal valid ScenarioModel for mapping tests."""
    return ScenarioModel(
        meta=ScenarioMeta(id="s1", name="s1"),
        spatial=SpatialConfig(
            zones=[ZoneConfig(id="z1", name="z1")],
            network=NetworkConfig(pipes=[]),
        ),
        temporal=TemporalConfig(
            heating_season=HeatingSeason(start="11-15", end="03-01")
        ),
        comfort=ComfortConfig(),
        economic=EconomicParams(
            discount_rate=0.05,
            fuel_prices=FuelPrices(
                natural_gas_CNY_per_MWh=200.0,
                biomass_CNY_per_MWh=180.0,
                coal_CNY_per_MWh=120.0,
            ),
            electricity_price_CNY_per_MWh=600.0,
            grid_emission_factor_tCO2_per_MWh=0.6,
        ),
        network_params=NetworkParams(),
        technologies=TechnologyConfig(sources={}, storage={}),
        optimization=OptimizationConfig(),
        substations=substations or [],
        reuse_scoring=reuse_scoring or ReuseScoringConfig(),
    )


def test_substation_roundtrip_camel_case() -> None:
    sub = SubstationDef(
        id="st_01",
        zone_id="zone_a",
        capacity_MW=50.0,
        is_existing=True,
        replacement_value_CNY=3_000_000.0,
        heat_loss_pct=0.03,
        delta_T_ratio=1.4,
    )
    data = sub.model_dump(by_alias=True)
    assert data == {
        "id": "st_01",
        "zoneId": "zone_a",
        "capacityMw": 50.0,
        "isExisting": True,
        "replacementValueCny": 3_000_000.0,
        "heatLossPct": 0.03,
        "deltaTRatio": 1.4,
    }
    assert SubstationDef.model_validate(data) == sub


def test_reuse_scoring_defaults_all_none() -> None:
    cfg = ReuseScoringConfig()
    assert cfg.spatial_weight is None
    assert cfg.temporal_weight is None
    assert cfg.temperature_weight is None
    assert cfg.economic_weight is None


def test_source_params_new_fields_default_off() -> None:
    sp = SourceParams(name="geo_well")
    assert sp.distance_to_network_m == 0.0
    assert sp.intermittent is False


def test_network_config_replacement_fields() -> None:
    nc = NetworkConfig(pipes=[], pipe_replacement_cost_CNY_per_m=20_000.0)
    assert nc.pipe_lifetime_years == 30
    assert nc.pipe_replacement_cost_CNY_per_m == 20_000.0


def test_legacy_network_extension_cost_field_default_none() -> None:
    ln = LegacyNetworkConfig(
        pipes=[], max_heat_transfer_mw=100.0, supply_temp_c=110.0
    )
    assert ln.pipe_unit_cost_CNY_per_MW_m is None


def test_scenario_to_config_maps_reuse_fields() -> None:
    """scenario_to_config() 必须把 substations/reuse_scoring 映射进扁平 Config。"""
    sub = SubstationDef(id="st_01", zone_id="z1", capacity_MW=50.0)
    scoring = ReuseScoringConfig(spatial_weight=0.4)
    scenario = _make_minimal_scenario([sub], scoring)
    config = scenario_to_config(scenario)
    assert config.substations == [sub]
    assert config.reuse_scoring is scenario.reuse_scoring
    assert config.reuse_scoring.spatial_weight == 0.4


def test_config_reuse_fields_default_empty() -> None:
    """未显式设置时 Config 的利旧字段回落为默认空值。"""
    config = scenario_to_config(_make_minimal_scenario())
    assert config.substations == []
    assert config.reuse_scoring.spatial_weight is None
