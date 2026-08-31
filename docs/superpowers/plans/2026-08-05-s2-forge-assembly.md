# S2 forge 装配 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 造价单源化接入 forge + `PipeDef.delta_p_pa` 回填 + 4 城场景重生成（S2 spec v2）。

**Architecture:** 权威规格 docs/superpowers/specs/2026-08-05-s2-forge-assembly-spec.md（v2）。依赖 S1（contracts/pipe_physics.py 已建，S1 T1 ✅）。**S1 未完全收口前 T3 可延迟**（重生成依赖 S1 验收路径可跑）。

**Tech Stack:** Python / geopandas（场景 JSON）/ pytest / ruff / mypy --strict

---

### Task 1: forge 引用单源化收敛

**Files:** Modify: `thermanexus/forge/pipe_diameter.py`、`thermanexus/forge/pipe_cost.py`；Test: `tests/test_forge/test_pipe_diameter.py`、`tests/test_forge/test_pipe_cost.py`

- [ ] **Step 1: Write failing test** — 断言 forge 公式与 `contracts.pipe_physics` 输出一致（共享原语级：对每个 DN 断言语义函数输出相等）

```python
# tests/test_forge/test_single_source_consistency.py
import pytest
from contracts import pipe_physics as pp
from thermanexus.forge import pipe_diameter as pd

@pytest.mark.parametrize("dn", pp.DN_MM)
def test_dn_tables_aligned(dn):
    assert dn in pd.CHINESE_DN_MM  # 18 档合并后 forge 引用 pp.DN_MM

def test_cost_formula_same_source():
    # forge/pipe_cost.py 与 pp.pipe_cost_cny_per_m 对同 DN 输出相等
    ...
```

- [ ] **Step 2: Run to verify failure** — FAIL（forge 独立定义）
- [ ] **Step 3: Implement** — forge/pipe_diameter.py 的常量/公式改为 `from contracts.pipe_physics import ...`（保持 forge 公共 API 与 docstring；`size_pipe_diameter_mm` 内部逻辑不变仅常量来源切换）；pipe_cost.py 的 600/2.0 常量改引 pp；`pipe_sizing.py` 的 _CHINESE_DN_TABLE（200-1200）**保持分离**并加注释（枚举域 ≠ 设计域，S2 spec v2 §3.1 决策）
- [ ] **Step 4: Run to verify pass** — 上述测试 + `uv run pytest tests/test_forge/ --no-cov -q --no-header` 全绿
- [ ] **Step 5: Commit** — `refactor(forge): converge pipe formulas onto contracts.pipe_physics single source (S2 T1)`

---

### Task 2: PipeDef.delta_p_pa 字段与回填

**Files:** Modify: `contracts/scenario.py`（PipeDef 加 `delta_p_pa: float | None = None`）；Modify: `thermanexus/forge/scenario_builder.py`（重生成时按初始管径算 ΔP=R·L 回填）；Modify: `thermanexus/optimization/`（运行 LP 泵耗 ΔP 来源：投资解回填优先，场景字段次之，初始管径回退）；Test: `tests/test_scenario_builder.py` + `tests/test_optimization/test_pump_cost.py`（ΔP 回退链）

- [ ] **Step 1: Write failing test** — 字段存在、旧 JSON 无字段可解析（extra="ignore"）、回退链三态
- [ ] **Step 2: Run to verify failure**
- [ ] **Step 3: Implement** — PipeDef 字段 + scenario_builder 回填（ΔP = specific_friction × L，峰值流量口径用 forge 初始管径的容量流量——S2 spec v2 §3.2 公式链）+ 运行 LP 读取链
- [ ] **Step 4: Run to verify pass** — 相关测试 + `cd frontend && npx tsc --noEmit`（types/scenario.ts 同步 deltaP）
- [ ] **Step 5: Commit** — `feat(contracts,forge): PipeDef.delta_p_pa design pressure drop field with fallback chain (S2 T2)`

---

### Task 3: 场景重生成 + 校验

**Files:** Modify: `data/derived/*/scenario.json`（gitignored 磁盘数据，4 城 + virtual-small）；Modify: `data/derived/README.md`（维护记录 + DN 表重放）；Verify: 重生成后 `ScenarioModel.model_validate` + LP 可跑（S1 验收联动）

- [ ] **Step 1: 重生成** — forge 管线重跑 4 城 + virtual-small（S3 新分区完成后做；S3 延期则现状分区先做一次，S3 后二次重生成——每次重生成回填 delta_p_pa）
- [ ] **Step 2: 校验** — model_validate 通过 + 管径非清一色 300（backlog #4 产物保持）+ LP 可行
- [ ] **Step 3: README 更新** — 维护记录（重生成日期/管径表/delta_p_pa 说明）
- [ ] **Step 4: Commit** — `chore(data): regenerate city scenarios with delta_p_pa (S2 T3)`

---

### Task 4: 验收

- [ ] **Step 1: 全量回归** — `uv run pytest -q --no-header`（cov≥80）+ ruff + mypy --strict + tsc
- [ ] **Step 2: Commit** — `docs(data): S2 acceptance record`（或并入 T3）
