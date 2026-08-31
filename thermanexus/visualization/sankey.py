"""能流 Sankey 图——按温度品位分色的能量流可视化。

绘制热源→需求/储热/损失的能流 Sankey 图，按品位分色：
- 高品位（≥90°C）：红色
- 中品位（60–90°C）：橙色
- 低品位（≤60°C）：蓝色

基于 matplotlib.sankey.SankeyDiagram（matplotlib ≥3.4）。
纯函数：输入 nodes/edges → 输出 matplotlib.Figure。零 Pyomo 依赖。
"""

from __future__ import annotations

from dataclasses import dataclass

# 品位颜色约定（与 frontend SOURCE_COLORS 色系协调）
GRADE_COLORS: dict[str, str] = {
    "high": "#d62728",      # 红——高品位（≥90°C）
    "medium": "#ff7f0e",    # 橙——中品位（60–90°C）
    "low": "#1f77b4",       # 蓝——低品位（≤60°C）
    "loss": "#888888",      # 灰——损失
    "demand": "#2ca02c",     # 绿——需求
}
"""温度品位 → 颜色映射。"""


@dataclass
class SankeyNode:
    """Sankey 图节点。

    Attributes
    ----------
    id : str
        节点唯一标识符。
    label : str
        显示标签。
    grade : str
        温度品位（"high" / "medium" / "low" / "loss" / "demand"）。
    """
    id: str
    label: str
    grade: str = "low"


@dataclass
class SankeyEdge:
    """Sankey 图边（能流）。

    Attributes
    ----------
    source : str
        源节点 ID。
    target : str
        目标节点 ID。
    value_mwh : float
        能流值 [MWh]。
    grade : str
        温度品位（继承自源节点）。
    """
    source: str
    target: str
    value_mwh: float
    grade: str = "low"


def build_exergy_sankey(
    source_output_mwh: dict[str, dict[str, float]],
    source_grade_map: dict[str, str],
    demand_mwh: float,
    losses_mwh: dict[str, float] | None = None,
    storage_charge_mwh: float = 0.0,
    storage_discharge_mwh: float = 0.0,
) -> tuple[list[SankeyNode], list[SankeyEdge]]:
    """从调度数据构建 Sankey 节点和边。

    将各热源的逐区分 zone 总出力聚合为总输出，按品位分色绘制
    热源 → 需求 / 储热 / 损失的能流。

    Parameters
    ----------
    source_output_mwh : dict[str, dict[str, float]]
        ``{source: {zone: MWh}}``——源逐区分季总出力。
    source_grade_map : dict[str, str]
        ``{source_id: grade}``——源品位分类
        （"high" / "medium" / "low"）。
    demand_mwh : float
        总需求能量 [MWh]。
    losses_mwh : dict[str, float] or None
        ``{loss_type: MWh}``——各类损失（管损、换热站损等）。
        默认 None（无损失节点）。
    storage_charge_mwh : float
        储热总充电能量 [MWh]。默认 0。
    storage_discharge_mwh : float
        储热总放电能量 [MWh]（负值表示净放电）。默认 0。

    Returns
    -------
    tuple[list[SankeyNode], list[SankeyEdge]]
        （节点列表，边列表）——可直接传入 ``plot_sankey``。
    """
    nodes: list[SankeyNode] = []
    edges: list[SankeyEdge] = []
    node_ids: set[str] = set()

    # 节点：各热源
    for src, zone_mwh in source_output_mwh.items():
        total = sum(zone_mwh.values())
        if total <= 0:
            continue
        grade = source_grade_map.get(src, "low")
        nodes.append(SankeyNode(id=src, label=src, grade=grade))
        node_ids.add(src)

        # 边：热源 → 需求
        edges.append(SankeyEdge(
            source=src, target="demand", value_mwh=total, grade=grade))

    # 节点 + 边：储热
    net_storage = storage_charge_mwh - storage_discharge_mwh
    if abs(net_storage) > 0.01:
        nodes.append(SankeyNode(
            id="storage", label="Storage", grade="medium"))
        if net_storage > 0:
            # 净充电：部分热源能量进储热
            edges.append(SankeyEdge(
                source="storage", target="demand",
                value_mwh=storage_discharge_mwh, grade="medium"))
        else:
            # 净放电：储热补需求
            edges.append(SankeyEdge(
                source="storage", target="demand",
                value_mwh=storage_discharge_mwh, grade="medium"))

    # 节点 + 边：损失
    if losses_mwh:
        total_loss = sum(losses_mwh.values())
        if total_loss > 0.01:
            nodes.append(SankeyNode(
                id="losses", label="Losses", grade="loss"))
            edges.append(SankeyEdge(
                source="losses", target="demand",
                value_mwh=max(0.0, demand_mwh - sum(
                    e.value_mwh for e in edges
                    if e.target == "demand"
                )),
                grade="loss"))

    # 节点：需求（汇）
    if demand_mwh > 0:
        nodes.append(SankeyNode(
            id="demand", label="Demand", grade="demand"))

    return nodes, edges


def plot_sankey(
    nodes: list[SankeyNode],
    edges: list[SankeyEdge],
    title: str = "Energy Flow by Temperature Grade",
    figsize: tuple[float, float] = (14, 8),
    unit: str = "MWh",
) -> object:
    """绘制能流 Sankey 图。

    使用 matplotlib.sankey.SankeyDiagram 绘制。节点按品位分色，
    流量宽度 ∝ 能流值。

    Parameters
    ----------
    nodes : list[SankeyNode]
        节点列表（来自 ``build_exergy_sankey``）。
    edges : list[SankeyEdge]
        边列表（来自 ``build_exergy_sankey``）。
    title : str
        图表标题。默认 "Energy Flow by Temperature Grade"。
    figsize : tuple
        图像尺寸（英寸）。默认 (14, 8)。
    unit : str
        能量单位。默认 "MWh"。

    Returns
    -------
    matplotlib.Figure
        Sankey 图。

    Raises
    ------
    ImportError
        matplotlib 未安装。
    """
    try:
        import matplotlib.pyplot as plt
    except ImportError as err:
        raise ImportError(
            "matplotlib is required for Sankey diagram. "
            "Install with: uv sync --group dev"
        ) from err

    fig, ax = plt.subplots(figsize=figsize)

    if not edges:
        ax.text(
            0.5, 0.5, "No energy flow data available",
            ha="center", va="center", transform=ax.transAxes,
            fontsize=14,
        )
        ax.set_title(title)
        return fig

    # 节点标签（左列=热源，右列=需求/损失）
    labels: dict[str, str] = {}
    for node in nodes:
        labels[node.id] = node.label

    # Sankey 只支持左→右单向流
    # 简化：左=热源，右=需求/损失
    sankey = fig.add_subplot(111)

    # 手动绘制 Sankey（matplotlib SankeyDiagram API 限制较多）
    # 使用 bar + flow lines 近似
    _draw_sankey_bars(sankey, nodes, edges, labels, unit)

    sankey.set_title(title, fontsize=14, fontweight="bold")
    sankey.set_xlim(-0.5, 1.5)
    sankey.set_ylim(-0.1, 1.1)
    sankey.axis("off")

    # 图例
    from matplotlib.patches import Patch
    legend_elements = [
        Patch(facecolor=GRADE_COLORS["high"], label="High grade (≥90°C)"),
        Patch(facecolor=GRADE_COLORS["medium"], label="Medium grade (60–90°C)"),
        Patch(facecolor=GRADE_COLORS["low"], label="Low grade (≤60°C)"),
    ]
    sankey.legend(
        handles=legend_elements, loc="lower right", fontsize=10, framealpha=0.9,
    )

    fig.tight_layout()
    return fig


def _draw_sankey_bars(
    ax: Any,
    nodes: list[SankeyNode],
    edges: list[SankeyEdge],
    labels: dict[str, str],
    unit: str,
) -> None:
    """用堆叠柱 + 流曲线近似 Sankey 图。

    左列 = 热源（按品位堆叠），右列 = 需求汇，曲线 = 能流。
    比 matplotlib.sankey.SankeyDiagram 更可控、中文兼容性更好。
    """
    # 分类节点
    source_nodes = [n for n in nodes if n.grade in ("high", "medium", "low")]
    sink_nodes = [n for n in nodes if n.grade in ("demand", "loss")]

    if not source_nodes:
        ax.text(  # type: ignore[union-attr]
            0.5, 0.5, "No source data",
            ha="center", va="center", transform=ax.transAxes,
        )
        return

    # 计算每节点总输出
    node_output: dict[str, float] = {}
    for e in edges:
        if e.source in labels:
            node_output[e.source] = node_output.get(e.source, 0.0) + e.value_mwh
    for n in sink_nodes:
        node_output[n.id] = sum(
            e.value_mwh for e in edges if e.target == n.id
        )

    total_output = sum(node_output.values()) or 1.0

    # 绘制参数
    left_x = 0.1
    right_x = 0.9
    bar_width = 0.08

    # 左列：热源堆叠
    y_cursor = 0.05
    node_y: dict[str, float] = {}
    for node in source_nodes:
        val = node_output.get(node.id, 0.0)
        if val <= 0:
            continue
        h = 0.9 * val / total_output  # 归一化高度
        ax.bar(
            left_x, h, bottom=y_cursor, width=bar_width,
            color=GRADE_COLORS.get(node.grade, "#888888"),
            edgecolor="white", linewidth=0.5,
        )
        # 标签
        ax.text(
            left_x - 0.02, y_cursor + h / 2,
            f"{labels.get(node.id, node.id)}\n{val:.0f} {unit}",
            ha="right", va="center", fontsize=7,
        )
        node_y[node.id] = (y_cursor, y_cursor + h)
        y_cursor += h + 0.01

    # 右列：需求汇
    total_demand = sum(node_output.get(n.id, 0.0) for n in sink_nodes)
    if total_demand > 0:
        h_demand = 0.9 * total_demand / total_output
        ax.bar(
            right_x, h_demand, bottom=0.05, width=bar_width,
            color=GRADE_COLORS["demand"],
            edgecolor="white", linewidth=0.5,
        )
        ax.text(
            right_x + 0.02, 0.05 + h_demand / 2,
            f"Demand\n{total_demand:.0f} {unit}",
            ha="left", va="center", fontsize=8, fontweight="bold",
        )

        # 流曲线（简化：从每个源左侧到需求右侧的曲线）
        for node in source_nodes:
            if node.id not in node_y:
                continue
            y_lo, y_hi = node_y[node.id]
            val = node_output.get(node.id, 0.0)
            frac = val / total_demand if total_demand > 0 else 0
            ax.annotate(
                "",
                xy=(right_x, 0.05 + frac * h_demand / 2),
                xytext=(left_x + bar_width, (y_lo + y_hi) / 2),
                arrowprops={
                    "arrowstyle": "->",
                    "color": GRADE_COLORS.get(node.grade, "#888"),
                    "alpha": 0.4,
                    "lw": 1 + 2 * val / total_output,
                },
            )
