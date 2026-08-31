# S4 SLURM 标定实验 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** zone × SOS2 分段数权衡曲线（12 格网格）+ 目标可解释报告（S4 spec v2）。

**Architecture:** 权威规格 docs/superpowers/specs/2026-08-05-s4-slurm-calibration-spec.md（v2）。依赖 S1-3 完成（网格含 S1 实现后的求解器与 S3 的 50/100 zone 分区）。**实施前更新**：S1 实际求解时间/S3 实际分区数写入网格基线。

**Tech Stack:** SLURM sbatch / Python / HiGHS（time_limit=1800s/64GB 预算钉死）/ matplotlib 权衡曲线

---

### Task 1: 实验脚本与网格定义

**Files:** Create: `scripts/s1_calibration_grid.py`（网格定义 + 单格求解入口）、`scripts/s1_calibration.sbatch`（SLURM 提交）

- [ ] **Step 1: 网格定义（12 格）** — xian {13,50,100} × 分段 {3,5,9} + virtual-small {3,5,9}（zone 固定 4）——spec v2 §3.1；S3 未完成时 50/100 格标记跳过
- [ ] **Step 2: 单格输出** — 求解时间（投资/操作/MPC 逐阶段单列）、目标值、成本构成（管径 CAPEX/泵耗单列）、w_p 管径分布、实际管段数 m、Hardy-Cross 验证层红绿（JSON 落盘）
- [ ] **Step 3: sbatch 健康检查** — kickoff `scontrol ping`；失败降级网格（13-zone 先行）；HiGHS time_limit=1800s/内存 64GB（超限记录不重跑）
- [ ] **Step 4: Commit** — `feat(scripts): S4 calibration grid scripts (S4 T1)`

---

### Task 2: 结果汇总与权衡曲线

**Files:** Create: `scripts/s1_calibration_summary.py`；Output: `docs/demo/s4-calibration-report.md` + 曲线图（png）

- [ ] **Step 1: 汇总** — JSON 收集 → 权衡曲线（时间 vs zone 数，每分段一条；目标值粒度敏感度；管径分布一致性）
- [ ] **Step 2: 聚合误差口径** — (a) 需求聚合误差：100-zone 需求聚合到 13-zone 分组对比剖面（复用 forge/diagnostics.py::audit_aggregation_error 先例）；(b) 目标值漂移单列为"粒度敏感度"（非聚合误差）——spec v2 §3.1 口径
- [ ] **Step 3: 可解释报告** — xian 目标值变化（436.4 亿 → 重构后含管网 CAPEX）增量归因（管径 CAPEX/泵耗占比）；推荐配置 (zone, N_seg) 对 + 答辩 Q&A 素材
- [ ] **Step 4: Commit** — `docs(demo): S4 calibration report (S4 T2)`

---

### Task 3: 全网格运行 + 验收

- [ ] **Step 1: 全量 12 格** — SLURM 提交（队列健康检查）；日志齐全
- [ ] **Step 2: 报告收口** — 超预算格记录、推荐配置更新
- [ ] **Step 3: 验收** — 曲线 + 报告在 docs/demo/（非 gitignored 位置）
- [ ] **Step 4: Commit** — 最终报告修订
