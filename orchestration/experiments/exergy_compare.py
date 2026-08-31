"""P1-4 — C14 温度梯级级联开关 + 品位分层 exergy 记账对比。

开关口径（spec §7 工作项 2）：C14 门控在 ModelInput 注入（管线恒按
``high_temp_demand_fraction`` 注入 demand_high/low_grade，pipeline.py），
无法经数据切换——开关 = 重建过滤 ``cascade`` 的约束列表再组装模型
（投资/运行两侧封装为 ``_build_investment_variant`` / ``_build_operation_variant``）。

exergy 记账（spec §7 工作项 1）：``analysis/exergy.py`` 只有消费者函数，
全库无生产者——本脚本自行构建品位分层输入输出记账：卡诺因子
η_c = 1 − T_dead/T（死态 = 逐时室外温度），品位门槛与 C14 同源
（高 ≥ 90°C / 低 ≤ 60°C）。消费 ``exergy_efficiency_by_grade`` /
``high_grade_utilization`` 对齐分析层接口。

品位分配追踪（2026-08-16 exergy 记账升级——让级联约束的分配价值显形）：
总记账只数"源总量 × 卡诺因子"与"需求品位 × 卡诺因子"，不追踪哪个源供
哪个品位需求——C14 只改分配不改总量 → eta_ex 无差异。升级：从 op 模型
直接读 ``x_high_grade``（C14 注入的分配变量，仅 cascade-ON 模型存在）+
跨区进口毛流量（q⁺/q⁻，cascade 口径）+ C6 供水温度可行域（供暖曲线
t_req + 分区温降），纯函数 ``grade_matching_metrics`` /
``c6_forced_high_grade_share`` 产出：

- 高品位覆盖率（高品位源供高温需求 / 总高温需求，其余由进口按设计供水
  温度补齐）；级联利用率（高品位源出力中用于高温需求的比例）；余热
  （x_out − x_high_grade）对低温缺口（demand_low − 中低品位源出力 − 进口）
  的利用率；中低品位源误供高温需求量（ON 由约束结构保证为 0）。
- 源→需求对 exergy 流（高→高 / 高→低 / 中低→低，三段之和 = 输入总
  exergy）——"能质匹配"的 exergy 口径。
- OFF 侧无分配变量：覆盖率/级联利用率不可观测 → 最优情形上限 + 硬下界
  （误配下界 = 高品位出力+进口仍填不满的高温需求）；C6 可行域单独强制
  的高品位下限为 OFF 侧"自然优先"基线。

指标：开/关 投资成本增量（cost_on − cost_off）、eta_ex（总 + 分品位，
开/关各算）、高品位出力占比（开/关）、grade_matching 品位分配子块。

三种口径（2026-08-16 增补同解对照）::

- 混合口径（现状保留）：开/关各用自己的投资解容量（inv-on→op-on、
  inv-off→op-off）——cost_inc_pct 混杂容量差异；eta_ex 曾反直觉
  （north 0.6974 on < 0.7531 off）。
- 同解对照（``same_solution`` 块）：同一 cascade-ON 投资解（生产口径，
  含峰值日下限）→ 运行侧 ON/OFF 两个 op LP，容量/储能/管径/initial_soc
  完全一致——输出侧（品位需求 × 卡诺因子）相同，eta_ex 差异纯来自输入
  侧（源出力 × 卡诺因子），隔离运行侧级联约束的纯效应。

用法::

    uv run python -m orchestration.experiments.exergy_compare --scenario virtual-south-001 --k 12

输出: ``data/derived/experiments/exergy_{scenario_id}/result.json`` +
``meta.json``。
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import subprocess
import time
from pathlib import Path
from typing import Any

import numpy as np
import pyomo.environ as pyo

from contracts import Config, ModelInput
from contracts.scenario import HeatingCurve
from orchestration.core.planning import _extract_investment_outputs
from thermanexus.analysis.exergy import (
    exergy_efficiency_by_grade,
    high_grade_utilization,
)
from thermanexus.data.pipeline import (
    assemble_model_input,
    run_scenario_pipeline,
)
from thermanexus.optimization._base_model import _build_base_model
from thermanexus.optimization.constraints import (
    INVESTMENT_CONSTRAINTS,
    OPERATION_CONSTRAINTS,
)
from thermanexus.optimization.investment import (
    _attach_peak_flow_floor,
    add_investment_variables,
)
from thermanexus.optimization.operation import fix_capacities, fix_storage
from thermanexus.optimization.solver import (
    extract_dispatch,
    invested_pipe_diameters_mm,
    solve,
)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]

_DERIVED = _PROJECT_ROOT / "data" / "derived"
_K = 12
_INV_TIMEOUT_S = 1800
_OP_TIMEOUT_S = 7200
_KELVIN = 273.15
_T_HIGH_DEMAND = 90.0   # C14 高品位门槛（≥90°C）
_T_LOW_DEMAND = 60.0    # C14 低温需求上限（≤60°C）


def exergy_accounting(
    supply_by_source: dict[str, list[float]],
    source_t_max: dict[str, float],
    demand_high: list[float],
    demand_low: list[float],
    t_ambient: list[float],
    *,
    t_high_demand: float = _T_HIGH_DEMAND,
    t_low_demand: float = _T_LOW_DEMAND,
    high_threshold: float = _T_HIGH_DEMAND,
) -> dict[str, Any]:
    """品位分层 exergy 记账（输入 = 源出力 × 卡诺因子；输出 = 需求品位 × 卡诺因子）。

    死态温度 = 逐时室外温度（T_out）；品位门槛与 C14 同源。返回 dict 含
    ``exergy_input_by_tech`` / ``exergy_input_total_mwh`` /
    ``exergy_output_{high,low,total}_mwh`` / ``eta_ex`` / ``by_grade``
    （analysis.exergy 消费者接口对齐）/ ``high_grade_share``（高品位源
    能量占比，high_grade_utilization 口径）。
    """
    t_amb_k = [_KELVIN + float(t) for t in t_ambient]
    input_by_tech: dict[str, float] = {}
    high_grade_ids: list[str] = []
    for src, series in supply_by_source.items():
        t_src = _KELVIN + float(source_t_max.get(src, t_high_demand))
        input_by_tech[src] = sum(
            mw * (1.0 - ta / t_src) for mw, ta in zip(series, t_amb_k, strict=True)
        )
        if float(source_t_max.get(src, 0.0)) >= high_threshold:
            high_grade_ids.append(src)
    output_high = sum(
        d * (1.0 - ta / (_KELVIN + t_high_demand))
        for d, ta in zip(demand_high, t_amb_k, strict=True)
    )
    output_low = sum(
        d * (1.0 - ta / (_KELVIN + t_low_demand))
        for d, ta in zip(demand_low, t_amb_k, strict=True)
    )
    input_total = sum(input_by_tech.values())
    output_total = output_high + output_low
    exergy_input_high = sum(
        v for src, v in input_by_tech.items() if src in high_grade_ids
    )
    exergy_input_low = input_total - exergy_input_high
    return {
        "exergy_input_by_tech": input_by_tech,
        "exergy_input_total_mwh": input_total,
        "exergy_output_high_mwh": output_high,
        "exergy_output_low_mwh": output_low,
        "exergy_output_total_mwh": output_total,
        "eta_ex": output_total / input_total if input_total > 0 else 0.0,
        "by_grade": exergy_efficiency_by_grade({
            "exergy_input_high": exergy_input_high,
            "exergy_input_medium": 0.0,
            "exergy_input_low": exergy_input_low,
            "exergy_output_high": output_high,
            "exergy_output_medium": 0.0,
            "exergy_output_low": output_low,
        }),
        "high_grade_share": high_grade_utilization(
            supply_by_source, high_grade_ids
        ),
    }


def _clamp01(x: float) -> float:
    """夹逼到 [0, 1]（比率防浮点越界）。"""
    return min(1.0, max(0.0, x))


def grade_matching_metrics(
    *,
    supply_by_source: dict[str, list[float]],
    source_t_max: dict[str, float],
    demand_high: list[float],
    demand_low: list[float],
    t_ambient: list[float],
    transfers_in_mwh: float,
    x_high_grade_total: float | None = None,
    x_high_grade_by_source: dict[str, list[float]] | None = None,
    high_threshold: float = _T_HIGH_DEMAND,
) -> dict[str, Any]:
    """品位分配追踪（源→需求）——exergy 记账升级的核心纯函数。

    总记账（``exergy_accounting``）只数"源总量 × 卡诺因子"与"需求品位 ×
    卡诺因子"，不追踪分配——C14 只改分配不改总量 → eta_ex 无差异。本函数
    消费分配数据（C14 注入的 ``x_high_grade``，仅 cascade-ON 模型存在；
    OFF 侧无此变量 → ``x_high_grade_total=None`` 走不可观测分支）产出：

    - ``high_grade_coverage``：高品位源供高温需求 / 总高温需求（其余由
      跨区管网进口按设计供水温度补齐——进口品位达标，非误配）；
    - ``cascade_utilization``：高品位源出力中用于高温需求的比例
      （"100 度能用一次"的第一级）；
    - ``residual_mwh`` / ``residual_utilization``：高品位余热
      （x_out − x_high_grade）及其对低温缺口（demand_low − 中低品位源
      出力 − 进口）的利用率——缺口需余热才能闭合的部分 = 第二级梯级的
      必需价值；缺口为 0 时余热无可对照的第二级用途（利用率 0）；
    - ``mismatch_mwh``：中低品位源误供高温需求量——ON 由约束 (1')
      （高品位分配 + 进口 ≥ 高温需求）结构保证为 0；OFF 给硬下界
      （高品位出力 + 进口仍填不满的高温需求，最优分配下也必然误配）；
    - ``exergy_flow_by_pair``：源→需求对 exergy 流（高→高 / 高→低 /
      中低→低，三段之和 = 输入总 exergy）——"能质匹配"的 exergy 口径，
      与 ``by_grade``（高品位输入含供低温部分，效率被稀释）互补。

    OFF 侧（``x_high_grade_total=None``）：覆盖率/级联利用率/余热利用率
    不可观测 → None + 最优情形上限（``*_cap``）；``mismatch_mwh`` 为下界。
    """
    high_ids = sorted(
        src
        for src, t_max in source_t_max.items()
        if float(t_max) >= high_threshold
    )
    high_output = sum(
        sum(supply_by_source.get(src, [0.0])) for src in high_ids
    )
    medium_low_output = sum(
        sum(series)
        for src, series in supply_by_source.items()
        if src not in high_ids
    )
    demand_high_total = float(sum(demand_high))
    demand_low_total = float(sum(demand_low))
    low_demand_gap = max(0.0, demand_low_total - medium_low_output - transfers_in_mwh)
    out: dict[str, Any] = {
        "high_grade_sources": high_ids,
        "high_grade_output_mwh": round(high_output, 2),
        "medium_low_output_mwh": round(medium_low_output, 2),
        "demand_high_total_mwh": round(demand_high_total, 2),
        "demand_low_total_mwh": round(demand_low_total, 2),
        "transfers_in_mwh": round(transfers_in_mwh, 2),
        "low_demand_gap_mwh": round(low_demand_gap, 2),
    }
    if x_high_grade_total is None:
        out.update({
            "high_grade_coverage": None,
            "high_grade_coverage_cap": round(
                _clamp01(high_output / demand_high_total), 4
            ) if demand_high_total > 0 else None,
            "cascade_utilization": None,
            "cascade_utilization_cap": round(
                _clamp01(demand_high_total / high_output), 4
            ) if high_output > 0 else None,
            "residual_mwh": None,
            "residual_cap_mwh": round(
                max(0.0, high_output - demand_high_total), 2
            ),
            "residual_utilization": None,
            "residual_share_of_low_demand": round(
                _clamp01(
                    max(0.0, high_output - demand_high_total) / demand_low_total
                ), 4
            ) if demand_low_total > 0 else None,
            "mismatch_mwh": round(
                max(0.0, demand_high_total - high_output - transfers_in_mwh), 2
            ),
            "exergy_flow_by_pair": None,
        })
        return out
    served_high = float(x_high_grade_total)
    residual = max(0.0, high_output - served_high)
    out.update({
        "high_grade_coverage": round(
            _clamp01(served_high / demand_high_total), 4
        ) if demand_high_total > 0 else 0.0,
        "cascade_utilization": round(
            _clamp01(served_high / high_output), 4
        ) if high_output > 0 else 0.0,
        "residual_mwh": round(residual, 2),
        "residual_utilization": round(
            _clamp01(low_demand_gap / residual), 4
        ) if residual > 0 else 0.0,
        "residual_share_of_low_demand": round(
            _clamp01(residual / demand_low_total), 4
        ) if demand_low_total > 0 else None,
        # ON：约束 (1') 保证 高品位分配 + 进口 ≥ 高温需求 → 误配恒 0
        "mismatch_mwh": round(
            max(0.0, demand_high_total - served_high - transfers_in_mwh), 2
        ),
        "exergy_flow_by_pair": _exergy_pair_flows(
            supply_by_source, source_t_max,
            x_high_grade_by_source or {}, t_ambient, high_ids,
        ),
    })
    return out


def _exergy_pair_flows(
    supply_by_source: dict[str, list[float]],
    source_t_max: dict[str, float],
    x_high_grade_by_source: dict[str, list[float]],
    t_ambient: list[float],
    high_ids: list[str],
) -> dict[str, float] | None:
    """源→需求对 exergy 流（MWh）：高→高 / 高→低 / 中低→低。

    每个源按自身品位温度取卡诺因子（与 ``exergy_accounting`` 同口径），
    分配量（x_high_grade）乘高品位源的因子计"高→高"，余热计"高→低"，
    中低品位源全量计"中低→低"——三段之和 = 输入总 exergy。
    无高品位源时返回 None（无梯级语义可追踪）。
    """
    if not high_ids:
        return None
    t_amb_k = [_KELVIN + float(t) for t in t_ambient]
    high_to_high = 0.0
    high_to_low = 0.0
    medium_low_to_low = 0.0
    for src, series in supply_by_source.items():
        t_src = _KELVIN + float(source_t_max.get(src, _T_HIGH_DEMAND))
        carnot = [1.0 - ta / t_src for ta in t_amb_k]
        x_hg = x_high_grade_by_source.get(src)
        if src in high_ids:
            # 高品位源缺分配数据 → 视作全余热（高→低），不计入中低品位桶
            x_hg = x_hg if x_hg is not None else [0.0] * len(series)
            high_to_high += sum(
                x * c for x, c in zip(x_hg, carnot, strict=True)
            )
            high_to_low += sum(
                (x_out - x) * c
                for x_out, x, c in zip(series, x_hg, carnot, strict=True)
            )
        else:
            medium_low_to_low += sum(
                x_out * c for x_out, c in zip(series, carnot, strict=True)
            )
    total = high_to_high + high_to_low + medium_low_to_low
    return {
        "high_to_high_mwh": round(high_to_high, 2),
        "high_to_low_mwh": round(high_to_low, 2),
        "medium_low_to_low_mwh": round(medium_low_to_low, 2),
        "high_to_high_share": round(
            high_to_high / total, 4
        ) if total > 0 else 0.0,
    }


def c6_forced_high_grade_share(
    *,
    t_req: list[float],
    medium_low_t_max: list[float],
    demand_high_by_zone: list[list[float]],
    derating_by_zone: list[float] | None = None,
) -> float:
    """C6 供水温度可行域单独强制的覆盖率下限（OFF 侧"自然优先"基线）。

    高品位门槛同上（高 ≥ 90°C）：``(t,z)`` 处中低品位源（t_max < 门槛）
    无一满足 ``t_max >= t_req[t] + derating[z]``（C6 可行域，含 C13 分区
    温降）时，该处高温需求必由高品位源供给——即使无级联约束（OFF）也
    成立。返回被强制的 demand_high 占总 demand_high 的比例（按 zone 需求
    加权，与 op 模型 zone 顺序对齐）。

    若 ON 侧实测覆盖率 ≈ 该下限，说明 C6 可行域已隐含大部分梯级，级联
    约束的增量价值有限（结论须如实表述）。
    """
    derating = derating_by_zone or [0.0] * len(demand_high_by_zone)
    forced = 0.0
    total = 0.0
    for z, demand_z in enumerate(demand_high_by_zone):
        dz = derating[z] if z < len(derating) else 0.0
        for t, d in enumerate(demand_z):
            t_req_zone = t_req[t] + dz
            feasible_medium_low = any(
                t_max >= t_req_zone for t_max in medium_low_t_max
            )
            total += d
            if not feasible_medium_low:
                forced += d
    return round(forced / total, 4) if total > 0 else 0.0


def build_mechanism_note(
    *,
    on: dict[str, Any],
    off: dict[str, Any],
    cost_delta_operation_pct: float | None,
) -> str:
    """Phase C 机制说明（数据驱动）：品位分配追踪的 ON/OFF 对照解读。

    ``on``/``off`` 为两侧 ``grade_matching`` 子块（含 ``c6_forced_coverage``）。
    只陈述可观测事实与硬下界，不做因果断言（结论由报告数据驱动）。
    """
    def _pct(value: float | None) -> str:
        return "n/a" if value is None else f"{value:.1%}"

    pair = on.get("exergy_flow_by_pair") or {}
    parts = [
        f"级联 ON 强制高品位源优先供高温需求：高品位源出力中 "
        f"{_pct(on['cascade_utilization'])} 用于高温需求（覆盖率 "
        f"{_pct(on['high_grade_coverage'])}，其余由跨区管网进口按设计供水"
        f"温度补齐、品位达标非误配），余热 {on['residual_mwh']:.1f} MWh 中 "
        f"{_pct(on['residual_utilization'])} 为补低温缺口所必需，品位匹配 "
        f"exergy 占输入 {_pct(pair.get('high_to_high_share'))}；中低品位源"
        f"误供高温 0 MWh（约束 (1') 结构保证）",
        f"OFF 侧无分配变量、覆盖率不可观测：最优情形上限 "
        f"{_pct(off.get('high_grade_coverage_cap'))}，被迫由中低品位源供高温"
        f"的下界 {off.get('mismatch_mwh', 0.0):.1f} MWh",
        f"C6 供水温度可行域单独强制的高品位覆盖下限 "
        f"{_pct(on.get('c6_forced_coverage'))}——对照 ON 覆盖率 "
        f"{_pct(on['high_grade_coverage'])}：若两者接近，可行域已隐含大部分"
        f"梯级，级联约束增量价值有限",
    ]
    if cost_delta_operation_pct is not None:
        parts.append(f"运行成本代价 {cost_delta_operation_pct:+.2f}%")
    return "；".join(parts) + "。"


def cascade_filtered_names(
    names: list[str], *, with_cascade: bool,
) -> list[str]:
    """C14 开关的约束列表过滤（开=原样；关=剔除 cascade）。

    约束列表是模块常量（_registry.py:106/133），C14 门控在 ModelInput 注入
    （管线恒注入 demand_high/low_grade）——开关只能经约束列表达成
    （spec §7 工作项 2），本纯函数是开关的唯一机制。
    """
    if with_cascade:
        return list(names)
    return [n for n in names if n != "cascade"]


def _aux_op_names(*, with_cascade: bool) -> list[str]:
    """峰值日辅助 LP 的约束列表（op 语义 ± cascade 开关）。

    op 语义剔除 ``pipe_flow`` / ``storage_dynamics``（与
    ``investment._peak_day_flows`` ② 同口径——vel_cap 正是被定径对象）；
    cascade 按变体开关过滤：on=保留（与生产 ``solve_investment`` ② 一致），
    off=剔除（辅助 LP 与 off 变体③ 模型同级约束口径——峰值日下限不被
    cascade 调度扭曲，cost_inc_pct 口径对齐）。
    """
    return cascade_filtered_names(
        [n for n in OPERATION_CONSTRAINTS if n not in ("pipe_flow", "storage_dynamics")],
        with_cascade=with_cascade,
    )


def _peak_day_flows_variant(
    config: Config,
    solved_model: pyo.ConcreteModel,
    peak_day_model_input: ModelInput,
    solver_timeout_s: int,
    *,
    with_cascade: bool,
) -> dict[int, float]:
    """峰值日辅助 LP（本地变体）——与 ``investment._peak_day_flows`` 同构。

    唯一差异：aux 约束列表经 ``_aux_op_names`` 过滤（off 变体剔除
    cascade），使 off 变体 ③ 的峰值日流量下限与同级约束口径辅助 LP 一致
    （on 变体 = 生产口径，逐字同构）。语义细节（储能排除、溴化锂门控、
    容量 fix、simplex 求解、非 optimal 报错）与 ② 完全一致。
    """
    aux_mi = dataclasses.replace(
        peak_day_model_input,
        storage_ids=[],
        cluster_weights=None,
        cooling_mask=np.zeros(peak_day_model_input.n_timesteps, dtype=float),
    )
    aux_model = _build_base_model(config, aux_mi, _aux_op_names(with_cascade=with_cascade))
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
            "exergy_compare 峰值日辅助 LP 不可行——排查方向：①容量缺口"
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


def _build_investment_variant(
    config: Config, model_input: ModelInput, *, with_cascade: bool,
) -> pyo.ConcreteModel:
    """投资模型 ± cascade（重建约束列表——C14 门控在注入，开关只能经列表达成）。"""
    names = cascade_filtered_names(INVESTMENT_CONSTRAINTS, with_cascade=with_cascade)
    model = _build_base_model(config, model_input, names)
    add_investment_variables(model, config, model_input)
    return model


def _solve_investment_variant(
    config: Config,
    model_input: ModelInput,
    *,
    with_cascade: bool,
    peak_day_model_input: ModelInput | None = None,
    solver_timeout_s: int = _INV_TIMEOUT_S,
) -> tuple[Any, pyo.ConcreteModel]:
    """solve_investment 的 ①-③ 机制（峰值日下限注入）——仅构建换 names 过滤。

    ② 辅助 LP 用本地 ``_peak_day_flows_variant``（off 变体剔除 cascade，
    与 ③ 同级约束口径——下限不被 cascade 调度扭曲；on 变体 = 生产口径）。
    返回 ``(SolveResult, model)``；①②③ 任一步非 optimal 原样返回（诊断交
    调用方）。④ P_old 报告为校验用途，对比实验不消费，略。
    """
    model = _build_investment_variant(config, model_input, with_cascade=with_cascade)
    result = solve(model, objective="cost", solver_timeout_s=solver_timeout_s)
    if peak_day_model_input is None or result.status != "optimal":
        return result, model
    peak_flows = _peak_day_flows_variant(
        config, model, peak_day_model_input, solver_timeout_s,
        with_cascade=with_cascade,
    )
    model2 = _build_investment_variant(config, model_input, with_cascade=with_cascade)
    _attach_peak_flow_floor(model2, config, model_input, peak_flows)
    result2 = solve(model2, objective="cost", solver_timeout_s=solver_timeout_s)
    return result2, model2


def _build_operation_variant(
    config: Config,
    model_input: ModelInput,
    capacities: dict[str, dict[str, float]],
    *,
    with_cascade: bool,
    pipe_diameter_mm: dict[int, float] | None = None,
    storage_capacities: dict[str, dict[str, float]] | None = None,
    initial_soc: dict[str, dict[str, float]] | None = None,
) -> pyo.ConcreteModel:
    """运行模型 ± cascade（build_operation_model 同构，names 过滤 + fix 容量/储热）。"""
    names = cascade_filtered_names(OPERATION_CONSTRAINTS, with_cascade=with_cascade)
    model = _build_base_model(
        config, model_input, names, pipe_diameter_mm=pipe_diameter_mm
    )
    fix_capacities(model, capacities)
    fix_storage(model, storage_capacities, initial_soc)
    return model


def _op_supply_and_grade(
    op_model: pyo.ConcreteModel,
    t_ambient: list[float],
    config: Config,
) -> dict[str, Any]:
    """运行 LP 解 → 分源逐时出力（全 zone 和）+ source_t_max + 品位需求。

    ``t_ambient`` 为全季室外温度（len == |T|）；品位需求取 op 模型 Param
    （管线恒注入 demand_high/low_grade）。额外提取品位分配追踪数据：

    - ``transfers_in_mwh``：跨区进口毛流量（q⁺/q⁻ 按到达方向求和，cascade
      约束 (1')/(3') 同口径——未扣管损/换热站损）；
    - ``x_high_grade_total`` / ``x_high_grade_by_source``：C14 分配变量
      （仅 cascade-ON 模型存在；OFF 为 None）；
    - ``t_req``（供暖曲线逐时供水温度）、``medium_low_t_max``、
      ``demand_high_by_zone``（按 model.Z 顺序）、``derating_by_zone``
      （C13 分区温降，无则全 0）——供 C6 强制覆盖率计算。
    """
    supply: dict[str, list[float]] = {}
    for i in op_model.I:
        supply[str(i)] = [
            sum(float(pyo.value(op_model.x_out[t, i, z]) or 0.0) for z in op_model.Z)
            for t in op_model.T
        ]
    source_t_max = {
        str(i): float(pyo.value(op_model.source_t_max[i])) for i in op_model.I
    }
    demand_high = [
        sum(float(pyo.value(op_model.demand_high_grade[t, z]) or 0.0) for z in op_model.Z)
        for t in op_model.T
    ]
    demand_low = [
        sum(float(pyo.value(op_model.demand_low_grade[t, z]) or 0.0) for z in op_model.Z)
        for t in op_model.T
    ]
    transfers_in = 0.0
    if hasattr(op_model, "q_plus") and len(op_model.P) > 0:
        for t in op_model.T:
            for z in op_model.Z:
                for p in op_model.P:
                    pipe = op_model._pipe_defs[p]
                    if pipe.to_zone == z:
                        transfers_in += float(pyo.value(op_model.q_plus[t, p]) or 0.0)
                    if pipe.from_zone == z:
                        transfers_in += float(pyo.value(op_model.q_minus[t, p]) or 0.0)
    x_hg = getattr(op_model, "x_high_grade", None)
    if x_hg is None:
        x_high_grade_total: float | None = None
        x_high_grade_by_source: dict[str, list[float]] | None = None
    else:
        x_high_grade_total = sum(
            float(pyo.value(x_hg[t, i, z]) or 0.0)
            for t in op_model.T for i in op_model.I for z in op_model.Z
        )
        x_high_grade_by_source = {
            str(i): [
                sum(
                    float(pyo.value(x_hg[t, i, z]) or 0.0) for z in op_model.Z
                )
                for t in op_model.T
            ]
            for i in op_model.I
        }
    threshold = float(
        getattr(config, "cascade_high_temp_threshold", _T_HIGH_DEMAND)
    )
    curve = HeatingCurve.resolve(config.network_params)
    t_req = [float(curve.t_supply(ta)) for ta in t_ambient]
    derating = getattr(op_model, "zone_temp_derating_C", None)
    demand_high_by_zone = [
        [
            float(pyo.value(op_model.demand_high_grade[t, z]) or 0.0)
            for t in op_model.T
        ]
        for z in op_model.Z
    ]
    return {
        "supply_by_source": supply,
        "source_t_max": source_t_max,
        "demand_high": demand_high,
        "demand_low": demand_low,
        "t_ambient": list(t_ambient),
        "transfers_in_mwh": round(transfers_in, 2),
        "x_high_grade_total": round(x_high_grade_total, 2)
        if x_high_grade_total is not None else None,
        "x_high_grade_by_source": x_high_grade_by_source,
        "t_req": t_req,
        "medium_low_t_max": sorted(
            t_max for t_max in source_t_max.values() if t_max < threshold
        ),
        "demand_high_by_zone": demand_high_by_zone,
        "derating_by_zone": [
            float(pyo.value(derating[z]) or 0.0) if derating is not None else 0.0
            for z in op_model.Z
        ],
        "high_threshold": threshold,
    }


def _cascade_diagnostics(op_model: pyo.ConcreteModel) -> dict[str, Any]:
    """级联调度诊断（ON 侧）：``x_high_grade`` 实际分配量 + 品位需求总量。

    ``x_high_grade`` 是 C14 注入的辅助变量（高品位源供高温需求的份额）——
    OFF 模型无此属性，仅 ON 侧调用。``high_grade_served_high_mwh`` 与
    ``demand_high_total_mwh`` 之比 = 高温需求被高品位源实际满足的比例
    （=1 表示约束紧、高温需求全由高品位源承担）。
    """
    x_hg = getattr(op_model, "x_high_grade", None)
    diag: dict[str, Any] = {}
    if x_hg is not None:
        diag["high_grade_served_high_mwh"] = round(
            sum(
                float(pyo.value(x_hg[t, i, z]) or 0.0)
                for t in op_model.T
                for i in op_model.I
                for z in op_model.Z
            ),
            2,
        )
    diag["demand_high_total_mwh"] = round(
        sum(
            float(pyo.value(op_model.demand_high_grade[t, z]) or 0.0)
            for t in op_model.T
            for z in op_model.Z
        ),
        2,
    )
    diag["demand_low_total_mwh"] = round(
        sum(
            float(pyo.value(op_model.demand_low_grade[t, z]) or 0.0)
            for t in op_model.T
            for z in op_model.Z
        ),
        2,
    )
    return diag


def _run_operation_side(
    config: Config,
    model_input: ModelInput,
    t_ambient: list[float],
    capacities: dict[str, dict[str, float]],
    *,
    with_cascade: bool,
    pipe_diameter_mm: dict[int, float] | None = None,
    storage_capacities: dict[str, dict[str, float]] | None = None,
    initial_soc: dict[str, dict[str, float]] | None = None,
    solver_timeout_s: int = _OP_TIMEOUT_S,
) -> dict[str, Any]:
    """运行 LP 单侧：构建（±cascade）→ 求解 → exergy 记账 → 侧记录。

    侧记录 dict::

        {"exergy": exergy_accounting 输出, "supply_by_source": 分源逐时出力,
         "cost_cny": 全季运行成本, "status": 求解状态,
         "grade_matching": 品位分配追踪子块（ON 侧含 x_high_grade 观测，
         OFF 侧为上限/下界；两侧均含 c6_forced_coverage）}

    ``with_cascade=True`` 时附 ``cascade_diagnostics``（x_high_grade 分配
    诊断）。non-optimal 直接 RuntimeError（与既有口径一致）。
    """
    op_model = _build_operation_variant(
        config, model_input, capacities, with_cascade=with_cascade,
        pipe_diameter_mm=pipe_diameter_mm,
        storage_capacities=storage_capacities,
        initial_soc=initial_soc,
    )
    op_res = solve(op_model, objective="cost", solver_timeout_s=solver_timeout_s)
    if op_res.status not in ("ok", "optimal"):
        raise RuntimeError(
            f"exergy_compare operation(cascade={'on' if with_cascade else 'off'}) "
            f"{op_res.status}"
        )
    supply = _op_supply_and_grade(op_model, t_ambient, config)
    side = {
        "exergy": exergy_accounting(
            supply_by_source=supply["supply_by_source"],
            source_t_max=supply["source_t_max"],
            demand_high=supply["demand_high"],
            demand_low=supply["demand_low"],
            t_ambient=supply["t_ambient"],
            high_threshold=supply["high_threshold"],
        ),
        "supply_by_source": supply["supply_by_source"],
        "cost_cny": float(op_res.objective or 0.0),
        "status": op_res.status,
    }
    grade_matching = grade_matching_metrics(
        supply_by_source=supply["supply_by_source"],
        source_t_max=supply["source_t_max"],
        demand_high=supply["demand_high"],
        demand_low=supply["demand_low"],
        t_ambient=supply["t_ambient"],
        transfers_in_mwh=supply["transfers_in_mwh"],
        x_high_grade_total=supply["x_high_grade_total"],
        x_high_grade_by_source=supply["x_high_grade_by_source"],
        high_threshold=supply["high_threshold"],
    )
    grade_matching["c6_forced_coverage"] = c6_forced_high_grade_share(
        t_req=supply["t_req"],
        medium_low_t_max=supply["medium_low_t_max"],
        demand_high_by_zone=supply["demand_high_by_zone"],
        derating_by_zone=supply["derating_by_zone"],
    )
    side["grade_matching"] = grade_matching
    if with_cascade:
        side["cascade_diagnostics"] = _cascade_diagnostics(op_model)
    return side


def same_solution_summary(on: dict[str, Any], off: dict[str, Any]) -> dict[str, Any]:
    """同解对照汇总块（纯函数）——两 op 侧记录 → ``same_solution`` 字典。

    ``on``/``off`` 为 ``_run_operation_side`` 侧记录。两模型除 cascade 开关
    外完全一致（容量/储能/管径/initial_soc 同源）——输出侧（品位需求 ×
    卡诺因子）相同，eta_ex 差异全部来自输入侧。

    ``cost_delta_operation_pct`` = (cost_on − cost_off) / cost_off × 100
    ——与投资 ``cost_inc_pct`` 同号约定：正值 = 级联约束使运行成本上升；
    ≈0 = 约束不紧（调度自由）。``mechanism_note`` 由调用方事后数据驱动
    填写（Phase C），本函数返回 None 占位。

    两侧侧记录含 ``grade_matching`` 子块时透传为同名校（on/off +
    共享 ``c6_forced_coverage``）；旧形状侧记录（无该子块）→ 省略
    （向后兼容）。
    """
    cost_on = float(on["cost_cny"])
    cost_off = float(off["cost_cny"])
    sources = sorted(set(on["supply_by_source"]) | set(off["supply_by_source"]))
    summary = {
        "operation_status": {"on": on["status"], "off": off["status"]},
        "eta_ex_on": round(on["exergy"]["eta_ex"], 4),
        "eta_ex_off": round(off["exergy"]["eta_ex"], 4),
        "by_grade_on": {g: round(x, 4) for g, x in on["exergy"]["by_grade"].items()},
        "by_grade_off": {g: round(x, 4) for g, x in off["exergy"]["by_grade"].items()},
        "high_grade_share_on": round(on["exergy"]["high_grade_share"], 4),
        "high_grade_share_off": round(off["exergy"]["high_grade_share"], 4),
        "input_total_mwh_on": round(on["exergy"]["exergy_input_total_mwh"], 2),
        "input_total_mwh_off": round(off["exergy"]["exergy_input_total_mwh"], 2),
        "output_total_mwh_on": round(on["exergy"]["exergy_output_total_mwh"], 2),
        "output_total_mwh_off": round(off["exergy"]["exergy_output_total_mwh"], 2),
        "operation_cost_cny_on": round(cost_on, 2),
        "operation_cost_cny_off": round(cost_off, 2),
        "cost_delta_operation_pct": round(
            (cost_on - cost_off) / cost_off * 100.0, 4
        ) if cost_off > 0 else None,
        "source_output_mwh": {
            src: {
                "on": round(sum(on["supply_by_source"].get(src, [0.0])), 2),
                "off": round(sum(off["supply_by_source"].get(src, [0.0])), 2),
            }
            for src in sources
        },
        "mechanism_note": None,
    }
    on_gm = on.get("grade_matching")
    off_gm = off.get("grade_matching")
    if on_gm is not None and off_gm is not None:
        summary["grade_matching"] = {
            "c6_forced_coverage": on_gm.get("c6_forced_coverage"),
            "on": on_gm,
            "off": off_gm,
        }
    return summary


def _git_meta() -> dict[str, Any]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, check=False,
        ).stdout.strip()
        dirty = bool(subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True, text=True, check=False,
        ).stdout.strip())
    except Exception:
        commit, dirty = "unknown", True
    return {"commit": commit, "dirty": dirty}


def _extract_capacity_assets(
    model: pyo.ConcreteModel,
) -> tuple[
    dict[str, dict[str, float]],
    dict[str, dict[str, float]],
    dict[str, dict[str, float]],
    dict[int, float] | None,
]:
    """生产口径容量资产提取（planning._extract_investment_outputs + 定径）。

    容量/储热容量 + C13 循环链接闭合的季初 SOC + 定径管径——运行 LP 钉扎
    initial_soc，绝对 eta_ex 不被自由放储虚增（review Fix 2）。
    """
    capacities, storage_capacities, initial_soc = _extract_investment_outputs(model)
    return (
        capacities,
        storage_capacities,
        initial_soc,
        invested_pipe_diameters_mm(model) or None,
    )


def run_one(scenario_id: str, k: int) -> dict[str, Any]:
    """单档：投资开/关 → 运行开/关（混合口径 + 同解对照）→ result 落盘。"""
    from thermanexus.data.paths import scenario_path

    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found at {path}")

    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(scenario_id, scenario_path=path,
                                     n_typical_days=k)

    # -- 投资侧：开/关成本 ------------------------------------------------
    # 同一模型同时供成本报告与运行容量提取（峰值日下限同源——生产口径；
    # 修复此前 op 侧重解投资模型且不含峰值日下限的容量/成本口径不一致）。
    inv: dict[str, Any] = {}
    inv_models: dict[str, pyo.ConcreteModel] = {}
    for on, key in ((True, "on"), (False, "off")):
        res, model = _solve_investment_variant(
            pipeline.config, pipeline.model_input,
            with_cascade=on,
            peak_day_model_input=pipeline.peak_day_model_input,
        )
        inv[key] = {"status": res.status, "cost_cny": res.objective}
        if res.status not in ("ok", "optimal"):
            raise RuntimeError(f"{scenario_id} investment(cascade={key}) {res.status}")
        inv_models[key] = model

    # -- 全季 ModelInput（cluster_result=None → 运行语义；与 baseline_compare
    #    / run_operation_pipeline 同源）——`pipeline.model_input` 是典型日
    #    切片（|T|=24k），exergy 记账的死态温度须与 op 模型 |T| 等长。 ----
    full_mi = assemble_model_input(
        pipeline.config, pipeline.weather, pipeline.demand_dict, None
    )
    t_ambient = pipeline.weather.T_out

    # -- 混合口径（现状保留）：开/关各用己方容量 --------------------------
    exergy: dict[str, Any] = {}
    op_status: dict[str, str] = {}
    for on, key in ((True, "on"), (False, "off")):
        capacities, storage_capacities, initial_soc, pipe_diameter_mm = (
            _extract_capacity_assets(inv_models[key])
        )
        side = _run_operation_side(
            pipeline.config, full_mi, t_ambient, capacities,
            with_cascade=on,
            pipe_diameter_mm=pipe_diameter_mm,
            storage_capacities=storage_capacities,
            initial_soc=initial_soc,
        )
        op_status[key] = side["status"]
        exergy[key] = side["exergy"]

    # -- 同解对照：同一 cascade-ON 投资解（生产口径）→ 运行侧 ON/OFF ------
    capacities, storage_capacities, initial_soc, pipe_diameter_mm = (
        _extract_capacity_assets(inv_models["on"])
    )
    same_sides: dict[str, Any] = {}
    for on, key in ((True, "on"), (False, "off")):
        same_sides[key] = _run_operation_side(
            pipeline.config, full_mi, t_ambient, capacities,
            with_cascade=on,
            pipe_diameter_mm=pipe_diameter_mm,
            storage_capacities=storage_capacities,
            initial_soc=initial_soc,
        )
    same_solution = same_solution_summary(same_sides["on"], same_sides["off"])
    same_solution["investment_source"] = (
        "cascade-on（生产口径投资解，含峰值日全季流量下限）"
    )
    same_solution["cascade_diagnostics"] = same_sides["on"]["cascade_diagnostics"]
    same_solution["mechanism_note"] = build_mechanism_note(
        on=same_sides["on"]["grade_matching"],
        off=same_sides["off"]["grade_matching"],
        cost_delta_operation_pct=same_solution["cost_delta_operation_pct"],
    )
    wall_s = time.perf_counter() - t0

    cost_on = float(inv["on"]["cost_cny"] or 0.0)
    cost_off = float(inv["off"]["cost_cny"] or 0.0)
    result = {
        "experiment": "P1-4",
        "scenario_id": scenario_id,
        "k": k,
        "constraint_note": "实验组设计的 'exergy 约束（C12）' 对应项目 C14 温度"
                           "梯级级联（_cascade.py，高品位先供高温需求）——项目 C12 "
                           "是 TCES 高品位门控（_high_grade.py），报告注明映射",
        "method_notes": [
            "开/关投资成本均经 solve_investment ①-③ 机制（峰值日全季流量下限）；"
            "off 变体的峰值日辅助 LP 按同级约束口径（aux 剔除 cascade）——下限不被"
            "cascade 调度扭曲（cost_inc_pct 口径对齐）",
            "混合口径（exergy 块）：运行 LP 容量来自各自变体投资解（开/关各用己方"
            "容量），且与所报投资成本同源（含峰值日下限——修复此前 op 侧重解投资"
            "模型且不含下限的口径不一致）；initial_soc 钉扎 C13 季节初 SOC（生产"
            "口径）；exergy 记账死态 = 逐时室外温度，品位门槛与 C14 同源"
            "（高 ≥90°C / 低 ≤60°C）",
            "同解对照（same_solution 块）：同一 cascade-ON 投资解（生产口径）→ "
            "运行侧 ON/OFF 两个 op LP，容量/储能/管径/initial_soc 完全一致——输出"
            "侧（品位需求 × 卡诺因子）相同，eta_ex 差异纯来自输入侧（源出力 × "
            "卡诺因子），隔离运行级联约束的纯效应；cost_delta_operation_pct 与"
            "cost_inc_pct 同号约定（正值 = 级联约束的运行成本代价）",
            "品位分配追踪（grade_matching 子块）：ON 侧消费 C14 注入的分配变量"
            "x_high_grade + 跨区进口毛流量（q⁺/q⁻，cascade (1')/(3') 同口径）+ "
            "C6 供水温度可行域（供暖曲线 t_req + C13 分区温降）——覆盖率/级联"
            "利用率/余热利用率/误配/源-需求对 exergy 流；OFF 侧无分配变量，"
            "覆盖率与级联利用率不可观测 → 最优情形上限 + 硬下界（误配下界），"
            "c6_forced_coverage 为 OFF 侧自然优先基线（可行域强制的高品位下限）",
        ],
        "investment": {
            "on": {"status": inv["on"]["status"], "cost_cny": cost_on},
            "off": {"status": inv["off"]["status"], "cost_cny": cost_off},
            "cost_inc_pct": round((cost_on - cost_off) / cost_off * 100.0, 2)
            if cost_off > 0 else None,
        },
        "operation_status": op_status,
        "exergy": {
            key: {
                "eta_ex": round(v["eta_ex"], 4),
                "by_grade": {g: round(x, 4) for g, x in v["by_grade"].items()},
                "high_grade_share": round(v["high_grade_share"], 4),
                "input_total_mwh": round(v["exergy_input_total_mwh"], 2),
            }
            for key, v in exergy.items()
        },
        "same_solution": same_solution,
    }
    exp_dir = _DERIVED / "experiments" / f"exergy_{scenario_id}"
    exp_dir.mkdir(parents=True, exist_ok=True)
    (exp_dir / "result.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (exp_dir / "meta.json").write_text(
        json.dumps({
            "experiment": "P1-4",
            "scenario_id": scenario_id,
            "params": {"k": k, "inv_timeout_s": _INV_TIMEOUT_S,
                       "op_timeout_s": _OP_TIMEOUT_S},
            "git": _git_meta(),
            "wall_clock_s": round(wall_s, 1),
            "command": f"exergy_compare.py --scenario {scenario_id} --k {k}",
        }, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    ss = result["same_solution"]
    print(
        f"[P1-4 {scenario_id}] cost_inc={result['investment']['cost_inc_pct']}% "
        f"eta_ex on/off="
        f"{result['exergy']['on']['eta_ex']}/{result['exergy']['off']['eta_ex']} "
        f"high_grade_share on/off="
        f"{result['exergy']['on']['high_grade_share']}/"
        f"{result['exergy']['off']['high_grade_share']} "
        f"same_solution eta_ex on/off={ss['eta_ex_on']}/{ss['eta_ex_off']} "
        f"op_cost_delta={ss['cost_delta_operation_pct']}% "
        f"coverage(on)="
        f"{ss['grade_matching']['on']['high_grade_coverage']} "
        f"cascade_util(on)="
        f"{ss['grade_matching']['on']['cascade_utilization']} "
        f"c6_forced={ss['grade_matching']['c6_forced_coverage']}"
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--k", type=int, default=_K)
    args = parser.parse_args()
    run_one(args.scenario, args.k)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
