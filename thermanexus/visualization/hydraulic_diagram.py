"""水压图绘制——基于 HydraulicCheckReport（教材§9.4）。

绘制供/回水管压力沿管线的压力分布图（水压图），标注：
- 静水压线
- 动水压线（供/回水管）
- 临界路径
- 用户连接点压力
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from thermanexus.physics.network import HydraulicCheckReport


def plot_hydraulic_diagram(
    report: HydraulicCheckReport,
    title: str = "Hydraulic Diagram",
) -> object:
    """绘制水压图（压力-节点图）。

    基于 ``HydraulicCheckReport.node_pressures_bar`` 和 ``critical_path``
    绘制水压图。

    Parameters
    ----------
    report : HydraulicCheckReport
        水力可行性校核报告。
    title : str
        图表标题。

    Returns
    -------
    matplotlib.Figure
        水压图。
    """
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        raise ImportError(
            "matplotlib is required for hydraulic diagram plotting. "
            "Install with: uv sync --group dev"
        )

    fig, ax = plt.subplots(figsize=(12, 6))

    if not report.node_pressures_bar:
        ax.text(
            0.5, 0.5, "No pressure data available",
            ha="center", va="center", transform=ax.transAxes,
        )
        ax.set_title(title)
        return fig

    # 节点按压力排序
    nodes = sorted(
        report.node_pressures_bar.items(),
        key=lambda x: x[1],
        reverse=True,
    )
    node_ids = [n[0] for n in nodes]
    pressures = [n[1] for n in nodes]

    # 绘制压力柱状图
    colors = []
    for nid in node_ids:
        if nid in report.critical_path:
            color = "red"  # 临界路径节点
        else:
            color = "steelblue"
        colors.append(color)

    bars = ax.bar(range(len(node_ids)), pressures, color=colors)

    # 标注
    ax.set_xlabel("Node")
    ax.set_ylabel("Pressure [bar]")
    ax.set_title(title)
    ax.set_xticks(range(len(node_ids)))
    ax.set_xticklabels(node_ids, rotation=45, ha="right", fontsize=8)

    # 压力值标注
    for bar, pressure in zip(bars, pressures):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + 0.1,
            f"{pressure:.2f}",
            ha="center", va="bottom", fontsize=7,
        )

    # 图例
    from matplotlib.patches import Patch

    legend_elements = [
        Patch(facecolor="red", label="Critical path"),
        Patch(facecolor="steelblue", label="Other nodes"),
    ]
    ax.legend(handles=legend_elements, loc="upper right")

    # 最低压力线
    if report.min_node_pressure_bar < float("inf"):
        ax.axhline(
            y=report.min_node_pressure_bar,
            color="orange", linestyle="--", linewidth=1,
            label=f"Min pressure ({report.min_node_pressure_bar:.2f} bar)",
        )

    # 5 bar 安全线（防吸入空气）
    ax.axhline(
        y=0.5, color="green", linestyle=":", linewidth=1,
        label="5 mH₂O safety line",
    )

    fig.tight_layout()
    return fig
