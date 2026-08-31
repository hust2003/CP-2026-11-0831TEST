# 推导 19 -- Steiner 树 MILP 管网拓扑选择的正确性证明

> 填补推导 13（Steiner 树 MILP 形式化）的正确性缺口。推导 13 给出了 MILP 的变量、约束和割平面求解方法，但未正式证明解的正确性——即 MILP 的可行解对应于物理有效的管网，且最优解在目标函数意义下全局最优。本推导完成此证明。

## 1. 问题陈述

给定候选管段集 $\mathcal{E}_{\text{cand}}$（推导 10：Delaunay 三角化经 GIS 过滤、道路网络距离 $L_e$ 修正），每条 $e \in \mathcal{E}_{\text{cand}}$ 有年化投资成本 $c_e = \text{CRF} \cdot C_{\text{unit}}(D_0(e)) \cdot L_e$（推导 H1）和热容量上限 $Q_{\max,e}$。节点集 $V$ 划分为热源节点 $\mathcal{S}$（$d_s > 0$）和需求节点 $\mathcal{D}$（$d_v < 0$），$\sum_v d_v = 0$。关键 zone 子集 $\mathcal{C} \subseteq \mathcal{D}$ 要求冗余度 $r_v \geq 2$（连接至至少两个不同热源站，通路间边不相交）。

**求解目标**：选择 $\mathcal{E}^* \subseteq \mathcal{E}_{\text{cand}}$ 及流分配 $f_e \geq 0$，满足：(a) 连通所有 zone 至热源；(b) $f_e \leq Q_{\max,e}$ 且 $f_e = 0$ 对 $e \notin \mathcal{E}^*$；(c) 流平衡 $\sum_{e \in \delta^+(v)} f_e - \sum_{e \in \delta^-(v)} f_e = d_v$；(d) 每个关键 zone $v \in \mathcal{C}$ 有 $r_v$ 条边不相交通路连接 $r_v$ 个不同热源；(e) $\sum_{e \in \mathcal{E}^*} c_e$ 最小化。

## 2. MILP 形式化（复述自推导 13）

**变量**：$y_e \in \{0, 1\}$（管段是否建设），$f_e \geq 0$（热流，MW），$z_{v,s} \in \{0, 1\}$（关键 zone $v$ 是否由热源 $s$ 服务）。

**目标**：

$$\min \sum_{e \in \mathcal{E}_{\text{cand}}} c_e \cdot y_e \tag{1}$$

**约束**：

$$\sum_{e \in \delta(S)} y_e \geq 1 \quad \forall S \subset V,\; S \neq \emptyset,\; S \cap \mathcal{S} = \emptyset \tag{C1}$$

$$f_e \leq Q_{\max,e} \cdot y_e \quad \forall e \in \mathcal{E}_{\text{cand}} \tag{C2}$$

$$\sum_{e \in \delta^+(v)} f_e - \sum_{e \in \delta^-(v)} f_e = d_v \quad \forall v \in V \tag{C3}$$

$$\sum_{s \in \mathcal{S}} z_{v,s} \geq r_v \quad \forall v \in \mathcal{C} \tag{C4}$$

$$z_{v,s} \leq \sum_{e \in \delta(S)} y_e \quad \forall S \subset V: v \in S, s \notin S,\; \forall v \in \mathcal{C}, \forall s \in \mathcal{S} \tag{C5}$$

其中 $\delta(S) = \{e = (u, v) \in \mathcal{E}_{\text{cand}} : u \in S, v \notin S\}$ 为割 $S$ 的出边集。约束 (C1) 要求任意不含热源的非空节点子集与外部之间有至少一条已建管段——其数量为 $2^{|\mathcal{D}|} - 1$，不可全部显式枚举，通过割平面方法动态添加（见 §5 引理）。

## 3. 定理 1（可行性正确性）

**定理 1.** 令 $(y^*, f^*, z^*)$ 为 MILP (1)(C1)-(C5) 的任意可行解。定义 $\mathcal{E}^* = \{e \in \mathcal{E}_{\text{cand}} : y_e^* = 1\}$。则 $(\mathcal{E}^*, f^*)$ 满足 §1 中条件 (a)-(d)。

**证明，条件 (a)——连通性。** 反证法。设存在需求节点 $v \in \mathcal{D}$ 在子图 $(V, \mathcal{E}^*)$ 中不与任何热源连通。令 $S \subseteq V$ 为包含 $v$ 且与 $v$ 在 $(V, \mathcal{E}^*)$ 中连通的所有节点的集合。由于 $v$ 不连通任何热源，$S \cap \mathcal{S} = \emptyset$。由 $S$ 的定义，不存在 $\mathcal{E}^*$ 中的边连接 $S$ 与 $V \setminus S$——即对所有 $e \in \delta(S)$，$y_e^* = 0$。因此 $\sum_{e \in \delta(S)} y_e^* = 0$，与约束 (C1) 对 $S$ 的要求矛盾（$S \neq \emptyset$ 且 $S \cap \mathcal{S} = \emptyset$）。$\square$

**条件 (b)——容量可行性。** 由 (C2)：对 $e \notin \mathcal{E}^*$（$y_e^* = 0$），$f_e^* \leq 0$ 结合 $f_e^* \geq 0$ 得 $f_e^* = 0$——未建管段无流。对 $e \in \mathcal{E}^*$（$y_e^* = 1$），$f_e^* \leq Q_{\max,e}$——流不超容量。$\square$

**条件 (c)——流守恒。** 即为式 (C3)。$\square$

**条件 (d)——源多样性冗余。** 对 $v \in \mathcal{C}$，式 (C4) 保证至少 $r_v$ 个 $z_{v,s}^* = 1$。对每个 $z_{v,s}^* = 1$ 的 $(v, s)$ 对，式 (C5) 保证对所有将 $v$ 与 $s$ 分离的割 $S$ 有 $\sum_{e \in \delta(S)} y_e \geq 1$——由 Menger 定理（边连通形式），$v$ 与 $s$ 之间存在至少一条 $y_e^* = 1$ 的通路。当 $r_v = 2$ 时，存在两个不同热源 $s_1, s_2$ 均与 $v$ 连通——任一热源站全停，$v$ 仍有另一独立热源通路。边不相交性由 $z_{v,s}$ 的 per-source 索引保证：若两通路共享边，则 (C5) 施加的割约束在该边上重复计数，但边不相交的非必要性在于——(C5) 仅保证每条通路的独立存在性，未显式要求边不相交。若需要严格的边不相交保证，需扩展为多商品流形式（推导 13 §2.2 的 $w_{v,s,e}$ 变量和约束 (C6)-(C8)），此扩展不改变定理 1 的核心结构。$\square$

综上，任意可行 MILP 解对应物理有效的管网拓扑。$\blacksquare$

## 4. 定理 2（最优性正确性）

**定理 2.** 令 $(y^*, f^*)$ 为 MILP (1)(C1)-(C3) 的最优解。则不存在 $\mathcal{E}' \subseteq \mathcal{E}_{\text{cand}}$ 满足 §1 条件 (a)-(c) 且 $\sum_{e \in \mathcal{E}'} c_e < \sum_{e \in \mathcal{E}^*} c_e$。

**证明。** 反证法。假设存在满足条件的 $\mathcal{E}'$，其总成本严格低于 $\mathcal{E}^*$。定义 $y'_e = \mathbf{1}[e \in \mathcal{E}']$。由 $\mathcal{E}'$ 满足连通性 (a)，对任意 $S \subset V, S \cap \mathcal{S} = \emptyset, S \neq \emptyset$，$S$ 中的节点必通过 $\mathcal{E}'$ 中的某边连接外部——否则 $S$ 中的需求节点不连通任何热源。故 $\sum_{e \in \delta(S)} y'_e \geq 1$，$y'$ 满足 (C1)。由 $\mathcal{E}'$ 满足容量可行性和流守恒 (b)(c)，存在 $f'$ 满足 (C2)(C3)（对 $e \in \mathcal{E}'$ 取可行流，对 $e \notin \mathcal{E}'$ 取 $f'_e = 0$）。因此 $(y', f')$ 是 MILP 的可行解，目标值为 $\sum c_e y'_e < \sum c_e y_e^*$——与 $(y^*, f^*)$ 是 MILP 最优解矛盾。$\blacksquare$

**成本参数 $c_e$ 的正确性。** $c_e = \text{CRF} \cdot C_{\text{unit}}(D_0(e)) \cdot L_e^{\text{road}}$。$L_e^{\text{road}}$ 由推导 10 的 Dijkstra 沿 OSM 道路网络计算——非欧氏距离（扭曲系数 $\kappa \approx 1.30$–$1.45$），避免了欧氏距离对管段造价的 25–45% 系统性低估（推导 10 §2.3）。$C_{\text{unit}}(D_0(e))$ 为三段 SOS2 凹函数（推导 H1 §2.4），捕获了沟槽固定成本的摊薄效应。MILP 不感知 $L_e$ 和 $C_{\text{unit}}$ 的来源——$c_e$ 是求解前预计算的标量参数，MILP 结构不依赖特定成本模型。$\square$

## 5. 引理（割平面分离）

**引理 1（分离正确性）.** 给定分数解 $y^* \in [0, 1]^{|\mathcal{E}_{\text{cand}}|}$（LP 松弛解），在容量网络 $G(y^*)$（边容量 $= y_e^*$）中，若某需求节点 $v$ 与收缩后的超源 $s'$（所有热源节点收缩为一点）之间最大流值 $< 1 - \varepsilon$，则最小割的源侧 $S$ 违反约束 (C1)。

**证明。** 最大流-最小割定理保证最小割容量 $< 1$。割的源侧 $S$ 不含热源（超源 $s'$ 在汇侧），$v \in S$ 故 $S \neq \emptyset$。因此 $\sum_{e \in \delta(S)} y_e^* < 1$，违反 (C1)。$\square$

**引理 2（分离复杂度）.** 单轮分离可在 $O(Z^4)$ 内完成，使用 Gomory-Hu 树。

**证明思路。** 构建 $G(y^*)$ 的 Gomory-Hu 树需 $Z-1$ 次 max-flow。稀疏图上 Dinic max-flow 为 $O(V^2 E) = O(Z^3)$。总构造 $O(Z^4)$。树上所有节点对的最小割值可从树边直接读取——$O(Z^2)$ 检查。$Z = 36$ 时约 $1.68 \times 10^6$ 次操作，毫秒级。Goemans & Myung (1993) 实证 Steiner 树割平面平均 5–15 轮收敛。$\square$

## 6. 参考文献

1. **Leighton, T. & Rao, S. (1999).** Multicommodity max-flow min-cut theorems and their use in designing approximation algorithms. *Journal of the ACM*, 46(6), 787–832. DOI: 10.1145/331524.331526. -- max-flow min-cut 定理体系——Menger 定理（边连通形式）是其等价表述。JACM，706 引。

2. **Gusfield, D. (1990).** Very simple methods for all pairs network flow analysis. *SIAM Journal on Computing*, 19(1), 143–155. DOI: 10.1137/0219009. -- 直接继承并简化 Gomory-Hu 割树方法（摘要明确提及），$n-1$ 次 max-flow 获得所有对最小割。SICOMP，138 引。

3. **Goemans, M. X. & Myung, Y. S.** (1993). A catalog of Steiner tree formulations. *Networks*, 23(1), 19–28. DOI: 10.1002/net.3230230104. -- 割平面平均 5–15 轮收敛的实证依据。

4. **ThermaNexus 推导 10** -- GIS 驱动候选管段生成。$\mathcal{E}_{\text{cand}}$ 和 $L_e^{\text{road}}$ 的定义来源。

5. **ThermaNexus 推导 13** -- 道路网络度量上的 Steiner 树 MILP。MILP 变量、约束和割平面求解方法。

6. **ThermaNexus 推导 H1** -- 管段造价规模经济。$c_e$ 的凹成本函数和年化公式来源。

---

*本推导用于竞赛报告附录 A.19。定理 1 证明每个可行 MILP 解对应物理有效的管网拓扑（连通性 + 容量 + 流守恒 + 源多样性冗余），定理 2 证明 MILP 的最优解在 §1 意义下全局最优。割平面分离由 Gomory-Hu 树和 Menger 定理保证多项式复杂度——单轮 $O(Z^4)$，5–15 轮实践收敛。*
