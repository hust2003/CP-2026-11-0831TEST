"""S1 T2 — 显式管段流 q± 变量层 + C2 节点流平衡（Kirchhoff I）测试。

数学规格（权威）：``docs/superpowers/specs/2026-08-05-s1-pipe-flow-optimization-spec.md``
§3.1/§3.2 审阅修正版公式，逐项照抄：

.. math::

    ∀t, z:  Σ_{p: dst(p)=z} q⁺_p,t·(1−sl_z) − Σ_{p: src(p)=z} q⁺_p,t
          + Σ_{p: src(p)=z} q⁻_p,t·(1−sl_z) − Σ_{p: dst(p)=z} q⁻_p,t
          − Σ_{p: src(p)=z} loss_p
          + Σ_i x_out[i,z] + Σ_s (x_dis−x_chg)[s,z] = demand[t,z]

钉死的语义：

- **管损单扣（P0-1）**：loss_p 每管常数、只扣 src 端一次（零流量亦扣），
  不得双扣。全局守恒断言：Σ_z (body − demand) = Σ_i x_out − Σ_p loss_p − Σdemand
  （sl=0 时精确成立；sl>0 时额外含 −Σ_p[sl·q] 项，逐项验证）。
- **换热站热损（P1-5）**：到达端折 (1−sl_z)，出发端不折。
- **单 zone 退化**：P 空 → q±/w_p 空集，节点平衡退化为原 C2（无管项）。
"""

import numpy as np
import pyomo.environ as pyo
import pytest

from thermanexus.optimization.constraints._registry import CONSTRAINT_REGISTRY

# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


class _Pipe:
    """最小 PipeDef 存根（与 contracts.PipeDef 字段对齐）。"""

    def __init__(
        self,
        from_zone: str,
        to_zone: str,
        length_m: float = 1000.0,
        diameter_mm: float = 500.0,
        is_existing: bool = False,
    ):
        self.from_zone = from_zone
        self.to_zone = to_zone
        self.length_m = length_m
        self.diameter_mm = diameter_mm
        self.is_existing = is_existing


def _make_flow_model(
    zones: list[str],
    pipes: list[_Pipe],
    demand: dict[str, float],
    losses: dict[int, float] | None = None,
    sl: dict[str, float] | None = None,
) -> pyo.ConcreteModel:
    """构建 C2 节点流平衡工厂可直接消费的最小模型（逐管索引 P）。"""
    m = pyo.ConcreteModel("pipe_flow_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=zones)
    m.I = pyo.Set(initialize=["src"])
    m.S = pyo.Set(initialize=[])
    m.P = pyo.Set(initialize=range(len(pipes)))
    m._pipe_defs = pipes
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.q_plus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.q_minus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.w_p = pyo.Var(m.P, domain=pyo.NonNegativeReals)
    m.demand = pyo.Param(
        m.T, m.Z, initialize={(0, z): float(v) for z, v in demand.items()}
    )
    if losses:
        m.pipe_loss = pyo.Param(m.P, initialize=losses)
    if sl:
        m._substation_loss = pyo.Param(m.Z, initialize=sl)
    return m


def _run_thermal_balance(m: pyo.ConcreteModel) -> None:
    import thermanexus.optimization.constraints._thermal_balance  # noqa: F401

    CONSTRAINT_REGISTRY["thermal_balance"](m, None, None)


def _make_investment_flow_model(
    pipes: list[_Pipe],
) -> pyo.ConcreteModel:
    """投资 LP 语义的最小 pipe_flow 消费模型。

    ``_active_constraints`` 含 "peak_demand"（INVESTMENT_CONSTRAINTS 专有
    标记）→ ``_pipe_flow`` 判定为投资 LP（_pipe_flow.py 模式区分）。
    """
    m = _make_flow_model(
        ["z_a", "z_b"], pipes, demand={"z_a": 0.0, "z_b": 0.0}
    )
    m._active_constraints = ["peak_demand"]
    return m


def _run_pipe_flow(m: pyo.ConcreteModel) -> None:
    import thermanexus.optimization.constraints._pipe_flow  # noqa: F401

    CONSTRAINT_REGISTRY["pipe_flow"](m, None, None)  # config=None → ΔT=30 fallback


def _solve_min_xout(m: pyo.ConcreteModel):
    """最小化 Σ x_out 目标求解（appsi_highs 直解）。

    ``load_solutions=False``：infeasible 时 appsi_highs 抛 RuntimeError
    （默认 load_solutions=True 无可载入解）——改为只读终止状态。
    """
    m.obj = pyo.Objective(
        expr=sum(m.x_out[t, i, z] for t in m.T for i in m.I for z in m.Z),
        sense=pyo.minimize,
    )
    return pyo.SolverFactory("appsi_highs").solve(m, load_solutions=False)


def _residual(m: pyo.ConcreteModel, t: int, z: str) -> float:
    """约束残差 body − demand（守恒断言口径）。"""
    return float(pyo.value(m.thermal_balance[t, z].body)) - float(
        pyo.value(m.demand[t, z])
    )


# ---------------------------------------------------------------------------
# 1. 节点流平衡守恒（spec §3.2 公式手工验证）
# ---------------------------------------------------------------------------


def test_node_balance_conservation():
    """2-zone 1-pipe 手工守恒（sl=0）。

    q⁺=100 (z_a→z_b)，loss=0.5：
      - src 节点 z_a：body = x_out − q⁺ − loss = 100.5 − 100 − 0.5 = 0
      - dst 节点 z_b：body = +q⁺·(1−0) = 100
    全局守恒断言：Σ_z (body − demand) = Σ_i x_out − Σ_p loss_p − Σdemand = 0。
    """
    pipes = [_Pipe("z_a", "z_b")]
    m = _make_flow_model(
        ["z_a", "z_b"], pipes, demand={"z_a": 0.0, "z_b": 100.0}, losses={0: 0.5}
    )
    _run_thermal_balance(m)
    assert hasattr(m, "thermal_balance")

    m.q_plus[0, 0].fix(100.0)
    m.q_minus[0, 0].fix(0.0)
    m.x_out[0, "src", "z_a"].fix(100.5)  # 覆盖出发流 + 管损
    m.x_out[0, "src", "z_b"].fix(0.0)

    body_a = pyo.value(m.thermal_balance[0, "z_a"].body)
    body_b = pyo.value(m.thermal_balance[0, "z_b"].body)
    # dst 节点 +q⁺，src 节点 −q⁺−loss（出发端不折、管损单扣在 src 端）
    assert abs(body_a - 0.0) < 1e-9  # 100.5 − 100 − 0.5
    assert abs(body_b - 100.0) < 1e-9
    # 全局守恒：Σ残差 = Σx_out − Σloss − Σdemand = 100.5 − 0.5 − 100 = 0
    total = _residual(m, 0, "z_a") + _residual(m, 0, "z_b")
    assert abs(total - (100.5 - 0.5 - 100.0)) < 1e-9
    assert abs(total) < 1e-9


def test_node_balance_q_minus_direction():
    """q⁻（反向流 dst→src）对称：到达 src 端 +q⁻，离开 dst 端 −q⁻。"""
    pipes = [_Pipe("z_a", "z_b")]
    m = _make_flow_model(
        ["z_a", "z_b"], pipes, demand={"z_a": 0.0, "z_b": 0.0}, losses={0: 0.5}
    )
    _run_thermal_balance(m)

    m.q_plus[0, 0].fix(0.0)
    m.q_minus[0, 0].fix(80.0)  # z_b → z_a
    m.x_out[0, "src", "z_a"].fix(0.0)
    m.x_out[0, "src", "z_b"].fix(0.0)

    body_a = pyo.value(m.thermal_balance[0, "z_a"].body)
    body_b = pyo.value(m.thermal_balance[0, "z_b"].body)
    # z_a（=src(p)）是 q⁻ 的到达端：+q⁻ − loss（管损仍扣 src 端）
    assert abs(body_a - (80.0 - 0.5)) < 1e-9
    # z_b（=dst(p)）是 q⁻ 的出发端：−q⁻
    assert abs(body_b - (-80.0)) < 1e-9
    # 全局残差 = −loss（单扣）
    assert abs(_residual(m, 0, "z_a") + _residual(m, 0, "z_b") - (-0.5)) < 1e-9


# ---------------------------------------------------------------------------
# 2. 管损单扣（P0-1 回归）
# ---------------------------------------------------------------------------


def test_loss_single_charged_not_double():
    """P0-1：零流量时每管恰扣 1·loss（非 2）——两管 → Σ残差 = −Σloss。"""
    pipes = [_Pipe("z_a", "z_b"), _Pipe("z_b", "z_c")]
    m = _make_flow_model(
        ["z_a", "z_b", "z_c"],
        pipes,
        demand={"z_a": 0.0, "z_b": 0.0, "z_c": 0.0},
        losses={0: 0.5, 1: 0.3},
    )
    _run_thermal_balance(m)

    for p in m.P:
        m.q_plus[0, p].fix(0.0)
        m.q_minus[0, p].fix(0.0)
    for z in m.Z:
        m.x_out[0, "src", z].fix(0.0)

    # 每管在 src 端扣 1·loss：p0 扣在 z_a（−0.5），p1 扣在 z_b（−0.3）
    residuals = [_residual(m, 0, z) for z in m.Z]
    assert residuals == pytest.approx([-0.5, -0.3, 0.0])
    assert abs(sum(residuals) - (-0.8)) < 1e-9  # −Σloss，双扣会是 −1.6


def test_loss_deducted_even_with_flow():
    """q⁺>0 时管损仍然恰好单扣一次（P0-1 与守恒的联合断言）。

    src 端 body = x_out − q⁺ − loss：若管损被双扣，body 将为 −0.5（残差
    失衡）；恰好单扣时 body = 0 且全局守恒断言精确成立。
    """
    pipes = [_Pipe("z_a", "z_b")]
    m = _make_flow_model(
        ["z_a", "z_b"], pipes, demand={"z_a": 0.0, "z_b": 100.0}, losses={0: 0.5}
    )
    _run_thermal_balance(m)
    m.q_plus[0, 0].fix(100.0)
    m.q_minus[0, 0].fix(0.0)
    m.x_out[0, "src", "z_a"].fix(100.5)
    m.x_out[0, "src", "z_b"].fix(0.0)
    # src 端恰好扣一次 loss：body_z_a = 100.5 − 100 − 0.5 = 0（双扣则 −0.5）
    assert abs(pyo.value(m.thermal_balance[0, "z_a"].body)) < 1e-9
    # 全局守恒：Σ残差 = Σx_out − Σloss − Σdemand = 100.5 − 0.5 − 100 = 0
    assert abs(_residual(m, 0, "z_a") + _residual(m, 0, "z_b")) < 1e-9


# ---------------------------------------------------------------------------
# 3. 换热站热损因子（P1-5）
# ---------------------------------------------------------------------------


def test_substation_loss_factor():
    """P1-5：到达端折 (1−sl_z)，出发端不折。

    q⁺=100（z_a→z_b）到 z_b 折 0.9；q⁻=50（z_b→z_a）到 z_a 折 0.95：
      - z_a: +50·0.95 − 100 − 0.5 = −53.0（出发端 −100 不折）
      - z_b: +100·0.90 − 50 = 40.0（出发端 −50 不折）
    """
    pipes = [_Pipe("z_a", "z_b")]
    m = _make_flow_model(
        ["z_a", "z_b"],
        pipes,
        demand={"z_a": 0.0, "z_b": 0.0},
        losses={0: 0.5},
        sl={"z_a": 0.05, "z_b": 0.1},
    )
    _run_thermal_balance(m)

    m.q_plus[0, 0].fix(100.0)
    m.q_minus[0, 0].fix(50.0)
    m.x_out[0, "src", "z_a"].fix(0.0)
    m.x_out[0, "src", "z_b"].fix(0.0)

    body_a = pyo.value(m.thermal_balance[0, "z_a"].body)
    body_b = pyo.value(m.thermal_balance[0, "z_b"].body)
    assert abs(body_a - (50.0 * 0.95 - 100.0 - 0.5)) < 1e-9
    assert abs(body_b - (100.0 * 0.90 - 50.0)) < 1e-9


# ---------------------------------------------------------------------------
# 4. 单 zone 退化（P 空 → 原 C2）
# ---------------------------------------------------------------------------


def test_single_zone_degrades_to_c2():
    """P 空 → q±/w_p 空集，节点平衡退化为原 C2（无管项）。"""
    m = _make_flow_model(["z1"], [], demand={"z1": 100.0})
    assert len(m.P) == 0
    assert len(m.w_p) == 0  # 空集 → w_p 无实例
    _run_thermal_balance(m)

    m.x_out[0, "src", "z1"].fix(100.0)
    body = pyo.value(m.thermal_balance[0, "z1"].body)
    # 无管项：body = x_out 恰等于 demand（原 C2 语义）
    assert abs(body - 100.0) < 1e-9
    assert abs(_residual(m, 0, "z1")) < 1e-9


# ---------------------------------------------------------------------------
# 5. 变量层（_build_base_model 集成）
# ---------------------------------------------------------------------------


class _DummyZone:
    def __init__(self, zone_id: str):
        self.id = zone_id


class _DummyComfort:
    T_min = 18
    T_max = 22


class _DummyNetworkParams:
    heat_loss_coefficient_W_per_mK_default = 0.6
    supply_temp_C = 110
    ground_temp_C = 10
    return_temp_C = 45
    return_temp_min_C = 45
    return_temp_max_C = 60
    temp_drop_degC_per_km = 5.0
    emission_type = "radiator"
    heating_curve = None


class _DummyFuel:
    coal_CNY_per_MWh = 120
    natural_gas_CNY_per_MWh = 200
    biomass_CNY_per_MWh = 150


class _DummyEconomic:
    discount_rate = 0.05
    carbon_price_CNY_per_tCO2 = 0.0
    grid_emission_factor_tCO2_per_MWh = 0.5
    electricity_price_CNY_per_MWh = 650
    fuel_prices = _DummyFuel()


class _DummyTechOverride:
    def __init__(self):
        self.enabled = True
        self.is_existing = False
        self.overrides = {}
        self.overrides_enabled = []


class _DummyTech:
    def __init__(self, source_ids, storage_ids):
        self.sources = {s: _DummyTechOverride() for s in source_ids}
        self.storage = {s: _DummyTechOverride() for s in storage_ids}


def _make_full_config(zone_ids, source_ids, storage_ids, pipes):
    class _Cfg:
        pass

    cfg = _Cfg()
    cfg.spatial = type(
        "Sp",
        (),
        {
            "zones": [_DummyZone(z) for z in zone_ids],
            "network": type("Net", (), {"pipes": pipes})(),
            "heat_source_sites": [],
        },
    )()
    cfg.technologies = _DummyTech(source_ids, storage_ids)
    cfg.comfort = _DummyComfort()
    cfg.network_params = _DummyNetworkParams()
    cfg.economic = _DummyEconomic()
    cfg.techno_economic = None
    return cfg


def _make_model_input(zone_ids, source_ids, storage_ids, n_t=2):
    from contracts import ModelInput

    return ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100.0,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )


def test_base_model_pipe_vars_and_params():
    """_build_base_model：P 逐管索引、q±/w_p 变量、pipe_loss 常量按 P。"""
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    pipes = [_Pipe("z1", "z2", length_m=1000.0), _Pipe("z2", "z1", length_m=2000.0)]
    config = _make_full_config(["z1", "z2"], ["gas_boiler"], [], pipes)
    mi = _make_model_input(["z1", "z2"], ["gas_boiler"], [], n_t=2)

    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    # P 逐管索引（0..n-1），_pipe_defs 与 P 对齐
    assert list(model.P) == [0, 1]
    assert model._pipe_defs[0].from_zone == "z1"
    assert model._pipe_defs[0].to_zone == "z2"
    assert model._pipe_defs[1].from_zone == "z2"

    # q±/w_p 变量存在；x_transfer 时代变量已删除
    assert hasattr(model, "q_plus")
    assert hasattr(model, "q_minus")
    assert hasattr(model, "w_p")
    assert not hasattr(model, "x_transfer")
    assert not hasattr(model, "x_transfer_delivered")

    # q_plus 索引 (T, P)；w_p 索引 (P)
    assert model.q_plus[0, 0].domain is pyo.NonNegativeReals
    assert model.w_p[0].domain is pyo.NonNegativeReals

    # pipe_loss 常量按 P：U·L·((T_supply+T_return)/2 − T_ground)/1e6
    expected_p0 = 0.6 * 1000.0 * ((110.0 + 45.0) / 2.0 - 10.0) / 1e6
    expected_p1 = 0.6 * 2000.0 * ((110.0 + 45.0) / 2.0 - 10.0) / 1e6
    assert pyo.value(model.pipe_loss[0]) == pytest.approx(expected_p0)
    assert pyo.value(model.pipe_loss[1]) == pytest.approx(expected_p1)
    # pipe_length / pipe_heat_loss_coef 亦按 P 索引
    assert pyo.value(model.pipe_length[0]) == pytest.approx(1000.0)
    assert pyo.value(model.pipe_heat_loss_coef[0]) == pytest.approx(0.6)


def test_base_model_without_pipes_has_empty_pipe_structures():
    """无管段 → P 空、q±/w_p 空集、无 pipe_loss（单 zone 退化路径保通）。"""
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    config = _make_full_config(["z1"], ["gas_boiler"], [], [])
    mi = _make_model_input(["z1"], ["gas_boiler"], [], n_t=2)
    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    assert len(model.P) == 0
    assert len(model.q_plus) == 0
    assert len(model.w_p) == 0
    assert not hasattr(model, "pipe_loss")
    assert not hasattr(model, "x_transfer")
    assert hasattr(model, "thermal_balance")  # C2 仍构建


def test_two_zone_model_solves_with_pipe_flow():
    """模型可构建 + 可求解：2-zone 1-pipe 运行 LP → optimal 且守恒成立。

    z1 无本地源（x_capacity=0），需求 100 全部经管段从 z2 输送；
    LP 必须给出 q⁺=100、x_out[z2]=100+loss。
    """
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    pipes = [_Pipe("z2", "z1", length_m=1000.0)]
    config = _make_full_config(["z1", "z2"], ["gas_boiler"], [], pipes)
    mi = _make_model_input(["z1", "z2"], ["gas_boiler"], [], n_t=2)
    # z1 无本地容量：需求必须跨管输送
    mi.demand[0, 0] = 100.0
    mi.demand[1, 0] = 100.0
    mi.demand[0, 1] = 0.0
    mi.demand[1, 1] = 0.0

    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)
    model.x_capacity["gas_boiler", "z1"].set_value(0.0)
    model.x_capacity["gas_boiler", "z2"].set_value(500.0)
    model.obj = pyo.Objective(
        expr=sum(
            model.x_out[t, "gas_boiler", z] for t in model.T for z in model.Z
        ),
        sense=pyo.minimize,
    )

    result = pyo.SolverFactory("appsi_highs").solve(model)
    assert result.solver.termination_condition in (
        "optimal",
        "globallyOptimal",
    )

    loss = pyo.value(model.pipe_loss[0])
    for t in model.T:
        q_plus = pyo.value(model.q_plus[t, 0])
        assert q_plus == pytest.approx(100.0, abs=1e-6)
        assert pyo.value(model.q_minus[t, 0]) == pytest.approx(0.0, abs=1e-6)
        assert pyo.value(model.x_out[t, "gas_boiler", "z2"]) == pytest.approx(
            100.0 + loss, abs=1e-6
        )
        assert pyo.value(model.x_out[t, "gas_boiler", "z1"]) == pytest.approx(
            0.0, abs=1e-6
        )
        # 守恒：Σ残差 = Σx_out − Σloss − Σdemand = 0
        total_res = sum(
            _residual(model, t, z) for z in model.Z
        )
        assert abs(total_res) < 1e-6


# ---------------------------------------------------------------------------
# 6. 投资 LP 容量硬约束（I-1 两阶段前提根治，2026-08-08）
# ---------------------------------------------------------------------------


def test_investment_p_new_hard_capacity_dn1600() -> None:
    """投资 LP：P_new 硬限最大档（DN1600）——超限流量 → infeasible。

    I-1 根治前 P_new 软（T4 SOS2 表外延允许超最大档流量）→ 固定 q⁺=900 MW
    超 DN1600 vel_cap（≈861.6 MW @ΔT=30）仍 optimal；根治后硬约束生效
    → infeasible。ΔT 用无 config fallback 30K（_pipe_flow 手工模型路径）。
    """
    m = _make_investment_flow_model([_Pipe("z_a", "z_b")])  # P_new（is_existing=False）
    _run_pipe_flow(m)
    assert hasattr(m, "pipe_capacity")  # 根治后 P_new 也在硬约束集合内

    m.q_plus[0, 0].fix(900.0)  # > DN1600 vel_cap ≈ 861.6 MW
    result = _solve_min_xout(m)
    assert result.solver.termination_condition == "infeasible"


def test_investment_p_new_within_cap_optimal() -> None:
    """投资 LP：P_new 流量在最大档内 → optimal（正常路径保持）。"""
    m = _make_investment_flow_model([_Pipe("z_a", "z_b")])  # P_new
    _run_pipe_flow(m)

    m.q_plus[0, 0].fix(100.0)  # < DN1600 vel_cap
    result = _solve_min_xout(m)
    assert result.solver.termination_condition in ("optimal", "globallyOptimal")


def test_investment_p_old_uses_scenario_diameter() -> None:
    """投资 LP：P_old 硬限用场景管径（非 DN1600 最大档）。

    场景管径 500mm → vel_cap ≈ 84.1 MW（ΔT=30），远小于 DN1600 的 ≈861.6 MW。
    断言硬约束 RHS 恰为场景管径计算的 vel_cap；再以行为断言收口：流量在
    DN1600 内但超场景管径 → 仍 infeasible（证明 P_old 未错用最大档）。
    """
    from contracts import v_max_dual_index, vel_cap_mw

    scenario_d_mm = 500.0
    m = _make_investment_flow_model(
        [_Pipe("z_a", "z_b", diameter_mm=scenario_d_mm, is_existing=True)]
    )
    _run_pipe_flow(m)

    d_m = scenario_d_mm / 1000.0
    expected = vel_cap_mw(d_m, v_max_dual_index(d_m), delta_t=30.0)
    dn1600_cap = vel_cap_mw(1.6, v_max_dual_index(1.6), delta_t=30.0)
    assert expected < dn1600_cap  # 500mm 场景管径 ≠ 最大档 DN1600
    assert pyo.value(m.pipe_capacity[0, 0].upper) == pytest.approx(expected)

    # 行为断言：超场景管径（≈84.1+50=134.1 MW）但未超 DN1600 → 仍 infeasible
    m.q_plus[0, 0].fix(expected + 50.0)
    result = _solve_min_xout(m)
    assert result.solver.termination_condition == "infeasible"
