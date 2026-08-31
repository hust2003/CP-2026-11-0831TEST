#!/usr/bin/env python3
"""检查投资 LP 的 C2 平衡在夏季段峰值小时是否自洽。

用 invest json 的 dispatch/SOC 固定模型变量，检查 C2@t=121 的
body − demand（应为 0 若 invest 解真实可行）。诊断 invest optimal
与"供给上限 < 需求"表面矛盾。
"""

import json
from pathlib import Path

import pyomo.environ as pyo

from contracts import ScenarioModel, scenario_to_config
from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization.investment import build_investment_model

scenario_id = "wuhan-001"
scenario = ScenarioModel.model_validate(
    json.loads(Path(f"data/derived/{scenario_id}/scenario.json").read_text(encoding="utf-8"))
)
config = scenario_to_config(scenario, None)
pr = run_scenario_pipeline(scenario_id)
mi = pr.model_input

model = build_investment_model(config, mi)

# 固定变量为 invest 解
inv = json.loads(
    Path(f"data/derived/{scenario_id}/results/investment_{scenario_id}.json").read_text(encoding="utf-8")
)
for tech, zmap in inv["dispatch"].items():
    for z, vals in zmap.items():
        for t, v in enumerate(vals):
            if (t, tech, z) in model.x_out:
                model.x_out[t, tech, z].set_value(float(v))
# 蓄冷 SOC 从 storage_soc 反推净充放（差分）
soc = inv["storage_soc"].get("cold_storage", {})
for z, vals in soc.items():
    for t in range(len(vals) - 1):
        # 净充电 = (SOC[t+1] − SOC[t]) / dt（近似——忽略 RTE 精确项）
        net = float(vals[t + 1]) - float(vals[t])
        if (t, "cold_storage", z) in model.x_charge:
            model.x_charge[t, "cold_storage", z].set_value(max(net, 0.0))
            model.x_discharge[t, "cold_storage", z].set_value(max(-net, 0.0))

m_dem = sum(pyo.value(model.demand[121, z]) for z in model.Z)
print("model.demand@121 zone-sum:", round(m_dem, 1), "vs mi.demand@121:", round(float(mi.demand[121].sum()), 1))
print("C2 ncons:", len(model.thermal_balance) if hasattr(model, "thermal_balance") else "ABSENT")
print("capacity_limit ncons:", len(model.capacity_limit) if hasattr(model, "capacity_limit") else "ABSENT")
print("cooling_gate ncons:", len(model.cooling_gate) if hasattr(model, "cooling_gate") else "ABSENT")

T_summer = [121]
for t in T_summer:
    body = 0.0
    for i in model.I:
        for z in model.Z:
            body += model.x_out[t, i, z].value or 0.0
    for s in model.S:
        for z in model.Z:
            body += (model.x_discharge[t, s, z].value or 0.0) - (model.x_charge[t, s, z].value or 0.0)
    # 管网 q 项（投资 json flows 未含——近似跳过）与 loss
    for p in model.P:
        body -= pyo.value(model.pipe_loss[p]) if hasattr(model, "pipe_loss") else 0.0
    demand = float(pyo.value(model.demand[t, next(iter(model.Z))])) if False else 0.0
    # 直接读 ModelInput demand
    demand = float(mi.demand[t].sum())
    print(f"C2@t={t}: supply+storage={body:.1f} demand={demand:.1f} delta={body - demand:+.1f} MW")
    print(f"  x_T_indoor exists: {hasattr(model, 'x_T_indoor')}, cooling_mask_t: {hasattr(model, 'cooling_mask_t')}")
