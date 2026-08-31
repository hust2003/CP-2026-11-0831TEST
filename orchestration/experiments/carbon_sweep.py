"""碳价敏感性 sweep（experiment="carbon-sweep"）——碳价-排放/余热/储热响应。

叙事短板修复实验：north-waste 档（工业余热 500 MW + 跨季储热 250 GWh +
include_summer_periods）在碳价 80 元/tCO2 下运行成本比 north 低 37%、
余热占比 21.3%，但排放可能反升——碳价 80 下 LP 用煤电替代生物质（余热
零排放被煤电正排放抵消）。假设：碳价提高 → 煤电减排、余热/储热/生物质
占比上升 → 排放强度下降。本实验扫描碳价档位验证假设并定位减排兑现点。

每碳价求解链（sensitivity_sweep 同扰动机制 + I-1 两阶段入口）::

    深拷贝 scenario.json → economic.carbon_price_CNY_per_tCO2 = price
    → 写入克隆场景目录 data/derived/{clone_id}/scenario.json
      （clone_id = carbon_{scenario}_cp{price}，gitignore 不落盘污染；
       克隆而非临时文件——run_operation_pipeline 从场景路径读 config，
       运行 LP 的碳价成本项必须用扰动后碳价）
    → run_scenario_pipeline（典型日聚类 + I-1 峰值日注入）
    → solve_investment（投资 LP → 容量/储热容量/初始 SOC/定径管径）
    → run_operation_pipeline（全季运行 LP，注入容量，return_model）
    → 指标：投资 objective/CAPEX、运行成本、emission_expr 实测排放、
      排放强度、LCOH、分源供热量占比、储热充放净流量 + SOC 摆幅

跨季储热识别口径：``seasonal_swing_ratio = (SOC_max − SOC_min) / 容量``
——接近 1 = 跨季大幅充放（夏季充、冬季放，C13），接近 0 = 日内小循环。

用法::

    uv run python -m orchestration.experiments.carbon_sweep \
        --scenario virtual-north-waste-001 --prices 80 200 500 --k 12

输出: ``data/derived/experiments/carbon_{scenario_id}/{result,meta}.json``
（experiment="carbon-sweep"，collect_results.py 统一契约）。
"""
from __future__ import annotations

import argparse
import copy
import functools
import json
import subprocess
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pyomo.environ as pyo

from orchestration.core.planning import (
    _extract_investment_outputs,
    run_operation_pipeline,
)
from thermanexus.data.paths import scenario_dir, scenario_path
from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization.investment import solve_investment
from thermanexus.optimization.objectives import build_emission_objective
from thermanexus.optimization.solver import invested_pipe_diameters_mm

_PROJECT_ROOT = Path(__file__).resolve().parents[2]

_DERIVED = _PROJECT_ROOT / "data" / "derived"
_DEFAULT_K = 12
_INV_TIMEOUT_S = 3600
_OP_TIMEOUT_S = 14000
_SOURCE_CATEGORIES = {
    "industrial_waste_heat": "waste_heat",  # 余热
    "coal_chp": "coal",                     # 煤
    "gas_boiler": "gas",                    # 气
    "biomass_boiler": "biomass",            # 生物质
}


def clone_id_for(scenario_id: str, price: float) -> str:
    """克隆场景目录 id：``carbon_{scenario_id}_cp{price}``。

    每个 (场景, 碳价) 独立目录——数组作业并行安全（互不覆盖、不碰原场景）。
    """
    return f"carbon_{scenario_id}_cp{int(price)}"


def perturb_carbon_price(data: dict[str, Any], price: float) -> dict[str, Any]:
    """深拷贝场景 dict 并绝对值覆盖碳价（sensitivity_sweep 同机制）。

    Parameters
    ----------
    data : dict
        场景 JSON dict（原对象不被修改）。
    price : float
        碳价 [元/tCO2]。

    Returns
    -------
    dict
        深拷贝且 ``economic.carbon_price_CNY_per_tCO2 == price`` 的场景 dict。

    Raises
    ------
    KeyError
        缺 ``economic`` 段（场景契约破坏）。
    """
    data = copy.deepcopy(data)
    data["economic"]["carbon_price_CNY_per_tCO2"] = price
    return data


def source_shares_pct(
    supply_by_source_mwh: Mapping[str, float], total_mwh: float
) -> dict[str, float]:
    """分源供热量占比 [%]（按供热量降序，保留 2 位小数）。"""
    if not supply_by_source_mwh:
        return {}
    if total_mwh <= 0.0:
        return dict.fromkeys(supply_by_source_mwh, 0.0)
    ordered = sorted(supply_by_source_mwh.items(), key=lambda kv: kv[1], reverse=True)
    return {
        str(k): round(float(v) / total_mwh * 100.0, 2) for k, v in ordered
    }


def emission_intensity(emission_tco2: float, heat_mwh: float) -> float | None:
    """排放强度 [tCO2/MWh]；供热量 <= 0 → None。"""
    if heat_mwh <= 0.0:
        return None
    return round(emission_tco2 / heat_mwh, 4)


def lcoh_cny_per_mwh(op_cost_cny: float, heat_mwh: float) -> float | None:
    """LCOH [CNY/MWh] = 全季运行成本 / 供热量（financial_compare 同口径）。"""
    if heat_mwh <= 0.0:
        return None
    return round(op_cost_cny / heat_mwh, 2)


def storage_summary(
    storage_capacities: Mapping[str, Mapping[str, float]],
    energy_flow: Mapping[str, Any],
    soc_series: Mapping[str, list[float]],
) -> dict[str, Any]:
    """储热聚合指标：容量/充放净流量/SOC 极值/季节摆幅比。

    Parameters
    ----------
    storage_capacities : Mapping
        投资 LP 储热容量 ``{storage: {zone: MWh}}``。
    energy_flow : Mapping
        ``run_operation_pipeline`` 的 ``energy_flow``（totals 段含
        storage_charge_mwh / storage_discharge_mwh；net = 放 − 充）。
    soc_series : Mapping
        运行 LP 逐时 SOC 轨迹（各储全区求和）``{storage: [MWh]}``。

    Returns
    -------
    dict
        ``capacity_mwh``（Σ 容量）、``charge_mwh`` / ``discharge_mwh`` /
        ``net_mwh``（全季充/放/净，净 = 放 − 充）、``soc_min_mwh`` /
        ``soc_max_mwh`` / ``soc_start_mwh`` / ``soc_end_mwh``（各储全区
        求和轨迹的极值与首末）、``seasonal_swing_ratio``（(max−min)/容量，
        容量 0 → None；≈1 = 跨季大幅充放，≈0 = 日内循环）。
    """
    capacity = sum(
        float(cap) for zc in storage_capacities.values() for cap in zc.values()
    )
    totals = energy_flow.get("totals") or {}
    charge = float(totals.get("storage_charge_mwh", 0.0) or 0.0)
    discharge = float(totals.get("storage_discharge_mwh", 0.0) or 0.0)
    # 系统总 SOC 轨迹 = 各储全区求和后再跨储求和（SOC 极值/首末取总量——
    # 与 capacity 总量同口径；逐储展平会取到首个储的首值，语义错误）
    n_t = max((len(s) for s in soc_series.values()), default=0)
    soc_total = [
        sum(series[t] for series in soc_series.values()) for t in range(n_t)
    ]
    out: dict[str, Any] = {
        "capacity_mwh": round(capacity, 2),
        "charge_mwh": round(charge, 2),
        "discharge_mwh": round(discharge, 2),
        "net_mwh": round(discharge - charge, 2),
    }
    if soc_total:
        out.update({
            "soc_min_mwh": round(min(soc_total), 2),
            "soc_max_mwh": round(max(soc_total), 2),
            "soc_start_mwh": round(soc_total[0], 2),
            "soc_end_mwh": round(soc_total[-1], 2),
        })
        if capacity > 0.0:
            out["seasonal_swing_ratio"] = round(
                (max(soc_total) - min(soc_total)) / capacity, 4
            )
    else:
        out.update({
            "soc_min_mwh": 0.0, "soc_max_mwh": 0.0,
            "soc_start_mwh": 0.0, "soc_end_mwh": 0.0,
        })
    if capacity <= 0.0:
        out["seasonal_swing_ratio"] = None
    return out


def first_realization_price(
    intensity_by_price: Mapping[float, float],
    baseline_by_price: Mapping[float, float],
) -> float | None:
    """减排兑现碳价：north-waste 排放强度 ≤ north 基线的最小碳价。

    按碳价升序扫描（键序即档位序）；某碳价下实测强度 <= 基线强度即兑现
    （余热零排放 + 煤电减排压过替代效应）。永不兑现 → None。
    """
    for price in sorted(intensity_by_price):
        if price not in baseline_by_price:
            continue
        if intensity_by_price[price] <= baseline_by_price[price]:
            return price
    return None


def _git_meta() -> dict[str, Any]:
    """git commit + 工作区脏标记（meta.json 可追溯性）。"""
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, check=False,
        ).stdout.strip()
        dirty = bool(subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True, text=True, check=False,
        ).stdout.strip())
    except Exception:
        commit, dirty = "unknown", True
    return {"commit": commit, "dirty": dirty}


def _write_clone_scenario(scenario_id: str, price: float) -> Path:
    """深拷贝场景 → 改碳价 → 写入克隆目录，返回克隆 scenario.json 路径。"""
    src = scenario_path(scenario_id)
    if not src.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found at {src}")
    data = perturb_carbon_price(
        json.loads(src.read_text(encoding="utf-8")), price
    )
    clone_dir = scenario_dir(clone_id_for(scenario_id, price))
    clone_dir.mkdir(parents=True, exist_ok=True)
    path = clone_dir / "scenario.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _op_soc_series(op_model: pyo.ConcreteModel) -> dict[str, list[float]]:
    """运行 LP 逐时 SOC（各储全区求和）——跨季摆幅判据数据源。"""
    series: dict[str, list[float]] = {}
    if not (hasattr(op_model, "x_soc") and op_model.x_soc is not None):
        return series
    for s in op_model.S:
        series[str(s)] = [
            sum(float(pyo.value(op_model.x_soc[t, s, z]) or 0.0) for z in op_model.Z)
            for t in op_model.T
        ]
    return series


def run_price(
    scenario_id: str,
    price: float,
    k: int,
    inv_timeout_s: int,
    op_timeout_s: int,
) -> dict[str, Any]:
    """单碳价求解链：扰动场景 → 投资 LP → 全季运行 LP → 指标聚合。

    Returns
    -------
    dict
        碳价点结果（schema 见模块 docstring；求解失败时 status 透传、
        error 记录，不抛异常——单点失败不拖垮整档 sweep）。

    Raises
    ------
    FileNotFoundError
        场景 JSON 不存在。
    """
    import thermanexus.optimization.solver as _solver_mod

    clone_path = _write_clone_scenario(scenario_id, price)
    clone_id = clone_id_for(scenario_id, price)
    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(
        clone_id, scenario_path=clone_path, n_typical_days=k
    )
    config = pipeline.config

    # -- 投资 LP（I-1 统一入口：峰值日流量下限 + 定径） ----------------------
    sol_inv, inv_model = solve_investment(
        config, pipeline.model_input,
        peak_day_model_input=pipeline.peak_day_model_input,
        solver_timeout_s=inv_timeout_s,
        return_model=True,
    )
    if sol_inv.status not in ("ok", "optimal"):
        return {
            "carbon_price_CNY_per_tCO2": price,
            "status": sol_inv.status,
            "stage": "investment",
            "error": f"investment LP {sol_inv.status} "
                     f"{sol_inv.termination_condition}",
            "slack_report": sol_inv.slack_report,
        }
    capacities, storage_capacities, initial_soc = _extract_investment_outputs(
        inv_model
    )
    pipe_diameter_mm = invested_pipe_diameters_mm(inv_model) or None

    # -- 全季运行 LP（容量注入；op 求解超时经模块属性 patch 生效——
    #    planning.run_operation_pipeline 在函数内 import solve，调用时
    #    取到 partial；investment.solve 为模块级绑定不受影响）--------------
    _solver_mod.solve = functools.partial(
        _solver_mod.solve, solver_timeout_s=op_timeout_s
    )
    op = run_operation_pipeline(
        clone_id,
        capacities=capacities,
        storage_capacities=storage_capacities,
        initial_soc=initial_soc,
        pipe_diameter_mm=pipe_diameter_mm,
        return_model=True,
    )
    if op["status"] not in ("ok", "optimal"):
        return {
            "carbon_price_CNY_per_tCO2": price,
            "status": op["status"],
            "stage": "operation",
            "error": f"operation LP {op['status']}",
            "diagnosis": op.get("diagnosis"),
        }
    op_model = op["_op_model"]
    build_emission_objective(op_model, config)
    emission_tco2 = float(pyo.value(op_model.emission_expr))
    total_supply_mwh = float(op["total_supply_mwh"])
    op_objective = float(op["objective"])

    point: dict[str, Any] = {
        "carbon_price_CNY_per_tCO2": price,
        "status": "optimal",
        "investment": {
            "objective_cny": round(float(sol_inv.objective or 0.0), 2),
            "capex_cny": round(float(sol_inv.capex_CNY or 0.0), 2),
            "solver_time_s": round(sol_inv.solver_time_s, 1),
            "capacities": capacities,
            "storage_capacities": storage_capacities,
        },
        "operation": {
            "objective_cny": round(op_objective, 2),
            "solver_time_s": round(float(op["solver_time_s"]), 1),
            "total_supply_mwh": round(total_supply_mwh, 2),
            "emission_tco2": round(emission_tco2, 2),
            "emission_intensity_tco2_per_mwh": emission_intensity(
                emission_tco2, total_supply_mwh
            ),
            "lcoh_cny_per_mwh": lcoh_cny_per_mwh(op_objective, total_supply_mwh),
            "supply_by_source_mwh": {
                str(k): round(float(v), 2)
                for k, v in op["supply_by_source"].items()
            },
            "source_shares_pct": source_shares_pct(
                op["supply_by_source"], total_supply_mwh
            ),
            "storage": storage_summary(
                storage_capacities, op["energy_flow"] or {}, _op_soc_series(op_model)
            ),
        },
        "wall_clock_s": round(time.perf_counter() - t0, 1),
    }
    return point


def run_sweep(
    scenario_id: str,
    prices: list[float],
    k: int,
    inv_timeout_s: int,
    op_timeout_s: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """整档 sweep：逐碳价求解 → result.json + meta.json 落盘。

    Returns
    -------
    tuple[dict, dict]
        ``(result, meta)`` 已写盘（``experiments/carbon_{scenario_id}/``）。
    """
    t0 = time.perf_counter()
    points: list[dict[str, Any]] = []
    for price in prices:
        print(f"=== {scenario_id} carbon_price = {price} 元/tCO2 ===")
        point = run_price(scenario_id, price, k, inv_timeout_s, op_timeout_s)
        points.append(point)
        if point["status"] == "optimal":
            op = point["operation"]
            print(
                f"  status=optimal obj={op['objective_cny']/1e8:.2f}亿 "
                f"emission={op['emission_tco2']:.0f} tCO2 "
                f"intensity={op['emission_intensity_tco2_per_mwh']} "
                f"shares={op['source_shares_pct']}"
            )
        else:
            print(f"  status={point['status']} ({point.get('stage')}): "
                  f"{point.get('error')}")

    result = {
        "experiment": "carbon-sweep",
        "scenario_id": scenario_id,
        "k": k,
        "prices": prices,
        "n_optimal": sum(1 for p in points if p["status"] == "optimal"),
        "points": points,
        "notes": [
            "每碳价 = 深拷贝场景改 economic.carbon_price_CNY_per_tCO2 → 投资"
            "LP（solve_investment I-1：峰值日流量下限 + 定径）→ 全季运行 LP"
            "（run_operation_pipeline 注入容量；克隆场景目录保证运行 LP 碳价"
            "成本项用扰动后碳价）→ emission_expr 实测排放。",
            "碳价 80 = 场景基线档（克隆内容与原场景逐位一致）——该点结果可"
            "与既有 e2e 投资/运行解交叉核对。",
            "emission_intensity_tco2_per_mwh = 全季排放 / 总供热量；LCOH = "
            "运行成本 / 总供热量（financial_compare 同口径）。",
            "storage.seasonal_swing_ratio = (SOC_max − SOC_min)/容量：≈1 = "
            "跨季大幅充放（夏季充、冬季放，C13 语义），≈0 = 日内循环。",
            "north-waste 档减排兑现判据（跨场景）：同碳价下 north-waste 排放"
            "强度 ≤ north-001 基线强度——见 collect/报告层 first_realization_"
            "price。",
        ],
    }
    exp_dir = _DERIVED / "experiments" / f"carbon_{scenario_id}"
    exp_dir.mkdir(parents=True, exist_ok=True)
    (exp_dir / "result.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    meta = {
        "experiment": "carbon-sweep",
        "scenario_id": scenario_id,
        "params": {
            "k": k,
            "prices": prices,
            "inv_timeout_s": inv_timeout_s,
            "op_timeout_s": op_timeout_s,
        },
        "git": _git_meta(),
        "wall_clock_s": round(time.perf_counter() - t0, 1),
        "command": (
            f"carbon_sweep.py --scenario {scenario_id} "
            f"--prices {' '.join(str(p) for p in prices)} --k {k}"
        ),
    }
    (exp_dir / "meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return result, meta


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scenario", default="virtual-north-waste-001",
        help="场景 id（主目标 virtual-north-waste-001；可选三档）",
    )
    parser.add_argument(
        "--prices", nargs="+", type=float, default=[80.0, 200.0, 500.0],
        help="碳价档位 [元/tCO2]（默认 80 200 500）",
    )
    parser.add_argument("--k", type=int, default=_DEFAULT_K)
    parser.add_argument("--inv-timeout", type=int, default=_INV_TIMEOUT_S)
    parser.add_argument("--op-timeout", type=int, default=_OP_TIMEOUT_S)
    args = parser.parse_args()
    run_sweep(
        args.scenario, args.prices, args.k, args.inv_timeout, args.op_timeout
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
