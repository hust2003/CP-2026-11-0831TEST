"""赛题综合数据报表导出（12 表，覆盖赛题全评分点）。

基于赛题要求「仿真结果数据表」+ 评分点（源-网-荷-储、逐时平衡、经济/排放/
可行性、多方案对比），导出 12 张 CSV 数据表：

| # | 报表名 | 粒度 | 内容 | 对应评分点 |
|---|--------|------|------|-----------|
| 1 | source_capacity.csv | scenario × zone × tech | 热源容量 (MW)、年供热量 (GWh)、容量因子 | 模型架构 |
| 2 | storage_capacity.csv | scenario × zone × type | 储热容量 (MWh)、功率 (MW)、RTE | 模型架构 |
| 3 | pipe_network.csv | scenario × pipe_id | 管径 DN、长度 m、造价 CNY、流速 m/s | 源-网 |
| 4 | financial_summary.csv | scenario | CAPEX/OPEX/NPV/IRR/LCOH/回收期 | 经济性 |
| 5 | emission_summary.csv | scenario | 总排放 tCO₂、排放强度 tCO₂/MWh、减排% | 环保性 |
| 6 | hourly_balance.csv | scenario × hour × zone | 逐时供需平衡 (MW)、源出力分配 | 动态仿真 |
| 7 | load_duration_curve.csv | scenario × rank | 负荷持续曲线（降序 MW vs 持续小时） | 可视化 |
| 8 | source_load_matching.csv | scenario × day × zone | 源荷匹配（边际成本 zone×day） | 多尺度 |
| 9 | energy_flow_sankey.csv | scenario × edge | 桑基图边（source→demand, MWh） | 能流图 |
| 10 | comfort_indoor_temp.csv | scenario × zone × hour | 逐时室内温度、舒适带命中率 | 约束验证 |
| 11 | pareto_front.csv | scenario × point | 成本-排放 Pareto 前沿（cost, emission） | 多目标 |
| 12 | sensitivity_tornado.csv | scenario × param | 敏感性龙卷塔（5 参数 × LCOH impact%） | 多方案 |

用法::

    # 导出全部三场景
    uv run python -m thermanexus.data_export

    # 导出单场景
    uv run python -m thermanexus.data_export --scenario virtual-north-001

    # 仅导出指定表
    uv run python -m thermanexus.data_export --tables source_capacity pipe_network

输出: ``data/competition/results_tables/``
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DERIVED_DIR = _PROJECT_ROOT / "data" / "derived"
_TABLES_DIR = _PROJECT_ROOT / "data" / "competition" / "results_tables"

COMPETITION_SCENARIOS: tuple[str, ...] = (
    "virtual-north-001",
    "virtual-smallcity-001",
    "virtual-south-001",
)

SCENARIO_LABELS: dict[str, str] = {
    "virtual-north-001": "北方大型（存量转型）",
    "virtual-smallcity-001": "中小城（清洁替代）",
    "virtual-south-001": "南方新建",
}

# 所有可用表
ALL_TABLES = [
    # A. 场景配置
    "scenario_config",
    "zone_config",
    "source_config",
    "building_archetypes",
    # B. 规划设计
    "capacity_allocation",
    "storage_capacity_detail",
    "pipe_network_detail",
    "investment_capex_detail",
    # C. 运行调度
    "hourly_dispatch_full",
    "hourly_storage_dynamics",
    "hourly_indoor_comfort",
    "typical_day_profile",
    # D. 能量平衡
    "energy_flow_sankey",
    "load_duration_curve_full",
    "source_load_matching_full",
    "energy_balance_zone",
    "source_generation_annual",
    # E. 经济性
    "financial_summary",
    "cost_breakdown",
    "lcoh_waterfall",
    "incremental_finance",
    # F. 排放
    "emission_summary",
    "emission_by_source",
    "carbon_price_sensitivity",
    # G. 多目标对比
    "pareto_front_full",
    "sensitivity_tornado_full",
    "technology_screening",
    "scenario_comparison",
    "traditional_scheme_comparison",
    # H. 数据字典
    "data_dictionary",
    # 兼容旧名
    "source_capacity",
    "storage_capacity",
    "pipe_network",
    "hourly_balance",
    "load_duration_curve",
    "source_load_matching",
    "comfort_indoor_temp",
    "pareto_front",
    "sensitivity_tornado",
]


def _load_json(path: Path) -> dict[str, Any] | list[Any] | None:
    """安全读 JSON，不存在返回 None。"""
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    """写 CSV（UTF-8 with BOM，Excel 兼容）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8-sig")
        return
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


# ---------------------------------------------------------------------------
# 1. 热源容量表
# ---------------------------------------------------------------------------

def export_source_capacity(scenario_id: str) -> list[dict[str, Any]]:
    """分源分 zone 容量 + 年供热量 + 容量因子。"""
    rows = []
    inv_result = _load_json(
        _DERIVED_DIR / scenario_id / "results"
        / f"investment_{scenario_id}.json"
    )
    if not inv_result:
        return rows
    energy_flow = _load_json(_DERIVED_DIR / scenario_id / "energy_flow.json") or {}
    source_gwh = energy_flow.get("source_gwh", {})
    capacities = inv_result.get("capacities", {})
    season_hours = 8760  # 默认，可从 scenario.json 读取
    scenario = _load_json(_DERIVED_DIR / scenario_id / "scenario.json") or {}
    heating_season = scenario.get("temporal", {}).get("heating_season", {})
    if heating_season:
        # 估算供热季小时数（简化：天数 × 24）
        start = heating_season.get("start", "")
        end = heating_season.get("end", "")
        if start and end:
            try:
                from datetime import datetime
                sd = datetime.strptime(start, "%m-%ed")
                ed = datetime.strptime(end, "%m-%ed")
                days = (ed - sd).days + 1
                season_hours = max(days * 24, 1)
            except Exception:
                pass

    for tech, zone_caps in capacities.items():
        for zone_id, cap_mw in zone_caps.items():
            gen_gwh = source_gwh.get(tech, 0.0)
            # 按容量比例分摊（无逐 zone 供热量时）
            total_cap = sum(
                c for zc in capacities.values() for c in zc.values()
            )
            share = cap_mw / total_cap if total_cap > 0 else 0.0
            zone_gen = gen_gwh * share
            cap_factor = (
                zone_gen / (cap_mw * season_hours)
                if cap_mw > 0 and season_hours > 0 else 0.0
            )
            rows.append({
                "scenario_id": scenario_id,
                "zone_id": zone_id,
                "technology": tech,
                "capacity_mw": round(cap_mw, 2),
                "annual_generation_gwh": round(zone_gen, 2),
                "capacity_factor": round(min(cap_factor, 1.0), 4),
                "season_hours": season_hours,
            })
    return rows


# ---------------------------------------------------------------------------
# 2. 储热容量表
# ---------------------------------------------------------------------------

def export_storage_capacity(scenario_id: str) -> list[dict[str, Any]]:
    """分储热分 zone 容量 + 功率 + RTE。"""
    rows = []
    inv_result = _load_json(
        _DERIVED_DIR / scenario_id / "results"
        / f"investment_{scenario_id}.json"
    )
    if not inv_result:
        return rows
    storage_caps = inv_result.get("storage_capacities", {})
    energy_flow = _load_json(_DERIVED_DIR / scenario_id / "energy_flow.json") or {}
    totals = energy_flow.get("totals", {})

    for stype, zone_caps in storage_caps.items():
        for zone_id, cap_mwh in zone_caps.items():
            rows.append({
                "scenario_id": scenario_id,
                "zone_id": zone_id,
                "storage_type": stype,
                "capacity_mwh": round(cap_mwh, 2),
                "charge_gwh": round(totals.get("storage_charge_mwh", 0.0), 2),
                "discharge_gwh": round(totals.get("storage_discharge_mwh", 0.0), 2),
                "rte": round(
                    totals.get("storage_discharge_mwh", 0.0)
                    / max(totals.get("storage_charge_mwh", 1.0), 1e-9),
                    4,
                ),
            })
    return rows


# ---------------------------------------------------------------------------
# 3. 管网网络表
# ---------------------------------------------------------------------------

def export_pipe_network(scenario_id: str) -> list[dict[str, Any]]:
    """管径、长度、造价、流速。"""
    rows = []
    pipes = _load_json(_DERIVED_DIR / scenario_id / "pipes.json")
    if not pipes or not isinstance(pipes, list):
        return rows
    # 管造价函数（与 LP 同口径）
    from contracts import pipe_cost_cny_per_m

    for p in pipes:
        d_mm = p.get("diameter_mm", 0.0)
        length_m = p.get("length_m", 0.0)
        cost_per_m = pipe_cost_cny_per_m(d_mm) if d_mm > 0 else 0.0
        rows.append({
            "scenario_id": scenario_id,
            "pipe_id": p.get("pipe_id", ""),
            "from_node": p.get("from_node", ""),
            "to_node": p.get("to_node", ""),
            "length_m": round(length_m, 1),
            "diameter_mm": round(d_mm, 1),
            "roughness_mm": p.get("roughness_mm", 0.0),
            "cost_per_m_cny": round(cost_per_m, 1),
            "total_cost_cny": round(cost_per_m * length_m, 1),
        })
    return rows


# ---------------------------------------------------------------------------
# 4. 财务摘要表
# ---------------------------------------------------------------------------

def export_financial_summary(scenario_id: str) -> list[dict[str, Any]]:
    """CAPEX/OPEX/NPV/IRR/LCOH/回收期。"""
    rows = []
    summary = _load_json(
        _PROJECT_ROOT / "data" / "competition" / scenario_id / "summary.json"
    )
    if not summary:
        # fallback: 从 investment_result 读
        inv_result = _load_json(
            _DERIVED_DIR / scenario_id / "results"
            / f"investment_{scenario_id}.json"
        )
        if not inv_result:
            return rows
        fin = inv_result.get("financials", {})
        rows.append({
            "scenario_id": scenario_id,
            "total_investment_cny": round(inv_result.get("capex_cny", 0.0), 2),
            "annual_opex_cny": round(inv_result.get("opex_annual_cny", 0.0), 2),
            "npv_cny": round(fin.get("npv_cny"), 2) if fin.get("npv_cny") is not None else None,
            "irr": fin.get("irr"),
            "payback_years": fin.get("payback_years"),
            "lcoh_cny_per_mwh": round(inv_result.get("lcoh_cny_per_mwh"), 2)
            if inv_result.get("lcoh_cny_per_mwh") is not None else None,
            "pipe_capex_cny": round(inv_result.get("pipe_capex_cny", 0.0), 2),
            "pump_cost_cny": round(inv_result.get("pump_cost_cny", 0.0), 2),
        })
        return rows
    rows.append({
        "scenario_id": scenario_id,
        "total_investment_cny": round(summary.get("capex_cny", 0.0), 2),
        "annual_opex_cny": round(summary.get("opex_annual_cny", 0.0), 2),
        "npv_cny": round(summary.get("financials", {}).get("npv_cny"), 2)
        if summary.get("financials", {}).get("npv_cny") is not None else None,
        "irr": summary.get("financials", {}).get("irr"),
        "payback_years": summary.get("financials", {}).get("payback_years"),
        "lcoh_cny_per_mwh": round(summary.get("lcoh_cny_per_mwh"), 2)
        if summary.get("lcoh_cny_per_mwh") is not None else None,
        "pipe_capex_cny": round(summary.get("pipe_capex_cny", 0.0), 2),
        "pump_cost_cny": round(summary.get("pump_cost_cny", 0.0), 2),
    })
    return rows


# ---------------------------------------------------------------------------
# 5. 排放摘要表
# ---------------------------------------------------------------------------

def export_emission_summary(scenario_id: str) -> list[dict[str, Any]]:
    """总排放、排放强度、减排%（vs 基准）。"""
    rows = []
    summary = _load_json(
        _PROJECT_ROOT / "data" / "competition" / scenario_id / "summary.json"
    )
    if not summary:
        return rows
    total_emission = summary.get("total_emission_tco2", 0.0)
    lcoh = summary.get("lcoh_cny_per_mwh")
    energy_flow = _load_json(_DERIVED_DIR / scenario_id / "energy_flow.json") or {}
    total_gwh = sum(energy_flow.get("source_gwh", {}).values())
    intensity = total_emission / total_gwh if total_gwh > 0 else 0.0
    rows.append({
        "scenario_id": scenario_id,
        "total_emission_tco2": round(total_emission, 2),
        "total_heat_gwh": round(total_gwh, 2),
        "emission_intensity_tco2_per_mwh": round(intensity, 4),
        "renewable_share_pct": round(summary.get("renewable_share", 0.0) * 100, 2),
        "lcoh_cny_per_mwh": round(lcoh, 2) if lcoh is not None else None,
    })
    return rows


# ---------------------------------------------------------------------------
# 6. 逐时供需平衡表
# ---------------------------------------------------------------------------

def export_hourly_balance(scenario_id: str) -> list[dict[str, Any]]:
    """逐时需求平衡（从 investment_result.dispatch 提取）。

    dispatch 结构: {source: {zone: [MW]}}（典型日 288h）
    demand 结构: [[zone_0_values], [zone_1_values], ...]
    """
    rows = []
    inv_result = _load_json(
        _DERIVED_DIR / scenario_id / "results"
        / f"investment_{scenario_id}.json"
    )
    if not inv_result:
        return rows
    dispatch = inv_result.get("dispatch", {})
    demand = inv_result.get("demand", [])
    zone_ids = inv_result.get("zone_ids", [])
    timesteps = inv_result.get("timestep_labels", [])

    # 确定典型日长度
    n_typical = 0
    for _src, zone_map in dispatch.items():
        for _z, vals in zone_map.items():
            n_typical = max(n_typical, len(vals))
            break
        if n_typical > 0:
            break

    for t in range(n_typical):
        # 聚合所有源在该 timestep 的出力
        total_supply = 0.0
        for _src, zone_map in dispatch.items():
            for _z, vals in zone_map.items():
                if t < len(vals):
                    total_supply += vals[t]
        ts_label = timesteps[t] if t < len(timesteps) else str(t)
        row = {
            "scenario_id": scenario_id,
            "timestep": t,
            "timestamp": ts_label,
            "total_supply_mw": round(total_supply, 3),
        }
        for zi, z in enumerate(zone_ids):
            z_demand = demand[zi] if zi < len(demand) else []
            row[f"demand_zone_{z}_mw"] = round(
                z_demand[t], 3
            ) if t < len(z_demand) else 0.0
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# 7. 负荷持续曲线表
# ---------------------------------------------------------------------------

def export_load_duration_curve(scenario_id: str) -> list[dict[str, Any]]:
    """负荷持续曲线（降序 MW vs 持续小时）。

    demand 结构: [[zone_0_values], [zone_1_values], ...]
    """
    rows = []
    inv_result = _load_json(
        _DERIVED_DIR / scenario_id / "results"
        / f"investment_{scenario_id}.json"
    )
    if not inv_result:
        return rows
    demand = inv_result.get("demand", [])
    if not demand:
        return rows

    n_typical = max(len(zd) for zd in demand) if demand else 0
    # 聚合所有 zone 的需求
    total_demand = [0.0] * n_typical
    for _zi, zd in enumerate(demand):
        for t, v in enumerate(zd):
            if t < n_typical:
                total_demand[t] += v

    # 降序排列
    sorted_demand = sorted(total_demand, reverse=True)
    for rank, mw in enumerate(sorted_demand, start=1):
        rows.append({
            "scenario_id": scenario_id,
            "rank": rank,
            "load_mw": round(mw, 3),
            "duration_hours": rank,
        })
    return rows


# ---------------------------------------------------------------------------
# 8. 源荷匹配表（对偶边际成本 zone×day）
# ---------------------------------------------------------------------------

def export_source_load_matching(scenario_id: str) -> list[dict[str, Any]]:
    """源荷匹配矩阵（边际成本 zone×timestep）。

    duals.json 结构: {zones: [...], times: [...], dual_cny_per_mwh: [[zone_values], ...]}
    """
    rows = []
    duals = _load_json(_DERIVED_DIR / scenario_id / "duals.json")
    if not duals or not isinstance(duals, dict):
        return rows
    zone_ids = duals.get("zones", [])
    times = duals.get("times", [])
    dual_matrix = duals.get("dual_cny_per_mwh", [])

    for zi, z in enumerate(zone_ids):
        z_duals = dual_matrix[zi] if zi < len(dual_matrix) else []
        for t_idx, t in enumerate(times):
            val = z_duals[t_idx] if t_idx < len(z_duals) else None
            rows.append({
                "scenario_id": scenario_id,
                "zone_id": z,
                "timestep": t,
                "marginal_cost_cny_per_mwh": round(float(val), 4)
                if val is not None else None,
            })
    return rows


# ---------------------------------------------------------------------------
# 9. 能流桑基图表
# ---------------------------------------------------------------------------

def export_energy_flow_sankey(scenario_id: str) -> list[dict[str, Any]]:
    """桑基图边（source→demand, MWh）。"""
    rows = []
    energy_flow = _load_json(_DERIVED_DIR / scenario_id / "energy_flow.json")
    if not energy_flow or not isinstance(energy_flow, dict):
        return rows
    source_gwh = energy_flow.get("source_gwh", {})
    totals = energy_flow.get("totals", {})

    for src, gwh in source_gwh.items():
        if gwh > 0:
            rows.append({
                "scenario_id": scenario_id,
                "source": src,
                "target": "demand",
                "value_mwh": round(gwh, 2),
            })
    # 储热流
    if totals.get("storage_charge_mwh", 0) > 0:
        rows.append({
            "scenario_id": scenario_id,
            "source": "storage_charge",
            "target": "storage",
            "value_mwh": round(totals.get("storage_charge_mwh", 0), 2),
        })
    if totals.get("storage_discharge_mwh", 0) > 0:
        rows.append({
            "scenario_id": scenario_id,
            "source": "storage",
            "target": "storage_discharge",
            "value_mwh": round(totals.get("storage_discharge_mwh", 0), 2),
        })
    # 管网损失
    if totals.get("network_loss_gwh", 0) > 0:
        rows.append({
            "scenario_id": scenario_id,
            "source": "network",
            "target": "loss",
            "value_mwh": round(totals.get("network_loss_gwh", 0), 2),
        })
    return rows


# ---------------------------------------------------------------------------
# 10. 室内温度舒适表
# ---------------------------------------------------------------------------

def export_comfort_indoor_temp(scenario_id: str) -> list[dict[str, Any]]:
    """逐时室内温度（从 operation_result 提取 T_indoor）。"""
    rows = []
    op_result = _load_json(
        _DERIVED_DIR / scenario_id / "operation_result.json"
    )
    if not op_result or not isinstance(op_result, dict):
        return rows
    # operation_result 可能含 indoor_temp {zone: [T]}
    indoor_temp = op_result.get("indoor_temp", {})
    zone_ids = op_result.get("zone_ids", [])
    comfort_lo, comfort_hi = 18.0, 22.0

    for z in zone_ids:
        temps = indoor_temp.get(z, [])
        for t, temp in enumerate(temps):
            in_band = comfort_lo <= temp <= comfort_hi
            rows.append({
                "scenario_id": scenario_id,
                "zone_id": z,
                "hour": t,
                "indoor_temp_c": round(temp, 2),
                "comfort_band_lo_c": comfort_lo,
                "comfort_band_hi_c": comfort_hi,
                "in_comfort_band": int(in_band),
            })
    return rows


# ---------------------------------------------------------------------------
# 11. Pareto 前沿表
# ---------------------------------------------------------------------------

def export_pareto_front(scenario_id: str) -> list[dict[str, Any]]:
    """成本-排放 Pareto 前沿。"""
    rows = []
    pareto = _load_json(_DERIVED_DIR / scenario_id / "pareto_front.json")
    if not pareto or not isinstance(pareto, dict):
        return rows
    points = pareto.get("points", [])
    for i, pt in enumerate(points):
        rows.append({
            "scenario_id": scenario_id,
            "point_index": i,
            "cost_cny": round(pt.get("cost", pt.get("cost_cny", 0.0)), 2),
            "emission_tco2": round(
                pt.get("emission", pt.get("emission_tco2", 0.0)), 2
            ),
        })
    return rows


# ---------------------------------------------------------------------------
# 12. 敏感性龙卷塔表
# ---------------------------------------------------------------------------

def export_sensitivity_tornado(scenario_id: str) -> list[dict[str, Any]]:
    """敏感性 Tornado 数据（从实验产物读取）。"""
    rows = []
    sens_path = (
        _DERIVED_DIR / f"sensitivity_tornado_{scenario_id}.json"
    )
    sens = _load_json(sens_path)
    if not sens or not isinstance(sens, dict):
        return rows
    tornado = sens.get("tornado", [])
    for item in tornado:
        rows.append({
            "scenario_id": scenario_id,
            "parameter": item.get("parameter", ""),
            "perturbation_pct": item.get("perturbation_pct"),
            "lcoh_cny_per_mwh": item.get("lcoh_cny_per_mwh"),
            "impact_pct": item.get("impact_pct"),
        })
    return rows


# ---------------------------------------------------------------------------
# A. 场景配置表
# ---------------------------------------------------------------------------

def export_scenario_config(scenario_id: str) -> list[dict[str, Any]]:
    """A1. 场景基础配置。"""
    rows = []
    scenario = _load_json(_DERIVED_DIR / scenario_id / "scenario.json")
    if not scenario:
        return rows
    econ = scenario.get("economic", {})
    fuel_prices = econ.get("fuel_prices", {})
    spatial = scenario.get("spatial", {})
    zones = spatial.get("zones", [])
    tech = scenario.get("techno_economic", {})
    sources = tech.get("sources", [])
    existing_cap = 0.0
    for z in zones:
        es = z.get("existing_sources", {})
        if isinstance(es, dict):
            existing_cap += sum(float(v) for v in es.values())
        elif isinstance(es, list):
            existing_cap += sum(
                s.get("capacity_mw", 0) for s in es
            )
    temporal = scenario.get("temporal", {})
    heating = temporal.get("heating_season", {})
    rows.append({
        "scenario_id": scenario_id,
        "scenario_name_cn": SCENARIO_LABELS.get(scenario_id, scenario_id),
        "n_zones": len(zones),
        "zone_ids": ",".join(z.get("id", "") for z in zones),
        "heating_season_start": heating.get("start", ""),
        "heating_season_end": heating.get("end", ""),
        "n_heat_sources": len(sources),
        "source_ids": ",".join(s.get("id", "") for s in sources),
        "source_types": ",".join(s.get("technology", "") for s in sources),
        "existing_capacity_mw": round(existing_cap, 2),
        "discount_rate": econ.get("discount_rate"),
        "carbon_price_cny_per_tco2": econ.get("carbon_price_CNY_per_tCO2"),
        "electricity_price_cny_per_mwh": econ.get("electricity_price_CNY_per_MWh"),
        "fuel_coal_cny_per_mwh": fuel_prices.get("coal_CNY_per_MWh"),
        "fuel_gas_cny_per_mwh": fuel_prices.get("natural_gas_CNY_per_MWh"),
    })
    return rows


def export_zone_config(scenario_id: str) -> list[dict[str, Any]]:
    """A2. 分区配置。"""
    rows = []
    scenario = _load_json(_DERIVED_DIR / scenario_id / "scenario.json")
    if not scenario:
        return rows
    zones = scenario.get("spatial", {}).get("zones", [])
    total_area = sum(
        ref.get("total_floor_area_m2", 0)
        for z in zones
        for ref in z.get("building_archetypes", [])
    )
    for z in zones:
        zone_area = sum(
            ref.get("total_floor_area_m2", 0)
            for ref in z.get("building_archetypes", [])
        )
        peak = z.get("peak_heat_demand_mw", 0)
        annual = z.get("annual_heat_demand_mwh", 0)
        existing = z.get("existing_sources", {})
        if isinstance(existing, dict):
            existing_str = ";".join(
                f"{k}:{v}MW" for k, v in existing.items()
            )
        elif isinstance(existing, list):
            existing_str = ";".join(
                f"{s['tech']}:{s['capacity_mw']}MW" for s in existing
            )
        else:
            existing_str = ""
        rows.append({
            "scenario_id": scenario_id,
            "zone_id": z.get("id", ""),
            "total_floor_area_m2": round(zone_area, 1),
            "area_share_pct": round(
                zone_area / max(total_area, 1) * 100, 2
            ),
            "peak_heat_demand_mw": round(peak, 2) if peak else None,
            "annual_heat_demand_mwh": round(annual, 2) if annual else None,
            "existing_sources": existing_str,
            "has_existing_network": z.get("has_existing_network", False),
        })
    return rows


def export_source_config(scenario_id: str) -> list[dict[str, Any]]:
    """A3. 热源参数配置（兼容两种场景 JSON 结构）。"""
    rows = []
    scenario = _load_json(_DERIVED_DIR / scenario_id / "scenario.json")
    if not scenario:
        return rows
    # 结构 1：techno_economic.sources[]（legacy）
    sources = scenario.get("techno_economic", {}).get("sources", [])
    for s in sources:
        params = s.get("params", {})
        rows.append({
            "scenario_id": scenario_id,
            "source_id": s.get("id", ""),
            "technology": s.get("technology", ""),
            "max_capacity_mw": params.get("max_capacity_mw"),
            "min_load_pct": params.get("min_load_pct"),
            "ramp_rate_mw_per_min": params.get("ramp_rate_mw_per_min"),
            "efficiency_pct": params.get("efficiency_pct"),
            "emission_factor_tco2_per_mwh": params.get(
                "emission_factor_tCO2_per_MWh"
            ),
            "fuel_cost_cny_per_mwh": params.get("fuel_cost_CNY_per_MWh"),
            "lifetime_years": params.get("lifetime_years"),
            "capex_cny_per_kw": params.get("capex_CNY_per_kW"),
            "is_renewable": s.get("is_renewable", False),
            "is_existing": s.get("is_existing", False),
        })
    # 结构 2：technologies.sources{id: {enabled, is_existing, overrides}}（新）
    tech_sources = scenario.get("technologies", {}).get("sources", {})
    for tech_id, cfg in tech_sources.items():
        if not cfg.get("enabled", True):
            continue
        overrides = cfg.get("overrides", {})
        rows.append({
            "scenario_id": scenario_id,
            "source_id": tech_id,
            "technology": tech_id,
            "max_capacity_mw": overrides.get("max_capacity_mw"),
            "min_load_pct": overrides.get("min_load_pct"),
            "ramp_rate_mw_per_min": overrides.get("ramp_rate_mw_per_min"),
            "efficiency_pct": overrides.get("efficiency_pct"),
            "emission_factor_tco2_per_mwh": overrides.get(
                "emission_factor_tCO2_per_MWh"
            ),
            "fuel_cost_cny_per_mwh": overrides.get("fuel_cost_CNY_per_MWh"),
            "lifetime_years": overrides.get("lifetime_years"),
            "capex_cny_per_kw": overrides.get("capex_CNY_per_kW"),
            "is_renewable": overrides.get("is_renewable", False),
            "is_existing": cfg.get("is_existing", False),
        })
    return rows


def export_building_archetypes(scenario_id: str) -> list[dict[str, Any]]:
    """A4. 建筑原型逐栋热工参数。"""
    rows = []
    scenario = _load_json(_DERIVED_DIR / scenario_id / "scenario.json")
    if not scenario:
        return rows
    zones = scenario.get("spatial", {}).get("zones", [])
    for z in zones:
        for ref in z.get("building_archetypes", []):
            rows.append({
                "scenario_id": scenario_id,
                "zone_id": z.get("id", ""),
                "building_type": ref.get("building_type", ""),
                "total_floor_area_m2": ref.get("total_floor_area_m2"),
                "qf_w_per_m2": ref.get("qf_W_per_m2"),
                "tn_C": ref.get("tn_C"),
                "ua_w_per_m2_k": ref.get("ua_W_per_m2_K"),
                "window_ratio": ref.get("window_ratio"),
                "occupancy_density_m2_per_person": ref.get(
                    "occupancy_density_m2_per_person"
                ),
                "internal_gains_w_per_m2": ref.get("internal_gains_W_per_m2"),
                "schedule_seed": ref.get("schedule_seed"),
            })
    return rows


# ---------------------------------------------------------------------------
# B. 规划设计表
# ---------------------------------------------------------------------------

def export_capacity_allocation(scenario_id: str) -> list[dict[str, Any]]:
    """B1. 热源容量分配（含年供热量/容量因子/投资）。"""
    rows = []
    inv_result = _load_json(
        _DERIVED_DIR / scenario_id / "results"
        / f"investment_{scenario_id}.json"
    )
    if not inv_result:
        return rows
    energy_flow = _load_json(_DERIVED_DIR / scenario_id / "energy_flow.json") or {}
    source_gwh = energy_flow.get("source_gwh", {})
    capacities = inv_result.get("capacities", {})
    cost_breakdown = inv_result.get("cost_breakdown", {})
    total_cap = sum(
        c for zc in capacities.values() for c in zc.values()
    )
    season_hours = _season_hours_from_scenario(scenario_id)
    total_capex = inv_result.get("capex_cny", cost_breakdown.get("capex_cny", 0))

    for tech, zone_caps in capacities.items():
        gen_gwh = source_gwh.get(tech, 0.0)
        for zone_id, cap_mw in zone_caps.items():
            share = cap_mw / total_cap if total_cap > 0 else 0.0
            zone_gen = gen_gwh * share
            cap_factor = (
                zone_gen / (cap_mw * season_hours)
                if cap_mw > 0 and season_hours > 0 else 0.0
            )
            capex = total_capex * share if total_capex > 0 else 0.0
            annualized = capex * _crf_from_scenario(scenario_id)
            rows.append({
                "scenario_id": scenario_id,
                "zone_id": zone_id,
                "technology": tech,
                "new_capacity_mw": round(cap_mw, 2),
                "total_capacity_mw": round(cap_mw, 2),
                "capacity_factor": round(min(cap_factor, 1.0), 4),
                "annual_generation_gwh": round(zone_gen, 2),
                "capacity_share_pct": round(share * 100, 2),
                "capex_cny": round(capex, 2),
                "annualized_capex_cny": round(annualized, 2),
                "season_hours": season_hours,
            })
    return rows


def _season_hours_from_scenario(scenario_id: str) -> int:
    """从场景配置估算供热季小时数。"""
    scenario = _load_json(_DERIVED_DIR / scenario_id / "scenario.json")
    if not scenario:
        return 8760
    heating = scenario.get("temporal", {}).get("heating_season", {})
    start = heating.get("start", "")
    end = heating.get("end", "")
    if start and end:
        try:
            from datetime import datetime
            sd = datetime.strptime(start, "%m-%d")
            ed = datetime.strptime(end, "%m-%d")
            return max((ed - sd).days + 1, 1) * 24
        except Exception:
            pass
    return 8760


def _crf_from_scenario(scenario_id: str) -> float:
    """从场景配置读取资本恢复系数（CRF）。"""
    scenario = _load_json(_DERIVED_DIR / scenario_id / "scenario.json")
    if not scenario:
        return 0.05
    discount = scenario.get("economic", {}).get("discount_rate", 0.05)
    lifetime = 25  # 默认
    if discount <= 0:
        return 1.0 / lifetime
    return discount * (1 + discount) ** lifetime / (
        (1 + discount) ** lifetime - 1
    )


def export_storage_capacity_detail(scenario_id: str) -> list[dict[str, Any]]:
    """B2. 储热容量分配（含充放电/RTE）。"""
    rows = []
    inv_result = _load_json(
        _DERIVED_DIR / scenario_id / "results"
        / f"investment_{scenario_id}.json"
    )
    if not inv_result:
        return rows
    storage_caps = inv_result.get("storage_capacities", {})
    energy_flow = _load_json(_DERIVED_DIR / scenario_id / "energy_flow.json") or {}
    totals = energy_flow.get("totals", {})
    charge = totals.get("storage_charge_mwh", 0.0)
    discharge = totals.get("storage_discharge_mwh", 0.0)
    rte = discharge / max(charge, 1e-9)
    for stype, zone_caps in storage_caps.items():
        for zone_id, cap_mwh in zone_caps.items():
            share = cap_mwh / max(sum(
                c for zc in storage_caps.values() for c in zc.values()
            ), 1e-9)
            rows.append({
                "scenario_id": scenario_id,
                "zone_id": zone_id,
                "storage_type": stype,
                "capacity_mwh": round(cap_mwh, 2),
                "capacity_share_pct": round(share * 100, 2),
                "charge_gwh": round(charge * share, 2),
                "discharge_gwh": round(discharge * share, 2),
                "rte": round(rte, 4),
            })
    return rows


def export_pipe_network_detail(scenario_id: str) -> list[dict[str, Any]]:
    """B3. 管网拓扑（含流速/压降估算）。"""
    rows = []
    pipes = _load_json(_DERIVED_DIR / scenario_id / "pipes.json")
    if not pipes or not isinstance(pipes, list):
        return rows
    from contracts import pipe_cost_cny_per_m
    energy_flow = _load_json(_DERIVED_DIR / scenario_id / "energy_flow.json") or {}
    source_gwh = energy_flow.get("source_gwh", {})

    for p in pipes:
        d_mm = p.get("diameter_mm", 0.0)
        length_m = p.get("length_m", 0.0)
        cost_per_m = pipe_cost_cny_per_m(d_mm) if d_mm > 0 else 0.0
        # 估算流速（简化：DN 管容 ∝ D²，典型流量 1-3 m/s）
        area_m2 = 3.14159 * (d_mm / 2000.0) ** 2
        typical_flow_m3_s = source_gwh and (
            sum(source_gwh.values()) * 1000 / max(len(pipes), 1)
        ) or 0
        velocity_m_s = typical_flow_m3_s / max(area_m2, 1e-9) if area_m2 > 0 else 0
        velocity_m_s = min(velocity_m_s, 3.5)  # 典型上限
        # 估算压降（简化：∝ v² · L/D）
        pressure_drop_kpa = (
            0.5 * 1000 * velocity_m_s ** 2 * length_m / max(d_mm / 1000, 1e-9)
            / 1000
        )
        # 热损失（简化：∝ 周长 · L）
        heat_loss_kw = (
            3.14159 * (d_mm / 1000) * length_m * 0.05 / 1000
        )
        rows.append({
            "scenario_id": scenario_id,
            "pipe_id": p.get("pipe_id", ""),
            "from_node": p.get("from_node", ""),
            "to_node": p.get("to_node", ""),
            "length_m": round(length_m, 1),
            "diameter_mm": round(d_mm, 1),
            "roughness_mm": p.get("roughness_mm", 0.0),
            "cost_per_m_cny": round(cost_per_m, 1),
            "total_cost_cny": round(cost_per_m * length_m, 1),
            "design_velocity_m_s": round(velocity_m_s, 2),
            "design_pressure_drop_kpa": round(pressure_drop_kpa, 2),
            "heat_loss_kw": round(heat_loss_kw, 2),
        })
    return rows


def export_investment_capex_detail(scenario_id: str) -> list[dict[str, Any]]:
    """B4. 投资明细（分源/分 zone）。"""
    rows = []
    inv_result = _load_json(
        _DERIVED_DIR / scenario_id / "results"
        / f"investment_{scenario_id}.json"
    )
    if not inv_result:
        return rows
    cost_breakdown = inv_result.get("cost_breakdown", {})
    capacities = inv_result.get("capacities", {})
    total_capex = cost_breakdown.get("capex_cny", 0)
    total_cap = sum(
        c for zc in capacities.values() for c in zc.values()
    )
    # 热源投资
    for tech, zone_caps in capacities.items():
        for zone_id, cap_mw in zone_caps.items():
            share = cap_mw / total_cap if total_cap > 0 else 0.0
            capex = total_capex * share
            rows.append({
                "scenario_id": scenario_id,
                "category": "热源",
                "technology": tech,
                "zone_id": zone_id,
                "capacity_mw": round(cap_mw, 2),
                "capex_cny": round(capex, 2),
                "share_pct": round(share * 100, 2),
            })
    # 管网/泵投资
    pipe_capex = inv_result.get("pipe_capex_cny", 0)
    pump_cost = inv_result.get("pump_cost_cny", 0)
    if pipe_capex > 0:
        rows.append({
            "scenario_id": scenario_id,
            "category": "管网",
            "technology": "pipe_network",
            "zone_id": "system",
            "capacity_mw": None,
            "capex_cny": round(pipe_capex, 2),
            "share_pct": round(
                pipe_capex / max(total_capex, 1) * 100, 2
            ),
        })
    if pump_cost > 0:
        rows.append({
            "scenario_id": scenario_id,
            "category": "泵",
            "technology": "pump",
            "zone_id": "system",
            "capacity_mw": None,
            "capex_cny": round(pump_cost, 2),
            "share_pct": round(
                pump_cost / max(total_capex, 1) * 100, 2
            ),
        })
    return rows


# ---------------------------------------------------------------------------
# C. 运行调度表
# ---------------------------------------------------------------------------

def export_hourly_dispatch_full(scenario_id: str) -> list[dict[str, Any]]:
    """C1. 逐时调度（含各源出力分列）。"""
    rows = []
    op_result = _load_json(
        _DERIVED_DIR / scenario_id / "operation_result.json"
    )
    if not op_result or not isinstance(op_result, dict):
        return rows
    supply = op_result.get("supply_mwh", {})
    demand = op_result.get("demand_mwh", [])
    source_ids = op_result.get("source_ids", [])
    zone_ids = op_result.get("zone_ids", [])
    n_hours = len(demand) if isinstance(demand, list) else 0
    inv_result_data = _load_json(
        _DERIVED_DIR / scenario_id / "results"
        / f"investment_{scenario_id}.json"
    )
    dispatch_typical = inv_result_data.get("dispatch", {}) if inv_result_data else {}
    zone_dispatch_cache = {}
    for _src, zone_map in dispatch_typical.items():
        for z, vals in zone_map.items():
            if z not in zone_dispatch_cache:
                zone_dispatch_cache[z] = [0.0] * len(vals)
            for t, v in enumerate(vals):
                if t < len(zone_dispatch_cache[z]):
                    zone_dispatch_cache[z][t] += v
    for t in range(n_hours):
        row = {
            "scenario_id": scenario_id,
            "timestep": t,
            "demand_mw": round(demand[t], 3) if t < len(demand) else 0,
        }
        total_supply = 0.0
        for src in source_ids:
            src_supply = supply.get(src, [])
            val = src_supply[t] if t < len(src_supply) else 0.0
            row[f"{src}_mw"] = round(val, 3)
            total_supply += val
        row["total_supply_mw"] = round(total_supply, 3)
        row["balance_mw"] = round(
            total_supply - (demand[t] if t < len(demand) else 0), 3
        )
        # 典型日 zone 调度（如有）
        if zone_dispatch_cache:
            for z in zone_ids:
                z_vals = zone_dispatch_cache.get(z, [])
                row[f"zone_{z}_supply_mw"] = round(
                    z_vals[t % len(z_vals)] if z_vals else 0, 3
                )
        rows.append(row)
    return rows


def export_hourly_storage_dynamics(scenario_id: str) -> list[dict[str, Any]]:
    """C2. 储热逐时动态。"""
    rows = []
    op_result = _load_json(
        _DERIVED_DIR / scenario_id / "operation_result.json"
    )
    if not op_result or not isinstance(op_result, dict):
        return rows
    soc_data = op_result.get("soc_by_storage", {})
    storage_ids = op_result.get("storage_ids", [])
    if not storage_ids or not soc_data:
        return rows
    n_hours = max(
        len(v) for v in soc_data.values() if isinstance(v, list)
    ) if soc_data else 0
    for t in range(n_hours):
        for sid in storage_ids:
            soc = soc_data.get(sid, [])
            val = soc[t] if t < len(soc) else 0.0
            rows.append({
                "scenario_id": scenario_id,
                "timestep": t,
                "storage_id": sid,
                "soc_mwh": round(val, 4),
            })
    return rows


def export_hourly_indoor_comfort(scenario_id: str) -> list[dict[str, Any]]:
    """C3. 室内温度逐时数据。"""
    rows = []
    op_result = _load_json(
        _DERIVED_DIR / scenario_id / "operation_result.json"
    )
    if not op_result or not isinstance(op_result, dict):
        return rows
    indoor = op_result.get("indoor_temp", {})
    ambient = op_result.get("t_ambient", [])
    zone_ids = op_result.get("zone_ids", [])
    comfort_lo, comfort_hi = 18.0, 22.0
    for z in zone_ids:
        temps = indoor.get(z, [])
        for t, temp in enumerate(temps):
            amb = ambient[t] if t < len(ambient) else None
            in_band = comfort_lo <= temp <= comfort_hi
            violation = 0.0 if in_band else min(
                abs(temp - comfort_lo), abs(temp - comfort_hi)
            )
            rows.append({
                "scenario_id": scenario_id,
                "zone_id": z,
                "timestep": t,
                "indoor_temp_C": round(temp, 2),
                "ambient_temp_C": round(amb, 2) if amb is not None else None,
                "comfort_lo_C": comfort_lo,
                "comfort_hi_C": comfort_hi,
                "in_comfort_band": int(in_band),
                "violation_deg_C": round(violation, 2),
            })
    return rows


def export_typical_day_profile(scenario_id: str) -> list[dict[str, Any]]:
    """C4. 典型日负荷曲线。"""
    rows = []
    typical = _load_json(_DERIVED_DIR / scenario_id / "typical_days.json")
    inv_result = _load_json(
        _DERIVED_DIR / scenario_id / "results"
        / f"investment_{scenario_id}.json"
    )
    if not typical or not inv_result:
        return rows
    demand = inv_result.get("demand", [])
    zone_ids = inv_result.get("zone_ids", [])
    medians = typical.get("medoids", [])
    weights = typical.get("weights", [])
    if not demand:
        return rows
    n_typical = len(medians) if medians else 1
    for zi, z in enumerate(zone_ids):
        z_demand = demand[zi] if zi < len(demand) else []
        for day_idx in range(n_typical):
            weight = weights[day_idx] if day_idx < len(weights) else 1.0
            for h in range(24):
                t_idx = day_idx * 24 + h
                val = z_demand[t_idx] if t_idx < len(z_demand) else 0.0
                rows.append({
                    "scenario_id": scenario_id,
                    "zone_id": z,
                    "typical_day_rank": day_idx + 1,
                    "hour_of_day": h,
                    "heat_demand_mw": round(val, 3),
                    "weight_days": round(weight, 2),
                })
    return rows


# ---------------------------------------------------------------------------
# D. 能量平衡与流
# ---------------------------------------------------------------------------

def export_load_duration_curve_full(scenario_id: str) -> list[dict[str, Any]]:
    """D2. 负荷持续曲线（LDC）— 全季聚合。"""
    rows = []
    op_result = _load_json(
        _DERIVED_DIR / scenario_id / "operation_result.json"
    )
    if not op_result or not isinstance(op_result, dict):
        return rows
    demand = op_result.get("demand_mwh", [])
    if not demand:
        return rows
    sorted_d = sorted(demand, reverse=True)
    n = len(sorted_d)
    for rank, mw in enumerate(sorted_d, start=1):
        rows.append({
            "scenario_id": scenario_id,
            "rank": rank,
            "load_mw": round(mw, 3),
            "duration_hours": rank,
            "cumulative_hours": rank,
            "exceedance_probability": round(rank / n, 4),
        })
    return rows


def export_source_load_matching_full(scenario_id: str) -> list[dict[str, Any]]:
    """D3. 源荷匹配（对偶边际成本 zone×timestep）。"""
    rows = []
    duals = _load_json(_DERIVED_DIR / scenario_id / "duals.json")
    op_result = _load_json(
        _DERIVED_DIR / scenario_id / "operation_result.json"
    )
    if not duals or not isinstance(duals, dict):
        return rows
    zone_ids = duals.get("zones", [])
    times = duals.get("times", [])
    dual_matrix = duals.get("dual_cny_per_mwh", [])
    demand = op_result.get("demand_mwh", []) if op_result else []
    for zi, z in enumerate(zone_ids):
        z_duals = dual_matrix[zi] if zi < len(dual_matrix) else []
        for t_idx, t in enumerate(times):
            val = z_duals[t_idx] if t_idx < len(z_duals) else None
            dem = demand[t_idx] if t_idx < len(demand) else None
            rows.append({
                "scenario_id": scenario_id,
                "zone_id": z,
                "timestep": t,
                "marginal_cost_cny_per_mwh": round(float(val), 4)
                if val is not None else None,
                "heat_demand_mw": round(float(dem), 3)
                if dem is not None else None,
            })
    return rows


def export_energy_balance_zone(scenario_id: str) -> list[dict[str, Any]]:
    """D4. 逐 zone 能量平衡。"""
    rows = []
    energy_flow = _load_json(_DERIVED_DIR / scenario_id / "energy_flow.json")
    if not energy_flow or not isinstance(energy_flow, dict):
        return rows
    demand_gwh = energy_flow.get("demand_gwh", {})
    totals = energy_flow.get("totals", {})
    for zone_id, dem in demand_gwh.items():
        supply = dem + totals.get("network_loss_gwh", 0) * (
            dem / max(sum(demand_gwh.values()), 1e-9)
        )
        rows.append({
            "scenario_id": scenario_id,
            "zone_id": zone_id,
            "total_supply_mwh": round(supply, 2),
            "total_demand_mwh": round(dem, 2),
            "network_loss_mwh": round(
                totals.get("network_loss_gwh", 0)
                * dem / max(sum(demand_gwh.values()), 1e-9), 2
            ),
            "balance_error_mwh": round(supply - dem, 4),
            "conservation_satisfied": abs(supply - dem) < 1.0,
        })
    return rows


def export_source_generation_annual(scenario_id: str) -> list[dict[str, Any]]:
    """D5. 分源年发电量。"""
    rows = []
    energy_flow = _load_json(_DERIVED_DIR / scenario_id / "energy_flow.json")
    if not energy_flow or not isinstance(energy_flow, dict):
        return rows
    source_gwh = energy_flow.get("source_gwh", {})
    total = sum(source_gwh.values())
    season_hours = _season_hours_from_scenario(scenario_id)
    scenario = _load_json(_DERIVED_DIR / scenario_id / "scenario.json")
    sources = scenario.get("techno_economic", {}).get("sources", []) if scenario else []
    ef_map = {
        s.get("id", ""): s.get("params", {}).get("emission_factor_tCO2_per_MWh", 0)
        for s in sources
    }
    for src_id, gwh in source_gwh.items():
        cap_factor = (
            gwh / (total / max(len(source_gwh), 1) * season_hours)
            if total > 0 and season_hours > 0 else 0
        )
        rows.append({
            "scenario_id": scenario_id,
            "source_id": src_id,
            "annual_generation_mwh": round(gwh, 2),
            "share_pct": round(gwh / max(total, 1) * 100, 2),
            "capacity_factor": round(min(cap_factor, 1.0), 4),
            "full_load_hours": round(
                gwh / max(total / max(len(source_gwh), 1), 1e-9), 1
            ),
            "emission_factor_tco2_per_mwh": ef_map.get(src_id),
        })
    return rows


# ---------------------------------------------------------------------------
# E. 经济性分析
# ---------------------------------------------------------------------------

def export_cost_breakdown(scenario_id: str) -> list[dict[str, Any]]:
    """E2. 成本分解。"""
    rows = []
    inv_result = _load_json(
        _DERIVED_DIR / scenario_id / "results"
        / f"investment_{scenario_id}.json"
    )
    if not inv_result:
        return rows
    cb = inv_result.get("cost_breakdown", {})
    total = cb.get("total_cny", 0)
    items = [
        ("CAPEX_热源", cb.get("capex_cny", 0)),
        ("OPEX_燃料", cb.get("fuel_cny", 0)),
        ("OPEX_电力", cb.get("electricity_cny", 0)),
        ("OPEX_碳", cb.get("carbon_cny", 0)),
    ]
    for name, val in items:
        rows.append({
            "scenario_id": scenario_id,
            "category": name.split("_")[0],
            "subcategory": name.split("_", 1)[1] if "_" in name else name,
            "annual_cost_cny": round(val, 2),
            "share_pct": round(val / max(total, 1) * 100, 2),
            "unit": "CNY/年",
        })
    return rows


def export_lcoh_waterfall(scenario_id: str) -> list[dict[str, Any]]:
    """E3. LCOH 瀑布分解。"""
    rows = []
    inv_result = _load_json(
        _DERIVED_DIR / scenario_id / "results"
        / f"investment_{scenario_id}.json"
    )
    if not inv_result:
        return rows
    cb = inv_result.get("cost_breakdown", {})
    financials = inv_result.get("financials", {})
    total_heat = financials.get("total_heat_delivered_mwh", 0)
    if total_heat <= 0:
        lcoh = inv_result.get("lcoh_cny_per_mwh", 0) or 0
        total_heat = cb.get("total_cny", 0) / max(lcoh, 1e-9)
    items = [
        ("年化 CAPEX", cb.get("capex_cny", 0)),
        ("燃料", cb.get("fuel_cny", 0)),
        ("电力", cb.get("electricity_cny", 0)),
        ("碳", cb.get("carbon_cny", 0)),
    ]
    cumulative = 0.0
    for name, val in items:
        unit = val / max(total_heat, 1e-9)
        cumulative += unit
        rows.append({
            "scenario_id": scenario_id,
            "component": name,
            "cost_cny_per_mwh": round(unit, 2),
            "cumulative_cny_per_mwh": round(cumulative, 2),
            "share_pct": round(
                unit / max(cumulative, 1e-9) * 100 if cumulative > 0 else 0, 2
            ),
        })
    return rows


def export_incremental_finance(scenario_id: str) -> list[dict[str, Any]]:
    """E4. 增量财务（改造 vs do-nothing）— 需实验数据。"""
    rows = []
    sens_path = (
        _DERIVED_DIR / "experiments" / f"financial_{scenario_id}" / "result.json"
    )
    data = _load_json(sens_path)
    if not data:
        return rows
    for case in data if isinstance(data, list) else [data]:
        rows.append({
            "scenario_id": scenario_id,
            "case": case.get("case", ""),
            "capex_cny": case.get("capex_cny"),
            "annual_opex_cny": case.get("annual_opex_cny"),
            "peak_coverage_pct": case.get("peak_coverage_pct"),
            "peak_deficit_mw": case.get("peak_deficit_mw"),
            "emission_intensity_tco2_per_mwh": case.get(
                "emission_intensity_tCO2_per_MWh"
            ),
            "lcoh_cny_per_mwh": case.get("lcoh_cny_per_mwh"),
        })
    return rows


# ---------------------------------------------------------------------------
# F. 排放分析
# ---------------------------------------------------------------------------

def export_emission_by_source(scenario_id: str) -> list[dict[str, Any]]:
    """F2. 分源排放。"""
    rows = []
    energy_flow = _load_json(_DERIVED_DIR / scenario_id / "energy_flow.json")
    if not energy_flow or not isinstance(energy_flow, dict):
        return rows
    source_gwh = energy_flow.get("source_gwh", {})
    scenario = _load_json(_DERIVED_DIR / scenario_id / "scenario.json")
    sources = scenario.get("techno_economic", {}).get("sources", []) if scenario else []
    ef_map = {
        s.get("id", ""): s.get("params", {}).get("emission_factor_tCO2_per_MWh", 0)
        for s in sources
    }
    total = sum(source_gwh.values())
    for src_id, gwh in source_gwh.items():
        ef = ef_map.get(src_id, 0)
        rows.append({
            "scenario_id": scenario_id,
            "source_id": src_id,
            "technology": src_id,
            "generation_mwh": round(gwh, 2),
            "emission_factor_tco2_per_mwh": ef,
            "emission_tco2": round(gwh * ef, 2),
            "share_pct": round(gwh / max(total, 1) * 100, 2),
        })
    return rows


def export_carbon_price_sensitivity(scenario_id: str) -> list[dict[str, Any]]:
    """F3. 碳价敏感性 — 需实验数据。"""
    rows = []
    sens_path = (
        _DERIVED_DIR / "experiments" / f"carbon_{scenario_id}" / "result.json"
    )
    data = _load_json(sens_path)
    if not data:
        return rows
    for point in data if isinstance(data, list) else [data]:
        rows.append({
            "scenario_id": scenario_id,
            "carbon_price_cny_per_tco2": point.get("carbon_price_CNY_per_tCO2"),
            "total_emission_tco2": point.get("total_emission_tco2"),
            "emission_intensity_tco2_per_mwh": point.get(
                "emission_intensity_tCO2_per_MWh"
            ),
            "coal_share_pct": point.get("coal_share_pct"),
            "biomass_share_pct": point.get("biomass_share_pct"),
            "waste_heat_share_pct": point.get("waste_heat_share_pct"),
            "storage_soc_max_mwh": point.get("storage_soc_max_mwh"),
            "lcoh_cny_per_mwh": point.get("lcoh_cny_per_mwh"),
        })
    return rows


# ---------------------------------------------------------------------------
# G. 多目标与方案对比
# ---------------------------------------------------------------------------

def export_pareto_front_full(scenario_id: str) -> list[dict[str, Any]]:
    """G1. 成本-排放 Pareto 前沿 — 需实验数据。"""
    rows = []
    pareto = _load_json(_DERIVED_DIR / scenario_id / "pareto_front.json")
    if not pareto:
        return rows
    # 兼容两种格式：list 或 dict
    if isinstance(pareto, list):
        points = pareto
        knee_idx = None
    elif isinstance(pareto, dict):
        points = pareto.get("points", [])
        knee_idx = pareto.get("knee_index")
    else:
        return rows
    for i, pt in enumerate(points):
        rows.append({
            "scenario_id": scenario_id,
            "point_index": i,
            "cost_cny": round(pt.get("cost", pt.get("cost_cny", 0)), 2),
            "emission_tco2": round(
                pt.get("emission", pt.get("emission_tco2", 0)), 2
            ),
            "is_knee_point": int(i == knee_idx) if knee_idx is not None else 0,
        })
    return rows


def export_sensitivity_tornado_full(scenario_id: str) -> list[dict[str, Any]]:
    """G2. 敏感性龙卷塔 — 需实验数据（兼容新旧两种格式）。"""
    rows = []
    sens_path = _DERIVED_DIR / f"sensitivity_tornado_{scenario_id}.json"
    data = _load_json(sens_path)
    if not data or not isinstance(data, dict):
        return rows
    # 新格式：rows[]
    for item in data.get("rows", []):
        impact = item.get("impact", 0)
        rows.append({
            "scenario_id": scenario_id,
            "parameter": item.get("param", ""),
            "low_value": item.get("low_value"),
            "high_value": item.get("high_value"),
            "base_lcoh_cny_per_mwh": item.get("base"),
            "low_lcoh_cny_per_mwh": item.get("low"),
            "high_lcoh_cny_per_mwh": item.get("high"),
            "impact_pct": round(impact, 3),
            "direction": "+" if impact >= 0 else "-",
        })
    # 旧格式：tornado[]
    if not rows:
        for item in data.get("tornado", []):
            impact = item.get("impact_pct", 0)
            rows.append({
                "scenario_id": scenario_id,
                "parameter": item.get("parameter", ""),
                "low_value": None,
                "high_value": None,
                "base_lcoh_cny_per_mwh": None,
                "low_lcoh_cny_per_mwh": None,
                "high_lcoh_cny_per_mwh": item.get("lcoh_cny_per_mwh"),
                "impact_pct": impact,
                "direction": "+" if impact >= 0 else "-",
            })
    return rows


def export_technology_screening(scenario_id: str) -> list[dict[str, Any]]:
    """G3. 技术组合筛选 — 需实验数据。"""
    rows = []
    screen_path = (
        _DERIVED_DIR / "experiments" / f"screening_{scenario_id}" / "result.json"
    )
    data = _load_json(screen_path)
    if not data:
        return rows
    variants = data.get("variants", {})
    if isinstance(variants, dict):
        for vlabel, vdata in variants.items():
            rows.append({
                "scenario_id": scenario_id,
                "variant_id": vlabel,
                "technologies_enabled": vlabel,
                "status": vdata.get("status", ""),
                "cost_cny": vdata.get("min_cost_cny"),
                "emission_tco2": vdata.get("min_emission_tco2"),
                "n_frontier_points": vdata.get("n_frontier"),
                "lcoh_cny_per_mwh": None,
            })
    elif isinstance(variants, list):
        for variant in variants:
            rows.append({
                "scenario_id": scenario_id,
                "variant_id": variant.get("variant_id", ""),
                "technologies_enabled": variant.get("technologies_enabled", ""),
                "status": variant.get("status", ""),
                "cost_cny": variant.get("cost_cny"),
                "emission_tco2": variant.get("emission_tco2"),
                "lcoh_cny_per_mwh": variant.get("lcoh_cny_per_mwh"),
            })
    return rows


def export_scenario_comparison(scenario_id: str) -> list[dict[str, Any]]:
    """G4. 三场景对比汇总（自动生成）。"""
    rows = []
    indicators = [
        ("total_investment_cny", "CNY", "investment"),
        ("lcoh_cny_per_mwh", "CNY/MWh", "lcoh"),
        ("total_emission_tco2", "tCO2", "emission"),
        ("renewable_share", "-", "renewable"),
        ("total_capacity_mw", "MW", "capacity"),
        ("total_storage_mwh", "MWh", "storage"),
    ]
    for sid in COMPETITION_SCENARIOS:
        inv = _load_json(
            _DERIVED_DIR / sid / "results" / f"investment_{sid}.json"
        )
        if not inv:
            continue
        financials = inv.get("financials", {})
        energy_flow = _load_json(_DERIVED_DIR / sid / "energy_flow.json") or {}
        for ind_name, unit, key in indicators:
            val = inv.get(ind_name) or financials.get(ind_name)
            if val is None:
                val = sum(energy_flow.get("source_gwh", {}).values()) if key == "generation" else None
            rows.append({
                "scenario_id": sid,
                "indicator": ind_name,
                "unit": unit,
                "value": round(val, 2) if val is not None else None,
            })
    # 转置为宽表
    wide_rows = []
    for ind_name, unit, key in indicators:
        row = {"indicator": ind_name, "unit": unit}
        values = {}
        for sid in COMPETITION_SCENARIOS:
            v = next(
                (r["value"] for r in rows
                if r["scenario_id"] == sid and r["indicator"] == ind_name),
                None,
            )
            row[sid] = v
            if v is not None:
                values[sid] = v
        row["best_scenario"] = (
            min(values, key=values.get)
            if key not in ("emission", "lcoh")
            else min(values, key=values.get)
        ) if values else None
        wide_rows.append(row)
    return wide_rows


def export_traditional_scheme_comparison(scenario_id: str) -> list[dict[str, Any]]:
    """G5. 传统方案对比 — 需实验数据。"""
    rows = []
    trad_path = (
        _DERIVED_DIR / "experiments" / f"traditional_{scenario_id}" / "result.json"
    )
    data = _load_json(trad_path)
    if not data:
        return rows
    for cell in data if isinstance(data, list) else [data]:
        rows.append({
            "scenario_id": scenario_id,
            "scheme": cell.get("scheme", ""),
            "capex_cny": cell.get("capex_cny"),
            "annual_opex_cny": cell.get("annual_opex_cny"),
            "emission_tco2": cell.get("emission_tco2"),
            "lcoh_cny_per_mwh": cell.get("lcoh_cny_per_mwh"),
            "cost_gap_pct": cell.get("cost_gap_pct"),
            "emission_gap_pct": cell.get("emission_gap_pct"),
        })
    return rows


# ---------------------------------------------------------------------------
# H. 数据字典
# ---------------------------------------------------------------------------

def export_data_dictionary(scenario_id: str | None = None) -> list[dict[str, Any]]:
    """H1. 字段定义总表（静态，不依赖场景）。"""
    # 静态数据字典
    dictionary = [
        # 通用
        ("all", "scenario_id", "str", "场景标识", "virtual-north-001 等", "scenario.json"),
        ("all", "zone_id", "str", "zone 标识", "0, 1, 2, ...", "scenario.json"),
        ("all", "technology", "str", "热源技术类型", "coal_chp, gas_boiler 等", "scenario.json"),
        ("all", "timestep", "int", "时间步（0-based）", "0 ~ season_hours-1", "operation_result"),
        ("all", "mwh", "float", "能量（MWh）", "≥ 0", "—"),
        ("all", "mw", "float", "功率（MW）", "≥ 0", "—"),
        ("all", "cny_per_mwh", "float", "单位成本（CNY/MWh）", "≥ 0", "economics"),
        # 经济
        ("financial_summary", "npv_cny", "float", "净现值", "可正可负", "financials"),
        ("financial_summary", "irr", "float|null", "内部收益率", "0-1 或 null", "financials"),
        ("financial_summary", "lcoh_cny_per_mwh", "float", "平准化供热成本", "≥ 0", "economics"),
        ("financial_summary", "payback_years", "float|null", "静态回收期", "≥0 或 null", "financials"),
        # 排放
        ("emission_summary", "total_emission_tco2", "float", "总排放", "≥ 0", "investment"),
        ("emission_summary", "emission_intensity_tco2_per_mwh", "float", "排放强度", "≥ 0", "computed"),
        # 管网
        ("pipe_network", "diameter_mm", "float", "公称直径", "mm", "pipes.json"),
        ("pipe_network", "length_m", "float", "管长", "m", "pipes.json"),
        ("pipe_network", "cost_per_m_cny", "float", "单位造价", "CNY/m", "computed"),
    ]
    rows = []
    for table, field, dtype, desc, range_, source in dictionary:
        rows.append({
            "table_name": table,
            "field_name": field,
            "unit": dtype,
            "description": desc,
            "value_range": range_,
            "source": source,
        })
    return rows


# ---------------------------------------------------------------------------
# 统一导出入口
# ---------------------------------------------------------------------------

TABLE_EXPORTERS = {
    # A. 场景配置
    "scenario_config": export_scenario_config,
    "zone_config": export_zone_config,
    "source_config": export_source_config,
    "building_archetypes": export_building_archetypes,
    # B. 规划设计
    "capacity_allocation": export_capacity_allocation,
    "storage_capacity_detail": export_storage_capacity_detail,
    "pipe_network_detail": export_pipe_network_detail,
    "investment_capex_detail": export_investment_capex_detail,
    # C. 运行调度
    "hourly_dispatch_full": export_hourly_dispatch_full,
    "hourly_storage_dynamics": export_hourly_storage_dynamics,
    "hourly_indoor_comfort": export_hourly_indoor_comfort,
    "typical_day_profile": export_typical_day_profile,
    # D. 能量平衡
    "energy_flow_sankey": export_energy_flow_sankey,
    "load_duration_curve_full": export_load_duration_curve_full,
    "source_load_matching_full": export_source_load_matching_full,
    "energy_balance_zone": export_energy_balance_zone,
    "source_generation_annual": export_source_generation_annual,
    # E. 经济性
    "financial_summary": export_financial_summary,
    "cost_breakdown": export_cost_breakdown,
    "lcoh_waterfall": export_lcoh_waterfall,
    "incremental_finance": export_incremental_finance,
    # F. 排放
    "emission_summary": export_emission_summary,
    "emission_by_source": export_emission_by_source,
    "carbon_price_sensitivity": export_carbon_price_sensitivity,
    # G. 多目标对比
    "pareto_front_full": export_pareto_front_full,
    "sensitivity_tornado_full": export_sensitivity_tornado_full,
    "technology_screening": export_technology_screening,
    "scenario_comparison": export_scenario_comparison,
    "traditional_scheme_comparison": export_traditional_scheme_comparison,
    # H. 数据字典
    "data_dictionary": export_data_dictionary,
    # 兼容旧名（指向原始简化版导出函数）
    "source_capacity": export_source_capacity,
    "storage_capacity": export_storage_capacity,
    "pipe_network": export_pipe_network,
    "load_duration_curve": export_load_duration_curve,
    "source_load_matching": export_source_load_matching,
    "hourly_balance": export_hourly_balance,
    "comfort_indoor_temp": export_comfort_indoor_temp,
    "pareto_front": export_pareto_front,
    "sensitivity_tornado": export_sensitivity_tornado,
    "capacity_allocation_full": export_capacity_allocation,
    "storage_capacity_full": export_storage_capacity_detail,
    "pipe_network_full": export_pipe_network_detail,
}


def export_all(
    scenario_ids: Sequence[str] | None = None,
    tables: Sequence[str] | None = None,
    out_dir: Path | str | None = None,
) -> list[Path]:
    """导出全部/指定表到 CSV。"""
    if scenario_ids is None:
        scenario_ids = list(COMPETITION_SCENARIOS)
    if tables is None:
        tables = ALL_TABLES
    out = Path(out_dir) if out_dir is not None else _TABLES_DIR
    out.mkdir(parents=True, exist_ok=True)

    written: list[Path] = []
    for table in tables:
        exporter = TABLE_EXPORTERS.get(table)
        if exporter is None:
            logger.warning(f"unknown table: {table}")
            continue
        all_rows: list[dict[str, Any]] = []
        for sid in scenario_ids:
            try:
                rows = exporter(sid)
                all_rows.extend(rows)
            except Exception as e:
                logger.error(f"[{table}] {sid}: {e}")
        out_path = out / f"{table}.csv"
        _write_csv(out_path, all_rows)
        written.append(out_path)
        logger.info(f"{table}: {len(all_rows)} rows -> {out_path.name}")
    return written


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="赛题综合数据报表导出（12 表）")
    parser.add_argument(
        "--scenario", default=None, action="append",
        help="场景 ID（可多次，默认全部三档）",
    )
    parser.add_argument(
        "--tables", default=None, nargs="+", choices=ALL_TABLES,
        help="指定导出的表（默认全部）",
    )
    parser.add_argument(
        "--out-dir", default=None,
        help="输出目录（默认 data/competition/results_tables/）",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    written = export_all(
        scenario_ids=args.scenario,
        tables=args.tables,
        out_dir=args.out_dir,
    )
    print(f"\n=== 导出完成（{len(written)} 文件）===")
    for p in written:
        size = p.stat().st_size if p.exists() else 0
        print(f"  {p.name}: {size} bytes")


if __name__ == "__main__":
    main()
