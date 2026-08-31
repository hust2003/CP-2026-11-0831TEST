# 管径定径全季峰值流量兜底设计——峰值日辅助 LP + w_p 下限重解（I-1 治本）

> 前置：I-1 两阶段前提（全时序 op 峰值 ≤ 投资典型日峰值）在 54-zone 新世界被违反——
> k-medoids 典型日**设计上不含极端日**（pipeline.py:529-531 明注），典型日流量峰值
> 仅为全季峰值的 84-87%（K5 0.843 / K12 0.865，13-zone 与 54-zone 同模式）——
> 源容量侧有 C1b 全季峰值兜底，**管径定径却只吃典型日流量** → 投资定径管容不足
> → op 全季 vel_cap 硬 infeasible（job 3730：诊断"管网输送能力约束"；"碳排上限"
> 为 slack 键 carbon_capture 子串误报，op 模型无排放上限约束）。
> 本设计 = C 方案（用户决策）：管径定径注入全季峰值流量下限，I-1 前提按构造成立。

## 1. 背景与缺口

- **缺口**：投资 LP 的 `w_p`（峰值定径驱动变量，`_pipe_flow.py`）只由典型日流量绑定；
  全季峰值日（day 82，83,309 MW）流量远超典型日（70,242 MW，漏 18.6%）→
  定径管容不足 → op 全季 vel_cap infeasible。
- **先例**：C1b `_peak_demand.py` 已对**源容量**做全季峰值兜底
  （`Σ x_cap ≥ peak_demand_mw × margin`，peak_demand_mw 全季逐区峰值注入）——
  本设计是其对**管径**的镜像。
- **范围**（用户决策）：P_new 定径注入下限；P_old 只校验不改（既有管不可升级）。

## 2. 设计

### 2.1 机制与数据流

```
投资求解流程（新增两段，替换现单次求解）：
① 典型日投资 LP（现状）→ capacities + w_p^td + 初定径
② 峰值日辅助 LP：全季 max 总需求所在日（24h）ModelInput，容量 fix 自 ①
   → 逐管 q⁺+q⁻ 峰值 → w_p^peak[p]
③ 重解投资 LP：w_p[p] ≥ max(w_p^td[p], w_p^peak[p]) → 新定径
   （管径只影响成本 + vel_cap，不影响容量/调度 → 一次重解收敛，无迭代）
④ P_old 峰值日校验（只校验不改）：w_p^peak 对照既有管固定容量，超限报告
```

- 峰值日定义：全季 max 总需求所在 24h（与 C1b 的 peak_demand 同源逻辑）。
- w_p 下限注入：新约束工厂 `peak_flow_floor`（注册进 INVESTMENT_CONSTRAINTS，
  与 peak_demand 同模式）：`w_p[p] ≥ peak_flow_param[p]`。
  **组件名避开 `pipe_peak_flow`**——该名已被 `_pipe_flow.py:141` 占用。
- 管径进投资 LP 目标（管 CAPEX）→ 投资 objective 随下限变化，所有报数字调用点
  必须同口径。

### 2.1b 峰值日辅助 LP 的构型（审查修正——正确性关键点）

- **约束集**：op 语义**剔除 vel_cap/pipe_flow**（或按投资语义 P_new DN1600 巨容）——
  否则辅助 LP 会在原 op 失败的那一天同样 infeasible（vel_cap 正是被定径的对象），
  流都提不出来。其余 op 约束保留（C2 平衡、C7 舒适、C17 legacy 门控、ramp 等）。
- **储能排除**：24h 窗口自由初值 SOC 会让辅助 LP 从满储放电顶峰值 → 流量低于
  op 全季受季节约束的峰值小时流量 → **下限非保守（欠定径）**。辅助 LP **不含
  storage_dynamics**（源直接满足峰值日需求——最坏情形源→网流量，保守方向）。
  op 全季可行性门槛作最终认证。
- **目标与求解**：cost 目标（退化下流量确定性）+ simplex；容量 fix 自 ①
  （含 x_new_storage 不用——储能排除）。
- **收敛性**：投资侧 vel_cap 与选定管径无关（P_new 恒 DN1600，_pipe_flow.py:164-170），
  下限不反馈调度；重解 w_p 自绑定；SOS2 定径表按 w_p 一致。一次 `solve()` 收敛
  （其内部定径不动点迭代照旧，solver.py:550 `_solve_pipe_cost_fixed_point` 复用）。

### 2.2 实现位置

- **新 API**（thermanexus/optimization/）：`solve_investment(config, model_input,
  peak_day_model_input=None, ...)` 统一入口——内部三步（典型日求解 → 峰值日
  辅助 LP → w_p 下限重解），返回最终 SolveResult（含定径）。
  `peak_day_model_input=None` → 行为与现状逐位一致（向后兼容，测试/无全季数据路径）。
- **峰值日 ModelInput 装配**：`run_scenario_pipeline` 已算全季峰值——扩展
  PipelineResult 附带峰值日 24h ModelInput（`ModelInput.slice_time(day*24, day*24+24)`）。
- **调用点统一**（都走新入口）：`planning.run_full_optimize_pipeline`（/optimize、
  /validate、derived 物化、MPC 闭环懒求解均经此）、`scripts/b2_legacy_baseline_verify.py`、
  `run_xian54_full_season.py`、`mix_batch.py`、`s9_gate_check.py`。
  直接调 `build_investment_model` 的脚本（b3/b6/zone_count_sweep/compare_zones/
  cop_comparison/peak_design_baseline/lithium_bromide_verify）**保持现状不变**
  （筛选/实验口径，如需下限后续迁移——spec 明示）。

### 2.3 测试

- w_p 下限生效：峰值日流量 > 典型日流量时被绑定（定径增大）；
  峰值日流量 ≤ 典型日时零影响（向后兼容）。
- 峰值日选择正确（max 总需求日）。
- 辅助 LP 提取逐管流量正确（q⁺+q⁻ 峰值）。
- op 可行性回归（13-zone K12 保持 optimal）。

## 3. 验收

1. **主门槛**：54-zone K5 op 全季 **optimal**（原 infeasible → 修复后可行）。
2. **回归**：13-zone K12 op 全季保持 optimal；全量测试 ~2000 通过。
3. **数字重跑**：投资 objective（54-zone 374.78 亿→新；13-zone 481.15 亿→新）、
   IRR（16.91%→新）、S9 组合（35/42→新）——报告注记演进。
4. **性能**：54-zone K5 投资 ≤1000s（660s 基础 +50% 预算）。
5. **P_old 校验报告**：峰值日流量对照既有管固定容量（54-zone 现状 P_old 流速偏低，
   预期无超限）——报告目标：SolveResult 附 `pipe_peak_flow_report` 字段
   （逐管 w_p^peak / 既有管容量 / 超限标记），路由层与诊断透传。

### §3 实测回填（2026-08-11/12，job 3739/3755）

1. **管径兜底主门槛部分达成**：投资 ①+②+③ optimal（374.06 亿，838 s
   ≤1000s 预算，w_p 下限生效、146 管定径、P_old 无超限）；**op 全季仍
   infeasible**（job 3739）——后续诊断（2026-08-11）确诊真正根因为
   **温度分级容量缺口**（非管径）：极端冷日 t_req=82.7°C 禁低温源 →
   可行容量 55,701 < 峰值 83,309 MW。管径兜底与温度分级兜底
   （2026-08-11-peak-temp-capacity-design.md）构成双层治本。
2. **温度分级兜底后主门槛 ✅**（job 3755）：投资 380.42 亿（506 s，
   2 源 coal/gas）、op 全季 **optimal 249.8 亿**（3,855 s，舒适违规 0）。
3. **回归 ✅**：13-zone K12 op 全季 optimal（350.15 亿）；wuhan 全季
   optimal（3.34 亿）；全量测试通过（0.1.44）。
4. **P_old 报告 ✅**：`pipe_peak_flow_report` 已落 SolveResult（54-zone
   无超限，13-zone 亦无超限）；路由层透传待后续（spec 3.5 注记）。

## 4. 风险

- 峰值日辅助 LP 的固定容量下流量 ≠ op 全季实际调度流量（op 可储能放电等）
  ——下限使定径与全季峰值需求一致（构造成立的主保证），op 全季可行性作验收
  门槛实证；若仍有管道级超限，追加该管流量约束迭代（定径不动点扩展，见
  `_solve_pipe_cost_fixed_point` 先例）。
- 全部投资数字变化 → 报告/文档多处更新（注记演进，保留旧口径历史值）。
- 性能：54-zone K5 重解预算 +50%（超时则放宽/优化辅助 LP 规模）。
