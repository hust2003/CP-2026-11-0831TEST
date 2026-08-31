"""源荷匹配综合报告（Source–Load Matching Composite Report）。

纯函数：把三组分散的后处理指标——源荷匹配矩阵
(:func:`matching.source_load_matching`)、过欠供热能量
(:func:`supply_gap.over_under_supply_mwh`)、per-zone 过欠供热室内温度
(:func:`oversupply.zone_summary`)——统一为单一 :class:`MatchingReport`
dataclass。零 Pyomo 依赖——analysis/ 规则：data in, numbers out。

综合指数
--------
``matching_degree_pct``（匹配度 %）= ``balanced_mwh / total_demand_mwh × 100``，
即需求被热源出力满足的比例（需求满足率）。供热季每时 ``s_t ≥ d_t`` 时
匹配度 100%；存在欠供热时线性下降。``peak_valley_gap_mw``（负荷峰谷差）
= ``max(demand) − min(demand)``，表征负荷曲线的起伏幅度。

输出字段
--------
综合报告把三组指标并在一起，便于 API 层一次性返回给前端图表：

- 匹配度 + 过欠热能量/小时（supply_gap）
- 负荷峰谷差 + 欠供热峰值缺口
- 源荷匹配矩阵（matching）
- per-zone 过欠热室内温度汇总（oversupply，仿真后验带，可选）

消费方：API 层与 :class:`SourceLoadMatchingChart`。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from thermanexus.analysis.matching import source_load_matching
from thermanexus.analysis.oversupply import zone_summary
from thermanexus.analysis.supply_gap import over_under_supply_mwh


@dataclass
class MatchingReport:
    """源荷匹配综合报告——三组指标的统一 dataclass。

    由 :func:`build_matching_report` 构建；不要手动构造（字段含义
    见该函数 docstring）。
    """

    # —— 综合指数 ——
    matching_degree_pct: float  # 匹配度 %（需求满足率 = balanced / total_demand × 100）
    peak_valley_gap_mw: float  # 负荷峰谷差 [MW] = max(demand) − min(demand)

    # —— 过欠供热能量（supply_gap）——
    over_supply_mwh: float  # 过供热能量 [MWh] = Σ max(0, s − d)
    under_supply_mwh: float  # 欠供热能量 [MWh] = Σ max(0, d − s)
    balanced_mwh: float  # 匹配能量 [MWh] = Σ min(s, d)
    over_hours: int  # 过供热小时数（s_t > d_t）
    under_hours: int  # 欠供热小时数（d_t > s_t）
    total_hours: int  # 供热季总小时数 T
    total_supply_mwh: float  # 总供热量 [MWh]
    total_demand_mwh: float  # 总需求热量 [MWh]
    peak_gap_mw: float  # 欠供热峰值缺口 [MW] = max(0, max(d) − max(s))

    # —— 源荷匹配矩阵（matching）——
    source_load_matrix: dict[str, dict[str, float]]  # {source: {bin: mwh}}
    quantile_bins: list[float]  # 需求分位边界
    total_mwh: float  # 矩阵总 MWh（== 所有源出力之和）

    # —— per-zone 过欠供热室内温度（oversupply，可选）——
    zone_oversupply: dict[str, Any] = field(default_factory=dict)
    t_upper: float = 24.0  # 校验带上界 [°C]
    t_lower: float = 18.0  # 校验带下界 [°C]


def build_matching_report(
    dispatch: dict[str, Any],
    hourly_supply: np.ndarray,
    hourly_demand: np.ndarray,
    source_ids: list[str],
    zone_ids: list[str],
    zone_temps: dict[str, np.ndarray] | None = None,
    load_quantiles: list[float] | None = None,
    t_upper: float = 24.0,
    t_lower: float = 18.0,
) -> MatchingReport:
    """构建源荷匹配综合报告——整合三组分散指标为单一 dataclass。

    把 :func:`matching.source_load_matching`（源荷匹配矩阵）、
    :func:`supply_gap.over_under_supply_mwh`（过欠供热能量）、
    :func:`oversupply.zone_summary`（per-zone 室内温度过欠供热）统一为
    单一 :class:`MatchingReport`，便于 API 层一次性返回给前端。

    Parameters
    ----------
    dispatch : dict[str, Any]
        逐时热源出力，两种形状同 :func:`matching.source_load_matching`
        （flat ``{source: [T]}`` 或 nested ``{source: {zone: [T]}}``）。
    hourly_supply : np.ndarray
        逐时总供热量 [T] [MW]（所有热源之和），与
        ``orchestration.core.planning.run_operation_pipeline`` 的
        ``hourly_supply`` 对齐。
    hourly_demand : np.ndarray
        逐时总需求 [T] [MW]（所有分区之和），与 ``hourly_demand``
        对齐。同时作为 ``source_load_matching`` 的 ``demand`` 输入
        （1-D [T] 形状）。
    source_ids : list[str]
        热源 ID 列表（矩阵行，输出顺序）。
    zone_ids : list[str]
        分区 ID 列表（nested dispatch 时聚合用；flat 时忽略）。
    zone_temps : dict[str, np.ndarray] or None
        分区逐时室内温度 ``{zone_id: [T]}`` [°C]。``None`` 时跳过
        per-zone 过欠供热温度汇总（无仿真后验带）。
    load_quantiles : list[float] or None
        需求分位边界，默认 ``[0, 0.25, 0.5, 0.75, 1.0]``。
    t_upper : float
        校验带上界 [°C]（默认 24.0，后验校验带，非 C7 舒适带）。
    t_lower : float
        校验带下界 [°C]（默认 18.0）。

    Returns
    -------
    MatchingReport
        统一综合报告，含匹配度 %、过欠热能量/小时、负荷峰谷差、
        源荷匹配矩阵、per-zone 过欠供热汇总。
    """
    # —— 源荷匹配矩阵 ——
    match = source_load_matching(
        dispatch, hourly_demand, source_ids, zone_ids, load_quantiles
    )

    # —— 过欠供热能量 ——
    gap = over_under_supply_mwh(hourly_supply, hourly_demand)

    # —— 综合指数 ——
    demand_arr = np.asarray(hourly_demand, dtype=np.float64).ravel()
    total_demand_mwh = float(demand_arr.sum())
    total_supply_mwh = float(np.asarray(hourly_supply, dtype=np.float64).ravel().sum())

    matching_degree_pct = 0.0
    if total_demand_mwh > 0.0:
        matching_degree_pct = gap["balanced_mwh"] / total_demand_mwh * 100.0

    peak_valley_gap_mw = 0.0
    if len(demand_arr) > 0:
        peak_valley_gap_mw = float(demand_arr.max() - demand_arr.min())

    # —— per-zone 过欠供热室内温度（可选）——
    zone_oversupply: dict[str, Any] = {}
    if zone_temps:
        # zone_summary 用 `if not temps:` 判空，numpy 数组会触发
        # "truth value ambiguous"——转 list 保持其 Sequence 契约。
        temps_as_list = {z: np.asarray(t).tolist() for z, t in zone_temps.items()}
        zone_oversupply = zone_summary(temps_as_list, t_upper=t_upper, t_lower=t_lower)

    return MatchingReport(
        matching_degree_pct=matching_degree_pct,
        peak_valley_gap_mw=peak_valley_gap_mw,
        over_supply_mwh=gap["over_supply_mwh"],
        under_supply_mwh=gap["under_supply_mwh"],
        balanced_mwh=gap["balanced_mwh"],
        over_hours=gap["over_hours"],
        under_hours=gap["under_hours"],
        total_hours=len(demand_arr),
        total_supply_mwh=total_supply_mwh,
        total_demand_mwh=total_demand_mwh,
        peak_gap_mw=gap["peak_gap_mw"],
        source_load_matrix=match["matrix"],
        quantile_bins=match["quantile_bins"],
        total_mwh=match["total_mwh"],
        zone_oversupply=zone_oversupply,
        t_upper=t_upper,
        t_lower=t_lower,
    )
