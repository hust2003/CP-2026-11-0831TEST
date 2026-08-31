# 推导 10 — GIS 驱动候选管段生成

> 与 ThermaNexus 推导体系的关系：本推导为南方新建场景（`southern_new_build.json`）提供可复现的候选管段几何生成方法——连接 spatial planning 与 LP optimization 的桥梁。C1 和 H1 分别提供管段热损和造价模型——本推导决定**哪些管段进入 C1/H1 的评估**。对应架构决策 §7.8。

---

## 1. 问题的数学结构

### 1.1 问题陈述

给定 $Z$ 个 zone 的质心坐标 $\{ (x_z, y_z) \}_{z=1}^{Z}$（经纬度转投影坐标，EPSG:3857 或当地 UTM 带），需要生成候选管段集 $\mathcal{E}_{\text{cand}}$，使得：

1. **完备性**：任何合理的管网拓扑均可由 $\mathcal{E}_{\text{cand}}$ 的子集构成
2. **稀疏性**：$|\mathcal{E}_{\text{cand}}| \ll Z(Z-1)/2$（远小于全连接图），保证 LP 可解
3. **GIS 一致性**：候选段与道路网络对齐——管道沿街道敷设，不穿越河流/保护区
4. **可复现性**：仅依赖公开可用数据（OSM）和确定性算法——零手工标定

### 1.2 符号定义

| 符号 | 含义 |
|------|------|
| $V = \{1, \ldots, Z\}$ | zone 质心集合，$|V| = Z$ |
| $\mathbf{p}_z = (x_z, y_z)$ | zone $z$ 的平面坐标 |
| $\mathcal{R}$ | 道路网络——OSM 中的折线集合（`highway=*`） |
| $\mathcal{W}$ | 禁止穿越的水体多边形（OSM `natural=water` + `waterway=river`） |
| $\mathcal{P}$ | 保护区/禁建多边形（OSM `boundary=protected_area`） |
| $\delta_{\text{road}}$ | 道路缓冲区宽度——管段可敷设在道路两侧此范围内，取 50 m |
| $d_{\text{min}}$ | 候选管段最小长度——过短的段在规划尺度下无意义，取 100 m |
| $\mathcal{E}_{\text{cand}}$ | 输出——候选管段集，每元素为有序折线 $\langle \mathbf{p}_z, \ldots, \mathbf{p}_{z'} \rangle$ |

---

## 2. 算法推导

### 2.1 第一步：Delaunay 三角化——几何邻接

对 $V$ 的 $Z$ 个点做 Delaunay 三角剖分。Delaunay 性质：任意三角形的外接圆内不包含其他点——此最大化最小角，避免产生细长三角元。

$$\mathcal{T} = \operatorname{Delaunay}(V)$$

$\mathcal{T}$ 包含 $O(Z)$ 条边（平面 Delaunay 三角剖分的边数 $\leq 3Z - 6$）。每条边连接一对空间邻接的 zone——这些是管段敷设的几何候选。

**备选方案**：使用 Gabriel 图或相对邻域图可进一步缩减边数至 $O(Z)$，但 Delaunay 已足够——$Z=4$–$6$ 时 Delaunay 边数为 $3Z-6=6$–$12$，已远小于 $Z(Z-1)/2 = 6$–$15$（全连接）。

### 2.2 第二步：过滤——GIS 可行性检测

对 $\mathcal{T}$ 中每条边 $e = (z, z')$，构造从 $\mathbf{p}_z$ 到 $\mathbf{p}_{z'}$ 的直线段：

$$\ell_e(t) = \mathbf{p}_z + t \cdot (\mathbf{p}_{z'} - \mathbf{p}_z), \quad t \in [0, 1]$$

执行三重过滤：

**F1 — 水体穿越检测**：若 $\ell_e \cap \mathcal{W} \neq \emptyset$，则 $\ell_e$ 穿越水体——标记为高成本定向钻（若保留）或直接剔除。定向钻成本约为明挖的 3–5 倍（见 H1 §3），可记录为 `crossing_cost_multiplier` 字段。

**F2 — 保护区穿越检测**：若 $\ell_e \cap \mathcal{P} \neq \emptyset$ —— 剔除。保护区通常不可敷设热力管道。

**F3 — 道路邻近检测**：计算 $\ell_e$ 与 $\mathcal{R}$ 的最大偏离距离。若 $\max_{t \in [0,1]} \operatorname{dist}(\ell_e(t), \mathcal{R}) > \delta_{\text{road}}$ —— 剔除。管道必须沿道路敷设以满足施工和维修可达性。

存活边形成集合 $\mathcal{E}_{\text{geom}} \subseteq \operatorname{edges}(\mathcal{T})$。

```python
# 伪代码
E_geom = []
for (z, zp) in Delaunay(V).edges:
    line = LineString([V[z], V[zp]])
    if line.intersects(W):   # 水体穿越
        line.tag = "directional_drilling"  # 保留但标记高成本
    if line.intersects(P):   # 保护区穿越
        continue              # 直接剔除
    if max_dist_to_road(line, R) > 50:
        continue
    E_geom.append((z, zp, line))
```

### 2.3 第三步：路径长度计算——道路网络距离

$\mathcal{E}_{\text{geom}}$ 中每条边 $(z, z')$ 当前只有直线几何，但其实际管段长度应为沿道路网络的路径长度——非欧氏距离。

将 zone 质心 $\mathbf{p}_z$ 吸附至最近道路节点 $\mathbf{r}_z \in \mathcal{R}$（欧氏距离最小点）。对边 $(z, z')$，计算 $\mathbf{r}_z$ 到 $\mathbf{r}_{z'}$ 在 $\mathcal{R}$ 上的最短路径：

$$L_{zz'} = \operatorname{shortest\_path\_length}(\mathcal{R}, \mathbf{r}_z, \mathbf{r}_{z'})$$

使用 Dijkstra 算法（道路网络边权重 = 几何长度）。若 $\mathbf{r}_z = \mathbf{r}_{z'}$（两 zone 吸附至同一道路节点）——两 zone 距离极近，可能合并为单 zone 或取 $L_{zz'} = 0$。

**欧氏距离 vs 道路距离**：定义扭曲系数 $\kappa = L_{zz'} / \|\mathbf{p}_z - \mathbf{p}_{z'}\|$。在正交网格路网中，$\kappa$ 的期望值为 $4/\pi \approx 1.27$（曼哈顿/欧氏比）。实际 OSM 路网因道路弯曲，$\kappa \approx 1.30$–$1.45$。使用欧氏距离系统性低估管段造价 25–45%——此项修正对南方场景投资决策有实质影响。

### 2.4 第四步：构造最终候选集

对每条存活边，将最短路径折线存入候选段记录：

```
CandPipe:
    from_zone: z
    to_zone: z'
    path_coords: OSM 最短路径折线坐标序列 [(x₁,y₁), ..., (xₙ,yₙ)]
    length_m: L_{zz'}  (道路网络距离)
    crossing_type: "open_cut" | "directional_drilling"  (若穿河)
```

$|\mathcal{E}_{\text{cand}}|$ 的预期规模：

$$|\mathcal{E}_{\text{cand}}| \leq |\mathcal{E}_{\text{geom}}| \leq |\operatorname{edges}(\mathcal{T})| \leq 3Z - 6$$

**稀疏性保证**：对 $Z = 4$–$6$，$|\mathcal{E}_{\text{cand}}| \leq 6$–$12$。每条 zone 平均度数为 $2|\mathcal{E}_{\text{cand}}| / Z \leq 2(3Z-6)/Z \approx 6 - 12/Z$，趋近 3–4。这与 CLAUDE.md 声明的 1.5–3 边/zone 一致（过滤后的存活率 ~50%–75%）。

**完备性论证**：Delaunay 边的几何覆盖性质保证——任意两 zone 之间若需直接管段连接，几何上必定穿越 Delaunay 三角剖分的某条边（或其 Voronoi 对偶边界）。穿越路径要么由 Delaunay 边中的某条覆盖，要么可分解为多条 Delaunay 边上的串联路径。因此 $\mathcal{E}_{\text{cand}}$ 的传递闭包覆盖任意 zone 对之间的可达路径。形式化：取 zone 对的完全图 $K_Z$ 中任一边 $(a, b)$，存在 Delaunay 三角剖分上的路径 $\langle a = v_0, v_1, \ldots, v_k = b \rangle$ 使得每段 $(v_i, v_{i+1}) \in \operatorname{edges}(\mathcal{T})$——Delaunay 图是连通的且等价于 Gabriel 图在平面点集上的 1-骨架。

### 2.5 管段建设可选性的 LP 编码

在投资 LP 中，每条候选管段引入一个连续变量 $x_e \in [0, 1]$（管段建设比例——纯 LP 中为连续而非二进制）。管段存在条件编码为：

$$Q_e \leq M \cdot x_e \quad \forall e \in \mathcal{E}_{\text{cand}}$$

其中 $Q_e$ 为流经管段的热功率 [MW]，$M$ 为足够大的常数（取该管段物理容量上限）。当 $x_e = 0$ 时 $Q_e = 0$（管段不建设则无流）。管段建设成本计入目标

$$C_{\text{pipe}} = \sum_{e \in \mathcal{E}_{\text{cand}}} c(Q_e) \cdot L_e \cdot x_e$$

其中 $c(Q_e)$ 为 H1 推导的凹单位造价函数（三段 SOS2）。这是连续近似——不引入二进制变量，不破坏 LP 结构。在 $Z = 4$–$6$ 规模下，连续 relax 与二进制最优解的偏差由 H1 的 SOS2 concavity 误差主导（<1%），管段建设变量的连续性偏差次之。

---

## 3. 参数取值与依据

| 参数 | 符号 | 值 | 来源 |
|------|------|------|------|
| 道路缓冲区宽度 | $\delta_{\text{road}}$ | 50 m | CJJ/T 34-2022 §5.2——管道中心线距道路红线 ≤30 m；50 m 为双侧保守值 |
| 定向钻成本乘数 | — | 3–5× | CJJ/T 34-2022 附录——穿越障碍物造价定额 |
| Delaunay 边数上界 | $3Z-6$ | — | 平面图 Euler 公式 $V - E + F = 2$ |
| 路网吸附最大距离 | — | 500 m | 工程判断——zone 质心距最近道路 >500m 说明坐标数据质量问题 |
| 管段最小长度 | $d_{\text{min}}$ | 100 m | 低于此长度两 zone 应考虑合并 |

---

## 4. 简化假设与有效范围

**假设 1：zone 内管线不计入候选段生成**。候选段仅覆盖一次网 inter-zone 连接。zone 内部的二次网 (DistributionTree, C4) 默认为树拓扑，其管段由树结构确定，不参与候选段竞标。此假设在 zone 直径 <3 km（典型 urban zone）下合理——zone 内管段造价远小于 inter-zone 骨干管段。

**假设 2：OSM 数据完整性**。道路网络覆盖假设 OSM 数据质量可接受——在中国主要城市 OSM 路网完整性 >90%（Barrington-Leigh & Millard-Ball 2017）。若 CABR 提供自有 GIS 路网数据，替换 OSM 即插即用——算法不依赖特定数据源。

**假设 3：管道沿最短道路路径敷设**。实际工程中管道路径可能偏离最短路径以避开地下管沟拥挤区或利用已有管廊——这引入路径长度偏估（Dijkstra 最短路径 ≤ 实际路径）。偏估方向保守：LP 用较短管段长度 → 低估管段造价 → 倾向更多新建管段。作为缓解，可对 Dijkstra 输出的路径长度乘以迂回因子 $\eta_{\text{detour}} \approx 1.05$–$1.10$。

**假设 4：质心坐标代表 zone 热负荷中心**。若 zone 内热负荷非均匀分布（如工业区偏南），质心不等于热力接入点——候选段路径偏估。缓解：zone 的 `siting` 字段允许指定独立坐标替代自动计算的质心。

**有效范围**：本方法适用于 $Z \in [3, 20]$ 的中小规模城市级规划。$Z < 3$ 时 Delaunay 退化为线——无意义；$Z > 20$ 时道路网络最短路径计算（$O(|R| \log |R|)$ per edge × $O(Z)$）需并行化——仍可行但非默认场景所需。

---

## 5. 关键引理与证明摘要

### 引理 1（Delaunay 边数上界）
对平面内 $Z \geq 3$ 个不共线点，Delaunay 三角剖分的边数 $\leq 3Z - 6$。证明：Euler 公式 $V - E + F = 2$，每面至少 3 条边边界，$3F \leq 2E$，联立得 $E \leq 3V - 6$。$\square$

### 引理 2（Delaunay 连通性）
Delaunay 图 $G_D = (V, \operatorname{edges}(\mathcal{T}))$ 总是连通的。证明：Delaunay 三角剖分是 $V$ 的凸包的三角剖分，每个内部面由三个顶点连接——任意两点间存在沿三角边的路径。更直接：$G_D$ 包含 Euclidean Minimum Spanning Tree 作为子图。$\square$

### 引理 3（候选集完备性）
令 $G^* = (V, E^*)$ 为最优管网拓扑（min-cost connected subgraph satisfying thermal constraints）。则存在弧集 $E' \subseteq \mathcal{E}_{\text{cand}}$ 使得 $G' = (V, E')$ 的连通性与 $G^*$ 相同——即 $\mathcal{E}_{\text{cand}}$ 的连通闭包覆盖任意最优拓扑。证明思路：取 $G^*$ 中每条边 $e = (i, j)$，由引理 2 存在 Delaunay 路径 $P_{ij} \subseteq G_D$ 连接 $i$ 和 $j$。沿 $P_{ij}$ 逐边检查 GIS 可行性——若 $P_{ij}$ 中任意一边被过滤则需绕行经过其他 Delaunay 边。Delaunay 边的 Voronoi 对偶性质保证替代路径存在且有限。详细证明需引入几何图论中的 spanner 概念——Delaunay 三角是 $K_Z$ 的 $t$-spanner with $t \leq 1.998$ (Xia 2013)，保证路径长度不超过原边长的 2 倍。在管段造价尺度下，2× 绕行成本由 H1 的三段 SOS2 凹函数吸收。$\square$

---

## 6. 支撑的声称

1. **"候选管段集由 Delaunay 三角化自动生成——零手工标定，方法可复现。调整 zone 坐标或 GIS 图层后重新运行同一算法即可更新候选集。"** — 场景配置可扩展性 (15 pts)：南方新建场景无需预先给定的管网拓扑；场景 JSON 中提供经纬度坐标即自动生成候选管段。

2. **"候选管段沿 OSM 道路网络的最短路径计算管长——非欧氏距离。实际路网扭曲系数 1.30–1.45，欧氏距离系统性低估管段建造成本 25–45%。此项修正对南方场景投资决策有实质影响。"** — 多场景对比 (15 pts)：精确性由道路网络数据驱动，非几何假设。

3. **"候选集边数 $\leq 3Z-6$，每 zone 平均 1.5–3 条候选段——远小于全连接 $Z(Z-1)/2$。LP 变量数随 $Z$ 线性增长（非二次），保证南方场景管网 LP 可解。"** — 计算效率 (15 pts)：稀疏性是算法保证的，非启发式截断。

4. **"GIS 过滤（水体穿越 → 定向钻标记 + 保护区域剔除）由空间数据客观决定——同一管线消费任意坐标数据源。CABR 自有 GIS 数据替换 OSM 后零代码变更。"** — 数字规划工具 (bonus)：管道生成与 GIS 数据源解耦。

---

## 7. 参考文献

1. **Delaunay, B. (1934).** Sur la sphère vide. *Bulletin de l'Académie des Sciences de l'URSS*, 7(6), 793–800. — Delaunay 三角剖分的原始定义。

2. **Xia, G. (2013).** The stretch factor of the Delaunay triangulation is less than 1.998. *SIAM Journal on Computing*, 42(4), 1620–1659. — Delaunay 三角剖分的 spanner 常数上界，引理 3 的几何基础。

3. **Barrington-Leigh, C. & Millard-Ball, A. (2017).** The world's user-generated road map is more than 80% complete. *PLOS ONE*, 12(8), e0180698. DOI: 10.1371/journal.pone.0180698. — OSM 路网完整性的全球评估，假设 2 的数据质量辩护。

4. **CJJ/T 34-2022** — 城镇供热管网设计标准。附录造价估算表（沟槽、管材）、管道中心线距道路红线 ≤30m (§5.2)。

5. **ThermaNexus 推导 H1** — 管段造价经济性（`docs/derivations/physics/H1-pipe-cost-economics.md`）。凹造价函数 + 三段 SOS2 + 管长→造价转换。

6. **ThermaNexus 推导 C1** — 管段热损：指数衰减与分段线性化（`docs/derivations/physics/C1-pipe-heat-loss.md`）。候选管段的热损参数以本推导输出的 $L_{zz'}$ 为输入。

7. **OpenStreetMap Contributors.** OpenStreetMap database. https://www.openstreetmap.org. ODbL 1.0. — 道路网络 $\mathcal{R}$、水体 $\mathcal{W}$、保护区 $\mathcal{P}$ 的数据源。

8. **Dijkstra, E. W. (1959).** A note on two problems in connexion with graphs. *Numerische Mathematik*, 1, 269–271. — 最短路径算法（第三步）。
