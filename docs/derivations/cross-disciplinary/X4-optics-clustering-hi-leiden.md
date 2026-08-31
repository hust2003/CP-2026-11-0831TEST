# X4 — OPTICS 空间自动聚类、均一性指数与 Leiden 社区检测验证

> 对应架构模块：`thermanexus/forge/clustering.py` (OPTICS) + `thermanexus/forge/diagnostics.py` (HI + Leiden) · architecture-overall.md §4.4.3, §4.4.6

## 1. 方法论背景

三个方法来自不同的源文献，在 ThermaNexus 的 forge/ 管线中协同组成"分区→验证→交叉验证"闭环：

- **OPTICS**（Ordering Points To Identify the Clustering Structure, Ankerst et al. 1999）：密度聚类——将建筑坐标按可达距离排序，从密度山谷自动提取聚类。用于建议 zone 边界。
- **HI**（Homogeneity Index, Jafari-Marandi 2016）：簇内两两负荷相关系数均值——衡量聚类的供热行为均一性。HI < 0.7 建议重分区。
- **Leiden 社区检测**（Traag et al. 2019）：图划分算法——将节点（建筑集群）按复合边权重聚为社区。用于交叉验证 OPTICS 分区。

三者均从 literature-identified 现成方法翻译到 ThermaNexus 变量空间——本推导不声称原创方法，而是给出适配形式、参数选择和协同逻辑。

## 2. 公式翻译——从原文献到 ThermaNexus 变量

### 2.1 OPTICS 聚类

**原文献定义**（Ankerst et al. 1999, §4.2）：给定点集 $X = \{x_1, \ldots, x_N\}$、邻域半径 $\varepsilon$ 和最小点密度 MinPts，OPTICS 输出每个点的核心距离（core distance）和可达距离（reachability distance），生成可达图（reachability plot）。Xi 提取方法从可达图的谷中自动识别聚类。

**ThermaNexus 翻译**：

- $X$ = building centroid 经纬度坐标（WGS84 → UTM 投影后 Euclidean 距离计算）
- $\varepsilon$ = max_eps = 200 m（中国北方城市供热分区典型间距——大型热力站服务半径 1–3 km, 建筑间典型间距 50–200 m）
- MinPts = 4（建筑集群最少 4 栋——与 BuildingCluster 定义一致）
- Xi = 0.05（从可达图中提取聚类的陡度阈值——Ankerst 原文推荐 0.01–0.1, 取中值）

输出：可达图 → Xi 提取 → 每建筑归类为某聚类（zone 候选）或噪声（低密度孤立建筑 → 独立热泵范式）。

### 2.2 均一性指数 (HI)

**原文献定义**（Jafari-Marandi 2016, Eq.5）：HI 定义为簇内成员两两相似度的均值。

**ThermaNexus 翻译**：

$$\text{HI}_z = \frac{1}{|C_z|(|C_z|-1)} \sum_{i, j \in C_z, i \neq j} |\text{corr}(Q_i(t), Q_j(t))|$$

其中 $C_z$ 为 zone $z$ 的建筑集群集，$Q_i(t)$ 为建筑集群 $i$ 的全采暖季逐时热需求序列（来自 1R1C 稳态模型），$\text{corr}(\cdot, \cdot)$ 为 Pearson 相关系数。

**阈值设定**：HI < 0.7 → 建议重分区。理由：相关系数 0.7 对应判定系数 $R^2 \approx 0.5$——两个建筑集群的逐时需求有 ~50% 的共同方差。低于此值，zone 内集群的需求模式差异过大——聚合到同一 zone 的聚合误差（推导 04, §2.3）可能超过 2%。

**全局 HI**（加权平均）：

$$\text{HI}_{\text{global}} = \sum_z w_z \cdot \text{HI}_z, \quad w_z = D_z / \sum_{z'} D_{z'}$$

其中 $D_z$ 为 zone $z$ 的峰值热需求——按需求加权，大 zone 的均一性更关键。

### 2.3 Leiden 社区检测

**原文献定义**（Traag et al. 2019, §3）：给定图 $G = (V, E, w)$（节点集、边集、边权重），Leiden 算法通过局部移动-细化-聚合三阶段迭代优化 Constant Potts Model (CPM) 质量函数，保证收敛到良连通社区。

**ThermaNexus 翻译**：

- $V$ = 建筑集群（每 zone 3–5 集群）
- $E$ = 地理邻接：若两集群的质心距离 $d_{ij} < d_{\text{max}}$（取 500 m），则连边
- $w_{ij}$ = 复合边权重：

$$w_{ij} = \alpha \cdot |\text{corr}(Q_i, Q_j)| + \beta \cdot \exp(-d_{ij} / d_0)$$

其中 $\alpha = 0.7$（负荷相关性权重），$\beta = 0.3$（地理邻接权重），$d_0 = 200$ m（距离衰减常数——200 m 外地理权重衰减至 $e^{-1}$）。

CPM 分辨率参数 $\gamma = 1.0$——默认分辨率，可通过调节 $\gamma$ 生成不同粒度分区（$\gamma \uparrow$ → 更多更小社区）。

**验证逻辑**：Leiden 社区检测结果的社区标签与 OPTICS 聚类标签比较——调整兰德指数 (Adjusted Rand Index, ARI) > 0.8 视为一致。ARI ∈ [−1, 1]——1 为完全一致，0 为随机一致，<0 为系统分歧。

## 3. 实现要点

### 3.1 参数选择表

| 参数 | 值 | 来源 | 可调性 |
|------|-----|------|--------|
| OPTICS max_eps | 200 m | 供热分区典型间距 | 用户可通过场景参数覆盖 |
| OPTICS MinPts | 4 | BuildingCluster 最低栋数 | 固定 |
| OPTICS Xi | 0.05 | Ankerst 原文推荐中值 | 用户可通过场景参数覆盖 |
| HI 阈值 | 0.7 | 对应 R² ≈ 0.5 | 固定（诊断建议，非强制约束） |
| Leiden d_max | 500 m | 大型热力站服务半径下限 | 固定 |
| Leiden α/β | 0.7/0.3 | 负荷相关性主导, 地理为补充 | 固定 |
| Leiden γ | 1.0 | CPM 默认分辨率 | 用户可通过场景参数覆盖 |
| ARI 一致性阈值 | 0.8 | 社区检测文献惯例 | 固定 |

### 3.2 OPTICS 与 k-medoids 的协同

OPTICS 用于空间分区（建筑 → zone 边界建议），k-medoids 用于时序降维（全年 3624 h → |T| 典型日）。两者互补——OPTICS 不感知时序模式（纯空间），k-medoids 不感知空间邻接（纯时序）。HI 和 Leiden 联合验证两者的产物——zone 内建筑集群的时序模式是否均一（HI），空间是否紧凑（Leiden 地理邻接权重）。

### 3.3 失败处理

若 ARI < 0.8（OPTICS 分区与 Leiden 社区检测不一致）：
1. 尝试 $\gamma \in \{0.8, 1.0, 1.2, 1.5, 2.0\}$——调节 Leiden 分辨率
2. 若仍不一致 → 标记 zone 分区为"低置信度"→ 在 UI 中提示用户手动审查
3. 用户可手动调整 zone 边界或接受 OPTICS 分区（OPTICS 有密度聚类的物理直觉支撑——Leiden 是交叉验证而非权威）

## 4. 验证策略

待 Sprint 5 实现后验证：
1. 对已知 ground truth 的合成城市（手动划分 zone + 随机扰动建筑坐标）→ OPTICS 聚类 ARI vs 真实 zone 标签——预期 >0.85
2. 对 CABR 真实数据（若提供建筑级坐标）→ 运行全管线（OPTICS → HI → Leiden）→ 检查诊断一致性
3. 对北京规模（Z = 36）→ 测试 Leiden 社区检测的复合边权重图（~120–180 节点）→ 求解时间 <1 s

## 5. 参考与交叉引用

### 算法推导

- 推导 04（层级分解误差）——聚合误差上界——HI 低时聚合误差超过 2%
- 推导 03（两阶段分解）——k-medoids 典型日聚类
- D4（分类阈值推导）——建筑密度系数 $\alpha$ 的定义

### 外部文献

1. **Ankerst, M., Breunig, M. M., Kriegel, H. P., & Sander, J.** (1999). OPTICS: Ordering points to identify the clustering structure. *ACM SIGMOD Record*, 28(2), 49–60. DOI: 10.1145/304181.304187. OPTICS 原始论文——Xi 提取方法。
2. **Jafari-Marandi, R., Hu, M., & Omitaomu, O. A.** (2016). A distributed decision framework for building clusters with different heterogeneity settings. *Applied Energy*, 165, 393–404. DOI: 10.1016/j.apenergy.2015.12.088. HI 原始定义——簇内成员相似度。
3. **Traag, V. A., Waltman, L., & van Eck, N. J.** (2019). From Louvain to Leiden: guaranteeing well-connected communities. *Scientific Reports*, 9(1), 5233. DOI: 10.1038/s41598-019-41695-z. Leiden 算法——优于 Louvain 的社区检测。

### 内部文档

- `thermanexus/forge/clustering.py`——OPTICS 实现 + 密度系数（规划中, Sprint 5）
- `thermanexus/forge/diagnostics.py`——HI + 聚合误差审计 + Leiden（规划中, Sprint 5）
- `thermanexus/physics/building.py`——`Building1R1C.net_demand()`——HI 的输入（逐时热需求）

---

*本推导用于竞赛报告附录 X.4。OPTICS（Ankerst 1999）+ HI（Jafari-Marandi 2016）+ Leiden（Traag 2019）三者从原文献翻译到 ThermaNexus 变量空间——公式改写 + 参数选择 + 协同逻辑。非原创方法——给出适配形式与参数来源。*
