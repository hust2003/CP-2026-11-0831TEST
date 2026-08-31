"""op 全季一次性删除全部可删约束（保留 thermal_balance/pipe_peak_flow）——54-zone。

真消减（真实组件名，2026-08-11 枚举 23 组件）。单次 solve 判定：
- optimal → 根因在删除的 9 组（逐个加回定位）
- infeasible → 根因在 thermal_balance（C2 平衡——供需/参数矛盾）或
  pipe_peak_flow（w_p 绑定）

用法：PYTHONPATH=. uv run python scripts/diag_op_allbut_thermal.py [--also-pipe-flow]
输出：data/derived/diag_allbut_thermal.json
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

DELETABLE = [
    "capacity_limit", "cascade_high_balance", "cascade_high_cap",
    "cascade_low_balance", "comfort_init", "comfort_lower", "comfort_upper",
    "ramp_down", "ramp_up", "soc_balance", "soc_init_pin", "soc_upper",
    "storage_c_rate_charge", "storage_c_rate_discharge",
    "supply_temp_feasibility", "supply_temp_zone_derating",
    "_capture_heat_parasitic", "_capture_heat_recovery", "_capture_rate_limit",
    "electric_balance", "pipe_capacity",
]
if "--also-pipe-flow" in sys.argv:
    DELETABLE.append("pipe_peak_flow")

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
deleted: list[str] = []
for comp in DELETABLE:
    if hasattr(m, comp):
        m.del_component(getattr(m, comp))
        deleted.append(comp)
print(f"[{time.time()-t0:.1f}s] deleted {len(deleted)}: {deleted}")

t1 = time.perf_counter()
r = solve(m, solver_timeout_s=TIMEOUT_S, threads=THREADS)
dt = time.perf_counter() - t1
mark = "OK " if r.status in ("ok", "optimal") else "INF"
print(f"[{time.time()-t0:.1f}s] all-but-thermal status={r.status} ({dt:.0f}s) → {mark}")

report = {
    "deleted": deleted,
    "status": r.status,
    "solver_time_s": dt,
    "objective_cny": r.objective,
    "slack_report": {k: round(v, 3) for k, v in (r.slack_report or {}).items()},
    "wall_clock_s": round(time.time() - t0, 1),
}
json.dump(report, open("data/derived/diag_allbut_thermal.json", "w"),
          ensure_ascii=False, indent=1)
print(json.dumps(report, ensure_ascii=False, indent=1)[:2500])
print("DONE → data/derived/diag_allbut_thermal.json")
