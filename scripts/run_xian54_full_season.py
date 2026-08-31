"""xian-54-001 新世界（legacy 存量 + ERA5 天气）供暖季全季运行 LP 验证。

方法学与旧世界 op 全季（SLURM job 3636，222.98 亿，0.1.39）一致：
K5 投资 LP（run_scenario_pipeline 规范装配 → build_investment_model →
solve）→ 提取 capacities/storage/initial_soc/投资定径管径 →
run_operation_pipeline 注入路径求解全季（供暖季 ~3648h×54 区）运行 LP。

- 注入路径是 planning.py 文档化的标准路径（"profiling runner 场景"：
  capacities 非 None 时跳过内部投资 LP，调用方已求解去重）。
- 投资定径管径经 invested_pipe_diameters_mm 内存传递（P2-15 / I-1 前提：
  op 全时序 vel_cap 按投资定径档回填）。
- 求解超时放宽（wuhan 模式，monkeypatch solve：op 14000s ≈ 3.9h，
  threads=16 与 54-zone 复验脚本一致）。
- infeasible 快速失败（status 非 ok/optimal 即落盘诊断退出）。

输出：data/derived/profiling/xian-54-001-full-season.json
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

SCENARIO = "xian-54-001"
K = 5
INV_TIMEOUT_S = 7200
OP_TIMEOUT_S = 14000
THREADS = None

t0 = time.time()

# --- Step 1: K5 投资 LP（同 b2 job 3683 口径，确定性可复现 374.78 亿）---
t_inv = time.perf_counter()
pipeline = run_scenario_pipeline(SCENARIO, n_typical_days=K)
mi = pipeline.model_input
print(
    f"[{time.time()-t0:.1f}s] pipeline zones={mi.n_zones} "
    f"sources={mi.n_sources} timesteps={mi.n_timesteps}"
)

# I-1 治本（spec 2026-08-11）：统一入口——典型日投资 LP + 峰值日辅助
# LP + w_p 下限重解（定径下限生效——op 全季 vel_cap 可行性的构成保证）；
# 超时/线程口径保持原 solve（INV_TIMEOUT_S / THREADS）。return_model=True
# 取回已求解模型供 _extract_investment_outputs / invested_pipe_diameters_mm。
sol_inv, inv_model = solve_investment(
    pipeline.config, mi,
    peak_day_model_input=pipeline.peak_day_model_input,
    solver_timeout_s=INV_TIMEOUT_S, threads=THREADS,
    return_model=True,
)
print(
    f"[{time.time()-t0:.1f}s] investment K{K}: status={sol_inv.status} "
    f"obj={sol_inv.objective/1e8:.2f}亿 solver={sol_inv.solver_time_s:.1f}s"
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
        "data/derived/profiling/xian-54-001-full-season.json", "w", encoding="utf-8"
    ) as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    sys.exit(1)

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
        "season_hours": result.get("season_hours"),
        "total_supply_mwh": result.get("total_supply_mwh"),
        "total_demand_mwh": result.get("total_demand_mwh"),
        "wall_clock_s": round(elapsed, 1),
        "slack_report": result.get("slack_report"),
        "diagnosis": result.get("diagnosis"),
    }
    os.makedirs("data/derived/profiling", exist_ok=True)
    with open(
        "data/derived/profiling/xian-54-001-full-season.json", "w", encoding="utf-8"
    ) as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    sys.exit(1)

# --- 汇总（old 口径：objective 亿 + 分源占比 + 舒适违规）---
supply_by_source = result.get("supply_by_source", {})
total_supply_mwh = result.get("total_supply_mwh", 0.0)
dispatch_share = {
    k: round(v / total_supply_mwh * 100.0, 1) if total_supply_mwh else 0.0
    for k, v in sorted(supply_by_source.items(), key=lambda x: -x[1])
}

summary = {
    "scenario_id": result["scenario_id"],
    "stage": "operation",
    "status": status,
    "objective_cny": result.get("objective"),
    "objective_yi": round(result.get("objective", 0.0) / 1e8, 2),
    "solver_time_s": result.get("solver_time_s"),
    "season_hours": result.get("season_hours"),
    "total_supply_mwh": total_supply_mwh,
    "total_demand_mwh": result.get("total_demand_mwh"),
    "max_hourly_balance_mwh": result.get("max_hourly_balance_mwh"),
    "supply_by_source": supply_by_source,
    "dispatch_share_pct": dispatch_share,
    "comfort_violation_hours": result.get("comfort_violation_hours"),
    "investment_k": K,
    "investment_objective_cny": sol_inv.objective,
    "investment_objective_yi": round(sol_inv.objective / 1e8, 2),
    "wall_clock_s": round(elapsed, 1),
}
os.makedirs("data/derived/profiling", exist_ok=True)
out_path = "data/derived/profiling/xian-54-001-full-season.json"
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=1)
print(json.dumps(summary, ensure_ascii=False, indent=1))
print(f"\nwrote {out_path}")
sys.exit(0)
