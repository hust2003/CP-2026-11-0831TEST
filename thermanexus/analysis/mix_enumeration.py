"""技术组合枚举器 + 双目标排名——纯函数，零 Pyomo 依赖。

S9 spec v2（2026-08-05-technical-mix-enumeration-spec.md）：

§3.1 组合枚举器
    - 源全集 6 种：``SOURCE_UNIVERSE``；
    - 基荷源 = {coal_chp, gas_boiler, biomass_boiler}；清洁源 = 其余；
    - 过滤规则（全部满足）：
        ① 含 ≥1 基荷源；② 含 ≥1 清洁源；③ 组合源数 ∈ [2, 4]；
        ④ 排除无锅炉/无 CHP 的纯电组合（electric_boiler/hp 无基荷语义）。
    - 计数：|C(6,2)|+|C(6,3)|+|C(6,4)| = 50 全组合，①+② 过滤后
      **实际计数 = 42**（推导见 ``enumerate_mixes`` docstring）。spec 估算
      "~20-30" 偏低——以实际计数为准并记录。
    - ε 网格默认 7 点（``DEFAULT_EPSILON_POINTS``，参数化覆盖
      pareto.py 默认 20 点）。

§3.2 排名表
    ``rank_mixes``：以每组合的成本最优代表点（目标值对 cost_cny /
    emission_tco2）做双目标（全生命周期成本 + 排放）非支配排序——
    排放最优点不参与支配判断，仅以交叉字段（``emission_min`` /
    ``cost_at_emission_opt``）输出；行含源组合与管径成本构成单列
    （pipe_capex / pump_cost，S1 单列项）。
"""

from __future__ import annotations

import math
from itertools import combinations
from typing import Any

# 源全集（场景默认 enabled_sources，scenario_defaults.yaml:52-58）
SOURCE_UNIVERSE: tuple[str, ...] = (
    "coal_chp",
    "gas_boiler",
    "air_source_hp",
    "solar_thermal",
    "biomass_boiler",
    "electric_boiler",
)

# 基荷源：可独立承担连续供热基荷的技术（CHP / 锅炉）
BASE_LOAD_SOURCES: frozenset[str] = frozenset(
    {"coal_chp", "gas_boiler", "biomass_boiler"}
)

# 纯电组合（规则 ④）：电转热技术无基荷语义
PURE_ELECTRIC_SOURCES: frozenset[str] = frozenset(
    {"electric_boiler", "air_source_hp"}
)

# ε 网格默认点数（S9 参数化——pareto.py run_epsilon_constraint 默认 20 点）
DEFAULT_EPSILON_POINTS = 7

MIN_SOURCES = 2
MAX_SOURCES = 4


def enumerate_mixes(
    source_universe: tuple[str, ...] = SOURCE_UNIVERSE,
    base_load: frozenset[str] = BASE_LOAD_SOURCES,
    pure_electric: frozenset[str] = PURE_ELECTRIC_SOURCES,
) -> list[tuple[str, ...]]:
    """Enumerate technically feasible source mixes with pinned filter rules.

    枚举 |m| ∈ [2, 4] 的全部组合后依次过滤（spec v2 §3.1 规则 ①-④）：
        ① 含 ≥1 基荷源（base_load）；
        ② 含 ≥1 清洁源（全集 \\ 基荷源）；
        ③ 组合源数 ∈ [2, 4]（枚举大小即满足）；
        ④ 组合不是纯电集合的子集（无锅炉/无 CHP）。

    Parameters
    ----------
    source_universe : tuple[str, ...]
        源全集（默认 6 种钉死集合）。
    base_load : frozenset[str]
        基荷源集合（默认 {coal_chp, gas_boiler, biomass_boiler}）。
    pure_electric : frozenset[str]
        纯电集合（默认 {electric_boiler, air_source_hp}）。

    Returns
    -------
    list[tuple[str, ...]]
        全部合理组合，按字典序（含确定排序）；无重复。

    Notes
    -----
    实际计数推导（基荷 3 × 清洁 3，50 全组合在 ①+② 过滤后 = 42）：
        |m|=2: C(3,1)·C(3,1) = 9
        |m|=3: C(3,1)·C(3,2) + C(3,2)·C(3,1) = 18
        |m|=4: C(3,1)·C(3,3) + C(3,2)·C(3,2) + C(3,3)·C(3,1) = 15
        Σ = 42（spec v2 估算 "~20-30" 偏低——实现期实测计数记录于此）。
    """
    mixes: list[tuple[str, ...]] = []
    for size in range(MIN_SOURCES, MAX_SOURCES + 1):
        for combo in combinations(source_universe, size):
            combo_set = set(combo)
            # ① 含 ≥1 基荷源
            if not combo_set & base_load:
                continue
            # ② 含 ≥1 清洁源（全集 \ 基荷源）
            if combo_set <= base_load:
                continue
            # ④ 排除纯电组合（无锅炉/无 CHP）
            if combo_set <= pure_electric:
                continue
            mixes.append(tuple(sorted(combo)))
    # 确定性排序：按组合大小 → 字典序
    mixes.sort(key=lambda m: (len(m), m))
    return mixes


def _best_point(
    points: list[dict[str, Any]],
    key: str,
    minimize: bool = True,
) -> dict[str, Any] | None:
    """Extract the point with the extremal value of *key* (None-safe)."""
    valid = [p for p in points if p.get(key) is not None]
    if not valid:
        return None
    return min(valid, key=lambda p: float(p[key])) if minimize else max(
        valid, key=lambda p: float(p[key])
    )


def rank_mixes(mix_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rank mixes by a two-objective (cost + emission) non-dominated sort.

    每组合取两个代表点（成本最优 / 排放最优）；但非支配判断只使用
    成本最优代表点的目标值对（``cost_cny`` / ``emission_tco2``，即
    排放最优代表点不参与支配判断）——组合 A 支配 B ⟺ cost_A ≤
    cost_B 且 emission_A ≤ emission_B 且至少一项严格更优。输出按
    成本升序，携带：

        - ``mix_id`` / ``sources``：源组合；
        - ``cost_cny`` / ``emission_tco2``：成本最优代表点双目标值；
        - ``emission_min`` / ``cost_at_emission_opt``：排放最优代表点的
          双目标值（``emission_min`` = 全组合最低排放——注意与成本最优点
          的排放 ``emission_tco2`` 区分，名实相符）；
        - ``pipe_capex_cny`` / ``pump_cost_cny``：管径成本构成单列
          （S1 单列项，取成本最优代表点；无数据为 None）；
        - ``on_front``：是否落在双目标非支配前沿（候选最优解集）。

    Parameters
    ----------
    mix_rows : list[dict]
        每组合一行：``{"mix_id", "sources", "points": [{cost_cny,
        emission_tco2, pipe_capex_cny?, pump_cost_cny?, ...}]}``。

    Returns
    -------
    list[dict]
        排名表行，按成本升序；``on_front`` 标记非支配候选。
    """
    representatives: list[dict[str, Any]] = []
    for row in mix_rows:
        points = row.get("points") or []
        cost_pt = _best_point(points, "cost_cny")
        em_pt = _best_point(points, "emission_tco2")
        representatives.append(
            {
                "mix_id": row["mix_id"],
                "sources": list(row.get("sources") or []),
                "cost_cny": cost_pt.get("cost_cny") if cost_pt else None,
                "emission_tco2": cost_pt.get("emission_tco2") if cost_pt else None,
                "emission_min": (
                    em_pt.get("emission_tco2") if em_pt else None
                ),
                "cost_at_emission_opt": em_pt.get("cost_cny") if em_pt else None,
                "pipe_capex_cny": cost_pt.get("pipe_capex_cny") if cost_pt else None,
                "pump_cost_cny": cost_pt.get("pump_cost_cny") if cost_pt else None,
                "n_points": len(points),
            }
        )

    valid = [r for r in representatives if r["cost_cny"] is not None]
    on_front: set[str] = set()
    for i, ri in enumerate(valid):
        dominated = False
        for j, rj in enumerate(valid):
            if i == j:
                continue
            if (
                float(rj["cost_cny"]) <= float(ri["cost_cny"])
                and float(rj["emission_tco2"]) <= float(ri["emission_tco2"])
                and (
                    float(rj["cost_cny"]) < float(ri["cost_cny"])
                    or float(rj["emission_tco2"]) < float(ri["emission_tco2"])
                )
            ):
                dominated = True
                break
        if not dominated:
            on_front.add(ri["mix_id"])

    for r in representatives:
        r["on_front"] = r["mix_id"] in on_front

    representatives.sort(
        key=lambda r: (float(r["cost_cny"]) if r["cost_cny"] is not None else float("inf"))
    )
    return representatives


def nondominated_points(
    mix_rows: list[dict[str, Any]],
    *,
    rel_tol: float = 1e-9,
    abs_tol: float = 1.0,
) -> list[dict[str, Any]]:
    """Global non-dominated solution set across all mixes (pointwise, deduped).

    合并全部组合的全部 ε 网格点后做 (cost_cny, emission_tco2) 非支配过滤
    ——被保留的每个点即"最优解集"成员（附带来源组合 ``mix_id``）。与
    ``rank_mixes``（组合级代表点）互补：组合级回答"哪些组合值得进入
    候选"，本函数回答"最优解集由哪些解构成"。

    目标值去重：ε 帽不紧时同一解会在相邻 ε 点重复出现（同解），不同
    组合也可能收敛到同一目标值点——按 (cost_cny, emission_tco2) 合并
    （``math.isclose`` 容差：``rel_tol`` 相对 + ``abs_tol`` 绝对地板）。
    容差默认 1e-9 / 1 CNY·tCO₂——实测量级远高于 LP 数值噪声（~1e-13
    相对）而远低于真实目标分离（≥ 1e-4 相对）。每组只保留首次出现的
    点（按成本升序，首现组合标注 ``mix_id``），并新增 ``mix_ids`` 记录
    该目标值点的全部贡献组合（供"来自 N 个组合"统计）。

    Parameters
    ----------
    mix_rows : list[dict]
        与 ``rank_mixes`` 相同的组合行结构。
    rel_tol : float
        目标值合并的相对容差（相对较大者，``math.isclose`` 语义）。
    abs_tol : float
        目标值合并的绝对容差地板（CNY / tCO₂）。

    Returns
    -------
    list[dict]
        全局非支配解（去重后；含 ``mix_id`` 首现标注 + ``mix_ids`` 全部
        贡献组合），按成本升序。
    """
    points: list[dict[str, Any]] = []
    for row in mix_rows:
        for p in row.get("points") or []:
            if p.get("cost_cny") is None or p.get("emission_tco2") is None:
                continue
            points.append({"mix_id": row["mix_id"], **p})

    front: list[dict[str, Any]] = []
    for i, pi in enumerate(points):
        dominated = False
        for j, pj in enumerate(points):
            if i == j:
                continue
            if (
                pj["cost_cny"] <= pi["cost_cny"]
                and pj["emission_tco2"] <= pi["emission_tco2"]
                and (
                    pj["cost_cny"] < pi["cost_cny"]
                    or pj["emission_tco2"] < pi["emission_tco2"]
                )
            ):
                dominated = True
                break
        if not dominated:
            front.append(pi)

    front.sort(key=lambda p: p["cost_cny"])

    # 目标值去重：首现保留（成本升序下的第一个），`mix_ids` 记录全部贡献组合
    merged: list[dict[str, Any]] = []
    for p in front:
        for m in merged:
            if (
                math.isclose(
                    float(p["cost_cny"]), float(m["cost_cny"]),
                    rel_tol=rel_tol, abs_tol=abs_tol,
                )
                and math.isclose(
                    float(p["emission_tco2"]), float(m["emission_tco2"]),
                    rel_tol=rel_tol, abs_tol=abs_tol,
                )
            ):
                m["mix_ids"].append(p["mix_id"])
                break
        else:
            p["mix_ids"] = [p["mix_id"]]
            merged.append(p)
    return merged
