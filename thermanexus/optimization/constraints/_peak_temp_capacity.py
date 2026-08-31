"""极端冷日可行源容量下限（spec 2026-08-11 温度分级兜底，I-1 根因治本）。

``ModelInput.t_req_peak``（全季最冷日所需供水温度，HeatingCurve 口径）
注入时追加::

    Σ_{i ∈ I: t_max[i] ≥ t_req_peak, i ∉ 制冷门控} x_cap[i,z]
        ≥ peak_demand_mw[z] × margin      ∀z

与 C1b 总量兜底（``peak_demand``）互补——保证温度分级（C6 supply_temp）
下的极端冷日可行源容量 ≥ 全季峰值需求 × 裕度。低温源（biomass 75 °C /
electric 55 °C 级）在典型日可行但极端冷日不可行 → 有效容量缺口
（54-zone 实证 27,608 MW）→ 运行 LP 全季 infeasible（I-1 根因）。

- **激活条件**：``model_input.t_req_peak`` 非 None（默认 None 向后兼容
  ——旧调用方/MPC/运行 LP 不注入 → no-op）。
- **可行掩码按源**（非按 zone）：``source_t_max[i] ≥ t_req_peak``——
  ``source_t_max`` 已由 ``_base_model`` 按 grade 构建，工厂直接读取。
  derating 忽略（v1：54-zone heat_source_sites 空 → derating 结构性 0；
  per-zone 掩码为 spec 已知扩展点）。
- **幻影容量排除**：容量求和排除 ``_cooling_gated_sources``（溴化锂等
  制冷门控源供热季出力为 0，其容量不能兑付供热峰值——与
  ``_invest_peak_rule`` 同语义）。
- **margin** 复用 ``peak_capacity_margin``（默认 1.05；≤0 视为禁用——
  与 ``_peak_demand`` 同语义）。
- **空可行集诊断**：``t_req_peak > max_i t_max`` → 约束 ``0 ≥ peak×margin``
  必 infeasible（正确行为）——挂 ``_peak_temp_capacity_diag`` 记录
  t_req_peak 与逐源 t_max 供诊断层读取（spec §4），并挂 ``_t_req_peak``
  供 ``add_investment_variables`` 重建段重算可行掩码。
- **与 C1b 同模式**：dispatch 时（``x_new`` 尚未创建）引用 ``x_capacity``
  （默认 1e9 平凡满足）；``build_investment_model`` 的
  ``add_investment_variables`` 随后删除本约束并按 ``x_new`` 重建，
  使极端日可行源容量成为真实的投资决策变量。
"""

from __future__ import annotations

from typing import Any

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register

# 峰值安全裕度——与 _peak_demand 同值同义（容量 ≥ 全季峰值需求 × margin）。
_PEAK_DEMAND_MARGIN = 1.05


def _temp_feasible_set(
    model: pyo.ConcreteModel, t_req_peak: float
) -> list[str]:
    """可行源集合：``source_t_max[i] ≥ t_req_peak``（按源，derating 忽略 v1）。

    工厂与 ``add_investment_variables`` 重建段共用——可行掩码逻辑单点
    实现，避免两处漂移（spec §2.1b：derating 为已知扩展点，per-zone
    掩码未来启用）。
    """
    return [
        i
        for i in model.I
        if float(pyo.value(model.source_t_max[i])) >= t_req_peak
    ]


@register("peak_temp_capacity")
def add_peak_temp_capacity(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """Add the extreme-cold-day temperature-graded capacity floor to *model*.

    For each zone *z*:

        Sum_{i: t_max[i] >= t_req_peak, i not gated} x_cap[i,z]
            >= peak_demand_mw[z] * margin

    where *x_cap* is the capacity variable (investment LP, patched by
    ``add_investment_variables`` to reference ``x_new``) or the fixed
    capacity Param (default 1e9 — trivially satisfied).  The factory is
    a no-op unless ``t_req_peak`` was injected, keeping MPC / operation /
    forge paths untouched.

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（``source_t_max`` / ``peak_demand_mw`` 已构建）。
    config : Config
        场景配置（``peak_capacity_margin`` 覆盖，默认 1.05）。
    model_input : ModelInput
        含 ``t_req_peak``（None → no-op）。
    """
    t_peak = model_input.t_req_peak
    if t_peak is None:
        return  # 未注入（向后兼容）
    if not hasattr(model, "peak_demand_mw"):
        return  # C1b 未激活（无峰值需求参数）
    if not hasattr(model, "source_t_max"):
        return  # 防御（手工模型缺 source_t_max）

    feasible = _temp_feasible_set(model, t_peak)
    gated: frozenset[str] = getattr(
        model, "_cooling_gated_sources", frozenset()
    )
    margin = getattr(config, "peak_capacity_margin", _PEAK_DEMAND_MARGIN)
    if margin <= 0.0:
        return  # 与 _peak_demand 同语义：margin≤0 视为禁用

    # 目标 Param——重建段直接引用（peak_demand_target 同模式，margin
    # 单点求值，重建段无需重算）。
    model.peak_temp_capacity_target = pyo.Param(
        model.Z,
        initialize={
            z: float(pyo.value(model.peak_demand_mw[z])) * margin
            for z in model.Z
        },
    )

    def _capacity_var(m: pyo.ConcreteModel, i: str, z: str) -> Any:
        """Capacity variable (investment) or Param (operation-style build).

        ``Any`` 而非 ``object``：Pyomo 的 ``ConcreteModel`` 动态属性在
        mypy 下视为 ``Any``，``sum()`` 需要 ``Iterable[Any]`` 才能
        保持表达式类型（与 ``_peak_demand.py`` 同一约定）。
        """
        if hasattr(m, "x_new"):
            return m.x_new[i, z]
        if hasattr(m, "x_capacity"):
            return m.x_capacity[i, z]
        raise AttributeError(
            "Model has neither x_new (investment) nor x_capacity (operation)"
        )

    def _temp_capacity_rule(m: pyo.ConcreteModel, z: str) -> object:
        active = [i for i in feasible if i not in gated]
        if not active:
            # 空可行集（t_req_peak 高于全部源 t_max，或可行源全被门控）：
            # 约束 0 ≥ peak×margin 必 infeasible（正确行为）——返回
            # Constraint.Infeasible 而非裸 False（Pyomo 拒绝平凡 Boolean，
            # 构建即崩）；模型可构建、求解器报 infeasible，原因见
            # _peak_temp_capacity_diag（spec §4）。
            return pyo.Constraint.Infeasible
        return (
            sum(_capacity_var(m, i, z) for i in active)
            >= m.peak_temp_capacity_target[z]
        )

    model.peak_temp_capacity_constr = pyo.Constraint(
        model.Z, rule=_temp_capacity_rule
    )

    # 诊断（spec §4）：t_req_peak > max_i t_max → 可行集空，约束必
    # infeasible（正确行为）——记录 t_req_peak vs 逐源 t_max 供诊断层
    # 读取，而非裸 infeasible。_t_req_peak 供重建段重算可行掩码。
    model._t_req_peak = t_peak
    model._peak_temp_capacity_diag = {
        "t_req_peak": t_peak,
        "source_t_max": {
            i: float(pyo.value(model.source_t_max[i])) for i in model.I
        },
        "feasible": list(feasible),
        "gated": sorted(gated),
        "empty_feasible_set": len(feasible) == 0,
        "margin": margin,
    }
