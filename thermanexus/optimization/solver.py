"""求解器封装——HiGHS 调用 + SolveResult 契约 + 调度提取工具。"""

from __future__ import annotations

import contextlib
import logging
import time
from dataclasses import dataclass
from typing import Any

import highspy
import pyomo.environ as pyo

from contracts import DN_MM
from thermanexus.physics.piecewise import PiecewiseLinear1D
from thermanexus.profiling import profiling

logger = logging.getLogger(__name__)


@dataclass
class SolveResult:
    """Post-solve result -- zero Pyomo dependency.

    Consumed by API layer, benchmarks, LLM co-pilot, and Pareto front.

    ``is_local_optimum``（P2-3 信号通道）：True 表示解来自管径定径不动点
    （SLP）路径——可行且管成本精确，但**全局最优性未证明**（本地最优定径，
    见 ``solve()`` 与 ``_solve_pipe_cost_fixed_point`` docstring）。消费者
    （pareto/benchmarks/API）应按全局最优对待但可据此标注/警示。

    ``pipe_capex_CNY`` / ``pump_cost_CNY``（P2-19 报告载体）：P_new 管径
    CAPEX（年化 CRF）与泵耗年成本（H_equiv 年化）的**单列**——求解后在
    ``w_p`` 峰值流处对造价表 PWL 精确求值（定径段内插值，非自由 λ 松弛
    的端点弦值；越末档沿末段斜率线性外延，P1-6）。无管段 / 无造价表 /
    非 optimal → ``None``（回退，不破坏既有消费者）。
    """

    status: str  # "optimal" | "infeasible" | "timeout" | "error"
    objective: float | None = None
    solver_time_s: float = 0.0

    # Infeasibility diagnostics (infeasible only)
    slack_report: dict[str, float] | None = None

    # Dual values (optimal only)
    dual_values: dict[str, float] | None = None

    termination_condition: str = ""

    # S1 T4：定径不动点（SLP）路径的解——本地最优（全局最优性未证明）
    is_local_optimum: bool = False

    # S1 T5（P2-19）：管径 CAPEX / 泵耗年成本单列（optimal 且含 SOS2 造价表时）
    # 命名含单位（spec P2-19 钉死）——N815 与 _CNY 后缀惯例豁免（同 revenue.py）
    pipe_capex_CNY: float | None = None  # noqa: N815
    pump_cost_CNY: float | None = None  # noqa: N815

    # S10 T1（S10 spec v2 §3.1 契约缺口补齐）：未年化 CAPEX / 分年 OPEX
    # 现金流字段——IRR/NPV/回收期分析（analysis.economics）的数据源。
    # 口径（2026-08-05 spec v2 钉死）：改造场景增量现金流 = 改造方案 −
    # do-nothing；新建场景全量 NPV；多年期外推 30 年重复 + 残值 0 + 场景
    # 折现率。消费方按 ``crf_* × capex_*_CNY == 年化 CAPEX`` 反算年化值。
    # 非投资 LP（无 x_new）/ 缺 techno_economic 目录 → 全部 None（回退）。
    capex_source_CNY: float | None = None  # noqa: N815
    """未年化源 CAPEX 总和 [CNY]——Σ capex_CNY_per_kW × x_new[i,z] × 1000。"""
    capex_pipe_CNY: float | None = None  # noqa: N815
    """未年化管径 CAPEX 总和 [CNY]——pipe_capex_CNY / crf_pipe（PWL 精确值反算）。"""
    capex_storage_CNY: float | None = None  # noqa: N815
    """未年化储热 CAPEX 总和 [CNY]——场景固定储热容量（非 LP 决策）× 造价。"""
    capex_CNY: float | None = None  # noqa: N815
    """未年化 CAPEX 总投入 [CNY]（源 + 管径 + 储热）——IRR 现金流第 0 期。"""
    opex_annual_CNY: float | None = None  # noqa: N815
    """分年 OPEX [CNY/年]——objective − 年化 CAPEX 项（燃料/电/碳/泵耗/罚项）。"""
    crf_source: float | None = None
    """源 CAPEX 加权平均 CRF（年化源 CAPEX = capex_source_CNY × crf_source）。"""
    crf_pipe: float | None = None
    """管径 CAPEX CRF（discount_rate × pipe_lifetime_years，默认 30 年）。"""
    crf_storage: float | None = None
    """储热 CAPEX 加权平均 CRF（年化储热 CAPEX = capex_storage_CNY × crf_storage）。"""

    # I-1 治本（spec 2026-08-11）：峰值日全季流量下限报告——仅
    # ``solve_investment`` 带 ``peak_day_model_input`` 时非 None。
    # 结构：{"w_p_peak_mw": {p: 峰值日逐管 q⁺+q⁻ 峰值 [MW]},
    #        "p_old_exceeded": {p: {"flow_mw": f, "capacity_mw": c}}}——
    # P_old 超限仅记峰值流量超既有管固定容量（场景管径 × v_max 双指标，
    # 与 _pipe_flow.py 同口径）的管段；无超限 → 空 dict。
    pipe_peak_flow_report: dict[str, Any] | None = None


@dataclass
class _FinanceColumns:
    """S10 T1 财务现金流提取结果（solve() 内私有载体，字段直通 SolveResult）。

    Attributes
    ----------
    capex_source_CNY : float | None
        未年化源 CAPEX [CNY]。
    capex_pipe_CNY : float | None
        未年化管径 CAPEX [CNY]。
    capex_storage_CNY : float | None
        未年化储热 CAPEX [CNY]。
    opex_annual_CNY : float | None
        分年 OPEX [CNY/年]（objective − 年化 CAPEX 项）。
    crf_source / crf_pipe / crf_storage : float | None
        各桶 CRF 因子（反算年化用）。
    """

    capex_source_CNY: float | None = None  # noqa: N815
    capex_pipe_CNY: float | None = None  # noqa: N815
    capex_storage_CNY: float | None = None  # noqa: N815
    opex_annual_CNY: float | None = None  # noqa: N815
    crf_source: float | None = None
    crf_pipe: float | None = None
    crf_storage: float | None = None


def _finance_columns(
    model: pyo.ConcreteModel,
    config: Any | None,
    objective: float | None,
    pipe_capex_annualized: float | None,
) -> _FinanceColumns | None:
    """S10 T1 现金流提取——未年化 CAPEX 三桶 + 分年 OPEX + CRF 因子。

    纯后处理（求解后调用）：不读松弛解，按 LP 目标同口径（``objectives.py``
    ``_capex_annualised`` 的 ann = capex_CNY_per_kW × CRF，MW→kW ×1000）。

    - **源**：Σ_{i,z} capex_CNY_per_kW[i] × x_new[i,z] × 1000（未年化）；
      crf_source = 年化/未年化（各 tech 寿命不同 → 加权平均 CRF）。
    - **管径**：``pipe_capex_annualized``（``_pipe_cost_columns`` 的 PWL 精确
      年化值）÷ crf_pipe 反算——固定点路径下与 SOS2 链接变量精确一致。
    - **储热**：场景固定容量（``storage_cap`` Param，**非 LP 决策**）——
      Σ_{s,z} capacity_MWh × capex_CNY_per_kWh × 1000（不进 objective，沉没）。
    - **OPEX**：objective − 年化源 CAPEX − 年化管网扩展 − Σ(_pipe_sos2_capex
      + _pipe_sos2_pump)——残余 = 燃料/电/碳/泵耗运行/罚项（LP 模型内全部分年
      现金流；固定 O&M 未建模，不在报告口径内）。

    无 x_new（运行 LP/MPC）或 config 缺 techno_economic 目录 → ``None``
    （回退——与 ``pipe_capex_CNY`` 的 None 语义一致，不破坏既有消费者）。

    Parameters
    ----------
    model : ConcreteModel
        已求解（optimal）的投资模型（含 x_new；可选 storage_cap/
        _pipe_sos2_capex/_network_extension_cost）。
    config : Config | None
        场景配置（techno_economic 目录 + economic.discount_rate）。
    objective : float | None
        目标函数值 [CNY]（SolveResult.objective）。
    pipe_capex_annualized : float | None
        ``_pipe_cost_columns`` 的管径年化 CAPEX [CNY/年]；None = 无造价表。

    Returns
    -------
    _FinanceColumns | None
        财务现金流字段；无法计算（无 x_new/缺目录）时 None。
    """
    if not hasattr(model, "x_new") or config is None:
        return None
    te = getattr(config, "techno_economic", None)
    if te is None:
        return None
    # 延迟 import：_base_model 顶层 import constraints 包，顶层循环引用会在
    # _crf 定义前失败（_pipe_cost._params_from_config 同款模式）。
    from thermanexus.optimization._base_model import _crf

    r = config.economic.discount_rate

    # -- 源 CAPEX（未年化 + 年化；各 tech 寿命不同 → 加权平均 CRF） ---------
    # B2（2026-08-07）：existing_first 下既有容量沉没（零 CAPEX）——报告抵扣
    # x_new − existing；目标函数仍全额计（含沉没常数的 argmin 不变），OPEX
    # 提取用全额年化（ann_full）保持 objective 同口径。
    _existing_first = getattr(
        getattr(config, "optimization", None), "existing_first", False
    )
    _existing_map: dict[tuple[str, str], float] = {}
    if _existing_first:
        for _z in config.spatial.zones:
            for _i, _cap in (getattr(_z, "existing_sources", None) or {}).items():
                _existing_map[(_i, _z.id)] = float(_cap)
    capex_source = 0.0
    ann_source = 0.0
    ann_full = 0.0
    source_params = te.source_params
    for i in model.I:
        sp = source_params.get(i)
        if sp is None or sp.capex_CNY_per_kW <= 0.0:
            continue
        crf_i = _crf(r, sp.lifetime_years)
        for z in model.Z:
            x = pyo.value(model.x_new[i, z], exception=False)
            if x is None or float(x) <= 0.0:
                continue
            kw_full = float(x) * 1000.0  # MW → kW
            ann_full += sp.capex_CNY_per_kW * crf_i * kw_full
            kw_net = max(kw_full - _existing_map.get((i, z), 0.0) * 1000.0, 0.0)
            if kw_net <= 0.0:
                continue
            capex_source += sp.capex_CNY_per_kW * kw_net
            ann_source += sp.capex_CNY_per_kW * crf_i * kw_net
    crf_source = ann_source / capex_source if capex_source > 0.0 else None

    # -- 管径 CAPEX（年化 PWL 精确值 ÷ CRF 反算） ---------------------------
    capex_pipe: float | None = None
    crf_pipe: float | None = None
    network_cfg = getattr(getattr(config, "spatial", None), "network", None)
    if pipe_capex_annualized is not None and network_cfg is not None:
        lifetime = int(getattr(network_cfg, "pipe_lifetime_years", 30))
        if lifetime > 0:
            crf_pipe = _crf(r, lifetime)
            capex_pipe = pipe_capex_annualized / crf_pipe

    # -- 储热 CAPEX（场景固定容量——非 LP 决策，沉没不进 objective） ---------
    capex_storage = 0.0
    ann_storage = 0.0
    storage_params = te.storage_params
    if hasattr(model, "storage_cap"):
        for s in model.S:
            stp = storage_params.get(s)
            if stp is None or stp.capex_CNY_per_kWh <= 0.0:
                continue
            crf_s = _crf(r, stp.lifetime_years)
            for z in model.Z:
                cap = pyo.value(model.storage_cap[s, z], exception=False)
                if cap is None or float(cap) <= 0.0:
                    continue
                kwh = float(cap) * 1000.0  # MWh → kWh
                capex_storage += stp.capex_CNY_per_kWh * kwh
                ann_storage += stp.capex_CNY_per_kWh * crf_s * kwh
    crf_storage = ann_storage / capex_storage if capex_storage > 0.0 else None

    # -- 年化管网扩展 CAPEX（objectives 同口径：ext × x_new，利旧空间维度） --
    ext_ann = 0.0
    if hasattr(model, "_network_extension_cost"):
        for i in model.I:
            ext = pyo.value(model._network_extension_cost[i], exception=False)
            if ext is None:
                return None
            for z in model.Z:
                x = pyo.value(model.x_new[i, z], exception=False)
                if x is None:
                    return None
                ext_ann += float(ext) * float(x)

    # -- 年化管径（SOS2 链接变量解值——固定点路径与 PWL 报告值一致） --------
    pipe_ann_total = 0.0
    if hasattr(model, "_pipe_sos2_capex"):
        for p in model._pipe_sos2_capex:
            c = pyo.value(model._pipe_sos2_capex[p], exception=False)
            u = pyo.value(model._pipe_sos2_pump[p], exception=False)
            if c is None or u is None:
                return None
            pipe_ann_total += float(c) + float(u)

    # -- 分年 OPEX = objective − 年化 CAPEX 项（源 + 管网扩展 + 管径+泵耗） --
    # B2：ann_full（全额年化，含沉没既有）——objective 同口径；报告 CAPEX 已
    # 抵扣既有，OPEX 不受沉没抵扣影响。
    opex: float | None = None
    if objective is not None:
        opex = objective - ann_full - ext_ann - pipe_ann_total

    return _FinanceColumns(
        capex_source_CNY=capex_source if capex_source > 0.0 else None,
        capex_pipe_CNY=capex_pipe,
        capex_storage_CNY=capex_storage if capex_storage > 0.0 else None,
        opex_annual_CNY=opex,
        crf_source=crf_source,
        crf_pipe=crf_pipe,
        crf_storage=crf_storage,
    )


def _collect_infeasible_slacks(model: pyo.ConcreteModel) -> dict[str, float]:
    """收集不可行/超时模型的约束违例量（松弛）。

    Pyomo 在 infeasible 终止时不提供原始解，精确松弛幅度通常不可得。
    策略：遍历激活约束尝试求值——可求值时按 sense 报告违例量
    （|slack| > 1e-6）；否则退回候选约束名列表（severity 1.0，取自
    ``model._active_constraints`` 注册集合），保证消费方
    （``analysis.diagnostics`` 等）拿到非空报告。

    key 格式与 dual 提取一致：``{组件名}[{索引}]``（见 optimal 分支）。

    Parameters
    ----------
    model : ConcreteModel
        已求解（infeasible/timeout）的模型。

    Returns
    -------
    dict
        {constraint_key: 违例量}。正值=未违例不报告；负值=违例幅度。
    """
    def _bound_val(
        x: Any,
    ) -> float | None:
        """约束界（upper/lower）可求值化——timeout 时界表达式可能含未解
        Var（如 ``0.0*x_capacity[...]``，degenerate 表达式转 float 抛
        TypeError——2026-08-14 投资 LP 3600s 超时路径实测崩溃）。"""
        v = pyo.value(x, exception=False)
        return None if v is None else float(v)

    slacks: dict[str, float] = {}
    for c in model.component_data_objects(pyo.Constraint, active=True):
        body = pyo.value(c.body, exception=False)
        if body is None:
            continue
        if c.equality:
            lower = _bound_val(c.lower)
            if lower is None:
                continue
            slack = float(body) - lower
        elif c.upper is not None and c.lower is not None:
            upper, lower = _bound_val(c.upper), _bound_val(c.lower)
            if upper is None or lower is None:
                continue
            slack = min(upper - float(body), float(body) - lower)
            if slack > 0.0:
                slack = 0.0
        elif c.upper is not None:
            upper = _bound_val(c.upper)
            if upper is None:
                continue
            slack = upper - float(body)
        else:
            lower = _bound_val(c.lower)
            if lower is None:
                continue
            slack = float(body) - lower
        if abs(slack) > 1e-6:
            slacks[f"{c.parent_component().name}[{c.index()}]"] = float(slack)
    if slacks:
        return slacks
    # 无原始解可求值——退回候选约束名（非零以穿过 diagnostics 的 eps 过滤）。
    # 优先用注册表激活集（经 dispatch 构建的模型有）；否则枚举约束组件名。
    names = getattr(model, "_active_constraints", None)
    if names:
        return dict.fromkeys(names, 1.0)
    return dict.fromkeys(
        (c.name for c in model.component_objects(pyo.Constraint, active=True)),
        1.0,
    )


def _has_pipe_cost_sos2(model: pyo.ConcreteModel) -> bool:
    """模型是否含管径 SOS2 组件（_pipe_cost 工厂）——定径不动点路径判定。

    投资 LP（INVESTMENT_CONSTRAINTS 含 "pipe_cost" 且 P_new 非空）构建的
    模型才有；运行 LP / 单 zone 无管段 → False（正常 LP 路径）。
    """
    if not hasattr(model, "P"):
        return False
    return any(
        hasattr(model, f"_pipe_sos2_segment_{p}") for p in model.P
    )


def _pipe_segment_for_peak(
    breakpoints: list[float], peak_mw: float
) -> int:
    """峰值流所在段（最高激活 z 索引 s，容量 [w_{s+1}, w_{s+2}] ∋ peak）。

    z_k = 1 覆盖段 [w_{k+1}, w_{k+2}]（δ 前缀：δ_0..δ_k = 1、δ_{k+1} 自由）；
    s = -1 → 全部 z = 0（容量 [w_0, w_1]——首档区间）；s = n−2 → 末段
    （含线性外延域，P1-6）。peak < 首档 → 首档（w_p lb 保证，容差钳制）。
    """
    peak = max(float(peak_mw), breakpoints[0])
    if peak >= breakpoints[-1] - 1e-6:
        return len(breakpoints) - 2
    for i in range(1, len(breakpoints)):
        if breakpoints[i] >= peak - 1e-6:
            return i - 2
    return len(breakpoints) - 2  # 不可达；安全回退末段


def _pwl_evaluate_ext(
    pwl: PiecewiseLinear1D, x: float
) -> float:
    """PWL 求值（越末档沿末段斜率线性外延——P1-6，非端点钳制）。

    ``PiecewiseLinear1D.evaluate`` 对界外输入钳制到端点值（对凹成本表
    会把外延域 w_p > w_17 的成本**低估到 DN1600 档**）——报告口径须与外延
    语义一致：``capex = capex_17 + s·(w_p − w_17)``。

    Parameters
    ----------
    pwl : PiecewiseLinear1D
        18 档 DN 造价表（不含外延锚点）。
    x : float
        求值点（峰值流 [MW]）。

    Returns
    -------
    float
        PWL 精确值（含外延域线性外推）。
    """
    bps = pwl.breakpoints
    if x >= bps[-1]:
        slope = (pwl.values[-1] - pwl.values[-2]) / (bps[-1] - bps[-2])
        return pwl.values[-1] + slope * (x - bps[-1])
    return pwl.evaluate(x)


def _pipe_cost_columns(
    model: pyo.ConcreteModel,
) -> tuple[float | None, float | None]:
    """P_new 管径 CAPEX / 泵耗年成本单列提取（P2-19，PWL 精确值非松弛）。

    对每新建管（``_pipe_sos2_table``），在 ``w_p`` 峰值流处对造价表 PWL
    精确求值——定径段内为精确插值（与链接变量 ``_pipe_sos2_capex`` 一致，
    不动点路径）；越末档线性外延（``_pwl_evaluate_ext``，P1-6）。**非松弛**：
    不读自由 λ 松弛下的变量值（凹成本端点弦严格更低），而按定径语义直接
    求 PWL——两端口径一致。

    无 SOS2 组件（无管段 / 无造价表 / 单 zone）或 ``w_p`` 无解 → ``(None,
    None)``（P2-19 回退，不破坏既有消费者）。

    Parameters
    ----------
    model : ConcreteModel
        已求解（optimal）的模型。

    Returns
    -------
    tuple[float | None, float | None]
        ``(pipe_capex_CNY, pump_cost_CNY)``——年化成本 [CNY/年]。
    """
    capex_var = getattr(model, "_pipe_sos2_capex", None)
    table = getattr(model, "_pipe_sos2_table", None)
    if capex_var is None or not table or not hasattr(model, "w_p"):
        return None, None
    total_capex = 0.0
    total_pump = 0.0
    for p in capex_var:
        row = table.get(p)
        if row is None:
            continue
        peak = pyo.value(model.w_p[p], exception=False)
        if peak is None:
            return None, None
        pwl_c, pwl_p = row
        total_capex += _pwl_evaluate_ext(pwl_c, float(peak))
        total_pump += _pwl_evaluate_ext(pwl_p, float(peak))
    return total_capex, total_pump


def invested_pipe_diameters_mm(model: pyo.ConcreteModel) -> dict[int, float]:
    """投资解定径——w_p → 段 → DN 档位管径 [mm]（P2-15 内存传递源）。

    spec §3.3：投资层 w_p 解出 → 定径 → ΔP = R·L 回填运行 LP。每新建管
    （含 SOS2 表）：``seg = _pipe_segment_for_peak(...)``，管径取**段顶容量
    档** ``DN_MM[seg+2]``——投资 LP 中 SOS2 表对段 seg 的隐含容量 = w_{seg+2}
    （z_{seg+1}=0 截断）。**段顶档语义（保守，M4 钉死）**：峰值严格在段内
    时即最小容量 ≥ 峰值流的档位；恰断点 / 首档区间（seg=-1）取段顶（与
    不动点 z=0 的 [w_0, w_1] 容量语义一致）——与运行 LP 全管恒硬 vel_cap
    （按回填管径）同口径（两阶段容量一致）。

    **I-1 前提声明（两阶段峰值可行性）**：运行 LP 的 P_new 硬 vel_cap =
    定径档容量——可行性依赖"**全时序 op 峰值 ≤ 投资典型日峰值**"前提
    （典型日切片漏真实峰值时 /operation 会硬 infeasible；/validate 有
    基线回退而 /operation 没有）。本函数对每管做 pre-solve 核对：定径档
    容量 vs 投资 LP 逐时流上界 max_t(q⁺+q⁻)（w_p 兜底）——超限（外延域
    peak ≥ w_17 单管 > ~1.1 GW 物理荒谬域 clamp DN1600，spec P1-6 接受
    **投资侧**外延；或松弛路径边缘）时日志告警**（不阻断**——投资侧
    语义合法，缺陷留给 S2 定径域边界处理**）**；运维建议：op-infeasible
    时以场景管径重试（见 /operation 路由 docstring）。

    无 SOS2 表 / ``w_p`` 无解 → 管段不包含（消费者回退场景管径——独立运行
    LP 现状行为保持）。

    Parameters
    ----------
    model : ConcreteModel
        已求解（optimal）的投资模型（含 ``_pipe_sos2_table`` 与 ``w_p``）。

    Returns
    -------
    dict[int, float]
        ``{p: diameter_mm}``——仅含定径解出的 P_new 管段。
    """
    table = getattr(model, "_pipe_sos2_table", None)
    if not table or not hasattr(model, "w_p"):
        return {}
    result: dict[int, float] = {}
    for p, (pwl_c, _pump_pwl) in table.items():
        peak = pyo.value(model.w_p[p], exception=False)
        if peak is None:
            continue
        seg = _pipe_segment_for_peak(pwl_c.breakpoints, float(peak))
        tier = min(seg + 2, len(DN_MM) - 1)
        capacity = pwl_c.breakpoints[min(seg + 2, len(pwl_c.breakpoints) - 1)]
        # I-1 前提守卫（P2-1 外延域并入）：定径档容量 vs 逐时流上界——
        # 超限即两阶段峰值前提不保（运行侧硬 vel_cap 可能 infeasible）
        flow_max = float(peak)
        if hasattr(model, "q_plus") and hasattr(model, "q_minus") and len(model.T) > 0:
            flow_max = max(
                (pyo.value(model.q_plus[t, p], exception=False) or 0.0)
                + (pyo.value(model.q_minus[t, p], exception=False) or 0.0)
                for t in model.T
            )
        if flow_max > capacity * (1.0 + 1e-6) + 1e-6:
            logger.warning(
                "invested_pipe_diameters_mm: pipe %s typical-day peak flow "
                "%.3g MW exceeds invested tier capacity %.3g MW (DN%.0f) — "
                "two-stage peak precondition (op peak <= inv typical-day "
                "peak) at risk: operation LP hard vel_cap may be "
                "infeasible; retry with scenario diameters if so",
                p,
                flow_max,
                capacity,
                DN_MM[tier],
            )
        result[p] = DN_MM[tier]
    return result


def invested_pipe_peak_flow_mw(model: pyo.ConcreteModel) -> dict[int, float]:
    """投资解每管峰值热流 [MW]——w_p 解值（S2 T2 forge ΔP 回填的 w_p 源）。

    spec S2 §3.2 公式链的输入：``w_p 解出 → d = diameter_for_flow_mm(w_p)
    → ΔP = specific_friction(峰值流量)·L``。与 ``invested_pipe_diameters_mm``
    **并存**（不改变其签名/调用方——api/routes/operation.py、validate.py
    在用）：返回 ``{p: w_p [MW]}``——投资 LP 新建管的峰值设计流（SOS2 表
    定径同源 w_p；逐时流上界 max_t(q⁺+q⁻) 的兜底口径，与定径一致）。

    无 SOS2 表 / ``w_p`` 无解 → 空 dict（与定径导出同语义——消费者回退
    初始管径路径）。

    Parameters
    ----------
    model : ConcreteModel
        已求解（optimal）的投资模型（含 ``_pipe_sos2_table`` 与 ``w_p``）。

    Returns
    -------
    dict[int, float]
        ``{p: 峰值热流 MW}``——仅含定径解出的 P_new 管段。
    """
    table = getattr(model, "_pipe_sos2_table", None)
    if not table or not hasattr(model, "w_p"):
        return {}
    result: dict[int, float] = {}
    for p in table:
        peak = pyo.value(model.w_p[p], exception=False)
        if peak is None:
            continue
        result[p] = float(peak)
    return result


_PIPE_FIXED_POINT_MAX_ITER = 3

_OPTIMAL_TCS = ("optimal", "globallyOptimal", "locallyOptimal")
_IPM_THREADS = 8
"""HiGHS 线程数（ipm/simplex 统一）——54/100-zone 大规模城市 LP 的 10min
目标杠杆之一（与 K=3 典型日组合；单线程对 60k+ 变量 LP 慢一个量级）。"""

_GLOBAL_SCHEDULER_INITIALIZED = False
"""进程内 HiGHS 全局调度器是否已按统一 threads 初始化（见 solve() 内注记）。"""


def _apply_pipe_segments(
    seg_vars: dict[int, pyo.Var], segments: dict[int, int] | None
) -> None:
    """按段选择固定/释放 z 前缀（δ 前缀填充，积分可行）。

    ``segments=None`` → 全部 z 解固定 + 域放宽为连续（松弛迭代 / 回退
    松弛）；否则 ``z_k = 1（k ≤ seg）/ 0（k > seg）``——管容 = 段顶容量。
    """
    for p, zv in seg_vars.items():
        for k in zv:
            if segments is None:
                zv[k].unfix()
                zv[k].domain = pyo.NonNegativeReals
            else:
                zv[k].fix(1.0 if k <= segments[p] else 0.0)


def _solve_pipe_cost_fixed_point(
    model: pyo.ConcreteModel,
    solver: pyo.SolverFactory,
    solver_timeout_s: int,
) -> Any | None:
    """管径定径不动点（SLP）——含 SOS2 的投资模型的替代求解路径。

    精确 SOS2 MIP 在 HiGHS 上不可行（appsi_highs 不支持 pyo.SOSConstraint，
    二进制等价 B&B 在 virtual-small 上 100s 仍滞留根节点——根松弛 LP
    ~26s/节点 + 13.6% 结构 gap（HiGHS 口径 (BestSol−BestBound)/BestSol：
    BestBound 1.299e9 / BestSol 1.503e9——凹成本端点弦，割无法收紧）。
    不动点：

    1. 迭代 0：z 域放宽为连续 → 松弛 LP（~26s）——定径（每管 w_p 所在段）
    2. 迭代 k≥1：z 固定为上轮段前缀（δ 前缀填充，积分可行）→ LP（~15s）
    3. 收敛：段选择稳定（实测 virtual-small 2 轮收敛，~41s 总量）

    收敛后解：可行（z 积分、容量绑定 w_p = 峰值流、链接约束成立）且管
    成本精确（PWL 按固定段计）。**全局最优性未证明**（本地最优定径）——
    管成本占目标 ~0.4% 量级（virtual-small 实测 5.7e6 / 1.3e9），管径权衡
    由容量约束主导，偏差第二阶；spec P2-8 "MIP 后求解时间上涨——S4 标定"
    的工程落地。

    **M1 回退链（2026-08-06 审阅加固）**：z 固定后 infeasible 的最坏失败
    形态是固定容量不足（上轮峰值流位于段顶、再优化后流量增长超容）——
    此时不能直接报 infeasible（模型实际可行）。依次：1) 相邻高一档段重试
    （容量放宽一档；z 固定使管成本更贵、峰值流只会降——低概率但需兜底）；
    2) 仍失败 → 回退最近一次可行的 z 固定段（重解）；3) 兜底 → 松弛重解
    （z 连续、非积分定径，但证明模型可行——绝不让实际可行的模型误报
    infeasible）。

    **管容硬限交互（2026-08-08）**：投资 LP 的 P_new 管容硬约束（最大档
    DN1600，_pipe_flow.py）使超限模型在**迭代 0（松弛）即 infeasible**——
    M1 链对其无效（管容违例不是定径段选择问题），直出 infeasible 语义
    正确（2026-08-08 spec F6）。

    Parameters
    ----------
    model : ConcreteModel
        含 ``_pipe_sos2_segment_{p}`` 组件与 ``_pipe_sos2_table[p]`` 的投资模型。
    solver : SolverFactory
        appsi_highs 实例（复用）。
    solver_timeout_s : int
        每次 LP 的时限。

    Returns
    -------
    object | None
        appsi 求解结果对象（最终 LP 已 load_solutions）；求解异常返回 None。
    """
    seg_vars: dict[int, pyo.Var] = {}
    for p in model.P:
        zv = getattr(model, f"_pipe_sos2_segment_{p}", None)
        if zv is not None:
            seg_vars[p] = zv
    if not seg_vars:
        return None

    # 每次调用重置：解固定/域放宽（solve() 可对同一模型重复调用——pareto
    # ε-约束在同一模型上连续求解）。
    _apply_pipe_segments(seg_vars, None)

    prev: dict[int, int] | None = None
    last_good: dict[int, int] | None = None  # 最近一次可行的 z 固定段选择
    result: Any = None
    t_fp = time.perf_counter()
    for i in range(_PIPE_FIXED_POINT_MAX_ITER):
        t_iter = time.perf_counter()
        _apply_pipe_segments(seg_vars, prev)
        try:
            with profiling.timed(f"solve.lp.{i}"):
                result = solver.solve(
                    model, timelimit=solver_timeout_s, load_solutions=False
                )
        except Exception:
            return None
        tc = str(result.solver.termination_condition)
        logger.info(
            "pipe-cost fixed-point iter %d/%d: %s in %.1fs (total %.1fs)",
            i + 1, _PIPE_FIXED_POINT_MAX_ITER, tc,
            time.perf_counter() - t_iter, time.perf_counter() - t_fp,
        )
        if tc not in _OPTIMAL_TCS:
            # M1 回退链（见 docstring）：z 固定后 infeasible/timeout——
            # 先高一档重试，仍失败回退最近可行段，兜底松弛重解。
            if prev is None:
                return result  # 松弛迭代即失败——模型层面不可行/超时
            max_seg = len(next(iter(seg_vars.values()))) - 1
            raised = {p: min(s + 1, max_seg) for p, s in prev.items()}
            with profiling.timed(f"solve.lp.{i}.retry"):
                result = _solve_with_segments(
                    model, solver, solver_timeout_s, seg_vars, raised
                )
            if result is None:
                return None
            if str(result.solver.termination_condition) in _OPTIMAL_TCS:
                try:
                    model.solutions.load_from(result)
                except Exception:
                    return None
                return result  # 高一档重试成功——按放宽段收尾
            if last_good is not None:
                with profiling.timed(f"solve.lp.{i}.fallback"):
                    result = _solve_with_segments(
                        model, solver, solver_timeout_s, seg_vars, last_good
                    )
                if result is None:
                    return None
                if str(result.solver.termination_condition) in _OPTIMAL_TCS:
                    try:
                        model.solutions.load_from(result)
                    except Exception:
                        return None
                    return result  # 回退最近可行段成功
            # 兜底：松弛重解（z 连续）——模型实际可行，绝不误报 infeasible
            _apply_pipe_segments(seg_vars, None)
            try:
                with profiling.timed(f"solve.lp.{i}.relax"):
                    result = solver.solve(
                        model, timelimit=solver_timeout_s, load_solutions=False
                    )
            except Exception:
                return None
            if str(result.solver.termination_condition) in _OPTIMAL_TCS:
                try:
                    model.solutions.load_from(result)
                except Exception:
                    return None
            return result
        try:
            model.solutions.load_from(result)
        except Exception:
            return None

        # 定径：每管峰值流 → 段
        cur: dict[int, int] = {}
        for p in seg_vars:
            pwl_c, _pump_pwl = model._pipe_sos2_table[p]
            peak = pyo.value(model.w_p[p])
            cur[p] = _pipe_segment_for_peak(pwl_c.breakpoints, peak)
        if prev is not None and cur == prev:
            logger.info(
                "pipe-cost fixed point converged in %d iterations (%.1fs)",
                i + 1, time.perf_counter() - t_fp,
            )
            break  # 段选择稳定——收敛
        if prev is not None:
            last_good = dict(prev)
        prev = cur

    # 循环结束时 result 必来自 z 固定（积分）的求解：it=0 为松弛（prev=None
    # 不可能 break），it≥1 均按上轮段固定。解始终可行且管成本精确。
    return result


def _solve_with_segments(
    model: pyo.ConcreteModel,
    solver: pyo.SolverFactory,
    solver_timeout_s: int,
    seg_vars: dict[int, pyo.Var],
    segments: dict[int, int],
) -> Any | None:
    """按指定段选择固定 z 前缀并求解；异常返回 None。"""
    _apply_pipe_segments(seg_vars, segments)
    try:
        return solver.solve(
            model, timelimit=solver_timeout_s, load_solutions=False
        )
    except Exception:
        return None


@profiling.profile("solve.total")
def solve(
    model: pyo.ConcreteModel,
    objective: str = "cost",
    solver_timeout_s: int = 600,
    cost_regularization: float = 0.0,
    solver_method: str = "ipm",
    threads: int | None = None,
    *,
    _skip_objective: bool = False,
) -> SolveResult:
    """Solve a Pyomo ConcreteModel with HiGHS.

    Parameters
    ----------
    model : ConcreteModel
        Pre-built model (objective may or may not be set).
    objective : str
        "cost" -> build_cost_objective; "emission" -> build_emission_objective.
        Ignored when ``_skip_objective=True`` (model already has objective).
    solver_timeout_s : int
        HiGHS time limit.
    cost_regularization : float
        For the emission objective only: add ``k * cost_expr`` to the
        minimised emission expression (lexicographic tie-break).  The pure
        emission objective has no CAPEX term, so capacity variables stay
        unbounded and keep their 1e9 default — regularising picks the
        cheapest capacity among emission-optimal dispatches.
    solver_method : str
        HiGHS ``solver`` option: "ipm" (default — investment/operation 大 LP
        快 5-10 倍) or "simplex" (MPC 每步小 LP——IPM 下 0.502-0.566s 贴线
        0.5s 指标，simplex 0.484s 更快且留余量). 直接传给 HiGHS，非法值由
        求解器报错，本函数不校验。
    threads : int or None
        HiGHS threads；None 用 _IPM_THREADS（默认 8）。profiling runner 覆盖用。
    _skip_objective : bool
        If True, skip ``build_cost_objective`` / ``build_emission_objective``
        and use the model's existing objective as-is.  Used by BCD subproblem
        solvers (coupling.py) where the objective is already constructed
        by ``_build_city_objective`` / ``_build_zone_objective`` etc.

    Notes
    -----
    含管径 SOS2 组件（``_pipe_cost`` 工厂）的模型走**定径不动点（SLP）**
    求解路径（``_solve_pipe_cost_fixed_point``）——精确 SOS2 MIP 在 HiGHS
    上不可行（appsi_highs 不支持 pyo.SOSConstraint；二进制等价 B&B 100s
    仍滞留根节点），不动点 2-3 轮 LP 收敛，解可行且管成本精确（本地最优，
    见该函数 docstring 与 constraints/_pipe_cost.py docstring §6）。

    Returns
    -------
    SolveResult
    """
    global _GLOBAL_SCHEDULER_INITIALIZED
    from thermanexus.optimization.objectives import (
        build_cost_objective,
        build_emission_objective,
    )

    cfg = getattr(model, "_config", None)

    if not _skip_objective:
        if objective == "cost":
            with profiling.timed("build.objective"):
                build_cost_objective(model, cfg)
        elif objective == "emission":
            with profiling.timed("build.objective"):
                build_emission_objective(model, cfg)
            if cost_regularization > 0.0 and hasattr(model, "cost_expr"):
                # Replace the pure emission objective with the regularised form.
                # The reported emission stays correct: callers read the
                # emission_expr after solving, not the objective.
                with contextlib.suppress(Exception):
                    model.del_component("objective")
                model.objective = pyo.Objective(
                    expr=model.emission_expr + cost_regularization * model.cost_expr,
                    sense=pyo.minimize,
                )
        else:
            raise ValueError(f"Unknown objective: {objective!r}")

    solver = pyo.SolverFactory("appsi_highs")
    # HiGHS 默认 dual simplex 对投资 LP 家族退化病态（容量默认 1e9 + SOS2
    # 造价表 1e8 → 矩阵范围 ~2e10，~27k 持续不可行性循环，xian 单次 LP
    # >15min）。IPM（内点法）收敛快（xian iter0 ~130s kOptimal）且 HiGHS
    # 在 IPM 后自动 simplex cleanup 得基解（dual 提取不受影响）；目标值与
    # simplex 一致（脚本层实证 xian 428.61 亿 / virtual-small 13.02 亿）。
    # MPC 每步小 LP 例外——IPM 下 0.502-0.566s 贴线 0.5s 指标，simplex
    # 0.484s 更快且留余量，control/mpc.py 调用处显式传 solver_method="simplex"。
    if not _GLOBAL_SCHEDULER_INITIALIZED:
        # HiGHS 全局调度器在进程内首个 run 时按该次求解的 threads 选项定
        # 尺寸，此后 threads 值不同的显式设置会硬报错（实测 9ms 假超时，
        # kUnknown → status="timeout"）。首次 solve 前重置，让调度器按本
        # 函数统一的 threads=8 初始化——否则 warmstart/forge 等不设 threads
        # 的先行求解会把调度器钉在 128，后续 IPM 全部假超时（2026-08-11
        # MPC 制冷段合入后 step() simplex 先于重建 IPM 的流程暴露）。
        highspy.Highs().resetGlobalScheduler(False)
        _GLOBAL_SCHEDULER_INITIALIZED = True
    solver.options["solver"] = solver_method
    # 两种方法统一设置 threads：进程内调度器尺寸一致性是硬约束（见上）；
    # simplex 设 threads=8 实测不劣反快（MPC 48h LP median 7.7ms vs 不设
    # 9.6ms，2026-08-11 实测——旧"单线程更快"注记过时）。IPM 多核加速
    # （54/100-zone 大规模城市 LP：单线程 60k+ 变量 ~54min+，threads=8
    # 实测 3-5x）。
    solver.options["threads"] = _IPM_THREADS if threads is None else threads
    # dual IMPORT Suffix 必须在求解器运行前挂载——appsi 在解回写时按
    # `model.dual` 是否存在决定是否写对偶（pyomo 6.10.1 appsi/base.py
    # load_solutions 分支），后挂的 suffix 拿不到 HiGHS 对偶值（全库
    # duals.json 实证 min=max=0，2026-08-16 修复）。hasattr 守卫：
    # _base_model 或调用方未来可能预挂，不重复创建/不覆盖。此位置同时
    # 覆盖定径不动点（_solve_pipe_cost_fixed_point 内部多次 solve）与
    # 直接 solve 两条路径；多次调用 solve() 时 suffix 保持挂载。
    if not hasattr(model, "dual"):
        model.dual = pyo.Suffix(direction=pyo.Suffix.IMPORT)
    t0 = time.perf_counter()

    result: Any
    local_optimum = False  # P2-3：定径不动点（SLP）路径 → 本地最优信号
    try:
        if _has_pipe_cost_sos2(model):
            # 定径不动点（SLP）求解路径——精确 SOS2 MIP 在 HiGHS 上不可行
            # （2026-08-06 实测：virtual-small 投资模型 100s 仍滞留根节点，
            # 根松弛 LP ~26s + 13.6% 结构 gap（口径见
            # _solve_pipe_cost_fixed_point docstring）——凹成本端点弦无法
            # 切割，B&B 无望）。不动点：松弛 LP 定径 → 固定管径段 → 再优化，
            # 收敛后解可行且管成本精确（见 constraints/_pipe_cost.py docstring §6）。
            # M2（2026-08-06 审阅）：emission 目标下管成本不在目标——段选择
            # 仅保证 z 积分可行性（定径对目标无语义，pareto 遍历时属预期噪声）；
            # 返回结果统一带 is_local_optimum 信号（P2-3）。
            result = _solve_pipe_cost_fixed_point(model, solver, solver_timeout_s)
            if result is None:
                return SolveResult(
                    status="error",
                    solver_time_s=time.perf_counter() - t0,
                    termination_condition="pipe-cost fixed point failed",
                )
            loaded = True  # 不动点路径已 load_solutions
            local_optimum = True
        else:
            # load_solutions=False: HiGHS 在 infeasible 时默认尝试载入不存在的
            # 解并抛异常——改为手动载入，让 infeasible/timeout 走各自分支
            # （否则 infeasible 永远落在 status="error"）。
            result = solver.solve(model, timelimit=solver_timeout_s, load_solutions=False)
            loaded = False
    except Exception as exc:
        return SolveResult(
            status="error",
            solver_time_s=time.perf_counter() - t0,
            termination_condition=str(exc),
        )

    elapsed = time.perf_counter() - t0
    tc = str(result.solver.termination_condition)
    try:
        n_vars = model.statistics.number_of_variables
        n_cons = model.statistics.number_of_constraints
    except Exception:
        n_vars, n_cons = -1, -1
    logger.info(
        "LP solve (%s, %s): %s in %.1fs (%d vars, %d constraints)",
        objective, solver_method, tc, elapsed, n_vars, n_cons,
    )

    # Optimal
    if tc in ("optimal", "globallyOptimal", "locallyOptimal"):
        try:
            if not loaded:
                model.solutions.load_from(result)
        except Exception as exc:
            return SolveResult(
                status="error",
                solver_time_s=elapsed,
                termination_condition=str(exc),
            )
        obj_val = pyo.value(model.objective)
        duals = {}
        try:
            if not hasattr(model, "dual"):
                model.dual = pyo.Suffix(direction=pyo.Suffix.IMPORT)
            for c in model.component_objects(pyo.Constraint, active=True):
                for idx in c:
                    dual_val = model.dual.get(c[idx])
                    if dual_val is not None:
                        duals[f"{c.name}[{idx}]"] = dual_val
        except Exception:
            pass
        # S1 T5（P2-19）：P_new 管径 CAPEX / 泵耗年成本单列——PWL 精确值
        # （非松弛），无造价表时为 None
        pipe_capex, pump_cost = _pipe_cost_columns(model)
        # S10 T1：未年化 CAPEX / 分年 OPEX 现金流字段（IRR/NPV 数据源）——
        # 无 x_new（运行 LP/MPC）或缺目录 → None（与 pipe_capex 同回退语义）
        fc = _finance_columns(model, cfg, obj_val, pipe_capex)
        capex_buckets = [
            v for v in (
                fc.capex_source_CNY if fc else None,
                fc.capex_pipe_CNY if fc else None,
                fc.capex_storage_CNY if fc else None,
            ) if v is not None
        ]
        return SolveResult(
            status="optimal",
            objective=float(obj_val) if obj_val is not None else None,
            solver_time_s=elapsed,
            dual_values=duals if duals else None,
            termination_condition=tc,
            is_local_optimum=local_optimum,
            pipe_capex_CNY=pipe_capex,
            pump_cost_CNY=pump_cost,
            capex_source_CNY=fc.capex_source_CNY if fc else None,
            capex_pipe_CNY=fc.capex_pipe_CNY if fc else None,
            capex_storage_CNY=fc.capex_storage_CNY if fc else None,
            capex_CNY=sum(capex_buckets) if capex_buckets else None,
            opex_annual_CNY=fc.opex_annual_CNY if fc else None,
            crf_source=fc.crf_source if fc else None,
            crf_pipe=fc.crf_pipe if fc else None,
            crf_storage=fc.crf_storage if fc else None,
        )

    # Infeasible
    if tc == "infeasible":
        return SolveResult(
            status="infeasible",
            solver_time_s=elapsed,
            slack_report=_collect_infeasible_slacks(model),
            termination_condition=tc,
        )

    # Timeout
    return SolveResult(
        status="timeout",
        objective=pyo.value(model.objective, exception=False),
        solver_time_s=elapsed,
        slack_report=slacks if (slacks := _collect_infeasible_slacks(model)) else None,
        termination_condition=tc,
    )


@dataclass
class DispatchResult:
    """Extracted dispatch and capacity data from a solved Pyomo model.

    Zero Pyomo dependency — all dirty work done by ``extract_dispatch()``,
    consumers (analysis/, api/) receive clean typed data.
    """

    capacities: dict[str, dict[str, float]]
    """source_id → zone_id → installed capacity [MW]."""

    dispatch: dict[str, dict[str, list[float]]]
    """source_id → zone_id → [MW] per timestep."""

    storage_capacities: dict[str, dict[str, float]]
    """storage_id → zone_id → installed capacity [MWh]."""

    storage_soc: dict[str, dict[str, list[float]]]
    """storage_id → zone_id → [MWh] per timestep."""


def extract_energy_flow(
    model: pyo.ConcreteModel,
    config: Any | None = None,
) -> dict[str, Any]:
    """提取供热季总能量（MWh）——S11 energy_flow 数据契约的模型侧输入。

    对求解后模型逐时求和（LP 域 MW × 1h = MWh），返回 dict 与
    ``analysis.energy_flow.EnergyFlowInput`` kwargs 对齐（调用方直接
    ``EnergyFlowInput(**extract_energy_flow(m, config))``）：

    - ``source_output_mwh``：{source: {zone: MWh}}——Σ_t x_out[t,i,z]。
    - ``demand_mwh``：{zone: MWh}——Σ_t demand[t,z]（需求参数）。
    - ``building_dynamics_mwh``：{zone: MWh}——C7 建筑热动态修正净和
      （UA·(T−Tset) + C·(T[t+1]−T[t])，(t+1)∈T 门控与 C2 一致）；
      无 x_T_indoor（投资 LP/无舒适约束）→ 缺省（调用方按空处理）。
    - ``pipe_flow_mwh``：{pipe: {"plus", "minus", "pump_elec"}}——正/反向流
      季节总合 + 泵耗电（``pipe_pump_coefs_mw_per_mw`` 闭式系数 × 流）。
    - ``pipe_from_zone`` / ``pipe_to_zone`` / ``pipe_loss_mwh``（loss_p × |T|）。
    - ``substation_loss_factor``：{zone: sl}（无换热站 → 缺省）。
    - ``storage_charge_mwh`` / ``storage_discharge_mwh``。

    P 空（单 zone）→ 管网键缺省（aggregate 按空处理）；S 空 → 储键缺省。
    数值缺失（未加载解/变量未初始化）按 0 处理（``pyo.value exception=False``）。

    Parameters
    ----------
    model : ConcreteModel
        已求解（optimal）的模型（运行 LP 含全时序；投资 LP 为典型日）。
    config : Any or None
        场景配置——泵耗闭式系数与换热站损因子需要；None 时跳过泵耗
        （与 objectives 同回退语义）。

    Returns
    -------
    dict[str, Any]
        ``EnergyFlowInput`` kwargs 形状的扁平 dict（全部 MWh）。
    """
    n_t = len(list(model.T))
    z_ids = [str(z) for z in model.Z]
    i_ids = [str(i) for i in model.I]

    # -- 源出力 ----------------------------------------------------------
    source_output_mwh: dict[str, dict[str, float]] = {}
    for i_str, i in zip(i_ids, model.I, strict=True):
        zone_mwh: dict[str, float] = {}
        for z_str, z in zip(z_ids, model.Z, strict=True):
            total = sum(
                float(pyo.value(model.x_out[t, i, z], exception=False) or 0.0)
                for t in model.T
            )
            if total > 1e-6:
                zone_mwh[z_str] = total
        source_output_mwh[i_str] = zone_mwh

    # -- 需求（参数总合）+ 建筑热动态修正（C7） --------------------------
    demand_mwh: dict[str, float] = {}
    for z_str, z in zip(z_ids, model.Z, strict=True):
        demand_mwh[z_str] = sum(
            float(pyo.value(model.demand[t, z], exception=False) or 0.0)
            for t in model.T
        )
    building_dynamics_mwh: dict[str, float] | None = None
    if hasattr(model, "x_T_indoor"):
        building_dynamics_mwh = {}
        for z_str, z in zip(z_ids, model.Z, strict=True):
            ua = float(pyo.value(model.building_UA_MW_per_K[z], exception=False) or 0.0)
            cap = float(
                pyo.value(model.building_C_MW_per_K_per_h[z], exception=False) or 0.0
            )
            tset = float(pyo.value(model.T_setpoint_z[z], exception=False) or 0.0)
            correction = 0.0
            for t in model.T:
                t_int = int(t)
                t_now = float(
                    pyo.value(model.x_T_indoor[t, z], exception=False) or 0.0
                )
                correction += ua * (t_now - tset)
                if (t_int + 1) in model.T:
                    t_next = float(
                        pyo.value(
                            model.x_T_indoor[t_int + 1, z], exception=False
                        ) or 0.0
                    )
                    correction += cap * (t_next - t_now)
            if abs(correction) > 1e-6:
                building_dynamics_mwh[z_str] = correction

    # -- 管网（P 空 → 跳过）---------------------------------------------
    pipe_flow_mwh: dict[str, dict[str, float]] | None = None
    pipe_from_zone: dict[str, str] | None = None
    pipe_to_zone: dict[str, str] | None = None
    pipe_loss_mwh: dict[str, float] | None = None
    substation_loss_factor: dict[str, float] | None = None
    if len(model.P) > 0:
        pipe_flow_mwh = {}
        pipe_from_zone = {}
        pipe_to_zone = {}
        pipe_loss_mwh = {}
        # 泵耗闭式系数（P0-2/P2-16 作用域：运行 LP 全管）——config 缺失时跳过
        from thermanexus.optimization.constraints._pipe_cost import (
            pipe_pump_coefs_mw_per_mw,
        )

        pump_coefs = pipe_pump_coefs_mw_per_mw(model, config)
        for p in model.P:
            p_key = str(p)
            plus = sum(
                float(pyo.value(model.q_plus[t, p], exception=False) or 0.0)
                for t in model.T
            )
            minus = sum(
                float(pyo.value(model.q_minus[t, p], exception=False) or 0.0)
                for t in model.T
            )
            coef = pump_coefs.get(p) if pump_coefs is not None else None
            pipe_flow_mwh[p_key] = {
                "plus": plus,
                "minus": minus,
                "pump_elec": (coef * (plus + minus) if coef is not None else 0.0),
            }
            pipe_def = model._pipe_defs[p]
            pipe_from_zone[p_key] = pipe_def.from_zone
            pipe_to_zone[p_key] = pipe_def.to_zone
            loss = float(pyo.value(model.pipe_loss[p], exception=False) or 0.0)
            pipe_loss_mwh[p_key] = loss * n_t
        if hasattr(model, "_substation_loss"):
            substation_loss_factor = {
                str(z): float(
                    pyo.value(model._substation_loss[z], exception=False) or 0.0
                )
                for z in model.Z
            }

    # -- 储热 ------------------------------------------------------------
    storage_charge_mwh: dict[str, dict[str, float]] | None = None
    storage_discharge_mwh: dict[str, dict[str, float]] | None = None
    if len(model.S) > 0:
        storage_charge_mwh = {}
        storage_discharge_mwh = {}
        for s_str, s in zip((str(s) for s in model.S), model.S, strict=True):
            chg_z: dict[str, float] = {}
            dis_z: dict[str, float] = {}
            for z_str, z in zip(z_ids, model.Z, strict=True):
                chg = sum(
                    float(pyo.value(model.x_charge[t, s, z], exception=False) or 0.0)
                    for t in model.T
                )
                dis = sum(
                    float(
                        pyo.value(model.x_discharge[t, s, z], exception=False) or 0.0
                    )
                    for t in model.T
                )
                if chg > 1e-6:
                    chg_z[z_str] = chg
                if dis > 1e-6:
                    dis_z[z_str] = dis
            storage_charge_mwh[s_str] = chg_z
            storage_discharge_mwh[s_str] = dis_z

    result: dict[str, Any] = {
        "source_output_mwh": source_output_mwh,
        "demand_mwh": demand_mwh,
        "pipe_flow_mwh": pipe_flow_mwh,
        "pipe_from_zone": pipe_from_zone,
        "pipe_to_zone": pipe_to_zone,
        "pipe_loss_mwh": pipe_loss_mwh,
        "substation_loss_factor": substation_loss_factor,
        "storage_charge_mwh": storage_charge_mwh,
        "storage_discharge_mwh": storage_discharge_mwh,
    }
    if building_dynamics_mwh is not None:
        result["building_dynamics_mwh"] = building_dynamics_mwh
    return result


def extract_dispatch(model: pyo.ConcreteModel) -> DispatchResult:
    """Extract dispatch, capacity, and SOC data from a solved Pyomo model.

    Reads ``x_new`` (investment), ``x_out`` (dispatch), ``x_soc`` (storage)
    Pyomo Vars and converts to plain dicts + lists.  Values below 1e-6 are
    considered zero and omitted to keep output compact.

    Parameters
    ----------
    model : ConcreteModel
        Solved Pyomo model with ``I``, ``Z``, ``S``, ``T`` Sets and
        ``x_new``, ``x_out``, ``x_soc`` Vars.

    Returns
    -------
    DispatchResult
        Clean typed data ready for analysis/ and api/.
    """
    has_investment = hasattr(model, "x_new") and model.x_new is not None
    has_storage = hasattr(model, "x_soc") and model.x_soc is not None

    zone_list: list[str] = [str(z) for z in model.Z]
    source_list: list[str] = [str(i) for i in model.I]
    storage_list: list[str] = [str(s) for s in model.S] if has_storage else []

    # --- Capacities ---
    capacities: dict[str, dict[str, float]] = {}
    for i_str, i in zip(source_list, model.I, strict=True):
        zone_vals: dict[str, float] = {}
        for z_str, z in zip(zone_list, model.Z, strict=True):
            if has_investment:
                val = pyo.value(model.x_new[i, z])
            else:
                val = pyo.value(model.x_capacity[i, z]) if hasattr(model, "x_capacity") else 0.0
            if val is not None and float(val) > 1e-6:
                zone_vals[z_str] = float(val)
        if zone_vals:
            capacities[i_str] = zone_vals

    # --- Dispatch ---
    dispatch: dict[str, dict[str, list[float]]] = {}
    for i_str, i in zip(source_list, model.I, strict=True):
        src_disp: dict[str, list[float]] = {}
        for z_str, z in zip(zone_list, model.Z, strict=True):
            ts_vals = []
            for t in model.T:
                val = pyo.value(model.x_out[t, i, z])
                ts_vals.append(float(val) if val is not None else 0.0)
            if any(abs(v) > 1e-6 for v in ts_vals):
                src_disp[z_str] = ts_vals
        if src_disp:
            dispatch[i_str] = src_disp

    # --- Storage SOC ---
    storage_capacities: dict[str, dict[str, float]] = {}
    storage_soc: dict[str, dict[str, list[float]]] = {}
    if has_storage:
        for s_str, s in zip(storage_list, model.S, strict=True):
            soc_zone: dict[str, list[float]] = {}
            for z_str, z in zip(zone_list, model.Z, strict=True):
                ts_vals = []
                for t in model.T:
                    val = pyo.value(model.x_soc[t, s, z])
                    ts_vals.append(float(val) if val is not None else 0.0)
                if any(abs(v) > 1e-6 for v in ts_vals):
                    soc_zone[z_str] = ts_vals
            if soc_zone:
                storage_soc[s_str] = soc_zone

        # Estimate storage capacities from the investment decision variable
        # (x_new_storage, S6 T2) or the legacy x_soc_max alias.
        if hasattr(model, "x_new_storage"):
            for s_str, s in zip(storage_list, model.S, strict=True):
                sc_zone: dict[str, float] = {}
                for z_str, z in zip(zone_list, model.Z, strict=True):
                    val = pyo.value(model.x_new_storage[s, z], exception=False)
                    if val is not None and float(val) > 1e-6:
                        sc_zone[z_str] = float(val)
                if sc_zone:
                    storage_capacities[s_str] = sc_zone
        elif hasattr(model, "x_soc_max"):
            for s_str, s in zip(storage_list, model.S, strict=True):
                sc_zone = {}
                for z_str, z in zip(zone_list, model.Z, strict=True):
                    val = pyo.value(model.x_soc_max[s, z])
                    if val is not None and float(val) > 1e-6:
                        sc_zone[z_str] = float(val)
                if sc_zone:
                    storage_capacities[s_str] = sc_zone

    return DispatchResult(
        capacities=capacities,
        dispatch=dispatch,
        storage_capacities=storage_capacities,
        storage_soc=storage_soc,
    )


def clamp_degenerate_capacities(
    capacities: dict[str, dict[str, float]],
    dispatch: dict[str, dict[str, list[float]]],
) -> dict[str, dict[str, float]]:
    """Clamp degenerate investment capacities to their effective (peak) value.

    When ``techno_economic`` is absent from the scenario, the investment LP
    has no CAPEX term — ``x_new`` carries no cost and the simplex solver
    lands at the default upper bound (1e9 MW).  Such values are meaningless
    for reporting.  This helper replaces them with ``max_t(x_out)``: the peak
    dispatch actually required of that source-zone, i.e. the minimum feasible
    capacity.  Non-degenerate entries (where CAPEX pins ``x_new`` to a finite
    value) are left untouched.

    Only affects reporting; the operation LP should consume the *raw*
    ``extract_dispatch().capacities`` (where 1e9 ≈ unconstrained).

    Parameters
    ----------
    capacities : dict[str, dict[str, float]]
        ``{source: {zone: MW}}`` from ``extract_dispatch().capacities``.
    dispatch : dict[str, dict[str, list[float]]]
        ``{source: {zone: [MW]}}`` from ``extract_dispatch().dispatch``.

    Returns
    -------
    dict[str, dict[str, float]]
        Capacities with degenerate (1e9) entries clamped to ``max_t(x_out)``.
    """
    clamped: dict[str, dict[str, float]] = {}
    for src, zone_map in capacities.items():
        clamped[src] = {}
        for z, cap in zone_map.items():
            # Degeneracy test: capacity at the default upper bound (1e9) while
            # the actual dispatch is orders of magnitude smaller.
            if cap > 1e8 and src in dispatch and z in dispatch[src]:
                peak = max(dispatch[src][z]) if dispatch[src][z] else 0.0
                clamped[src][z] = peak if peak > 0.0 else cap
            else:
                clamped[src][z] = cap
    return clamped
