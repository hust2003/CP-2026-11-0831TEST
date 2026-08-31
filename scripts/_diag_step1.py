#!/usr/bin/env python3
"""闭环 step-1 fallback 诊断：本地跑 step-0（sim 反馈）→ 构建 step-1 LP → slack。

step-0 optimal 但 step-1 fallback——用真实 sim 反馈（T + 蓄冷 SOC）复现
step-1 的 48h LP，判定约束瓶颈（容量/C7 拉回/ramp/供温）。
"""

import asyncio
import json
from pathlib import Path

from contracts import ScenarioModel, scenario_to_config
from orchestration.backends.thermasim import ThermasimBackend
from orchestration.core.assemble import (
    _load_investment_capacities,
    assemble_closed_loop_inputs,
)
from orchestration.core.closed_loop import run_mpc_closed_loop
from thermanexus.control.mpc import MPCController, MPCState
from thermanexus.optimization._base_model import _build_base_model
from thermanexus.optimization.constraints._registry import OPERATION_CONSTRAINTS
from thermanexus.optimization.operation import fix_capacities
from thermanexus.optimization.solver import solve
from thermanexus.control.mpc import _mpc_capacities

scenario_id = "wuhan-001"
scenario = ScenarioModel.model_validate(
    json.loads(Path(f"data/derived/{scenario_id}/scenario.json").read_text(encoding="utf-8"))
)
config = scenario_to_config(scenario, None)
inputs = assemble_closed_loop_inputs(scenario_id, 168, window="cooling")
caps = _load_investment_capacities(
    Path("data/derived") / scenario_id / "results", scenario_id
)

_inv = json.loads(
    Path(f"data/derived/{scenario_id}/results/investment_{scenario_id}.json").read_text(encoding="utf-8")
)
_cs_soc = _inv.get("storage_soc", {}).get("cold_storage", {})
cs_start = [float(_cs_soc.get(z, [0.0] * 168)[120]) for z in inputs.zone_ids]

controller = MPCController(config, mode="lp", capacities=caps)
backend = ThermasimBackend()

init_obs = asyncio.run(
    backend.init(
        city="武汉", scenario_id=scenario_id, weather_profile=inputs.weather_profile,
        initial_cold_storage_soc={
            z: v for z, v in zip(inputs.zone_ids, cs_start, strict=True) if v > 0
        },
        pin_t_indoor_setpoint=float(
            getattr(getattr(config, "optimization", None), "cooling_setpoint_c", 26.0)
        ),
    )
)
initial = MPCState(
    T_indoor=[26.0] * len(inputs.zone_ids),
    soc=[0.0] * len(inputs.storage_ids),
    T_out_recent=[],
    cold_storage_soc=cs_start,
)

# 只跑 1 步（step-0），拿观测
import orchestration.core.closed_loop as cl

orig_init = cl.run_mpc_closed_loop


async def step0_only():
    # 手动推进：backend.init 已做；直接 controller.step(0) 拿 dispatch →
    # ControlCommand（同 closed_loop 转换：site_{zone}_{src} + cold_storage）
    r0 = controller.step(initial, 0, model_input=inputs.model_inputs[0])
    print("step-0 status:", r0.status)
    from contracts import ControlCommand

    zids = inputs.zone_ids
    cmd = ControlCommand(
        timestep=0,
        source_setpoints={
            f"site_{z}_{src}": float(r0.dispatch.get(src, {}).get(z, 0.0))
            for src in inputs.model_inputs[0].source_ids
            for z in zids
        },
        storage_commands={
            f"cold_storage_{z}": float(r0.dispatch.get("cold_storage", {}).get(z, 0.0))
            for z in zids
        },
    )
    obs0 = await backend.step(cmd)
    print("obs0 T (first 5):", [round(v, 1) for v in list(obs0.zone_indoor_temps.values())[:5]])
    print("init_obs T (first 5):", [round(v, 1) for v in list(init_obs.zone_indoor_temps.values())[:5]])
    # zone 0 的 step-0 分派 vs 需求
    z0 = zids[0]
    d0 = float(inputs.model_inputs[0].demand[0, 0])
    disp0 = {src: float(r0.dispatch.get(src, {}).get(z0, 0.0)) for src in inputs.model_inputs[0].source_ids}
    print(f"zone0 t0: demand={d0:.1f} MW dispatch={ {k: round(v,1) for k,v in disp0.items()} }")
    print(f"zone0 t0 demand all src sum={sum(disp0.values()):.1f}")
    cs0 = {k: v for k, v in obs0.storage_soc.items() if k.startswith("cold_storage")}
    print("obs0 cs_soc (first 5):", [round(v, 1) for v in list(cs0.values())[:5]])
    return obs0


async def run_steps():
    obs = await step0_only()
    # 继续跑 step-1、step-2（C2 不等式验证：过冷升温路径）
    for _t in (1, 2):
        t_next = [float(obs.zone_indoor_temps.get(z, 26.0)) for z in inputs.zone_ids]
        cs_next = [float(obs.storage_soc.get(f"cold_storage_{z}", 0.0)) for z in inputs.zone_ids]
        r = controller.step(
            MPCState(T_indoor=t_next, soc=[0.0] * len(inputs.storage_ids), T_out_recent=[], cold_storage_soc=cs_next),
            _t, model_input=inputs.model_inputs[_t],
        )
        print(f"step-{_t} status:", r.status)
        if r.status != "optimal":
            # 诊断：T init 超带 zone + 需求 vs 容量
            dem_t = inputs.model_inputs[_t].demand.sum(axis=1)
            for zi, (t0v, cap_z) in enumerate(zip(t_next[:5], caps.get("absorption_chiller", {}).values())):
                print(f"  zone{zi}: T_init={t0v:.1f} demand0={dem_t[0]:.1f} LiBr_cap={cap_z:.1f}")
        from contracts import ControlCommand
        cmd = ControlCommand(
            timestep=_t,
            source_setpoints={
                f"site_{z}_{src}": float(r.dispatch.get(src, {}).get(z, 0.0))
                for src in inputs.model_inputs[_t].source_ids for z in inputs.zone_ids
            },
            storage_commands={
                f"cold_storage_{z}": float(r.dispatch.get("cold_storage", {}).get(z, 0.0))
                for z in inputs.zone_ids
            },
        )
        obs = await backend.step(cmd)
        print(f"obs{_t} T (first 5):", [round(v, 1) for v in list(obs.zone_indoor_temps.values())[:5]])
    return obs


obs0 = asyncio.run(run_steps())

# step-1 LP 诊断（sim 反馈 T + SOC）
t_next = [float(obs0.zone_indoor_temps.get(z, 26.0)) for z in inputs.zone_ids]
cs_next = [float(obs0.storage_soc.get(f"cold_storage_{z}", 0.0)) for z in inputs.zone_ids]
print("step-1 T init (first 5):", [round(v, 1) for v in t_next[:5]])
print("step-1 cs init (first 5):", [round(v, 1) for v in cs_next[:5]])

mi1 = inputs.model_inputs[1]
model = _build_base_model(
    config,
    mi1,
    OPERATION_CONSTRAINTS,
    t_indoor_init=t_next,
    soc_init={"cold_storage": {z: v for z, v in zip(inputs.zone_ids, cs_next, strict=True)}},
)
fix_capacities(model, _mpc_capacities(config, mi1, caps))
res = solve(model, "cost", solver_timeout_s=20, solver_method="simplex")
print("step-1 LP status:", res.status, "time:", round(res.solver_time_s, 2))
if res.slack_report:
    top = sorted(res.slack_report.items(), key=lambda kv: abs(kv[1]), reverse=True)[:15]
    for k, v in top:
        print(f"  {k}: {v:.3f}")
