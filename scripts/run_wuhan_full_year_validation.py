"""wuhan-001 供暖年全季运行 LP 验证（层 2 时间扩展 0.1.39 起；0.1.41
溴化锂批次复验——含 absorption_chiller 源 + _cooling_gate 时段门控）。

走 run_operation_pipeline 真实端点路径（内部投资 LP 全季典型日 + 运行 LP
全季 8784h）——仅把求解器超时放宽到 7.5h（端点默认 600s 不够全季量级）。
infeasible 快速失败（投资或运行阶段 status 非 optimal 即落盘诊断退出）。

0.1.41 实测（2026-08-09，SLURM 3672，wall 1505 s）：status=optimal，
供给 gas_boiler 1361.5 GWh + absorption_chiller 724.7 GWh（全部在制冷段，
门控生效），舒适违规 0 小时——见 data/derived/profiling/wuhan-001-layer2-full-year.json。
"""

import functools
import json
import os
import sys
import time

import thermanexus.optimization.solver as _solver_mod
from orchestration.core.planning import run_operation_pipeline

t0 = time.time()

# 放宽求解超时 + 限制线程（256 核机器共享，SLURM cpus-per-task=8）
_solver_mod.solve = functools.partial(
    _solver_mod.solve, solver_timeout_s=27000, threads=8
)

print(f"[{time.time()-t0:.1f}s] start wuhan-001 full-year operation validation")
result = run_operation_pipeline("wuhan-001")
elapsed = time.time() - t0

summary = {
    "scenario_id": result["scenario_id"],
    "status": result["status"],
    "objective": result.get("objective"),
    "solver_time_s": result.get("solver_time_s"),
    "season_hours": result.get("season_hours"),
    "total_supply_mwh": result.get("total_supply_mwh"),
    "total_demand_mwh": result.get("total_demand_mwh"),
    "max_hourly_balance_mwh": result.get("max_hourly_balance_mwh"),
    "supply_by_source": result.get("supply_by_source"),
    "comfort_violation_hours": result.get("comfort_violation_hours"),
    "wall_clock_s": elapsed,
    "diagnosis": result.get("diagnosis"),
    "slack_report": result.get("slack_report"),
}
os.makedirs("data/derived/profiling", exist_ok=True)
out = "data/derived/profiling/wuhan-001-layer2-full-year.json"
with open(out, "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=1)
print(f"[{elapsed:.1f}s] status={result['status']} -> {out}")
print(json.dumps(summary, ensure_ascii=False, indent=1))
sys.exit(0 if result["status"] in ("ok", "optimal") else 1)
