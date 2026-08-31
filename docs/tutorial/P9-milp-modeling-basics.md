# P9  MILP 建模基础

> 面向：全体（能源 + 数学） | 预估阅读时间：40 min | 前置知识：P1 线性规划基础

---

## 1. 为什么需要 MILP

### 1.1 纯 LP 的边界

P1--P3 教程建立了纯 LP（线性规划）的完整图景：连续决策变量、线性约束、单纯形法求解、全局最优保证。`thermanexus/optimization/` 包在此框架内处理投资容量配置、全采暖季逐时调度、MPC 滚动优化——全部以连续变量表达，求解时间可预测（投资 LP <10s，运行 LP 30--120s，MPC <0.5s）。

然而，纯 LP 有一个根本限制：**所有变量必须是连续的**（$\mathbf{x} \in \mathbb{R}^n_{\geq 0}$）。以下两类问题无法用纯连续变量表达：

- **管段建或不建**——一条候选管段要么存在（热流可通过），要么不存在（热流为零）。不存在"建 0.37 条管段"的物理概念。
- **热源站址选或不选**——一块候选地块要么建设热源站（可安装设备），要么不建。不存在"在 3 个候选站址各建 40% 满足需求"的工程实践。

这两类问题属于天然二元决策（inherently binary decisions），连续 LP 无法直接表达。

### 1.2 forge/ 面对的两个离散决策问题

ThermaNexus 的 `thermanexus/forge/` 包（离散决策引擎）在场景生成阶段解决了这两个问题：

**(a) Steiner 树管网拓扑选择**（`forge/topology_steiner.py`，推导 13）。从 Delaunay 三角化 + GIS 过滤产生的候选管段集 $\mathcal{E}_{\text{cand}}$（`forge/topology_candidate.py` 生成，典型 $|\mathcal{E}_{\text{cand}}| \leq 100$，$|V| \leq 36$）中选择最小成本子集，连通所有供热分区（zone），保留既有管段，并满足关键 zone 的源多样性冗余约束。决策变量是每一条候选管段的二元变量 $y_e \in \{0, 1\}$。

**(b) 热源站选址**（`forge/siting_source.py`，推导 14）。每个 zone 内从 $k_z \leq 5$ 个候选站址中选择最优子集，分配热源技术类型和安装容量，以最小化站址开发 + 设备投资 + 管网接入的总年化成本。决策变量是每站址的二元启用变量 $y_s \in \{0, 1\}$ 和每技术每站址的连续容量变量 $x_{s,t} \geq 0$。

### 1.3 为什么 MILP 不影响 optimization/ 的可预测性

关键区别在于**求解频率和位置**：

| 维度 | forge/ MILP | optimization/ LP |
|------|------------|------------------|
| 求解次数 | 一次（场景生成） | 多次（投资 LP + 运行 LP + MPC $\times$ 20 Pareto 点） |
| 求解时间 | 秒--分钟级 | 秒级（投资 LP <10s, MPC <0.5s） |
| 求解器 | HiGHS MILP（可选 Gurobi/COPT） | HiGHS LP（固定） |
| 位置 | 场景生成阶段 | 迭代优化循环内 |

forge/ 的 MILP 求解发生在**一次性场景生成阶段**——完成一次即产出固定场景 JSON（拓扑、站址、分区、分类、管径），此后 optimization/ 的所有 LP 求解都面对固定的离散结构（拓扑已定、站址已定），纯连续 LP 的稳定性和可复现性完全不受影响。

这一设计原则概括为：**离散决策预处理 + 连续优化求解**（架构文档 §7.12）。MILP 求解器通过 `pyproject.toml` 的 optional dependency group 隔离——forge/ 可单独使用 Gurobi/COPT 加速，不影响 optimization/ 的 HiGHS 纯 LP 依赖（`forge/CLAUDE.md` 第 168--170 行）。

---

## 2. MILP 标准形式

### 2.1 从 LP 到 MILP

MILP 是 LP 的自然扩展：在 LP 的连续变量基础上，允许部分变量被约束为整数。标准形式为：

$$\begin{aligned}
\min \quad & \mathbf{c}^T \mathbf{x} \\
\text{s.t.} \quad & \mathbf{A}\mathbf{x} \leq \mathbf{b} \\
& \mathbf{x} \geq \mathbf{0} \\
& x_i \in \mathbb{Z} \quad \forall i \in \mathcal{I}
\end{aligned}$$

其中 $\mathcal{I} \subseteq \{1, \ldots, n\}$ 是整数变量索引集。当 $\mathcal{I} = \{1, \ldots, n\}$（全部变量为整数）时退化为纯整数规划（IP）；当部分为整数时即为混合整数规划（MIP）。

ThermaNexus 的 forge/ 仅使用两类整数变量：

- **二元变量（binary variables）** $z \in \{0, 1\}$——表达 yes/no 决策（管段建/不建，站址启用/不启用）。这是 $0 \leq z \leq 1$ 且 $z \in \mathbb{Z}$ 的特例。
- **连续变量** $x \geq 0$——表达连续物理量（热流、容量、成本），与 LP 中的连续变量完全一致。

forge/ 不使用一般整数变量（如"建几台机组"）——机组台数舍入在工程上无意义，连续容量已足够。

### 2.2 二元变量建模的直觉

二元变量 $z \in \{0, 1\}$ 的核心能力是**切换约束的激活/关闭状态**。例如：

- 若 $z_{\text{pipe}} = 0$（不建此管段），则通过此管段的热流必须为零——$f_{\text{pipe}} = 0$。
- 若 $z_{\text{site}} = 0$（不启用此站址），则此站址上所有技术的安装容量必须为零——$x_{\text{site}, t} = 0, \forall t$。

这种"if-then"逻辑在纯 LP 中无法表达——LP 的约束对所有可行解"始终开启"，没有条件分支。

### 2.3 计算代价的来源

引入整数变量后，可行域从凸多面体变为**非凸的离散点集**（一系列与整数坐标对齐的孤立点或面）。LP 的局部最优即全局最优的性质**不再成立**——MILP 必须在这些离散点中搜索全局最优解。

计算代价的根本来源是**组合爆炸**：$n$ 个二元变量的所有可能赋值组合有 $2^n$ 种。$n = 100$ 时，$2^{100} \approx 1.27 \times 10^{30}$——远超可枚举范围。求解 MILP 的核心挑战是在不显式枚举全部 $2^n$ 种组合的前提下找到全局最优解。

---

## 3. Big-M 约束

### 3.1 Big-M 方法的基本思想

Big-M 方法是连接二元变量和连续变量的标准建模技术。其核心模式为：

> 引入一个足够大的常数 $M$，使得当二元变量 $z = 0$ 时，约束强制连续变量 $x$ 为零；当 $z = 1$ 时，约束退化为 $x \leq M$，对 $x$ 无实质限制（只要 $M$ 大于 $x$ 的物理上界）。

数学上：

$$0 \leq x \leq M \cdot z, \quad z \in \{0, 1\}$$

- $z = 0 \implies x = 0$
- $z = 1 \implies 0 \leq x \leq M$（$M$ 足够大时等效于无界）

### 3.2 选择 $M$ 的原则

$M$ 的选择需要在两个矛盾要求之间平衡：

1. **足够大**——$M$ 必须 $\geq$ $x$ 在任何可行解中的最大值（物理上界）。若 $M$ 太小，当 $z = 1$ 时约束 $x \leq M$ 会错误地排除 $x > M$ 的可行解。
2. **尽可能小**——$M$ 过大会导致数值问题。分支定界过程中求解的 LP 松弛包含 $x \leq M \cdot z$ 约束——$M$ 越大，$z = 0$ 时 $\frac{x}{M}$ 的分数值越接近零，松弛质量越差，求解速度越慢。极端情况下 $M \approx 10^{12}$ 会导致浮点舍入误差，松弛解不可信。

经验法则：对每个 big-M 约束，取 $M$ 为该约束所涉变量的**紧致物理上界**——而非全局统一的"大数"。

### 3.3 forge/ 中的应用

**管段容量约束**（`topology_steiner.py` 第 149--151 行）：

$$f_e \leq Q_{\max, e} \cdot y_e \quad \forall e \in \mathcal{E}_{\text{cand}}$$

其中 $f_e$ 为管段热流（MW），$Q_{\max, e}$ 为管段 $e$ 的容量上限（由管径和温差决定），$y_e \in \{0, 1\}$ 为管段建设变量。这里的 $M$ 取 $Q_{\max, e}$——即管段自身的物理容量。这是一个优秀的紧致 big-M 实例：$M$ 就是变量 $f_e$ 的物理上限，不会浪费松弛质量。此外，流平衡约束（第 154--160 行）采用的单商品流公式使用 $f_e \leq y_e$（流量 $\leq 1$ 单位），也是紧致 big-M 的实例。

**站址启用约束**（`siting_source.py`）：

$$x_{i,j} \leq \text{max\_capacity}_i \cdot \mathbb{1}[\text{tech}_j \in \text{allowed}_i]$$

当前实现代码未显式引入二元变量 $y_s$——它通过 `tech_avail` 约束（第 149--153 行）直接禁止不可用技术，通过 `site_cap` 约束限制每站址容量。推导 14 的形式化版本使用显式二元变量 $y_s$ 和 big-M 约束 $x_{s,t} \leq M \cdot y_s$，其中 $M = 2 \cdot D_z$（zone 峰值需求的两倍）。当前代码是简化版本——每个候选站址的所有允许技术独立分配容量，站址间的成本差异通过各技术的单位成本系数（`tech_annual_cost`）隐式编码。Sprint 5 的完整实现将纳入推导 14 的显式二元形式。

### 3.4 Big-M 的危险

考虑一个具体数值例子。假设一条管段最大热流为 50 MW，若取 $M = 10^6$：

- 当 $y_e = 0$（不建管段），约束为 $f_e \leq 10^6 \cdot 0 = 0$——正确强制 $f_e = 0$。
- 当 $y_e = 1$（建管段），约束为 $f_e \leq 10^6$——管段只能承受 50 MW，但约束允许 $f_e$ 达 1,000,000 MW，丧失了容量限制的意义。
- 在分支定界的 LP 松弛中，若 $y_e = 0.001$，松弛下 $f_e \leq 10^6 \cdot 0.001 = 1000$ MW——松弛质量极差，分枝效率低下。

相反，若取 $M = 30$（太小）：

- 当 $y_e = 1$ 时约束为 $f_e \leq 30$ MW——但物理上管段可承载 50 MW。MILP 将排除 $f_e = 45$ MW 这一物理可行且可能最优的解（例如某时段新能源出力高峰，需要通过此管段传输 45 MW）。求解器可能返回不可行（infeasible），或返回次优解——无论哪种结果都是错误的。

---

## 4. 分支定界法

### 4.1 核心算法

分支定界（Branch and Bound, B&B）是求解 MILP 的标准确定性算法。其核心思想是：用 LP 的快速求解能力为 MILP 的离散搜索提供方向指引。

算法以一棵搜索树组织求解过程：

1. **根节点——LP 松弛**。将 MILP 的全部整数约束松弛为连续区间（$z_i \in \{0, 1\}$ 替换为 $0 \leq z_i \leq 1$），求解 LP。若此 LP 松弛的解中所有整数变量恰好取整数值，则此解即为 MILP 全局最优——任务完成。否则进入分支。

2. **分支（Branch）**。选择一个当前取分数的整数变量 $z_k$（如 $z_k = 0.47$），生成两个子节点：
   - 左子节点：在原问题基础上添加约束 $z_k \leq 0$（即 $z_k = 0$）
   - 右子节点：在原问题基础上添加约束 $z_k \geq 1$（即 $z_k = 1$）
   
   每个子节点求解一个 LP，LP 的解给出该分支的**下界**（对于最小化问题）。

3. **定界（Bound）**。维护当前已知的**最佳整数可行解**的目标值——即**上界**（primal bound）。若某节点的 LP 松弛最优值 $\geq$ 当前上界，则此节点的所有子分支不可能产生更好的解——**剪枝（prune）**，不再深入此分支。

4. **递归**。对未剪枝的节点重复步骤 2--3，直到所有节点被求解或剪枝。

### 4.2 几何直觉

考虑一个二维例子：两个二元变量 $z_1, z_2 \in \{0, 1\}$。可行域是单位正方形的四个顶点 $(0,0), (0,1), (1,0), (1,1)$。

- LP 松弛的可行域是整个单位正方形（包括内部和边上的无穷多点）。
- 根节点 LP 松弛的最优解可能落在 $(0.3, 0.8)$——不是顶点，不是 MILP 可行。
- 在 $z_1$ 上分支：左子节点 $z_1 = 0$（线段 $x=0$），右子节点 $z_1 = 1$（线段 $x=1$）。
- 在各线段上，$z_2$ 可能仍为分数——进一步在 $z_2$ 上分支，直到到达顶点。
- 搜索树最多 4 个叶子（$2^2$），每个叶子对应一个顶点。

### 4.3 为什么分支定界可能爆炸

最坏情况下，$n$ 个二元变量需要探索 $2^n$ 个叶子节点。但实际求解通常远低于此——原因有三：

1. **剪枝效率**。大量分支的 LP 松弛值已差于当前最优整数解——直接丢弃。根节点的 LP 松弛提供全局下界——若初始上界（来自启发式或已知可行解）接近此下界，剪枝大幅收缩搜索空间。

2. **LP 松弛的紧致性**。若 MILP 的 LP 松弛本身已接近整数（即松弛解大多已取整），分支定界仅需少量分支。这就是 §3.2 强调紧致 big-M 的原因——松弛质量直接决定分支定界效率。

3. **问题结构**。许多大规模 MILP 有特殊结构（网络流、拟阵、全幺模矩阵），其 LP 松弛自动产生整数解——这些 MILP 实际上是多项式时间可解的。

### 4.4 forge/ 问题的可解性分析

**Steiner 树 MILP**（`topology_steiner.py`）：$|V| \leq 36$，$|\mathcal{E}_{\text{cand}}| \leq 100$ 条候选边，每条边一个二元变量。割平面法动态添加连通约束（推导 13 §3），10--50 轮迭代收敛。单轮分离计算所有 zone 对之间的最小割——通过 Gomory-Hu 树优化为 $O(|V|^4)$ ≈ $36^4 \approx 1.68 \times 10^6$ 次操作，毫秒级完成。HiGHS MILP 模式在 $|V| = 6$--$12$（典型改造场景）可于 15 s 内解决；$|V| = 36$（北京规模）需 30--120 s，Gurobi/COPT 可加速至 5--20 s。候选集为空（全部管段为既有）时自动跳过——零计算成本。

**热源站选址 MILP**（`siting_source.py`）：每 zone 独立求解——$k_z \leq 5$ 候选站址 $\times$ 8 类热源技术，$\leq 40$ 个二元变量。HiGHS MILP 可逐 zone 秒解——关键洞察在于 Z 个 zone 完全解耦，全并发运行，总墙钟时间 = 最慢 zone 的求解时间（~2--5 s）。

两者合计：在最极端场景（$|V| = 36$，所有 zone 均需站址 MILP），总 forge/ MILP 时间约 30--125 s（HiGHS）或 5--22 s（Gurobi/COPT 可选）。这是一次性场景生成成本——此后 optimization/ 的数百次 LP 求解均在固定离散结构上运行，每次秒级。

---

## 5. MILP 在 forge/ 中的具体应用

### 5.1 Steiner 树管网拓扑选择

**问题来源**。`thermanexus/forge/topology_candidate.py` 的 `generate_candidate_pipes()` 函数产出候选管段集：对 zone 质心做 Delaunay 三角化，过滤穿越水体的边，沿 OSM 道路网络计算最短路径长度（无路网数据时以 Euclidean $\times$ 1.3 近似），排除既有管段。候选集规模约为 $1.5 Z$--$3 Z$——Delaunay 三角化的稀疏性保证。

**MILP 形式化**（`topology_steiner.py` 实现，推导 13 形式化）。给定无向图 $G = (V, \mathcal{E}_{\text{cand}} \cup \mathcal{E}_{\text{exist}})$，其中 $|V| = Z$ 个分区节点，$|\mathcal{E}_{\text{cand}}| \leq 100$ 条候选边，$\mathcal{E}_{\text{exist}}$ 为既有管段（固定保留，$y_e = 1$）。决策变量 $y_e \in \{0, 1\}$ 表示是否建设候选边 $e$。

**目标函数**：

$$\min \sum_{e \in \mathcal{E}_{\text{cand}}} c_e \cdot y_e$$

其中 $c_e$ 为管段 $e$ 的年化投资成本（= CRF $\times$ 单位长度造价 $\times$ 道路最短路径长度 $L_e$）。流量维度的运行成本（泵功）不进入拓扑选择目标——在 optimization/ 的运行 LP 中以连续变量处理。

**约束**（实际代码实现较推导 13 的 cut-formulation 更简练——采用了单商品流连通性公式）：

- **既有管段固定**：$y_e = 1, \forall e \in \mathcal{E}_{\text{exist}}$
- **最少边数**：$\sum_{e} y_e \geq |V| - 1$（连通图的必要条件）
- **冗余度约束**：对标记 `redundancy: r_v` 的关键 zone $v$，$\deg(v) \geq r_v$（至少 $r_v$ 条管段连接该 zone）
- **流容量约束**：$f_{e,z} \leq y_e$（单商品流仅在已建边上传输，第 149--151 行）
- **流平衡约束**：对每个非根节点（$z \neq$ root），从根流入的净流量 = 1 单位（第 154--167 行）

代码中每条边有 $|Z|-1$ 个连续流变量 $f_{e,z}$（每对 (root, z) 一个商品），总连续变量约 $100 \times 35 = 3500$——相对于 optimization/ 投资 LP（~40K 连续变量），此规模极小。

**冗余的核心含义**：对关键 zone（医院、数据中心等），`redundancy: 2` 要求至少两条从不同热源站引出的独立通路。这等价于电力系统的"双电源"概念——任一热源全停或任一管段故障，关键 zone 仍有一路独立供热通路。MILP 自动权衡冗余成本与供热安全。

### 5.2 热源站选址

**问题来源**。每个 zone（无既有热源站）内存在多个候选站址——来自 GIS 筛选（zone 多边形内搜索合适地块）、用户指定，或网格 fallback（zone 质心 + 2 km 半径均匀分布点）。

**MILP 形式化**（`siting_source.py` 实现，推导 14 形式化）。每个 zone 的子 MILP 是独立的 facility location 问题。

**当前代码实现**（简化版本，不含显式二元站址变量）：`select_heat_source_sites()` 为每个 zone 构建一个 LP（实际是纯连续 LP）——每候选站址 $i$、每技术 $j$ 分配连续容量 $x_{i,j}$，目标为最小化年化技术成本，约束含站点容量上限、技术可用性、总需求覆盖（含 20% 裕量）。站点层面的离散决策通过技术可用性约束实现——若技术 $j$ 在站点 $i$ 不可用，$x_{i,j} = 0$。

这个简化版本之所以可行，是因为当前 `tech_annual_cost` 字典编码了各技术的隐式成本排序——MILP 的容量分配自然会优先选择单位成本最低的可行站址-技术对，等价于隐式的站址选择。推导 14 的显式二元形式（含固定开发成本 $F_{z,s}$ 和站址上限 $S_{\max}$）将在 Sprint 5 纳入——届时固定开发成本的存在使"全选 + LP 分配容量"不再是天然最优，显式二元变量成为必要。

**并发架构**：`select_heat_source_sites()` 接收单个 `zone_id`，不同 zone 的 MILP 之间零数据依赖。编排层对每个 zone 调用一次此函数——Z 次调用可全并发执行，总墙钟 = 单 zone 最慢求解时间 + 并发启动开销（~2--5 s）。这一解耦设计是"Z 个独立 MILP，全并发"的关键。

### 5.3 为什么 forge/ 的 MILP 规模可控

两个 MILP 问题都受益于**问题结构带来的小型化**：

| 因素 | Steiner MILP | 选址 MILP |
|------|-------------|----------|
| 二元变量数 | $\leq 100$（稀疏 Delaunay 候选集） | $\leq 45$/zone（$k_z \leq 5$, $\vert\mathcal{T}\vert = 8$） |
| 物理分离 | 单图 $G(V, E)$ | Z 个独立 zone MILP，全并发 |
| 问题结构 | Steiner 树——割平面高效 | Facility location——极小规模 |
| 已有信息 | 既有管段固定，候选集仅覆盖新建区域 | 既有站点排除，仅决策新增站点 |

这两个 MILP 的规模远小于 optimization/ 的投资 LP（~40K 连续变量）——体现了 forge/ 与 optimization/ 之间的**规模分工**：离散决策（少量二元变量 + 结构约束）在 forge/ 解决，连续决策（海量连续变量 + 时序约束）在 optimization/ 解决。

---

## 6. 与 optimization/ LP 的边界

### 6.1 架构边界原则

forge/ 与 optimization/ 之间的边界由架构规则 R11 和 R12（`CLAUDE.md` 第 217--218 行）硬性规定：

- **R11**: forge/ 禁止 import optimization/
- **R12**: optimization/ 禁止 import forge/

两者仅在代码层面解耦，逻辑上通过**场景 JSON**（`config/*.json`）通信：

```
forge/ MILP（一次）→ 写入场景 JSON（拓扑、站址）
    → optimization/ LP（多次）→ 读取场景 JSON → 连续优化
```

optimization/ 的 LP 不感知它所消费的离散结构来自 forge/ 还是用户手写——来源无关性是这一架构的核心。若用户跳过 forge/ 直接上传手写 JSON，optimization/ 无差别对待。

### 6.2 "离散决策预处理 + 连续优化求解"

这个两阶段架构是整个项目的关键设计决策（`DECISIONS.md`，`architecture-overall.md` §7.12）：

| 阶段 | 负责包 | 问题 | 方法 | 频率 |
|------|--------|------|------|------|
| 离散决策预处理 | forge/ | 系统长什么样？（拓扑、站址、分区、分类、管径） | MILP / 启发式 / 规则 / GIS | 一次（场景生成） |
| 连续优化求解 | optimization/ | 系统怎么运行？（容量配置、逐时调度、MPC） | 纯 LP + SOS2 | 多次（投资 $\times$ 1 + 运行 $\times$ 1 + MPC $\times$ 多次 + Pareto $\times$ 20） |

离散决策中的管径选型和聚合审计需要运行投资 LP 来验证——但它们**不从 forge/ 内部 import optimization/**。相反，编排层（API route 或 `scripts/run_all.py`）将 `solve_fn: Callable` 注入给 forge 模块（`forge/CLAUDE.md` 第 46--54 行）。迭代循环由编排层控制——不在 forge 内部。详见 `forge/CLAUDE.md` 的"函数注入模式"一节。

### 6.3 求解器隔离

`pyproject.toml` 声明了所有 Python 依赖。当前 forge/ 和 optimization/ **共享 HiGHS**（`highspy>=1.14.0`，第 9 行）作为默认求解器。HiGHS 同时提供 LP 和 MILP 模式——optimization/ 使用 LP 模式，forge/ 使用 MILP 模式。

perf 阶段（Sprint 5）可选择性地为 forge/ 的 MILP 问题配置 Gurobi 或 COPT（学术许可）——通过 optional dependency group `[forge]` 隔离，不进入 `pyproject.toml` 的强制依赖列表，不影响 optimization/ 的 HiGHS 纯 LP 可复现性。这正是架构文档 §7.12 中"MILP 求解器隔离"的具体实现。

### 6.4 延伸阅读——相关推导

- [`Steiner 树 MILP 的完整形式化`](../derivations/algorithm/13-steiner-tree-road-graph-milp.md) —— Steiner 树 MILP 的完整形式化：单商品流连通约束、割平面、既有管段固定
- [`热源站选址 MILP`](../derivations/algorithm/14-heat-source-siting-milp.md) —— 热源站选址 MILP：每 zone 独立求解、≤40 二元变量、全并发架构
- [`Steiner MILP 的正确性证明`](../derivations/algorithm/19-steiner-milp-correctness.md) —— Steiner MILP 的正确性证明：最优解连通性、无 subtour、既有管段保真
- [`LP vs MILP 紧性实证`](../derivations/cross-disciplinary/X3-lp-milp-tightness-empirical.md) —— LP vs MILP 紧性实证：为什么 forge/ 的小规模 MILP 不影响 optimization/ 的纯 LP 稳定性

---

## 7. 习题

**7.1** 三个供热分区 A、B、C，三条候选管段：AB（长度 3 km，年化成本 150 kCNY/y）、BC（长度 4 km，年化成本 200 kCNY/y）、AC（长度 5 km，年化成本 250 kCNY/y）。请形式化为 MILP：选择最小成本子集连通三个分区。约束：预算上限 2 条管段。写出完整的变量、目标函数和约束。手动求解（可枚举全部 $2^3 = 8$ 种组合）。

**7.2** 一条管段的物理容量上限为 $Q_{\max} = 80$ MW。约束 $f \leq M \cdot z$（$z \in \{0, 1\}$）连接管段热流与建设变量。

(a) 若取 $M = 50$，给出一个物理可行但被错误排除的解（$z, f$ 的具体数值），并解释原因。

(b) 若取 $M = 10^9$，解释为什么 MILP 求解器可能收敛极慢或产生数值误差。提示：考虑 LP 松弛中 $z = 0.005$ 时 $f$ 的上界。

**7.3** 考虑本章的 Steiner 树 MILP。$|\mathcal{E}_{\text{cand}}| = 80$ 条候选边，每条边一个二元变量 $y_e$。

(a) 分支定界搜索树的最坏情况叶子数是多少（数量级）？

(b) 给出两个具体原因，解释为什么实际求解远快于 (a) 的理论最坏情况。

(c) 若 $|\mathcal{E}_{\text{cand}}| = 0$（全部管段为既有），`select_topology_steiner()` 函数的求解时间是多少？在 `topology_steiner.py` 中找到对应的代码行。

---

## 参考文献与延伸阅读

**项目文件**：

- `thermanexus/forge/topology_steiner.py`——Steiner 树 MILP 实现（~120 行，Sprint 5）
- `thermanexus/forge/siting_source.py`——热源站选址 MILP 实现（~80 行，Sprint 5）
- `thermanexus/forge/topology_candidate.py`——Delaunay + GIS 候选管段生成（~80 行，Sprint 4）
- `thermanexus/forge/CLAUDE.md`——forge/ 包架构与依赖规则
- `docs/design/architecture-overall.md` §4.4.1--4.4.2（拓扑与选址模块设计），§7.12（Forge-Optimization 边界）
- `docs/derivations/algorithm/13-steiner-tree-road-graph-milp.md`——推导 13：Steiner 树 MILP 形式化
- `docs/derivations/algorithm/14-heat-source-siting-milp.md`——推导 14：热源站选址 MILP 形式化
- `docs/derivations/algorithm/19-steiner-milp-correctness.md`——推导 19：Steiner MILP 正确性证明
- `pyproject.toml`——依赖声明（HiGHS 为核心求解器）
- `DECISIONS.md`——关键设计决策（纯 LP 选择、两阶段分解、MILP 隔离）

**教科书**：

- Wolsey, L. A. (1998). *Integer Programming*. Wiley. 第 1--2 章（MILP 建模基础与 big-M），第 7 章（分支定界）。
- Williams, H. P. (2013). *Model Building in Mathematical Programming* (5th ed.). Wiley. 第 9 章（二元变量的工程建模模式）。

**forge/ 引用的外部文献**：

- Goemans, M. X., & Myung, Y. S. (1993). A catalog of Steiner tree formulations. *Networks*, 23(1), 19--28. 割形式 Steiner MILP 的系统比较——割平面平均 5--15 轮收敛的实证依据（推导 13 引用）。
- Drezner, Z., & Hamacher, H. W. (Eds.). (2004). *Facility Location: Applications and Theory*. Springer. 第 1--3 章（facility location 问题的 MILP 形式化——推导 14 的理论基础）。
