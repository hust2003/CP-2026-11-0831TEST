"""C7 舒适度约束的测试。"""

import pyomo.environ as pyo


def test_c7_skips_without_indoor_temp():
    """C7 does nothing when model lacks x_T_indoor (investment LP mode)."""
    m = pyo.ConcreteModel("c7_skip")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])

    import thermanexus.optimization.constraints._comfort  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["comfort"](m, None, None)

    assert not hasattr(m, "comfort_lower")
    assert not hasattr(m, "comfort_upper")
    assert not hasattr(m, "comfort_init")


def test_c7_adds_bounds_when_indoor_temp_present():
    """C7 adds upper/lower bounds when x_T_indoor exists."""
    m = pyo.ConcreteModel("c7_active")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.x_T_indoor = pyo.Var(m.T, m.Z, domain=pyo.NonNegativeReals)
    m.comfort_T_min = pyo.Param(initialize=18)
    m.comfort_T_max = pyo.Param(initialize=22)

    import thermanexus.optimization.constraints._comfort  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["comfort"](m, None, None)

    assert hasattr(m, "comfort_lower")
    assert hasattr(m, "comfort_upper")
    # No init condition without T_indoor_init param
    assert not hasattr(m, "comfort_init")


def test_c7_adds_initial_condition():
    """C7 pins T_indoor[0] to T_indoor_init when the param exists."""
    m = pyo.ConcreteModel("c7_init")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.x_T_indoor = pyo.Var(m.T, m.Z, domain=pyo.NonNegativeReals)
    m.comfort_T_min = pyo.Param(initialize=18)
    m.comfort_T_max = pyo.Param(initialize=22)
    m.T_indoor_init = pyo.Param(m.Z, initialize={"z1": 20.0})

    import thermanexus.optimization.constraints._comfort  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["comfort"](m, None, None)

    assert hasattr(m, "comfort_init")
    # Verify the init constraint: x_T_indoor[0, z] == T_indoor_init[z]
    # With both fixed at 20.0, the body (LHS) equals 20.0, lhs - rhs = 0
    m.x_T_indoor[0, "z1"].fix(20.0)
    body = pyo.value(m.comfort_init["z1"].body)
    lower = pyo.value(m.comfort_init["z1"].lower)
    upper = pyo.value(m.comfort_init["z1"].upper)
    # Constraint: lower <= body <= upper, where body = x_T_indoor[0, z1]
    # lower = upper = T_indoor_init[z1] = 20.0
    assert abs(body - 20.0) < 1e-6
    assert abs(lower - upper) < 1e-6  # equality constraint
    assert abs(lower - 20.0) < 1e-6


def test_c7_bounds_skip_first_timestep_when_init_present():
    """B1：舒适带不约束 t0——初始条件钉实测状态（可能带外，S5 欠热 14.9-
    16.6°C），带外状态必须 LP 可行并驱动恢复；舒适带只作用于控制轨迹 t>t0
    （标准 MPC 状态约束语义：初值来自测量而非约束）。"""
    m = pyo.ConcreteModel("c7_skip_t0")
    m.T = pyo.Set(initialize=[0, 1, 2])
    m.Z = pyo.Set(initialize=["z1"])
    m.x_T_indoor = pyo.Var(m.T, m.Z, domain=pyo.NonNegativeReals)
    m.comfort_T_min = pyo.Param(initialize=18)
    m.comfort_T_max = pyo.Param(initialize=22)
    m.T_indoor_init = pyo.Param(m.Z, initialize={"z1": 16.0})

    import thermanexus.optimization.constraints._comfort  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["comfort"](m, None, None)

    assert hasattr(m, "comfort_init")
    # 上下界只覆盖 t>0（t0 由初始条件钉值）
    assert sorted(m.comfort_lower.keys()) == [(1, "z1"), (2, "z1")]
    assert sorted(m.comfort_upper.keys()) == [(1, "z1"), (2, "z1")]
    # 带外钉值不导致可行域为空：t0 钉 16°C < T_min，LP 仍可行（下方检查约束
    # 集合即证明 t0 不受上下界约束）
    assert (0, "z1") not in m.comfort_lower


def test_c7_heating_recovery_out_of_band_init():
    """供热带恢复时限（2026-08-16 P1-1）：带外初值（过热 25°C）在恢复期内
    允许以初值为上限（不允许更热），K 步后回到带内。"""
    m = pyo.ConcreteModel("c7_heat_rec")
    m.T = pyo.Set(initialize=list(range(30)))  # 30 步
    m.Z = pyo.Set(initialize=["z1"])
    m.x_T_indoor = pyo.Var(m.T, m.Z, domain=pyo.NonNegativeReals)
    m.comfort_T_min = pyo.Param(initialize=18)
    m.comfort_T_max = pyo.Params = None
    m.del_component("comfort_T_max")
    m.comfort_T_max = pyo.Param(initialize=22)
    m.T_indoor_init = pyo.Param(m.Z, initialize={"z1": 25.0})

    import thermanexus.optimization.constraints._comfort  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    CONSTRAINT_REGISTRY["comfort"](m, None, None)
    t0 = 0
    # 恢复期内（t=1）：上限 = max(22, 25) = 25（不允许更热）
    assert float(m.comfort_upper[1, "z1"].upper) == 25.0
    # 恢复期外（t=25）：上限 = 22
    assert float(m.comfort_upper[25, "z1"].upper) == 22.0


def test_c7_heating_recovery_in_band_init_unchanged():
    """带内起步（20°C）→ 恢复语义 min/max 夹取 = 原带界（零影响）。"""
    m = pyo.ConcreteModel("c7_heat_rec_in")
    m.T = pyo.Set(initialize=[0, 1, 2])
    m.Z = pyo.Set(initialize=["z1"])
    m.x_T_indoor = pyo.Var(m.T, m.Z, domain=pyo.NonNegativeReals)
    m.comfort_T_min = pyo.Param(initialize=18)
    m.comfort_T_max = pyo.Param(initialize=22)
    m.T_indoor_init = pyo.Param(m.Z, initialize={"z1": 20.0})

    import thermanexus.optimization.constraints._comfort  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    CONSTRAINT_REGISTRY["comfort"](m, None, None)
    assert float(m.comfort_upper[1, "z1"].upper) == 22.0
    assert float(m.comfort_lower[1, "z1"].lower) == 18.0
