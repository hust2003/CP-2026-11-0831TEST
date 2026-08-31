# 设计论证

与 [算法推导](../algorithm/README.md)（证明算法性质）和 [物理推导](../physics/README.md)（派生模型方程）不同，设计论证回答"**为什么选择这个设计**"——记录候选方案的评估逻辑、被拒理由和所选方案的形式化论证。

每份设计论证对应 [architecture-overall.md](../../design/architecture-overall.md) §7 中的一项关键设计决策。

## 模板（5 节）

1. **设计背景与问题** — 该设计要解决什么建模问题
2. **候选方案与评估** — 2–4 个候选方案，每个的优劣，被拒原因
3. **所选方案的形式化论证** — 对选定设计的正确性/完备性/鲁棒性证明
4. **接口契约与实现约束** — 哪些类/函数/配置字段受其约束
5. **参考与交叉引用** — 相关架构决策、算法/物理推导、外部文献

## 文件索引

| # | 文件 | 对应架构决策 | 核心论证 | 状态 |
|---|------|-------------|---------|------|
| D1 | [D1-demand-source-abstraction.md](D1-demand-source-abstraction.md) | §7.6 | 需求端三源统一接口 vs 纯数据驱动调度——为什么调度侧保持 LP-only | ✅ |
| D2 | [D2-unified-siting-constraints.md](D2-unified-siting-constraints.md) | §7.7 | 集中式 per-zone `siting` vs 分布式 per-technology 约束——可扩展性证明 | ✅ |
| D3 | [D3-pipe-diameter-fixed-parameter.md](D3-pipe-diameter-fixed-parameter.md) | 归档 INSIGHTS §5, §7.12 | 管径固定参数——为什么管径不作为 LP 连续变量；离散枚举算法与 MILP 最优间隙上界 ≤4% | ✅ |
| D4 | [D4-classification-thresholds.md](D4-classification-thresholds.md) | §3.1.4, §7.11 | 多范式分类规则引擎——热密度阈值 D_crit,1 ≈ 50, D_crit,2 ≈ 20 W/m² 的经济学断点分析 | ✅ |
| D6 | [D6-build-base-model-variable-sufficiency.md](D6-build-base-model-variable-sufficiency.md) | §7.x | 变量充分性——约束工厂交换性：有限集合并论证 | ✅ |
| D7 | [D7-electric-balance-completeness.md](D7-electric-balance-completeness.md) | §7.x | 电平衡完备性——四项电力流穷举枚举 + HP 压缩机隐含论证 | ✅ |
| D8 | [D8-modelinput-type-boundary.md](D8-modelinput-type-boundary.md) | §7.x | ModelInput 类型边界——输入契约的完整性与一致性论证 | ✅ |

> D5（LS 标定）归入 data/ 领域，无独立推导需求。

## 与物理推导、算法推导的关系

- **物理推导**（A1–H1）：从第一性原理派生 LP 参数——方程、数值、有效性边界
- **算法推导**（01–32）：证明模型在优化中的性质——误差界、收敛性、可行性
- **设计论证**（D1–D8）：证明设计选择的合理性——为什么这个抽象/约束/接口是正确的选择

三者互补：物理推导提供"这是什么"，算法推导提供"误差多少"，设计论证提供"为什么这样做"。
