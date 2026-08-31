#!/usr/bin/env python3
"""MPC step-0 LP 诊断：新投资容量下 48h 子问题可行性 + slack 定位。

直接构造闭环第一个 model_input 的操作 LP（同 MPC step 路径：t_indoor_init
钉 26、cold_storage soc_init 钉 0、容量钳 0 注入），求解并打印
slack_report——判定 fallback 根因（容量缺口 vs 蓄冷初始 SOC vs 其他）。
"""

import json
from pathlib import Path

from contracts import ScenarioModel, scenario_to_config
from orchestration.core.assemble import (
    _load_investment_capacities,
    assemble_closed_loop_inputs,
)
from thermanexus.optimization._base_model import _build_base_model
from thermanexus.optimization.constraints._registry import OPERATION_CONSTRAINTS
from thermanexus.optimization.operation import fix_capacities
from thermanexus.optimization.solver import solve

scenario_id = "wuhan-001"
scenario = ScenarioModel.model_validate(
    json.loads(Path(f"data/derived/{scenario_id}/scenario.json").read_text(encoding="utf-8"))
)
config = scenario_to_config(scenario, None)

inputs = assemble_closed_loop_inputs(scenario_id, 168, window="cooling")
mi0 = inputs.model_inputs[0]
print("window start:", inputs.window_start, "n_steps:", len(inputs.model_inputs))
print("48h demand max zone-sum MW:", round(float(mi0.demand.sum(axis=1).max()), 1))

caps = _load_investment_capacities(
    Path("data/derived") / scenario_id / "results", scenario_id
)
print("capacities:", {k: round(sum(v.values()), 1) for k, v in caps.items()})

n_z = len(inputs.zone_ids)
# 预热口径：蓄冷初始 SOC = 投资解夏季段起点（包络日首小时——运营稳态）
inv = json.loads(Path("data/derived/wuhan-001/results/investment_wuhan-001.json").read_text(encoding="utf-8"))
_soc_arr = inv["storage_soc"]["cold_storage"]
soc_warm = {z: float(_soc_arr[z][120]) for z in inputs.zone_ids if z in _soc_arr}
print("warm SOC sum MWh:", round(sum(soc_warm.values()), 1))
model = _build_base_model(
    config,
    mi0,
    OPERATION_CONSTRAINTS,
    t_indoor_init=[26.0] * n_z,
    soc_init={"cold_storage": soc_warm},
)
from thermanexus.control.mpc import _mpc_capacities

fix_capacities(model, _mpc_capacities(config, mi0, caps))
res = solve(model, "cost", solver_timeout_s=20, solver_method="simplex")
print("status:", res.status, "time:", round(res.solver_time_s, 2), "s")
if res.slack_report:
    top = sorted(res.slack_report.items(), key=lambda kv: abs(kv[1]), reverse=True)[:12]
    for k, v in top:
        print(f"  {k}: {v:.3f}")
else:
    print("no slack report")
