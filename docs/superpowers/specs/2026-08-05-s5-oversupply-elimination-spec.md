# S5 Spec — 过供热消除：室内温度校验 + 热模型残余问题

> 日期: 2026-08-05 | 总设计: 2026-08-05-network-restructure-design.md 批次 B | 依赖: 无（独立可并行）

## 1. 目标

赛题明文要求"**确保有效消除过供热与欠供热现象**"（评分：动态仿真能力 15 分）。
本 spec 把室内温度从"仿真输出"升级为"校验指标 + 修正闭环"。

## 2. 事实基础（2026-08-05 实证）

- `_H_INDOOR` 3.0 vs 8.0 冲突：**已统一为 8.0**（contracts/sim_spec.py:81、
  thermasim/generation/demand.py:38、simulation/building.py:35 三处一致；无 3.0 残留）
- warm-up：thermasim engine.py:305-320 `warm_up(hours=72)` 已有；engine.py:487 有
  "2026-08-05 标定：零供热 warm-up 残余注入根因之一"注释——并行会话已在处理残余问题
- 8/4 实测：/validate 12h 闭环 2R1C 室内 27.5-29.4°C（过供热真实偏差）；
  8/5 并行记录：warm-up 后初始室温 33.9-54.1°C（thermasim 参数问题）
- /validate 闭环已有：zone_indoor_temps Observation（6ab34d0）

## 3. 规格

### 3.1 过供热/欠供热指标（analysis/ 纯函数，新）

- 定义：`oversupply_hours(z) = |{t: T_indoor(t,z) > T_upper}|`、欠供热同理（T_upper=24°C、
  T_lower=18°C，参数化——v2 注明：此带是**后验校验带**，与 LP 舒适约束 C7（ComfortConfig
  默认 [18,22]°C，contracts/scenario.py:760-762）是两套语义，不混用）；供热季加权时长
  （v2：加权定义钉死 = cluster_weights 口径或纯小时数二选一，默认纯小时数）+ 最大偏差
- 输出：per-zone 指标 JSON + 汇总（答辩图表数据源）

### 3.2 /validate 校验闭环

- 闭环结果增加过供热/欠供热校验段：目标区间命中率、超限时长、最大偏差（响应 schema
  扩展，前端展示）
- 校验失败（超限占比 > 阈值，**v2 默认值 10%**）→ 报告定位信息（哪 zone 何时段），
  不自动改调度（设计决策）

### 3.3 热模型残余问题（v2：根因修复已入库，任务更新为验证）

- **实证更新**：根因修复已提交入库——engine.py:480-493 无供热节点 supply 温度回落
  actual return temp 而非设计 75°C 幻影注入（cb2f30e + 63b9c1c）。§3.3 任务从"追查根因"
  改为**验证既有修复 + 标定测试**（warm-up 后室温进入 15-30°C 合理带，回归钉死）
- 初值澄清（v2）：初值为 `arch.T_indoor_setpoint`（building.py:135/140，约 20°C，非
  "默认高温"）；33.9-54.1°C 来自 warm-up 自由运行期幻影 75°C 供温注入（engine.py:487
  注释所指）——修复路径（回落 actual return temp）正确，**不要改初值**
- 验证叙事：过供热在真实物理下不可完全消除（供热系统惯性 + 简化模型）——修复目标是
  **收敛到工程合理带**（如 |T−T_set| ≤ 3°C 内占比 ≥ 90%），指标如实报告偏差

## 4. 验收标准

1. 过供热/欠供热指标模块产出（单测 + 真实 /validate 数据）
2. /validate 响应含校验段，前端展示
3. warm-up 残余修复：初始室温进入合理带（标定测试绿）
4. 目标：2R1C 闭环室温偏差收敛（8/4 的 27.5-29.4°C 记录为基线，修复后报告新值）
