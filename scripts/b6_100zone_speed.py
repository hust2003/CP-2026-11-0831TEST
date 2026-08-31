"""B6（2026-08-08）——100 zone 投资 LP 10min 目标实验。

S4 实测：100 zone K=3 + threads=8 = 26.2min（未达标；54 zone K=3 + threads=8
= 228.8s 达标）。杠杆：K 降（典型日少 → LP 小）+ threads 升（IPM 多核）。
SOS2 分段不可参数化（S4 实证：18 档固定）——不在杠杆内。

组合表（基线 + 3 变体）：
  A: K=3 threads=8   （基线——S4 实测 26.2min 参照）
  B: K=2 threads=8
  C: K=2 threads=16
  D: K=3 threads=16

注意：本脚本应在 SLURM 上运行（3460 网格运行时直接跑会污染计时）。

用法::

    uv run python scripts/b6_100zone_speed.py
"""

import json
import time
from pathlib import Path

import thermanexus.optimization.solver as solver_mod
from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization.investment import build_investment_model
from thermanexus.optimization.solver import solve

SCENARIO = "xian-100-001"
COMBOS = [
    ("K3_t8", 3, 8),
    ("K2_t8", 2, 8),
    ("K2_t16", 2, 16),
    ("K3_t16", 3, 16),
]


def run_combo(label: str, k: int, threads: int) -> dict:
    t0 = time.perf_counter()
    solver_mod._IPM_THREADS = threads  # noqa: SLF001  # 实验杠杆（无参数化旋钮）
    pipeline = run_scenario_pipeline(scenario_id=SCENARIO, n_typical_days=k)
    model = build_investment_model(pipeline.config, pipeline.model_input)
    result = solve(model, "cost", solver_timeout_s=3600)
    wall_s = round(time.perf_counter() - t0, 1)
    return {
        "combo": label,
        "k": k,
        "threads": threads,
        "status": result.status,
        "objective_cny": result.objective,
        "wall_s": wall_s,
        "n_timesteps": pipeline.model_input.n_timesteps,
    }


def main() -> None:
    rows = [run_combo(*c) for c in COMBOS]
    print("\n=== B6 100-zone 投资 LP 提速实验 ===")
    for r in rows:
        obj = f"{r['objective_cny']/1e8:10.2f} 亿" if r["objective_cny"] else "—"
        print(
            f"  {r['combo']:8s} K={r['k']} t={r['threads']:2d}  "
            f"T={r['n_timesteps']:4d}h  {obj}  wall={r['wall_s']:8.1f}s  {r['status']}"
        )
    baseline = next(r for r in rows if r["combo"] == "K3_t8")
    print(f"\n  基线（K3_t8）= {baseline['wall_s']:.1f}s（S4 参照 26.2min）")
    for r in rows:
        if r["combo"] == "K3_t8":
            continue
        speedup = baseline["wall_s"] / r["wall_s"] if r["wall_s"] else 0.0
        print(f"  {r['combo']}: wall {r['wall_s']:.1f}s（{speedup:.1f}×）")

    out = {"scenario": SCENARIO, "rows": rows}
    Path("data/derived/b6_100zone_speed.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\nwrote data/derived/b6_100zone_speed.json")


if __name__ == "__main__":
    main()
