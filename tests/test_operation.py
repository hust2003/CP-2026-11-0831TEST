"""build_operation_model 的集成测试。"""

import numpy as np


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
        self.overrides_enabled = []


class DummyTech:
    def __init__(self, source_ids, storage_ids):
        self.sources = {s: DummyTechOverride() for s in source_ids}
        self.storage = {s: DummyTechOverride() for s in storage_ids}


class DummyConfig:
    def __init__(self, zone_ids, source_ids, storage_ids):
        self.spatial = type("Sp", (), {
            "zones": [DummyZone(z) for z in zone_ids],
            "network": DummyNetwork(),
        })()
        self.technologies = DummyTech(source_ids, storage_ids)
        self.comfort = DummyComfort()
        self.network_params = DummyNetworkParams()
        self.economic = DummyEconomic()
        self.techno_economic = None


def test_operation_model_feasible():
    """Operation LP with fixed capacities should be feasible."""
    from contracts import ModelInput
    from thermanexus.optimization.operation import build_operation_model
    from thermanexus.optimization.solver import solve

    zone_ids = ["z1"]
    source_ids = ["coal_chp"]
    storage_ids: list[str] = []
    n_t = 6

    config = DummyConfig(zone_ids, source_ids, storage_ids)

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 80,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )

    capacities = {"coal_chp": {"z1": 100.0}}
    model = build_operation_model(config, mi, capacities)
    assert hasattr(model, "x_capacity")

    result = solve(model, objective="cost", solver_timeout_s=30)
    assert result.status == "optimal", f"Got status: {result.status}"
    assert result.objective is not None and result.objective > 0


def test_operation_capacity_binding():
    """Capacity limit must be enforced (regression: x_capacity replacement).

    With two sources where one has zero fuel cost (solar_thermal) and a
    capped fuel-costly source (coal_chp), the LP must NOT be able to
    push unlimited dispatch through solar_thermal — the capacity_limit
    constraint must bind at the configured value.  Before the fix, the
    old ``x_capacity`` object (default 1e9) was still referenced by the
    compiled constraint, so capacity was effectively unbounded.
    """
    import pyomo.environ as pyo

    from contracts import ModelInput
    from thermanexus.optimization.operation import build_operation_model
    from thermanexus.optimization.solver import solve

    zone_ids = ["z1"]
    source_ids = ["coal_chp", "solar_thermal"]
    storage_ids: list[str] = []
    n_t = 6
    cap = 50.0  # both sources capped at 50 MW

    config = DummyConfig(zone_ids, source_ids, storage_ids)

    # Demand (80 MW) exceeds single-source cap (50 MW) → both sources needed.
    # Use T_ambient = 10°C so solar_thermal (low grade, t_max=55°C) remains
    # feasible per the supply_temp (C6) constraint: at 10°C ambient the
    # heating curve requires ~49°C supply, which solar_thermal can meet.
    # At -5°C ambient the required supply temp (~76°C) would exceed
    # solar_thermal's t_max and the C6 constraint would zero out its dispatch,
    # making the LP infeasible (only coal_chp's 50 MW left vs 80 MW demand).
    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 80.0,
        T_ambient=np.full(n_t, 10.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )

    capacities = {
        "coal_chp": {"z1": cap},
        "solar_thermal": {"z1": cap},
    }
    model = build_operation_model(config, mi, capacities)

    # Sanity: the installed capacity param must reflect the configured value.
    assert pyo.value(model.x_capacity["solar_thermal", "z1"]) == cap

    result = solve(model, objective="cost", solver_timeout_s=30)
    assert result.status == "optimal", f"Got status: {result.status}"

    # solar_thermal (zero fuel cost) is preferred but capped at 50 MW.
    # Its dispatch must NEVER exceed the configured capacity.
    for t in model.T:
        dispatch = pyo.value(model.x_out[t, "solar_thermal", "z1"])
        assert dispatch <= cap + 1e-6, (
            f"solar_thermal dispatch {dispatch} exceeds cap {cap} at t={t}"
        )
    # coal_chp must pick up the remainder (demand 80 - solar_max 50 = 30).
    assert pyo.value(model.x_out[0, "coal_chp", "z1"]) >= 30.0 - 1e-6


def test_fix_storage_cold_storage_keeps_zone_power_and_mask():
    """T7b: fix_storage 传 storage_capacities——cold_storage 保 zone 功率 + mask。

    - storage_capacities 不含 cold_storage → storage_cap 保持 zone 数组值
      （固定输入来自建筑属性，非投资解）；
    - 含 → storage_cap 用传入值，但 C-rate 上界恒为 zone 功率 × mask
      （供热季 0）——功率与容量解耦（spec §4.2）；
    - water_tank C-rate = c_rate × 传入容量（零回归）。
    """
    import pyomo.environ as pyo
    import pytest

    from contracts import ModelInput
    from thermanexus.optimization.operation import build_operation_model

    zone_ids = ["z1"]
    source_ids = ["gas_boiler", "absorption_chiller"]
    storage_ids = ["cold_storage", "water_tank"]
    n_t = 4
    capacities = {
        "gas_boiler": {"z1": 200.0},
        "absorption_chiller": {"z1": 50.0},
    }
    mi = ModelInput(
        demand=np.full((n_t, 1), 60.0),
        T_ambient=np.full(n_t, 10.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
        # absorption_chiller 在源集 → cooling_gate 挂载 cooling_mask_param
        cooling_mask=np.array([1.0, 0.0, 0.0, 0.0]),
        zone_cold_storage_MWh=np.array([5.0]),
        zone_cold_storage_power_MW=np.array([2.0]),
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)

    # 情形 A：storage_capacities 不含 cold_storage → zone 数组保持
    model = build_operation_model(
        config, mi, capacities,
        storage_capacities={"water_tank": {"z1": 40.0}},
    )
    assert pyo.value(model.storage_cap["cold_storage", "z1"]) == pytest.approx(5.0)
    assert pyo.value(model.storage_cap["water_tank", "z1"]) == pytest.approx(40.0)
    # cold_storage C-rate = zone 功率 × mask（供热季 0）
    assert pyo.value(
        model.storage_c_rate_charge[0, "cold_storage", "z1"].upper
    ) == pytest.approx(2.0)
    assert pyo.value(
        model.storage_c_rate_charge[1, "cold_storage", "z1"].upper
    ) == 0.0
    assert pyo.value(
        model.storage_c_rate_discharge[3, "cold_storage", "z1"].upper
    ) == 0.0
    # water_tank 零回归：c_rate(0.3) × 传入容量 40 = 12
    assert pyo.value(
        model.storage_c_rate_charge[0, "water_tank", "z1"].upper
    ) == pytest.approx(12.0)

    # 情形 B：storage_capacities 含 cold_storage → storage_cap 用传入值；
    # C-rate 仍 zone 功率门控（c_rate×8=2.4 被 zone 功率 2.0 覆盖）
    model2 = build_operation_model(
        config, mi, capacities,
        storage_capacities={
            "cold_storage": {"z1": 8.0},
            "water_tank": {"z1": 40.0},
        },
    )
    assert pyo.value(model2.storage_cap["cold_storage", "z1"]) == pytest.approx(8.0)
    assert pyo.value(
        model2.storage_c_rate_charge[0, "cold_storage", "z1"].upper
    ) == pytest.approx(2.0)
    assert pyo.value(
        model2.storage_c_rate_charge[1, "cold_storage", "z1"].upper
    ) == 0.0


def _chiller_model_input(n_t: int = 6):
    """Minimal operation-style ModelInput with hourly waste-heat factor."""
    whf = np.tile([1.0, 0.2, 1.0], n_t // 3 + 1)[:n_t].astype(float)
    from contracts import ModelInput

    return ModelInput(
        demand=np.full((n_t, 1), 60.0),
        T_ambient=np.full(n_t, 10.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=["z1"],
        source_ids=["absorption_chiller", "gas_boiler"],
        storage_ids=[],
        timesteps=list(range(n_t)),
        waste_heat_factor=whf,
    )


class TestFixCapacitiesPreservesWasteHeatFactor:
    """运行 LP：fix_capacities 删除重建后 capacity_limit 仍含余热逐时因子.

    回归（spec §4.1，2026-08-12——仿 wind 2026-08-07 审查 P1 先例）：
    fix_capacities 重建若不写余热分支，operation LP 与 MPC LP 会把溴化锂
    当完全可调（夜间余热免费无限），高估余热出力——重建后约束上界必须
    仍等于 waste_heat_factor[t] × capacity。
    """

    def _model(self, n_t: int = 6):
        from thermanexus.optimization.operation import build_operation_model

        config = DummyConfig(["z1"], ["absorption_chiller", "gas_boiler"], [])
        mi = _chiller_model_input(n_t=n_t)
        capacities = {
            "absorption_chiller": {"z1": 100.0},
            "gas_boiler": {"z1": 200.0},
        }
        model = build_operation_model(config, mi, capacities)
        assert hasattr(model, "waste_heat_sources")
        assert "absorption_chiller" in model.waste_heat_sources
        return model

    def test_chiller_hourly_bound_survives_fix_capacities(self):
        """x_out[t,chiller] <= waste_heat_factor[t] × capacity 在重建后仍成立；
        恰在上界可行、超 1 MW 违例（wind 审查复现同一写法）。"""
        import pyomo.environ as pyo

        model = self._model(n_t=6)
        cap = pyo.value(model.x_capacity["absorption_chiller", "z1"])

        for t in model.T:
            bound = pyo.value(model.waste_heat_factor[t]) * cap
            c = model.capacity_limit[t, "absorption_chiller", "z1"]
            model.x_out[t, "absorption_chiller", "z1"].fix(bound)
            assert pyo.value(c.body) <= pyo.value(c.upper) + 1e-6, (
                f"t={t}: dispatch at bound violated"
            )
            model.x_out[t, "absorption_chiller", "z1"].fix(bound + 1.0)
            assert pyo.value(c.body) > pyo.value(c.upper) + 1e-6, (
                f"t={t}: hourly bound {bound} not enforced — upper is "
                f"{pyo.value(c.upper)} "
                "(waste-heat factor dropped by fix_capacities)"
            )

    def test_non_waste_heat_source_keeps_plain_capacity(self):
        """gas_boiler 不在 waste_heat_sources -> 保持 x_out <= x_capacity."""
        import pyomo.environ as pyo

        model = self._model(n_t=3)
        cap = pyo.value(model.x_capacity["gas_boiler", "z1"])

        c = model.capacity_limit[0, "gas_boiler", "z1"]
        model.x_out[0, "gas_boiler", "z1"].fix(cap)
        assert pyo.value(c.body) <= pyo.value(c.upper) + 1e-6
        model.x_out[0, "gas_boiler", "z1"].fix(cap + 1.0)
        assert pyo.value(c.body) > pyo.value(c.upper) + 1e-6
