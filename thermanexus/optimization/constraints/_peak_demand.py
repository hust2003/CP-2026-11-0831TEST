"""C1 扩展——峰值容量约束（DECISIONS 2026-06-15 方案 A）。

``Sum_i x_cap[i,z] >= peak_demand_mw[z] * margin``

典型日（k-medoids）只包含"簇中心日"，天然不含极端天气日——仅靠典型日
需求隐式决定容量会低估峰值。本约束用**全采暖季**逐区峰值需求独立兜底：
容量（投资 LP 中为决策变量 ``x_new``）必须覆盖全季峰值 × 安全裕度。

**品位分级（2026-08-09，54-zone capacity 族修复）**：C14 cascade 要求高温
需求由高品位源（T_max >= 90 °C）承担——本工厂追加高温级容量约束
``Sum_{i ∈ high_grade} x_cap[i,z] >= peak_demand_high_mw[z] * margin``。
``peak_demand_high_mw`` 由 pipeline 从全季 ``demand × high_temp_demand_fraction``
逐区取 max 注入（与 ``demand_high_grade`` 同源）。否则总容量够但高品位源
不足 → 运行 LP 全季高温级缺额 infeasible（xian-54-001 实测 zone 19）。

- 仅投资 LP 激活（``_registry.py::INVESTMENT_CONSTRAINTS``）；MPC / 运行
  LP 不调度本工厂。
- ``peak_demand_mw`` 由 ``data/pipeline.py::run_scenario_pipeline`` 在典型日
  裁切**之前**从全季 demand_dict 逐区取 ``max_t`` 注入 ModelInput
  （``contracts/model_input.py``）。未注入时（MPC/forge 全路径、运行 LP）
  工厂自动跳过。
- margin 默认 1.05，可通过场景配置 ``peak_capacity_margin`` 覆盖
  （``getattr(config, ...)``——未定义字段时静默回退默认值）。

与 C1 ``capacity_limit`` 同一模式：工厂在 dispatch 时（``x_new`` 尚未创建）
引用 ``x_capacity``（默认 1e9，平凡满足）；``build_investment_model``
的 ``add_investment_variables`` 随后删除本约束并按 ``x_new`` 重建，
使容量成为真实的投资决策变量。
"""

from typing import Any

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register

# 峰值安全裕度：容量 >= 全季峰值需求 × margin
# （GB 50736-2012 传统峰值设计常用 1.1–1.15；LP 无建模误差故取 1.05）
_PEAK_DEMAND_MARGIN = 1.05


@register("peak_demand")
def add_peak_demand_constraints(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """Add the peak-demand capacity floor to *model*.

    For each zone *z*:

        Sum_i x_cap[i,z] >= peak_demand_mw[z] * margin

    where *x_cap* is the capacity variable (investment LP, patched by
    ``add_investment_variables`` to reference ``x_new``) or the fixed
    capacity Param (default 1e9 — trivially satisfied).  The factory is
    a no-op when neither peak param was injected (``peak_demand_mw`` /
    ``peak_demand_high_mw`` absent), keeping MPC / operation / forge
    paths untouched.

    2026-08-09（54-zone capacity 族修复）扩展品位分级：注入
    ``peak_demand_high_mw`` 时追加高品位源容量约束
    ``Sum_{i ∈ high_grade} x_cap[i,z] >= peak_demand_high_mw[z] * margin``
    ——C14 cascade 要求高温需求由高品位源（T_max >= 90 °C）承担，否则
    总容量够但高品位源不足 → 运行 LP 全季高温级缺额 infeasible。
    """
    has_total = hasattr(model, "peak_demand_mw")
    has_high = hasattr(model, "peak_demand_high_mw")
    has_cool = hasattr(model, "peak_demand_cooling_mw")
    if not has_total and not has_high and not has_cool:
        return

    margin = getattr(config, "peak_capacity_margin", _PEAK_DEMAND_MARGIN)
    if margin <= 0.0:
        return

    if has_total:
        model.peak_demand_target = pyo.Param(
            model.Z,
            initialize={
                z: pyo.value(model.peak_demand_mw[z]) * margin for z in model.Z
            },
        )

    def _capacity_var(m: pyo.ConcreteModel, i: str, z: str) -> Any:
        """Capacity variable (investment) or Param (operation-style build).

        ``Any`` 而非 ``object``：Pyomo 的 ``ConcreteModel`` 动态属性在
        mypy 下视为 ``Any``，``sum()`` 需要 ``Iterable[Any]`` 才能
        保持表达式类型（与 ``_capacity.py`` 同一约定）。
        """
        if hasattr(m, "x_new"):
            return m.x_new[i, z]
        if hasattr(m, "x_capacity"):
            return m.x_capacity[i, z]
        raise AttributeError(
            "Model has neither x_new (investment) nor x_capacity (operation)"
        )

    if has_total:
        def _peak_rule(m: pyo.ConcreteModel, z: str) -> object:
            return (
                sum(_capacity_var(m, i, z) for i in m.I)
                >= m.peak_demand_target[z]
            )

        model.peak_demand = pyo.Constraint(model.Z, rule=_peak_rule)

    # -- 制冷段峰值容量约束（2026-08-14，制冷闭环）------------------------
    # 供热峰值由非门控源兑付（investment.py 重建 peak_demand 时排除溴化锂
    # ——"幻影容量"伪投资，0.1.41）；**制冷段峰值须含门控源**（溴化锂——
    # 集中供冷主力，供热季门控不碍制冷段兑付）。全部源求和 × margin。
    # 数据源 peak_demand_cooling_mw = 非供暖季小时逐区 max（pipeline 4b）。
    # 无该 Param（非 cooling 场景 / MPC / 运行 LP）自动跳过。
    if has_cool:
        model.peak_demand_cooling_target = pyo.Param(
            model.Z,
            initialize={
                z: pyo.value(model.peak_demand_cooling_mw[z]) * margin
                for z in model.Z
            },
        )

        def _peak_cooling_rule(m: pyo.ConcreteModel, z: str) -> object:
            return (
                sum(_capacity_var(m, i, z) for i in m.I)
                >= m.peak_demand_cooling_target[z]
            )

        model.peak_demand_cooling = pyo.Constraint(model.Z, rule=_peak_cooling_rule)

    # -- 高温级容量分级约束（2026-08-09，54-zone capacity 族修复）-----------
    # C14 cascade 要求高温需求（供水 >= 90 °C）由高品位源（T_max >= 90 °C）
    # 承担。若容量只按总峰值兜底，高品位源容量可能不足——总容量够但
    # 运行 LP 全季高温级缺额 infeasible（xian-54-001 实测：zone 19
    # coal_chp 310 MW < 高温峰值 371.4 MW，157 小时缺额最大 61.4 MW）。
    # 分级约束：Sum_{i ∈ high_grade} x_cap[i,z] >= peak_demand_high_mw[z] * margin。
    # 高品位判定与 _cascade.py 同源：source_t_max >= cascade_high_temp_threshold
    # （config 覆盖，默认 90.0）。x_cap 引用与总峰值约束同一 _capacity_var
    # 模式（投资 LP 重建到 x_new，运行/MPC 平凡满足或跳过）。
    if not has_high or not hasattr(model, "source_t_max"):
        return

    threshold = 90.0
    if config is not None:
        threshold = float(getattr(config, "cascade_high_temp_threshold", 90.0))
    high_sources = [
        i for i in model.I if pyo.value(model.source_t_max[i]) >= threshold
    ]
    if not high_sources:
        return

    model.peak_demand_high_target = pyo.Param(
        model.Z,
        initialize={
            z: pyo.value(model.peak_demand_high_mw[z]) * margin
            for z in model.Z
        },
    )

    def _high_grade_rule(m: pyo.ConcreteModel, z: str) -> object:
        return (
            sum(_capacity_var(m, i, z) for i in high_sources)
            >= m.peak_demand_high_target[z]
        )

    model.peak_demand_high_grade = pyo.Constraint(
        model.Z, rule=_high_grade_rule
    )
