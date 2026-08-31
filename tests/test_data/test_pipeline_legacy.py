"""Task 9 — existing_pipe_capacity 注入。"""

import numpy as np

from contracts import Config
from contracts.scenario import (
    ComfortConfig,
    EconomicParams,
    FuelPrices,
    HeatingSeason,
    LegacyNetworkConfig,
    NetworkConfig,
    NetworkParams,
    OptimizationConfig,
    ScenarioMeta,
    SpatialConfig,
    TechnologyConfig,
    TemporalConfig,
    ZoneConfig,
)
from thermanexus.data.pipeline import assemble_model_input
from thermanexus.data.weather import WeatherData


def _fake_weather() -> WeatherData:
    return WeatherData(
        timestamps=[],
        T_out=np.zeros(24),
        GHI=np.zeros(24),
        DNI=np.zeros(24),
        DHI=np.zeros(24),
        relative_humidity=np.zeros(24),
        wind_speed=np.zeros(24),
        ground_temp=np.zeros(24),
    )


def _minimal_config(per_zone: list[float] | None) -> Config:
    zones = [
        ZoneConfig(id="0", name="z0"),
        ZoneConfig(id="1", name="z1"),
    ]
    legacy = LegacyNetworkConfig(
        pipes=[],
        max_heat_transfer_mw=100.0,
        supply_temp_c=95.0,
        per_zone_remaining_capacity_mw=per_zone,
    )
    return Config(
        meta=ScenarioMeta(id="test", name="test"),
        spatial=SpatialConfig(
            zones=zones,
            network=NetworkConfig(pipes=[]),
        ),
        temporal=TemporalConfig(
            heating_season=HeatingSeason(start="11-15", end="03-15"),
        ),
        comfort=ComfortConfig(),  # 全默认（T_min=18, T_max=22）
        economic=EconomicParams(
            discount_rate=0.05,
            fuel_prices=FuelPrices(
                natural_gas_CNY_per_MWh=300.0,
                biomass_CNY_per_MWh=200.0,
                coal_CNY_per_MWh=150.0,
            ),
            electricity_price_CNY_per_MWh=500.0,
            grid_emission_factor_tCO2_per_MWh=0.57,
        ),
        network_params=NetworkParams(),
        technologies=TechnologyConfig(sources={}, storage={}),
        optimization=OptimizationConfig(),
        legacy_network=legacy,
    )


def test_legacy_none_keeps_c17_dormant():
    mi = assemble_model_input(_minimal_config(None), _fake_weather(), {})
    assert mi.existing_pipe_capacity is None


def test_legacy_values_injected():
    mi = assemble_model_input(
        _minimal_config([182.3, 95.6]), _fake_weather(), {}
    )
    assert mi.existing_pipe_capacity is not None
    assert np.allclose(mi.existing_pipe_capacity, [182.3, 95.6])
