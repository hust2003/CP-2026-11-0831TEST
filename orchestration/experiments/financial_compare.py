"""B2 口径扩展——改造 vs do-nothing 增量财务实验（IRR/NPV/回收期/减排量%）。

赛题评分点"经济性（投资回报）、环保性（碳减排）分析"——既有报告只有
LCOH。本实验补齐 IRR/NPV/回收期 + 减排量%，三档虚拟场景各跑一遍。

口径（调研结论 2026-08-16，见 result.json notes）
-------------------------------------------------
- **改造方案（最优方案）＝ 既有投资解 + 全季运行 LP**：
    capex   = ``results/investment_{id}.json`` 的 ``capex_cny``（源+管径+
              储热；三档均为 ``existing_first``，报告层已抵扣既有沉没容量，
              即新建净额）；
    opex    = 全季运行 LP objective（容量钉投资解，生产口径与 P1-3 同源）；
    排放    = 全季运行 LP ``emission_expr``（``build_emission_objective``
              实测，非成本比例估计）。
- **do-nothing 基线 ＝ 既有源照常运行（零新增投资）**：
    capex   = 0（既有沉没）；
    opex/排放 = 既有源逐时逐区 merit-order 满发调度直接计算——每小时每区
              按单位成本升序分配 ``min(demand, 既有容量)``；单位成本与 LP
              成本目标同公式（``fuel/eff + 碳价×ef/eff``，电网电源另加
              电网碳——本实验既有源为煤/气，走燃料分支）；
    受既有容量上限约束——无法满足全负荷（峰值缺口/覆盖% 记录于 result）。
- **增量现金流 = 改造 − do-nothing**（spec v2 §3.1 语义）：CF0 = −增量
  CAPEX；年现金流 = do-nothing OPEX − 改造 OPEX（正 = 年省）；IRR/NPV/
  静态/动态回收期复用 ``thermanexus.analysis.economics``（30 年重复 +
  残值 0 + 场景折现率，spec v2 P2）。
- **减排量% = (do-nothing 排放 − 改造排放) / do-nothing 排放**；另报
  等热服务强度（tCO2/MWh）作为辅助口径。
- 场景无既有源（south，greenfield）→ 增量退化为**全量口径**（纯成本流，
  NPV 为负成本口径、IRR/回收期 None）；减排% 无参照系（现状零排放）→ None。

为什么不复用 ``run_financial_analysis_pipeline``（planning.py:1265）：
其 do-nothing 基线 = ``{city}-legacy-001`` 兄弟场景（虚拟三档无此兄弟 →
自动降级全量口径、无 IRR），OPEX 为典型日投资 LP 年化口径（非全季运行
LP），且无排放项。故本脚本内实现增量口径（含减排）。

用法::

    uv run python -m orchestration.experiments.financial_compare --scenario virtual-north-001 --k 12

输出: ``data/derived/experiments/financial_{scenario_id}/result.json`` +
``meta.json``（与既有实验统一契约）。
"""
from __future__ import annotations

import argparse
import functools
import json
import subprocess
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pyomo.environ as pyo

from orchestration.core.planning import run_operation_pipeline
from thermanexus.analysis.economics import (
    financial_metrics,
    full_financial_metrics,
    incremental_cashflow_stream,
)
from thermanexus.data.pipeline import (
    assemble_model_input,
    run_scenario_pipeline,
)
from thermanexus.optimization._base_model import (
    _is_grid_electric,
    _resolve_fuel_cost,
)
from thermanexus.optimization.objectives import build_emission_objective

_PROJECT_ROOT = Path(__file__).resolve().parents[2]

_DERIVED = _PROJECT_ROOT / "data" / "derived"
_K = 12
_OP_TIMEOUT_S = 7200
_HORIZON_YEARS = 30


@dataclass
class DoNothingResult:
    """do-nothing（既有源照常运行）的聚合结果。

    Attributes
    ----------
    opex_cny : float
        全年运行成本 [CNY]（燃料 + 碳税，LP 成本目标同公式）。
    emission_tco2 : float
        全年碳排放 [tCO2]。
    served_heat_mwh : float
        既有源实际供给热量 [MWh]（受既有容量上限约束）。
    unmet_heat_mwh : float
        未满足负荷 [MWh]（需求 − 既有容量上限）。
    peak_gap_mw : float
        峰值容量缺口 [MW]（系统峰值负荷 − 既有总容量；>0 = 无法满足峰值）。
    peak_coverage_pct : float
        既有总容量 / 系统峰值负荷 [%]。
    """

    opex_cny: float
    emission_tco2: float
    served_heat_mwh: float
    unmet_heat_mwh: float
    peak_gap_mw: float
    peak_coverage_pct: float


def merit_order_existing_dispatch(
    existing_mw: Mapping[str, Mapping[str, float]],
    demand_mw: np.ndarray,
    tech_cost_cny_per_mwh: Mapping[str, float],
    tech_emission_tco2_per_mwh: Mapping[str, float],
) -> DoNothingResult:
    """既有源逐时逐区 merit-order 调度——do-nothing 运行成本/排放。

    每小时每区按单位成本升序分配 ``min(demand, 既有容量)``：既有源满发
    优先（成本最低者先出力），超出既有容量的需求计入 ``unmet_heat_mwh``。
    不做跨区输送假设（既有管网输配能力未建模——逐区独立调度为保守口径）。

    Parameters
    ----------
    existing_mw : Mapping[str, Mapping[str, float]]
        {技术: {zone 字符串 id: 既有容量 MW}}。
    demand_mw : np.ndarray
        逐时逐区热需求 [MW]，shape [T, Z]（zone 轴索引对应 str(索引)）。
    tech_cost_cny_per_mwh : Mapping[str, float]
        各技术单位成本 [CNY/MWh]（fuel/eff + 碳价×ef/eff，LP 同公式）。
    tech_emission_tco2_per_mwh : Mapping[str, float]
        各技术单位排放率 [tCO2/MWh]（ef/eff，LP 同公式）。

    Returns
    -------
    DoNothingResult
        聚合成本/排放/供热量/缺口。
    """
    zone_count = int(demand_mw.shape[1]) if demand_mw.ndim == 2 else 1
    order = sorted(tech_cost_cny_per_mwh, key=lambda i: tech_cost_cny_per_mwh[i])
    opex = 0.0
    emission = 0.0
    served = 0.0
    unmet = 0.0
    peak_total = 0.0
    existing_total = sum(
        float(cap) for zc in existing_mw.values() for cap in zc.values()
    )
    for t in range(int(demand_mw.shape[0])):
        total_t = 0.0
        for z in range(zone_count):
            d = float(demand_mw[t, z])
            total_t += d
            rem = d
            for i in order:
                cap = float(existing_mw.get(i, {}).get(str(z), 0.0))
                if cap <= 0.0 or rem <= 0.0:
                    continue
                x = min(cap, rem)
                opex += x * float(tech_cost_cny_per_mwh[i])
                emission += x * float(tech_emission_tco2_per_mwh[i])
                served += x
                rem -= x
            unmet += rem
        peak_total = max(peak_total, total_t)
    gap = peak_total - existing_total
    return DoNothingResult(
        opex_cny=opex,
        emission_tco2=emission,
        served_heat_mwh=served,
        unmet_heat_mwh=unmet,
        peak_gap_mw=max(gap, 0.0),
        peak_coverage_pct=(
            existing_total / peak_total * 100.0 if peak_total > 0.0 else 0.0
        ),
    )


def emission_reduction_pct(
    baseline_tco2: float, retrofit_tco2: float
) -> float | None:
    """减排量% = (do-nothing 排放 − 改造排放) / do-nothing 排放。

    do-nothing 排放为 0（无既有源）→ 无参照系，返回 None。
    """
    if baseline_tco2 <= 0.0:
        return None
    return (baseline_tco2 - retrofit_tco2) / baseline_tco2 * 100.0


def _metrics_dict(metrics: Any, cf0_cny: float, annual_net_cny: float) -> dict[str, Any]:
    """FinancialMetrics → 实验结果 dict（补 CF0/年现金流，全键可序列化）。"""
    return {
        **asdict(metrics),
        "cf0_cny": cf0_cny,
        "annual_net_cny": annual_net_cny,
    }


def incremental_financials(
    capex_retrofit: float,
    opex_retrofit: float,
    capex_dn: float,
    opex_dn: float,
    discount_rate: float,
    *,
    horizon_years: int = _HORIZON_YEARS,
) -> dict[str, Any]:
    """改造增量口径财务指标（改造 − do-nothing，spec v2 §3.1）。

    CF0 = −(改造 CAPEX − do-nothing CAPEX)；年现金流 = do-nothing OPEX −
    改造 OPEX（正 = 年省费用）。IRR/回收期复用 economics 纯函数；年现金流
    恒负（纯成本流）时 IRR/回收期为 None。

    Returns
    -------
    dict[str, Any]
        FinancialMetrics asdict + ``cf0_cny`` / ``annual_net_cny``。
    """
    stream = incremental_cashflow_stream(
        {"capex_cny": capex_retrofit, "opex_annual_cny": opex_retrofit},
        {"capex_cny": capex_dn, "opex_annual_cny": opex_dn},
        horizon_years=horizon_years,
    )
    metrics = financial_metrics(
        stream, discount_rate, caliber="incremental",
        horizon_years=horizon_years,
    )
    return _metrics_dict(metrics, cf0_cny=stream[0], annual_net_cny=stream[1])


def full_financials(
    capex_cny: float,
    opex_annual_cny: float,
    discount_rate: float,
    *,
    horizon_years: int = _HORIZON_YEARS,
) -> dict[str, Any]:
    """新建全量口径财务指标（无 do-nothing 基线——south 档）。

    纯成本流：NPV 为负成本口径，IRR/回收期 None（与
    ``run_financial_analysis_pipeline`` 的 full 口径一致）。
    """
    metrics = full_financial_metrics(
        {"capex_cny": capex_cny, "opex_annual_cny": opex_annual_cny},
        discount_rate,
        horizon_years=horizon_years,
    )
    return _metrics_dict(metrics, cf0_cny=-capex_cny, annual_net_cny=-opex_annual_cny)


def tech_unit_costs(
    config: Any, source_ids: list[str]
) -> tuple[dict[str, float], dict[str, float]]:
    """LP 同口径单位成本/排放率（``build_cost_objective`` 逐项对齐）。

    - 成本 = fuel/eff + 碳价×ef/eff（直接排放）；电网电源另加
      碳价×电网EF/eff（隐含电网购电碳，LP 内联口径）。
    - 燃料路由复用 ``_base_model._resolve_fuel_cost``（燃烧燃料 / 电网电价 /
      零免费一次能源 + 克隆源父名继承）。
    - 效率/排放率优先 techno_economic 目录，缺省 0.85 / 0.0（与
      ``_base_model`` 构建期参数同回退）。
    """
    econ = config.economic
    te = config.techno_economic
    fuel_defaults = {
        "coal_chp": econ.fuel_prices.coal_CNY_per_MWh,
        "gas_boiler": econ.fuel_prices.natural_gas_CNY_per_MWh,
        "biomass_boiler": econ.fuel_prices.biomass_CNY_per_MWh,
    }
    elec_price = econ.electricity_price_CNY_per_MWh
    carbon_price = econ.carbon_price_CNY_per_tCO2
    grid_ef = econ.grid_emission_factor_tCO2_per_MWh
    cost: dict[str, float] = {}
    rate: dict[str, float] = {}
    for i in source_ids:
        sp = te.source_params.get(i) if te is not None else None
        eff = float(sp.efficiency) if sp is not None and sp.efficiency else 0.85
        ef = float(sp.emission_factor_tCO2_per_MWh) if sp is not None else 0.0
        fuel = _resolve_fuel_cost(i, fuel_defaults, elec_price)
        c = fuel / eff
        if carbon_price > 0.0 and ef > 0.0:
            c += carbon_price * ef / eff
        if carbon_price > 0.0 and grid_ef > 0.0 and _is_grid_electric(i):
            c += carbon_price * grid_ef / eff
        cost[i] = c
        rate[i] = ef / eff
    return cost, rate


def _git_meta() -> dict[str, Any]:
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


def _load_investment_result(scenario_id: str) -> dict[str, Any]:
    inv_path = _DERIVED / scenario_id / "results" / f"investment_{scenario_id}.json"
    if not inv_path.exists():
        raise FileNotFoundError(f"投资解缺失: {inv_path}")
    inv = json.loads(inv_path.read_text(encoding="utf-8"))
    if inv.get("status") not in ("ok", "optimal"):
        raise RuntimeError(
            f"{scenario_id} 投资解非 optimal: {inv.get('status')} {inv.get('slack_report')}"
        )
    return inv


def _load_pipe_diameters(scenario_id: str, n_pipes: int) -> dict[int, float] | None:
    """投资定径管径（P2-15 内存传递）——pipes.json 与场景管序一一对应。"""
    pipes_path = _DERIVED / scenario_id / "pipes.json"
    if not pipes_path.exists():
        return None
    pipes = json.loads(pipes_path.read_text(encoding="utf-8"))
    if len(pipes) != n_pipes:
        return None
    return {
        int(p["pipe_id"].rsplit("_", 1)[1]): float(p["diameter_mm"]) for p in pipes
    }


def run_one(scenario_id: str, k: int) -> dict[str, Any]:
    """单档：投资解（落盘）→ 全季运行 LP → do-nothing 直接计算 → 增量财务。"""
    import thermanexus.optimization.solver as _solver_mod
    from thermanexus.data.paths import scenario_path

    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found at {path}")

    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(
        scenario_id, scenario_path=path, n_typical_days=k
    )
    config = pipeline.config

    inv = _load_investment_result(scenario_id)
    capacities = {
        str(i): {str(z): float(v) for z, v in zv.items()}
        for i, zv in inv["capacities"].items()
    }
    storage_capacities = inv.get("storage_capacities") or {}
    storage_soc = inv.get("storage_soc") or {}
    initial_soc = {
        str(s): {str(z): float(vals[0]) for z, vals in zv.items() if vals}
        for s, zv in storage_soc.items()
    }
    capex_rf = float(inv["capex_cny"])

    # 投资定径管径（与 S2 出图管线同源；缺 pipes.json 时回退场景管径）。
    n_pipes = len(config.spatial.network.pipes)
    pipe_diameter_mm = _load_pipe_diameters(scenario_id, n_pipes)

    # 全季 ModelInput——do-nothing 调度需求与改造供热量同源。
    mi_full = assemble_model_input(
        config, pipeline.weather, pipeline.demand_dict, None
    )
    demand = np.asarray(mi_full.demand, dtype=float)
    season_hours = int(len(mi_full.timesteps))
    heat_rf_mwh = float(demand.sum())

    # 全季运行 LP（容量钉投资解——生产口径，同 P1-3 baseline_compare）。
    _solver_mod.solve = functools.partial(
        _solver_mod.solve, solver_timeout_s=_OP_TIMEOUT_S
    )
    op = run_operation_pipeline(
        scenario_id,
        capacities=capacities,
        storage_capacities=storage_capacities,
        initial_soc=initial_soc,
        pipe_diameter_mm=pipe_diameter_mm,
        return_model=True,
    )
    if op["status"] not in ("ok", "optimal"):
        raise RuntimeError(
            f"{scenario_id} operation LP {op['status']}: {op.get('diagnosis')}"
        )
    op_model = op["_op_model"]
    build_emission_objective(op_model, config)
    opex_rf = float(op["objective"])
    emission_rf = float(pyo.value(op_model.emission_expr))

    # do-nothing：既有源逐区逐时 merit-order 满发（直接计算，零新增投资）。
    existing_mw: dict[str, dict[str, float]] = {}
    for z in config.spatial.zones:
        for i, cap in (z.existing_sources or {}).items():
            existing_mw.setdefault(str(i), {})[str(z.id)] = float(cap)
    existing_total_mw = sum(
        float(cap) for zc in existing_mw.values() for cap in zc.values()
    )
    tech_cost, tech_rate = tech_unit_costs(config, list(existing_mw))
    dn = merit_order_existing_dispatch(existing_mw, demand, tech_cost, tech_rate)

    discount_rate = float(config.economic.discount_rate)
    if existing_total_mw > 0.0:
        fin = incremental_financials(
            capex_rf, opex_rf, 0.0, dn.opex_cny, discount_rate
        )
        caliber = "incremental"
    else:
        fin = full_financials(capex_rf, opex_rf, discount_rate)
        caliber = "full"

    emission_red = emission_reduction_pct(dn.emission_tco2, emission_rf)
    result = {
        "experiment": "B2-financial",
        "scenario_id": scenario_id,
        "k": k,
        "caliber": caliber,
        "season_hours": season_hours,
        "retrofit": {
            "capex_cny": round(capex_rf, 2),
            "opex_annual_cny": round(opex_rf, 2),
            "emission_tco2": round(emission_rf, 2),
            "heat_served_mwh": round(heat_rf_mwh, 2),
            "lcoh_cny_per_mwh": (
                round(opex_rf / heat_rf_mwh, 2) if heat_rf_mwh > 0.0 else None
            ),
        },
        "do_nothing": {
            "capex_cny": 0.0,
            "opex_annual_cny": round(dn.opex_cny, 2),
            "emission_tco2": round(dn.emission_tco2, 2),
            "served_heat_mwh": round(dn.served_heat_mwh, 2),
            "unmet_heat_mwh": round(dn.unmet_heat_mwh, 2),
            "peak_gap_mw": round(dn.peak_gap_mw, 2),
            "peak_coverage_pct": round(dn.peak_coverage_pct, 2),
            "existing_total_mw": round(existing_total_mw, 2),
        },
        "financials": fin,
        "emission_reduction_pct": (
            round(emission_red, 2) if emission_red is not None else None
        ),
        "intensity": {
            "retrofit_tco2_per_mwh": round(emission_rf / heat_rf_mwh, 4),
            "retrofit_cny_per_mwh": round(opex_rf / heat_rf_mwh, 2),
            "do_nothing_tco2_per_mwh": (
                round(dn.emission_tco2 / dn.served_heat_mwh, 4)
                if dn.served_heat_mwh > 0.0
                else None
            ),
            "do_nothing_cny_per_mwh": (
                round(dn.opex_cny / dn.served_heat_mwh, 2)
                if dn.served_heat_mwh > 0.0
                else None
            ),
        },
        "notes": [
            "改造方案 = 既有投资解（existing_first：保留既有 + 优化补缺，"
            "CAPEX 为新建净额、既有容量沉没）+ 全季运行 LP（容量钉投资解，"
            "OPEX/排放为生产口径）。",
            "do-nothing = 既有源零新增投资、逐时逐区 merit-order 满发直接"
            "计算（fuel/eff + 碳价×ef/eff，与 LP 成本目标同公式；无跨区输送"
            "假设——保守口径）。",
            "增量现金流 = 改造 − do-nothing（CF0 = −新建 CAPEX；年现金流 = "
            "do-nothing OPEX − 改造 OPEX）；IRR/NPV/回收期 30 年外推 + 残值 "
            "0 + 场景折现率（spec v2 P2）。",
            "do-nothing 受既有容量上限约束：无法满足峰值负荷（peak_gap_mw / "
            "peak_coverage_pct 见 do_nothing 段）——改造为满足负荷的必要"
            "投资；年现金流为负（IRR/回收期 None）时表明改造靠容量缺口与"
            "单位成本下降（intensity 段）而非运行成本节约收回投入。",
            "减排量% 为绝对排放口径（do-nothing 服务量更小——绝对排放比较"
            "对改造不利）；等热服务口径见 intensity（单位热排放强度对比）。",
            "south 档无既有源：增量退化为全量口径（纯成本流 NPV），减排% "
            "无参照系（现状零排放）→ None。",
            "未复用 run_financial_analysis_pipeline：虚拟三档无 {city}-"
            "legacy-001 兄弟场景（该管线自动降级全量口径、无 IRR），且无"
            "排放项、OPEX 为典型日年化口径。",
        ],
    }

    exp_dir = _DERIVED / "experiments" / f"financial_{scenario_id}"
    exp_dir.mkdir(parents=True, exist_ok=True)
    (exp_dir / "result.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (exp_dir / "meta.json").write_text(
        json.dumps({
            "experiment": "B2-financial",
            "scenario_id": scenario_id,
            "params": {
                "k": k,
                "op_timeout_s": _OP_TIMEOUT_S,
                "horizon_years": _HORIZON_YEARS,
            },
            "git": _git_meta(),
            "wall_clock_s": round(time.perf_counter() - t0, 1),
            "command": f"financial_compare.py --scenario {scenario_id} --k {k}",
        }, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(
        f"[B2-financial {scenario_id}] caliber={caliber} "
        f"capex={capex_rf/1e8:.2f}亿 opex_rf={opex_rf/1e8:.2f}亿 "
        f"opex_dn={dn.opex_cny/1e8:.2f}亿 "
        f"emission_red={emission_red if emission_red is not None else 'n/a'}% "
        f"irr={fin['irr']} payback={fin['payback_years']}"
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--k", type=int, default=_K)
    args = parser.parse_args()
    run_one(args.scenario, args.k)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
