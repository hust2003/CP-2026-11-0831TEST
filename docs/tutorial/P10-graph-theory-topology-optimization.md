# P10 图论与管网拓扑优化

> 面向全体成员 / 从图论基础到 Steiner MILP 管网生成
> 配合 ThermaNexus 项目 `thermanexus/forge/` 包中的代码实现
> 约 4800 字 / 预计阅读时间 45 分钟

---

## 1 图论基础

### 1.1 图的定义

图（graph）$G = (V, E)$ 由顶点集 $V$ 和边集 $E \subseteq V \times V$ 构成。在集中供热管网建模中，顶点对应空间分区（zone）或热源站点（heat source site），边对应管段（pipe segment）。每条边 $e = (u, v)$ 表示 $u$ 和 $v$ 之间可以建设（或已经存在）一条供热管道。

图的表示方法有两种。邻接矩阵（adjacency matrix）$A \in \{0,1\}^{|V| \times |V|}$ 满足 $A_{uv} = 1$ 当且仅当 $(u, v) \in E$；邻接表（adjacency list）对每个顶点存储其邻居列表。在管网规模 $|V| \leq 36$ 的条件下，邻接矩阵完全可行且编程便利，但邻接表更节省内存——两者在 Pyomo 模型中均被字典结构取代（`edge_from`、`edge_to`），因为 MILP 需要显式的边索引集合。

### 1.2 供热管网中重要的图类型

**完全图（complete graph）**$K_n$ 包含所有 $\binom{n}{2}$ 条可能的边。若直接将全部 zone 对作为候选管段，$|E| = O(|V|^2)$——对于 $|V| = 36$ 将产生 630 条候选边。这严重超出 Steiner MILP 的可解规模（$\leq 100$ 条边为宜），且大量边在几何上无意义（如相隔 10 km 的两个 zone 直连）。因此完全图仅作为理论基准，实际候选集由 Delaunay 三角化生成（第 4 节）。

**平面图（planar graph）**可以嵌入平面且无边交叉。Delaunay 三角化产生的图是平面图；供热管网中管段物理交叉不可避免（立交/管廊），但平面性是候选集紧凑性的几何保证。

**树（tree）**是连通且无环的图。树满足 $|E| = |V| - 1$。在树中，任意两点间存在唯一路径，流向方向固定。二次管网（secondary distribution network）采用树拓扑正是利用了这一特性——流向由 parent $\to$ child 拓扑决定，无需 binary 变量（详见 P4 第 2.2 节）。

**含圈图（meshed graph）**包含至少一个环（cycle）。一次管网（primary network）必须是含圈图——双向热流要求管段中流动方向可变，且 N-1 可靠性要求环路冗余。在 LP 模型中，管段热流变量 $Q_{ij}(t) \in \mathbb{R}$ 为自由变量（$Q_{ij} < 0$ 表示反向流动），这从根本上要求图中有环提供替代路径。

> **关键区分**：一次管网图 = meshed（有环，双向热流，冗余路径），二次管网树 = radial（无环，固定流向，方向由拓扑决定）。这是供热工程的基本分层逻辑，而非任意设计选择。详见架构文档 §3.1.1–§3.1.2。

### 1.3 加权图与管段成本

加权图 $G = (V, E, w)$ 为每条边 $e \in E$ 赋予权重 $w_e \in \mathbb{R}^+$。在管网拓扑优化中，边权重取为管段的年化投资成本：

$$w_e = c_{\text{annual}}(D_e) \cdot L_e$$

其中 $L_e$ 为管段长度 [m]，$c_{\text{annual}}(D_e)$ 为直径 $D_e$ 对应的单位长度年化成本 [CNY/(m·year)]，包含管材费、土建费、安装费的资本回收和年维护费。管径 $D_e$ 本身是优化变量（由管段流量确定），但拓扑选择阶段使用估计直径（经济流速 $v \approx 2.0$ m/s 反推，见 `forge/pipe_sizing.py`）以避免拓扑 MILP 与管径枚举的嵌套。

权重函数的关键性质：$c_{\text{annual}}(D)$ 是凹函数——管径翻倍，成本增长仅约 1.4--1.6 倍（管道成本近似与 $D^{0.6}$ 成正比）。凹性意味着平均成本随管径递减——大管径管段的单位容量成本更低。这一性质在目标函数中以 SOS2 分段线性化处理（参见 P3 第 3 节）。

### 1.4 连通性与路径

图是**连通**的（connected）当且仅当任意两顶点间存在路径。供热管网的基本可行性条件：所有 zone 必须通过管网连接至至少一个热源站点。连通性约束在 Steiner MILP 中通过单商品流（single-commodity flow）公式保证（第 3.4 节）。

**路径**（path）是顶点序列 $\langle v_1, v_2, \ldots, v_k \rangle$ 满足 $(v_i, v_{i+1}) \in E$，且顶点不重复。**圈**（cycle）是路径满足 $v_1 = v_k$ 的特殊情形。**生成树**（spanning tree）是包含所有顶点的树——成本最低的连通子图。**最小生成树**（MST）是使边权和最小的生成树。

---

## 2 最小生成树（MST）

### 2.1 定义与局限

给定连通加权图 $G = (V, E, w)$，最小生成树是边权和最小的生成树：

$$T^* = \arg\min_{T \in \mathcal{T}} \sum_{e \in T} w_e$$

其中 $\mathcal{T}$ 是所有生成树的集合。MST 是多项式时间可解的组合优化问题。

**MST 对一次管网不足的理由**：

1. **冗余缺失**。MST 精确包含 $|V|-1$ 条边，无环。意味着没有替代路径——任一管段故障将导致部分 zone 失去热源连接。城市骨干热网需 N-1 可靠性，MST 不满足。

2. **流向自由度的剥夺**。树拓扑固定流向 direction——从根到叶的流动是单向的。一次管网中管段热流 $Q_{ij}(t) \in \mathbb{R}$ 为双向连续变量（同一管段在不同时刻可能流向相反），树结构排除了这一可能性。

3. **节点角色均等化**。MST 将所有顶点视为等同——不区分热源站点、储热站点和负荷 zone。实际管网中热源站是热流的"源"，zone 是"汇"，两者在优化中承担不同的质量平衡角色。

4. **无容量考虑**。MST 的最小化目标仅为边权和——不含管段容量约束。负荷密度高的 zone 可能需要多条进线管段以满足流量需求，MST 仅为每个 zone 提供恰好一条路径。

> **MST 的供热适用场景**：仅适用于二次管网——每 zone 内部由单一热力站（根节点）向 3--5 个建筑集群（叶节点）的径向树网。流向固定、无冗余需求、微型规模（$\leq 5$ 节点），MST 最优。

### 2.2 Kruskal 算法

Kruskal（1956）算法以贪心策略构建 MST：

1. 将所有边按权重升序排列。
2. 初始化空边集 $T = \emptyset$，每个顶点自成一个连通分量。
3. 按顺序遍历每条边 $e = (u, v)$：若 $u$ 和 $v$ 属于不同连通分量，则将 $e$ 加入 $T$ 并合并两分量。
4. 当 $|T| = |V| - 1$ 时停止。

正确性由贪心算法在拟阵（matroid）结构上的最优性保证。时间复杂度 $O(|E| \log |V|)$——由并查集（union-find）的 $\alpha(|V|)$ 均摊复杂度和排序 $O(|E| \log |E|)$ 决定。

**手工示例**。给定 4 个 zone 和以下候选管段及权重（年化成本，kCNY/year）：

```
  zone_a ── 80 ── zone_b
    |   ╲          /
   50     120    60
    |        ╲  /
  zone_c ── 90 ── zone_d
```

边按权重排序：$(a,c): 50$, $(b,d): 60$, $(a,b): 80$, $(c,d): 90$, $(a,d): 120$。

迭代：取 $(a,c)$——分量 $\{a,c\}$, $\{b\}$, $\{d\}$。取 $(b,d)$——分量 $\{a,c\}$, $\{b,d\}$。取 $(a,b)$——合并，分量 $\{a,b,c,d\}$。取 $(c,d)$——$c$ 和 $d$ 已在同一分量，跳过。停止，MST 边集 $= \{(a,c), (b,d), (a,b)\}$，总权重 $= 50 + 60 + 80 = 190$。

### 2.3 Prim 算法

Prim（1957）算法从任意根节点出发，逐步扩展树：

1. 选择根节点 $r$，初始化树节点集 $V_T = \{r\}$。
2. 在连接 $V_T$ 与 $V \setminus V_T$ 的所有边中，选择权重最小的边 $e = (u, v)$（$u \in V_T, v \notin V_T$）。
3. 将 $v$ 加入 $V_T$，$e$ 加入边集。重复直至 $V_T = V$。

邻接矩阵实现的时间复杂度 $O(|V|^2)$——对稠密图（$|E| \approx |V|^2$）优；对稀疏图改用二叉堆可降至 $O(|E| \log |V|)$。在热力站选址场景中，$|V| \leq 5$（建筑集群数），$O(|V|^2)$ 已足够。

### 2.4 项目实现：热力站 MST 枚举

`forge/siting_substation.py` 中的 `suggest_substation_location()` 函数利用 MST 为每个 zone 推荐最优热力站位置：

1. 输入：建筑集群坐标列表（`BuildingCluster`，含 `x, y` 投影坐标），候选根节点 ID 集合。
2. 对所有建筑计算成对欧氏距离（`scipy.spatial.distance.cdist`）或用户自定义的距离函数（如 OSM 道路路径）。
3. 调用 `scipy.sparse.csgraph.minimum_spanning_tree(dist)` 计算 MST。
4. 对每个候选根节点 $r$：计算 MST 上 $r$ 到所有其他节点的最短路径距离（Dijkstra），求和得到根节点总管长。
5. 按总管长升序排列，返回前 3 个候选（`RootCandidate`，含管长 + 估计年化成本）。

设计原理：MST 是给定节点集的最小连接成本，选择总距离最小的节点作为根（热力站）最小化二次管网投资。MST 枚举的影响量级约 0.9%，不在 LP 优化循环内——启发式精度已足够。详见推导 24。

---

## 3 Steiner 树问题

### 3.1 问题定义

给定图 $G = (V, E)$、边权重 $w_e \geq 0$、和终端节点子集 $T \subseteq V$（必须连通的 zone）。**Steiner 树问题**求最小权重连通子图 $G' = (V', E')$ 满足 $T \subseteq V' \subseteq V$，$E' \subseteq E$。

与 MST 的关键差异：MST 的顶点集固定为 $V$，Steiner 树可以**引入非终端节点**（Steiner 点）作为中间汇接点以降低总成本。在供热管网中，非终端 zone（无负荷的分区但仍可作为管段交汇点）就是 Steiner 点——管网拓扑优化天然是 Steiner 树问题而非 MST 问题。

```
         终端 zone_a (t1)
           |
           | 50
           |
    非终端 junction ──── 40 ──── 终端 zone_b (t2)
           |
           | 50
           |
         终端 zone_c (t3)
```

上图中，中间节点是 Steiner 点——它既非热源也非负荷 zone，仅作为管段交汇点降低总管长。若删除该节点令三终端两两直接相连，最小成本方案是 MST（两条边）：$\min(50+40, 50+50, 40+50) = 90$。而 Steiner 方案使用三条边通过交汇点连接：$50 + 40 + 50 = 140$——在此特例中 Steiner 树成本高于 MST（因为未缩减路径）。通常，当交汇点能显著缩短多终端间路径长度时，Steiner 树成本低于 MST。

**Steiner 比**定义为 $\rho = \text{MST}(T) / \text{Steiner}(T)$（终端节点仅取 $T$ 的 MST 权重 vs. Steiner 最优权重）。在最坏情况下 $\rho = 2$（等边三角形终端，中心 Steiner 点权重可缩减一半）；在道路网络上 $\rho$ 通常为 1.1--1.3。这意味着 Steiner MILP 比 naive MST 节省 10--30% 的管段投资成本。

### 3.2 计算复杂性

Steiner 树问题在一般图上是 NP-hard（Karp 1972）。但供热管网拓扑选择的规模很小——$|V| \leq 36$, $|E_{\text{cand}}| \leq 100$。在此规模下，HiGHS MILP 可在 1 秒内精确求解（参见架构文档 §7.8 的规模数据）。复杂类不构成实际障碍。

### 3.3 与 MST 的供热差异示例

考虑三 zone 场景：zone_a（热源侧）、zone_b（东侧负荷）、zone_c（西侧负荷）。坐标：a 在原点，b 在 (2, 0)，c 在 (0, 2)，另有交汇候选点 j 在 (1, 1)（河流交汇处，已有道路通达）。

MST 方案（仅在终端间选边）：$(a,b): 2000\text{m}$, $(a,c): 2000\text{m}$，总长 4000 m。

Steiner 方案（通过 j 汇接）：$(a,j): 1414\text{m}$, $(j,b): 1414\text{m}$, $(j,c): 1414\text{m}$，总长 4242 m——Steiner 更差（因为三点近直线分布，MST 近似最优）。

修改坐标：b 在 (3, 1)，c 在 (1, 3)，j 在 (1.5, 1.5)。MST：$(a,b): 3162\text{m}$, $(a,c): 3162\text{m}$，总长 6325 m。Steiner：$(a,j): 2121\text{m}$, $(b,j): 1581\text{m}$, $(c,j): 1581\text{m}$，总长 5283 m——节省 16.5%。核心条件是终端间分布分散且存在几何中心可达的 Steiner 点。

### 3.4 MILP 公式：单商品流连通性

`forge/topology_steiner.py` 中的 `select_topology_steiner()` 使用以下 MILP 公式（推导 13）：

**集合**：
- $Z$：所有 zone（顶点）
- $E$：所有候选边（Delaunay + GIS 产出）+ 既有管段

**变量**：
- $y_e \in \{0, 1\}$：边 $e$ 是否被选入管网拓扑
- $f_e^z \in [0, 1]$：从根节点流向终端 $z$ 的商品流经过边 $e$ 的比例

**约束**：

(1) 既有管段强制保留：$y_e = 1 \quad \forall e \in E_{\text{existing}}$。

(2) 最小边数（树必要条件）：$\sum_{e \in E} y_e \geq |Z| - 1$。此约束不保证连通（仅在解为树的特殊情形下是充要条件），但作为割平面加速求解。

(3) 流容量：$f_e^z \leq y_e \quad \forall e \in E, \forall z \in Z$——流只能经过选中的边。

(4) 流守恒：对每个非根终端 $z$（$z \neq \text{root}$），流入 $z$ 的 $z$-商品流净值为 1：
$$\sum_{e \in \delta^-(z)} f_e^z - \sum_{e \in \delta^+(z)} f_e^z = 1$$
其中 $\delta^-(v)$ 和 $\delta^+(v)$ 分别表示以 $v$ 为终点和起点的边集。

(5) 根节点源出：$\sum_{e \in \delta^+(\text{root})} f_e^z = 1 \quad \forall z \neq \text{root}$。

**目标**：$\min \sum_{e \in E} w_e \cdot y_e$。

单商品流公式的正确性：指定根节点 $\text{root} = z_0$，若对所有 $z \neq z_0$，从 $z_0$ 到 $z$ 存在单位流路径（满足流守恒），则选中的边集 $\{e \mid y_e = 1\}$ 构成连通 $Z$ 的子图——即 Steiner 树的可行解。此公式的变量数为 $|E|(1 + |Z|)$——100 条边 $\times$ 36 个 zone = 3600 个连续变量 + 100 个二元变量，HiGHS MILP 轻松处理。

### 3.5 既有管段处理

所有标记 `existing: true` 的管段（场景 JSON 的 `PipeDef`）在 MILP 中固定 $y_e = 1$——它们是免费的（目标函数中权重为零），但作为连通性约束的组成部分影响新管段的选择逻辑。既有管段不在候选生成中被排除：`generate_candidate_pipes()` 将 `existing_pipes` 集合传入并从 Delaunay 输出中过滤——候选集 = 所有 Delaunay + GIS 边中非既有的部分（无论端点 zone 对是否已有管段）。允许加建并行管段（例如既有 DN300 管段容量不足时加建 DN400）。

---

## 4 Delaunay 三角化 + GIS 过滤

### 4.1 问题：候选边集生成

Steiner MILP 需要一个紧凑但完备的候选边集 $E_{\text{cand}}$。直接使用完全图产生 $O(|V|^2)$ 条边使 MILP 不可解；直接使用道路网络（每条 OSM 路段都是候选）则 $|E_{\text{cand}}|$ 可达数千。Delaunay 三角化是程序化生成几何合理候选集的黄金标准。

### 4.2 Delaunay 三角化

给定平面点集 $P$，Delaunay 三角化是任意三角形的外接圆不含其他点的三角剖分（空圆性质）。等价于 Voronoi 图的对偶图。

供热应用将 zone 质心坐标 $(x_i, y_i)$ 作为点集 $P$（$|P| = |Z|$）。Delaunay 三角化产生 $O(|Z|)$ 条边（严格上界 $3|Z| - 6$，对于 $|Z| \geq 3$），且最大化最小角度——避免细长三角化（skinny triangles），保证连接的"邻接性"（spatially proximate zones 被连接，远离的 zone 不相连）。

**Delaunay 的工程优势**：
- 边数与 $|Z|$ 线性增长（非二次），MILP 可处理。
- 几何可复现——给定相同 zone 质心，输出确定。
- 空圆性质保证长距离跳跃不会发生——每个三角形最短边是点集的最近邻连接之一。
- 与供热工程的规划直觉一致——管段通常只存在于相邻分区之间，跨多个分区的长输管线罕见。

`forge/topology_candidate.py` 的 `generate_candidate_pipes()` 调用 `scipy.spatial.Delaunay`（底层为 Qhull 库）。注意：`lat` 和 `lon` 以度为单位——若直接使用可能因经纬度尺度差异导致三角化变形。实现中对坐标做了居中 + 归一化（`(points - center) / scale`），因为 Delaunay 三角化是仿射不变的（归一化不影响凸包拓扑）。

### 4.3 GIS 过滤

并非所有 Delaunay 边都适宜作为供热管段。GIS 过滤排除：

1. **穿越水体**（河流、湖泊、水库）——管线穿越水体需特殊工程措施，成本急剧升高。项目使用 `shapely` 几何库检测边路径与 OSM 水体多边形（natural=water, waterway=riverbank）的交集。

2. **自然保护区、军事禁区**——禁建区无法敷设管道。从 OSM `leisure=nature_reserve` 和 `landuse=military` 图层获取。

3. **坡度 > 15%**（可选）——陡坡需额外支护，在 PTES 选址中使用（参见 `siting_storage.py`），目前未集成至管段候选过滤（后续迭代考虑）。

当前实现中 `_gis_filter_water()` 为桩函数（返回 `True` 即全部通过），实际 GIS 数据接入通过 `road_graph` 参数或未来 config 键完成。

### 4.4 道路网络路径长度

管段长度并非欧氏距离——管道沿道路敷设，管段长度取决于道路网络的几何路径。对于每条存活的 Delaunay 边 $(z_a, z_b)$：

1. 使用 `osmnx.nearest_nodes(road_graph, lon, lat)` 将 zone 质心 snapping 到最近 OSM 道路节点。
2. 调用 `osmnx.shortest_path()` 以 Dijkstra 算法计算路网最短路径（权重 = 路段长度）。
3. 从路径几何提取长度和路点坐标序列。

若无 OSM 路网图提供（`road_graph = None`），回退为欧氏距离 $\times 1.3$——`1.3` 是城市路网 sinuosity（路径长度与直线距离之比）的经验折减系数。

> **为何不直接用道路网络**？OSM 路网图中每条路段都是候选边 $\to |E|$ 可达数千条 $\to$ Steiner MILP 整数变量爆炸。Delaunay 三角化产生 1.5--3 倍于 $|Z|$ 的边数——在几何近似精度和 MILP 可解性之间的最优平衡。推导 15 给出了在道路度量下 Delaunay + 道路过滤的 2-近似保证。

### 4.5 结果：稀疏候选集

典型输出：$|Z| = 6$（北方改造场景），Delaunay 产生约 10--12 条边，GIS 过滤后保留 8--10 条候选 + 既有管段 = 约 12--15 条总边进入 Steiner MILP——求解 < 0.5 s。$|Z| = 36$ 时（如北京全部分区），Delaunay 产生约 75--80 条边，GIS 过滤后约 60--70 条候选——仍在 $|E| \leq 100$ 的舒适范围内。

---

## 5 道路网络上的图优化

### 5.1 双层图结构

供热管网拓扑优化在两个图空间中进行：

- **物理层**：OSM 道路网络 $G_{\text{osm}} = (V_{\text{osm}}, E_{\text{osm}})$——节点为路口/道路交汇点（数万级），边为路段，权重为实际路段长度。Dijkstra 算法在此图上计算任意两 zone 间的管段路径长度。

- **拓扑层**：Delaunay 三角化图 $G_{\text{delaunay}} = (Z, E_{\text{cand}})$——节点为 zone 质心，边为经 GIS 过滤的候选管段，权重 $w_e$ 由 $G_{\text{osm}}$ 上的最短路径长度衍生。

两层协同工作：物理层提供真实的几何度量（管段长度和路径），拓扑层提供 MILP 可处理规模的优化空间。MILP 不直接在 OSM 路网图上求解——搜索空间过大，且管道只需在路口节点处汇接（不需要每 50 m 一个决策变量）。

### 5.2 Dijkstra 最短路径

Dijkstra 算法（1959）计算单源到所有节点的最短路径。在 $G_{\text{osm}}$ 上调用二元堆（binary heap）实现，复杂度 $O(|E_{\text{osm}}| \log |V_{\text{osm}}|)$。`osmnx.shortest_path(G, orig, dest, weight="length")` 底层正是 Dijkstra。

### 5.3 边权重的物理含义

Steiner MILP 中的边权重：

$$w_{(a,b)} = c_{\text{annual}}(D_0) \cdot L_{\text{road}}(a, b)$$

其中 $L_{\text{road}}(a, b)$ 是 OSM 道路网络中 $a$ 到 $b$ 的最短路径长度 [m]，$D_0$ 是估计管径（经济流速法，详见 `forge/pipe_sizing.py`）。$c_{\text{annual}}(D)$ 的分段凹性已在 P3 中详述——管径枚举在拓扑确定后进行（P12），拓扑 MILP 使用固定估计管径以避免内层嵌套。

> 这意味着拓扑选择是近似最优（使用估计管径而非最优管径），但构造性的误差分析（推导 D3 §3.4--3.6）表明估计管径在最优化管径组合下使总成本偏高的上界 $\leq 4\%$，实际偏差 $\leq 2\%$。

---

## 6 冗余约束——关键 zone 双源供热

### 6.1 冗余需求

城市供热系统中，部分 zone 包含关键负载（医院、数据中心、消防站、应急指挥中心），其对供热中断的容忍度为零。系统需满足 N-1 可靠性：任意单条管段或单个热源站故障时，关键 zone 仍能从替代路径获得热量。

场景 JSON 中关键 zone 用 `redundancy: 2` 标注（未来可扩展至 $r_v \geq 3$ 对应"超高关键"设施）。

### 6.2 2-边连通 vs. 源多样性

两种冗余程度常被混淆：

- **2-边连通（2-edge-connected）**：移除任意一条边后图仍连通——两条边不相交路径（但可以汇接至同一热源站）。

- **源多样性（source diversity）**：两条路径不仅边不相交，且**终止于不同的热源站**。等价于电力系统的"双电源"（dual power supply，非"双回路" dual circuit）。若两个回路都从同一热源站引出（2-边连通），该热源站故障时关键 zone 同时失去两路供热线——冗余失效。

ThermaNexus 要求的是后者：`redundancy = 2` 意味着关键 zone 必须有来自两个不同热源站的独立供热线。源多样性约束的严格形式化见架构文档 §3.5 第 4 步。

### 6.3 MILP 公式

当前 `topology_steiner.py` 实现冗余为度约束：

$$\sum_{e \in \delta(v)} y_e \geq r_v \quad \forall v \in Z_{\text{redun}}$$

其中 $r_v$ 为 zone $v$ 的冗余度要求。此约束保证关键 zone 至少有 $r_v$ 条入射管段——是源多样性的**必要条件**（经过不同入射边才有可能来自不同热源），但非充分条件。充分条件需要引入二元变量 $z_{v,s}$ 表示 zone $v$ 是否连接到热源站 $s$，并施加约束 $\sum_s z_{v,s} \geq r_v$——尚未实现在当前 `topology_steiner.py` 中，是后续迭代项。

### 6.4 成本权衡

源多样性代价显著：可能迫使 Steiner MILP 选择更长的路径或将热源站建在非最优位置。MILP 自动权衡冗余成本与供热安全——若 redundancy 标记使总成本增幅 > 15%，编排层将向用户提示"建议降低 redundancy 等级或接受成本增幅"，而非静默接受高代价方案。

---

## 7 在项目代码中的位置

### 7.1 模块索引

| 文件 | 核心函数 | 技术选型 | 推导 |
|------|---------|---------|------|
| `thermanexus/forge/topology_candidate.py` | `generate_candidate_pipes()` | Delaunay 三角化 (`scipy.spatial.Delaunay`) + GIS 过滤 + OSM 道路路径 (`osmnx.shortest_path`) | 推导 10, 15 |
| `thermanexus/forge/topology_steiner.py` | `select_topology_steiner()` | Steiner 树 MILP (HiGHS, 单商品流连通性) | 推导 13, 19 |
| `thermanexus/forge/siting_substation.py` | `suggest_substation_location()` | MST 枚举 + Dijkstra 距离求和 (`scipy.sparse.csgraph`) | 推导 24 |
| `thermanexus/forge/siting_source.py` | `select_heat_source_sites()` | 逐 zone MILP 热源站选址 (HiGHS) | 推导 14 |
| `thermanexus/forge/siting_storage.py` | `check_storage_feasibility()` | GIS 叠加规则引擎 (PTES 坡度 + BTES 地质 + ATES 含水层) | — |
| `thermanexus/forge/pipe_sizing.py` | `enumerate_pipe_diameters()` | 离散管径枚举 + 投资 LP 比选（函数注入） | 推导 D3 |

### 7.2 数据流

```
zone_centroids (dict[zone_id, (lat, lon)])
    │
    ▼
topology_candidate.generate_candidate_pipes()
    │  [Delaunay 三角化 → 去重 → OSM 路径长度 → GIS 过滤 → 排既有]
    ▼
list[CandEdge] (候选管段, 1.5–3 |Z| 条边)
    │
    ▼
topology_steiner.select_topology_steiner()
    │  [既有边固定 y_e=1, 候选边二元变量, 单商品流连通性, 冗余约束]
    │  [HiGHS MILP, < 1 s for |Z| ≤ 36, |E| ≤ 100]
    ▼
selected topology (list[CandEdge] = 既有 + 新增)
    │
    ▼
pipe_sizing.enumerate_pipe_diameters()  ← P12
    │  [枚举标准公称直径, 调用投资 LP, 选最小成本组合]
    ▼
最终管网 → scenario JSON
```

### 7.3 与 P4 和 P9 的交叉引用

- **P4 第 2 节**（一次管网图 vs. 二次管网树）：解释了为何一次管网必须是 meshed graph（双向热流 + 冗余），二次管网是 radial tree（流向固定 + 零 binary 变量）。本教程的第 1.2 节在此区分上建立图论术语。
- **P9（MILP 基础）**：Steiner MILP 使用 binary 变量 $y_e$ 做边选择决策——这是 P9 中二元变量建模在管网拓扑中的直接应用。单商品流公式的连续变量 $f_e^z$ 展示了如何用 LP 约束（流守恒）编码连通性——无需额外的 exponential cut。

### 7.4 延伸阅读——相关推导

- [`GIS 管段候选生成`](../derivations/algorithm/10-gis-pipe-candidate-generation.md) —— GIS 管段候选生成：Delaunay 三角化 → 水体/保护区过滤 → OSM 道路路径长度
- [`多范式拓扑`](../derivations/algorithm/11-multi-paradigm-topology.md) —— 多范式拓扑：集中环网 / 微网集群 / 独立热泵的图论建模与切换条件
- [`Steiner 树 MILP 形式化`](../derivations/algorithm/13-steiner-tree-road-graph-milp.md) —— Steiner 树 MILP 形式化：从候选边集到最优连通子集
- [`GIS 候选管的弱完备性`](../derivations/algorithm/15-gis-candidate-weak-completeness.md) —— GIS 候选管的弱完备性：Delaunay+GIS 过滤不遗漏最优解的条件与证明
- [`范式分类阈值`](../derivations/architecture/D4-classification-thresholds.md) —— 范式分类阈值的经济学断点分析：热密度 50/20 W/m² 阈值的推导

---

## 8 习题

**(a) Delaunay 三角化手工练习**。给定 5 个 zone 质心坐标（单位：km）：zone_a (0, 0), zone_b (3, 0), zone_c (0, 3), zone_d (3, 3), zone_e (1.5, 1.5)。手工绘制 Delaunay 三角化（提示：空圆性质）。假设存在一条从 (0.5, 0) 流至 (0.5, 3) 的河流——哪些 Delaunay 边被 GIS 过滤排除？

**(b) MST vs. Steiner 树计算**。图的顶点集 $V = \{a, b, c, d\}$，边权重：$w(a,b) = 6$, $w(a,c) = 4$, $w(a,d) = 8$, $w(b,c) = 5$, $w(b,d) = 7$, $w(c,d) = 3$。
- (i) 使用 Kruskal 算法计算 MST。逐步骤列出边加入顺序和并查集状态。
- (ii) 若加入 Steiner 点 $s$，边权重：$w(a,s) = 2$, $w(b,s) = 3$, $w(c,s) = 2$, $w(d,s) = 4$。MST 与 Steiner 树的总权重各是多少？Steiner 比是多少？
- (iii) 简要解释为何 Steiner 树总是 MST 的下界（Steiner 比 $\geq 1$）。

**(c) 复杂性与规模分析**。
- (i) Delaunay 三角化为何产生 $O(|V|)$ 条边而非 $O(|V|^2)$？若使用完全图作为候选集（$|E_{\text{cand}}| = \binom{|V|}{2}$），对 Steiner MILP 的变量数和约束数有何影响？
- (ii) 给定 $|V| = 30$, $|E_{\text{cand}}| = 100$。计算 Steiner MILP（单商品流公式）的二元变量数、连续变量数、流容量约束数和流守恒约束数。
- (iii) 若改用多商品流公式（每终端对之间发送独立商品），连续变量数如何变化？二元变量数呢？

---

## 参考文献

- Kruskal, J. B. (1956). On the shortest spanning subtree of a graph and the traveling salesman problem. *Proceedings of the American Mathematical Society*, 7(1), 48--50.
- Prim, R. C. (1957). Shortest connection networks and some generalizations. *Bell System Technical Journal*, 36(6), 1389--1401.
- Karp, R. M. (1972). Reducibility among combinatorial problems. In *Complexity of Computer Computations* (pp. 85--103). Plenum.
- Dijkstra, E. W. (1959). A note on two problems in connexion with graphs. *Numerische Mathematik*, 1(1), 269--271.
- Delaunay, B. (1934). Sur la sphere vide. *Bulletin de l'Academie des Sciences de l'URSS*, 6, 793--800.
- CJJ/T 34-2022. 《城镇供热管网设计标准》. 中华人民共和国行业标准.
- 架构文档：`docs/design/architecture-overall.md` §3.1.1, §4.4.1--4.4.2, §7.8.
- 推导 10：GIS 候选管段生成；推导 13：道路度量下的 Steiner 树 MILP；推导 14：热源站选址 MILP；推导 15：Delaunay + 道路过滤 2-近似；推导 19：Steiner MILP 正确性证明；推导 24：热力站 MST 最优性.
