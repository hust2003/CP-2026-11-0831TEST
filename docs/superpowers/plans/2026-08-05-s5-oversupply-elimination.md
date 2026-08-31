# S5 过供热消除 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 室内温度校验指标 + /validate 校验闭环 + warm-up 修复验证（S5 spec v2）。

**Architecture:** 权威规格 docs/superpowers/specs/2026-08-05-s5-oversupply-elimination-spec.md（v2）。依赖无（独立可并行）。实证：`_H_INDOOR` 已统一 8.0；warm-up 根因修复已入库（cb2f30e/63b9c1c）——任务为验证与标定。

**Tech Stack:** Python / thermasim / FastAPI / pytest / ruff / mypy --strict

---

### Task 1: 过供热/欠供热指标模块

**Files:** Create: `thermanexus/analysis/oversupply.py`（纯函数——analysis 规则：data in numbers out，零 Pyomo）；Test: `tests/test_analysis/test_oversupply.py`

- [ ] **Step 1: Write failing test**

```python
def test_oversupply_hours_count():
    # T_indoor=[20,25,23,19,26,17]（T_upper=24, T_lower=18）
    # → oversupply=2（25,26）、undersupply=1（17）
    ...

def test_weighted_duration_and_max_deviation():
    # 纯小时数加权（v2 钉死默认）+ 最大偏差
    ...

def test_zone_summary_json():
    # per-zone 指标 + 汇总 JSON 结构（答辩图表数据源）
    ...
```

- [ ] **Step 2: Run to verify failure**
- [ ] **Step 3: Implement** — `oversupply_hours(z)`/`undersupply_hours(z)`（T_upper=24/T_lower=18 参数化——**校验带与 LP 舒适约束 C7 [18,22] 是两套语义**，docstring 注明）+ 供热季加权时长（纯小时数）+ 最大偏差 + zone 汇总 JSON
- [ ] **Step 4: Run to verify pass**
- [ ] **Step 5: Commit** — `feat(analysis): oversupply/undersupply metrics pure functions (S5 T1)`

---

### Task 2: /validate 校验闭环

**Files:** Modify: `thermanexus/api/routes/validate.py`（结果增校验段）；Modify: `thermanexus/api/schemas.py`；Modify: `frontend/types/scenario.ts` + 结果面板（前端展示）；Test: `tests/test_api/test_validate.py` 扩展

- [ ] **Step 1: Write failing test** — 响应含校验段（目标区间命中率、超限时长、最大偏差、per-zone 定位）
- [ ] **Step 2: Run to verify failure**
- [ ] **Step 3: Implement** — 闭环结果接 T1 指标；超限占比 > 10%（v2 默认阈值）→ 报告定位（哪 zone 何时段），不自动改调度（设计决策）
- [ ] **Step 4: Run to verify pass** — pytest + `cd frontend && npx tsc --noEmit` + jest
- [ ] **Step 5: Commit** — `feat(api): validate response with oversupply check section (S5 T2)`

---

### Task 3: warm-up 修复验证与标定测试

**Files:** Modify: `thermasim/simulation/engine.py`（验证既有修复路径）；Test: `tests/test_thermasim/test_engine_warmup.py`（新）

- [ ] **Step 1: Write failing test** — warm-up 72h 自由运行后初始室温进入 15-30°C 合理带（修复 cb2f30e 后应已过——先验证）；无供热节点无幻影 75°C 注入（engine.py:480-493 路径回归）
- [ ] **Step 2: Run to verify failure/skip**
- [ ] **Step 3: 标定** — 若合理带断言失败：按 spec v2 §3.3 调参（**不改初值**——初值 T_indoor_setpoint ≈20°C 正确；问题域在 warm-up 期供温注入）
- [ ] **Step 4: Run to verify pass**
- [ ] **Step 5: Commit** — `test(thermasim): warm-up thermal balance calibration regression (S5 T3)`

---

### Task 4: 实测报告

- [ ] **Step 1: /validate 实测** — 真实数据跑指标（8/4 基线 27.5-29.4°C 对照，报告修复后新值）；目标：|T−T_set|≤3°C 占比 ≥90% 或如实报告偏差
- [ ] **Step 2: 报告** — docs/demo/ 过供热指标段（答辩图表素材）
- [ ] **Step 3: Commit** — `docs(demo): oversupply elimination measurement report (S5 T4)`
