"""诊断：168h 制冷闭环逐步求解状态（超时 vs 不可行）+ 关键状态轨迹。"""

import asyncio
import json
import time
from pathlib import Path

from contracts import ScenarioModel, scenario_to_config
from orchestration.backends.thermasim import ThermasimBackend
from orchestration.core.assemble import _load_investment_capacities, assemble_closed_loop_inputs
from orchestration.core.closed_loop import run_mpc_closed_loop
from thermanexus.control.mpc import MPCController, MPCState

scenario_id = "wuhan-001"
path = Path(f"data/derived/{scenario_id}/scenario.json")
scenario = ScenarioModel.model_validate(json.loads(path.read_text(encoding="utf-8")))
config = scenario_to_config(scenario, None)
inputs = assemble_closed_loop_inputs(scenario_id, 168, window="cooling")
backend = ThermasimBackend()

caps = _load_investment_capacities(
    Path("data/derived") / scenario_id / "results", scenario_id
)
controller = MPCController(scenario_to_config(scenario), mode="lp", capacities=caps)

# 包装 step 记录求解状态 + 失败时松弛报告
orig_step = controller.step
status_log: list[dict[str, object]] = []
t_obs_log: list[dict[str, object]] = []


def logged_step(state, t, model_input=None, weather=None):
    t0 = time.time()
    r = orig_step(state, t, model_input=model_input, weather=weather)
    rec: dict[str, object] = {"t": t, "status": r.status, "dt_s": round(time.time() - t0, 2)}
    if r.status != "optimal":
        rec["T_indoor_state"] = [round(v, 2) for v in state.T_indoor[:5]]
        rec["cs_soc"] = [round(v, 2) for v in state.cold_storage_soc[:5]]
        rec["T_amb"] = round(float(model_input.T_ambient[0]), 1) if model_input is not None else None
    status_log.append(rec)
    return r


controller.step = logged_step  # type: ignore[method-assign]

init_obs = asyncio.run(
    backend.init(
        city="武汉", scenario_id=scenario_id, weather_profile=inputs.weather_profile,
        # 制冷验收：初始 T 钉冷却设定点（26——sim 建筑 setpoint 是采暖
        # 设定点 tn_C≈20；验收从舒适带内运营状态起步）
        pin_t_indoor_setpoint=float(
            getattr(getattr(config, "optimization", None), "cooling_setpoint_c", 26.0)
        ),
    )
)
# 2026-08-14 蓄冷初始 SOC 口径：投资解夏季段起点（包络日首小时——运营
# 稳态，非冷启动 0）。投资 LP 的 C13 循环在包络日首小时 SOC=8,216 MWh
# （削峰设计）；闭环验收测峰值周运行，从该稳态起步（否则蓄冷无货 →
# 峰值小时容量缺口 → step-0 infeasible）。
_inv = json.loads(
    Path(f"data/derived/{scenario_id}/results/investment_{scenario_id}.json").read_text(encoding="utf-8")
)
_cs_soc = _inv.get("storage_soc", {}).get("cold_storage", {})
_cs_soc_start = [
    float(_cs_soc.get(z, [0.0] * 168)[120]) if z in _cs_soc else 0.0
    for z in inputs.zone_ids
]
print("cold_storage initial SOC sum MWh:", round(sum(_cs_soc_start), 1))
initial = MPCState(
    T_indoor=[26.0] * len(inputs.zone_ids),
    soc=[0.0] * len(inputs.storage_ids),
    T_out_recent=[],
    cold_storage_soc=_cs_soc_start,
)
try:
    res = asyncio.run(
        run_mpc_closed_loop(
            controller,
            backend,
            city="武汉",
            scenario_id=scenario_id,
            initial_state=initial,
            inputs=inputs,
            # 2026-08-16 需求反馈开启（offset-free——观测偏差吸收 LP-sim
            # 口径残差，低热容 zone 不再极端偏离；验收判据 T 带内）
            demand_feedback_alpha=0.7,
        )
    )
    print("LOOP COMPLETED", len(res.trajectory))
    # 完整轨迹观测温度统计
    for i, indoor in enumerate(res.indoor_observed):
        vals = list(indoor.values())
        t_obs_log.append(
            {
                "t": i,
                "T_mean": round(sum(vals) / len(vals), 2),
                "T_min": round(min(vals), 2),
                "T_max": round(max(vals), 2),
            }
        )
except RuntimeError as exc:
    print("RUNTIME ERROR:", str(exc)[:120])
finally:
    fails = [s for s in status_log if s["status"] != "optimal"]
    print(
        f"steps={len(status_log)} non_optimal={len(fails)} "
        f"max_dt={max(s['dt_s'] for s in status_log)}s"
    )
    for s in fails[:5]:
        print("  ", s)
    json.dump({"status_log": status_log, "t_obs": t_obs_log},
              open("data/derived/verify_status_log.json", "w"), indent=1)
