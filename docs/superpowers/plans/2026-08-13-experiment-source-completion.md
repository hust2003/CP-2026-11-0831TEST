# 实验源码完善 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 补齐实验可执行源码——真实/虚拟场景、对比实验脚本、出图管线，全部 TDD + 冒烟验证，支撑一周内跑完实验并出报告图表。

**Architecture:** 全部工作位于 `scripts/`（CLI 实验脚本）与 `data/derived/`（JSON 结果产物），零改动 `thermanexus/optimization/` 核心。脚本消费现有 API（forge scenario_builder、optimization investment/operation、orchestration planning 闭环管线、data clustering）。出图沿用 `make_deliverable_figures.py` 的 `fig_*() -> Path` 纯函数模式。场景分两路：真实城市（济南 compose 已完成仅需 forge；成都 greenfield 重 compose）供主结果实验，虚拟场景（生成器参数化多档）供对比实验控制变量。

**Tech Stack:** Python 3.14, Pyomo + HiGHS（highspy）, numpy, matplotlib（dev 组）, pytest, ruff + mypy `--strict`（scripts/ 降级宽松）, SLURM（sbatch, 单机）。

**Spec:** `docs/superpowers/specs/2026-08-13-experiment-source-completion-design.md`（审查修正版）

---

## 关键现状（执行前必读）

| 事实 | 位置 |
|---|---|
| 济南 compose 已完成（gpkg+npz 齐全），仅剩 forge | `data/composed/city/济南/` |
| 成都现有场景是 retrofit 口径，greenfield 需重 compose（OPTICS ~3–4h） | `data/derived/chengdu-001` meta.city_type="retrofit" |
| virtual-small-001 是 4 zones（非单 zone） | `data/derived/virtual-small-001` |
| 54-zone 投资 LP 实测 ≥4174s；全季 LP ~55min/ε 且 8/11 曾 infeasible | `data/derived/profiling/` |
| `make_deliverable_figures.py` 已有 616 行/7 图，输出 `docs/deliverables/figures/` | `scripts/make_deliverable_figures.py` |
| `peak_design_baseline.py` 已输出 `peak_design_comparison.json`（list[dict]） | `scripts/peak_design_baseline.py` |
| `empirical_gap.py` 是 2-zone×24h 合成问题，与尺度律无关（重写） | `scripts/empirical_gap.py` |
| 聚类入口 `select_typical_days`（k-medoids） | `thermanexus/data/clustering.py:96` |
| MPC 闭环入口 `run_mpc_closed_loop_pipeline(city, n_steps, mode)` | `orchestration/core/planning.py`（b1 先例 `scripts/b1_wuhan48_retest.py`） |
| composer 命令 `uv run python -m composer compose 成都 --force` | `scripts/sbatch_compose_v2.sh` |
| 测试惯例：scripts 测试放 `tests/test_scripts/`；已有 `tests/test_peak_design_baseline.py` | pytest testpaths=["tests","orchestration/tests"] |
| SLURM 陷阱：sbatch 脚本必须 `cd "${SLURM_SUBMIT_DIR}"` | HANDOFF §2.10 |

**版本**：功能性变更需 bump `pyproject.toml` version（当前 0.1.45 → 0.1.46）。

---

### Task 1: S1a 济南小城市场景 forge 生成 + LP 校验

**Files:**
- Create: `scripts/gen_jinan_scenario.py`
- Test: `tests/test_scripts/test_gen_jinan_scenario.py`

**背景**：`data/composed/city/济南/` gpkg+npz 已就绪。forge 重生成 → `data/derived/jinan-small-city-001/scenario.json`（legacy 改造约束，仿 xian-legacy）。参照 `scripts/regenerate_scenarios_s2.py` 的调用模式（`build_scenario_from_composer(..., builder=MultiZoneBuilder)` + `model_dump_json(by_alias=True)` 落盘 + `ScenarioModel.model_validate` 校验）。

- [ ] **Step 1: 写失败测试**

```python
# tests/test_scripts/test_gen_jinan_scenario.py
"""S1a 济南场景生成器——路径/元数据/字段完整性测试（不触发 LP，快）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def test_output_dir_name_matches_meta_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """meta.id 必须等于输出目录名（CLAUDE.md 场景 404 陷阱）。"""
    # 用拷贝到 tmp 的济南 compose 目录模拟输入，验证输出命名逻辑
    from scripts.gen_jinan_scenario import output_id_from_slug

    assert output_id_from_slug("济南") == "jinan-small-city-001"


def test_generated_json_roundtrips(tmp_path: Path) -> None:
    """生成的 scenario.json 可被 json.load 且含 meta.id。"""
    from scripts.gen_jinan_scenario import finalize_scenario_json

    raw = {"meta": {"id": "jinan-small-city-001"}, "zones": []}
    finalize_scenario_json(raw, tmp_path / "jinan-small-city-001")
    loaded = json.loads((tmp_path / "jinan-small-city-001" / "scenario.json").read_text())
    assert loaded["meta"]["id"] == "jinan-small-city-001"
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest tests/test_scripts/test_gen_jinan_scenario.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.gen_jinan_scenario'`

- [ ] **Step 3: 实现生成器（骨架 + forge 调用）**

```python
# scripts/gen_jinan_scenario.py
"""S1a — 济南小城市场景 forge 重生成（compose 已完成，仅需 forge → LP 校验）。

用法::

    uv run python scripts/gen_jinan_scenario.py                 # 生成 + 投资 LP 校验
    uv run python scripts/gen_jinan_scenario.py --skip-verify   # 只生成不校验（调试）

产出: ``data/derived/jinan-small-city-001/scenario.json``
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from contracts.scenario import ScenarioModel
from thermanexus.forge.scenario_builder import MultiZoneBuilder, build_scenario_from_composer

_COMPOSED_DIR = _PROJECT_ROOT / "data" / "composed" / "city" / "济南"
_OUT_ID = "jinan-small-city-001"
_OUT_DIR = _PROJECT_ROOT / "data" / "derived" / _OUT_ID


def output_id_from_slug(slug: str) -> str:
    """composer 城市目录 → 场景 id（济南 → jinan-small-city-001）。"""
    return "jinan-small-city-001"  # 当前仅此一城；后续城市扩展时改查表


def finalize_scenario_json(raw: dict, out_dir: Path) -> Path:
    """按项目格式落盘 scenario.json（与 API _save_scenario 同格式）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "scenario.json"
    path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def build() -> Path:
    model = build_scenario_from_composer(
        str(_COMPOSED_DIR), builder=MultiZoneBuilder(), id=_OUT_ID
    )
    data = json.loads(model.model_dump_json(by_alias=True))
    return finalize_scenario_json(data, _OUT_DIR)


def verify() -> None:
    raw = json.loads((_OUT_DIR / "scenario.json").read_text(encoding="utf-8"))
    parsed = ScenarioModel.model_validate(raw)  # 契约校验
    assert parsed.meta.id == _OUT_ID
    print(f"验证通过: {_OUT_ID} zones={len(parsed.zones)}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-verify", action="store_true")
    args = parser.parse_args()
    build()
    if not args.skip_verify:
        verify()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

> 注：`build_scenario_from_composer` 的准确签名以 `regenerate_scenarios_s2.py` 现用调用为准——实现时直接照抄其调用处（含 `_patch_solver_factory` 的 IPM/threads 注入模式，校验环节复用）。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest tests/test_scripts/test_gen_jinan_scenario.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: 运行生成器（SLURM，济南是小城 ~26 万栋，投资 LP 冒烟）**

```bash
cat > scripts/sbatch_gen_jinan.sbatch <<'EOF'
#!/bin/bash
#SBATCH --job-name=gen_jinan
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --time=02:00:00
#SBATCH --output=logs/gen_jinan_%j.out
#SBATCH --error=logs/gen_jinan_%j.err
set -e
cd "${SLURM_SUBMIT_DIR}"
uv run python scripts/gen_jinan_scenario.py
EOF
sbatch scripts/sbatch_gen_jinan.sbatch
```

Expected: job 结束且 `data/derived/jinan-small-city-001/scenario.json` 存在；`grep -c '"id"' data/derived/jinan-small-city-001/scenario.json` > 0

- [ ] **Step 6: 提交**

```bash
git add scripts/gen_jinan_scenario.py tests/test_scripts/test_gen_jinan_scenario.py
git commit -m "feat(scripts): S1a 济南小城市场景 forge 生成器（compose 已就绪，仅 forge+校验）"
```

---

### Task 2: S1a 成都 greenfield compose + forge（SLURM）

**Files:**
- Create: `scripts/sbatch_compose_chengdu_greenfield.sbatch`
- Modify: `scripts/gen_jinan_scenario.py`（扩展城市表，若复用生成器）

**背景**：`data/derived/chengdu-001` 是 retrofit 口径；南方新建需 greenfield（零既有资产）。compose 成都 OPTICS ~3–4h（`sbatch_compose_v2.sh` 注释实测），须 SLURM。

- [ ] **Step 1: 确认 compose greenfield 参数支持**

```bash
uv run python -m composer compose --help
```

Expected: 找到 greenfield 相关 flag（若无 flag，检查 composer 配置中 legacy 生成是否由数据驱动——既有资产来自 GIS/统计，greenfield 语义 = 不注入既有热源/管段；此时改用场景 JSON 手动置空 legacy_network + 既有容量，标注"greenfield 口径"）
> 若 compose 无 greenfield flag：**回退方案**——compose 产出 retrofit 场景后，在 forge 生成时清空 `legacy_network` 与既有热源容量（Task 1 生成器加 `--greenfield` 参数实现），并在场景 meta.description 标注口径。此回退需用户确认（spec §6 待决 4）。

- [ ] **Step 2: 写 sbatch 提交 compose**

```bash
cat > scripts/sbatch_compose_chengdu_greenfield.sbatch <<'EOF'
#!/bin/bash
#SBATCH --job-name=compose_cd_greenfield
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=06:00:00
#SBATCH --output=logs/compose_cd_greenfield_%j.out
#SBATCH --error=logs/compose_cd_greenfield_%j.err
set -e
cd "${SLURM_SUBMIT_DIR}"
uv run python -m composer compose 成都 --force
EOF
sbatch scripts/sbatch_compose_chengdu_greenfield.sbatch
```

Expected: job 成功，`data/composed/city/成都/`（或既有路径约定）gpkg+npz 更新

- [ ] **Step 3: forge 生成 chengdu-new-build-001 并校验**

复用 Task 1 生成器（扩展 `output_id_from_slug` 城市表 + `--greenfield` 路径）：
```bash
uv run python scripts/gen_jinan_scenario.py --city 成都 --greenfield
```

Expected: `data/derived/chengdu-new-build-001/scenario.json` 生成；`meta.city_type == "new"`（或 greenfield 等价标记）；投资 LP 冒烟出解（成都 812K 栋，允许 >20s，2h 内出解即可）

- [ ] **Step 4: 提交**

```bash
git add scripts/sbatch_compose_chengdu_greenfield.sbatch scripts/gen_jinan_scenario.py
git commit -m "feat(scripts): S1a 成都 greenfield compose + forge（南方新建场景）"
```

---

### Task 3: S1b 虚拟场景生成器（对比实验控制变量基础）

**Files:**
- Create: `scripts/virtual_scenario_gen.py`
- Test: `tests/test_scripts/test_virtual_scenario_gen.py`

**背景**：对比实验要求"同档位只变目标参数"。现有 `data/composed/virtual/virtual-small-001`（4 zones）。生成器参数化 compose 虚拟城市 → 多档场景。参照 `regenerate_scenarios_s2.py:61` 的路径映射模式。

- [ ] **Step 1: 写失败测试**

```python
# tests/test_scripts/test_virtual_scenario_gen.py
"""S1b 虚拟场景生成器——档位规格与控制变量前提测试。"""
from __future__ import annotations

from scripts.virtual_scenario_gen import sweep_specs, medium_spec


def test_medium_spec_fixed_dimensions() -> None:
    """medium 档固定 zones/sources 默认值。"""
    spec = medium_spec()
    assert 5 <= spec["max_zones"] <= 10


def test_sweep_specs_only_vary_sources() -> None:
    """sweep 档：N 变化时其余参数（zones/seed）不变——控制变量前提。"""
    specs = sweep_specs([5, 10, 15])
    fixed = {k: v for k, v in specs[0].items() if k != "n_sources"}
    for s in specs[1:]:
        assert {k: v for k, v in s.items() if k != "n_sources"} == fixed
        assert s["n_sources"] != specs[0]["n_sources"]
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_scripts/test_virtual_scenario_gen.py -v`
Expected: FAIL — ModuleNotFoundError

- [ ] **Step 3: 实现生成器**

```python
# scripts/virtual_scenario_gen.py
"""S1b — 虚拟场景生成器：参数化多档虚拟场景（对比实验控制变量）。

档位:
- medium          : C1/C3/C6 基准对比（Z=5–10）
- sweep-{N}       : C2 尺度律（仅变热源数 N，其余固定）
- loop-{L}        : C7 相变（仅变内环数 L，其余固定）

用法::

    uv run python scripts/virtual_scenario_gen.py medium            # 生成 virtual-medium-001
    uv run python scripts/virtual_scenario_gen.py sweep --n 5 10 15  # 批量 sweep 档
    uv run python scripts/virtual_scenario_gen.py loop --l 0 2 4     # 批量 loop 档
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from thermanexus.forge.scenario_builder import MultiZoneBuilder, build_scenario_from_composer
from thermanexus.optimization.investment import build_investment_model
from thermanexus.optimization.solver import solve

_VIRTUAL_ROOT = _PROJECT_ROOT / "data" / "composed" / "virtual"
_DERIVED = _PROJECT_ROOT / "data" / "derived"


def medium_spec() -> dict:
    """medium 档规格（Z=5–10，默认值）。"""
    return {"max_zones": 8, "n_sources": 8, "seed": 42}


def sweep_specs(n_list: list[int]) -> list[dict]:
    """sweep 档：仅 n_sources 变化，其余（zones/seed）固定。"""
    base = {"max_zones": 8, "seed": 42}
    return [{"max_zones": base["max_zones"], "n_sources": n, "seed": base["seed"]} for n in n_list]


def loop_specs(l_list: list[int]) -> list[dict]:
    """loop 档：仅内环数 L 变化，其余固定。"""
    base = {"max_zones": 8, "n_sources": 8, "seed": 42}
    return [dict(base, n_loops=l) for l in l_list]


def generate(spec: dict, out_id: str, *, verify_lp: bool = False) -> Path:
    """按规格生成虚拟场景 JSON；verify_lp=True 时跑投资 LP 冒烟。"""
    out_dir = _DERIVED / out_id
    # 虚拟 compose 管线调用（复用 2026-07-28-virtual-city-design 的入口；
    # 实现时以 data/composed/virtual/virtual-small-001 的既有产物路径为准，
    # 若 compose 管线不支持参数化热源数，则回退：复制基础场景 + JSON 层增删
    # heat_sources 列表（保持 zones/负荷/管网不变）——控制变量在 JSON 层达成）
    raise NotImplementedError("实现时按 spec §3 S1b 接入虚拟 compose 管线")
```

> **重要**：`generate()` 的虚拟 compose 调用方式需在实现第一步确认——检查 `data/composed/virtual/virtual-small-001` 的生成入口（composer 是否支持 `--virtual --max-zones N --n-sources N` 参数；若无，JSON 层参数化回退是合法路径，测试断言不变）。

- [ ] **Step 4: 运行测试通过**

Run: `uv run pytest tests/test_scripts/test_virtual_scenario_gen.py -v`
Expected: PASS（生成器主体可先以 JSON 层参数化实现，测试只断言规格函数）

- [ ] **Step 5: 冒烟生成 medium 档**

```bash
uv run python scripts/virtual_scenario_gen.py medium --verify-lp
```

Expected: `data/derived/virtual-medium-001/scenario.json` 生成，投资 LP 出解

- [ ] **Step 6: 提交**

```bash
git add scripts/virtual_scenario_gen.py tests/test_scripts/test_virtual_scenario_gen.py
git commit -m "feat(scripts): S1b 虚拟场景生成器——medium/sweep/loop 档位（控制变量）"
```

---

### Task 4: C1 Benchmark 五维扩展（权重 40%）

**Files:**
- Modify: `scripts/peak_design_baseline.py`
- Test: `tests/test_peak_design_baseline.py`（已有，扩展）

**背景**：`run_peak_vs_lp(city) -> dict` 已实现，输出 `peak_design_comparison.json`（含 lp_cost_cny/peak_cost_cny/lp_capacities/peak_capacities）。需扩展五维指标（投资/碳排/峰值容量/新能源消纳/可靠性），基准=传统峰值设计法=100，输出 `benchmark_radar.json`。场景：virtual-small / virtual-medium（控制变量）。

- [ ] **Step 1: 写失败测试（五维 schema + 雷达 JSON）**

```python
# tests/test_peak_design_baseline.py（扩展）
"""C1 Benchmark 五维扩展测试。"""
from __future__ import annotations

import json
import math

import pytest

from scripts.peak_design_baseline import (
    build_radar_record,
    DIMENSIONS,
    reliability_metric,
)


def test_five_dimensions_defined() -> None:
    assert set(DIMENSIONS) == {"investment", "emission", "peak_capacity", "renewable_share", "reliability"}


def test_radar_record_schema() -> None:
    rec = build_radar_record(
        scenario="virtual-small-001",
        lp={"cost": 100.0, "emission": 80.0, "peak_mw": 50.0, "renewable_share": 0.4, "compliance_rate": 0.98},
        peak={"cost": 120.0, "emission": 100.0, "peak_mw": 60.0, "renewable_share": 0.3, "compliance_rate": 0.95},
    )
    assert set(rec) == {"scenario", "dimensions", "method"}
    assert rec["method"] == "lp"  # LP 优化相对基准(=100)的比值
    for dim in DIMENSIONS:
        assert isinstance(rec["dimensions"][dim], float)
        assert math.isfinite(rec["dimensions"][dim])


def test_reliability_metric_guards_zero() -> None:
    """可靠性分母为零时返回 1.0（全合规 = 无劣化）。"""
    assert reliability_metric(compliance_lp=1.0, compliance_peak=1.0) == 1.0
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_peak_design_baseline.py -k 'five_dimensions or radar_record or reliability_metric' -v`
Expected: FAIL — ImportError（无 DIMENSIONS 等符号）

- [ ] **Step 3: 实现五维扩展**

```python
# scripts/peak_design_baseline.py 追加（在现有 run_peak_vs_lp 之后）

# ── C1 五维 Benchmark ──────────────────────────────────────────────────────────
DIMENSIONS = ("investment", "emission", "peak_capacity", "renewable_share", "reliability")


def reliability_metric(*, compliance_lp: float, compliance_peak: float) -> float:
    """可靠性维度：LP 合规率 / 峰值设计合规率（基准=1.0 无劣化）。"""
    if compliance_peak <= 0:
        return 1.0
    return compliance_lp / compliance_peak


def build_radar_record(
    *, scenario: str, lp: dict[str, float], peak: dict[str, float]
) -> dict[str, object]:
    """五维雷达记录：每个维度 = LP 值 / 峰值设计值（基准=100 的相对数）。

    方向处理：投资/碳排/峰值容量越低越好 → 比值直接给出"相对基准的倍数"；
    消纳/可靠性越高越好 → 比值 = 1 + (lp − peak)/peak（增值正、劣化负）。
    """
    lower_better = {"investment", "emission", "peak_capacity"}
    higher_better = {"renewable_share", "reliability"}
    dims: dict[str, float] = {}
    for dim in DIMENSIONS:
        base = float(peak[dim])
        if base == 0:
            dims[dim] = 1.0
            continue
        ratio = float(lp[dim]) / base
        dims[dim] = ratio if dim in lower_better else (1.0 + (float(lp[dim]) - base) / base)
    return {"scenario": scenario, "method": "lp", "dimensions": dims}
```

- [ ] **Step 4: 运行测试通过**

Run: `uv run pytest tests/test_peak_design_baseline.py -v`
Expected: PASS（新增 3 项 + 既有测试全过）

- [ ] **Step 5: 接入主流程并跑通两档虚拟场景**

`main()` 末尾追加：对 virtual-small-001 / virtual-medium-001 各跑 `run_peak_vs_lp`（复用现有实现），聚合 emission/peak_mw/renewable_share/compliance_rate（从投资/运行结果提取；其中 reliability 需运行 LP 合规率——可从现有 `run_peak_vs_lp` 的 operation 求解结果取室内温度合规比例），输出 `data/derived/benchmark_radar.json`：

```bash
uv run python scripts/peak_design_baseline.py --radar
```

Expected: `benchmark_radar.json` 含 2 条记录，每条 5 维数值；`jq '. | length' data/derived/benchmark_radar.json` == 2

- [ ] **Step 6: 提交**

```bash
git add scripts/peak_design_baseline.py tests/test_peak_design_baseline.py
git commit -m "feat(scripts): C1 Benchmark 五维雷达扩展（投资/碳排/峰值/消纳/可靠性）"
```

---

### Task 5: C2 尺度律重写 `scaling_law_invest.py`（N\* 定位）

**Files:**
- Create: `scripts/scaling_law_invest.py`
- Test: `tests/test_scripts/test_scaling_law_invest.py`

**背景**：`empirical_gap.py` 是 2-zone×24h 合成问题，与 virtual-sweep 无关——重写。HiGHS 不支持 `pyo.SOSConstraint`——MILP 口径须与生产路径（定径不动点 SLP）对齐；MILP 侧用小场景 I≤8 跑通，N≥16 超时记"不可行"。

- [ ] **Step 1: 写失败测试**

```python
# tests/test_scripts/test_scaling_law_invest.py
"""C2 尺度律——JSON schema 与斜率计算。"""
from __future__ import annotations

import json
import math

from scripts.scaling_law_invest import fit_loglog_slope, parse_timings


def test_parse_timings_schema() -> None:
    rows = parse_timings([
        {"n_sources": 5, "lp_sec": 0.4, "milp_sec": 0.8, "lp_obj": 100.0, "milp_obj": 102.0, "status": "ok"},
        {"n_sources": 10, "lp_sec": 0.9, "milp_sec": 5.0, "lp_obj": 98.0, "milp_obj": 101.0, "status": "ok"},
    ])
    assert len(rows) == 2
    assert rows[0]["gap_pct"] == pytest.approx(2.0)


def test_fit_loglog_slope() -> None:
    """纯线性扩展（时间 ∝ N）→ 斜率 ~1。"""
    xs = [5, 10, 20]
    ys = [1.0, 2.0, 4.0]  # y = 0.2x
    slope = fit_loglog_slope(xs, ys)
    assert slope == pytest.approx(1.0, abs=1e-6)
```

（`pytest` import 需补：`import pytest`）

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_scripts/test_scaling_law_invest.py -v`
Expected: FAIL — ModuleNotFoundError

- [ ] **Step 3: 实现**

```python
# scripts/scaling_law_invest.py
"""C2 — LP+SOS2 vs MILP 尺度律（N=5…50 扫描，定位 N*）。

用法::

    uv run python scripts/scaling_law_invest.py --n 5 10 15 20 30 50
    uv run python scripts/scaling_law_invest.py --n 5 10 15 --dry-run   # 只打印计划

输出: ``data/derived/scaling_law_invest.json``
{
  "n_sweep": [5, ...],
  "rows": [{"n_sources": N, "lp_sec": ..., "milp_sec": ..., "lp_obj": ...,
            "milp_obj": ..., "gap_pct": ..., "status": "ok"|"milp_timeout"}],
  "loglog_slope_lp": k, "n_star": N* 或 null
}
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import numpy as np
import pyomo.environ as pyo

from thermanexus.data.clustering import select_typical_days
from thermanexus.data.demand import generate_demand_profiles
from thermanexus.data.pipeline import assemble_model_input
from thermanexus.data.weather import WeatherData, load_weather
from thermanexus.optimization.investment import build_investment_model
from thermanexus.optimization.solver import solve

_MILP_TIMEOUT_S = 60.0


def parse_timings(rows: list[dict]) -> list[dict]:
    """行内补充 gap_pct = (milp−lp)/lp×100。"""
    out = []
    for r in rows:
        out.append({**r, "gap_pct": (r["milp_obj"] - r["lp_obj"]) / r["lp_obj"] * 100.0})
    return out


def fit_loglog_slope(xs: list[float], ys: list[float]) -> float:
    """双对数最小二乘斜率（x,y > 0）。"""
    lx = np.log(xs)
    ly = np.log(ys)
    return float(np.polyfit(lx, ly, 1)[0])


def solve_one(n_sources: int) -> dict:
    """单点：从 virtual-sweep-{N} 场景（Task 3 产物）跑投资 LP + MILP 对比。

    实现要点（对齐生产路径）：
    1. LP 侧：build_investment_model + solve（HiGHS，生产默认 IPM——solver.py 已并入）
    2. MILP 侧：复制 LP 模型后把离散决策二进制化（参考 empirical_gap.build_milp_model
       的 u∈{0,1} 模式），或对 LP 模型加 Integer 边界；超时记录 milp_sec=timeout
    3. 数据来源优先 virtual-sweep-{N} 场景 JSON（若生成器未产出则回退
       合成数据——固定负荷/管网，只变热源数）
    """
    raise NotImplementedError("实现时按上面要点对接 build_investment_model + MILP 变体")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", nargs="+", type=int, default=[5, 10, 15, 20, 30, 50])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.dry_run:
        for n in args.n:
            print(f"sweep N={n}: LP + MILP")
        return 0
    rows = [solve_one(n) for n in args.n]
    rows = parse_timings(rows)
    ok = [r for r in rows if r["status"] == "ok"]
    lp_slope = fit_loglog_slope([r["n_sources"] for r in ok], [r["lp_sec"] for r in ok]) if len(ok) >= 3 else None
    n_star = next((r["n_sources"] for r in rows if r["status"] == "milp_timeout"), None)
    out = {"n_sweep": args.n, "rows": rows, "loglog_slope_lp": lp_slope, "n_star": n_star}
    path = _PROJECT_ROOT / "data" / "derived" / "scaling_law_invest.json"
    path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"斜率 k={lp_slope}  N*={n_star}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: 运行测试通过**

Run: `uv run pytest tests/test_scripts/test_scaling_law_invest.py -v`
Expected: PASS

- [ ] **Step 5: 冒烟（dry-run + 小 N）**

```bash
uv run python scripts/scaling_law_invest.py --n 5 10 15 --dry-run
uv run python scripts/scaling_law_invest.py --n 5 10 15   # 冒烟（小 N，直跑）
```

Expected: 输出 JSON，斜率 k 合理（LP 侧 k≈1 附近）；N≥16 全量扫走 SLURM（Task 3 的 sbatch 模式）

- [ ] **Step 6: 提交**

```bash
git add scripts/scaling_law_invest.py tests/test_scripts/test_scaling_law_invest.py
git commit -m "feat(scripts): C2 尺度律扫描——LP vs MILP 双对数斜率 + N* 定位"
```

---

### Task 6: C3 聚类对比 `clustering_compare.py`

**Files:**
- Create: `scripts/clustering_compare.py`
- Test: `tests/test_scripts/test_clustering_compare.py`

**背景**：`thermanexus/data/clustering.py` 已有 k-medoids（`select_typical_days`）；对比 k-means（sklearn 已依赖）。指标：轮廓系数/类内距离/CPU 时间 + 全季 vs 典型日 LP 精度损失。

- [ ] **Step 1: 写失败测试**

```python
# tests/test_scripts/test_clustering_compare.py
"""C3 聚类对比——指标计算与 schema。"""
from __future__ import annotations

import numpy as np

from scripts.clustering_compare import silhouette_score_series, within_cluster_distance


def test_silhouette_two_well_separated_clusters() -> None:
    """两个明显分离的簇 → 轮廓系数接近 1。"""
    rng = np.random.default_rng(0)
    a = rng.normal(0, 0.1, (50, 2))
    b = rng.normal(10, 0.1, (50, 2))
    x = np.vstack([a, b])
    labels = np.array([0] * 50 + [1] * 50)
    s = silhouette_score_series(x, labels)
    assert 0.8 < float(np.mean(s)) <= 1.0


def test_within_cluster_distance_schema() -> None:
    x = np.array([[0.0, 0.0], [1.0, 0.0], [10.0, 10.0]])
    labels = np.array([0, 0, 1])
    wcd = within_cluster_distance(x, labels)
    assert len(wcd) == 2
    assert wcd[0] == pytest.approx(0.5)
```

（`import pytest` 需补）

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_scripts/test_clustering_compare.py -v`
Expected: FAIL — ModuleNotFoundError

- [ ] **Step 3: 实现**

```python
# scripts/clustering_compare.py
"""C3 — k-medoids vs k-means 典型日聚类对比（K=6/12/18/24）。

指标: 轮廓系数 / 类内距离 / CPU 时间；全季 LP 为黄金标准量化典型日 LP 精度损失。

用法::

    uv run python scripts/clustering_compare.py                 # virtual-medium + xian-54
    uv run python scripts/clustering_compare.py --scenario virtual-medium-001
    uv run python scripts/clustering_compare.py --k 6 12 18 24

输出: ``data/derived/clustering_compare.json``
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_samples

from thermanexus.data.clustering import select_typical_days
from thermanexus.data.demand import generate_demand_profiles
from thermanexus.data.pipeline import assemble_model_input
from thermanexus.data.weather import WeatherData, load_weather


def silhouette_score_series(x: np.ndarray, labels: np.ndarray) -> np.ndarray:
    """每样本轮廓系数（sklearn 封装；样本数 < 2 或单簇时返回 NaN）。"""
    if len(np.unique(labels)) < 2 or len(labels) < 3:
        return np.full(len(labels), np.nan)
    return silhouette_samples(x, labels)


def within_cluster_distance(x: np.ndarray, labels: np.ndarray) -> list[float]:
    """每簇类内平均距离（样本到簇心的欧氏距离均值）。"""
    out = []
    for c in np.unique(labels):
        pts = x[labels == c]
        centroid = pts.mean(axis=0)
        out.append(float(np.mean(np.linalg.norm(pts - centroid, axis=1))))
    return out


def compare_one(scenario_id: str, k_list: list[int]) -> dict:
    """单场景：双算法 × K 网格 → 指标表 + 精度损失（全季 LP 黄金标准）。

    实现要点：
    1. 特征矩阵：典型日聚类的输入序列（逐时负荷/温度，见 select_typical_days 用法）
    2. k-medoids：select_typical_days(..., k=k)（PAM）；k-means：KMeans(n_clusters=k)
    3. 精度损失：全季 LP objective vs 典型日聚合 LP objective 的差%（K 各取一值）
    4. 全季 LP 用 build_operation_model 或 run_scenario_pipeline（复用现有入口）
    """
    raise NotImplementedError("实现时按要点对接 select_typical_days / KMeans / 全季 LP")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", default="virtual-medium-001")
    parser.add_argument("--k", nargs="+", type=int, default=[6, 12, 18, 24])
    args = parser.parse_args()
    result = compare_one(args.scenario, args.k)
    path = _PROJECT_ROOT / "data" / "derived" / "clustering_compare.json"
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2)[:800])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: 运行测试通过**

Run: `uv run pytest tests/test_scripts/test_clustering_compare.py -v`
Expected: PASS

- [ ] **Step 5: 冒烟**

```bash
uv run python scripts/clustering_compare.py --k 6 12
```

Expected: `data/derived/clustering_compare.json` 生成；K=12 精度损失 <3% 记录（若全季 LP 过慢（54-zone 55min），冒烟先用 virtual-medium 小场景，xian-54 走 SLURM）

- [ ] **Step 6: 提交**

```bash
git add scripts/clustering_compare.py tests/test_scripts/test_clustering_compare.py
git commit -m "feat(scripts): C3 聚类对比——k-medoids vs k-means K 肘部 + 精度损失"
```

---

### Task 7: C5 MPC 模式对比 `mpc_mode_compare.py`

**Files:**
- Create: `scripts/mpc_mode_compare.py`
- Test: `tests/test_scripts/test_mpc_mode_compare.py`

**背景**：`run_mpc_closed_loop_pipeline(city, n_steps, mode)`（b1 先例）。NN 模式需 `models/load_forecast.onnx`（已就绪）。场景 wuhan-001（NN 域匹配）。指标：单步耗时 ms / 48h 成本差 % / 违反次数。

- [ ] **Step 1: 写失败测试**

```python
# tests/test_scripts/test_mpc_mode_compare.py
"""C5 MPC 模式对比——指标计算。"""
from __future__ import annotations

from scripts.mpc_mode_compare import summarize_modes, cost_diff_pct


def test_cost_diff_pct() -> None:
    assert cost_diff_pct(cost_nn=102.0, cost_lp=100.0) == pytest.approx(2.0)
    assert cost_diff_pct(cost_nn=100.0, cost_lp=100.0) == 0.0


def test_summarize_modes_schema() -> None:
    lp = {"mode": "lp", "step_ms": [500.0], "cost_total": 100.0, "violations": 0}
    nn = {"mode": "nn", "step_ms": [12.0], "cost_total": 102.0, "violations": 0}
    s = summarize_modes(lp=lp, nn=nn)
    assert set(s) == {"lp", "nn"}
    assert s["nn"]["speedup_x"] == pytest.approx(41.67, abs=0.01)
    assert s["nn"]["cost_diff_pct"] == pytest.approx(2.0)
```

（`import pytest` 需补）

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_scripts/test_mpc_mode_compare.py -v`
Expected: FAIL — ModuleNotFoundError

- [ ] **Step 3: 实现**

```python
# scripts/mpc_mode_compare.py
"""C5 — NN+Projection LP vs 纯 LP MPC 对比（48h 闭环，wuhan-001）。

指标: 单步耗时(ms) / 48h 总成本差 % / 约束违反次数。

用法::

    uv run python scripts/mpc_mode_compare.py                 # 默认 wuhan-001, 48 步
    uv run python scripts/mpc_mode_compare.py --city wuhan-001 --steps 48 --mode nn

输出: ``data/derived/mpc_compare.json`` + ``reports/figures/fig_mpc_compare.png``
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from orchestration.core.planning import run_mpc_closed_loop_pipeline


def cost_diff_pct(*, cost_nn: float, cost_lp: float) -> float:
    """NN 相对 LP 的成本偏差 %。"""
    return (cost_nn - cost_lp) / cost_lp * 100.0


def summarize_modes(lp: dict, nn: dict) -> dict:
    """两模式汇总：speedup_x、cost_diff_pct、violations。"""
    lp_mean = sum(lp["step_ms"]) / len(lp["step_ms"])
    nn_mean = sum(nn["step_ms"]) / len(nn["step_ms"])
    return {
        "lp": {**lp, "mean_step_ms": lp_mean},
        "nn": {
            **nn,
            "mean_step_ms": nn_mean,
            "speedup_x": lp_mean / nn_mean if nn_mean > 0 else float("inf"),
            "cost_diff_pct": cost_diff_pct(cost_nn=nn["cost_total"], cost_lp=lp["cost_total"]),
        },
    }


async def run_mode(city: str, steps: int, mode: str) -> dict:
    """跑一次闭环（b1 先例：res["timesteps"] 含 indoor_temp；成本从 res 汇总）。"""
    res = await run_mpc_closed_loop_pipeline(city, n_steps=steps, mode=mode)
    # 实现要点：从 res 提取 cost_total（objective 累计）、violations（室温越界次数）、
    # step_ms（每步耗时——b1 未记录则按墙钟/步数估算，或查看 res 是否含耗时字段）
    raise NotImplementedError("实现时按 b1_wuhan48_retest.py 的 res 结构提取指标")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--city", default="wuhan-001")
    parser.add_argument("--steps", type=int, default=48)
    args = parser.parse_args()
    lp = asyncio.run(run_mode(args.city, args.steps, "lp"))
    nn = asyncio.run(run_mode(args.city, args.steps, "nn"))
    summary = summarize_modes(lp=lp, nn=nn)
    path = _PROJECT_ROOT / "data" / "derived" / "mpc_compare.json"
    path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"NN speedup={summary['nn']['speedup_x']:.1f}x  cost_diff={summary['nn']['cost_diff_pct']:.2f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: 运行测试通过**

Run: `uv run pytest tests/test_scripts/test_mpc_mode_compare.py -v`
Expected: PASS

- [ ] **Step 5: 冒烟（小步数）**

```bash
uv run python scripts/mpc_mode_compare.py --steps 8   # 冒烟：8 步闭环，验证两模式都出解
```

Expected: `data/derived/mpc_compare.json` 生成；NN 模式出解（模型缺失时 LP 回退——此时 speedup 记 inf）；48 步全量直跑（wuhan 48h LP ~0.5s/步 ≈ 24s，可直跑不走 SLURM）

- [ ] **Step 6: 提交**

```bash
git add scripts/mpc_mode_compare.py tests/test_scripts/test_mpc_mode_compare.py
git commit -m "feat(scripts): C5 MPC 模式对比——NN vs LP 48h 闭环（speedup/成本差/违反）"
```

---

### Task 8: C6 敏感性 sweep `sensitivity_sweep.py`

**Files:**
- Create: `scripts/sensitivity_sweep.py`
- Test: `tests/test_scripts/test_sensitivity_sweep.py`

**背景**：与 s1_calibration_grid 无关（那是性能标定）。单变量扰动：煤价/气价/碳价/需求/折现率。场景 virtual-medium（控制变量）+ xian-54-001 各一份。输出 Tornado 数据。

- [ ] **Step 1: 写失败测试**

```python
# tests/test_scripts/test_sensitivity_sweep.py
"""C6 敏感性 sweep——扰动定义与 Tornado 数据。"""
from __future__ import annotations

from scripts.sensitivity_sweep import perturbation_grid, tornado_rows


def test_perturbation_grid_known_params() -> None:
    grid = perturbation_grid()
    assert set(grid) >= {"coal_price", "gas_price", "carbon_price", "demand", "discount_rate"}
    # 碳价列表含 0 与 500
    assert 0 in grid["carbon_price"] and 500 in grid["carbon_price"]


def test_tornado_rows_sorted_by_impact() -> None:
    base = {"lcoh": 250.0}
    results = {
        "coal_price": [240.0, 260.0],   # 影响 ±10
        "gas_price": [245.0, 255.0],    # 影响 ±5
    }
    rows = tornado_rows(base_lcoh=base["lcoh"], results=results)
    assert rows[0]["param"] == "coal_price"  # 影响最大者排第一
    assert rows[0]["impact"] == pytest.approx(10.0 / 250.0 * 100.0)
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_scripts/test_sensitivity_sweep.py -v`
Expected: FAIL — ModuleNotFoundError

- [ ] **Step 3: 实现**

```python
# scripts/sensitivity_sweep.py
"""C6 — 经济参数/需求单变量敏感性 sweep（Tornado 数据）。

扰动: 煤价 ±30% / 气价 ±30% / 碳价 0-500 / 需求 ±10~20% / 折现率 3-10%。

用法::

    uv run python scripts/sensitivity_sweep.py --scenario virtual-medium-001
    uv run python scripts/sensitivity_sweep.py --scenario xian-54-001 --skip-demand  # 大城略需求（耗时）

输出: ``data/derived/sensitivity_tornado.json``
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def perturbation_grid() -> dict[str, list[float]]:
    """单变量扰动网格（每参数独立，互不叠加）。"""
    return {
        "coal_price": [0.7, 1.0, 1.3],        # 相对倍数
        "gas_price": [0.7, 1.0, 1.3],
        "carbon_price": [0.0, 60.0, 100.0, 300.0, 500.0],  # 元/tCO2
        "demand": [0.9, 1.0, 1.1, 1.2],       # 相对倍数
        "discount_rate": [0.03, 0.05, 0.08, 0.10],
    }


def tornado_rows(base_lcoh: float, results: dict[str, list[float]]) -> list[dict]:
    """Tornado 行：每参数影响幅度（相对基线的 %），按影响降序。"""
    rows = []
    for param, values in results.items():
        lo, hi = min(values), max(values)
        impact = (hi - lo) / base_lcoh * 100.0
        rows.append({"param": param, "low": lo, "high": hi, "base": base_lcoh, "impact": impact})
    return sorted(rows, key=lambda r: r["impact"], reverse=True)


def run_one(scenario_id: str, param: str, value: float) -> float:
    """单扰动求解：改场景参数 → 投资 LP → 返回 LCOH。

    实现要点：
    1. 深拷贝 scenario.json → 修改 economic 段对应参数（煤/气价在 economic 或
       technologies 段——实现时按场景 JSON 实际字段定位）
    2. 碳价：economic.carbon_price；需求：demand 系数整体缩放；
       折现率：economic.discount_rate
    3. build_investment_model + solve → objective → LCOH = objective/年供热量
    """
    raise NotImplementedError("实现时按场景 JSON 字段定位并求解")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", default="virtual-medium-001")
    args = parser.parse_args()
    grid = perturbation_grid()
    results: dict[str, list[float]] = {}
    base = run_one(args.scenario, "base", 1.0)
    for param, values in grid.items():
        results[param] = [run_one(args.scenario, param, v) for v in values]
    rows = tornado_rows(base_lcoh=base, results=results)
    out = {"scenario": args.scenario, "base_lcoh": base, "rows": rows}
    path = _PROJECT_ROOT / "data" / "derived" / "sensitivity_tornado.json"
    path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"base LCOH={base:.2f}  top impact: {rows[0]['param']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: 运行测试通过**

Run: `uv run pytest tests/test_scripts/test_sensitivity_sweep.py -v`
Expected: PASS

- [ ] **Step 5: 冒烟**

```bash
uv run python scripts/sensitivity_sweep.py --scenario virtual-medium-001
```

Expected: `data/derived/sensitivity_tornado.json` 生成；rows 按 impact 降序；碳价通常影响最大（验证叙事预期）。xian-54-001 全量走 SLURM（54-zone 投资 LP ≥4174s × 16 组合——每组合独立 job 并行）

- [ ] **Step 6: 提交**

```bash
git add scripts/sensitivity_sweep.py tests/test_scripts/test_sensitivity_sweep.py
git commit -m "feat(scripts): C6 敏感性 sweep——煤/气/碳价/需求/折现率 Tornado"
```

---

### Task 9: S2 出图管线扩展（8 幅新图）

**Files:**
- Modify: `scripts/make_deliverable_figures.py`（追加 8 个 `fig_*` 函数 + main 注册）
- Test: `tests/test_scripts/test_deliverable_figures.py`（新建）

**背景**：现有 616 行/7 图模式 `fig_xxx() -> Path` + `--only` 过滤。S2 追加 8 图，输出统一 `docs/deliverables/figures/`（**沿用现有路径，不改路径约定**——审查建议"定保留/迁移"，决定：旧 7 图保留，新图追加）。

- [ ] **Step 1: 写失败测试**

```python
# tests/test_scripts/test_deliverable_figures.py
"""S2 出图管线——图函数契约与数据列存在性。"""
from __future__ import annotations

from pathlib import Path

import pytest

from scripts.make_deliverable_figures import FIGURE_REGISTRY, load_operation_result


def test_registry_contains_new_figures() -> None:
    names = set(FIGURE_REGISTRY)
    assert {"fig_cold_snap", "fig_typical_days", "fig_load_duration",
            "fig_capacity_compare", "fig_soc_comfort", "fig_sankey",
            "fig_stress_heatmap", "fig_pareto_mac"} <= names


def test_load_operation_result_columns() -> None:
    """operation 结果 JSON 至少含 time/热源出力列——出图数据契约。"""
    result = load_operation_result("xian-54-001")  # 缺文件时 pytest.skip
    assert "time" in result
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_scripts/test_deliverable_figures.py -v`
Expected: FAIL — AttributeError（无 FIGURE_REGISTRY）

- [ ] **Step 3: 实现（每图一个纯函数，沿用现有风格）**

```python
# scripts/make_deliverable_figures.py 追加（imports 处加 pandas 或继续 json 路径式）

FIGURE_REGISTRY: dict[str, object] = {}  # main() 按注册表 --only 过滤


def load_operation_result(scenario_id: str) -> dict:
    """读取 data/derived/<scenario>/operation 结果 JSON（缺文件抛 FileNotFoundError）。"""
    p = _PROJECT_ROOT / "data" / "derived" / scenario_id / "operation_result.json"
    if not p.exists():
        raise FileNotFoundError(f"缺少运行结果: {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def fig_cold_snap() -> Path:
    """全季最冷连续 72h：热源出力堆叠 + SOC + 室温线（18/22°C 边界）。"""
    # 实现要点：从 operation 结果定位 T_ambient 最低点 → 取该点起 72h 窗口 →
    # 堆叠面积（热源出力）+ 双线（SOC 右轴）+ 室温散点（标边界）
    raise NotImplementedError


def fig_typical_days() -> Path:
    """k-medoids medoid 日 24h 堆叠 + 峰谷电价背景（3–4 张并排）。"""
    raise NotImplementedError


def fig_load_duration() -> Path:
    """逐时负荷降序 8760h + 峰值容量/基荷/储热削峰标注。"""
    raise NotImplementedError


def fig_capacity_compare() -> Path:
    """三场景容量配置对比柱状图（分色堆叠 + 总装机标注）。"""
    raise NotImplementedError


def fig_soc_comfort() -> Path:
    """SOC 全季时序 + 舒适度分布直方图（[18,22]°C 带）。"""
    raise NotImplementedError


def fig_sankey() -> Path:
    """年聚合能流 Sankey（8 源 → 管网 → 区 → 建筑 + 储热循环）。"""
    raise NotImplementedError


def fig_stress_heatmap() -> Path:
    """源-荷匹配热力图：zone × timeslot，色阶=边际供热成本（dual value）。"""
    raise NotImplementedError


def fig_pareto_mac() -> Path:
    """Pareto 前沿 + 膝点 + MAC 曲线（20 ε 点，影子价格）。"""
    raise NotImplementedError
```

> **实现注意**：每图函数体参照现有 `fig_s9_pareto`（124 行起的完整示例）——数据加载 → 绘图 → `_fig_source_note` → savefig → 返回 Path。`FIGURE_REGISTRY` 在 main() 中注册映射（`--only` 过滤沿用现有机制）。图数据来源以实验实际产物为准（Task 1–8 的 JSON 输出 + 现有 operation/investment 结果）；数据未生成时函数抛 FileNotFoundError（测试 skip 处理）。

- [ ] **Step 4: 运行测试通过**

Run: `uv run pytest tests/test_scripts/test_deliverable_figures.py -v`
Expected: PASS（数据缺失时 skip）

- [ ] **Step 5: 冒烟（数据齐备的图先出）**

```bash
uv run python scripts/make_deliverable_figures.py --only fig_pareto_mac
ls -la docs/deliverables/figures/ | tail -10
```

Expected: 新图 PNG 生成且非空（`file docs/deliverables/figures/fig_pareto_mac.png` 显示 PNG image data）；全部 8 图待实验数据齐备后统一跑 `make_deliverable_figures.py`

- [ ] **Step 6: 提交**

```bash
git add scripts/make_deliverable_figures.py tests/test_scripts/test_deliverable_figures.py
git commit -m "feat(scripts): S2 出图管线扩展——极寒日/典型日/负荷持续/容量对比/SOC/Sankey/热力图/Pareto+MAC"
```

---

### Task 10: 版本 + 文档收尾

**Files:**
- Modify: `pyproject.toml`（version 0.1.45 → 0.1.46）

- [ ] **Step 1: bump 版本**

```bash
sed -i 's/^version = "0.1.45"/version = "0.1.46"/' pyproject.toml
grep '^version' pyproject.toml
```

Expected: `version = "0.1.46"`

- [ ] **Step 2: lint + type check + 全量测试**

```bash
uv run ruff check scripts/ tests/test_scripts/ 2>&1 | tail -5
uv run mypy --strict scripts/ 2>&1 | tail -5   # scripts/ 已降级宽松，预期无阻塞错误
uv run pytest tests/test_scripts/ -v 2>&1 | tail -8
```

Expected: ruff 无 error；mypy 无阻塞；test_scripts 全绿（skip 项注明原因）

- [ ] **Step 3: 提交**

```bash
git add pyproject.toml
git commit -m "chore(release): 0.1.46——实验源码管线（S1 场景/S2 出图/C1-C6 对比脚本）"
```

---

## 自检清单（self-review 对照）

| spec 要求 | 对应 Task |
|---|---|
| S1a 济南 forge（compose 已就绪） | Task 1 |
| S1a 成都 greenfield compose（SLURM） | Task 2（含回退路径） |
| S1b 虚拟生成器（medium/sweep/loop，控制变量） | Task 3 |
| S2 出图 8 幅（沿用 fig_* 模式 + 路径保留） | Task 9 |
| C1 五维 Benchmark（virtual 两档） | Task 4 |
| C2 尺度律重写（N\*、双对数斜率、MILP 超时记不可行） | Task 5 |
| C3 聚类对比（K 肘部 + 精度损失） | Task 6 |
| C5 MPC 对比（wuhan-001 真实，NN 域匹配） | Task 7 |
| C6 敏感性（虚拟 + xian 双轨） | Task 8 |
| C7 相变 L\*/δ\* | **不在本 plan**（可选低优先，用户确认后再拆） |
| C4 ε-约束 vs NSGA-II | **不做**（spec §2 决策） |
| 验证：TDD + ruff + mypy + 不新增依赖 + SLURM | 每 Task Step 4/5 + Task 10 |
| 版本 bump | Task 10 |

## 类型一致性

- 所有脚本统一 `if str(_PROJECT_ROOT) not in sys.path: sys.path.insert(0, ...)` 引导（沿用 peak_design_baseline.py 模式）。
- 测试文件统一放 `tests/test_scripts/`（脚本级测试惯例），`test_peak_design_baseline.py` 在 tests/ 根（既有，不动）。
- JSON 产物统一落 `data/derived/*.json`（与 peak_design_comparison.json / b2_incremental_verify.json 同路径）。
- 图输出统一 `docs/deliverables/figures/`（沿用现有，不引入 reports/figures/ 新路径——审查建议采纳：旧图保留、新图追加）。
