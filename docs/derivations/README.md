# 数学推导论证

[算法推导](algorithm/README.md)（01–32）分析模型在优化中的性质——误差传播、Pareto 完备性、层级分解、热启动学习、MPC 递归可行性等。物理推导派生模型方程，算法推导量化其数值行为——两者互补。

[物理推导](physics/README.md)（A1–H1，22 份已完成 + 5 份规划中）覆盖建筑、热源、管网、储热、㶲分析、气象、碳捕集、管价经济 8 个领域——从第一性原理派生 LP 模型所需的全部参数值、约束形式和有效性边界。

[设计论证](architecture/)（D1–D8，7 份已完成）——架构推理与设计选择论证，记录候选方案的评估逻辑与被拒理由。非物理推导，非算法证明。

[跨学科方法论](cross-disciplinary/)（X1–X5，3 份已完成 + 2 份规划中）——已有成熟方法的工程适配翻译：GSM 储能下界、LMP 三分量分解、MILP–LP 紧性实证验证、OPTICS 聚类协同逻辑、Verhelst COP 简化代价实证验证。

扩展计划：[docs/archived/plans/2026-06-16-derivation-expansion.md](../archived/plans/2026-06-16-derivation-expansion.md)

验证报告：[physics/VERIFICATION.md](physics/VERIFICATION.md)（8 维度，P0–P2 全部修复，P3 部分修复，跨领域建议部分解决）。

Lean 形式化评估：[docs/archived/lean-formalization-assessment.md](../archived/lean-formalization-assessment.md)（2026-06-17）——推导的 Lean 4 + mathlib4 形式化可行性三层次评估，含可行性矩阵和优先推荐。

引文总目：[reference/references.md](reference/references.md)（136 条，按 standard/journal-article/book/report/thesis/internal-doc 7 类组织，交叉索引引用文件）。

## 编写约定

**方程编号**：§2 独立从 1 开始，`\tag{n}` 格式。`\boxed{}` 一律编号，非 boxed 的最终推导结果编号，中间代数步骤不编号。

**术语**：热力站（非换热站）、供暖曲线（非供热曲线）、品位（非品质因子）、分段线性化（非分段线性）、余热（非废热）。引用键：`Staffell et al. (2012)`（非 `Staffell 等`）。

**交叉引用路径**：必须含 `algorithm/` 或 `physics/` 子目录——裸 `docs/derivations/01-xxx.md` 已失效（2026-06 目录拆分）。

**参数来源**：PRIMARY（GB/ISO/CJJ 标准条款或 DOI）、SECONDARY（教材页码或 CABR 平台默认）、WEAK（"工程典型值"——避免使用）、MISSING（修复后再提交）。`_shared/` 来源应与 individual derivations 同步。

## 统计

| 领域 | 已完成 | 规划中 | 总计 |
|------|--------|--------|------|
| algorithm/ | 31 | — | 31 |
| physics/ | 22 | 5 | 27 |
| architecture/ | 7 | 1 | 8 |
| cross-disciplinary/ | 3 | 2 | 5 |
| **合计** | **63** | **8** | **71** |
