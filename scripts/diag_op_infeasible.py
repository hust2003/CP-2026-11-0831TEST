"""op 全季 infeasible 根因诊断——窗口扫描 + 约束组消减（54-zone xian-54-001）。

Job 3739/3740 实证：有/无 vel_cap 均 infeasible（slack 退化全 1.0）→
管径非根因；168h 窗口全约束 optimal → 不可行性与时段尺度相关。

用法：PYTHONPATH=. uv run python scripts/diag_op_infeasible.py [hours] [start] [--no-invest]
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
HOURS = int(sys.argv[1]) if len(sys.argv) > 1 else 168
START = int(sys.argv[2]) if len(sys.argv) > 2 else 0
DO_INVEST = "--no-invest" not in sys.argv

t0 = time.time()
pipeline = run_scenario_pipeline(SCENARIO, n_typical_days=K)
config = pipeline.config
mi = pipeline.model_input
print(f"[{time.time()-t0:.1f}s] pipeline zones={mi.n_zones} sources={mi.n_sources}")

if DO_INVEST:
    sol_inv, inv_model = solve_investment(
        config, mi,
        peak_day_model_input=pipeline.peak_day_model_input,
        solver_timeout_s=3600, threads=16,
        return_model=True,
    )
    print(f"[{time.time()-t0:.1f}s] inv status={sol_inv.status} obj={sol_inv.objective/1e8:.2f}亿")
    caps, sto, soc = _extract_investment_outputs(inv_model)
    diams = invested_pipe_diameters_mm(inv_model) or None
    print(f"[{time.time()-t0:.1f}s] caps={len(caps)} sto={len(sto)} diams={len(diams) if diams else 0}")
    json.dump(
        {"caps": caps, "sto": sto, "soc": soc, "diams": diams},
        open("data/derived/diag_invest_snapshot.json", "w"),
    )
else:
    snap = json.load(open("data/derived/diag_invest_snapshot.json"))
    caps, sto, soc, diams = (
        snap["caps"], snap["sto"], snap["soc"], snap.get("diams"),
    )
    print(f"[{time.time()-t0:.1f}s] loaded invest snapshot caps={len(caps)}")

mi_full = assemble_model_input(
    config, pipeline.weather, pipeline.demand_dict, None
)
mi_w = mi_full.slice_time(START, START + HOURS)
print(
    f"[{time.time()-t0:.1f}s] window {HOURS}h mi_full={mi_full.n_timesteps} "
    f"slice={mi_w.n_timesteps}"
)

# 基线：全约束（含 vel_cap）
op_model = build_operation_model(
    config, mi_w, caps,
    pipe_diameter_mm=diams, storage_capacities=sto or None,
    initial_soc=soc or None,
)
r = solve(op_model, solver_timeout_s=600, threads=16)
print(f"[{time.time()-t0:.1f}s] full-constraints status={r.status}")
if r.slack_report:
    print("  slack:", {k: round(v, 3) for k, v in list(r.slack_report.items())[:25]})

# 消减定位：逐个 del 约束组
groups = [
    ("pipe_capacity", "vel_cap"),
    ("storage_dynamics", "储能动力学"),
    ("legacy_network", "C17 legacy"),
    ("pipe_peak_flow", "w_p 绑定"),
    ("ramp", "爬坡"),
    ("comfort", "舒适带"),
    ("supply_temp", "供水温度"),
    ("cascade", "品位分级"),
    ("high_grade", "高温级"),
    ("electric_balance", "电力平衡"),
    ("chp_coupling", "CHP 耦合"),
    ("biomass_supply", "生物质供给"),
    ("min_uptime", "最小运行"),
]
for name, label in groups:
    m = build_operation_model(
        config, mi_w, caps,
        pipe_diameter_mm=diams, storage_capacities=sto or None,
        initial_soc=soc or None,
    )
    if hasattr(m, name):
        m.del_component(getattr(m, name))
    rr = solve(m, solver_timeout_s=600, threads=16)
    mark = "OK " if rr.status in ("ok", "optimal") else "INF"
    print(f"[{time.time()-t0:.1f}s] del {name:20s} ({label:10s}) → {mark} {rr.status}")
    if rr.status in ("ok", "optimal") and hasattr(m, name):
        print(f"  *** {name} ({label}) 是关键约束——删除后可行！")
