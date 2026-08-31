"""S9 42 组合全量枚举——54-zone legacy+ERA5 世界（Phase 2）。

背景（2026-08-10）：Phase 1 门控（scripts/s9_gate_check.py，job 3684）在
xian-54-001-legacy-gate（legacy 既有源 + 既有管网 + ERA5 运行期气象）上验证了
base（6 源全启用）与 biomass_boiler+electric_boiler（C17 legacy 管容约束下
不可行）。本脚本把 S9 §5 的 42 组合全量枚举搬到该新口径（K5、7 点 ε 网格、
IPM threads=16、单 LP 超时 1200s），结果写入独立目录
``data/composed/s9/xian-54-001-legacy/``（与旧口径 ``data/composed/s9/
xian-54-001/`` 及门控目录 ``xian-54-001-legacy-gate/`` 分离，不覆盖任何旧记录）。

求解逻辑复用 ``scripts/mix_batch.solve_mix``（组合场景克隆 + 管线 + ε 约束
Pareto，存在即跳过——断点续跑安全）；仅输出目录与线程注入与
``mix_batch.py`` 的 CLI 不同（其 ``out_dir`` 钉死在 ``data/composed/s9/
{scenario}``，无法指向本目录，故不修改 mix_batch.py）。

用法（经 sbatch，见 scripts/sbatch_s9_legacy_54.sbatch）::

    # 打印组合计数（提交器用）
    PYTHONPATH=. uv run python scripts/s9_mix_legacy_54.py --print-n-mixes

    # 单格求解（SLURM 数组单元 = 1 组合 × 7 点 ε 网格）
    PYTHONPATH=. uv run python scripts/s9_mix_legacy_54.py --only-mix 0

    # 串行子集（小场景直跑验证）
    PYTHONPATH=. uv run python scripts/s9_mix_legacy_54.py --mixes 0,1,2

    # 汇总（读全部 mix-*.json → summary.json，不求解）
    PYTHONPATH=. uv run python scripts/s9_mix_legacy_54.py --summarize
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

# ``scripts/`` is not a package — make the project root importable.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from scripts.regenerate_scenarios_s2 import _patch_solver_factory  # noqa: E402

# 新口径基准场景（Phase 1 门控同源：data/derived/xian-54-001-legacy-gate/）。
SCENARIO_ID = "xian-54-001-legacy-gate"
# 输出目录——与旧口径（xian-54-001）和门控目录（xian-54-001-legacy-gate）分离。
OUT_DIR = _PROJECT_ROOT / "data" / "composed" / "s9" / "xian-54-001-legacy"
N_POINTS = 7
TIMEOUT_S = 1200
N_TYPICAL_DAYS = 5
THREADS = 16

# S9 §5 旧口径头条数字（docs/demo/s9-mix-enumeration.md §5 + 旧目录 ranking.json；
# 合成气象、无 legacy 既有管网、K5）——供 summary.json 对比块引用。
OLD_S9_HEADLINE = {
    "n_mixes_total": 42,
    "n_mixes_optimal": 42,
    "n_mixes_infeasible": 0,
    "n_mixes_timeout": 0,
    "n_mixes_on_front": 15,
    "n_optimal_solutions": 28,
    "n_epsilon_points_solved": 294,
    "n_unique_points_after_dedup": 269,
    "cost_optimal_billion_cny": 384.28,
    "emission_at_cost_optimal_wan_tco2": 5331.3,
    "cost_optimal_mix": "biomass_boiler+coal_chp+gas_boiler+solar_thermal",
    "zero_emission_cost_billion_cny": 473.33,
    "zero_emission_tco2": 0.0,
    "zero_emission_mix": "biomass_boiler+electric_boiler",
    "world": "合成气象、无 legacy 既有管网、K5（§5 口径）",
}


def _scenario_path(scenario_id: str) -> Path:
    path = _PROJECT_ROOT / "data" / "derived" / scenario_id / "scenario.json"
    if not path.is_file():
        raise RuntimeError(f"Scenario '{scenario_id}' not found at {path}")
    return path


def _classify(row: dict[str, Any]) -> str:
    """组合级状态：optimal / infeasible / timeout。

    - 全部点 status == "optimal" → optimal；
    - 无任何点带 cost_cny（LP 无解，含单点 infeasible）→ infeasible；
    - 其余（部分点超时/不可行的混合）→ timeout。
    """
    points = row.get("points") or []
    if points and all(p.get("status") == "optimal" for p in points):
        return "optimal"
    if not any(p.get("cost_cny") is not None for p in points):
        return "infeasible"
    return "timeout"


def _best_point(
    points: list[dict[str, Any]], key: str, minimize: bool = True
) -> dict[str, Any] | None:
    valid = [p for p in points if p.get(key) is not None]
    if not valid:
        return None
    return min(valid, key=lambda p: float(p[key])) if minimize else max(
        valid, key=lambda p: float(p[key])
    )


def _summarize() -> int:
    """读 OUT_DIR 全部 mix-*.json → summary.json（不求解）。"""
    from thermanexus.analysis.mix_enumeration import nondominated_points

    mix_files = sorted(OUT_DIR.glob("mix-*.json"))
    if not mix_files:
        print(f"[warn] no mix results under {OUT_DIR} — run the batch first")
        return 1

    mix_rows: list[dict[str, Any]] = []
    for f in mix_files:
        row = json.loads(f.read_text(encoding="utf-8"))
        points = row.get("points") or []
        cost_pt = _best_point(points, "cost_cny")
        em_pt = _best_point(points, "emission_tco2")
        mix_rows.append(row)
        row["_class"] = _classify(row)
        row["_cost_pt"] = cost_pt
        row["_em_pt"] = em_pt

    counts = {"optimal": 0, "infeasible": 0, "timeout": 0}
    for row in mix_rows:
        counts[row["_class"]] += 1

    per_combo: list[dict[str, Any]] = []
    for row in mix_rows:
        cost_pt = row["_cost_pt"]
        em_pt = row["_em_pt"]
        per_combo.append(
            {
                "mix_id": row["mix_id"],
                "sources": row.get("sources") or row["mix_id"].split("+"),
                "status": row["_class"],
                "n_pareto_points": row.get("n_pareto_points"),
                "objective_billion_cny": (
                    round(float(cost_pt["cost_cny"]) / 1e8, 3) if cost_pt else None
                ),
                "co2_wan_t": (
                    round(float(cost_pt["emission_tco2"]) / 1e4, 2) if cost_pt else None
                ),
                "emission_min_wan_t": (
                    round(float(em_pt["emission_tco2"]) / 1e4, 2) if em_pt else None
                ),
                "cost_at_emission_opt_billion_cny": (
                    round(float(em_pt["cost_cny"]) / 1e8, 3) if em_pt else None
                ),
                "point_statuses": [p.get("status") for p in (row.get("points") or [])],
                "t_pipeline_s": row.get("t_pipeline_s"),
                "t_solve_s": row.get("t_solve_s"),
            }
        )

    # 可行组合的点级全局非支配前沿（目标值去重，rank_mixes 同语义）。
    feasible_rows = [r for r in mix_rows if r["_class"] != "infeasible"]
    front = nondominated_points(feasible_rows)
    frontier: list[dict[str, Any]] = []
    for p in front:
        frontier.append(
            {
                "objective_billion_cny": round(float(p["cost_cny"]) / 1e8, 3),
                "co2_wan_t": round(float(p["emission_tco2"]) / 1e4, 2),
                "mix_ids": p["mix_ids"],
                "lcoh_cny_per_mwh": p.get("lcoh_cny_per_mwh"),
                "capacities_mw": p.get("capacities_mw", {}),
            }
        )

    # 最优解：成本最优 / 排放最优（点级全局扫描，源组合配置随点带出）。
    all_feasible_points: list[dict[str, Any]] = []
    for row in feasible_rows:
        for p in row.get("points") or []:
            if p.get("cost_cny") is not None and p.get("emission_tco2") is not None:
                all_feasible_points.append({"mix_id": row["mix_id"], **p})

    def _solution(p: dict[str, Any], label: str) -> dict[str, Any]:
        return {
            "label": label,
            "objective_billion_cny": round(float(p["cost_cny"]) / 1e8, 3),
            "co2_wan_t": round(float(p["emission_tco2"]) / 1e4, 2),
            "lcoh_cny_per_mwh": p.get("lcoh_cny_per_mwh"),
            "mix_ids": [p["mix_id"]],
            "source_config": {
                "capacities_mw": p.get("capacities_mw", {}),
                "storage_capacities_mwh": p.get("storage_capacities_mwh", {}),
            },
        }

    best_cost_pt = _best_point(all_feasible_points, "cost_cny")
    best_em_pt = _best_point(all_feasible_points, "emission_tco2")

    n_eps_solved = sum(
        row.get("n_pareto_points", 0) for row in mix_rows if row["_class"] != "infeasible"
    )
    n_unique = len(frontier)

    summary = {
        "scenario_id": SCENARIO_ID,
        "world": "legacy 既有源 + 既有管网 + ERA5 运行期气象（Phase 2）",
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "n_typical_days": N_TYPICAL_DAYS,
        "n_mixes_total": len(mix_rows),
        "n_mixes_optimal": counts["optimal"],
        "n_mixes_infeasible": counts["infeasible"],
        "n_mixes_timeout": counts["timeout"],
        "n_epsilon_points_solved": n_eps_solved,
        "n_frontier_points_after_dedup": n_unique,
        "mixes": per_combo,
        "frontier": frontier,
        "best_cost_solution": _solution(best_cost_pt, "best_cost"),
        "best_emission_solution": _solution(best_em_pt, "best_emission"),
        "comparison_vs_old_s9_5": {
            "old": OLD_S9_HEADLINE,
            "new": {
                "n_mixes_total": len(mix_rows),
                "n_mixes_optimal": counts["optimal"],
                "n_mixes_infeasible": counts["infeasible"],
                "n_mixes_timeout": counts["timeout"],
                "n_frontier_points_after_dedup": n_unique,
                "cost_optimal_billion_cny": (
                    round(float(best_cost_pt["cost_cny"]) / 1e8, 3)
                    if best_cost_pt else None
                ),
                "emission_at_cost_optimal_wan_tco2": (
                    round(float(best_cost_pt["emission_tco2"]) / 1e4, 2)
                    if best_cost_pt else None
                ),
                "best_emission_cost_billion_cny": (
                    round(float(best_em_pt["cost_cny"]) / 1e8, 3)
                    if best_em_pt else None
                ),
                "best_emission_wan_tco2": (
                    round(float(best_em_pt["emission_tco2"]) / 1e4, 2)
                    if best_em_pt else None
                ),
            },
        },
    }
    out_path = OUT_DIR / "summary.json"
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(
        f"[sum] {len(mix_rows)} mixes: optimal={counts['optimal']} "
        f"infeasible={counts['infeasible']} timeout={counts['timeout']}; "
        f"frontier={n_unique} pts"
    )
    print(f"  -> {out_path}")
    return 0


def _run_solve(mixes: list[tuple[str, ...]], indices: list[int], force: bool) -> None:
    from scripts.mix_batch import solve_mix

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for idx in indices:
        if not 0 <= idx < len(mixes):
            print(f"[err] mix index {idx} out of range (0..{len(mixes) - 1})")
            raise SystemExit(1)
        sources = mixes[idx]
        t0 = time.perf_counter()
        out_file = solve_mix(
            SCENARIO_ID, sources, N_POINTS, TIMEOUT_S, OUT_DIR,
            force=force, n_typical_days=N_TYPICAL_DAYS,
        )
        print(
            f"[done] #{idx} {'+'.join(sources)} -> {out_file} "
            f"({time.perf_counter() - t0:.0f}s wall)", flush=True
        )


def main() -> int:
    from thermanexus.analysis.mix_enumeration import enumerate_mixes

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only-mix", type=int, default=None,
                        help="SLURM 数组单元：只求解该索引组合")
    parser.add_argument("--mixes", default="",
                        help="串行子集：逗号分隔索引（默认空 = 全量）")
    parser.add_argument("--force", action="store_true",
                        help="忽略已存在结果强制重跑")
    parser.add_argument("--print-n-mixes", action="store_true",
                        help="打印组合计数后退出（提交器用）")
    parser.add_argument("--summarize", action="store_true",
                        help="汇总全部组合 → summary.json（不求解）")
    args = parser.parse_args()

    _scenario_path(SCENARIO_ID)  # early existence check
    mixes = enumerate_mixes()
    if args.print_n_mixes:
        print(len(mixes))
        return 0
    if args.summarize:
        return _summarize()

    _patch_solver_factory(threads=THREADS)
    if args.only_mix is not None:
        _run_solve(mixes, [args.only_mix], args.force)
        return 0
    indices = [int(x) for x in args.mixes.split(",") if x] if args.mixes else list(range(len(mixes)))
    _run_solve(mixes, indices, args.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
