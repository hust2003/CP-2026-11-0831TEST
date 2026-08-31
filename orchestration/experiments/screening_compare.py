"""S9-screening — 技术组合遍历：离散-连续双层筛选（赛题 L19）。

对单档场景枚举离散技术开关变体（笛卡尔积），每变体跑投资 LP + ε-约束
Pareto 扫描（n 点，含全季峰值日管径下限注入），``merge_pareto_frontiers``
聚合跨变体全局 Pareto 前沿——"自动生成海量技术组合 → 双目标筛选最优解集"
（spec §5B.1 / DECISIONS.md D49；旧 xian-001 实证见
docs/demo/s9-mix-enumeration.md）。

复用 ``orchestration/experiments/technology_screening.py`` 的
``generate_variants``（Config 深拷贝 + ``technologies.sources[tech].enabled``
开关）。旧脚本 CLI 为占位
（未接线 ModelInput），本脚本走完整管线（``run_scenario_pipeline``）并注入
``peak_day_model_input``（I-1 管径定径下限——与 pareto_sweep 同口径）。

既有容量语义（2026-08-16 核实，investment.py）: 变体开关只作用于新建——
``enabled=False`` → ``x_new[i,z].setub(0.0)``（新建容量归零）；既有容量注入
点是 ``zone.existing_sources`` + ``optimization.existing_first``（下界）。
north/smallcity 为存量转型档（``existing_first=True``，zone 级既有 coal_chp/
gas_boiler 容量），关闭带既有容量的技术会显式 ``raise ValueError``（既有
保留下限与禁用上界冲突，不会静默吞掉既有容量）——"存量不可退出"是框架
语义而非 bug：变体维度必须只在**无既有容量的新建技术**上做开关。south 为
新建档（无既有容量、无 existing_first），任意技术开关均只影响新建。
本脚本对单变体异常做隔离（status="error" + message，不拖垮整档）。

输出（统一实验契约，collect_results.py 扫描）:
    data/derived/experiments/screening_{scenario_id}/result.json
    data/derived/experiments/screening_{scenario_id}/meta.json

用法::

    uv run python -m orchestration.experiments.screening_compare \\
        --scenario virtual-north-001 \\
        --variants '{"coal_chp": ["on","off"], "gas_boiler": ["on","off"], \\
                     "water_source_hp": ["on","off"]}' \\
        --n-pareto 15 --op-timeout 1200
"""
from __future__ import annotations

import argparse
import json
import logging
import subprocess
import time
from pathlib import Path
from typing import Any

from orchestration.experiments.technology_screening import generate_variants
from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization.pareto import (
    filter_pareto_set,
    merge_pareto_frontiers,
    run_epsilon_constraint,
)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

_DERIVED = _PROJECT_ROOT / "data" / "derived"
_DEFAULT_N = 15  # 与实验组设计一致（spec §11 决策 2）
_DEFAULT_TIMEOUT_S = 1200
_ZERO_CARBON_EMISSION_FRACTION = 0.01  # 排放 ≤ 基准 1% 视为"零碳化"端点


def validate_grid_dimensions(config: Any, discrete_dims: dict[str, list[str]]) -> None:
    """变体维度必须都存在于 ``config.technologies.sources``（防静默 no-op）。

    technology_screening._apply_variant_override 对不存在的技术名静默跳过——
    拼写错误会导致"变体 = 基线"假象，这里前置校验钉死。
    """
    techs = getattr(getattr(config, "technologies", None), "sources", {})
    unknown = [d for d in discrete_dims if d not in techs]
    if unknown:
        raise ValueError(
            f"variant dims not in technologies.sources: {unknown} "
            f"(available: {sorted(techs)})"
        )


def point_to_dict(pt: Any, variant_label: str) -> dict[str, Any]:
    """SolveResult 富化点 → 报告点 dict（pareto_sweep.enrich_point_dicts 同映射
    + variant 标签 + status）。"""
    duals = pt.dual_values or {}
    return {
        "variant": variant_label,
        "status": pt.status,
        "cost_cny": duals.get("_cost", 0.0),
        "emission_tco2": duals.get("_emission", pt.objective or 0.0),
        "capacities": duals.get("_capacities", {}),
        "storage_capacities": duals.get("_storage_capacities", {}),
        "renewable_share": duals.get("_renewable_share", 0.0),
        "lcoh_cny_per_mwh": duals.get("_lcoh", 0.0),
    }


def summarize_variant(
    label: str, raw: list[Any], frontier: list[Any],
    error: str | None = None,
) -> dict[str, Any]:
    """单变体汇总：status / n_frontier / min_cost / min_emission / 端点。

    ``error`` 非 None → 变体构建异常（如 existing_first 档下关闭带既有容量
    的技术），status="error" 且不参与全局聚合。
    """
    if error is not None:
        return {
            "status": "error",
            "n_frontier": 0,
            "min_cost_cny": None,
            "min_emission_tco2": None,
            "error": error[:500],
            "points": [],
        }
    if frontier:
        status = "optimal"
    elif raw:
        status = raw[0].status
    else:
        status = "empty"
    points = [point_to_dict(r, label) for r in frontier]
    costs = [p["cost_cny"] for p in points]
    emissions = [p["emission_tco2"] for p in points]
    return {
        "status": status,
        "n_frontier": len(points),
        "min_cost_cny": min(costs) if costs else None,
        "min_emission_tco2": min(emissions) if emissions else None,
        "points": points,
    }


def baseline_comparison(
    baseline_points: list[dict[str, Any]],
    global_points: list[dict[str, Any]],
) -> dict[str, Any]:
    """全局最优解集 vs 基准档（全开）：成本/排放改善百分比。

    基准档 = 变体网格全 "on" 组合（generate_variants 笛卡尔积首项）。改善 =
    （全局前沿最优 − 基准最优）/ 基准最优（负数 = 更优）。
    """
    base_costs = [p["cost_cny"] for p in baseline_points]
    base_emissions = [p["emission_tco2"] for p in baseline_points]
    if not base_costs or not base_emissions:
        return {"error": "baseline variant has no optimal points"}
    base_cost = min(base_costs)
    base_emission = min(base_emissions)

    g_costs = [p["cost_cny"] for p in global_points]
    g_emissions = [p["emission_tco2"] for p in global_points]
    if not g_costs or not g_emissions:
        return {"error": "global frontier is empty"}
    min_cost = min(g_costs)
    min_emission = min(g_emissions)

    def _best(key: str, value: float) -> str:
        return next((p["variant"] for p in global_points if p[key] == value), "")

    def _pct(base: float, value: float) -> float | None:
        """相对改善百分比；基准为 0（如基准已零排放）→ None（无意义）。"""
        if base == 0.0:
            return None
        return (value - base) / base * 100.0

    return {
        "baseline_cost_cny": base_cost,
        "baseline_emission_tco2": base_emission,
        "min_cost_cny": min_cost,
        "min_cost_variant": _best("cost_cny", min_cost),
        "cost_improvement_pct": _pct(base_cost, min_cost),
        "min_emission_tco2": min_emission,
        "min_emission_variant": _best("emission_tco2", min_emission),
        "emission_reduction_pct": _pct(base_emission, min_emission),
    }


def zero_carbon_analysis(
    global_points: list[dict[str, Any]],
    emission_fraction: float = _ZERO_CARBON_EMISSION_FRACTION,
) -> dict[str, Any] | None:
    """零碳化端点（排放 ≤ 前沿最高排放 × fraction）及相对成本最优的溢价。

    阈值锚定前沿**最高**排放（≈成本最优点的排放），而非基准排放——基准
    本身已近零碳时（如 smallcity 基准 14 tCO2），按基准 1% 会漏判近零端点；
    锚定前沿排放跨度则对"零碳化溢价"语义稳健。不满足阈值 → None（"若适用"
    语义）。溢价 = （零碳化成本 − 全局最低成本）/ 全局最低成本 × 100%。
    """
    if not global_points:
        return None
    max_emission = max(p["emission_tco2"] for p in global_points)
    threshold = max(1.0, max_emission * emission_fraction)
    low = [p for p in global_points if p["emission_tco2"] <= threshold]
    if not low:
        return None
    zero = min(low, key=lambda p: p["emission_tco2"])
    min_cost = min(p["cost_cny"] for p in global_points)
    return {
        "cost_cny": zero["cost_cny"],
        "emission_tco2": zero["emission_tco2"],
        "variant": zero["variant"],
        "lcoh_cny_per_mwh": zero["lcoh_cny_per_mwh"],
        "renewable_share": zero["renewable_share"],
        "premium_pct_vs_min_cost": (zero["cost_cny"] - min_cost) / min_cost * 100.0,
    }


def _git_meta() -> dict[str, Any]:
    """git commit + 工作区脏标记（meta.json 可追溯性）。"""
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


def run_one(
    scenario_id: str,
    discrete_dims: dict[str, list[str]],
    n_points: int,
    op_timeout_s: int,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """单档筛选：变体枚举 → 逐变体 ε-约束 Pareto → 全局聚合 → 落盘。"""
    from thermanexus.data.paths import scenario_path

    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found at {path}")

    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(scenario_id, scenario_path=path)
    validate_grid_dimensions(pipeline.config, discrete_dims)

    variants = generate_variants(pipeline.config, discrete_dims)
    variant_summaries: dict[str, dict[str, Any]] = {}
    frontiers: list[list[Any]] = []

    for label, vconfig in variants:
        error: str | None = None
        raw: list[Any] = []
        try:
            raw = run_epsilon_constraint(
                vconfig, pipeline.model_input,
                n_points=n_points,
                solver_timeout_s=op_timeout_s,
                peak_day_model_input=pipeline.peak_day_model_input,
            )
        except Exception as exc:
            # 变体级异常隔离（如 existing_first 档关闭带既有容量的技术 →
            # ValueError）——记录 error 变体、不拖垮整档，与
            # technology_screening.screen_variants 的容错语义一致。
            error = str(exc)
            logger.warning("variant %s FAILED: %s", label, error)
        frontier = filter_pareto_set(raw)
        for r in frontier:
            duals: dict[str, Any] = dict(r.dual_values or {})
            duals["_variant"] = label
            r.dual_values = duals
        variant_summaries[label] = summarize_variant(label, raw, frontier, error)
        if frontier:
            frontiers.append(frontier)

    global_raw = merge_pareto_frontiers(*frontiers) if frontiers else []
    global_points = [point_to_dict(r, str((r.dual_values or {}).get("_variant", "")))
                     for r in global_raw]

    baseline_label = variants[0][0] if variants else ""
    baseline_summary = variant_summaries.get(baseline_label, {})
    baseline_points = baseline_summary.get("points", [])
    comparison = baseline_comparison(baseline_points, global_points)
    zero_carbon = (
        zero_carbon_analysis(global_points) if global_points else None
    )

    wall_s = time.perf_counter() - t0
    result: dict[str, Any] = {
        "experiment": "S9-screening",
        "scenario_id": scenario_id,
        "variant_grid": discrete_dims,
        "n_variants": len(variants),
        "n_optimal": sum(1 for v in variant_summaries.values() if v["status"] == "optimal"),
        "n_infeasible": sum(1 for v in variant_summaries.values() if v["status"] != "optimal"),
        "n_pareto_points": n_points,
        "baseline_variant": baseline_label,
        "baseline": baseline_summary,
        "variants": variant_summaries,
        "global_frontier": global_points,
        "n_global_pareto": len(global_points),
        "best_vs_baseline": comparison,
        "zero_carbon": zero_carbon,
    }
    exp_dir = output_dir or (_DERIVED / "experiments" / f"screening_{scenario_id}")
    exp_dir.mkdir(parents=True, exist_ok=True)
    (exp_dir / "result.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (exp_dir / "meta.json").write_text(
        json.dumps({
            "experiment": "S9-screening",
            "scenario_id": scenario_id,
            "params": {
                "variant_grid": discrete_dims,
                "n_pareto_points": n_points,
                "op_timeout_s": op_timeout_s,
            },
            "git": _git_meta(),
            "wall_clock_s": round(wall_s, 1),
            "command": (
                f"screening_compare.py --scenario {scenario_id} "
                f"--variants {json.dumps(discrete_dims, ensure_ascii=False)} "
                f"--n-pareto {n_points} --op-timeout {op_timeout_s}"
            ),
            "notes": [
                "变体开关只作用于新建容量（investment.py: enabled=False → "
                "x_new[i,z].setub(0)）；既有容量注入点为 zone.existing_sources + "
                "optimization.existing_first（下界，既有优先最小补缺）。north/"
                "smallcity 为存量转型档（existing_first=True，zone 级既有 "
                "coal_chp/gas_boiler 容量）：关闭带既有容量的技术显式 raise "
                "ValueError（保留下限与禁用上界冲突）——'存量不可退出'是框架语义，"
                "变体维度只取无既有容量的新建技术；south 为新建档（无既有容量），"
                "任意开关只影响新建。error 变体（若有）即该冲突的实证记录。",
                "baseline_variant = 变体网格全 'on' 组合（笛卡尔积首项，与基准档"
                "全开语义一致）；best_vs_baseline 以全局前沿最优 vs 基准最优。",
                "zero_carbon 仅当全局前沿存在排放 ≤ 前沿最高排放（≈成本最优"
                "点）1% 的端点时给出（'零碳化溢价'若适用语义，锚定前沿排放跨度"
                "而非基准排放——基准已近零碳时仍稳健）；None = 该档不可零碳化。",
            ],
        }, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(
        f"[S9-screening {scenario_id}] variants={result['n_variants']} "
        f"optimal={result['n_optimal']} infeasible={result['n_infeasible']} "
        f"global_pareto={result['n_global_pareto']} "
        f"cost_improvement={comparison.get('cost_improvement_pct')}% "
        f"emission_reduction={comparison.get('emission_reduction_pct')}% "
        f"({wall_s:.0f}s)"
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", required=True)
    parser.add_argument(
        "--variants", required=True,
        help='JSON dict of discrete dims, e.g. \'{"coal_chp": ["on","off"]}\'',
    )
    parser.add_argument("--n-pareto", type=int, default=_DEFAULT_N)
    parser.add_argument("--op-timeout", type=int, default=_DEFAULT_TIMEOUT_S)
    parser.add_argument("--output", default=None, help="实验输出目录（缺省自动）")
    args = parser.parse_args()

    discrete_dims = json.loads(args.variants)
    if not isinstance(discrete_dims, dict) or not discrete_dims:
        parser.error("--variants must be a non-empty JSON object")
    for dim, options in discrete_dims.items():
        if not isinstance(options, list) or not options:
            parser.error(f"--variants['{dim}'] must be a non-empty list")

    run_one(
        args.scenario, discrete_dims,
        n_points=args.n_pareto, op_timeout_s=args.op_timeout,
        output_dir=Path(args.output) if args.output else None,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
