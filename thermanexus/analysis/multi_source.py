"""多热源并网运行分析（教材§8）。

分析多热源联合供热三种模式：
1. 联网运行：所有热源同时向管网供水
2. 解列运行：各热源独立向各自区域供热
3. 分别运行：部分联网、部分解列

启动顺序：基本热源（热电厂）先投 → 调峰热源后投
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from contracts.scenario import MultiSourceConfig


@dataclass
class SourceDispatchResult:
    """单热源调度结果。

    Attributes
    ----------
    source_id : str
        热源 ID.
    is_base_load : bool
        是否为基本热源（先投入）。
    capacity_mw : float
        热源容量 [MW].
    """
    source_id: str
    is_base_load: bool
    capacity_mw: float


@dataclass
class MultiSourceOperationResult:
    """多源运行分析结果。

    Attributes
    ----------
    operation_mode : str
        运行模式（parallel/isolated/combined）。
    base_sources : list[str]
        基本热源 ID 列表。
    peak_sources : list[str]
        调峰热源 ID 列表。
    dispatch : list[SourceDispatchResult]
        各热源调度结果。
    notes : list[str]
        分析注记。
    """
    operation_mode: str
    base_sources: list[str] = field(default_factory=list)
    peak_sources: list[str] = field(default_factory=list)
    dispatch: list[SourceDispatchResult] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def analyze_multi_source_operation(
    config: MultiSourceConfig | None,
    source_ids: list[str],
    demands: dict[str, float] | None = None,
) -> MultiSourceOperationResult:
    """分析多源并网运行策略（教材§8）。

    基本热源先投入 → 调峰热源随负荷降低投入。

    Parameters
    ----------
    config : MultiSourceConfig or None
        多源运行配置。None = 不分析。
    source_ids : list[str]
        所有热源 ID 列表。
    demands : dict[str, float] or None
        各区域需求 {zone: MW}。None = 无需求数据。

    Returns
    -------
    MultiSourceOperationResult
        多源运行分析结果。
    """
    if config is None:
        return MultiSourceOperationResult(operation_mode="none")

    # 分类基本/调峰热源
    base_ids = config.base_load_source_ids or []
    peak_ids = config.peak_source_ids or []

    dispatch = []
    for sid in base_ids:
        if sid in source_ids:
            dispatch.append(SourceDispatchResult(source_id=sid, is_base_load=True, capacity_mw=0.0))
    for sid in peak_ids:
        if sid in source_ids:
            dispatch.append(SourceDispatchResult(source_id=sid, is_base_load=False, capacity_mw=0.0))

    notes = [f"Operation mode: {config.operation_mode}"]
    if base_ids:
        notes.append(f"Base-load sources (start first): {base_ids}")
    if peak_ids:
        notes.append(f"Peak sources (start last): {peak_ids}")

    return MultiSourceOperationResult(
        operation_mode=config.operation_mode,
        base_sources=base_ids,
        peak_sources=peak_ids,
        dispatch=dispatch,
        notes=notes,
    )
