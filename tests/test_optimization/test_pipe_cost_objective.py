"""S1 T4 — 管径 CAPEX + 泵耗年成本 SOS2 双列表 + 对向流正则（spec v2 §3.3）。

数学规格（权威）：``docs/superpowers/specs/2026-08-05-s1-pipe-flow-optimization-spec.md``
§3.3 目标新增 + 审阅钉死 P0-2 / P1-1 / P1-6 / P2-10 / P2-11 / P2-12 / P2-16：

- 量级锚点（P0-2）：DN600 @v=3.5、L=1km、ρ=975、cp=4186、ΔT=40、η=0.72、
  price=650、H_equiv=3504h → w=161.5 MW、ΔP=1.87e5 Pa、年泵耗 ~5.85e5 CNY；
  **缺 /ρ 则 ~250 MW 泵耗 > 输送热量 1.5 倍**（回归钉死）。
- SOS2 双列表（P1-1）：断点 (w_k, capex_k, pump_k)，w_k 按**双指标**
  ``v_max_dual_index(d_k)``（DN≥400 → v=3.5；DN<400 → R≤300 Pa/m 反解）。
  λ 邻接必须显式——自由 λ 凸组合对凹成本（capex∝√w、pump∝w·d^−1.25）给
  出下松弛，容量绑定失效。**本任务实测 pyo.SOSConstraint + appsi_highs
  抛 NotImplementedError（Pyomo 6.10.1）** → 以二进制段选择实现 SOS2 语义
  等价（断点插值精确 = PiecewiseLinear1D 语义）。
- 越界策略（P1-6）：w_p 超末档 → 末档线性外延（可行不 infeasible）；
  w_p < 首档 → 首档断点（w_p lb = 首档容量）。不加硬上界。
- 对向流互补正则（P2-10）：w_reg·Σ_p,t L_p·(q⁺+q⁻)，w_reg=1e-3 CNY/(m·MW·h)，
  **不乘 _operating_scale**。
- emission 目标纯排放（§3.3）：正则/造价/泵耗只进 cost 目标。
"""


import pyomo.environ as pyo
import pytest

from contracts import (
    CP_J_PER_KG_K,
    DN_MM,
    RHO_KG_PER_M3,
    pipe_cost_cny_per_m,
    specific_friction_pa_per_m,
    v_max_dual_index,
    vel_cap_mw,
)

# ---------------------------------------------------------------------------
# fixtures（最小模型 + config 存根，风格同 test_peak_capacity.py）
# ---------------------------------------------------------------------------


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
                 is_existing=False):
        self.from_zone = from_z
        self.to_zone = to_z
        self.length_m = length_m
        self.diameter_mm = diameter_mm
        self.is_existing = is_existing


def _make_config(pipes, *, temporal=None):
    cfg = type("Cfg", (), {})()
    cfg.spatial = type("Sp", (), {
        "network": _DummyNetwork(pipes),
        "zones": [],
        "heat_source_sites": [],
    })()
    cfg.network_params = _DummyNetParams()
    cfg.economic = _DummyEconomic()
    cfg.techno_economic = None
    if temporal is not None:
        cfg.temporal = temporal
    return cfg


def _make_model(pipes, n_t=1, *, investment=False):
    """objectives/工厂可直接消费的最小模型。"""
    m = pyo.ConcreteModel("pipe_cost_test")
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


def _run_pipe_cost(m, cfg):
    import thermanexus.optimization.constraints._pipe_cost  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["pipe_cost"](m, cfg, None)


def _run_pipe_flow(m, cfg):
    import thermanexus.optimization.constraints._pipe_flow  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["pipe_flow"](m, cfg, None)


def _solve(m, load_solutions=True):
    # infeasible 时 appsi_highs 默认尝试载入不存在的解并抛 RuntimeError——
    # 与 solver.py:156-160 / test_peak_capacity 同因，load_solutions=False
    return pyo.SolverFactory("appsi_highs").solve(
        m, load_solutions=load_solutions
    )


# ---------------------------------------------------------------------------
# 1. 量级锚点（P0-2）：DN600 @v=3.5、L=1km → 年泵耗 ~5.85e5 CNY（含 /ρ）
# ---------------------------------------------------------------------------


def _dn600_params(crf: float = 0.1):
    from thermanexus.optimization.constraints._pipe_cost import (
        PipeCostTableParams,
    )

    return PipeCostTableParams(
        delta_t_k=40.0,
        price_elec_cny_per_mwh=650.0,
        pump_eta=0.72,
        h_equiv_h=3504.0,
        crf=crf,
    )


def test_pump_anchor_dn600():
    """DN600 @v=3.5、L=1km → 年泵耗 ~5.85e5 CNY（含 /ρ；缺 /ρ 回归钉死）。"""
    from thermanexus.optimization.constraints._pipe_cost import pipe_cost_table

    rows = pipe_cost_table(1000.0, _dn600_params())
    assert len(rows) == len(DN_MM)
    k600 = DN_MM.index(600.0)
    w_k, capex_k, pump_k = rows[k600]

    # 独立手算（不依赖被测函数）：
    d = 0.6
    v = v_max_dual_index(d)          # DN≥400 → 3.5
    w_ref = vel_cap_mw(d, v, delta_t=40.0)   # ρ=975/cp=4186 权威常量
    q_kg = w_ref * 1e6 / (CP_J_PER_KG_K * 40.0)
    dp_ref = specific_friction_pa_per_m(q_kg, d) * 1000.0
    pump_ref = (
        w_ref / (CP_J_PER_KG_K * 40.0)
        * dp_ref / RHO_KG_PER_M3
        * 3504.0 / 0.72 * 650.0
    )
    assert w_k == pytest.approx(w_ref, rel=1e-12)
    assert w_k == pytest.approx(161.5, rel=1e-2)          # spec 锚点 161.5 MW
    assert dp_ref == pytest.approx(1.87e5, rel=1e-2)      # spec 锚点 1.87e5 Pa
    assert pump_k == pytest.approx(pump_ref, rel=1e-12)   # 双列公式自洽
    assert pump_k == pytest.approx(5.85e5, rel=1e-2)      # spec 锚点 ~5.85e5 CNY

    # 泵功/年能耗量级：~257 kW / ~900 MWh（pump_k = MWh·price）
    annual_mwh = pump_k / 650.0
    assert annual_mwh == pytest.approx(900.0, rel=1e-2)
    assert annual_mwh / 3504.0 == pytest.approx(0.257, rel=1e-2)

    # 缺 /ρ 回归钉死：pump_k 含 /ρ，缺则 ×ρ（975）→ 泵耗 > 输送热量 1.5 倍
    no_rho_power_mw = pump_k * RHO_KG_PER_M3 / 650.0 / 3504.0
    assert no_rho_power_mw == pytest.approx(250.2, rel=1e-2)
    assert no_rho_power_mw > 1.5 * w_k                     # ~250 MW > 1.5×161.5
    assert pump_k * RHO_KG_PER_M3 > 100.0 * pump_k         # 年成本差两个量级


def test_sos2_table_breakpoints_dual_index():
    """断点 (w_k, capex_k, pump_k) 双列；每档 v_max = v_max_dual_index(d_k)。"""
    from thermanexus.optimization.constraints._pipe_cost import pipe_cost_table

    crf = 0.1
    rows = pipe_cost_table(1000.0, _dn600_params(crf=crf))
    assert len(rows) == len(DN_MM) == 18

    for d_mm, (w_k, capex_k, pump_k) in zip(DN_MM, rows, strict=True):
        d_m = d_mm / 1000.0
        v_max = v_max_dual_index(d_m)
        # w_k = 该档容量（双指标 v_max）
        assert w_k == pytest.approx(
            vel_cap_mw(d_m, v_max, delta_t=40.0), rel=1e-12
        )
        # capex 列 = 全包造价 × L × CRF（年化）
        assert capex_k == pytest.approx(
            pipe_cost_cny_per_m(d_mm) * 1000.0 * crf, rel=1e-12
        )
        # pump 列 = w/(cp·ΔT)·ΔP/ρ · H_equiv/η · price（含 /ρ）
        q_kg = w_k * 1e6 / (CP_J_PER_KG_K * 40.0)
        dp = specific_friction_pa_per_m(q_kg, d_m) * 1000.0
        assert pump_k == pytest.approx(
            w_k / (CP_J_PER_KG_K * 40.0) * dp / RHO_KG_PER_M3
            * 3504.0 / 0.72 * 650.0,
            rel=1e-12,
        )

    # 双指标语义：DN<400 档位不统一用 3.5（v_max 反解 < 3.5 → w 更小）
    k150 = DN_MM.index(150.0)
    v150 = v_max_dual_index(0.15)
    assert v150 == pytest.approx(1.862, rel=1e-2)
    assert v150 < 3.5 - 1.0
    assert rows[k150][0] < vel_cap_mw(0.15, 3.5, delta_t=40.0)
    # DN≥400 档位 v = 3.5
    k400 = DN_MM.index(400.0)
    assert v_max_dual_index(0.4) == pytest.approx(3.5)
    assert rows[k400][0] == pytest.approx(
        vel_cap_mw(0.4, 3.5, delta_t=40.0), rel=1e-12
    )


# ---------------------------------------------------------------------------
# 2. 对向流互补正则（P2-10）
# ---------------------------------------------------------------------------

_ANCHOR_LENGTH_M = 1000.0


def _dn600_coef_ref() -> float:
    """独立手算的 DN600 @ΔT=40、η=0.72 泵耗闭式系数 [MW/MW]。"""
    q_kg = vel_cap_mw(0.6, 3.5, delta_t=40.0) * 1e6 / (CP_J_PER_KG_K * 40.0)
    dp = specific_friction_pa_per_m(q_kg, 0.6) * _ANCHOR_LENGTH_M
    return dp / (RHO_KG_PER_M3 * CP_J_PER_KG_K * 40.0 * 0.72)


def test_counterflow_regularization_penalizes_split():
    """同净流下 q⁺>0∧q⁻>0 拆分成本 > 单向（w_reg·L·Σ(q⁺+q⁻) 进 cost 目标）。"""
    from thermanexus.optimization.objectives import build_cost_objective

    m = _make_model([_Pipe("z1", "z2", diameter_mm=600.0)], n_t=1)
    cfg = _make_config([_Pipe("z1", "z2", diameter_mm=600.0)])
    build_cost_objective(m, cfg)

    coef = _dn600_coef_ref()
    w_reg_l = 1e-3 * _ANCHOR_LENGTH_M  # 1.0 CNY/(MW·h)

    def _obj(q_plus, q_minus):
        m.q_plus[0, 0].fix(q_plus)
        m.q_minus[0, 0].fix(q_minus)
        for t in m.T:
            for i in m.I:
                for z in m.Z:
                    m.x_out[t, i, z].fix(0.0)
        return pyo.value(m.objective)

    obj_uni = _obj(100.0, 0.0)     # 净流 100，单向
    obj_split = _obj(130.0, 30.0)  # 净流 100，拆分 160 总流
    # Δ = 60 MW·h × (正则 w_reg·L + 泵耗 price·coef)
    expected_delta = 60.0 * (w_reg_l + 650.0 * coef)
    assert obj_split > obj_uni
    assert obj_split - obj_uni == pytest.approx(expected_delta, rel=1e-9)


def test_regularization_not_scaled_by_operating_scale():
    """P2-10：正则不乘 _operating_scale（典型日投资 LP 中泵耗被 151× 缩放，正则不缩放）。"""
    from thermanexus.optimization.objectives import build_cost_objective

    class _HS:
        start = "11-01"
        end = "03-31"

    class _Temporal:
        heating_season = _HS()

    pipe = _Pipe("z1", "z2", diameter_mm=600.0)
    cfg = _make_config([pipe], temporal=_Temporal())

    m = _make_model([pipe], n_t=24)
    m.K = pyo.Set(initialize=[0])
    m.cluster_weights = pyo.Param(m.K, initialize={0: 1.0})  # 24h 典型日 × 1 日权重
    build_cost_objective(m, cfg)

    coef = _dn600_coef_ref()
    for t in m.T:
        m.q_plus[t, 0].fix(100.0)
        m.q_minus[t, 0].fix(0.0)
        for i in m.I:
            for z in m.Z:
                m.x_out[t, i, z].fix(0.0)

    obj = pyo.value(m.objective)
    # 采暖季 11-01→03-31 = 151 天（非闰年锚定 2001/2002）；scale = 151/小时
    # 正则 24×100×w_reg·L（不缩放）+ 泵耗 24×151×650×coef×100（缩放）
    expected = 24.0 * 100.0 * (1e-3 * _ANCHOR_LENGTH_M + 151.0 * 650.0 * coef)
    assert obj == pytest.approx(expected, rel=1e-9)


# ---------------------------------------------------------------------------
# 3. 越界线性外延（P1-6）——SOS2 模型可解（HiGHS MIP 路径）
# ---------------------------------------------------------------------------


def test_oversize_linear_extension_not_infeasible():
    """w_p 超末档 → 末档线性外延，可行不 infeasible（P1-6 不加硬上界）。"""
    pipe = _Pipe("z1", "z2", diameter_mm=600.0)
    m = _make_model([pipe], n_t=1, investment=True)
    cfg = _make_config([pipe])
    _run_pipe_cost(m, cfg)

    capex_pwl, pump_pwl = m._pipe_sos2_table[0]
    w_last = capex_pwl.breakpoints[-1]
    s_capex = (capex_pwl.values[-1] - capex_pwl.values[-2]) / (
        w_last - capex_pwl.breakpoints[-2]
    )
    s_pump = (pump_pwl.values[-1] - pump_pwl.values[-2]) / (
        w_last - pump_pwl.breakpoints[-2]
    )

    m.obj = pyo.Objective(
        expr=m._pipe_sos2_capex[0] + m._pipe_sos2_pump[0], sense=pyo.minimize
    )
    m.w_p[0].fix(2.0 * w_last)  # 超 DN1600 输送域——线性外延，不 infeasible
    result = _solve(m)
    assert result.solver.termination_condition in ("optimal", "globallyOptimal")

    ext = 2.0 * w_last - w_last
    # MIP 容差（HiGHS 积分性 ~1e-7）——外延等值断言用 rel=1e-6
    assert pyo.value(m._pipe_sos2_capex[0]) == pytest.approx(
        capex_pwl.values[-1] + s_capex * ext, rel=1e-6
    )
    assert pyo.value(m._pipe_sos2_pump[0]) == pytest.approx(
        pump_pwl.values[-1] + s_pump * ext, rel=1e-6
    )

    # w_p < 首档 → 取首档断点（w_p lb = 首档容量；流为零时 w_p = w_0）
    m2 = _make_model([pipe], n_t=1, investment=True)
    _run_pipe_cost(m2, cfg)
    m2.obj = pyo.Objective(
        expr=m2._pipe_sos2_capex[0] + m2._pipe_sos2_pump[0], sense=pyo.minimize
    )
    result2 = _solve(m2)
    assert result2.solver.termination_condition in ("optimal", "globallyOptimal")
    assert m2.w_p[0].lb == pytest.approx(capex_pwl.breakpoints[0], rel=1e-12)
    assert pyo.value(m2.w_p[0]) == pytest.approx(
        capex_pwl.breakpoints[0], abs=1e-4
    )
    assert pyo.value(m2._pipe_sos2_capex[0]) == pytest.approx(
        capex_pwl.values[0], rel=1e-6
    )


# ---------------------------------------------------------------------------
# 4. emission 目标纯排放（§3.3）
# ---------------------------------------------------------------------------


def test_emission_objective_has_no_pipe_terms():
    """emission 目标无正则/造价/泵耗——q± 变化不影响 emission。"""
    from thermanexus.optimization.objectives import build_emission_objective

    pipe = _Pipe("z1", "z2", diameter_mm=600.0)
    m = _make_model([pipe], n_t=2)
    cfg = _make_config([pipe])
    build_emission_objective(m, cfg)

    for t in m.T:
        for i in m.I:
            for z in m.Z:
                m.x_out[t, i, z].fix(100.0)
    m.q_plus[0, 0].fix(100.0)
    m.q_plus[1, 0].fix(0.0)
    m.q_minus[0, 0].fix(0.0)
    m.q_minus[1, 0].fix(0.0)
    obj_a = pyo.value(m.objective)

    m.q_plus[0, 0].fix(130.0)
    m.q_plus[1, 0].fix(30.0)
    m.q_minus[0, 0].fix(30.0)   # 拆分（若正则/泵耗混入 emission 会变化）
    m.q_minus[1, 0].fix(30.0)
    obj_b = pyo.value(m.objective)

    # 2 时步 × 2 zone × 100 MW × 0.34 / 0.9 ≈ 151.1 tCO2——纯排放，与 q± 无关
    assert obj_a == obj_b
    assert obj_a == pytest.approx(2.0 * 2.0 * 100.0 * 0.34 / 0.9, rel=1e-9)


# ---------------------------------------------------------------------------
# 5. 投资 LP P_new 硬限 DN1600 最大档（I-1 根治 2026-08-08）+ SOS2 表容量
# ---------------------------------------------------------------------------


def test_new_pipe_hard_capacity_dn1600_via_sos2():
    """P_new 硬 vel_cap（显式 DN1600 最大档）；SOS2（λ 邻接）给出精确 PWL
    成本——容量绑定真实（I-1 两阶段前提根治 2026-08-08 spec F5）。

    w_p 单调成本 → w_p = 峰值流（不膨胀）；capex/pump 变量 = PWL(w_p)
    （自由 λ 松弛会给凹成本的端点弦值——严格更低，容量权衡失效）。
    峰值 120 MW ≪ DN1600 vel_cap（ΔT40 ≈ 1148.8 MW）→ 硬限不影响解。
    """
    pipe = _Pipe("z1", "z2", diameter_mm=600.0)
    m = _make_model([pipe], n_t=3, investment=True)
    cfg = _make_config([pipe])
    m._active_constraints = {"peak_demand"}  # 投资 LP 标记（pipe_flow 判定用）
    _run_pipe_flow(m, cfg)
    _run_pipe_cost(m, cfg)

    # P_new 硬管容行存在（I-1 根治：显式 DN1600 最大档）；SOS2 结构存在
    # （增量 δ 公式：17 排序二进制 + 18 段增量——18 DN 档 + 1 外延锚点 =
    # 19 断点 → 18 段）
    assert hasattr(m, "pipe_capacity")
    assert len(m._pipe_sos2_segment_0) == len(DN_MM) - 1  # 17 排序二进制
    assert len(m._pipe_sos2_delta_0) == len(DN_MM)        # 18 段增量

    peak = 120.0
    m.q_plus[0, 0].fix(50.0)
    m.q_plus[1, 0].fix(peak)
    m.q_plus[2, 0].fix(80.0)
    for t in m.T:
        m.q_minus[t, 0].fix(0.0)

    m.obj = pyo.Objective(
        expr=m._pipe_sos2_capex[0] + m._pipe_sos2_pump[0], sense=pyo.minimize
    )
    result = _solve(m)
    assert result.solver.termination_condition in ("optimal", "globallyOptimal")

    capex_pwl, pump_pwl = m._pipe_sos2_table[0]
    # 单调成本 → w_p 不膨胀：w_p = 峰值流（peak ≥ w_0，落在表内）
    # （MIP 容差——峰值绑定精确，松弛断言用 abs=1e-4）
    w_p = pyo.value(m.w_p[0])
    assert w_p == pytest.approx(peak, abs=1e-4)
    # 表容量 ≥ 逐时流：w_p ≥ max_t(q⁺+q⁻)（T3 峰值绑定 + SOS2 定径口径）
    for t in m.T:
        assert w_p >= (
            pyo.value(m.q_plus[t, 0]) + pyo.value(m.q_minus[t, 0]) - 1e-6
        )
    # SOS2 精确插值（非自由 λ 松弛）：capex/pump = PWL(peak)（rel=1e-6 ≪ 5% 下松弛）
    assert pyo.value(m._pipe_sos2_capex[0]) == pytest.approx(
        capex_pwl.evaluate(peak), rel=1e-6
    )
    assert pyo.value(m._pipe_sos2_pump[0]) == pytest.approx(
        pump_pwl.evaluate(peak), rel=1e-6
    )
    # 凹成本下 PWL 严格高于端点弦（自由 λ 下松弛回归钉死）
    w0, wn = capex_pwl.breakpoints[0], capex_pwl.breakpoints[-1]
    chord = capex_pwl.values[0] + (peak - w0) / (wn - w0) * (
        capex_pwl.values[-1] - capex_pwl.values[0]
    )
    pump_chord = pump_pwl.values[0] + (peak - w0) / (wn - w0) * (
        pump_pwl.values[-1] - pump_pwl.values[0]
    )
    assert pyo.value(m._pipe_sos2_capex[0]) > chord
    assert pyo.value(m._pipe_sos2_pump[0]) > pump_chord  # pump 列同样凹


# ---------------------------------------------------------------------------
# 6. solve() 定径不动点路径（S1 T4 求解器路径——精确 SOS2 MIP 在 HiGHS 上
#    不可行，见 solver.py::_solve_pipe_cost_fixed_point / _pipe_cost docstring §6）
# ---------------------------------------------------------------------------


def test_solver_fixed_point_path_investment():
    """solve() 对含 SOS2 的投资模型走定径不动点：解可行、管成本精确。

    不动点：松弛 LP 定径 → 固定管径段 → 再优化（z 积分、容量绑定
    w_p = 峰值流、PWL 精确计费）。小模型上结果与精确 MIP 一致。
    """
    from thermanexus.optimization.solver import solve

    pipe = _Pipe("z1", "z2", diameter_mm=600.0)
    m = _make_model([pipe], n_t=2, investment=True)
    cfg = _make_config([pipe])
    m._active_constraints = {"peak_demand"}  # 投资 LP 标记（pipe_flow 判定用）
    _run_pipe_flow(m, cfg)   # 峰值绑定 w_p ≥ q⁺+q⁻（定径的驱动约束）
    _run_pipe_cost(m, cfg)

    peak = 120.0
    m.q_plus[0, 0].fix(50.0)
    m.q_plus[1, 0].fix(peak)
    for t in m.T:
        m.q_minus[t, 0].fix(0.0)
        for i in m.I:
            for z in m.Z:
                m.x_out[t, i, z].fix(0.0)

    result = solve(m, objective="cost", solver_timeout_s=60)
    assert result.status == "optimal"
    assert result.objective is not None and result.objective > 0
    # P2-3 信号通道：不动点路径的解标记为本地最优（全局最优性未证明）
    assert result.is_local_optimum is True

    # 不动点路径：z 段固定为积分（松弛 MIP 路径不会固定）
    zv = m._pipe_sos2_segment_0
    assert all(pyo.value(zv[k]) in (0.0, 1.0) for k in zv)
    # 容量绑定：w_p = 峰值流；管成本 = PWL(峰值流)（精确计费）
    capex_pwl, pump_pwl = m._pipe_sos2_table[0]
    assert pyo.value(m.w_p[0]) == pytest.approx(peak, abs=1e-4)
    assert pyo.value(m._pipe_sos2_capex[0]) == pytest.approx(
        capex_pwl.evaluate(peak), rel=1e-6
    )
    assert pyo.value(m._pipe_sos2_pump[0]) == pytest.approx(
        pump_pwl.evaluate(peak), rel=1e-6
    )


# ---------------------------------------------------------------------------
# 7. 不动点回退链（M1，2026-08-06 审阅加固）+ 边界/守卫（M5）
# ---------------------------------------------------------------------------


def _make_fixed_point_model(peak: float = 120.0, n_t: int = 2):
    """含峰值绑定 + SOS2 表的投资模型（solve() 定径不动点路径消费）。"""
    pipe = _Pipe("z1", "z2", diameter_mm=600.0)
    m = _make_model([pipe], n_t=n_t, investment=True)
    cfg = _make_config([pipe])
    m._active_constraints = {"peak_demand"}
    _run_pipe_flow(m, cfg)
    _run_pipe_cost(m, cfg)
    m.q_plus[0, 0].fix(50.0)
    m.q_plus[1, 0].fix(peak)
    for t in m.T:
        m.q_minus[t, 0].fix(0.0)
        for i in m.I:
            for z in m.Z:
                m.x_out[t, i, z].fix(0.0)
    return m


def test_fixed_point_raise_retry_recovers():
    """M1 回退链 1）：z 固定后容量不足 infeasible → 高一档重试恢复。

    峰值 120 的真实段 = 8（容量 [w_9, w_10] = [112.2, 161.6] ∋ 120）；首轮
    定径被 mock 压低一档（段 7，容量顶 w_9 = 112.2 < 峰值 120）→ 固定解
    infeasible；高一档重试（段 8）恢复——绝不让实际可行的模型误报
    infeasible。
    """
    from unittest import mock

    from thermanexus.optimization import solver as solver_module
    from thermanexus.optimization.solver import solve

    m = _make_fixed_point_model()
    real = solver_module._pipe_segment_for_peak
    calls = {"n": 0}

    def _too_low_first(bps, peak_mw):
        calls["n"] += 1
        seg = real(bps, peak_mw)
        return seg - 1 if calls["n"] == 1 else seg

    with mock.patch.object(
        solver_module, "_pipe_segment_for_peak", side_effect=_too_low_first
    ):
        result = solve(m, objective="cost", solver_timeout_s=60)

    assert result.status == "optimal"
    assert result.objective is not None and result.objective > 0
    zv = m._pipe_sos2_segment_0
    assert all(pyo.value(zv[k]) in (0.0, 1.0) for k in zv)
    # 未落入过低段 7（其容量顶 112.2 < 峰值 120）——重试到段 8
    assert max(k for k in zv if pyo.value(zv[k]) > 0.5) == 8
    assert pyo.value(m.w_p[0]) == pytest.approx(120.0, abs=1e-4)


def test_fixed_point_deep_fallback_relaxed():
    """M1 回退链 3）：高一档重试也失败 → 松弛重解——不误报 infeasible。

    定径被 mock 压低到 −1（全 z 零，容量 [w_0, w_1] 顶 ~2.9 MW）→ 固定解
    infeasible；高一档（段 0）仍 infeasible；兜底松弛重解（z 连续）返回
    optimal——可行性结论正确（z 未固定是兜底形态的标记）。
    """
    from unittest import mock

    from thermanexus.optimization import solver as solver_module
    from thermanexus.optimization.solver import solve

    m = _make_fixed_point_model()

    def _always_minus1(bps, peak_mw):
        return -1

    with mock.patch.object(
        solver_module, "_pipe_segment_for_peak", side_effect=_always_minus1
    ):
        result = solve(m, objective="cost", solver_timeout_s=60)

    assert result.status == "optimal"
    assert result.objective is not None and result.objective > 0
    zv = m._pipe_sos2_segment_0
    assert all(not zv[k].fixed for k in zv)  # 兜底形态：z 连续（松弛解）
    assert pyo.value(m.w_p[0]) == pytest.approx(120.0, abs=1e-4)


def test_fixed_point_max_iter_no_convergence():
    """M5：段选择振荡（max_iter 内不收敛）——循环耗尽返回末次可行解。"""
    from unittest import mock

    from thermanexus.optimization import solver as solver_module
    from thermanexus.optimization.solver import solve

    m = _make_fixed_point_model()
    alternating = iter([9, 10, 9])

    def _alternate(bps, peak_mw):
        return next(alternating)

    with mock.patch.object(
        solver_module, "_pipe_segment_for_peak", side_effect=_alternate
    ):
        result = solve(m, objective="cost", solver_timeout_s=60)

    assert result.status == "optimal"
    assert result.objective is not None and result.objective > 0
    # 末次求解的 z 固定为积分（段 9 或 10 均容峰值 120）
    zv = m._pipe_sos2_segment_0
    assert all(pyo.value(zv[k]) in (0.0, 1.0) for k in zv)


def test_segment_for_peak_boundaries():
    """M5：_pipe_segment_for_peak 边界——首档下 / 恰在断点 / 末档上。"""
    from thermanexus.optimization.constraints._pipe_cost import pipe_cost_table
    from thermanexus.optimization.solver import _pipe_segment_for_peak

    rows = pipe_cost_table(1000.0, _dn600_params())
    bps = [r[0] for r in rows]
    assert len(bps) == 18

    # 首档下 → 全 z 零（段 -1，容量 [w_0, w_1]）
    assert _pipe_segment_for_peak(bps, 1.0) == -1
    assert _pipe_segment_for_peak(bps, bps[0]) == -1
    # 恰在断点 → 下段（最小含段）
    assert _pipe_segment_for_peak(bps, bps[5]) == 3
    # 末档上（≥ DN1600 容量）→ 末段（线性外延域）
    assert _pipe_segment_for_peak(bps, bps[-1]) == len(bps) - 2
    assert _pipe_segment_for_peak(bps, bps[-1] + 1000.0) == len(bps) - 2


# ---------------------------------------------------------------------------
# 8. SolveResult 单列字段（S1 T5，P2-19）——PWL 精确值（非松弛）
# ---------------------------------------------------------------------------


def test_solve_result_pipe_cost_columns_exact_pwl():
    """SolveResult.pipe_capex_CNY/pump_cost_CNY = PWL(w_p) 精确值（非松弛）。

    P2-19 报告载体：单列字段 = PWL(峰值流)（定径段的精确插值），与不动点
    路径的链接变量一致；**不是**自由 λ 松弛下的端点弦值（凹成本下弦值
    严格更低——"非松弛"回归钉死）。
    """
    from thermanexus.optimization.solver import solve

    m = _make_fixed_point_model(peak=120.0)
    result = solve(m, objective="cost", solver_timeout_s=60)
    assert result.status == "optimal"

    capex_pwl, pump_pwl = m._pipe_sos2_table[0]
    w_p = pyo.value(m.w_p[0])
    # PWL 精确值：= PWL(w_p)；与链接变量一致（不动点 z 积分路径）
    assert result.pipe_capex_CNY == pytest.approx(
        capex_pwl.evaluate(w_p), rel=1e-9
    )
    assert result.pump_cost_CNY == pytest.approx(
        pump_pwl.evaluate(w_p), rel=1e-9
    )
    assert result.pipe_capex_CNY == pytest.approx(
        pyo.value(m._pipe_sos2_capex[0]), rel=1e-9
    )
    assert result.pump_cost_CNY == pytest.approx(
        pyo.value(m._pipe_sos2_pump[0]), rel=1e-9
    )
    # 凹成本回归钉死：PWL > 端点弦（自由 λ 下松弛值严格更低）
    bps = capex_pwl.breakpoints
    chord = capex_pwl.values[0] + (w_p - bps[0]) / (bps[-1] - bps[0]) * (
        capex_pwl.values[-1] - capex_pwl.values[0]
    )
    assert result.pipe_capex_CNY > chord


def test_solve_result_pipe_cost_columns_extension():
    """越末档（原 P1-6 外延域）→ 投资 LP infeasible；单列字段 None。

    2026-08-08 根治（spec F5）后投资 LP 的 P_new 硬限显式最大档 DN1600
    ——超最大档流量直出 infeasible（原"线性外延 + optimal"语义废止，
    批次 6bf0b48 遗漏更新的同源回归）。P1-6 末段斜率外延仍是 SOS2 造价
    表的构造细节——表级外延求值有独立单测 ``test_oversize_linear_extension_
    not_infeasible``（不带 pipe_flow，固定 w_p 求值），经带 pipe_flow 的
    求解路径不再可达；非 optimal → 报告单列字段 None（消费方回退）。
    """
    from thermanexus.optimization.solver import solve

    pipe = _Pipe("z1", "z2", diameter_mm=600.0)
    m = _make_model([pipe], n_t=1, investment=True)
    cfg = _make_config([pipe])
    m._active_constraints = {"peak_demand"}
    _run_pipe_flow(m, cfg)
    _run_pipe_cost(m, cfg)

    capex_pwl, _ = m._pipe_sos2_table[0]
    w_last = capex_pwl.breakpoints[-1]  # DN1600 档容量 = P_new 硬管容上限
    m.q_plus[0, 0].fix(2.0 * w_last)  # 超最大档——硬管容域外（原软外延域）
    for t in m.T:
        m.q_minus[t, 0].fix(0.0)
        for i in m.I:
            for z in m.Z:
                m.x_out[t, i, z].fix(0.0)

    result = solve(m, objective="cost", solver_timeout_s=60)
    assert result.status == "infeasible"  # 超 DN1600 硬限（F5）
    assert result.pipe_capex_CNY is None  # 非 optimal → 单列字段回退
    assert result.pump_cost_CNY is None


def test_solve_result_pipe_cost_columns_none_without_sos2():
    """无 SOS2 组件（无管段 / 无造价表）→ 单列字段 None（P2-19 回退）。"""
    from thermanexus.optimization.solver import solve

    # 无管段模型（单 zone 退化路径）
    m = _make_model([], n_t=2, investment=True)
    result = solve(m, objective="cost", solver_timeout_s=60)
    assert result.status == "optimal"
    assert result.pipe_capex_CNY is None
    assert result.pump_cost_CNY is None

    # 有管段但无造价表（运行 LP / 未注册 pipe_cost 工厂）
    m2 = _make_model([_Pipe("z1", "z2", diameter_mm=600.0)], n_t=1)
    m2.q_plus[0, 0].fix(10.0)
    m2.q_minus[0, 0].fix(0.0)
    for i in m2.I:
        for z in m2.Z:
            m2.x_out[0, i, z].fix(0.0)
    result2 = solve(m2, objective="cost", solver_timeout_s=60)
    assert result2.status == "optimal"
    assert result2.pipe_capex_CNY is None
    assert result2.pump_cost_CNY is None


def test_pipe_cost_table_value_error_guards():
    """M5：pipe_cost_table 守卫——length/ΔT/η ≤ 0、NaN → ValueError。"""
    from dataclasses import replace

    from thermanexus.optimization.constraints._pipe_cost import pipe_cost_table

    params = _dn600_params()
    with pytest.raises(ValueError):
        pipe_cost_table(0.0, params)
    with pytest.raises(ValueError):
        pipe_cost_table(-100.0, params)
    with pytest.raises(ValueError):
        pipe_cost_table(float("nan"), params)
    with pytest.raises(ValueError):
        pipe_cost_table(1000.0, replace(params, delta_t_k=0.0))
    with pytest.raises(ValueError):
        pipe_cost_table(1000.0, replace(params, pump_eta=-1.0))


def test_pump_power_coef_value_error_guards():
    """M5：pipe_pump_power_coef_mw_per_mw 守卫——d/L/ΔT/η ≤ 0、NaN → ValueError。"""
    from thermanexus.optimization.constraints._pipe_cost import (
        pipe_pump_power_coef_mw_per_mw,
    )

    with pytest.raises(ValueError):
        pipe_pump_power_coef_mw_per_mw(0.0, 1000.0, delta_t=40.0, pump_eta=0.72)
    with pytest.raises(ValueError):
        pipe_pump_power_coef_mw_per_mw(0.6, -1.0, delta_t=40.0, pump_eta=0.72)
    with pytest.raises(ValueError):
        pipe_pump_power_coef_mw_per_mw(0.6, 1000.0, delta_t=0.0, pump_eta=0.72)
    with pytest.raises(ValueError):
        pipe_pump_power_coef_mw_per_mw(0.6, 1000.0, delta_t=40.0, pump_eta=0.0)
    with pytest.raises(ValueError):
        pipe_pump_power_coef_mw_per_mw(
            float("nan"), 1000.0, delta_t=40.0, pump_eta=0.72
        )
