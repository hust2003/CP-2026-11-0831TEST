"""54-zone op 全季 simplex 重解——判别 ipm 数值误判 vs 真 infeasible。

job 3739（ipm，默认）报 infeasible；3751 删 21 约束后 timeout——无法
区分"真不可行"与"规模难解/ipm 数值问题"（a711434 先例：simplex 首解
后 IPM 假超时）。本实验用 simplex + 完整约束重解。

用法：PYTHONPATH=. uv run python scripts/diag_op_simplex.py
输出：data/derived/diag_simplex.json
"""

import json
import time

from thermanexus.data.pipeline import assemble_model_input, run_scenario_pipeline
from thermanexus.optimization.operation import build_operation_model
from thermanexus.optimization.solver import solve

SCENARIO = "xian-54-001"
K = 5
TIMEOUT_S = 14000
THREADS = 16

t0 = time.time()
pipeline = run_scenario_pipeline(SCENARIO, n_typical_days=K)
config = pipeline.config
print(f"[{time.time()-t0:.1f}s] pipeline zones={len(config.spatial.zones)}")

snap = json.load(open("data/derived/diag_invest_snapshot.json"))
caps, sto, soc, diams = snap["caps"], snap["sto"], snap["soc"], snap.get("diams")
mi_full = assemble_model_input(config, pipeline.weather, pipeline.demand_dict, None)

m = build_operation_model(
    config, mi_full, caps,
    pipe_diameter_mm=diams, storage_capacities=sto or None,
    initial_soc=soc or None,
)
t1 = time.perf_counter()
r = solve(m, solver_timeout_s=TIMEOUT_S, solver_method="simplex", threads=THREADS)
dt = time.perf_counter() - t1
print(f"[{time.time()-t0:.1f}s] simplex status={r.status} ({dt:.0f}s) "
      f"term={getattr(r, 'termination_condition', None)}")
if r.slack_report:
    print("slack:", {k: round(v, 3) for k, v in list(r.slack_report.items())[:15]})

report = {
    "method": "simplex", "status": r.status, "solver_time_s": dt,
    "objective_cny": r.objective, "termination_condition": r.termination_condition,
    "slack_report": {k: round(v, 3) for k, v in (r.slack_report or {}).items()},
    "wall_clock_s": round(time.time() - t0, 1),
}
json.dump(report, open("data/derived/diag_simplex.json", "w"),
          ensure_ascii=False, indent=1)
print("DONE → data/derived/diag_simplex.json")
