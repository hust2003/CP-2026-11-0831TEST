"""对偶值解释器——将绑定约束翻译为工程语言。

纯函数：接受含 dual_values 的 result dict，返回人类可读解释的列表。
零 Pyomo 依赖。消费方：LLM 协驾（为优化诊断提供上下文）与 API 层。

约束名解析遵循 ``thermanexus/optimization/constraints/`` 中的约定：
名称格式为 ``constraint_name[index1,index2]``。解释器以 ``[`` 为界
分割，提取约束族与索引，再映射到工程语言模板。

参考文献
--------
- 约束命名约定：``docs/design/interface-contracts.md`` §4
- 对偶值解释：``docs/derivations/algorithm/16-explain.md``（计划中）
"""

from __future__ import annotations

from typing import Any

# Map constraint families to human-readable descriptions.
# The {index} placeholder is filled from the parsed constraint index.
_CONSTRAINT_TEMPLATES: dict[str, str] = {
    "capacity_limit": (
        "Capacity {index} binding — marginal value of expanding "
        "this technology: {dual:.1f} CNY"
    ),
    "thermal_balance": (
        "Thermal balance {index} binding — marginal cost of "
        "tight supply-demand: {dual:.1f} CNY"
    ),
    "storage_dynamics": (
        "Storage dynamics {index} binding — marginal value of "
        "storage capacity: {dual:.1f} CNY"
    ),
    "ramp": (
        "Ramp {index} binding — marginal value of "
        "flexibility: {dual:.1f} CNY"
    ),
    "comfort": (
        "Comfort {index} binding — marginal value of relaxing "
        "temperature bound: {dual:.1f} CNY"
    ),
    "emission": (
        "Emission {index} binding — marginal abatement "
        "cost: {dual:.1f} CNY/tCO₂"
    ),
}


def explain_binding_constraints(result: dict[str, Any], config: Any = None) -> list[str]:
    """Translate non-zero dual values into engineering-language explanations.

    Parameters
    ----------
    result : dict
        May contain ``"dual_values"``: ``dict[str, float]`` mapping
        constraint names to dual values.  Only constraints with |dual| > 0
        are considered binding.
    config : Any, optional
        Reserved for future use (e.g. customising templates per scenario).

    Returns
    -------
    list[str]
        One explanation string per binding constraint, ordered by
        descending |dual| magnitude.
    """
    duals: dict[str, float] = result.get("dual_values") or {}
    if not duals:
        return []

    binding = [(name, val) for name, val in duals.items() if abs(val) > 1e-9]
    if not binding:
        return []

    # Sort by absolute dual value, descending
    binding.sort(key=lambda kv: abs(kv[1]), reverse=True)

    explanations: list[str] = []
    for name, dual_val in binding:
        # Parse constraint family and index from "family[index]" format
        if "[" in name:
            family, rest = name.split("[", 1)
            index = rest.rstrip("]")
        else:
            family = name
            index = ""

        template = _CONSTRAINT_TEMPLATES.get(
            family,
            "Constraint {index} is binding — marginal value: {dual:.1f} CNY",
        )
        explanation = template.format(index=index, dual=abs(dual_val))
        explanations.append(explanation)

    return explanations
