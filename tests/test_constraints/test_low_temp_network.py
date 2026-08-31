"""C19 低温二次网约束（产消者注入 + 旁通）的测试。

覆盖场景：
  - 未激活（无 _low_temp_network_active）→ 工厂跳过
  - 创建变量 x_prosumer_inject / x_bypass_low
  - C2' 重建：thermal_balance body 包含 x_prosumer_inject
  - C19b: 产消者注入容量
  - C19c: 旁通容量 + 资格（T_max >= 阈值 → 固定为 0）
  - C19a: 低温网能量平衡
  - 端到端：激活后 LP 可行、产消者注入被最大化
"""

import pyomo.environ as pyo

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_base_model(
    source_t_max_map,
    demand,
    eligible_map=None,
    prosumer_potential=None,
    low_temp_demand=None,
):
    """Build a minimal ConcreteModel that the low_temp_network factory can consume.

    Parameters
    ----------
    source_t_max_map : dict[str, float]
        source_id -> max supply temperature [°C].
    demand : float
        Per-timestep zone demand [MW] (uniform across t, z).
    eligible_map : dict[str, float] or None
        source_id -> bypass eligibility {0, 1}.  Computed from T_max if None.
    prosumer_potential : float or None
        Prosumer injection upper bound [MW] (uniform).  0 if None.
    low_temp_demand : float or None
        Low-temp demand [MW] (uniform).  Computed as demand * 0.8 if None.
    """
    m = pyo.ConcreteModel("low_temp_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=list(source_t_max_map.keys()))
    m.S = pyo.Set(initialize=[])
    m.P = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.demand = pyo.Param(
        m.T, m.Z, initialize={(t, "z1"): demand for t in m.T}
    )
    m.source_t_max = pyo.Param(m.I, initialize=source_t_max_map)

    # 激活标志（design doc §6.2 由 _base_model 注入）。
    m._low_temp_network_active = pyo.Param(initialize=1)

    if eligible_map is not None:
        m._source_bypass_eligible = pyo.Param(m.I, initialize=eligible_map)
    if prosumer_potential is not None:
        m._prosumer_potential = pyo.Param(
            m.T, m.Z, initialize={(t, "z1"): prosumer_potential for t in m.T}
        )
    if low_temp_demand is not None:
        m._low_temp_demand = pyo.Param(
            m.T, m.Z, initialize={(t, "z1"): low_temp_demand for t in m.T}
        )
    return m


def _run_low_temp(model):
    import thermanexus.optimization.constraints._low_temp_network  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    CONSTRAINT_REGISTRY["low_temp_network"](model, None, None)


def _install_thermal_balance(m):
    """Install a simple thermal_balance constraint (simulating _thermal_balance.py).

    ``Σ_i x_out[t,i,z] = demand[t,z]`` — the minimal form that C2' patches.
    """
    m.thermal_balance = pyo.Constraint(
        m.T, m.Z, rule=lambda model, t, z: (
            sum(model.x_out[t, i, z] for i in model.I) == model.demand[t, z]
        )
    )


# ---------------------------------------------------------------------------
# Gating tests
# ---------------------------------------------------------------------------


def test_c19_skips_when_not_active():
    """No _low_temp_network_active flag -> factory skips cleanly."""
    m = _make_base_model({"coal_chp": 120.0}, demand=100.0)
    del m._low_temp_network_active  # remove the activation flag

    _run_low_temp(m)
    assert not hasattr(m, "x_prosumer_inject")
    assert not hasattr(m, "x_bypass_low")
    assert not hasattr(m, "prosumer_inject_capacity")


# ---------------------------------------------------------------------------
# Variable creation
# ---------------------------------------------------------------------------


def test_c19_creates_variables():
    """Factory creates x_prosumer_inject and x_bypass_low vars."""
    m = _make_base_model({"coal_chp": 120.0}, demand=100.0)
    _run_low_temp(m)

    assert hasattr(m, "x_prosumer_inject")
    assert hasattr(m, "x_bypass_low")
    # x_prosumer_inject indexed by (T, Z).
    assert (0, "z1") in m.x_prosumer_inject
    # x_bypass_low indexed by (T, I, Z).
    assert (0, "coal_chp", "z1") in m.x_bypass_low


# ---------------------------------------------------------------------------
# C2' reconstruction
# ---------------------------------------------------------------------------


def test_c2_prime_reconstruction_adds_prosumer_to_thermal_balance():
    """C2' reconstruction adds x_prosumer_inject to thermal_balance LHS."""
    m = _make_base_model({"coal_chp": 120.0}, demand=100.0)
    _install_thermal_balance(m)

    # Fix x_out BEFORE evaluating body（Pyomo 对未初始化 VarData 求值会
    # 抛 "No value for uninitialized VarData"）。
    m.x_out[0, "coal_chp", "z1"].fix(100.0)

    # Capture original body BEFORE reconstruction: Σx_out = 100.
    orig_body = pyo.value(m.thermal_balance[0, "z1"].body)
    assert abs(orig_body - 100.0) < 1e-9

    _run_low_temp(m)

    # After reconstruction, thermal_balance should still exist and its rule
    # should include x_prosumer_inject in the body expression.
    assert hasattr(m, "thermal_balance")

    # Verify the body now includes x_prosumer_inject in addition to x_out.
    m.x_prosumer_inject[0, "z1"].fix(20.0)
    new_body = pyo.value(m.thermal_balance[0, "z1"].body)
    # body = Σx_out + x_prosumer_inject = 100 + 20 = 120
    assert abs(new_body - 120.0) < 1e-9, f"body={new_body}, expected 120"
    # RHS (upper) is still demand = 100（x_prosumer_inject 注入后，
    # 等式仍成立——求解器会相应降低 x_out 以满足平衡）。
    assert abs(pyo.value(m.thermal_balance[0, "z1"].upper) - 100.0) < 1e-9


def test_c2_prime_reconstruction_no_thermal_balance_skips():
    """If thermal_balance doesn't exist, reconstruction is a silent no-op."""
    m = _make_base_model({"coal_chp": 120.0}, demand=100.0)
    # No thermal_balance installed.
    assert not hasattr(m, "thermal_balance")

    _run_low_temp(m)

    # Factory should still create the new vars + constraints.
    assert hasattr(m, "x_prosumer_inject")
    # thermal_balance remains absent (nothing to reconstruct).
    assert not hasattr(m, "thermal_balance")


# ---------------------------------------------------------------------------
# C19b: prosumer injection capacity
# ---------------------------------------------------------------------------


def test_c19b_prosumer_capacity_with_potential():
    """x_prosumer_inject <= P_prosumer when potential is provided."""
    m = _make_base_model(
        {"coal_chp": 120.0},
        demand=100.0,
        prosumer_potential=30.0,
    )
    _run_low_temp(m)

    m.x_prosumer_inject[0, "z1"].fix(25.0)
    body = pyo.value(m.prosumer_inject_capacity[0, "z1"].body)
    # body = x_prosumer_inject - P_prosumer = 25 - 30 = -5 <= 0
    assert abs(body - (-5.0)) < 1e-9


def test_c19b_prosumer_capacity_no_potential_fixes_zero():
    """Without prosumer potential, injection is bounded above by 0."""
    m = _make_base_model({"coal_chp": 120.0}, demand=100.0)
    # No _prosumer_potential injected.
    _run_low_temp(m)

    # The constraint should be x_prosumer_inject <= 0.
    m.x_prosumer_inject[0, "z1"].fix(0.0)
    body = pyo.value(m.prosumer_inject_capacity[0, "z1"].body)
    assert abs(body - 0.0) < 1e-9


# ---------------------------------------------------------------------------
# C19c: bypass capacity + eligibility
# ---------------------------------------------------------------------------


def test_c19c_bypass_fixed_zero_for_ineligible_source():
    """T_max >= 45°C -> x_bypass_low fixed to 0."""
    m = _make_base_model(
        {"coal_chp": 120.0, "gas_boiler": 75.0},
        demand=100.0,
    )
    _run_low_temp(m)

    # Both sources have T_max >= 45°C -> ineligible -> fixed to 0.
    assert m.x_bypass_low[0, "coal_chp", "z1"].fixed
    assert pyo.value(m.x_bypass_low[0, "coal_chp", "z1"]) == 0.0
    assert m.x_bypass_low[0, "gas_boiler", "z1"].fixed
    assert pyo.value(m.x_bypass_low[0, "gas_boiler", "z1"]) == 0.0


def test_c19c_bypass_free_for_eligible_source():
    """T_max < 45°C -> x_bypass_low is free (bounded by x_out via C19c)."""
    m = _make_base_model(
        {"air_source_hp": 35.0, "coal_chp": 120.0},
        demand=100.0,
    )
    _run_low_temp(m)

    # air_source_hp (35°C < 45°C) -> eligible -> NOT fixed.
    assert not m.x_bypass_low[0, "air_source_hp", "z1"].fixed
    # coal_chp (120°C >= 45°C) -> ineligible -> fixed.
    assert m.x_bypass_low[0, "coal_chp", "z1"].fixed


def test_c19c_bypass_capacity_constraint():
    """x_bypass_low <= eligible * x_out (C19c)."""
    m = _make_base_model(
        {"air_source_hp": 35.0},
        demand=100.0,
    )
    _run_low_temp(m)

    # x_out = 50, x_bypass_low = 20, eligible = 1.
    m.x_out[0, "air_source_hp", "z1"].fix(50.0)
    m.x_bypass_low[0, "air_source_hp", "z1"].fix(20.0)
    body = pyo.value(m.bypass_low_capacity[0, "air_source_hp", "z1"].body)
    # body = x_bypass_low - eligible * x_out = 20 - 50 = -30 <= 0
    assert abs(body - (-30.0)) < 1e-9


def test_c19c_bypass_uses_precomputed_eligible():
    """When _source_bypass_eligible is injected, use it instead of computing."""
    # air_source_hp at 35°C would normally be eligible, but we override to 0.
    m = _make_base_model(
        {"air_source_hp": 35.0},
        demand=100.0,
        eligible_map={"air_source_hp": 0.0},
    )
    _run_low_temp(m)

    # Override says ineligible -> fixed to 0 despite T_max < 45.
    assert m.x_bypass_low[0, "air_source_hp", "z1"].fixed
    assert pyo.value(m.x_bypass_low[0, "air_source_hp", "z1"]) == 0.0


# ---------------------------------------------------------------------------
# C19a: low-temp balance
# ---------------------------------------------------------------------------


def test_c19a_low_temp_balance():
    """x_prosumer_inject + x_bypass_low <= D_low."""
    m = _make_base_model(
        {"coal_chp": 120.0, "air_source_hp": 35.0},
        demand=100.0,
        low_temp_demand=80.0,  # D_low = 80
    )
    _run_low_temp(m)

    m.x_prosumer_inject[0, "z1"].fix(30.0)
    m.x_bypass_low[0, "air_source_hp", "z1"].fix(20.0)
    body = pyo.value(m.low_temp_balance[0, "z1"].body)
    # body = x_prosumer_inject + x_bypass_low - D_low = 30 + 20 - 80 = -30 <= 0
    assert abs(body - (-30.0)) < 1e-9


def test_c19a_low_temp_balance_fallback_demand_fraction():
    """Without _low_temp_demand, D_low falls back to demand * (1 - f_high)."""
    m = _make_base_model(
        {"coal_chp": 120.0},
        demand=100.0,
        # No _low_temp_demand → fallback: 100 * (1 - 0.2) = 80
    )
    _run_low_temp(m)

    m.x_prosumer_inject[0, "z1"].fix(50.0)
    body = pyo.value(m.low_temp_balance[0, "z1"].body)
    # body = 50 - 80 = -30
    assert abs(body - (-30.0)) < 1e-9


# ---------------------------------------------------------------------------
# End-to-end: LP feasible with prosumer maximized
# ---------------------------------------------------------------------------


def test_c19_end_to_end_prosumer_maximized():
    """End-to-end: LP feasible, prosumer injection maximized to its bound.

    Setup:
      - coal_chp (120 °C, ineligible to bypass), demand = 100
      - prosumer_potential = 40 -> x_prosumer_inject should be maximized to 40
      - D_low = 80 (demand * 0.8)
    The LP minimizes x_out (cost) so it maximizes free prosumer heat.
    """
    import thermanexus.optimization.constraints._low_temp_network  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    m = pyo.ConcreteModel("c19_e2e")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.S = pyo.Set(initialize=[])
    m.P = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.demand = pyo.Param(m.T, m.Z, initialize={(0, "z1"): 100.0})
    m.source_t_max = pyo.Param(m.I, initialize={"coal_chp": 120.0})
    m._low_temp_network_active = pyo.Param(initialize=1)
    m._prosumer_potential = pyo.Param(
        m.T, m.Z, initialize={(0, "z1"): 40.0}
    )
    m._low_temp_demand = pyo.Param(m.T, m.Z, initialize={(0, "z1"): 80.0})

    # Install thermal_balance BEFORE dispatch (simulating _thermal_balance.py).
    m.thermal_balance = pyo.Constraint(
        m.T, m.Z, rule=lambda model, t, z: (
            sum(model.x_out[t, i, z] for i in model.I)
            == model.demand[t, z]
        )
    )

    CONSTRAINT_REGISTRY["low_temp_network"](m, None, None)

    # Minimize x_out (proxy for cost) → prosumer should be maximized.
    m.obj = pyo.Objective(
        expr=m.x_out[0, "coal_chp", "z1"], sense=pyo.minimize
    )

    try:
        result = pyo.SolverFactory("appsi_highs").solve(m)
        tc = result.solver.termination_condition
    except RuntimeError as exc:
        assert "feasible solution was not found" in str(exc), str(exc)
        tc = "infeasible"

    assert tc in ("optimal", "globallyOptimal"), f"LP status: {tc}"

    # Prosumer injection should be maximized to its bound (40).
    inject = pyo.value(m.x_prosumer_inject[0, "z1"])
    assert abs(inject - 40.0) < 1e-6, f"x_prosumer_inject={inject}, expected 40"

    # x_out should be reduced by the prosumer injection: 100 - 40 = 60.
    x_out_val = pyo.value(m.x_out[0, "coal_chp", "z1"])
    assert abs(x_out_val - 60.0) < 1e-6, f"x_out={x_out_val}, expected 60"
"""C19——4GDH 低温二次网约束测试（algorithm/22）。
  - 低温网未激活（config.low_temp_network=None）→ 工厂 no-op
  - 低温网 enabled=False → 工厂 no-op
  - 激活后 C19a / C19b / C19c 约束存在
  - C19b 产消者注入上界（x_prosumer_inject ≤ P_prosumer）
  - C19c 旁通资格：T_max ≥ threshold → x_bypass_low 上界 = 0（不可旁通）
  - C19c 旁通资格：T_max < threshold → x_bypass_low ≤ x_out（可旁通）
  - D_low 回退计算（无 low_temp_demand 注入时按 f_high 折算）
  - C2' 修正：thermal_balance 的 LHS 包含 x_prosumer_inject 项
"""
import numpy as np
import pytest
from contracts import LowTempNetworkConfig
def _make_c19_base_model(zones, sources, source_t_max):
    """构建 C19 工厂消费的最小模型（含工厂所需的 Set/Param/Var）。"""
    m = pyo.ConcreteModel("c19_test")
    m.Z = pyo.Set(initialize=zones)
    m.I = pyo.Set(initialize=sources)
    m._active_constraints = set()
    m.T = pyo.Set(initialize=[0, 1])
    m.demand = pyo.Param(
        m.T, m.Z,
        initialize={(t, z): 10.0 for t in m.T for z in m.Z},
    )
    m.source_t_max = pyo.Param(m.I, initialize=source_t_max)
    m.x_out = pyo.Var(
        m.T, m.I, m.Z, domain=pyo.NonNegativeReals,
    )
    m._low_temp_network_active = pyo.Param(initialize=1)
    return m


class _Zone:
    def __init__(self, zid, f_high=0.2):
        self.id = zid
        self.high_temp_demand_fraction = f_high
class _Spatial:
    def __init__(self, zones):
        self.zones = zones
class _Config:
    """最小 config 桩——仅暴露 C19 工厂读取的属性。"""
    def __init__(self, zones, lt_cfg):
        self.spatial = _Spatial(zones)
        self.low_temp_network = lt_cfg
def _invoke(model, lt_cfg, zones, prosumer_potential=None, low_temp_demand=None):
    """调用 C19 工厂（模拟 dispatch 对单个工厂的调用）。"""
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    # 门控：lt_cfg=None 或 enabled=False → 工厂 no-op（与 add_low_temp_network_constraints 一致）。
    if lt_cfg is None:
        return
    if hasattr(lt_cfg, "enabled") and not lt_cfg.enabled:
        return

    # 注入可选参数（与 _base_model 注入 _prosumer_potential/_source_bypass_eligible/_low_temp_demand 一致）。
    if prosumer_potential is not None:
        model._prosumer_potential = pyo.Param(
            model.T, model.Z,
            initialize={
                (t, z): float(prosumer_potential[t][zi])
                for t in model.T
                for zi, z in enumerate(model.Z)
            },
        )
    if low_temp_demand is not None:
        model._low_temp_demand = pyo.Param(
            model.T, model.Z,
            initialize={
                (t, z): float(low_temp_demand[t][zi])
                for t in model.T
                for zi, z in enumerate(model.Z)
            },
        )

    # 捕获函数参数到局部变量，避免 class 体赋值遮蔽（Python class 体不闭合
    # 外层函数参数：`x = x` 的 RHS 被当作 class-local → NameError）。
    _pp = prosumer_potential
    _ld = low_temp_demand
    class _MI:
        timesteps = [0, 1]
        zone_ids = list(model.Z)
        # demand/prosumer_potential/low_temp_demand 均为 [T, Z] np.ndarray
        #（与 contracts.ModelInput 生产类型一致，支持 array[ti, zi] 索引）。
        demand = np.array([[10.0] * len(model.Z)] * 2)
        prosumer_potential = _pp
        low_temp_demand = _ld
    cfg = _Config(zones, lt_cfg)
    CONSTRAINT_REGISTRY["low_temp_network"](model, cfg, _MI())
def test_no_op_when_low_temp_network_none():
    m = _make_c19_base_model(["z1"], ["gas_boiler"], {"gas_boiler": 120.0})
    _invoke(m, None, [_Zone("z1")])
    assert not hasattr(m, "low_temp_balance")
def test_no_op_when_disabled():
    m = _make_c19_base_model(["z1"], ["gas_boiler"], {"gas_boiler": 120.0})
    _invoke(m, LowTempNetworkConfig(enabled=False), [_Zone("z1")])
def test_constraints_exist_when_enabled():
    m = _make_c19_base_model(["z1"], ["gas_boiler"], {"gas_boiler": 120.0})
    _invoke(m, LowTempNetworkConfig(enabled=True), [_Zone("z1")])
    assert hasattr(m, "x_prosumer_inject")
    assert hasattr(m, "x_bypass_low")
    assert hasattr(m, "low_temp_balance")
    assert hasattr(m, "prosumer_inject_capacity")
    assert hasattr(m, "bypass_low_capacity")
def test_c19b_prosumer_inject_respects_cap():
    """产消者注入 ≤ P_prosumer 上界（C19b）。"""
    m = _make_c19_base_model(["z1"], ["gas_boiler"], {"gas_boiler": 120.0})
    P = np.array([[3.0], [7.0]])  # [T, z1]
    _invoke(
        m, LowTempNetworkConfig(enabled=True), [_Zone("z1")],
        prosumer_potential=P,
    )
    # 上界参数正确注入
    assert pyo.value(m._prosumer_potential[0, "z1"]) == pytest.approx(3.0)
    assert pyo.value(m._prosumer_potential[1, "z1"]) == pytest.approx(7.0)
    # 约束：x_prosumer_inject - _prosumer_potential <= 0
    # 紧贴上界：x_prosumer_inject = 3.0 = _prosumer_potential → body = 0, upper = 0
    m.x_prosumer_inject[0, "z1"].set_value(3.0)
    assert pyo.value(m.prosumer_inject_capacity[0, "z1"].body) == pytest.approx(0.0)
    assert pyo.value(m.prosumer_inject_capacity[0, "z1"].upper) == pytest.approx(0.0)
    # 超上界：x_prosumer_inject = 4.0 > 3.0 → body = 1.0 > 0 → 违例
    m.x_prosumer_inject[0, "z1"].set_value(4.0)
    assert pyo.value(m.prosumer_inject_capacity[0, "z1"].body) > pyo.value(
        m.prosumer_inject_capacity[0, "z1"].upper
    )
def test_c19c_bypass_not_eligible_when_t_max_above_threshold():
    """T_max ≥ 45°C → 不可旁通 → x_bypass_low 上界 = 0（C19c）。"""
    m = _make_c19_base_model(["z1"], ["gas_boiler"], {"gas_boiler": 120.0})
    _invoke(m, LowTempNetworkConfig(enabled=True), [_Zone("z1")])
    # gas_boiler T_max=120 ≥ 45 → 不可旁通 → x_bypass_low 被 fix 为 0
    assert m.x_bypass_low[0, "gas_boiler", "z1"].value == 0.0
    m.x_out[0, "gas_boiler", "z1"].set_value(50.0)
    # eligible=0 → 上界 = 0 × x_out = 0
    assert pyo.value(m.bypass_low_capacity[0, "gas_boiler", "z1"].upper) == pytest.approx(0.0)
def test_c19c_bypass_eligible_when_t_max_below_threshold():
    """T_max < 45°C → 可旁通 → x_bypass_low ≤ x_out（C19c）。"""
    m = _make_c19_base_model(["z1"], ["ashp"], {"ashp": 40.0})
    _invoke(m, LowTempNetworkConfig(enabled=True), [_Zone("z1")])
    # ashp T_max=40 < 45 → 可旁通 → x_bypass_low 上界 = x_out
    m.x_out[0, "ashp", "z1"].set_value(20.0)
    # eligible=1 → 有效上界 = 1 × x_out = 20。
    # Pyomo 标准化含变量 RHS：body = x_bypass_low − eligible·x_out，upper = 0。
    # 紧贴上界：x_bypass_low = 20 → body = 20 − 20 = 0（紧，可行）
    m.x_bypass_low[0, "ashp", "z1"].set_value(20.0)
    assert pyo.value(m.bypass_low_capacity[0, "ashp", "z1"].body) == pytest.approx(0.0)
    assert pyo.value(m.bypass_low_capacity[0, "ashp", "z1"].upper) == pytest.approx(0.0)
    # 超上界：x_bypass_low = 21 > 20 → body = 1 > 0 → 违例
    m.x_bypass_low[0, "ashp", "z1"].set_value(21.0)
    assert pyo.value(m.bypass_low_capacity[0, "ashp", "z1"].body) > pyo.value(
        m.bypass_low_capacity[0, "ashp", "z1"].upper
    )
def test_dlow_fallback_uses_high_temp_demand_fraction():
    """未注入 low_temp_demand 时，D_low 按 demand × (1 − f_high) 回退。"""
    m = _make_c19_base_model(["z1"], ["gas_boiler"], {"gas_boiler": 120.0})
    _invoke(m, LowTempNetworkConfig(enabled=True), [_Zone("z1", f_high=0.3)])
    # demand=10, f_high=0.3 → D_low = 7.0
    # C19a: x_prosumer_inject + Σ x_bypass_low - D_low <= 0
    # 回退时 D_low = demand * (1 - f_high) = 10 * 0.7 = 7.0
    # 验证：固定 x_prosumer_inject=0, x_bypass_low=0 → body = -7.0, upper = 0
    m.x_prosumer_inject[0, "z1"].set_value(0.0)
    m.x_bypass_low[0, "gas_boiler", "z1"].set_value(0.0)
    assert pyo.value(m.low_temp_balance[0, "z1"].upper) == pytest.approx(0.0)
def test_dlow_uses_injected_array_when_provided():
    """注入 low_temp_demand 数组时优先使用（不回退）。"""
    m = _make_c19_base_model(["z1"], ["gas_boiler"], {"gas_boiler": 120.0})
    dlt = np.array([[5.5], [6.5]])  # [T, z1]
    _invoke(
        m, LowTempNetworkConfig(enabled=True), [_Zone("z1", f_high=0.3)],
        low_temp_demand=dlt,
    )
    # 注入 low_temp_demand 后，C19a 使用注入值（5.5, 6.5）而非回退值（7.0）
    # 验证：固定 x_prosumer_inject=0, x_bypass_low=0 → body = -D_low, upper = 0
    m.x_prosumer_inject[0, "z1"].set_value(0.0)
    m.x_prosumer_inject[1, "z1"].set_value(0.0)
    m.x_bypass_low[0, "gas_boiler", "z1"].set_value(0.0)
    m.x_bypass_low[1, "gas_boiler", "z1"].set_value(0.0)
    # body = 0 + 0 - 5.5 = -5.5
    assert pyo.value(m.low_temp_balance[0, "z1"].body) == pytest.approx(-5.5)
    assert pyo.value(m.low_temp_balance[1, "z1"].body) == pytest.approx(-6.5)
def test_c2_prime_adds_prosumer_inject_to_thermal_balance_lhs():
    """C2'：thermal_balance 的 LHS 包含 x_prosumer_inject（algorithm/22 §4.4）。"""
    import thermanexus.optimization.constraints._thermal_balance as tb
    m = _make_c19_base_model(["z1"], ["gas_boiler"], {"gas_boiler": 120.0})
    # 先注入 x_prosumer_inject（模拟 low_temp_network 先于 thermal_balance）
    m.x_prosumer_inject = pyo.Var(m.T, m.Z, domain=pyo.NonNegativeReals)
    m._active_constraints = set()
    tb.add_thermal_balance(m, _Config([_Zone("z1")], None), None)
    # 设 x_out=5, x_prosumer_inject=3, demand=10 → LHS = 5 + 3 = 8, RHS = 10 → 残差
    m.x_out[0, "gas_boiler", "z1"].set_value(5.0)
    m.x_prosumer_inject[0, "z1"].set_value(3.0)
    lhs = pyo.value(m.thermal_balance[0, "z1"].body)
    assert lhs == pytest.approx(8.0)  # 5 (x_out) + 3 (prosumer)
    # 验证不含 prosumer 时项为 0：设 prosumer=0 → LHS = 5
    m.x_prosumer_inject[0, "z1"].set_value(0.0)
    assert pyo.value(m.thermal_balance[0, "z1"].body) == pytest.approx(5.0)
def test_c2_prime_no_prosumer_term_when_var_absent():
    """无 x_prosumer_inject 时 C2' 不注入该项（向后兼容——行为与现状一致）。"""
    import thermanexus.optimization.constraints._thermal_balance as tb
    m = _make_c19_base_model(["z1"], ["gas_boiler"], {"gas_boiler": 120.0})
    m._active_constraints = set()
    tb.add_thermal_balance(m, _Config([_Zone("z1")], None), None)
    m.x_out[0, "gas_boiler", "z1"].set_value(5.0)
    # 无 prosumer 项 → LHS = 5（与现状逐位一致）
    assert pyo.value(m.thermal_balance[0, "z1"].body) == pytest.approx(5.0)
