"""op 全季（无 vel_cap）约束组消减——定位全季 infeasible 根因（54-zone）。

Job 3740 实证：无 vel_cap 仍 infeasible（slack 退化全 1.0 无价值）；
168h 窗口全 optimal（含极端期窗口 timeout 非 infeasible）→ 不可行性
来自全季尺度（储能 SOC 长链 / legacy 封顶 / 跨期组合）。

用法：PYTHONPATH=. uv run python scripts/diag_op_fullseason_reduce.py <group_name>...
例：  ... storage_dynamics legacy_network ramp comfort capacity
输出：data/derived/diag_fullseason_reduce.json
"""

import json
import sys
import time

from orchestration.core.planning import _extract_investment_outputs
from thermanexus.data.pipeline import assemble_model_input, run_scenario_pipeline
from thermanexus.optimization.investment import solve_investment
from thermanexus.optimization.operation import build_operation_model
from thermanexus.optimization.solver import invested_pipe_diameters_mm, solve

SCENARIO = "xian-54-001"
K = 5
TIMEOUT_S = 14000
THREADS = 16
GROUPS = sys.argv[1:] or ["storage_dynamics", "legacy_network", "ramp", "comfort"]

t0 = time.time()
pipeline = run_scenario_pipeline(SCENARIO, n_typical_days=K)
config = pipeline.config
print(f"[{time.time()-t0:.1f}s] pipeline zones={len(config.spatial.zones)}")

snap = json.load(open("data/derived/diag_invest_snapshot.json"))
caps, sto, soc, diams = snap["caps"], snap["sto"], snap["soc"], snap.get("diams")
print(f"[{time.time()-t0:.1f}s] snapshot caps={len(caps)} sto={len(sto)}")

mi_full = assemble_model_input(config, pipeline.weather, pipeline.demand_dict, None)
print(f"[{time.time()-t0:.1f}s] mi_full={mi_full.n_timesteps}")

report: dict = {}
for name in GROUPS:
    m = build_operation_model(
        config, mi_full, caps,
        pipe_diameter_mm=diams, storage_capacities=sto or None,
        initial_soc=soc or None,
    )
    # 无 vel_cap（job 3740 已证管径非根因）
    m.del_component(m.pipe_capacity)
    if hasattr(m, name):
        m.del_component(getattr(m, name))
    t1 = time.perf_counter()
    r = solve(m, solver_timeout_s=TIMEOUT_S, threads=THREADS)
    dt = time.perf_counter() - t1
    mark = "OK " if r.status in ("ok", "optimal") else "INF"
    print(f"[{time.time()-t0:.1f}s] del {name:20s} → {mark} {r.status} ({dt:.0f}s)")
    report[name] = {"status": r.status, "solver_time_s": dt,
                    "objective_cny": r.objective}
    if r.status in ("ok", "optimal"):
        print(f"  *** {name} 是关键约束组——删除后全季可行！")

report["wall_clock_s"] = round(time.time() - t0, 1)
json.dump(report, open("data/derived/diag_fullseason_reduce.json", "w"),
          ensure_ascii=False, indent=1)
print(f"DONE → data/derived/diag_fullseason_reduce.json")
