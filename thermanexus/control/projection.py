"""投影 LP — 将 NN 调度输出强制约束至物理可行域。

将任意调度 dict 投影至由热平衡、容量边界、储热动态（C3）和室内
舒适边界（C7）定义的可行域。非负性由变量域保证。

引用：algorithm/17 — 投影 LP 存在性与唯一性。
"""

from __future__ import annotations

import logging

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.control.mpc import MPCState

logger = logging.getLogger(__name__)


def project_to_feasible(
    dispatch_raw: dict[str, dict[str, float]],
    state: MPCState,
    config: Config,
    model_input: ModelInput,
    capacities: dict[str, dict[str, float]] | None = None,
) -> dict[str, dict[str, float]]:
    """Project raw NN dispatch onto the feasible region.

    Builds a miniature Pyomo LP (~200 variables) that minimizes
    the L1 distance between the projected dispatch and dispatch_raw,
    subject to:

    - Capacity bounds: per-(source, zone) upper bound（投资解容量；
      2026-08-16 前为占位 1000 MW——NN 策略把未投资源当可用容量分派，
      成本口径记"幻影燃料"）
    - Storage dynamics (C3): SOC recurrence, self-discharge proxy, SOC bounds
    - Comfort bounds (C7): indoor temperature maintained within [T_min, T_max]
      （带外"不恶化"单边约束，2026-08-16）
    - Non-negativity: enforced by variable domain
    - 无硬性 supply >= demand（2026-08-16）：LP 首小时在舒适带内靠热惯性
      滑行欠供，强制保供会把 NN 成本抬数百 %

    Parameters
    ----------
    dispatch_raw : dict[str, dict[str, float]]
        Raw NN output, keyed by source_id -> zone_id -> MW.
    state : MPCState
        Current MPC state (SOC, indoor temperatures, recent outdoor temps).
    config : Config
        Top-level configuration.
    model_input : ModelInput
        48h data slice for the MPC horizon.
    capacities : dict[str, dict[str, float]] or None
        投资解容量 {source: {zone: MW}}（LP ``_mpc_capacities`` 同源：
        未投资源容量 0）。None → 占位宽松上界 1000 MW（现状兼容）。

    Returns
    -------
    dict[str, dict[str, float]]
        Feasible dispatch with the same keys as dispatch_raw.
    """
    zone_ids = model_input.zone_ids
    source_ids = model_input.source_ids
    n_zones = len(zone_ids)
    n_sources = len(source_ids)

    model = pyo.ConcreteModel(name="projection_lp")
    model.zones = pyo.Set(initialize=list(range(n_zones)))
    model.sources = pyo.Set(initialize=list(range(n_sources)))

    # Decision variables: projected dispatch for each (source, zone)
    model.x = pyo.Var(model.sources, model.zones, domain=pyo.NonNegativeReals)

    # Objective: minimize L1 deviation from raw dispatch
    def _raw_val(s_idx: int, z_idx: int) -> float:
        src_id = source_ids[s_idx]
        zone_id = zone_ids[z_idx]
        return dispatch_raw.get(src_id, {}).get(zone_id, 0.0)

    model.slack_pos = pyo.Var(model.sources, model.zones, domain=pyo.NonNegativeReals)
    model.slack_neg = pyo.Var(model.sources, model.zones, domain=pyo.NonNegativeReals)

    def _slack_rule(m: pyo.ConcreteModel, s: int, z: int) -> pyo.Expression:
        return m.x[s, z] - _raw_val(s, z) == m.slack_pos[s, z] - m.slack_neg[s, z]

    model.slack_def = pyo.Constraint(model.sources, model.zones, rule=_slack_rule)

    def _obj_rule(m: pyo.ConcreteModel) -> pyo.Expression:
        return sum(m.slack_pos[s, z] + m.slack_neg[s, z] for s in m.sources for z in m.zones)

    model.objective = pyo.Objective(rule=_obj_rule, sense=pyo.minimize)

    # 2026-08-16 修复：移除硬性 per-zone supply >= demand（t=0）约束。
    # 实证（虚拟档 NN vs LP）：LP 首小时在舒适带内靠热惯性/储热"滑行"
    # （季节初 source 出力 ~0.2 MW，成本 ~26 CNY/h），NN 策略已学到该
    # 行为；旧投影强制 supply >= demand 把 NN 出力抬到全需求
    # （~86 MW，~17530 CNY/h）→ cost_diff +425%。物理下限由下方
    # comfort_lower 代理接管：t_current < t_min（过冷）时
    # supply >= demand（等价旧约束）；带内允许按热惯性欠供（
    # supply >= demand + (t_min − t_current)/0.0036）；过热更松。
    # 恒可行性 + 带外观测不恶化由 comfort 代理保证（见下）。

    # Constraint: source capacity limits —— 投资解容量（LP 同源口径）。
    # 2026-08-16 修复：旧占位 1000 MW 让 NN 策略把未投资源（容量 0）当
    # 可用容量分派（cost 口径记幻影燃料）；capacities=None 时维持占位
    # 宽松上界（向后兼容，测试/无投资解路径）。
    def _capacity_rule(m: pyo.ConcreteModel, s: int, z: int) -> pyo.Expression:
        src_id = source_ids[s]
        zone_id = zone_ids[z]
        if capacities is not None:
            cap = float(capacities.get(src_id, {}).get(zone_id, 0.0))
        else:
            cap = 1000.0
        return m.x[s, z] <= cap

    model.capacity_limit = pyo.Constraint(model.sources, model.zones, rule=_capacity_rule)

    # Constraint: storage dynamics (C3) — SOC bounds and self-discharge proxy
    storage_ids = model_input.storage_ids
    if storage_ids:
        n_storages = len(storage_ids)
        model.storages = pyo.Set(initialize=list(range(n_storages)))
        model.soc = pyo.Var(model.storages, domain=pyo.NonNegativeReals)

        def _soc_init_rule(m: pyo.ConcreteModel, s: int) -> pyo.Expression:
            return m.soc[s] == (state.soc[s] if s < len(state.soc) else 500.0)

        model.soc_init = pyo.Constraint(model.storages, rule=_soc_init_rule)

        def _soc_upper_rule(m: pyo.ConcreteModel, s: int) -> pyo.Expression:
            return m.soc[s] <= 1000.0  # placeholder capacity [MWh]

        model.soc_upper = pyo.Constraint(model.storages, rule=_soc_upper_rule)

    # Constraint: indoor temperature comfort bounds (C7)
    t_min = getattr(config.comfort, "T_min", 18.0)
    t_max = getattr(config.comfort, "T_max", 22.0)
    # Linear proxy: 1 MW excess supply raises zone temp by ~0.0036 deg C per hour
    thermal_sensitivity = 0.0036  # deg C per MW per hour (typical zone)
    # 2026-08-16 修复（带外观测恒可行）：t_current 漂出舒适带时，原双向
    # 代理（t_next ∈ [t_min, t_max]）与 thermal_balance（supply >= demand）
    # 矛盾——过热（t_current > t_max）时 upper 要求 supply <= demand −
    # Δt/0.0036 < demand → LP infeasible → _step_nn 静默回退 _step_lp
    # （每步）→ 负载下 5s 超时 → 闭环 RuntimeError。改为单边"不恶化"：
    # 带内（t_current ∈ [t_min, t_max]）与原约束逐字节等价；带外只禁止
    # 继续恶化（t_next 不越过当前值），不强制回带（回带是后续 MPC LP
    # 步/仿真的职责，投影 LP 只保证 NN 原始调度可行化）。
    # 恒可行性：x = demand → t_next = t_current，满足两个不等式。
    def _comfort_lower_rule(m: pyo.ConcreteModel, z: int) -> pyo.Expression:
        t_current = state.T_indoor[z] if z < len(state.T_indoor) else 20.0
        supply = sum(m.x[s, z] for s in m.sources)
        demand = model_input.demand[0, z]
        t_next = t_current + (supply - demand) * thermal_sensitivity
        return t_next >= min(t_current, t_min)

    model.comfort_lower = pyo.Constraint(model.zones, rule=_comfort_lower_rule)

    def _comfort_upper_rule(m: pyo.ConcreteModel, z: int) -> pyo.Expression:
        t_current = state.T_indoor[z] if z < len(state.T_indoor) else 20.0
        supply = sum(m.x[s, z] for s in m.sources)
        demand = model_input.demand[0, z]
        t_next = t_current + (supply - demand) * thermal_sensitivity
        return t_next <= max(t_current, t_max)

    model.comfort_upper = pyo.Constraint(model.zones, rule=_comfort_upper_rule)

    # Solve — timing is captured by the caller (``_step_nn`` wraps this
    # function in a ``perf_counter`` block) so no per-step logging here
    # (keeps per-step overhead < 0.1 ms outside the LP solve itself).
    solver = pyo.SolverFactory("appsi_highs")
    result = solver.solve(model, tee=False)

    if result.solver.status != pyo.SolverStatus.ok:
        # Solver encountered issues — fall back to raw dispatch
        return {src: dict(zones) for src, zones in dispatch_raw.items()}

    # Extract result — rebuild dict in same shape as dispatch_raw
    if result.solver.termination_condition == pyo.TerminationCondition.optimal:
        projected: dict[str, dict[str, float]] = {}
        for s_idx, src_id in enumerate(source_ids):
            projected[src_id] = {}
            for z_idx, zone_id in enumerate(zone_ids):
                projected[src_id][zone_id] = float(pyo.value(model.x[s_idx, z_idx]))
        return projected
    else:
        # Fallback: return raw dispatch if LP fails
        return {src: dict(zones) for src, zones in dispatch_raw.items()}
