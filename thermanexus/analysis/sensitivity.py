"""参数敏感性扫描。

纯编排函数：在参数值上迭代 solve_fn，收集结果。
不导入 optimization/——solve_fn 由调用方注入（API 路由或脚本）。

参考文献
--------
- 敏感性方法：``docs/derivations/algorithm/15-sensitivity.md``（计划中）
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


def parametric_sweep(
    param_name: str,
    values: list[float],
    config: Any = None,
    solve_fn: Callable[[float, Any], dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Run a parameter sweep, collecting one result dict[str, Any] per parameter value.

    Parameters
    ----------
    param_name : str
        Name of the parameter being varied (e.g. ``"carbon_price"``).
    values : list[float]
        Parameter values to sweep over.
    config : Any, optional
        Configuration object passed to ``solve_fn``.
    solve_fn : Callable[[float, Any], dict[str, Any]]
        Function ``(param_value, config) -> result_dict``.  The caller
        injects this — typically an API route that wraps the full
        investment + operation pipeline.

    Returns
    -------
    list[dict[str, Any]]
        One result dict[str, Any] per parameter value.  Each dict[str, Any] is augmented with
        ``"_param_name"`` and ``"_param_value"`` keys for traceability.
    """
    results: list[dict[str, Any]] = []
    for v in values:
        if solve_fn is None:
            result: dict[str, Any] = {}
        else:
            result = dict[str, Any](solve_fn(v, config))
        result["_param_name"] = param_name
        result["_param_value"] = v
        results.append(result)
    return results
