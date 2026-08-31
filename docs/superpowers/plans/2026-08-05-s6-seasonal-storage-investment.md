# S6 跨季节储热投资层 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 投资 LP 储热容量决策（x_new_storage）+ 循环闭合修复 + c_rate 约束（S6 spec v2）。

**Architecture:** 权威规格 docs/superpowers/specs/2026-08-05-s6-seasonal-storage-investment-spec.md（v2）。依赖：**A 批稳定后**（S1 同层改动——S1 完成合并后再启动）。实证：x_soc 共享变量但容量静态 Param（capacity_MWh 500/2000）；C13 无循环闭合（免费午餐漏洞）；c_rate 零命中。

**Tech Stack:** Python / Pyomo / HiGHS / pytest / ruff / mypy --strict

---

### Task 1: 循环闭合修复（前置项，免费午餐漏洞）

**Files:** Modify: `thermanexus/optimization/constraints/_seasonal_storage.py`；Modify: `thermanexus/optimization/CLAUDE.md`（"循环边界"失实表述修正）；Test: `tests/test_constraints/test_seasonal_storage.py`（或现有）

- [ ] **Step 1: Write failing test** — "免费午餐"回归：无闭合时 LP 置满首 SOC 免费放热（期望：实现闭合后不可行/成本显著上升）；闭合语义 = 末典型日末 SOC → 首典型日初 SOC 衰减链接（weight 循环，与 k→k+1 同衰减率）或首 SOC 钉扎（二选一，spec v2 P1-1）

```python
def test_free_lunch_closed_after_cycle_binding(model):
    # 循环闭合后：首典型日初 SOC 有链接 → 不能免费置满（解中 SOC 轨迹有界）
    ...

def test_cyclic_soc_linking_last_to_first(model):
    # 末典型日末 SOC 与首典型日初 SOC 链接存在（衰减率一致）
    ...
```

- [ ] **Step 2: Run to verify failure**（现状无闭合 → 失败暴露免费午餐）
- [ ] **Step 3: Implement** — C13 补循环闭合（末 k → 首 1 链接）
- [ ] **Step 4: Run to verify pass** — 全绿 + 既有 seasonal_storage 测试回归
- [ ] **Step 5: Commit** — `fix(optimization): close seasonal storage cyclic boundary (free-lunch hole) (S6 T1)`

---

### Task 2: 投资层储热容量决策

**Files:** Modify: `thermanexus/optimization/investment.py`（x_new_storage 变量 + CAPEX 目标 + 约束）；Modify: `thermanexus/optimization/objectives.py`（储热 CAPEX：`capex_CNY_per_kWh × 1000 × _crf(discount_rate, lifetime_years)`——spec v2 P2-1 换算钉死）；Modify: `thermanexus/optimization/constraints/_storage.py`（c_rate 功率约束：`x_charge/x_discharge ≤ c_rate(s) × x_new_storage`——P2-3；storage_params 无 c_rate 字段则加字段）；Test: `tests/test_optimization/test_storage_investment.py`（新）

- [ ] **Step 1: Write failing test**

```python
def test_storage_capacity_variable_in_investment(model):
    # 投资 LP 含 x_new_storage 变量、CAPEX 项（单位换算钉死：CNY/kWh→MWh ×1000）
    ...

def test_soc_bounded_by_capacity(model):
    # x_soc[t,s,z] ≤ x_new_storage(s,z)
    ...

def test_crate_limits_charge_discharge(model):
    # c_rate 约束存在（pit≈0.1 量级）——一小时内不能放空整池
    ...

def test_capacity_upper_bound_from_catalogue(model):
    # x_new_storage ≤ max_storage_capacity（catalogue capacity_MWh，场景覆盖参数化——
    # 2000 MWh 上限对跨季叙事可能绑死，记录实际上限与敏感性）
    ...
```

- [ ] **Step 2: Run to verify failure**
- [ ] **Step 3: Implement** — 变量/目标/约束按 spec v2 §3.1
- [ ] **Step 4: Run to verify pass** — 全绿 + investment 既有测试回归
- [ ] **Step 5: Commit** — `feat(optimization): seasonal storage capacity decision in investment LP (S6 T2)`

---

### Task 3: 场景验证与 Pareto 对比

- [ ] **Step 1: xian 验证** — 投资 LP 产出有限储热容量解；运行 LP SOC 轨迹量化判据（spec v2 P2-4：触底/触顶占比 ≤5%、日间循环有界、首末典型日 SOC 偏差 ≤10%）
- [ ] **Step 2: Pareto 对比** — 有/无跨季储热的成本-排放前沿（工业余热/低谷电充储、高峰放叙事量化）
- [ ] **Step 3: 报告** — docs/demo/ 储热价值段
- [ ] **Step 4: 全量回归** + Commit — `docs(demo): seasonal storage value Pareto comparison (S6 T3)`
