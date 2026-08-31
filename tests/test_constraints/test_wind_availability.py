"""S7 wind — LP hourly availability constraint with implicit curtailment.

Tests the C1 capacity-rule extension
``x_out[wind,i,z,t] <= wind_capacity_factor[t] * x_cap[wind,i,z]``
(hourly upper bound, curtailment allowed) in both the base dispatch
(operation LP) and the investment rebuild (T2).
"""

import numpy as np
import pyomo.environ as pyo
import pytest


class DummySiting:
    solar_max_mw = 10.0
    water_source_available = False
    waste_heat_max_mw = 0.0
    aquifer_available = False
    borehole_available = False
    gas_available = True


class DummyZone:
    def __init__(self, zone_id):
        self.id = zone_id
        self.siting = DummySiting()


class DummyNetwork:
    pipes: list = []


class DummyComfort:
    T_min = 18
    T_max = 22


class DummyNetworkParams:
    heat_loss_coefficient_W_per_mK_default = 0.6
    supply_temp_C = 55
    ground_temp_C = 10
    emission_type = "floor_heating"
    heating_curve = None


class DummyFuel:
    coal_CNY_per_MWh = 120
    natural_gas_CNY_per_MWh = 200
    biomass_CNY_per_MWh = 150


class DummyEconomic:
    discount_rate = 0.05
    carbon_price_CNY_per_tCO2 = 0.0
    grid_emission_factor_tCO2_per_MWh = 0.5
    electricity_price_CNY_per_MWh = 650
    fuel_prices = DummyFuel()


class DummyTechOverride:
    def __init__(self, enabled=True):
        self.enabled = enabled
        self.is_existing = False
        self.overrides = {}


class DummyTech:
    def __init__(self, source_ids, storage_ids):
        self.sources = {s: DummyTechOverride() for s in source_ids}
        self.storage = {s: DummyTechOverride() for s in storage_ids}


class DummyConfig:
    def __init__(self, source_ids=("wind_heat", "gas_boiler")):
        self.spatial = type("Sp", (), {
            "zones": [DummyZone("z1")],
            "network": DummyNetwork(),
        })()
        self.technologies = DummyTech(list(source_ids), [])
        self.comfort = DummyComfort()
        self.network_params = DummyNetworkParams()
        self.economic = DummyEconomic()
        self.techno_economic = None


def _wind_tiny_model():
    """Minimal model: T, Z, I, x_out, x_new + wind params/set."""
    m = pyo.ConcreteModel("wind_avail_test")
    m.T = pyo.Set(initialize=[0, 1, 2])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["wind_heat", "gas_boiler"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.wind_capacity_factor = pyo.Param(
        m.T, initialize={0: 0.5, 1: 0.1, 2: 1.0}
    )
    m.wind_sources = pyo.Set(initialize=["wind_heat"])
    return m


def _cfg_with_wind_catalogue(config: DummyConfig) -> DummyConfig:
    """Attach a techno-economic catalogue marking wind_heat as fuel=wind."""
    from contracts import SourceParams, TechnoEconomicConfig

    config.techno_economic = TechnoEconomicConfig(
        source_params={
            "wind_heat": SourceParams(
                name="wind_heat", grade="low", source_type="new",
                fuel_type="wind", emission_factor_tCO2_per_MWh=0.0,
            ),
            "gas_boiler": SourceParams(
                name="gas_boiler", grade="high", source_type="existing",
                fuel_type="natural_gas", emission_factor_tCO2_per_MWh=0.0,
            ),
        }
    )
    return config


class TestHourlyUpperBound:
    """C1 with wind sources: x_out <= cf[t] * x_cap."""

    @pytest.fixture
    def model(self):
        m = _wind_tiny_model()
        import thermanexus.optimization.constraints._capacity  # noqa: F401
        from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

        cfg = _cfg_with_wind_catalogue(DummyConfig())
        dummy_input = type("MI", (), {
            "n_timesteps": 3, "n_zones": 1, "n_sources": 2,
            "demand": None, "T_ambient": None,
        })()
        CONSTRAINT_REGISTRY["capacity"](m, cfg, dummy_input)
        return m

    def test_low_availability_restricts_output(self, model):
        """cf[t]=0.5, x_new=100 -> x_out <= 50 at t=0."""
        model.x_new["wind_heat", "z1"].fix(100.0)
        model.x_out[0, "wind_heat", "z1"].fix(60.0)
        body = pyo.value(model.capacity_limit[0, "wind_heat", "z1"].body)
        assert body > 0  # 60 - 0.5*100 -> violated

        model.x_out[0, "wind_heat", "z1"].fix(50.0)
        body = pyo.value(model.capacity_limit[0, "wind_heat", "z1"].body)
        assert body <= 0  # exactly at the hourly bound

    def test_curtailment_is_legal(self, model):
        """Output may sit strictly below the hourly bound — nothing forces
        the turbine to run at its availability limit."""
        model.x_new["wind_heat", "z1"].fix(100.0)
        # t=1: cf=0.1 -> bound 10 MW; dispatch only 5 MW (curtailed)
        model.x_out[1, "wind_heat", "z1"].fix(5.0)
        body = pyo.value(model.capacity_limit[1, "wind_heat", "z1"].body)
        assert body <= 0
        # zero output is also fine (no must-run for wind)
        model.x_out[1, "wind_heat", "z1"].fix(0.0)
        body = pyo.value(model.capacity_limit[1, "wind_heat", "z1"].body)
        assert body <= 0

    def test_rated_hour_full_capacity(self, model):
        """cf[t]=1.0 at t=2 -> x_out <= x_new (ordinary capacity bound)."""
        model.x_new["wind_heat", "z1"].fix(80.0)
        model.x_out[2, "wind_heat", "z1"].fix(80.0)
        body = pyo.value(model.capacity_limit[2, "wind_heat", "z1"].body)
        assert body <= 0
        model.x_out[2, "wind_heat", "z1"].fix(81.0)
        body = pyo.value(model.capacity_limit[2, "wind_heat", "z1"].body)
        assert body > 0

    def test_non_wind_source_unaffected(self, model):
        """Gas boiler keeps the plain x_out <= x_new bound."""
        model.x_new["gas_boiler", "z1"].fix(200.0)
        model.x_out[0, "gas_boiler", "z1"].fix(200.0)
        body = pyo.value(model.capacity_limit[0, "gas_boiler", "z1"].body)
        assert body <= 0


class TestNoWindFactorFallback:
    """Without wind_capacity_factor the plain capacity bound applies."""

    def test_model_without_wind_param_is_plain_capacity(self):
        from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

        m = pyo.ConcreteModel("no_wind")
        m.T = pyo.Set(initialize=[0])
        m.Z = pyo.Set(initialize=["z1"])
        m.I = pyo.Set(initialize=["wind_heat"])
        m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
        m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)

        cfg = _cfg_with_wind_catalogue(DummyConfig(source_ids=("wind_heat",)))
        dummy_input = type("MI", (), {
            "n_timesteps": 1, "n_zones": 1, "n_sources": 1,
            "demand": None, "T_ambient": None,
        })()
        CONSTRAINT_REGISTRY["capacity"](m, cfg, dummy_input)

        m.x_new["wind_heat", "z1"].fix(100.0)
        m.x_out[0, "wind_heat", "z1"].fix(100.0)
        body = pyo.value(m.capacity_limit[0, "wind_heat", "z1"].body)
        assert body <= 0  # no hourly factor applied -> 100 <= 100


class TestInvestmentLPWindDispatch:
    """Full investment LP with wind_heat: hourly bound active at optimum,
    wind capacity is an investment decision, curtailment occurs."""

    def _config_and_input(self):
        from contracts import (
            ModelInput,
            SourceParams,
            TechnoEconomicConfig,
        )

        config = _cfg_with_wind_catalogue(DummyConfig())
        config.techno_economic = TechnoEconomicConfig(
            source_params={
                "wind_heat": SourceParams(
                    name="wind_heat", grade="low", source_type="new",
                    capex_CNY_per_kW=100.0, opex_fixed_CNY_per_kW_year=0.0,
                    opex_variable_CNY_per_MWh=0.0, lifetime_years=20,
                    efficiency=1.0, ramp_rate_pct_per_h=1.0, min_load_pct=0.0,
                    max_load_mw=200.0, fuel_type="wind",
                    emission_factor_tCO2_per_MWh=0.0,
                ),
                "gas_boiler": SourceParams(
                    name="gas_boiler", grade="high", source_type="existing",
                    capex_CNY_per_kW=0.0, opex_fixed_CNY_per_kW_year=0.0,
                    opex_variable_CNY_per_MWh=8.0, lifetime_years=20,
                    efficiency=0.85, ramp_rate_pct_per_h=0.5, min_load_pct=0.1,
                    max_load_mw=200.0, fuel_type="natural_gas",
                    emission_factor_tCO2_per_MWh=0.0,
                ),
            }
        )
        config.technologies.sources["wind_heat"].overrides = {
            "max_capacity_mw": 200.0
        }
        config.temporal = type("T", (), {
            "heating_season": type(
                "HS", (), {"start": "11-15", "end": "03-15"}
            )()
        })()

        n_days = 3
        n_t = 24 * n_days
        cf = np.tile([0.5, 0.1, 1.0], n_t // 3).astype(float)
        demand = np.tile([20.0, 50.0, 50.0], n_t // 3).astype(float)
        mi = ModelInput(
            demand=demand.reshape(n_t, 1),
            T_ambient=np.full(n_t, -5.0),
            solar_irradiance=np.zeros(n_t),
            electricity_price=np.full(n_t, 650.0),
            zone_ids=["z1"],
            source_ids=["wind_heat", "gas_boiler"],
            storage_ids=[],
            timesteps=list(range(n_t)),
            cluster_weights=[1.0, 1.0, 1.0],
            wind_capacity_factor=cf,
        )
        return config, mi

    def test_lp_optimal_with_wind_and_curtailment(self):
        from thermanexus.optimization.investment import build_investment_model
        from thermanexus.optimization.solver import solve

        config, mi = self._config_and_input()
        model = build_investment_model(config, mi)
        result = solve(model, objective="cost", solver_timeout_s=60)
        assert result.status == "optimal", f"Got status: {result.status}"

        wind_cap = pyo.value(model.x_new["wind_heat", "z1"])
        assert wind_cap > 0.0  # wind is a positive investment decision

        # Hourly availability bound holds at the optimum.
        for t in mi.timesteps:
            bound = pyo.value(model.wind_capacity_factor[t]) * wind_cap
            xw = pyo.value(model.x_out[t, "wind_heat", "z1"])
            assert xw <= bound + 1e-6, f"t={t}: x_out={xw} > cf*x_new={bound}"

        # Curtailment: at low-demand hours (t%3==0) wind potential exceeds
        # demand and the LP leaves the hourly bound slack.
        t0 = 0
        potential = pyo.value(model.wind_capacity_factor[t0]) * wind_cap
        assert pyo.value(model.x_out[t0, "wind_heat", "z1"]) < potential - 1e-6
