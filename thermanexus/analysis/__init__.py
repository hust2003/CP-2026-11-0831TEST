"""后处理分析——纯函数，零 Pyomo 依赖。

所有函数接受 dict（与 SolveResult 同构） + Config，返回 float | dict | dataclass。
消费方：api/ 路由、前端图表、LLM 协驾。

已实现（17 个模块）：
    building_load_validation.py — qf 静态设计负荷 vs 1R1C 物理需求跨源校验
    commissioning.py — 初调节方法（教材§12 比例/补偿/回水温度/模拟分析）
    decision.py     — Pareto 前沿膝点检测 + TOPSIS 多准则决策
    economics.py    — LCOH、成本分解
    emissions.py    — 总排放量、排放强度
    energy_quality.py — 能质系数 ε 模型（Lin 2026）
    metrics.py      — 容量因子、可再生能源渗透率、储能利用率
    quality.py      — 室内舒适度 + 多能耦合强度诊断
    exergy.py       — 㶲效率按品位/技术/时段 + 储热品位-时间分析
    sensitivity.py  — 参数扫描
    explain.py      — 对偶值 → 工程语言解释器
    capture.py      — MAC 曲线、热回收分解、碳盈亏平衡
    export.py       — 仿真结果数据表导出（投资/运行/Pareto → CSV/JSON）
    duration.py     — 全季负荷持续曲线（LDC）
    matching.py     — 源荷匹配矩阵（按需求分位归类）
    supply_gap.py   — 过供热/欠供热 MWh 指标
    oversupply.py   — 过供热/欠供热室内温度指标（后验校验带）
    full_season_report.py — 全季节仿真统一后处理（B5，零 Pyomo）
    matching_report.py — 源荷匹配综合报告（整合三组指标为单一 dataclass）
    evaluation.py   — L1-L6 方案评价判据层（纯函数判据 + 验收线常量）

    （reuse.py 利旧评分与 route_compare.py 三路线对比已迁往
    optimization/ —— 它们消费 LP 模型与求解器，违反本包零 Pyomo 规则）

参考文献
--------
- 接口契约：``docs/design/interface-contracts.md`` §6
- 设计规格：``docs/superpowers/specs/2026-06-19-analysis-design.md``
"""

from thermanexus.analysis.commissioning import (
    CommissioningResult,
    CommissioningTree,
    PipeSegmentDef,
    compensation_adjustment,
    proportional_adjustment,
    return_temp_adjustment,
    simulation_analysis,
)
from thermanexus.analysis.building_load_validation import (
    compare_type_loads,
    compare_zone_design_vs_demand,
    render_markdown,
    summarize_city,
)
from thermanexus.analysis.capture import (
    MACCurve,
    carbon_break_even,
    heat_recovery_contribution,
    marginal_abatement_cost,
)
from thermanexus.analysis.decision import knee_point, topsis
from thermanexus.analysis.duration import load_duration_curve
from thermanexus.analysis.economics import CostBreakdown, cost_breakdown, levelized_cost_of_heat
from thermanexus.analysis.emissions import emission_intensity, total_emissions
from thermanexus.analysis.energy_quality import (
    ELECTRICITY_QUALITY_COEFF,
    biomass_chp_quality_coeff,
    heat_pump_quality_coeff,
    heating_load_quality_coeff,
    solar_thermal_quality_coeff,
    system_exergy_efficiency,
    waste_heat_quality_coeff,
)
from thermanexus.analysis.evaluation import (
    COMFORT_IN_BAND_PASS,
    COMFORT_IN_BAND_WARN,
    DELIVERY_EFFICIENCY_PASS,
    EMISSION_INTENSITY_PASS,
    ENERGY_BALANCE_TOL_MWH,
    K_AGG_ERROR_LIMIT,
    OP_TIME_BUDGET_S,
    RENEWABLE_SHARE_PASS,
    RENEWABLE_SHARE_WARN,
    SOC_BOTTOM_FRACTION,
    SOC_BOTTOM_LIMIT,
    SOC_CYCLE_LIMIT_PER_DAY,
    SOC_FIRST_LAST_LIMIT,
    SOC_TOP_FRACTION,
    SOC_TOP_LIMIT,
    SOLVER_TIME_BUDGET_S,
    criterion,
    dynamic_comfort_metrics,
    economic_metrics,
    engineering_metrics,
    environmental_metrics,
    hydraulic_posterior_metrics,
    k_aggregation_metrics,
    pipe_diversity_metrics,
    record_note,
    solver_quality,
    storage_soc_metrics,
    summarize,
)
from thermanexus.analysis.exergy import (
    GradeTimeMatrix,
    exergy_efficiency_by_grade,
    exergy_efficiency_by_period,
    exergy_efficiency_by_tech,
    grade_time_map,
    high_grade_utilization,
    tces_charging_penalty,
)
from thermanexus.analysis.explain import explain_binding_constraints
from thermanexus.analysis.export import (
    export_all,
    export_investment_result,
    export_operation_result,
    export_pareto,
)
from thermanexus.analysis.full_season_report import (
    FullSeasonReport,
    build_full_season_report,
)
from thermanexus.analysis.heat_load_duration import (
    DimensionlessCurveResult,
    dimensionless_heat_load_curve,
)
from thermanexus.analysis.automation import (
    ForecastResult,
    feedforward_pid,
    heat_load_forecast_24h,
    hydraulic_balance_control,
)
from thermanexus.analysis.multi_source import (
    MultiSourceOperationResult,
    SourceDispatchResult,
    analyze_multi_source_operation,
)
from thermanexus.analysis.matching import source_load_matching
from thermanexus.analysis.matching_report import MatchingReport, build_matching_report
from thermanexus.analysis.metrics import capacity_factor, renewable_penetration, storage_utilization
from thermanexus.analysis.mix_enumeration import (
    BASE_LOAD_SOURCES,
    DEFAULT_EPSILON_POINTS,
    PURE_ELECTRIC_SOURCES,
    SOURCE_UNIVERSE,
    enumerate_mixes,
    nondominated_points,
    rank_mixes,
)
from thermanexus.analysis.oversupply import (
    max_deviation,
    oversupply_hours,
    undersupply_hours,
    weighted_hours,
    zone_summary,
)
from thermanexus.analysis.quality import (
    comfort_satisfaction_hours,
    coupling_strength,
    overshoot_frequency,
    temperature_volatility,
)
from thermanexus.analysis.sensitivity import parametric_sweep
from thermanexus.analysis.supply_gap import over_under_supply_mwh

__all__ = [
    # building load validation（跨源校验）
    "compare_zone_design_vs_demand",
    "compare_type_loads",
    "summarize_city",
    "render_markdown",
    # commissioning（教材§12 初调节方法）
    "CommissioningResult",
    # multi-source（教材§8 多热源并网运行）
    "MultiSourceOperationResult",
    "SourceDispatchResult",
    "analyze_multi_source_operation",
    # automation（教材§17 自动化/SCADA）
    "ForecastResult",
    "feedforward_pid",
    "heat_load_forecast_24h",
    "hydraulic_balance_control",
    "CommissioningTree",
    "PipeSegmentDef",
    "proportional_adjustment",
    "compensation_adjustment",
    "return_temp_adjustment",
    "simulation_analysis",
    # decision
    "knee_point",
    "topsis",
    # economics
    "CostBreakdown",
    "cost_breakdown",
    "levelized_cost_of_heat",
    # emissions
    "total_emissions",
    "emission_intensity",
    # energy quality
    "ELECTRICITY_QUALITY_COEFF",
    "biomass_chp_quality_coeff",
    "heat_pump_quality_coeff",
    "heating_load_quality_coeff",
    "solar_thermal_quality_coeff",
    "system_exergy_efficiency",
    "waste_heat_quality_coeff",
    # metrics
    "capacity_factor",
    "renewable_penetration",
    "storage_utilization",
    # quality
    "comfort_satisfaction_hours",
    "temperature_volatility",
    "overshoot_frequency",
    "coupling_strength",
    # exergy
    "exergy_efficiency_by_grade",
    "exergy_efficiency_by_tech",
    "exergy_efficiency_by_period",
    "GradeTimeMatrix",
    "grade_time_map",
    "tces_charging_penalty",
    "high_grade_utilization",
    # export
    "export_all",
    "export_investment_result",
    "export_operation_result",
    "export_pareto",
    # full-season unified post-processing (B5)
    "FullSeasonReport",
    "build_full_season_report",
    # dimensionless heat load duration curve (教材§6)
    "DimensionlessCurveResult",
    "dimensionless_heat_load_curve",
    # sensitivity
    "parametric_sweep",
    # explain
    "explain_binding_constraints",
    # capture
    "MACCurve",
    "marginal_abatement_cost",
    "heat_recovery_contribution",
    "carbon_break_even",
    # duration
    "load_duration_curve",
    # matching
    "source_load_matching",
    # matching report (composite index)
    "MatchingReport",
    "build_matching_report",
    # supply gap
    "over_under_supply_mwh",
    # mix enumeration (S9)
    "SOURCE_UNIVERSE",
    "BASE_LOAD_SOURCES",
    "PURE_ELECTRIC_SOURCES",
    "DEFAULT_EPSILON_POINTS",
    "enumerate_mixes",
    "rank_mixes",
    "nondominated_points",
    # oversupply（后验校验带）
    "oversupply_hours",
    "undersupply_hours",
    "weighted_hours",
    "max_deviation",
    "zone_summary",
    # evaluation（L1-L6 方案评价判据层）
    "criterion",
    "record_note",
    "summarize",
    "solver_quality",
    "hydraulic_posterior_metrics",
    "economic_metrics",
    "environmental_metrics",
    "storage_soc_metrics",
    "pipe_diversity_metrics",
    "engineering_metrics",
    "dynamic_comfort_metrics",
    "k_aggregation_metrics",
    "SOLVER_TIME_BUDGET_S",
    "OP_TIME_BUDGET_S",
    "RENEWABLE_SHARE_PASS",
    "RENEWABLE_SHARE_WARN",
    "EMISSION_INTENSITY_PASS",
    "DELIVERY_EFFICIENCY_PASS",
    "ENERGY_BALANCE_TOL_MWH",
    "SOC_BOTTOM_FRACTION",
    "SOC_TOP_FRACTION",
    "SOC_BOTTOM_LIMIT",
    "SOC_TOP_LIMIT",
    "SOC_CYCLE_LIMIT_PER_DAY",
    "SOC_FIRST_LAST_LIMIT",
    "COMFORT_IN_BAND_PASS",
    "COMFORT_IN_BAND_WARN",
    "K_AGG_ERROR_LIMIT",
]
