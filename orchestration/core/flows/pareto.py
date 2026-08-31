"""orchestration.core.flows.pareto —— Pareto 计算。

从 ``orchestration.core.planning`` 迁移的 ε-constraint Pareto 前沿计算：
``run_pareto_pipeline``。
"""

from __future__ import annotations

from typing import Any

from thermanexus.data.paths import scenario_path

__all__ = [
    "run_pareto_pipeline",
]


def run_pareto_pipeline(scenario_id: str, n_points: int) -> dict[str, Any]:
    """Run ε-constraint Pareto front computation.  Mockable by tests.

    Parameters
    ----------
    scenario_id : str
        Scenario identifier (matched to ``data/derived/{scenario_id}/scenario.json``).
    n_points : int
        Number of ε-constraint points to compute.

    Returns
    -------
    dict[str, Any]
        ``{"scenario_id": ..., "points": [...], "n_filtered": int}``——
        points 元素 shape 与 ``ParetoPoint`` schema 映射兼容。

    Raises
    ------
    FileNotFoundError
        场景 JSON 不存在（路由层映射 404）。
    """
    path = scenario_path(scenario_id)
    if not path.exists():
        # T13：core 不依赖 api 层——原路由内 HTTPException(404) 以
        # FileNotFoundError 表达，路由层映射 404（detail 字符串不变）。
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found")

    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization.pareto import filter_pareto_set, run_epsilon_constraint

    pipeline_result = run_scenario_pipeline(
        scenario_id=scenario_id, scenario_path=path,
    )
    raw_pareto = run_epsilon_constraint(
        pipeline_result.config,
        pipeline_result.model_input,
        n_points=n_points,
        peak_day_model_input=pipeline_result.peak_day_model_input,
    )
    filtered = filter_pareto_set(raw_pareto)

    points: list[dict[str, Any]] = []
    for pt in filtered:
        duals = pt.dual_values or {}
        points.append({
            "cost_cny": duals.get("_cost", 0.0),
            "emission_tco2": duals.get("_emission", pt.objective or 0.0),
            "capacities": duals.get("_capacities", {}),
            "renewable_share": duals.get("_renewable_share", 0.0),
            "lcoh_cny_per_mwh": duals.get("_lcoh", 0.0),
            "exergy_efficiency": duals.get("_exergy_efficiency"),
        })

    return {
        "scenario_id": scenario_id,
        "points": points,
        "n_filtered": len(raw_pareto) - len(filtered),
    }
