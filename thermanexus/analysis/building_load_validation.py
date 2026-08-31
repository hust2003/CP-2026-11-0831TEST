"""跨源负荷校验——qf 静态设计负荷 vs 1R1C 物理需求（纯函数）。

依赖规则：analysis/ 仅依赖 config/——本模块零 pyomo、零 composer 引用；
所有数据（统计、曲线、区间、映射）由调用方（脚本层）传入。

口径注记（报告 caveats 引用）：
- design_heat_load_kW 为附录 6-1 静态指标（Σ area×qf，含 5% 管网损失）；
  physics_peak_kW 为天气驱动 1R1C 全季峰值——两者定义不同，比值是
  "静态规划 vs 动态仿真"的方法学证据，非误差诊断。
- physics_peak_qf 分母为 heated-only 面积（与静态侧一致）。
"""

from __future__ import annotations

from typing import Any

import numpy as np


def compare_zone_design_vs_demand(
    design_heat_load_kW: dict[str, float],  # noqa: N803
    peak_demand_kW: dict[str, float],  # noqa: N803
    zone_ids: list[str],
) -> list[dict[str, Any]]:
    """逐 zone 对比 qf 静态设计负荷与物理需求峰值。

    Parameters
    ----------
    design_heat_load_kW : dict[str, float]
        逐 zone 设计热负荷 [kW]（键 = 场景 zone id）。
    peak_demand_kW : dict[str, float]
        逐 zone 全季物理需求峰值 [kW]。
    zone_ids : list[str]
        参与对比的 zone id 列表（键对齐由调用方保证）。

    Returns
    -------
    list[dict]
        每项含 zone_id / design_heat_load_kW / physics_peak_kW /
        ratio_static_over_dynamic（design/peak，peak=0 时 NaN）/
        deviation_pct（(ratio−1)×100，一位小数）。

    Note
    ----
    键缺失按 0 处理（-100% 偏差语义）；键对齐由调用方保证（脚本层 zone 断言）。
    """
    out: list[dict[str, Any]] = []
    for zid in zone_ids:
        design = design_heat_load_kW.get(zid, 0.0)
        peak = peak_demand_kW.get(zid, 0.0)
        ratio = design / peak if peak > 0 else float("nan")
        out.append(
            {
                "zone_id": zid,
                "design_heat_load_kW": round(design, 2),
                "physics_peak_kW": round(peak, 2),
                "ratio_static_over_dynamic": round(ratio, 3),
                "deviation_pct": round((ratio - 1.0) * 100.0, 1),
            }
        )
    return out


def compare_type_loads(
    area_weighted_qf_W_per_m2: dict[str, float],  # noqa: N803
    type_curves_kW: dict[str, np.ndarray],  # noqa: N803
    heated_floor_area_m2: dict[str, float],  # noqa: N803
    archetype_to_building_type: dict[str, str],
    interval_W_per_m2: dict[str, tuple[float, float]],  # noqa: N803
) -> list[dict[str, Any]]:
    """按 building_type 聚合：静态加权 qf vs 类型动态峰值 qf。

    动态峰值密度 = max(类型曲线) × 1000 / heated 面积（双侧 heated-only）。
    类型曲线键为 ARCHETYPES 键，经 ``archetype_to_building_type`` 归并；
    无映射的类型按原键保留。public 无独立物理原型（映射到 commercial）
    的注记由调用方写入 caveats。

    Returns
    -------
    list[dict]
        每项含 building_type / area_weighted_qf_W_per_m2 /
        physics_peak_qf_W_per_m2 / peak_hour（argmax % 24）/
        type_interval_W_per_m2（[lo, hi] 或 None）/ in_interval（bool 或 None）。

    Note
    ----
    ``in_interval`` 判**静态加权 qf**（对标方法学：按 building_type 面积加权
    qf vs 附录 6-1 类型区间）；``physics_peak_qf_W_per_m2`` 为动态峰值密度
    （heated-only 分母），与附录静态区间不可比，仅作方法学证据、不判区间。
    键缺失按 0 处理；键对齐由调用方保证（脚本层 zone 断言）。
    """
    agg_curve: dict[str, np.ndarray] = {}
    for archetype, curve in type_curves_kW.items():
        bt = archetype_to_building_type.get(archetype, archetype)
        agg_curve.setdefault(bt, np.zeros_like(curve, dtype=float))
        agg_curve[bt] += curve

    out: list[dict[str, Any]] = []
    for bt, curve in sorted(agg_curve.items()):
        peak_kw = float(np.max(curve)) if curve.size else 0.0
        peak_hour = int(np.argmax(curve) % 24) if curve.size else 0
        area = heated_floor_area_m2.get(bt, 0.0)
        peak_qf = peak_kw * 1000.0 / area if area > 0 else float("nan")
        static_qf = area_weighted_qf_W_per_m2.get(bt, 0.0)
        interval = interval_W_per_m2.get(bt)
        in_interval = (
            interval[0] <= static_qf <= interval[1]
            if interval is not None and not np.isnan(static_qf)
            else None
        )
        out.append(
            {
                "building_type": bt,
                "area_weighted_qf_W_per_m2": round(area_weighted_qf_W_per_m2.get(bt, 0.0), 2),
                "physics_peak_qf_W_per_m2": round(peak_qf, 2),
                "peak_hour": peak_hour,
                "type_interval_W_per_m2": list(interval) if interval else None,
                "in_interval": in_interval,
            }
        )
    return out


def summarize_city(
    zone_comparisons: list[dict[str, Any]],
    total_design_kW: float,  # noqa: N803
    total_peak_kW: float,  # noqa: N803
    heated_floor_area_m2: float,  # noqa: N803
    zone_consistency_dev_pct: dict[str, float],
) -> dict[str, Any]:
    """城市级汇总——密度 W/m²（heated-only）、静态/动态比值、zone 自洽最大偏差。"""
    density = (
        total_design_kW * 1000.0 / heated_floor_area_m2
        if heated_floor_area_m2 > 0
        else float("nan")
    )
    max_dev = max(zone_consistency_dev_pct.values()) if zone_consistency_dev_pct else 0.0
    return {
        "design_heat_load_kW": round(total_design_kW, 2),
        "physics_peak_kW": round(total_peak_kW, 2),
        "density_W_per_m2": round(density, 2),
        "ratio_static_over_dynamic": (
            round(total_design_kW / total_peak_kW, 3) if total_peak_kW > 0 else None
        ),
        "zone_consistency_max_dev_pct": round(max_dev, 4),
        "n_zones": len(zone_comparisons),
    }


def render_markdown(report: dict[str, Any]) -> str:
    """报告 dict → markdown 文本（脚本层落盘用）。"""
    lines: list[str] = []
    lines.append(f"# {report.get('city', '')} 跨源负荷校验报告（qf 静态 vs 1R1C 物理）")
    lines.append("")
    lines.append(f"- 生成时间：{report.get('generated_at', '')}")
    lines.append(f"- zone 数：{report['city_summary']['n_zones']}")
    lines.append(
        f"- 城市密度：{report['city_summary']['density_W_per_m2']} W/m²"
        f"（附录 6-1 混合档 [30, 67]）"
    )
    lines.append(
        f"- 静态/动态峰值比：{report['city_summary']['ratio_static_over_dynamic']}"
    )
    lines.append(
        f"- zone 自洽最大偏差 %："
        f"{report['city_summary'].get('zone_consistency_max_dev_pct', 0.0)}"
    )
    lines.append("")
    lines.append("## zone 级对比")
    lines.append("")
    lines.append("| zone | 设计负荷 kW | 物理峰值 kW | 比值 | 偏差 % |")
    lines.append("|---|---|---|---|---|")
    for z in report["zone_comparison"]:
        lines.append(
            f"| {z['zone_id']} | {z['design_heat_load_kW']} | "
            f"{z['physics_peak_kW']} | {z['ratio_static_over_dynamic']} | "
            f"{z['deviation_pct']} |"
        )
    lines.append("")
    lines.append("## 类型级对比（附录 6-1 区间判据）")
    lines.append("")
    lines.append("| 类型 | 静态加权 qf W/m² | 动态峰值 qf W/m² | 峰值小时 | 区间 | 静态落区间 |")
    lines.append("|---|---|---|---|---|---|")
    for t in report["type_comparison"]:
        iv = t["type_interval_W_per_m2"]
        lines.append(
            f"| {t['building_type']} | {t['area_weighted_qf_W_per_m2']} | "
            f"{t['physics_peak_qf_W_per_m2']} | {t['peak_hour']} | "
            f"{iv[0] if iv else '-'}–{iv[1] if iv else '-'} | "
            f"{t['in_interval']} |"
        )
    lines.append("")
    lines.append("## 口径注记（caveats）")
    lines.append("")
    for c in report.get("caveats", []):
        lines.append(f"- {c}")
    lines.append("")
    return "\n".join(lines)
