"""build_operation_model——全采暖季调度验证 LP。"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.data.pipeline import distribute_zone_to_stations
from thermanexus.optimization._base_model import _build_base_model
from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS
from thermanexus.optimization.constraints._storage import power_bound


def build_operation_model(
    config: Config,
    model_input: ModelInput,
    capacities: dict[str, dict[str, float]],
    pipe_diameter_mm: dict[int, float] | None = None,
    storage_capacities: dict[str, dict[str, float]] | None = None,
    initial_soc: dict[str, dict[str, float]] | None = None,
) -> pyo.ConcreteModel:
    """Full-season dispatch LP with capacities fixed from investment LP.

    Parameters
    ----------
    capacities : dict
        {source_id: {zone_id: capacity_mw}}
    pipe_diameter_mm : dict[int, float] | None
        投资定径管径 {p: mm}（S1 T5 P2-15 内存传递）——构建期挂载使
        vel_cap 与泵耗 ΔP 按投资定径管径计算。**必须先算再传参**：构建后
        设 ``model._pipe_diameter_mm`` 对已烘焙的 vel_cap 闭包无效
        （2026-08-06 审查 P1 缺陷）。None → 场景管径（独立运行 LP）。
    storage_capacities : dict or None
        {storage_id: {zone_id: capacity_mwh}} —— 投资 LP 解出的储热容量
        （S6 T2）。None → 保持目录静态容量。
    initial_soc : dict or None
        {storage_id: {zone_id: soc_mwh}} —— 季初 SOC 钉扎（投资 LP 循环稳态
        首典型日 SOC 传入）。None → 不钉（现状行为）。钉扎后首时步 x_soc
        必须等于给定值——运行 LP 无法免费置满季初储热。
    """
    model = _build_base_model(
        config,
        model_input,
        OPERATION_CONSTRAINTS,
        pipe_diameter_mm=pipe_diameter_mm,
    )

    fix_capacities(model, capacities)
    fix_storage(model, storage_capacities, initial_soc)

    return model


def fix_storage(
    model: pyo.ConcreteModel,
    storage_capacities: dict[str, dict[str, float]] | None = None,
    initial_soc: dict[str, dict[str, float]] | None = None,
) -> None:
    """固定运行 LP 储热容量与初始 SOC（operation.py 与 route_compare 共用）。

    storage_capacities 来自投资 LP 的 x_new_storage 解；None 时保持
    _build_base_model 的目录静态容量。替换 storage_cap Param 后必须重建
    引用它的全部约束（soc_upper / storage_c_rate_*）——Pyomo 规则在构建期
    求值并捕获旧 Param 对象（与 fix_capacities 同一陷阱）。

    cold_storage 特例（T7b，spec §4.2）：蓄冷容量是建筑属性固定输入——
    storage_capacities 不含 cold_storage 时保持 zone 数组值（不因旧调用方
    的 dict 缺键清零）；C-rate 重建经共享 ``power_bound`` 保 zone 功率 ×
    mask 门控（供热季充放归零）。
    """
    if storage_capacities is not None:
        # 重建前捕获旧 storage_cap 值——cold_storage 不在 storage_capacities
        # 时保持 zone 数组（T7b，spec §4.2：蓄冷容量是建筑属性固定输入，
        # 非投资解——旧调用方/投资解未含 cold_storage 时不得清零）；传入时
        # 用传入值（投资 LP 钉死到 zone 值 → 两条路径同源）。
        _old_cap = {
            (s, z): pyo.value(model.storage_cap[s, z])
            for s in model.S
            for z in model.Z
        }
        model.del_component("storage_cap")
        model.storage_cap = pyo.Param(
            model.S, model.Z,
            initialize={
                (s, z): (
                    _old_cap.get((s, z), 0.0)
                    if s == "cold_storage"
                    and "cold_storage" not in storage_capacities
                    else storage_capacities.get(str(s), {}).get(str(z), 0.0)
                )
                for s in model.S
                for z in model.Z
            },
        )
        # 重建引用 storage_cap 的约束（闭包捕获旧 Param 对象）。
        if hasattr(model, "soc_upper"):
            model.del_component("soc_upper")

            def _fixed_soc_upper_rule(
                m: pyo.ConcreteModel, t: object, s: object, z: object
            ) -> object:
                return m.x_soc[t, s, z] <= m.storage_cap[s, z]

            model.soc_upper = pyo.Constraint(
                model.T, model.S, model.Z, rule=_fixed_soc_upper_rule
            )
        for _name in ("storage_c_rate_charge", "storage_c_rate_discharge"):
            if hasattr(model, _name):
                model.del_component(_name)

        # 共享模块级 power_bound（与 _storage.py / investment.py 同源）：
        # cold_storage 保 zone 功率 × mask（供热季归零），其余技术
        # c_rate × 新 storage_cap（重建的 Param——规则构建期捕获新对象）。
        def _fixed_charge_crate_rule(
            m: pyo.ConcreteModel, t: object, s: object, z: object
        ) -> object:
            return m.x_charge[t, s, z] <= power_bound(m, t, s, z)

        def _fixed_discharge_crate_rule(
            m: pyo.ConcreteModel, t: object, s: object, z: object
        ) -> object:
            return m.x_discharge[t, s, z] <= power_bound(m, t, s, z)

        model.storage_c_rate_charge = pyo.Constraint(
            model.T, model.S, model.Z, rule=_fixed_charge_crate_rule
        )
        model.storage_c_rate_discharge = pyo.Constraint(
            model.T, model.S, model.Z, rule=_fixed_discharge_crate_rule
        )

    if initial_soc is not None:
        if hasattr(model, "soc_init_pin"):
            model.del_component("soc_init_pin")

        def _init_soc_rule(
            m: pyo.ConcreteModel, s: object, z: object
        ) -> object:
            return (
                m.x_soc[m.T.first(), s, z]
                == initial_soc.get(str(s), {}).get(str(z), 0.0)
            )

        model.soc_init_pin = pyo.Constraint(
            model.S, model.Z, rule=_init_soc_rule
        )


def fix_capacities(
    model: pyo.ConcreteModel, capacities: dict[str, dict[str, float]]
) -> None:
    """固定运行 LP 容量（operation.py 与 route_compare 共用）。

    删除默认 x_capacity (1e9) 与旧 capacity_limit，按 capacities 重建
    （旧约束闭包捕获旧 Param 对象，必须删除重建——见下注释）。

    Parameters
    ----------
    model : pyo.ConcreteModel
        已由 ``_build_base_model`` 构建的基础模型。
    capacities : dict
        {source_id: {zone_id: capacity_mw}}。

    Notes
    -----
    ``_build_base_model`` creates a default ``x_capacity`` (mutable Param,
    1e9 per source-zone) AND builds the ``capacity_limit`` constraint whose
    rule captures that default object at construction time.  Reassigning
    ``model.x_capacity`` alone does NOT update the already-compiled
    constraint — Pyomo keeps referencing the old 1e9 values, so capacity
    is effectively unbounded and the LP collapses all dispatch onto the
    cheapest (often zero-fuel-cost) source.  Fix: delete both the old
    constraint and the old param, install the new param, then rebuild the
    constraint so its rule captures the new ``x_capacity`` object.
    """
    # Part A: Zone → Station 反向分配（三级递阶）。
    # 当存在 station→zone 映射时，将 zone 级容量按负荷比例分配到 station。
    station_to_zone = getattr(model, "station_to_zone", None)
    if station_to_zone:
        capacities = distribute_zone_to_stations(capacities, station_to_zone)

    # Fix capacities as known Params (not decision variables).
    model.del_component("capacity_limit")
    model.del_component("x_capacity")
    model.x_capacity = pyo.Param(
        model.I, model.Z,
        initialize={
            (i, z): capacities.get(i, {}).get(z, 0.0)
            for i in model.I
            for z in model.Z
        },
    )

    def _operation_capacity_rule(
        m: pyo.ConcreteModel, t: object, i: object, z: object
    ) -> object:
        cap: object = m.x_capacity[i, z]
        # S7: wind sources bound by hourly availability
        # (x_out <= wind_capacity_factor[t] * x_capacity — implicit
        # curtailment), mirroring investment.py's _invest_capacity_rule.
        # Without this branch fix_capacities would delete the factor the
        # C1 factory installed, treating wind as fully dispatchable
        # (2026-08-07 审查 P1 缺陷：operation LP 与 MPC LP 高估风电出力).
        if hasattr(m, "wind_sources") and i in m.wind_sources:
            cap = m.wind_capacity_factor[t] * cap
        # 2026-08-12 spec §4.1：溴化锂余热逐时上限（仿 wind——不写此分支则
        # fix_capacities 重建时丢掉 factor，operation/MPC LP 高估余热出力）
        if hasattr(m, "waste_heat_sources") and i in m.waste_heat_sources:
            cap = m.waste_heat_factor[t] * cap
        return m.x_out[t, i, z] <= cap

    model.capacity_limit = pyo.Constraint(
        model.T, model.I, model.Z, rule=_operation_capacity_rule
    )
