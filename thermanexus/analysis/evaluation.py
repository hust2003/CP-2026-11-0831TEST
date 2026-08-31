"""方案评价指标体系（L1-L6）——纯函数判据层（答辩评价框架）。

架构（M4 规范）
----------------
- 本模块：指标纯函数——data in numbers out，零 Pyomo、零内部依赖
  （只消费 planning 流程函数产出的扁平 dict + 场景配置）。
- ``orchestration/core/evaluation.py``：评价编排——复用 core.planning
  流程函数（pipeline → 投资 LP → 操作 LP），本模块不感知编排层。
- ``scripts/evaluate_plan.py``：CLI 薄壳。

判据契约
---------
每个指标条目 = ``{"value": ..., "criterion": {"level", "passed", "reason"}}``：

- ``level`` ∈ {"pass", "warn", "record"}
  - "pass"：达标——满足验收线。
  - "warn"：警告——超验收线（可解释）或数据缺失（如 LP 未达 optimal、
    财务字段未回填）。
  - "record"：记录性指标——无达标线，仅记录（含 not_measured 注明）。
- ``passed``：bool——"达标" 语义；"pass" → True，"warn" → False，
  "record" → True（记录成功）。
- ``reason``：str——判据理由（中文，答辩报告可直接引用）。

验收线来源（全部为模块级常量，可覆盖）
--------------------------------------
- 求解时间预算：README §求解规模（投资 LP <20s，运行 LP 30–120s）。
- SOC 判据：S6 spec v2 P2-4（触底 ≤2% 容量占比 ≤5%、触顶 ≥98% 占比 ≤5%、
  首末偏差 ≤10%——仅投资 LP 典型日链口径、日间充放循环 ≤2/天）。
- 舒适校验带：S5 spec v2（后验带 24/18°C；目标区间命中率验收线）。
- 能流守恒：S11（``analysis.energy_flow`` 同口径，残差阈值 1e-3 MWh）。
- K 聚合误差：S4 校准（参照 = 最大 K，验收线 ±5%）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

# ---------------------------------------------------------------------------
# 验收线常量（文档化，可覆盖）
# ---------------------------------------------------------------------------

SOLVER_TIME_BUDGET_S = 20.0  # 投资 LP 时间预算（README：<20s）
OP_TIME_BUDGET_S = 120.0  # 运行 LP 时间预算（README：30–120s）
RENEWABLE_SHARE_PASS = 0.20  # 可再生占比达标线（文档化默认）
RENEWABLE_SHARE_WARN = 0.10  # 可再生占比警告线
EMISSION_INTENSITY_PASS = 0.20  # 排放强度达标线 [tCO₂/MWh]（文档化默认）
DELIVERY_EFFICIENCY_PASS = 0.90  # 输配效率达标线（源热到达 zone 节点比例）
ENERGY_BALANCE_TOL_MWH = 1e-3  # 能流守恒残差阈值（与 energy_flow 同口径）

# S6 spec v2 P2-4：SOC 判据
SOC_BOTTOM_FRACTION = 0.02  # 触底：SOC ≤ 2% 容量
SOC_TOP_FRACTION = 0.98  # 触顶：SOC ≥ 98% 容量
SOC_BOTTOM_LIMIT = 0.05  # 触底占比验收线 ≤5%
SOC_TOP_LIMIT = 0.05  # 触顶占比验收线 ≤5%
SOC_CYCLE_LIMIT_PER_DAY = 2.0  # 日间充放循环验收线 ≤2 循环/天
SOC_FIRST_LAST_LIMIT = 0.10  # 首末偏差验收线 ≤10%（投资 LP 典型日链口径）

# S5：舒适校验带命中率（后验带 24/18°C）
COMFORT_IN_BAND_PASS = 0.95
COMFORT_IN_BAND_WARN = 0.80

# S4：K 聚合误差验收线（参照 = 最大 K）
K_AGG_ERROR_LIMIT = 0.05

_LEVELS = frozenset({"pass", "warn", "record"})
_CRITERION_KEYS = frozenset({"level", "passed", "reason"})


def criterion(level: str, passed: bool, reason: str) -> dict[str, Any]:
    """构造判据 dict ``{"level", "passed", "reason"}``。

    Parameters
    ----------
    level : str
        "pass" | "warn" | "record"。
    passed : bool
        "达标" 语义。
    reason : str
        判据理由（中文）。

    Returns
    -------
    dict[str, Any]
        判据 dict。

    Raises
    ------
    ValueError
        ``level`` 非 {"pass", "warn", "record"}。
    """
    if level not in _LEVELS:
        raise ValueError(f"level must be pass/warn/record, got {level!r}")
    return {"level": level, "passed": passed, "reason": reason}


def _entry(value: Any, level: str, passed: bool, reason: str) -> dict[str, Any]:
    """指标条目 = value + 判据。"""
    return {"value": value, "criterion": criterion(level, passed, reason)}


def record_note(value: Any, reason: str) -> dict[str, Any]:
    """记录性条目（not_measured / 跳过注明）——level=record, passed=True。"""
    return _entry(value, "record", True, reason)


def summarize(metrics: Mapping[str, Any]) -> dict[str, int]:
    """统计全部指标条目的判据等级计数（递归遍历嵌套 dict）。

    Parameters
    ----------
    metrics : Mapping[str, Any]
        各 L 层指标 dict（含嵌套 storage_soc 等结构）。

    Returns
    -------
    dict[str, int]
        ``{"pass": n, "warn": n, "record": n}``。
    """
    counts = {"pass": 0, "warn": 0, "record": 0}

    def _walk(node: Any) -> None:
        if isinstance(node, Mapping):
            # 判据识别启发式（约定）：key 集合**恰好** == {"level",
            # "passed", "reason"} 的 dict 判定为判据条目（含 record 条目）；
            # 其余 dict 视为指标容器递归下钻。因此指标条目必须经
            # criterion()/record_note() 构造（key 集合比较与键序无关）——
            # 指标层禁止出现恰好含这 3 个业务键的普通 dict（会被误判为
            # 判据），容器节点也不得恰好只有这 3 键。scripts/evaluate_plan
            # 的 _flatten 同款启发式（criterion 子键集合校验）。
            if set(node.keys()) == _CRITERION_KEYS:
                level = node["level"]
                if level in counts:
                    counts[level] += 1
            else:
                for v in node.values():
                    _walk(v)
        elif isinstance(node, (list, tuple)):
            for v in node:
                _walk(v)

    _walk(metrics)
    return counts


# ---------------------------------------------------------------------------
# L1 技术可行性
# ---------------------------------------------------------------------------


def solver_quality(
    status: str,
    solver_time_s: float,
    *,
    is_local_optimum: bool = False,
    wall_time_s: float | None = None,
    time_budget_s: float = SOLVER_TIME_BUDGET_S,
) -> dict[str, Any]:
    """L1 求解质量——status / 求解时间 / 本地最优信号判据。

    Parameters
    ----------
    status : str
        LP 状态（"optimal" | "infeasible" | "timeout" | "error"）。
    solver_time_s : float
        求解器时间 [s]（SolveResult.solver_time_s）。
    is_local_optimum : bool
        定径不动点（SLP）路径解信号（P2-3）——可行且管成本精确，
        但全局最优性未证明。
    wall_time_s : float or None
        墙钟时间 [s]（编排侧测量，含装配/求解全链路）。
    time_budget_s : float
        时间预算验收线（默认 20s——README 投资 LP <20s；运行 LP 传
        ``OP_TIME_BUDGET_S``）。

    Returns
    -------
    dict[str, Any]
        ``solver_status`` / ``solver_time_s`` / ``wall_time_s`` /
        ``is_local_optimum`` 条目。
    """
    optimal = status in ("ok", "optimal")
    in_budget = solver_time_s <= time_budget_s
    return {
        "solver_status": _entry(
            status,
            "pass" if optimal else "warn",
            optimal,
            (
                "LP 求解成功（optimal）"
                if optimal
                else f"LP 求解未达最优（status={status}）——挂诊断检查约束冲突"
            ),
        ),
        "solver_time_s": _entry(
            solver_time_s,
            "pass" if in_budget else "warn",
            in_budget,
            (
                f"求解时间 {solver_time_s:.1f}s 在预算 {time_budget_s:g}s 内"
                if in_budget
                else f"求解时间 {solver_time_s:.1f}s 超预算 {time_budget_s:g}s"
            ),
        ),
        **(
            {
                "wall_time_s": record_note(
                    wall_time_s, "墙钟时间（含装配/求解全链路，编排侧测量）"
                )
            }
            if wall_time_s is not None
            else {}
        ),
        "is_local_optimum": record_note(
            is_local_optimum,
            (
                "定径不动点（SLP）路径解——可行且管成本精确，"
                "全局最优性未证明（P2-3 信号）"
                if is_local_optimum
                else "全局最优性已证明（非 SLP 定径路径）"
            ),
        ),
    }


def hydraulic_posterior_metrics(
    report: Mapping[str, Any] | None,
    *,
    n_pipes: int | None = None,
) -> dict[str, Any]:
    """L1 Hardy-Cross 水力后验红绿（S1 T6 一次后验口径）。

    消费 ``physics.network.HydraulicCheckReport`` 的 asdict 形状（或同构
    dict）：``is_feasible`` / ``violating_pipes`` / ``max_velocity_m_s`` /
    ``min_node_pressure_bar``。

    Parameters
    ----------
    report : Mapping[str, Any] or None
        水力校核报告；``None`` → not_measured（后验需求解后模型 +
        HydraulicInput——评价编排默认不重复求解水力）。
    n_pipes : int or None
        管网管段总数（红绿占比分母）；None 时仅报告可行性。

    Returns
    -------
    dict[str, Any]
        ``hardy_cross_posterior``（not_measured）或 ``hardy_cross_feasible`` /
        ``hardy_cross_green_ratio`` / ``hardy_cross_max_velocity_m_s``。
    """
    if report is None:
        return {
            "hardy_cross_posterior": record_note(
                None,
                "未实测：Hardy-Cross 后验需求解后模型 + HydraulicInput"
                "（水力一次后验，S1 T6 降级路径）——评价编排不重复求解",
            )
        }
    feasible = bool(report.get("is_feasible"))
    violating = list(report.get("violating_pipes") or [])
    entries: dict[str, Any] = {
        "hardy_cross_feasible": _entry(
            feasible,
            "pass" if feasible else "warn",
            feasible,
            "水力校核可行（红=违反管段/网络级违反）"
            if feasible
            else f"水力校核不可行——违反管段 {len(violating)} 条",
        ),
    }
    if n_pipes is not None and n_pipes > 0:
        green_ratio = (n_pipes - len(violating)) / n_pipes
        entries["hardy_cross_green_ratio"] = _entry(
            green_ratio,
            "pass" if green_ratio >= 1.0 else "warn",
            green_ratio >= 1.0,
            f"水力后验红绿：{n_pipes - len(violating)}/{n_pipes} 管段达标"
            + (
                ""
                if green_ratio >= 1.0
                else f"——违反管段 {len(violating)} 条"
            ),
        )
    if report.get("max_velocity_m_s") is not None:
        entries["hardy_cross_max_velocity_m_s"] = record_note(
            report.get("max_velocity_m_s"), "峰值流速 [m/s]（记录）"
        )
    return entries


# ---------------------------------------------------------------------------
# L2 经济性
# ---------------------------------------------------------------------------


def economic_metrics(result: Mapping[str, Any]) -> dict[str, Any]:
    """L2 经济性——年化总成本 / 管网单列 / 财务字段 / 全量口径财务指标。

    消费 ``run_full_optimize_pipeline`` 结果 dict（OptimizePipelineResult
    同构）：``objective``（元/CNY，即输出键 ``objective_cny``）、
    ``pipe_capex_cny`` / ``pump_cost_cny``
    （P2-19 单列）、``capex_cny`` / ``opex_annual_cny``（S10 财务字段）、
    ``financials``（全量口径，``full_financial_metrics`` asdict）。

    Parameters
    ----------
    result : Mapping[str, Any]
        投资 LP 结果 dict。

    Returns
    -------
    dict[str, Any]
        ``objective_cny`` / ``annualized_cost_cny`` / ``pipe_capex_cny`` /
        ``pump_cost_cny`` / ``capex_cny`` / ``opex_annual_cny`` /
        ``lcoh_cny_per_mwh`` / ``financials_caliber`` / ``npv_cny`` /
        ``irr`` / ``payback_years`` / ``discounted_payback_years``。
    """
    # LP 目标口径 = 元（CNY）——年化 CAPEX（CRF）+ 年 OPEX + 管网 CAPEX +
    # 泵耗（实证：xian objective 4.2861e10 ≈ 428.61 亿、virtual-small
    # 1.34e9 ≈ 13.4 亿，均与 S4/S8 报告一致；planning 内 "万元" 注释为
    # 陈旧口径）
    objective = result.get("objective")
    annualized = float(objective) if objective is not None else None
    financials_raw = result.get("financials")
    financials: Mapping[str, Any] | None = (
        financials_raw if isinstance(financials_raw, Mapping) else None
    )
    if financials is not None:
        caliber: str | None = str(financials.get("caliber"))
        npv_cny: float | None = financials.get("npv_cny")
        irr_value: float | None = financials.get("irr")
        payback_years: float | None = financials.get("payback_years")
        dpayback_years: float | None = financials.get("discounted_payback_years")
    else:
        caliber = npv_cny = irr_value = payback_years = dpayback_years = None
    return {
        "objective_cny": record_note(
            objective, "投资 LP 年化总成本 [CNY]（LP 目标口径，含管网 CAPEX 与泵耗）"
        ),
        "annualized_cost_cny": _entry(
            annualized,
            "pass" if annualized is not None and annualized > 0 else "warn",
            annualized is not None and annualized > 0,
            (
                f"年化总成本 {annualized / 1e8:.2f} 亿元"
                if annualized is not None
                else "缺目标值（LP 未达 optimal）"
            ),
        ),
        "pipe_capex_cny": record_note(
            result.get("pipe_capex_cny"),
            "管径 CAPEX 单列 [CNY]（P2-19 口径；None=无管段/无造价表/非 optimal）",
        ),
        "pump_cost_cny": record_note(
            result.get("pump_cost_cny"), "泵耗年成本单列 [CNY]（P2-19 口径）"
        ),
        "capex_cny": record_note(
            result.get("capex_cny"), "未年化 CAPEX 总投入 [CNY]（S10 T1 财务字段）"
        ),
        "opex_annual_cny": record_note(
            result.get("opex_annual_cny"), "分年 OPEX [CNY/年]（S10 T1 财务字段）"
        ),
        "lcoh_cny_per_mwh": record_note(
            result.get("lcoh_cny_per_mwh"), "供热平准化成本 [CNY/MWh]"
        ),
        "financials_caliber": _entry(
            caliber,
            "pass" if financials is not None else "warn",
            financials is not None,
            (
                f"财务指标口径：{caliber}（30 年重复 + 残值 0 + 场景折现率）"
                if financials is not None
                else "缺财务字段（capex/opex 未回填）——IRR/回收期不可算"
            ),
        ),
        "npv_cny": record_note(
            npv_cny,
            "净现值 [CNY]（全量口径为负成本口径；增量口径改造见编排层）",
        ),
        "irr": record_note(
            irr_value,
            "内部收益率（纯成本流 → None）",
        ),
        "payback_years": record_note(
            payback_years,
            "静态回收期 [年]（永不回收 → None）",
        ),
        "discounted_payback_years": record_note(
            dpayback_years,
            "动态回收期 [年]",
        ),
    }


# ---------------------------------------------------------------------------
# L3 环境性
# ---------------------------------------------------------------------------


def environmental_metrics(
    result: Mapping[str, Any],
    *,
    seasonal_supply_mwh: Mapping[str, float] | None = None,
    renewable_source_ids: Sequence[str] | None = None,
    emission_factors: Mapping[str, float] | None = None,
    renewable_share_pass: float = RENEWABLE_SHARE_PASS,
    renewable_share_warn: float = RENEWABLE_SHARE_WARN,
    emission_intensity_pass: float = EMISSION_INTENSITY_PASS,
) -> dict[str, Any]:
    """L3 环境性——总排放 / 排放强度 / 可再生占比 / 边际减排成本。

    Parameters
    ----------
    result : Mapping[str, Any]
        投资 LP 结果 dict（``total_emission_tco2`` / ``renewable_share``
        为典型日口径，planning 内计算）。
    seasonal_supply_mwh : Mapping[str, float] or None
        全季供能量 ``{source: MWh}``（运行 LP ``supply_by_source``）——
        配合 ``emission_factors`` 计算全季排放与排放强度。
    renewable_source_ids : Sequence[str] or None
        可再生源 id 列表（编排层从场景配置检测）——计算全季可再生占比。
    emission_factors : Mapping[str, float] or None
        ``{source: tCO₂/MWh}`` 排放因子（techno_economic.source_params）。
    renewable_share_pass / renewable_share_warn : float
        可再生占比达标/警告线（默认 20% / 10%）。
    emission_intensity_pass : float
        排放强度达标线 [tCO₂/MWh]（默认 0.20）。

    Returns
    -------
    dict[str, Any]
        ``total_emission_tco2``（典型日口径）/ ``seasonal_emission_tco2`` /
        ``emission_intensity_tco2_per_mwh`` / ``renewable_share`` /
        ``renewable_share_seasonal`` / ``marginal_abatement_cost``。
    """
    total_tco2 = result.get("total_emission_tco2")
    ren_share = result.get("renewable_share")

    seasonal_tco2: float | None = None
    seasonal_total_mwh: float | None = None
    ren_seasonal: float | None = None
    if seasonal_supply_mwh and emission_factors:
        seasonal_tco2 = sum(
            float(supply) * float(emission_factors.get(src, 0.0) or 0.0)
            for src, supply in seasonal_supply_mwh.items()
            if supply > 0
        )
    if seasonal_supply_mwh:
        seasonal_total_mwh = sum(float(v) for v in seasonal_supply_mwh.values() if v > 0)
        if renewable_source_ids and seasonal_total_mwh:
            ren_supply = sum(
                float(v)
                for k, v in seasonal_supply_mwh.items()
                if k in renewable_source_ids and v > 0
            )
            ren_seasonal = ren_supply / seasonal_total_mwh
    intensity = (
        seasonal_tco2 / seasonal_total_mwh
        if seasonal_tco2 is not None and seasonal_total_mwh
        else None
    )

    if ren_share is None:
        ren_level, ren_passed = "warn", False
        ren_reason = "缺可再生占比数据（规划侧未计算）"
    elif ren_share >= renewable_share_pass:
        ren_level, ren_passed = "pass", True
        ren_reason = f"可再生占比 {ren_share:.1%} 达标（≥{renewable_share_pass:.0%}）"
    elif ren_share >= renewable_share_warn:
        ren_level, ren_passed = "warn", False
        ren_reason = (
            f"可再生占比 {ren_share:.1%} 低于达标线（{renewable_share_pass:.0%}），"
            f"在警告区（≥{renewable_share_warn:.0%}）"
        )
    else:
        ren_level, ren_passed = "warn", False
        ren_reason = f"可再生占比 {ren_share:.1%} 过低（<{renewable_share_warn:.0%}）"

    return {
        "total_emission_tco2": _entry(
            total_tco2,
            "pass" if total_tco2 is not None else "warn",
            total_tco2 is not None,
            (
                f"供热季典型日总排放 {total_tco2:.1f} tCO₂（投资 LP 口径）"
                if total_tco2 is not None
                else "缺排放数据（techno_economic 目录缺失或 LP 未达 optimal）"
            ),
        ),
        "seasonal_emission_tco2": record_note(
            seasonal_tco2,
            "全季总排放 [tCO₂]（运行 LP supply_by_source × 排放因子）",
        ),
        "emission_intensity_tco2_per_mwh": _entry(
            intensity,
            (
                "pass"
                if intensity is not None and intensity <= emission_intensity_pass
                else "warn"
            ),
            intensity is not None and intensity <= emission_intensity_pass,
            (
                f"排放强度 {intensity:.3f} tCO₂/MWh"
                f"（达标线 ≤{emission_intensity_pass:.2f}）"
                if intensity is not None
                else "缺排放强度（需全季供能与排放因子）"
            ),
        ),
        "renewable_share": _entry(
            ren_share, ren_level, ren_passed, ren_reason,
        ),
        "renewable_share_seasonal": record_note(
            ren_seasonal, "全季可再生占比（运行 LP 口径；需 renewable_source_ids）"
        ),
        "marginal_abatement_cost": record_note(
            None,
            "未实测：边际减排成本需 ε-约束 Pareto 前沿（可选路径，默认不跑）",
        ),
    }


# ---------------------------------------------------------------------------
# L4 工程合理性
# ---------------------------------------------------------------------------


def storage_soc_metrics(
    storage_soc: Mapping[str, Mapping[str, Sequence[float]]],
    storage_capacities: Mapping[str, Mapping[str, float]],
) -> dict[str, Any]:
    """L4 SOC 判据（S6 spec v2 P2-4，投资 LP 典型日链口径）。

    判据定义（与 S6 报告一致）：
    - 触底 = SOC ≤ 2% 容量的小时占比（验收线 ≤5%）。
    - 触顶 = SOC ≥ 98% 容量的小时占比（验收线 ≤5%）。
    - 日间充放循环 = 等效全循环次数/天（Σ充 ≈ Σ|ΔSOC|/2 / 容量 / 天数，
      验收线 ≤2 循环/天）。
    - 首末偏差 = |SOC[首] − SOC[末]| / 容量（验收线 ≤10%——仅投资 LP 典型
      日链门控；运行 LP 全季季末排空为预期行为，不门控）。

    Parameters
    ----------
    storage_soc : Mapping[str, Mapping[str, Sequence[float]]]
        ``{storage: {zone: [MWh]}}``（DispatchResult.storage_soc）。
    storage_capacities : Mapping[str, Mapping[str, float]]
        ``{storage: {zone: MWh}}``（DispatchResult.storage_capacities）。

    Returns
    -------
    dict[str, Any]
        ``{storage: {zone: {bottom_fraction, top_fraction, cycles_per_day,
        first_last_deviation_fraction, capacity_mwh}}}``；容量 ≤0 或序列
        为空 → 该条目跳过。
    """
    result: dict[str, Any] = {}
    for s, zones in storage_soc.items():
        per_zone: dict[str, Any] = {}
        for z, series in zones.items():
            cap = float(storage_capacities.get(s, {}).get(z, 0.0) or 0.0)
            n = len(series)
            if cap <= 0 or n == 0:
                continue
            bottom = sum(1 for v in series if v <= cap * SOC_BOTTOM_FRACTION) / n
            top = sum(1 for v in series if v >= cap * SOC_TOP_FRACTION) / n
            charge_equiv = sum(
                max(0.0, series[t + 1] - series[t]) for t in range(n - 1)
            )
            days = n / 24.0
            cycles = (charge_equiv / cap) / days if days > 0 else 0.0
            first_last = abs(series[0] - series[-1]) / cap
            per_zone[z] = {
                "bottom_fraction": _entry(
                    bottom,
                    "pass" if bottom <= SOC_BOTTOM_LIMIT else "warn",
                    bottom <= SOC_BOTTOM_LIMIT,
                    (
                        f"触底占比 {bottom:.1%}（SOC ≤{SOC_BOTTOM_FRACTION:.0%} 容量，"
                        f"验收线 ≤{SOC_BOTTOM_LIMIT:.0%}）"
                        if bottom <= SOC_BOTTOM_LIMIT
                        else f"触底占比 {bottom:.1%} 超验收线（≤{SOC_BOTTOM_LIMIT:.0%}）"
                    ),
                ),
                "top_fraction": _entry(
                    top,
                    "pass" if top <= SOC_TOP_LIMIT else "warn",
                    top <= SOC_TOP_LIMIT,
                    (
                        f"触顶占比 {top:.1%}（SOC ≥{SOC_TOP_FRACTION:.0%} 容量，"
                        f"验收线 ≤{SOC_TOP_LIMIT:.0%}）"
                        if top <= SOC_TOP_LIMIT
                        else f"触顶占比 {top:.1%} 超验收线（≤{SOC_TOP_LIMIT:.0%}）"
                    ),
                ),
                "cycles_per_day": _entry(
                    cycles,
                    "pass" if cycles <= SOC_CYCLE_LIMIT_PER_DAY else "warn",
                    cycles <= SOC_CYCLE_LIMIT_PER_DAY,
                    (
                        f"日间充放循环 {cycles:.2f} 循环/天（验收线 "
                        f"≤{SOC_CYCLE_LIMIT_PER_DAY:g}）"
                        if cycles <= SOC_CYCLE_LIMIT_PER_DAY
                        else f"日间充放循环 {cycles:.2f} 循环/天 超验收线"
                    ),
                ),
                "first_last_deviation_fraction": _entry(
                    first_last,
                    "pass" if first_last <= SOC_FIRST_LAST_LIMIT else "warn",
                    first_last <= SOC_FIRST_LAST_LIMIT,
                    (
                        f"首末偏差 {first_last:.1%}（验收线 ≤{SOC_FIRST_LAST_LIMIT:.0%}"
                        "，投资 LP 典型日链口径）"
                        if first_last <= SOC_FIRST_LAST_LIMIT
                        else f"首末偏差 {first_last:.1%} 超验收线"
                    ),
                ),
                "capacity_mwh": record_note(cap, "储热容量 [MWh]"),
            }
        if per_zone:
            result[s] = per_zone
    return result


def pipe_diversity_metrics(diameters_mm: Sequence[float]) -> dict[str, Any]:
    """L4 管径分布多样性——记录性指标（无达标线）。

    Parameters
    ----------
    diameters_mm : Sequence[float]
        场景管网各管段管径 [mm]（PipeDef.diameter_mm 列表）。

    Returns
    -------
    dict[str, Any]
        ``n_pipes`` / ``n_distinct_diameters`` / ``uniqueness_ratio`` /
        ``diameter_cv`` / ``diameters_mm``。
    """
    vals = [float(d) for d in diameters_mm]
    if not vals:
        return {
            "n_pipes": record_note(0, "无管段（单节点/无管网场景——多样性不适用）"),
        }
    n = len(vals)
    distinct = sorted(set(vals))
    mean = sum(vals) / n
    variance = sum((v - mean) ** 2 for v in vals) / n
    cv = variance**0.5 / mean if mean else 0.0
    return {
        "n_pipes": record_note(n, "管段数"),
        "n_distinct_diameters": record_note(len(distinct), "不同管径档数"),
        "uniqueness_ratio": record_note(
            len(distinct) / n, "管径多样性（不同管径档占比）"
        ),
        "diameter_cv": record_note(cv, "管径变异系数（0=单一直径）"),
        "diameters_mm": record_note(distinct, "管径档位 [mm]"),
    }


def engineering_metrics(
    *,
    energy_flow: Mapping[str, Any] | None = None,
    storage_soc: Mapping[str, Mapping[str, Sequence[float]]] | None = None,
    storage_capacities: Mapping[str, Mapping[str, float]] | None = None,
    pipe_diameters_mm: Sequence[float] | None = None,
) -> dict[str, Any]:
    """L4 工程合理性——能流守恒 / 输配效率 / SOC 判据 / 管径多样性。

    Parameters
    ----------
    energy_flow : Mapping[str, Any] or None
        操作 LP 能流汇总 dict（``run_operation_pipeline`` 的
        ``energy_flow`` 键——``EnergyFlowSummary`` asdict）；
        None → 未实测（操作 LP 未达 optimal）。
    storage_soc / storage_capacities : Mapping or None
        投资 LP 典型日链 SOC 轨迹与容量（DispatchResult 同构）——
        S6 P2-4 判据口径。
    pipe_diameters_mm : Sequence[float] or None
        场景管网管径 [mm]。

    Returns
    -------
    dict[str, Any]
        ``energy_conservation`` / ``energy_conservation_residual_mwh`` /
        ``delivery_efficiency`` / ``system_efficiency`` /
        ``network_loss_rate`` / ``substation_loss_rate`` /
        ``pump_energy_rate`` / ``storage_soc`` / ``pipe_diversity``。
    """
    result: dict[str, Any] = {}
    if energy_flow is None:
        result["energy_conservation"] = record_note(
            None, "未实测：操作 LP 未达 optimal——能流数据不可得"
        )
    else:
        totals = energy_flow.get("totals") or {}
        conservation = energy_flow.get("conservation") or {}
        source = float(totals.get("source_mwh") or 0.0)
        residual = float(conservation.get("residual_mwh") or 0.0)
        balanced = bool(conservation.get("balanced"))
        losses = float(totals.get("pipe_loss_mwh") or 0.0) + float(
            totals.get("substation_loss_mwh") or 0.0
        )
        delivery = max(0.0, (source - losses) / source) if source else None
        system = (
            float(totals.get("demand_mwh") or 0.0) / source if source else None
        )
        result["energy_conservation"] = _entry(
            balanced,
            "pass" if balanced else "warn",
            balanced,
            (
                f"能流守恒（C2 季节总合）：残差 {residual:.3g} MWh"
                if balanced
                else f"能流守恒违反：残差 {residual:.3g} MWh（源 ≠ 需求送达"
                "+ 管损 + 换热站损 + 储净充）"
            ),
        )
        result["energy_conservation_residual_mwh"] = record_note(
            residual,
            (
                f"守恒残差绝对值 [MWh]（相对源出力 "
                f"{residual / source * 100:.2f}%）"
                if source
                else "守恒残差绝对值 [MWh]"
            ),
        )
        result["delivery_efficiency"] = _entry(
            delivery,
            (
                "pass"
                if delivery is not None and delivery >= DELIVERY_EFFICIENCY_PASS
                else "warn"
            ),
            delivery is not None and delivery >= DELIVERY_EFFICIENCY_PASS,
            (
                f"输配效率 {delivery:.1%}（=(源−管损−换热站损)/源，"
                f"达标线 ≥{DELIVERY_EFFICIENCY_PASS:.0%}）"
                if delivery is not None
                else "缺能流数据"
            ),
        )
        result["system_efficiency"] = record_note(
            system, "系统效率 = 需求送达/源出力（储净放可使 >1）"
        )
        result["network_loss_rate"] = record_note(
            float(totals.get("pipe_loss_mwh") or 0.0) / source if source else None,
            "管损率（管损/源出力）",
        )
        result["substation_loss_rate"] = record_note(
            float(totals.get("substation_loss_mwh") or 0.0) / source if source else None,
            "换热站损率（换热站损/源出力）",
        )
        result["pump_energy_rate"] = record_note(
            float(totals.get("pump_elec_mwh") or 0.0) / source if source else None,
            "泵耗电率（泵耗电/源出力——电热比）",
        )

    soc = storage_soc_metrics(storage_soc or {}, storage_capacities or {})
    result["storage_soc"] = (
        soc if soc else record_note(None, "无储热——SOC 判据不适用")
    )
    result["pipe_diversity"] = pipe_diversity_metrics(pipe_diameters_mm or [])
    return result


# ---------------------------------------------------------------------------
# L5 动态运行质量
# ---------------------------------------------------------------------------


def dynamic_comfort_metrics(
    zone_temps: Mapping[str, Sequence[float]],
    *,
    t_upper: float = 24.0,
    t_lower: float = 18.0,
    in_band_pass: float = COMFORT_IN_BAND_PASS,
    in_band_warn: float = COMFORT_IN_BAND_WARN,
    not_measured_reason: str | None = None,
) -> dict[str, Any]:
    """L5 动态运行质量——舒适带命中率 / 超限时长 / 最大偏差（S5 口径）。

    委托 ``analysis.oversupply.zone_summary``（后验校验带 24/18°C——与
    C7 优化硬约束带 [18,22]°C 是两套语义，不混用）并挂判据。

    Parameters
    ----------
    zone_temps : Mapping[str, Sequence[float]]
        分区逐时室内温度序列 ``{zone: [°C]}``（闭环实测；空 → 未实测）。
    t_upper / t_lower : float
        后验校验带边界（默认 24/18°C，S5 spec v2 钉死）。
    in_band_pass / in_band_warn : float
        命中率达标线（默认 95%）/ 警告线（默认 80%）。
    not_measured_reason : str or None
        未实测时的注明文本（覆盖默认——编排层区分"默认关闭"与"超时"）。

    Returns
    -------
    dict[str, Any]
        未实测：``{"comfort": record_note(None, reason)}``；实测：
        ``comfort_band_upper_c`` / ``comfort_band_lower_c`` /
        ``in_band_ratio`` / ``oversupply_hours`` / ``undersupply_hours`` /
        ``max_overshoot_c`` / ``max_undershoot_c`` / ``total_hours``。
    """
    if not zone_temps:
        reason = not_measured_reason or (
            "未实测：闭环未运行（--with-closed-loop 启用）或超时——L5 无数据"
        )
        return {"comfort": record_note(None, reason)}

    from thermanexus.analysis.oversupply import zone_summary

    summary = zone_summary(zone_temps, t_upper=t_upper, t_lower=t_lower)
    total = summary["total"]
    in_band = total["in_band_ratio"]
    if in_band >= in_band_pass:
        level, passed = "pass", True
        reason = f"舒适带命中率 {in_band:.1%}（验收线 ≥{in_band_pass:.0%}）"
    elif in_band >= in_band_warn:
        level, passed = "warn", False
        reason = (
            f"舒适带命中率 {in_band:.1%} 在警告区"
            f"（{in_band_warn:.0%} ≤ 命中率 < {in_band_pass:.0%}）"
        )
    else:
        level, passed = "warn", False
        reason = f"舒适带命中率 {in_band:.1%} 过低（<{in_band_warn:.0%}）"
    return {
        "comfort_band_upper_c": record_note(
            t_upper, "校验带上界 [°C]（S5 后验带，与 C7 优化带不同）"
        ),
        "comfort_band_lower_c": record_note(
            t_lower, "校验带下界 [°C]（S5 后验带）"
        ),
        "in_band_ratio": _entry(in_band, level, passed, reason),
        "oversupply_hours": record_note(
            total["oversupply_hours"], f"过供热小时数（T > {t_upper:g}°C）"
        ),
        "undersupply_hours": record_note(
            total["undersupply_hours"], f"欠供热小时数（T < {t_lower:g}°C）"
        ),
        "max_overshoot_c": record_note(
            total["max_overshoot_c"], "最大过供热偏差 [°C]"
        ),
        "max_undershoot_c": record_note(
            total["max_undershoot_c"], "最大欠供热偏差 [°C]"
        ),
        "total_hours": record_note(
            total["total_hours"], "实测总小时数（Σ 分区）"
        ),
    }


# ---------------------------------------------------------------------------
# L6 口径/聚合
# ---------------------------------------------------------------------------


def k_aggregation_metrics(
    objectives_by_k: Mapping[int, float],
    *,
    reference_k: int | None = None,
    error_limit: float = K_AGG_ERROR_LIMIT,
) -> dict[str, Any]:
    """L6 K 聚合误差（S4 校准口径）——不同典型日数的目标偏差。

    聚合误差口径（S4 报告 §3 钉死）：**参照 = 最大 K**；误差 =
    ``(obj_k − obj_ref) / |obj_ref|``。K 越大代表对全季时序的还原越细，
    相对最大 K 的偏差即典型日聚合损失。

    Parameters
    ----------
    objectives_by_k : Mapping[int, float]
        ``{K: 投资 LP 目标（元/CNY）}``——编排层多 K 扫描产出（含基础 K）。
    reference_k : int or None
        参照 K；None → 最大 K。
    error_limit : float
        聚合误差验收线（默认 ±5%）。

    Returns
    -------
    dict[str, Any]
        ``k_aggregation``（未实测）或逐 K 条目 ``k{K}`` + ``reference_k`` +
        ``max_abs_error``。
    """
    if not objectives_by_k:
        return {
            "k_aggregation": record_note(
                None, "未实测：多 K 扫描未运行（--with-k-sweep 启用）"
            )
        }
    ref_k = reference_k if reference_k is not None else max(objectives_by_k)
    ref = float(objectives_by_k[ref_k])
    entries: dict[str, Any] = {}
    errors: dict[int, float] = {}
    for k in sorted(objectives_by_k):
        obj = float(objectives_by_k[k])
        err = (obj - ref) / abs(ref) if ref else 0.0
        errors[k] = err
        ok = abs(err) <= error_limit
        entries[f"k{k}"] = _entry(
            obj,
            "pass" if ok else "warn",
            ok,
            (
                f"K={k} 目标 {obj / 1e8:.2f} 亿元 vs K={ref_k} 参照偏差 "
                f"{err * 100:+.2f}%（验收线 ≤±{error_limit:.0%}）"
                if ok
                else f"K={k} 目标 {obj / 1e8:.2f} 亿元 vs K={ref_k} 参照偏差 "
                f"{err * 100:+.2f}%——超验收线（±{error_limit:.0%}）"
            ),
        )
    max_abs = max(abs(e) for e in errors.values())
    entries["reference_k"] = record_note(
        ref_k, "聚合误差参照（S4 口径：最大 K）"
    )
    entries["max_abs_error"] = _entry(
        max_abs,
        "pass" if max_abs <= error_limit else "warn",
        max_abs <= error_limit,
        f"最大 K 聚合误差 {max_abs:.2%}（验收线 ≤±{error_limit:.0%}）",
    )
    return entries
