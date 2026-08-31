"""简化管网投资决策模型（forge 层，build/not-build 二元判据）。

投资级"是否铺管"决策的成本模型：固定基价 + 近似线性增长的变动成本，
**不与具体 DN 管径规格绑定**（区别于 ``optimization/constraints/_pipe_cost.py``
的 SOS2 管容成本模型——后者用于运行期的管径选型，保持不动）。

决策逻辑（中心 ↔ 乡村管子逐条比较）：
    - 本地分布式供热成本 = 峰值需求 × 可再生能源单位容量成本
    - 中心集中供热成本 = 铺管投资成本 + 峰值需求 × 中心边际供热成本
    - 集中更便宜 → 保留管子；否则丢弃（乡村走本地分布式）。

成本函数（截距 + 线性增长）：
    ``pipe_investment_cost(L) = fixed_cost_CNY + variable_cost_CNY_per_m * L``

公开接口：
    - ``pipe_investment_cost(length_m, ...) -> float``
    - ``decide_pipe_investment(candidate_pipes, zones, config, ...) -> list[PipeDef]``
"""

from __future__ import annotations

import logging
from typing import Any

from contracts.scenario import PipeDef, ZoneConfig

logger = logging.getLogger(__name__)

# 默认成本参数（行业经验量级，可覆盖）：
#   - 基价 5 万元/管（截距：勘察/阀门/施工准备等固定投入）
#   - 变动 500 元/m（线性增长：沟槽/管材/回填，不与 DN 绑定）
DEFAULT_FIXED_COST_CNY: float = 50_000.0
DEFAULT_VARIABLE_COST_CNY_PER_M: float = 500.0

# 默认技术经济参数（决策判据，可覆盖）：
#   - 本地可再生能源单位容量成本 [CNY/MW]（分布式热泵/光伏等）
#   - 中心边际供热成本 [CNY/MW]（集中热网边际输送成本，远低于可再生）
DEFAULT_RENEWABLE_UNIT_COST_CNY_PER_MW: float = 800_000.0
DEFAULT_CENTRAL_MARGINAL_COST_CNY_PER_MW: float = 50_000.0


def pipe_investment_cost(
    length_m: float,
    *,
    fixed_cost_CNY: float = DEFAULT_FIXED_COST_CNY,
    variable_cost_CNY_per_m: float = DEFAULT_VARIABLE_COST_CNY_PER_M,
) -> float:
    """简化管网投资成本 [CNY]：截距 + 线性增长。

    投资级 build/not-build 决策专用，**不与具体 DN 管径规格绑定**。
    复杂 SOS2 管容成本模型（运行期管径选型）保留在
    ``optimization/constraints/_pipe_cost.py``，本函数不动。

    Parameters
    ----------
    length_m : float
        管段长度 [m]（≥ 0）。
    fixed_cost_CNY : float, optional
        单管固定基价 [CNY]（勘察/阀门/施工准备等，与长度无关）。
        默认 50 000。
    variable_cost_CNY_per_m : float, optional
        变动成本系数 [CNY/m]（沟槽/管材/回填，线性增长）。
        默认 500。

    Returns
    -------
    float
        管段投资成本 [CNY]（截距 + 线性增长）。

    Raises
    ------
    ValueError
        ``length_m`` < 0 或成本参数 < 0（无物理意义，显式报错）。
    """
    if not (length_m >= 0.0):
        raise ValueError(f"length_m must be >= 0, got {length_m:g}")
    if not (fixed_cost_CNY >= 0.0):
        raise ValueError(f"fixed_cost_CNY must be >= 0, got {fixed_cost_CNY:g}")
    if not (variable_cost_CNY_per_m >= 0.0):
        raise ValueError(
            f"variable_cost_CNY_per_m must be >= 0, got {variable_cost_CNY_per_m:g}"
        )
    return fixed_cost_CNY + variable_cost_CNY_per_m * length_m


def _zone_peak_demand_mw(zone: ZoneConfig) -> float:
    """推 zone 峰值需求 [MW]（building_archetypes 面积 × 单位负荷）。

    简化口径：直接累加 archetype 的 ``total_floor_area_m2`` × 单位面积
    峰值负荷指标（W/m²）。ARCHETYPES 未知时回退 55 W/m²（composer legacy
    热指标量级，保守）。

    Parameters
    ----------
    zone : ZoneConfig
        目标 zone。

    Returns
    -------
    float
        峰值需求 [MW]（≥ 0）。
    """
    total_w = 0.0
    FALLBACK_W_PER_M2 = 55.0  # composer legacy 热指标量级（保守）
    for ref in zone.building_archetypes:
        total_w += ref.total_floor_area_m2 * FALLBACK_W_PER_M2
    return total_w / 1e6


def decide_pipe_investment(
    candidate_pipes: list[PipeDef],
    zones: list[ZoneConfig],
    config: Any | None = None,
    *,
    fixed_cost_CNY: float = DEFAULT_FIXED_COST_CNY,
    variable_cost_CNY_per_m: float = DEFAULT_VARIABLE_COST_CNY_PER_M,
    renewable_unit_cost_CNY_per_MW: float = DEFAULT_RENEWABLE_UNIT_COST_CNY_PER_MW,
    central_marginal_cost_CNY_per_MW: float = DEFAULT_CENTRAL_MARGINAL_COST_CNY_PER_MW,
    urban_zone_ids: set[str] | None = None,
    rural_zone_ids: set[str] | None = None,
) -> list[PipeDef]:
    """决定候选管段哪些铺设（中心 ↔ 乡村二元判据）。

    对每根连接城区与郊乡的候选管段，比较"中心集中供热 + 铺管成本"
    与"本地分布式供热"的总成本。集中更便宜 → 保留；否则丢弃（乡村
    走本地分布式）。

    分类规则：
    - ``urban_zone_ids`` / ``rural_zone_ids`` 显式指定时优先；
    - 均未指定时，默认 **所有 zone 均为城区**（不生成候选管，返回空列表）——
      安全兜底，避免误删已有管网。

    Parameters
    ----------
    candidate_pipes : list[PipeDef]
        候选管段集（中心 ↔ 乡村连接）。
    zones : list[ZoneConfig]
        所有 zone 配置（取峰值需求）。
    config : any or None, optional
        场景配置对象（保留扩展口，当前未使用；未来可从 config.economic
        读成本参数）。
    fixed_cost_CNY : float, optional
        单管固定基价 [CNY]。默认 50 000。
    variable_cost_CNY_per_m : float, optional
        变动成本系数 [CNY/m]。默认 500。
    renewable_unit_cost_CNY_per_MW : float, optional
        本地可再生能源单位容量成本 [CNY/MW]。默认 800 000。
    central_marginal_cost_CNY_per_MW : float, optional
        中心边际供热成本 [CNY/MW]。默认 50 000。
    urban_zone_ids : set of str or None, optional
        城区 zone id 集（显式指定）。
    rural_zone_ids : set of str or None, optional
        郊乡 zone id 集（显式指定）。

    Returns
    -------
    list[PipeDef]
        筛选后的管段集（仅保留"集中更便宜"的中心 ↔ 乡郊管 +
        既有的 is_existing=True 管——既有管不参与决策）。
    """
    zone_by_id = {z.id: z for z in zones}

    # 分类未显式指定 → 安全兜底：不生成候选管
    if urban_zone_ids is None and rural_zone_ids is None:
        logger.info(
            "decide_pipe_investment: no urban/rural zone classification "
            "provided — returning existing pipes only (safe fallback)"
        )
        return [p for p in candidate_pipes if p.is_existing]

    urban = urban_zone_ids or set()
    rural = rural_zone_ids or set()

    kept: list[PipeDef] = []
    for p in candidate_pipes:
        # 既有管不参与决策（保留）
        if p.is_existing:
            kept.append(p)
            continue

        # 仅决策"城区 ↔ 郊乡"管段
        from_urban = p.from_zone in urban and p.to_zone in rural
        to_urban = p.to_zone in urban and p.from_zone in rural
        if not (from_urban or to_urban):
            # 城区-城区 或 乡郊-乡郊管段不在本决策范围，保留
            kept.append(p)
            continue

        # 取郊乡端峰值需求（集中供热需输送的负荷）
        rural_id = p.to_zone if p.to_zone in rural else p.from_zone
        rural_zone = zone_by_id.get(rural_id)
        if rural_zone is None:
            logger.warning(
                "pipe %s->%s: rural zone %s not found — dropping",
                p.from_zone, p.to_zone, rural_id,
            )
            continue
        peak_mw = _zone_peak_demand_mw(rural_zone)

        # 成本比较
        local_cost = peak_mw * renewable_unit_cost_CNY_per_MW
        central_cost = (
            pipe_investment_cost(
                p.length_m,
                fixed_cost_CNY=fixed_cost_CNY,
                variable_cost_CNY_per_m=variable_cost_CNY_per_m,
            )
            + peak_mw * central_marginal_cost_CNY_per_MW
        )

        if central_cost < local_cost:
            kept.append(p)
            logger.debug(
                "pipe %s->%s: keep (central %.0f < local %.0f CNY)",
                p.from_zone, p.to_zone, central_cost, local_cost,
            )
        else:
            logger.debug(
                "pipe %s->%s: drop (local %.0f <= central %.0f CNY)",
                p.from_zone, p.to_zone, local_cost, central_cost,
            )

    return kept
