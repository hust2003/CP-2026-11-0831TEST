# S10 Spec — 经济性深度分析：动态回收期 / IRR

> 日期: 2026-08-05 | 总设计: 2026-08-05-network-restructure-design.md 批次 D | 依赖: S1 成本构成单列后

## 1. 目标

评分标准 3："基于数据对规划方案的**经济性（投资回报）**、环保性及可行性进行深入分析"。
现状有 CAPEX/OPEX/Pareto，无投资回收期/IRR 等财务指标。S10 增加财务深度分析
模块（analysis/ 纯函数，data in → numbers out——架构规则 5）。

## 2. 事实基础（2026-08-05 实证）

- 成本项：源 CAPEX（CRF 年化）+ 燃料/电/碳 OPEX + 调度波动罚；重构后 + 管径 CAPEX +
  泵耗（S1 单列）
- analysis/：纯函数模块（route_compare/reuse 已迁出，analysis/ 零 Pyomo——规则恢复中）
- 现有输出：SolveResult（objective/dual_values）+ pareto_front.json

## 3. 规格

### 3.1 财务指标（v2：扩展既有 `analysis/economics.py`，非新建）

- **复用（v2 P2 实证）**：`analysis/economics.py` 已存在（LCOH + CostBreakdown）、
  `analysis/sensitivity.py` 已存在（parametric_sweep）——本 spec 扩展而非新建；
  敏感性直接复用 parametric_sweep
- **输入与数据源契约缺口（v2 P1-4 声明）**：`SolveResult`（solver.py）现仅
  status/objective/solver_time_s/slack_report/dual_values——**无未年化 CAPEX**，
  IRR 所需现金流时间序列（分年 CAPEX + 年 OPEX + 残值）无数据源。本 spec 依赖 S1/S2
  输出：OptimizeResult 增 `pipe_capex_CNY`/`pump_cost_CNY` 单列（S1 验收 P2-19）+ 源/储热
  CAPEX 未年化值 + 分年 OPEX（或 CRF 因子反算）——**契约缺口的补齐是 S10 前置项**
- 输出：静态回收期、动态回收期、IRR、净现值（NPV）；敏感性（燃料价/电价/折现率 ±20%）
- 口径（v2 钉死）：
  - 改造场景（xian）：基准 = **do-nothing（不动改造）模型**——`data/derived/xian-legacy-001`
    可作现成基线；增量现金流 = 改造方案 − do-nothing（改造经济学语义）
  - 新建场景（武汉/成都）：无改造基线 → **全量 NPV 口径**（不作增量）
- **多年期外推假设（v2 P2 声明）**：单供暖季结果 → IRR 需"逐年重复 + 残值 + 折现"假设，
  写明（如 30 年重复 + 残值 0 + 折现率来自场景）

### 3.2 输出与展示

- API 扩展（/analysis 或方案详情）→ 前端经济性面板（ComparePanel/报告表格）
- 答辩素材：回收期/IRR 单场景 + 敏感性表（评分 3"敏感性分析"明确鼓励）

## 4. 验收标准

1. 财务指标纯函数 + 单测（手工验证数值）
2. 改造场景增量现金流口径实现（xian 对比）
3. 前端/报告展示 + 敏感性表产出
4. 全量回归绿
