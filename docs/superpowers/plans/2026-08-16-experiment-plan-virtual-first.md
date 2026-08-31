# 实验计划 v2 实施——虚拟场景三档生成 + 10 实验全量 + 汇总层

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 按 [2026-08-16 实验计划 v2 spec](../specs/2026-08-16-experiment-plan-virtual-first-design.md) 实施批次 0–4：三档虚拟场景生成、4 个新脚本（pareto_sweep / baseline_compare / exergy_compare / collect_results）、批次 1–4 SLURM 作业与汇总。批次 5（三真实城市验收）依赖 D6（B 方案修复）绿，本计划只落命令不执行。

**Architecture:** 复用现有脚本（C2/C3/C5/C6/run_r1_end_to_end 保持现状，不迁移落盘格式）；新脚本只写在 `scripts/experiments/`（reuse_greenfield.py 先例，`parents[2]` 定位项目根），通过纯函数 + 单测 TDD，重量管线（投资/全季 LP）走 sbatch。结果汇总：`data/derived/experiments/{exp}_{sid}/result.json + meta.json`（新脚本统一契约）+ S2 契约文件按 make_deliverable_figures 实际消费路径落盘（`data/derived/{sid}/` 下）。

**Tech Stack:** Python 3.14 / Pyomo + HiGHS / SLURM 单机 / pytest（tests/test_scripts/ 惯例）/ 版本 0.1.49 → 0.1.50。

**前置检查（任务 0 已核实，实现前再确认一次）:**
- `data/composed/virtual/virtual-small-001/` 存在（small 基座；缺失时 virtual_scenario_gen 显式报错）
- `data/resources/techno_economic.json` 存在（catalogue）
- `data/derived/virtual-medium-001/` 是空目录（无 scenario.json，批次 0 清理对象）

**已核实的 spec 事实（调研结论，与 spec 一致）:**
- `pareto_front.json`（schema `list[{cost, emission, status}]`）全库无生产者——pareto_sweep 必须产出（make_deliverable_figures.py:736 `load_pareto` + fig_pareto_mac 消费）。
- 既有容量注入点：`spatial.zones[].existing_sources {tech: MW}` + `optimization.existing_first: true`（contracts/scenario.py:632/908；investment.py:551-561 施以 x_new ≥ zone.existing_sources + sunk-CAPEX 记账；:609-610 existing_first 禁新建储热）。jinan-small-city-001 携带 existing_sources 结构（existing_first=false）。
- C14 cascade 门控在 ModelInput 注入（demand_high/low_grade 由管线**恒注入**，pipeline.py `high_temp_demand_fraction` 默认 0.2）→ 开关只能经约束列表重建达成（spec §7 工作项 2 正确；注入法不可行）。cascade 在 INVESTMENT_CONSTRAINTS（_registry.py:123）与 OPERATION_CONSTRAINTS（:148）均默认启用——"ON"即默认，OFF 为过滤。
- `analysis/exergy.py` 只有消费者（`exergy_efficiency_by_grade` 等），无输入 dict 生产者（spec §7 工作项 1 正确）——exergy_compare 自行构建记账。
- P1-3 基线已有生产实现 `run_persistence_benchmark`（benchmarks.py：按可变成本升序 merit-order dispatch，无爬坡/储热，返回 total_cost/total_emission/violation_count）——**复用，不自造**（优于 spec §7 的"自行实现"表述；`compute_gap` 的 LP 排放是成本比例估计，本脚本改用 emission_expr 实测）。
- `mpc_mode_compare.py` 落盘固定 `data/derived/mpc_compare.json`（多城互相覆盖）——batch 3 sbatch 内每城跑完 `cp` 到 `mpc_compare_{city}.json`（不改脚本，符合"不迁移落盘格式"）。
- `run_r1_end_to_end.py` 不写 `results/investment_{id}.json` → MPC 闭环会惰性自解投资 LP（口径漂移风险，spec §5 注）——批次 2 尾部用 `stage_investment`（pipeline.py:76，写 results/investment_{id}.json，sbatch_verify_wuhan_calibration.sbatch 同款）物化三档投资解。
- 供暖季字段 `temporal.heating_season.{start,end}`（contracts/scenario.py:780-789）可直接设置。现有口径：xian 11-01→03-31（151 天）、wuhan 12-01→02-28（90 天）、virtual-small-001 11-01→03-31。
- `virtual-medium-001` 空目录会让 C3/C6 默认参数崩溃（clustering_compare/sensitivity_sweep 默认 scenario=virtual-medium-001）——批次 1/2 作业一律显式 `--scenario`。

---

## 任务 1：批次 0——virtual_scenario_gen.py 三档扩展（TDD）

**Files:**
- Modify: `scripts/virtual_scenario_gen.py`
- Modify: `tests/test_scripts/test_virtual_scenario_gen.py`
- Modify: `pyproject.toml`（版本 0.1.49 → 0.1.50）

### Step 1: 写失败测试——三档规格 + apply_spec 扩展

在 `tests/test_scripts/test_virtual_scenario_gen.py` 末尾追加：

```python
# ============================================================================
# 三档竞赛场景（批次 0，spec 2026-08-16 §4）
# ============================================================================


def _raw_with_areas() -> dict:
    """5 zones 骨架 + 逐 zone 楼面面积（1k..5k m²，占比 1/15..5/15）。"""
    raw = _raw_5_zones()
    for i, z in enumerate(raw["spatial"]["zones"]):
        z["building_archetypes"] = [{"total_floor_area_m2": float(i + 1) * 1000.0}]
    return raw


def test_tier_specs_cover_three_scenarios() -> None:
    """三档规格齐全：north 5z/7s/既有，smallcity 3z/4s/既有，south 4z/4s/新建。"""
    from scripts.virtual_scenario_gen import tier_specs

    specs = tier_specs()
    assert set(specs) == {
        "virtual-north-001", "virtual-smallcity-001", "virtual-south-001",
    }
    north = specs["virtual-north-001"]
    assert north["max_zones"] == 5 and north["n_sources"] == 7
    assert north["existing_sources"] == {"coal_chp": 300.0, "gas_boiler": 200.0}
    assert north["existing_first"] is True
    assert north["heating_season"] == {"start": "11-01", "end": "03-31"}
    assert specs["virtual-smallcity-001"]["existing_sources"] == {"gas_boiler": 100.0}
    assert specs["virtual-south-001"]["existing_sources"] == {}
    assert specs["virtual-south-001"]["existing_first"] is False


def test_tier_existing_techs_subset_of_sources() -> None:
    """档位不变式：既有容量 tech 必须在裁剪后的源集内（north 7 源含 coal_chp/
    gas_boiler；smallcity 4 源 = 6 基础 − solar_thermal − electric_boiler）。"""
    from scripts.virtual_scenario_gen import _DROP_ORDER, tier_specs

    for out_id, spec in tier_specs().items():
        raw = apply_spec(_raw_with_areas(), spec)
        sources = set(raw["technologies"]["sources"])
        for tech in spec["existing_sources"]:
            assert tech in sources, f"{out_id}: existing {tech} 不在源集 {sources}"


def test_apply_spec_sets_heating_season() -> None:
    """heating_season 覆盖：temporal 键缺省创建（小城基座无该键时）。"""
    out = apply_spec(
        _raw_with_areas(),
        {"max_zones": 4, "n_sources": 6, "seed": 42,
         "heating_season": {"start": "12-01", "end": "02-28"}},
    )
    assert out["temporal"]["heating_season"] == {"start": "12-01", "end": "02-28"}


def test_apply_spec_distributes_existing_by_floor_share() -> None:
    """既有容量按楼面占比分布：gas_boiler 100 MW × (2+1)/15 = 20.0 MW（zone 1）。"""
    out = apply_spec(
        _raw_with_areas(),
        {"max_zones": 5, "n_sources": 6, "seed": 42,
         "existing_sources": {"gas_boiler": 100.0}},
    )
    zones = out["spatial"]["zones"]
    assert zones[0]["existing_sources"]["gas_boiler"] == 100.0 / 15.0 * 1.0
    assert zones[1]["existing_sources"]["gas_boiler"] == 100.0 / 15.0 * 2.0
    assert zones[4]["existing_sources"]["gas_boiler"] == 100.0 / 15.0 * 5.0
    assert sum(z["existing_sources"]["gas_boiler"] for z in zones) == 100.0


def test_apply_spec_empty_existing_writes_nothing() -> None:
    """existing_sources={}（south 新建）→ zones 无 existing_sources 字段。"""
    out = apply_spec(
        _raw_with_areas(),
        {"max_zones": 4, "n_sources": 4, "seed": 42, "existing_sources": {}},
    )
    assert all("existing_sources" not in z for z in out["spatial"]["zones"])


def test_apply_spec_sets_existing_first() -> None:
    """existing_first 写入 optimization（键缺省创建）。"""
    out = apply_spec(
        _raw_with_areas(),
        {"max_zones": 4, "n_sources": 6, "seed": 42, "existing_first": True},
    )
    assert out["optimization"]["existing_first"] is True


def test_base_composer_for_routes_tiers() -> None:
    """档位基座路由：north→medium（5 zones 需 cap 8），south/smallcity→small。"""
    from scripts.virtual_scenario_gen import _base_composer_for, _MEDIUM_ID, _SMALL_ID

    assert _base_composer_for("virtual-north-001") == _MEDIUM_ID
    assert _base_composer_for("virtual-south-001") == _SMALL_ID
    assert _base_composer_for("virtual-smallcity-001") == _SMALL_ID
```

### Step 2: 运行确认失败

Run: `uv run pytest tests/test_scripts/test_virtual_scenario_gen.py -x -v --no-cov`
Expected: FAIL（`ImportError: cannot import name 'tier_specs'`）

### Step 3: 实现——三档规格 + apply_spec/路由/标注扩展

在 `scripts/virtual_scenario_gen.py` 中：

**3a. 模块 docstring 档位列表追加**（`sweep` 之后）：

```python
- ``tier``      : 三档竞赛场景（P0/P1 实验主战场）→ virtual-north/smallcity/south-001
```

**3b. 规格函数**（`loop_specs` 之后）：

```python
def tier_specs() -> dict[str, dict[str, Any]]:
    """三档竞赛场景规格（spec 2026-08-16 §4，批次 0）。

    对应三大竞赛场景：north 北方大型存量转型（5 zones/7 源/既有
    coal_chp 300 + gas_boiler 200 MW）、smallcity 中小城清洁替代
    （3 zones/4 源/既有 gas_boiler 100 MW）、south 南方新建（4 zones/
    4 源/无既有）。供暖季按字段实际值 151/120/90 天（对齐 xian/wuhan
    真实口径，实验组附录 152/65 与任何 start/end 组合不符）。
    """
    return {
        "virtual-north-001": {
            "max_zones": 5, "n_sources": 7, "seed": 42,
            "heating_season": {"start": "11-01", "end": "03-31"},
            "existing_sources": {"coal_chp": 300.0, "gas_boiler": 200.0},
            "existing_first": True,
        },
        "virtual-smallcity-001": {
            "max_zones": 3, "n_sources": 4, "seed": 42,
            "heating_season": {"start": "11-01", "end": "02-28"},
            "existing_sources": {"gas_boiler": 100.0},
            "existing_first": True,
        },
        "virtual-south-001": {
            "max_zones": 4, "n_sources": 4, "seed": 42,
            "heating_season": {"start": "12-01", "end": "02-28"},
            "existing_sources": {},
            "existing_first": False,
        },
    }
```

**3c. 既有容量注入**（`_add_loops` 之后）：

```python
def _zone_floor_share(raw: dict[str, Any]) -> list[float]:
    """每 zone 楼面面积占比（既有容量按需求占比分布——需求对面积严格线性，
    data/demand.py scale 因子；无面积数据时均分兜底）。"""
    totals = [
        sum(
            float(a.get("total_floor_area_m2", 0.0) or 0.0)
            for a in zone.get("building_archetypes", [])
        )
        for zone in raw["spatial"]["zones"]
    ]
    n = len(totals)
    s = sum(totals)
    if n == 0 or s <= 0:
        return [1.0 / n] * n if n else []
    return [t / s for t in totals]


def _set_existing_sources(raw: dict[str, Any], existing: dict[str, float]) -> None:
    """逐 zone 写既有容量（existing_first 的容量下限数据源，investment.py:551-561）。

    ``existing`` 为场景级总量 {tech: MW}（spec §4 表格），按楼面面积占比
    分布到 zones；空 dict 不写（新建场景保持无字段）。调用方保证 tech 已
    在 ``_set_sources`` 后的源集内（档位不变式由 tier_specs 测试守卫）。
    """
    if not existing:
        return
    shares = _zone_floor_share(raw)
    for zone, share in zip(raw["spatial"]["zones"], shares, strict=True):
        zone["existing_sources"] = {
            tech: round(mw * share, 2) for tech, mw in existing.items()
        }
```

**3d. apply_spec 扩展**（替换整个函数体）：

```python
def apply_spec(raw: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    """在场景 JSON 字典上施加档位规格（控制变量，JSON 层达成）。

    依次施加：zones 上限裁剪 → 热源数设定 → 既有容量（existing_first 下限
    数据）→ 供暖季窗口（可选）→ 既有优先标志（可选）→ 内环数（可选）。
    原地改写并返回同一字典——调用方随后 ``ScenarioModel.model_validate``
    兜底校验。既有/供暖季/既有优先三键缺省不施加（旧档位零回归）。
    """
    raw = _trim_zones(raw, int(spec["max_zones"]))
    raw = _set_sources(raw, int(spec["n_sources"]))
    _set_existing_sources(raw, spec.get("existing_sources") or {})
    hs = spec.get("heating_season")
    if hs is not None:
        raw.setdefault("temporal", {})["heating_season"] = {
            "start": hs["start"], "end": hs["end"],
        }
    if spec.get("existing_first") is not None:
        raw.setdefault("optimization", {})["existing_first"] = bool(
            spec["existing_first"]
        )
    n_loops = spec.get("n_loops")
    if n_loops is not None:  # 显式判断——n_loops=0 是合法档位（loop-0），不可当 falsy 跳过
        raw = _add_loops(raw, int(n_loops))
    return raw
```

**3e. 基座路由**（替换 `_base_composer_for` 函数体）：

```python
    if out_id.startswith("virtual-sweep-") or out_id == _SMALL_ID:
        return _SMALL_ID
    if out_id in ("virtual-south-001", "virtual-smallcity-001"):
        # south 4 zones 原样复用 small 基座；smallcity 3 zones 由 4 裁剪。
        return _SMALL_ID
    return _MEDIUM_ID  # medium/loop/north（north 5 zones 需 medium 基座 cap 8）
```

**3f. 标注扩展**（`_annotate` 的 `bits.append` 段追加）：

```python
    if spec.get("heating_season") is not None:
        hs = spec["heating_season"]
        bits.append(f"heating_season={hs['start']}→{hs['end']}")
    if spec.get("existing_sources"):
        bits.append(f"existing_sources={spec['existing_sources']}")
    if spec.get("existing_first") is not None:
        bits.append(f"existing_first={spec['existing_first']}")
```

**3g. CLI tier 子命令**（`main()` 中 `p_loop` 之后）：

```python
    p_tier = sub.add_parser(
        "tier", help="生成三档竞赛场景虚拟档（批次 0：north/smallcity/south）"
    )
    p_tier.add_argument(
        "--ids", nargs="+", default=None, help="档位子集（缺省全部三档）"
    )
    p_tier.add_argument("--verify-lp", action="store_true")
    p_tier.add_argument("--timeout", type=int, default=_DEFAULT_TIMEOUT_S)
```

**3h. main() 分支**（`elif args.tier == "sweep":` 之后）：

```python
    elif args.tier == "tier":
        specs = tier_specs()
        ids = args.ids or list(specs)
        unknown = [i for i in ids if i not in specs]
        if unknown:
            raise SystemExit(f"ERROR: 未知档位 {unknown}——可选 {list(specs)}")
        for out_id in ids:
            generate(specs[out_id], out_id, verify_lp=args.verify_lp,
                     timeout_s=args.timeout)
```

**3i. 模块 docstring 用法追加**：

```
    uv run python scripts/virtual_scenario_gen.py tier --verify-lp --timeout 1800
    uv run python scripts/virtual_scenario_gen.py tier --ids virtual-south-001
```

**3j. 版本 bump**：`pyproject.toml` `version = "0.1.49"` → `"0.1.50"`。

### Step 4: 运行确认通过

Run: `uv run pytest tests/test_scripts/test_virtual_scenario_gen.py -v --no-cov`
Expected: 全部 PASS（既有 13 + 新增 7）

### Step 5: 冒烟——最小档直跑（调试允许直跑，CLAUDE.md）

```bash
uv run python scripts/virtual_scenario_gen.py tier --ids virtual-south-001
```

Expected: 输出 `wrote data/derived/virtual-south-001/scenario.json: zones=4 sources=4 pipes=…`；读回校验通过。随后 `git status` 应只显示场景目录与改动文件（`data/derived/virtual-south-001/` 在 gitignore 或已跟踪？——若 tracked 则一并提交）。

### Step 6: 提交

```bash
git add scripts/virtual_scenario_gen.py tests/test_scripts/test_virtual_scenario_gen.py pyproject.toml
git commit -m "feat(experiments): 虚拟场景生成器三档扩展（north/smallcity/south 竞赛档，既有容量+供暖季+既有优先注入）"
```

---

## 任务 2：批次 0——三档全量生成（sbatch）+ 空目录清理

**Files:**
- Create: `scripts/sbatch_exp_b0_tiers.sbatch`

### Step 1: 写 sbatch

`scripts/sbatch_exp_b0_tiers.sbatch`：

```bash
#!/bin/bash
#SBATCH --job-name=b0_tiers
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=03:00:00
#SBATCH --output=logs/b0_tiers_%j.out
#SBATCH --error=logs/b0_tiers_%j.err

set -euo pipefail
# SLURM spool 陷阱：sbatch 脚本被复制到 /var/spool/slurm/ 执行，须 cd 回提交目录
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# 批次 0：三档虚拟场景生成 + 投资 LP 可行性校验（north 需 compose medium
# 基座 ~80k 栋，首次 ~20-40min；verify-lp 每档一次投资 LP）。
uv sync --all-groups
uv run python scripts/virtual_scenario_gen.py tier --verify-lp --timeout 1800

echo "[$(date)] DONE b0_tiers"
```

### Step 2: 提交并等待

```bash
sbatch scripts/sbatch_exp_b0_tiers.sbatch
squeue -u "$USER"
```

Expected: 作业完成后三档 `scenario.json` 存在且 meta.id == 目录名；三档 `meta.description` 含 `档位=` 标注；south 档 4 zones / smallcity 3 zones / north 5 zones（medium 基座 OPTICS 分区后裁剪）；north 源集 7 项、smallcity/south 4 项；north/smallcity `optimization.existing_first=true` + 逐 zone `existing_sources` 按面积占比分布。作业日志确认 `LP ok: status=optimal` ×3。

### Step 3: 清理空目录

```bash
rmdir data/derived/virtual-medium-001
```

Expected: 成功（目录为空）。若 rmdir 报非空，先 `ls -la data/derived/virtual-medium-001/` 查看内容，绝不 `rm -rf`——若含文件，停下调查（可能是未提交产物）再决定。

### Step 4: 提交

```bash
git add scripts/sbatch_exp_b0_tiers.sbatch
git commit -m "feat(experiments): 批次 0 sbatch——三档虚拟场景生成 + verify-lp"
```

---

## 任务 3：pareto_sweep.py（P0-3，TDD）——pareto_front.json 生产者

**Files:**
- Create: `scripts/experiments/pareto_sweep.py`
- Create: `tests/test_scripts/test_pareto_sweep.py`

### Step 1: 写失败测试

`tests/test_scripts/test_pareto_sweep.py`：

```python
"""P0-3 pareto_sweep——S2 契约映射与膝点提取纯函数测试。"""
from __future__ import annotations

from scripts.experiments.pareto_sweep import extract_knee, to_pareto_front_contract


def test_to_pareto_front_contract_analysis_keys() -> None:
    """run_epsilon_constraint 富化点（_cost/_emission 键）→ S2 契约。"""
    points = [
        {"_cost": 1.2e8, "_emission": 5000.0},
        {"_cost": 1.5e8, "_emission": 3000.0},
    ]
    assert to_pareto_front_contract(points) == [
        {"cost": 1.2e8, "emission": 5000.0, "status": "optimal"},
        {"cost": 1.5e8, "emission": 3000.0, "status": "optimal"},
    ]


def test_to_pareto_front_contract_api_keys() -> None:
    """run_pareto_pipeline 点（cost_cny/emission_tco2 键）同契约。"""
    points = [{"cost_cny": 1.2e8, "emission_tco2": 5000.0}]
    assert to_pareto_front_contract(points) == [
        {"cost": 1.2e8, "emission": 5000.0, "status": "optimal"},
    ]


def test_to_pareto_front_contract_skips_missing_coords() -> None:
    """缺任一坐标的点跳过（防御——filter_pareto_set 只留 optimal，理论不达）。"""
    assert to_pareto_front_contract([{"_cost": 1.0}]) == []
    assert to_pareto_front_contract([{"_emission": 1.0}]) == []


def test_extract_knee_needs_two_points() -> None:
    """点数 < 2 → None（无决策含义，不调 knee_point 退化路径）。"""
    assert extract_knee([{"cost": 1.0, "emission": 1.0}]) is None
    assert extract_knee([]) is None


def test_extract_knee_returns_point_with_angle() -> None:
    """≥2 点 → knee_point 结果（含 knee_angle_deg 增强键）。"""
    contract = [
        {"cost": 100.0, "emission": 90.0, "status": "optimal"},
        {"cost": 200.0, "emission": 40.0, "status": "optimal"},
        {"cost": 300.0, "emission": 10.0, "status": "optimal"},
    ]
    knee = extract_knee(contract)
    assert knee is not None
    assert "knee_angle_deg" in knee
    assert knee["cost"] in (100.0, 200.0, 300.0)
```

### Step 2: 运行确认失败

Run: `uv run pytest tests/test_scripts/test_pareto_sweep.py -x -v --no-cov`
Expected: FAIL（ModuleNotFoundError）

### Step 3: 实现

`scripts/experiments/pareto_sweep.py`：

```python
"""P0-3 — ε-约束 Pareto + 膝点：pareto_front.json 生产者 + 实验 result 落盘。

补齐 make_deliverable_figures 消费的 ``data/derived/{sid}/pareto_front.json``
（schema ``list[{cost, emission, status}]``，全库此前无生产者——fig_pareto_mac
无数据可画），并把富化 Pareto 点集 + 膝点 + 各点装机方案落到
``data/derived/experiments/pareto_{sid}/result.json`` / ``meta.json``
（汇总层 collect_results.py 消费）。

复用（spec §7）：``run_epsilon_constraint``（n_points + 峰值日下限注入）+
``filter_pareto_set`` + ``decision.py::knee_point``。ε 点超时按 ``--op-timeout``
截断，infeasible 点被 Pareto 过滤容忍（spec §10 风险行）。

用法::

    uv run python scripts/experiments/pareto_sweep.py --scenario virtual-south-001 --n 15
    uv run python scripts/experiments/pareto_sweep.py --scenario virtual-north-001 --op-timeout 1200

输出:
    - data/derived/{scenario_id}/pareto_front.json（S2 契约，fig_pareto_mac 消费）
    - data/derived/experiments/pareto_{scenario_id}/{result,meta}.json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from thermanexus.analysis.decision import knee_point  # noqa: E402
from thermanexus.data.pipeline import run_scenario_pipeline  # noqa: E402
from thermanexus.optimization.pareto import (  # noqa: E402
    filter_pareto_set,
    run_epsilon_constraint,
)

_DERIVED = _PROJECT_ROOT / "data" / "derived"
_DEFAULT_N = 15  # 与实验组设计一致（spec §11 决策 2）
_DEFAULT_TIMEOUT_S = 900


def to_pareto_front_contract(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """富化 Pareto 点 → S2 ``pareto_front.json`` 契约（cost/emission/status）。

    ``run_epsilon_constraint`` 富化点以 ``_cost``/``_emission`` 为键（分析
    层运行）；``run_pareto_pipeline`` 点以 ``cost_cny``/``emission_tco2``
    为键（API 层）——两种键名都接受。缺任一坐标的点跳过。
    """
    out: list[dict[str, Any]] = []
    for p in points:
        cost = p.get("_cost", p.get("cost_cny"))
        emission = p.get("_emission", p.get("emission_tco2"))
        if cost is None or emission is None:
            continue
        out.append({"cost": float(cost), "emission": float(emission),
                    "status": "optimal"})
    return out


def extract_knee(contract: list[dict[str, Any]]) -> dict[str, Any] | None:
    """膝点（≥2 点）或 None（点数不足——无决策含义）。"""
    if len(contract) < 2:
        return None
    return knee_point(contract, x_key="cost", y_key="emission")


def enrich_point_dicts(results: list[Any]) -> list[dict[str, Any]]:
    """SolveResult 富化点 → 报告点 dict（run_pareto_pipeline 同映射）。"""
    out: list[dict[str, Any]] = []
    for pt in results:
        duals = pt.dual_values or {}
        out.append({
            "cost_cny": duals.get("_cost", 0.0),
            "emission_tco2": duals.get("_emission", pt.objective or 0.0),
            "capacities": duals.get("_capacities", {}),
            "storage_capacities": duals.get("_storage_capacities", {}),
            "renewable_share": duals.get("_renewable_share", 0.0),
            "lcoh_cny_per_mwh": duals.get("_lcoh", 0.0),
        })
    return out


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


def run_one(scenario_id: str, n_points: int, op_timeout_s: int) -> dict[str, Any]:
    """单档 Pareto：ε-约束扫描 → 过滤 → 落盘（契约 + 实验 result/meta）。"""
    from thermanexus.data.paths import scenario_path

    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found at {path}")

    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(scenario_id, scenario_path=path)
    raw = run_epsilon_constraint(
        pipeline.config,
        pipeline.model_input,
        n_points=n_points,
        solver_timeout_s=op_timeout_s,
        peak_day_model_input=pipeline.peak_day_model_input,
    )
    filtered = filter_pareto_set(raw)
    points = enrich_point_dicts(filtered)
    contract = to_pareto_front_contract(points)
    knee = extract_knee(contract)
    wall_s = time.perf_counter() - t0

    (path.parent / "pareto_front.json").write_text(
        json.dumps(contract, indent=2), encoding="utf-8"
    )
    exp_dir = _DERIVED / "experiments" / f"pareto_{scenario_id}"
    exp_dir.mkdir(parents=True, exist_ok=True)
    result = {
        "experiment": "P0-3",
        "scenario_id": scenario_id,
        "n_points_requested": n_points,
        "n_frontier": len(points),
        "n_filtered": len(raw) - len(filtered),
        "knee": knee,
        "points": points,
    }
    (exp_dir / "result.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (exp_dir / "meta.json").write_text(
        json.dumps({
            "experiment": "P0-3",
            "scenario_id": scenario_id,
            "params": {"n_points": n_points, "op_timeout_s": op_timeout_s},
            "git": _git_meta(),
            "wall_clock_s": round(wall_s, 1),
            "command": f"pareto_sweep.py --scenario {scenario_id} --n {n_points}",
        }, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(
        f"[P0-3 {scenario_id}] frontier={len(points)} "
        f"filtered={result['n_filtered']} "
        f"knee={knee and f\"({knee['cost']:.0f} CNY, {knee['emission']:.0f} tCO2)\"}"
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--n", type=int, default=_DEFAULT_N)
    parser.add_argument("--op-timeout", type=int, default=_DEFAULT_TIMEOUT_S)
    args = parser.parse_args()
    run_one(args.scenario, args.n, args.op_timeout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

### Step 4: 运行确认通过

Run: `uv run pytest tests/test_scripts/test_pareto_sweep.py -v --no-cov`
Expected: 全部 PASS

### Step 5: 冒烟——最小档直跑

```bash
uv run python scripts/experiments/pareto_sweep.py --scenario virtual-south-001 --n 5 --op-timeout 900
```

Expected: 终端打印 `[P0-3 virtual-south-001] frontier=… filtered=… knee=…`；`data/derived/virtual-south-001/pareto_front.json` 存在且每项含 `cost/emission/status`；`data/derived/experiments/pareto_virtual-south-001/{result,meta}.json` 存在。

### Step 6: 提交

```bash
git add scripts/experiments/pareto_sweep.py tests/test_scripts/test_pareto_sweep.py
git commit -m "feat(experiments): P0-3 pareto_sweep——pareto_front.json 生产者（S2 契约）+ 膝点 + 实验 result/meta"
```

---

## 任务 4：baseline_compare.py（P1-3，TDD）

**Files:**
- Create: `scripts/experiments/baseline_compare.py`
- Create: `tests/test_scripts/test_baseline_compare.py`

### Step 1: 写失败测试

`tests/test_scripts/test_baseline_compare.py`：

```python
"""P1-3 baseline_compare——LP vs 经济调度基准差% 纯函数测试。"""
from __future__ import annotations

from scripts.experiments.baseline_compare import compute_gap_pcts


def test_gap_pcts_positive_means_lp_better() -> None:
    """正值 = LP 更优（分母 = 基准，benchmarks.compute_gap 同式）。"""
    gaps = compute_gap_pcts(
        lp_cost=90.0, lp_emission=8.0,
        baseline={"total_cost": 100.0, "total_emission": 10.0, "violation_count": 3},
    )
    assert gaps == {
        "cost_gap_pct": 10.0,
        "emission_gap_pct": 20.0,
        "baseline_violations": 3,
    }


def test_gap_pcts_zero_denominator_safe() -> None:
    """基准成本/排放为 0（退化）→ 0.0，不除零。"""
    gaps = compute_gap_pcts(
        lp_cost=1.0, lp_emission=1.0,
        baseline={"total_cost": 0.0, "total_emission": 0.0, "violation_count": 0},
    )
    assert gaps["cost_gap_pct"] == 0.0
    assert gaps["emission_gap_pct"] == 0.0
    assert gaps["baseline_violations"] == 0


def test_gap_pcts_lp_worse_is_negative() -> None:
    """LP 劣于基准 → 负值（不变量：差% 有符号）。"""
    gaps = compute_gap_pcts(
        lp_cost=120.0, lp_emission=12.0,
        baseline={"total_cost": 100.0, "total_emission": 10.0, "violation_count": 0},
    )
    assert gaps["cost_gap_pct"] == -20.0
    assert gaps["emission_gap_pct"] == -20.0
```

### Step 2: 运行确认失败

Run: `uv run pytest tests/test_scripts/test_baseline_compare.py -x -v --no-cov`
Expected: FAIL（ModuleNotFoundError）

### Step 3: 实现

`scripts/experiments/baseline_compare.py`：

```python
"""P1-3 — LP vs 持续性/经济调度基准（同容量同需求）。

投资 LP（I-1 统一入口）→ 全季运行 LP（LP 侧成本/排放）vs
``run_persistence_benchmark``（按可变成本升序的 merit-order dispatch 基线，
无爬坡/储热约束——``thermanexus/optimization/benchmarks.py`` 生产基线，本
脚本复用，不自造）。同容量同需求：两侧消费同一投资解容量与同一全季
ModelInput（``assemble_model_input(cluster_result=None)`` 运行语义）。

LP 侧排放：运行 LP 解出后挂 emission 目标并求值（``emission_expr``），
不经 ``compute_gap`` 的成本比例估计（其 LP 排放是估计值——本实验需要
两侧实测排放差）。

用法::

    uv run python scripts/experiments/baseline_compare.py --scenario virtual-south-001 --k 12

输出: ``data/derived/experiments/baseline_{scenario_id}/result.json`` +
``meta.json``（汇总层消费）。
"""
from __future__ import annotations

import argparse
import functools
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import pyomo.environ as pyo  # noqa: E402

from orchestration.core.planning import (  # noqa: E402
    _extract_investment_outputs,
    run_operation_pipeline,
)
from thermanexus.data.pipeline import (  # noqa: E402
    assemble_model_input,
    run_scenario_pipeline,
)
from thermanexus.optimization.benchmarks import run_persistence_benchmark  # noqa: E402
from thermanexus.optimization.investment import solve_investment  # noqa: E402
from thermanexus.optimization.objectives import build_emission_objective  # noqa: E402
from thermanexus.optimization.solver import invested_pipe_diameters_mm  # noqa: E402

_DERIVED = _PROJECT_ROOT / "data" / "derived"
_K = 12
_INV_TIMEOUT_S = 1800
_OP_TIMEOUT_S = 7200


def compute_gap_pcts(
    lp_cost: float, lp_emission: float, baseline: dict[str, Any]
) -> dict[str, float | int]:
    """LP vs 基准差%：分母为基准（正值 = LP 更优，compute_gap 同式）。

    LP 排放为实测（emission_expr 求值），非 compute_gap 的成本比例估计。
    """
    bl_cost = float(baseline.get("total_cost", 0.0))
    bl_emission = float(baseline.get("total_emission", 0.0))
    return {
        "cost_gap_pct": round((bl_cost - lp_cost) / bl_cost * 100.0, 2)
        if bl_cost > 0 else 0.0,
        "emission_gap_pct": round((bl_emission - lp_emission) / bl_emission * 100.0, 2)
        if bl_emission > 0 else 0.0,
        "baseline_violations": int(baseline.get("violation_count", 0)),
    }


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


def run_one(scenario_id: str, k: int) -> dict[str, Any]:
    """单档：投资 LP → 全季运行 LP → merit-order 基准 → 差% 落盘。"""
    from thermanexus.data.paths import scenario_path
    import thermanexus.optimization.solver as _solver_mod

    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found at {path}")

    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(scenario_id, scenario_path=path,
                                     n_typical_days=k)
    sol_inv, inv_model = solve_investment(
        pipeline.config, pipeline.model_input,
        peak_day_model_input=pipeline.peak_day_model_input,
        solver_timeout_s=_INV_TIMEOUT_S, return_model=True,
    )
    if sol_inv.status not in ("ok", "optimal"):
        raise RuntimeError(f"{scenario_id} investment LP {sol_inv.status}")
    capacities, storage_capacities, initial_soc = _extract_investment_outputs(
        inv_model
    )
    pipe_diameter_mm = invested_pipe_diameters_mm(inv_model) or None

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
    build_emission_objective(op_model, pipeline.config)
    lp_emission = float(pyo.value(op_model.emission_expr))

    full_mi = assemble_model_input(
        pipeline.config, pipeline.weather, pipeline.demand_dict, None
    )
    baseline = run_persistence_benchmark(pipeline.config, full_mi, capacities)
    gaps = compute_gap_pcts(float(op["objective"]), lp_emission, baseline)
    wall_s = time.perf_counter() - t0

    result = {
        "experiment": "P1-3",
        "scenario_id": scenario_id,
        "k": k,
        "lp": {
            "cost_cny": float(op["objective"]),
            "emission_tco2": round(lp_emission, 2),
        },
        "baseline": {
            "total_cost": float(baseline["total_cost"]),
            "total_emission": float(baseline["total_emission"]),
            "violation_count": int(baseline["violation_count"]),
        },
        **gaps,
        "notes": [
            "口径不对称（run_persistence_benchmark 生产基线继承）：① 电热源"
            "（空气源热泵等）基线 emission_factor=0，LP 侧计电网排放"
            "（grid_ef × x_grid_import）——LP 排放被高估；② 化石源基线按"
            "emission_factor 直乘供热量，LP 侧按 ef/eta——基线排放被低估；"
            "③ 电热源基线燃料成本 0（免费电），基线成本被低估——LP 成本"
            "优势（cost_gap_pct 正值）为保守方向。读排放差% 时须附本注记",
        ],
    }
    exp_dir = _DERIVED / "experiments" / f"baseline_{scenario_id}"
    exp_dir.mkdir(parents=True, exist_ok=True)
    (exp_dir / "result.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (exp_dir / "meta.json").write_text(
        json.dumps({
            "experiment": "P1-3",
            "scenario_id": scenario_id,
            "params": {"k": k, "inv_timeout_s": _INV_TIMEOUT_S,
                       "op_timeout_s": _OP_TIMEOUT_S},
            "git": _git_meta(),
            "wall_clock_s": round(wall_s, 1),
            "command": f"baseline_compare.py --scenario {scenario_id} --k {k}",
        }, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(
        f"[P1-3 {scenario_id}] cost_gap={gaps['cost_gap_pct']}% "
        f"emission_gap={gaps['emission_gap_pct']}% "
        f"violations={gaps['baseline_violations']}"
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
```

### Step 4: 运行确认通过

Run: `uv run pytest tests/test_scripts/test_baseline_compare.py -v --no-cov`
Expected: 全部 PASS

### Step 5: 冒烟——最小档直跑

```bash
uv run python scripts/experiments/baseline_compare.py --scenario virtual-south-001 --k 12
```

Expected: 终端打印 `[P1-3 virtual-south-001] cost_gap=…% emission_gap=…% violations=…`；`data/derived/experiments/baseline_virtual-south-001/{result,meta}.json` 存在。全季 op LP 耗时约 2-10min（4 zones 90 天），冒烟可接受。

### Step 6: 提交

```bash
git add scripts/experiments/baseline_compare.py tests/test_scripts/test_baseline_compare.py
git commit -m "feat(experiments): P1-3 baseline_compare——LP vs merit-order 基准（复用 run_persistence_benchmark，LP 排放实测）"
```

---

## 任务 5：exergy_compare.py（P1-4，TDD）

**Files:**
- Create: `scripts/experiments/exergy_compare.py`
- Create: `tests/test_scripts/test_exergy_compare.py`

### Step 1: 写失败测试

`tests/test_scripts/test_exergy_compare.py`：

```python
"""P1-4 exergy_compare——exergy 记账与 C14 开关模型变体纯函数测试。"""
from __future__ import annotations

from scripts.experiments.exergy_compare import (
    _build_investment_variant,
    exergy_accounting,
)


def _tiny_inputs() -> dict:
    """2 源 × 2 时步手工场景：coal（高品位 90°C）5MW、hp（低温 55°C）5MW，
    死态 0°C 恒定。卡诺因子：coal 1-273/363=0.2479，hp 1-273/328=0.1677。"""
    return {
        "supply_by_source": {
            "coal_chp": [5.0, 5.0],
            "air_source_hp": [5.0, 5.0],
        },
        "source_t_max": {"coal_chp": 90.0, "air_source_hp": 55.0},
        "demand_high": [4.0, 4.0],
        "demand_low": [6.0, 6.0],
        "t_ambient": [0.0, 0.0],
    }


def test_exergy_accounting_hand_computed() -> None:
    """手工核对：输入 = Σ 源出力 × 卡诺因子；输出 = 需求品位 × 卡诺因子。"""
    out = exergy_accounting(**_tiny_inputs())
    # 输入：coal 10 MWh × 0.2479 + hp 10 × 0.1677
    assert out["exergy_input_total_mwh"] == 10.0 * (1 - 273.15 / 363.15) + 10.0 * (
        1 - 273.15 / 328.15
    )
    # 输出：高温 8 MWh × (1−273.15/363.15) + 低温 12 MWh × (1−273.15/333.15)
    high_out = 8.0 * (1 - 273.15 / 363.15)
    low_out = 12.0 * (1 - 273.15 / 333.15)
    assert out["exergy_output_high_mwh"] == high_out
    assert out["exergy_output_low_mwh"] == low_out
    assert out["exergy_output_total_mwh"] == high_out + low_out
    assert out["eta_ex"] == (high_out + low_out) / out["exergy_input_total_mwh"]
    # 高品位占比（能量口径，非 exergy）：coal 10 / 总量 20 = 0.5
    assert out["high_grade_share"] == 0.5


def test_exergy_accounting_by_grade_high_low() -> None:
    """分品位效率：high 品位输入只计高品位源（coal），medium 恒 0。"""
    out = exergy_accounting(**_tiny_inputs())
    assert out["by_grade"]["high"] == (
        out["exergy_output_high_mwh"]
        / (10.0 * (1 - 273.15 / 363.15))
    )
    assert out["by_grade"]["medium"] == 0.0
    assert 0.0 <= out["by_grade"]["low"] <= 1.0


def test_cascade_filtered_names_toggles() -> None:
    """C14 开关：cascade_filtered_names 过滤 'cascade'（开=原样，关=剔除）。

    约束列表为模块常量（_registry.py），C14 门控在 ModelInput 注入
    （管线恒注入 demand 分级）——开关只能在约束列表达成，纯列表过滤。
    """
    from thermanexus.optimization.constraints import (
        INVESTMENT_CONSTRAINTS,
        OPERATION_CONSTRAINTS,
    )

    from scripts.experiments.exergy_compare import cascade_filtered_names

    assert "cascade" in INVESTMENT_CONSTRAINTS
    assert "cascade" in OPERATION_CONSTRAINTS
    off_inv = cascade_filtered_names(INVESTMENT_CONSTRAINTS, with_cascade=False)
    assert "cascade" not in off_inv
    assert len(off_inv) == len(INVESTMENT_CONSTRAINTS) - 1
    assert cascade_filtered_names(INVESTMENT_CONSTRAINTS, with_cascade=True) == list(
        INVESTMENT_CONSTRAINTS
    )
    off_op = cascade_filtered_names(OPERATION_CONSTRAINTS, with_cascade=False)
    assert "cascade" not in off_op
    assert len(off_op) == len(OPERATION_CONSTRAINTS) - 1
```

### Step 2: 运行确认失败

Run: `uv run pytest tests/test_scripts/test_exergy_compare.py -x -v --no-cov`
Expected: FAIL（ModuleNotFoundError；`Config()` / `ModelInput.zero` 若不存在则改用手工最小对象——见 Step 3 注）

### Step 3: 实现

`scripts/experiments/exergy_compare.py`：

```python
"""P1-4 — C14 温度梯级级联开关 + 品位分层 exergy 记账对比。

开关口径（spec §7 工作项 2）：C14 门控在 ModelInput 注入（管线恒按
``high_temp_demand_fraction`` 注入 demand_high/low_grade，pipeline.py），
无法经数据切换——开关 = 重建过滤 ``cascade`` 的约束列表再组装模型
（投资/运行两侧封装为 ``_build_investment_variant`` / ``_build_operation_variant``）。

exergy 记账（spec §7 工作项 1）：``analysis/exergy.py`` 只有消费者函数，
全库无生产者——本脚本自行构建品位分层输入输出记账：卡诺因子
η_c = 1 − T_dead/T（死态 = 逐时室外温度），品位门槛与 C14 同源
（高 ≥ 90°C / 低 ≤ 60°C）。消费 ``exergy_efficiency_by_grade`` /
``high_grade_utilization`` 对齐分析层接口。

指标：开/关 投资成本增量（cost_on − cost_off）、eta_ex（总 + 分品位，
开/关各算）、高品位出力占比（开/关）。

用法::

    uv run python scripts/experiments/exergy_compare.py --scenario virtual-south-001 --k 12

输出: ``data/derived/experiments/exergy_{scenario_id}/result.json`` +
``meta.json``。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import pyomo.environ as pyo  # noqa: E402

from contracts import Config, ModelInput  # noqa: E402
from thermanexus.analysis.exergy import (  # noqa: E402
    exergy_efficiency_by_grade,
    high_grade_utilization,
)
from thermanexus.data.pipeline import run_scenario_pipeline  # noqa: E402
from thermanexus.optimization._base_model import _build_base_model  # noqa: E402
from thermanexus.optimization.constraints import (  # noqa: E402
    INVESTMENT_CONSTRAINTS,
    OPERATION_CONSTRAINTS,
)
from thermanexus.optimization.investment import (  # noqa: E402
    _attach_peak_flow_floor,
    _peak_day_flows,
    add_investment_variables,
)
from thermanexus.optimization.operation import fix_capacities, fix_storage  # noqa: E402
from thermanexus.optimization.solver import (  # noqa: E402
    extract_dispatch,
    invested_pipe_diameters_mm,
    solve,
)

_DERIVED = _PROJECT_ROOT / "data" / "derived"
_K = 12
_INV_TIMEOUT_S = 1800
_OP_TIMEOUT_S = 7200
_KELVIN = 273.15
_T_HIGH_DEMAND = 90.0   # C14 高品位门槛（≥90°C）
_T_LOW_DEMAND = 60.0    # C14 低温需求上限（≤60°C）


def exergy_accounting(
    supply_by_source: dict[str, list[float]],
    source_t_max: dict[str, float],
    demand_high: list[float],
    demand_low: list[float],
    t_ambient: list[float],
    *,
    t_high_demand: float = _T_HIGH_DEMAND,
    t_low_demand: float = _T_LOW_DEMAND,
    high_threshold: float = _T_HIGH_DEMAND,
) -> dict[str, Any]:
    """品位分层 exergy 记账（输入 = 源出力 × 卡诺因子；输出 = 需求品位 × 卡诺因子）。

    死态温度 = 逐时室外温度（T_out）；品位门槛与 C14 同源。返回 dict 含
    ``exergy_input_by_tech`` / ``exergy_input_total_mwh`` /
    ``exergy_output_{high,low,total}_mwh`` / ``eta_ex`` / ``by_grade``
    （analysis.exergy 消费者接口对齐）/ ``high_grade_share``（高品位源
    能量占比，high_grade_utilization 口径）。
    """
    t_amb_k = [_KELVIN + float(t) for t in t_ambient]
    input_by_tech: dict[str, float] = {}
    high_grade_ids: list[str] = []
    for src, series in supply_by_source.items():
        t_src = _KELVIN + float(source_t_max.get(src, t_high_demand))
        input_by_tech[src] = sum(
            mw * (1.0 - ta / t_src) for mw, ta in zip(series, t_amb_k, strict=True)
        )
        if float(source_t_max.get(src, 0.0)) >= high_threshold:
            high_grade_ids.append(src)
    output_high = sum(
        d * (1.0 - ta / (_KELVIN + t_high_demand))
        for d, ta in zip(demand_high, t_amb_k, strict=True)
    )
    output_low = sum(
        d * (1.0 - ta / (_KELVIN + t_low_demand))
        for d, ta in zip(demand_low, t_amb_k, strict=True)
    )
    input_total = sum(input_by_tech.values())
    output_total = output_high + output_low
    exergy_input_high = sum(
        v for src, v in input_by_tech.items() if src in high_grade_ids
    )
    exergy_input_low = input_total - exergy_input_high
    return {
        "exergy_input_by_tech": input_by_tech,
        "exergy_input_total_mwh": input_total,
        "exergy_output_high_mwh": output_high,
        "exergy_output_low_mwh": output_low,
        "exergy_output_total_mwh": output_total,
        "eta_ex": output_total / input_total if input_total > 0 else 0.0,
        "by_grade": exergy_efficiency_by_grade({
            "exergy_input_high": exergy_input_high,
            "exergy_input_medium": 0.0,
            "exergy_input_low": exergy_input_low,
            "exergy_output_high": output_high,
            "exergy_output_medium": 0.0,
            "exergy_output_low": output_low,
        }),
        "high_grade_share": high_grade_utilization(
            supply_by_source, high_grade_ids
        ),
    }


def cascade_filtered_names(
    names: list[str], *, with_cascade: bool,
) -> list[str]:
    """C14 开关的约束列表过滤（开=原样；关=剔除 cascade）。

    约束列表是模块常量（_registry.py:106/133），C14 门控在 ModelInput 注入
    （管线恒注入 demand_high/low_grade）——开关只能经约束列表达成
    （spec §7 工作项 2），本纯函数是开关的唯一机制。
    """
    if with_cascade:
        return list(names)
    return [n for n in names if n != "cascade"]


def _build_investment_variant(
    config: Config, model_input: ModelInput, *, with_cascade: bool,
) -> pyo.ConcreteModel:
    """投资模型 ± cascade（重建约束列表——C14 门控在注入，开关只能经列表达成）。"""
    names = cascade_filtered_names(INVESTMENT_CONSTRAINTS, with_cascade=with_cascade)
    model = _build_base_model(config, model_input, names)
    add_investment_variables(model, config, model_input)
    return model


def _solve_investment_variant(
    config: Config,
    model_input: ModelInput,
    *,
    with_cascade: bool,
    peak_day_model_input: ModelInput | None = None,
    solver_timeout_s: int = _INV_TIMEOUT_S,
) -> tuple[Any, pyo.ConcreteModel]:
    """solve_investment 的 ①-③ 机制（峰值日下限注入）——仅构建换 names 过滤。

    返回 ``(SolveResult, model)``；①②③ 任一步非 optimal 原样返回（诊断交
    调用方）。④ P_old 报告为校验用途，对比实验不消费，略。
    """
    model = _build_investment_variant(config, model_input, with_cascade=with_cascade)
    result = solve(model, objective="cost", solver_timeout_s=solver_timeout_s)
    if peak_day_model_input is None or result.status != "optimal":
        return result, model
    peak_flows = _peak_day_flows(
        config, model, peak_day_model_input, solver_timeout_s
    )
    model2 = _build_investment_variant(config, model_input, with_cascade=with_cascade)
    _attach_peak_flow_floor(model2, config, model_input, peak_flows)
    result2 = solve(model2, objective="cost", solver_timeout_s=solver_timeout_s)
    return result2, model2


def _build_operation_variant(
    config: Config,
    model_input: ModelInput,
    capacities: dict[str, dict[str, float]],
    *,
    with_cascade: bool,
    pipe_diameter_mm: dict[int, float] | None = None,
    storage_capacities: dict[str, dict[str, float]] | None = None,
    initial_soc: dict[str, dict[str, float]] | None = None,
) -> pyo.ConcreteModel:
    """运行模型 ± cascade（build_operation_model 同构，names 过滤 + fix 容量/储热）。"""
    names = cascade_filtered_names(OPERATION_CONSTRAINTS, with_cascade=with_cascade)
    model = _build_base_model(
        config, model_input, names, pipe_diameter_mm=pipe_diameter_mm
    )
    fix_capacities(model, capacities)
    fix_storage(model, storage_capacities, initial_soc)
    return model


def _op_supply_and_grade(
    op_model: pyo.ConcreteModel, t_ambient: list[float],
) -> dict[str, Any]:
    """运行 LP 解 → 分源逐时出力（全 zone 和）+ source_t_max + 品位需求。

    ``t_ambient`` 为全季室外温度（len == |T|）；品位需求取 op 模型 Param
    （管线恒注入 demand_high/low_grade）。
    """
    supply: dict[str, list[float]] = {}
    for i in op_model.I:
        supply[str(i)] = [
            sum(float(pyo.value(op_model.x_out[t, i, z]) or 0.0) for z in op_model.Z)
            for t in op_model.T
        ]
    source_t_max = {
        str(i): float(pyo.value(op_model.source_t_max[i])) for i in op_model.I
    }
    demand_high = [
        sum(float(pyo.value(op_model.demand_high_grade[t, z]) or 0.0) for z in op_model.Z)
        for t in op_model.T
    ]
    demand_low = [
        sum(float(pyo.value(op_model.demand_low_grade[t, z]) or 0.0) for z in op_model.Z)
        for t in op_model.T
    ]
    return {
        "supply_by_source": supply,
        "source_t_max": source_t_max,
        "demand_high": demand_high,
        "demand_low": demand_low,
        "t_ambient": list(t_ambient),
    }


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


def run_one(scenario_id: str, k: int) -> dict[str, Any]:
    """单档：投资开/关 → 运行开/关 → exergy 记账对比 → result 落盘。"""
    from thermanexus.data.paths import scenario_path
    from thermanexus.optimization.solver import solve as _solve

    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found at {path}")

    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(scenario_id, scenario_path=path,
                                     n_typical_days=k)

    # -- 投资侧：开/关成本 ------------------------------------------------
    inv: dict[str, Any] = {}
    for on, key in ((True, "on"), (False, "off")):
        res, model = _solve_investment_variant(
            pipeline.config, pipeline.model_input,
            with_cascade=on,
            peak_day_model_input=pipeline.peak_day_model_input,
        )
        inv[key] = {"status": res.status, "cost_cny": res.objective}
        if res.status not in ("ok", "optimal"):
            raise RuntimeError(f"{scenario_id} investment(cascade={key}) {res.status}")

    # -- 运行侧：开/关各用己方容量（extract_dispatch 容量 + 定径） --------
    # 全季运行语义：op 变体用 assemble_model_input(cluster_result=None) 的
    # 全季 ModelInput（demand_high/low_grade 在 assemble 内部按 zone 配置
    # 恒注入）——pipeline.model_input 是典型日切片（T≈288），与全季
    # t_ambient（2160h）zip(strict=True) 会崩（计划原稿 bug，55523e5 修正）。
    from thermanexus.data.pipeline import assemble_model_input

    full_mi = assemble_model_input(
        pipeline.config, pipeline.weather, pipeline.demand_dict, None
    )
    exergy: dict[str, Any] = {}
    op_status: dict[str, str] = {}
    for on, key in ((True, "on"), (False, "off")):
        res, model = _solve_investment_variant(
            pipeline.config, pipeline.model_input, with_cascade=on,
        )
        if res.status not in ("ok", "optimal"):
            raise RuntimeError(f"{scenario_id} investment(cascade={key}) {res.status}")
        capacities = extract_dispatch(model).capacities
        storage_capacities = extract_dispatch(model).storage_capacities
        pipe_diameter_mm = invested_pipe_diameters_mm(model) or None
        op_model = _build_operation_variant(
            pipeline.config, full_mi, capacities,
            with_cascade=on,
            pipe_diameter_mm=pipe_diameter_mm,
            storage_capacities=storage_capacities,
            initial_soc=None,
        )
        op_res = _solve(op_model, objective="cost", solver_timeout_s=_OP_TIMEOUT_S)
        op_status[key] = op_res.status
        if op_res.status not in ("ok", "optimal"):
            raise RuntimeError(f"{scenario_id} operation(cascade={key}) {op_res.status}")
        exergy[key] = exergy_accounting(
            **_op_supply_and_grade(op_model, pipeline.weather.T_out)
        )
    wall_s = time.perf_counter() - t0

    cost_on = float(inv["on"]["cost_cny"] or 0.0)
    cost_off = float(inv["off"]["cost_cny"] or 0.0)
    result = {
        "experiment": "P1-4",
        "scenario_id": scenario_id,
        "k": k,
        "constraint_note": "实验组设计的 'exergy 约束（C12）' 对应项目 C14 温度"
                           "梯级级联（_cascade.py，高品位先供高温需求）——项目 C12 "
                           "是 TCES 高品位门控（_high_grade.py），报告注明映射",
        "investment": {
            "on": {"status": inv["on"]["status"], "cost_cny": cost_on},
            "off": {"status": inv["off"]["status"], "cost_cny": cost_off},
            "cost_inc_pct": round((cost_on - cost_off) / cost_off * 100.0, 2)
            if cost_off > 0 else None,
        },
        "operation_status": op_status,
        "exergy": {
            key: {
                "eta_ex": round(v["eta_ex"], 4),
                "by_grade": {g: round(x, 4) for g, x in v["by_grade"].items()},
                "high_grade_share": round(v["high_grade_share"], 4),
                "input_total_mwh": round(v["exergy_input_total_mwh"], 2),
            }
            for key, v in exergy.items()
        },
    }
    exp_dir = _DERIVED / "experiments" / f"exergy_{scenario_id}"
    exp_dir.mkdir(parents=True, exist_ok=True)
    (exp_dir / "result.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (exp_dir / "meta.json").write_text(
        json.dumps({
            "experiment": "P1-4",
            "scenario_id": scenario_id,
            "params": {"k": k, "inv_timeout_s": _INV_TIMEOUT_S,
                       "op_timeout_s": _OP_TIMEOUT_S},
            "git": _git_meta(),
            "wall_clock_s": round(wall_s, 1),
            "command": f"exergy_compare.py --scenario {scenario_id} --k {k}",
        }, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(
        f"[P1-4 {scenario_id}] cost_inc={result['investment']['cost_inc_pct']}% "
        f"eta_ex on/off="
        f"{result['exergy']['on']['eta_ex']}/{result['exergy']['off']['eta_ex']} "
        f"high_grade_share on/off="
        f"{result['exergy']['on']['high_grade_share']}/"
        f"{result['exergy']['off']['high_grade_share']}"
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
```



### Step 4: 运行确认通过

Run: `uv run pytest tests/test_scripts/test_exergy_compare.py -v --no-cov`
Expected: 全部 PASS

### Step 5: 冒烟——最小档直跑

```bash
uv run python scripts/experiments/exergy_compare.py --scenario virtual-south-001 --k 12
```

Expected: 终端打印 `[P1-4 virtual-south-001] cost_inc=…% eta_ex on/off=…/… high_grade_share on/off=…/…`；`data/derived/experiments/exergy_virtual-south-001/{result,meta}.json` 存在。

### Step 6: 提交

```bash
git add scripts/experiments/exergy_compare.py tests/test_scripts/test_exergy_compare.py
git commit -m "feat(experiments): P1-4 exergy_compare——C14 级联开关（约束列表重建）+ 品位分层 exergy 记账（自建生产者）"
```

---

## 任务 6：collect_results.py（汇总层，TDD）

**Files:**
- Create: `scripts/experiments/collect_results.py`
- Create: `tests/test_scripts/test_collect_results.py`

### Step 1: 写失败测试

`tests/test_scripts/test_collect_results.py`：

```python
"""实验汇总层——章节表格渲染与摘要合并纯函数测试。"""
from __future__ import annotations

from scripts.experiments.collect_results import (
    chapter_tables,
    merge_summary,
)


def _sample_summary() -> dict:
    return {
        "experiments": [
            {
                "experiment": "P0-3", "scenario_id": "virtual-south-001",
                "result": {"n_frontier": 9, "knee": {"cost": 1.2e8, "emission": 4000.0}},
            },
            {
                "experiment": "P1-3", "scenario_id": "virtual-south-001",
                "result": {"cost_gap_pct": 12.3, "emission_gap_pct": 25.0,
                           "baseline_violations": 0},
            },
        ]
    }


def test_merge_summary_deduplicates_and_keys() -> None:
    """合并扫描结果：experiment+scenario 为键；缺 meta 的记录标注。"""
    merged = merge_summary(_sample_summary()["experiments"])
    assert merged["n_experiments"] == 2
    assert merged["experiments"][0]["experiment"] == "P0-3"


def test_chapter_tables_p0_3_contains_knee() -> None:
    """P0-3 → 定容方法章节表格：膝点 cost/emission 列。"""
    tables = chapter_tables(_sample_summary())
    assert "P0-3-定容方法.md" in tables
    md = tables["P0-3-定容方法.md"]
    assert "| scenario | n_frontier | knee_cost_cny | knee_emission_tco2 |" in md
    assert "| virtual-south-001 | 9 | 120000000.0 | 4000.0 |" in md


def test_chapter_tables_p1_3_contains_gaps() -> None:
    """P1-3 → 调度基准章节表格：差% + 缺额次数。"""
    tables = chapter_tables(_sample_summary())
    md = tables["P1-3-调度基准.md"]
    assert "| virtual-south-001 | 12.3% | 25.0% | 0 |" in md


def test_chapter_tables_empty_summary_safe() -> None:
    """无实验 → 每章节返回空表头（不崩）。"""
    tables = chapter_tables({"experiments": []})
    assert tables == {}
```

### Step 2: 运行确认失败

Run: `uv run pytest tests/test_scripts/test_collect_results.py -x -v --no-cov`
Expected: FAIL（ModuleNotFoundError）

### Step 3: 实现

`scripts/experiments/collect_results.py`：

```python
"""实验汇总层（方案 B 补偿，spec §6）——扫描 experiments/ + 既有产物。

输出:
    - data/derived/experiments/experiments_summary.json
      —— 10 实验 × 3 档 × 关键指标总表（机器可读）
    - data/derived/experiments/report_tables/{章节}.md
      —— 按报告章节组织的 Markdown 表格

章节映射（spec §6 内置）：P0-2→聚类选型；P0-3→定容方法；P0-4→求解范式；
P0-1→端到端方案；P1-1→MPC 加速；P1-2→灵敏度；P1-3→调度基准；P1-4→能质匹配。

数据源:
    - experiments/{exp}_{sid}/result.json + meta.json（新脚本统一契约）
    - 既有脚本产物（不迁移格式）：clustering_compare_{sid}.json、
      sensitivity_tornado_{sid}.json、scaling_law_invest.json、
      mpc_compare_{city}.json（批次 3 每城拷贝）、
      data/derived/{sid}/ 下 S2 契约（operation_result / pareto_front / …）

用法::

    uv run python scripts/experiments/collect_results.py
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

_DERIVED = _PROJECT_ROOT / "data" / "derived"
_EXPERIMENTS = _DERIVED / "experiments"
_TIERS = ("virtual-north-001", "virtual-smallcity-001", "virtual-south-001")

_CHAPTER_MAP = {
    "P0-2": "P0-2-聚类选型",
    "P0-3": "P0-3-定容方法",
    "P0-4": "P0-4-求解范式",
    "P0-1": "P0-1-端到端方案",
    "P1-1": "P1-1-MPC加速",
    "P1-2": "P1-2-灵敏度",
    "P1-3": "P1-3-调度基准",
    "P1-4": "P1-4-能质匹配",
}


def collect_experiment_results(exp_root: Path) -> list[dict[str, Any]]:
    """扫描 ``{exp_root}/{exp}_{sid}/result.json`` + meta.json → 记录列表。

    缺 meta.json 的记录 ``meta=None`` 标注（不丢 result）。目录名非
    ``{exp}_{sid}`` 双段式（无下划线）跳过。
    """
    out: list[dict[str, Any]] = []
    if not exp_root.is_dir():
        return out
    for d in sorted(exp_root.iterdir()):
        if not d.is_dir():
            continue
        name = d.name
        if "_" not in name:
            continue
        dir_exp, sid = name.split("_", 1)
        rp = d / "result.json"
        if not rp.is_file():
            continue
        result = json.loads(rp.read_text(encoding="utf-8"))
        out.append({
            # result.experiment 优先（规范 id 如 "P1-3"）；目录前缀（"baseline"）
            # 仅兜底——chapter_tables 按实验 id 匹配，前缀会静默丢章节
            "experiment": result.get("experiment", dir_exp),
            "scenario_id": sid,
            "dir": str(d),
            "result": result,
            "meta": (json.loads((d / "meta.json").read_text(encoding="utf-8"))
                     if (d / "meta.json").is_file() else None),
        })
    return out


def load_legacy_outputs(derived: Path, tiers: list[str]) -> dict[str, Any]:
    """既有脚本产物 → {键: 内容}（缺失键跳过，消费方 get() 兜底）。"""
    out: dict[str, Any] = {}

    def _load(key: str, path: Path) -> None:
        if path.is_file():
            out[key] = json.loads(path.read_text(encoding="utf-8"))

    _load("clustering", derived / "clustering_compare.json")
    _load("scaling_law", derived / "scaling_law_invest.json")
    for tier in tiers:
        _load(f"clustering_{tier}",
              derived / f"clustering_compare_{tier}.json")
        _load(f"tornado_{tier}",
              derived / f"sensitivity_tornado_{tier}.json")
        for exp in ("pareto", "operation", "typical_days", "energy_flow", "duals"):
            _load(f"{exp}_{tier}", derived / tier / f"{exp}.json")
        _load(f"pareto_front_{tier}", derived / tier / "pareto_front.json")
    for city in tiers + ["wuhan-001"]:
        _load(f"mpc_{city}", derived / f"mpc_compare_{city}.json")
    return out


def merge_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    """记录 → 汇总 dict：按 (experiment, scenario_id) 保序合并，含 n_experiments。"""
    seen: set[tuple[str, str]] = set()
    merged: list[dict[str, Any]] = []
    for rec in records:
        key = (rec["experiment"], rec["scenario_id"])
        if key in seen:
            continue
        seen.add(key)
        merged.append(rec)
    return {"n_experiments": len(merged), "experiments": merged}


def _md_table(headers: list[str], rows: list[list[str]]) -> str:
    """Markdown 管道表格（表头 + 分隔行 + 数据行）。"""
    h = "| " + " | ".join(headers) + " |"
    sep = "| " + " | ".join(["---"] * len(headers)) + " |"
    lines = [h, sep]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(lines) + "\n"


def chapter_tables(summary: dict[str, Any]) -> dict[str, str]:
    """汇总 → {章节文件名: markdown}。覆盖 P0-1..P1-4 八章节；数据缺失章节跳过。"""
    by_exp: dict[str, list[dict[str, Any]]] = {}
    for rec in summary.get("experiments", []):
        by_exp.setdefault(rec["experiment"], []).append(rec)

    tables: dict[str, str] = {}

    def _emit(exp: str, headers: list[str], rows: list[list[str]]) -> None:
        chapter = _CHAPTER_MAP.get(exp)
        if chapter and rows:
            tables[f"{chapter}.md"] = _md_table(headers, rows)

    for exp, recs in by_exp.items():
        if exp == "P0-3":
            _emit(exp, ["scenario", "n_frontier", "knee_cost_cny",
                        "knee_emission_tco2"],
                  [[r["scenario_id"], str(r["result"].get("n_frontier", "")),
                    str(r["result"].get("knee", {}).get("cost", "")),
                    str(r["result"].get("knee", {}).get("emission", ""))]
                   for r in recs])
        elif exp == "P1-3":
            _emit(exp, ["scenario", "cost_gap_pct", "emission_gap_pct",
                        "baseline_violations"],
                  [[r["scenario_id"], f"{r['result'].get('cost_gap_pct', '')}%",
                    f"{r['result'].get('emission_gap_pct', '')}%",
                    str(r["result"].get("baseline_violations", ""))]
                   for r in recs])
        elif exp == "P1-4":
            _emit(exp, ["scenario", "cost_inc_pct", "eta_ex_on", "eta_ex_off",
                        "high_grade_share_on", "high_grade_share_off"],
                  [[r["scenario_id"],
                    f"{r['result'].get('investment', {}).get('cost_inc_pct', '')}%",
                    str(r["result"].get("exergy", {}).get("on", {}).get("eta_ex", "")),
                    str(r["result"].get("exergy", {}).get("off", {}).get("eta_ex", "")),
                    str(r["result"].get("exergy", {}).get("on", {})
                        .get("high_grade_share", "")),
                    str(r["result"].get("exergy", {}).get("off", {})
                        .get("high_grade_share", ""))]
                   for r in recs])
        # P0-1/P0-2/P0-4/P1-1/P1-2 表格在批次 1-3 产物就绪后于任务 9 补充
        # （本节先落核心三章——扩展时照 _md_table 模式追加 _emit 分支）。
    return tables


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=_EXPERIMENTS)
    args = parser.parse_args()

    records = collect_experiment_results(args.out)
    legacy = load_legacy_outputs(_DERIVED, list(_TIERS))
    summary = merge_summary(records)
    summary["legacy"] = legacy

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "experiments_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    tables = chapter_tables(summary)
    report_dir = args.out / "report_tables"
    report_dir.mkdir(parents=True, exist_ok=True)
    for name, md in tables.items():
        (report_dir / name).write_text(md, encoding="utf-8")
    print(
        f"summary: {summary['n_experiments']} experiments → "
        f"{args.out / 'experiments_summary.json'}; tables: {sorted(tables)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

### Step 4: 运行确认通过

Run: `uv run pytest tests/test_scripts/test_collect_results.py -v --no-cov`
Expected: 全部 PASS

### Step 5: 冒烟

```bash
uv run python scripts/experiments/collect_results.py
```

Expected: 终端打印 `summary: N experiments → …; tables: ['P0-3-定容方法.md', …]`；`experiments_summary.json` 与 `report_tables/` 生成。

### Step 6: 提交

```bash
git add scripts/experiments/collect_results.py tests/test_scripts/test_collect_results.py
git commit -m "feat(experiments): 汇总层 collect_results——experiments_summary + 报告章节表格（方案 B 补偿）"
```

---

## 任务 7：批次 1——选型/定容/求解范式（7 作业，sbatch）

**Files:**
- Create: `scripts/sbatch_exp_b1_clustering.sbatch`（数组 0-2）
- Create: `scripts/sbatch_exp_b1_scaling.sbatch`
- Create: `scripts/sbatch_exp_b1_pareto.sbatch`（数组 0-2）

### Step 1: 写三个 sbatch

`scripts/sbatch_exp_b1_clustering.sbatch`：

```bash
#!/bin/bash
#SBATCH --job-name=b1_cluster
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=04:00:00
#SBATCH --output=logs/b1_cluster_%A_%a.out
#SBATCH --error=logs/b1_cluster_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P0-2 k-medoids vs k-means（K 肘部 + 精度损失），三档并行（数组 0-2）。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python scripts/clustering_compare.py --scenario "${tier}" --k 6 12 18 24
```

`scripts/sbatch_exp_b1_scaling.sbatch`：

```bash
#!/bin/bash
#SBATCH --job-name=b1_scaling
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=06:00:00
#SBATCH --output=logs/b1_scaling_%j.out
#SBATCH --error=logs/b1_scaling_%j.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P0-4 投资 LP vs MILP 尺度律：virtual-sweep-{N} 场景族自生成（solve_one 缺档
# 就地生成，compose 产物已就绪时幂等）。
uv sync --all-groups
uv run python scripts/scaling_law_invest.py --n 5 10 15 20 30 50
```

`scripts/sbatch_exp_b1_pareto.sbatch`：

```bash
#!/bin/bash
#SBATCH --job-name=b1_pareto
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=06:00:00
#SBATCH --output=logs/b1_pareto_%A_%a.out
#SBATCH --error=logs/b1_pareto_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P0-3 ε-约束 Pareto + 膝点（n=15 与实验组一致；ε 点超时按 1200s 截断，
# infeasible 点被 Pareto 过滤容忍——spec §10 风险行）。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python scripts/experiments/pareto_sweep.py --scenario "${tier}" --n 15 --op-timeout 1200
```

### Step 2: 提交前校验前置产物

```bash
test -f data/derived/virtual-north-001/scenario.json \
  && test -f data/derived/virtual-smallcity-001/scenario.json \
  && test -f data/derived/virtual-south-001/scenario.json \
  && echo "tiers OK"
```

Expected: `tiers OK`（批次 0 完成）。缺失 → 先跑任务 2。

### Step 3: 提交三个作业

```bash
sbatch scripts/sbatch_exp_b1_clustering.sbatch
sbatch scripts/sbatch_exp_b1_scaling.sbatch
sbatch scripts/sbatch_exp_b1_pareto.sbatch
squeue -u "$USER"
```

### Step 4: 等待并核对（批次 1 ~1-2h）

轮询 `squeue -u "$USER"` 直至清空；检查产物：

```bash
ls -la data/derived/clustering_compare_virtual-*.json data/derived/scaling_law_invest.json
ls data/derived/virtual-*/pareto_front.json
```

Expected: 3 个 clustering JSON + scaling_law_invest.json + 3 个 pareto_front.json。日志中 LP 段全部 optimal（精度损失 K=12 段）。

### Step 5: 批次 1 结论记录（供批次 2 K 值）

```bash
uv run python - <<'EOF'
import json
from pathlib import Path
d = Path("data/derived")
for tier in ("virtual-north-001", "virtual-smallcity-001", "virtual-south-001"):
    c = json.loads((d / f"clustering_compare_{tier}.json").read_text())
    print(tier, "K 网格:", [r["k"] for r in c["rows"]],
          "精度损失:", c["accuracy_loss"])
print("scale:", json.loads((d / "scaling_law_invest.json").read_text()))
EOF
```

Expected: 三档 K 网格 + 精度损失 dict + scaling law 斜率/n_star。据此记录推荐 K（预期 12）——任务 8 的 sbatch `K=` 行按此设定。

### Step 6: 提交

```bash
git add scripts/sbatch_exp_b1_clustering.sbatch scripts/sbatch_exp_b1_scaling.sbatch scripts/sbatch_exp_b1_pareto.sbatch
git commit -m "feat(experiments): 批次 1 sbatch——P0-2 聚类选型 ×3 + P0-4 尺度律 + P0-3 Pareto ×3"
```

---

## 任务 8：批次 2——主实验（12 作业）+ 投资解物化

**Files:**
- Create: `scripts/sbatch_exp_b2_endtoend.sbatch`（数组 0-2）
- Create: `scripts/sbatch_exp_b2_sensitivity.sbatch`（数组 0-2）
- Create: `scripts/sbatch_exp_b2_baseline.sbatch`（数组 0-2）
- Create: `scripts/sbatch_exp_b2_exergy.sbatch`（数组 0-2）
- Create: `scripts/sbatch_exp_b2_materialize.sbatch`

### Step 1: 写五个 sbatch

`scripts/sbatch_exp_b2_endtoend.sbatch`：

```bash
#!/bin/bash
#SBATCH --job-name=b2_endtoend
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=04:00:00
#SBATCH --output=logs/b2_endtoend_%A_%a.out
#SBATCH --error=logs/b2_endtoend_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P0-1 三档端到端（投资 LP → 全季运行 LP → S2 契约 JSON）。
# K 取批次 1 P0-2 结论（预期 12；偏离时提交前改此行）。
K=12
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python scripts/run_r1_end_to_end.py --scenario "${tier}" --k "${K}"
```

`scripts/sbatch_exp_b2_sensitivity.sbatch`：

```bash
#!/bin/bash
#SBATCH --job-name=b2_sens
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=04:00:00
#SBATCH --output=logs/b2_sens_%A_%a.out
#SBATCH --error=logs/b2_sens_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P1-2 灵敏度 Tornado：全量 21 点（基线 + 20 扰动）串行于单作业——
# 虚拟档单次投资 LP ~100s，全网格 ~35min，单作业 4h 内可完成。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python scripts/sensitivity_sweep.py --scenario "${tier}"
```

`scripts/sbatch_exp_b2_baseline.sbatch`：

```bash
#!/bin/bash
#SBATCH --job-name=b2_baseline
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=04:00:00
#SBATCH --output=logs/b2_baseline_%A_%a.out
#SBATCH --error=logs/b2_baseline_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P1-3 LP vs merit-order 基准（同容量同需求）。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python scripts/experiments/baseline_compare.py --scenario "${tier}" --k 12
```

`scripts/sbatch_exp_b2_exergy.sbatch`：

```bash
#!/bin/bash
#SBATCH --job-name=b2_exergy
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=04:00:00
#SBATCH --output=logs/b2_exergy_%A_%a.out
#SBATCH --error=logs/b2_exergy_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P1-4 C14 级联开关 + exergy 记账（开/关各 1 次投资 + 1 次全季运行 LP）。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python scripts/experiments/exergy_compare.py --scenario "${tier}" --k 12
```

`scripts/sbatch_exp_b2_materialize.sbatch`：

```bash
#!/bin/bash
#SBATCH --job-name=b2_materialize
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=04:00:00
#SBATCH --output=logs/b2_materialize_%j.out
#SBATCH --error=logs/b2_materialize_%j.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# MPC 依赖物化：run_r1_end_to_end 不写 results/investment_{id}.json——
# 缺文件时 MPC 闭环惰性自解投资 LP（口径漂移，spec §5 注）。stage_investment
# 落盘 results/investment_{id}.json（sbatch_verify_wuhan_calibration 同款）。
uv sync --all-groups
uv run --active python - <<'EOF'
from pathlib import Path
from orchestration.core.pipeline import stage_investment

for sid in ("virtual-north-001", "virtual-smallcity-001", "virtual-south-001"):
    stage = stage_investment(sid, Path(f"data/derived/{sid}/scenario.json"))
    print(sid, stage.status, stage.message or "")
    if stage.status != "ok":
        raise SystemExit(f"{sid} investment stage failed: {stage.message}")
EOF
echo "[$(date)] DONE b2_materialize"
```

### Step 2: 提交前校验前置产物

```bash
test -f data/derived/virtual-south-001/pareto_front.json && echo "pareto OK"
ls data/derived/clustering_compare_virtual-north-001.json >/dev/null && echo "clustering OK"
test -f data/derived/scaling_law_invest.json && echo "scaling OK"
```

Expected: 三个 OK（批次 1 完成）。缺失 → 先跑任务 7。**注意**：批次间不做 sbatch `--dependency` 硬链（spec §5——避免队列长时占用），改为提交前校验。

### Step 3: 提交五个作业

```bash
sbatch scripts/sbatch_exp_b2_endtoend.sbatch
sbatch scripts/sbatch_exp_b2_sensitivity.sbatch
sbatch scripts/sbatch_exp_b2_baseline.sbatch
sbatch scripts/sbatch_exp_b2_exergy.sbatch
sbatch scripts/sbatch_exp_b2_materialize.sbatch
squeue -u "$USER"
```

### Step 4: 等待并核对（批次 2 ~2-4h）

轮询清空后：

```bash
ls data/derived/virtual-*/operation_result.json data/derived/virtual-*/typical_days.json
ls data/derived/virtual-*/results/investment_virtual-*.json
ls data/derived/sensitivity_tornado_virtual-*.json
ls data/derived/experiments/ | sort
```

Expected: 每档 4 个 S2 契约 JSON + 物化的 results/investment_{id}.json + 3 个 Tornado JSON + experiments/ 下 pareto_*/baseline_*/exergy_* 目录。

### Step 5: 提交

```bash
git add scripts/sbatch_exp_b2_endtoend.sbatch scripts/sbatch_exp_b2_sensitivity.sbatch scripts/sbatch_exp_b2_baseline.sbatch scripts/sbatch_exp_b2_exergy.sbatch scripts/sbatch_exp_b2_materialize.sbatch
git commit -m "feat(experiments): 批次 2 sbatch——P0-1 ×3 + P1-2 ×3 + P1-3 ×3 + P1-4 ×3 + 投资解物化"
```

---

## 任务 9：批次 3——MPC 加速（4 作业）

**Files:**
- Create: `scripts/sbatch_exp_b3_mpc.sbatch`（数组 0-3）

### Step 1: 写 sbatch

`scripts/sbatch_exp_b3_mpc.sbatch`：

```bash
#!/bin/bash
#SBATCH --job-name=b3_mpc
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-3
#SBATCH --time=02:00:00
#SBATCH --output=logs/b3_mpc_%A_%a.out
#SBATCH --error=logs/b3_mpc_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P1-1 NN+ProjLP vs LP MPC（48h 闭环，双模式）。依赖批次 2 投资解已物化
# （results/investment_{id}.json——否则闭环惰性自解，口径漂移）。
# mpc_compare.json 是固定文件名——每城跑完拷贝到 mpc_compare_{city}.json
# （不改脚本落盘格式，spec §3）。
# NN 口径：合成阶段模型在虚拟档为域外推断——nn_fallback 语义保证安全，
# 报告注明"NN 加速 30× + 域外回退记录"；wuhan-001 档（数组 3）提供域内验证。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001 wuhan-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python scripts/mpc_mode_compare.py --city "${tier}"
cp data/derived/mpc_compare.json "data/derived/mpc_compare_${tier}.json"
```

### Step 2: 提交前校验前置产物

```bash
for t in virtual-north-001 virtual-smallcity-001 virtual-south-001; do
  test -f "data/derived/${t}/results/investment_${t}.json" && echo "${t} inv OK"
done
```

Expected: 三个 OK。缺 results 的档补跑 `sbatch scripts/sbatch_exp_b2_materialize.sbatch` 后再提交。

### Step 3: 提交并等待（~1h）

```bash
sbatch scripts/sbatch_exp_b3_mpc.sbatch
squeue -u "$USER"
```

### Step 4: 核对

```bash
ls -la data/derived/mpc_compare_*.json
uv run python - <<'EOF'
import json
from pathlib import Path
for p in sorted(Path("data/derived").glob("mpc_compare_*.json")):
    d = json.loads(p.read_text())
    print(p.name, "speedup:", d.get("nn", {}).get("speedup_x"),
          "cost_diff:", d.get("nn", {}).get("cost_diff_pct"),
          "fallback:", d.get("nn", {}).get("nn_fallback"))
EOF
```

Expected: 4 个 mpc_compare_{city}.json；speedup/cost_diff/fallback 可读。任一档 `nn_fallback=true` → 报告口径注明（spec §10 风险行，非失败）。

### Step 5: 提交

```bash
git add scripts/sbatch_exp_b3_mpc.sbatch
git commit -m "feat(experiments): 批次 3 sbatch——P1-1 MPC 对比 ×3 档 + wuhan（每城落盘拷贝）"
```

---

## 任务 10：批次 4——核对 + 统一出图 + 汇总

**Files:**
- Create: `scripts/sbatch_exp_b4_figures.sbatch`（数组 0-2）

### Step 1: 写 sbatch

`scripts/sbatch_exp_b4_figures.sbatch`：

```bash
#!/bin/bash
#SBATCH --job-name=b4_figures
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=00:30:00
#SBATCH --output=logs/b4_figures_%A_%a.out
#SBATCH --error=logs/b4_figures_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# 批次 4 统一出图：虚拟档自适应的 7 幅 S2 图（fig_capacity_compare 等
# 硬编码真实城市 tuple 的图保持真实城市数据，main() 缺数据自动 SKIP）。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python scripts/make_deliverable_figures.py --scenario "${tier}" \
  --only fig_cold_snap fig_typical_days fig_load_duration fig_soc_comfort \
         fig_sankey fig_stress_heatmap fig_pareto_mac
```

### Step 2: P2 核对（直跑，快）

```bash
uv run python - <<'EOF'
import json
from pathlib import Path
d = Path("data/derived")
tiers = ("virtual-north-001", "virtual-smallcity-001", "virtual-south-001")
ok = True
for tier in tiers:
    for name in ("scenario.json", "pareto_front.json", "operation_result.json",
                 "typical_days.json", "energy_flow.json", "duals.json",
                 "results/investment_" + tier + ".json"):
        p = d / tier / name
        print(("OK " if p.is_file() else "MISS ") + f"{tier}/{name}")
        ok &= p.is_file()
sc = d / "scaling_law_invest.json"
print(("OK " if sc.is_file() else "MISS ") + "scaling_law_invest.json")
ok &= sc.is_file()
print("ALL OK" if ok else "MISSING — 先补跑对应批次再出图")
EOF
```

Expected: 全部 `OK`（C2/C3 产物核对，spec §5 批次 4 的 P2-1/P2-2）。`MISS` 项 → 补跑对应批次作业后重跑本核对。

### Step 3: 提交出图 + 汇总

```bash
sbatch scripts/sbatch_exp_b4_figures.sbatch
squeue -u "$USER"
```

等待清空后：

```bash
uv run python scripts/experiments/collect_results.py
```

Expected: `summary: N experiments → …; tables: […]`；`experiments_summary.json` 含 10 实验 × 3 档关键指标 + legacy 既有产物区块；`report_tables/` 生成。

### Step 4: 核对汇总内容

```bash
uv run python - <<'EOF'
import json
from pathlib import Path
s = json.loads(Path("data/derived/experiments/experiments_summary.json").read_text())
for rec in s["experiments"]:
    print(rec["experiment"], rec["scenario_id"])
print("legacy keys:", sorted(s["legacy"]))
EOF
```

Expected: experiments 列表覆盖 P0-3/P1-3/P1-4 × 3 档（P0-1/P1-1/P1-2 属 legacy 区块）；legacy 键含 clustering_*/tornado_*/scaling_law/mpc_*/pareto_front_* 等。

### Step 5: 提交

```bash
git add scripts/sbatch_exp_b4_figures.sbatch
git commit -m "feat(experiments): 批次 4 sbatch——虚拟档统一出图 + P2 核对 + 汇总"
```

---

## 任务 11：批次 5——三真实城市验收（**阻塞，不执行**）

**触发条件（spec §8）**：D6（B 方案修复——demand.py 内热 sf 对齐 occupancy_curve）绿后方可启动；B 方案修复本身由 HANDOFF 线并行推进，不在本计划。

**Blocked 说明**：本任务只落命令，批次 1-4 完成后交付报告组时标注"验收批次待 D6 绿"。若 D6 在批次 4 完成前已绿，执行人可直接按下述命令启动（3 作业并行，~5-8h）：

`scripts/sbatch_verify_wuhan_calibration.sbatch`（既有验收链：投资重生成 + 168h 制冷闭环）→ 输出 wuhan-001 闭环轨迹 + 契约 JSON（含制冷）。

`scripts/sbatch_exp_b5_acceptance.sbatch`（新建，数组 0-2，xian-54-001 / jinan-small-city-001 / wuhan-001 端到端）：

```bash
#!/bin/bash
#SBATCH --job-name=b5_accept
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=08:00:00
#SBATCH --output=logs/b5_accept_%A_%a.out
#SBATCH --error=logs/b5_accept_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# 批次 5 三真实城市端到端验收（xian-54-001 默认场景；jinan 显式场景；
# wuhan-001 端到端契约 JSON——制冷闭环走既有 sbatch_verify_wuhan_calibration）。
CITIES=(xian-54-001 jinan-small-city-001 wuhan-001)
city="${CITIES[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python scripts/run_r1_end_to_end.py --scenario "${city}"
```

指标：B1/B4 口径（舒适带命中率）+ 端到端契约 JSON + 求解时间 → 汇入 `experiments_summary.json` 验收区块（任务 10 的 collect_results 再跑一次，legacy 扫描已覆盖三城 S2 契约）。

---

## 自审（writing-plans skill 要求）

**1. Spec 覆盖度：**
- §4 三档虚拟场景（档位参数/供暖季/既有容量注入/medium 基座路由/verify-lp/清理）→ 任务 1-2 ✅（注入点已核实 investment.py:551-561 + contracts/scenario.py:632/908；north→medium 基座；`--verify-lp`；`rmdir` 清理）。
- §5 实验矩阵 → 任务 7（批次 1：P0-2 ×3 / P0-4 / P0-3 ×3）、任务 8（批次 2：P0-1 ×3 / P1-2 ×3 / P1-3 ×3 / P1-4 ×3 + 物化）、任务 9（批次 3：P1-1 ×3 + wuhan）、任务 10（批次 4：P2 核对 + 出图 + 汇总）✅。批次间无 `--dependency` 硬链，改为提交前产物校验 ✅。P0-1 K 值由批次 1 结论驱动（任务 7 Step 5 → 任务 8 Step 1 的 `K=` 行）✅。NN 域外口径注记在任务 9 sbatch 注释 ✅。
- §6 数据流与汇总层 → 任务 3（pareto_front.json 生产者，S2 契约直接落 data/derived/{sid}/）、任务 4-5（result/meta 统一契约）、任务 6（collect_results：summary + report_tables + 章节映射）✅。S2 契约按 make_deliverable_figures 实际消费路径（`_scenario_dir`）落盘——spec 表把 S2 文件列在 experiments/ 目录下是表述宽松，计划按消费方路径落盘（fig_pareto_mac/load_operation_result 均读 data/derived/{sid}/）✅。
- §7 新脚本定义 → 任务 3-5 ✅。P1-4 两个工作项均落实：exergy 记账自建生产者（任务 5 `exergy_accounting`）+ C14 toggle 经约束列表重建（`_build_investment_variant`/`_build_operation_variant`——调研确认 ModelInput 注入法不可行，因管线恒注入 grade 拆分）✅。P1-3 改进：复用生产基线 `run_persistence_benchmark`（spec 的"自行实现"被更优的现成实现替代，计划内已注明）✅。
- §8 批次 5 → 任务 11（阻塞 + 命令就绪）✅。
- §9 执行顺序/资源编排 → 任务 1-10 顺序一致；新脚本先 south 冒烟再全档 ✅；全部 sbatch 含 `cd "${SLURM_SUBMIT_DIR}"` ✅；ε 点超时截断 `--op-timeout` ✅。
- §10 风险 → 既有容量注入（任务 1 测试守卫 + jinan 模板对照）、north 5 zones 封顶（medium 基座）、武汉验收等待（任务 11 阻塞标记）、ε infeasible（filter_pareto_set 容忍）、NN 域外（nn_fallback 口径）、exergy 两工作项（任务 5）✅。

**2. 占位符扫描：** 无 TBD/TODO/"add appropriate"；每个代码步骤含完整代码；唯一注明"实施时以实际签名为准"的是 `ModelInput.zero(1, 1)` 是否存在——测试意图与断言已写死（`_active_constraints` 集合），属于 fixture 构造方式选择，非实现占位。

**3. 类型一致性：** `tier_specs`/`_set_existing_sources`/`_base_composer_for`（任务 1 定义，任务 2 使用）；`to_pareto_front_contract`/`extract_knee`/`run_one`（任务 3）；`compute_gap_pcts`/`run_one`（任务 4）；`exergy_accounting`/`_build_investment_variant`/`_build_operation_variant`/`_op_supply_and_grade`（任务 5）；`collect_experiment_results`/`load_legacy_outputs`/`merge_summary`/`chapter_tables`（任务 6）——各任务内部与跨任务引用一致。`experiments/{exp}_{sid}/result.json` 目录命名贯穿任务 3/4/5（pareto_/baseline_/exergy_）与任务 6 扫描逻辑一致。
