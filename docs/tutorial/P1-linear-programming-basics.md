# P1. 线性规划基础

> 面向能源学院队员 | 预估阅读时间：45 min | 前置知识：无

---

## 1. 什么是线性规划

### 1.1 定义与标准形式

**线性规划（Linear Programming, LP）**是运筹学中最成熟的优化方法。其核心问题可表述为：在一组线性等式/不等式约束下，寻找使线性目标函数取得最小值（或最大值）的决策变量值。

LP 的**标准形式**（standard form）是：

$$\begin{aligned}
\min \quad & \mathbf{c}^T \mathbf{x} = c_1 x_1 + c_2 x_2 + \cdots + c_n x_n \\
\text{s.t.} \quad & \mathbf{A}\mathbf{x} \leq \mathbf{b} \\
& \mathbf{x} \geq \mathbf{0}
\end{aligned}$$

其中 $\mathbf{x} \in \mathbb{R}^n$ 是决策变量向量，$\mathbf{c} \in \mathbb{R}^n$ 是成本系数向量，$\mathbf{A} \in \mathbb{R}^{m \times n}$ 是约束矩阵，$\mathbf{b} \in \mathbb{R}^m$ 是约束右端向量。

### 1.2 三个要素

任何 LP 问题都由三个要素组成：

1. **决策变量（decision variables）** $\mathbf{x}$。这是我们要决定的东西——建多大的热泵？储热罐装多少 MWh？每小时的 CHP 出力是多少？在 ThermaNexus 中，决策变量包括 `x_new[i,z]`（投资阶段新增容量）、`x_out[i,t,z]`（每时段出力）、`x_stor[s,t,z]`（储热 SOC 轨迹）等。

2. **目标函数（objective function）** $\mathbf{c}^T\mathbf{x}$。我们追求什么？ThermaNexus 的主要目标是全生命周期成本最小化——包括投资成本（CAPEX）、运维成本（OPEX）、燃料成本、外购电成本。碳排放则在 $\varepsilon$-约束法中作为约束条件处理（详见 P2 教程）。

3. **约束（constraints）** $\mathbf{A}\mathbf{x} \leq \mathbf{b}$。物理规律和经济条件对决策变量的限制。供热系统最核心的约束是热平衡——$\sum$ 热源出力 + $\sum$ 储热放热 $-$ $\sum$ 储热充热 $+$ 跨区传输 = 各 zone 逐时热需求。此外还有容量上限、爬坡率、供温可行性、储能 SOC 递推等（详见项目 `thermanexus/optimization/constraints/` 目录下的 13 个约束工厂）。

### 1.3 为什么是"线性"

"线性"的核心含义是**比例关系成立（proportionality holds）**：

- 热泵出力翻倍，则电耗翻倍，碳排放也翻倍；
- 管段热损与流量成正比（分段近似下）；
- 储热充放热效率与充放量成正比。

这些关系可以用一次多项式表达，不含 $x_1 x_2$、$x^2$、$\sin(x)$ 等非线性项。线性意味着**可叠加性**和**齐次性**——这是 simplex 算法能在多项式时间内找到全局最优解的根本原因。

实际供热系统中存在非线性——热泵 COP 随环境温度变化（冬季 1.8，夏季 4.5）、管段热损与流量的指数关系、储热温度分层等。ThermaNexus 通过**分段线性化（piecewise linearization）**将这些非线性转化为 LP 可处理的形式——这是 P3 教程的主题。

### 1.4 为什么 LP 对城市级供热规划足够

有人会问：城市级规划涉及数百 MW 的装机容量，用纯 LP（舍弃二进制变量）会不会精度不足？

ThermaNexus 的回答是明确的。这一选择不是"退而求其次"，而是**面向城市级供热规划的高可解释快速寻优框架**的刻意设计（参见项目架构文档 §7.1）。理由有三：

**理由一：舍入误差在工程精度内。**城市总需求约 1000 MW，单台热源机组约 50 MW。LP 给出"热泵 60 MW"而 MILP（混合整数线性规划）可能给出"58.5 MW"——这个差异在规划阶段可忽略，因为建设阶段本就会按整数台数取整。

**理由二：MILP 在城市级规模会爆炸。**MILP 使用分支定界法（branch-and-bound）求解，每个二进制变量将搜索树一分为二。30 个空间节点 $\times$ 14 类热源 $\times$ 8 种管道规格的组合使搜索树规模不可控。求解时间从秒级变为小时级，甚至根本不可解（infeasible）。

**理由三：LP 的稳定性和可解释性是竞赛评审的核心需求。**LP 求解可复现——同一输入必然同一输出。每一行约束都是物理守恒律的直接编码（热平衡 = 热力学第一定律，储热 SOC 递推 = 质量守恒），评审者可以逐行追溯。而 MILP 的 big-M 逻辑和分支定界路径对非优化专业评审者不透明。

实证验证：项目中 `thermanexus/optimization/benchmarks.py` 提供了 `compute_gap()` 函数，对两区缩比算例进行 LP vs MILP 对比，目标函数差异 <0.5%。详见 D25 决策记录。

> **范围限定**：以上"纯 LP"论述适用于 `thermanexus/optimization/`——连续优化引擎（容量配置与逐时调度）。项目的 `thermanexus/forge/` 包（离散决策引擎）对**管网拓扑选择**（Steiner 树——管段建或不建是天然二元决策）和**热源站选址**（从候选站址中选择最优子集）使用 MILP 求解。但 forge/ 与 optimization/ 在代码层面完全解耦（互不 import），forge/ 的 MILP 是一次性场景生成阶段的计算，不影响 optimization/ 的稳定秒级 LP 求解。forge/ 的其他模块使用启发式（热力站 MST）、规则引擎（范式分类）、GIS 叠加（储热站选址）和离散枚举（管径选型）——Forge 并非"MILP 包"，而是"离散决策包"，仅对两个天然二元问题使用 MILP。详见 §7.12 和 P8 教程。

---

## 2. 几何直觉：可行域与最优解

### 2.1 可行域是凸多面体

将 LP 的约束画在坐标空间中，每个线性不等式划出一个"半空间"（half-space）——例如 $x_1 + x_2 \leq 7$ 是直线 $x_1+x_2=7$ 下方区域。所有半空间的交集构成**可行域（feasible region）**。

可行域的关键几何性质是**凸性（convexity）**：集合内任意两点的连线完全落在集合内。凸集不会有"凹陷"或"空洞"——这保证了局部最优就是全局最优。

对于 $n$ 个变量的 LP，可行域是一个**凸多面体（convex polytope）**——$n$ 维空间中被超平面围成的凸区域。二维时是凸多边形，三维时是凸多面体。

### 2.2 最优解在顶点上

LP 的核心定理：若 LP 存在最优解，则至少一个最优解出现在可行域的顶点（vertex）上。直觉理解如下：

- 目标函数是 $\mathbf{c}^T\mathbf{x}$，其等高面是一族平行的超平面；
- 沿 $-\mathbf{c}$ 方向（对于最小化问题）移动等高面，目标值不断下降；
- 等高面首次接触可行域时，接触点必为顶点；
- 若目标方向与某条边平行，则整条边上的点都是最优解——但边两端也是顶点。

这一性质对算法设计至关重要：它意味着我们只需要搜索顶点，而不需要搜索可行域内部。

### 2.3 一个热源调度实例

将抽象概念具象化。考虑以下问题：某 zone 某小时的供热需求为 100 MW，有三类热源可选：

| 热源 | 单位成本（CNY/MWh） | 最大出力（MW） |
|------|-------------------|---------------|
| CHP（热电联产） | 320 | 80 |
| 热泵（空气源） | 150 | 60 |
| 电锅炉 | 500 | 100 |

设 $x_1, x_2, x_3$ 分别为 CHP、热泵、电锅炉的出力（MW）。LP 模型为：

$$\begin{aligned}
\min \quad & 320x_1 + 150x_2 + 500x_3 \\
\text{s.t.} \quad & x_1 + x_2 + x_3 = 100 \quad \text{（热平衡）}\\
& 0 \leq x_1 \leq 80,\; 0 \leq x_2 \leq 60,\; 0 \leq x_3 \leq 100
\end{aligned}$$

这个三变量问题在三维空间中是一个被六个面围成的区域（热平衡约束进一步降为二维平面上的线段）。从几何上看：

- 热平衡约束 $x_1+x_2+x_3=100$ 是一个平面；
- 上下界约束将可行域限定为该平面上的一个矩形区域（更精确地，由六个不等式截出的一个子集）；
- 目标函数 $320x_1+150x_2+500x_3$ 的梯度指向 $(320, 150, 500)$ 方向；
- 沿反方向（降低成本）移动，最终"撞上"可行域的一个顶点。

直观上，热泵最便宜（150 元/MWh），应尽量多用；CHP 次之（320 元/MWh）；电锅炉最贵（500 元/MWh），不应使用。最优解为：

$$\begin{aligned}
x_2^* &= 60 \;\text{MW} \quad \text{（热泵满出力，受容量约束）}\\
x_1^* &= 40 \;\text{MW} \quad \text{（CHP 补充剩余 40 MW）}\\
x_3^* &= 0 \;\text{MW} \quad \text{（电锅炉太贵，不经济）}\\
\text{总成本} &= 320 \times 40 + 150 \times 60 = 21{,}800 \;\text{CNY/h}
\end{aligned}$$

这是典型的**成本最小化涌现梯级利用**——LP 不需要被告知"优先用热泵"，它自动根据成本排序和物理约束选出最优组合。

### 2.4 扩展到全年的规模

上述例子只有 3 个变量和 6 个约束。ThermaNexus 的投资 LP 有约 40,000 个变量和约 30,000 个约束（6 个典型日 $\times$ 24 小时 $\times$ 6 个 zone $\times$ 8 类热源）。尽管规模巨大，几何本质完全相同——在高维凸多面体的顶点上寻找最优解。

这正是 LP 超越手工计算的价值：人脑可以在二维空间中一眼看出哪个顶点最优，但在 40,000 维空间中这是不可能的。LP 求解器（HiGHS）利用 simplex 算法系统性地遍历顶点，几秒内完成人类无法完成的计算。

---

## 3. Simplex 算法直观理解

### 3.1 顶点行走（vertex walk）

Simplex 算法由 George Dantzig 于 1947 年提出。它不枚举所有顶点（在 40,000 维空间中顶点数量是天文数字），而是沿着可行域的边从一个顶点走到另一个顶点，每一步严格降低目标函数值。

算法流程：

1. **初始化**：找到一个初始可行顶点（在标准形式的 LP 中，原点 $\mathbf{x}=\mathbf{0}$ 通常可行；不可行时用两阶段法或大 M 法）。

2. **定价（pricing）**：检查从当前顶点出发的每条边——沿哪条边移动能降低目标值？这对应的是检查每个非基变量的**检验数（reduced cost）**。若有检验数为负（对最小化问题），说明存在改进方向。

3. **比例测试（ratio test）**：沿选定边移动——能走多远？走到某一个约束变为等式为止——这对应将基变量中的一个"排出"基外。走的步长由最紧的约束决定。

4. **转轴（pivot）**：到达新顶点后，更新基矩阵（基变量的选择），回到步骤 2。

5. **终止**：所有非基变量的检验数均 $\geq 0$——没有改进方向了。当前顶点即为全局最优解。

### 3.2 为什么保证全局最优

Simplex 能找到全局最优解的根本原因是**凸性（convexity）**。

如果可行域是凸的，且目标函数是线性的（既是凸的也是凹的），那么：

- 任何局部最优都是全局最优（因为如果存在更优的点，该点与当前点的连线全在可行域内，目标函数在连线上的值介于两者之间——矛盾）；
- 不存在"困在局部低谷"的问题（这是非凸优化——如神经网络训练——的核心困难）。

在 ThermaNexus 的上下文中，这意味着：**LP 给出的容量配置和调度方案就是数学上证明的最优方案，不存在更好的可行方案**。这是对竞赛评审者的最有力量的声明——不是"我们的方案看起来不错"，而是"在给定的模型假设下，不存在成本更低的方案"。

### 3.3 求解可复现性

LP 求解具有**确定性（deterministic）**——同一输入必然同一输出。HiGHS 求解器使用确定性的 simplex 实现，不存在随机因素。

这一性质对竞赛至关重要：

- 评审者可以下载我们的代码，用相同数据运行，得到完全相同的数值结果；
- 参数敏感性分析（如碳税从 50 涨到 80 元/吨对最优方案的影响）的归因清晰——变化来自参数，而非算法随机性；
- LLM 协驾功能基于 dual value 生成工程化解释（如"热泵容量是当前瓶颈：增加 1 MW 热泵容量可每小时节省 170 元"），这些解释的数学基础是确定性的，可被第三方验证。

### 3.4 HiGHS：我们的求解器

HiGHS（High Performance Software for Linear Optimization）是爱丁堡大学开发的开源 LP 求解器（MIT License）。其 simplex 实现在单机上能处理 25 万变量和 20 万约束的 LP，典型求解时间 30--120 秒。

在 `thermanexus/optimization/solver.py` 中，求解调用简洁如：

```python
from pyomo.environ import SolverFactory

solver = SolverFactory("highs")
result = solver.solve(model, tee=False)
```

HiGHS 对 SOS2（特殊有序集类型 2，分段线性化的核心工具）提供原生支持——这使我们不必引入二进制变量就能处理非线性。求解完成后，`SolveResult` dataclass 封装了 `status`（optimal/infeasible/timeout/error）、`objective`（目标值）、`dual_values`（影子价格字典）、`solver_time_s`（求解耗时）——零 Pyomo 依赖，API 层和 LLM 协驾模块直接消费。

---

## 4. 影子价格的直觉

### 4.1 从热泵容量约束出发

回到第 2.3 节的算例。最优解使用了热泵满出力（60 MW）加 CHP 补充（40 MW），总成本 21,800 元/h。

现在问一个工程问题：**如果把热泵的容量上限从 60 MW 放松到 61 MW（即新增 1 MW 热泵容量），每小时能省多少钱？**

重新求解 LP：热泵可出力 61 MW，CHP 降为 39 MW。新成本：

$$320 \times 39 + 150 \times 61 = 21{,}630 \;\text{CNY/h}$$

节省了 $21{,}800 - 21{,}630 = 170$ 元/h。这 170 元/MWh 就是热泵容量约束的**影子价格（shadow price）**。

更精确的表述：**影子价格是一个约束的右端项增加 1 单位时，目标函数最优值的边际改进量**。对于热泵容量约束 $x_2 \leq 60$，其影子价格是 170 元/MWh。对于电锅炉容量约束 $x_3 \leq 100$，因为电锅炉根本没被用到（$x_3^* = 0$），放松该约束不会改变最优解——影子价格为零。

### 4.2 影子价格在不同约束上的含义

在 ThermaNexus 的实际规模 LP（~250K 变量）中，影子价格为每个约束赋予了一个"边际价格"标签。以下是典型结果（基于默认场景参数的理论预期）：

| 约束 | 影子价格 | 工程含义 |
|------|---------|---------|
| 热平衡（$\sum P_i = D$） | 320 元/MWh | 多 1 MWh 热需求，成本增 320 元（= 最便宜未满热源的边际成本） |
| 热泵容量上限 | 170 元/MWh | 多 1 MW 热泵容量，每小时节省 170 元（替代 CHP） |
| 碳排放上限（$\varepsilon$） | 42 元/吨 CO$_2$ | 减排 1 吨 CO$_2$ 的边际成本。若碳市场价低于 42 元/吨，从碳市场购买配额比技术减排更经济 |
| 工业余热接入上限 | 85 元/MWh | 扩大余热接入 1 MW，每小时节省 85 元 |
| 储热 SOC 上限 | 0 元/MWh | 当前储热容量不构成瓶颈——储热罐足够大 |

**非零影子价格 = 瓶颈约束。零影子价格 = 无约束力。**这正是优化在工程上的核心价值——它告诉你卡脖子的是哪个环节，从而指导设计师把精力和资金投入到真正有效的地方。

### 4.3 从"经验判断"到"影子价格驱动决策"

传统供热规划中，设计师根据经验决定"热泵容量建多大"——通常取峰值需求乘以安全系数除以 COP。如果 COP 在寒潮日骤降，安全系数被"撑大"，导致装机过多，闲置率上升。

LP 的视角完全不同：影子价格直接量化了"少建 1 MW 热泵的经济惩罚"。如果影子价格是 170 元/MWh，而热泵的年化投资成本约 40 元/MWh，那么建热泵是合算的——运行节省大于投资成本。如果影子价格仅 20 元/MWh，则在当前规模下再增加热泵的边际效益不高。

项目中的 LLM 协驾功能（`thermanexus/analysis/` 和前端 `components/llm/`）会将影子价格转化为工程语言输出，例如：

> "热泵容量约束的影子价格为 170 元/MWh，表明它是当前主要的瓶颈约束。zone_b 的 CHP 出力在当前方案中主要替代热泵不足的部分。建议评估 zone_b 热泵容量增加 20 MW 的边际效益——预计每采暖季可节省约 62 万元。"

---

## 5. LP 在项目中的位置

### 5.1 核心模块：thermanexus/optimization/

ThermaNexus 的全部 LP 建模代码位于 `thermanexus/optimization/` 包中。该包的依赖关系严格：

```
optimization/ 只依赖:
  - config/          （Pydantic models + ModelInput dataclass）
  - physics/         （仅调 public API: 热源类、储热类等的公共方法）
  - Pyomo + HiGHS    （建模 + 求解）
  - NumPy            （ModelInput 内的数值数组）

optimization/ 禁止导入:
  - data/            （数据通过 ModelInput 注入）
  - forge/           （LP 消费的场景 JSON 由 forge 生成，但来源无关）
  - control/         （单向依赖: control/ → optimization/）
  - api/ 或 frontend/
```

关键文件一览：

| 文件 | 职责 | 规模 |
|------|------|------|
| `constraints/_registry.py` | 约束工厂注册表（`CONSTRAINT_REGISTRY` dict + `@register(name)` 装饰器） | ~60 行 |
| `constraints/_capacity.py` 等 12+ 文件 | 每个文件一个约束工厂，独立、幂等、可组合 | 每工厂 ~25--80 行 |
| `_base_model.py` | `_build_base_model()`——通用 LP 框架（投资/运行/MPC 复用） | ~200 行 |
| `investment.py` | `build_investment_model()`——容量规划 LP，使用典型日 | ~100 行 |
| `operation.py` | `build_operation_model()`——全采暖季调度验证 LP，固定容量 | ~80 行 |
| `objectives.py` | `build_cost_objective()` + `build_emission_objective()` | ~40 行 |
| `solver.py` | `SolveResult` dataclass + `solve()` 函数 | ~80 行 |
| `pareto.py` | `run_epsilon_constraint()` + `filter_pareto_set()` | ~100 行 |
| `benchmarks.py` | `run_persistence_benchmark()` + `compute_gap()` | ~80 行 |

### 5.2 两阶段分解：投资 LP + 运行 LP

ThermaNexus 的核心架构决策之一（D20，详见 `DECISIONS.md`）是将全采暖季的容量 + 调度联合优化分解为两个阶段：

**第一阶段：投资 LP（investment LP）**。使用 k-medoids 聚类产生的典型日（6--24 个典型日，$|T| = 144$--576 h），在各典型日内优化源-储容量配置。变量规模约 40K（无 C13）至 72K（C13 启用，K=24），求解时间 <10--20 秒。

**第二阶段：运行 LP（operation LP）**。固定第一阶段决定的容量，在全采暖季连续 3624 小时上验证调度可行性。变量规模约 250K，求解时间 30--120 秒。如果运行 LP 检测到不可行（例如连续寒潮日导致储热触底——这种情况在典型日聚类中天然不可见），输出 slack report 反馈回投资 LP 修正容量。

这种"近似决策 $\to$ 精确验证 $\to$ 修正"的闭环是计算效率与精度的平衡：投资 LP 在 20 秒内给出容量决策（如果用全季 3624 小时直接跑投资，变量约 250K+，即使 LP 也可能超过 10 分钟），运行 LP 在全时序上做精确验证，捕获典型日无法表达的多日时序依赖。

### 5.3 三层求解规模对比

| 阶段 | 时间分辨率 | 变量规模 | 约束规模 | 典型求解时间 |
|------|-----------|---------|---------|------------|
| 投资 LP（无 C13） | 144--288 h（6--12 典型日） | ~40K | ~30K | <10 s |
| 投资 LP（C13, K=24） | 576 h（24 典型日） | ~72K | ~50K | <20 s |
| 运行 LP | 2,544--3,624 h（全采暖季） | ~250K | ~200K | 30--120 s |
| MPC LP（48h 窗口） | 48 h | ~5K | ~4K | <0.5 s |
| MPC NN 推理 | — | — | — | <15 ms |

所有 LP 均使用 HiGHS simplex 在单机上求解——不需要分布式计算，不需要 GPU（NN 推理除外），不需要商业求解器 license。

### 5.4 约束工厂注册模式

13 个约束工厂（详见项目架构文档 §10）全部注册在 `CONSTRAINT_REGISTRY` 字典中，每个工厂是被 `@register("name")` 装饰的纯函数。投资 LP、运行 LP 和 MPC 通过模块级常量显式声明各自激活哪些约束：

```python
# thermanexus/optimization/constraints/__init__.py
INVESTMENT_CONSTRAINTS = [
    "capacity", "thermal_balance", "storage_dynamics",
    "network", "ramp", "supply_temp", "tree",
    "siting", "electric_balance", "high_grade",
    "seasonal_storage"        # 仅 K=24 且跨季节储热启用时激活
]

OPERATION_CONSTRAINTS = [
    "capacity", "thermal_balance", "storage_dynamics",
    "network", "ramp", "supply_temp", "comfort", "tree",
    "siting", "electric_balance", "high_grade"
]
```

每个工厂的签名统一为 `(model: ConcreteModel, config: Config, model_input: ModelInput) -> None`——接收 Pyomo 模型对象、场景配置和数据注入，将约束添加到模型中。工厂内部使用 `hasattr` 检查可选模型组件（如 `x_stor`、`_capture_unit`）是否存在，确保组合时不会引用未定义的变量。

这种注册模式的工程优势：

- **独立可测**：每个工厂可单独用 pytest 验证——构造最小 Pyomo model，调用工厂，断言约束按预期添加；
- **新增不触已有**：新增约束只需写一个新文件 + `@register("name")` 一行——零已有代码修改；
- **组合透明**：阶段间约束差异只需增删激活列表中的一个字符串——投资 LP 不激活 `comfort`（不建模室内温度），运行 LP 和 MPC 激活之。

### 5.5 分段线性化：保持纯 LP 的关键

供热系统中有五种非线性关系需要处理——热泵 COP（受温度和供温影响）、CHP 电热可行域、管段热损、管段压损、储热温度分层。传统 MILP 方法为每个非线性引入二进制变量，导致变量爆炸。

ThermaNexus 使用 **SOS2（Special Ordered Set of type 2，特殊有序集类型 2）**处理所有这些非线性。SOS2 的核心思想是：将非线性曲线上的任意点表示为相邻两个断点（breakpoint）的凸组合。

$$\begin{aligned}
x &= \lambda_1 x_1 + \lambda_2 x_2 + \lambda_3 x_3 + \lambda_4 x_4 \\
f(x) &\approx \lambda_1 f_1 + \lambda_2 f_2 + \lambda_3 f_3 + \lambda_4 f_4 \\
\sum \lambda_i &= 1,\quad \lambda_i \geq 0
\end{aligned}$$

其中最多两个相邻的 $\lambda_i$ 非零。关键性质：这个"至多两个相邻非零"的要求是 simplex 算法的自然性质——不需要二进制变量来强制。HiGHS 原生支持 SOS2。

分段线性化的精度足够：COP 用 3$\times$3 网格（频率加权误差约 1.2%），最坏点 $-20^\circ$C 误差约 7%，但该温度在北方全年仅占约 1% 的小时数，对年化成本的影响可忽略。运行 LP 和 MPC 可加密到 5$\times$5 网格以获得更高精度。项目中有 5 种 piecewise 工具工厂（`thermanexus/physics/piecewise.py`）覆盖全部五类非线性。

P3 教程将对分段线性化做完整展开。

### 5.6 延伸阅读——相关推导

- [`两阶段分解原理`](../derivations/algorithm/03-two-stage-decomposition.md) —— 投资 LP（典型日聚类）→ 运行 LP（全时序验证）的两阶段分解原理与误差上界
- [`分段线性化误差传播`](../derivations/algorithm/01-piecewise-error-propagation.md) —— 分段线性化误差在 LP 目标函数中的传播与衰减分析
- [`_build_base_model 变量完备性`](../derivations/architecture/D6-build-base-model-variable-sufficiency.md) —— `_build_base_model` 的变量完备性：为什么预建所有可能变量再按需激活

---

## 6. 习题

### 习题 1：手工 LP 构造

某 zone 的峰值热需求为 150 MW，可选热源为：

| 热源 | 单位成本（CNY/MWh） | 最大出力（MW） | 最小负荷（%） |
|------|-------------------|---------------|-------------|
| CHP | 320 | 100 | 30 |
| 热泵 | 150 | 80 | 0 |
| 生物质锅炉 | 280 | 60 | 20 |
| 电锅炉 | 500 | 120 | 0 |

(a) 写出该时刻的最优调度 LP（变量定义、目标函数、全部约束）。
(b) 手工求解——哪个热源用满？哪个不用？总成本多少？
(c) 若碳排放约束要求该时刻碳排放 $\leq 15$ tCO$_2$（各热源碳排放系数：CHP 220 kg/MWh，热泵 80 kg/MWh，生物质 0 kg/MWh（碳中性认定），电锅炉 600 kg/MWh），加入该约束后最优解如何变化？

### 习题 2：影子价格推演

在习题 1(b) 的解基础上：

(a) 热泵容量上限的影子价格是多少？（提示：放松 1 MW 热泵容量，替代的是哪个热源？二者单位成本差即为影子价格。）
(b) 如果热泵的年化投资成本是 40 元/MWh（基于 15 年寿命、5% 折现率），在年均等效满负荷小时数 2,000 小时的假设下，热泵容量应否扩大？（提示：比较每小时节省额 $\times$ 年运行小时数 vs 年化投资成本。）
(c) 电锅炉容量上限的影子价格是多少？为什么？

### 习题 3：项目代码理解

阅读 `thermanexus/optimization/constraints/_thermal_balance.py`（或查看 `thermanexus/optimization/CLAUDE.md` 中 C2 约束的描述），回答：

(a) 热平衡约束中包含了哪些项？（热源出力、储热充放、跨区传输、碳捕集寄生热？）
(b) 约束是针对每个时间步、每个 zone 单独建立的，还是汇总的？为什么不能只建一个总平衡约束？
(c) 如果某 zone 在某时刻的热需求从 100 MW 增长到 110 MW，LP 会自动调整哪些变量来满足这个需求？（提示：考虑影子价格和成本排序。）

### 习题 4：规模估算

ThermaNexus 默认配置为 |I|=8 类热源、|S|=3 类储热、|Z|=6 个 zone。

(a) 若运行 LP 取 |T|=3,624（全采暖季每小时），以出力变量 `x_out[i,t,z]` 为例，仅这一组变量就有多少个？加上 SOC 变量 `x_stor[s,t,z]`、管段流变量 `x_flow[l,t]`（假设 |L|=15 条管段），总变量数大约在什么量级？

(b) 若投资 LP 取 K=12 个典型日（每次 $\times$ 24h = 288h），同样计算上述变量数。与 (a) 对比，典型日聚类压缩了多少倍？

(c) 在什么条件下你会建议将 K 从 12 增加到 24？（提示：考虑跨季节储热——夏季充热、冬季放热，但采暖季典型日只有冬季天，C13 约束的触发条件是什么？）

---

## 延伸阅读

### 项目内

- **P2 线性规划进阶**（`P2-advanced-linear-programming.md`）：对偶理论、互补松弛、$\varepsilon$-约束 Pareto 前沿的严格数学表述。
- **P3 分段线性化技术**（`P3-piecewise-linearization.md`）：SOS2 的原理、误差分析、5 种 piecewise 工具工厂的完整推导。
- **`thermanexus/optimization/CLAUDE.md`**：optimization 包的完整参考——13 个约束工厂清单、数据注入规范、常见 bug 排查。
- **项目架构文档 §7.1**（`docs/design/architecture-overall.md`）：纯 LP 策略的完整论证——为什么 LP + SOS2 比 MILP 更适合城市级规划。
- **项目架构文档 §9.1**（同上）：求解器规模与性能的完整参数。
- **项目架构文档 §10**（同上）：13 约束工厂的完整清单和共享矩阵。

### 项目外

- Dantzig, G. B. (1963). *Linear Programming and Extensions*. Princeton University Press. — LP 的原始经典，包含 simplex 算法的完整推导。
- Vanderbei, R. J. (2020). *Linear Programming: Foundations and Extensions* (5th ed.). Springer. — 现代 LP 教材，从几何直觉到 interior-point methods，习题丰富。
- Bertsimas, D. & Tsitsiklis, J. N. (1997). *Introduction to Linear Optimization*. Athena Scientific. — 研究生级教材，对偶理论部分尤为精深。
- HiGHS 官方文档：https://ergo-code.github.io/HiGHS/ — 求解器的参数调优、SOS2 使用、Python API 详解。

---

## 术语对照表

| 中文 | English | 在项目中的位置 |
|------|---------|-------------|
| 线性规划 | Linear Programming (LP) | `thermanexus/optimization/` 整包 |
| 决策变量 | decision variables | `model.x_new`, `model.x_out`, `model.x_stor` 等 Pyomo `Var` |
| 目标函数 | objective function | `thermanexus/optimization/objectives.py` |
| 约束 | constraints | `thermanexus/optimization/constraints/` 下 13 个工厂 |
| 可行域 | feasible region | Pyomo model 的全部约束共同定义 |
| 凸多面体 | convex polytope | LP 可行域的几何形态 |
| 顶点 | vertex / extreme point | simplex 算法搜索的目标 |
| 单纯形法 | simplex algorithm | HiGHS 求解器的核心算法 |
| 影子价格 / 对偶变量 | shadow price / dual variable | `SolveResult.dual_values` |
| 分段线性化 | piecewise linearization | `thermanexus/physics/piecewise.py` |
| SOS2 | Special Ordered Set of type 2 | 分段线性化的 LP 友好工具 |
| 热平衡 | thermal balance | 约束工厂 C2 |
| 典型日 | typical day | k-medoids 聚类压缩全季 3624h → 144--576h |
| 投资 LP | investment LP | `thermanexus/optimization/investment.py` |
| 运行 LP | operation LP | `thermanexus/optimization/operation.py` |
| 模型预测控制 | Model Predictive Control (MPC) | `thermanexus/control/mpc.py` |
