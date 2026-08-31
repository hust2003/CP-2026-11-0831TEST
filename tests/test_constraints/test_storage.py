"""C3 储能动态约束的测试。"""

import pyomo.environ as pyo
import pytest


def test_c3_storage_soc_dynamics():
    """SOC[t+1] = SOC[t]*(1-sigma) + rte*charge - discharge."""
    m = pyo.ConcreteModel("c3_test")
    m.T = pyo.Set(initialize=[0, 1, 2])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["water_tank"])
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)

    m.storage_rte = pyo.Param(m.S, initialize={"water_tank": 0.88})
    m.storage_self_discharge = pyo.Param(
        m.S, initialize={"water_tank": 0.002}
    )
    m.storage_c_rate = pyo.Param(m.S, initialize={"water_tank": 0.3})
    m.storage_cap = pyo.Param(
        m.S, m.Z, initialize={("water_tank", "z1"): 200}
    )

    import thermanexus.optimization.constraints._storage  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["storage_dynamics"](m, None, None)

    assert hasattr(m, "soc_balance")
    assert hasattr(m, "soc_upper")
    # S6 T2: c_rate power bounds present (c_rate=0.3 × 200 MWh = 60 MW/h)
    assert hasattr(m, "storage_c_rate_charge")
    assert hasattr(m, "storage_c_rate_discharge")
    m.x_charge[0, "water_tank", "z1"].fix(61.0)
    assert pyo.value(
        m.storage_c_rate_charge[0, "water_tank", "z1"].body
    ) == pytest.approx(61.0)
    assert pyo.value(
        m.storage_c_rate_charge[0, "water_tank", "z1"].upper
    ) == pytest.approx(60.0)
    # SOC[t+1] = SOC[t]*(1-sigma) + rte*charge - discharge
    m.x_soc[0, "water_tank", "z1"].fix(100)
    m.x_soc[1, "water_tank", "z1"].fix(107.4)
    m.x_charge[0, "water_tank", "z1"].fix(20)
    m.x_discharge[0, "water_tank", "z1"].fix(10)
    body = pyo.value(m.soc_balance[0, "water_tank", "z1"].body)
    # Body = x_soc[1] - (x_soc[0]*(1-0.002) + 0.88*20 - 10)
    #      = 107.4 - (100*0.998 + 17.6 - 10) = 107.4 - 107.4 = 0
    assert abs(body) < 1e-9


def test_storage_charge_avoids_peak_window():
    """储热充电避峰软约束——高峰窗口充电产生惩罚（软约束，惩罚进目标）。

    TOU 均值 250 → t=1 是高峰窗口。惩罚权重 = 调峰补偿单价 200 CNY/MWh：
    高峰窗口充电 10 MWh → 惩罚 2000；非高峰充电不罚。
    """
    m = pyo.ConcreteModel("storage_peak_charge_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["water_tank"])
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)

    m.storage_rte = pyo.Param(m.S, initialize={"water_tank": 0.88})
    m.storage_self_discharge = pyo.Param(
        m.S, initialize={"water_tank": 0.002}
    )
    m.storage_c_rate = pyo.Param(m.S, initialize={"water_tank": 0.3})
    m.storage_cap = pyo.Param(
        m.S, m.Z, initialize={("water_tank", "z1"): 200}
    )
    # TOU：均值 250 → t=1 是高峰窗口（价格高于均值）
    m.electricity_price = pyo.Param(m.T, initialize={0: 100, 1: 400})

    class Econ:
        peak_shaving_compensation_CNY_per_MWh = 200.0

    cfg = type("Cfg", (), {"economic": Econ()})()

    import thermanexus.optimization.constraints._storage  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["storage_dynamics"](m, cfg, None)

    assert hasattr(m, "storage_peak_charge_penalty")
    m.x_charge[0, "water_tank", "z1"].fix(5.0)  # 非高峰充电——不罚
    m.x_charge[1, "water_tank", "z1"].fix(0.0)
    assert pyo.value(m.storage_peak_charge_penalty) == 0.0
    m.x_charge[1, "water_tank", "z1"].fix(10.0)  # 高峰充电——受罚
    assert pyo.value(
        m.storage_peak_charge_penalty
    ) == pytest.approx(2000.0)


def test_power_bound_shared_helper():
    """T7b: power_bound 模块级共享（_storage / investment / operation 三处复用）。

    - cold_storage：zone 功率 × mask（capacity 参数被忽略）；
    - 非 cold_storage：缺省 capacity → storage_cap（基础/运行 LP）；
     注入 capacity → c_rate × 注入值（投资 LP x_new_storage 决策变量）。
    """
    import pyomo.environ as pyo

    from thermanexus.optimization.constraints._storage import power_bound

    m = pyo.ConcreteModel("power_bound_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["cold_storage", "water_tank"])
    m.storage_c_rate = pyo.Param(
        m.S, initialize={"cold_storage": 1.0, "water_tank": 0.3}
    )
    m.storage_cap = pyo.Param(
        m.S, m.Z,
        initialize={
            ("cold_storage", "z1"): 5.0,
            ("water_tank", "z1"): 200.0,
        },
    )
    m.zone_cold_storage_power = pyo.Param(m.Z, initialize={"z1": 1.0})
    m.cooling_mask_param = pyo.Param(m.T, initialize={0: 1.0, 1: 0.0})
    m.x_new_storage = pyo.Var(m.S, m.Z, domain=pyo.NonNegativeReals)

    # cold_storage：zone 功率 × mask（注入 capacity 被忽略）
    assert pyo.value(
        power_bound(
            m, 0, "cold_storage", "z1",
            capacity=m.x_new_storage["cold_storage", "z1"],
        )
    ) == pytest.approx(1.0)
    assert pyo.value(
        power_bound(m, 1, "cold_storage", "z1")
    ) == 0.0
    # 非 cold_storage：注入 capacity → c_rate × 注入值（投资 LP 语义）
    m.x_new_storage["water_tank", "z1"].fix(40.0)
    assert pyo.value(
        power_bound(m, 0, "water_tank", "z1",
                    capacity=m.x_new_storage["water_tank", "z1"])
    ) == pytest.approx(12.0)
    # 缺省 capacity → storage_cap（基础/运行 LP 语义）
    assert pyo.value(power_bound(m, 0, "water_tank", "z1")) == pytest.approx(60.0)


def test_cold_storage_zone_power_bound_and_mask_gate():
    """C3 蓄冷 zone 功率覆盖 + cooling_mask 时段门控（spec §4.2）。

    cold_storage 功率上界 = zone_cold_storage_power × cooling_mask（供热季
    mask=0 → 充放归零），直接覆盖既有 c_rate×cap 路径（c_rate=1.0×cap=5.0
    会被错误放行到 5.0）；非 cold_storage 技术不受影响。
    """
    m = pyo.ConcreteModel("cold_storage_zone_power_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["cold_storage"])
    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.storage_rte = pyo.Param(m.S, initialize={"cold_storage": 0.85})
    m.storage_self_discharge = pyo.Param(m.S, initialize={"cold_storage": 0.0})
    m.storage_c_rate = pyo.Param(m.S, initialize={"cold_storage": 1.0})
    m.storage_cap = pyo.Param(m.S, m.Z, initialize={("cold_storage", "z1"): 5.0})
    m.zone_cold_storage_power = pyo.Param(m.Z, initialize={"z1": 1.0})
    m.cooling_mask_param = pyo.Param(m.T, initialize={0: 1.0, 1: 0.0})

    import thermanexus.optimization.constraints._storage  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["storage_dynamics"](m, None, None)

    # 供热季步（mask=0）：充放上界 0；制冷步：≤ zone 功率 1.0
    assert pyo.value(m.storage_c_rate_charge[1, "cold_storage", "z1"].upper) == 0.0
    assert pyo.value(m.storage_c_rate_charge[0, "cold_storage", "z1"].upper) == 1.0
    assert pyo.value(m.storage_c_rate_discharge[0, "cold_storage", "z1"].upper) == 1.0
    assert pyo.value(m.storage_c_rate_discharge[1, "cold_storage", "z1"].upper) == 0.0


def test_cold_storage_zone_power_without_mask_param():
    """zone 功率覆盖生效但无 cooling_mask_param → 不门控（全时步 ≤ zone 功率）。"""
    m = pyo.ConcreteModel("cold_storage_zone_power_no_mask_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["cold_storage"])
    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.storage_rte = pyo.Param(m.S, initialize={"cold_storage": 0.85})
    m.storage_self_discharge = pyo.Param(m.S, initialize={"cold_storage": 0.0})
    m.storage_c_rate = pyo.Param(m.S, initialize={"cold_storage": 0.5})
    m.storage_cap = pyo.Param(m.S, m.Z, initialize={("cold_storage", "z1"): 10.0})
    m.zone_cold_storage_power = pyo.Param(m.Z, initialize={"z1": 2.0})

    import thermanexus.optimization.constraints._storage  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["storage_dynamics"](m, None, None)

    # c_rate×cap = 0.5×10 = 5.0 被 zone 功率 2.0 覆盖
    for t in m.T:
        assert pyo.value(
            m.storage_c_rate_charge[t, "cold_storage", "z1"].upper
        ) == 2.0
        assert pyo.value(
            m.storage_c_rate_discharge[t, "cold_storage", "z1"].upper
        ) == 2.0


def test_cold_storage_power_falls_back_without_zone_power():
    """无 zone_cold_storage_power → 既有 c_rate×cap 路径不变（mask 亦不生效）。"""
    m = pyo.ConcreteModel("cold_storage_fallback_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["cold_storage"])
    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.storage_rte = pyo.Param(m.S, initialize={"cold_storage": 0.85})
    m.storage_self_discharge = pyo.Param(m.S, initialize={"cold_storage": 0.0})
    m.storage_c_rate = pyo.Param(m.S, initialize={"cold_storage": 1.0})
    m.storage_cap = pyo.Param(m.S, m.Z, initialize={("cold_storage", "z1"): 5.0})
    m.cooling_mask_param = pyo.Param(m.T, initialize={0: 1.0, 1: 0.0})

    import thermanexus.optimization.constraints._storage  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["storage_dynamics"](m, None, None)

    for t in m.T:
        assert pyo.value(
            m.storage_c_rate_charge[t, "cold_storage", "z1"].upper
        ) == 5.0
        assert pyo.value(
            m.storage_c_rate_discharge[t, "cold_storage", "z1"].upper
        ) == 5.0


def test_non_cold_storage_ignores_zone_power_and_mask():
    """非 cold_storage 技术（water_tank）不受 zone 功率覆盖与 mask 门控影响。"""
    m = pyo.ConcreteModel("non_cold_storage_ignored_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["water_tank"])
    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.storage_rte = pyo.Param(m.S, initialize={"water_tank": 0.88})
    m.storage_self_discharge = pyo.Param(m.S, initialize={"water_tank": 0.002})
    m.storage_c_rate = pyo.Param(m.S, initialize={"water_tank": 0.3})
    m.storage_cap = pyo.Param(m.S, m.Z, initialize={("water_tank", "z1"): 200.0})
    m.zone_cold_storage_power = pyo.Param(m.Z, initialize={"z1": 1.0})
    m.cooling_mask_param = pyo.Param(m.T, initialize={0: 1.0, 1: 0.0})

    import thermanexus.optimization.constraints._storage  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["storage_dynamics"](m, None, None)

    # c_rate×cap = 0.3×200 = 60——zone 功率与 mask 均不介入
    for t in m.T:
        assert pyo.value(
            m.storage_c_rate_charge[t, "water_tank", "z1"].upper
        ) == 60.0
        assert pyo.value(
            m.storage_c_rate_discharge[t, "water_tank", "z1"].upper
        ) == 60.0


def test_cold_storage_gate_requires_dispatch_order():
    """C3 消费 cooling_mask_param——cooling_gate 必须先在 dispatch 中挂载。

    生产路径（INVESTMENT/OPERATION 激活集）顺序守卫 + 端到端：经 dispatch
    挂载 mask 后，供热季步充放上界归零（含 absorption_chiller 门控同源）。
    """
    from thermanexus.optimization.constraints import (
        INVESTMENT_CONSTRAINTS,
        OPERATION_CONSTRAINTS,
        dispatch,
    )

    # 顺序守卫：cooling_gate（挂载 cooling_mask_param）先于 storage_dynamics
    for names in (INVESTMENT_CONSTRAINTS, OPERATION_CONSTRAINTS):
        assert names.index("cooling_gate") < names.index("storage_dynamics")

    m = pyo.ConcreteModel("dispatch_order_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["cold_storage"])
    m.I = pyo.Set(initialize=["absorption_chiller"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_capacity = pyo.Param(
        m.I, m.Z, initialize={("absorption_chiller", "z1"): 10.0}
    )
    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.storage_rte = pyo.Param(m.S, initialize={"cold_storage": 0.85})
    m.storage_self_discharge = pyo.Param(m.S, initialize={"cold_storage": 0.0})
    m.storage_c_rate = pyo.Param(m.S, initialize={"cold_storage": 1.0})
    m.storage_cap = pyo.Param(m.S, m.Z, initialize={("cold_storage", "z1"): 5.0})
    m.zone_cold_storage_power = pyo.Param(m.Z, initialize={"z1": 1.0})

    class _FakeInput:
        cooling_mask = [1.0, 0.0]  # 位置对齐：t0 制冷段、t1 供热季

    dispatch(m, None, _FakeInput(), ["cooling_gate", "storage_dynamics"])

    # cooling_gate 已挂载 mask Param——C3 消费同名 Param 实现时段门控
    assert hasattr(m, "cooling_mask_param")
    assert pyo.value(m.storage_c_rate_charge[0, "cold_storage", "z1"].upper) == 1.0
    assert pyo.value(m.storage_c_rate_charge[1, "cold_storage", "z1"].upper) == 0.0
    assert pyo.value(m.storage_c_rate_discharge[1, "cold_storage", "z1"].upper) == 0.0


def test_storage_no_peak_penalty_without_compensation():
    """comp=0（默认）或 config=None → 无充电避峰惩罚表达式（零变化）。"""
    m = pyo.ConcreteModel("storage_no_peak_penalty_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["water_tank"])
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)

    m.storage_rte = pyo.Param(m.S, initialize={"water_tank": 0.88})
    m.storage_self_discharge = pyo.Param(
        m.S, initialize={"water_tank": 0.002}
    )
    m.storage_c_rate = pyo.Param(m.S, initialize={"water_tank": 0.3})
    m.storage_cap = pyo.Param(
        m.S, m.Z, initialize={("water_tank", "z1"): 200}
    )
    m.electricity_price = pyo.Param(m.T, initialize={0: 100, 1: 400})

    import thermanexus.optimization.constraints._storage  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["storage_dynamics"](m, None, None)

    assert not hasattr(m, "storage_peak_charge_penalty")
