"""R1 三场景端到端 runner——投资 LP → 全季运行 LP → S2 出图契约 JSON 落盘。

主结果实验（报告 §5 血肉）的核心管线：对给定场景执行完整链
（k-medoids 典型日聚类 → 投资 LP → 全季 3648h 运行 LP），并把结果
按 ``make_deliverable_figures.py`` 的 S2 数据契约落盘：

- ``operation_result.json`` —— 逐时轨迹（极寒日图/SOC 图/舒适度图）
- ``typical_days.json``   —— medoid 日索引（典型日调度图）
- ``energy_flow.json``    —— 年聚合能流（Sankey 图）
- ``duals.json``          —— 逐时边际供热成本（源-荷热力图）

方法学与 run_xian54_full_season.py 一致（I-1 统一入口：
solve_investment + peak_day_model_input + 投资定径内存传递），
全季 op 走 ``run_operation_pipeline(return_model=True)``（内部完成
peak_demand_mw/t_req_peak/cooling_mask/price_profile 注入）。

用法::

    uv run python -m orchestration.experiments.run_r1_end_to_end  # xian-54-001, K5
    uv run python -m orchestration.experiments.run_r1_end_to_end --scenario jinan-small-city-001
    uv run python -m orchestration.experiments.run_r1_end_to_end \
        --scenario virtual-medium-001 --op-timeout 3600

输出: ``data/derived/{scenario_id}/`` 下 4 个契约 JSON + 终端汇总。
"""
from __future__ import annotations

import argparse
import functools
import json
import sys
import time
from pathlib import Path

import pyomo.environ as pyo

from orchestration.core.planning import (
    _extract_investment_outputs,
    run_operation_pipeline,
)
from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization.investment import solve_investment
from thermanexus.optimization.solver import invested_pipe_diameters_mm

_PROJECT_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_K = 5          # 与 b2/S9 同口径（54-zone K12 曾超 900s 超时）
INV_TIMEOUT_S = 7200
OP_TIMEOUT_S = 14000   # 54-zone 全季实测 ~55min（wuhan 模式）
THREADS = None


def extract_hourly_trajectories(op_model: pyo.ConcreteModel) -> dict[str, object]:
    """从求解后的全季 op 模型提取逐时轨迹（S2 operation_result 契约）。"""
    t_vals = list(op_model.T)
    source_ids = [str(i) for i in op_model.I]
    zone_ids = [str(z) for z in op_model.Z]
    storage_ids = [str(s) for s in op_model.S] if hasattr(op_model, "S") else []

    supply: dict[str, list[float]] = {s: [] for s in source_ids}
    for i in op_model.I:
        i_str = str(i)
        for t in t_vals:
            val = sum(
                float(pyo.value(op_model.x_out[t, i, z]) or 0.0) for z in op_model.Z
            )
            supply[i_str].append(val)

    soc: dict[str, list[float]] = {}
    if hasattr(op_model, "x_soc") and op_model.x_soc is not None:
        for s in op_model.S:
            soc[str(s)] = [
                sum(float(pyo.value(op_model.x_soc[t, s, z]) or 0.0) for z in op_model.Z)
                for t in t_vals
            ]

    indoor: dict[str, list[float]] = {}
    if hasattr(op_model, "x_T_indoor") and op_model.x_T_indoor is not None:
        indoor = {
            str(z): [float(pyo.value(op_model.x_T_indoor[t, z]) or 0.0) for t in t_vals]
            for z in op_model.Z
        }

    return {
        "source_ids": source_ids,
        "zone_ids": zone_ids,
        "storage_ids": storage_ids,
        "supply_mwh": supply,
        "soc_by_storage": soc,
        "indoor_temp": indoor,
    }


def extract_duals(op_model: pyo.ConcreteModel) -> dict[str, object]:
    """逐时边际供热成本（thermal_balance 对偶，CNY/MWh）。

    Pyomo 对偶经 ``model.dual`` Suffix 读取（solve() 已挂
    ``Suffix(direction=IMPORT)``），不是 ``ConstraintData.dual`` 属性。
    """
    if not hasattr(op_model, "dual") or not hasattr(op_model, "thermal_balance"):
        return {"zones": [], "times": [], "dual_cny_per_mwh": []}
    suffix = op_model.dual
    zone_ids = [str(z) for z in op_model.Z]
    times = [int(t) for t in op_model.T]
    # S2 契约：矩阵 [zone][time]（fig_stress_heatmap imshow 行 = zone）
    by_zone: list[list[float]] = []
    for z in op_model.Z:
        row = []
        for t in op_model.T:
            val = suffix.get(op_model.thermal_balance[t, z])
            row.append(float(val) if val is not None else 0.0)
        by_zone.append(row)
    return {"zones": zone_ids, "times": times, "dual_cny_per_mwh": by_zone}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", default="xian-54-001")
    parser.add_argument("--k", type=int, default=DEFAULT_K)
    parser.add_argument("--op-timeout", type=int, default=OP_TIMEOUT_S)
    parser.add_argument("--threads", type=int, default=THREADS)
    args = parser.parse_args()

    t0 = time.time()
    out_dir = _PROJECT_ROOT / "data" / "derived" / args.scenario
    out_dir.mkdir(parents=True, exist_ok=True)

    # --- Step 1: 典型日聚类 + 投资 LP（I-1 统一入口）---
    pipeline = run_scenario_pipeline(args.scenario, n_typical_days=args.k)
    mi = pipeline.model_input
    print(f"[{time.time()-t0:.0f}s] pipeline zones={mi.n_zones} sources={mi.n_sources}")

    # typical_days.json（S2 契约：medoid_indices 0 基日索引 + weights）
    medoid_indices, weights = pipeline.cluster_result
    (out_dir / "typical_days.json").write_text(
        json.dumps(
            {"medoid_indices": [int(i) for i in medoid_indices],
             "weights": [float(w) for w in weights]},
            indent=2,
        ),
        encoding="utf-8",
    )

    sol_inv, inv_model = solve_investment(
        pipeline.config, mi,
        peak_day_model_input=pipeline.peak_day_model_input,
        solver_timeout_s=INV_TIMEOUT_S, threads=args.threads,
        return_model=True,
    )
    print(
        f"[{time.time()-t0:.0f}s] investment K{args.k}: status={sol_inv.status} "
        f"obj={sol_inv.objective/1e8:.2f}亿 solver={sol_inv.solver_time_s:.1f}s"
    )
    if sol_inv.status not in ("ok", "optimal"):
        print(f"investment LP {sol_inv.status}——终止", file=sys.stderr)
        return 1

    capacities, storage_capacities, initial_soc = _extract_investment_outputs(inv_model)
    pipe_diameter_mm = invested_pipe_diameters_mm(inv_model) or None

    # --- Step 2: 全季运行 LP（注入路径 + return_model 提取逐时轨迹）---
    import thermanexus.optimization.solver as _solver_mod
    _solver_mod.solve = functools.partial(
        _solver_mod.solve, solver_timeout_s=args.op_timeout, threads=args.threads
    )
    result = run_operation_pipeline(
        args.scenario,
        capacities=capacities,
        storage_capacities=storage_capacities,
        initial_soc=initial_soc,
        pipe_diameter_mm=pipe_diameter_mm,
        return_model=True,
    )
    if result["status"] not in ("ok", "optimal"):
        print(f"operation LP {result['status']}: {result.get('diagnosis')}", file=sys.stderr)
        return 1
    op_model = result["_op_model"]

    # --- Step 3: 落盘 S2 契约 JSON ---
    trajectories = extract_hourly_trajectories(op_model)
    # S2 契约对齐：t_ambient（同源全季室外温度）、demand_mwh（逐时总负荷
    # = Σ_z）、soc 单列表（各储逐时和，MWh 口径——图侧无 10-90% 判据带）。
    demand_mat = result.get("demand")  # [zone][timestep] MW
    demand_total = (
        [float(sum(row[ti] for row in demand_mat)) for ti in range(len(demand_mat[0]))]
        if demand_mat
        else []
    )
    soc_total = (
        [float(sum(traj[t] for traj in trajectories["soc_by_storage"].values()))
         for t in range(result["season_hours"])]
        if trajectories["soc_by_storage"]
        else []
    )
    operation_result = {
        "scenario_id": args.scenario,
        "status": result["status"],
        "objective_cny": result["objective"],
        "season_hours": result["season_hours"],
        "time": [int(t) for t in range(result["season_hours"])],
        "t_ambient": [float(v) for v in pipeline.weather.T_out],
        "demand_mwh": demand_total,
        "soc": soc_total,
        **trajectories,
    }
    (out_dir / "operation_result.json").write_text(
        json.dumps(operation_result, indent=2), encoding="utf-8"
    )
    (out_dir / "duals.json").write_text(
        json.dumps(extract_duals(op_model), indent=2), encoding="utf-8"
    )
    if result.get("energy_flow") is not None:
        # S2 契约：source_gwh/demand_gwh 顶层键（fig_sankey 消费）。
        # 原始聚合结构是 {源: {zone: MWh}} / {zone: MWh} / {storage: {t: MWh}}
        # / {pipe: {loss_mwh}}——此处聚合为 GWh 顶层契约。
        ef = result["energy_flow"]

        def _sum_nested(d: dict) -> float:
            total = 0.0
            for v in d.values():
                if isinstance(v, dict):
                    total += _sum_nested(v)
                elif isinstance(v, (int, float)):
                    total += float(v)
            return total

        storage_vals = _sum_nested(ef.get("storage", {}))
        pipe_loss = sum(
            float(p.get("loss_mwh", 0.0) or 0.0)
            for p in ef.get("pipes", {}).values()
            if isinstance(p, dict)
        )
        ef_contract = {
            "source_gwh": {
                k: round(_sum_nested(v) / 1000.0, 3)
                for k, v in ef.get("sources", {}).items()
            },
            "demand_gwh": {
                k: round(float(v) / 1000.0, 3)
                for k, v in ef.get("demand", {}).items()
            },
            "storage_in_gwh": round(max(storage_vals, 0.0) / 1000.0, 3),
            "storage_out_gwh": round(-min(storage_vals, 0.0) / 1000.0, 3),
            "network_loss_gwh": round(pipe_loss / 1000.0, 3),
            "conservation": ef.get("conservation"),
            "totals": ef.get("totals"),
        }
        (out_dir / "energy_flow.json").write_text(
            json.dumps(ef_contract, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    # --- Step 4: 终端汇总 ---
    total_supply = result["total_supply_mwh"]
    share = {
        k: round(v / total_supply * 100.0, 1) if total_supply else 0.0
        for k, v in sorted(result["supply_by_source"].items(), key=lambda x: -x[1])
    }
    print(f"[{time.time()-t0:.0f}s] operation status={result['status']} "
          f"obj={result['objective']/1e8:.2f}亿")
    print(f"  总供热量 {total_supply/1e6:.1f} GWh | 舒适违规 {result['comfort_violation_hours']}h")
    print(f"  分源占比: {share}")
    for name in (
        "operation_result.json", "typical_days.json", "duals.json", "energy_flow.json"
    ):
        p = out_dir / name
        print(
            f"  wrote {p} ({p.stat().st_size/1024:.0f} KB)"
            if p.exists()
            else f"  MISSING {name}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
