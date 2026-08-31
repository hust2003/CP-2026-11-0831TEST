# S9 Spec — 方案组合自动遍历：海量技术组合叙事

> 日期: 2026-08-05 | 总设计: 2026-08-05-network-restructure-design.md 批次 D | 依赖: A 批稳定（求解效率）

## 1. 目标

赛题题目："**自动生成海量技术组合并筛选出兼顾全生命周期经济性与低碳性的最优解集**"
（寻优广度）。现状 enabled_sources 预设组合 + ε-约束——无自动组合枚举。S9 增加
源组合枚举器 + 批量求解编排。

## 2. 事实基础（2026-08-05 实证）

- default_enabled_sources：6 种（coal_chp/gas_boiler/air_source_hp/solar_thermal/
  biomass_boiler/electric_boiler），scenario_defaults.yaml:52-58
- 组合机制：场景 JSON enabled_sources 静态配置；ε-约束 Pareto（已实现）
- 求解：单 LP 30-120s（运行层）；批量组合 × Pareto 点 = 组合爆炸 → SLURM 编排

## 3. 规格

### 3.1 组合枚举器（新，scripts/ + orchestration 或 analysis 纯函数）

- 枚举规则（v2 P1-3 钉死，收敛计数可测）：
  - 源全集 6 种：{coal_chp, gas_boiler, air_source_hp, solar_thermal, biomass_boiler,
    electric_boiler}
  - **基荷源 = {coal_chp, gas_boiler, biomass_boiler}**；清洁源 = 其余
  - 过滤规则（全部满足）：① 含 ≥1 基荷源；② 含 ≥1 清洁源；③ 组合源数 ∈ [2, 4]；
    ④ 排除无锅炉/无 CHP 的纯电组合（electric_boiler/hp 无基荷语义）
  - 计数：|C(6,2)|+|C(6,3)|+|C(6,4)| = 15+20+15 = 50，规则 ①+②+④ 过滤后收敛至
    **~20-30 个合理组合**（实现期输出实际计数并记录）
  - ε 网格：成本-排放，默认 7 点（参数化覆盖 pareto.py 默认 20 点，v2 P2 注明）
- 批量编排：**SLURM 为主执行路径**（用户 CLAUDE.md 硬约束；~25 组合 × 7 点 × 30-120s/解
  ——声明批量并发与总预算，超时格记录不重跑）；结果汇总 → 组合排名表
  （全生命周期成本 + 排放双目标非支配排序）

### 3.2 输出与叙事

- 组合 × ε 网格结果表：成本/排放/源组合/管径成本构成（S1 单列项）
- 答辩叙事："64 组合 → 工程过滤 → 双目标筛选 → 最优解集"——寻优广度量化
- 前端：组合对比视图（ComparePanel 扩展或报告表格）

## 4. 验收标准

1. 枚举器 + 过滤规则单测绿
2. xian（或 virtual-small）组合批量求解跑通（SLURM），排名表产出
3. 答辩素材段落（docs/demo/）
