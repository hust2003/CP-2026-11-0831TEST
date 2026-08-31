"""op 全季真消减——按真实 Pyomo 组件名删除约束（54-zone xian-54-001）。

前两轮（3744/3748）消减用注册名查组件——组件名不匹配（capacity_limit/
soc_balance/ramp_up 等）→ hasattr 全 False → 假删除（每轮都在解同一
完整模型）。真实激活约束（23 组件）已枚举，本脚本按真实组件名消减。

用法：PYTHONPATH=. uv run python scripts/diag_op_true_reduce.py [group...]
组名：capacity cascade comfort ramp storage supply_temp carbon_capture
      thermal_balance electric_balance pipe_flow
输出：data/derived/diag_true_reduce.json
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

# 真实组件名映射（2026-08-11 枚举 54-zone op 全季模型）
GROUPS: dict[str, list[str]] = {
    "capacity": ["capacity_limit"],
    "cascade": ["cascade_high_balance", "cascade_high_cap", "cascade_low_balance"],
    "comfort": ["comfort_init", "comfort_lower", "comfort_upper"],
    "ramp": ["ramp_down", "ramp_up"],
    "storage": [
        "soc_balance", "soc_init_pin", "soc_upper",
        "storage_c_rate_charge", "storage_c_rate_discharge",
    ],
    "supply_temp": ["supply_temp_feasibility", "supply_temp_zone_derating"],
    "carbon_capture": [
        "_capture_heat_parasitic", "_capture_heat_recovery", "_capture_rate_limit",
    ],
    "thermal_balance": ["thermal_balance"],
    "electric_balance": ["electric_balance"],
    "pipe_flow": ["pipe_capacity", "pipe_peak_flow"],
}

WANT = sys.argv[1:] or ["all_except_thermal"]
if WANT == ["all_except_thermal"]:
    WANT = [g for g in GROUPS if g != "thermal_balance"]

t0 = time.time()
pipeline = run_scenario_pipeline(SCENARIO, n_typical_days=K)
config = pipeline.config
print(f"[{time.time()-t0:.1f}s] pipeline zones={len(config.spatial.zones)}")

snap = json.load(open("data/derived/diag_invest_snapshot.json"))
caps, sto, soc, diams = snap["caps"], snap["sto"], snap["soc"], snap.get("diams")

mi_full = assemble_model_input(config, pipeline.weather, pipeline.demand_dict, None)
print(f"[{time.time()-t0:.1f}s] mi_full={mi_full.n_timesteps}")

report: dict = {}
for grp in WANT:
    m = build_operation_model(
        config, mi_full, caps,
        pipe_diameter_mm=diams, storage_capacities=sto or None,
        initial_soc=soc or None,
    )
    deleted: list[str] = []
    for comp in GROUPS[grp]:
        if hasattr(m, comp):
            m.del_component(getattr(m, comp))
            deleted.append(comp)
    t1 = time.perf_counter()
    r = solve(m, solver_timeout_s=TIMEOUT_S, threads=THREADS)
    dt = time.perf_counter() - t1
    mark = "OK " if r.status in ("ok", "optimal") else "INF"
    print(
        f"[{time.time()-t0:.1f}s] del {grp:16s} [{','.join(deleted) or 'NONE'}] "
        f"→ {mark} {r.status} ({dt:.0f}s)"
    )
    report[grp] = {
        "deleted": deleted, "status": r.status, "solver_time_s": dt,
        "objective_cny": r.objective,
    }
    if r.status in ("ok", "optimal"):
        print(f"  *** {grp} 是关键约束组——删除后全季可行！")

report["wall_clock_s"] = round(time.time() - t0, 1)
json.dump(report, open("data/derived/diag_true_reduce.json", "w"),
          ensure_ascii=False, indent=1)
print(f"DONE → data/derived/diag_true_reduce.json")
