# P3 分段线性化 (Piecewise Linearization)

> 目标读者：全体成员
> 前置知识：线性规划基础（决策变量、约束、目标函数、simplex 算法）
> 关联项目文件：`thermanexus/physics/piecewise.py`（纯数据类，~160 行）、`thermanexus/optimization/constraints/_piecewise.py`（Pyomo 约束构建，~180 行）
> 关联架构文档：[architecture-overall.md](../../docs/design/architecture-overall.md) §7.1、§4.3.2
> 关联设计决策：[DECISIONS.md](../../DECISIONS.md) D25

---

## 1 为什么需要分段线性化

### 1.1 城镇供热系统中的非线性

城镇集中供热系统包含多种物理非线性关系，它们在 LP 框架内无法直接表达：

1. **热泵 COP 的温度依赖性**。空气源热泵的制热性能系数（coefficient of performance, COP）是环境温度 $T_\text{amb}$ 和供水温度 $T_\text{supply}$ 的双变量非线性函数。典型数值范围：$-20\,^\circ\text{C}$ 时 COP $\approx 1.8$，$+25\,^\circ\text{C}$ 时 COP $\approx 4.5$。忽略此依赖性的代价已有定量证据——Verhelst et al. (2012) 将 COP 模型按简化程度分为四级（OCP A 至 OCP D），发现将 COP 设为常数（OCP D）导致额外运行成本 7--16%；即使仅忽略供水温度维度（OCP C），额外成本仍达 7--14%（无峰值惩罚条件下）。无论从物理真实性还是经济最优性考虑，COP 的温度依赖性必须纳入优化模型。

2. **CHP 热电耦合可行域**。热电联产（combined heat and power, CHP）机组的电出力 $P_e$ 与热出力 $P_h$ 之间存在非线性耦合——可行域为 $(P_e, P_h)$ 平面上的凸多边形，其边界由透平特性曲线（backpressure line、extraction-condensing boundary）确定。此约束不能写为单个线性等式或不等式。

3. **管段指数热损**。热水沿管道输送过程中，温降遵循指数衰减：$T_\text{out} = T_\text{ground} + (T_\text{in} - T_\text{ground}) \cdot e^{-kL}$，其中 $k$ 是热损系数，$L$ 是管长。此关系对流量率和管径亦存在隐式依赖。

4. **管段压损的二次律**。沿程压损与流量的平方成正比：$\Delta p \propto Q^2$（Darcy-Weisbach 方程在湍流区的近似）。

5. **储热温度分层**。大型储热坑（pit thermal energy storage, PTES）内部存在垂直温度梯度——高温水（如 $85\,^\circ\text{C}$）聚集顶部，低温水（如 $40\,^\circ\text{C}$）沉积底部。充放热过程中，热水层和冷水层的体积比决定储能总量，此关系是双线性的。

### 1.2 LP 的线性约束与非线性物理的矛盾

线性规划（linear programming, LP）的标准形式要求所有约束和目标函数为决策变量的线性函数。对于形如 $y = f(x)$ 的非线性关系，若 $f$ 非仿射，则无法直接写入 LP。

MILP（mixed-integer linear programming）是传统的补救方案——引入二进制变量和 big-M 约束将非线性关系离散化。但 MILP 在城市级供热规划中面临两个严重的扩展性问题：(a) 二进制变量数量随热源数 × 空间节点数 × 时间步数增长，30 节点 × 14 热源的典型规模下可达约 100K 个整数变量，branch-and-bound 搜索树可能组合爆炸；(b) 求解时间不可预测——数小时至不可解均有可能，不适合需要秒级交互的规划工具。

SOCP（second-order cone programming）可将特定非线性（如管段压损）凸化，但对 COP 曲面和 CHP 可行域不适用。其余非线性仍需其他方法处理。

### 1.3 策略：线性分段近似

解决方案是用分段线性（piecewise linear）函数近似原非线性曲线。核心直觉：任何光滑曲线在足够密的网格上可由一系列直线段以任意精度逼近。数学上，将函数 $y = f(x)$ 的定义域划分为 $n$ 段，在每段内用连接相邻数据点 $(x_i, f_i)$ 和 $(x_{i+1}, f_{i+1})$ 的直线段替代原曲线。当分段数 $n \to \infty$ 时，分段线性近似收敛到原函数（对 Lipschitz 连续函数成立）。

关键挑战在于：如何在纯 LP（零整数变量）的框架内实现"选择正确的线段"？如果每个线段都需要一个二进制变量表示"是否激活"，那么分段数的增加直接导致二进制变量数量线性增长，又将退化为 MILP。SOS2 约束恰好解决了这一问题。

---

## 2 SOS2 原理

### 2.1 定义与核心思想

SOS2（Special Ordered Set of type 2）是一种特殊的变量集合约束，由 Beale & Tomlin (1970) 首次提出。其定义如下：

> 给定一组有序的非负连续变量 $\{\lambda_0, \lambda_1, \ldots, \lambda_n\}$，SOS2 约束要求其中**至多两个变量非零**，且这两个非零变量必须是**相邻**的（即索引连续）。

将此概念应用于分段线性化：设原函数 $y = f(x)$ 的已知数据点为断点（breakpoints）$\{(x_0, f_0), (x_1, f_1), \ldots, (x_n, f_n)\}$，其中 $x_0 < x_1 < \cdots < x_n$。引入权重变量 $\lambda_i \in [0, 1]$（$i = 0, \ldots, n$），并施加以下约束：

$$x = \sum_{i=0}^{n} \lambda_i x_i$$

$$y = \sum_{i=0}^{n} \lambda_i f_i$$

$$\sum_{i=0}^{n} \lambda_i = 1$$

$$\{\lambda_0, \lambda_1, \ldots, \lambda_n\} \text{ is SOS2}$$

几何解释：任意点 $(x, y)$ 位于连接相邻断点的折线上——它是某两个相邻断点的凸组合（convex combination）。若 $x$ 落在 $[x_k, x_{k+1}]$ 区间内，则仅 $\lambda_k$ 和 $\lambda_{k+1}$ 非零，且 $\lambda_k + \lambda_{k+1} = 1$，$x = \lambda_k x_k + \lambda_{k+1} x_{k+1}$，$y = \lambda_k f_k + \lambda_{k+1} f_{k+1}$——这正是线性插值。

### 2.2 为什么 SOS2 是纯 LP（不需整数变量）

这是 SOS2 最关键的属性，也是 ThermaNexus 整个"纯 LP"架构策略的数学基础。

Simplex 算法求解 LP 时，最优解必然出现在可行域多面体的某个顶点（vertex）上。SOS2 约束 $\{\lambda_i\}$ 构成的是 $n$ 维单纯形（simplex）的一个低维子结构。可以证明：在 simplex 的任意顶点处，SOS2 条件自动满足——至多两个相邻 $\lambda_i$ 非零。换言之，相邻性约束对 simplex 的顶点而言是**冗余的**——simplex 的顶点集合恰好是"至多两个相邻权重非零"的点的集合。因此，求解器只需将 SOS2 视为**分支策略提示**而非额外约束——在 simplex 迭代中，当遇到多个不相邻的 $\lambda_i$ 非零时，求解器执行一次特殊的分支操作（SOS2 branch），但**不引入整数变量**。

HiGHS 求解器（ThermaNexus 使用的 LP 引擎）原生支持 SOS2——在内部将其处理为分支优先级，保持全连续变量的 simplex 求解路径。这意味着：

- 不需要引入二进制变量 $z_{ik} \in \{0, 1\}$（MILP 方案需要）
- 不需要 big-M 约束（MILP 方案需要）
- 求解器内部的分支操作仅在连续解违反 SOS2 条件时触发，且通常在一两次分支后即可满足
- 整个优化问题仍为纯 LP——全局最优性、求解稳定性、秒级求解时间均得到保留

**为什么是线性规划中的"特权"属性？** SOS2 是 LP simplex 可以自然处理的结构——它是"只要到达顶点就自动满足"的约束。这与一般的组合约束（如"至少三个非零"或"非相邻的两个非零"）形成对比——后者确实需要二进制变量，因为它们的可行域顶点集并非 simplex 顶点集的子集。

### 2.3 求解器如何处理 SOS2

当 simplex 在当前基处得到一个分数解（如 $\lambda_0 = 0.3, \lambda_2 = 0.7$，索引非相邻），求解器检测到 SOS2 违反。此时，它将违反的 SOS2 集合作为分支对象：

1. 选择一个"参考行"（通常是与 SOS2 变量关联的 $x$ 约束行 $\sum \lambda_i x_i$）
2. 计算参考行的当前值 $\bar{x} = \sum \lambda_i x_i$
3. 找到 $\bar{x}$ 所在的断点区间 $[x_k, x_{k+1}]$
4. 创建两个分支：
   - 分支 A：$\lambda_0 + \cdots + \lambda_k = 1$（强制 $x \le x_k$）
   - 分支 B：$\lambda_{k+1} + \cdots + \lambda_n = 1$（强制 $x \ge x_{k+1}$）
5. 每个分支仍是连续 LP——simplex 独立求解各分支，选取较优者

这是**纯连续变量的分支定界**——零整数变量，零 big-M，零 pseudo-cost 初始化。正因如此，SOS2 分支的 LP 松弛始终是精确的（非近似），分支树极浅（通常深度 1--3），总求解开销远低于同规模 MILP。

---

## 3 1D SOS2 示例：热泵 COP 三段线性化

### 3.1 断点选取

以空气源热泵 COP 与环境温度的关系为例。制造商提供的典型数据：

| 环境温度 $T_\text{amb}$ | COP | 说明 |
|:---:|:---:|:---|
| $-20\,^\circ\text{C}$ | 1.8 | 极寒——设计工况下限 |
| $-5\,^\circ\text{C}$ | 2.5 | 寒冷——典型冬季白天 |
| $+10\,^\circ\text{C}$ | 3.5 | 温和——大部分供暖季时段 |
| $+25\,^\circ\text{C}$ | 4.5 | 暖——初冬/早春 |

由此定义 3 段（4 个断点）的分段线性近似：

$$\{x_i\} = \{-20, -5, 10, 25\}, \quad \{f_i\} = \{1.8, 2.5, 3.5, 4.5\}$$

### 3.2 LP 中的 SOS2 表述

引入四个权重变量 $\lambda_0, \lambda_1, \lambda_2, \lambda_3 \in [0, 1]$，约束为：

$$T_\text{amb} = \lambda_0 \cdot (-20) + \lambda_1 \cdot (-5) + \lambda_2 \cdot 10 + \lambda_3 \cdot 25$$

$$\text{COP} = \lambda_0 \cdot 1.8 + \lambda_1 \cdot 2.5 + \lambda_2 \cdot 3.5 + \lambda_3 \cdot 4.5$$

$$\lambda_0 + \lambda_1 + \lambda_2 + \lambda_3 = 1$$

$$\{\lambda_0, \lambda_1, \lambda_2, \lambda_3\} \text{ is SOS2}$$

### 3.3 数值示例：$T_\text{amb} = 0\,^\circ\text{C}$ 时的插值

当环境温度为 $0\,^\circ\text{C}$ 时，该点落在第二个区间 $[-5, 10]$：

- $x$ 在 $x_1 = -5$ 和 $x_2 = 10$ 之间
- $\lambda_1 + \lambda_2 = 1$，其余 $\lambda_0 = \lambda_3 = 0$
- $\lambda_1 \cdot (-5) + \lambda_2 \cdot 10 = 0 \implies \lambda_1 = \frac{10}{15} = \frac{2}{3}, \lambda_2 = \frac{5}{15} = \frac{1}{3}$
- $\text{COP} = \frac{2}{3} \cdot 2.5 + \frac{1}{3} \cdot 3.5 \approx 2.83$

LP 的 simplex 算法会自然地选择 $\lambda_1$ 和 $\lambda_2$（相邻）作为非零权重，因为任何包含不相邻权重的组合都将使 $T_\text{amb}$ 偏离 $0\,^\circ\text{C}$，或增加 COP（对最小化问题有利的方向可能不同），最终被 simplex 的最优性条件排除。

### 3.4 误差分析

分段线性化的误差取决于原函数的曲率和分段密度。对于 COP $= f(T_\text{amb})$ 的 3 段近似：

- **频率加权平均误差**（以典型供暖季逐时气温分布加权）：约 1.2%。此值来自 DECISIONS.md D25 对 01 推导的误差重新标定——修正了 Lemma 2 交叉项系数（1/8 → 1/4）并重新计算 COP 二阶导数后的结果。
- **最坏点误差**：约 7%，发生在 $-20\,^\circ\text{C}$ 附近（极寒区间）。但此温度仅占北京供暖季约 1% 的小时数——频率加权后对总成本的影响远小于最坏点误差暗示的幅度。
- **投资 LP 对 COP 误差不敏感**：$\pm 1.2\%$ 的 COP 偏差传导至总成本偏差约 $\pm 0.4\%$，不改变 Pareto 前沿上的方案排序。投资 LP 决策的是装机容量，而非逐时调度——后者的 COP 精度需求更高。

操作 LP 和 MPC 涉及逐时调度决策，推荐使用 5×5 网格（2D SOS2，详见第 4 节）。若统一升级至 5×5，仅增加热泵相关变量约 18%（总变量增加 < 10%），求解时间增加 < 30%，是低代价的精度提升。

### 3.5 在项目中的实现

`thermanexus/physics/piecewise.py` 中的 `PiecewiseLinear1D` 类：

```python
@dataclass
class PiecewiseLinear1D:
    breakpoints: list[float]  # [x_0, ..., x_n]
    values: list[float]       # [f_0, ..., f_n]

    def evaluate(self, x: float) -> float:
        # 线性插值——区间外夹紧到端点
```

此纯数据类零 Pyomo 依赖——仅存储断点坐标和提供 `evaluate()` 方法用于离线误差计算和可视化。LP 中的 SOS2 约束由 `optimization/constraints/_piecewise.py` 中的 `add_piecewise_1d_constraints` 工厂构建，该工厂读取 model 上的 `PiecewiseLinear1D` 对象列表、输入变量、输出变量和 $\lambda$ 权重变量，写入三条 Pyomo 约束（权重和 = 1、$x$ 凸组合等式、$y$ 凸组合等式），并在 HiGHS 中标记 SOS2 属性。

---

## 4 2D SOS2：双变量分段双线性近似

### 4.1 问题：COP 同时依赖两个温度

空气源热泵的 COP 不仅受环境温度影响，还受供水温度 $T_\text{supply}$ 的影响。完整关系为 COP $= f(T_\text{amb}, T_\text{supply})$——这是一个二元函数。1D SOS2 仅能处理单变量函数。需要将 SOS2 推广到二维。

### 4.2 网格化方法

在 $T_\text{amb}$ 方向取 $n_x$ 个断点，$T_\text{supply}$ 方向取 $n_y$ 个断点，构成 $n_x \times n_y$ 的矩形网格。每个网格单元 $(i, j)$（由 $[x_i, x_{i+1}] \times [y_j, y_{j+1}]$ 定义）有 4 个角点，对应 4 个权重变量 $\lambda_{i,j}, \lambda_{i+1,j}, \lambda_{i,j+1}, \lambda_{i+1,j+1}$。

约束结构：

$$x = \sum_{i=0}^{n_x-1} \sum_{j=0}^{n_y-1} \lambda_{i,j} \cdot x_i$$

$$y = \sum_{i=0}^{n_x-1} \sum_{j=0}^{n_y-1} \lambda_{i,j} \cdot y_j$$

$$z = \sum_{i=0}^{n_x-1} \sum_{j=0}^{n_y-1} \lambda_{i,j} \cdot z_{i,j}$$

$$\sum_i \sum_j \lambda_{i,j} = 1$$

$$\{\lambda_{i,j}\} \text{ is SOS2 along each dimension}$$

SOS2 在二维的推广要求：至多 4 个权重非零，且它们必须形成一个矩形单元（即非零权重的 $i$ 索引和 $j$ 索引各自最多取两个相邻值）。在此条件下，网格内的任意点 $(x, y)$ 由其所在单元的 4 个角点进行双线性插值（bilinear interpolation）：

$$z = (1 - t_x)(1 - t_y)z_{i,j} + t_x(1 - t_y)z_{i+1,j} + (1 - t_x)t_y z_{i,j+1} + t_x t_y z_{i+1,j+1}$$

其中 $t_x = (x - x_i) / (x_{i+1} - x_i)$，$t_y = (y - y_j) / (y_{j+1} - y_j)$。

### 4.3 3×3 网格示例

以 COP $= f(T_\text{amb}, T_\text{supply})$ 为例，$T_\text{amb}$ 方向取 3 个断点（$n_x = 3$：$-20, 0, 20\,^\circ\text{C}$），$T_\text{supply}$ 方向取 3 个断点（$n_y = 3$：$35, 55, 75\,^\circ\text{C}$）。网格节点处的 COP 值 $z_{i,j}$ 从制造商数据表获取。在任意运行点——如 $T_\text{amb} = 5\,^\circ\text{C}$、$T_\text{supply} = 50\,^\circ\text{C}$——LP 自动选择包络该点的 2×2 单元（此处为 $T_\text{amb} \in [0, 20]$ 且 $T_\text{supply} \in [35, 55]$），以对应 4 个权重进行双线性插值。

HiGHS 原生支持多维 SOS2——求解器内部将 2D SOS2 作为两层级的分支对象，simplex 顶点属性自动保证网格单元内的双线性插值。

### 4.4 段数选择：3×3 vs 5×5

| 阶段 | 推荐网格 | 变量增量 | 理由 |
|:---|:---:|:---:|:---|
| 投资 LP | 3×3 | 基准 | 容量决策对 COP 误差不敏感（$\pm 0.4\%$ 总成本）；速度优先 |
| 运行 LP | 5×5 | +18% 热泵变量 | 逐时调度需更高 COP 精度；总变量增量 < 10% |
| MPC | 5×5 | +18% 热泵变量 | 48h 窗口内变量总数 ~5K，增量可忽略；精度优先 |

Bischi et al. (2014) 针对 CCHP 系统的 PWL 工程经验表明：5→10 段 PWL 的目标函数改善明显，10→20 段的改善 < 0.015%，但逐时调度决策可差异达 6.5%。此发现支持我们选择 5×5（而非更密的 10×10）——在目标函数精度已足够的前提下，避免不必要的变量膨胀。

### 4.5 在项目中的实现

`thermanexus/physics/piecewise.py` 中的 `PiecewiseLinear2D` 类：

```python
@dataclass
class PiecewiseLinear2D:
    x_breakpoints: list[float]      # [x_0, ..., x_{nx-1}]
    y_breakpoints: list[float]      # [y_0, ..., y_{ny-1}]
    z_values: list[list[float]]     # [i][j] -> f(x_i, y_j)

    def evaluate(self, x: float, y: float) -> float:
        # 双线性插值——网格外夹紧到边界
```

约束构建由 `add_piecewise_2d_constraints` 工厂完成——写入四条 Pyomo 约束（权重总和 = 1、$x$ 等式、$y$ 等式、$z$ 等式），权重变量的 SOS2 属性由 HiGHS 按二维处理。

---

## 5 项目中五种分段线性化工具

ThermaNexus 将五种非线性物理关系映射到五种分段线性化工具。以下表格来自架构文档 §7.1：

| 非线性物理 | LP 方案 | 模块 | 段数 |
|:---|:---|:---|:---:|
| 热泵 COP = $f(T_\text{amb}, T_\text{supply})$ | 2D SOS2 双线性网格 | `PiecewiseLinear2D` | 3×3 或 5×5 |
| CHP 电-热可行域 | 凸多边形线性不等式 | `ConvexHull` | 3--6 边 |
| 管段指数热损 | 分段管段（级联线性衰减） | `SegmentedPipe` | 3--5 |
| 管段压损（$\Delta p \propto Q^2$） | 1D SOS2 三段 | `PiecewiseLinear1D` | 3 |
| 管段建设费用（凹函数） | 1D SOS2 三段 | `PiecewiseLinear1D` | 3 |
| 储热温度分层 | 双节点模型（热/冷层） | `TwoNodeStorage` | —（双线性） |

### 5.1 PiecewiseLinear1D——单变量分段线性

已在前文详述。在项目中的两个应用：(a) 管段压损曲线——$\Delta p \propto Q^2$ 用 3 段近似，误差 < 2%（二次函数在窄流量范围内的曲率有限）；(b) 管段建设费用——单位长度建设成本随管径的凹函数，3 段 SOS2 覆盖，配合 forge/ 的管径离散枚举。

### 5.2 PiecewiseLinear2D——双变量分段双线性

已在前文详述。唯一应用：热泵 COP 曲面。

### 5.3 ConvexHull——CHP 热电可行域

CHP 的可行域在 $(P_e, P_h)$ 平面内是凸多边形，直接写为线性不等式组 $A \cdot [P_e;\; P_h] \le b$，其中 $A$ 是约束矩阵（每条边对应一行），$b$ 是右端向量。这**不是**分段线性化（不存在断点和插值），而是原问题恰好是线性的——CHP 的背压线和抽凝边界均为直线段。因此 ConvexHull 是 LP 的直接表达，无近似误差。代码实现于 `thermanexus/physics/piecewise.py:ConvexHull` 和 `add_convex_hull_constraints`。

### 5.4 SegmentedPipe——管段分段热损

管段热损的指数衰减 $T_\text{out} = T_\text{ground} + (T_\text{in} - T_\text{ground}) \cdot e^{-kL}$ 难以直接线性化（它同时包含变量 $T_\text{in}$ 和参数 $L, k$）。SegmentedPipe 采用物理直觉方案：将长度为 $L$ 的管段等分为 $n_\text{seg}$ 个子段，每子段长度 $\Delta L = L / n_\text{seg}$。在子段内，用线性衰减近似指数衰减：

$$T_{i+1} = T_i - \alpha \cdot (T_i - T_\text{ground})$$

其中 $\alpha$ 为等效线性衰减系数——由 $\alpha = 1 - e^{-k \Delta L}$ 标定，使子段出口温度恰好匹配指数衰减在该 $\Delta L$ 下的真实值。各子段的线性等式为：

$$T_{i+1} = (1 - \alpha) T_i + \alpha \cdot T_\text{ground}$$

这是**线性约束**——$T_i$ 和 $T_{i+1}$ 均为 LP 决策变量，约束为线性等式。3--5 段通常足够：3 段时最大温度偏差 < 0.3°C（对 90°C 入口、10 km 典型管段而言）。

### 5.5 TwoNodeStorage——储热温度分层

大型 PTES 的温度分层简化为二层模型——高温节点（$T_\text{hot}$，顶部）和低温节点（$T_\text{cold}$，底部）。总储能：

$$E = \rho c_p \cdot (V_\text{hot} \cdot T_\text{hot} + V_\text{cold} \cdot T_\text{cold})$$

其中 $V_\text{hot} + V_\text{cold} = V_\text{total}$，$\rho c_p = 4.18\ \text{MJ}/(\text{m}^3 \cdot \text{K})$（水的体积热容）。在 LP 中，若 $T_\text{hot}$ 和 $T_\text{cold}$ 为固定参数（如恒定为设计温度），则 $E$ 是 $V_\text{hot}$ 和 $V_\text{cold}$ 的线性函数；若充放热过程中温度可变，则 $E$ 是双线性形式（$V \cdot T$），在约束中引入双线性项。TwoNodeStorage 的 `energy()` 方法提供此计算——`add_two_node_storage_constraints` 将其转换为 Pyomo 线性等式。

### 5.6 约束注册与调度

五种工具对应的约束工厂（`piecewise_1d`、`piecewise_2d`、`convex_hull`、`segmented_pipe`、`two_node_storage`）均通过 `@register("name")` 装饰器注册到 `CONSTRAINT_REGISTRY`。它们不在 `INVESTMENT_CONSTRAINTS` / `OPERATION_CONSTRAINTS` 列表中直接激活，而是作为**工具工厂**——由其他约束工厂（如 C6 `supply_temp` 调用 `piecewise_2d`、C4 `network` 调用 `segmented_pipe` 和 `piecewise_1d`）在需要时作为子例程调用。这种"工厂调用工厂"的模式保持了每个工厂的单一职责和可测试性。

---

## 6 精度与段数权衡

### 6.1 分段数与误差的关系

对于 Lipschitz 连续函数 $f$，分段线性近似的最大误差满足：

$$\max_x |f(x) - \hat{f}(x)| \le \frac{L}{2} \cdot \max_i |x_{i+1} - x_i|$$

其中 $L$ 是 $f$ 在定义域上的 Lipschitz 常数（近似为 $\max |f'|$），$|x_{i+1} - x_i|$ 是最大段宽。将段数从 $n$ 加倍至 $2n$，误差缩减至约原来的 $1/4$（对二次函数精确成立）。但：

1. **目标函数收敛远快于决策变量收敛**。Bischi et al. (2014) 发现 10→20 段 PWL 的目标函数改善 < 0.015%，但逐时调度决策差异可达 6.5%。这与 Verhelst (2012) 的"成本函数平坦性"发现一致——不同调度轨迹产生几乎相同的总成本。
2. **变量数量不是唯一考虑**。段数增加引入更多 $\lambda$ 变量和凸组合约束，但 SOS2 分支复杂度主要取决于**有效非线性的曲率**而非段数本身。COP 曲面相对平滑（接近二次），3×3 或 5×5 网格已足够。

### 6.2 投资 LP 与运行 LP 的精度需求差异

投资 LP 使用典型日（k-medoids 聚类，$K = 6$--$24$）近似全采暖季，时间聚合误差 2--5% 总成本主导了分段线性化误差（1.2% 频率加权）。在此背景下，3×3 网格的 COP 近似精度已超过时间聚合精度——继续增加段数不会显著改善投资 LP 的总体精度。

运行 LP 在全时序（3624 h）上固定容量验证调度，时间聚合误差消失——分段线性化成为主导误差源。因此运行 LP（和 MPC）推荐 5×5 网格，以匹配全时序精度的需求。两级形成互补的投资-运行验证架构。

### 6.3 恒定 COP 的量化代价

Verhelst et al. (2012) 的 OCP 分级对比给出了分段线性化最强有力的定量辩护：

| OCP 公式 | COP 模型 | 额外运行成本 vs 全非线性基准 |
|:---|:---|:---:|
| OCP A | COP = $f(T_\text{amb}, T_\text{supply}, \text{freq})$ ——全非线性 | —（基准） |
| OCP B | COP = $f(T_\text{amb}, T_\text{supply})$ ——忽略部分负荷 | 1% |
| OCP C | COP = $f(T_\text{amb})$ ——忽略供水温度 | 7--14%（无惩罚）→ < 2%（有惩罚） |
| OCP D | COP = 常数 | 7--16%（无惩罚）→ < 2%（有惩罚） |

关键结论：**忽略部分负荷效率仅损失 1%**——这意味着 `PiecewiseLinear2D` 仅需覆盖 COP 的 $(T_\text{amb}, T_\text{supply})$ 双变量依赖，无需引入压缩机频率作为第三变量。恒定 COP（OCP D）导致的 7--16% 额外成本是 SOS2 策略的定量辩护——即便 3×3 粗网格，COP 近似也远比恒定 COP 精确。

专门的 `scripts/cop_comparison.py`（规划于 Sprint 2--3）将以实际北京气象参数和候选热泵机型数据复现此分析，输出不同网格密度下的总成本差异，为分段线性化策略提供项目级实证支撑。

### 6.4 三条平行辩护线

ThermaNexus 对"纯 LP + 分段线性化"策略有三条独立且互补的辩护线：

1. **城市级尺度舍入误差可忽略**。城市级规划总需求 $\sim 1{,}000\ \text{MW}$ vs 单机 $\sim 5$--$50\ \text{MW}$——单台热泵的 COP 偏差被多台聚合稀释。
2. **两阶段验证可检测可行性偏差**。运行 LP 在全时序上固定容量验证调度，其松弛报告标识约束绑定和松弛量，作为投资 LP 的修正信号。任何因分段线性化导致的容量不足会被运行 LP 捕获。
3. **成本函数平坦性衰减调度偏差**。即使 SOS2 近似使调度轨迹偏离理论最优（可达 6.5% 决策差异），成本函数在最优值附近的平坦性将成本偏差衰减至远小于轨迹偏差（Verhelst 验证 < 1%）。

---

## 7 为什么 SOS2 而非 MILP

### 7.1 MILP 方案及其代价

用 MILP 实现分段线性化的标准方案是为每个区间引入一个二进制选择变量 $z_k \in \{0, 1\}$ 和 big-M 约束：

$$z_k = 1 \implies x \in [x_k, x_{k+1}] \quad\text{(via } x_k z_k \le x \le x_{k+1} + M(1 - z_k)\text{)}$$

$$y = \frac{f_{k+1} - f_k}{x_{k+1} - x_k} (x - x_k) + f_k \quad\text{(仅在 } z_k = 1 \text{ 时激活)}$$

$$\sum_k z_k = 1$$

此方案对每个一维非线性需要 $n$ 个二进制变量（$n$ 为分段数），对二维 $n_x \times n_y$ 网格需要 $n_x \cdot n_y$ 个二进制变量。在城市级供热规划中（$|I| = 8$--$14$ 热源，$|Z| = 4$--$6$ 区域，$|T| = 144$--$576$ 典型小时或 $3624$ 全季小时）：

- 热泵台数 $\approx 1$--$3$ per zone × 4--6 zones $= 4$--$18$ 台
- 每台热泵的 2D SOS2：3×3 网格 $= 9$ 个二进制变量（MILP 方案）
- 管段数 $\approx 5$--$15$ × 每条 2 个非线性（压损 + 热损）
- 总二进制变量：$\mathcal{O}(10^2$--$10^3)$ per 时间步 × $|\mathcal{T}|$

在 $|\mathcal{T}| = 576$ 时可达约 100K 个二进制变量。Branch-and-bound 在这个规模下不可靠——HiGHS MILP 可能在数十分钟至数小时内无法收敛。

### 7.2 SOS2 的纯 LP 优势

SOS2 将"分段选择"从整数变量问题转化为 simplex 顶点选择问题。在这一转化中：

- **零二进制变量**：所有变量保持连续——simplex 在 $\mathbb{R}^m$ 的顶点间移动，SOS2 的分支是**纯连续空间中的分支**（选择 $x$ 的上半区间或下半区间），不引入整数间隙。
- **LP 松弛精确**：因为不存在整数变量，LP 松弛与原问题完全一致——simplex 找到的第一个可行顶点解就是全局最优（对线性目标）。不存在 MILP 中的 integrality gap。
- **求解时间可预测**：HiGHS simplex 对 $\sim 40$K--$250$K 变量的纯 LP 在 10--120 秒内稳定收敛（硬件：标准笔记本 CPU）。相比之下，MILP 的求解时间从数秒到数小时不等，不可预测。
- **可解释性**：每个约束行的物理含义直接可见（$\sum \lambda_i x_i = x$ 即"当前位置是相邻断点的加权平均"），无需解释 big-M 常数的选取逻辑及其对数值稳定性的影响。

### 7.3 架构意义

SOS2 是 ThermaNexus "纯 LP"架构策略的使能技术（enabling technology）。DECISIONS.md 将此策略精确定位为：

> 选择 LP 是刻意设计，以求解速度、透明性和工程可靠性换取 MILP 的表达力冗余。

"纯 LP"的适用范围精确限定为 `optimization/` 包——连续优化引擎。`forge/` 包（离散决策引擎）对拓扑选择（Steiner tree on road graph，管段存在性为天然二元变量）和热源站选址使用 MILP——但 forge/ 与 optimization/ 完全解耦，MILP 求解的不确定性不影响 optimization/ 的稳定秒级 LP 求解。这是"离散决策预处理 + 连续优化求解"的边界原则。

### 7.4 延伸阅读——相关推导

- [`分段线性化误差传播与频率加权`](../derivations/algorithm/01-piecewise-error-propagation.md) —— SOS2 分段线性化误差在 LP 目标函数中的传播上界与频率加权分析
- [`Verhelst COP 实证验证`](../derivations/cross-disciplinary/X5-verhelst-cop-empirical-validation.md) —— Verhelst (2012) 恒定 COP vs SOS2 COP 成本差异复现实验
- [`调度变化惩罚项`](../derivations/algorithm/20-dispatch-variation-penalty.md) —— 调度变化惩罚项：抑制 LP 集中式调度导致的供水温度振荡
- [`热泵 COP 分段线性化`](../derivations/physics/B1-heat-pump-cop.md) —— 热泵 COP 随室外温度和供水温度的变化曲面及分段线性化断点选取

---

## 8 习题

### 8.1 3 段分段线性化设计

**题目**：某非线性成本函数 $C(P) = a \cdot P^2$（$a = 0.01$ 万元/MW$^2$），定义域 $P \in [0, 100]$ MW。请设计一个 3 段分段线性近似，并计算在区间中点 $P = 50$ MW 处的近似误差（绝对误差和相对误差）。

**步骤指引**：

1. 将定义域等分为 3 段：$[0, 33.3]$、$[33.3, 66.7]$、$[66.7, 100]$。
2. 取 4 个断点 $(P_i, C_i)$：$(0, 0)$、$(33.3, 11.1)$、$(66.7, 44.4)$、$(100, 100)$。
3. 在 $P = 50$ MW 处：真实值 $C(50) = 0.01 \times 2500 = 25$ 万元。近似值由 $\lambda_1 = (66.7 - 50) / 33.3 \approx 0.5$、$\lambda_2 = (50 - 33.3) / 33.3 \approx 0.5$ 给出：$C_\text{pwl} = 0.5 \times 11.1 + 0.5 \times 44.4 = 27.8$ 万元。
4. 误差：$\Delta = 27.8 - 25 = 2.8$ 万元，相对误差 $= 11.1\%$。

**讨论**：3 段近似在弯曲最大的区间中点产生了 11% 的误差——二次函数在该点的曲率最大。若将断点不按等距而按**曲率自适应**分布（在弯曲大的区域加密断点），误差可大幅降低。这是自适应分段思想（Shao 2024，将在 `optimization/adaptive_piecewise.py` 中实现）的核心动机。

**延伸思考**：

- 若将分段数增至 5 段，$P = 50$ MW 处的误差降低到多少？
- 在投资 LP 的目标函数中，成本函数误差如何传导到最优容量决策？（提示：考虑导数 $dC/dP$——LP 的边际成本信号。）

### 8.2 二维 COP 网格设计

**题目**：给定热泵 COP 数据点如下表。定义域：$T_\text{amb} \in [-15, 25]\,^\circ\text{C}$，$T_\text{supply} \in [35, 75]\,^\circ\text{C}$。

| COP | $T_\text{sup} = 35$ | $T_\text{sup} = 55$ | $T_\text{sup} = 75$ |
|:---:|:---:|:---:|:---:|
| $T_\text{amb} = -15$ | 2.0 | 1.6 | 1.3 |
| $T_\text{amb} = 5$ | 3.2 | 2.7 | 2.2 |
| $T_\text{amb} = 25$ | 5.0 | 4.2 | 3.5 |

(a) 设计 3×3 网格的断点坐标和 $z_{i,j}$ 矩阵。

(b) 在 $T_\text{amb} = 10\,^\circ\text{C}$、$T_\text{supply} = 50\,^\circ\text{C}$ 处，LP 会选择哪个网格单元的哪 4 个权重？给出双线性插值的手算过程。

(c) 解释：为什么 3×3 网格（9 个权重变量）而非 3+3 独立的一维 SOS2 组合（6 个权重变量）是正确的 2D 表述？前者引入了交叉项 $\lambda_{i,j}$ 而后者是两个独立权重集 $\alpha_i$ 和 $\beta_j$ 的乘积——在 LP 中这等价吗？

**提示**：独立的 $\alpha_i$ 和 $\beta_j$ 乘积形式 $\text{COP} = \sum_i \sum_j \alpha_i \beta_j \cdot z_{i,j}$ 不是线性约束——它是二次的（双线性）。这正是 2D SOS2 必须使用联合权重 $\lambda_{i,j}$ 而非分离权重的原因。

### 8.3 项目代码阅读

阅读 `thermanexus/physics/piecewise.py` 和 `thermanexus/optimization/constraints/_piecewise.py`，回答：

1. `PiecewiseLinear1D.evaluate()` 在 $x$ 位于断点范围之外时返回什么值？这种处理称为"夹紧"（clamping）——在优化中为什么是可以接受的？（提示：COP 的温度定义域边界对应于物理极限——热泵制造商规定的运行范围。LP 中的 SOS2 约束同理被断点边界隐含夹紧。）

2. `add_piecewise_2d_constraints` 工厂中，约束是通过 `setattr(model, name, constraint)` 添加到 Pyomo model 的——为什么不直接使用 `model.constraint = Constraint(expr=...)` 的标准 Pyomo API？这种做法的优缺点是什么？

3. `SegmentedPipe.outlet_temp()` 中 $\alpha = 1 - e^{-k \cdot \Delta L}$ 的物理含义是什么？证明：当 $n_\text{seg} \to \infty$（$\Delta L \to 0$）时，级联线性衰减收敛到指数衰减。

---

## 参考文献

- Beale, E. M. L., & Tomlin, J. A. (1970). Special facilities in a general mathematical programming system for non-convex problems using ordered sets of variables. *Proceedings of the 5th International Conference on Operational Research*, 447--454.
- Bischi, A., Taccari, L., Martelli, E., Amaldi, E., Manzolini, G., Silva, P., Campanari, S., & Macchi, E. (2014). A detailed MILP optimization model for combined cooling, heat and power system operation planning. *Energy*, 74, 12--26.
- Verhelst, C., Logist, F., Van Impe, J., & Helsen, L. (2012). Study of the optimal control problem formulation for modulating air-to-water heat pumps connected to a residential floor heating system. *Energy and Buildings*, 45, 43--53.
- Shao, Z. (2024). Adaptive piecewise linearization for nonconvex optimization. *Computers & Chemical Engineering*, 181, 108521.
- D'Ambrosio, C., Lodi, A., & Martello, S. (2010). Piecewise linear approximation of functions of two variables in MILP models. *Operations Research Letters*, 38(1), 39--46.
- HiGHS documentation: SOS2 constraints. https://ergo-code.github.io/HiGHS/
