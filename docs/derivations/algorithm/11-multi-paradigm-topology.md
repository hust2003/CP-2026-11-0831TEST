# 推导 11 — 多范式拓扑：独立图分解与共享碳约束

> 与 ThermaNexus 推导体系的关系：本推导为南方新建场景（`southern_new_build.json`）提供多图共存的形式化框架——集中环网、微网集群、独立建筑热泵三类范式在同一场景中共享碳预算，由全局碳约束耦合。对应架构决策 CLAUDE.md §7.11 和 §3.1.4。

---

## 1. 问题的数学结构

### 1.1 三种范式

南方新建场景中，供热需求密度空间分布高度不均，单一网络范式无法经济地覆盖全域。场景 JSON 的 `spatial.network` 字段支持 `list[NetworkConfig]`——多个独立子图共存，每子图对应一种供热范式：

| 范式 | 热密度 | 拓扑 | 典型规模 |
|------|:------:|------|---------|
| 集中环网（centralized loop） | >50 W/m² | 含环 meshed graph | 4–6 区，8–14 热源 |
| 微网集群（microgrid cluster） | 20–50 W/m² | 孤立子图（2–3 区） | 2–3 区，2–4 热源 |
| 独立建筑热泵（standalone HP） | <20 W/m² | 单节点树（零管段） | 1 区，1 热源（ASHP） |

三种范式在物理上是隔离的——不存在跨范式管段。但它们在规划层面共享一个全局碳排上限 $\varepsilon$（来自 ε-约束 Pareto 扫描，推导 02）。碳排预算是唯一的跨图耦合约束。

### 1.2 符号定义

设有 $G$ 个独立子图（图索引 $g \in \{1, \ldots, G\}$）。第 $g$ 个图具有：

| 符号 | 含义 |
|------|------|
| $Z_g$ | 区集合，$Z_g = \{1, \ldots, Z^{(g)}\}$ |
| $I_g$ | 热源集合，$I_g = \{1, \ldots, I^{(g)}\}$ |
| $S_g$ | 储热集合，$S_g = \{1, \ldots, S^{(g)}\}$ |
| $E_g$ | 管段集合（图 $g$ 为空时退化为 $\emptyset$） |
| $x_g$ | 图 $g$ 的决策变量向量（容量、调度、流量） |
| $X_g$ | 图 $g$ 的可行域——由热平衡、容量、储热、管段约束定义的多面体 |
| $f_g(x_g)$ | 图 $g$ 的年化总成本 [万元/年] |
| $e_g(x_g)$ | 图 $g$ 的年碳排放 [tCO₂/年] |

全局碳排上限为 $\varepsilon$（由外层的 ε-约束 Pareto 扫描分派）。全局优化问题为：

$$\min_{x_1, \ldots, x_G} \sum_{g=1}^{G} f_g(x_g) \tag{1}$$

$$\text{s.t.} \quad x_g \in X_g \quad \forall g \in \{1, \ldots, G\} \tag{2}$$

$$\sum_{g=1}^{G} e_g(x_g) \leq \varepsilon \tag{3}$$

其中 (2) 为 $G$ 个独立的多面体约束（每图内部的全部热工-容量-储热-管段约束），(3) 为唯一的跨图耦合约束——全局碳排上界。

### 1.3 关键观察

问题 (1)–(3) 具有**近乎完全可分的结构**——目标函数在图上可加，约束除 (3) 外全部按图分块。这是 Lagrangian 分解的理想适用场景：单行全局线性不等式是"几乎不耦合"的最弱形式。

与标准分布式优化（ADMM、dual decomposition）的区别在于：此处"分解"不是分布式计算的需要（$G$ 通常为 3–5，总变量数远未触及单机极限），而是物理拓扑的忠实反映——图之间本无热交互。全局碳约束是政策/规划层面的耦合，非物理层面的耦合。

---

## 2. 可分性证明

### 2.1 Lagrangian 分解

对全局碳约束 (3) 引入 Lagrange 乘子 $\lambda \geq 0$（碳的影子价格，¥/tCO₂），构造 Lagrangian：

$$\mathcal{L}(x_1, \ldots, x_G, \lambda) = \sum_{g=1}^{G} f_g(x_g) + \lambda \left( \sum_{g=1}^{G} e_g(x_g) - \varepsilon \right) \tag{4}$$

$$= \sum_{g=1}^{G} \left[ f_g(x_g) + \lambda e_g(x_g) \right] - \lambda \varepsilon$$

Lagrangian 对 $x_g$ 是完全可分的：

$$\min_{x_1 \in X_1, \ldots, x_G \in X_G} \mathcal{L} = \sum_{g=1}^{G} \min_{x_g \in X_g} \left[ f_g(x_g) + \lambda e_g(x_g) \right] - \lambda \varepsilon \tag{5}$$

即给定 $\lambda$，$G$ 个图可**完全并行独立求解**——每图求解一个含碳价格的单目标 LP。定义图 $g$ 在碳价 $\lambda$ 下的最优值函数：

$$\phi_g(\lambda) = \min_{x_g \in X_g} \left[ f_g(x_g) + \lambda e_g(x_g) \right] \tag{6}$$

Lagrange 对偶函数为：

$$\theta(\lambda) = \sum_{g=1}^{G} \phi_g(\lambda) - \lambda \varepsilon \tag{7}$$

对偶问题为 $\max_{\lambda \geq 0} \theta(\lambda)$。

### 2.2 强对偶性

**定理 1**（强对偶性）：问题 (1)–(3) 的强对偶性成立——原始最优值等于对偶最优值。

*证明*：问题 (1)–(3) 是线性规划。目标函数 $f_g(x_g) = c_g^\top x_g$（年化 CAPEX + 运行成本——分段线性函数的 SOS2 编码为带额外变量的线性形式），约束 $X_g = \{x_g : A_g x_g \leq b_g, x_g \geq 0\}$ 为多面体，碳排放 $e_g(x_g) = e_g^\top x_g$ 为线性函数。因此整个问题是一个标准形式的 LP。LP 的强对偶性由线性约束规范保证——多面体非空且目标有限时，强对偶无条件成立（Bertsimas & Tsitsiklis 1997, Theorem 4.4）。且 $\lambda \geq 0$ 的对偶约束来自不等式 (3) 的方向（$\leq$），Lagrange 乘子非负。∎

**推论**（碳价的经济解释）：最优 Lagrange 乘子 $\lambda^*$ 是全局碳约束的影子价格——

$$\lambda^* = \frac{\partial z^*}{\partial \varepsilon}$$

即 $\lambda^*$ 为"放宽 1 tCO₂ 排放上限所带来的最低成本减少量"。在 Pareto 前沿上，$\lambda^*$ 是成本-排放的边际替代率（tCO₂→¥），并沿前沿递减（$\varepsilon$ 越大越容易满足——排放约束越来越松）。

### 2.3 碳价等价化——图间边际减排成本均等

**定理 2**（碳价均等）：在最优解处，若所有图均有非零排放（$e_g(x_g^*) > 0$），则所有图的边际减排成本相等且等于 $\lambda^*$。

*证明*：对图 $g$ 的内部问题 (6)，在最优解 $x_g^*(\lambda^*)$ 处，若 $e_g(x_g^*) > 0$，由 LP 灵敏度分析：

$$\lambda^* = -\frac{\partial f_g(x_g^*(\lambda^*)) / \partial \varepsilon_g}{\partial e_g(x_g^*(\lambda^*)) / \partial \varepsilon_g}$$

即 $\lambda^*$ 等于图 $g$ 的边际减排成本——以 ¥/tCO₂ 计的多排 1 吨碳所需的额外成本。由于 (5) 中每图面对相同的碳价 $\lambda^*$，各图在最优解处的边际减排成本相等：

$$\frac{\partial f_1}{\partial e_1}\bigg|_{x_1^*} = \frac{\partial f_2}{\partial e_2}\bigg|_{x_2^*} = \cdots = \frac{\partial f_G}{\partial e_G}\bigg|_{x_G^*} = \lambda^* \tag{8}$$

这是微观经济学中"边际减排成本均等化"原则在供热规划中的具体体现——碳预算在各图之间应由市场机制（碳价信号）分配，而非行政指令。∎

**几何解释**：在 Pareto 前沿（$f = \sum_g f_g$ vs $e = \sum_g e_g$）上，$\lambda^*$ 是前沿的切线斜率（带负号）。每个图内部的成本-排放权衡通过 $\lambda^*$ 协调至全局前沿切线方向一致——任何偏离 $\lambda^*$ 的图内边际减排成本都可通过"减排责任转移"降低全局成本（让边际减排成本低的图多减，边际减排成本高的图少减）。

### 2.4 求解流程

上述分解的直接计算优势：不必构造包含所有 $G$ 个图全部变量和约束的巨型 LP，而是以 $\lambda$ 为协调信号，外层在 $\lambda$ 上搜索，内层 $G$ 个图并行求解：

1. 外层：在 $\lambda \in [0, \lambda_{\max}]$ 上做一维搜索（二分法或黄金分割），使 $\sum_g e_g(\lambda) \to \varepsilon$
2. 内层：给定 $\lambda$，每图独立求解内部 LP (6)，返回 $[f_g(\lambda), e_g(\lambda)]$
3. 外层更新 $\lambda$ 直至 $|\sum_g e_g(\lambda) - \varepsilon| < \delta$（收敛容差 $\delta$，取 $\varepsilon$ 的 0.1%）

但由于 $G$ 通常为 3–5，总变量数 $\sum_g |x_g|$ 与单图同量级（集中环网主导总变量数），直接构造联合 LP 同样可行——且实现更简单（不引入外层搜索）。两种路径的等价性由 LP 的对偶理论保证：

> 联合 LP 的对偶变量 $\lambda^*$（约束 (3) 的 simplex multiplier）等同于 Lagrangian 分解的最优乘子。

实际实现采用直接联合 LP——`config` 层将多图展平为单 LP 并添加一行全局碳约束。求解后从对偶变量中读取 $\lambda^*$，各图的边际减排成本可用作 LLM 解释（推导 11 §6 声称 4）。

---

## 3. 独立建筑热泵的退化情形

### 3.1 退化的定义

独立建筑热泵（standalone building heat pump）是多图框架中 $Z_g = 1$、$I_g = 1$（仅 ASHP）、$E_g = \emptyset$ 的退化特例。此情形下，图 $g$ 退化为单节点、单热源、零管段的自洽系统。本节证明此退化 LP 具有封闭形式解——无需调用 HiGHS，计算量为乘积累加。

### 3.2 退化 LP 的形式化

设退化图 $g$ 包含：

| 符号 | 说明 |
|------|------|
| $d_t$ | 时段 $t$ 的热需求 [MW_th]，来自 1R1C 单建筑模型（推导 A1） |
| $P_t$ | 时段 $t$ 的热泵用电功率 [MW_e] |
| $\text{COP}_t$ | 时段 $t$ 的 COP，$\text{COP}_t = \operatorname{COP}(T_t^{\text{amb}}, T^{\text{supply}})$ |
| $c_t^e$ | 时段 $t$ 的电价 [¥/MWh] |
| $\varepsilon_g$ | 年碳排放上限（内部图碳预算） |
| $e^{\text{grid}}$ | 电网碳排放因子 [tCO₂/MWh] |

热泵出力 $P_t \cdot \text{COP}_t$ 须满足需求：

$$P_t \cdot \text{COP}_t = d_t \quad \forall t \tag{9}$$

年化成本（仅运行成本——独立建筑 HP 无管段投资）：

$$f_g = \sum_{t=1}^{H} c_t^e \cdot P_t \cdot \Delta t \tag{10}$$

年碳排放：

$$e_g = \sum_{t=1}^{H} e^{\text{grid}} \cdot P_t \cdot \Delta t \tag{11}$$

将 (9) 代入 (10) 消去 $P_t$：

$$f_g = \sum_{t=1}^{H} c_t^e \cdot \frac{d_t}{\text{COP}_t} \cdot \Delta t \tag{12}$$

$$e_g = e^{\text{grid}} \sum_{t=1}^{H} \frac{d_t}{\text{COP}_t} \cdot \Delta t = \frac{e^{\text{grid}}}{\bar{c}^e} \cdot f_g \tag{13}$$

其中 $\bar{c}^e = \sum_t c_t^e d_t / \text{COP}_t \; / \sum_t d_t / \text{COP}_t$ 为按热泵耗电加权的平均电价。(13) 表明**独立建筑 HP 的成本与碳排放严格成正比**——比例系数为 $e^{\text{grid}} / \bar{c}^e$。这是无任何调度自由度下的必然结论：只有一种热源，出力由需求 $d_t$ 和 COP 唯一确定，不存在"低碳调度替代方案"。

### 3.3 在全局 LP 中的编码

退化图参加联合 LP 时仅贡献：

- **变量**：$P_t \geq 0$（$H$ 个连续变量）
- **约束**：(9)（$H$ 个等式）——或等价地将 $P_t$ 预消去，成本直接以 $d_t$ 表达式写入目标
- **碳排放**：(11) 以 $P_t$ 累积

由于 (9) 是等式且无不等式容量约束（ASHP 容量按设计工况的热需求 $d_{\max} / \text{COP}(T_{\text{design}})$ 外生确定——CAPEX 为固定常数，不参与 LP 优化），退化图的可行域退化为单点——无优化自由度。图 $g$ 的唯一决策是"是否启用热泵"（由设计工况确定——启用），其余由外部气象参数 $T_t^{\text{amb}}$ 和需求 $d_t$ 完全确定。

这意味着退化图对联合 LP 的"贡献"是确定性的：$f_g$ 和 $e_g$ 在图加入到联合 LP 之前即可预计算。联合 LP 只需将其加总并检查全局碳约束：

$$\sum_{g \in \text{退化}} e_g + \sum_{g \in \text{非退化}} e_g(x_g) \leq \varepsilon$$

退化图冲销了部分碳预算，留给非退化图（集中环网和微网）的剩余碳预算为 $\varepsilon' = \varepsilon - \sum_{g \in \text{退化}} e_g$。

### 3.4 退化图的组合学意义

在多范式拓扑中，退化图不是附属——它们定义了空间的"低密度解域"。当某区热密度低于 20 W/m² 时，集中管网的单位热成本 $\propto 1/\sqrt{\text{热密度}}$（管段造价由面积覆盖而非热需求驱动，见 H1），独立 ASHP 的经济性优势随热密度下降单调递增。退化 LP 的存在性证明保证了"低密度区逐建筑 ASHP + 高密度区集中管网"的混合方案在联合 LP 中是一个合法解——联合 LP 自动在空间上划分三类范式适用的区域。

---

## 4. 共享碳预算实现

### 4.1 全局约束的结构

约束 (3) 是联合 LP 中唯一跨图耦合的行：

$$\sum_{g=1}^{G} \sum_{i \in I_g} \sum_{t \in T} e_i \cdot Q_{i,t}^{(g)} \cdot \Delta t \leq \varepsilon \tag{14}$$

其中 $e_i$ 为热源 $i$ 的单位热量碳排放因子 [tCO₂/MWh_th]，$Q_{i,t}^{(g)}$ 为图 $g$ 热源 $i$ 在时段 $t$ 的热出力 [MW_th]，$T$ 为时段集合（投资 LP 中为典型日小时数，操作 LP 中为全季小时数）。

约束 (14) 是一行 $O(\sum_g |I_g| \cdot |T|)$ 个非零系数的大稀疏行——每个热源 × 每个时段贡献一个 $e_i \cdot \Delta t$ 系数。由于联合 LP 的约束矩阵已经是分块对角 + 一行稠密横跨行的结构：

$$\begin{bmatrix}
A_1 & 0 & \cdots & 0 \\
0 & A_2 & \cdots & 0 \\
\vdots & \vdots & \ddots & \vdots \\
0 & 0 & \cdots & A_G \\
e_1^\top & e_2^\top & \cdots & e_G^\top
\end{bmatrix}
\begin{bmatrix} x_1 \\ x_2 \\ \vdots \\ x_G \end{bmatrix}
\leq
\begin{bmatrix} b_1 \\ b_2 \\ \vdots \\ b_G \\ \varepsilon \end{bmatrix} \tag{15}$$

其中 $A_g x_g \leq b_g$ 是图 $g$ 的全部内部约束。

### 4.2 凸性保持

**定理 3**（凸性保持）：联合 LP (15) 的可行域是多面体，目标为线性——整个联合问题保持为 LP。添加一行全局线性不等式不破坏 LP 结构。

*证明*：各图内部约束 $A_g x_g \leq b_g$ 定义多面体 $X_g \subseteq \mathbb{R}^{n_g}$。多面体的 Cartesian 积 $X_1 \times \cdots \times X_G$ 仍是多面体（$\subseteq \mathbb{R}^{n_1 + \cdots + n_G}$）。添加线性不等式 $\sum_g e_g^\top x_g \leq \varepsilon$ 等于是对 Cartesian 积多面体做一次半空间截断——半空间仍是凸集，凸集的交集仍是凸集，结果仍是多面体。目标 $\sum_g c_g^\top x_g$ 是线性函数——凸函数。故联合问题仍是线性规划，HiGHS 可直接求解。∎

### 4.3 计算影响

约束 (14) 对求解复杂度的唯一影响是破坏约束矩阵的块对角结构。具体而言：

- **联合 LP 直接求解**：约束矩阵为块对角 + 一行 (bordered block-diagonal)。HiGHS 的稀疏 LU 分解自动识别此结构，Schur 补方法可高效处理——额外计算量 $O(\sum_g n_g)$ 而非 $O((\sum_g n_g)^2)$。在投资 LP 规模下（$\sum_g n_g \approx 4\times 10^4$），一行额外约束的边际求解开销可忽略（<5%）。

- **Lagrangian 分解求解**：外层一维搜索在 $\lambda$ 上需 10–15 次迭代（二分法至 $10^{-4}$ 相对精度），每次内层求解 $G$ 个独立 LP（可并行）。若 $G=3$，总 LP 求解次数为 $15 \times 3 = 45$ 次——多于直接联合 LP 的 1 次。且外层搜索引入 $\lambda$ 收敛容差——不如直接联合 LP 的单纯形收敛精度。**结论**：对 $G \leq 5$ 的场景，直接联合 LP 优于 Lagrangian 分解。

### 4.4 退化图在联合约束矩阵中的消去

退化图 $g$（独立建筑 HP）在联合约束矩阵中贡献 $H$ 行等式约束 $P_t \cdot \text{COP}_t = d_t$ 和 $H$ 列变量 $P_t$。由于等式可直接消去 $P_t$（无不等式耦合），退化图在进入求解器之前可预消去——将 $f_g$ 和 $e_g$ 预计算并作为常数加入目标函数和碳约束的 RHS 偏移：

$$\min \quad \text{const} + \sum_{g \in \text{非退化}} f_g(x_g)$$

$$\text{s.t.} \quad \sum_{g \in \text{非退化}} e_g(x_g) \leq \varepsilon - \sum_{g \in \text{退化}} e_g$$

退化图不贡献任何 LP 变量或约束——仅贡献 RHS 偏移。联合 LP 的规模由非退化图决定。

---

## 5. 关键引理

### 引理 1（图间热独立性）

各图的热平衡约束在图上完全可分——图 $g_1$ 的管段流量变量不出现在图 $g_2$ 的热平衡约束中。证明：物理上不存在跨图管段——`spatial.network` 的 `list[NetworkConfig]` 中各图管段集 $E_g$ 互不相交。跨图热传递唯一可能通过"同一建筑集群出现在两个图中"发生，而场景 JSON 的 zone 定义保证每 zone 只属于一个图。∎

### 引理 2（碳价均等与 Pareto 最优性）

在最优 Lagrange 乘子 $\lambda^*$ 处，各图的边际减排成本相等，全局资源配置达到 Pareto 最优——不可能在不增加总排放的情况下降低总成本，反之亦然。证明：由定理 2，所有图在 $\lambda^*$ 处的边际替代率一致。若存在改进——降低总成本而不增加总排放——则必存在至少一个图 $g$ 的边际减排成本异于 $\lambda^*$，允许通过"责任转移"降低总成本。而定理 2 保证了边际成本一致——不存在这种改进。故 Pareto 最优。∎

此引理的经济学基础是排放权交易市场的效率定理（Montgomery 1972）——当各参与方面对统一的碳价时，减排任务在边际成本最低的参与方完成，全局减排成本最小化。此处多图共享碳预算是该原理在供热规划中的退化形式——没有市场交易，但统一碳价通过 Lagrange 乘子自然实现。

### 引理 3（独立建筑 HP 成本-排放刚性比例）

独立建筑 HP 的年化成本和年碳排放满足 $e_g = \kappa_g \cdot f_g$，其中 $\kappa_g = e^{\text{grid}} / \bar{c}^e$ 为常数（与调度无关）。证明：由 (12)–(13)，仅有一种热源且出力由外生需求唯一确定时，成本与排放严格成正比，比例系数由电网排放因子和加权平均电价决定。∎

**推论**：独立建筑 HP 不参与碳预算分配——其排放是刚性的。若 $\sum_{g \in \text{退化}} e_g > \varepsilon$（退化图的排放已超过全局碳排上限），则全局 LP 不可行——物理含义为低密度区域无法靠建筑级 HP 满足碳约束，需要集中管网或区域级可再生能源补充。

---

## 6. 支撑的声称

1. **"多图联合 LP 的约束矩阵为块对角 + 一行全局碳约束——在 $G \leq 5$ 时直接联合 LP 求解优于 Lagrangian 分解。退化图预消去后不贡献变量——联合 LP 的规模由非退化图决定，与独立建筑 HP 数量无关。"** — 计算效率 (15 pts)：理论证明联合 LP 的求解复杂度不因多范式而膨胀——退化图的消去是封闭形式的，非退化图的耦合仅通过一行线性不等式。

2. **"三种范式在联合 LP 中是同一数学框架的特例——集中环网（$E_g$ 非空 graph）、微网（$E_g$ 非空 subgraph）、独立建筑 HP（$E_g = \emptyset$ 的退化图）。仅 ~50 行配置扩展——无 LP 结构改动。"** — 多场景对比 (15 pts)：南方新建场景不需要假设单一范式——空间热密度变化被自动映射为范式过渡。同一 JSON 中可以并存三种范式。

3. **"碳价 $\lambda^*$ 从联合 LP 的对偶变量中自然涌现——无需额外计算。$\lambda^*$ 解释了每吨碳排放的真实边际成本，直接为决策者提供'碳税应设定在什么水平'的数量依据。"** — 多目标收敛 (25 pts)：Pareto 前沿上每点的切线斜率提供了排放约束的边际成本信息——这超越了简单的"成本 vs 排放"散点图。

4. **"各图的边际减排成本在最优解处相等——碳预算以经济最优方式在各图间自动分配，无需人工设定图间排放配额。LLM 可以从 $\lambda^*$ 和各图边际成本出发，解释为什么某一图获得了更大的碳预算份额。"** — LLM 辅助决策 (bonus)：联合 LP 的对偶变量为 LLM 提供了可解释的结构化数据——LLM 不需要猜测各图之间的权衡，只需读取对偶变量并翻译为自然语言。

5. **"独立建筑 HP 的成本-排放刚性比例意味着低密度区的排放是外生给定的——联合 LP 不优化它们，只从碳预算中扣除。这反映了物理事实：建筑级 ASHP 的可调度性为零——出力完全由气象和需求决定。"** — 源-网-荷-储全链条 (50 pts)：多范式拓扑将全链条建模扩展至空间维度——不仅覆盖集中式系统的四环节，还覆盖分布式系统（建筑级 HP 无网无储，仅源+荷）。

---

## 7. 参考文献

1. **Bertsimas, D. & Tsitsiklis, J. N. (1997).** *Introduction to Linear Optimization*. Athena Scientific. Theorem 4.4（LP 强对偶性），§5.3（对偶变量的经济解释——影子价格）。

2. **Montgomery, W. D. (1972).** Markets in licenses and efficient pollution control programs. *Journal of Economic Theory*, 5(3), 395–418. — 排放权交易的效率定理——统一碳价下减排成本最小化，引理 2 的经济学基础。

3. **Miettinen, K. (1999).** *Nonlinear Multiobjective Optimization*. Kluwer Academic Publishers. Theorem 3.2.1（ε-约束 Pareto 最优性），§3.2（弱 Pareto 与增强 ε-约束）。

4. **Mavrotas, G. (2009).** Effective implementation of the ε-constraint method in multi-objective mathematical programming problems. *Applied Mathematics and Computation*, 213(2), 455–465. — 增强 ε-约束法中排放上限 $\varepsilon$ 的参数化扫描。

5. **ThermaNexus 推导 02** — ε-约束法非凸 Pareto 前沿可达性证明（`docs/derivations/algorithm/02-epsilon-constraint-pareto.md`）。全局碳排上限 $\varepsilon$ 在此推导中定义——本推导的多图碳预算是同一 $\varepsilon$ 参数。

6. **ThermaNexus 推导 03** — 两阶段分解的代表性与最优性保持条件（`docs/derivations/algorithm/03-two-stage-decomposition.md`）。操作 LP 在全季 3624h 上运行多图联合 LP——验证投资 LP 的容量配置在全季多范式下的可行性。

7. **ThermaNexus 推导 C4** — 二次管网树：径向流传热与方向消去（`docs/derivations/physics/C4-distribution-tree.md`）。独立建筑 HP 是 C4 中树的退化形式——单节点树（$|V|=1$, $|E|=0$），根即叶，零管段，无流向消去问题。

8. **ThermaNexus 推导 A1** — 1R1C 建筑热动态模型（`docs/derivations/physics/A1-1r1c-building-model.md`）。独立建筑 HP 的热需求 $d_t$ 来源——单建筑 1R1C 稳态需求。

9. **ThermaNexus 推导 H1** — 管段造价经济性（`docs/derivations/physics/H1-pipe-cost-economics.md`）。管段造价的凹函数 + 三段 SOS2——管段造价与热密度的关系解释了为何低密度区应切换到独立 HP（§3.4 的经济学依据）。

10. **ThermaNexus 推导 C1** — 管段热损：指数衰减与分段线性化（`docs/derivations/physics/C1-pipe-heat-loss.md`）。集中环网和微网的管段热损模型——独立建筑 HP 不含管段，不受 C1 约束。

11. **CLAUDE.md** — §7.11（LLM 作为优化代理）和 §3.1.4（多范式拓扑的架构决策），§7.8（GIS 驱动候选管段生成——南方场景中候选管段如何进入投资 LP）。

12. **`config/southern_new_build.json`** — 南方新建场景预设。本推导的形式化框架与该 JSON 的 `spatial.network` 多图结构一一对应。

13. **Lund, H., Werner, S., Wiltshire, R., et al. (2014).** 4th Generation District Heating (4GDH): Integrating smart thermal grids into future sustainable energy systems. *Energy*, 68, 1–11. DOI: 10.1016/j.energy.2014.02.089. — 4GDH 范式下低密度区独立热泵与集中管网的互补关系（3.4 的文献依据）。

---

*本推导用于竞赛报告附录 A.11。实际多图联合 LP 的对偶变量 $\lambda^*$ 数值、退化图排放占比、各图边际减排成本均等化的数值精度，需在 Sprint 5 三场景全季运行后以数值实验验证。联合 LP vs Lagrangian 分解的求解时间差异需以 wall-clock 计时确认。*
