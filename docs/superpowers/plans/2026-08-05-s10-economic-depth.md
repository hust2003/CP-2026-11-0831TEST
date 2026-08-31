# S10 经济性深度分析 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 财务指标（回收期/IRR/NPV）+ 敏感性 + 改造增量口径（S10 spec v2）。

**Architecture:** 权威规格 docs/superpowers/specs/2026-08-05-s10-economic-depth-spec.md（v2）。依赖：S1 的 OptimizeResult 单列字段（pipe_capex_CNY/pump_cost_CNY）。实证：`analysis/economics.py`（LCOH/CostBreakdown）与 `analysis/sensitivity.py`（parametric_sweep）**已存在**——扩展复用非新建；`xian-legacy-001` 可作 do-nothing 基线。

**Tech Stack:** Python（analysis/ 纯函数）/ numpy-financial 或自实现 IRR / pytest / ruff / mypy --strict

---

### Task 1: 现金流数据源契约

**Files:** Modify: `thermanexus/optimization/solver.py`（SolveResult 增未年化 CAPEX 字段：源/储热/管径——S1 T5 已加管径单列，此处补源/储热未年化 + 分年 OPEX 或 CRF 因子反算）；Test: 字段存在性 + 反算一致性

- [ ] **Step 1: Write failing test** — SolveResult 有未年化 CAPEX 总和 + CRF 因子（可反算年化）
- [ ] **Step 2: Run to verify failure**
- [ ] **Step 3: Implement** — 求解后未年化 CAPEX 提取（源 x_new × capex × 1000 未年化 + 管径表值未年化 + 储热）+ 分年 OPEX 结构（或 CRF 反算路径）
- [ ] **Step 4: Run to verify pass**
- [ ] **Step 5: Commit** — `feat(optimization): unannualized CAPEX and OPEX stream fields for finance (S10 T1)`

---

### Task 2: 财务指标纯函数

**Files:** Modify: `thermanexus/analysis/economics.py`（扩展：静态/动态回收期、IRR、NPV）；Test: `tests/test_analysis/test_economics.py`（手工数值验证）

- [ ] **Step 1: Write failing test**

```python
def test_simple_payback_and_irr():
    # 已知现金流（如 -100, 30, 40, 50, 60）：静态回收期 3、IRR 手工可算值
    # → payback_period(cashflows) == 3；irr(cashflows) ≈ 期望值
    ...

def test_dynamic_payback_with_discount():
    # 折现后回收期 > 静态（discount_rate 来自场景 EconomicParams）
    ...

def test_incremental_vs_do_nothing():
    # 改造场景（xian）：增量现金流 = 改造方案 − do-nothing（xian-legacy-001 基线）
    # 新建场景（武汉/成都）：全量 NPV 口径——两口径分函数
    ...
```

- [ ] **Step 2: Run to verify failure**
- [ ] **Step 3: Implement** — 扩展 economics.py（复用电网 IRR 实现或自实现牛顿迭代）；多年期外推假设声明（30 年重复 + 残值 0 + 场景折现率——spec v2 P2）
- [ ] **Step 4: Run to verify pass**
- [ ] **Step 5: Commit** — `feat(analysis): payback/IRR/NPV with incremental and full-NPV calibers (S10 T2)`

---

### Task 3: 敏感性 + 展示

- [ ] **Step 1: 敏感性** — 复用 `analysis/sensitivity.py::parametric_sweep`（燃料价/电价/折现率 ±20%）
- [ ] **Step 2: API + 前端** — /analysis 扩展或方案详情 → 经济性面板（ComparePanel/报告表格）
- [ ] **Step 3: 报告** — docs/demo/ 经济性段（回收期/IRR/敏感性表——评分 3"投资回报 + 敏感性分析"）
- [ ] **Step 4: 全量回归** + Commit — `docs(demo): financial depth report with sensitivity table (S10 T3)`
