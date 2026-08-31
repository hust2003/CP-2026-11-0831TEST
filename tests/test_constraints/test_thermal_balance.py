"""C2 热平衡约束的测试。"""

import pyomo.environ as pyo


def test_c2_thermal_balance_smoke():
    """Thermal balance: sum(out) + sum(discharge) - sum(charge) = demand."""
    m = pyo.ConcreteModel("c2_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["src_a", "src_b"])
    m.S = pyo.Set(initialize=["sto_a"])
    m.P = pyo.Set(initialize=[])  # no pipes in this test

    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)

    # demand param
    m.demand = pyo.Param(m.T, m.Z, initialize={(0, "z1"): 100.0})

    import thermanexus.optimization.constraints._thermal_balance  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    # storage_dynamics 激活是储热项参与热平衡的前提（dispatch 设置此标记）
    m._active_constraints = {"storage_dynamics"}
    CONSTRAINT_REGISTRY["thermal_balance"](m, None, None)

    assert hasattr(m, "thermal_balance")
    # fix variables and check
    m.x_out[0, "src_a", "z1"].fix(60)
    m.x_out[0, "src_b", "z1"].fix(30)
    m.x_discharge[0, "sto_a", "z1"].fix(15)
    m.x_charge[0, "sto_a", "z1"].fix(5)
    # 60 + 30 + 15 - 5 = 100  -> should balance at 100
    body = pyo.value(m.thermal_balance[0, "z1"].body)
    assert abs(body - 100.0) < 1e-6


def test_c2_with_thermal_dynamics():
    """Thermal balance with UA correction and C·dT/dt term."""
    m = pyo.ConcreteModel("c2_dyn")
    m.T = pyo.Set(initialize=[0, 1])  # 2 timesteps
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["src_a"])
    m.S = pyo.Set(initialize=[])
    m.P = pyo.Set(initialize=[])

    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)

    # demand at setpoint (20 deg C): 50 MW
    m.demand = pyo.Param(m.T, m.Z, initialize={
        (0, "z1"): 50.0, (1, "z1"): 50.0,
    })

    # Building thermal params
    m.building_UA_MW_per_K = pyo.Param(m.Z, initialize={"z1": 2.0})  # MW/K
    m.building_C_MW_per_K_per_h = pyo.Param(m.Z, initialize={"z1": 5.0})  # MW/(K·h)
    m.T_setpoint_z = pyo.Param(m.Z, initialize={"z1": 20.0})  # deg C
    m.x_T_indoor = pyo.Var(m.T, m.Z, domain=pyo.NonNegativeReals)

    import thermanexus.optimization.constraints._thermal_balance  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["thermal_balance"](m, None, None)

    assert hasattr(m, "thermal_balance")

    # Scenario: t=0, T=19.0, supply=40 MW
    #   UA correction: -2.0 * (19 - 20) = +2.0 (subtracted from lhs,
    #     so -(-2.0) → effective +2 MW from UA correction)
    #   C term: -5.0 * (T[1] - 19)
    #   If T[1] = 19.5 (rising → charging thermal mass):
    #     -5.0 * 0.5 = -2.5 (subtracted from lhs, costs supply)
    #   Constraint: 40 - [2.0*(19-20)] - [5.0*(19.5-19)] = 40 + 2 - 2.5 = 39.5
    #   Wait, let me re-derive:
    #   lhs = x_out - UA*(T - T_set) - C*(T[1] - T[0])
    #   lhs = 40 - 2.0*(-1) - 5.0*0.5 = 40 + 2 - 2.5 = 39.5
    #   demand = 50, so constraint says 39.5 == 50 → infeasible
    #
    # Better scenario: T[0]=18, T[1]=18, supply matches reduced loss
    #   UA correction: -2.0*(18-20) = +4.0 (less heat loss than at 20°C)
    #   C term: -5.0*(18-18) = 0 (no charging)
    #   lhs = 46 + 4 + 0 = 50 == demand
    m.x_out[0, "src_a", "z1"].fix(46.0)
    m.x_T_indoor[0, "z1"].fix(18.0)
    m.x_T_indoor[1, "z1"].fix(18.0)
    body = pyo.value(m.thermal_balance[0, "z1"].body)
    assert abs(body - 50.0) < 1e-6

    # Last timestep (t=1): no C term (t+1 doesn't exist)
    #   T[1]=18, UA correction: -2.0*(18-20) = +4.0
    #   lhs = 46 + 4 = 50 == demand
    m.x_out[1, "src_a", "z1"].fix(46.0)
    body_t1 = pyo.value(m.thermal_balance[1, "z1"].body)
    assert abs(body_t1 - 50.0) < 1e-6


def test_c2_cooling_step_uses_cooling_params():
    """方案 A（2026-08-13）+ 二次修正（符号翻转）：C2 制冷步用制冷集参数
    （观测 = 制冷子集均值，LP 动力学须同口径）；供热步用加热参数（既有
    行为逐位不变）。mask 在约束构建期烘焙（pyo.value 常量求值——与 C7
    comfort_cooling_mask 同为构建期常量语义）。

    制冷平衡式（物理推导 + thermasim 口径核实——building_ensemble
    rhs_indoor 中 Q_cool 为负热注入，C·ΔT = 得热 − 制冷出力）：

        Σx_out = demand − UA_cool·(T − T_set_cool) − C_cool·ΔT

    约束形式两处符号均与供热相反（供热 lhs −= UA·(T−T_set)、lhs −= C·ΔT）：

        lhs += UA_cool·(T − T_set_cool)；lhs += C_cool·(T_next − T)

    场景 t=0 制冷步（含 C 项）：UA_cool=1.0, Tset_cool=26, C_cool=3.0：
      T0=27、T1=27（稳态）：lhs = x_out + 1.0×(27−26) + 0 = x_out + 1
        → x_out = 49 < demand 50（T > 设定点 → 围护得热小于需求 → 供给
        减 1；供热式相反方向 x_out = 51）
      T0=35、T1=35（诊断场景 T=T_amb=35）：lhs = x_out + 9 → x_out = 41
        ——修正使 Σx_out 减小（供热式加 9：x_out = 59 → 21 GW 双计根因）
      T0=27、T1=27.5（ΔT=+0.5，热惯性吸热 → 供给再减 1.5）：x_out = 47.5
    供热步 t=1（末步无 C 项）：加热参数逐位不变（x_out = 48）。
    """
    m = pyo.ConcreteModel("c2_cool")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["src_a"])
    m.S = pyo.Set(initialize=[])
    m.P = pyo.Set(initialize=[])

    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.demand = pyo.Param(m.T, m.Z, initialize={(0, "z1"): 50.0, (1, "z1"): 50.0})

    # 加热参数（既有）
    m.building_UA_MW_per_K = pyo.Param(m.Z, initialize={"z1": 2.0})
    m.building_C_MW_per_K_per_h = pyo.Param(m.Z, initialize={"z1": 5.0})
    m.T_setpoint_z = pyo.Param(m.Z, initialize={"z1": 20.0})
    # 制冷参数（方案 A）
    m.building_UA_cooling_MW_per_K = pyo.Param(m.Z, initialize={"z1": 1.0})
    m.building_C_cooling_MW_per_K_per_h = pyo.Param(m.Z, initialize={"z1": 3.0})
    m.T_setpoint_cooling_z = pyo.Param(m.Z, initialize={"z1": 26.0})
    m.cooling_mask_t = pyo.Param(m.T, initialize={0: 1, 1: 0}, within=pyo.Binary)
    m.x_T_indoor = pyo.Var(m.T, m.Z, domain=pyo.NonNegativeReals)

    import thermanexus.optimization.constraints._thermal_balance  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["thermal_balance"](m, None, None)

    assert hasattr(m, "thermal_balance")

    # t=0 制冷步稳态（T=27 > T_set=26）：UA 修正 −1 → x_out = 49 < 50
    m.x_out[0, "src_a", "z1"].fix(49.0)
    m.x_T_indoor[0, "z1"].fix(27.0)
    m.x_T_indoor[1, "z1"].fix(27.0)
    body0 = pyo.value(m.thermal_balance[0, "z1"].body)
    assert abs(body0 - 50.0) < 1e-6  # 49 + 1 + 0 = 50（制冷参数）

    # 诊断场景：T=T_amb=35——修正使 Σx_out 减小（x_out = 41；供热式需 59
    # ——供热修正 +9 双计围护项 = 21 GW > 容量 6.8 GW 的根因）
    m.x_out[0, "src_a", "z1"].fix(41.0)
    m.x_T_indoor[0, "z1"].fix(35.0)
    m.x_T_indoor[1, "z1"].fix(35.0)
    body35 = pyo.value(m.thermal_balance[0, "z1"].body)
    assert abs(body35 - 50.0) < 1e-6  # 41 + 9 + 0 = 50（制冷修正符号）

    # 升温 ΔT=+0.5（热惯性吸热 → 供给减 1.5）：x_out = 47.5
    # 反证：供热式 C 符号（lhs −= C·ΔT）同输入会得到 x_out = 50.5——
    # 制冷 C 项确为加回 lhs（C·ΔT = 得热 − 制冷出力，thermasim 口径）
    m.x_out[0, "src_a", "z1"].fix(47.5)
    m.x_T_indoor[0, "z1"].fix(27.0)
    m.x_T_indoor[1, "z1"].fix(27.5)
    body_warm = pyo.value(m.thermal_balance[0, "z1"].body)
    assert abs(body_warm - 50.0) < 1e-6  # 47.5 + 1 + 1.5 = 50（制冷参数）
    assert abs(body_warm - 50.5) > 1e-6  # 供热式 C 符号方向相反

    # t=1 供热步：加热参数（末步无 C 项；T[1] 复位为 19.0——上一步断言
    # 固定了 T[1]=27.5）
    m.x_out[1, "src_a", "z1"].fix(48.0)
    m.x_T_indoor[1, "z1"].fix(19.0)
    body1 = pyo.value(m.thermal_balance[1, "z1"].body)
    assert abs(body1 - 50.0) < 1e-6  # 48 + 2 = 50（加热参数）

    # 反证：若无制冷切换（加热参数）t=0 的 body 应不同——制冷参数确被消费
    # 加热参数 UA=2.0/C=5.0（T0=27, T1=27.5）：lhs = x_out − 2×(27−20)
    # − 5×0.5 = 47.5 − 14 − 2.5 = 31
    assert abs(body_warm - 31.0) > 1e-6


def test_c2_building_mass_not_network_source():
    """建筑热惯性非管网热源（RHS≥0，2026-08-16 P1-1 供热口径）。

    供热分支：demand + UA·(T−Tsp) + C·(T[t+1]−T[t]) ≥ 0——建筑放热只允许
    抵消本 zone 需求（自由运行速率内），不可经管网导出。
    """
    m = pyo.ConcreteModel("c2_mass_src")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["src_a"])
    m.S = pyo.Set(initialize=[])
    m.P = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.demand = pyo.Param(m.T, m.Z, initialize={(0, "z1"): 10.0, (1, "z1"): 10.0})
    m.building_UA_MW_per_K = pyo.Param(m.Z, initialize={"z1": 2.0})
    m.building_C_MW_per_K_per_h = pyo.Param(m.Z, initialize={"z1": 5.0})
    m.T_setpoint_z = pyo.Param(m.Z, initialize={"z1": 20.0})
    m.x_T_indoor = pyo.Var(m.T, m.Z, domain=pyo.NonNegativeReals)
    m.x_T_indoor[0, "z1"].fix(25.0)
    m.x_T_indoor[1, "z1"].fix(24.5)
    m.x_out[0, "src_a", "z1"].fix(0.0)
    m.x_out[1, "src_a", "z1"].fix(0.0)

    import thermanexus.optimization.constraints._thermal_balance  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    m._active_constraints = set()
    CONSTRAINT_REGISTRY["thermal_balance"](m, None, None)

    assert hasattr(m, "building_mass_not_network_source")
    # RHS = demand + UA·(T−Tsp) + C·ΔT = 10 + 2×5 + 5×(−0.5) = 17.5 ≥ 0 ✓
    body = pyo.value(
        m.building_mass_not_network_source[0, "z1"].body
    )
    assert abs(body - 17.5) < 1e-6

    # 过热 zone 快速冷却（C·ΔT 大负）→ RHS < 0 → 约束违例
    m.x_T_indoor[1, "z1"].fix(20.0)  # ΔT = −5 → RHS = 10+10−25 = −5 < 0
    body2 = pyo.value(
        m.building_mass_not_network_source[0, "z1"].body
    )
    assert abs(body2 - (-5.0)) < 1e-6

    # 最后时间步（无 C·ΔT）不约束
    assert (1, "z1") not in m.building_mass_not_network_source
