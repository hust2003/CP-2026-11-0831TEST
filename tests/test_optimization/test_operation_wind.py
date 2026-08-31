"""S7 wind — fix_capacities must preserve the hourly availability factor.

Regression (S7 review P1): the C1 ``capacity`` factory binds wind sources
hourly (``x_out <= wind_capacity_factor[t] * x_capacity``), but
``fix_capacities`` deleted and rebuilt ``capacity_limit`` without the
factor — so the operation LP and the MPC LP treated wind as a fully
dispatchable source (overstating wind output).  These tests pin the
factor to the rebuilt constraint in both paths.
"""

import numpy as np
import pyomo.environ as pyo

from contracts import ModelInput


class DummyPipe:
    def __init__(self, from_z, to_z, length):
        self.from_zone = from_z
        self.to_zone = to_z
        self.length_m = length


class DummyNetwork:
    pipes: list = []


class DummyComfort:
    T_min = 18
    T_max = 22


class DummyNetworkParams:
    heat_loss_coefficient_W_per_mK_default = 0.6
    supply_temp_C = 110
    ground_temp_C = 10
    emission_type = "radiator"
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


class DummySiting:
    solar_max_mw = 10.0
    water_source_available = True
    waste_heat_max_mw = 0.0
    aquifer_available = False
    borehole_available = False
    gas_available = True


class DummyZone:
    def __init__(self, zone_id):
        self.id = zone_id
        self.siting = DummySiting()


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
    def __init__(self, zone_ids, source_ids, storage_ids):
        self.spatial = type("Sp", (), {
            "zones": [DummyZone(z) for z in zone_ids],
            "network": DummyNetwork(),
            "heat_source_sites": [],
        })()
        self.technologies = DummyTech(source_ids, storage_ids)
        self.comfort = DummyComfort()
        self.network_params = DummyNetworkParams()
        self.economic = DummyEconomic()
        self.techno_economic = None


def _wind_model_input(n_t: int = 6) -> ModelInput:
    """Minimal operation-style ModelInput with hourly wind availability."""
    cf = np.tile([0.5, 0.1, 1.0], n_t // 3 + 1)[:n_t].astype(float)
    return ModelInput(
        demand=np.full((n_t, 1), 60.0),
        T_ambient=np.full(n_t, 10.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=["z1"],
        source_ids=["wind_heat", "gas_boiler"],
        storage_ids=[],
        timesteps=list(range(n_t)),
        wind_capacity_factor=cf,
    )


class TestFixCapacitiesPreservesWindFactor:
    """Operation LP: the rebuilt capacity_limit keeps the hourly bound."""

    def _model(self, n_t: int = 6):
        from thermanexus.optimization.operation import build_operation_model

        config = DummyConfig(["z1"], ["wind_heat", "gas_boiler"], [])
        mi = _wind_model_input(n_t=n_t)
        capacities = {
            "wind_heat": {"z1": 100.0},
            "gas_boiler": {"z1": 200.0},
        }
        model = build_operation_model(config, mi, capacities)
        assert hasattr(model, "wind_sources")
        assert "wind_heat" in model.wind_sources
        return model

    def test_wind_hourly_bound_survives_fix_capacities(self):
        """x_out[t,wind] <= cf[t] * x_capacity[wind] must hold after the
        delete-and-rebuild — the bound equals cf[t]*cap, and one MW above
        it violates the constraint (reviewer repro: after fix_capacities
        the upper became plain 100.0 instead of 0.5*100)."""
        model = self._model(n_t=6)
        cap = pyo.value(model.x_capacity["wind_heat", "z1"])

        for t in model.T:
            bound = pyo.value(model.wind_capacity_factor[t]) * cap
            c = model.capacity_limit[t, "wind_heat", "z1"]
            model.x_out[t, "wind_heat", "z1"].fix(bound)
            assert pyo.value(c.body) <= pyo.value(c.upper) + 1e-6, (
                f"t={t}: dispatch at bound violated"
            )
            model.x_out[t, "wind_heat", "z1"].fix(bound + 1.0)
            assert pyo.value(c.body) > pyo.value(c.upper) + 1e-6, (
                f"t={t}: hourly bound {bound} not enforced — upper is "
                f"{pyo.value(c.upper)} (wind factor dropped by fix_capacities)"
            )

    def test_non_wind_source_keeps_plain_capacity(self):
        """Gas boiler keeps x_out <= x_capacity (no hourly factor)."""
        model = self._model(n_t=3)
        cap = pyo.value(model.x_capacity["gas_boiler", "z1"])

        c = model.capacity_limit[0, "gas_boiler", "z1"]
        model.x_out[0, "gas_boiler", "z1"].fix(cap)
        assert pyo.value(c.body) <= pyo.value(c.upper) + 1e-6
        model.x_out[0, "gas_boiler", "z1"].fix(cap + 1.0)
        assert pyo.value(c.body) > pyo.value(c.upper) + 1e-6


class TestMPCLPWindFactor:
    """MPC LP mode (mpc.py _step_lp) shares fix_capacities — the first-hour
    dispatch must respect cf[t] * capacity."""

    def test_lp_step_dispatch_respects_hourly_wind_bound(self):
        from thermanexus.control.mpc import MPCController, MPCState

        n_t = 48
        cf = np.tile([0.5, 0.1, 1.0], n_t // 3 + 1)[:n_t].astype(float)
        config = DummyConfig(["z1"], ["wind_heat", "gas_boiler"], [])
        mi = ModelInput(
            demand=np.full((n_t, 1), 60.0),  # > cf[0]*100 = 50 MW at t=0
            T_ambient=np.full(n_t, 10.0),
            solar_irradiance=np.zeros(n_t),
            electricity_price=np.full(n_t, 650.0),
            zone_ids=["z1"],
            source_ids=["wind_heat", "gas_boiler"],
            storage_ids=[],
            timesteps=list(range(n_t)),
            wind_capacity_factor=cf,
        )
        # 容量注入已落地（1b9f740：_step_lp 注入投资解容量）——本测试无投资
        # 解，走 MPCController 构造注入路径（生产同一条 `_mpc_capacities` 链），
        # 钉小容量使 t=0 风力上限起效（cf=0.5, cap=100 -> 50 MW < demand 60 MW）。
        # （旧版 monkeypatch 的 2 参 lambda 与新 3 参调用位签名失配——
        # TypeError 被 step() 宽 except 吞掉恒 fallback，2026-08-10 修复。）
        controller = MPCController(
            config,
            mode="lp",
            capacities={"wind_heat": {"z1": 100.0}, "gas_boiler": {"z1": 200.0}},
        )
        result = controller.step(
            MPCState(T_indoor=[20.0], soc=[], T_out_recent=[-5.0]),
            t=0,
            model_input=mi,
        )

        assert result.status == "optimal", f"Got status: {result.status}"
        wind_dispatch = result.dispatch["wind_heat"]["z1"]
        bound = cf[0] * 100.0  # 50 MW
        assert wind_dispatch <= bound + 1e-6, (
            f"wind dispatch {wind_dispatch} exceeds hourly bound {bound}"
        )
