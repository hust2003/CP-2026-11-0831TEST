"""管径定径不动点迭代——op 全季无 vel_cap 提流 → w_p 下限 → 重解 → 重跑（spec §4 预案）。

Job 3739 实证：峰值日辅助 LP（24h）提取的 w_p^peak 仍低于 op 全季实际
调度流量（slack: pipe_flow infeasible）——定径需按 op 全季（无 vel_cap）
的真实逐管峰值迭代收紧：

    0. 投资 ①+②+③（现状，含峰值日下限）→ capacities/定径
    1. op 全季模型剔除 vel_cap（del pipe_capacity）重解 → 逐管峰值 w_p^op
    2. 对比投资定径 vel_cap → 超限清单（诊断证据）
    3. 新下限 = max(w_p^peak, w_p^op) → 重解投资 → 新定径
    4. 重跑 op 全季（真实定径）→ optimal?（仍违反 → 循环 1-4 收敛判定）

输出：data/derived/pipe_flow_fixed_point.json
"""

import json
import os
import time

import numpy as np
import pyomo.environ as pyo

from contracts.pipe_physics import v_max_dual_index, vel_cap_mw
from orchestration.core.planning import run_operation_pipeline
from thermanexus.data.pipeline import assemble_model_input, run_scenario_pipeline
from thermanexus.optimization.constraints._pipe_flow import _design_delta_t
from thermanexus.optimization.constraints._registry import CONSTRAINT_REGISTRY
from thermanexus.optimization.investment import (
    build_investment_model,
    solve_investment,
)
from thermanexus.optimization.operation import build_operation_model
from thermanexus.optimization.solver import invested_pipe_diameters_mm, solve

SCENARIO = "xian-54-001"
K = 5
INV_TIMEOUT_S = 3600
OP_TIMEOUT_S = 14000
THREADS = 16
MAX_ITER = 3

t0 = time.time()


def vel_cap_of(diams: dict[int, float], config, p: int, fallback_mm: float) -> float:
    d_mm = diams.get(p) or fallback_mm
    d_m = d_mm / 1000.0
    return vel_cap_mw(d_m, v_max_dual_index(d_m), delta_t=_design_delta_t(config))


def main() -> None:
    os.makedirs("data/derived", exist_ok=True)

    # --- Step 0: 投资 ①+②+③（现状） ---
    pipeline = run_scenario_pipeline(SCENARIO, n_typical_days=K)
    config = pipeline.config
    mi = pipeline.model_input
    print(f"[{time.time()-t0:.1f}s] pipeline zones={mi.n_zones} sources={mi.n_sources}")
    sol_inv, inv_model = solve_investment(
        config, mi,
        peak_day_model_input=pipeline.peak_day_model_input,
        solver_timeout_s=INV_TIMEOUT_S, threads=THREADS,
        return_model=True,
    )
    print(
        f"[{time.time()-t0:.1f}s] inv0 status={sol_inv.status} "
        f"obj={sol_inv.objective/1e8:.2f}亿"
    )
    if sol_inv.status not in ("ok", "optimal"):
        print("投资不可行——不动点迭代无意义，退出")
        return
    from orchestration.core.planning import _extract_investment_outputs

    caps, sto, soc = _extract_investment_outputs(inv_model)
    diams0 = invested_pipe_diameters_mm(inv_model) or {}
    w_peak = sol_inv.pipe_peak_flow_report or {}
    w_peak_map = w_peak.get("w_p_peak_mw", {}) if isinstance(w_peak, dict) else {}
    print(
        f"[{time.time()-t0:.1f}s] caps={len(caps)} sources, "
        f"diams={len(diams0)}, w_peak_pipes={len(w_peak_map)}"
    )

    # 全季 ModelInput（op 口径，复刻 run_operation_pipeline Step 2）
    weather = pipeline.weather
    demand_dict = pipeline.demand_dict
    mi_full = assemble_model_input(config, weather, demand_dict, None)

    # --- 迭代 ---
    diams = diams0
    report: dict = {"iterations": []}
    for it in range(1, MAX_ITER + 1):
        print(f"\n[{time.time()-t0:.1f}s] === 迭代 {it} ===")
        # 1. op 全季无 vel_cap 提流
        op_model = build_operation_model(
            config, mi_full, caps,
            pipe_diameter_mm=diams or None,
            storage_capacities=sto or None,
            initial_soc=soc or None,
        )
        op_model.del_component(op_model.pipe_capacity)
        r = solve(op_model, solver_timeout_s=OP_TIMEOUT_S, threads=THREADS)
        print(
            f"[{time.time()-t0:.1f}s] op-no-velcap status={r.status} "
            f"solver={r.solver_time_s:.0f}s"
        )
        if r.status not in ("ok", "optimal"):
            print("op 无 vel_cap 仍不可行——容量/调度问题非管径问题，退出")
            report["failure"] = "op_no_velcap_infeasible"
            break
        w_op: dict[int, float] = {}
        for p in op_model.P:
            w_op[int(p)] = float(
                max(
                    pyo.value(op_model.q_plus[t, p]) + pyo.value(op_model.q_minus[t, p])
                    for t in op_model.T
                )
            )
        # 2. 对比定径 vel_cap → 超限清单
        def_diams = {
            int(p): float(op_model._pipe_defs[p].diameter_mm) for p in op_model.P
        }
        exceeded: dict[int, dict] = {}
        for p, flow in w_op.items():
            cap = vel_cap_of(diams, config, p, def_diams.get(p, 300.0))
            if flow > cap * (1 + 1e-6) + 1e-6:
                exceeded[p] = {"flow_mw": flow, "cap_mw": cap, "diam_mm": diams.get(p)}
        print(
            f"[{time.time()-t0:.1f}s] pipes={len(w_op)} exceeded={len(exceeded)} "
            f"max_w={max(w_op.values()):.1f} MW"
        )
        # 3. 新下限 → 重解投资
        new_floor = {
            p: max(float(w_peak_map.get(str(p), 0.0)), w)
            for p, w in w_op.items()
        }
        inv2 = build_investment_model(config, mi)
        inv2.peak_flow_param = pyo.Param(
            inv2.P, initialize={p: new_floor[p] for p in inv2.P}
        )
        CONSTRAINT_REGISTRY["peak_flow_floor"](inv2, config, mi)
        r2 = solve(inv2, "cost", solver_timeout_s=INV_TIMEOUT_S, threads=THREADS)
        print(
            f"[{time.time()-t0:.1f}s] inv{it} status={r2.status} "
            f"obj={r2.objective/1e8:.2f}亿"
        )
        if r2.status not in ("ok", "optimal"):
            print("重解投资不可行——退出")
            report["failure"] = "reinvest_infeasible"
            break
        diams = invested_pipe_diameters_mm(inv2) or {}
        # 4. 重跑 op 全季（真实定径）
        result = run_operation_pipeline(
            SCENARIO,
            capacities=caps,
            storage_capacities=sto,
            initial_soc=soc,
            pipe_diameter_mm=diams,
        )
        status = result["status"]
        print(
            f"[{time.time()-t0:.1f}s] op-full status={status} "
            f"obj={result.get('objective')}"
        )
        report["iterations"].append(
            {
                "it": it,
                "w_p_op_pipes": len(w_op),
                "exceeded_pipes": len(exceeded),
                "exceeded_detail": {str(k): v for k, v in list(exceeded.items())[:20]},
                "inv_status": r2.status,
                "inv_objective_cny": r2.objective,
                "op_status": status,
                "op_objective_cny": result.get("objective"),
            }
        )
        if status in ("ok", "optimal"):
            report["converged"] = True
            report["final_inv_objective_cny"] = r2.objective
            report["final_diams_pipes"] = len(diams)
            break
        if it == MAX_ITER:
            report["converged"] = False
            report["max_iter_reached"] = True

    report["wall_clock_s"] = round(time.time() - t0, 1)
    with open("data/derived/pipe_flow_fixed_point.json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f"\n[{time.time()-t0:.1f}s] DONE → data/derived/pipe_flow_fixed_point.json")
    print(json.dumps(report, ensure_ascii=False, indent=1)[:3000])


if __name__ == "__main__":
    main()
