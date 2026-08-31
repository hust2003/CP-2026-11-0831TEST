# S8 南方新建场景 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 三场景叙事确认 + 间歇性适配核查（S8 spec v2——确认型，无大改动）。

**Architecture:** 权威规格 docs/superpowers/specs/2026-08-05-s8-southern-scenario-spec.md（v2）。依赖：S2 场景重生成后。实证：wuhan-001（13 zone）/chengdu-001（20 zone）已是"南方新建场景"。

**Tech Stack:** Python（只读分析 + 文档）/ pytest

---

### Task 1: 三场景叙事对照

- [ ] **Step 1: 对照表** — 改造（xian-001）/清洁替代（virtual-small-001）/新建（wuhan-001、chengdu-001）：场景选择、核心问题、模型对应能力、结果亮点
- [ ] **Step 2: 报告** — docs/demo/ 三场景对照段（答辩材料）
- [ ] **Step 3: Commit** — `docs(demo): three-scenario coverage matrix (S8 T1)`

---

### Task 2: 间歇性适配核查

- [ ] **Step 1: 核查 a — 强间歇性** — 武汉/成都采暖度日、demand 逐时分布；典型日聚类在该气候区代表性（**成都/武汉气候代表性由 S8 附录自行论证**，spec v2 P2 归属钉死——不依赖 S4）；K 选择建议
- [ ] **Step 2: 核查 b — 高舒适度** — ComfortConfig 参数在新建场景适用性（辐射 vs 对流末端）
- [ ] **Step 3: 核查 c — 按需响应** — /mpc 闭环在低负荷强间歇下的调度质量（跑一次 /validate 或 /mpc 观测）
- [ ] **Step 4: 结论记录** — 核查结论 + 需建模改进项（小改入本 spec 或显式 backlog）
- [ ] **Step 5: Commit** — `docs(demo): southern scenario intermittency adaptation review (S8 T2)`
