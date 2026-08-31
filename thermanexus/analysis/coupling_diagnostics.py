"""热/电/水力耦合约束紧度诊断（P2-A）。

量化耦合约束的活跃程度——哪些约束在 LP 解中是紧的（binding）。
纯后处理——读 LP 对偶值和松弛变量。

参考文献
--------
§8.2.5 — 耦合诊断：迭代轨迹 + λ_grade(t) + 强度系数。
"""

from __future__ import annotations


def coupling_tightness(
    dual_values: dict[str, float],
    constraint_prefixes: list[str] | None = None,
) -> dict[str, float]:
    """计算各约束类型的平均紧度。

    紧度 = |dual| / (1 + |dual|)，范围 [0, 1)。
    紧度接近 1 表示约束活跃（binding）。

    Parameters
    ----------
    dual_values : dict[str, float]
        LP 对偶值字典 {constraint_name: dual_value}。
    constraint_prefixes : list[str] or None
        约束类型前缀列表。None = 自动从 dual_values 键名推断。

    Returns
    -------
    dict[str, float]
        各约束类型的平均紧度。
    """
    if constraint_prefixes is None:
        # Infer prefixes from dual key names (e.g. "thermal_balance[0,z1]").
        prefixes: set[str] = set()
        for key in dual_values:
            bracket_idx = key.find("[")
            if bracket_idx > 0:
                prefixes.add(key[:bracket_idx])
            else:
                prefixes.add(key)
        constraint_prefixes = sorted(prefixes)

    result: dict[str, float] = {}
    for prefix in constraint_prefixes:
        duals = [
            v for k, v in dual_values.items()
            if k.startswith(prefix) or k == prefix
        ]
        if duals:
            tightness = [abs(d) / (1.0 + abs(d)) for d in duals]
            result[prefix] = sum(tightness) / len(tightness)
        else:
            result[prefix] = 0.0

    return result


def binding_constraints(
    dual_values: dict[str, float],
    threshold: float = 0.01,
) -> list[tuple[str, float]]:
    """列出活跃约束（|dual| > threshold）。

    Parameters
    ----------
    dual_values : dict[str, float]
        LP 对偶值。
    threshold : float
        活跃判定阈值。

    Returns
    -------
    list[tuple[str, float]]
        (约束名, 对偶值) 列表，按 |dual| 降序。
    """
    binding = [
        (name, value)
        for name, value in dual_values.items()
        if abs(value) > threshold
    ]
    binding.sort(key=lambda x: abs(x[1]), reverse=True)
    return binding
