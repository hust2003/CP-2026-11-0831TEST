"""S9 技术组合批量求解编排——SLURM 数组作业为主执行路径。

每个组合（mix）克隆场景 JSON（``technologies.sources`` 仅保留组合内源），
跑通完整管线（气象 → 需求 → 典型日聚类 → ModelInput）后执行
ε-约束 Pareto（``run_epsilon_constraint``，n_points 默认 7）。

用法::

    # 打印组合计数（mix_submit.sh 据此提交数组作业）
    uv run python scripts/mix_batch.py --scenario virtual-small-001 --print-n-mixes

    # 单格求解（SLURM 数组单元：一个组合 × 7 点 ε 网格）
    uv run python scripts/mix_batch.py --scenario virtual-small-001 --only-mix 0

    # 串行全量求解（小场景直跑验证）
    uv run python scripts/mix_batch.py --scenario virtual-small-001 --mixes 0,1,2

    # 汇总排名表（读全部 mix-*.json → ranking.json + ranking.md）
    uv run python scripts/mix_batch.py --scenario virtual-small-001 --summarize

结果落盘 ``data/composed/s9/{scenario}/``（gitignored）：
    mix-<sources>.json              单组合结果（存在即跳过——超时格不重跑）
    mix-scenarios/                  组合场景 JSON（克隆自基准场景）
    ranking.json / ranking.md       排名表（双目标非支配 + 管径成本构成）
    results.json                    聚合汇总

SLURM 提交（数组大小/并发/墙钟由 mix_submit.sh 依场景声明）::

    bash scripts/mix_submit.sh virtual-small-001
    bash scripts/mix_submit.sh xian-001
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

# ``scripts/`` is not a package — make the project root importable.
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from thermanexus.analysis.mix_enumeration import (  # noqa: E402
    DEFAULT_EPSILON_POINTS,
    enumerate_mixes,
    nondominated_points,
    rank_mixes,
)

OUT_ROOT = Path("data/composed/s9")


def _scenario_path(scenario_id: str) -> Path:
    path = Path("data/derived") / scenario_id / "scenario.json"
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found at {path}")
    return path


def _mix_scenario(
    scenario_id: str, sources: tuple[str, ...], out_dir: Path
) -> Path:
    """克隆基准场景，sources 仅保留组合内成员（enabled: true）。"""
    base = json.loads(_scenario_path(scenario_id).read_text(encoding="utf-8"))
    tech = base["technologies"]
    all_sources = tech["sources"]
    tech["sources"] = {
        s: dict(all_sources[s]) | {"enabled": True} for s in sources
    }
    mix_dir = out_dir / "mix-scenarios"
    mix_dir.mkdir(parents=True, exist_ok=True)
    path = mix_dir / f"mix-{_mix_tag(sources)}.json"
    path.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def _mix_tag(sources: tuple[str, ...]) -> str:
    return "+".join(sources)


def _point_summary(result: Any) -> dict[str, Any]:
    """SolveResult → JSON 行（dual_values 富化键 + S1 管径成本单列）。"""
    dv = result.dual_values or {}
    return {
        "status": result.status,
        "objective_cny": result.objective,
        "cost_cny": dv.get("_cost"),
        "emission_tco2": dv.get("_emission"),
        "lcoh_cny_per_mwh": dv.get("_lcoh"),
        "renewable_share": dv.get("_renewable_share"),
        "capacities_mw": dv.get("_capacities", {}),
        "storage_capacities_mwh": dv.get("_storage_capacities", {}),
        "pipe_capex_cny": result.pipe_capex_CNY,
        "pump_cost_cny": result.pump_cost_CNY,
        "capex_source_cny": result.capex_source_CNY,
        "capex_pipe_cny": result.capex_pipe_CNY,
        "capex_storage_cny": result.capex_storage_CNY,
        "capex_total_cny": result.capex_CNY,
        "opex_annual_cny": result.opex_annual_CNY,
        "is_local_optimum": result.is_local_optimum,
        "solver_time_s": result.solver_time_s,
    }


def solve_mix(
    scenario_id: str,
    sources: tuple[str, ...],
    n_points: int,
    solver_timeout_s: int,
    out_dir: Path,
    force: bool = False,
    n_typical_days: int | None = None,
) -> Path:
    """求解单个组合并落盘（存在即跳过——超时格记录不重跑）。

    Returns
    -------
    Path
        结果 JSON 路径。
    """
    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization.pareto import run_epsilon_constraint

    mix_id = _mix_tag(sources)
    out_file = out_dir / f"mix-{mix_id}.json"
    if out_file.exists() and not force:
        print(f"[skip] {mix_id} already solved: {out_file}")
        return out_file

    t0 = time.perf_counter()
    scenario_path = _mix_scenario(scenario_id, sources, out_dir)
    pipeline = run_scenario_pipeline(
        scenario_id=scenario_id, scenario_path=scenario_path,
        n_typical_days=n_typical_days,
    )
    t_pipeline = time.perf_counter() - t0

    t1 = time.perf_counter()
    # I-1 治本（spec 2026-08-11）：峰值日全季流量下限注入——ε-约束网格的
    # 每次 cost solve 都含 w_p 下限（run_epsilon_constraint 内部挂载）。
    frontier = run_epsilon_constraint(
        pipeline.config,
        pipeline.model_input,
        peak_day_model_input=pipeline.peak_day_model_input,
        n_points=n_points,
        solver_timeout_s=solver_timeout_s,
    )
    t_solve = time.perf_counter() - t1

    row: dict[str, Any] = {
        "mix_id": mix_id,
        "sources": list(sources),
        "n_points_requested": n_points,
        "n_pareto_points": len(frontier),
        "status": (
            "optimal"
            if frontier and all(p.status == "optimal" for p in frontier)
            else "partial"
        ),
        "t_pipeline_s": round(t_pipeline, 1),
        "t_solve_s": round(t_solve, 1),
        "points": [_point_summary(p) for p in frontier],
    }
    out_file.write_text(
        json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(
        f"[ok] {mix_id}: {len(frontier)} pareto points in {t_solve:.0f}s "
        f"({row['status']})"
    )
    return out_file


def summarize(scenario_id: str, out_dir: Path) -> None:
    """汇总全部组合结果 → 排名表（rank_mixes 双目标非支配排序）。"""
    mix_rows: list[dict[str, Any]] = []
    for f in sorted(out_dir.glob("mix-*.json")):
        row = json.loads(f.read_text(encoding="utf-8"))
        mix_rows.append(
            {
                "mix_id": row["mix_id"],
                "sources": row["sources"],
                "points": row["points"],
            }
        )
    if not mix_rows:
        print(f"[warn] no mix results under {out_dir} — run the batch first")
        return

    # 不可行组合标记（retrofit 场景 legacy 管网约束下 LP 无解）——排名表
    # 单独列出，不参与非支配排序。
    infeasible_ids = {
        row["mix_id"]
        for row in mix_rows
        if not any(
            p.get("cost_cny") is not None for p in row.get("points") or []
        )
    }
    ranked = rank_mixes(mix_rows)
    for r in ranked:
        r["infeasible"] = r["mix_id"] in infeasible_ids
        if r["infeasible"]:
            r["on_front"] = False
    # 最优解集（点级全局非支配，目标值去重）——与组合级前沿互补。
    optimal_solutions = nondominated_points(mix_rows)
    front_mixes = sorted({m for p in optimal_solutions for m in p["mix_ids"]})
    summary = {
        "scenario_id": scenario_id,
        "n_mixes_total": len(mix_rows),
        "n_mixes_infeasible": len(infeasible_ids),
        "n_mixes_on_front": sum(1 for r in ranked if r["on_front"]),
        "n_optimal_solutions": len(optimal_solutions),
        "front_mixes": front_mixes,
        "optimal_solutions": optimal_solutions,
        "ranking": ranked,
    }
    out_path = out_dir / "ranking.json"
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    _write_ranking_md(summary, out_dir / "ranking.md")
    _write_results_json(mix_rows, out_dir / "results.json")
    print(f"[rank] {len(ranked)} mixes ranked; front={summary['n_mixes_on_front']}")
    print(f"  -> {out_path}")


def _write_ranking_md(summary: dict[str, Any], path: Path) -> None:
    lines = [
        "# S9 技术组合排名表（双目标非支配）",
        "",
        f"- 场景: `{summary['scenario_id']}` · 组合数: {summary['n_mixes_total']}"
        f" · 不可行: {summary['n_mixes_infeasible']}",
        f"- 双目标非支配前沿组合数: {summary['n_mixes_on_front']}"
        f" · 最优解集（点级全局非支配）: {summary['n_optimal_solutions']} 解"
        f"（来自 {len(summary['front_mixes'])} 组合）",
        "",
        "| 排名 | 组合 | 成本 [亿元/年] | 排放 [万 tCO₂] | "
        "排放最优 [万 tCO₂] | 管径CAPEX [亿元] | 泵耗年成本 [亿元] | 前沿 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(summary["ranking"], start=1):
        def _fmt(v: float | None, scale: float) -> str:
            return "-" if v is None else f"{v / scale:.3f}"

        cost = r["cost_cny"]
        em = r["emission_tco2"]
        lines.append(
            f"| {i} | {' + '.join(r['sources'])} | "
            f"{_fmt(cost, 1e8)} | {_fmt(em, 1e4)} | "
            f"{_fmt(r['emission_min'], 1e4)} | "
            f"{_fmt(r['pipe_capex_cny'], 1e8)} | "
            f"{_fmt(r['pump_cost_cny'], 1e8)} | "
            f"{'✗不可行' if r['infeasible'] else ('✓' if r['on_front'] else '')} |"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_results_json(mix_rows: list[dict[str, Any]], path: Path) -> None:
    """聚合表——组合 × ε 网格结果（成本/排放/源组合/管径成本构成）。"""
    aggregate = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mixes": mix_rows,
    }
    path.write_text(
        json.dumps(aggregate, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def _parse_mix_indices(spec: str, n_mixes: int) -> list[int]:
    if spec in ("all", ""):
        return list(range(n_mixes))
    return [int(x) for x in spec.split(",")]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenario", required=True, help="场景 id（data/derived/）")
    parser.add_argument("--n-points", type=int, default=DEFAULT_EPSILON_POINTS,
                        help=f"ε 网格点数（默认 {DEFAULT_EPSILON_POINTS}）")
    parser.add_argument("--solver-timeout-s", type=int, default=600,
                        help="单次求解超时（默认 600s）")
    parser.add_argument("--n-typical-days", type=int, default=None,
                        help="典型日数量 K（None 用场景默认；S9 54-zone 用 5）")
    parser.add_argument("--mixes", default="all",
                        help="组合索引子集，如 0,1,2（默认 all）")
    parser.add_argument("--only-mix", type=int, default=None,
                        help="SLURM 数组单元：只求解该索引组合")
    parser.add_argument("--force", action="store_true",
                        help="忽略已存在结果强制重跑")
    parser.add_argument("--print-n-mixes", action="store_true",
                        help="打印组合计数后退出（mix_submit.sh 用）")
    parser.add_argument("--summarize", action="store_true",
                        help="汇总全部组合 → 排名表（不求解）")
    args = parser.parse_args()

    _scenario_path(args.scenario)  # early existence check
    mixes = enumerate_mixes()
    if args.print_n_mixes:
        print(len(mixes))
        return 0
    if args.summarize:
        summarize(args.scenario, OUT_ROOT / args.scenario)
        return 0

    out_dir = OUT_ROOT / args.scenario
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.only_mix is not None:
        if not 0 <= args.only_mix < len(mixes):
            print(f"[err] mix index {args.only_mix} out of range (0..{len(mixes)-1})")
            return 1
        solve_mix(
            args.scenario, mixes[args.only_mix], args.n_points,
            args.solver_timeout_s, out_dir, force=args.force,
            n_typical_days=args.n_typical_days,
        )
        return 0

    indices = _parse_mix_indices(args.mixes, len(mixes))
    for idx in indices:
        solve_mix(
            args.scenario, mixes[idx], args.n_points,
            args.solver_timeout_s, out_dir, force=args.force,
            n_typical_days=args.n_typical_days,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
