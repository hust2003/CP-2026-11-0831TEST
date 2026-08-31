# S12 交付物 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 9/15 提交物齐备（报告 PDF ≤1 万字/PPT/仿真数据表/工程包）+ demo-script 叙事更新（S12 spec v2）。

**Architecture:** 权威规格 docs/superpowers/specs/2026-08-05-s12-deliverables-spec.md（v2）。依赖：A-D 批收口。赛题提交要求：ref/topic/CP-202611…比赛方案.md §五/§八(二)。

**Tech Stack:** Markdown → PDF / PPT / Python 数据表导出

---

### Task 1: 交付物清单与报告大纲

- [ ] **Step 1: 清单表** — 文件名 × 状态 × 负责人（含**报名表**扫描件——赛题 §八(二) 要求同步报送经审核的报名表，spec v2 P2）
- [ ] **Step 2: 报告大纲** — 五章结构（负荷预测模型推导/源荷匹配算法逻辑（q±/w_p/SOS2 表述）/寻优结果分析（三场景+Pareto）/经济性与碳排放评价（S10 财务+S9 组合）/运行调度优化（MPC+thermasim））
- [ ] **Step 3: Commit** — `docs(demo): S12 deliverable checklist and report outline (S12 T1)`

---

### Task 2: 报告撰写（五章）

- [ ] **Step 1-5: 逐章撰写** — ≤1 万字；答辩叙事主线："时间-空间-品质"三维协同（质：㶲梯级 C14/C6；时：逐时+MPC；空：管网决策+分区粒度）
- [ ] **Step 6: Commit** — `docs(report): research report chapters (S12 T2)`

---

### Task 3: PPT + 仿真数据表

- [ ] **Step 1: PPT** — 团队介绍/场景概述（三场景对照 S8）/技术路线图（源网荷储全环节闭环图）
- [ ] **Step 2: 数据表** — 三场景结果表（成本/排放/源组合/管径 CAPEX 单列/室内温度指标 S5）+ 输入输出数据集字段定义说明（工程文件要求）
- [ ] **Step 3: Commit** — `docs(report): PPT deck and simulation data tables (S12 T3)`

---

### Task 4: demo-script 叙事更新 + 演练

- [ ] **Step 1: 叙事更新** — "两阶段红绿自修正" → "LP 一次到位（管径决策）+ Hardy-Cross 仿真验证"；新数字（S4 权衡曲线 + S1 目标值）
- [ ] **Step 2: 演练** — 断网演练、双显示器；工程文件结构核查（uv sync + 一键启动）
- [ ] **Step 3: 打包** — 按赛题命名（"揭榜挂帅+XX学校+题目名称+参赛者"）
- [ ] **Step 4: Commit** — `docs(demo): final narrative update and delivery prep (S12 T4)`
