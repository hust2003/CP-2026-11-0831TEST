"""op 全季批量约束组消减——一次删多组定位根因（54-zone xian-54-001）。

前两轮单组消减（vel_cap/storage/legacy/ramp/comfort/supply_temp/cascade/
capacity）全 infeasible → 批量删除剩余"业务约束"（源类型/调度软约束），
判定根因在"基本结构"（thermal_balance/tree/siting/substation/pipe 流）
还是"源类型约束组合"（chp/electric/biomass/min_uptime 等）。

用法：PYTHONPATH=. uv run python scripts/diag_op_bulk_reduce.py [--keep-tree]
输出：data/derived/diag_bulk_reduce.json
"""

import json
import sys
import time

from thermanexus.data.pipeline import assemble_model_input, run_scenario_pipeline
from thermanexus.optimization.operation import build_operation_model
from thermanexus.optimization.solver import solve

SCENARIO = "xian-54-001"
K = 5
TIMEOUT_S = 14000
THREADS = 16

# 批量删除组（源类型/调度语义——前两轮已排除的业务组不在此列）
BULK = [
    "electric_balance", "chp_coupling", "chp_min_load", "biomass_supply",
    "min_uptime", "high_grade", "legacy_temp", "cooling_gate",
    "city_mode", "carbon_capture", "siting", "substation",
]
if "--keep-tree" not in sys.argv:
    BULK.append("tree")

t0 = time.time()
pipeline = run_scenario_pipeline(SCENARIO, n_typical_days=K)
config = pipeline.config
print(f"[{time.time()-t0:.1f}s] pipeline zones={len(config.spatial.zones)}")

snap = json.load(open("data/derived/diag_invest_snapshot.json"))
caps, sto, soc, diams = snap["caps"], snap["sto"], snap["soc"], snap.get("diams")

mi_full = assemble_model_input(config, pipeline.weather, pipeline.demand_dict, None)
print(f"[{time.time()-t0:.1f}s] mi_full={mi_full.n_timesteps}")

m = build_operation_model(
    config, mi_full, caps,
    pipe_diameter_mm=diams, storage_capacities=sto or None,
    initial_soc=soc or None,
)
# 无 vel_cap（已证非根因）
m.del_component(m.pipe_capacity)
deleted: list[str] = []
for name in BULK:
    if hasattr(m, name):
        m.del_component(getattr(m, name))
        deleted.append(name)
print(f"[{time.time()-t0:.1f}s] deleted {len(deleted)} groups: {deleted}")

t1 = time.perf_counter()
r = solve(m, solver_timeout_s=TIMEOUT_S, threads=THREADS)
dt = time.perf_counter() - t1
print(f"[{time.time()-t0:.1f}s] bulk-reduce status={r.status} ({dt:.0f}s)")

report = {
    "deleted_groups": deleted,
    "status": r.status,
    "solver_time_s": dt,
    "objective_cny": r.objective,
    "slack_report": {k: round(v, 3) for k, v in (r.slack_report or {}).items()},
    "wall_clock_s": round(time.time() - t0, 1),
}
json.dump(report, open("data/derived/diag_bulk_reduce.json", "w"),
          ensure_ascii=False, indent=1)
print(json.dumps(report, ensure_ascii=False, indent=1)[:2500])
print("DONE → data/derived/diag_bulk_reduce.json")
