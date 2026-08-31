# P1-5 传统全流程基准 + 实验迁入 orchestration/experiments/ 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> **Worktree:** 实施在独立 git worktree（经 superpowers:using-git-worktrees 创建）内进行；主工作区有 WS-A 未提交 WIP（thermanexus/control/ + tests），本计划不触碰这些文件。

**Goal:** 新增 P1-5 传统全流程方案对照实验（静态定容 + 经验份额 + 双运行，A/B/C/D 四格归因），并把全部 14 个实验脚本迁入 `orchestration/experiments/`。

**Architecture:** 传统方案与我们的方案同技术池，差异仅在规划方式——静态设计负荷×1.15 总量定容 + CHP 0.6/锅炉 0.3/其余 0.1 经验份额独立定容（利旧抵减 + 缺额转移）、不配储热；A 格 merit-order（`run_persistence_benchmark`）、B 格全季 op LP（储热显式置零）；C/D 格读 P1-3 产物（`baseline_{tier}/result.json`）。新模块直接建在 `orchestration/experiments/`（编排层新子包，依赖规则合规），随后将 `scripts/experiments/` 8 个 + `scripts/` 根级 6 个实验脚本迁入同包。

**Tech Stack:** Python 3.14 / Pyomo + HiGHS / pytest / SLURM / uv

**Spec:** `docs/superpowers/specs/2026-08-16-traditional-scheme-baseline-design.md`（v2，subagent 审查修正后）

**迁移清单（14 个脚本）**：

| 源 | 目标 | 报告实验 |
|---|---|---|
| scripts/experiments/{baseline_compare,pareto_sweep,carbon_sweep,exergy_compare,financial_compare,screening_compare,reuse_greenfield,collect_results}.py | orchestration/experiments/ | P1-3/P0-3/WS-B/P1-4/B2/S9/利旧/汇总 |
| scripts/clustering_compare.py | orchestration/experiments/ | P0-2 |
| scripts/scaling_law_invest.py | orchestration/experiments/ | P0-4 |
| scripts/sensitivity_sweep.py | orchestration/experiments/ | P1-2 |
| scripts/mpc_mode_compare.py | orchestration/experiments/ | P1-1 |
| scripts/peak_design_baseline.py | orchestration/experiments/peak_design.py | C1（legacy） |
| scripts/run_r1_end_to_end.py | orchestration/experiments/ | 批次 5 |

**留在 scripts/ 的工具类**（非实验本体）：virtual_scenario_gen.py、make_deliverable_figures.py、gen_jinan_scenario.py、evaluate_plan.py、全部 `_diag_*`/`_tmp_*`/b*-verify 脚本。

**已核实的实现事实**：
- `config.building_stats.design_heat_load_kW`：键 `zone_<id>`（zone id "0"→"zone_0"），值 kW；**有陈旧键**（north 8 键 vs 5 zones）——必须按 `spatial.zones` 过滤
- `config.spatial.zones[].siting`（SitingConstraints）：`solar_max_mw`/`water_source_available`/`waste_heat_max_mw`/`aquifer_available`/`borehole_available`
- 三档均无 network 键（P 空 → pipe_flow 约束不激活）；储热 water_tank + pit_storage 均 enabled
- `fix_storage`（operation.py:51）：`storage_capacities={}` → 非 cold_storage 全部清零；cold_storage 缺键保静态值（供热档无冷储，无影响）
- 运行 LP 不 enforce `max_capacity_mw`（_capacity.py:83-87 仅 x_new 设 ub）
- `solve(model, objective="cost", solver_timeout_s=600, ...)`（solver.py:753）
- P1-3 产物 `baseline_{tier}/result.json`：`lp.{cost_cny,emission_tco2}`（= D 格）、`baseline.{total_cost,total_emission}`（= C 格）
- `_capex_annualised(config)` → CNY/(kW·yr)（objectives.py:118）
- sbatch 引用：6 个引 scripts/experiments/*、6 个引根级迁移脚本、b0/b4 引留用工具

---

## Phase A — P1-5 实验（新功能，TDD）

### Task 1: 包骨架 + traditional_scheme 定容模块

**Files:**
- Create: `orchestration/experiments/__init__.py`
- Create: `orchestration/experiments/traditional_scheme.py`（定容函数部分）
- Test: `tests/test_scripts/test_traditional_scheme.py`

- [ ] **Step 1: 创建包骨架**

```python
# orchestration/experiments/__init__.py
"""orchestration 编排层实验模块——统一入口见 __main__.py。
所有实验脚本（P0–P2 + P1-5）在此组织，result/meta.json 契约
落盘 data/derived/experiments/。"""
```

- [ ] **Step 2: 写失败测试（定容纯函数）**

```python
# tests/test_scripts/test_traditional_scheme.py
"""P1-5 传统定容纯函数单测（不跑 LP，纯计算）。"""
import pytest

from orchestration.experiments.traditional_scheme import (
    allocate_zone,
    base_shares,
    zone_eligible,
)


def test_base_shares_full_set():
    """全源集：CHP 0.6 / 锅炉 0.3 / 其余 2 源均分 0.1（各 0.05）。"""
    shares = base_shares(["coal_chp", "gas_boiler", "air_source_hp", "biomass_boiler"])
    assert shares["coal_chp"] == pytest.approx(0.6)
    assert shares["gas_boiler"] == pytest.approx(0.3)
    assert shares["air_source_hp"] == pytest.approx(0.05)
    assert shares["biomass_boiler"] == pytest.approx(0.05)
    assert sum(shares.values()) == pytest.approx(1.0)


def test_base_shares_missing_gas_boiler():
    """无燃气锅炉：CHP 份额归一化到 0.9，其余均分 0.1，Σ=1。"""
    shares = base_shares(["coal_chp", "air_source_hp", "biomass_boiler"])
    assert shares["coal_chp"] == pytest.approx(0.9)
    assert sum(shares.values()) == pytest.approx(1.0)


def test_base_shares_no_chp_no_boiler():
    """无基荷/调峰源：全部均分，Σ=1。"""
    shares = base_shares(["air_source_hp", "biomass_boiler", "solar_thermal"])
    assert shares["air_source_hp"] == pytest.approx(1 / 3)
    assert sum(shares.values()) == pytest.approx(1.0)


class _Siting:
    def __init__(self, solar=0.0, water=True, waste=0.0):
        self.solar_max_mw = solar
        self.water_source_available = water
        self.waste_heat_max_mw = waste
        self.aquifer_available = False
        self.borehole_available = False


def test_zone_eligible_filters_siting():
    """solar_max=0 → 排除 solar_thermal；water 可用 → 保留；无字段源恒可用。"""
    st = _Siting(solar=0.0, water=True, waste=0.0)
    got = zone_eligible(
        st, ["coal_chp", "gas_boiler", "air_source_hp", "solar_thermal", "water_source_hp", "industrial_waste_heat"]
    )
    assert got == ["coal_chp", "gas_boiler", "air_source_hp", "water_source_hp"]


def test_zone_eligible_solar_positive():
    st = _Siting(solar=50.0, water=False, waste=10.0)
    got = zone_eligible(st, ["solar_thermal", "water_source_hp", "industrial_waste_heat"])
    assert got == ["solar_thermal", "industrial_waste_heat"]


def test_allocate_no_existing():
    """无既有：容量 = zone 总量 × 归一化份额。"""
    shares = {"a": 0.6, "b": 0.3, "c": 0.1}
    cap = allocate_zone(100.0, {}, ["a", "b", "c"], shares)
    assert cap == {"a": 60.0, "b": 30.0, "c": 10.0}


def test_allocate_existing_below_target():
    """既有低于目标：新增 = 目标 − 既有，最终装机 = 目标。"""
    shares = {"a": 0.6, "b": 0.3, "c": 0.1}
    cap = allocate_zone(100.0, {"a": 20.0}, ["a", "b", "c"], shares)
    assert cap["a"] == 60.0
    assert cap["b"] == 30.0
    assert cap["c"] == 10.0


def test_allocate_existing_above_target_redistributes():
    """既有超份额：该源不新增，缺额按其余源剩余空间比例转移。"""
    shares = {"a": 0.6, "b": 0.3, "c": 0.1}
    # a 目标 60 但既有 80 → 缺额 20 转移给 b(30)/c(10) 空间，比例 3:1
    cap = allocate_zone(100.0, {"a": 80.0}, ["a", "b", "c"], shares)
    assert cap["a"] == 80.0
    assert cap["b"] == 45.0  # 30 + 20×0.75
    assert cap["c"] == 15.0  # 10 + 20×0.25
    assert sum(cap.values()) == pytest.approx(140.0)


def test_allocate_renormalizes_eligible_shares():
    """eligible 仅含 b/c（a 被 siting 排除）：份额重归一化（0.3+0.1 → 比例放大）。"""
    shares = {"a": 0.6, "b": 0.3, "c": 0.1}
    cap = allocate_zone(100.0, {}, ["b", "c"], shares)
    assert cap["b"] == pytest.approx(75.0)
    assert cap["c"] == pytest.approx(25.0)
```

- [ ] **Step 3: 跑测试确认失败**

Run: `uv run pytest tests/test_scripts/test_traditional_scheme.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'orchestration.experiments.traditional_scheme'`

- [ ] **Step 4: 实现定容函数**

```python
# orchestration/experiments/traditional_scheme.py（本任务只写定容部分）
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
"""
from __future__ import annotations

from typing import Any

from contracts import Config

SAFETY_FACTOR = 1.15  # GB 50736-2012 供暖设计裕量
CHP_SHARE = 0.6       # 热化系数惯例
GAS_BOILER_SHARE = 0.3  # 调峰锅炉惯例
RESIDUAL_SHARE = 0.1  # 其余源（总量，均分）

# siting 字段映射：tech → (字段名, 可用判定)。无字段的技术恒可用。
_SITING_FIELDS: dict[str, tuple[str, Any]] = {
    "solar_thermal": ("solar_max_mw", lambda v: (v or 0.0) > 0.0),
    "water_source_hp": ("water_source_available", lambda v: bool(v)),
    "industrial_waste_heat": ("waste_heat_max_mw", lambda v: (v or 0.0) > 0.0),
}


def base_shares(enabled_sources: list[str]) -> dict[str, float]:
    """传统经验份额：CHP 0.6 / 燃气锅炉 0.3 / 其余均分剩余 0.1，Σ=1。

    无基荷/调峰源（coal_chp/gas_boiler 均缺）时全部源均分；缺其一
    时其份额归一化到存在的那类（0.6/0.9 或 0.3/0.9 缩放）。
    """
    fixed = {"coal_chp": CHP_SHARE, "gas_boiler": GAS_BOILER_SHARE}
    present_fixed = [s for s in enabled_sources if s in fixed]
    others = [s for s in enabled_sources if s not in fixed]
    if not present_fixed:
        per = 1.0 / len(enabled_sources)
        return {s: per for s in enabled_sources}
    fixed_total = sum(fixed[s] for s in present_fixed)
    shares = {s: fixed[s] / fixed_total * (1.0 - RESIDUAL_SHARE) for s in present_fixed}
    if others:
        per = RESIDUAL_SHARE / len(others)
        shares.update({s: per for s in others})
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


def traditional_capacities(
    config: Config, source_ids: list[str]
) -> tuple[dict[str, dict[str, float]], float]:
    """传统定容：({源: {zone: 最终装机 MW}}, 新增年化 CAPEX CNY)。

    总装机 = Σ zone 设计负荷 × 1.15（按 spatial.zones 过滤陈旧
    building_stats 键）；每 zone 独立分配（zone 总量 = 该 zone
    设计负荷 × 1.15）。CAPEX = Σ 新增 MW × capex_ann × 1000。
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
            capex_cny += new_mw * 1000.0 * capex_ann.get(s, 0.0)
    return capacities, capex_cny
```

- [ ] **Step 5: 跑测试确认通过**

Run: `uv run pytest tests/test_scripts/test_traditional_scheme.py -v`
Expected: PASS (10 passed)

- [ ] **Step 6: Commit**

```bash
git add orchestration/experiments/__init__.py orchestration/experiments/traditional_scheme.py tests/test_scripts/test_traditional_scheme.py
git commit -m "feat(experiments): P1-5 传统定容模块——总量×1.15 + 经验份额 + 利旧抵减"
```

### Task 2: traditional_scheme 运行侧（A/B 格 + 归因 + CLI）

**Files:**
- Modify: `orchestration/experiments/traditional_scheme.py`（追加运行/归因/CLI）
- Create: `orchestration/experiments/__main__.py`
- Test: `tests/test_scripts/test_traditional_scheme.py`（追加归因测试）

- [ ] **Step 1: 写失败测试（归因合成 + CLI 存在性）**

```python
# 追加到 tests/test_scripts/test_traditional_scheme.py
from orchestration.experiments.traditional_scheme import attribution, read_d_cells


def test_attribution_positive_gaps():
    """四格归因：B−A 调度价值、C−A 定容价值、D−A 总价值（正值 = 改善）。"""
    a = {"cost_cny": 200.0, "emission_tco2": 100.0}
    b = {"cost_cny": 160.0, "emission_tco2": 80.0}
    c = {"cost_cny": 150.0, "emission_tco2": 90.0}
    d = {"cost_cny": 120.0, "emission_tco2": 60.0}
    at = attribution(a, b, c, d)
    assert at["dispatch_value_cost_pct"] == pytest.approx(20.0)   # (200−160)/200
    assert at["sizing_value_cost_pct"] == pytest.approx(25.0)     # (200−150)/200
    assert at["total_value_cost_pct"] == pytest.approx(40.0)      # (200−120)/200
    assert at["dispatch_value_emission_pct"] == pytest.approx(20.0)
    assert at["total_value_emission_pct"] == pytest.approx(40.0)


def test_attribution_negative_gap():
    """负值 = 劣化（如 A 比 D 更便宜时为负），如实输出。"""
    a = {"cost_cny": 100.0, "emission_tco2": 50.0}
    d = {"cost_cny": 120.0, "emission_tco2": 40.0}
    at = attribution(a, a, a, d)
    assert at["total_value_cost_pct"] == pytest.approx(-20.0)
    assert at["total_value_emission_pct"] == pytest.approx(20.0)


def test_read_d_cells_from_baseline(tmp_path):
    """C/D 格从 baseline_{tier}/result.json 读取（P1-3 产物契约）。"""
    import json
    exp = tmp_path / "experiments" / "baseline_virtual-north-001"
    exp.mkdir(parents=True)
    (exp / "result.json").write_text(json.dumps({
        "lp": {"cost_cny": 4.87e8, "emission_tco2": 445.0},
        "baseline": {"total_cost": 4.82e8, "total_emission": 459.8,
                     "violation_count": 0},
    }))
    c, d = read_d_cells(tmp_path / "experiments", "virtual-north-001")
    assert c["cost_cny"] == 4.82e8
    assert d["cost_cny"] == 4.87e8
    assert d["emission_tco2"] == 445.0
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_scripts/test_traditional_scheme.py -k "attribution or read_d" -v`
Expected: FAIL with `ImportError: cannot import name 'attribution'`

- [ ] **Step 3: 实现运行侧 + 归因 + CLI**

```python
# 追加到 orchestration/experiments/traditional_scheme.py
"""（继续）运行侧 A/B 格、归因合成、CLI。"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DERIVED = _PROJECT_ROOT / "data" / "derived"
_OP_TIMEOUT_S = 7200

TIERS = ["virtual-north-001", "virtual-smallcity-001", "virtual-south-001"]


def run_a(config: Any, model_input: Any, capacities: dict) -> dict:
    """A 格：merit-order 传统运行（无爬坡/储热/舒适约束）。"""
    from thermanexus.optimization.benchmarks import run_persistence_benchmark

    res = run_persistence_benchmark(config, model_input, capacities)
    return {
        "cost_cny": float(res["total_cost"]),
        "emission_tco2": float(res["total_emission"]),
        "violations": int(res["violation_count"]),
    }


def run_b(config: Any, model_input: Any, capacities: dict) -> dict:
    """B 格：同一传统容量跑全季运行 LP（储热显式置零，管径用场景默认）。

    返回含 status——infeasible 如实记录（C6 温度可行性/管容/换热站），
    不伪造 cost/emission（置 None）。
    """
    import pyomo.environ as pyo
    from thermanexus.optimization.objectives import build_emission_objective
    from thermanexus.optimization.operation import build_operation_model
    from thermanexus.optimization.solver import solve

    op_model = build_operation_model(
        config, model_input, capacities,
        storage_capacities={},  # 储热显式置零（fix_storage 缺键会保静态值）
    )
    result = solve(op_model, solver_timeout_s=_OP_TIMEOUT_S)
    if result.status not in ("ok", "optimal"):
        return {"status": result.status, "cost_cny": None, "emission_tco2": None}
    cost = float(result.objective)
    build_emission_objective(op_model, config)
    emission = float(pyo.value(op_model.emission_expr))
    return {"status": result.status, "cost_cny": cost, "emission_tco2": emission}


def read_d_cells(experiments_dir: Path, tier: str) -> tuple[dict, dict]:
    """C/D 格读 P1-3 产物：C = baseline 块（LP定容+merit-order），
    D = lp 块（LP定容+LP运行，同 operation_result.json 同解）。

    文件缺失抛 FileNotFoundError（提示先跑 P1-3）。
    """
    path = experiments_dir / f"baseline_{tier}" / "result.json"
    if not path.exists():
        raise FileNotFoundError(
            f"{path} 不存在——先跑 P1-3 baseline_compare 再跑本实验"
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    bl = data["baseline"]
    lp = data["lp"]
    c = {"cost_cny": float(bl["total_cost"]), "emission_tco2": float(bl["total_emission"])}
    d = {"cost_cny": float(lp["cost_cny"]), "emission_tco2": float(lp["emission_tco2"])}
    return c, d


def attribution(a: dict, b: dict, c: dict, d: dict) -> dict:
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


def _git_meta() -> dict:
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


def run_one(tier: str) -> dict:
    from thermanexus.data.pipeline import assemble_model_input, run_scenario_pipeline
    from thermanexus.data.paths import scenario_path

    path = scenario_path(tier)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{tier}' not found at {path}")
    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(tier, scenario_path=path)
    full_mi = assemble_model_input(pipeline.config, pipeline.weather, pipeline.demand_dict, None)
    source_ids = full_mi.source_ids
    capacities, capex_cny = traditional_capacities(pipeline.config, source_ids)

    a = run_a(pipeline.config, full_mi, capacities)
    b = run_b(pipeline.config, full_mi, capacities)
    c, d = read_d_cells(_DERIVED / "experiments", tier)

    result = {
        "experiment": "P1-5",
        "scenario_id": tier,
        "traditional_scheme": {
            "safety_factor": SAFETY_FACTOR,
            "shares": base_shares(source_ids),
            "capacities_mw": capacities,
            "capex_annual_cny": round(capex_cny, 2),
            "no_storage": True,
            "note": "静态设计负荷定容（总量平衡）+ 经验份额独立定容 + 双运行",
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
    print(f"[P1-5 {tier}] A={a['cost_cny']:.2e} B={b['cost_cny']} "
          f"C={c['cost_cny']:.2e} D={d['cost_cny']:.2e} (CNY)")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tier", required=True, choices=TIERS)
    args = parser.parse_args()
    run_one(args.tier)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: 创建 __main__.py 统一入口（本任务只注册 traditional_scheme）**

```python
# orchestration/experiments/__main__.py
"""实验统一入口：python -m orchestration.experiments <name> [args...]。

迁移完成后 MODULES 覆盖全部 14 个实验模块。
"""
import argparse
import importlib
import sys

MODULES = ["traditional_scheme"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=MODULES, help="实验模块名")
    args, rest = parser.parse_known_args()
    mod = importlib.import_module(f"orchestration.experiments.{args.name}")
    sys.argv = [f"orchestration.experiments.{args.name}", *rest]
    return mod.main()


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 5: 跑测试确认通过**

Run: `uv run pytest tests/test_scripts/test_traditional_scheme.py -v`
Expected: PASS (13 passed)

- [ ] **Step 6: 小规模冒烟（B 格验证构建+求解链路，north 档全季 LP ~50s）**

Run: `uv run python -m orchestration.experiments.traditional_scheme --tier virtual-north-001`
Expected: 打印 `[P1-5 virtual-north-001] A=... B=... C=... D=...`；检查 `data/derived/experiments/traditional_virtual-north-001/result.json` 存在、B 格 status 为 ok/optimal 或如实记录 infeasible；A 格 violations 合理（传统容量 ≥ 1.15×峰值，应接近 0）

- [ ] **Step 7: Commit**

```bash
git add orchestration/experiments/traditional_scheme.py orchestration/experiments/__main__.py tests/test_scripts/test_traditional_scheme.py
git commit -m "feat(experiments): P1-5 运行侧 A/B 格 + 四格归因 + CLI"
```

### Task 3: 三档 SLURM 运行 + 结果核对

**Files:**
- Create: `scripts/sbatch_exp_p1_5_traditional.sbatch`

- [ ] **Step 1: 创建 sbatch（数组作业 3 档）**

```bash
#!/bin/bash
#SBATCH --job-name=p15_traditional
#SBATCH --output=logs/p15_traditional_%A_%a.log
#SBATCH --error=logs/p15_traditional_%A_%a.err
#SBATCH --array=0-2
#SBATCH --time=01:00:00
#SBATCH --cpus-per-task=4
#SBATCH --mem=8G

TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
TIER=${TIERS[$SLURM_ARRAY_TASK_ID]}
mkdir -p logs
uv run python -m orchestration.experiments.traditional_scheme --tier "$TIER"
```

- [ ] **Step 2: 提交并等待完成**

Run: `mkdir -p logs && sbatch scripts/sbatch_exp_p1_5_traditional.sbatch && squeue -u $USER`
Expected: 3 个作业 COMPLETED（`sacct -j <jobid> --format=JobID,State,Elapsed`）

- [ ] **Step 3: 结果核对（三档 result.json）**

Run:
```bash
for t in virtual-north-001 virtual-smallcity-001 virtual-south-001; do
  python3 -c "import json; r=json.load(open('data/derived/experiments/traditional_$t/result.json')); print('$t', 'A_cost=', r['cell_a_merit_order']['cost_cny'], 'B=', r['cell_b_lp_dispatch']['status'], r['cell_b_lp_dispatch']['cost_cny'], 'attr=', r['attribution_pct'])"
done
```
Expected: 三档 B 格 status optimal（或如实 infeasible 且有诊断注记）；attribution 值合理（D 优于 A 的档 cost 总价值为正）；north 若出现 cost_gap 类负值（如 D−A 为负）如实保留并记入报告口径注记

- [ ] **Step 4: Commit**

```bash
git add scripts/sbatch_exp_p1_5_traditional.sbatch
git commit -m "feat(experiments): P1-5 三档 SLURM 数组作业"
```

---

## Phase B — 实验迁入 orchestration/experiments/

> 模式（每个迁移任务相同）：`git mv` → 删 sys.path hack → 修导入 → 更新本脚本对应测试导入 → 跑该测试 + ruff → commit。
> 各任务独立、可并行（subagent 分工）；**不触碰** scripts/ 留用工具与 _diag_*。

### Task 4: 样板迁入——baseline_compare.py（建立模式）

**Files:**
- Move: `scripts/experiments/baseline_compare.py` → `orchestration/experiments/baseline_compare.py`
- Modify: `tests/test_scripts/test_baseline_compare.py`（import）
- Test: `tests/test_scripts/test_baseline_compare.py`

- [ ] **Step 1: git mv + 删 sys.path hack**

Run: `git mv scripts/experiments/baseline_compare.py orchestration/experiments/baseline_compare.py`

删除以下三行（原 31-33 行）：
```python
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
```
（保留 `from pathlib import Path`；若 `import sys` 不再使用则删除）

- [ ] **Step 2: 修导入**

原 `from orchestration.core.planning import ...`、`from thermanexus...` 保持不动（orchestration 包内正常导入）；更新模块 docstring 用法示例：`uv run python -m orchestration.experiments.baseline_compare --scenario virtual-south-001 --k 12`；`meta.json` 的 `command` 字段同步改为 `baseline_compare.py --scenario ...`（保持不变亦可，标注）。

- [ ] **Step 3: 更新测试导入**

```python
# tests/test_scripts/test_baseline_compare.py 第 4 行
from orchestration.experiments.baseline_compare import compute_gap_pcts
```

- [ ] **Step 4: 验证**

Run: `uv run pytest tests/test_scripts/test_baseline_compare.py -v && uv run ruff check orchestration/experiments/baseline_compare.py`
Expected: PASS + ruff clean（若 `import sys` 删除后仍有 E/F 告警，按告警修）

- [ ] **Step 5: 冒烟（dry 导入验证）**

Run: `uv run python -c "from orchestration.experiments.baseline_compare import run_one; print('ok')"`
Expected: `ok`

- [ ] **Step 6: Commit**

```bash
git add -A orchestration/experiments/baseline_compare.py tests/test_scripts/test_baseline_compare.py
git commit -m "refactor(experiments): baseline_compare 迁入 orchestration/experiments/"
```

### Task 5: experiments/ 其余 7 脚本迁入

**Files:** 下表 7 组（每组：源文件 + 对应 test_scripts 测试文件）

| 脚本 | 对应测试 |
|---|---|
| pareto_sweep.py | test_pareto_sweep.py |
| carbon_sweep.py | test_carbon_sweep.py |
| exergy_compare.py | test_exergy_compare.py |
| financial_compare.py | （无专属 test_scripts 文件则跳过测试步） |
| screening_compare.py | test_screening_compare.py |
| reuse_greenfield.py | test_reuse_greenfield.py |
| collect_results.py | test_collect_results.py |

- [ ] **Step 1: 逐个执行迁入（每组 4 步，模式同 Task 4）**

```bash
git mv scripts/experiments/<name>.py orchestration/experiments/<name>.py
# ① 删该文件头部 sys.path hack（_PROJECT_ROOT = Path(__file__).resolve().parents[N] 3 行 + 不再使用的 import sys）
# ② 改 docstring 用法示例为 python -m orchestration.experiments.<name>
# ③ 对应 tests/test_scripts/test_<name>.py 的 from scripts.experiments.<name> import → from orchestration.experiments.<name> import
# ④ 验证：uv run pytest tests/test_scripts/test_<name>.py -v && uv run ruff check orchestration/experiments/<name>.py
```

- [ ] **Step 2: 逐个 commit（每个脚本一个 commit）**

```bash
git add -A orchestration/experiments/<name>.py tests/test_scripts/test_<name>.py
git commit -m "refactor(experiments): <name> 迁入 orchestration/experiments/"
```

- [ ] **Step 3: 全量冒烟**

Run: `uv run python -c "import orchestration.experiments.baseline_compare, orchestration.experiments.pareto_sweep, orchestration.experiments.carbon_sweep, orchestration.experiments.exergy_compare, orchestration.experiments.screening_compare, orchestration.experiments.reuse_greenfield, orchestration.experiments.collect_results; print('ok')"`
Expected: `ok`（financial_compare 若无法无参导入，用其模块级 import 验证）

### Task 6: 根级 6 脚本迁入

**Files:** 下表 6 组

| 脚本 | 对应测试 | 备注 |
|---|---|---|
| clustering_compare.py | test_clustering_compare.py | P0-2 |
| scaling_law_invest.py | test_scaling_law_invest.py | P0-4 |
| sensitivity_sweep.py | test_sensitivity_sweep.py | P1-2 |
| mpc_mode_compare.py | test_mpc_mode_compare.py | P1-1 |
| peak_design_baseline.py → peak_design.py | test_peak_design_baseline.py | docstring 顶部加一行 `legacy: 定容口径（动态峰值×1.15 均分）已被 P1-5 traditional_scheme 取代，保留供 C1 雷达对照` |
| run_r1_end_to_end.py | （无专属测试则跳过） | 批次 5 验收链 |

- [ ] **Step 1: 逐个执行（模式同 Task 4，import 改为 `from scripts.<name> import` → `from orchestration.experiments.<name> import`）**

peak_design 命名：
```bash
git mv scripts/peak_design_baseline.py orchestration/experiments/peak_design.py
```

- [ ] **Step 2: 逐个 commit + 冒烟**

Run: `uv run pytest tests/test_scripts/test_clustering_compare.py tests/test_scripts/test_scaling_law_invest.py tests/test_scripts/test_sensitivity_sweep.py tests/test_scripts/test_mpc_mode_compare.py tests/test_peak_design_baseline.py -v`
Expected: PASS

### Task 7: 残留引用清扫 + __main__ 注册 + 版本 bump + CLAUDE.md

**Files:**
- Modify: `orchestration/experiments/__main__.py`（MODULES 补全 14）
- Modify: `pyproject.toml`（0.1.52 → 0.1.53）
- Modify: `CLAUDE.md`、`orchestration/CLAUDE.md`

- [ ] **Step 1: 全库残留引用扫描**

Run: `grep -rn "scripts\.experiments\|scripts\.clustering_compare\|scripts\.scaling_law\|scripts\.sensitivity_sweep\|scripts\.mpc_mode_compare\|scripts\.peak_design\|scripts\.run_r1" --include="*.py" . | grep -v ".venv"`
Expected: 仅剩历史计划文档（docs/superpowers/plans/2026-08-1*.md、docs/archived/——历史记录保留不改）；代码零残留。若有遗漏，逐个修

- [ ] **Step 2: sbatch 路径更新（12 个文件）**

`scripts/sbatch_exp_*.sbatch` 中所有迁移脚本路径改为 `python -m orchestration.experiments.<name>`：

```bash
grep -rln "scripts/experiments\|scripts/clustering_compare\|scripts/scaling_law_invest\|scripts/sensitivity_sweep\|scripts/mpc_mode_compare\|scripts/run_r1_end_to_end" scripts/sbatch_exp_*.sbatch
# 逐个编辑：uv run python scripts/experiments/baseline_compare.py → uv run python -m orchestration.experiments.baseline_compare
# 注意：b0_tiers（virtual_scenario_gen）/ b4_figures（make_deliverable_figures）不动；peak_design 无 sbatch 引用则跳过
```

Expected: `grep -rln "scripts/experiments\|scripts/clustering_compare\|scripts/scaling_law_invest\|scripts/sensitivity_sweep\|scripts/mpc_mode_compare\|scripts/run_r1_end_to_end" scripts/sbatch_exp_*.sbatch` 输出为空（12 个文件：b1_pareto、b2_baseline、b2_carbon、b2_exergy、b2_financial、s9_screening、b1_clustering、b1_clustering_accscan、b1_scaling、b2_endtoend、b2_sensitivity、b3_mpc、b3_virtual_rerun、b3_wuhan_rerun）

- [ ] **Step 3: __main__.py MODULES 补全**

```python
MODULES = [
    "baseline_compare", "pareto_sweep", "carbon_sweep", "exergy_compare",
    "financial_compare", "screening_compare", "reuse_greenfield",
    "collect_results", "clustering_compare", "scaling_law_invest",
    "sensitivity_sweep", "mpc_mode_compare", "peak_design",
    "run_r1_end_to_end", "traditional_scheme",
]
```

- [ ] **Step 4: 版本 bump**

pyproject.toml `version = "0.1.52"` → `version = "0.1.53"`

- [ ] **Step 5: CLAUDE.md 更新**

根 CLAUDE.md 架构图 orchestration 段追加一行：
```
  ├── experiments/ ← 实验模块（14 个：P0-P2 + P1-5），python -m orchestration.experiments <name>
```
orchestration/CLAUDE.md 模块清单表补 experiments/ 行（职责：离线实验批量运行，result/meta.json 落盘 data/derived/experiments/，入口 __main__.py）

- [ ] **Step 6: 全套件回归 + 提交**

Run: `uv run pytest -q 2>&1 | tail -5 && uv run ruff check orchestration/experiments/`
Expected: 与迁移前一致的通过数（基线 2489 passed / 3 预存失败——对比 `git stash` 前数字，不允许新增失败）+ ruff clean

```bash
git add -A
git commit -m "chore(experiments): 迁移收尾——__main__ 注册 14 模块 + 版本 0.1.53 + CLAUDE.md"
```

---

## Phase C — 报告收尾

### Task 8: v2 报告 P1-5 章节 + 图 + 数据清单

**Files:**
- Modify: `reports/260816/实验计划v2-虚拟场景主战场-报告.md`
- Modify: `reports/260816/make_report_figures.R`

- [ ] **Step 1: 报告新增 §5.5（表格模板，数字填自 result.json）**

```markdown
### 5.5 P1-5 传统全流程方案对照（规划方法论基准，新增）

**结论先行**：……（从 result.json 提取三档四格数字后撰写；格式沿用 P1-3 口径注记风格）

**方法**：传统方案 = 静态设计负荷×1.15 总量定容 + 经验份额（CHP 0.6/锅炉 0.3/其余 0.1）
独立定容 + 不配储热；双运行（A 格 merit-order / B 格全季运行 LP）；C/D 格读 P1-3 产物。
四格归因：B−A 调度价值、C−A 定容价值、D−A 总价值。

| 档位 | A 成本（亿） | B 成本 | C 成本 | D 成本 | 调度价值 | 定容价值 | 总价值 | A 排放 | D 排放 |
|---|---|---|---|---|---|---|---|---|---|
| virtual-north-001 | … | … | … | … | …% | …% | …% | … | … |
| virtual-smallcity-001 | … | … | … | … | … | … | … | … | … |
| virtual-south-001 | … | … | … | … | … | … | … | … | … |

![四格归因](figures/fig_traditional_scheme.png)

**口径注记（H15）**：① 传统方案与我们的方案同技术池，差异仅在规划方式（总量平衡/
独立定容/经验外推 vs 时序匹配/联合决策/物理内推）；② 定容用静态设计热负荷
（building_stats，面积×热指标，陈旧键已按 zones 过滤）；③ 不配储热——总量平衡法
无时序概念；④ B 格储热显式置零、管径用场景默认；⑤ A 格 merit-order 无舒适约束，
violations 与 B/D 格 C7 合规口径不同，如实标注；⑥ B 格 infeasible（C6/管容/换热站）
如实记录。
```

- [ ] **Step 2: R 图（追加 make_report_figures.R）**

按现有 ggplot2 模式（jsonlite 读 `data/derived/experiments/traditional_{tier}/result.json`）追加 `fig_traditional_scheme.png`：三档分面柱状——A/B/C/D 四格成本（亿元）+ 排放（kt）双面板；每档标注调度/定容/总价值 %。重跑 `conda run -n r-env Rscript reports/260816/make_report_figures.R` 验证生成。

- [ ] **Step 3: 数据清单更新**

报告 §9 数据清单追加：`data/derived/experiments/traditional_{tier}/result.json`（P1-5 四格归因）

- [ ] **Step 4: 全档数字交叉核对 + Commit**

核对：三档 result.json 数字与报告表格逐格一致；`experiments_summary.json` 若 collect_results 覆盖该实验则刷新（`python -m orchestration.experiments.collect_results`）

```bash
git add reports/260816/实验计划v2-虚拟场景主战场-报告.md reports/260816/make_report_figures.R
git commit -m "docs(report): v2 报告新增 §5.5 P1-5 传统全流程对照 + 归因图"
```

---

## 自审清单

- [ ] Spec 覆盖：定容规则（T1）、双运行 A/B（T2）、C/D 读取 + 归因（T2）、储热置零（T2 run_b）、陈旧键过滤（T1 traditional_capacities）、利旧口径（T1 allocate_zone）、siting 转移（T1 zone_eligible）、SLURM 三档（T3）、迁移 14 脚本（T4-T6）、测试 import 同步（T4-T7）、sbatch 更新（T7 Step 2，12 文件）、版本 bump（T7 Step 4）、报告/图/数据清单（T8）
- [ ] 类型一致性：`read_d_cells(experiments_dir, tier)`（T2 测试与实现一致）、`allocate_zone(zone_total_mw, existing_mw, eligible, shares)`（T1 测试与实现一致）、`_PROJECT_ROOT = parents[2]`（orchestration/experiments/ 到仓库根 2 级）
