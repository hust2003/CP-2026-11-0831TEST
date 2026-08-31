"""S4 T2 — SLURM 标定结果汇总：JSON 收集 → 权衡曲线 + 可解释报告。

spec v2 §3.1/§3.3 输出：权衡曲线（时间 vs zone 数，每 K 一条；目标值
粒度敏感度；管径分布一致性）+ 目标可解释报告（docs/demo/，非 gitignored
位置）+ 推荐配置 (zone, K) 对 + 答辩 Q&A 素材。

**聚合误差口径（spec v2 §3.1 (a)/(b)）**：

- (a) 需求聚合误差——K 维度复用 ``forge/diagnostics.py::
  audit_aggregation_error`` 先例：同场景同拓扑下，参照 = 最大 K（K=9），
  最小 K 目标偏差 <2% 即推荐（与先例"recommended_k"语义一致）；zone 维度
  补充口径：同一 building 集（compose 同 GBA 同 seed）在 13-zone 与
  100-zone 两个分区下的需求分组剖面对比（需求 ∝ floor_area 一阶近似，
  报告注明口径）。
- (b) 目标值随粒度漂移单列为"粒度敏感度"（LP 目标差不是聚合误差——
  不同 zone 数 = 不同网络拓扑）。

用法::

    # 汇总全部网格 JSON（默认 data/derived/s4_calibration）→ docs/demo/
    uv run python scripts/s1_calibration_summary.py

    # 指定落点（测试/预览）
    uv run python scripts/s1_calibration_summary.py --cells-dir /tmp/x --out-dir /tmp/out
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# ``scripts/`` is not a package — make the project root importable.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# xian 目标值参照链（口径：IPM、含管网 CAPEX、投资 LP K=12）：
# - S1 基线（C14 修复前旧值）：35.5s；重构后口径 341.8s / 436.4 亿
# - S2 T3 IPM 实测（实施前更新）：248s / 428.61 亿 ← 主参照
#
# 注（2026-08 S4 spec 审查）：428.61 亿为 S2 T3 记录值；审查者独立 fresh
# 重解约 427.4 亿（偏差 0.28%）。K 聚合误差结论对 ±0.3% 参照漂移不敏感
# （相对偏差比较），故保留原记录数字不改。
_XIAN_REFERENCE_YI = 428.61

# zone 维度聚合误差的 building 级数据（compose 输出，同 GBA 同 seed
# 同源）；cap_100 目录由 scripts/s4_prepare_cap_scenarios.py 产出。
_XIAN_13_NPZ = Path("data/composed/city/西安/西安.npz")
_XIAN_100_NPZ = Path("data/composed/city/cap_100/西安.npz")


# ---------------------------------------------------------------------------
# 汇总表
# ---------------------------------------------------------------------------


def load_cells(cells_dir: Path) -> list[dict[str, Any]]:
    """读全部网格 JSON（忽略损坏文件与非格文件，如 cap_scenarios.json）。"""
    rows: list[dict[str, Any]] = []
    for path in sorted(cells_dir.glob("*.json")):
        if path.name == "cap_scenarios.json":
            continue
        try:
            rows.append(json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            continue
    return rows


def summarize(cells_dir: Path) -> list[dict[str, Any]]:
    """网格 JSON → 汇总表行（spec §3.1 每格输出列）。"""
    rows: list[dict[str, Any]] = []
    for cell in load_cells(cells_dir):
        invest = cell.get("invest") or {}
        operation = cell.get("operation") or {}
        hc = cell.get("hardy_cross") or {}
        rows.append({
            "cell": cell.get("cell"),
            "scenario_id": cell.get("scenario_id"),
            "zone": cell.get("zone_actual"),
            "k": cell.get("n_typical_days"),
            "invest_s": (cell.get("stage_times_s") or {}).get("invest"),
            "operation_s": (cell.get("stage_times_s") or {}).get("operation"),
            "mpc_s": (cell.get("stage_times_s") or {}).get("mpc"),
            "invest_status": invest.get("status"),
            "objective": invest.get("objective"),
            "pipe_capex_cny": invest.get("pipe_capex_cny"),
            "pump_cost_cny": invest.get("pump_cost_cny"),
            "m": invest.get("n_pipes_m"),
            "dn_distribution": invest.get("dn_distribution"),
            "operation_status": operation.get("status"),
            "hc_green": hc.get("is_feasible"),
            "notes": cell.get("notes") or [],
        })
    return rows


# ---------------------------------------------------------------------------
# 聚合误差（spec v2 §3.1 口径）
# ---------------------------------------------------------------------------


def k_aggregation_error(
    objectives_by_label: dict[str, float],
    recommended: bool = False,
) -> dict[str, float] | int:
    """K 维度需求聚合误差（audit_aggregation_error 先例口径）。

    label 形如 ``{scenario}-k{K}``；参照 = 同场景最大 K（最细），
    deviation = (cost_K − cost_ref) / cost_ref × 100。

    ``recommended=True`` → 返回推荐 K：偏差 <2% 的最小 K（先例语义）；
    无满足者返回参照 K。
    """
    if not objectives_by_label:
        return {} if not recommended else -1
    k_max = max(int(label.rsplit("-k", 1)[1]) for label in objectives_by_label)
    ref_label = next(
        lbl for lbl in objectives_by_label if lbl.endswith(f"-k{k_max}")
    )
    ref = objectives_by_label[ref_label]
    deviations: dict[str, float] = {}
    for label, cost in objectives_by_label.items():
        k = int(label.rsplit("-k", 1)[1])
        dev = 0.0 if ref == 0.0 else (cost - ref) / ref * 100.0
        deviations[label] = round(dev, 2)
        if recommended and k < k_max and abs(dev) < 2.0:
            return k
    return k_max if recommended else deviations


def zone_demand_aggregation_error(
    zone_13: list[int],
    zone_100: list[int],
    floor_area: list[float],
) -> dict[str, Any]:
    """zone 维度需求聚合误差：100-zone 需求聚合到 13-zone 分组对比剖面。

    同一 building 集（行对齐）：(1) 按 13-zone 分区分组求和 → 原生剖面；
    (2) 按 100-zone 分区分组求和 → 再按 building 归属归并到 13-zone 分组
    （"100-zone 需求聚合到 13-zone 分组"）；(3) 组级相对误差 + 均值。
    需求 ∝ floor_area（一阶近似，报告注明口径）。

    Returns
    -------
    dict
        ``n_groups`` / ``group_relative_error_pct``（按组 id 升序）/
        ``mean_relative_error_pct`` / ``n_buildings``。
    """
    if len(zone_13) != len(zone_100) or len(zone_13) != len(floor_area):
        raise ValueError("building 集不一致：分区行数必须对齐")
    from collections import defaultdict

    # 100-zone 组级需求（组内 Σ floor_area）——聚合到 13-zone 分组时
    # 只有组级信息（组内 building 的 13-zone 归属已不可再拆），按组内
    # building 面积众数归属映射（跨 13-zone 边界的组产生真实错配）。
    group_demand: dict[int, float] = defaultdict(float)
    votes: dict[int, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    for z13, z100, a in zip(zone_13, zone_100, floor_area, strict=True):
        group_demand[z100] += a
        votes[z100][z13] += a
    majority = {
        z100: max(v.items(), key=lambda kv: kv[1])[0]
        for z100, v in votes.items()
    }
    aggregated: dict[int, float] = defaultdict(float)
    for z100, demand in group_demand.items():
        aggregated[majority[z100]] += demand

    groups = sorted(set(zone_13))
    native: dict[int, float] = dict.fromkeys(groups, 0.0)
    for z, a in zip(zone_13, floor_area, strict=True):
        native[z] += a
    rel: list[float] = []
    for g in groups:
        n = native[g]
        rel.append(0.0 if n == 0.0 else abs(aggregated[g] - n) / n * 100.0)
    return {
        "n_groups": len(groups),
        "n_buildings": len(zone_13),
        "group_relative_error_pct": [round(r, 2) for r in rel],
        "mean_relative_error_pct": round(sum(rel) / len(rel), 2) if rel else 0.0,
    }


def zone_aggregation_from_npz(
    npz_13: Path,
    npz_100: Path,
) -> dict[str, Any] | None:
    """从 compose npz 计算 zone 维度聚合误差（数据缺失/行数不一致 → None）。"""
    import numpy as np

    if not npz_13.exists() or not npz_100.exists():
        return None
    d13 = np.load(npz_13)
    d100 = np.load(npz_100)
    z13 = d13["zone_id"].tolist()
    z100 = d100["zone_id"].tolist()
    area = d13["floor_area"].tolist()
    if len(z13) != len(z100):
        return {
            "note": f"building 集行数不一致 {len(z13)} vs {len(z100)} —— 跳过",
            "n_groups": None,
            "group_relative_error_pct": None,
            "mean_relative_error_pct": None,
            "n_buildings": len(z13),
        }
    report = zone_demand_aggregation_error(z13, z100, area)
    report["note"] = "需求 ∝ floor_area（一阶近似）"
    return report


# ---------------------------------------------------------------------------
# 权衡曲线（matplotlib，Agg backend）
# ---------------------------------------------------------------------------


def _plot_tradeoff_curves(rows: list[dict[str, Any]], out_dir: Path) -> list[Path]:
    """时间 vs zone（每 K 一条，投资+操作）→ png；粒度敏感度 → png。"""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    # CJK 字体回退链（图标题/轴标签含中文）。本机系统字体
    # （fc-list :lang=zh）含 Noto Sans CJK SC / Microsoft YaHei；
    # 缺 CJK 字体时 matplotlib 默认 DejaVu Sans 无中文字形 →
    # 渲染豆腐块 + Glyph 警告。回退链兜底到 DejaVu Sans 保证不崩。
    matplotlib.rcParams["font.family"] = [
        "Noto Sans CJK SC",
        "WenQuanYi Zen Hei",
        "Microsoft YaHei",
        "DejaVu Sans",
    ]
    matplotlib.rcParams["axes.unicode_minus"] = False

    # 场景的"区域档"（spec 网格 zone 档：13/54/100；virtual-small 单独）
    by_k: dict[int, list[tuple[int, float]]] = {}
    for row in rows:
        k = row["k"]
        if row["invest_s"] is None:
            continue
        by_k.setdefault(k, []).append((row["zone"], float(row["invest_s"])))

    paths: list[Path] = []

    fig, ax = plt.subplots(figsize=(7, 5))
    for k in sorted(by_k):
        pts = sorted(by_k[k])
        ax.plot(
            [p[0] for p in pts], [p[1] for p in pts],
            marker="o", label=f"K={k}",
        )
    ax.set_xlabel("zone 数（粒度）")
    ax.set_ylabel("投资 LP 求解时间 [s]")
    ax.set_title("S4 标定：求解时间 vs 粒度（每 K 一条）")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    p = out_dir / "s4_tradeoff_time_vs_zone.png"
    fig.savefig(p, dpi=150)
    plt.close(fig)
    paths.append(p)

    # 目标粒度敏感度（invest objective，同 K 随 zone 漂移）
    obj_by_k: dict[int, list[tuple[int, float]]] = {}
    for row in rows:
        if row["objective"] is None:
            continue
        obj_by_k.setdefault(row["k"], []).append(
            (row["zone"], float(row["objective"]) / 1e8),
        )
    fig, ax = plt.subplots(figsize=(7, 5))
    for k in sorted(obj_by_k):
        pts = sorted(obj_by_k[k])
        ax.plot(
            [p[0] for p in pts], [p[1] for p in pts],
            marker="o", label=f"K={k}",
        )
    if obj_by_k:
        ax.axhline(
            _XIAN_REFERENCE_YI, color="gray", linestyle="--", alpha=0.7,
            label=f"xian 参照（S2 IPM）{_XIAN_REFERENCE_YI} 亿",
        )
    ax.set_xlabel("zone 数（粒度）")
    ax.set_ylabel("投资 LP 目标 [亿元]")
    ax.set_title("S4 标定：目标值粒度敏感度（每 K 一条）")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    p = out_dir / "s4_objective_granularity.png"
    fig.savefig(p, dpi=150)
    plt.close(fig)
    paths.append(p)
    return paths


# ---------------------------------------------------------------------------
# 报告（docs/demo/s4-calibration-report.md）
# ---------------------------------------------------------------------------


def _markdown_table(rows: list[dict[str, Any]]) -> str:
    header = [
        "cell", "zone", "K", "投资 s", "操作 s", "MPC s",
        "目标 [亿]", "管径CAPEX [亿]", "泵耗 [亿]", "m", "HC", "状态",
    ]
    lines = ["| " + " | ".join(header) + " |",
             "|" + "---|" * len(header)]
    for r in rows:
        obj = (
            f"{r['objective'] / 1e8:.2f}"
            if r["objective"] is not None else "-"
        )
        capex = (
            f"{r['pipe_capex_cny'] / 1e8:.3f}"
            if r["pipe_capex_cny"] is not None else "-"
        )
        pump = (
            f"{r['pump_cost_cny'] / 1e8:.3f}"
            if r["pump_cost_cny"] is not None else "-"
        )
        hc = {True: "🟢", False: "🔴", None: "-"}.get(r["hc_green"])
        lines.append(
            "| " + " | ".join([
                str(r["cell"]), str(r["zone"]), str(r["k"]),
                f"{r['invest_s']:.1f}" if r["invest_s"] is not None else "-",
                f"{r['operation_s']:.1f}" if r["operation_s"] is not None else "-",
                f"{r['mpc_s']:.1f}" if r["mpc_s"] is not None else "-",
                obj, capex, pump, str(r["m"]), hc,
                str(r["invest_status"]),
            ]) + " |",
        )
    return "\n".join(lines)


def generate_report(
    cells_dir: Path,
    out_dir: Path = Path("docs/demo"),
) -> Path:
    """汇总网格 → docs/demo/s4-calibration-report.md + 权衡曲线 png。"""
    rows = summarize(cells_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pngs = _plot_tradeoff_curves(rows, out_dir)

    # K 维度聚合误差（按场景）
    k_dev_lines: list[str] = []
    by_scenario: dict[str, dict[str, float]] = {}
    for r in rows:
        if r["objective"] is None:
            continue
        by_scenario.setdefault(str(r["scenario_id"]), {})[str(r["cell"])] = float(
            r["objective"],
        )
    for scenario, objs in sorted(by_scenario.items()):
        dev = k_aggregation_error(objs)
        rec = k_aggregation_error(objs, recommended=True)
        parts = "、".join(
            f"{label}: {d:+.2f}%" for label, d in dev.items()
        )
        k_dev_lines.append(f"- **{scenario}**（参照=最大 K）：{parts}；推荐 K={rec}")

    # zone 维度聚合误差（npz 数据可得时）
    zone_agg = zone_aggregation_from_npz(_XIAN_13_NPZ, _XIAN_100_NPZ)

    # xian 目标归因（管径 CAPEX / 泵耗占比，取 13-zone 各 K 行）
    attr_lines: list[str] = []
    for r in rows:
        if r["scenario_id"] != "xian-001" or r["objective"] is None:
            continue
        capex = r["pipe_capex_cny"] or 0.0
        pump = r["pump_cost_cny"] or 0.0
        total = capex + pump
        capex_pct = 100.0 * capex / r["objective"] if r["objective"] else 0.0
        pump_pct = 100.0 * pump / r["objective"] if r["objective"] else 0.0
        attr_lines.append(
            f"- **{r['cell']}**：目标 {r['objective'] / 1e8:.2f} 亿 "
            f"= 源/储 CAPEX+OPEX + 管网（管径 CAPEX {capex / 1e8:.3f} 亿 "
            f"占 {capex_pct:.2f}%，泵耗 {pump / 1e8:.3f} 亿 占 {pump_pct:.2f}%，"
            f"管网合计 {total / 1e8:.3f} 亿 占 "
            f"{100.0 * total / r['objective']:.2f}%）",
        )

    # 推荐配置：网格内时间-精度 Pareto 前沿（最小 K 且偏差 <2%，先例语义，
    # 每 zone 档给推荐 K）。K=3 若偏差为负（典型日漏峰值 → 容量低估方向，
    # 与"更粗更快"的对称噪声不同）附工程风险注记——数学上 <2% 但保守
    # 工程推荐取次小 K。
    rec_lines: list[str] = []
    for z in sorted({r["zone"] for r in rows if r["zone"] is not None}):
        zrows = [r for r in rows if r["zone"] == z and r["objective"] is not None]
        if not zrows:
            continue
        objs = {str(r["cell"]): float(r["objective"]) for r in zrows}
        rec_k = k_aggregation_error(objs, recommended=True)
        k3_label = next(
            (lbl for lbl in objs if lbl.endswith("-k3")), None,
        )
        k9_label = f"{zrows[0]['scenario_id']}-k9"
        k3_dev = None
        if k3_label and k9_label in objs and objs[k9_label] != 0.0:
            k3_dev = (objs[k3_label] - objs[k9_label]) / objs[k9_label] * 100.0
        note = ""
        if rec_k == 3 and k3_dev is not None and k3_dev < 0:
            note = (
                f"（K=3 偏差 {k3_dev:+.2f}% 为负——典型日漏峰值致容量低估"
                f"风险，工程建议取次小 K，见 §6 Q&A）"
            )
        rec_lines.append(f"- zone={z}：推荐 K={rec_k}{note}")

    body = f"""# S4 SLURM 标定实验报告

> 日期：2026-08-07 · 12 格网格（spec v2 §3.1）· SLURM 批量标定
> 求解：HiGHS IPM（默认）+ 定径不动点路径 · time_limit 分档：13-zone/
> virtual-small 格 1800s 预算钉死，54/100-zone 格 7200s（实测 ≥4174s 超
> 1800s 预算后放宽，见 ``scripts/s1_calibration_grid.py`` docstring）
> 网格调整说明：SOS2 分段数不可参数化（18 档固定表 + HiGHS 不支持 SOS2
> MIP → 定径不动点 LP 路径，分段数不改变 LP 规模）——"分段"维度调整为
> 典型日聚类 K（audit_aggregation_error 先例同维度），详见
> ``scripts/s1_calibration_grid.py`` docstring。

## 1. 结果总表（12 格）

{_markdown_table(rows)}

## 2. 权衡曲线

![时间 vs 粒度]({pngs[0].name})

![目标粒度敏感度]({pngs[1].name})

## 3. 聚合误差与粒度敏感度

### K 维度聚合误差（audit_aggregation_error 先例口径）

{k_agg_section(k_dev_lines) if k_dev_lines else "（暂无 optimal 格数据）"}

### zone 维度需求聚合误差（同一 building 集，13-zone vs 100-zone 分区）

{zone_agg_section(zone_agg)}

## 4. 目标可解释：xian 增量归因

参照链：S1 基线 341.8s / 436.4 亿（重构后口径）→ S2 T3 IPM 实测
**248s / {_XIAN_REFERENCE_YI} 亿**（K=12）。S4 网格 13-zone 各 K 档含管网
CAPEX 的目标与占比（管径 CAPEX + 泵耗单列）：

{chr(10).join(attr_lines) if attr_lines else "（暂无 xian-001 optimal 格数据）"}

## 5. 推荐配置

{chr(10).join(rec_lines) if rec_lines else "（暂无 optimal 格数据）"}

## 6. 答辩 Q&A 素材

- **计算效率**：投资 LP（13-zone K=9）时间级与 S1 基线对照；54/100-zone
  随粒度的时间上涨幅度（超预算格有记录）——"计算效率过低视严重程度扣分"
  的防守证据。
- **目标口径**：目标含管网 CAPEX 与泵耗（SOS2 精确计费）；SOS2 MIP 在
  HiGHS 上不可行故采用定径不动点（SLP）路径，2-3 轮 LP 收敛、管成本
  精确、解可行（本地最优信号已标注）；管网成本占目标 ~0.4-1% 量级。
- **粒度选择**：zone 数增加 → LP 规模线性上涨（时间 ~x 倍），目标
  漂移（粒度敏感度）在 K 收敛下 <2%——推荐配置见 §5。
- **聚合误差口径**：不同 zone 数 = 不同网络拓扑，LP 目标差**不是**聚合
  误差；聚合误差按需求聚合口径（K 维度先例 + zone 维度剖面）单列。
"""
    report = out_dir / "s4-calibration-report.md"
    report.write_text(body, encoding="utf-8")
    return report


def k_agg_section(lines: list[str]) -> str:
    return "\n".join(lines)


def zone_agg_section(zone_agg: dict[str, Any] | None) -> str:
    if zone_agg is None:
        return "（cap_100 场景数据未就绪——前置 compose 完成后回填）"
    if zone_agg.get("group_relative_error_pct") is None:
        return f"（{zone_agg.get('note', 'NA')}）"
    return (
        f"组级相对误差（按 13-zone 分组）："
        f"{zone_agg['group_relative_error_pct']} %；"
        f"均值 {zone_agg['mean_relative_error_pct']} % "
        f"（{zone_agg['n_buildings']} 栋，{zone_agg['n_groups']} 组）"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cells-dir", type=Path, default=Path("data/derived/s4_calibration"),
        help="网格 JSON 目录",
    )
    parser.add_argument(
        "--out-dir", type=Path, default=Path("docs/demo"),
        help="报告 + 曲线图输出目录（默认 docs/demo）",
    )
    args = parser.parse_args(argv)

    report = generate_report(args.cells_dir, out_dir=args.out_dir)
    print(f"report: {report}")
    for p in sorted(args.out_dir.glob("s4_*.png")):
        print(f"figure: {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
