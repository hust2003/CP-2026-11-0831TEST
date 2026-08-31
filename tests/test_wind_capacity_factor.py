"""S7 wind integration — hourly wind capacity factor + ModelInput injection.

Tests the pure power-curve function (``wind_capacity_factor`` in
``thermanexus.data.weather``), the ``ModelInput.wind_capacity_factor``
field assembly, and the ``wind_heat`` catalogue entry (S7 T1).
"""
from datetime import datetime

import numpy as np
import pytest

from contracts import ModelInput, load_techno_economic
from thermanexus.data.pipeline import assemble_model_input
from thermanexus.data.weather import WeatherData, wind_capacity_factor


class TestWindCapacityFactorCurve:
    """Piecewise monotone power curve: cut-in 3 / rated 12 / cut-out 25 m/s."""

    def test_below_cut_in_zero(self):
        f = wind_capacity_factor(np.array([0.0, 1.0, 2.0]))
        np.testing.assert_array_equal(f, np.zeros(3))

    def test_above_cut_out_zero(self):
        f = wind_capacity_factor(np.array([26.0, 30.0, 40.0]))
        np.testing.assert_array_equal(f, np.zeros(3))

    def test_above_rated_full(self):
        # 10m speeds whose HUB-height (x1.346 at 80 m) values sit in the
        # rated plateau [12, 25] m/s.
        f = wind_capacity_factor(np.array([9.0, 10.0, 12.0, 15.0]))
        np.testing.assert_array_equal(f, np.ones(4))

    def test_rated_boundary_full_and_cutout_zero(self):
        # hub height exactly at rated -> 1; hub just above cut-out -> 0
        v_rated_10m = 12.0 / (8 ** (1 / 7))
        v_cutout_10m = 25.0 / (8 ** (1 / 7))
        f = wind_capacity_factor(np.array([v_rated_10m, v_cutout_10m + 0.5]))
        assert f[0] == pytest.approx(1.0)
        assert f[1] == pytest.approx(0.0)

    def test_ramp_region_monotone_between_0_and_1(self):
        v = np.linspace(3.0, 12.0, 100)
        f = wind_capacity_factor(v)
        assert np.all((f >= 0.0) & (f <= 1.0))
        assert np.all(np.diff(f) >= 0.0)
        # strictly increasing inside the ramp region (hub height < rated)
        ramp_only = v < 12.0 / (8 ** (1 / 7))
        assert np.all(np.diff(f[ramp_only]) > 0.0)

    def test_spot_check_linear_ramp_value(self):
        """v_hub = v_10 x (80/10)^(1/7); CF = (v_hub - 3)/(12 - 3)."""
        f = wind_capacity_factor(np.array([3.0]))
        v_hub = 3.0 * (80.0 / 10.0) ** (1.0 / 7.0)
        assert f[0] == pytest.approx((v_hub - 3.0) / 9.0)

    def test_higher_hub_height_raises_factor(self):
        v10 = np.array([5.0, 6.0, 7.0])
        f80 = wind_capacity_factor(v10, hub_height_m=80.0)
        f120 = wind_capacity_factor(v10, hub_height_m=120.0)
        assert np.all(f120 >= f80)
        assert np.any(f120 > f80)

    def test_custom_ramp_exponent_sharpens_curve(self):
        v = np.array([6.0])
        f1 = wind_capacity_factor(v, ramp_exponent=1.0)
        f3 = wind_capacity_factor(v, ramp_exponent=3.0)
        assert f3 < f1

    def test_shape_and_range_vectorized(self):
        rng = np.random.default_rng(7)
        v = rng.uniform(0, 30, size=8760)
        f = wind_capacity_factor(v)
        assert f.shape == (8760,)
        assert np.all((f >= 0.0) & (f <= 1.0))


class TestModelInputWindFactor:
    """assemble_model_input injects hourly wind capacity factor [T]."""

    def test_field_present_and_matches_curve(self):
        n = 48
        ws = np.linspace(1.0, 18.0, n)
        weather = WeatherData(
            timestamps=[datetime(2026, 1, 15, h % 24) for h in range(n)],
            T_out=np.full(n, -3.0),
            GHI=np.zeros(n),
            DNI=None,
            DHI=None,
            relative_humidity=np.full(n, 0.5),
            wind_speed=ws,
            ground_temp=np.full(n, 5.0),
        )
        demand_dict = {(t, "zone_a"): 100.0 for t in range(n)}
        from contracts import (
            ComfortConfig,
            Config,
            EconomicParams,
            FuelPrices,
            HeatingSeason,
            NetworkConfig,
            NetworkParams,
            OptimizationConfig,
            ScenarioMeta,
            SpatialConfig,
            TechnologyConfig,
            TemporalConfig,
            ZoneConfig,
        )

        config = Config(
            meta=ScenarioMeta(id="t", name="T"),
            spatial=SpatialConfig(
                zones=[ZoneConfig(id="zone_a", name="A")],
                network=NetworkConfig(pipes=[]),
                heat_source_sites=[],
            ),
            temporal=TemporalConfig(
                heating_season=HeatingSeason(start="11-15", end="03-15"),
                n_typical_days=12,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices=FuelPrices(
                    natural_gas_CNY_per_MWh=300.0,
                    biomass_CNY_per_MWh=200.0,
                    coal_CNY_per_MWh=150.0,
                ),
                electricity_price_CNY_per_MWh=600.0,
                grid_emission_factor_tCO2_per_MWh=0.57,
            ),
            network_params=NetworkParams(),
            technologies=TechnologyConfig(sources={}, storage={}),
            optimization=OptimizationConfig(),
        )
        mi = assemble_model_input(config=config, weather=weather, demand_dict=demand_dict)

        assert mi.wind_capacity_factor is not None
        assert mi.wind_capacity_factor.shape == (n,)
        np.testing.assert_allclose(
            mi.wind_capacity_factor, wind_capacity_factor(ws), rtol=1e-12
        )
        assert mi.validate_shapes() == []

    def test_slice_time_preserves_wind_factor(self):
        n = 96
        ws = np.linspace(2.0, 16.0, n)
        weather = WeatherData(
            timestamps=[datetime(2026, 1, 15, h % 24) for h in range(n)],
            T_out=np.full(n, 0.0),
            GHI=np.zeros(n),
            DNI=None,
            DHI=None,
            relative_humidity=np.full(n, 0.5),
            wind_speed=ws,
            ground_temp=np.full(n, 5.0),
        )
        from contracts import (
            ComfortConfig,
            Config,
            EconomicParams,
            FuelPrices,
            HeatingSeason,
            NetworkConfig,
            NetworkParams,
            OptimizationConfig,
            ScenarioMeta,
            SpatialConfig,
            TechnologyConfig,
            TemporalConfig,
            ZoneConfig,
        )

        config = Config(
            meta=ScenarioMeta(id="t", name="T"),
            spatial=SpatialConfig(
                zones=[ZoneConfig(id="zone_a", name="A")],
                network=NetworkConfig(pipes=[]),
                heat_source_sites=[],
            ),
            temporal=TemporalConfig(
                heating_season=HeatingSeason(start="11-15", end="03-15"),
                n_typical_days=12,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices=FuelPrices(
                    natural_gas_CNY_per_MWh=300.0,
                    biomass_CNY_per_MWh=200.0,
                    coal_CNY_per_MWh=150.0,
                ),
                electricity_price_CNY_per_MWh=600.0,
                grid_emission_factor_tCO2_per_MWh=0.57,
            ),
            network_params=NetworkParams(),
            technologies=TechnologyConfig(sources={}, storage={}),
            optimization=OptimizationConfig(),
        )
        demand_dict = {(t, "zone_a"): 100.0 for t in range(n)}
        mi = assemble_model_input(config=config, weather=weather, demand_dict=demand_dict)
        sub = mi.slice_time(10, 34)
        assert sub.wind_capacity_factor is not None
        assert sub.wind_capacity_factor.shape == (24,)
        np.testing.assert_allclose(
            sub.wind_capacity_factor, wind_capacity_factor(ws[10:34])
        )


class TestWindHeatCatalogue:
    """techno_economic.json source_params gains wind_heat (S7 T1)."""

    def test_wind_heat_entry_present_with_spec_fields(self):
        te = load_techno_economic()
        assert "wind_heat" in te.source_params
        wh = te.source_params["wind_heat"]
        assert wh.source_type == "new"
        assert wh.grade == "low"
        assert wh.fuel_type == "wind"
        assert wh.emission_factor_tCO2_per_MWh == 0.0
        assert wh.max_load_mw > 0.0
        assert wh.efficiency > 0.0
        assert wh.lifetime_years > 0


class TestSliceTimeCoolingMask:
    """ModelInput.slice_time 必须传播 cooling_mask（否则 _cooling_gate 静默 no-op）。"""

    def _mi_with_mask(self, cooling_mask=None):
        return ModelInput(
            demand=np.zeros((48, 1)),
            T_ambient=np.zeros(48),
            solar_irradiance=np.zeros(48),
            electricity_price=np.zeros(48),
            zone_ids=["z1"],
            source_ids=["absorption_chiller"],
            storage_ids=[],
            timesteps=list(range(48)),
            cooling_mask=cooling_mask,
        )

    def test_slice_propagates_mask(self):
        mask = np.array([0.0] * 24 + [1.0] * 24)
        sub = self._mi_with_mask(cooling_mask=mask).slice_time(12, 36)
        assert sub.cooling_mask is not None
        assert len(sub.cooling_mask) == 24
        assert sub.cooling_mask[:12].tolist() == [0.0] * 12
        assert sub.cooling_mask[12:].tolist() == [1.0] * 12

    def test_slice_without_mask_stays_none(self):
        assert self._mi_with_mask().slice_time(0, 24).cooling_mask is None
