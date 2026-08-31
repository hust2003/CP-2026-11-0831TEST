# 推导 13 — 道路网络度量上的 Steiner 树 MILP 管网拓扑选择

> 对应架构模块：`thermanexus/forge/topology.py` · Steiner MILP 方法 · architecture-overall.md §4.4.1

## 1. 问题的数学结构

### 1.1 问题陈述

推导 10（GIS 驱动管段候选生成）已给出候选管段集 $\mathcal{E}_{\text{cand}}$——zone 质心的 Delaunay 三角化经 GIS 过滤（剔除穿越水体/保护区的边）和道路网络路径长度修正后得到的有向图。$\mathcal{E}_{\text{cand}}$ 回答了"哪些管段可以建"——但未回答"哪些管段应当建"。

本推导给出第二个问题的 MILP 形式化：从 $\mathcal{E}_{\text{cand}}$ 中选择子集 $\mathcal{E}^* \subseteq \mathcal{E}_{\text{cand}}$，使得所有 zone 连通且满足容量约束，最小化年化管段投资成本。既有管段固定保留不参与选择；候选集 $\mathcal{E}_{\text{cand}}$ = Delaunay+GIS 产物中非既有的全部边——允许 zone 对间存在多条不同路由的候选管段，也允许在已有管段的 zone 对间加并行管段扩容。候选集为空（所有 Delaunay 边均已建）则自动跳过。

### 1.2 符号定义

| 符号 | 含义 | 单位 |
|------|------|------|
| $V$ | zone 节点集, $|V| = Z$（典型 4–6, 最大 36） | — |
| $v_0 \in V$ | 根节点（热源主站所在 zone） | — |
| $\mathcal{E}_{\text{cand}}$ | 候选管段集, $|\mathcal{E}_{\text{cand}}| \approx 1.5 Z$–$3 Z$（Delaunay 稀疏性） | — |
| $c_e$ | 管段 $e$ 的年化投资成本（= CRF × capex_per_km × $L_e$）, 其中 $L_e$ 为道路最短路径长度 | kCNY/y |
| $Q_{\max,e}$ | 管段 $e$ 的容量上限（由管径和 ΔT 决定） | MW |
| $d_v$ | 节点 $v$ 的净需求（供给为正, 消费为负）, $\sum_{v} d_v = 0$ | MW |
| $y_e \in \{0, 1\}$ | 管段 $e$ 是否建设 | — |
| $f_e \geq 0$ | 管段 $e$ 上的热流（连续变量, 可双向——通过定义 $f_e$ 为绝对值, 方向由流平衡约束确定） | MW |

### 1.3 与经典 Steiner 树问题的差异

经典 Steiner 树问题：给定终端集 $T \subseteq V$ 和 Steiner 节点候选集 $S \subseteq V \setminus T$，选择边子集连通所有终端，可途经 Steiner 节点。目标：边权重之和最小。

本问题的两个差异：
1. **道路网络度量**：边权重 $c_e$ 是沿道路的管段长度（非欧氏距离）——管段路径受限于道路网络，度量空间是图上的最短路径度量而非欧氏空间。
2. **容量约束**：边不仅有权重，还有容量上限 $Q_{\max,e}$——选择子集后，须存在可行流满足所有需求。此约束将 Steiner 树从纯组合问题升级为网络设计问题（Network Design Problem, NDP）。

## 2. MILP 形式化

### 2.1 目标函数

$$\min \sum_{e \in \mathcal{E}_{\text{cand}}} c_e \cdot y_e$$

其中管段流量成本 $c_{\text{flow},e} \cdot f_e$ 不进入拓扑选择目标——拓扑选择仅决定管段建设成本。流量维度的成本（泵功）在 optimization/ 的运行 LP 中以连续变量处理。

### 2.2 约束

**连通约束（cut formulation）**：

$$\sum_{e \in \delta(S)} y_e \geq 1 \quad \forall S \subset V, S \neq \emptyset$$

其中 $\delta(S)$ 是割 $S$ 的出边集——确保任意非空真子集 $S$ 与 $V \setminus S$ 之间有至少一条管段连接。此约束数量为 $2^Z - 2$——不可全部显式枚举，通过割平面方法动态添加（§3）。

**容量约束**：

$$f_e \leq Q_{\max,e} \cdot y_e \quad \forall e \in \mathcal{E}_{\text{cand}}$$

仅当管段建设（$y_e = 1$）时方可承载流。

**流平衡约束**：

$$\sum_{e \in \delta^+(v)} f_e - \sum_{e \in \delta^-(v)} f_e = d_v \quad \forall v \in V$$

其中 $d_v > 0$ 为供给节点, $d_v < 0$ 为消费节点。方向性由 $y_e$ 连通约束保证——割约束确保流有通路，流平衡约束确保供需匹配。

**关键 zone 冗余约束（源多样性——双电源）**：

对场景 JSON 中标记 `redundancy: r_v`（默认 1）的关键 zone $v_c$，不仅要求 $r_v$ 条边不相交的通路，更要求这些通路终止于**不同的热源站节点**。这比 2-边连通更强——2-边连通的两条通路可能从同一热源引出（主干故障则两路同时失效），源多样性要求每条通路连接不同的独立热源。

令 $\mathcal{S} \subseteq V$ 为热源站节点集（$d_s > 0$）。引入二元变量 $z_{v,s} \in \{0, 1\}$ 表示关键 zone $v$ 是否连接至热源 $s$：

$$\sum_{s \in \mathcal{S}} z_{v,s} \geq r_v \quad \forall v \text{ 满足 } r_v > 1$$

$$z_{v,s} \leq \sum_{e \in \delta(S)} y_e \quad \forall S \subset V \text{ 满足 } v \in S, s \notin S$$

第二条约束确保 $z_{v,s} = 1$ 仅当存在从 $s$ 到 $v$ 的管段通路（即不存在将 $v$ 与 $s$ 分离的零 $y_e$ 割）。$r_v = 2$ 时，MILP 必须为关键 zone 选择至少两条边不相交通路，分别连接**不同**热源站——任一热源站全停或任一条管段故障，关键 zone 仍有一路独立热源通路。$r_v$ 越大，MILP 需启用的热源站和新增管段越多——MILP 自动权衡冗余投资与供热安全。

**对称性破除（可选, 加速求解）**：

$$y_e \leq \sum_{e' \in \delta(v_0)} y_{e'} \quad \forall e \notin \delta(v_0)$$

每条非根邻边必须根节点至少有一条出边——利用根节点对称性减少等价解。

### 2.3 变量规模

| 变量类型 | 数量 | 北京规模 (Z = 36) |
|---------|------|-----------------|
| $y_e$ (二元) | $\vert\mathcal{E}_{\text{cand}}\vert$ | ≤108 (≈3Z) |
| $f_e$ (连续) | $\vert\mathcal{E}_{\text{cand}}\vert$ | ≤108 |
| 割约束（动态） | 10–50 轮 × O(Z³) | 迭代添加 |

总二元变量 ≤108——远小于投资 LP 的 ~40K 连续变量，但与 optimization/ 分离（forge/ 不 import optimization/）。

## 3. 割平面方法

### 3.1 分离算法

割约束数量 $2^Z - 2$（Z = 36 时 ~7 × 10¹⁰）不可全部显式枚举。使用割平面法：

1. 初始构建 LP 松弛模型——无割约束（或仅含单节点割 $\{v\}$ 的基本约束）
2. 求解当前 LP 松弛 → 得 $y_e^*$
3. **分离**——在当前分数解 $y^*$ 构建的图 $G(y^*)$（边权重 = $y_e^*$）中，计算每对节点之间的最小 $y_e^*$-割
4. 若存在节点对 $(u, v)$ 的 min-cut < 1 → 添加违反割约束 $\sum_{e \in \delta(S)} y_e \geq 1$（其中 $S$ 是 min-cut 的源侧）
5. 重复直到无违反割 → $y^*$ 为整数解（连通约束满足）→ MILP 终止

### 3.2 复杂度分析

单轮分离：对每对 $(u, v) \in V^2$ 计算最大流/最小割 → O($Z^2 \cdot Z^3$) = O($Z^5$)（Dinic 算法 O($V^2 E$) 在稀疏图上 ~O($Z^3$)，$Z^2$ 对）。对于 Z = 36：O(36⁵) 不可接受。

**加速策略**：
1. **仅检查根邻节点对**——根 $v_0$ 与每 $v \neq v_0$ 的 min-cut 同时验证所有分割——只需 Z-1 次 max-flow（而非 Z²-1）→ O($Z^4$)
2. **Gomory-Hu 树**——构建 Gomory-Hu 树（O($Z^3$ max-flow））→ 树下所有对的最小割可从树读取 → O($Z^4$)
3. **早期停止**——割平面 10–50 轮在实践中足以达到整数解（Goemans & Myung 1993: Steiner 树割平面平均 5–15 轮收敛）

单轮分离 O($Z^4$) = 36⁴ ≈ 1.68 × 10⁶ → 毫秒级可完成。

### 3.3 求解时间估计

| Z | \|E_cand\| | 割平面轮数 | HiGHS MILP | Gurobi (可选) |
|---|-----------|----------|-----------|-------------|
| 6 (典型北方) | 9–18 | 3–8 | <2 s | 不启用 |
| 12 (典型扩建场景) | 18–36 | 5–10 | 5–15 s | <3 s |
| 36 (北京) | 54–108 | 10–50 | 30–120 s | 5–20 s |

典型改造场景（Z ≤ 6, 全部管段为既有）候选集为空，Steiner 自动跳过。含扩建区域场景（Z ≤ 12, 部分既有 + 部分候选）HiGHS MILP 可接受。北京规模（Z = 36）建议使用 Gurobi/COPT（optional dependency group）加速。

## 4. 道路网络度量的嵌入

管段成本 $c_e$ 使用沿道路的最短路径长度（非欧氏直线距离）——推导 10 的 GIS 过滤管线已确保每条 $e \in \mathcal{E}_{\text{cand}}$ 的 $L_e$ 是道路对齐的：

$$c_e = \text{CRF} \cdot C_{\text{unit}}(D_0(e)) \cdot L_e^{\text{road}}$$

其中 $L_e^{\text{road}} = \text{Dijkstra}(G_{\text{OSM}}, \text{node}_u, \text{node}_v)$——沿 OSM 道路网络的最短路径长度（`osmnx` 计算）。$C_{\text{unit}}(D_0(e))$ 为经济流速初选直径对应的单位长度管段成本（D3 §3.4）。

道路网络度量的嵌入不影响 MILP 结构——$c_e$ 是解的预处理参数，MILP 不感知 $L_e$ 的来源。

## 5. 数值验证计划

合成算例 Z = 6/12/24/36——比较三种方法：

| 方法 | 类型 | 求解器 |
|------|------|--------|
| 全连接（全部 $\mathcal{E}_{\text{cand}}$ 建设） | 基线（上界） | — |
| 最小生成树（MST, Prim 算法, 边权 = $c_e$） | 启发式（下界, 无容量约束） | scipy.sparse.csgraph |
| Steiner MILP（本推导方法） | 精确（容量约束） | HiGHS / Gurobi |

预期：MST 给出成本下界（不考虑容量约束, 可能选容量不足的边——需要运行 LP 才能发现）；全连接给出上界（所有管段都建）；Steiner MILP 在前两者之间——连通且容量可行, 成本最优。

验证指标：(a) Steiner MILP 总成本 vs MST（间隙 <15%）, (b) Steiner MILP 总成本 vs 全连接（节省 ≥30%）, (c) 求解时间 vs Z（验证 §3.3 的扩展规律）。

## 6. 参考与交叉引用

### 算法推导

- 推导 10（GIS 驱动管段候选生成）——$\mathcal{E}_{\text{cand}}$ 的来源, 道路网络路径长度计算方法
- 推导 11（多范式拓扑）——多图并存的全局碳约束
- 推导 04（层级分解误差）——图+树聚合误差

### 外部文献

1. **Goemans, M. X., & Myung, Y. S.** (1993). A catalog of Steiner tree formulations. *Networks*, 23(1), 19–28. DOI: 10.1002/net.3230230104. 割形式 Steiner MILP 的系统比较——割平面平均 5–15 轮收敛的实证依据。

### 内部文档

- `thermanexus/forge/topology.py`——Delaunay+GIS 候选生成 + Steiner MILP 实现（规划中）
- `config/southern_new_build.json`——Steiner MILP 激活的典型场景

---

*本推导用于竞赛报告附录 A.13。Steiner MILP 在 $|V| \leq 36$, $|\mathcal{E}_{\text{cand}}| \approx 3Z$ 的稀疏候选集上通过割平面方法有效求解——割约束动态添加（10–50 轮, 每轮 O(Z⁴) 分离），HiGHS MILP 在 Z ≤ 12 时可在 15 s 内完成，Gurobi/COPT 为 Z = 36 提供加速备份。道路网络度量通过管段成本参数嵌入——MILP 结构不变。*
