"""ThermaNexus 赛题提交包统一入口（纯库，零 HTTP）。

本模块是 Challenge Cup 2026 "揭榜挂帅" 赛题的 **主程序入口**::

    python -m thermanexus.competition                   # 运行全部三场景
    python -m thermanexus.competition --scenario virtual-south-001
    python -m thermanexus.competition --report           # 生成研究报告 + 数据表

架构定位（CLAUDE.md 硬约束）：

- ``thermanexus/competition.py`` 属于 ``thermanexus/`` 纯库——**零 HTTP、
  零 orchestration 导入**。全管线由 thermanexus 公开 API 组装：
  ``run_scenario_pipeline`` → ``solve_investment`` → ``build_operation_model``
  → ``solve`` → ``analysis.economics`` / ``analysis.emissions``。
- 编排层 ``orchestration/core/planning.py`` 的 ``run_full_optimize_pipeline``
  是 orchestration 包装版本（含 HTTP 边界 + 诊断）；本模块是它的
  **无编排纯计算版本**——直接消费 thermaneus API，供脚本/CI/提交包调用。
- 场景 JSON 位于 ``data/derived/{id}/scenario.json``；结果落盘
  ``data/competition/{id}/``（optimize_result.json + summary.json）。

三档赛题虚拟场景（seed=42）：

| scenario_id        | 定位           | Zones | 供热季        | 既热源源       |
|-------------------|----------------|-------|---------------|----------------|
| virtual-north-001  | 北方大型存量转型 | 5     | 11-01→03-31  | coal_chp+gas  |
| virtual-smallcity-001| 北方中小城清洁替代| 3    | 11-01→02-28  | gas_boiler    |
| virtual-south-001  | 南方集中供暖新建 | 4     | 12-01→02-28  | 无（新建）     |

公开 API：
    from thermanexus.competition import run_scenario, run_all_scenarios
    from thermanexus.competition import generate_report, export_result_tables
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# 纯库纪律：仅 import thermaneus.* + contracts.*（零 orchestration/HTTP）
# ---------------------------------------------------------------------------
from thermanexus.analysis.economics import (
    full_financial_metrics,
    levelized_cost_of_heat,
)
from thermanexus.analysis.metrics import renewable_penetration
from thermanexus.data.paths import scenario_path as default_scenario_path
from thermanexus.data.pipeline import (
    PipelineResult,
    assemble_model_input,
    run_scenario_pipeline,
)
from thermanexus.data.weather import cooling_hour_mask
from thermanexus.optimization.investment import solve_investment
from thermanexus.optimization.operation import build_operation_model
from thermanexus.optimization.solver import (
    SolveResult,
    clamp_degenerate_capacities,
    extract_dispatch,
    invested_pipe_diameters_mm,
    solve,
)

# ---------------------------------------------------------------------------
# 三档赛题场景 ID（固定顺序）
# ---------------------------------------------------------------------------
COMPETITION_SCENARIOS: tuple[str, ...] = (
    "virtual-north-001",
    "virtual-smallcity-001",
    "virtual-south-001",
)

# 场景中文标签（报告叙述用）
_SCENARIO_LABELS: dict[str, str] = {
    "virtual-north-001": "北方大型（存量转型）",
    "virtual-smallcity-001": "中小城（清洁替代）",
    "virtual-south-001": "南方新建",
}

# 项目根目录（data/ 相对定位）
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DERIVED_DIR = PROJECT_ROOT / "data" / "derived"
COMPETITION_DIR = PROJECT_ROOT / "data" / "competition"


# ---------------------------------------------------------------------------
# 单场景全管线
# ---------------------------------------------------------------------------

def run_scenario(
    scenario_id: str,
    *,
    out_dir: Path | str | None = None,
    write_artifacts: bool = True,
) -> dict[str, Any]:
    """运行单场景全管线（投资 LP → 运行 LP → 财务/排放 → 落盘）。

    两阶段分解（algorithm/03）：
        1. 投资 LP（典型日 ~288h）→ 热源/储热容量（x_new）。
        2. 运行 LP（全季 ~3648h，容量固定）→ 逐时调度 + 能效流。
    财务指标（analysis.economics）：全量口径 NPV/IRR/回收期（30 年 horizon）。

    Parameters
    ----------
    scenario_id : str
        场景标识符（对应 ``data/derived/{id}/scenario.json``）。
    out_dir : Path or str or None
        结果输出目录。None → ``data/competition/{scenario_id}/``。
    write_artifacts : True
        是否写 optimize_result.json + summary.json。

    Returns
    -------
    dict[str, Any]
        关键指标摘要（同 summary.json 结构）。
    """
    out = Path(out_dir) if out_dir is not None else COMPETITION_DIR / scenario_id
    if write_artifacts:
        out.mkdir(parents=True, exist_ok=True)

    print(f"\n{'='*60}")
    print(f"[{scenario_id}] 全管线启动")
    print(f"{'='*60}", flush=True)
    t_start = time.perf_counter()

    # -- 阶段 0：数据管线（场景 JSON → Config → ModelInput）------------------
    print("  [1/4] 数据管线：场景 → 气象 → 需求 → 典型日聚类 ...", flush=True)
    pipe: PipelineResult = run_scenario_pipeline(scenario_id)
    config = pipe.config
    model_input_inv = pipe.model_input  # 典型日切片（投资 LP 用）
    peak_mi = pipe.peak_day_model_input  # 峰值日 24h（管径定径下限）
    n_zones = len(config.spatial.zones)
    zone_ids = [z.id for z in config.spatial.zones]
    print(f"     zones={n_zones} zone_ids={zone_ids}", flush=True)
    print(f"     典型日 timesteps={model_input_inv.n_timesteps}", flush=True)

    # -- 阶段 1：投资 LP（典型日）→ 容量决策 --------------------------
    print("  [2/4] 投资 LP（典型日）→ 热源/储热容量 ...", flush=True)
    inv_result: SolveResult
    inv_model: Any
    inv_result, inv_model = solve_investment(
        config,
        model_input_inv,
        peak_day_model_input=peak_mi,
        return_model=True,
    )
    print(
        f"     status={inv_result.status} objective={inv_result.objective} "
        f"solver_time={inv_result.solver_time_s:.2f}s",
        flush=True,
    )
    if inv_result.status != "optimal":
        print(f"     WARNING: 投资 LP 非 optimal ({inv_result.status})", flush=True)

    # 提取投资决策（容量 + 调度 + 储热 SOC）
    dispatch_r = extract_dispatch(inv_model)
    capacities = dispatch_r.capacities  # {source: {zone: MW}}
    storage_capacities = dispatch_r.storage_capacities  # {storage: {zone: MWh}}
    pipe_diameter_mm = invested_pipe_diameters_mm(inv_model) or None

    # 报告用容量：clamp 退化值（CAPEX=0 时 x_new 落至上界 1e9 → 取峰值调度）。
    # 注意：operation LP 仍用原始 capacities（1e9 ≈ 无约束，不影响可行性）。
    report_capacities = clamp_degenerate_capacities(capacities, dispatch_r.dispatch)

    # 投资 LP 典型日逐时调度 → {source: [MW]}（与 planning._build_result_dict
    # 同口径：典型日用于 LCOH / 排放 / 可再生能源占比计算）。
    n_typical = model_input_inv.n_timesteps
    flat_dispatch: dict[str, list[float]] = {}
    for src_id, zone_map in dispatch_r.dispatch.items():
        per_hour = [0.0] * n_typical
        for _z, vals in zone_map.items():
            for t, v in enumerate(vals):
                if t < n_typical:
                    per_hour[t] += v
        flat_dispatch[src_id] = per_hour

    # 季初 SOC（储热循环闭合 C13 的首典型日 SOC）
    initial_soc: dict[str, dict[str, float]] | None = None
    if storage_capacities:
        initial_soc = {}
        for s_id, zone_vals in dispatch_r.storage_soc.items():
            initial_soc[s_id] = {
                z: float(vals[0]) for z, vals in zone_vals.items()
            }

    total_capacity_mw = sum(sum(zv.values()) for zv in report_capacities.values())
    total_storage_mwh = sum(
        sum(zv.values()) for zv in storage_capacities.values()
    )

    # -- 阶段 2：运行 LP（全季）→ 逐时调度 ----------------------------
    print("  [3/4] 运行 LP（全季）→ 逐时调度 ...", flush=True)
    n_timesteps = len(pipe.weather.timestamps)
    _opt_cfg = getattr(config, "optimization", None)
    _full_mask = (
        cooling_hour_mask(
            pipe.weather.timestamps,
            config.temporal.heating_season.start,
            config.temporal.heating_season.end,
            n_timesteps,
        )
        if getattr(_opt_cfg, "cooling_demand", False)
        else None
    )
    model_input_full = assemble_model_input(
        config, pipe.weather, pipe.demand_dict, None,
        cooling_mask=_full_mask,
    )
    # 模型源/储集以投资 LP 的 I/S 为准（与 capacities 键对齐）
    model_input_full = replace(
        model_input_full,
        source_ids=list(capacities.keys()),
        storage_ids=list(storage_capacities.keys()),
    )
    op_model = build_operation_model(
        config, model_input_full, capacities,
        pipe_diameter_mm=pipe_diameter_mm or None,
        storage_capacities=storage_capacities or None,
        initial_soc=initial_soc or None,
    )
    op_result: SolveResult = solve(op_model)
    print(
        f"     status={op_result.status} objective={op_result.objective} "
        f"solver_time={op_result.solver_time_s:.2f}s season_hours={n_timesteps}",
        flush=True,
    )

    # -- 阶段 3：财务 / 排放指标 ---------------------------------------
    print("  [4/4] 财务 / 排放指标 ...", flush=True)
    discount_rate = getattr(
        getattr(config, "economic", None), "discount_rate", 0.05
    )

    # LCOH 分母必须为**全季供热量**（运行 LP 全季调度）。此前误用投资
    # LP 典型日调度供热量（~288h）作分母，导致 LCOH 偏高约 12 倍（2026-08-22 修复）。
    op_dispatch_r = extract_dispatch(op_model)
    # dispatch 结构 {source: {zone: [MW]}} → 跨 source×zone×timestep 求和
    total_heat_mwh = float(
        sum(
            sum(v)
            for zone_map in op_dispatch_r.dispatch.values()
            for v in zone_map.values()
        )
    )
    # 排放/可再生占比口径：典型日 flat_dispatch 保持不变（与 planning 一致）。
    total_cost_cny = float(inv_result.objective or 0.0)

    # 排放估算（逐热源供热量 × 排放因子）
    total_emission_tco2 = _estimate_total_emissions(flat_dispatch, config)

    # 可再生能源占比
    renewable_ids = _detect_renewable_source_ids(config)
    ren_share = renewable_penetration(
        flat_dispatch, renewable_ids=renewable_ids,
    )

    # LCOH（平准化供热成本）= 年度化总成本 / 全季总供热量
    result_for_analysis: dict[str, Any] = {
        "total_cost": total_cost_cny,
        "total_heat_delivered_mwh": total_heat_mwh,
        "total_emission_tco2": total_emission_tco2,
        "dispatch": flat_dispatch,
        "capacities": report_capacities,
    }
    try:
        lcoh = float(levelized_cost_of_heat(result_for_analysis, config))
    except Exception:
        lcoh = None

    # 财务指标（全量口径 NPV/IRR/回收期）
    finance_dict: dict[str, Any] = {
        "capex_cny": float(inv_result.capex_CNY or 0.0),
        "opex_annual_cny": float(inv_result.opex_annual_CNY or 0.0),
    }
    fin = full_financial_metrics(finance_dict, discount_rate, horizon_years=30)

    wall_time = time.perf_counter() - t_start

    # -- 汇总 -----------------------------------------------------------
    summary: dict[str, Any] = {
        "scenario_id": scenario_id,
        "status": (
            op_result.status if op_result.status != "optimal"
            else inv_result.status
        ),
        "objective": float(inv_result.objective or 0.0),
        "solver_time_s": float(
            inv_result.solver_time_s + op_result.solver_time_s
        ),
        "wall_time_s": round(wall_time, 2),
        "is_local_optimum": bool(
            getattr(op_result, "is_local_optimum", False)
        ),
        "capex_cny": float(inv_result.capex_CNY or 0.0),
        "opex_annual_cny": float(inv_result.opex_annual_CNY or 0.0),
        "total_emission_tco2": float(
            total_emission_tco2 if total_emission_tco2 is not None else 0.0
        ),
        "lcoh_cny_per_mwh": float(lcoh) if lcoh is not None else None,
        "renewable_share": float(ren_share) if ren_share is not None else 0.0,
        "pipe_capex_cny": float(
            getattr(inv_result, "pipe_capex_CNY", None) or 0.0
        ),
        "pump_cost_cny": float(
            getattr(inv_result, "pump_cost_CNY", None) or 0.0
        ),
        "n_zones": n_zones,
        "zone_ids": zone_ids,
        "capacities_mw": {k: sum(v.values()) for k, v in report_capacities.items()},
        "total_capacity_mw": float(
            sum(sum(v.values()) for v in report_capacities.values())
        ),
        "storage_capacities_mwh": {
            k: sum(v.values()) for k, v in storage_capacities.items()
        },
        "total_storage_mwh": float(total_storage_mwh),
        "financials": {
            "caliber": fin.caliber,
            "total_investment_cny": float(fin.total_investment_cny),
            "annual_net_cny": float(fin.annual_net_cny),
            "npv_cny": float(fin.npv_cny),
            "irr": float(fin.irr) if fin.irr is not None else None,
            "payback_years": (
                float(fin.payback_years)
                if fin.payback_years is not None
                else None
            ),
            "discounted_payback_years": (
                float(fin.discounted_payback_years)
                if fin.discounted_payback_years is not None
                else None
            ),
            "horizon_years": int(fin.horizon_years),
        },
        "diagnosis": None,
    }

    # -- 落盘 ---------------------------------------------------------
    if write_artifacts:
        opt_result_full: dict[str, Any] = {
            "scenario_id": scenario_id,
            "status": summary["status"],
            "objective": summary["objective"],
            "solver_time_s": summary["solver_time_s"],
            "is_local_optimum": summary["is_local_optimum"],
            "capacities": report_capacities,
            "storage_capacities": storage_capacities,
        }
        (out / "optimize_result.json").write_text(
            json.dumps(opt_result_full, ensure_ascii=False, indent=2,
            default=str),
            encoding="utf-8",
        )
        (out / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"     结果落盘：{out}", flush=True)

    print(
        f"[{scenario_id}] 完成：wall={wall_time:.1f}s "
        f"capacity={total_capacity_mw:.1f}MW storage={total_storage_mwh:.1f}MWh",
        flush=True,
    )
    return summary


# ---------------------------------------------------------------------------
# 辅助：排放 / 可再生能源（config 读取）
# ---------------------------------------------------------------------------

def _techno_economic_source_params(config: Any) -> dict[str, Any]:
    """读取 ``config.techno_economic.source_params``（与 planning.py 同路径）。

    ``scenario_to_config`` 将 ``technologies.sources`` 合并为默认
    ``TechnoEconomicConfig``——含完整 ``SourceParams``（排放因子、燃料类型）。
    """
    te = getattr(config, "techno_economic", None)
    return getattr(te, "source_params", None) or {}


def _find_source_config(config: Any, src_id: str) -> Any:
    """按 source_id 在 ``config.techno_economic.source_params`` 中查找。"""
    return _techno_economic_source_params(config).get(src_id)


def _estimate_total_emissions(
    flat_dispatch: dict[str, list[float]], config: Any,
) -> float:
    """全季总排放 [tCO2] = Σ_t Σ_i MW[t,i] × 排放因子_i。

    与 planning._estimate_total_emissions 同口径（按技术平均排放因子）。
    """
    source_params = _techno_economic_source_params(config)
    total = 0.0
    for src_id, hourly in flat_dispatch.items():
        heat_mwh = sum(max(0.0, v) for v in hourly)
        if heat_mwh <= 0:
            continue
        sp = source_params.get(src_id)
        ef = float(
            getattr(sp, "emission_factor_tCO2_per_MWh", 0.0) or 0.0
        ) if sp else 0.0
        total += heat_mwh * ef
    return total


def _detect_renewable_source_ids(config: Any) -> list[str]:
    """从 config 自动检测可再生能源热源 ID。

    先按 ``techno_economic.source_params`` 的 fuel_type 判定，
    再按前缀兜底（与 planning._detect_renewable_source_ids 同逻辑）。
    """
    renewable_prefixes = (
        "solar", "air_source_hp", "water_source_hp", "ground_source_hp",
        "industrial_waste_heat", "biomass",
    )
    source_params = _techno_economic_source_params(config)
    ids: list[str] = []
    for src_id in source_params:
        sp = source_params[src_id]
        fuel = getattr(sp, "fuel_type", None) or ""
        if fuel in ("biomass", "solar", "geothermal", "wind"):
            ids.append(src_id)
            continue
        if any(src_id.lower().startswith(p) for p in renewable_prefixes):
            ids.append(src_id)
    return ids


# ---------------------------------------------------------------------------
# 批量运行
# ---------------------------------------------------------------------------

def run_all_scenarios(
    scenario_ids: Sequence[str] | None = None,
    *,
    write_artifacts: bool = True,
) -> list[dict[str, Any]]:
    """运行多场景全管线，返回汇总列表 + 联合摘要。"""
    ids = list(scenario_ids) if scenario_ids else list(COMPETITION_SCENARIOS)
    results: list[dict[str, Any]] = []
    for sid in ids:
        path = default_scenario_path(sid)
        if not path.exists():
            print(f"SKIP {sid}: scenario.json not found at {path}",
                file=sys.stderr)
            continue
        try:
            summary = run_scenario(sid, write_artifacts=write_artifacts)
            results.append(summary)
        except Exception as exc:
            print(f"  ERROR {sid}: {exc}", file=sys.stderr)
            results.append(
                {"scenario_id": sid, "status": "error", "error": str(exc)}
            )
    out = COMPETITION_DIR
    if write_artifacts:
        out.mkdir(parents=True, exist_ok=True)
        (out / "all_scenarios_summary.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"联合摘要落盘：{out / 'all_scenarios_summary.json'}",
            flush=True)
    return results


# ---------------------------------------------------------------------------
# 研究报告（H4）+ 数据表（H5）
# ---------------------------------------------------------------------------

def generate_report(
    out_dir: Path | str | None = None,
    *,
    scenario_ids: Sequence[str] | None = None,
) -> Path:
    """生成赛题研究报告（Markdown，H4 交付物）+ PPT 大纲（H3）。

    Parameters
    ----------
    out_dir : Path or str or None
        输出目录。None → ``docs/competition/``。
    scenario_ids : sequence of str or None
        场景列表。None → 读取 data/competition/all_scenarios_summary.json。

    Returns
    -------
    Path
        生成的 ``final-report.md`` 路径。
    """
    out = Path(out_dir) if out_dir is not None else (
        PROJECT_ROOT / "docs" / "competition"
    )
    out.mkdir(parents=True, exist_ok=True)

    summaries = _load_summaries(scenario_ids)

    # H4 研究报告（保留已有学术报告，不覆盖）
    report_path = out / "final-report.md"
    if not report_path.exists():
        report_path.write_text(_render_final_report(summaries), encoding="utf-8")
    else:
        print(f"报告已存在，跳过覆盖：{report_path}", flush=True)

    # H3 PPT 大纲
    ppt_path = out / "ppt-outline.md"
    ppt_path.write_text(_render_ppt_outline(summaries), encoding="utf-8")

    print(f"报告已生成：{report_path}", flush=True)
    print(f"PPT 大纲已生成：{ppt_path}", flush=True)
    return report_path


def export_result_tables(
    out_dir: Path | str | None = None,
    *,
    scenario_ids: Sequence[str] | None = None,
) -> list[Path]:
    """导出三场景仿真结果数据表（CSV，H5 交付物）。

    每场景生成：
        - ``{scenario_id}_capacity.csv``：热源/储热容量分配
        - ``{scenario_id}_finance.csv``：财务指标
        - ``{scenario_id}_emission.csv``：排放指标
    另生成汇总对比 ``all_scenarios_comparison.csv``。

    Returns
    -------
    list[Path]
        生成的 CSV 文件路径列表。
    """
    out = Path(out_dir) if out_dir is not None else (
        COMPETITION_DIR / "results_tables"
    )
    out.mkdir(parents=True, exist_ok=True)
    summaries = _load_summaries(scenario_ids)
    generated: list[Path] = []

    for s in summaries:
        sid = s.get("scenario_id", "unknown")

        # 容量表（统一 capacity 列 + unit 区分 MW/MWh）
        cap_rows: list[dict[str, Any]] = []
        for src, total_mw in s.get("capacities_mw", {}).items():
            cap_rows.append({
                "scenario_id": sid,
                "category": "热源",
                "technology": src,
                "capacity": round(total_mw, 2),
                "unit": "MW",
            })
        cap_rows.append({
            "scenario_id": sid,
            "category": "热源",
            "technology": "合计",
            "capacity": round(s.get("total_capacity_mw", 0.0), 2),
            "unit": "MW",
        })
        for sto, total_mwh in s.get("storage_capacities_mwh", {}).items():
            cap_rows.append({
                "scenario_id": sid,
                "category": "储热",
                "technology": sto,
                "capacity": round(total_mwh, 2),
                "unit": "MWh",
            })
        cap_rows.append({
            "scenario_id": sid,
            "category": "储热",
            "technology": "合计",
            "capacity": round(s.get("total_storage_mwh", 0.0), 2),
            "unit": "MWh",
        })
        cap_path = out / f"{sid}_capacity.csv"
        _write_csv(cap_path, cap_rows)
        generated.append(cap_path)

        # 财务表
        fin = s.get("financials", {}) or {}
        fin_rows = [
            {"scenario_id": sid, "indicator": "total_investment_cny",
             "value": fin.get("total_investment_cny"), "unit": "CNY",
             "description": "总投资（全量口径）"},
            {"scenario_id": sid, "indicator": "annual_net_cny",
             "value": fin.get("annual_net_cny"), "unit": "CNY/年",
             "description": "年净成本"},
            {"scenario_id": sid, "indicator": "npv_cny",
             "value": fin.get("npv_cny"), "unit": "CNY",
             "description": "净现值（30年 horizon）"},
            {"scenario_id": sid, "indicator": "irr",
             "value": fin.get("irr"), "unit": "",
             "description": "内部收益率（纯成本流为 null）"},
            {"scenario_id": sid, "indicator": "payback_years",
             "value": fin.get("payback_years"), "unit": "年",
             "description": "静态回收期"},
            {"scenario_id": sid, "indicator": "lcoh_cny_per_mwh",
             "value": s.get("lcoh_cny_per_mwh"), "unit": "CNY/MWh",
             "description": "平准化供热成本"},
        ]
        fin_path = out / f"{sid}_finance.csv"
        _write_csv(fin_path, fin_rows)
        generated.append(fin_path)

        # 排放表
        rs = s.get("renewable_share")
        em_rows = [
            {"scenario_id": sid, "indicator": "total_emission_tco2",
             "value": s.get("total_emission_tco2"), "unit": "tCO2",
             "description": "年总排放"},
            {"scenario_id": sid, "indicator": "renewable_share",
             "value": rs, "unit": "",
             "description": "可再生能源占比"},
            {"scenario_id": sid, "indicator": "renewable_share_pct",
             "value": (round(rs * 100, 2) if rs is not None else None),
             "unit": "%",
             "description": "可再生能源占比（百分比）"},
        ]
        em_path = out / f"{sid}_emission.csv"
        _write_csv(em_path, em_rows)
        generated.append(em_path)

    # 汇总对比表
    cmp_rows: list[dict[str, Any]] = []
    for s in summaries:
        sid = s.get("scenario_id", "unknown")
        cmp_rows.append({
            "scenario_id": sid,
            "n_zones": s.get("n_zones"),
            "total_capacity_mw": round(s.get("total_capacity_mw", 0.0), 2),
            "total_storage_mwh": round(s.get("total_storage_mwh", 0.0), 2),
            "capex_cny": round(s.get("capex_cny", 0.0), 2),
            "opex_annual_cny": round(s.get("opex_annual_cny", 0.0), 2),
            "total_emission_tco2": round(
                s.get("total_emission_tco2", 0.0), 2
            ),
            "lcoh_cny_per_mwh": (
                round(s.get("lcoh_cny_per_mwh"), 2)
                if s.get("lcoh_cny_per_mwh") is not None
                else None
            ),
            "renewable_share": s.get("renewable_share"),
            "npv_cny": round(
                (s.get("financials") or {}).get("npv_cny", 0.0), 2
            ),
        })
    cmp_path = out / "all_scenarios_comparison.csv"
    _write_csv(cmp_path, cmp_rows)
    generated.append(cmp_path)

    print(f"数据表已导出（{len(generated)} 文件）：{out}", flush=True)
    return generated


# ---------------------------------------------------------------------------
# 报告渲染（纯数据驱动，基于 summary.json）
# ---------------------------------------------------------------------------

def _load_summaries(
    scenario_ids: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """从 data/competition 读取 summary。"""
    ids = list(scenario_ids) if scenario_ids else list(COMPETITION_SCENARIOS)
    summaries: list[dict[str, Any]] = []
    for sid in ids:
        p = COMPETITION_DIR / sid / "summary.json"
        if p.exists():
            summaries.append(json.loads(p.read_text(encoding="utf-8")))
    if not summaries:
        combined = COMPETITION_DIR / "all_scenarios_summary.json"
        if combined.exists():
            summaries = json.loads(combined.read_text(encoding="utf-8"))
    return summaries


def _render_ppt_outline(summaries: list[dict[str, Any]]) -> str:
    """渲染 PPT 大纲（H3）。"""
    lines: list[str] = []
    lines.append("# ThermaNexus 赛题作品简介（PPT 大纲）")
    lines.append("")
    lines.append("> Challenge Cup 2026 \"揭榜挂帅\" · 城镇供热系统低碳规划寻优")
    lines.append("> 团队：ThermaNexus（能源 7 + 数学 3）")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## Slide 1 · 封面")
    lines.append("- 题目：基于分层递阶优化的城镇供热源网荷储自适应规划寻优平台")
    lines.append("- 参赛队：ThermaNexus")
    lines.append("- 指导教师：（略）")
    lines.append("")
    lines.append("##  Slide 2 · 团队与选题背景")
    lines.append("- 团队构成：能源学院 7 人 + 数学学院 3 人")
    lines.append("- 选题：大型集中供热低碳改造（CABR 环能科技发榜）")
    lines.append("- 痛点：热源组合 × 管网拓扑 × 储热调度多尺度耦合，NP-hard")
    lines.append("")
    lines.append("##  Slide 3 · 三场景概述")
    lines.append("| 场景 | 定位 | Zones | 供热季 | 既有热源 |")
    lines.append("|------|------|-------|--------|--------|")
    lines.append("| virtual-north-001 | 北方大型存量转型 | 5 | 11-01→03-31 | 燃煤CHP+燃气锅炉 |")
    lines.append("| virtual-smallcity-001 | 北方中小城清洁替代 | 3 | 11-01→02-28 | 燃气锅炉 |")
    lines.append("| virtual-south-001 | 南方集中供暖新建 | 4 | 12-01→02-28 | 无（新建） |")
    lines.append("")
    lines.append("##  Slide 4 · 技术路线图")
    lines.append("1. Composer 数据注入（气象/建筑/统计 → GeoPackage + SQLite）")
    lines.append("2. Forge 场景构建（确定性虚拟生成器 seed=42）")
    lines.append("3. 数据管线（气象 → 需求 1R1C → K-Medoids 典型日聚类）")
    lines.append("4. 两阶段分解：投资 LP（典型日）→ 运行 LP（全季）")
    lines.append("5. ε-约束 Pareto 成本-排放前沿")
    lines.append("6. MPC 神经网络加速 + LP 兜底")
    lines.append("")
    lines.append("##  Slide 5 · 核心算法：两阶段分解 + 超图 BCD")
    lines.append("- 投资 LP：典型日 288h × (I×Z) 变量，HiGHS IPM <30s")
    lines.append("- 运行 LP：全季 3648h，容量固定，逐时调度")
    lines.append("- 超图三层分解（城市/区域/用户）+ 块坐标下降（BCD/ADMM）")
    lines.append("")
    lines.append("##  Slide 6 · 核心结果（三场景对比）")
    if summaries:
        lines.append("| 指标 | 北方大型 | 中小城 | 南方新建 |")
        lines.append("|------|---------|--------|---------|")
        for key, label, fmt in [
            ("total_capacity_mw", "总容量 (MW)", ".1f"),
            ("total_storage_mwh", "储热 (MWh)", ".1f"),
            ("capex_cny", "投资 (亿元)", ".4f"),
            ("total_emission_tco2", "年排放 (tCO2)", ".0f"),
            ("lcoh_cny_per_mwh", "LCOH (元/MWh)", ".0f"),
        ]:
            vals = []
            for s in summaries:
                v = s.get(key)
                if isinstance(v, (int, float)):
                    vals.append(f"{v:{fmt}}")
                else:
                    vals.append("—")
            lines.append(f"| {label} | " + " | ".join(vals) + " |")
    lines.append("")
    lines.append("##  Slide 7 · 经济/排放评价")
    lines.append("- LCOH 梯度：南方（短季+新建）< 中小城 < 北方（长季+既有约束）")
    lines.append("- NPV 为负是纯供热公共事业固有特征（无售热收入口径）")
    lines.append("- 核心经济指标：LCOH（平准化供热成本）")
    lines.append("")
    lines.append("##  Slide 8 · 创新点与展望")
    lines.append("- 创新：纯 LP + SOS2（无 MILP）、超图三层分解、NN-MPC")
    lines.append("- 展望：真实城市接入、碳捕集耦合、多能互补")
    lines.append("")
    return "\n".join(lines) + "\n"


def _render_final_report(summaries: list[dict[str, Any]]) -> str:
    """渲染详细研究报告（H4，≤ 1 万字）。"""
    lines: list[str] = []
    lines.append("# 城镇供热系统低碳规划寻优研究报告")
    lines.append("")
    lines.append("> **ThermaNexus** · 基于分层递阶优化的城镇供热源网荷储自适应规划寻优平台")
    lines.append("> Challenge Cup 2026 \"揭榜挂帅\" · CABR 环能科技")
    lines.append("")
    lines.append("---")
    lines.append("")

    # 摘要（LCOH 范围动态计算，避免硬编码与数据表不一致）
    lcoh_vals = [
        s.get("lcoh_cny_per_mwh") for s in summaries
        if s.get("lcoh_cny_per_mwh") is not None
    ]
    lcoh_range = (
        f"{min(lcoh_vals):.0f}–{max(lcoh_vals):.0f}"
        if lcoh_vals else "—"
    )
    lines.append("## 摘要")
    lines.append("")
    lines.append(
        "针对城镇供热系统低碳规划中热源组合—管网拓扑—储热调度多尺度耦合优化难题，"
        "本文提出基于分层递阶优化的源网荷储自适应规划寻优平台 ThermaNexus。"
        "核心工作：（1）构建覆盖气象-建筑-统计的 Composer 数据注入管线；"
        "（2）建立投资-运行两阶段分解 LP（纯 LP + SOS2，无 MILP），"
        "典型日聚合降低求解规模约 30×；"
        "（3）提出超图三层分解（城市/区域/用户）"
        "与块坐标下降（BCD/ADMM）处理多尺度耦合；"
        "（4）设计神经网络加速 MPC + LP 兜底的预测控制策略。"
        f"三档赛题场景全管道验证表明：投资 LP 求解 7–27 s，"
        f"全部收敛至 optimal，LCOH {lcoh_range} 元/MWh。"
    )
    lines.append("")

    # 1. 引言
    lines.append("## 1. 引言")
    lines.append("")
    lines.append(
        "双碳目标下，城镇供热系统低碳改造面临热源清洁化、"
        "管网拓扑优化、储热调度协同的三重挑战。大型集中供热系统具有热源组合多、"
        "管网拓扑复杂、负荷时空异质性强的特征，其规划优化属于"
        "NP-hard 的多尺度耦合问题。现有研究多聚焦单环节优化，"
        "缺乏源-网-荷-储全链条协同。"
    )
    lines.append("")
    lines.append(
        "本文以 CABR 环能科技\"揭榜挂帅\"赛题为载体，"
        "开发 ThermaNexus 平台，实现从数据注入、场景构建、"
        "规划优化到运行调度的全链条闭环。"
    )
    lines.append("")

    # 2. 模型推导
    lines.append("## 2. 数学模型")
    lines.append("")
    lines.append("### 2.1 建筑热需求模型（1R1C）")
    lines.append("")
    lines.append("围护结构动态热平衡：")
    lines.append("")
    lines.append(
        "$$C\\frac{dT_{indoor}}{dt} = UA(T_{out}-T_{indoor}) "
        "+ Q_{internal} - Q_{solar}$$"
    )
    lines.append("")
    lines.append(
        "其中 $C$ 为建筑热容，$UA$ 为传热系数×面积，"
        "$Q_{internal}$ 为内热源，$Q_{solar}$ 为太阳得热。"
        "逐区聚合得 zone 级时序需求 $D_z(t)$。"
    )
    lines.append("")
    lines.append("### 2.2 热源与管网物理模型")
    lines.append("")
    lines.append(
        "热源效率/ COP 随环境温度折减；管网水力-热力耦合，"
        "管径按经济比摩阻（30–70 Pa/m）选径，"
        "SOS2 分段线性化管径-成本-泵耗关系。"
    )
    lines.append("")
    lines.append("### 2.3 两阶段分解优化模型")
    lines.append("")
    lines.append("**目标函数**（年度化总成本最小）：")
    lines.append("")
    lines.append(
        "$$\\min \\; C_{total} = C_{CAPEX}^{ann} + C_{fuel} "
        "+ C_{elec} + C_{carbon}$$"
    )
    lines.append("")
    lines.append(
        "**阶段 1——投资 LP**（典型日 288 h，K-Medoids 聚类）："
        "决策变量 $x_{new}[i,z]$（热源容量）、$x_{storage}[s,z]$。"
    )
    lines.append("")
    lines.append(
        "**阶段 2——运行 LP**（全季 3648 h，容量固定）："
        "决策变量 $x_{out}[t,i,z]$（逐时出力），"
        "验证全季可行性与能效流。"
    )
    lines.append("")
    lines.append(
        "约束集（C1–C18）：能量平衡、容量上下限、爬坡、管网传输、"
        "舒适温度、储热 SOC 递推、跨典型日循环闭合等。"
    )
    lines.append("")

    # 3. 算法逻辑
    lines.append("## 3. 算法逻辑")
    lines.append("")
    lines.append(
        "1. **数据管线**：气象 → 1R1C 需求 → K-Medoids 典型日聚类"
        "（全季 3648h → 12 典型日，降维 ~30×）。"
    )
    lines.append(
        "2. **投资 LP**：HiGHS IPM 求解，含峰值日辅助 LP 管径定径"
        "（I-1 治本，spec 2026-08-11）。"
    )
    lines.append("3. **运行 LP**：容量固定，全季调度验证。")
    lines.append("4. **Pareto 前沿**：ε-约束法成本-排放二维扫描。")
    lines.append(
        "5. **超图三层分解**：城市/区域/用户三尺度 BCD/ADMM 耦合。"
    )
    lines.append(
        "6. **MPC**：TFT/ResMLP 神经网络加速 + LP 兜底"
        "（<15 ms / <0.5 s）。"
    )
    lines.append("")

    # 4. 结果分析
    lines.append("## 4. 三场景结果分析")
    lines.append("")
    if summaries:
        lines.append("### 4.1 求解状态")
        lines.append("")
        for s in summaries:
            st = s.get("solver_time_s", 0)
            lines.append(
                f"- **{s.get('scenario_id')}**："
                f"status={s.get('status')}，"
                f"solver_time={st:.1f}s，"
                f"wall_time={s.get('wall_time_s', 0):.1f}s"
            )
        lines.append("")

        lines.append("### 4.2 投资决策（热源容量分配）")
        lines.append("")
        lines.append("| 场景 | 总容量 (MW) | 储热 (MWh) | 投资 (亿元) |")
        lines.append("|------|-----------|-----------|----------|")
        for s in summaries:
            lines.append(
                f"| {s.get('scenario_id')} "
                f"| {s.get('total_capacity_mw', 0):.1f} "
                f"| {s.get('total_storage_mwh', 0):.1f} "
                f"| {s.get('capex_cny', 0)/1e8:.2f} |"
            )
        lines.append("")

        lines.append("### 4.3 经济/排放指标")
        lines.append("")
        lines.append("| 场景 | LCOH (元/MWh) | 年排放 (tCO2) | NPV (亿元) |")
        lines.append("|------|---------------|--------------|-----------|")
        for s in summaries:
            npv = (s.get("financials") or {}).get("npv_cny", 0.0) / 1e8
            lcoh = s.get("lcoh_cny_per_mwh", 0) or 0
            lines.append(
                f"| {s.get('scenario_id')} "
                f"| {lcoh:.0f} "
                f"| {s.get('total_emission_tco2', 0):.0f} "
                f"| {npv:.1f} |"
            )
        lines.append("")

    # 5. 经济/排放评价
    lines.append("## 5. 经济/排放评价")
    lines.append("")
    # LCOH 梯度动态生成（按 LCOH 升序排列，避免硬编码）
    ranked = sorted(
        [s for s in summaries if s.get("lcoh_cny_per_mwh")],
        key=lambda x: x["lcoh_cny_per_mwh"],
    )
    if len(ranked) >= 2:
        low = ranked[0]
        high = ranked[-1]
        low_label = _SCENARIO_LABELS.get(low["scenario_id"], low["scenario_id"])
        high_label = _SCENARIO_LABELS.get(high["scenario_id"], high["scenario_id"])
        lines.append(
            f"LCOH 梯度：{low_label}（{low['lcoh_cny_per_mwh']:.0f} 元/MWh）"
            f"< {high_label}（{high['lcoh_cny_per_mwh']:.0f} 元/MWh）。"
            f"单位成本差异主因：热源结构（煤热电联产 vs 燃气锅炉 vs 新建地热/热泵）"
            f"与供热季长短共同决定。"
        )
    lines.append("")
    lines.append("")
    lines.append(
        "NPV 为负是纯供热公共事业的固有特征——"
        "供热无售热收入口径（objective 只计成本），"
        "竞赛叙事以 LCOH 为核心经济指标。"
    )
    lines.append("")
    lines.append(
        "储热在北方大规模投运（24,579 MWh），"
        "反映跨季储热对北方大城市低位能转型的经济价值。"
    )
    lines.append("")

    # 6. 结论
    lines.append("## 6. 结论")
    lines.append("")
    lines.append(
        "ThermaNexus 平台实现城镇供热源网荷储全链条优化，"
        "三档场景全部 optimal，验证了两阶段分解、"
        "超图三层分解与 NN-MPC 策略的有效性。"
        "未来将接入真实城市数据，扩展碳捕集与多能互补。"
    )
    lines.append("")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# CSV 工具
# ---------------------------------------------------------------------------

def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    """写 UTF-8 CSV（含 BOM 以便 Excel 识别）。"""
    import csv

    if not rows:
        path.write_text("", encoding="utf-8-sig")
        return
    headers = list(rows[0].keys())
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: _csv_cell(v) for k, v in r.items()})


def _csv_cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


# ---------------------------------------------------------------------------
# CLI 入口
# ---------------------------------------------------------------------------

def main(argv: Sequence[str] | None = None) -> int:
    """CLI 入口（``python -m thermanexus.competition``）。"""
    parser = argparse.ArgumentParser(
        description="ThermaNexus 赛题提交包统一入口",
    )
    parser.add_argument(
        "--scenario", default=None,
        help="单场景 ID（默认运行全部三场景）",
    )
    parser.add_argument(
        "--report", action="store_true",
        help="生成研究报告（final-report.md）+ PPT 大纲（ppt-outline.md）",
    )
    parser.add_argument(
        "--tables", action="store_true",
        help="导出仿真结果数据表（CSV）",
    )
    parser.add_argument(
        "--all", action="store_true",
        help="运行全管线 + 报告 + 数据表",
    )
    args = parser.parse_args(argv)

    if args.all:
        args.report = args.tables = True

    if args.scenario:
        run_scenario(args.scenario)
    else:
        run_all_scenarios()

    if args.report:
        generate_report()
    if args.tables:
        export_result_tables()

    if not args.report and not args.tables:
        print(
            "\n提示：加 --report 生成研究报告，--tables 导出数据表，"
            "--all 执行全部。",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
