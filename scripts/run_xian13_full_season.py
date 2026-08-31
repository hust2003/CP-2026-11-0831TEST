"""xian-001（13-zone 口径）供暖季全季运行 LP——峰值流量下限回归。

与 run_xian54_full_season.py 同构（K12 投资 LP 统一入口 solve_investment →
capacities/定径注入 → run_operation_pipeline 全季求解），验收 I-1 治本
不破坏 13-zone 口径（plan 2026-08-11 Task 5 Step 3）。

输出：data/derived/profiling/xian-13-001-full-season.json
"""

import functools
import json
import os
import sys
import time

import thermanexus.optimization.solver as _solver_mod
from orchestration.core.planning import (
    _extract_investment_outputs,
    run_operation_pipeline,
)
from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization.investment import solve_investment
from thermanexus.optimization.solver import invested_pipe_diameters_mm

SCENARIO = "xian-001"
K = 12
INV_TIMEOUT_S = 3600
OP_TIMEOUT_S = 14000
THREADS = 16

t0 = time.time()

# --- Step 1: K12 投资 LP（统一入口：典型日 + 峰值日辅助 LP + w_p 下限重解）---
t_inv = time.perf_counter()
pipeline = run_scenario_pipeline(SCENARIO, n_typical_days=K)
mi = pipeline.model_input
print(
    f"[{time.time()-t0:.1f}s] pipeline zones={mi.n_zones} "
    f"sources={mi.n_sources} timesteps={mi.n_timesteps}"
)
sol_inv, inv_model = solve_investment(
    pipeline.config, mi,
    peak_day_model_input=pipeline.peak_day_model_input,
    solver_timeout_s=INV_TIMEOUT_S, threads=THREADS,
    return_model=True,
)
print(
    f"[{time.time()-t0:.1f}s] investment K{K}: status={sol_inv.status} "
    f"obj={sol_inv.objective/1e8:.2f}亿 solver={sol_inv.solver_time_s:.1f}s "
    f"wall={time.perf_counter()-t_inv:.1f}s"
)
if sol_inv.status not in ("ok", "optimal"):
    out = {
        "scenario_id": SCENARIO,
        "stage": "investment",
        "status": sol_inv.status,
        "objective_cny": sol_inv.objective,
        "solver_time_s": sol_inv.solver_time_s,
        "wall_clock_s": round(time.time() - t0, 1),
        "slack_report": sol_inv.slack_report,
        "diagnosis": "investment LP 非 optimal，op 全季不执行",
    }
    os.makedirs("data/derived/profiling", exist_ok=True)
    with open(
        "data/derived/profiling/xian-13-001-full-season.json", "w", encoding="utf-8"
    ) as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    sys.exit(1)
print(
    "peak_flow_report:",
    json.dumps(sol_inv.pipe_peak_flow_report, ensure_ascii=False)[:2000],
)

capacities, storage_capacities, initial_soc = _extract_investment_outputs(inv_model)
pipe_diameter_mm = invested_pipe_diameters_mm(inv_model) or None
print(
    f"[{time.time()-t0:.1f}s] capacities={len(capacities)} sources, "
    f"storage={len(storage_capacities)}, pipes_diam={len(pipe_diameter_mm) if pipe_diameter_mm else 0}"
)

# --- Step 2: 全季运行 LP（注入路径；放宽超时 + 固定线程）---
_solver_mod.solve = functools.partial(
    _solver_mod.solve, solver_timeout_s=OP_TIMEOUT_S, threads=THREADS
)
print(f"[{time.time()-t0:.1f}s] start full-season operation LP (heating season)")
result = run_operation_pipeline(
    SCENARIO,
    capacities=capacities,
    storage_capacities=storage_capacities,
    initial_soc=initial_soc,
    pipe_diameter_mm=pipe_diameter_mm,
)
elapsed = time.time() - t0

status = result["status"]
print(f"[{elapsed:.1f}s] operation status={status}")
if status not in ("ok", "optimal"):
    out = {
        "scenario_id": result["scenario_id"],
        "stage": "operation",
        "status": status,
        "objective_cny": result.get("objective"),
        "solver_time_s": result.get("solver_time_s"),
        "wall_clock_s": round(elapsed, 1),
        "slack_report": result.get("slack_report"),
        "diagnosis": "op 全季非 optimal——I-1 兜底后仍不可行需定径不动点迭代",
    }
    os.makedirs("data/derived/profiling", exist_ok=True)
    with open(
        "data/derived/profiling/xian-13-001-full-season.json", "w", encoding="utf-8"
    ) as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    sys.exit(1)

out = {
    "scenario_id": result["scenario_id"],
    "stage": "operation",
    "status": status,
    "objective_cny": result.get("objective"),
    "solver_time_s": result.get("solver_time_s"),
    "wall_clock_s": round(elapsed, 1),
    "investment": {
        "status": sol_inv.status,
        "objective_cny": sol_inv.objective,
        "solver_time_s": sol_inv.solver_time_s,
        "pipe_peak_flow_report": sol_inv.pipe_peak_flow_report,
    },
}
os.makedirs("data/derived/profiling", exist_ok=True)
with open(
    "data/derived/profiling/xian-13-001-full-season.json", "w", encoding="utf-8"
) as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print(json.dumps(out, ensure_ascii=False, indent=1))
print(f"[{elapsed:.1f}s] DONE → data/derived/profiling/xian-13-001-full-season.json")
