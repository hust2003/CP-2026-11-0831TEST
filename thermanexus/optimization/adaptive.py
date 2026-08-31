"""自适应分解策略选择——根据 zone 数与问题结构自动选择 LP 分解路径。

三条并行路径：
- ``standard``  ：两阶段分解（投资典型日 LP → 全季运行 LP），单一大模型
- ``hypergraph``：超图三层分解（城市/区域/用户）+ BCD + ADMM
- ``district``  ：按区分解 + ADMM + SLURM 并行（大规模城市）

选择逻辑（基于 zone 数 + 多尺度耦合需求 + 文献值）：
- zone 数 ≤ ``standard_max_zones``（默认 8）→ standard
- zone 数 > 15 → district（地理可扩展性优先）
- 8 < zone 数 ≤ 15 + 多尺度耦合 → hypergraph
- 8 < zone 数 ≤ 15 + 无多尺度 → district

References
----------
Unternährer J. et al. (2017). Spatial clustering for DH integration.
    Applied Energy, 190, 749–763. → 中等城市 4–8 zones。
Sameti M. et al. (2017). Optimization approaches in DH thermal network.
    Energy and Buildings, 140, 121–130. → 拓扑分解策略。
Sommer T. et al. (2020). The reservoir network: A new network topology.
    Energy, 199, 117418. → 环状主干 + 枝状二次网。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from contracts import Config

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass
class AdaptiveConfig:
    """自适应分解阈值配置。

    Attributes
    ----------
    standard_max_zones : int
        standard 两阶段路径的 zone 数上限（含）。
        默认从 data/config/decomposition.yaml 读取。
    district_min_zones : int
        district 路径的 zone 数下限（含）。在此之上 district 优先。
        默认从 data/config/decomposition.yaml 读取。
    per_zone_min_zones : int
        per-zone 分解的 zone 数下限（含）。> 此值 → per-zone。
        默认从 data/config/decomposition.yaml 读取。
    strategy : str or None
        显式指定策略（"standard" / "hypergraph" / "district"）。
        None = 自动选择。
    """
    standard_max_zones: int | None = None   # None = 从 decomposition.yaml 读取
    district_min_zones: int | None = None
    per_zone_min_zones: int | None = None
    strategy: str | None = None


# ---------------------------------------------------------------------------
# Selection logic
# ---------------------------------------------------------------------------

def select_decomposition_strategy(config: Config) -> str:
    """根据 zone 数与问题结构选择 LP 分解策略。

    Parameters
    ----------
    config : Config
        场景配置（需包含 zone 数与可选的 adaptive 阈值）。

    Returns
    -------
    str
        "standard" | "hypergraph" | "district"
    """
    # -- Explicit override wins --
    adaptive = getattr(config, "adaptive", None)
    if adaptive is not None and adaptive.strategy is not None:
        return adaptive.strategy

    n_zones = _get_zone_count(config)
    thresholds = _get_thresholds(adaptive)

    # -- 默认 Benders+CG（全局最优保证）--
    # 覆盖所有 zone 数范围（小场景也适用，LP 规模可控）
    # 特殊场景 override：
    #   - 超大规模（>16 zones）且无多尺度需求 → per-zone（避免 Benders Master LP 超时）
    if n_zones >= thresholds.district_min and not _needs_multiscale(config):
        return "per_zone"
    return "benders_cg"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

@dataclass
class _Thresholds:
    standard_max: int
    district_min: int
    per_zone_min: int = 12


def _get_thresholds(adaptive: AdaptiveConfig | None) -> _Thresholds:
    """从 decomposition.yaml 或 AdaptiveConfig 读取阈值。"""
    # 从 decomposition.yaml 读取默认值
    cfg_thresholds = _load_decomposition_thresholds()
    std_max = (
        adaptive.standard_max_zones
        if adaptive is not None and adaptive.standard_max_zones is not None
        else cfg_thresholds["standard_max_zones"]
    )
    dist_min = (
        adaptive.district_min_zones
        if adaptive is not None and adaptive.district_min_zones is not None
        else cfg_thresholds["district_min_zones"]
    )
    pz_min = (
        adaptive.per_zone_min_zones
        if adaptive is not None and adaptive.per_zone_min_zones is not None
        else cfg_thresholds["per_zone_min_zones"]
    )
    return _Thresholds(standard_max=std_max, district_min=dist_min,
                    per_zone_min=pz_min)


def _load_decomposition_thresholds() -> dict:
    """从 data/config/decomposition.yaml 读取阈值。"""
    try:
        import yaml
        path = Path("data/config/decomposition.yaml")
        if path.exists():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            thresholds = data.get("thresholds", {})
            return {
                "standard_max_zones": thresholds.get("standard_max_zones", 8),
                "district_min_zones": thresholds.get("district_min_zones", 16),
                "per_zone_min_zones": thresholds.get("per_zone_min_zones", 12),
            }
    except Exception:
        pass
    return {"standard_max_zones": 8, "district_min_zones": 16,
            "per_zone_min_zones": 12}


def _get_zone_count(config: Config) -> int:
    """Extract zone count from config.

    Phase 5 三级递阶：当 composer 输出超区（``spatial.super_zones`` 非空）
    时，LP 在超区层运作——返回超区数量作为策略选择的口径。
    缺省回退 zone 数（向后兼容）。
    """
    spatial = getattr(config, "spatial", None)
    if spatial is not None:
        # 三级递阶优先：超区数量 = LP 单元数。
        super_zones = getattr(spatial, "super_zones", None)
        if super_zones:
            return len(super_zones)
        # SpatialConfig.zones is a list[ZoneConfig]
        zones = getattr(spatial, "zones", None)
        if zones is not None:
            return len(zones)
    # Config may expose n_zones directly
    n = getattr(config, "n_zones", None)
    if n is not None:
        return int(n)
    return 0


def _needs_multiscale(config: Config) -> bool:
    """Whether the problem needs multi-scale (city/zone/building) coupling."""
    return bool(
        getattr(config, "multi_scale", False)
        or getattr(config, "has_building_level", False),
    )


def _use_per_zone(config: Config, n_zones: int) -> bool:
    """Whether to use per-zone investment decomposition.

    Used for large problems where monolithic investment LP does not scale.
    Each zone is solved independently (<1s/zone).
    """
    thresholds = _get_thresholds(None)
    if n_zones > thresholds.per_zone_min:
        return True
    return False
