"""传统峰值设计法 baseline 对比。

legacy: 定容口径（动态峰值×1.15 均分）已被 P1-5 traditional_scheme 取代，
保留供 C1 雷达对照。

对比两种容量配置策略：
1. **Peak design** — 容量 = 峰值需求 × 安全系数（传统工程方法，
   按最不利小时定容，不考虑负荷持续曲线）。
2. **LP optimal** — 投资 LP 优化的容量（典型日聚合 + 全负荷持续曲线）。

对每个城市运行两种策略，比较总成本（年化 CAPEX + OPEX）。
峰值设计通常过装 10–30%，因峰值小时占比极低。

用法::

    uv run python -m orchestration.experiments.peak_design          # 默认 5 城
    uv run python -m orchestration.experiments.peak_design 西安 沈阳
    uv run python -m orchestration.experiments.peak_design --csv out.csv
    uv run python -m orchestration.experiments.peak_design --radar  # C1 五维雷达

结果写入 ``data/derived/peak_design_comparison.json``（五维模式另写
``data/derived/benchmark_radar.json``）+ 终端打印对比表。

C1 五维（基准=传统峰值设计法=100，LP 相对值）：投资（年化 CAPEX）/ 碳排
（tCO2）/ 峰值容量（总装机 MW）/ 新能源消纳（热泵+可再生+余热供热量占比）/
可靠性（运行 LP 室温合规率）。
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path
from typing import Any

import numpy as np
import pyomo.environ as pyo

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# 传统峰值设计安全系数（GB 50736-2012 供暖通风与空气调节设计规范）
_SAFETY_FACTOR = 1.15


def run_peak_vs_lp(
    city: str, *, city_dir: str | Path | None = None
) -> dict[str, Any]:
    """Run peak-design baseline vs LP-optimal for one city.

    Parameters
    ----------
    city : str
        City / scenario id（必须匹配 compose 产物目录名）。
    city_dir : str or Path or None
        compose 产物目录覆盖（默认 ``data/composed/city/{city}``）——
        虚拟场景（``data/composed/virtual/{city}``）走此参数。
    """
    from contracts import scenario_to_config
    from contracts.scenario import load_techno_economic
    from thermanexus.data.clustering import select_typical_days
    from thermanexus.data.demand import generate_demand_profiles
    from thermanexus.data.pipeline import assemble_model_input
    from thermanexus.data.station_registry import station_to_latlon
    from thermanexus.data.weather import WeatherData, load_weather
    from thermanexus.forge.scenario_builder import (
        SingleZoneBuilder,
        build_scenario_from_composer,
    )
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.objectives import _capex_annualised
    from thermanexus.optimization.operation import build_operation_model
    from thermanexus.optimization.solver import solve

    t0 = time.perf_counter()

    # 1. Build scenario (single-zone for clean 1:1 comparison).
    # 语义（HANDOFF Q1 裁决）：峰值设计对照定义在**无 legacy 基底**——LP vs
    # 传统峰值设计的比较回答"方法先进性"，legacy 存在时 C17/C18 使峰值容量的
    # 运行 LP 无可行解（opex 塌缩为 0，比较失效）。存量改造的经济性由
    # orchestration/experiments/reuse_greenfield.py 单独度量（实际 vs 全部新建）。
    # 两个口径互不重叠：11.6% 方法节省 + 3.9 亿/年存量利旧收益。
    scenario = build_scenario_from_composer(
        city, builder=SingleZoneBuilder, city_dir=city_dir
    )
    scenario.legacy_network = None
    scenario.substations = []
    for z in scenario.spatial.zones:
        z.existing_sources = {}
    techno_economic = load_techno_economic()
    config = scenario_to_config(scenario, techno_economic=techno_economic)
    capex_ann = _capex_annualised(config)
    station_id = config.meta.station_id
    resolved = station_to_latlon(station_id)
    lat, lon = resolved if resolved is not None else (40.0, 116.0)

    # 2. Weather → demand → clusters → ModelInput (same as compare_zones.py).
    weather = load_weather(
        lat=lat, lon=lon,
        year=getattr(config.temporal, "year", 2023),
        season_start=config.temporal.heating_season.start,
        season_end=config.temporal.heating_season.end,
    )
    demand_dict = generate_demand_profiles(
        zones=config.spatial.zones,
        T_out=weather.T_out,
        I_solar=weather.GHI,
        T_indoor=config.comfort.T_max,
    )
    n_zones = len(config.spatial.zones)
    n_timesteps = len(weather.T_out)
    n_days = n_timesteps // 24
    demand_2d = np.zeros((n_days, 24 * n_zones))
    for d in range(n_days):
        for z_idx, z in enumerate(config.spatial.zones):
            for h in range(24):
                t = d * 24 + h
                demand_2d[d, z_idx * 24 + h] = demand_dict.get((t, z.id), 0.0)

    n_clusters = getattr(config.temporal, "n_typical_days", 12)
    cluster_result = select_typical_days(demand_2d, n_clusters)
    medoid_indices, weights = cluster_result

    typical_timesteps: list[int] = []
    typical_demand: dict[tuple[int, str], float] = {}
    for day_idx in medoid_indices:
        for h in range(24):
            old_t = day_idx * 24 + h
            new_t = len(typical_timesteps)
            typical_timesteps.append(old_t)
            for z in config.spatial.zones:
                typical_demand[(new_t, z.id)] = demand_dict.get((old_t, z.id), 0.0)

    idx = np.array(typical_timesteps)
    typical_weather = WeatherData(
        timestamps=[weather.timestamps[t] for t in typical_timesteps],
        T_out=weather.T_out[idx],
        GHI=weather.GHI[idx],
        DNI=None, DHI=None,
        relative_humidity=weather.relative_humidity[idx],
        wind_speed=weather.wind_speed[idx],
        ground_temp=weather.ground_temp[idx],
    )
    model_input = assemble_model_input(
        config, typical_weather, typical_demand, cluster_result,
    )

    # 3. LP optimal: investment LP.
    inv_model = build_investment_model(config, model_input)
    inv_result = solve(inv_model)
    lp_cost = inv_result.objective if inv_result.objective is not None else None

    # Extract LP-optimal capacities.
    lp_capacities: dict[str, dict[str, float]] = {}
    for i in inv_model.I:
        for z in inv_model.Z:
            val = pyo.value(inv_model.x_new[i, z])
            if val is not None and val > 1e-6:
                lp_capacities.setdefault(str(i), {})[str(z)] = float(val)

    # -- C1 五维：LP 侧输入（投资年化 CAPEX / 碳排 / 总装机 / 消纳 / 合规）--
    # 年化 CAPEX 与峰值设计同公式（capex_ann CNY/(kW·yr) × MW × 1000）。
    lp_capex = sum(
        capex_ann.get(i, 0.0) * cap * 1000.0
        for i, zones in lp_capacities.items()
        for cap in zones.values()
    )
    lp_capacity_mw = float(sum(
        cap for zones in lp_capacities.values() for cap in zones.values()
    ))
    # 碳排/消纳：投资 LP 已求解的典型日调度（x_out）——排放按 operating
    # scale 加权、消纳占比按簇权重加权（比值与全季缩放常数相消）。
    lp_emission = _model_emission_tco2(inv_model, config)
    lp_renewable = _renewable_heat_share(inv_model)
    # 合规率：投资 LP 可行 ⇒ 需求按设定点满足（C7 硬约束语义，见
    # _compliance_rate docstring）。
    lp_compliance = _compliance_rate(inv_result.status)
    if lp_emission is None:
        logger.warning("%s: LP 碳排提取失败——emission 维度退化", city)
    if lp_renewable is None:
        logger.warning("%s: LP 消纳占比提取失败——renewable_share 维度退化", city)

    # 4. Peak design: total capacity = peak demand × safety factor.
    #    Traditional engineering sizes for the worst hour, not the full
    #    load-duration curve.  Allocate proportionally across ONLY the
    #    sources that are temperature-feasible at the design (peak-demand)
    #    hour.  The supply-temperature feasibility matrix (C6) zeroes the
    #    output of low-grade sources on cold days, so splitting capacity
    #    across ALL enabled sources starves the feasible ones — e.g. a
    #    6-way split left coal+gas with only 25 GW < 65 GW design peak →
    #    operation LP infeasible.  Per-source max_capacity_mw caps are
    #    still not applied (optimization constraints, not physical limits).
    enabled_sources = [
        i for i in model_input.source_ids
        if config.technologies.sources.get(i)
        and config.technologies.sources[i].enabled
    ]

    # Probe-build the operation model (capacity-independent feasible
    # matrix, never solved) to read which sources meet the required
    # supply temperature at the design hour.
    probe = build_operation_model(
        config, model_input,
        {i: {z.id: 1.0 for z in config.spatial.zones} for i in enabled_sources},
    )
    design_ti = int(np.argmax(model_input.demand.sum(axis=1)))
    design_ts = model_input.timesteps[design_ti]
    feasible_sources = [
        i for i in enabled_sources
        if pyo.value(probe.feasible[design_ts, i]) == 1.0
    ]
    if not feasible_sources:
        # No source meets the design supply temp — storage discharge must
        # cover the design hour; do not starve any source.
        feasible_sources = list(enabled_sources)
    logger.info(
        "design hour %s: %d/%d sources temperature-feasible: %s",
        design_ts, len(feasible_sources), len(enabled_sources), feasible_sources,
    )

    peak_capacities = {
        i: {z.id: 0.0 for z in config.spatial.zones}
        for i in enabled_sources
    }
    for z in config.spatial.zones:
        zi = model_input.zone_ids.index(z.id)
        # NOTE: demand is already in MW (pipeline divides the raw kW
        # demand by 1000); the LP works entirely in MW, so capacities
        # must also be in MW.
        peak_mw = float(np.max(model_input.demand[:, zi]))
        total_cap = peak_mw * _SAFETY_FACTOR
        per_source = total_cap / max(len(feasible_sources), 1)
        for i in feasible_sources:
            peak_capacities[i][z.id] = per_source

    # 5. Operation LP with peak-sized capacities.
    op_model = build_operation_model(config, model_input, peak_capacities)
    op_result = solve(op_model)
    opex = op_result.objective if op_result.objective is not None else None

    # Add annualised CAPEX for peak-sized capacities.
    # ``capex_ann`` is in CNY/(kW·yr) but capacities are in MW — same
    # ×1000 as the LP objective's CAPEX term (objectives._cost_rule).
    peak_capex = sum(
        capex_ann.get(i, 0.0) * cap * 1000.0
        for i, zones in peak_capacities.items()
        for cap in zones.values()
    )
    peak_total = (opex or 0.0) + peak_capex

    # -- C1 五维：峰值设计侧输入（与 LP 侧同口径提取）---------------------
    peak_capacity_mw = float(sum(
        cap for zones in peak_capacities.values() for cap in zones.values()
    ))
    # 碳排/消纳在 cost 目标提取之后求值——emission_expr 挂载会替换 objective。
    peak_emission = _model_emission_tco2(op_model, config)
    peak_renewable = _renewable_heat_share(op_model)
    peak_compliance = _compliance_rate(op_result.status)
    if peak_emission is None:
        logger.warning("%s: 峰值设计碳排提取失败——emission 维度退化", city)
    if peak_renewable is None:
        logger.warning("%s: 峰值设计消纳占比提取失败——renewable_share 维度退化", city)

    wall_time = time.perf_counter() - t0
    savings = None
    if lp_cost is not None and peak_total > 0:
        savings = (peak_total - lp_cost) / peak_total * 100

    return {
        "city": city,
        "status": inv_result.status,
        "lp_cost_cny": lp_cost,
        "peak_cost_cny": round(peak_total, 2),
        "peak_capex_cny": round(peak_capex, 2),
        "peak_opex_cny": opex,
        "savings_pct": round(savings, 2) if savings is not None else None,
        "lp_capacities": lp_capacities,
        "peak_capacities": peak_capacities,
        "wall_time_s": round(wall_time, 2),
        # -- C1 五维（基准=传统峰值设计法，见 build_radar_record）---------
        "lp_capex_cny": round(lp_capex, 2),
        "peak_capacity_mw": round(peak_capacity_mw, 2),
        "lp_capacity_mw": round(lp_capacity_mw, 2),
        "lp_emission_tco2": round(lp_emission, 2) if lp_emission is not None else None,
        "peak_emission_tco2": (
            round(peak_emission, 2) if peak_emission is not None else None
        ),
        "lp_renewable_share": (
            round(lp_renewable, 4) if lp_renewable is not None else None
        ),
        "peak_renewable_share": (
            round(peak_renewable, 4) if peak_renewable is not None else None
        ),
        "lp_compliance_rate": lp_compliance,
        "peak_compliance_rate": peak_compliance,
    }


# ---------------------------------------------------------------------------
# C1 五维 Benchmark（投资/碳排/峰值容量/新能源消纳/可靠性）
# ---------------------------------------------------------------------------

DIMENSIONS = (
    "investment",
    "emission",
    "peak_capacity",
    "renewable_share",
    "reliability",
)

# 新能源源集前缀（热泵 + 可再生 + 余热）：名称前缀匹配——克隆条目
# （{tech}_c{k}，sweep 档 >9 源）继承前缀语义。
_RENEWABLE_SOURCE_PREFIXES = (
    "air_source_hp",
    "water_source_hp",
    "solar_thermal",
    "biomass_boiler",
    "wind_heat",
    "industrial_waste_heat",
)

# 雷达输入键 → 五维维度名（lp/peak 输入字典的键）。
_RADAR_INPUT_KEYS: dict[str, str] = {
    "investment": "cost",
    "emission": "emission",
    "peak_capacity": "peak_mw",
    "renewable_share": "renewable_share",
    "reliability": "compliance_rate",
}
_LOWER_BETTER = frozenset({"investment", "emission", "peak_capacity"})


def _model_emission_tco2(
    model: pyo.ConcreteModel, config: Any
) -> float | None:
    """Post-solve 总碳排放 [tCO2]——共享 emission 表达式求值。

    ``build_emission_objective`` 挂载 ``model.emission_expr``（直接燃料 +
    电网购电碳排，operating scale 加权）——与 Pareto/API 同公式。它会替换
    model.objective，故仅在成本提取完成之后调用。
    """
    from thermanexus.optimization.objectives import build_emission_objective

    try:
        build_emission_objective(model, config)
        return float(pyo.value(model.emission_expr))
    except Exception:
        logger.warning(
            "emission 表达式求值失败——该侧 emission 维度返回 None"
            "（调用方已记录 scenario）",
            exc_info=True,
        )
        return None


def _renewable_heat_share(model: pyo.ConcreteModel) -> float | None:
    """新能源（热泵+可再生+余热）供热量占比——典型日 x_out 按簇权重加权。

    x_out 单位 MW（LP 域）；簇权重加权使占比反映全季供热结构（全季缩放
    常数在比值中相消）。x_out 总量 ≤ 0（退化）返回 None。
    """
    n_steps = len(model.T)
    weights: dict[int, float] = {}
    if hasattr(model, "cluster_weights"):
        n_days = len(model.cluster_weights)
        if n_days and n_steps % n_days == 0 and n_steps // n_days == 24:
            weights = {
                t: float(pyo.value(model.cluster_weights[t // 24]))
                for t in model.T
            }
    total = 0.0
    renew = 0.0
    for t in model.T:
        w = weights.get(t, 1.0)
        for i in model.I:
            is_renew = any(
                str(i).startswith(p) for p in _RENEWABLE_SOURCE_PREFIXES
            )
            for z in model.Z:
                x = pyo.value(model.x_out[t, i, z])
                if x is None or x <= 0.0:
                    continue
                total += w * x
                if is_renew:
                    renew += w * x
    if total <= 0.0:
        return None
    return renew / total


def _compliance_rate(status: str) -> float:
    """室温合规率（可靠性维度输入，0–1）。

    模型语义推导值：运行 LP 中 C7 舒适度 [18,22]°C 为**硬约束**且需求按
    设定点（T_max=22°C）生成——LP 可行 ⇒ 室内温度 100% 合规；不可行
    （容量不足/供不应求）⇒ 0。注：典型日切片下 ModelInput 无建筑热参数
    （``x_T_indoor`` 仅全时序模式注入），故不直接读室内温度变量。
    """
    return 1.0 if status == "optimal" else 0.0


def reliability_metric(*, compliance_lp: float, compliance_peak: float) -> float:
    """可靠性维度：LP 合规率 / 峰值设计合规率（基准=1.0 无劣化）。

    峰值设计合规率 ≤ 0（分母缺失）时返回 1.0——无法度量劣化视为无劣化。
    """
    if compliance_peak <= 0:
        return 1.0
    return compliance_lp / compliance_peak


def build_radar_record(
    *, scenario: str, lp: dict[str, float | None], peak: dict[str, float | None]
) -> dict[str, object]:
    """五维雷达记录：每个维度 = LP 值 / 峰值设计值（基准=100 的相对数）。

    ``lp``/``peak`` 输入键：``cost``（年化投资 CNY）/ ``emission``（tCO2）/
    ``peak_mw``（总装机 MW）/ ``renewable_share``（新能源供热量占比 0–1）/
    ``compliance_rate``（室温合规率 0–1）；任一侧可为 None（提取失败）。

    方向处理：投资/碳排/峰值容量越低越好 → 比值直接给出"相对基准的倍数"；
    消纳/可靠性越高越好 → 比值 = 1 + (lp − peak)/peak（增值正、劣化负）。
    分母为零（退化）的维度取 1.0（无劣化）。**任一单侧缺失（None）的
    维度输出 None（JSON null）**——消费方可见"缺数据"，不伪造 0.0 把
    维度推向极端方向（如 LP 碳排缺失却显示"LP 零排放"）。
    """
    dims: dict[str, float | None] = {}
    for dim in DIMENSIONS:
        key = _RADAR_INPUT_KEYS[dim]
        base = peak[key]
        lp_val = lp[key]
        if base is None or lp_val is None:
            logger.warning(
                "%s: 维度 %s 缺数据（lp=%r, peak=%r）——输出 null",
                scenario, dim, lp_val, base,
            )
            dims[dim] = None
            continue
        if dim == "reliability":
            # 复用 reliability_metric（含分母守卫），避免内联重复。
            dims[dim] = reliability_metric(
                compliance_lp=lp_val, compliance_peak=base
            )
            continue
        if base == 0:
            dims[dim] = 1.0
            continue
        ratio = lp_val / base
        dims[dim] = (
            ratio if dim in _LOWER_BETTER else (1.0 + (lp_val - base) / base)
        )
    return {"scenario": scenario, "method": "lp", "dimensions": dims}


def _float_or_none(value: Any) -> float | None:
    """None 透传；非 None 转 float（坏值由调用方 try/except 兜底）。"""
    return None if value is None else float(value)


def _radar_inputs(
    row: dict[str, Any],
) -> tuple[dict[str, float | None], dict[str, float | None]] | None:
    """从 ``run_peak_vs_lp`` 返回行提取五维输入（lp / peak 两侧）。

    碳排/消纳为 None（提取失败）时**透传 None**——``build_radar_record``
    的维度级缺失守卫将其输出为 JSON null（消费方可见"缺数据"），而非
    伪造 0.0（单侧缺失会把维度推向极端方向，如显示"LP 零排放"）。
    必需字段（capex/容量/合规率）缺失才返回 None。
    """
    try:
        lp_in: dict[str, float | None] = {
            "cost": float(row["lp_capex_cny"]),
            "emission": _float_or_none(row["lp_emission_tco2"]),
            "peak_mw": float(row["lp_capacity_mw"]),
            "renewable_share": _float_or_none(row["lp_renewable_share"]),
            "compliance_rate": float(row["lp_compliance_rate"]),
        }
        peak_in: dict[str, float | None] = {
            "cost": float(row["peak_capex_cny"]),
            "emission": _float_or_none(row["peak_emission_tco2"]),
            "peak_mw": float(row["peak_capacity_mw"]),
            "renewable_share": _float_or_none(row["peak_renewable_share"]),
            "compliance_rate": float(row["peak_compliance_rate"]),
        }
    except (KeyError, TypeError, ValueError):
        return None
    return lp_in, peak_in


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

DEFAULT_CITIES = ["西安", "沈阳", "济南", "乌海", "酒泉"]


# C1 五维雷达控制变量场景（Task 3 产物——同一城市同一负荷只换定容方法）。
RADAR_CITIES = ["virtual-small-001", "virtual-medium-001"]


def _run_radar() -> None:
    """C1 五维雷达：基准=传统峰值设计法=100，LP 相对值。

    对 ``RADAR_CITIES``（virtual-small / virtual-medium 两档）各跑
    ``run_peak_vs_lp``（复用现有实现），提取五维输入（投资=年化 CAPEX、
    碳排=emission 表达式求值、峰值容量=总装机 Σ、消纳=新能源供热量占比、
    可靠性=运行 LP 合规率），写 ``data/derived/benchmark_radar.json``。
    任一场景失败即非零退出（失败记录仍落盘，便于排查）。
    """
    out_dir = Path("data/derived")
    out_dir.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, object]] = []
    failed = False
    for city in RADAR_CITIES:
        logger.info("=== radar: %s ===", city)
        try:
            # 虚拟场景 compose 产物在 data/composed/virtual/（非默认 city/）。
            row = run_peak_vs_lp(
                city, city_dir=Path("data/composed/virtual") / city
            )
        except Exception as exc:
            logger.error("FAILED %s: %s", city, exc)
            records.append({"scenario": city, "status": "ERROR", "error": str(exc)})
            failed = True
            continue
        inputs = _radar_inputs(row)
        if inputs is None:
            logger.error("FAILED %s: 五维输入提取缺失（status=%s）", city, row["status"])
            records.append(
                {"scenario": city, "status": "ERROR", "error": "radar inputs missing"}
            )
            failed = True
            continue
        lp_in, peak_in = inputs
        rec = build_radar_record(scenario=city, lp=lp_in, peak=peak_in)
        records.append(rec)
        dims = rec["dimensions"]
        assert isinstance(dims, dict), "radar record 必须含 dimensions dict"
        values = (
            f"{dims[d]:.3f}" if dims[d] is not None else "null"
            for d in DIMENSIONS
        )
        logger.info("  投资=%s 碳排=%s 峰值=%s 消纳=%s 可靠=%s", *values)

    json_path = out_dir / "benchmark_radar.json"
    json_path.write_text(
        json.dumps(records, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    logger.info("Wrote %s", json_path)
    if failed:
        raise SystemExit(f"ERROR: 部分雷达场景失败（详见 {json_path}）")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "city", nargs="*", default=None,
        help="城市名（默认 5 城全跑）",
    )
    parser.add_argument("--csv", default=None, help="CSV 输出路径")
    parser.add_argument(
        "--radar", action="store_true",
        help="C1 五维雷达：virtual-small-001 / virtual-medium-001 两档，"
             "输出 data/derived/benchmark_radar.json（独立模式，忽略位置参数）",
    )
    args = parser.parse_args()

    if args.radar:
        _run_radar()
        return

    cities = args.city if args.city else DEFAULT_CITIES

    rows: list[dict[str, Any]] = []
    for city in cities:
        logger.info("=== %s ===", city)
        try:
            res = run_peak_vs_lp(city)
        except Exception as exc:
            logger.error("FAILED %s: %s", city, exc)
            rows.append({"city": city, "status": "ERROR", "error": str(exc)})
            continue
        logger.info(
            "  LP=%.2f  Peak=%.2f  savings=%s%%  wall=%.2fs",
            res["lp_cost_cny"] or 0, res["peak_cost_cny"],
            res["savings_pct"], res["wall_time_s"],
        )
        rows.append(res)

    # --- Persist JSON ------------------------------------------------------
    out_dir = Path("data/derived")
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "peak_design_comparison.json"
    json_path.write_text(
        json.dumps(rows, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    logger.info("Wrote %s", json_path)

    # --- Optional CSV ------------------------------------------------------
    if args.csv:
        _write_csv(rows, args.csv)

    # --- Pretty comparison table -------------------------------------------
    _print_table(rows)


def _write_csv(rows: list[dict[str, Any]], path: str) -> None:
    """Write a flat CSV for the per-city summary."""
    import csv

    fields = [
        "city", "status", "lp_cost_cny", "peak_cost_cny",
        "peak_capex_cny", "peak_opex_cny", "savings_pct", "wall_time_s",
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    logger.info("Wrote CSV %s", path)


def _print_table(rows: list[dict[str, Any]]) -> None:
    """Print a human-readable peak-vs-LP comparison table."""
    print("\n" + "=" * 92)
    print(f"{'城市':<6} | {'LP最优(万元)':>12} {'峰值设计(万元)':>14} "
          f"{'节省':>8} {'CAPEX':>10} {'OPEX':>10} {'墙钟(s)':>8}")
    print("-" * 92)

    savings_list: list[float] = []
    for r in rows:
        if r.get("status") == "ERROR":
            print(f"{r['city']:<6} | ERROR: {r.get('error', '')[:50]}")
            continue
        lp_wan = (r["lp_cost_cny"] or 0.0) / 1e4
        pk_wan = r["peak_cost_cny"] / 1e4
        capex_wan = r["peak_capex_cny"] / 1e4
        opex_wan = (r["peak_opex_cny"] or 0.0) / 1e4
        sav_str = f"{r['savings_pct']:+.1f}%" if r["savings_pct"] is not None else "n/a"
        print(
            f"{r['city']:<6} | {lp_wan:>12.2f} {pk_wan:>14.2f} "
            f"{sav_str:>8} {capex_wan:>10.2f} {opex_wan:>10.2f} "
            f"{r['wall_time_s']:>8.2f}"
        )
        if r["savings_pct"] is not None:
            savings_list.append(r["savings_pct"])

    if savings_list:
        avg = sum(savings_list) / len(savings_list)
        print("-" * 92)
        print(f"{'平均':<6} | {'':>12} {'':>14} {avg:>+7.1f}%")
    print("=" * 92 + "\n")


if __name__ == "__main__":
    main()
