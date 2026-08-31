"""orchestration.core.flows.sensitivity —— 敏感性扫描。

从 ``orchestration.core.planning`` 迁移的参数敏感性扫描管线：
``_set_dotted``、``_build_solve_fn``、``run_sensitivity_sweep``。
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from thermanexus.analysis.sensitivity import parametric_sweep
from thermanexus.data.paths import scenario_path

__all__ = [
    "_set_dotted",
    "_build_solve_fn",
    "run_sensitivity_sweep",
]


def _set_dotted(data: dict[str, Any], dotted_path: str, value: float) -> None:
    """Set ``value`` at a dot-separated path inside a scenario dict.

    Intermediate segments must already exist; the leaf may be absent
    (e.g. ``economic.carbon_price_CNY_per_tCO2`` is omitted by scenarios
    that rely on its 0.0 default) and is then created.
    """
    parts = dotted_path.split(".")
    if not parts or not parts[0]:
        raise ValueError(f"Empty parameter path: '{dotted_path}'")
    node: Any = data
    for part in parts[:-1]:
        if not isinstance(node, dict) or part not in node:
            raise KeyError(f"Parameter path '{dotted_path}' not found in scenario")
        node = node[part]
    leaf = parts[-1]
    if not isinstance(node, dict):
        raise KeyError(f"Parameter path '{dotted_path}' not found in scenario")
    node[leaf] = value


def _build_solve_fn(
    scenario_id: str,
    param: str,
) -> Callable[[float, Any], dict[str, Any]]:
    """Build the per-value solve function for :func:`parametric_sweep`.

    The closure rewrites ``param`` in a copy of the scenario JSON and
    re-runs the full investment + operation pipeline against a temporary
    file — the stored scenario is never mutated.
    """

    def solve_one(value: float, config: Any) -> dict[str, Any]:
        path = scenario_path(scenario_id)
        if not path.exists():
            raise FileNotFoundError(f"Scenario '{scenario_id}' not found at {path}")
        raw = json.loads(path.read_text(encoding="utf-8"))
        _set_dotted(raw, param, value)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir) / "scenario.json"
            tmp.write_text(
                json.dumps(raw, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            # lazy import 避免循环依赖；经 ``planning`` 模块 lookup 调用，保证测试 patch 生效。
            from orchestration.core import planning

            res = planning.run_full_optimize_pipeline(scenario_id, scenario_path=tmp)
        # objective 口径 = 元（CNY）——不再 ×1e4（旧万元口径残留，曾使敏感性
        # 表 cost_cny 整体放大 1e4；2026-08-07 评价框架实证修正，与
        # _assemble_investment_analysis 同口径）
        return {
            "cost_cny": res["objective"] or 0.0,
            "emission_tco2": res["total_emission_tco2"] or 0.0,
            "status": res["status"],
            # S10 T3：逐点财务指标（NPV/IRR/回收期——敏感性表消费）
            "financials": res.get("financials"),
        }

    return solve_one


def run_sensitivity_sweep(
    scenario_id: str,
    param_path: str,
    values: list[float],
    solve_fn: Callable[[float, Any], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """一维参数敏感性扫描（spec §4 ⑤；T13 自 routes/sensitivity 下沉）。

    每个参数值重跑一次完整投资+运行管线（``run_full_optimize_pipeline``，
    参数改写经 ``_set_dotted`` 注入临时场景副本），返回逐点年化成本
    [CNY] 与全季排放 [tCO₂]。输出 dict shape 与路由消费一致（路由层做
    ``SensitivityResponse`` schema 映射）。

    Parameters
    ----------
    scenario_id : str
        场景 id（``data/derived/{scenario_id}/scenario.json``）。
    param_path : str
        点号路径（如 ``economic.discount_rate``）。
    values : list[float]
        扫描参数值序列。
    solve_fn : Callable or None
        每值求解闭包；None 时由 ``_build_solve_fn`` 构造（路由测试注入
        fake 以跳过真实 LP）。

    Returns
    -------
    dict[str, Any]
        ``{"param": ..., "values": [...], "results": [逐值结果 dict]}``——
        results 元素 shape 与 :func:`parametric_sweep` 输出一致。

    Raises
    ------
    FileNotFoundError
        场景 JSON 不存在。
    """
    if solve_fn is None:
        # lazy import 避免循环依赖；经 ``planning`` 模块查找 调用，保证
        # ``patch.object(planning_module, "_build_solve_fn", ...)``
        # 生效（测试契约，test_sensitivity_api）。
        from orchestration.core import planning

        solve_fn = planning._build_solve_fn(scenario_id, param_path)
    sweep = parametric_sweep(param_path, values, config=None, solve_fn=solve_fn)
    return {
        "param": param_path,
        "values": values,
        "results": sweep,
    }
