"""Generate deliverable figures (PNG) for the Challenge Cup report / PPT / defense.

Task B: 本周实验图表——只使用**已有数据文件**与**报告数字表**出图；
不运行任何 LP 求解 / 仿真 / 闭环（机器满载，SLURM 批次运行中）。

产出（docs/deliverables/figures/）:

1. ``s9-pareto-frontier.png``      —— S9 组合枚举双目标前沿（virtual-small + xian，
   点级全局非支配最优解集，来自 ``data/composed/s9/*/ranking.json`` 实读）
2. ``s9-enumeration-funnel.png``   —— S9 枚举漏斗：64 全集 → 42 工程过滤 → LP 可行
   → 组合级前沿 → 最优解集（双场景对照）
3. ``s10-sensitivity-npv.png``     —— S10 敏感性：NPV(30y@5%) 对折现率/天然气价/电价
   ±20% 的响应（tornado + 响应线），数字来自 ``docs/demo/s10-economic-depth.md`` §5
4. ``s5-comfort-band-progression.png`` —— S5/B1 舒适带命中率修复路径（xian /validate
   演进 + wuhan 48h 修复前后），数字来自 ``docs/demo/s5-oversupply-elimination.md``
   与 ``docs/demo/b1-mpc-state-injection.md``
5. ``s8-scenario-overview.png``    —— S8 三场景覆盖对照（投资 LP objective + 规模结构
   + 运行层），数字来自 ``docs/demo/s8-three-scenario-coverage.md`` §1/§3
6. ``b2-incremental-finance.png``  —— B2 改造 vs do-nothing 增量财务（CAPEX/OPEX/
   objective + IRR 15.83%），数字来自 ``docs/demo/b2-legacy-baseline.md`` §4
7. ``evaluation-l1-l6-framework.png`` —— 评价体系 L1–L6 判据结构图，来自
   ``docs/demo/plan-evaluation.md`` §1

S2 追加 8 幅实验图（输入为 ``data/derived/`` 下 R 系列实验 JSON 产物，
沿用 ``fig_*() -> Path`` 纯函数模式；产物缺失时抛 FileNotFoundError，
main() 捕获后打印警告跳过不崩；``--scenario`` 可覆盖默认主结果场景
xian-54-001）：

8. ``fig_cold_snap.png``          —— 极寒日验证图（答辩第一张图）：全季
   最冷连续 72h 热源出力堆叠 + SOC + 室温线（18/22°C 边界）
9. ``fig_typical_days.png``       —— 典型日调度堆叠（k-medoids medoid 日
   + 峰谷电价背景）
10. ``fig_load_duration.png``     —— 负荷持续曲线（逐时负荷降序 + 峰值/
    基荷/储热削峰标注）
11. ``fig_capacity_compare.png``  —— 三场景容量配置对比柱状图
12. ``fig_soc_comfort.png``       —— SOC 全季时序 + 舒适度分布直方图
13. ``fig_sankey.png``            —— 年聚合能流 Sankey（源 → 管网 →
    建筑 + 储热循环）
14. ``fig_stress_heatmap.png``    —— 源-荷匹配热力图（LP 对偶边际供热成本）
15. ``fig_pareto_mac.png``        —— Pareto 前沿 + 膝点 + MAC 曲线

用法::

    uv run python scripts/make_deliverable_figures.py            # 全部图 → figures/
    uv run python scripts/make_deliverable_figures.py --out-dir /tmp/figs   # 自定义目录
    uv run python scripts/make_deliverable_figures.py --only s9-pareto-frontier  # 单张图
    uv run python scripts/make_deliverable_figures.py --only fig_pareto_mac --scenario wuhan-001

依赖：matplotlib（dev 依赖组，2026-08-08 加入 pyproject.toml）；除 ``ranking.json``
为实读数据文件外，其余数字均来自上述报告表格（脚本内以注释标注出处行）。中文标注
使用 Noto Sans CJK SC（服务器已装 google-noto-cjk）。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import Rectangle
from matplotlib.sankey import Sankey

# ── 常量 ──────────────────────────────────────────────────────────────────────
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_OUT = _PROJECT_ROOT / "docs" / "deliverables" / "figures"

_FIG_WIDTH = 10  # in，任务要求宽 8–10in
_DPI = 150

# 配色（答辩风格，色盲友好基础）
_C_REF = "#1f77b4"  # 改造
_C_CLEAN = "#2ca02c"  # 清洁替代
_C_NEW = "#ff7f0e"  # 南方新建
_C_GREY = "#b0b0b0"
_C_ACCENT = "#d62728"
_C_BASE = "#7f7f7f"


def _setup_font() -> None:
    """使用 Noto Sans CJK SC（已装 google-noto-cjk）；缺失时静默回退默认字体。"""
    available = {f.name for f in font_manager.fontManager.ttflist}
    for name in ("Noto Sans CJK SC", "Microsoft YaHei", "WenQuanYi Micro Hei"):
        if name in available:
            plt.rcParams["font.family"] = ["sans-serif"]
            plt.rcParams["font.sans-serif"] = [name] + plt.rcParams["font.sans-serif"]
            return


def _source_note(ax: Any, text: str, y: float = -0.13) -> None:
    """图底部来源注记（数据源 + 日期 + 口径）。"""
    ax.text(
        0.0, y, text, transform=ax.transAxes, fontsize=6.5, color="#555555",
        ha="left", va="top", wrap=True,
    )


def _tight(fig: Any, rect: tuple[float, float, float, float]) -> None:
    """tight_layout——来源注记在 axes 外时 margin 告警为预期行为，静默处理。"""
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fig.tight_layout(rect=rect)


def _fig_source_note(fig: Any, text: str) -> None:
    """图底部来源注记——跨整图宽度（多面板图用，避免在窄面板内换行撑高画布）。"""
    fig.text(0.01, 0.004, text, fontsize=6.5, color="#555555", ha="left", va="bottom")


def _load_s9(scenario: str) -> dict[str, Any]:
    """Read ``data/composed/s9/{scenario}/ranking.json`` (gitignored batch output)."""
    p = _PROJECT_ROOT / "data" / "composed" / "s9" / scenario / "ranking.json"
    if not p.exists():
        sys.exit(f"missing S9 ranking file: {p} — 需先跑 mix_batch 批量（见 s9 报告 §5）")
    with open(p) as f:
        return json.load(f)  # type: ignore[no-any-return]


def _s9_points(d: dict[str, Any]) -> list[tuple[float, float, str, float]]:
    """(cost 亿 CNY, emission 万 tCO2, mix_id, lcoh) 按 cost 升序。

    用 ``cost_cny`` 而非 ``objective_cny``——S10 §6.3 记录 objective_cny 在
    部分去重点上与 cost_cny 不一致（已知单位遗留，2 个点实测 0/0.25 亿）。
    """
    pts = []
    for s in d["optimal_solutions"]:
        pts.append(
            (s["cost_cny"] / 1e8, s["emission_tco2"] / 1e4, s["mix_id"], s["lcoh_cny_per_mwh"])
        )
    return sorted(pts)


# ── 1/7 S9 双目标 Pareto 前沿 ────────────────────────────────────────────────
def fig_s9_pareto() -> Path:
    d_vs = _load_s9("virtual-small-001")
    d_xian = _load_s9("xian-001")
    fig, axes = plt.subplots(1, 2, figsize=(_FIG_WIDTH, 5.2), dpi=_DPI)
    panels = [
        (
            axes[0], d_vs, "virtual-small-001（绿地）",
            (12.6, 15.9), (0, 190),
            "零碳化溢价 +14.8%（15.37/13.39−1）",
            "成本最优 13.39 亿 · LCOH 298 CNY/MWh",
            "零排放 15.37 亿 · LCOH 342 CNY/MWh",
        ),
        (
            axes[1], d_xian, "xian-001（改造，13 分区）",
            (440, 630), (2300, 4600),
            "减排端成本 +28.4%（596.82/464.75−1）",
            "成本最优 464.75 亿 · LCOH 343 CNY/MWh",
            "减排端代表点 596.82 亿 · 减排 43.8%",
        ),
    ]
    for ax, d, title, xlim, ylim, mid_note, lo_note, hi_note in panels:
        pts = _s9_points(d)
        # 点级最优解集（按成本升序）——阶梯状前沿
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        ax.step(xs, ys, where="post", color=_C_BASE, lw=1.2, zorder=1)
        ax.scatter(xs, ys, s=26, color=_C_ACCENT, zorder=3, label="点级全局非支配最优解")
        # 端点标注
        lo, hi = pts[0], pts[-1]
        ax.annotate(
            f"{lo[0]:.2f} 亿 / {lo[1]:.1f} 万t\n{lo_note}",
            xy=(lo[0], lo[1]), xytext=(0.03, 0.62), textcoords="axes fraction",
            fontsize=7.5, arrowprops={"arrowstyle": "->", "lw": 0.8, "color": "#333"},
        )
        ax.annotate(
            f"{hi[0]:.2f} 亿 / {hi[1]:.1f} 万t\n{hi_note}",
            xy=(hi[0], hi[1]), xytext=(0.35, 0.86), textcoords="axes fraction",
            fontsize=7.5, arrowprops={"arrowstyle": "->", "lw": 0.8, "color": "#333"},
        )
        ax.text(0.02, 0.03, mid_note, transform=ax.transAxes, fontsize=7, color="#444")
        ax.set_xlim(*xlim)
        ax.set_ylim(*ylim)
        ax.set_title(title, fontsize=11)
        ax.set_xlabel("年化成本 [亿元/年]")
        ax.set_ylabel("排放 [万 tCO2]")
        ax.grid(alpha=0.25, lw=0.5)
        ax.legend(loc="lower right", fontsize=7)
    n_vs, n_xian = len(_s9_points(d_vs)), len(_s9_points(d_xian))
    fig.suptitle(
        f"S9 组合枚举成本-排放前沿（ε-约束 7 点 × 42 组合；{n_vs}/{n_xian} "
        "个点级最优解，目标值去重）",
        fontsize=12, y=0.99,
    )
    _tight(fig, (0, 0.02, 1, 0.94))
    _source_note(
        axes[0],
        "数据源: data/composed/s9/{scenario}/ranking.json（生成 2026-08-07 21:30）；"
        "报告: docs/demo/s9-mix-enumeration.md\n"
        "口径: 点级全局非支配最优解集，cost_cny 口径（亿元）；排放为典型日口径万 tCO2；"
        "xian 组合代表点 596.82 亿/2486 万t 与 ranking.md 一致，"
        "点级最优解集 max cost_cny=607.95 亿",
        y=-0.16,
    )
    out = _DEFAULT_OUT / "s9-pareto-frontier.png"
    fig.savefig(out, bbox_inches="tight", dpi=_DPI)
    plt.close(fig)
    return out


# ── 2/7 S9 枚举漏斗 ──────────────────────────────────────────────────────────
def fig_s9_funnel() -> Path:
    stages = [
        "源全集子集\n(2^6)", "工程过滤后\n合理组合", "LP 可行性\n筛选",
        "组合级前沿", "最优解集\n(点级)",
    ]
    vs = [64, 42, 42, 12, 21]
    xian = [64, 42, 35, 5, 16]
    x = range(len(stages))
    w = 0.36
    fig, ax = plt.subplots(figsize=(_FIG_WIDTH, 4.6), dpi=_DPI)
    b1 = ax.bar(
        [i - w / 2 for i in x], vs, width=w,
        color=_C_CLEAN, label="virtual-small-001（绿地）",
    )
    b2 = ax.bar(
        [i + w / 2 for i in x], xian, width=w,
        color=_C_REF, label="xian-001（改造）",
    )
    for bars, vals in ((b1, vs), (b2, xian)):
        for b, v in zip(bars, vals, strict=True):
            ax.text(b.get_x() + b.get_width() / 2, v + 1, str(v), ha="center", fontsize=9)
    ax.set_xticks(list(x))
    ax.set_xticklabels(stages, fontsize=9)
    ax.set_ylabel("数量")
    ax.set_ylim(0, 74)
    ax.set_title("S9 组合枚举三阶段漏斗：64 全子集 → 42 合理组合 → 双目标非支配收敛",
                 fontsize=12)
    ax.grid(axis="y", alpha=0.25, lw=0.5)
    ax.legend(loc="upper right", fontsize=8.5)
    ax.annotate(
        "xian 7 个无高温源组合被\n既有管网约束判不可行（42→35）",
        xy=(2.5, 36), xytext=(2.62, 52), fontsize=7.5,
        arrowprops={"arrowstyle": "->", "lw": 0.8, "color": "#333"},
    )
    ax.annotate(
        "virtual-small 全 42 组合可行\n（无 legacy 约束）",
        xy=(2.5, 43), xytext=(1.95, 55), fontsize=7.5,
        arrowprops={"arrowstyle": "->", "lw": 0.8, "color": "#333"},
    )
    _source_note(
        ax,
        "数据源: docs/demo/s9-mix-enumeration.md §1/§3/§4 + data/composed/s9/*/ranking.json"
        "（生成 2026-08-07）；口径: 组合级前沿按代表点非支配（12/5），"
        "最优解集按点级目标值去重（21/16，来自 13/8 组合）",
    )
    out = _DEFAULT_OUT / "s9-enumeration-funnel.png"
    fig.savefig(out, bbox_inches="tight", dpi=_DPI)
    plt.close(fig)
    return out


# ── 3/7 S10 敏感性（NPV tornado + 响应线） ───────────────────────────────────
def fig_s10_sensitivity() -> Path:
    base = -196.9  # NPV 30y @5% 基准 [亿 CNY]
    # (参数名, 参数 −20% 值, 参数 +20% 值, ΔNPV(−20%), ΔNPV(+20%),
    #  年化成本 低/基准/高 [万元, 历史口径])
    rows = [
        ("折现率 r", "0.04", "0.06", -214.0 - base, -182.6 - base,
         (1263031, 1302211, 1342657)),
        ("天然气价", "284.8", "427.2", -194.0 - base, -198.8 - base,
         (1281705, 1302211, 1314099)),
        ("电价", "520", "780", -196.8 - base, -196.9 - base,
         (1301243, 1302211, 1302802)),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(_FIG_WIDTH, 4.6), dpi=_DPI)
    # 左：tornado（ΔNPV，单位 亿 CNY；每行固定左端 = 参数 −20%、右端 = 参数 +20%）
    ax = axes[0]
    y = list(range(len(rows)))[::-1]
    for yi, (name, vlo, vhi, dlo, dhi, _ac) in zip(y, rows, strict=True):
        left, right = min(dlo, dhi), max(dlo, dhi)
        color = _C_ACCENT if name.startswith("折现率") else _C_BASE  # 最敏感项高亮
        ax.barh(yi, right - left, left=left, height=0.52, color=color, alpha=0.85)
        ax.text(dlo, yi + 0.32, f"−20% ({vlo})", va="bottom", ha="center", fontsize=7, color="#333")
        ax.text(dhi, yi - 0.32, f"+20% ({vhi})", va="top", ha="center", fontsize=7, color="#333")
        if right - left < 2.0:  # 近零 span（电价行）：Δ 值上下错开避免重叠
            ax.text(dlo, yi + 0.32, f"{dlo:+.1f}", va="bottom", ha="center", fontsize=7.5)
            ax.text(dhi, yi - 0.32, f"{dhi:+.1f}", va="top", ha="center", fontsize=7.5)
        else:
            ax.text(dlo, yi, f"{dlo:+.1f}", va="center", ha="center", fontsize=8)
            ax.text(dhi, yi, f"{dhi:+.1f}", va="center", ha="center", fontsize=8)
    ax.axvline(0, color="#333", lw=0.9)
    ax.set_yticks(y)
    ax.set_yticklabels([r[0] for r in rows], fontsize=9.5)
    ax.set_xlabel("NPV(30y @5%) 相对基准 −196.9 亿的变动 [亿 CNY]")
    ax.set_xlim(-21, 17)
    ax.set_title("(a) NPV 对参数 ±20% 的响应（tornado）", fontsize=10.5)
    ax.grid(axis="x", alpha=0.25, lw=0.5)
    # 右：NPV 响应线（x = −20/0/+20%）
    ax = axes[1]
    for r, color in zip(rows, (_C_REF, _C_CLEAN, _C_NEW), strict=True):
        _, _, _, dlo, dhi, ac = r
        ax.plot([-20, 0, 20], [base + dlo, base, base + dhi], marker="o", ms=4.5,
                lw=1.6, color=color, label=r[0])
        # 年化成本相对变化标注（百分比读数不受历史万元口径缩放影响）
        pct = [(ac[0] / ac[1] - 1) * 100, (ac[2] / ac[1] - 1) * 100]
        ax.text(-20, base + dlo - 5.5, f"年化成本 {pct[0]:+.2f}%", fontsize=6.8,
                ha="center", color=color)
        ax.text(20, base + dhi - 5.5, f"{pct[1]:+.2f}%", fontsize=6.8,
                ha="center", color=color)
    ax.axhline(base, color="#333", lw=0.8, ls="--")
    ax.text(0, base + 2.6, "基准 −196.9 亿", fontsize=7, ha="center", color="#333")
    ax.set_xlabel("参数相对基准的变动 [%]（±20%）")
    ax.set_ylabel("NPV(30y @5%) [亿 CNY]")
    ax.set_ylim(-225, -168)
    ax.set_title("(b) NPV 响应线 + 年化成本变动", fontsize=10.5)
    ax.legend(fontsize=8, loc="upper right")
    ax.grid(alpha=0.25, lw=0.5)
    fig.suptitle(
        "S10 经济敏感性：折现率最敏感（NPV ±8%），天然气价次之，电价几乎不敏感"
        "（virtual-small-001 全量口径，9 个投资 LP 实测）",
        fontsize=12, y=0.99,
    )
    _tight(fig, (0, 0.02, 1, 0.93))
    _source_note(
        axes[0],
        "数据源: docs/demo/s10-economic-depth.md §5 敏感性表（记录 2026-08-07）；"
        "基准值: 折现率 0.05、天然气 356 CNY/MWh、电价 650 CNY/MWh；\n"
        "口径: 全量口径 NPV（纯成本流，IRR 无定义）；年化成本为历史万元口径（×10000），"
        "百分比读数不受缩放影响；读数为表内数字直接转录",
        y=-0.18,
    )
    out = _DEFAULT_OUT / "s10-sensitivity-npv.png"
    fig.savefig(out, bbox_inches="tight", dpi=_DPI)
    plt.close(fig)
    return out


# ── 4/7 S5 + B1 舒适带命中率修复路径 ─────────────────────────────────────────
def fig_s5_comfort() -> Path:
    fig, axes = plt.subplots(1, 2, figsize=(_FIG_WIDTH, 4.8), dpi=_DPI)
    # 左：xian /validate 12h 窗口演进（带 [18,24]°C，13 区 × 12h = 156 zone-h）
    ax = axes[0]
    labels = [
        "8/4 基线\n（幻影伪影）", "8/7 修复初测\n（零热源）",
        "8/7 未播种\n（随机样本）", "8/7 终测\n（seed=42）",
    ]
    vals = [0.0, 0.0, 77.6, 24.4]
    colors = [_C_GREY, _C_GREY, _C_GREY, _C_ACCENT]
    notes = [
        "全过供热\n27.5–29.4°C", "全欠供热\n14.9–16.6°C",
        "不可复现\n1.0/0.917/0.0", "可复现确定值\n38/156 · 过供 0h",
    ]
    bars = ax.bar(range(4), vals, color=colors, width=0.6)
    for b, v, n in zip(bars, vals, notes, strict=True):
        ax.text(b.get_x() + b.get_width() / 2, v + 2.2, f"{v:.1f}%", ha="center", fontsize=9)
        ax.text(b.get_x() + b.get_width() / 2, 6, n, ha="center", fontsize=6.8, color="#444")
    ax.set_xticks(range(4))
    ax.set_xticklabels(labels, fontsize=8.2)
    ax.set_ylim(0, 96)
    ax.set_ylabel("带 [18,24]°C 命中率 [%]")
    ax.set_title("(a) xian-001 舒适带命中率演进（/validate 12h 窗口）", fontsize=10.5)
    ax.grid(axis="y", alpha=0.25, lw=0.5)
    ax.axhline(90, color=_C_ACCENT, ls="--", lw=0.9)
    ax.text(3.35, 91.5, "目标 90%", fontsize=7, ha="right", color=_C_ACCENT)
    # 右：wuhan 48h B1 修复前后（带 [18,22]°C）
    ax = axes[1]
    bars = ax.bar([0, 1], [3.4, 38.6], color=[_C_GREY, _C_CLEAN], width=0.5)
    for b, v in zip(bars, [3.4, 38.6], strict=True):
        ax.text(b.get_x() + b.get_width() / 2, v + 1.6, f"{v:.1f}%", ha="center", fontsize=10)
    ax.text(0.5, 25, "×11.4（3.4% → 38.6%）\n241/624 zone-hour\n观测范围 [12.3, 22.6]°C",
            ha="center", fontsize=8, color="#333")
    ax.set_xticks([0, 1])
    ax.set_xticklabels(["修复前\n（S8 §3）", "B1 修复后\n（C7 注入实测状态）"], fontsize=8.5)
    ax.set_ylim(0, 55)
    ax.set_ylabel("带 [18,22]°C 命中率 [%]")
    ax.set_title("(b) wuhan 48h 闭环复测（C7 MPC 状态注入）", fontsize=10.5)
    ax.grid(axis="y", alpha=0.25, lw=0.5)
    fig.suptitle(
        "舒适带命中率修复路径：幻影伪影/零热源缺口清除 → 随机种子可复现口径（S5 seed=42）"
        "→ C7 状态注入显著回升（B1）",
        fontsize=12, y=0.99,
    )
    _tight(fig, (0, 0.02, 1, 0.92))
    _source_note(
        axes[0],
        "数据源: docs/demo/s5-oversupply-elimination.md §1/§2（记录 2026-08-07）+ "
        "docs/demo/b1-mpc-state-injection.md §4；\n"
        "口径: (a) 后验校验带 [18,24]°C，seed=42 为可复现确定值（过供热 0h 达成，"
        "欠供热 118h 主导为气象随机游走噪声）；(b) LP 模式闭环带 [18,22]°C，引擎 seed=42",
        y=-0.18,
    )
    out = _DEFAULT_OUT / "s5-comfort-band-progression.png"
    fig.savefig(out, bbox_inches="tight", dpi=_DPI)
    plt.close(fig)
    return out


# ── 5/7 S8 三场景覆盖对照 ────────────────────────────────────────────────────
def fig_s8_scenarios() -> Path:
    sc = [
        ("xian-001", "改造·北方大城市", _C_REF, 428.6, 13, 29, 152, None, None),
        ("virtual-small-001", "清洁替代·北方小城市", _C_CLEAN, 13.02, 4, 6, 152, None, None),
        ("wuhan-001", "新建·南方夏热冬冷", _C_NEW, 3.36, 13, 29, 90, 3.33, 1788),
        ("chengdu-001", "新建·南方夏热冬冷", _C_NEW, 21.83, 20, 50, 90, 23.6, 12753),
    ]
    fig, axes = plt.subplots(1, 3, figsize=(_FIG_WIDTH, 4.6), dpi=_DPI)
    # (a) 投资 LP objective（对数刻度，量级差异大）
    ax = axes[0]
    names = [f"{s[0]}\n{s[1]}" for s in sc]
    vals = [s[3] for s in sc]
    cols = [s[2] for s in sc]
    # log 轴 bottom=1（数据 y=0 → -inf 不可用）
    bars = ax.bar(range(4), vals, bottom=1, color=cols, width=0.58)
    for b, v in zip(bars, vals, strict=True):
        ax.text(b.get_x() + b.get_width() / 2, v * 1.35,
                f"{v:.2f}", ha="center", fontsize=8.5)
    ax.set_yscale("log")
    ax.set_ylim(1, 1200)
    ax.set_xticks(range(4))
    ax.set_xticklabels(names, fontsize=7.6)
    ax.set_ylabel("投资 LP objective [亿 CNY]（对数刻度）")
    ax.set_title("(a) 投资层年化总成本", fontsize=10.5)
    ax.grid(axis="y", alpha=0.25, lw=0.5)
    # (b) 规模结构：zones / pipes（柱） + 供暖季天数（橙色文本标注，单位量级不同不共柱）
    ax = axes[1]
    x = range(4)
    w = 0.3
    z = [s[4] for s in sc]
    p = [s[5] for s in sc]
    d = [s[6] for s in sc]
    ax.bar([i - w / 2 for i in x], z, width=w, color=_C_REF, label="zones")
    ax.bar([i + w / 2 for i in x], p, width=w, color=_C_CLEAN, label="pipes")
    for i, (zz, pp, dd) in enumerate(zip(z, p, d, strict=True)):
        ax.text(i - w / 2, zz + 1.2, str(zz), ha="center", fontsize=7)
        ax.text(i + w / 2, pp + 1.2, str(pp), ha="center", fontsize=7)
        ax.text(i, 57.2, f"采暖季 {dd} 天", ha="center", fontsize=7.4, color=_C_NEW)
    ax.set_xticks(list(x))
    ax.set_xticklabels([s[0] for s in sc], fontsize=8)
    ax.set_ylim(0, 64)
    ax.set_ylabel("数量")
    ax.set_title("(b) 规模结构（zone/管段 + 采暖季）", fontsize=10.5)
    ax.legend(fontsize=7.5, loc="upper left")
    ax.grid(axis="y", alpha=0.25, lw=0.5)
    ax.text(
        0.02, 0.55, "管径为设计产出：\n武汉 DN400–800 ×29\n成都 DN600–1200 ×50",
        transform=ax.transAxes, fontsize=7.2, color="#444",
    )
    # (c) 运行层（全季）wuhan/chengdu
    ax = axes[2]
    names_op = ["wuhan-001", "chengdu-001"]
    op_cost = [3.33, 23.6]
    demand = [1788, 12753]
    bars = ax.bar(range(2), op_cost, color=[_C_NEW, _C_NEW], width=0.45)
    for b, c, dem in zip(bars, op_cost, demand, strict=True):
        ax.text(b.get_x() + b.get_width() / 2, c + 0.7, f"{c} 亿", ha="center", fontsize=8.5)
        ax.text(b.get_x() + b.get_width() / 2, c - 1.8, f"需求 {dem} GWh",
                ha="center", fontsize=7, color="#444")
    ax.set_xticks(range(2))
    ax.set_xticklabels(names_op, fontsize=9)
    ax.set_ylabel("全季运行成本 [亿 CNY]（不含投资年化）")
    ax.set_title("(c) 运行层成本（全季 LP）", fontsize=10.5)
    ax.set_ylim(0, 28)
    ax.grid(axis="y", alpha=0.25, lw=0.5)
    fig.suptitle(
        "S8 三场景覆盖对照——改造（xian）/ 清洁替代（virtual-small）/ 南方新建（wuhan·chengdu）",
        fontsize=12.5, y=0.99,
    )
    _tight(fig, (0, 0.035, 1, 0.93))
    _fig_source_note(
        fig,
        "数据源: docs/demo/s8-three-scenario-coverage.md §1/§3（记录 2026-08-07）。\n"
        "投资 objective 四场景统一口径（典型日投资层年化，IPM）：\n"
        "xian 428.6 亿 = S2 T3（13 分区）；"
        "wuhan/chengdu 为 2026-08-07 本地 ERA5 气象复算值"
        "（与 S2 T3 相差 −29%/−39% 属气象路径差异）。\n"
        "运行层为纯运行成本口径（全季 LP），与投资层不可直接比较。"
        "现盘复跑数值可能变动，引用注明日期。",
    )
    out = _DEFAULT_OUT / "s8-scenario-overview.png"
    fig.savefig(out, bbox_inches="tight", dpi=_DPI)
    plt.close(fig)
    return out


# ── 6/7 B2 改造 vs do-nothing 增量财务 ───────────────────────────────────────
def fig_b2_finance() -> Path:
    metrics = ["年化总成本 objective\n[亿 CNY]", "未年化 CAPEX\n[亿 CNY]", "分年 OPEX\n[亿 CNY/年]"]
    retrofit = [481.15, 976.63, 403.72]
    donothing = [529.75, 834.60, 426.48]
    fig, ax = plt.subplots(figsize=(_FIG_WIDTH, 4.8), dpi=_DPI)
    y = range(len(metrics))[::-1]
    w = 0.36
    b1 = ax.barh([i - w / 2 for i in y], retrofit, height=w,
             color=_C_REF, label="xian-001（改造）")
    b2 = ax.barh([i + w / 2 for i in y], donothing, height=w,
             color=_C_GREY, label="xian-legacy-001（do-nothing）")
    for bars, vals in ((b1, retrofit), (b2, donothing)):
        for b, v in zip(bars, vals, strict=True):
            ax.text(v + 6, b.get_y() + b.get_height() / 2,
                    f"{v:,.0f}", va="center", fontsize=8.5)
    ax.set_yticks(list(y))
    ax.set_yticklabels(metrics, fontsize=9)
    ax.set_xlim(0, 1100)
    ax.set_xlabel("[亿 CNY]")
    ax.set_title("B2 改造 vs do-nothing 基线（既有优先 + 最小补缺口径，投资 LP 实测）",
                 fontsize=12)
    ax.legend(fontsize=9, loc="lower right")
    ax.grid(axis="x", alpha=0.25, lw=0.5)
    props = {"boxstyle": "round", "facecolor": "#f7f7f7", "alpha": 0.95}
    ax.text(
        0.02, 0.06,
        "增量口径：CF0 = −142.04 亿 CNY（改造增量投资）\n"
        "年省费用 = +22.76 亿 CNY/年（do-nothing 每年多花）\n"
        "IRR = 15.83% · 静态回收期 = 6.24 年\n"
        "总装机：改造 87.24 GW（全额新建）vs 基线 92.38 GW（既有 17.8 + 最小补缺 74.6）",
        transform=ax.transAxes, fontsize=8, va="bottom",
        bbox=props,
    )
    _source_note(
        ax,
        "数据源: docs/demo/b2-legacy-baseline.md §4（记录 2026-08-07，"
        "scripts/b2_legacy_baseline_verify.py 实测）；\n"
        "口径: 投资 LP ×2（run_scenario_pipeline 规范装配），capex_CNY = 源+管径+储热；"
        "do-nothing 基线 13 区 + 既有源 17,811.1 MW"
        "（existing_first 既有保留下限，沉没零 CAPEX）；\n"
        "与 S10 旧数字（2026-08-06 场景状态）不可直接对比",
    )
    out = _DEFAULT_OUT / "b2-incremental-finance.png"
    fig.savefig(out, bbox_inches="tight", dpi=_DPI)
    plt.close(fig)
    return out


# ── 7/7 评价体系 L1–L6 结构图 ────────────────────────────────────────────────
def fig_evaluation_l1_l6() -> Path:
    levels = [
        ("L1 技术可行性", _C_REF,
         "投资/操作 LP status · 求解时间（投资 ≤20s、运行 ≤120s）· is_local_optimum 记录\n"
         "· Hardy-Cross 水力后验（红/绿）"),
        ("L2 经济性", _C_CLEAN,
         "objective 年化总成本 · 管径 CAPEX / 泵耗单列 · 未年化 CAPEX / 分年 OPEX\n"
         "· NPV / IRR / 回收期（新建全量 vs 改造增量）"),
        ("L3 环境性", _C_NEW,
         "总排放 tCO2（典型日 + 全季）· 排放强度 ≤0.20 tCO2/MWh\n"
         "· 可再生占比 ≥20% · 边际减排成本（ε-约束 Pareto，可选）"),
        ("L4 工程合理性", "#9467bd",
         "能流守恒残差 ≤1e-3 MWh · 输配效率 ≥90% · SOC 判据（触底/触顶/日循环/首末）\n"
         "· 管径分布多样性（档数/占比/变异系数）"),
        ("L5 动态运行质量", "#17becf",
         "舒适带命中率 ≥95%（≥80% 警告区）· 超限时长 · 最大偏差\n"
         "（/validate 闭环实测，900s 预算）"),
        ("L6 口径/聚合", "#e377c2",
         "K 聚合误差 ≤5%（参照最大 K）· 粒度敏感度（不同 zone 数 = 不同拓扑，注明）"),
    ]
    fig, ax = plt.subplots(figsize=(_FIG_WIDTH, 5.6), dpi=_DPI)
    ax.axis("off")
    n = len(levels)
    row_h = 0.86
    for i, (name, color, detail) in enumerate(levels):
        top = 1.0 - (i + 1) * row_h / n - 0.01
        y0 = top
        hgt = row_h / n
        ax.add_patch(
            Rectangle((0.01, y0), 0.16, hgt, transform=ax.transAxes,
                      facecolor=color, alpha=0.85, edgecolor="#333", lw=0.6)
        )
        ax.text(0.09, y0 + hgt / 2, name, transform=ax.transAxes, ha="center",
                va="center", fontsize=9.5, color="white", fontweight="bold")
        ax.add_patch(
            Rectangle((0.17, y0), 0.82, hgt, transform=ax.transAxes,
                      facecolor="none", edgecolor=color, lw=0.9)
        )
        ax.text(0.19, y0 + hgt / 2, detail, transform=ax.transAxes, va="center",
                ha="left", fontsize=8.2, color="#222")
    ax.text(
        0.5, 0.025,
        "判据契约：每条指标 = {value, criterion:{level, passed, reason}}，level ∈ "
        "pass（达标）/ warn（警告）/ record（记录）\n"
        "实测（virtual-small-001，2026-08-07 全新跑，K=12）："
        "87 条指标 = 29 达标 / 19 警告 / 39 记录",
        transform=ax.transAxes, ha="center", fontsize=7.8, color="#444",
    )
    ax.set_title("方案评价指标体系 L1–L6（分层判据框架）", fontsize=13, y=0.98)
    _source_note(
        ax,
        "数据源: docs/demo/plan-evaluation.md §1（记录 2026-08-07）；验收线为模块级常量"
        "（thermanexus/analysis/evaluation.py），文档化可覆盖；xian-001 为引用既有记录未重跑",
        y=-0.03,
    )
    out = _DEFAULT_OUT / "evaluation-l1-l6-framework.png"
    fig.savefig(out, bbox_inches="tight", dpi=_DPI)
    plt.close(fig)
    return out


# ── S2 出图管线（8 幅新图）────────────────────────────────────────────────────
# 数据契约：输入统一为 data/derived/{scenario_id}/ 下 R 系列实验 JSON 产物
# （R2 极寒日 / R4 典型日 / R5 负荷持续 / R6 SOC·Sankey·热力图 / R3 Pareto）。
# 产物缺失时抛 FileNotFoundError（含所需实验说明）；main() 捕获后警告跳过。
# 默认主结果场景为 xian-54-001（答辩第一张图所在城市），--scenario 可覆盖。

_DEFAULT_SCENARIO = "xian-54-001"
_FIG_SCENARIO = _DEFAULT_SCENARIO

# R1 三场景端到端（容量配置对比图口径）
_R1_SCENARIOS = ("xian-54-001", "jinan-small-city-001", "chengdu-new-build-001")

# 源类型配色（按类型关键字匹配，未知类型回退灰色）
_SRC_COLORS = {
    "coal": "#1f77b4", "chp": "#1f77b4",
    "gas": "#ff7f0e", "boiler": "#ff7f0e",
    "biomass": "#2ca02c",
    "electric": "#9467bd",
    "heat_pump": "#17becf",
    "absorption": "#e377c2",
    "solar": "#bcbd22",
    "storage": "#8c564b", "soc": "#8c564b",
}


def set_figure_scenario(scenario_id: str) -> None:
    """设置出图场景（main() ``--scenario`` 覆盖；默认 xian-54-001）。"""
    global _FIG_SCENARIO
    _FIG_SCENARIO = scenario_id


def _scenario_dir(scenario_id: str) -> Path:
    return _PROJECT_ROOT / "data" / "derived" / scenario_id


def _load_json(path: Path, what: str) -> Any:
    """读取 JSON 产物；缺文件抛 FileNotFoundError（what 说明所需实验）。"""
    if not path.exists():
        raise FileNotFoundError(f"缺少 {what}: {path}")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _required(d: dict[str, Any], key: str, fig_name: str, scenario_id: str) -> Any:
    """数据契约列守卫——缺失列抛 FileNotFoundError（与缺产物同容错路径）。"""
    if key not in d:
        raise FileNotFoundError(
            f"{scenario_id} 运行结果缺 {key!r} 列——{fig_name} 图所需；"
            f"请按数据契约补齐（见 load_operation_result docstring）"
        )
    return d[key]


def load_operation_result(scenario_id: str) -> dict[str, Any]:
    """读取全季逐时运行 LP 结果 JSON（R2/R6 实验产物）。

    Contract (``data/derived/{scenario_id}/operation_result.json``)::

        time          : list[str|int]   逐时时间戳/小时索引（长度 N）
        t_ambient     : list[float]     室外温度 [°C]
        supply_mwh    : {source: [float]}  逐时热源出力 [MWh/h]
        demand_mwh    : list[float]     逐时热负荷 [MWh/h]
        soc           : list[float]     储热 SOC（[0,1] 小数或 MWh）
        indoor_temp   : list[float] | {zone: [float]}  逐时室温 [°C]

    缺文件抛 FileNotFoundError（含所需产物说明）。
    """
    p = _scenario_dir(scenario_id) / "operation_result.json"
    return cast(dict[str, Any], _load_json(p, f"{scenario_id} 全季逐时运行结果（R2/R6 实验产物）"))


def load_investment_result(scenario_id: str) -> dict[str, Any]:
    """读取投资 LP 结果 JSON（``results/investment_{scenario_id}.json``，R1 产物）。

    Contract: ``capacities: {source: {zone: MW}}`` + objective/status 等。
    """
    p = _scenario_dir(scenario_id) / "results" / f"investment_{scenario_id}.json"
    return cast(
        dict[str, Any],
        _load_json(p, f"{scenario_id} 投资 LP 结果（R1 三场景端到端实验产物）"),
    )


def load_medoid_days(scenario_id: str) -> dict[str, Any]:
    """读取典型日 medoid 索引（``typical_days.json``，R4 实验产物）。

    Contract: ``medoid_indices: [d0, d1, ...]``——0 基日索引（k-medoids
    ``select_typical_days`` 返回值口径，第 d 天 = 逐时序列 [d*24, d*24+24)）。
    """
    p = _scenario_dir(scenario_id) / "typical_days.json"
    return cast(
        dict[str, Any],
        _load_json(p, f"{scenario_id} 典型日 medoid 索引（R4 典型日实验产物）"),
    )


def load_energy_flow(scenario_id: str) -> dict[str, Any]:
    """读取年聚合能流（``energy_flow.json``，R6 实验产物）。

    Contract::

        scenario_id      : str
        source_gwh       : {source: float}   年供热量 [GWh]
        demand_gwh       : float | {zone: float}  年热需求 [GWh]（生产者双形态；
                                                     消费端 _flow_total_gwh 聚合）
        storage_in_gwh   : float             储热年充入 [GWh]
        storage_out_gwh  : float             储热年放出 [GWh]
        network_loss_gwh : float             管网年损失 [GWh]
        zone_gwh         : {zone: float}     分区需求 [GWh]（可选）
    """
    p = _scenario_dir(scenario_id) / "energy_flow.json"
    return cast(dict[str, Any], _load_json(p, f"{scenario_id} 年聚合能流（R6 Sankey 实验产物）"))


def load_stress_duals(scenario_id: str) -> dict[str, Any]:
    """读取源-荷匹配对偶矩阵（``duals.json``，R6 实验产物）。

    Contract::

        scenario_id       : str
        zones             : [str]                    分区名（n_zones）
        times             : [str|int]                逐时标签（n_t）
        dual_cny_per_mwh  : [[float]]                n_zones × n_t
                           （需求平衡约束对偶 = 边际供热成本 [CNY/MWh]）
    """
    p = _scenario_dir(scenario_id) / "duals.json"
    return cast(
        dict[str, Any],
        _load_json(p, f"{scenario_id} LP 对偶输出（R6 源荷热力图实验产物）"),
    )


def load_pareto(scenario_id: str) -> list[dict[str, Any]]:
    """读取 Pareto 前沿（``pareto_front.json``，R3 实验产物）。

    Contract: list of ``{"cost": float, "emission": float, "status": str}``
    （cost 亿 CNY 口径或原始 CNY 均可——按量级自适应标注）。
    """
    p = _scenario_dir(scenario_id) / "pareto_front.json"
    return cast(
        list[dict[str, Any]],
        _load_json(p, f"{scenario_id} Pareto 前沿（R3 ε-约束 20 点实验产物）"),
    )


def _price_profile(scenario_id: str) -> list[float] | None:
    """场景 JSON 的逐时电价曲线（峰谷电价背景）；缺失返回 None（不画背景）。"""
    try:
        sc = _load_json(_scenario_dir(scenario_id) / "scenario.json", "场景定义")
    except FileNotFoundError:
        return None
    eco = sc.get("economic") or {}
    prof = eco.get("electricity_price_profile")
    if isinstance(prof, list) and prof and all(isinstance(v, (int, float)) for v in prof):
        return [float(v) for v in prof]
    return None


def _source_color(name: str) -> str:
    for key, color in _SRC_COLORS.items():
        if key in name:
            return color
    return _C_GREY


def _stacked_supply(
    ax: Any, supply: dict[str, list[float]], hours: list[int], total: list[float],
) -> None:
    """热源出力堆叠面积（supply 各源逐时序列 → 第 hours 小时的堆叠图）。"""
    base = [0.0] * len(hours)
    for src in sorted(supply):
        vals = [supply[src][h] for h in hours]
        ax.fill_between(
            range(len(hours)), base, [b + v for b, v in zip(base, vals, strict=True)],
            color=_source_color(src), alpha=0.85, lw=0.4, edgecolor="white",
            label=src,
        )
        base = [b + v for b, v in zip(base, vals, strict=True)]
    total[:] = base


def _coldest_window(t_ambient: Sequence[float], window: int = 72) -> int:
    """全季最冷连续 window 小时的起点索引（滑动窗口和最小）。"""
    if len(t_ambient) < window:
        raise FileNotFoundError(
            f"室外温度序列仅 {len(t_ambient)}h，不足 {window}h 窗口——"
            "极寒日图需要全季逐时运行结果（R2 实验产物）"
        )
    best, best_sum = 0, sum(t_ambient[:window])
    cur = best_sum
    for i in range(1, len(t_ambient) - window + 1):
        cur = cur - t_ambient[i - 1] + t_ambient[i + window - 1]
        if cur < best_sum:
            best, best_sum = i, cur
    return best


def _indoor_series(indoor_temp: Any, zones: list[str]) -> list[list[float]]:
    """室温列归一为逐区序列列表（list → 单区；{zone: [..]} → 每区一行）。"""
    if isinstance(indoor_temp, dict):
        return [indoor_temp[z] for z in zones if z in indoor_temp] or [indoor_temp]
    return [indoor_temp]


def _time_window_label(times: list[Any], start: int, hours: int) -> str:
    """窗口时间标注：ISO 时间戳 → 起止日期；整数小时 → 第 X–Y 小时。"""
    if times and isinstance(times[0], str) and len(times) > start + hours - 1:
        return f"{times[start][:10]} ~ {times[start + hours - 1][:10]}"
    return f"第 {start}–{start + hours - 1} 小时"


# ── 8/15 极寒日验证图（答辩第一张图） ────────────────────────────────────────
def fig_cold_snap() -> Path:
    """全季最冷连续 72h：热源出力堆叠 + SOC + 室温线（18/22°C 边界）。"""
    sid = _FIG_SCENARIO
    d = load_operation_result(sid)
    t_amb = _required(d, "t_ambient", "极寒日", sid)
    supply = _required(d, "supply_mwh", "极寒日", sid)
    times = d.get("time", [])
    start = _coldest_window(t_amb)
    hours = list(range(start, start + 72))
    if any(len(v) <= hours[-1] for v in supply.values()):
        raise FileNotFoundError(
            f"{sid} supply_mwh 列长度不足 72h 窗口——极寒日图需要全季逐时结果"
        )

    fig, axes = plt.subplots(1, 2, figsize=(_FIG_WIDTH, 4.8), dpi=_DPI,
                             gridspec_kw={"width_ratios": [2.6, 1]})
    ax = axes[0]
    total: list[float] = []
    _stacked_supply(ax, supply, hours, total)
    ax.set_ylabel("热源出力 [MWh/h]")
    ax.set_xlabel("窗口内小时 [h]")
    ax.set_title(f"(a) 最冷 72h 热源调度堆叠（{_time_window_label(times, start, 72)}）",
                 fontsize=10.5)
    ax.grid(alpha=0.25, lw=0.5)
    ax.legend(loc="upper left", fontsize=6.8, ncol=2)
    ax2 = ax.twinx()
    if "soc" in d and len(d["soc"]) > hours[-1]:
        ax2.plot(range(72), d["soc"][start:start + 72], color=_C_ACCENT, lw=1.3,
                 label="储热 SOC")
        ax2.set_ylabel("SOC [MWh]")
    # 室温 + 18/22°C 舒适带——第三轴向右偏移 60pt，避免与 SOC 量级互相压扁
    if "indoor_temp" in d:
        ax3 = ax.twinx()
        ax3.spines["right"].set_position(("outward", 60))
        indoor = _indoor_series(d["indoor_temp"], list(d.get("zones") or d.get("zone_ids") or []))
        n_in = len(indoor)
        for i, series in enumerate(indoor):
            ax3.plot(range(72), series[start:start + 72], lw=0.8,
                     color=_C_CLEAN if n_in == 1 else "#000", alpha=0.85,
                     label="室温" if i == 0 else None)
        ax3.axhline(18, color=_C_REF, ls="--", lw=0.9)
        ax3.axhline(22, color=_C_REF, ls="--", lw=0.9)
        ax3.fill_between([0, 71], 18, 22, color=_C_REF, alpha=0.06)
        ax3.set_ylim(14, 26)
        ax3.set_ylabel("室温 [°C]")
        ax3.text(71.4, 18.15, "18°C", fontsize=6.5, color=_C_REF, va="bottom")
        ax3.text(71.4, 21.85, "22°C", fontsize=6.5, color=_C_REF, va="top")
        if n_in == 1:
            inside = sum(18 <= v <= 22 for v in indoor[0][start:start + 72])
            over = sum(v > 22 for v in indoor[0][start:start + 72])
            ax.text(0.02, 0.97,
                    f"舒适带 [18,22]°C 命中 {inside}/72h · 过供热 {over}h",
                    transform=ax.transAxes, fontsize=7.5, va="top",
                    bbox={"boxstyle": "round", "facecolor": "#f7f7f7", "alpha": 0.95})
    else:
        ax2.text(0.02, 0.9, "室温列缺失（未画）", transform=ax.transAxes,
                 fontsize=7.5, color="#888")
    # 右：室外温度曲线
    ax = axes[1]
    ax.plot(range(72), t_amb[start:start + 72], color=_C_BASE, lw=1.2)
    ax.fill_between(range(72), t_amb[start:start + 72], min(t_amb[start:start + 72]),
                    color=_C_BASE, alpha=0.2)
    ax.set_title(f"(b) 室外温度（均值 {sum(t_amb[start:start + 72]) / 72:.1f}°C）",
                 fontsize=10.5)
    ax.set_xlabel("窗口内小时 [h]")
    ax.set_ylabel("室外温度 [°C]")
    ax.grid(alpha=0.25, lw=0.5)
    fig.suptitle(f"极寒日验证：全季最冷连续 72h（{sid}，叙事 §9 第三步口径）",
                 fontsize=12, y=0.99)
    _tight(fig, (0, 0.03, 1, 0.93))
    _fig_source_note(
        fig,
        f"数据源: data/derived/{sid}/operation_result.json（R2 全季运行 LP 产物）；"
        "口径: 最冷 72h 按室外温度滑动窗口和最小自动检测；室温带 [18,22]°C"
        "（舒适带边界）；验收: 极寒日全部覆盖、舒适度越限小时数≈0。",
    )
    out = _DEFAULT_OUT / "fig_cold_snap.png"
    fig.savefig(out, bbox_inches="tight", dpi=_DPI)
    plt.close(fig)
    return out


# ── 9/15 典型日调度堆叠 ──────────────────────────────────────────────────────
def fig_typical_days() -> Path:
    """k-medoids medoid 日 24h 堆叠 + 峰谷电价背景（3–4 张并排）。"""
    sid = _FIG_SCENARIO
    d = load_operation_result(sid)
    md = load_medoid_days(sid)
    idx = md.get("medoid_indices")
    if not idx:
        raise FileNotFoundError(
            f"{sid} typical_days.json 缺 medoid_indices 列——典型日图所需"
        )
    supply = _required(d, "supply_mwh", "典型日", sid)
    price = _price_profile(sid)
    days = idx[:4]
    cols = 4 if len(days) > 3 else len(days)
    fig, axes = plt.subplots(1, cols, figsize=(_FIG_WIDTH, 4.6), dpi=_DPI,
                             squeeze=False)
    for col, day in enumerate(days):
        ax = axes[0][col]
        h0, h1 = day * 24, day * 24 + 24
        if h1 > len(next(iter(supply.values()))):
            raise FileNotFoundError(
                f"{sid} supply_mwh 长度不足 medoid 日 {day}（需 ≥{h1}h）——"
                "典型日图需要全季逐时运行结果"
            )
        if price is not None and len(price) >= h1:
            day_price = price[h0:h1]
            lo, hi = min(day_price), max(day_price)
            thr_lo = lo + (hi - lo) / 3
            thr_hi = lo + (hi - lo) * 2 / 3
            for h, p in enumerate(day_price):
                if p >= thr_hi:
                    ax.axvspan(h - 0.5, h + 0.5, color=_C_ACCENT, alpha=0.10)
                elif p <= thr_lo:
                    ax.axvspan(h - 0.5, h + 0.5, color=_C_CLEAN, alpha=0.12)
        total: list[float] = []
        _stacked_supply(ax, supply, list(range(h0, h1)), total)
        ax.set_xlim(-0.5, 23.5)
        ax.set_xticks([0, 6, 12, 18, 23])
        ax.set_xlabel("小时 [h]")
        ax.set_ylabel("出力 [MWh/h]")
        ax.set_title(f"典型日 #{col + 1}（第 {day} 天）", fontsize=10)
        ax.grid(alpha=0.25, lw=0.5)
        if col == 0:
            ax.legend(loc="upper left", fontsize=6.2, ncol=2)
    if len(days) > 3:
        axes[0][3].legend(loc="upper left", fontsize=6.2, ncol=2)
    fig.suptitle(f"典型日调度堆叠——k-medoids medoid 日（{sid}，K={len(idx)}；"
                 f"底色=峰谷电价）", fontsize=12, y=0.99)
    _tight(fig, (0, 0.03, 1, 0.93))
    _fig_source_note(
        fig,
        f"数据源: data/derived/{sid}/typical_days.json（medoid 索引，R4 产物）+ "
        f"operation_result.json（逐时出力）；口径: 绿色底=谷段、红色底=峰段"
        "（场景 electricity_price_profile 分位）；储热/基荷分工见 §5.3。",
    )
    out = _DEFAULT_OUT / "fig_typical_days.png"
    fig.savefig(out, bbox_inches="tight", dpi=_DPI)
    plt.close(fig)
    return out


# ── 10/15 负荷持续曲线 ───────────────────────────────────────────────────────
def fig_load_duration() -> Path:
    """逐时负荷降序 + 峰值容量/基荷/储热削峰标注（叙事 §9 第一步口径）。"""
    sid = _FIG_SCENARIO
    d = load_operation_result(sid)
    demand = _required(d, "demand_mwh", "负荷持续", sid)
    if len(demand) < 24:
        raise FileNotFoundError(
            f"{sid} demand_mwh 仅 {len(demand)}h——负荷持续图需要全季逐时负荷"
        )
    n = len(demand)
    xs = list(range(n))
    ys = sorted((float(v) for v in demand), reverse=True)
    fig, ax = plt.subplots(figsize=(_FIG_WIDTH, 4.6), dpi=_DPI)
    ax.fill_between(xs, ys, color=_C_REF, alpha=0.75, lw=0)
    ax.plot(xs, ys, color=_C_REF, lw=1.4)
    peak = max(ys)
    ax.axhline(peak, color=_C_ACCENT, ls="--", lw=0.9)
    ax.text(n * 0.02, peak * 1.02, f"峰值 {peak:.0f} MWh/h", fontsize=8,
            color=_C_ACCENT)
    # 尖峰小时占比标注（叙事: 峰值小时占比极低 = 传统设计冗余所在）
    top_pct = sum(1 for v in ys if v >= 0.95 * peak) / n * 100
    ax.annotate(
        f"峰值小时占比 {top_pct:.2f}%（传统峰值设计法冗余所在）",
        xy=(int(n * top_pct / 100), peak * 0.99), xytext=(n * 0.45, peak * 0.9),
        fontsize=8, arrowprops={"arrowstyle": "->", "lw": 0.8, "color": "#333"},
    )
    # 容量标注（best-effort：investment 结果未生成则注记缺失，不阻塞主曲线）
    cap_note = "容量标注缺失（investment 结果未生成）"
    try:
        inv = load_investment_result(sid)
        caps = inv.get("capacities") or {}
        installed = sum(sum(z.values()) for z in caps.values())
        ax.axhline(installed, color=_C_CLEAN, ls="--", lw=0.9)
        ax.text(n * 0.02, installed * 1.02, f"装机 {installed:.0f} MW",
                fontsize=8, color=_C_CLEAN)
        cap_note = f"装机容量 {installed:.0f} MW（investment 结果）"
    except FileNotFoundError:
        pass
    ax.set_xlabel(f"降序小时索引（全季 {n:,}h）")
    ax.set_ylabel("负荷 [MWh/h]")
    ax.set_ylim(0, peak * 1.15)
    ax.set_title(f"负荷持续曲线——{sid}（逐时负荷降序，{cap_note}）", fontsize=11.5)
    ax.grid(alpha=0.25, lw=0.5)
    _source_note(
        ax,
        f"数据源: data/derived/{sid}/operation_result.json 的 demand_mwh（R5 产物）；"
        "口径: 降序重排不丢时序信息；储热削峰效果 = 装机线与峰值线的差"
        "（需 investment + storage 结果齐备后标注）。",
    )
    out = _DEFAULT_OUT / "fig_load_duration.png"
    fig.savefig(out, bbox_inches="tight", dpi=_DPI)
    plt.close(fig)
    return out


# ── 11/15 三场景容量配置对比 ─────────────────────────────────────────────────
def fig_capacity_compare() -> Path:
    """三场景（R1）容量配置对比柱状图：分源堆叠 + 总装机标注。"""
    missing = [
        _scenario_dir(s) / "results" / f"investment_{s}.json"
        for s in _R1_SCENARIOS
        if not (_scenario_dir(s) / "results" / f"investment_{s}.json").exists()
    ]
    if missing:
        raise FileNotFoundError(
            "三场景容量对比需要 R1 端到端 investment 结果，缺少: "
            + "; ".join(str(p) for p in missing)
        )
    fig, ax = plt.subplots(figsize=(_FIG_WIDTH, 4.8), dpi=_DPI)
    x = range(len(_R1_SCENARIOS))
    bottoms = [0.0] * len(_R1_SCENARIOS)
    src_totals: dict[str, list[float]] = {}
    order: list[str] = []
    for i, s in enumerate(_R1_SCENARIOS):
        inv = load_investment_result(s)
        caps = inv.get("capacities")
        if not caps:
            raise FileNotFoundError(f"{s} investment 结果缺 capacities 列")
        for src, zones in caps.items():
            if src not in src_totals:
                src_totals[src] = [0.0] * len(_R1_SCENARIOS)
                order.append(src)
            src_totals[src][i] = float(sum(zones.values()))
    for src in order:
        ax.bar(list(x), src_totals[src], bottom=bottoms, width=0.5,
               color=_source_color(src), label=src, lw=0.4, edgecolor="white")
        bottoms = [b + v for b, v in zip(bottoms, src_totals[src], strict=True)]
    for i, tot in enumerate(bottoms):
        ax.text(i, tot + max(bottoms) * 0.02, f"{tot:,.0f} MW", ha="center",
                fontsize=8.5)
    ax.set_xticks(list(x))
    ax.set_xticklabels(_R1_SCENARIOS, fontsize=8.5)
    ax.set_ylabel("装机容量 [MW]")
    ax.set_title("三场景容量配置对比（R1 端到端投资 LP）", fontsize=12)
    ax.grid(axis="y", alpha=0.25, lw=0.5)
    ax.legend(fontsize=7.5, loc="upper left", ncol=2)
    _source_note(
        ax,
        "数据源: data/derived/{sid}/results/investment_{sid}.json（R1 三场景端到端）；"
        "口径: capacities 按源类型跨分区求和；总装机标注=堆叠顶；"
        "与叙事 §6 场景验证容量配置口径一致。",
        y=-0.17,
    )
    out = _DEFAULT_OUT / "fig_capacity_compare.png"
    fig.savefig(out, bbox_inches="tight", dpi=_DPI)
    plt.close(fig)
    return out


# ── 12/15 SOC 全季时序 + 舒适度分布 ──────────────────────────────────────────
def fig_soc_comfort() -> Path:
    """SOC 全季时序（[10,90]% 判据带）+ 室温分布直方图（[18,22]°C 带）。"""
    sid = _FIG_SCENARIO
    d = load_operation_result(sid)
    soc = _required(d, "soc", "SOC/舒适度", sid)
    indoor = d.get("indoor_temp")
    fig, axes = plt.subplots(1, 2, figsize=(_FIG_WIDTH, 4.6), dpi=_DPI)
    ax = axes[0]
    ax.plot(range(len(soc)), soc, color=_C_REF, lw=0.7)
    if soc and max(soc) <= 1.5:  # 小数口径 → [10,90]% 判据带（R6 验收）
        ax.axhline(0.9, color=_C_ACCENT, ls="--", lw=0.9)
        ax.axhline(0.1, color=_C_ACCENT, ls="--", lw=0.9)
        ax.fill_between([0, len(soc) - 1], 0.1, 0.9, color=_C_ACCENT, alpha=0.05)
        ax.text(0.01, 0.92, "90% 上限", fontsize=7, color=_C_ACCENT)
        ax.text(0.01, 0.08, "10% 下限", fontsize=7, color=_C_ACCENT)
    else:
        ax.text(0.98, 0.95, "SOC 为 MWh 口径（无 10–90% 判据带）", fontsize=7,
                ha="right", transform=ax.transAxes, color="#666")
    ax.set_xlabel("全季小时 [h]")
    ax.set_ylabel("SOC" + (" [-]" if soc and max(soc) <= 1.5 else " [MWh]"))
    ax.set_title("(a) 储热 SOC 全季时序", fontsize=10.5)
    ax.grid(alpha=0.25, lw=0.5)
    ax = axes[1]
    if indoor is None:
        ax.text(0.5, 0.5, "室温列缺失（indoor_temp 未生成）", ha="center",
                va="center", fontsize=9, color="#888")
        ax.set_title("(b) 舒适度分布", fontsize=10.5)
    else:
        series = _indoor_series(indoor, list(d.get("zones") or d.get("zone_ids") or []))
        flat = [v for s in series for v in s]
        ax.hist(flat, bins=40, color=_C_CLEAN, alpha=0.8)
        ax.axvline(18, color=_C_ACCENT, ls="--", lw=0.9)
        ax.axvline(22, color=_C_ACCENT, ls="--", lw=0.9)
        inside = sum(18 <= v <= 22 for v in flat) / len(flat) * 100
        ax.text(0.02, 0.97, f"[18,22]°C 命中率 {inside:.1f}%",
                transform=ax.transAxes, fontsize=8, va="top",
                bbox={"boxstyle": "round", "facecolor": "#f7f7f7", "alpha": 0.95})
        ax.set_xlabel("室温 [°C]")
        ax.set_ylabel("小时数 [h]")
        ax.set_title("(b) 舒适度分布（带 [18,22]°C）", fontsize=10.5)
    fig.suptitle(f"SOC 全季时序 + 舒适度分布（{sid}，R6 运行质量口径）",
                 fontsize=12, y=0.99)
    _tight(fig, (0, 0.03, 1, 0.93))
    _fig_source_note(
        fig,
        f"数据源: data/derived/{sid}/operation_result.json（R6 产物）；"
        "口径: SOC 判据带 [10,90]%（小数口径时）；舒适带 [18,22]°C；"
        "验收: SOC 全程 [10,90]%、舒适度合规 >99%（叙事 §9.5）。",
    )
    out = _DEFAULT_OUT / "fig_soc_comfort.png"
    fig.savefig(out, bbox_inches="tight", dpi=_DPI)
    plt.close(fig)
    return out


# ── 13/15 年聚合能流 Sankey ──────────────────────────────────────────────────
def _flow_total_gwh(v: Any) -> float:
    """energy_flow 顶层量 → 合计 GWh：标量直接取，{节点: GWh} 字典求和。

    S2 契约文档为标量 demand_gwh + 可选 zone_gwh，但 run_r1_end_to_end
    生产者把分区明细直接写入 demand_gwh（{zone: GWh}）——消费端容忍两种
    形态（回归：batch 4 出图作业 fig_sankey 对虚拟档炸 TypeError）。
    """
    if isinstance(v, dict):
        return sum(float(x) for x in v.values())
    return float(v or 0.0)


def fig_sankey() -> Path:
    """年聚合能流 Sankey：源 → 热网 → 建筑/储热/损失（matplotlib 原生）。"""
    sid = _FIG_SCENARIO
    ef = load_energy_flow(sid)
    src = ef.get("source_gwh") or {}
    demand = _flow_total_gwh(ef.get("demand_gwh", 0.0))
    s_in = _flow_total_gwh(ef.get("storage_in_gwh", 0.0))
    s_out = _flow_total_gwh(ef.get("storage_out_gwh", 0.0))
    loss = _flow_total_gwh(ef.get("network_loss_gwh", 0.0))
    if not src or demand <= 0:
        raise FileNotFoundError(
            f"{sid} energy_flow.json 缺 source_gwh/demand_gwh——Sankey 图所需"
        )
    fig, ax = plt.subplots(figsize=(_FIG_WIDTH, 5.6), dpi=_DPI)
    ax.axis("off")
    names = list(src)
    flows_in = [float(src[n]) for n in names]
    trunk = sum(flows_in)
    s_scale = 0.22 / max(flows_in + [trunk, demand, s_in, s_out, loss])
    sankey = Sankey(ax=ax, scale=s_scale, offset=0.12, head_angle=120,
                    shoulder=0.02)
    # ① 源 → 热网（8 路进）
    sankey.add(
        flows=flows_in + [-trunk],
        labels=names + ["热网"],
        orientations=[0] * len(flows_in) + [0],
    )
    # ② 热网 → 建筑/储热充/损失
    sankey.add(
        flows=[trunk, -demand, -s_in, -loss],
        labels=["热网", f"建筑用热 {demand:.0f} GWh",
                f"储热充能 {s_in:.0f}", f"管网损失 {loss:.0f}"],
        orientations=[0, 0, -1, 1],
        prior=0, connect=(len(flows_in), 0),
    )
    # ③ 储热放能 → 建筑（储热循环闭合；无放能时省略）
    if s_out > 0:
        sankey.add(
            flows=[demand, s_out, -(demand + s_out)],
            labels=["热网直供", f"储热放能 {s_out:.0f} GWh", "建筑总需求"],
            orientations=[0, -1, 0],
            prior=1, connect=(1, 0),
        )
    residual = trunk - (demand + loss + s_in - s_out)
    ax.set_title(f"年聚合能流 Sankey——{sid}（单位 GWh/年；守恒残差 {residual:+.1f} GWh）",
                 fontsize=12)
    _source_note(
        ax,
        f"数据源: data/derived/{sid}/energy_flow.json（R6 实验产物）；"
        "口径: 源→热网→建筑三级能流 + 储热充/放循环 + 管网损失；"
        "能流守恒残差 = 源总供 −（需求 + 损失 + 充 − 放），应 ≈0。",
        y=-0.03,
    )
    out = _DEFAULT_OUT / "fig_sankey.png"
    fig.savefig(out, bbox_inches="tight", dpi=_DPI)
    plt.close(fig)
    return out


# ── 14/15 源-荷匹配热力图（LP 对偶） ─────────────────────────────────────────
def fig_stress_heatmap() -> Path:
    """zone × 时刻 热力图：色阶 = 需求平衡对偶（边际供热成本 [CNY/MWh]）。"""
    sid = _FIG_SCENARIO
    du = load_stress_duals(sid)
    zones = du.get("zones") or []
    times = du.get("times") or []
    mat = du.get("dual_cny_per_mwh")
    if not mat or not zones or not times or len(mat) != len(zones):
        raise FileNotFoundError(
            f"{sid} duals.json 缺 zones/times/dual_cny_per_mwh（n_zones 对齐）——"
            "源荷热力图所需"
        )
    fig, ax = plt.subplots(figsize=(_FIG_WIDTH, 4.8), dpi=_DPI)
    im = ax.imshow(mat, aspect="auto", cmap="RdYlBu_r",
                   interpolation="nearest")
    n_t = len(times)
    ticks = list(range(0, n_t, max(1, n_t // 10)))
    ax.set_xticks(ticks)
    ax.set_xticklabels([str(times[i])[:10] for i in ticks], rotation=30,
                       fontsize=6.5, ha="right")
    ax.set_yticks(range(len(zones)))
    ax.set_yticklabels(zones, fontsize=7)
    ax.set_xlabel("时刻（全季）")
    ax.set_ylabel("分区")
    flat = [v for row in mat for v in row]
    if flat:
        zi, ti = max((i, j) for i, row in enumerate(mat)
                     for j, v in enumerate(row)
                     if v == max(flat))
        ax.annotate(
            f"高应力区 {max(flat):.0f} CNY/MWh\n({zones[zi]}, {times[ti] if times else ti})",
            xy=(ti, zi), xytext=(max(0, ti - n_t * 0.12), zi + 0.5),
            fontsize=7.5, color="#333",
            arrowprops={"arrowstyle": "->", "lw": 0.8, "color": "#333"},
        )
    cb = fig.colorbar(im, ax=ax, shrink=0.85)
    cb.set_label("边际供热成本（需求平衡对偶）[CNY/MWh]", fontsize=8.5)
    ax.set_title(f"源-荷匹配热力图——{sid}（LP 对偶，R6 产物）", fontsize=12)
    _source_note(
        ax,
        f"数据源: data/derived/{sid}/duals.json（R6 实验产物）；"
        "口径: 需求平衡约束对偶值 = 该区该时刻多供 1 MWh 的边际成本；"
        "高应力区应与极寒日窗口一致（叙事 §9 交叉印证）。",
        y=-0.17,
    )
    out = _DEFAULT_OUT / "fig_stress_heatmap.png"
    fig.savefig(out, bbox_inches="tight", dpi=_DPI)
    plt.close(fig)
    return out


# ── 15/15 Pareto 前沿 + 膝点 + MAC 曲线 ──────────────────────────────────────
def _knee_index(pts: list[tuple[float, float]]) -> int:
    """膝点索引：到首尾连线的最大垂直距离点（≥3 点；否则返回中点）。"""
    n = len(pts)
    if n < 3:
        return n // 2
    (e0, c0), (en, cn) = pts[0], pts[-1]
    denom = ((en - e0) ** 2 + (cn - c0) ** 2) ** 0.5
    if denom == 0:
        return n // 2
    dists = [
        abs((en - e0) * (c0 - c) - (e0 - e) * (cn - c0)) / denom
        for e, c in pts
    ]
    return int(max(range(1, n - 1), key=lambda i: dists[i]))


def _pareto_mac(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """相邻 ε 步 MAC 有限差分：中点 emission 处 MAC = |Δcost| / Δemission。

    pts 按 emission 升序；分母取相邻点 emission 差（升序下恒正，避免被
    clamp 成 1e-9 产生 1e16 量级伪值）。分子取绝对值——cost 随减排上升
    或随 emission 上升两种数据形态均给出正 MAC（CNY/tCO2）。
    """
    return [
        (
            (pts[i + 1][0] + pts[i][0]) / 2,
            abs(pts[i + 1][1] - pts[i][1]) / max(pts[i + 1][0] - pts[i][0], 1e-9),
        )
        for i in range(len(pts) - 1)
    ]


def fig_pareto_mac() -> Path:
    """Pareto 前沿（成本-排放）+ 膝点标注 + MAC 曲线（20 ε 点口径）。"""
    sid = _FIG_SCENARIO
    raw = load_pareto(sid)
    pts = sorted(
        [
            (float(p["emission"]), float(p["cost"]))
            for p in raw
            if p.get("status") in ("ok", "optimal")
        ],
        key=lambda t: t[0],
    )
    if len(pts) < 2:
        raise FileNotFoundError(
            f"{sid} pareto_front.json 可行点不足 2 个（{len(pts)}）——Pareto/MAC 图所需"
        )
    # 量级自适应：cost ≥ 1e8 视为原始 CNY → 亿
    scale_c = 1e8 if max(c for _, c in pts) >= 1e8 else 1.0
    unit = "亿元/年" if scale_c == 1e8 else "CNY/年"
    fig, axes = plt.subplots(1, 2, figsize=(_FIG_WIDTH, 4.6), dpi=_DPI)
    ax = axes[0]
    xs = [e for e, _ in pts]
    ys = [c / scale_c for _, c in pts]
    ax.plot(xs, ys, marker="o", ms=5, lw=1.4, color=_C_REF,
            label=f"{len(pts)} 个 ε 点（可行）")
    ax.scatter(xs, ys, s=30, color=_C_ACCENT, zorder=3)
    knee = _knee_index(pts)
    ax.annotate(
        f"膝点\n({xs[knee]:,.0f} tCO2 / {ys[knee]:,.1f} {unit})",
        xy=(xs[knee], ys[knee]), xytext=(0.45, 0.82), textcoords="axes fraction",
        fontsize=8, arrowprops={"arrowstyle": "->", "lw": 0.8, "color": "#333"},
    )
    ax.set_xlabel("排放 [tCO2]")
    ax.set_ylabel(f"年化成本 [{unit}]")
    ax.set_title(f"(a) 成本-排放 Pareto 前沿（{sid}）", fontsize=10.5)
    ax.grid(alpha=0.25, lw=0.5)
    ax.legend(fontsize=7.5)
    ax = axes[1]
    mac = _pareto_mac(pts)
    em = [m[0] for m in mac]
    mc = [m[1] for m in mac]
    ax.plot(em, mc, marker="s", ms=4, lw=1.4, color=_C_CLEAN)
    ax.fill_between(em, mc, 0, alpha=0.15, color=_C_CLEAN)
    ax.axhline(0, color="#333", lw=0.8)
    ax.set_xlabel("排放 [tCO2]（相邻 ε 步中点）")
    ax.set_ylabel("边际减排成本 MAC [CNY/tCO2]")
    ax.set_title("(b) MAC 曲线（相邻点 Δcost/Δemission）", fontsize=10.5)
    ax.grid(alpha=0.25, lw=0.5)
    fig.suptitle(f"Pareto 前沿 + 膝点 + MAC——{sid}（R3 ε-约束 {len(pts)} 点）",
                 fontsize=12, y=0.99)
    _tight(fig, (0, 0.03, 1, 0.93))
    _fig_source_note(
        fig,
        f"数据源: data/derived/{sid}/pareto_front.json（R3 ε-约束 20 点实验产物）；"
        "口径: 前沿单调凸（成本随减排上升）；膝点=到首尾连线最大垂直距离；"
        "MAC 由相邻 ε 步有限差分（Δcost/Δ减排量），与影子价格一致性见 §4。",
    )
    out = _DEFAULT_OUT / "fig_pareto_mac.png"
    fig.savefig(out, bbox_inches="tight", dpi=_DPI)
    plt.close(fig)
    return out


# ── main ─────────────────────────────────────────────────────────────────────
_FIGURES: dict[str, Any] = {
    "s9-pareto-frontier": fig_s9_pareto,
    "s9-enumeration-funnel": fig_s9_funnel,
    "s10-sensitivity-npv": fig_s10_sensitivity,
    "s5-comfort-band-progression": fig_s5_comfort,
    "s8-scenario-overview": fig_s8_scenarios,
    "b2-incremental-finance": fig_b2_finance,
    "evaluation-l1-l6-framework": fig_evaluation_l1_l6,
}

# S2 出图注册表（8 幅新图）——main() --only 过滤入口，测试断言其键集合
FIGURE_REGISTRY: dict[str, Any] = {
    "fig_cold_snap": fig_cold_snap,
    "fig_typical_days": fig_typical_days,
    "fig_load_duration": fig_load_duration,
    "fig_capacity_compare": fig_capacity_compare,
    "fig_soc_comfort": fig_soc_comfort,
    "fig_sankey": fig_sankey,
    "fig_stress_heatmap": fig_stress_heatmap,
    "fig_pareto_mac": fig_pareto_mac,
}

_ALL_FIGURES: dict[str, Any] = {**_FIGURES, **FIGURE_REGISTRY}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=_DEFAULT_OUT, help="输出目录")
    parser.add_argument("--only", nargs="*", default=None,
                        help=f"只生成指定图（可选: {', '.join(_ALL_FIGURES)}）")
    parser.add_argument("--scenario", default=None,
                        help=f"S2 出图场景覆盖（默认 {_DEFAULT_SCENARIO}）")
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    _setup_font()
    if args.scenario:
        set_figure_scenario(args.scenario)
    targets = args.only or list(_ALL_FIGURES)
    for name in targets:
        if name not in _ALL_FIGURES:
            print(f"unknown figure: {name}")
            return 2
        try:
            out = _ALL_FIGURES[name]()
        except FileNotFoundError as exc:
            # 实验产物未生成（R1–R6 未跑）——警告跳过，不崩
            print(f"SKIP {name}: 数据未就绪 —— {exc}")
            continue
        # --out-dir 指向别处时 copy 一份到目标目录（不用 move——move 会把
        # docs/deliverables/figures/ 下已提交的 PNG 删走；默认目录保留正本）
        if args.out_dir.resolve() != _DEFAULT_OUT.resolve():
            copied = args.out_dir / out.name
            shutil.copy2(out, copied)
            out = copied
        print(f"✓ {name} → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
