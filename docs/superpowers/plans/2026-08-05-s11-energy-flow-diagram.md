# S11 系统能流图 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 能流数据契约 + flows 构造层 + 页面接入（S11 spec v2——构建型，非确认型）。

**Architecture:** 权威规格 docs/superpowers/specs/2026-08-05-s11-energy-flow-diagram-spec.md（v2）。依赖：S1 结果结构（q±/x_out/x_chg/x_dis）。实证：SankeyChart.tsx 是通用渲染器（ComparePanel 中为归因用途，非系统能流图）；**能流数据契约不存在**。

**Tech Stack:** Python（analysis/ 聚合纯函数 + API schema）/ TypeScript（frontend）/ pytest / tsc / jest

---

### Task 1: 能流数据契约（后端）

**Files:** Create: `thermanexus/analysis/energy_flow.py`（纯函数：供热季总能量聚合——按源类型/管段/储/需求 + 损失（管损/泵耗/换热站损））；Modify: `thermanexus/api/schemas.py`（energy_flow 响应段）；Modify: `frontend/types/scenario.ts`（同步）；Test: `tests/test_analysis/test_energy_flow.py`

- [ ] **Step 1: Write failing test**

```python
def test_energy_flow_aggregation_conserves():
    # 供热季总能量：Σ源出力 = Σ需求 + Σ管损 + Σ泵耗 + Σ换热站损 + Σ储净变化
    # （S1 结果字段聚合——守恒断言钉死）
    ...

def test_energy_flow_sections():
    # 分段：源（按类型）/一级网（按管段）/需求（按 zone）/储（充放净）/损失（三类）
    ...
```

- [ ] **Step 2: Run to verify failure**
- [ ] **Step 3: Implement** — analysis 聚合 + schema + types
- [ ] **Step 4: Run to verify pass** — pytest + tsc
- [ ] **Step 5: Commit** — `feat(analysis,api): energy flow aggregation contract (S11 T1)`

---

### Task 2: frontend flows 构造 + 页面接入

**Files:** Modify: `frontend/lib/`（或 charts 层：flows 构造——源→一级网→zone→需求/储，含损失边）；Modify: `frontend/pages/`（结果页独立能流图模块，非 ComparePanel 内嵌）；Modify: `frontend/components/charts/SankeyChart.tsx`（如需适配）；Test: frontend 组件测试

- [ ] **Step 1: Write failing test** — flows 构造（守恒边集 + 损失边存在 + 无孤立节点）
- [ ] **Step 2: Run to verify failure**
- [ ] **Step 3: Implement** — flows 构造层 + 页面接入 + 多方案对比（Pareto 端点）
- [ ] **Step 4: Run to verify pass** — tsc + jest + 页面走查
- [ ] **Step 5: Commit** — `feat(frontend): system energy flow diagram page (S11 T2)`

---

### Task 3: 素材

- [ ] **Step 1: 截图素材** — 答辩截图（含成本构成叠加：管径 CAPEX 可视化）
- [ ] **Step 2: Commit** — `docs(demo): energy flow diagram assets (S11 T3)`
