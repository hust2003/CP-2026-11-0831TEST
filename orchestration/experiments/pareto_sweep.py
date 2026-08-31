"""P0-3 — ε-约束 Pareto + 膝点：pareto_front.json 生产者 + 实验 result 落盘。

补齐 make_deliverable_figures 消费的 ``data/derived/{sid}/pareto_front.json``
（schema ``list[{cost, emission, status}]``，全库此前无生产者——fig_pareto_mac
无数据可画），并把富化 Pareto 点集 + 膝点 + 各点装机方案落到
``data/derived/experiments/pareto_{sid}/result.json`` / ``meta.json``
（汇总层 collect_results.py 消费）。

复用（spec §7）：``run_epsilon_constraint``（n_points + 峰值日下限注入）+
``filter_pareto_set`` + ``decision.py::knee_point``。ε 点超时按 ``--op-timeout``
截断，infeasible 点被 Pareto 过滤容忍（spec §10 风险行）。

用法::

    uv run python -m orchestration.experiments.pareto_sweep --scenario virtual-south-001 --n 15
    uv run python -m orchestration.experiments.pareto_sweep \\
        --scenario virtual-north-001 --op-timeout 1200

输出:
    - data/derived/{scenario_id}/pareto_front.json（S2 契约，fig_pareto_mac 消费）
    - data/derived/experiments/pareto_{scenario_id}/{result,meta}.json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path
from typing import Any

from thermanexus.analysis.decision import knee_point
from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization.pareto import (
    filter_pareto_set,
    run_epsilon_constraint,
)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]

_DERIVED = _PROJECT_ROOT / "data" / "derived"
_DEFAULT_N = 15  # 与实验组设计一致（spec §11 决策 2）
_DEFAULT_TIMEOUT_S = 900


def to_pareto_front_contract(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """富化 Pareto 点 → S2 ``pareto_front.json`` 契约（cost/emission/status）。

    ``run_epsilon_constraint`` 富化点以 ``_cost``/``_emission`` 为键（分析
    层运行）；``run_pareto_pipeline`` 点以 ``cost_cny``/``emission_tco2``
    为键（API 层）——两种键名都接受。缺任一坐标的点跳过。
    """
    out: list[dict[str, Any]] = []
    for p in points:
        cost = p.get("_cost", p.get("cost_cny"))
        emission = p.get("_emission", p.get("emission_tco2"))
        if cost is None or emission is None:
            continue
        out.append({"cost": float(cost), "emission": float(emission),
                    "status": "optimal"})
    return out


def extract_knee(contract: list[dict[str, Any]]) -> dict[str, Any] | None:
    """膝点（≥2 点）或 None（点数不足——无决策含义）。"""
    if len(contract) < 2:
        return None
    return knee_point(contract, x_key="cost", y_key="emission")


def enrich_point_dicts(results: list[Any]) -> list[dict[str, Any]]:
    """SolveResult 富化点 → 报告点 dict（run_pareto_pipeline 同映射）。"""
    out: list[dict[str, Any]] = []
    for pt in results:
        duals = pt.dual_values or {}
        out.append({
            "cost_cny": duals.get("_cost", 0.0),
            "emission_tco2": duals.get("_emission", pt.objective or 0.0),
            "capacities": duals.get("_capacities", {}),
            "storage_capacities": duals.get("_storage_capacities", {}),
            "renewable_share": duals.get("_renewable_share", 0.0),
            "lcoh_cny_per_mwh": duals.get("_lcoh", 0.0),
        })
    return out


def _git_meta() -> dict[str, Any]:
    """git commit + 工作区脏标记（meta.json 可追溯性）。"""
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


def run_one(scenario_id: str, n_points: int, op_timeout_s: int) -> dict[str, Any]:
    """单档 Pareto：ε-约束扫描 → 过滤 → 落盘（契约 + 实验 result/meta）。"""
    from thermanexus.data.paths import scenario_path

    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found at {path}")

    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(scenario_id, scenario_path=path)
    raw = run_epsilon_constraint(
        pipeline.config,
        pipeline.model_input,
        n_points=n_points,
        solver_timeout_s=op_timeout_s,
        peak_day_model_input=pipeline.peak_day_model_input,
    )
    filtered = filter_pareto_set(raw)
    points = enrich_point_dicts(filtered)
    contract = to_pareto_front_contract(points)
    knee = extract_knee(contract)
    wall_s = time.perf_counter() - t0

    (path.parent / "pareto_front.json").write_text(
        json.dumps(contract, indent=2), encoding="utf-8"
    )
    exp_dir = _DERIVED / "experiments" / f"pareto_{scenario_id}"
    exp_dir.mkdir(parents=True, exist_ok=True)
    result = {
        "experiment": "P0-3",
        "scenario_id": scenario_id,
        "n_points_requested": n_points,
        "n_frontier": len(points),
        "n_filtered": len(raw) - len(filtered),
        "knee": knee,
        "points": points,
    }
    (exp_dir / "result.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (exp_dir / "meta.json").write_text(
        json.dumps({
            "experiment": "P0-3",
            "scenario_id": scenario_id,
            "params": {"n_points": n_points, "op_timeout_s": op_timeout_s},
            "git": _git_meta(),
            "wall_clock_s": round(wall_s, 1),
            "command": f"pareto_sweep.py --scenario {scenario_id} --n {n_points}",
        }, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(
        f"[P0-3 {scenario_id}] frontier={len(points)} "
        f"filtered={result['n_filtered']} "
        f"knee={knee and f'({knee['cost']:.0f} CNY, {knee['emission']:.0f} tCO2)'}"
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--n", type=int, default=_DEFAULT_N)
    parser.add_argument("--op-timeout", type=int, default=_DEFAULT_TIMEOUT_S)
    args = parser.parse_args()
    run_one(args.scenario, args.n, args.op_timeout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
