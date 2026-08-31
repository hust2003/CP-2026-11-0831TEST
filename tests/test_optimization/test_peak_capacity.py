"""S1 T3 — 峰值/管容约束（_pipe_flow.py 工厂）测试。

数学规格（权威）：``docs/superpowers/specs/2026-08-05-s1-pipe-flow-optimization-spec.md``
§3.2 峰值/管容 + §3.4 单 zone 退化 + 审阅钉死 P1-4 / P2-14：

- ``w_p ≥ q⁺_p,t + q⁻_p,t`` ∀p,t——w_p 为峰值定径驱动变量（T4 SOS2 表消费）。
- 容量约束作用域（P1-4 + I-1 根治 2026-08-08）：投资 LP **全管硬**——
  P_old 按场景管径 ``q⁺+q⁻ ≤ vel_cap(p)``，P_new 按**显式最大档 DN1600**
  （两阶段前提根治：软约束下 SOS2 表外延允许超最大档流量 → 运行 LP 全季
  峰值超容 infeasible；审查 F5）；运行 LP **全管恒硬**（P_new 按投资层
  定径回填后的管径；本任务阶段按场景初始管径）。4 城回归场景 pipes 全部
  is_existing=False（P1-7）——本文件用 is_existing=True fixture 显式钉住
  P_old 场景管径语义。
- P_old v_max 双指标（P2-14）：DN≥400 → v≤3.5；DN<400 → R≤300 Pa/m 反解
  v 上限，**不统一用 3.5**。反解按 ``contracts.pipe_physics``
  ``specific_friction_pa_per_m``（式 4-2/4-12，K=0.5 mm）精确求根：
  @DN150 约 1.86 m/s。spec 的"≈2.5 @DN150"为教材量级锚点——实现以公式
  根为准，偏差记录见 ``_pipe_flow.py`` docstring（plan 允许锚点偏离调整）。
- 模式区分：``dispatch`` 在 ``add_investment_variables`` 之前执行（工厂执行
  时 ``x_new`` 尚不存在），工厂以 ``model._active_constraints`` 含
  "peak_demand"（INVESTMENT_CONSTRAINTS 专有，OPERATION_CONSTRAINTS 不含）
  判定投资 LP。
"""

import pyomo.environ as pyo
import pytest

from contracts import v_max_dual_index, vel_cap_mw
from thermanexus.optimization.constraints._registry import CONSTRAINT_REGISTRY


class _DummySiting:
    solar_max_mw = 50.0
    water_source_available = True
    waste_heat_max_mw = 10.0
    aquifer_available = False
    borehole_available = False
    gas_available = True


class _ZoneWithSiting:
    def __init__(self, zone_id):
        self.id = zone_id
        self.siting = _DummySiting()


class _Pipe:
    """最小 PipeDef 存根（与 contracts.PipeDef 字段对齐）。"""

    def __init__(self, from_z, to_z, diameter_mm=500.0, is_existing=False):
        self.from_zone = from_z
        self.to_zone = to_z
        self.length_m = 1000.0
        self.diameter_mm = diameter_mm
        self.is_existing = is_existing


class _NetParams:
    supply_temp_C = 110
    return_temp_C = 45


class _Config:
    network_params = _NetParams()


def _make_model(pipes, n_t=1, investment=False):
    """工厂可直接消费的最小模型（逐管索引 P；投资/运行语义经标记切换）。"""
    m = pyo.ConcreteModel("peak_capacity_test")
    m.T = pyo.Set(initialize=list(range(n_t)))
    m.Z = pyo.Set(initialize=["z1", "z2"])
    m.P = pyo.Set(initialize=range(len(pipes)))
    m._pipe_defs = pipes
    m.q_plus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.q_minus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.w_p = pyo.Var(m.P, domain=pyo.NonNegativeReals)
    if investment:
        # 投资 LP 标记——dispatch() 设置 _active_constraints 的等价物
        # （_registry.py:67 在工厂执行前写入）。
        m._active_constraints = {"peak_demand"}
    return m


def _run_pipe_flow(m, config=None):
    import thermanexus.optimization.constraints._pipe_flow  # noqa: F401

    # None sentinel（B008：不在默认参数里实例化）——本文件用例需 ΔT=65
    # （_Config supply 110 − return 45），恒传显式 config
    CONSTRAINT_REGISTRY["pipe_flow"](m, _Config() if config is None else config, None)


def _solve(m, load_solutions=True):
    # infeasible 时 appsi_highs 默认尝试载入不存在的解并抛 RuntimeError
    # （solver.py:156-160 同因）——infeasible 断言须 load_solutions=False
    return pyo.SolverFactory("appsi_highs").solve(
        m, load_solutions=load_solutions
    )


def _is_infeasible(result) -> bool:
    tc = str(result.solver.termination_condition).lower()
    return "infeasible" in tc


# ---------------------------------------------------------------------------
# 1. w_p 峰值绑定（spec §3.2）
# ---------------------------------------------------------------------------


def test_peak_variable_binds_flow():
    """w_p ≥ q⁺+q⁻ 恒成立；成本单调（min Σ w_p）→ w_p = max_t(q⁺+q⁻)。"""
    m = _make_model([_Pipe("z1", "z2", diameter_mm=500.0)], n_t=2)
    _run_pipe_flow(m)
    assert hasattr(m, "pipe_peak_flow")

    m.q_plus[0, 0].fix(100.0)
    m.q_plus[1, 0].fix(50.0)
    m.q_minus[0, 0].fix(0.0)
    m.q_minus[1, 0].fix(0.0)
    m.obj = pyo.Objective(expr=m.w_p[0], sense=pyo.minimize)

    result = _solve(m)
    assert result.solver.termination_condition in ("optimal", "globallyOptimal")
    assert pyo.value(m.w_p[0]) == pytest.approx(100.0, abs=1e-6)
    for t in m.T:
        # w_p ≥ q⁺+q⁻ 恒成立（解后逐时断言——不依赖 Pyomo body 表示）
        assert pyo.value(m.w_p[0]) >= (
            pyo.value(m.q_plus[t, 0]) + pyo.value(m.q_minus[t, 0]) - 1e-9
        )


# ---------------------------------------------------------------------------
# 2. P_old 硬 vel_cap（P1-4 投资 LP）
# ---------------------------------------------------------------------------


def test_existing_pipe_hard_capacity_infeasible():
    """投资 LP：P_old（is_existing=True）超容 → infeasible。

    4 城回归场景 pipes 全部 is_existing=False——P_old 语义必须用显式
    is_existing=True fixture 钉住（P1-7）。
    """
    m = _make_model(
        [_Pipe("z1", "z2", diameter_mm=100.0, is_existing=True)], investment=True
    )
    _run_pipe_flow(m)
    assert hasattr(m, "pipe_capacity")
    assert (0, 0) in m.pipe_capacity  # 硬行覆盖 P_old

    m.obj = pyo.Objective(expr=0.0, sense=pyo.minimize)  # appsi 需目标
    m.q_plus[0, 0].fix(1000.0)  # DN100 vel_cap ~3 MW @ΔT65——固定超容
    m.q_minus[0, 0].fix(0.0)
    assert _is_infeasible(_solve(m, load_solutions=False))


# ---------------------------------------------------------------------------
# 3. 运行 LP 全管恒硬（P1-4）
# ---------------------------------------------------------------------------


def test_operation_lp_all_pipes_hard():
    """运行 LP：P_new（is_existing=False）也硬 vel_cap——全管恒硬。"""
    m = _make_model(
        [_Pipe("z1", "z2", diameter_mm=100.0, is_existing=False)], investment=False
    )
    _run_pipe_flow(m)
    assert hasattr(m, "pipe_capacity")
    assert (0, 0) in m.pipe_capacity  # 硬行覆盖 P_new 管

    m.obj = pyo.Objective(expr=0.0, sense=pyo.minimize)  # appsi 需目标
    m.q_plus[0, 0].fix(1000.0)
    m.q_minus[0, 0].fix(0.0)
    assert _is_infeasible(_solve(m, load_solutions=False))


# ---------------------------------------------------------------------------
# 4. 投资 LP P_new 硬限显式最大档 DN1600（I-1 根治 2026-08-08）
# ---------------------------------------------------------------------------


def test_investment_new_pipe_hard_capacity_dn1600():
    """投资 LP：P_new 硬限显式最大档 DN1600（I-1 两阶段前提根治 2026-08-08）。

    根治前 P_new 软（T4 SOS2 表外延允许超最大档流量）→ 运行 LP 全季峰值
    超容 infeasible；根治后 P_new 也硬 vel_cap——界内流量 optimal（正常
    路径保持），超 DN1600 最大档 → infeasible。
    """
    m = _make_model(
        [_Pipe("z1", "z2", diameter_mm=100.0, is_existing=False)], investment=True
    )
    _run_pipe_flow(m)
    assert hasattr(m, "pipe_capacity")  # P_new 也在硬行集合内
    assert (0, 0) in m.pipe_capacity

    # P_new 硬限按显式最大档 DN1600（非场景 def 管径 100mm——forge
    # pipe_sizing 组成值；P2-15 回填只发生在下游运行侧，审查 F5）
    expected = vel_cap_mw(1.6, v_max_dual_index(1.6), delta_t=65.0)
    assert pyo.value(m.pipe_capacity[0, 0].upper) == pytest.approx(expected, rel=1e-9)
    assert expected > vel_cap_mw(0.1, v_max_dual_index(0.1), delta_t=65.0)

    m.obj = pyo.Objective(expr=0.0, sense=pyo.minimize)  # appsi 需目标
    # 界内流量（DN1600 @ΔT65 ≈ 1866.9 MW）→ optimal
    m.q_plus[0, 0].fix(1000.0)
    m.q_minus[0, 0].fix(0.0)
    result = _solve(m)
    assert result.solver.termination_condition in ("optimal", "globallyOptimal")

    # 超最大档 → infeasible（硬限生效，不再软）
    m.q_plus[0, 0].fix(2000.0)
    assert _is_infeasible(_solve(m, load_solutions=False))


# ---------------------------------------------------------------------------
# 5. P_old v_max 双指标（P2-14）
# ---------------------------------------------------------------------------


def test_dual_index_velocity_dn_below_400():
    """DN<400 → R≤300 Pa/m 反解 v 上限，非统一 3.5（DN≥400 分支 = 3.5）。"""
    # DN150 → 反解 v ≈ 1.86 m/s（式 4-2/4-12 精确根；spec 教材锚点"≈2.5"
    # 为量级近似——偏差记录见 contracts.pipe_physics docstring，plan 允许锚点调整）
    v150 = v_max_dual_index(0.15)
    assert 1.7 < v150 < 2.0
    assert v150 < 3.5 - 1.0  # 双指标核心：不统一用 3.5

    m = _make_model(
        [_Pipe("z1", "z2", diameter_mm=150.0, is_existing=True)], investment=True
    )
    _run_pipe_flow(m)
    assert hasattr(m, "pipe_capacity")
    m.obj = pyo.Objective(expr=0.0, sense=pyo.minimize)  # 常量目标（appsi 需目标）
    m.q_plus[0, 0].fix(0.0)
    m.q_minus[0, 0].fix(0.0)
    # 数值常量 RHS 被 Pyomo 提升为 .upper（body = q⁺+q⁻）——
    # 读 upper 即 vel_cap，与 vel_cap_mw(反解 v, ΔT65) 一致
    cap_from_model = pyo.value(m.pipe_capacity[0, 0].upper)
    expected = vel_cap_mw(0.15, v150, delta_t=65.0)
    assert cap_from_model == pytest.approx(expected, rel=1e-9)
    # 若统一按 3.5 则 cap 显著更大——双指标语义确实收紧
    assert cap_from_model < vel_cap_mw(0.15, 3.5, delta_t=65.0)

    # DN≥400 分支：v = 3.5
    assert v_max_dual_index(0.5) == pytest.approx(3.5)


# ---------------------------------------------------------------------------
# 6. 单 zone 退化（spec §3.4）
# ---------------------------------------------------------------------------


def test_operation_capacity_uses_invested_diameter():
    """P2-15：运行 LP vel_cap 用投资定径回填管径（_pipe_diameter_mm）。

    投资层 w_p 定径（如 DN300）→ 运行 LP 全管恒硬的 vel_cap 按回填管径
    计算——两阶段容量口径一致（与投资 LP SOS2 表的隐含容量同值）。
    未回填时仍用场景管径（现状行为保持，见 test_operation_lp_all_pipes_hard）。
    """
    m = _make_model([_Pipe("z1", "z2", diameter_mm=600.0)], n_t=1)
    m._pipe_diameter_mm = {0: 300.0}  # 投资定径 DN300（场景初始 DN600）
    _run_pipe_flow(m)
    assert hasattr(m, "pipe_capacity")

    v300 = v_max_dual_index(0.3)
    assert pyo.value(m.pipe_capacity[0, 0].upper) == pytest.approx(
        vel_cap_mw(0.3, v300, delta_t=65.0), rel=1e-12
    )
    # 场景管径 600 的 vel_cap 明显更大——回填生效（非场景口径）
    v600 = v_max_dual_index(0.6)
    assert pyo.value(m.pipe_capacity[0, 0].upper) < vel_cap_mw(
        0.6, v600, delta_t=65.0
    )


def test_operation_builder_accepts_pipe_diameter_mm():
    """P1 回归（路由顺序）：build_operation_model(pipe_diameter_mm=...) →
    vel_cap 按投资定径管径烘焙（非场景管径）。

    vel_cap 在**模型构建期**烘焙进 pipe_capacity 约束闭包——路由先 build
    后设属性的顺序对构建期消费无效（P1 缺陷复刻，2026-08-06 审查发现）：
    管径必须作为参数线程化进构建器。本测试复刻 /operation 与 /validate
    路由的调用顺序（先算投资定径 → 传参构建）。
    """
    from tests.test_optimization.test_pipe_flow import (
        _make_full_config,
        _make_model_input,
    )
    from thermanexus.optimization.operation import build_operation_model

    pipes = [_Pipe("z1", "z2", diameter_mm=600.0, is_existing=False)]
    config = _make_full_config(["z1", "z2"], ["gas_boiler"], [], pipes)
    mi = _make_model_input(["z1", "z2"], ["gas_boiler"], [], n_t=2)

    # 路由顺序：先算 op_diams → 作为参数传入构建器（构建期烘焙生效）
    op = build_operation_model(
        config, mi, {}, pipe_diameter_mm={0: 300.0}
    )
    assert op._pipe_diameter_mm == {0: 300.0}
    v300 = v_max_dual_index(0.3)
    assert pyo.value(op.pipe_capacity[0, 0].upper) == pytest.approx(
        vel_cap_mw(0.3, v300, delta_t=65.0), rel=1e-12
    )
    # 场景管径 600 的 vel_cap 明显更大——回填生效（非场景口径）
    v600 = v_max_dual_index(0.6)
    assert pyo.value(op.pipe_capacity[0, 0].upper) < vel_cap_mw(
        0.6, v600, delta_t=65.0
    )

    # 未传参数 → 场景管径（独立运行 LP 现状行为保持）
    op2 = build_operation_model(config, mi, {})
    assert not hasattr(op2, "_pipe_diameter_mm")
    assert pyo.value(op2.pipe_capacity[0, 0].upper) == pytest.approx(
        vel_cap_mw(0.6, v600, delta_t=65.0), rel=1e-12
    )


def test_single_zone_no_pipe():
    """P 空 → 工厂 no-op（无 w_p 行、无管容行）——路径保通。"""
    m = _make_model([], n_t=1)
    _run_pipe_flow(m)
    assert len(m.P) == 0
    assert not hasattr(m, "pipe_peak_flow")
    assert not hasattr(m, "pipe_capacity")


# ---------------------------------------------------------------------------
# 7. 集成：构建器路径的 P1-4 作用域（经 dispatch 判定模式）
# ---------------------------------------------------------------------------


def test_builders_apply_p1_4_scope():
    """完整构建器：投资 LP 全管硬（P_old 场景管径 + P_new 显式 DN1600 最大
    档）、运行 LP 全管恒硬（经 dispatch 判定）——I-1 根治 2026-08-08。"""
    from tests.test_optimization.test_pipe_flow import (
        _make_full_config,
        _make_model_input,
    )
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.operation import build_operation_model

    pipes = [
        _Pipe("z1", "z2", diameter_mm=400.0, is_existing=True),  # P_old
        _Pipe("z2", "z1", diameter_mm=400.0, is_existing=False),  # P_new
    ]
    config = _make_full_config(["z1", "z2"], ["gas_boiler"], [], pipes)
    # add_investment_variables 需要 zone.siting（test_pipe_flow 的 _DummyZone 无）——
    # 补带 siting 的 zone 存根
    config.spatial.zones = [_ZoneWithSiting(z) for z in ["z1", "z2"]]
    mi = _make_model_input(["z1", "z2"], ["gas_boiler"], [], n_t=2)

    inv = build_investment_model(config, mi)
    assert hasattr(inv, "pipe_capacity")
    covered_inv = {(t, p) for t in inv.T for p in inv.P if (t, p) in inv.pipe_capacity}
    assert covered_inv == {(t, p) for t in inv.T for p in inv.P}  # 全管（I-1 根治）

    op = build_operation_model(
        config, mi, {"gas_boiler": {"z1": 100.0, "z2": 100.0}}
    )
    assert hasattr(op, "pipe_capacity")
    covered_op = {(t, p) for t in op.T for p in op.P if (t, p) in op.pipe_capacity}
    assert covered_op == {(t, p) for t in op.T for p in op.P}  # 全管
