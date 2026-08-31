"""P1-3 — LP vs 持续性/经济调度基准（同容量同需求）。

投资 LP（I-1 统一入口）→ 全季运行 LP（LP 侧成本/排放）vs
``run_persistence_benchmark``（按可变成本升序的 merit-order dispatch 基线，
无爬坡/储热约束——``thermanexus/optimization/benchmarks.py`` 生产基线，本
脚本复用，不自造）。同容量同需求：两侧消费同一投资解容量与同一全季
ModelInput（``assemble_model_input(cluster_result=None)`` 运行语义）。

LP 侧排放：运行 LP 解出后挂 emission 目标并求值（``emission_expr``），
不经 ``compute_gap`` 的成本比例估计（其 LP 排放是估计值——本实验需要
两侧实测排放差）。

用法::

    uv run python -m orchestration.experiments.baseline_compare --scenario virtual-south-001 --k 12

输出: ``data/derived/experiments/baseline_{scenario_id}/result.json`` +
``meta.json``（汇总层消费）。
"""
from __future__ import annotations

import argparse
import functools
import json
import subprocess
import time
from pathlib import Path
from typing import Any

import pyomo.environ as pyo

from orchestration.core.planning import (
    _extract_investment_outputs,
    run_operation_pipeline,
)
from thermanexus.data.pipeline import (
    assemble_model_input,
    run_scenario_pipeline,
)
from thermanexus.optimization.benchmarks import run_persistence_benchmark
from thermanexus.optimization.investment import solve_investment
from thermanexus.optimization.objectives import build_emission_objective
from thermanexus.optimization.solver import invested_pipe_diameters_mm

_PROJECT_ROOT = Path(__file__).resolve().parents[2]

_DERIVED = _PROJECT_ROOT / "data" / "derived"
_K = 12
_INV_TIMEOUT_S = 1800
_OP_TIMEOUT_S = 7200


def compute_gap_pcts(
    lp_cost: float, lp_emission: float, baseline: dict[str, Any]
) -> dict[str, float | int]:
    """LP vs 基准差%：分母为基准（正值 = LP 更优，compute_gap 同式）。

    LP 排放为实测（emission_expr 求值），非 compute_gap 的成本比例估计。
    """
    bl_cost = float(baseline.get("total_cost", 0.0))
    bl_emission = float(baseline.get("total_emission", 0.0))
    return {
        "cost_gap_pct": round((bl_cost - lp_cost) / bl_cost * 100.0, 2)
        if bl_cost > 0 else 0.0,
        "emission_gap_pct": round((bl_emission - lp_emission) / bl_emission * 100.0, 2)
        if bl_emission > 0 else 0.0,
        "baseline_violations": int(baseline.get("violation_count", 0)),
    }


def _git_meta() -> dict[str, Any]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, check=False,
        ).stdout.strip()
        dirty = bool(subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True, text=True, check=False,
        ).stdout.strip())
    except Exception:
        commit, dirty = "unknown", True
    return {"commit": commit, "dirty": dirty}


def run_one(scenario_id: str, k: int) -> dict[str, Any]:
    """单档：投资 LP → 全季运行 LP → merit-order 基准 → 差% 落盘。"""
    import thermanexus.optimization.solver as _solver_mod
    from thermanexus.data.paths import scenario_path

    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found at {path}")

    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(scenario_id, scenario_path=path,
                                     n_typical_days=k)
    sol_inv, inv_model = solve_investment(
        pipeline.config, pipeline.model_input,
        peak_day_model_input=pipeline.peak_day_model_input,
        solver_timeout_s=_INV_TIMEOUT_S, return_model=True,
    )
    if sol_inv.status not in ("ok", "optimal"):
        raise RuntimeError(f"{scenario_id} investment LP {sol_inv.status}")
    capacities, storage_capacities, initial_soc = _extract_investment_outputs(
        inv_model
    )
    pipe_diameter_mm = invested_pipe_diameters_mm(inv_model) or None

    _solver_mod.solve = functools.partial(
        _solver_mod.solve, solver_timeout_s=_OP_TIMEOUT_S
    )
    op = run_operation_pipeline(
        scenario_id,
        capacities=capacities,
        storage_capacities=storage_capacities,
        initial_soc=initial_soc,
        pipe_diameter_mm=pipe_diameter_mm,
        return_model=True,
    )
    if op["status"] not in ("ok", "optimal"):
        raise RuntimeError(
            f"{scenario_id} operation LP {op['status']}: {op.get('diagnosis')}"
        )
    op_model = op["_op_model"]
    build_emission_objective(op_model, pipeline.config)
    lp_emission = float(pyo.value(op_model.emission_expr))

    full_mi = assemble_model_input(
        pipeline.config, pipeline.weather, pipeline.demand_dict, None
    )
    baseline = run_persistence_benchmark(pipeline.config, full_mi, capacities)
    gaps = compute_gap_pcts(float(op["objective"]), lp_emission, baseline)
    wall_s = time.perf_counter() - t0

    result = {
        "experiment": "P1-3",
        "scenario_id": scenario_id,
        "k": k,
        "lp": {
            "cost_cny": float(op["objective"]),
            "emission_tco2": round(lp_emission, 2),
        },
        "baseline": {
            "total_cost": float(baseline["total_cost"]),
            "total_emission": float(baseline["total_emission"]),
            "violation_count": int(baseline["violation_count"]),
        },
        **gaps,
    }
    exp_dir = _DERIVED / "experiments" / f"baseline_{scenario_id}"
    exp_dir.mkdir(parents=True, exist_ok=True)
    (exp_dir / "result.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (exp_dir / "meta.json").write_text(
        json.dumps({
            "experiment": "P1-3",
            "scenario_id": scenario_id,
            "params": {"k": k, "inv_timeout_s": _INV_TIMEOUT_S,
                       "op_timeout_s": _OP_TIMEOUT_S},
            "git": _git_meta(),
            "wall_clock_s": round(wall_s, 1),
            "command": f"baseline_compare.py --scenario {scenario_id} --k {k}",
        }, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(
        f"[P1-3 {scenario_id}] cost_gap={gaps['cost_gap_pct']}% "
        f"emission_gap={gaps['emission_gap_pct']}% "
        f"violations={gaps['baseline_violations']}"
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--k", type=int, default=_K)
    args = parser.parse_args()
    run_one(args.scenario, args.k)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
