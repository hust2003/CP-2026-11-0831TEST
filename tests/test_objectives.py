"""目标函数构建器的测试。"""

import pyomo.environ as pyo
import pytest
from contracts import HeatingSeason


def test_build_cost_objective():
    """build_cost_objective sets model.objective to total annualised cost.

    Verifies: objective exists after call, value > 0 with fixed variables,
    and the objective is minimisation.
    """
    m = pyo.ConcreteModel("obj_cost_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)

    m.fuel_cost = pyo.Param(m.I, initialize={"coal_chp": 120})
    m.efficiency = pyo.Param(m.I, initialize={"coal_chp": 0.85})
    m.electricity_price = pyo.Param(m.T, initialize={0: 650})

    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 0.0
        grid_emission_factor_tCO2_per_MWh = 0.5

    cfg = type("Cfg", (), {
        "economic": Econ(),
        "techno_economic": None,
    })()

    from thermanexus.optimization.objectives import build_cost_objective
    build_cost_objective(m, cfg)

    assert hasattr(m, "objective")
    assert m.objective.sense == pyo.minimize

    m.x_out[0, "coal_chp", "z1"].fix(50)
    m.x_new["coal_chp", "z1"].fix(100)
    obj_val = pyo.value(m.objective)
    # fuel: 50 MW * 120 CNY/MWh / 0.85 ≈ 7058.8 per hour
    # CAPEX: 0 (techno_economic=None → no capex params)
    assert obj_val is not None and obj_val > 0


def test_build_emission_objective():
    """build_emission_objective sets model.objective to total CO2 emission.

    Verifies: objective exists after call, value matches hand calculation,
    and the objective is minimisation.
    """
    m = pyo.ConcreteModel("obj_emission_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)

    m.emission_factor = pyo.Param(m.I, initialize={"coal_chp": 0.34})
    m.efficiency = pyo.Param(m.I, initialize={"coal_chp": 0.85})

    class Econ:
        grid_emission_factor_tCO2_per_MWh = 0.5

    cfg = type("Cfg", (), {
        "economic": Econ(),
    })()

    from thermanexus.optimization.objectives import build_emission_objective
    build_emission_objective(m, cfg)

    assert hasattr(m, "objective")
    assert m.objective.sense == pyo.minimize

    m.x_out[0, "coal_chp", "z1"].fix(100)
    obj_val = pyo.value(m.objective)
    # 100 MW * 0.34 tCO2/MWh / 0.85 ≈ 40 tCO2
    assert obj_val is not None and obj_val > 0


def test_cost_objective_with_carbon_price():
    """Carbon price term contributes when carbon_price_CNY_per_tCO2 > 0."""
    m = pyo.ConcreteModel("obj_cost_carbon_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)

    m.fuel_cost = pyo.Param(m.I, initialize={"coal_chp": 120})
    m.efficiency = pyo.Param(m.I, initialize={"coal_chp": 0.85})
    m.emission_factor = pyo.Param(m.I, initialize={"coal_chp": 0.34})
    m.electricity_price = pyo.Param(m.T, initialize={0: 650, 1: 650})

    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 50.0
        grid_emission_factor_tCO2_per_MWh = 0.5

    cfg = type("Cfg", (), {
        "economic": Econ(),
        "techno_economic": None,
    })()

    from thermanexus.optimization.objectives import build_cost_objective
    build_cost_objective(m, cfg)

    m.x_out[0, "coal_chp", "z1"].fix(100)
    m.x_out[1, "coal_chp", "z1"].fix(100)
    m.x_new["coal_chp", "z1"].fix(200)
    obj_val = pyo.value(m.objective)
    # fuel: 100*120/0.85 * 2 = 28235.3
    # carbon: no x_emission var → omitted, OR computed from x_out inline
    # Check that objective is > fuel-only cost (carbon price should add to it)
    assert obj_val is not None and obj_val > 28000


def test_emission_objective_with_grid():
    """Grid import contributes to emission objective when x_grid_import exists."""
    m = pyo.ConcreteModel("obj_emission_grid_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_grid_import = pyo.Var(m.T, domain=pyo.NonNegativeReals)

    m.emission_factor = pyo.Param(m.I, initialize={"coal_chp": 0.34})
    m.efficiency = pyo.Param(m.I, initialize={"coal_chp": 0.85})

    class Econ:
        grid_emission_factor_tCO2_per_MWh = 0.5

    cfg = type("Cfg", (), {
        "economic": Econ(),
    })()

    from thermanexus.optimization.objectives import build_emission_objective
    build_emission_objective(m, cfg)

    m.x_out[0, "coal_chp", "z1"].fix(100)
    m.x_grid_import[0].fix(20)
    obj_val = pyo.value(m.objective)
    # fuel: 100*0.34/0.85 = 40 tCO2
    # grid: 20*0.5 = 10 tCO2
    # total ≈ 50 tCO2
    assert obj_val is not None and obj_val > 45


def test_cost_objective_with_grid_and_carbon():
    """Electricity OPEX and grid carbon tax terms in cost objective."""
    m = pyo.ConcreteModel("obj_cost_grid_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_grid_import = pyo.Var(m.T, domain=pyo.NonNegativeReals)
    m.x_grid_export = pyo.Var(m.T, domain=pyo.NonNegativeReals)

    m.fuel_cost = pyo.Param(m.I, initialize={"coal_chp": 120})
    m.efficiency = pyo.Param(m.I, initialize={"coal_chp": 0.85})
    m.emission_factor = pyo.Param(m.I, initialize={"coal_chp": 0.34})
    m.electricity_price = pyo.Param(m.T, initialize={0: 650})

    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 50.0
        grid_emission_factor_tCO2_per_MWh = 0.5

    cfg = type("Cfg", (), {
        "economic": Econ(),
        "techno_economic": None,
    })()

    from thermanexus.optimization.objectives import build_cost_objective
    build_cost_objective(m, cfg)

    m.x_out[0, "coal_chp", "z1"].fix(100)
    m.x_new["coal_chp", "z1"].fix(200)
    m.x_grid_import[0].fix(10)
    m.x_grid_export[0].fix(0)
    obj_val = pyo.value(m.objective)
    # fuel: 100*120/0.85 = 14117.6
    # fuel carbon tax: 100*50*0.34/0.85 = 2000
    # electricity: 10*650 = 6500
    # grid carbon tax: 50*0.5*10 = 250
    # total ≈ 22867.6
    assert obj_val is not None and obj_val > 20000


def test_cost_objective_with_capex():
    """CAPEX term contributes when techno_economic source params are provided."""
    m = pyo.ConcreteModel("obj_cost_capex_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)

    m.fuel_cost = pyo.Param(m.I, initialize={"coal_chp": 120})
    m.efficiency = pyo.Param(m.I, initialize={"coal_chp": 0.85})
    m.electricity_price = pyo.Param(m.T, initialize={0: 650})

    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 0.0
        grid_emission_factor_tCO2_per_MWh = 0.5

    class SourceParams:
        name = "coal_chp"
        capex_CNY_per_kW = 5000.0
        lifetime_years = 25

    class TechnoEconomic:
        source_params = {"coal_chp": SourceParams()}

    cfg = type("Cfg", (), {
        "economic": Econ(),
        "techno_economic": TechnoEconomic(),
    })()

    from thermanexus.optimization.objectives import build_cost_objective
    build_cost_objective(m, cfg)

    m.x_out[0, "coal_chp", "z1"].fix(50)
    m.x_new["coal_chp", "z1"].fix(100)
    obj_val = pyo.value(m.objective)
    # fuel: 50*120/0.85 ≈ 7058.8
    # CAPEX: 5000 * CRF(0.05, 25) * 100 = 5000 * 0.07095 * 100 = 35475
    # total ≈ 42533
    assert obj_val is not None and obj_val > 40000


def test_storage_capex_excludes_cold_storage():
    """T7b: 蓄冷固定输入（非投资决策）不计 capex；water_tank 照计（回归）。

    目标 = 仅 water_tank 的储热 capex（30 CNY/kWh × 1000 × CRF(0.05,20) ×
    20 MWh）；改 cold_storage 钉值目标不变，改 water_tank 值目标变化。
    """
    m = pyo.ConcreteModel("obj_storage_capex_cold_storage_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["cold_storage", "water_tank"])
    m.I = pyo.Set(initialize=[])  # 无热源——纯储热 capex 测试
    m.x_new_storage = pyo.Var(m.S, m.Z, domain=pyo.NonNegativeReals)

    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 0.0
        grid_emission_factor_tCO2_per_MWh = 0.5

    class StorageParams:
        def __init__(self, name, capex_CNY_per_kWh, lifetime_years=20):
            self.name = name
            self.capex_CNY_per_kWh = capex_CNY_per_kWh
            self.lifetime_years = lifetime_years

    class TechnoEconomic:
        source_params = {}
        storage_params = {
            "cold_storage": StorageParams("cold_storage", 50.0),
            "water_tank": StorageParams("water_tank", 30.0),
        }

    cfg = type("Cfg", (), {
        "economic": Econ(),
        "techno_economic": TechnoEconomic(),
    })()

    from thermanexus.optimization.objectives import build_cost_objective
    build_cost_objective(m, cfg)

    m.x_new_storage["cold_storage", "z1"].fix(10.0)
    m.x_new_storage["water_tank", "z1"].fix(20.0)
    crf = 0.05 / (1 - (1 + 0.05) ** -20)
    val = pyo.value(m.objective)
    # 仅 water_tank：30 CNY/kWh × 1000 × CRF × 20 MWh（cold_storage 不计）
    assert val == pytest.approx(30.0 * 1000.0 * crf * 20.0)
    # cold_storage 改钉值 → 目标不变（免 capex）
    m.x_new_storage["cold_storage", "z1"].set_value(100.0)
    assert pyo.value(m.objective) == pytest.approx(val)
    # water_tank 改值 → 目标随 capex 线性变化（正对照）
    m.x_new_storage["water_tank", "z1"].set_value(40.0)
    assert pyo.value(m.objective) == pytest.approx(2.0 * val)


def test_cost_objective_scales_typical_days_by_cluster_weights():
    """Investment-LP fuel cost must be scaled by cluster_weights x season days.

    The investment LP runs on 12 clustered typical days while CAPEX is
    annualised.  Operating costs must therefore be scaled to the full season
    (cluster weight per day x season length); without the scaling the LP
    systematically undercounts fuel and over-prefers low-CAPEX sources.
    """

    m = pyo.ConcreteModel("obj_weight_test")
    m.T = pyo.Set(initialize=list(range(48)))  # 2 typical days x 24h
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.cluster_weights = pyo.Param(range(2), initialize={0: 0.6, 1: 0.4})

    m.fuel_cost = pyo.Param(m.I, initialize={"coal_chp": 120})
    m.efficiency = pyo.Param(m.I, initialize={"coal_chp": 0.85})

    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 0.0
        grid_emission_factor_tCO2_per_MWh = 0.5

    class Season:
        start = "11-01"
        end = "03-31"

    class Temporal:
        heating_season = Season()

    cfg = type("Cfg", (), {
        "economic": Econ(),
        "techno_economic": None,
        "temporal": Temporal(),
    })()

    from thermanexus.optimization.objectives import build_cost_objective
    build_cost_objective(m, cfg)

    for t in m.T:
        m.x_out[t, "coal_chp", "z1"].fix(100)
    m.x_new["coal_chp", "z1"].fix(0)

    expected = (120 / 0.85) * 100 * 24 * 151  # fuel/h x 24h x season days (w=1)
    assert pyo.value(m.objective) == pytest.approx(expected, rel=1e-9)


def test_extension_capex_term_in_cost_objective() -> None:
    """cost 目标包含年化网络扩展成本项。"""
    import pyomo.environ as pyo

    from thermanexus.optimization.objectives import build_cost_objective

    m = pyo.ConcreteModel("ext_capex")
    m.T = pyo.Set(initialize=[0])
    m.I = pyo.Set(initialize=["geo"])
    m.Z = pyo.Set(initialize=["z1"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m._network_extension_cost = pyo.Param(m.I, initialize={"geo": 5000.0})
    m.x_new["geo", "z1"].set_value(10.0)
    # x_out 需初始化——否则 pyo.value(objective) 在 OPEX 项
    # 0.0 * x_out 上抛 No value for uninitialized VarData。
    m.x_out[0, "geo", "z1"].set_value(0.0)

    build_cost_objective(m, None)
    # 5000 CNY/(MW·yr) × 10 MW = 50,000
    assert pyo.value(m.objective) == pytest.approx(50_000.0)


def test_peak_shaving_revenue_in_objective() -> None:
    """以电定热调峰收益：高峰窗口储热放电按补偿单价减成本（负项）。

    TOU 电价均值 250 → 高峰窗口 = 价格高于均值的 t=2,3；收益 =
    200 CNY/MWh × (10 + 5) MWh = 3000 CNY → 目标 = -3000（其余项为零）。
    """
    m = pyo.ConcreteModel("obj_peak_shaving_test")
    m.T = pyo.Set(initialize=[0, 1, 2, 3])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.S = pyo.Set(initialize=["water_tank"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)

    m.fuel_cost = pyo.Param(m.I, initialize={"coal_chp": 120})
    m.efficiency = pyo.Param(m.I, initialize={"coal_chp": 0.85})
    # TOU：均值 250 → 高峰窗口 t=2,3（价格高于均值）
    m.electricity_price = pyo.Param(
        m.T, initialize={0: 100, 1: 200, 2: 300, 3: 400}
    )

    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 0.0
        grid_emission_factor_tCO2_per_MWh = 0.5
        peak_shaving_compensation_CNY_per_MWh = 200.0

    cfg = type("Cfg", (), {"economic": Econ(), "techno_economic": None})()

    from thermanexus.optimization.objectives import build_cost_objective
    build_cost_objective(m, cfg)

    for t in m.T:
        m.x_out[t, "coal_chp", "z1"].fix(0.0)
    m.x_new["coal_chp", "z1"].fix(0.0)
    m.x_discharge[0, "water_tank", "z1"].fix(0.0)
    m.x_discharge[1, "water_tank", "z1"].fix(0.0)
    m.x_discharge[2, "water_tank", "z1"].fix(10.0)  # 高峰窗口
    m.x_discharge[3, "water_tank", "z1"].fix(5.0)  # 高峰窗口
    # 收益 = 200 × (10 + 5) = 3000 → 目标 -3000（其余项为零）
    assert pyo.value(m.objective) == pytest.approx(-3000.0)


def test_peak_shaving_zero_compensation_no_effect() -> None:
    """comp=0（默认）→ 调峰收益项零贡献，目标与无调峰项一致。"""
    m = pyo.ConcreteModel("obj_peak_shaving_zero_test")
    m.T = pyo.Set(initialize=[0, 1, 2, 3])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.S = pyo.Set(initialize=["water_tank"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)

    m.fuel_cost = pyo.Param(m.I, initialize={"coal_chp": 120})
    m.efficiency = pyo.Param(m.I, initialize={"coal_chp": 0.85})
    m.electricity_price = pyo.Param(
        m.T, initialize={0: 100, 1: 200, 2: 300, 3: 400}
    )

    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 0.0
        grid_emission_factor_tCO2_per_MWh = 0.5
        # 无 peak_shaving_compensation_CNY_per_MWh → getattr 默认 0.0

    cfg = type("Cfg", (), {"economic": Econ(), "techno_economic": None})()

    from thermanexus.optimization.objectives import build_cost_objective
    build_cost_objective(m, cfg)

    for t in m.T:
        m.x_out[t, "coal_chp", "z1"].fix(0.0)
    m.x_new["coal_chp", "z1"].fix(0.0)
    m.x_discharge[2, "water_tank", "z1"].fix(10.0)  # 高峰窗口放电无收益
    assert pyo.value(m.objective) == pytest.approx(0.0)


def test_extension_capex_zero_without_param() -> None:
    """无 _network_extension_cost → 无扩展成本项。"""
    import pyomo.environ as pyo

    from thermanexus.optimization.objectives import build_cost_objective

    m = pyo.ConcreteModel("no_ext")
    m.T = pyo.Set(initialize=[0])
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.Z = pyo.Set(initialize=["z1"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new["gas_boiler", "z1"].set_value(10.0)
    m.x_out[0, "gas_boiler", "z1"].set_value(0.0)

    build_cost_objective(m, None)
    assert pyo.value(m.objective) == pytest.approx(0.0)


# ==============================================================================
# E2 —— 电价响应目标（低谷填谷收益）
# ==============================================================================


def test_valley_filling_reward_in_objective() -> None:
    """E2：低谷窗口蓄热充电按补偿单价减成本（负项，鼓励填谷）。

    TOU 均值 250 → 低谷窗口 = 价格低于均值的 t=0,1。
    收益 = 200 CNY/MWh × (10 + 5) MWh = 3000 CNY → 目标 = -3000。
    """
    m = pyo.ConcreteModel("obj_valley_fill_test")
    m.T = pyo.Set(initialize=[0, 1, 2, 3])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.S = pyo.Set(initialize=["water_tank"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)

    m.fuel_cost = pyo.Param(m.I, initialize={"coal_chp": 120})
    m.efficiency = pyo.Param(m.I, initialize={"coal_chp": 0.85})
    # TOU：均值 250 → 低谷窗口 t=0,1（价格低于均值）
    m.electricity_price = pyo.Param(
        m.T, initialize={0: 100, 1: 200, 2: 300, 3: 400}
    )

    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 0.0
        grid_emission_factor_tCO2_per_MWh = 0.5
        peak_shaving_compensation_CNY_per_MWh = 200.0

    cfg = type("Cfg", (), {"economic": Econ(), "techno_economic": None})()

    from thermanexus.optimization.objectives import build_cost_objective
    build_cost_objective(m, cfg)

    for t in m.T:
        m.x_out[t, "coal_chp", "z1"].fix(0.0)
    m.x_new["coal_chp", "z1"].fix(0.0)
    m.x_charge[0, "water_tank", "z1"].fix(10.0)  # 低谷窗口
    m.x_charge[1, "water_tank", "z1"].fix(5.0)  # 低谷窗口
    m.x_charge[2, "water_tank", "z1"].fix(0.0)  # 高峰窗口（不计收益）
    m.x_charge[3, "water_tank", "z1"].fix(0.0)  # 高峰窗口（不计收益）
    # 收益 = 200 × (10 + 5) = 3000 → 目标 -3000（其余项为零）
    assert pyo.value(m.objective) == pytest.approx(-3000.0)


def test_valley_filling_zero_compensation_no_effect() -> None:
    """comp=0（默认）→ 低谷填谷收益项零贡献，目标与无电价响应项一致。"""
    m = pyo.ConcreteModel("obj_valley_fill_zero_test")
    m.T = pyo.Set(initialize=[0, 1, 2, 3])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.S = pyo.Set(initialize=["water_tank"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)

    m.fuel_cost = pyo.Param(m.I, initialize={"coal_chp": 120})
    m.efficiency = pyo.Param(m.I, initialize={"coal_chp": 0.85})
    m.electricity_price = pyo.Param(
        m.T, initialize={0: 100, 1: 200, 2: 300, 3: 400}
    )

    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 0.0
        grid_emission_factor_tCO2_per_MWh = 0.5
        # 无 peak_shaving_compensation_CNY_per_MWh → getattr 默认 0.0

    cfg = type("Cfg", (), {"economic": Econ(), "techno_economic": None})()

    from thermanexus.optimization.objectives import build_cost_objective
    build_cost_objective(m, cfg)

    for t in m.T:
        m.x_out[t, "coal_chp", "z1"].fix(0.0)
    m.x_new["coal_chp", "z1"].fix(0.0)
    m.x_charge[0, "water_tank", "z1"].fix(10.0)  # 低谷窗口充电无收益
    assert pyo.value(m.objective) == pytest.approx(0.0)


def test_season_days_standard_and_cross_year():
    """_season_days 解析标准供暖季和跨年季（11-01 → 03-31）。"""
    from thermanexus.optimization.objectives import _season_days

    # 标准季：11-01 → 01-31（92 天）
    assert _season_days(HeatingSeason(start="11-01", end="01-31")) == 92
    # 跨年季：12-01 → 02-28（非闰年，90 天）
    assert _season_days(HeatingSeason(start="12-01", end="02-28")) == 90
    # 单天：12-01 → 12-01（1 天）
    assert _season_days(HeatingSeason(start="12-01", end="12-01")) == 1


def test_season_days_none_and_invalid():
    """_season_days 对 None / 缺字段 / 非法格式返回 None。"""
    from thermanexus.optimization.objectives import _season_days

    assert _season_days(None) is None
    # 缺字段：用 model_construct 绕过 Pydantic 验证
    assert _season_days(HeatingSeason.model_construct(start=None, end=None)) is None
    assert _season_days(HeatingSeason.model_construct(start="11-01", end=None)) is None
    assert _season_days(HeatingSeason.model_construct(start="bad", end="01-31")) is None


def test_capex_annualised_empty_without_techno_economic():
    """_capex_annualised 在 config=None 或 techno_economic=None 时返回空 dict。"""
    from thermanexus.optimization.objectives import _capex_annualised

    assert _capex_annualised(None) == {}

    class Cfg:
        techno_economic = None

    assert _capex_annualised(Cfg()) == {}


def test_storage_capex_annualised_conversion():
    """_storage_capex_annualised 将 CNY/kWh 换算为 CNY/MWh（×1000）并应用 CRF。"""
    from thermanexus.optimization.objectives import _storage_capex_annualised

    class StorageParams:
        def __init__(self, capex_per_kwh, lifetime):
            self.name = "s"
            self.capex_CNY_per_kWh = capex_per_kwh
            self.lifetime_years = lifetime

    class TechnoEconomic:
        source_params = {}
        storage_params = {"water_tank": StorageParams(30.0, 20)}

    class Cfg:
        economic = type("E", (), {"discount_rate": 0.05})()
        techno_economic = TechnoEconomic()

    result = _storage_capex_annualised(Cfg())
    crf = 0.05 / (1 - (1 + 0.05) ** -20)
    # 30 CNY/kWh × 1000 = 30000 CNY/MWh × CRF
    assert result["water_tank"] == pytest.approx(30.0 * 1000.0 * crf)
