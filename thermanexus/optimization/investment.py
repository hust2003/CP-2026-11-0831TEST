"""build_investment_model——容量规划 LP（典型日）+ solve_investment 统一入口。"""

import dataclasses
from typing import Any

import numpy as np
import pyomo.environ as pyo

from contracts import Config, ModelInput, v_max_dual_index, vel_cap_mw
from contracts.scenario import HeatingCurve
from thermanexus.optimization._base_model import _build_base_model
from thermanexus.optimization.constraints import (
    CONSTRAINT_REGISTRY,
    INVESTMENT_CONSTRAINTS,
    OPERATION_CONSTRAINTS,
)
from thermanexus.optimization.constraints._peak_temp_capacity import (
    _temp_feasible_set,
)
from thermanexus.optimization.constraints._pipe_flow import _design_delta_t
from thermanexus.optimization.constraints._storage import power_bound
from thermanexus.optimization.operation import fix_capacities
from thermanexus.optimization.solver import SolveResult, extract_dispatch, solve


def build_investment_model(
    config: Config,
    model_input: ModelInput,
) -> pyo.ConcreteModel:
    """Capacity planning LP using typical-day aggregation.

    Adds x_new[i,z] decision variables on top of the shared base model,
    and patches the capacity constraint to bind x_out to x_new (the
    investment decision) instead of the default x_capacity param.
    """
    names = list(INVESTMENT_CONSTRAINTS)

    # CG 模式（config._mode 含 "column_generation"）：管段凸组合系数
    # y_cg[c] ∈ [0,1] 由 column_generation._solve_rmp 在 LP 迭代内处理——
    # SOS2 pipe_cost 注册会冲突（w_p 定径语义被 CG 覆盖），故跳过。
    # _pipe_cost.add_pipe_cost_constraints 也有 hasattr(model, "y_cg") 守卫
    # 作为双保险；此处从 dispatch 列表剔除是主路径（避免构建期触发）。
    if "column_generation" in getattr(config, "_mode", ""):
        names = [c for c in names if c != "pipe_cost"]

    model = _build_base_model(config, model_input, names)

    add_investment_variables(model, config, model_input)

    return model


def solve_investment(
    config: Config,
    model_input: ModelInput,
    peak_day_model_input: ModelInput | None = None,
    solver_timeout_s: int = 7200,
    threads: int | None = None,
    return_model: bool = False,
) -> SolveResult | tuple[SolveResult, pyo.ConcreteModel]:
    """投资 LP 统一入口——峰值日全季流量下限（spec 2026-08-11，I-1 治本）。

    四步机制（spec §2.1）：

    ① **典型日投资 LP**（现状）：``build_investment_model`` + ``solve``
       ——容量 x_new 与 w_p^td（典型日峰值流定径驱动）。
    ② **峰值日辅助 LP**（``peak_day_model_input`` 非 None 时）：全季 max
       总需求日的 24h ModelInput，op 语义**剔除** ``pipe_flow`` /
       ``storage_dynamics``（spec §2.1b：vel_cap 正是被定径对象，剔除否则
       原 op 失败之日同样 infeasible；储能排除——24h 自由初值 SOC 放储
       顶峰值会使下限非保守欠定径），容量 fix 自 ①（``extract_dispatch``
       的 ``{source: {zone: MW}}`` 直供 ``fix_capacities``）→ 逐管
       ``max_t(q⁺+q⁻)`` 即 w_p^peak。**溴化锂门控义务（Task 2 质量审查）**：
       峰值日恒在供热季域，注入全 0 ``cooling_mask``——否则吸收制冷机组
       （fuel_cost=0 免费锅炉）在辅助 LP 中置换管段流量 → 下限非保守。
    ③ **重解投资 LP**：attach ``peak_flow_param[p] = w_p^peak[p]`` 后经
       ``CONSTRAINT_REGISTRY["peak_flow_floor"]`` re-dispatch **恰好一次**
       （激活契约，见 _peak_flow_floor.py docstring——构建期 dispatch 无参
       必 no-op，重复 dispatch 会 DuplicateComponent）→ 新定径。投资侧
       vel_cap 与管径无关（P_new 恒 DN1600，_pipe_flow.py）→ 一次 solve
       收敛（solve() 内部定径不动点迭代照旧）。
    ④ **P_old 校验报告**：w_p^peak 对照既有管固定容量（场景管径 ×
       v_max 双指标，与 ``_pipe_flow.py`` 的 P_old 分支同口径——不在本
       模块另造公式），超限管段进 ``pipe_peak_flow_report.p_old_exceeded``。

    ``peak_day_model_input=None`` → 仅 ①（行为与现状逐位一致，向后
    兼容——无全季数据/旧调用路径）。

    ② 不可行 → ``RuntimeError``：容量 fix 自 ① 却无法满足峰值日——两阶段
    前提（容量 ≥ 全季峰值）被破坏（C1b 未注入/峰值日超全季峰值），报错
    优于静默返回（辅助 LP 的 slack_report 附在消息中供诊断）。

    Parameters
    ----------
    config : Config
        场景配置。
    model_input : ModelInput
        投资 LP 典型日数据（聚类典型日切片）。
    peak_day_model_input : ModelInput or None
        全季 max 总需求日的 24h ModelInput（``PipelineResult.peak_day_model_input``，
        Task 2 装配）。None → 仅 ①（现状行为）。
    solver_timeout_s : int
        每步 HiGHS 时限（①③ 投资 LP + ② 辅助 LP 共用）。
    threads : int or None
        HiGHS threads（IPM；None 用 solver 默认 8）。
    return_model : bool
        True → 返回 ``(SolveResult, ConcreteModel)``——最终已求解模型
        （③ 的 inv_model2；仅 ① 路径为 ① 的模型）供调用方
        ``extract_dispatch`` / ``invested_pipe_diameters_mm`` 提取
        （planning._build_result_dict、b2、run_xian54_full_season 消费）。
        False（默认）→ 仅返回 SolveResult（Task 3 契约不变）。

    Returns
    -------
    SolveResult or tuple[SolveResult, ConcreteModel]
        ① 非 optimal → 原样返回（诊断交调用方）；否则为 ③ 的解，
        ``pipe_peak_flow_report`` 非 None（② 成功后）。``return_model=True``
        时返回 ``(结果, 最终已求解模型)``。
    """
    inv_model = build_investment_model(config, model_input)
    result = solve(
        inv_model, objective="cost",
        solver_timeout_s=solver_timeout_s, threads=threads,
    )
    if peak_day_model_input is None or result.status != "optimal":
        # 仅 ①（现状行为）或 ① 即失败（infeasible/timeout/error）——
        # 诊断交调用方
        return (result, inv_model) if return_model else result

    # -- ② 峰值日辅助 LP --------------------------------------------------
    # op 语义剔除 pipe_flow/storage_dynamics（spec §2.1b）；储能排除
    # （storage_ids=[]——S 空 → C2 储热项门控消隐，源直接满足峰值日，
    # 最坏情形源→网流量，保守方向）；溴化锂全 0 门控（供热季峰值日）。
    peak_flows = _peak_day_flows(
        config, inv_model, peak_day_model_input, solver_timeout_s,
    )

    # -- ③ 重解：peak_flow_floor 注入 + 恰好一次 re-dispatch -------------
    inv_model2 = build_investment_model(config, model_input)
    _attach_peak_flow_floor(inv_model2, config, model_input, peak_flows)
    result2 = solve(
        inv_model2, objective="cost",
        solver_timeout_s=solver_timeout_s, threads=threads,
    )

    # -- ④ P_old 峰值日校验报告（只校验不改——既有管不可升级）------------
    delta_t = _design_delta_t(config)
    report: dict[str, Any] = {"w_p_peak_mw": {}, "p_old_exceeded": {}}
    for p in inv_model2.P:
        flow = float(peak_flows[int(p)])
        report["w_p_peak_mw"][str(p)] = flow
        pipe_def = inv_model2._pipe_defs[p]
        if getattr(pipe_def, "is_existing", False):
            # 容量口径 = _pipe_flow.py 的 P_old 分支（场景管径 × v_max
            # 双指标 × 设计温差——同一公式，注释指向源文件不另造）：
            #   vel_cap_mw(d_m, v_max_dual_index(d_m), delta_t=_design_delta_t)
            # 容差与 solver.py::invested_pipe_diameters_mm 守卫同款。
            d_m = float(pipe_def.diameter_mm) / 1000.0 if pipe_def.diameter_mm is not None else 0.0
            capacity = vel_cap_mw(d_m, v_max_dual_index(d_m), delta_t=delta_t)
            if flow > float(capacity) * (1.0 + 1e-6) + 1e-6:
                report["p_old_exceeded"][str(p)] = {
                    "flow_mw": flow,
                    "capacity_mw": float(capacity),
                }
    result2.pipe_peak_flow_report = report
    return (result2, inv_model2) if return_model else result2


def _peak_day_flows(
    config: Config,
    solved_model: pyo.ConcreteModel,
    peak_day_model_input: ModelInput,
    solver_timeout_s: int,
) -> dict[int, float]:
    """② 峰值日辅助 LP——按已求解投资模型的容量提取逐管峰值日流量。

    与 ``solve_investment`` ② 同口径（spec §2.1b，Task 4 提取为共享
    内部辅助——``pareto.run_epsilon_constraint`` 的峰值日下限注入复用）：
    op 语义剔除 ``pipe_flow`` / ``storage_dynamics``（vel_cap 正是被定径
    对象，剔除否则原 op 失败之日同样 infeasible）；储能排除（storage_ids
    清空——24h 自由初值 SOC 放储顶峰值会使下限非保守欠定径）；溴化锂
    全 0 ``cooling_mask`` 门控（峰值日恒在供热季域——免费锅炉置换流量
    使下限非保守）。容量 fix 自 ``solved_model``（``extract_dispatch``
    的 ``{source: {zone: MW}}`` 直供 ``fix_capacities``）。

    Parameters
    ----------
    config : Config
        场景配置。
    solved_model : ConcreteModel
        已求解（optimal）的投资模型——容量数据源（solve_investment 的
        inv_model；run_epsilon_constraint 的 ε 网格模型）。
    peak_day_model_input : ModelInput
        全季 max 总需求日的 24h ModelInput（``PipelineResult.peak_day_model_input``）。
    solver_timeout_s : int
        辅助 LP 的 HiGHS 时限（与 ①③ 同口径）。

    Returns
    -------
    dict[int, float]
        逐管 P 索引 → 峰值日 q⁺+q⁻ 峰值 [MW]。

    Raises
    ------
    RuntimeError
        辅助 LP 非 optimal——容量 fix 自 ① 却无法满足峰值日（两阶段前提
        被破坏），报错优于静默返回（slack_report 附消息供诊断）。
    """
    aux_mi = dataclasses.replace(
        peak_day_model_input,
        storage_ids=[],
        cluster_weights=None,
        cooling_mask=np.zeros(peak_day_model_input.n_timesteps, dtype=float),
    )
    aux_names = [
        n for n in OPERATION_CONSTRAINTS
        if n not in ("pipe_flow", "storage_dynamics")
    ]
    aux_model = _build_base_model(config, aux_mi, aux_names)
    fix_capacities(aux_model, extract_dispatch(solved_model).capacities)
    aux_result = solve(
        aux_model, objective="cost",
        solver_timeout_s=solver_timeout_s, solver_method="simplex",
    )
    if aux_result.status != "optimal":
        slack = (
            ", ".join(list(aux_result.slack_report)[:8])
            if aux_result.slack_report
            else aux_result.termination_condition
        )
        raise RuntimeError(
            "solve_investment ②: 峰值日辅助 LP 不可行——排查方向：①容量缺口"
            "（C1b 未注入/峰值日超全季峰值）②峰值日 op 侧约束（supply_temp "
            "可行源不足/舒适带 C7/ramp C5）③切片非供热季"
            f" [{aux_result.status}: {slack}]"
        )
    peak_flows: dict[int, float] = {}
    for p in aux_model.P:
        peak_flows[int(p)] = max(
            (
                pyo.value(aux_model.q_plus[t, p], exception=False) or 0.0
            )
            + (pyo.value(aux_model.q_minus[t, p], exception=False) or 0.0)
            for t in aux_model.T
        )
    return peak_flows


def _attach_peak_flow_floor(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
    peak_flows: dict[int, float],
) -> None:
    """③ 半程——挂 ``peak_flow_param`` + 恰好一次 re-dispatch（激活契约）。

    Task 4 提取为共享内部辅助：``solve_investment`` ③ 与
    ``pareto.run_epsilon_constraint``（峰值日下限注入后每次 cost solve
    生效）共用。重复 dispatch 会 DuplicateComponent——调用方必须只调一次
    （激活契约见 ``_peak_flow_floor.py`` docstring）。
    """
    model.peak_flow_param = pyo.Param(model.P, initialize=peak_flows)
    CONSTRAINT_REGISTRY["peak_flow_floor"](model, config, model_input)
    if len(model.P) > 0 and not hasattr(model, "peak_flow_floor_constr"):
        # 防御断言（非 bare assert——-O 下不剥离）：P 非空时必须建成下限
        # 约束；P 空（单 zone 退化）时工厂按契约 no-op，不报错。
        raise RuntimeError(
            "solve_investment ③: peak_flow_floor re-dispatch 未生成约束"
            "——工厂未注册或 peak_flow_param 未挂载"
        )


def add_investment_variables(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput | None = None,
) -> None:
    """在基础模型上添加投资决策变量（投资 LP 与 route_compare 共用）。

    1. 添加 x_new[i,z] 决策变量；
    2. 删除 _build_base_model 中引用 x_capacity 的旧 capacity_limit，
       重建为 x_out ≤ x_new；
    3. 按 scenario override + siting 规则设置 x_new 上界；
    4. 蓄冷容量钉死（T7b，spec §4.2）——zone_cold_storage_MWh 注入时
       ``x_new_storage["cold_storage", z]`` 固定为 zone 值（建筑属性，非
       投资变量），见下方注释。

    Parameters
    ----------
    model : pyo.ConcreteModel
        已由 ``_build_base_model`` 构建的基础模型。
    config : Config
        场景配置（spatial.zones / technologies）。
    model_input : ModelInput or None
        数据注入——含 ``zone_cold_storage_MWh``（zone 聚合蓄冷容量）时钉死
        蓄冷；None/无数组 → 保持既有自由投资变量（向后兼容）。
    """
    # Investment decision variables
    model.x_new = pyo.Var(model.I, model.Z, domain=pyo.NonNegativeReals)

    # Patch: the capacity constraint was built inside _build_base_model
    # referencing x_capacity (a mutable Param).  Replace it with a
    # constraint that uses x_new so the solver treats capacity as a
    # decision variable.
    model.del_component("capacity_limit")

    def _invest_capacity_rule(
        m: pyo.ConcreteModel, t: object, i: object, z: object
    ) -> object:
        cap: object = m.x_new[i, z]
        # S7: wind sources bound by hourly availability
        # (x_out <= wind_capacity_factor[t] * x_new — implicit curtailment).
        if hasattr(m, "wind_sources") and i in m.wind_sources:
            cap = m.wind_capacity_factor[t] * cap
        # 2026-08-12 spec §4.1：溴化锂余热逐时上限（仿 wind——投资 LP 的
        # capacity_limit 在此重建（add_investment_variables 删除 C1 工厂
        # 版），分支必须同步，否则典型日调度夜间余热免费无限，投资口径
        # 与运行 LP 不一致）
        if hasattr(m, "waste_heat_sources") and i in m.waste_heat_sources:
            cap = m.waste_heat_factor[t] * cap
        return m.x_out[t, i, z] <= cap

    model.capacity_limit = pyo.Constraint(
        model.T, model.I, model.Z, rule=_invest_capacity_rule
    )

    # Patch: the peak_demand constraint was built inside _build_base_model
    # referencing x_capacity (default 1e9, trivially satisfied).  Rebuild it
    # against x_new so the investment LP must cover the full-season peak
    # demand (DECISIONS 2026-06-15 方案 A).
    if hasattr(model, "peak_demand"):
        model.del_component("peak_demand")

        def _invest_peak_rule(m: pyo.ConcreteModel, z: object) -> object:
            # 门控源（溴化锂——仅制冷段出力）排除出供热峰值容量求和：
            # 其容量不能兑付供热季峰值（否则"幻影容量"伪投资，0.1.41）。
            _gated: frozenset[str] = getattr(
                m, "_cooling_gated_sources", frozenset()
            )
            return (
                sum(m.x_new[i, z] for i in m.I if i not in _gated)
                >= m.peak_demand_target[z]
            )

        model.peak_demand = pyo.Constraint(
            model.Z, rule=_invest_peak_rule
        )

    # Patch: 制冷段峰值容量约束（2026-08-14，制冷闭环）——同样重建到 x_new，
    # 但**只计制冷门控源（溴化锂）**：制冷段峰值由溴化锂兑付（供热季门控
    # 不碍制冷段出力——与 peak_demand 的门控排除语义相反）。2026-08-16
    # 修正：**对称门控（86c64ea）下锅炉制冷段出力 0**——全源求和会让锅炉
    # 容量顶替制冷峰值（wuhan zone 4 实证：锅炉 23 MW 顶 → 溴化锂仅 2.4
    # < 峰值 12.2 → 闭环过热 32.7 fallback）。溴化锂单独兑付制冷峰值。
    if hasattr(model, "peak_demand_cooling"):
        model.del_component("peak_demand_cooling")

        def _invest_peak_cooling_rule(
            m: pyo.ConcreteModel, z: object
        ) -> object:
            _cool_gated: frozenset[object] = getattr(
                m, "_cooling_gated_sources", frozenset()
            )
            return (
                sum(m.x_new[i, z] for i in m.I if i in _cool_gated)
                >= m.peak_demand_cooling_target[z]
            )

        model.peak_demand_cooling = pyo.Constraint(
            model.Z, rule=_invest_peak_cooling_rule
        )

    # Patch: 高温级容量分级约束（2026-08-09，54-zone capacity 族修复）——
    # 与 peak_demand 同一模式：工厂 dispatch 时 x_new 尚不存在，引用
    # x_capacity（默认 1e9）平凡满足；此处删除并重建为引用 x_new，使
    # 高品位源容量成为真实的投资决策变量。
    if hasattr(model, "peak_demand_high_grade"):
        model.del_component("peak_demand_high_grade")

        # 门控源同样排除出高温级峰值容量求和（供热季高温需求无法由
        # 制冷段门控源兑付——同上"幻影容量"语义）。
        _gated: frozenset[str] = getattr(
            model, "_cooling_gated_sources", frozenset()
        )
        _high_sources = [
            i
            for i in model.I
            if i not in _gated
            and pyo.value(model.source_t_max[i])
            >= float(
                getattr(config, "cascade_high_temp_threshold", 90.0)
            )
        ]

        def _invest_high_grade_rule(
            m: pyo.ConcreteModel, z: object
        ) -> object:
            return (
                sum(m.x_new[i, z] for i in _high_sources)
                >= m.peak_demand_high_target[z]
            )

        model.peak_demand_high_grade = pyo.Constraint(
            model.Z, rule=_invest_high_grade_rule
        )

    # Patch: peak_temp_capacity（spec 2026-08-11 温度分级兜底，I-1 根因
    # 治本）——与 peak_demand 同一模式：工厂 dispatch 时 x_new 尚不存在，
    # 引用 x_capacity（默认 1e9）平凡满足；此处删除并重建为引用 x_new，
    # 使极端冷日可行源容量成为真实的投资决策变量。可行掩码经共享辅助
    # _temp_feasible_set 从工厂挂载的 _t_req_peak 重算（同源不漂移）；
    # 门控源排除同 _invest_peak_rule（溴化锂"幻影容量"语义）；target
    # Param（含 margin）由工厂单点求值。
    if hasattr(model, "peak_temp_capacity_constr"):
        model.del_component("peak_temp_capacity_constr")

        _feasible = _temp_feasible_set(model, float(model._t_req_peak))
        _gated_temp: frozenset[str] = getattr(
            model, "_cooling_gated_sources", frozenset()
        )

        def _invest_temp_capacity_rule(
            m: pyo.ConcreteModel, z: object
        ) -> object:
            active = [i for i in _feasible if i not in _gated_temp]
            if not active:
                # 空可行集——与工厂同语义（Constraint.Infeasible，Pyomo
                # 拒绝平凡 Boolean False）：LP 必 infeasible（正确行为），
                # 原因见 _peak_temp_capacity_diag。
                return pyo.Constraint.Infeasible
            return (
                sum(m.x_new[i, z] for i in active)
                >= m.peak_temp_capacity_target[z]
            )

        model.peak_temp_capacity_constr = pyo.Constraint(
            model.Z, rule=_invest_temp_capacity_rule
        )

    # Patch: C5/C6/C16 factories (ramp / supply_temp / legacy_temp) were also
    # dispatched by _build_base_model BEFORE x_new existed, so their
    # "x_new if present else x_capacity" fallback silently bound the default
    # x_capacity (1e9) — the ramp bounds in particular NEVER activated in the
    # investment LP (实测 xian-001 "optimal" 解 2510 个 ramp 违例，最大
    # 11.9× 允许爬坡率).  Rebuild each against x_new, mirroring the
    # capacity_limit / peak_demand patches above.  All rebuilds are gated on
    # the constraint's existence so route_compare 的自定义约束子集不受影响。

    # C5 ramp: |x_out[t,i,z] - x_out[t-1,i,z]| <= ramp_rate[i] * x_new[i,z]
    if hasattr(model, "ramp_up") and hasattr(model, "ramp_down"):
        model.del_component("ramp_up")
        model.del_component("ramp_down")

        def _invest_ramp_up_rule(
            m: pyo.ConcreteModel, t: object, i: object, z: object
        ) -> object:
            if t == m.T.first():
                return pyo.Constraint.Skip
            return (
                m.x_out[t, i, z] - m.x_out[m.T.prev(t), i, z]
                <= m.ramp_rate[i] * m.x_new[i, z]
            )

        def _invest_ramp_down_rule(
            m: pyo.ConcreteModel, t: object, i: object, z: object
        ) -> object:
            if t == m.T.first():
                return pyo.Constraint.Skip
            return (
                m.x_out[m.T.prev(t), i, z] - m.x_out[t, i, z]
                <= m.ramp_rate[i] * m.x_new[i, z]
            )

        model.ramp_up = pyo.Constraint(
            model.T, model.I, model.Z, rule=_invest_ramp_up_rule
        )
        model.ramp_down = pyo.Constraint(
            model.T, model.I, model.Z, rule=_invest_ramp_down_rule
        )

    # C6 supply_temp: x_out[t,i,z] <= feasible[t,i] * x_new[i,z]（含分区温降门控）
    if hasattr(model, "supply_temp_feasibility"):
        model.del_component("supply_temp_feasibility")

        def _invest_feasibility_rule(
            m: pyo.ConcreteModel, t: object, i: object, z: object
        ) -> object:
            return m.x_out[t, i, z] <= m.feasible[t, i] * m.x_new[i, z]

        model.supply_temp_feasibility = pyo.Constraint(
            model.T, model.I, model.Z, rule=_invest_feasibility_rule
        )

    if hasattr(model, "supply_temp_zone_derating"):
        model.del_component("supply_temp_zone_derating")

        _curve = HeatingCurve.resolve(config.network_params)

        def _invest_derating_rule(
            m: pyo.ConcreteModel, t: object, i: object, z: object
        ) -> object:
            t_req = _curve.t_supply(pyo.value(m.T_ambient[t]))
            t_max = pyo.value(m.source_t_max[i])
            derating = pyo.value(m.zone_temp_derating_C[z])
            zone_ok = 1.0 if t_max >= t_req + derating else 0.0
            return m.x_out[t, i, z] <= zone_ok * m.x_new[i, z]

        model.supply_temp_zone_derating = pyo.Constraint(
            model.T, model.I, model.Z, rule=_invest_derating_rule
        )

    # C16 legacy_temp: x_out[t,i,z] <= ratio * x_new[i,z]（低温热源折算）
    if hasattr(model, "legacy_temp_derate"):
        model.del_component("legacy_temp_derate")
        network_temp = pyo.value(model._legacy_network_temp)

        def _invest_derate_rule(
            m: pyo.ConcreteModel, t: object, i: object, z: object
        ) -> object:
            ratio = pyo.value(m.source_t_max[i]) / network_temp
            return m.x_out[t, i, z] <= ratio * m.x_new[i, z]

        model.legacy_temp_derate = pyo.Constraint(
            model.T, model.I, model.Z, rule=_invest_derate_rule
        )

    # Re-apply upper bounds on x_new (investment capacity per source-zone).
    #
    # Priority:
    #   1. Scenario's per-technology ``max_capacity_mw`` override (the primary
    #      bound — caps how much of technology *i* can be built in zone *z*).
    #   2. Siting constraints (spatial feasibility) further restrict the bound:
    #      solar_thermal → solar_max_mw, water_source.hp → needs water,
    #      industrial_waste_heat → waste_heat_max_mw.
    #   3. Fallback 1e9 only when no override is given and no siting rule applies.
    zone_map = {z.id: z for z in config.spatial.zones}
    tech_cfg = config.technologies
    for i in model.I:
        for z in model.Z:
            zone = zone_map.get(z)
            if zone is None:
                model.x_new[i, z].setub(0.0)
                continue
            override = tech_cfg.sources.get(i)
            if override is None or not override.enabled:
                model.x_new[i, z].setub(0.0)
                continue
            # Primary bound from scenario's max_capacity_mw override.
            cap = override.overrides.get("max_capacity_mw", 1e9)
            # Siting constraints further restrict (spatial feasibility)
            siting = zone.siting
            if i == "solar_thermal":
                siting_cap = siting.solar_max_mw
                if siting_cap is not None:
                    cap = min(cap, siting_cap)
            elif i == "water_source_hp" and not siting.water_source_available:
                cap = 0.0
            elif i == "industrial_waste_heat":
                siting_cap = siting.waste_heat_max_mw
                if siting_cap is not None:
                    cap = min(cap, siting_cap)
            # 天然气管道基础设施约束（2026-08-20）：偏远乡村无燃气管道
            # → 燃气技术（gas_chp / gas_boiler）容量上界归零。
            if i in ("gas_chp", "gas_boiler") and not siting.gas_available:
                cap = 0.0
            model.x_new[i, z].setub(cap)

    # -- 既有优先下界（B2 2026-08-07，do-nothing 基线口径） ------------------
    # existing_first：x_new ≥ zone.existing_sources（既有容量保留下限——LP 必须
    # 保留既有源运行，只建最小缺额；既有容量沉没，CAPEX 抵扣在 solver 财务
    # 报告层）。严格禁新建在 xian 数据下不可行（既有源仅覆盖 27% 峰值，
    # C1b 峰值约束 infeasible），本机制即"既有优先、最小补缺"语义。
    if getattr(getattr(config, "optimization", None), "existing_first", False):
        zone_map = {z.id: z for z in config.spatial.zones}
        for i in model.I:
            for z in model.Z:
                zone = zone_map.get(z)
                existing = (
                    (getattr(zone, "existing_sources", None) or {}).get(i, 0.0)
                    if zone
                    else 0.0
                )
                if existing > 0.0:
                    ub = model.x_new[i, z].ub
                    if ub is not None and existing > float(ub):
                        raise ValueError(
                            f"existing_first: existing {existing:.1f} MW of "
                            f"{i}/{z} 超过 siting/max_capacity 上限 {float(ub):.1f} MW"
                            "——既有容量无法保留，场景数据冲突"
                        )
                    model.x_new[i, z].setlb(existing)

    # -- 储热容量决策（S6 T2，spec §3.1）-----------------------------------
    # x_new_storage(s,z) ∈ ℝ+ [MWh]：储热技术 s 在 zone z 的容量投资。
    #   · 目标项（objectives.py）：ann(s) = capex_CNY_per_kWh × 1000 ×
    #     _crf(discount_rate, lifetime_years)——CNY/kWh→MWh 换算钉死（P2-1）；
    #   · SOC 上限重建：x_soc[t,s,z] ≤ x_new_storage(s,z)（P2-2 投资 LP 内）；
    #   · 容量上限：x_new_storage ≤ max_storage_capacity[s]——目录 capacity_MWh，
    #     场景 ``technologies.storage[s].overrides["capacity_MWh"]`` 覆盖
    #     （P2-2 接线，2026-08-07 审查修复——与 source 侧 max_capacity_mw
    #     覆盖同模式：override 优先、缺省回退 catalogue；pit 2000 MWh 上限
    #     对跨季叙事可能绑死，实际取值与敏感性记录于 S6 报告）；
    #   · c_rate 功率约束重建：x_charge/x_discharge ≤ c_rate(s)×x_new_storage
    #     （P2-3，pit≈0.1——一小时不能放空整池）。
    model.x_new_storage = pyo.Var(model.S, model.Z, domain=pyo.NonNegativeReals)

    _sp = (
        config.techno_economic.storage_params
        if config.techno_economic is not None
        else {}
    )
    _stor_overrides = config.technologies.storage
    _max_cap: dict[str, float] = {}
    for s in model.S:
        stp = _sp.get(s)
        default_cap = stp.capacity_MWh if stp is not None else 100.0
        stor_override = _stor_overrides.get(s)
        # 场景覆盖优先（source 侧 max_capacity_mw 同模式）；缺省回退 catalogue。
        if stor_override is not None:
            _max_cap[s] = stor_override.overrides.get("capacity_MWh", default_cap)
        else:
            _max_cap[s] = default_cap
    model.max_storage_capacity = pyo.Param(model.S, initialize=_max_cap)
    for s in model.S:
        for z in model.Z:
            model.x_new_storage[s, z].setub(_max_cap[s])
    # B2：existing_first → 不投资储热（既有储热未建模，do-nothing 一律禁新建）。
    # 例外（2026-08-16）：optimization.allow_storage_investment=True 时解禁——
    # 既有优先场景显式允许跨季储热等新投资选项（virtual-north-waste-001 档：
    # 既有源保留下限不变、储热可投——赛题点名"跨季节储热"语义，既有源下限
    # 由上方 x_new.setlb(existing) 块独立承载，不受本开关影响）。
    _allow_storage = getattr(
        getattr(config, "optimization", None), "allow_storage_investment", None
    )
    if (
        getattr(getattr(config, "optimization", None), "existing_first", False)
        and not _allow_storage
    ):
        for s in model.S:
            for z in model.Z:
                model.x_new_storage[s, z].fix(0.0)

    # -- 蓄冷固定容量钉死（T7b，spec §4.2）----------------------------------
    # 蓄冷容量是建筑属性（固定输入），非投资变量——zone_cold_storage_MWh
    # 数组注入时把 x_new_storage["cold_storage", z] 钉死到 zone 值：
    #   · soc_upper 已重建绑 x_new_storage（下方）→ 自动取 zone 容量；
    #   · 蓄冷不参与投资决策——objectives.py 对 cold_storage 免 capex；
    #   · 钉值超目录 max_storage_capacity 时抬高上界（zone 数组为权威数据
    #     源——真实建筑聚合容量不受目录 100 MWh 上限约束）。
    # 置于 existing_first 块之后：do-nothing 基线不禁"新建"固定输入（蓄冷
    # 属既有建筑属性，非投资决策——existing_first 下仍保持 zone 值）。
    if (
        model_input is not None
        and model_input.zone_cold_storage_MWh is not None
        and "cold_storage" in model.S
    ):
        for zi, z in enumerate(model_input.zone_ids):
            zval = float(model_input.zone_cold_storage_MWh[zi])
            var = model.x_new_storage["cold_storage", z]
            ub = var.ub
            if ub is not None and zval > float(ub):
                var.setub(zval)
            var.fix(zval)

    # SOC 上限：x_soc ≤ x_new_storage（删旧约束重建——旧 soc_upper 闭包捕获
    # 的是 storage_cap Param 对象，重建后按容量决策绑定）。
    if hasattr(model, "soc_upper"):
        model.del_component("soc_upper")

        def _invest_soc_upper_rule(
            m: pyo.ConcreteModel, t: object, s: object, z: object
        ) -> object:
            return m.x_soc[t, s, z] <= m.x_new_storage[s, z]

        model.soc_upper = pyo.Constraint(
            model.T, model.S, model.Z, rule=_invest_soc_upper_rule
        )

    # c_rate 功率约束：x_charge/x_discharge ≤ power_bound(...)——共享模块级
    # 函数（与 _storage.py / operation.py 同源，避免第四份漂移复制）。
    # cold_storage 用 zone 功率 × mask（spec §4.2，与容量解耦、供热季归零）；
    # 其余技术用 c_rate(s) × x_new_storage(s,z)（容量随投资决策缩放）。
    for _name in ("storage_c_rate_charge", "storage_c_rate_discharge"):
        if hasattr(model, _name):
            model.del_component(_name)

    def _invest_charge_crate_rule(
        m: pyo.ConcreteModel, t: object, s: object, z: object
    ) -> object:
        return m.x_charge[t, s, z] <= power_bound(
            m, t, s, z, capacity=m.x_new_storage[s, z]
        )

    def _invest_discharge_crate_rule(
        m: pyo.ConcreteModel, t: object, s: object, z: object
    ) -> object:
        return m.x_discharge[t, s, z] <= power_bound(
            m, t, s, z, capacity=m.x_new_storage[s, z]
        )

    model.storage_c_rate_charge = pyo.Constraint(
        model.T, model.S, model.Z, rule=_invest_charge_crate_rule
    )
    model.storage_c_rate_discharge = pyo.Constraint(
        model.T, model.S, model.Z, rule=_invest_discharge_crate_rule
    )
