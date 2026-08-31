# ThermaNexusFormal

Lean 4 + mathlib4 形式化证明 — ThermaNexus 城镇供热优化核心算法性质。

对应推导文档：[docs/derivations/](../docs/derivations/)
形式化评估：[docs/derivations/lean-formalization-assessment.md](../docs/derivations/lean-formalization-assessment.md)

## 编译

```bash
cd ThermaNexusFormal
lake build
```

需要 Lean 4.31.0 + mathlib4 (`v4.31.0`)。包根为 `ThermaNexusFormal/`（`lakefile.toml` 所在），命名空间根为 `ThermaNexusFormal.lean`；可执行入口为 `Main.lean`（`lakefile` 中 `root = "Main"`）；`.lean` 模块源文件位于 `ThermaNexusFormal/ThermaNexusFormal/`。

## 文件映射

每个 `.lean` 文件对应 `docs/derivations/` 中一份推导文档的形式化。各文件的 module header 注释标注了准确的模块间依赖关系。

| 文件 | 源推导 | 层次 | 数学领域 | 关键陈述 |
|------|--------|------|----------|----------|
| `Common` | — | — | — | 共享定义：ParetoOptimal, EpsConstraintOptimal |
| `EpsilonConstraintPareto` | [algorithm/02](../docs/derivations/algorithm/02-epsilon-constraint-pareto.md) | Tier 1 ✅ | 离散组合 + 一阶逻辑 | 定理 1–2: ε-约束 Pareto 完备性 |
| `TOUArbitrage` | [algorithm/22](../docs/derivations/algorithm/22-tou-storage-arbitrage.md) | Tier 1 ✅ | 代数不等式 | TOU 套利最优条件: p₁/p₀ > COP₁/(COP₀·RTE) |
| `SOCCoeffSplitting` | [physics/D3](../docs/derivations/physics/D3-soc-recurrence-coefficient-splitting.md) | Tier 1 ✅ | 代数等式 | SOC 系数分摊等价性 + 循环不变性 |
| `BuildingAggregation` | [algorithm/08](../docs/derivations/algorithm/08-building-aggregation-linearity.md) | Tier 1 ✅ | 代数 | 引理 1–3 + 命题 1–2: 1R1C 聚合线性性 |
| `DemandSourceAbstraction` | [architecture/D1](../docs/derivations/architecture/D1-demand-source-abstraction.md) | Tier 1 ✅ | 结构性 + 构造反例 | 命题 1–3: DemandSource 完备性 |
| `DistributionTreeFlow` | [physics/C4](../docs/derivations/physics/C4-distribution-tree.md) | Tier 1 ✅ | 图论 | 定理 1: 树流向确定性 |
| `MPCRecursiveFeasibility` | [algorithm/09](../docs/derivations/algorithm/09-mpc-recursive-feasibility.md) | Tier 1 ✅ | 归纳 + 不变性 | 命题 1: 储热控制不变性 + 定理 1: tail-and-pad 递归可行性 |
| `TwoStageDecomposition` | [algorithm/03](../docs/derivations/algorithm/03-two-stage-decomposition.md) | Tier 2 ✅ | 不等式代数 | 引理: LP 顶点稳定性 (J(x̂*) ≤ J(x*) + 2ε) |
| `HierarchicalErrorBound` | [algorithm/04](../docs/derivations/algorithm/04-hierarchical-decomposition-error.md) | Tier 2 ✅ | 弱对偶代数 | 引理 1: SOC 误差有界性 + 定理 1–2: 精确聚合与误差界 |
| `PipeDiameterImpossibility` | [architecture/D3](../docs/derivations/architecture/D3-pipe-diameter-fixed-parameter.md) | Tier 2 🔲 | LP 元理论 | 命题 1: 管径不可能三角 (stub) |

## 层次定义

- **Tier 1**: 强候选，12 个月内可完成。离散组合、代数、图论、归纳法。mathlib4 基础设施基本就绪。
- **Tier 2**: 可行但需大量基础设施。LP 对偶性、KKT、凸分析。2–3 年或博士论文级别。

详见 [lean-formalization-assessment.md](../docs/derivations/lean-formalization-assessment.md)。

## 未开始（Lean 形式化，推导文档已存在）

以下推导已完成文档（docs/derivations/architecture/ ✅），但尚未在 Lean 中形式化：

### Tier 1 候选（基础设施就绪，可直接形式化）

| 推导 | 内容 | 状态 |
|------|------|------|
| D7 电平衡完备性 | 四项电力流穷举枚举 + HP 压缩机隐含论证 | 推导 ✅ / Lean 🔲 |
| D6 变量充分性 | 约束工厂交换性：有限集合并论证 | 推导 ✅ / Lean 🔲 |

### Tier 2 候选（需大量基础设施）

| 推导 | 阻塞 |
|------|------|
| 20 调度惩罚 | L1 线性化正确性 (Tier 1 部分可做) / 有界成本影响需 LP 对偶性 |
| 21 Gauss-Seidel | 块坐标下降收敛性需 KKT 不动点 |
| 24 C13 跨日 SOC | float64 数值稳定性需浮点形式化 |
| 31 耦合系数 | 谱范数 + 影子价格估计需谱半径库 |

## 不适合形式化

以下推导被评估为不含可形式化的数学定理（Tier 3）：

- `algorithm/01` — 分段误差传播（C² 连续性 + 泰勒展开，连续分析基础设施不足）
- `algorithm/05` — 热启动学习界（VC 维 + PAC 学习，活跃研究前沿）
- `physics/A1–H1` — 物理第一性原理推导（形式化本科物理 ≠ 定理证明）
- `cross-disciplinary/X4, X5` — 经验验证（无数学定理）
- `algorithm/25–30, 32` — 神经网络架构 / 工程经济计算 / 统计指标（无数学定理）

## 依赖

- `Common.lean` — 共享定义（Pareto 最优性、ε-约束），被多份文件引用
- `Basic.lean` — 根导入文件，聚合全部模块供 `lake build`
- `Main.lean` — 顶层可执行入口
- 各 `.lean` 文件的 module header 注释标注了准确的模块间依赖关系

---

*ThermaNexusFormal · 2026-07-18*
