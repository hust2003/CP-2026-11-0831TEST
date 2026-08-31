"""S1 T4 — 泵耗闭式（P0-2）测试：运行 LP 逐时泵耗 + 投资 LP 存量管泵耗。

数学规格（权威）：``docs/superpowers/specs/2026-08-05-s1-pipe-flow-optimization-spec.md``
§3.3 运行 LP 泵耗 + P2-16：

- ``pump[t] = Σ_p (q⁺+q⁻)_p,t · ΔP_p / (ρ·cp·ΔT·η_pump)`` [MW]（闭式，
  1e6 相消）；ΔP_p 常数——本任务用**场景管径**设计工况计算（投资解回填
  链 S2 T2 delta_p_pa / T5 内存传递，本任务不接）。
- 泵耗进 cost 目标；P2-16：**投资 LP 的存量管（P_old）泵耗也进目标**
  （用其 ΔP 常数）；P_new 泵耗年化在 SOS2 表（_pipe_cost 工厂，不进逐时项）。
- 电价取 ``economic.electricity_price_CNY_per_MWh``（P2-11，逐时表与
  年化表同口径）。
"""

import pyomo.environ as pyo
import pytest

from contracts import (
    CP_J_PER_KG_K,
    RHO_KG_PER_M3,
    specific_friction_pa_per_m,
    vel_cap_mw,
)


class _DummyFuel:
    coal_CNY_per_MWh = 120
    natural_gas_CNY_per_MWh = 200
    biomass_CNY_per_MWh = 150


class _DummyEconomic:
    discount_rate = 0.05
    carbon_price_CNY_per_tCO2 = 0.0
    grid_emission_factor_tCO2_per_MWh = 0.0
    electricity_price_CNY_per_MWh = 650.0
    fuel_prices = _DummyFuel()


class _DummyNetParams:
    supply_temp_C = 90.0
    return_temp_C = 50.0
    heat_loss_coefficient_W_per_mK_default = 0.6
    ground_temp_C = 10.0
    return_temp_min_C = 40.0
    return_temp_max_C = 60.0


class _DummyNetwork:
    def __init__(self, pipes):
        self.pipes = pipes
        self.pump_efficiency = 0.72
        self.pipe_lifetime_years = 30


class _Pipe:
    """最小 PipeDef 存根（与 contracts.PipeDef 字段对齐）。"""

    def __init__(self, from_z, to_z, length_m=1000.0, diameter_mm=600.0,
                 is_existing=False, delta_p_pa=None):
        self.from_zone = from_z
        self.to_zone = to_z
        self.length_m = length_m
        self.diameter_mm = diameter_mm
        self.is_existing = is_existing
        self.delta_p_pa = delta_p_pa


def _make_config(pipes):
    cfg = type("Cfg", (), {})()
    cfg.spatial = type("Sp", (), {
        "network": _DummyNetwork(pipes),
        "zones": [],
        "heat_source_sites": [],
    })()
    cfg.network_params = _DummyNetParams()
    cfg.economic = _DummyEconomic()
    cfg.techno_economic = None
    return cfg


def _make_model(pipes, n_t=2, *, investment=False):
    m = pyo.ConcreteModel("pump_cost_test")
    m.T = pyo.Set(initialize=list(range(n_t)))
    m.Z = pyo.Set(initialize=["z1", "z2"])
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.P = pyo.Set(initialize=range(len(pipes)))
    m._pipe_defs = pipes
    m.q_plus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.q_minus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.w_p = pyo.Var(m.P, domain=pyo.NonNegativeReals)
    m.fuel_cost = pyo.Param(m.I, initialize={"gas_boiler": 200.0})
    m.efficiency = pyo.Param(m.I, initialize={"gas_boiler": 0.9})
    m.emission_factor = pyo.Param(m.I, initialize={"gas_boiler": 0.34})
    if investment:
        m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    return m


def _dn600_coef_ref() -> float:
    """独立手算的 DN600 @ΔT=40、η=0.72、L=1km 泵耗闭式系数 [MW/MW]。"""
    q_kg = vel_cap_mw(0.6, 3.5, delta_t=40.0) * 1e6 / (CP_J_PER_KG_K * 40.0)
    dp = specific_friction_pa_per_m(q_kg, 0.6) * 1000.0
    return dp / (RHO_KG_PER_M3 * CP_J_PER_KG_K * 40.0 * 0.72)


def _zero_x_out(m):
    for t in m.T:
        for i in m.I:
            for z in m.Z:
                m.x_out[t, i, z].fix(0.0)


def _run_pipe_flow(m, cfg):
    import thermanexus.optimization.constraints._pipe_flow  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    CONSTRAINT_REGISTRY["pipe_flow"](m, cfg, None)


def _run_pipe_cost(m, cfg):
    import thermanexus.optimization.constraints._pipe_cost  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    CONSTRAINT_REGISTRY["pipe_cost"](m, cfg, None)


def _obj(m, cfg):
    from thermanexus.optimization.objectives import build_cost_objective

    build_cost_objective(m, cfg)
    return pyo.value(m.objective)


# ---------------------------------------------------------------------------
# 1. 闭式系数（P0-2）：含 /ρ、ΔP 常数按场景管径设计工况
# ---------------------------------------------------------------------------


def test_pump_power_coef_closed_form():
    """pipe_pump_power_coef_mw_per_mw = ΔP/(ρ·cp·ΔT·η_pump)（含 /ρ，P0-2）。"""
    from thermanexus.optimization.constraints._pipe_cost import (
        pipe_pump_power_coef_mw_per_mw,
    )

    coef = pipe_pump_power_coef_mw_per_mw(
        0.6, 1000.0, delta_t=40.0, pump_eta=0.72
    )
    assert coef == pytest.approx(_dn600_coef_ref(), rel=1e-12)
    assert coef == pytest.approx(1.591e-3, rel=1e-2)  # 设计点泵功 ~0.16% 热流
    # 量级：泵功 ≪ 输送热量（缺 /ρ 则 ~250 MW 泵耗 > 1.5× 输送热）
    assert coef < 0.005

    # ΔP 常数 = R(设计工况)·L；R 随管径变小而增大（同流量下细管比摩阻更高）
    coef_small = pipe_pump_power_coef_mw_per_mw(
        0.3, 1000.0, delta_t=40.0, pump_eta=0.72
    )
    assert coef_small > coef


# ---------------------------------------------------------------------------
# 2. 运行 LP：全管泵耗逐时进 cost 目标（闭式线性）
# ---------------------------------------------------------------------------


def test_operation_pump_closed_form_in_objective():
    """运行 LP（无 x_new）：pump[t] = Σ_p (q⁺+q⁻)·ΔP_p/(ρ·cp·ΔT·η_pump)。"""
    pipe = _Pipe("z1", "z2", diameter_mm=600.0, is_existing=False)
    m = _make_model([pipe], n_t=2)
    cfg = _make_config([pipe])
    _zero_x_out(m)
    m.q_plus[0, 0].fix(100.0)
    m.q_plus[1, 0].fix(50.0)
    for t in m.T:
        m.q_minus[t, 0].fix(0.0)

    obj = _obj(m, cfg)
    coef = _dn600_coef_ref()
    # 泵耗：650 CNY/MWh × coef × (100+50) MW·h；正则：1e-3·1000·150
    expected_pump = 650.0 * coef * 150.0
    expected_reg = 1e-3 * 1000.0 * 150.0
    assert obj == pytest.approx(expected_pump + expected_reg, rel=1e-9)
    # 泵耗量级合理：< 燃料成本（x_out=0 时燃料为零——纯泵耗目标）
    assert expected_pump == pytest.approx(155.1, rel=1e-2)


# ---------------------------------------------------------------------------
# 3. 投资 LP：存量管（P_old）泵耗进目标（P2-16）；P_new 走年化表
# ---------------------------------------------------------------------------


def test_investment_existing_pipe_pump_included():
    """投资 LP：P_old（is_existing=True）逐时泵耗进 cost 目标（用其 ΔP 常数）。"""
    pipe = _Pipe("z1", "z2", diameter_mm=600.0, is_existing=True)
    m = _make_model([pipe], n_t=2, investment=True)
    cfg = _make_config([pipe])
    _zero_x_out(m)
    m.q_plus[0, 0].fix(100.0)
    m.q_plus[1, 0].fix(50.0)
    for t in m.T:
        m.q_minus[t, 0].fix(0.0)

    obj = _obj(m, cfg)
    coef = _dn600_coef_ref()
    expected_pump = 650.0 * coef * 150.0
    expected_reg = 1e-3 * 1000.0 * 150.0
    assert obj == pytest.approx(expected_pump + expected_reg, rel=1e-9)


def test_investment_new_pipe_pump_annualized_only():
    """投资 LP：P_new 泵耗只走 SOS2 年化表，不进逐时项（避免双计）。"""
    pipe = _Pipe("z1", "z2", diameter_mm=600.0, is_existing=False)
    m = _make_model([pipe], n_t=2, investment=True)
    cfg = _make_config([pipe])
    _zero_x_out(m)
    m.q_plus[0, 0].fix(100.0)
    m.q_plus[1, 0].fix(50.0)
    for t in m.T:
        m.q_minus[t, 0].fix(0.0)

    obj = _obj(m, cfg)
    # 无逐时泵耗（P_new 无年度项时）；只有正则
    assert obj == pytest.approx(1e-3 * 1000.0 * 150.0, rel=1e-9)


# ---------------------------------------------------------------------------
# 4. ΔP 内存传递（S1 T5，P2-15）：投资定径 → 运行 LP 用投资管径的 ΔP
# ---------------------------------------------------------------------------


def test_invested_pipe_diameters_mm_maps_peak_to_tier():
    """投资解 w_p → 段 → DN 档位（段顶容量档 = 容量绑定档）。

    峰值 100 MW 落在段 7（容量 [w_8, w_9] = [~90.8, 112.2]）→ 管径
    DN_MM[9] = 500mm——最小容量 ≥ 峰值的档位（DN450 容量 90.8 < 100）。
    """
    from contracts import DN_MM
    from thermanexus.optimization import solver as solver_module
    from thermanexus.optimization.solver import invested_pipe_diameters_mm, solve

    pipe = _Pipe("z1", "z2", diameter_mm=600.0)
    m = _make_model([pipe], n_t=2, investment=True)
    cfg = _make_config([pipe])
    m._active_constraints = {"peak_demand"}
    _run_pipe_flow(m, cfg)
    _run_pipe_cost(m, cfg)

    m.q_plus[0, 0].fix(50.0)
    m.q_plus[1, 0].fix(100.0)
    for t in m.T:
        m.q_minus[t, 0].fix(0.0)
    _zero_x_out(m)

    result = solve(m, objective="cost", solver_timeout_s=60)
    assert result.status == "optimal"

    pwl_c, _ = m._pipe_sos2_table[0]
    seg = solver_module._pipe_segment_for_peak(pwl_c.breakpoints, 100.0)
    assert seg == 7
    assert invested_pipe_diameters_mm(m) == {0: DN_MM[seg + 2]}
    assert invested_pipe_diameters_mm(m)[0] == pytest.approx(500.0)
    # 场景初始管径 600 ≠ 投资定径 500——回填确有区分度
    assert invested_pipe_diameters_mm(m)[0] != pipe.diameter_mm


def test_invested_pipe_diameters_empty_without_sos2_table():
    """无 SOS2 表（运行 LP / 无造价表）→ 空 dict（消费者回退场景管径）。"""
    from thermanexus.optimization.solver import invested_pipe_diameters_mm

    # 运行风格模型（无 pipe_cost 工厂）——无 _pipe_sos2_table
    m = _make_model([_Pipe("z1", "z2", diameter_mm=600.0)], n_t=1)
    assert invested_pipe_diameters_mm(m) == {}

    # 空管段模型
    m2 = _make_model([], n_t=1)
    assert invested_pipe_diameters_mm(m2) == {}


def test_invested_pipe_diameters_extension_domain_clamp_and_warn():
    """超最大档（peak > DN1600 容量）→ 投资 LP infeasible（F5 硬管容）。

    2026-08-08 根治（spec F5，批次 6bf0b48）：投资 LP 的 P_new 显式最大档
    （DN1600）硬限取代 P1-6 软外延——超限直出 infeasible（不再 optimal +
    I-1 前提告警），两阶段峰值前提（op 峰值 ≤ 投资典型日峰值）由硬约束
    保证；M1 回退链迭代 0 即直出（管容违例非定径段选择问题）。定径导出
    钳位逻辑保留（extension 域映射仍 clamp 末档 DN1600），但无解时不产出
    定径——消费者回退场景管径。
    """
    from contracts import DN_MM
    from thermanexus.optimization import solver as solver_module
    from thermanexus.optimization.solver import invested_pipe_diameters_mm, solve

    pipe = _Pipe("z1", "z2", diameter_mm=600.0)
    m = _make_model([pipe], n_t=1, investment=True)
    cfg = _make_config([pipe])
    m._active_constraints = {"peak_demand"}
    _run_pipe_flow(m, cfg)
    _run_pipe_cost(m, cfg)

    pwl_c, _ = m._pipe_sos2_table[0]
    w_last = pwl_c.breakpoints[-1]  # DN1600 档容量 = P_new 硬管容上限
    m.q_plus[0, 0].fix(2.0 * w_last)  # 超最大档——硬管容域外（原软外延域）
    m.q_minus[0, 0].fix(0.0)
    _zero_x_out(m)

    result = solve(m, objective="cost", solver_timeout_s=60)
    assert result.status == "infeasible"  # 超 DN1600 硬限 → 直出（F5）

    # 钳位行为保留（extension 域映射逻辑未变）：超最大档峰值 → 末段 →
    # tier = min(seg+2, len(DN_MM)-1) 仍 clamp 末档 DN1600
    seg = solver_module._pipe_segment_for_peak(pwl_c.breakpoints, 2.0 * w_last)
    assert seg == len(pwl_c.breakpoints) - 2  # 末段（含原外延域）
    assert DN_MM[min(seg + 2, len(DN_MM) - 1)] == 1600.0
    # 无解 → 不产出定径（消费者回退场景管径）
    assert invested_pipe_diameters_mm(m) == {}


def test_pump_coefs_use_invested_diameter_override():
    """运行 LP 泵耗系数用模型 _pipe_diameter_mm（投资定径回填），非场景管径。

    未覆盖的管段回退场景管径（现状行为保持）。
    """
    from thermanexus.optimization.constraints._pipe_cost import (
        pipe_pump_coefs_mw_per_mw,
        pipe_pump_power_coef_mw_per_mw,
    )

    pipes = [
        _Pipe("z1", "z2", diameter_mm=600.0, is_existing=False),
        _Pipe("z2", "z3", diameter_mm=500.0, is_existing=False),
    ]
    m = _make_model(pipes, n_t=1)
    cfg = _make_config(pipes)

    # 无回填 → 场景管径
    coefs_scenario = pipe_pump_coefs_mw_per_mw(m, cfg)
    assert coefs_scenario == {
        0: pipe_pump_power_coef_mw_per_mw(0.6, 1000.0, delta_t=40.0, pump_eta=0.72),
        1: pipe_pump_power_coef_mw_per_mw(0.5, 1000.0, delta_t=40.0, pump_eta=0.72),
    }

    # 回填投资定径（仅管 0）→ 管 0 切换系数，管 1 保持场景口径
    m._pipe_diameter_mm = {0: 300.0}
    coefs_invested = pipe_pump_coefs_mw_per_mw(m, cfg)
    assert coefs_invested[0] == pytest.approx(
        pipe_pump_power_coef_mw_per_mw(0.3, 1000.0, delta_t=40.0, pump_eta=0.72),
        rel=1e-12,
    )
    assert coefs_invested[1] == coefs_scenario[1]
    # 细管同流比摩阻更大：DN300 设计 ΔP > DN600 设计 ΔP
    assert coefs_invested[0] > coefs_scenario[0]


# ---------------------------------------------------------------------------
# S2 T2 — 回退链三态：投资回填 → 场景字段 delta_p_pa → 初始管径
# ---------------------------------------------------------------------------


def test_pump_coefs_use_scenario_delta_p_field():
    """回退链态 2：无投资回填 + pipe_def.delta_p_pa=具体值 → coef = ΔP/(ρ·cp·ΔT·η)。"""
    from thermanexus.optimization.constraints._pipe_cost import (
        pipe_pump_coefs_mw_per_mw,
    )

    pipe = _Pipe("z1", "z2", diameter_mm=600.0, is_existing=False)
    pipe.delta_p_pa = 3.0e5  # 落盘回填值（ΔP = 300 Pa/m × 1 km）
    m = _make_model([pipe], n_t=1)
    cfg = _make_config([pipe])
    coefs = pipe_pump_coefs_mw_per_mw(m, cfg)
    assert coefs == {
        0: pytest.approx(
            3.0e5 / (RHO_KG_PER_M3 * CP_J_PER_KG_K * 40.0 * 0.72), rel=1e-12,
        ),
    }


def test_pump_coefs_scenario_field_differs_from_diameter_caliber():
    """回退链态 2 vs 3 区分度：delta_p_pa 有值时 ≠ 场景管径计算值。"""
    from thermanexus.optimization.constraints._pipe_cost import (
        pipe_pump_coefs_mw_per_mw,
        pipe_pump_power_coef_mw_per_mw,
    )

    pipe = _Pipe("z1", "z2", diameter_mm=600.0, is_existing=False)
    pipe.delta_p_pa = 3.0e5
    m = _make_model([pipe], n_t=1)
    cfg = _make_config([pipe])
    coefs = pipe_pump_coefs_mw_per_mw(m, cfg)
    coef_diameter = pipe_pump_power_coef_mw_per_mw(
        0.6, 1000.0, delta_t=40.0, pump_eta=0.72
    )
    assert coefs[0] != pytest.approx(coef_diameter)


def test_pump_coefs_fallback_initial_diameter_when_field_none():
    """回退链态 3：无投资回填 + delta_p_pa=None → 场景管径计算（现状行为保持）。"""
    from thermanexus.optimization.constraints._pipe_cost import (
        pipe_pump_coefs_mw_per_mw,
        pipe_pump_power_coef_mw_per_mw,
    )

    pipe = _Pipe("z1", "z2", diameter_mm=600.0, is_existing=False)  # delta_p_pa=None
    m = _make_model([pipe], n_t=1)
    cfg = _make_config([pipe])
    coefs = pipe_pump_coefs_mw_per_mw(m, cfg)
    assert coefs == {
        0: pipe_pump_power_coef_mw_per_mw(0.6, 1000.0, delta_t=40.0, pump_eta=0.72),
    }


def test_pump_coefs_nonpositive_delta_p_falls_back_to_diameter():
    """delta_p_pa ≤ 0（占位/非法）→ 视同缺省，回退场景管径。"""
    from thermanexus.optimization.constraints._pipe_cost import (
        pipe_pump_coefs_mw_per_mw,
        pipe_pump_power_coef_mw_per_mw,
    )

    pipe = _Pipe("z1", "z2", diameter_mm=600.0)
    pipe.delta_p_pa = 0.0
    m = _make_model([pipe], n_t=1)
    cfg = _make_config([pipe])
    coefs = pipe_pump_coefs_mw_per_mw(m, cfg)
    assert coefs == {
        0: pipe_pump_power_coef_mw_per_mw(0.6, 1000.0, delta_t=40.0, pump_eta=0.72),
    }


def test_pump_coefs_invested_diameter_beats_scenario_field():
    """回退链态 1 优先：投资回填 _pipe_diameter_mm 压过 delta_p_pa 字段。"""
    from thermanexus.optimization.constraints._pipe_cost import (
        pipe_pump_coefs_mw_per_mw,
        pipe_pump_power_coef_mw_per_mw,
    )

    pipe = _Pipe("z1", "z2", diameter_mm=600.0)
    pipe.delta_p_pa = 1.0e6  # 若误优先字段，系数将显著大于定径口径
    m = _make_model([pipe], n_t=1)
    cfg = _make_config([pipe])
    m._pipe_diameter_mm = {0: 300.0}
    coefs = pipe_pump_coefs_mw_per_mw(m, cfg)
    assert coefs[0] == pytest.approx(
        pipe_pump_power_coef_mw_per_mw(0.3, 1000.0, delta_t=40.0, pump_eta=0.72),
        rel=1e-12,
    )


# ---------------------------------------------------------------------------
# S2 T2 — solver 配套导出：每管 w_p 峰值流 [MW]（forge 回填输入源）
# ---------------------------------------------------------------------------


def test_invested_pipe_peak_flow_mw_exports_w_p():
    """w_p 解值导出 {p: 峰值流 MW}，与 invested_pipe_diameters_mm 并存。"""
    from thermanexus.optimization.solver import (
        invested_pipe_diameters_mm,
        invested_pipe_peak_flow_mw,
        solve,
    )

    pipe = _Pipe("z1", "z2", diameter_mm=600.0)
    m = _make_model([pipe], n_t=2, investment=True)
    cfg = _make_config([pipe])
    m._active_constraints = {"peak_demand"}
    _run_pipe_flow(m, cfg)
    _run_pipe_cost(m, cfg)
    m.q_plus[0, 0].fix(50.0)
    m.q_plus[1, 0].fix(100.0)
    for t in m.T:
        m.q_minus[t, 0].fix(0.0)
    _zero_x_out(m)

    result = solve(m, objective="cost", solver_timeout_s=60)
    assert result.status == "optimal"
    peaks = invested_pipe_peak_flow_mw(m)
    assert peaks == {0: pytest.approx(100.0, rel=1e-6)}  # w_p = 峰值流上界
    # 与定径导出同源：同一 w_p → 同一 DN 档位
    assert invested_pipe_diameters_mm(m) == {0: 500.0}


def test_invested_pipe_peak_flow_empty_without_sos2_table():
    """无 SOS2 表（运行 LP / 空管段）→ 空 dict（与定径导出一致）。"""
    from thermanexus.optimization.solver import invested_pipe_peak_flow_mw

    m = _make_model([_Pipe("z1", "z2", diameter_mm=600.0)], n_t=1)
    assert invested_pipe_peak_flow_mw(m) == {}

    m2 = _make_model([], n_t=1)
    assert invested_pipe_peak_flow_mw(m2) == {}


def test_two_stage_delta_p_memory_passing():
    """两阶段口径一致（P2-15）：投资定径 → 运行 LP 泵耗用投资 ΔP。

    峰值 100 MW → 投资定径 DN500（场景初始 DN600）→ 运行 LP 泵耗系数
    = ΔP(500mm 设计工况)/ρ·cp·ΔT·η，而非场景 600mm 口径。
    """
    from thermanexus.optimization.constraints._pipe_cost import (
        pipe_pump_power_coef_mw_per_mw,
    )
    from thermanexus.optimization.solver import invested_pipe_diameters_mm, solve

    pipe = _Pipe("z1", "z2", diameter_mm=600.0)

    # --- 投资 LP（定径不动点路径）---
    inv = _make_model([pipe], n_t=2, investment=True)
    cfg = _make_config([pipe])
    inv._active_constraints = {"peak_demand"}
    _run_pipe_flow(inv, cfg)
    _run_pipe_cost(inv, cfg)
    inv.q_plus[0, 0].fix(50.0)
    inv.q_plus[1, 0].fix(100.0)
    for t in inv.T:
        inv.q_minus[t, 0].fix(0.0)
    _zero_x_out(inv)

    inv_result = solve(inv, objective="cost", solver_timeout_s=60)
    assert inv_result.status == "optimal"
    diams = invested_pipe_diameters_mm(inv)
    assert diams == {0: 500.0}  # 投资定径 ≠ 场景初始 600

    # --- 运行 LP（独立构建，同管段）——内存传递：_pipe_diameter_mm ---
    op = _make_model([pipe], n_t=2)
    op._pipe_diameter_mm = diams
    op.q_plus[0, 0].fix(50.0)
    op.q_plus[1, 0].fix(100.0)
    for t in op.T:
        op.q_minus[t, 0].fix(0.0)
    _zero_x_out(op)

    obj = _obj(op, cfg)
    coef_500 = pipe_pump_power_coef_mw_per_mw(
        0.5, 1000.0, delta_t=40.0, pump_eta=0.72
    )
    coef_600 = pipe_pump_power_coef_mw_per_mw(
        0.6, 1000.0, delta_t=40.0, pump_eta=0.72
    )
    # 泵耗用投资定径 500 的 ΔP（细管 ΔP 更大）——两阶段口径一致
    expected = 650.0 * coef_500 * 150.0 + 1e-3 * 1000.0 * 150.0
    assert obj == pytest.approx(expected, rel=1e-9)
    # 场景管径 600 口径会给出不同（更低）值——回填确有区分度
    assert obj != pytest.approx(650.0 * coef_600 * 150.0 + 1e-3 * 1000.0 * 150.0)
