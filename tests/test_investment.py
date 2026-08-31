"""build_investment_model 的集成测试。"""

import numpy as np
import pytest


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


def test_investment_model_feasible():
    """Investment LP for a minimal scenario should be feasible."""
    from contracts import ModelInput
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import solve

    zone_ids = ["z1", "z2"]
    source_ids = ["coal_chp", "gas_boiler"]
    storage_ids = ["water_tank"]
    n_t = 24  # 24h typical day

    config = DummyConfig(zone_ids, source_ids, storage_ids)

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )

    model = build_investment_model(config, mi)
    assert hasattr(model, "x_new")  # investment decision variable

    result = solve(model, objective="cost", solver_timeout_s=30)
    assert result.status == "optimal", f"Got status: {result.status}"
    assert result.objective is not None and result.objective > 0

def test_investment_max_capacity_mw_is_binding():
    """x_new upper bound must respect scenario max_capacity_mw (not default 1e9).

    Regression test: the bound-apply loop previously fell through to
    ``cap = 1e9`` for every non-siting source, so the investment LP saw
    no meaningful capacity limit and produced unbounded / nonsensical
    solutions. After the fix, ``x_new[i,z].ub`` equals the scenario
    ``max_capacity_mw`` override.
    """
    import pyomo.environ as pyo

    from contracts import ModelInput, SourceParams, TechnoEconomicConfig
    from thermanexus.optimization.investment import build_investment_model

    zone_ids = ["z1"]
    source_ids = ["coal_chp", "gas_boiler"]
    storage_ids: list[str] = []
    n_t = 2

    config = DummyConfig(zone_ids, source_ids, storage_ids)
    # Per-technology capacity caps from the scenario override
    config.technologies.sources["coal_chp"].overrides = {"max_capacity_mw": 300.0}
    config.technologies.sources["gas_boiler"].overrides = {"max_capacity_mw": 200.0}
    # Capex catalogue so the objective is non-trivial
    config.techno_economic = TechnoEconomicConfig(
        source_params={
            "coal_chp": SourceParams(name="coal_chp", capex_CNY_per_kW=3500.0),
            "gas_boiler": SourceParams(name="gas_boiler", capex_CNY_per_kW=800.0),
        }
    )

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100.0,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )

    model = build_investment_model(config, mi)

    # x_new upper bounds must equal the scenario overrides
    assert pyo.value(model.x_new["coal_chp", "z1"].ub) == 300.0
    assert pyo.value(model.x_new["gas_boiler", "z1"].ub) == 200.0

    # And a solved capacity must respect the bound
    from thermanexus.optimization.solver import solve

    result = solve(model, objective="cost", solver_timeout_s=30)
    assert result.status == "optimal"
    assert pyo.value(model.x_new["coal_chp", "z1"]) <= 300.0 + 1e-6
    assert pyo.value(model.x_new["gas_boiler", "z1"]) <= 200.0 + 1e-6


def test_cold_storage_fixed_capacity_pinned_and_capex_free():
    """T7b: 蓄冷固定容量钉入投资 LP（spec §4.2）。

    - ``x_new_storage["cold_storage", z]`` 钉死到 ``zone_cold_storage_MWh[z]``
      （固定输入非投资变量）——求解后值 == zone 数组；钉值超目录上限时上界
      抬高（zone 数组为权威数据源）。
    - C-rate 上界 = zone 功率 × cooling_mask（供热季 0）；water_tank 仍绑
      c_rate × x_new_storage 决策变量（零回归）。
    - capex 目标不含 cold_storage（改钉值目标不变）；water_tank 照计。
    """
    import pyomo.environ as pyo

    from contracts import (
        ModelInput,
        SourceParams,
        StorageParams,
        TechnoEconomicConfig,
    )
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.objectives import build_cost_objective
    from thermanexus.optimization.solver import solve

    zone_ids = ["z1", "z2"]
    source_ids = ["coal_chp", "gas_boiler", "absorption_chiller"]
    storage_ids = ["cold_storage", "water_tank"]
    n_t = 4
    zone_cold_storage_MWh = np.array([150.0, 3.0])  # z1 超目录 100 MWh 上限
    zone_cold_storage_power_MW = np.array([1.0, 0.5])

    config = DummyConfig(zone_ids, source_ids, storage_ids)
    config.techno_economic = TechnoEconomicConfig(
        source_params={
            "coal_chp": SourceParams(name="coal_chp", capex_CNY_per_kW=3500.0),
            "gas_boiler": SourceParams(name="gas_boiler", capex_CNY_per_kW=800.0),
            "absorption_chiller": SourceParams(
                name="absorption_chiller",
                capex_CNY_per_kW=2000.0,
                # 高温级（source_t_max=120°C）确保 T_amb=-5°C 时
                # feasible[t, absorption_chiller]=1——否则 medium 级
                # (75°C) < 需求供水温度 76.4°C → 可行矩阵全 0 → t0 制冷段
                # 所有源均被门控归零 → 模型不可行（蓄冷放电功率仅 1 MW
                # 远不足 100 MW 需求）。
                grade="high",
            ),
        },
        storage_params={
            "cold_storage": StorageParams(
                name="cold_storage", capex_CNY_per_kWh=50.0
            ),
            "water_tank": StorageParams(
                name="water_tank", capex_CNY_per_kWh=30.0
            ),
        },
    )

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
        # 溴化锂门控同源挂载 cooling_mask_param（absorption_chiller 在源集
        # → cooling_gate 激活）——t0 制冷段、t1..t3 供热季
        cooling_mask=np.array([1.0, 0.0, 0.0, 0.0]),
        zone_cold_storage_MWh=zone_cold_storage_MWh,
        zone_cold_storage_power_MW=zone_cold_storage_power_MW,
    )

    model = build_investment_model(config, mi)

    # 钉死：固定输入（非投资变量）；water_tank 保持自由投资变量
    assert model.x_new_storage["cold_storage", "z1"].fixed
    assert pyo.value(model.x_new_storage["cold_storage", "z1"]) == pytest.approx(
        150.0
    )
    assert pyo.value(model.x_new_storage["cold_storage", "z2"]) == pytest.approx(3.0)
    assert not model.x_new_storage["water_tank", "z1"].fixed
    # 钉值 150 > 目录上限 100 → 上界抬高（zone 数组权威）
    assert pyo.value(model.x_new_storage["cold_storage", "z1"].ub) == 150.0

    # C-rate：cold_storage = zone 功率 × mask（供热季 0）；water_tank = c_rate×决策变量
    c = model.storage_c_rate_charge
    assert pyo.value(c[0, "cold_storage", "z1"].upper) == pytest.approx(1.0)
    assert pyo.value(c[1, "cold_storage", "z1"].upper) == 0.0
    assert pyo.value(c[0, "cold_storage", "z2"].upper) == pytest.approx(0.5)
    assert pyo.value(c[3, "cold_storage", "z2"].upper) == 0.0
    # water_tank 重建后仍绑 x_new_storage 决策变量：RHS 含变量 → Pyomo 归一化
    # 为 body = x_charge − c_rate×x_new_storage（upper=0）。上界 12 可行、超 1 MW
    # 违例——证明约束仍随容量决策缩放（零回归）。
    model.x_new_storage["water_tank", "z1"].fix(40.0)
    model.x_charge[0, "water_tank", "z1"].fix(12.0)
    assert pyo.value(c[0, "water_tank", "z1"].body) <= 1e-9
    model.x_charge[0, "water_tank", "z1"].fix(13.0)
    assert pyo.value(c[0, "water_tank", "z1"].body) > 1e-9
    model.x_charge[0, "water_tank", "z1"].unfix()  # 违例钉值只用于断言

    result = solve(model, objective="cost", solver_timeout_s=30)
    assert result.status == "optimal", f"Got status: {result.status}, slack={result.slack_report}"
    # 求解后钉值保持 zone 数组
    assert pyo.value(model.x_new_storage["cold_storage", "z1"]) == pytest.approx(
        150.0
    )
    assert pyo.value(model.x_new_storage["cold_storage", "z2"]) == pytest.approx(3.0)

    # capex 不含 cold_storage：改钉值目标不变（固定输入免 capex）；
    # water_tank capex 仍计（正对照）。
    build_cost_objective(model, config)
    obj0 = pyo.value(model.cost_expr)
    model.x_new_storage["cold_storage", "z1"].set_value(999.0)
    assert pyo.value(model.cost_expr) == pytest.approx(obj0)
    model.x_new_storage["water_tank", "z1"].set_value(80.0)
    assert pyo.value(model.cost_expr) != pytest.approx(obj0)


def test_existing_first_floor_bounds_x_new_and_storage():
    """B2: existing_first → x_new ≥ zone.existing_sources（既有保留下限），
    x_new_storage 固定 0（do-nothing 不投储热）；无标志 → 无下界（回归）。"""
    import pyomo.environ as pyo

    from contracts import ModelInput
    from thermanexus.optimization.investment import build_investment_model

    zone_ids = ["z1", "z2"]
    source_ids = ["coal_chp", "gas_boiler"]
    storage_ids = ["water_tank"]
    n_t = 24

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )

    # 无标志 → 无既有下界（回归）
    config = DummyConfig(zone_ids, source_ids, storage_ids)
    model = build_investment_model(config, mi)
    # 域下界 0（NonNegativeReals），无既有约束
    assert pyo.value(model.x_new["coal_chp", "z1"].lb) == 0.0
    assert not model.x_new_storage["water_tank", "z1"].fixed

    # 有标志 → 下界 = existing_sources；储热固定 0
    config = DummyConfig(zone_ids, source_ids, storage_ids)
    config.optimization = type("Opt", (), {"existing_first": True})()
    config.spatial.zones[0].existing_sources = {"coal_chp": 50.0}
    model = build_investment_model(config, mi)
    assert pyo.value(model.x_new["coal_chp", "z1"].lb) == pytest.approx(50.0)
    # 无既有容量的 tech/zone 保持域下界 0
    assert pyo.value(model.x_new["gas_boiler", "z1"].lb) == 0.0
    assert pyo.value(model.x_new["coal_chp", "z2"].lb) == 0.0
    # 储热禁新建
    assert model.x_new_storage["water_tank", "z1"].fixed
    assert pyo.value(model.x_new_storage["water_tank", "z1"]) == pytest.approx(0.0)


def test_existing_first_with_allow_storage_investment_unblocks_storage():
    """B2 例外（2026-08-16）：existing_first + allow_storage_investment=True →
    既有源保留下限不变（x_new ≥ existing_sources 仍生效），但 x_new_storage
    不再 fix(0)——跨季储热等新投资选项在既有优先场景可投（north-waste 档语义）。"""
    import pyomo.environ as pyo

    from contracts import ModelInput
    from thermanexus.optimization.investment import build_investment_model

    zone_ids = ["z1", "z2"]
    source_ids = ["coal_chp", "gas_boiler"]
    storage_ids = ["water_tank", "pit_storage"]
    n_t = 24

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )

    # 显式解禁：既有下限保留 + 储热可投
    config = DummyConfig(zone_ids, source_ids, storage_ids)
    config.optimization = type(
        "Opt", (), {"existing_first": True, "allow_storage_investment": True}
    )()
    config.spatial.zones[0].existing_sources = {"coal_chp": 50.0}
    model = build_investment_model(config, mi)
    # 既有源保留下限不受影响（north-waste 既有 coal_chp 300 + gas_boiler 200）
    assert pyo.value(model.x_new["coal_chp", "z1"].lb) == pytest.approx(50.0)
    assert pyo.value(model.x_new["gas_boiler", "z1"].lb) == pytest.approx(0.0)
    # 储热不再禁新建——全部 s ∈ S 均未固定
    for s in storage_ids:
        for z in zone_ids:
            assert not model.x_new_storage[s, z].fixed, (
                f"{s}/{z} 在 allow_storage_investment=True 下不应 fix(0)"
            )
            assert pyo.value(model.x_new_storage[s, z].ub) > 0.0

    # allow_storage_investment=False 显式否定 → 仍禁新建（与 None 同语义）
    config = DummyConfig(zone_ids, source_ids, storage_ids)
    config.optimization = type(
        "Opt", (), {"existing_first": True, "allow_storage_investment": False}
    )()
    model = build_investment_model(config, mi)
    assert model.x_new_storage["pit_storage", "z1"].fixed
    assert pyo.value(model.x_new_storage["pit_storage", "z1"]) == pytest.approx(0.0)

    # 非 existing_first 场景：开关无副作用（既有默认行为零回归）
    config = DummyConfig(zone_ids, source_ids, storage_ids)
    config.optimization = type(
        "Opt", (), {"existing_first": False, "allow_storage_investment": True}
    )()
    model = build_investment_model(config, mi)
    assert not model.x_new_storage["pit_storage", "z1"].fixed


def test_existing_first_floor_exceeding_ub_raises():
    """B2 守卫：既有容量超过 siting/max_capacity 上限 → ValueError（不静默
    不可行——既有容量无法保留的场景数据冲突）。"""

    from contracts import ModelInput
    from thermanexus.optimization.investment import build_investment_model

    zone_ids = ["z1"]
    source_ids = ["solar_thermal"]
    storage_ids = []
    n_t = 24
    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)
    config.optimization = type("Opt", (), {"existing_first": True})()
    # solar_thermal siting 上限 10 MW（DummySiting.solar_max_mw）< 既有 50 MW
    config.spatial.zones[0].existing_sources = {"solar_thermal": 50.0}
    with pytest.raises(ValueError, match="existing_first"):
        build_investment_model(config, mi)
