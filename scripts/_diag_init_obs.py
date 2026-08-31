#!/usr/bin/env python3
"""诊断 backend.init 后观测（T 钉设定点 + 蓄冷注入是否生效）。"""

import asyncio
import json
from pathlib import Path

from contracts import ScenarioModel, scenario_to_config
from orchestration.backends.thermasim import ThermasimBackend
from orchestration.core.assemble import assemble_closed_loop_inputs
from thermanexus.control.mpc import MPCController, MPCState

scenario_id = "wuhan-001"
scenario = ScenarioModel.model_validate(
    json.loads(Path(f"data/derived/{scenario_id}/scenario.json").read_text(encoding="utf-8"))
)
config = scenario_to_config(scenario, None)
inputs = assemble_closed_loop_inputs(scenario_id, 168, window="cooling")

_inv = json.loads(
    Path(f"data/derived/{scenario_id}/results/investment_{scenario_id}.json").read_text(encoding="utf-8")
)
_cs_soc = _inv.get("storage_soc", {}).get("cold_storage", {})
cs_start = [float(_cs_soc.get(z, [0.0] * 168)[120]) for z in inputs.zone_ids]

backend = ThermasimBackend()
init_obs = asyncio.run(
    backend.init(
        city="武汉", scenario_id=scenario_id, weather_profile=inputs.weather_profile,
        initial_cold_storage_soc={z: v for z, v in zip(inputs.zone_ids, cs_start, strict=True) if v > 0},
        pin_t_indoor_setpoint=26.0,
    )
)
eng = backend._engine if hasattr(backend, "_engine") else None
print("profile len:", len(inputs.weather_profile.T_ambient))
print("profile[70:74]:", [round(v,1) for v in inputs.weather_profile.T_ambient[70:74]])
print("window_start:", inputs.window_start)
ts = list(init_obs.zone_indoor_temps.values())
print("init_obs T: min=%.1f max=%.1f mean=%.1f" % (min(ts), max(ts), sum(ts) / len(ts)))
print("first 6:", [round(v, 1) for v in ts[:6]])
cs = {k: v for k, v in init_obs.storage_soc.items() if k.startswith("cold_storage")}
print("init_obs cs_soc sum:", round(sum(cs.values()), 1), "first 4:", [round(v, 1) for v in list(cs.values())[:4]])
