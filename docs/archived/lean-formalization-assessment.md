# Lean 形式化证明可行性评估

> 评估日期：2026-06-20（更新）
> 评估范围：[docs/derivations/](.) 全部 75 篇（62 ✅ 已完成 + 13 🔲 规划中）— 含 Tier 1–3 新增 17 篇
> 目标：判断各推导中的定理/引理/命题是否适合用 Lean 4 + mathlib4 构造形式化证明

## 总体判断

语料库中约 25–35% 的**证明**（区别于推导）可合理地在 Lean 4 中形式化，假设具备完备的 mathlib4 且基础理论准备充分。最可行的目标是那些证明为离散、代数或图论性质的定理。其余部分涉及连续分析、LP 对偶性，或本质上为经验性的内容，超出了 Lean 当前基础设施的实际范围。

约 35 条显式数学陈述（定理、引理、带证明的命题）——新增大宗来自 SOC 系数分摊（D3）、变量充分性（D6）、电平衡完备性（D7）、Gauss-Seidel 收敛（21）、TOU 套利（22）、调度惩罚（20）等 Tier 1–3 推导。其余为第一性原理推导、工程关联和经济论证。

## 第一层：强候选（12 个月内可完成的 Lean 4 + mathlib4 项目）

这些证明涉及离散组合数学、有限集代数或归纳法。失败仅源于缺乏努力，而非缺乏基础设施。

### 1. [algorithm/02-epsilon-constraint-pareto.md](../derivations/algorithm/02-epsilon-constraint-pareto.md) — ε-约束 Pareto 完备性

**定理 1**（加权和几何解释）、**定理 2**（ε-约束 Pareto 完备性），含穷举反例。

证明的核心是对 4 个离散备选方案进行穷举枚举，外加一个集合论完备性论证。定理 2 的两方向证明（⇒ 通过支配关系矛盾，⇐ 通过可行性论证）是纯粹的一阶逻辑在有限结构上展开。Pareto 最优性的否定展开为全称量词：`¬∃ x', f₁(x') ≤ f₁(x*) ∧ f₂(x') ≤ f₂(x*) ∧ (f₁(x') < f₁(x*) ∨ f₂(x') < f₂(x*))`。Lean 在此能比非正式文本更好地实现机械化的量词实例化。4 行 × 4 种组合的反例表格可以在 `Fin 4 → ObjectiveSpace` 上表达，并通过 `dec_trivial` 穷举检查。

**障碍**：无。这是语料库中最接近"为 Lean 量身定制"的证明。

### 2. [algorithm/08-building-aggregation-linearity.md](../derivations/algorithm/08-building-aggregation-linearity.md) — 1R1C 聚合线性性

**引理 1–3**（参数线性性、天气输入线性性、max 的正齐次性）、**命题 1–2**（同原型/跨原型精确聚合）。

三个引理在 ℝ 上建立了代数恒等式。证明是逐项系数匹配和分情况分析（x ≥ 0 对比 x < 0）。命题 1 和 2 应用这些引理证明精确聚合——全部在交换环上仅使用线性组合和 `max` 的代数性质。

**障碍**：假设建筑同质性时需注意绑定器使用，但结构简单。

### 3. [physics/C4-distribution-tree.md](../derivations/physics/C4-distribution-tree.md) — 树流向确定性

**定理 1**（单热源树中流向先验固定，无需二元变量）。

证明树中从根到叶的流向在不使用二元变量的情况下唯一确定。核心是通过矛盾论证：若流向反转，则非根非源节点正向根输出能量——违反能量守恒。mathlib4 的 `SimpleGraph` 和 `Tree` 库提供了路径唯一性基元。

**障碍**：需要将图论树嵌入物理 LP 约束中——需小心定义物理层和数学层之间的连接。

### 4. [algorithm/09-mpc-recursive-feasibility.md](../derivations/algorithm/09-mpc-recursive-feasibility.md) — MPC 递归可行性

**定理 1**（若终端约束集控制不变且初始可行，则所有后续 MPC 问题可行）。

证明是标准尾补丁构造：继承前一步最优解的最后 N−1 步，利用控制不变性附加一步，针对确定性动力学建立归纳步骤。证明结构被大量研究且完全机械式——原始 MPC 文献中已确立。

**障碍**：需要定义控制不变集、终端约束集、动力学映射以及 MPC 问题结构本身——约 500 行的基础设施，然后才能陈述定理。该基础设施超出 mathlib4 的范围，但定义和证明结构已知是合理的。

### 5. [architecture/D1-demand-source-abstraction.md](../derivations/architecture/D1-demand-source-abstraction.md) — DemandSource 完备性 + 反例

**命题 1**（DemandSource 完备性）、**命题 2**（LP 可行性保证）、**命题 3**（数据驱动调度器的构造性反例）。

命题 1（完备性）是结构性的：证明需求矩阵 D 是优化层和数据层之间唯一的接口。命题 3 提供了一个构造性反例，有一个 CHP 和一个热泵，展示数据驱动调度器如何违反最小负荷约束，而 LP 强制执行该约束。两者都涉及 LP 约束矩阵的简单量化结构，并在有限（小规模）配置空间上进行实例化。

**障碍**：命题 3 的反例必须在 Lean 中具体实例化（明确的约束集、明确的违反行为）。这比在 Lean 中证明一般性的 LP 理论定理更实际。

### 6. [physics/D3-soc-recurrence-coefficient-splitting.md](../derivations/physics/D3-soc-recurrence-coefficient-splitting.md) — SOC 系数对称分摊等价性（Tier 1 新增）

**定理 1**（非对称方案在 SOC 重标度下的等价性）、**定理 2**（往返能量平衡仅取决于 βγ = RTE）。

定理 1 本质上是一个线性变量替换：`SOC^B = SOC^A / RTE` 代入方案 B 递推即得方案 A。定理 2 是简单的代数恒等式——充放循环中 `βγ = RTE`，与 β、γ 的个体取值无关。两个定理都仅涉及 ℝ 上的代数运算和等式推导。

**障碍**：无。纯粹的代数恒等式，可在 `ℝ` 环上直接表达。

### 7. [architecture/D6-build-base-model-variable-sufficiency.md](../derivations/architecture/D6-build-base-model-variable-sufficiency.md) — 约束工厂解耦定理（Tier 1 新增）

**定理**（Factory Independence）：若工厂 f_i 和 f_j 仅添加 Constraint 和 Objective 表达式（不声明新 Var/Param），则其应用顺序不影响最终可行集。

证明核心是 Pyomo 约束添加的交换性——约束集在模型上的累积与顺序无关。这是有限集合上的代数结构论证：每个工厂向约束集添加元素，集合的并运算交换。形式化为有限集合上 `C := C ∪ C_k` 的交换性。

**障碍**：需要在 Lean 中建模"Pyomo 约束添加"的语义——可通过将模型抽象为 `(Vars, Params, Constraints, Objective)` 四元组实现。约 200 行基础设施。

### 8. [architecture/D7-electric-balance-completeness.md](../derivations/architecture/D7-electric-balance-completeness.md) — 电平衡完备性枚举证明（Tier 3 新增）

**命题 1**（HP 压缩机功率确定性导出）、**命题 2**（四项电力流完备覆盖 >99%）。

命题 1 是函数确定性论证：COP[t] 由 T_amb[t] 和 T_supply[t] 预先确定（均非 LP 决策变量），因此 P_HP[t] = Q_HP[t] / COP[t] 是 Q_HP 的确定函数。命题 2 是穷举枚举：列出 DH 系统全部 7 类电力流，逐项论证其 LP 处理方式（显式变量/隐式导出/参数/忽略），完成覆盖性证明。两者均为结构性论证 + 有限枚举。

**障碍**：命题 2 涉及物理量级估计（建筑辅机 <1%）——Lean 中需引入数值不等式的有理数近似。

### 9. [algorithm/22-tou-storage-arbitrage.md](../derivations/algorithm/22-tou-storage-arbitrage.md) — TOU 套利最优条件（Tier 3 新增）

**命题**（套利盈利条件）：p₁/p₀ > COP₁ / (COP₀ · RTE) 时套利严格盈利。

证明是两周期模型的代数不等式推导：比较无储热和有储热情形下的总电力成本，两者之差为 ΔC = Q_store · (p₁·η_d/COP₁ − p₀/(COP₀·η_c))，ΔC > 0 当且仅当 p₁/p₀ > COP₁/(COP₀·η_c·η_d)。全部为 ℝ 上的代数推导，无深层依赖。

**障碍**：无。最简单的代数不等式证明之一，可在 50 行内形式化。

---

## 第二层：可行的基础性工作（需要大量基础设施——2–3 年或专项博士论文级别）

这些证明涉及 LP 对偶性、凸分析，或需要目前在 mathlib4 中尚不存在的扎实库的连续数学。

### 6. [algorithm/03-two-stage-decomposition.md](../derivations/algorithm/03-two-stage-decomposition.md) — LP 顶点稳定性

**引理**：若 ∀x 有 |J(x) − Ĵ(x)| ≤ ε，则 J(x̂*) ≤ J(x*) + 2ε。

该证明是三角不等式的一个行之有效的三行应用。逻辑很简单，但需要 Lean 中关于 LP 最优值的"书"——`J(x)` 的定义为 LP 在给定需求下的最优值，具有隐式的最优调度，需要 LP 对偶性基础设施来证明 Lipschitz 连续性。

**障碍**：LP 对偶性基础设施在 Lean 中尚不存在。形式化 k-medoids 聚类质量度量将是新颖的。

### 7. [architecture/D3-pipe-diameter-fixed-parameter.md](../derivations/architecture/D3-pipe-diameter-fixed-parameter.md) — 不可能三角

**命题 1**：没有模型能同时满足 (a) 连续管径变量，(b) Darcy-Weisbach 物理（ΔP ∝ D⁻⁵），(c) LP 框架。

这是从函数形式本身得出的结构论证——`D⁻⁵` 的非线性性质是代数的。然而，形式化"LP 框架"（即仅包含线性约束和线性目标）的精确含义需要 LP 类本身的元理论形式化。

**障碍**：需要在 Lean 中形式化"LP 框架"的定义。

### 8. [algorithm/04-hierarchical-decomposition-error.md](../derivations/algorithm/04-hierarchical-decomposition-error.md) — 层级分解误差界

**定理 1**（精确聚合的充分条件）、**定理 2**（单次误差界）。

定理 1 声称在无存储、无区内拥塞以及影子价格正确的条件下，精确聚合成立——实质上是一个 KKT 等价论证。定理 2 通过双重价格-数量误差界定了单次误差。两个定理都依赖于 LP 对偶性（KKT 条件、影子价格），且证明是分析性的而非组合性的。

**障碍**：形式化 KKT 条件将是一个重大事业。

### 11. [algorithm/24-cross-typical-day-soc-carryover.md](../derivations/algorithm/24-cross-typical-day-soc-carryover.md) — C13 跨日 SOC 数值稳定性（Tier 1 新增）

**定理 1**（float64 数值稳定性：自放热因子 φ ∈ [0.24, 0.999] 无精度损失）、**定理 2**（周期边界消除终端效应）、**定理 3**（自然解耦条件）。

定理 1 涉及 `exp(w_k·24·log1p(-σ))` 的浮点误差分析——需要 Lean 中浮点数的形式语义（当前不存在）。定理 2 和 3 是代数推导，但依赖于跨越 K 个典型日的归纳论证。

**障碍**：浮点误差分析在 Lean 中无基础设施。定理 2/3 的归纳结构可行，但定理 1 使整体不适合。

### 12. [algorithm/20-dispatch-variation-penalty.md](../derivations/algorithm/20-dispatch-variation-penalty.md) — L1/L2 调度惩罚（Tier 2 新增）

**引理**（L1 绝对值线性化的正确性：δ⁺[t], δ⁻[t] 至多一个非零）、**定理**（有界成本影响）。

L1 绝对值线性化是标准 LP 技巧（Charnes et al. 1955），其正确性证明是分情况分析（Δx ≥ 0 vs Δx < 0）。定理（有界成本影响）依赖 LP 最优值比较，需 LP 对偶性。

**障碍**：引理是简单的分情况分析——第一层。定理依赖 LP 对偶性——第二层。

### 13. [algorithm/31-coupling-strength-coefficient.md](../derivations/algorithm/31-coupling-strength-coefficient.md) — 耦合强度系数（Tier 3 新增）

**命题**（Gauss-Seidel 收敛率 ρ ≤ max(λ_TE·λ_ET, λ_TC·λ_CT)^(1/2)）。

涉及矩阵谱范数 `||A||_2` 的定义和块矩阵分解的谱半径上界。谱范数在 mathlib4 的 `Analysis/NormedSpace` 中有部分支持，但块矩阵谱半径的不等式需从零开始建立。

**障碍**：谱范数和谱半径基础设施不完整——约 1000+ 行基础工作。

### 14. [algorithm/21-cc-tces-coupling-decomposition.md](../derivations/algorithm/21-cc-tces-coupling-decomposition.md) — Gauss-Seidel 收敛性证明（Tier 3 新增）

**定理**（若 ρ = ||D⁻¹(L+U)|| < 1，则 Gauss-Seidel 线性收敛）。

经典的迭代方法收敛定理。证明依赖 KKT 不动点公式和压缩映射原理。压缩映射（Banach 不动点定理）已在 mathlib4 中形式化，但 LP 的 KKT 矩阵分块结构需要从零开始。

**障碍**：KKT 系统在 Lean 中无现成建模。压缩映射原理可用，但将 LP 表述为 KKT 不动点需要大量基础设施。

---

## 第三层：不适合形式化

这些文件要么不包含数学定理（经验验证、物理推导），要么涉及远超 Lean 当前能力的形式化工作。

### 9. [cross-disciplinary/X4-optics-clustering-hi-leiden.md](../derivations/cross-disciplinary/X4-optics-clustering-hi-leiden.md) 和 [cross-disciplinary/X5-verhelst-cop-empirical-validation.md](../derivations/cross-disciplinary/X5-verhelst-cop-empirical-validation.md)

经验验证和公式翻译。不是定理——是方法映射和数值估计。形式化没有意义。

### 10. [algorithm/05-warmstart-learning-bound.md](../derivations/algorithm/05-warmstart-learning-bound.md)

VC 维数和基于间隔的泛化界（Bartlett 等人，2019）。PAC 学习的形式化仍然是当前研究——在 Lean 中形式化 VC 界将是博士级别的贡献。

### 11. [algorithm/01-piecewise-error-propagation.md](../derivations/algorithm/01-piecewise-error-propagation.md)

误差界依赖于 C² 连续性、带余项的泰勒展开以及分段多项式插值理论。mathlib4 的分析库对泰勒展开有部分覆盖，但将 C² 函数类的误差界组合成端到端形式化将需要大量工作，且产出有限新颖性。

### 12. 物理推导（A1–H1，共 23 篇）

推导了以下第一性原理方程：傅里叶热传导、焓平衡、卡诺循环、Darcy-Weisbach、太阳几何等。这些是物理方程的推导，而非数学定理。将它们形式化将是形式化整个本科物理教材——可能但并非合理资源分配。

### 13. Tier 2–3 分析/工程推导（28, 29, 30, 25, 26, 27, 32，共 7 篇）

㶲效率分解（28）、TCES 品位图谱（30）、碳捕集 MAC 曲线（29）、TFT 架构选型（25）、ResMLP 策略网络（26）、分位数 MPC（27）、舒适品质指标（32）。这些要么是工程经济学计算（29 的 NPV 盈亏平衡）、要么是神经网络架构论证（25, 26）、要么是统计指标定义（32）或可视化算法（30）。不含数学定理——形式化没有意义。

---

## 按数学领域的可行性矩阵

| 领域 | 涉及文件 | 可行性 | 主要障碍 |
|------|---------|--------|----------|
| 离散组合数学 | 02, 08-§2, 13-§2, D6, D7 | **高** | 工作量适中 |
| 图论（树、流） | C4, 10, 11-§1 | **高** | mathlib4 树库较完善 |
| 集合论/一阶逻辑 | D1, 02, D6 | **高** | 基本就绪 |
| 归纳/不变性 | 09 定理 1 | **高** | 需要约 500 行控制理论基础设施 |
| 代数恒等式 | 08, D3, 22 | **高** | ℝ 上代数推导，无深层依赖 |
| LP 理论（基本） | 03 引理, 08, 20 引理 | **中** | mathlib4 无 LP 库 |
| LP 理论（高级） | 04, 11 定理 1, 21, 31 | **低** | 需要 KKT/强对偶性、谱半径形式化 |
| 数值分析 | 24 定理 1 | **极低** | 浮点误差分析无 Lean 基础设施 |
| 凸分析 | 02, 07 命题 | **中** | mathlib4 有凸性基础但优化用不完整 |
| 连续分析 | 01, A4, C1, 24 | **低** | 泰勒展开、ODE、频率域论证 |
| 概率/统计学习 | 05, 32 | **极低** | PAC 学习、置信区间形式化缺乏 |
| 物理第一性原理 | A1–H1 | **不适用** | 形式化本科物理 ≠ 定理证明 |
| 工程/经济论证 | 25, 26, 27, 28, 29, 30 | **不适用** | 无要形式化的数学定理 |

---

## 建议

**最优先（第一层，按推荐顺序）**：

1. [02-epsilon-constraint-pareto.md](../derivations/algorithm/02-epsilon-constraint-pareto.md) — 最独立、组合性最强、定义最清晰。将产出 Lean 中关于 ε-约束 Pareto 完备性的第一个机械化证明。
2. [22-tou-storage-arbitrage.md](../derivations/algorithm/22-tou-storage-arbitrage.md) — **新增** Tier 3。50 行内可完成的最简代数不等式证明。p₁/p₀ > COP₁/(COP₀·RTE) 的代数推导，零深层依赖。适合作为 Lean 形式化的"Hello World"入门项目。
3. [D3-soc-recurrence-coefficient-splitting.md](../derivations/physics/D3-soc-recurrence-coefficient-splitting.md) — **新增** Tier 1。线性变量替换等价性证明 + 代数恒等式。与 22 同属纯代数类。
4. [C4-distribution-tree.md](../derivations/physics/C4-distribution-tree.md) — 树流向确定性。图论证明，mathlib4 支持良好。
5. [09-mpc-recursive-feasibility.md](../derivations/algorithm/09-mpc-recursive-feasibility.md) — MPC 递归可行性。需约 500 行控制理论基础设施，但证明结构已确立且机械式。
6. [08-building-aggregation-linearity.md](../derivations/algorithm/08-building-aggregation-linearity.md) — 代数恒等式 + max 的正齐次性。纯粹代数，无深层依赖。
7. [D6-build-base-model-variable-sufficiency.md](../derivations/architecture/D6-build-base-model-variable-sufficiency.md) — **新增** Tier 1。约束工厂交换性。有限集合并论证，约 200 行基础设施。
8. [D1-demand-source-abstraction.md](../derivations/architecture/D1-demand-source-abstraction.md) — 构造性反例。小规模实例化，无需一般性 LP 理论。
9. [D7-electric-balance-completeness.md](../derivations/architecture/D7-electric-balance-completeness.md) — **新增** Tier 3。有限枚举 + 结构性论证。工作量适中。

**不要碰**：任何带有"误差界"（"error bound"）的内容（01、03、04、A4）——依赖于在 Lean 中尚未存在连续分析基础设施。数值稳定性证明（24）——浮点误差分析无 Lean 基础设施。经验验证文件（X4、X5）和纯物理推导（A1–H1）——它们不是定理。VC 维数/泛化界（05）——属于活跃研究前沿。Tier 2–3 工程/经济推导（25–30、32）——不含数学定理。Gauss-Seidel 收敛（21）和耦合系数（31）——需 KKT/谱半径形式化，超出可行范围。

**战略说明**：Tier 1–3 新增的 17 篇推导中，4 篇进入第一层（D3、D6、D7、22），4 篇进入第二层（20、21、24、31），9 篇进入第三层。第一层候选从 5 个增至 9 个——几乎翻倍。22 (TOU 套利) 是最简入门项目（~50 行 Lean），D3 次之。若目标是竞赛中的差异化，将第一层 2–3 个证明形式化可声称"经形式化验证的核心算法特性"——这在工程竞赛的参赛作品中是前所未有的。第二层的形式化将耗费团队应用开发时间的好几个数量级；若 Lean 形式化验证不是明确的竞赛评分标准（当前不是），作为区分点，这是帕累托劣于推进 LP 实现本身的策略。
