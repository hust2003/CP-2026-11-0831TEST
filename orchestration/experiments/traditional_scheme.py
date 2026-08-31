"""P1-5 — 传统全流程方案对照（规划方法论对比基准）。

赛题叙事：传统「总量平衡、独立定容、经验外推」 vs 我们「时序匹配、
联合决策、物理内推」。传统方案与我们的方案使用同一技术池（新热源
照用），差异仅在规划方式。

传统方案规格（spec §3.1）：
- 负荷：静态设计热负荷（building_stats.design_heat_load_kW，面积×热指标）
- 定容：最终总装机 = Σ zone 设计负荷 × 1.15（GB 50736 裕量，总量平衡）；
  份额独立分配：coal_chp 0.6（热化系数）/ gas_boiler 0.3（调峰）/
  其余启用源均分剩余 0.1；不配储热（总量平衡法无时序概念）；
  利旧：新增 = 目标 − 既有，既有超份额源缺额按剩余空间比例转移；
  CAPEX 只记新增（与 LP sunk-CAPEX 语义一致）
- 运行：A 格 merit-order + B 格全季运行 LP（储热显式置零）

四格归因：A 传统定容+merit-order / B 传统定容+LP运行（本实验产出），
C LP定容+merit-order / D LP定容+LP运行（P1-3 产物读取）。

成本口径：每格 total annualized cost = 年化 CAPEX + 全季 OPEX。
A/B 格 CAPEX 来自传统定容（新增装机 × ``_capex_annualised``），
C/D 格 CAPEX 来自投资 LP 产物（源装机 × 同一公式 + 储热年化
``_storage_capex_annualised``；cold_storage 免 capex 同 LP）——
四格同口径，``capex_cny`` 均为单一合计数（含源 + 储热，如适用）。

spec 修订（审查 2026-08-16）：原定「D 格 emission 重算兜底」（lp.emission_tco2
缺失时）改响亮报错——运行 LP 模型不保留、事后重算不现实；缺字段直接
RuntimeError 提示 P1-3 前置，避免无排放的 D 格静默产出。

overlay 模式（审查 2026-08-16，方法论裁决）：我们的解是 Pareto 前沿，对照
必须对前沿而非单个成本最优点——「相同成本肯定排放更少，相同排放肯定成本
更低」。``run_unified_front`` 用 ε-约束扫描投资 LP（典型日）取容量族，逐点
重跑全季运行 LP，统一口径 = 年化 CAPEX（源 + 储热）+ 全季 OPEX vs 全季排放
（与 A 格同口径）；``iso_compare`` 输出 A 点被支配判定 + 等成本/等排放对照行，
落 ``pareto_overlay.json``。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path
from typing import Any

from contracts import Config

# 模块级引用（run_unified_front 消费）——测试按模块命名空间 monkeypatch
from thermanexus.optimization.pareto import run_epsilon_constraint

SAFETY_FACTOR = 1.15  # GB 50736-2012 供暖设计裕量
CHP_SHARE = 0.6       # 热化系数惯例
GAS_BOILER_SHARE = 0.3  # 调峰锅炉惯例
RESIDUAL_SHARE = 0.1  # 其余源（总量，均分）

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DERIVED = _PROJECT_ROOT / "data" / "derived"
_OP_TIMEOUT_S = 7200
_INV_TIMEOUT_S = 1800  # 投资 LP 超时（与 baseline_compare 同档）

TIERS = ["virtual-north-001", "virtual-smallcity-001", "virtual-south-001"]

# siting 字段映射：tech → (字段名, 可用判定)。无字段的技术恒可用。
_SITING_FIELDS: dict[str, tuple[str, Any]] = {
    "solar_thermal": ("solar_max_mw", lambda v: (v or 0.0) > 0.0),
    "water_source_hp": ("water_source_available", lambda v: bool(v)),
    "industrial_waste_heat": ("waste_heat_max_mw", lambda v: (v or 0.0) > 0.0),
}


def base_shares(enabled_sources: list[str]) -> dict[str, float]:
    """传统经验份额：CHP 0.6 / 燃气锅炉 0.3 / 其余均分剩余 0.1，Σ=1。

    无基荷/调峰源（coal_chp/gas_boiler 均缺）时全部源均分；缺其一
    时其份额归一化到存在的那类（0.6/0.9 或 0.3/0.9 缩放）；无其余源
    时 0.1 剩余份额按比例并入固定源——任何输入下 Σ 恒为 1。

    Parameters
    ----------
    enabled_sources : list[str]
        启用源技术 ID 列表。空列表抛 ``ValueError``。

    Raises
    ------
    ValueError
        ``enabled_sources`` 为空时。
    """
    if not enabled_sources:
        raise ValueError("enabled_sources 为空")
    fixed = {"coal_chp": CHP_SHARE, "gas_boiler": GAS_BOILER_SHARE}
    present_fixed = [s for s in enabled_sources if s in fixed]
    others = [s for s in enabled_sources if s not in fixed]
    if not present_fixed:
        per = 1.0 / len(enabled_sources)
        return dict.fromkeys(enabled_sources, per)
    fixed_total = sum(fixed[s] for s in present_fixed)
    if others:
        shares = {
            s: fixed[s] / fixed_total * (1.0 - RESIDUAL_SHARE) for s in present_fixed
        }
        per = RESIDUAL_SHARE / len(others)
        shares.update(dict.fromkeys(others, per))
    else:
        # 无其余源：0.1 剩余份额按比例并入固定源，Σ=1 恒成立
        shares = {s: fixed[s] / fixed_total for s in present_fixed}
    return {s: shares[s] for s in enabled_sources}


def zone_eligible(siting: Any, source_ids: list[str]) -> list[str]:
    """siting 过滤：受限技术按 zone 可用性排除，无字段技术恒可用。"""
    eligible = []
    for s in source_ids:
        field = _SITING_FIELDS.get(s)
        if field is None:
            eligible.append(s)
        else:
            name, ok = field
            if ok(getattr(siting, name, None)):
                eligible.append(s)
    return eligible


def allocate_zone(
    zone_total_mw: float,
    existing_mw: dict[str, float],
    eligible: list[str],
    shares: dict[str, float],
) -> dict[str, float]:
    """单 zone 传统定容：返回 {source: 最终装机 MW}。

    1. 目标装机 = zone 总量 × 归一化份额（eligible 重归一化，Σ=1）
    2. 利旧：新增 = max(0, 目标 − 既有)；最终 = 既有 + 新增
    3. 既有超份额源产生的缺额，按其余源剩余空间（目标−既有）比例转移
    """
    if not eligible:
        raise ValueError("zone 无任何可用源——传统方案该 zone 不可行")
    scale = 1.0 / sum(shares[s] for s in eligible)
    target = {s: zone_total_mw * shares[s] * scale for s in eligible}
    new = {s: max(0.0, target[s] - existing_mw.get(s, 0.0)) for s in eligible}
    deficit = sum(
        max(0.0, existing_mw.get(s, 0.0) - target[s]) for s in eligible
    )
    if deficit > 0:
        room = [s for s in eligible if existing_mw.get(s, 0.0) < target[s]]
        room_total = sum(target[s] - existing_mw.get(s, 0.0) for s in room)
        if room_total > 0:
            for s in room:
                new[s] += deficit * (target[s] - existing_mw.get(s, 0.0)) / room_total
    return {s: existing_mw.get(s, 0.0) + new[s] for s in eligible}


def _annualised_capex_cny(capacity_mw: float, rate_ann: float) -> float:
    """热源装机年化 CAPEX CNY：MW × 率 CNY/(kW·yr) × 1000（MW→kW 换算）。

    与 LP objective 的源 CAPEX 项同公式（objectives.py：``ann × x_new × 1000``）。
    """
    return capacity_mw * 1000.0 * rate_ann


def _annualised_storage_capex_cny(capacity_mwh: float, rate_ann: float) -> float:
    """储热年化 CAPEX CNY：MWh × 率 CNY/(MWh·yr)，不再 ×1000。

    率 ``_storage_capex_annualised`` 已含 kWh→MWh 的 ×1000（目录字段
    CNY/kWh）；与 LP objective 的储热项同公式（``ann × x_new_storage``）。
    """
    return capacity_mwh * rate_ann


def traditional_capacities(
    config: Config, source_ids: list[str]
) -> tuple[dict[str, dict[str, float]], float]:
    """传统定容：({源: {zone: 最终装机 MW}}, 新增年化 CAPEX CNY)。

    总装机 = Σ zone 设计负荷 × 1.15（按 spatial.zones 过滤陈旧
    building_stats 键）；每 zone 独立分配（zone 总量 = 该 zone
    设计负荷 × 1.15）。CAPEX = Σ ``_annualised_capex_cny``（新增 MW ×
    capex_ann × 1000）。

    既有容量仅对 siting 可用源抵减；siting 禁用技术的既有资产不参与
    （当前档位无此情形）。
    """
    from thermanexus.optimization.objectives import _capex_annualised

    stats = getattr(config, "building_stats", None)
    design = (
        stats.design_heat_load_kW
        if stats is not None and stats.design_heat_load_kW
        else {}
    )
    shares = base_shares(source_ids)
    capex_ann = _capex_annualised(config)
    capacities: dict[str, dict[str, float]] = {
        s: {z.id: 0.0 for z in config.spatial.zones} for s in source_ids
    }
    capex_cny = 0.0
    for z in config.spatial.zones:
        # 陈旧键过滤：只认 zone_<id> 且 id 在 spatial.zones 内的键
        design_kw = design.get(f"zone_{z.id}", 0.0)
        if design_kw <= 0.0:
            raise ValueError(f"zone {z.id} 缺 design_heat_load_kW（传统定容不可行）")
        existing = {
            s: float(v)
            for s, v in (z.existing_sources or {}).items()
            if s in source_ids
        }
        eligible = zone_eligible(z.siting, source_ids)
        final_cap = allocate_zone(
            design_kw / 1000.0 * SAFETY_FACTOR, existing, eligible, shares
        )
        for s, cap in final_cap.items():
            capacities[s][z.id] = cap
            new_mw = max(0.0, cap - existing.get(s, 0.0))
            capex_cny += _annualised_capex_cny(new_mw, capex_ann.get(s, 0.0))
    return capacities, capex_cny


# ---------------------------------------------------------------------------
# 运行侧 A/B 格、归因合成、CLI
# ---------------------------------------------------------------------------


def _cell(
    opex_cny: float, capex_cny: float, emission_tco2: float
) -> dict[str, Any]:
    """组装 cell 成本三元组：cost = 年化 CAPEX + 全季 OPEX。"""
    return {
        "opex_cny": opex_cny,
        "capex_cny": capex_cny,
        "cost_cny": opex_cny + capex_cny,
        "emission_tco2": emission_tco2,
    }


def _full_season_op_cell(
    config: Any,
    model_input: Any,
    capacities: dict[str, dict[str, float]],
    storage_capacities: dict[str, dict[str, float]],
) -> dict[str, Any]:
    """全季运行 LP：{status, opex_cny, emission_tco2}（统一口径的 OPEX/排放侧）。

    B 格与 overlay 前沿逐点共用（同口径：全季 OPEX 目标 + 解后
    ``emission_expr`` 估值）。storage_capacities 透传投资解（B 格显式置零）。

    管径口径（2026-08-16 审查）：本格不传 ``pipe_diameter_mm`` → 运行 LP
    用**场景默认管径**（与 B 格一致）；投资 LP 定径的 P_new 管径（SLP
    不动点）不注入。``pipe_flow`` 为硬约束——容量族中超出默认管径输送能力
    的 ε 点被判 infeasible 并如实记录（不伪造坐标、不静默丢弃）。C/D 格
    用投资定径口径（P1-3 产物），口径差异在 overlay 输出如实标注
    （``front_summary.note``）。

    initial_soc 不钉扎：ε-富化点不带初始 SOC（``run_epsilon_constraint``
    不返回模型，``_extract_investment_outputs`` 需要活模型）；钉扎需按 ε
    重解投资 LP，而过滤后点的 ε 无法精确恢复（emission 端点以 emission
    目标求解，重解不保证同解）。偏差 ≤ 储热容量 × 边际热成本（south
    ~0.1% 量级），与 B 格现状一致，接受并如实记录。
    """
    import pyomo.environ as pyo

    from thermanexus.optimization.objectives import build_emission_objective
    from thermanexus.optimization.operation import build_operation_model
    from thermanexus.optimization.solver import solve

    op_model = build_operation_model(
        config, model_input, capacities, storage_capacities=storage_capacities,
    )
    result = solve(op_model, solver_timeout_s=_OP_TIMEOUT_S)
    if result.status not in ("ok", "optimal"):
        return {"status": result.status, "opex_cny": None, "emission_tco2": None}
    if result.objective is None:
        raise RuntimeError(
            f"运行 LP status={result.status!r} 但 objective 缺失——"
            "solve 返回值契约被破坏（ok/optimal 必有目标值）"
        )
    opex_cny = float(result.objective)
    build_emission_objective(op_model, config)
    emission_tco2 = float(pyo.value(op_model.emission_expr))
    return {
        "status": result.status,
        "opex_cny": opex_cny,
        "emission_tco2": emission_tco2,
    }


def run_a(
    config: Any,
    model_input: Any,
    capacities: dict[str, dict[str, float]],
    capex_cny: float,
) -> dict[str, Any]:
    """A 格：merit-order 传统运行（无爬坡/储热/舒适约束）。

    capex_cny：传统定容的年化 CAPEX（``traditional_capacities`` 返回值），
    cost = capex + OPEX。
    """
    from thermanexus.optimization.benchmarks import run_persistence_benchmark

    res = run_persistence_benchmark(config, model_input, capacities)
    cell = _cell(
        float(res["total_cost"]), capex_cny, float(res["total_emission"])
    )
    cell["violations"] = int(res["violation_count"])
    return cell


def run_b(
    config: Any,
    model_input: Any,
    capacities: dict[str, dict[str, float]],
    capex_cny: float,
) -> dict[str, Any]:
    """B 格：同一传统容量跑全季运行 LP（储热显式置零，管径用场景默认）。

    返回含 status——infeasible 如实记录（C6 温度可行性/管容/换热站），
    不伪造 cost/emission（置 None，capex 如实保留）。运行侧委托
    ``_full_season_op_cell``（与 overlay 前沿同口径）。
    """
    op = _full_season_op_cell(
        config, model_input, capacities,
        storage_capacities={},  # 储热显式置零（fix_storage 缺键会保静态值）
    )
    if op["opex_cny"] is None:
        return {
            "status": op["status"],
            "opex_cny": None,
            "capex_cny": capex_cny,
            "cost_cny": None,
            "emission_tco2": None,
        }
    cell = _cell(op["opex_cny"], capex_cny, op["emission_tco2"])
    cell["status"] = op["status"]
    return cell


def _lp_annualised_capex_cny(
    capacities: dict[str, dict[str, float]],
    capex_annual: dict[str, float],
    storage_capacities: dict[str, dict[str, float]] | None = None,
    storage_capex_annual: dict[str, float] | None = None,
) -> float:
    """LP 投资产物的年化 CAPEX CNY：源 Σ cap_mw × ann × 1000 + 储热 Σ mwh × ann。

    源项与 ``traditional_capacities`` 同公式（MW→kW ×1000；catalogue 单位
    CNY/kW·yr）；储热项与 LP objective 同公式（``_storage_capex_annualised``
    率 CNY/(MWh·yr) 已含 kWh→MWh ×1000，MWh 不再换算；``cold_storage`` 蓄冷
    为固定输入非投资决策、LP 免 capex——此处同样跳过）。无年化表的技术
    记 0（同源语义）。storage_capacities / storage_capex_annual 缺省 None
    → 储热不计费。
    """
    source_capex = sum(
        _annualised_capex_cny(cap_mw, capex_annual.get(tech, 0.0))
        for tech, zones in capacities.items()
        for cap_mw in zones.values()
    )
    storage_capex = sum(
        _annualised_storage_capex_cny(mwh, (storage_capex_annual or {}).get(s, 0.0))
        for s, zones in (storage_capacities or {}).items()
        if s != "cold_storage"
        for mwh in zones.values()
    )
    return source_capex + storage_capex


def read_d_cells(
    experiments_dir: Path,
    tier: str,
    capex_annual: dict[str, float] | None = None,
    storage_capex_annual: dict[str, float] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """C/D 格读 P1-3 产物：C = baseline 块（LP定容+merit-order），
    D = lp 块（LP定容+LP运行，同 operation_result.json 同解）。

    capex_annual：{tech: CNY/(kW·yr)} 年化 CAPEX 表（``_capex_annualised``
    产物）；storage_capex_annual：{storage: CNY/(MWh·yr)} 年化储热 CAPEX 表
    （``_storage_capex_annualised`` 产物）。把投资 LP 装机折算成两格年化
    CAPEX（C/D 同投资解同值）：源 Σ cap_mw × ann × 1000 + 储热 Σ mwh × ann
    （与 LP objective 同公式，cold_storage 免 capex 同 LP）。两表缺省 None
    → 空表（capex 记 0，测试用）。投资产物位于
    ``experiments_dir.parent / tier / results / investment_{tier}.json``，
    status 非 optimal/ok 时抛 ``RuntimeError``（capacities 可能残缺）；
    lp 块缺 ``emission_tco2`` 时抛 ``RuntimeError``（spec 修订：重算兜底
    不可行，响亮报错提示 P1-3 前置）。

    文件缺失抛 FileNotFoundError（提示先跑 P1-3 / 投资 LP）。
    """
    path = experiments_dir / f"baseline_{tier}" / "result.json"
    if not path.exists():
        raise FileNotFoundError(
            f"{path} 不存在——先跑 P1-3 baseline_compare 再跑本实验"
        )
    inv_path = (
        experiments_dir.parent / tier / "results" / f"investment_{tier}.json"
    )
    if not inv_path.exists():
        raise FileNotFoundError(
            f"{inv_path} 不存在——先跑投资 LP 生成投资产物再跑本实验"
        )
    inv = json.loads(inv_path.read_text(encoding="utf-8"))
    status = inv.get("status")
    if status not in ("optimal", "ok"):
        raise RuntimeError(
            f"{inv_path} 的投资 LP 状态为 {status!r}（期望 optimal/ok）——"
            "capacities/storage_capacities 可能残缺，拒绝折算 C/D 格 CAPEX"
        )
    capex_cny = _lp_annualised_capex_cny(
        inv.get("capacities", {}),
        capex_annual or {},
        inv.get("storage_capacities", {}),
        storage_capex_annual,
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    bl = data["baseline"]
    lp = data["lp"]
    if "emission_tco2" not in lp:
        raise RuntimeError(
            f"{path} 的 lp 块缺 'emission_tco2'——D 格无法给出排放。"
            "先跑 P1-3 baseline_compare（产物契约含该字段）再跑本实验"
        )
    c = _cell(float(bl["total_cost"]), capex_cny, float(bl["total_emission"]))
    d = _cell(float(lp["cost_cny"]), capex_cny, float(lp["emission_tco2"]))
    return c, d


def attribution(
    a: dict[str, Any], b: dict[str, Any], c: dict[str, Any], d: dict[str, Any]
) -> dict[str, float]:
    """四格归因：B−A 调度价值 / C−A 定容价值 / D−A 总价值（% 正值=改善）。"""

    def pct(base: float, val: float) -> float:
        return round((base - val) / base * 100.0, 2) if base else 0.0

    return {
        "dispatch_value_cost_pct": pct(a["cost_cny"], b["cost_cny"]),
        "sizing_value_cost_pct": pct(a["cost_cny"], c["cost_cny"]),
        "total_value_cost_pct": pct(a["cost_cny"], d["cost_cny"]),
        "dispatch_value_emission_pct": pct(a["emission_tco2"], b["emission_tco2"]),
        "sizing_value_emission_pct": pct(a["emission_tco2"], c["emission_tco2"]),
        "total_value_emission_pct": pct(a["emission_tco2"], d["emission_tco2"]),
    }


def _git_meta() -> dict[str, str | bool]:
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


def run_one(tier: str) -> dict[str, Any]:
    from thermanexus.data.paths import scenario_path
    from thermanexus.data.pipeline import assemble_model_input, run_scenario_pipeline
    from thermanexus.optimization.objectives import (
        _capex_annualised,
        _storage_capex_annualised,
    )

    path = scenario_path(tier)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{tier}' not found at {path}")
    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(tier, scenario_path=path)
    full_mi = assemble_model_input(pipeline.config, pipeline.weather, pipeline.demand_dict, None)
    source_ids = full_mi.source_ids
    capacities, capex_cny = traditional_capacities(pipeline.config, source_ids)
    capex_annual = _capex_annualised(pipeline.config)
    storage_capex_annual = _storage_capex_annualised(pipeline.config)

    a = run_a(pipeline.config, full_mi, capacities, capex_cny)
    b = run_b(pipeline.config, full_mi, capacities, capex_cny)
    c, d = read_d_cells(
        _DERIVED / "experiments", tier, capex_annual, storage_capex_annual
    )

    result = {
        "experiment": "P1-5",
        "scenario_id": tier,
        "traditional_scheme": {
            "safety_factor": SAFETY_FACTOR,
            "shares": base_shares(source_ids),
            "capacities_mw": capacities,
            "no_storage": True,
            "note": "静态设计负荷定容（总量平衡）+ 经验份额独立定容 + 双运行；"
                    "年化 CAPEX 见 cell_a/cell_b.capex_cny（cells 为唯一口径源）；"
                    "C/D 格 capex_cny = 投资 LP 源装机年化 + 储热年化（同 LP 公式，"
                    "cold_storage 免 capex）",
        },
        "cell_a_merit_order": a,
        "cell_b_lp_dispatch": b,
        "cell_c_lp_sizing_merit_order": c,
        "cell_d_lp_sizing_lp_dispatch": d,
        "attribution_pct": (
            attribution(a, b, c, d) if b["cost_cny"] is not None else None
        ),
    }
    exp_dir = _DERIVED / "experiments" / f"traditional_{tier}"
    exp_dir.mkdir(parents=True, exist_ok=True)
    (exp_dir / "result.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (exp_dir / "meta.json").write_text(
        json.dumps({
            "experiment": "P1-5",
            "scenario_id": tier,
            "params": {"safety_factor": SAFETY_FACTOR, "op_timeout_s": _OP_TIMEOUT_S},
            "git": _git_meta(),
            "wall_clock_s": round(time.perf_counter() - t0, 1),
            "command": f"traditional_scheme.py --tier {tier}",
        }, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    def _fmt(label: str, cell: dict[str, Any]) -> str:
        cost = cell["cost_cny"]
        if cost is None:
            return f"{label}=infeasible"
        return (
            f"{label}(cost={cost / 1e8:.4f}亿, "
            f"capex={cell['capex_cny'] / 1e8:.4f}亿, "
            f"opex={cell['opex_cny'] / 1e8:.4f}亿)"
        )

    print(f"[P1-5 {tier}] " + "  ".join(
        _fmt(k, v) for k, v in (("A", a), ("B", b), ("C", c), ("D", d))
    ))
    return result


# ---------------------------------------------------------------------------
# overlay —— 统一口径 Pareto 前沿叠加 A 点（方法论裁决，2026-08-16）
# ---------------------------------------------------------------------------


def _filter_dominated(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """统一口径点 dict 的 Pareto 支配过滤（与 ``filter_pareto_set`` 同判据）。

    点 i 被支配 ⟺ ∃ j：cost_j ≤ cost_i 且 emission_j ≤ emission_i 且至少
    一严格。非 optimal 或坐标缺失的点排除。返回按 emission 升序。

    独立于 ``thermanexus.optimization.pareto.filter_pareto_set``（后者消费
    SolveResult 的典型日 ``_cost``/``_emission``）——统一口径重评后支配关系
    可能翻转，必须按全季坐标重滤。
    """
    valid = [
        p for p in points
        if p.get("status") == "optimal"
        and p.get("cost_cny") is not None
        and p.get("emission_tco2") is not None
    ]
    pareto: list[dict[str, Any]] = []
    for i, pi in enumerate(valid):
        dominated = False
        for j, pj in enumerate(valid):
            if i == j:
                continue
            if (
                pj["cost_cny"] <= pi["cost_cny"]
                and pj["emission_tco2"] <= pi["emission_tco2"]
                and (
                    pj["cost_cny"] < pi["cost_cny"]
                    or pj["emission_tco2"] < pi["emission_tco2"]
                )
            ):
                dominated = True
                break
        if not dominated:
            pareto.append(pi)
    pareto.sort(key=lambda p: p["emission_tco2"])
    return pareto


def run_unified_front(
    tier: str, n_points: int = 15
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """统一口径 Pareto 前沿：ε-约束扫描投资 LP → 逐点全季运行 LP。

    每个 ε 点的容量取自富化 ``dual_values``（``_capacities`` 源装机 +
    ``_storage_capacities`` 储热，S6 T2 已富化）；统一口径坐标 = 年化
    CAPEX（源 ``_annualised_capex_cny`` + 储热 ``_annualised_storage_capex_cny``，
    cold_storage 免 capex 同 LP）+ 全季 OPEX vs 全季排放——与 A 格同口径。
    典型日口径的 ``_cost``/``_emission`` 仅用于 ε 扫描，报告坐标一律全季重评；
    重评后按统一坐标重新支配过滤（典型日非支配可能在统一口径下被支配）。

    管径口径（2026-08-16 审查）：全季重评用**场景默认管径**——与 B 格一致
    （``_full_season_op_cell`` 不传 ``pipe_diameter_mm``）；投资 LP 定径的
    P_new 管径（SLP 不动点）不注入，``pipe_flow`` 硬约束下超出默认管径输送
    能力的 ε 点判 infeasible 并如实记录。C/D 格用投资定径口径（P1-3 产物）
    ——口径差异如实标注（``front_summary.note``），不互相替代。

    Parameters
    ----------
    tier : str
        场景档位（TIERS）。
    n_points : int
        ε 网格点数（默认 15，与 P0-3 一致）。

    Returns
    -------
    points : list[dict]
        非支配前沿点（status="optimal"），{capex_cny, opex_cny, cost_cny,
        emission_tco2, status}，按 emission 升序。运行 LP 不可行的点不进
        前沿（LP 无解非方案）。
    summary : dict
        逐点状态汇总：{n_points_scan, n_optimal, n_dropped, points, note}。
        ``points`` 为全部 ε 点（含被丢弃点）的状态轨迹——"optimal" /
        "infeasible"（全季运行 LP 无解，常见为场景默认管径硬约束）/
        "skipped"（投资 LP 非 optimal，容量解缺失不进重评）；``n_dropped``
        = infeasible + skipped（被丢弃点不进前沿）。
    """
    from thermanexus.data.paths import scenario_path
    from thermanexus.data.pipeline import assemble_model_input, run_scenario_pipeline
    from thermanexus.optimization.objectives import (
        _capex_annualised,
        _storage_capex_annualised,
    )

    path = scenario_path(tier)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{tier}' not found at {path}")
    pipeline = run_scenario_pipeline(tier, scenario_path=path)
    full_mi = assemble_model_input(
        pipeline.config, pipeline.weather, pipeline.demand_dict, None
    )
    raw = run_epsilon_constraint(
        pipeline.config,
        pipeline.model_input,
        n_points=n_points,
        solver_timeout_s=_INV_TIMEOUT_S,
        peak_day_model_input=pipeline.peak_day_model_input,
    )
    capex_annual = _capex_annualised(pipeline.config)
    storage_capex_annual = _storage_capex_annualised(pipeline.config)

    scan: list[dict[str, Any]] = []
    for pt in raw:
        if pt.status not in ("ok", "optimal"):
            # 投资 LP 阶段失败（phase failure，dual_values=None）——容量解
            # 缺失，显式跳过（不进全季重评空转 7200s 再丢弃），计 skipped。
            scan.append({
                "status": "skipped",
                "capex_cny": None, "opex_cny": None,
                "cost_cny": None, "emission_tco2": None,
            })
            continue
        duals: dict[str, Any] = dict(pt.dual_values or {})
        capacities = duals.get("_capacities", {})
        storage = duals.get("_storage_capacities", {})
        capex_cny = _lp_annualised_capex_cny(
            capacities, capex_annual, storage, storage_capex_annual
        )
        op = _full_season_op_cell(pipeline.config, full_mi, capacities, storage)
        if op["opex_cny"] is None:
            # 全季运行 LP 无解（场景默认管径/温度/换热站等硬约束）——
            # 如实记录 infeasible，不静默丢弃、不伪造坐标。
            scan.append({
                "status": "infeasible",
                "capex_cny": capex_cny, "opex_cny": None,
                "cost_cny": None, "emission_tco2": None,
            })
            continue
        scan.append({
            "status": "optimal",
            "capex_cny": capex_cny,
            "opex_cny": op["opex_cny"],
            "cost_cny": capex_cny + op["opex_cny"],
            "emission_tco2": op["emission_tco2"],
        })
    n_optimal = sum(1 for p in scan if p["status"] == "optimal")
    summary: dict[str, Any] = {
        "n_points_scan": len(scan),
        "n_optimal": n_optimal,
        "n_dropped": len(scan) - n_optimal,
        "points": scan,
        "note": "全季重评管径用场景默认（与 B 格一致）；C/D 格用投资定径——"
                "口径差异如实标注；dropped 点（infeasible/skipped）不进前沿",
    }
    return _filter_dominated(scan), summary


def _iso_row(
    point: dict[str, Any] | None,
    note_exists: str,
    note_missing: str,
) -> dict[str, Any]:
    """对照行组装：{exists, cost_cny, emission_tco2, note}。"""
    if point is None:
        return {
            "exists": False,
            "cost_cny": None,
            "emission_tco2": None,
            "note": note_missing,
        }
    return {
        "exists": True,
        "cost_cny": float(point["cost_cny"]),
        "emission_tco2": float(point["emission_tco2"]),
        "note": note_exists,
    }


def iso_compare(a: dict[str, Any], front: list[dict[str, Any]]) -> dict[str, Any]:
    """A 点（传统方案）vs 统一口径前沿——等成本/等排放对照（方法论核心输出）。

    - ``a_dominated``：∃ 前沿点 cost ≤ A.cost 且 emission ≤ A.emission
      （至少一严格）→ 我们的方案支配 A（主张最强形式）。
    - ``iso_cost_at_a_cost``：cost ≤ A.cost 的前沿点中排放最小者（相同成本
      下我们的最优排放）；无 → 前沿成本下限高于 A（诚实记录，不编造点）。
    - ``iso_emission_at_a_emission``：emission ≤ A.emission 的前沿点中成本
      最小者（相同排放下我们的最优成本）；无 → A 排放低于前沿排放下限。
    - ``front_min_cost_point`` / ``front_min_emission_point``：前沿两端点。

    全部对照行统一 {exists, cost_cny, emission_tco2, note} 形状。
    """
    a_cost = float(a["cost_cny"])
    a_emission = float(a["emission_tco2"])

    if not front:
        # 空前沿（全部 ε 点全季运行 LP 不可行）——如实记录，不套用
        # 「成本下限高于 A」等有前沿前提的措辞。
        return {
            "a_dominated": False,
            "iso_cost_at_a_cost": _iso_row(None, "", "前沿为空"),
            "iso_emission_at_a_emission": _iso_row(None, "", "前沿为空"),
            "front_min_cost_point": _iso_row(None, "", "前沿为空"),
            "front_min_emission_point": _iso_row(None, "", "前沿为空"),
        }

    dominated = any(
        float(p["cost_cny"]) <= a_cost
        and float(p["emission_tco2"]) <= a_emission
        and (
            float(p["cost_cny"]) < a_cost
            or float(p["emission_tco2"]) < a_emission
        )
        for p in front
    )
    le_cost = [p for p in front if float(p["cost_cny"]) <= a_cost]
    le_emission = [p for p in front if float(p["emission_tco2"]) <= a_emission]
    iso_cost = (
        min(le_cost, key=lambda p: float(p["emission_tco2"])) if le_cost else None
    )
    iso_emission = (
        min(le_emission, key=lambda p: float(p["cost_cny"]))
        if le_emission
        else None
    )
    min_cost = min(front, key=lambda p: float(p["cost_cny"])) if front else None
    min_emission = (
        min(front, key=lambda p: float(p["emission_tco2"])) if front else None
    )

    return {
        "a_dominated": dominated,
        "iso_cost_at_a_cost": _iso_row(
            iso_cost,
            f"等成本对照：A 成本 {a_cost / 1e8:.4f} 亿处我们的最低排放",
            "无对应点——我们可行域成本下限高于 A（前沿最便宜点仍贵于 A）",
        ),
        "iso_emission_at_a_emission": _iso_row(
            iso_emission,
            f"等排放对照：A 排放 {a_emission:.0f} tCO2 处我们的最低成本",
            "无对应点——A 的排放低于我们前沿最低排放（可行域排放下限高于 A）",
        ),
        "front_min_cost_point": _iso_row(
            min_cost, "前沿成本最低点（左上端）", "前沿为空",
        ),
        "front_min_emission_point": _iso_row(
            min_emission, "前沿排放最低点（右下端）", "前沿为空",
        ),
    }


def run_overlay(tier: str, n_points: int = 15) -> dict[str, Any]:
    """P1-5 overlay：统一口径前沿 + A 点叠加 → pareto_overlay.json。

    A 点读 cells 模式产物（``result.json`` 的 ``cell_a_merit_order``）——
    overlay 不重跑四格（A 数据已在盘，口径同 run_one 已锁）。前沿逐点
    状态写入 ``front_summary``（n_points_scan/n_optimal/n_dropped + 全部
    ε 点状态轨迹），管径口径差异（本模式场景默认 vs C/D 格投资定径）
    在 ``front_summary.note`` 如实标注。另写 ``pareto_overlay_meta.json``
    （实验元数据，同 run_one meta 模式）。
    """
    t0 = time.perf_counter()
    exp_dir = _DERIVED / "experiments" / f"traditional_{tier}"
    result_path = exp_dir / "result.json"
    if not result_path.exists():
        raise FileNotFoundError(
            f"{result_path} 不存在——先跑 cells 模式（A 点数据源）再跑 overlay"
        )
    a = json.loads(result_path.read_text(encoding="utf-8"))["cell_a_merit_order"]
    front, summary = run_unified_front(tier, n_points=n_points)
    overlay = {
        "experiment": "P1-5-overlay",
        "scenario_id": tier,
        "a_point": {
            "cost_cny": a["cost_cny"],
            "emission_tco2": a["emission_tco2"],
        },
        "front": front,
        "front_summary": summary,
        "iso_compare": iso_compare(a, front),
    }
    exp_dir.mkdir(parents=True, exist_ok=True)
    (exp_dir / "pareto_overlay.json").write_text(
        json.dumps(overlay, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (exp_dir / "pareto_overlay_meta.json").write_text(
        json.dumps({
            "experiment": "P1-5-overlay",
            "scenario_id": tier,
            "params": {"n_points": n_points, "op_timeout_s": _OP_TIMEOUT_S},
            "git": _git_meta(),
            "wall_clock_s": round(time.perf_counter() - t0, 1),
            "command": f"traditional_scheme.py --tier {tier} --mode overlay",
        }, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return overlay


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tier", required=True, choices=TIERS)
    parser.add_argument(
        "--mode", choices=("cells", "overlay", "all"), default="cells",
        help="cells=四格归因（默认，现状行为）；overlay=统一口径 Pareto 叠加；"
             "all=cells 后接 overlay（P1-5 完整产出）",
    )
    args = parser.parse_args()
    if args.mode in ("cells", "all"):
        run_one(args.tier)
    if args.mode in ("overlay", "all"):
        run_overlay(args.tier)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
