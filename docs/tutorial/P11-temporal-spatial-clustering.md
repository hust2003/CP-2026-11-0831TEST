# P11 时序降维与空间聚类 (Temporal Reduction and Spatial Clustering)

> 目标读者：全体成员
> 前置知识：线性规划基础（P1/P2）、典型日在投资 LP 中的角色（P3 第 5 节）、集中供热分区概念（P4 第 3 节）
> 关联项目文件：`thermanexus/forge/clustering.py`（OPTICS + 密度系数 + k-medoids re-export，~120 行）、`thermanexus/data/clustering.py`（k-medoids 核心实现，~90 行）、`thermanexus/forge/diagnostics.py`（HI + 聚合误差审计 + Leiden 交叉验证，~180 行）、`thermanexus/forge/classification.py`（范式分类规则引擎，~60 行）
> 关联架构文档：[architecture-overall.md](../../docs/design/architecture-overall.md) §3.1（递归聚合分解）、§7.2（两阶段分解）、§4.4.3（clustering.py）、§4.4.6（diagnostics.py）
> 关联推导：[推导 X4](../derivations/cross-disciplinary/X4-optics-clustering-hi-leiden.md)
> 关联设计决策：[DECISIONS.md](../../DECISIONS.md) D34（k-medoids 典型日）、D20（两阶段分解）、"峰值容量约束——典型日双重职能分离"（2026-06-15）
> 预估阅读时间：50 min

---

## 1 为什么需要聚类降维

### 1.1 投资 LP 的变量规模问题

投资 LP（investment LP）需要同时优化所有候选热源的容量配置。模型的决策变量数量与时间维度的长度 $|T|$ 成正比。典型中国北方城镇采暖季长约 151 天（10 月 15 日至次年 4 月 15 日），逐时离散化后 $|T| = 151 \times 24 = 3624$ 小时。在 ThermaNexus 的标准配置下（$|I| = 8$--$14$ 个热源、$|S| = 2$--$5$ 个储热设备、$|Z| = 4$--$6$ 个空间分区），全季节逐时投资 LP 的变量规模约为 250K、约束约 200K。

即使 ThermaNexus 采用纯 LP 策略（SOS2 分段线性化，不引入二进制整数变量），250K 变量的 simplex 求解仍需 30--120 秒（HiGHS 求解器，Apple M 系列芯片）。此求解时间在单次场景分析中可接受，但在以下场景中不可行：

- **Pareto 前沿扫描**：ε-约束法需要求解 10--20 个单目标 LP 以构造完整的 Pareto 前沿曲线——若每个点耗时 60 秒，总耗时达 10--20 分钟。
- **管径枚举**：`forge/pipe_sizing.py` 对每根候选管段独立枚举 5--8 个公称直径组合，每个组合需跑一次投资 LP 验证总成本——30 条管段 × 6 个直径 × 60 秒 = 3 小时。
- **聚合误差审计**：`forge/diagnostics.py` 对 $K \in \{6, 12, 18, 24\}$ 各跑一次投资 LP——4 × 60 秒 = 4 分钟，仅审计一项。

核心矛盾是：投资 LP 需要全季节的需求特征来做容量决策，但不需要每一小时的精确调度细节。两类信息在时间尺度上是分离的——容量决策依赖统计分布（需求的中位数、方差、极端值），而调度决策依赖时序连续性（储热充放的因果链）。这一观察直接引出两阶段分解策略。

### 1.2 关键洞察：许多小时是相似的

采暖季中的许多小时具有相似的热需求模式——相同（或接近）的室外温度、相似的太阳辐照度、同一建筑物。从信息论角度看，3624 小时的需求数据并非 3624 个独立信息——它们分布在由室外温度和建筑热惰性共同决定的低维流形上。将 3624 个逐时向量按"天"分组（每天 24 小时），可发现：

- 温和日（$T_\text{amb} \approx 5\,^\circ\text{C}$）：每天的需求曲线高度相似——它们形成概率密度中的一个"密集团"。
- 寒潮日（$T_\text{amb} \approx -15\,^\circ\text{C}$，连续 3--5 天）：出现频率低但需求显著偏离均值——它们是分布尾部的"稀疏点"。
- 过渡日（$T_\text{amb} \approx 0\,^\circ\text{C}$，季初季末）：需求波动大但绝对值低——对总成本贡献小。

聚类方法的目标是：从 151 天中选取 $K$ 个代表性天（典型日，typical days），用它们的 24 小时需求曲线近似代表整个采暖季的需求分布。$K$ 典型小（6--24），远小于 151——时序维度从 3624 小时降至 $K \times 24 = 144$--$576$ 小时，变量规模减少 6--25 倍。

### 1.3 项目中的两类聚类问题

ThermaNexus 涉及两类性质不同的聚类问题：

| 维度 | 时序聚类 (Temporal) | 空间聚类 (Spatial) |
|------|---------------------|---------------------|
| 聚类对象 | 151 天的每日 24h 需求向量 | 新建区域内的建筑坐标点 |
| 算法 | k-medoids (PAM) | OPTICS (密度聚类) |
| 输出 | $K$ 个典型日 + 聚类权重 | 每栋建筑的 zone 标签 + 噪声点标记 |
| 消费方 | 投资 LP (`optimization/investment.py`) | `forge/classification.py`（范式分类） + 用户确认 → 场景 JSON 的 `spatial.zones` |
| 所在文件 | `data/clustering.py`（核心） → `forge/clustering.py`（re-export） | `forge/clustering.py` |
| 决策类型 | 时序降维——减少 $|T|$ | 空间分区——确定 zone 边界 |
| 文献来源 | Marquant et al. (2017) | Ankerst et al. (1999); Marquant (2017) 区域供热应用 |

两类问题使用不同的算法，原因在于数据类型和聚类目标的根本差异：时序数据以欧几里得距离度量日与日之间的相似性，且需要聚类中心为真实存在的日（物理可解释）；空间数据以地理距离度量建筑之间的邻近性，且城市建筑密度天然非均匀（不同区域密度可相差一个量级）。

---

## 2 典型日选取——k-medoids 聚类

### 2.1 k-means 与 k-medoids 的选择

标准 k-means 算法以欧几里得空间中连续点作为聚类中心（centroid），定义为簇内所有点的算术平均：

$$c_k = \frac{1}{|C_k|} \sum_{i \in C_k} x_i$$

此定义在典型日选取中有两个缺陷：

1. **质心不是真实日**：$c_k$ 是 $C_k$ 内各日需求向量的逐时平均——但这可能不对应任何一个真实存在的日。物理可解释性是典型日方法的关键优势——用户可以追问"1 月 15 日是第 3 类的代表日，它的室外温度是 $-8\,^\circ\text{C}$，供温需求是 $72\,^\circ\text{C}$——这个典型日是否合理？"若 $c_k$ 是虚拟向量，无法进行此类验证。

2. **对异常值敏感**：算术平均受极端值影响。若簇内混入一个异常天（如传感器故障导致需求虚高），k-means 的质心会被拉向异常值——所有正常的成员日被错误地分配给一个"偏斜"的聚类中心。

k-medoids（PAM — Partitioning Around Medoids, Kaufman & Rousseeuw 1987）解决上述问题：medoid 定义为簇内到所有其他成员距离之和最小的**实际数据点**：

$$m_k = \arg\min_{i \in C_k} \sum_{j \in C_k} d(x_i, x_j)$$

medoid 始终是簇内的一个真实日——它是"最中心"的真实样本，天然具有物理可解释性。此外，medoid 对噪声和异常值具有鲁棒性——一个孤立的异常点不可能被选为 medoid（它到所有正常点的距离之和极大），也不会通过算术平均传播到质心。

### 2.2 距离度量与数据准备

两个日 $i$ 和 $j$ 之间的相似性用欧几里得距离度量：

$$d(\text{day}_i, \text{day}_j) = \|\mathbf{d}_i - \mathbf{d}_j\|_2 = \sqrt{\sum_{h=0}^{23} \sum_{z \in Z} \left(q_{i,h,z} - q_{j,h,z}\right)^2}$$

其中 $\mathbf{d}_i \in \mathbb{R}^{24 \cdot |Z|}$ 是第 $i$ 天所有 zone 的 24 小时需求向量被扁平化为一个行向量后的表示，$q_{i,h,z}$ 为第 $i$ 天第 $h$ 小时 zone $z$ 的热需求 [kW]。代码实现中，输入矩阵形状为 `(n_days, 24 * n_zones)`——每行是一个"扁平化日"。

为何不分别对每个 zone 独立聚类？因为 zone 之间的需求具有气候一致性——同一天，所有 zone 经历相同的室外温度。将多 zone 需求拼接为一个向量保留此协变信息。若各 zone 独立聚类，可能选取不同天的 medoid——投资 LP 中不同 zone 调度的是同一组时间步，此不一致性将破坏时间索引的一致性。

### 2.3 PAM 算法步骤

ThermaNexus 在 `data/clustering.py` 中以 NumPy + SciPy 实现了标准 PAM 算法（无第三方聚类库依赖，因 `sklearn_extra` 与 Python 3.14 不兼容）：

```
输入: 需求矩阵 X ∈ R^{n_days × (24·|Z|)}, 聚类数 K
输出: medoid_indices (list[int], 长度 K), weights (list[float], 长度 K)

1. 初始化: 随机选择 K 天作为初始 medoid（不放回抽样）
2. 预计算: 计算全体 cdist(X, X, metric="euclidean") → 距离矩阵 D ∈ R^{n×n}
3. 迭代 (max_iter=100):
   a. 分配: 每个非 medoid 日分配给距离最近的 medoid → labels[i] = argmin_k D[i, medoid_indices[k]]
   b. 更新: 对每个簇 k = 1‥K:
      - 设 C_k = {i | labels[i] = k}
      - 计算簇内每个候选点 i ∈ C_k 到同簇所有其他点的距离和: sum_i = Σ_{j∈C_k} D[i,j]
      - 新 medoid_k = argmin_{i∈C_k} sum_i
   c. 收敛检查: 若 medoid 集合与上轮相同 → 结束
4. 权重计算: w_k = |C_k| / n_days（每簇天数占比，Σ w_k = 1）
```

算法复杂度：步骤 2 的 `cdist` 为 $O(n_\text{days}^2 \cdot 24 |Z|)$；步骤 3b 每轮迭代为 $O(K \cdot |C_k|^2)$，总复杂度约 $O(n_\text{days}^2 \cdot 24 |Z| + \text{iter} \cdot n_\text{days}^2)$。对于 $n_\text{days} = 151$、$K = 12$（典型值），总计算 <0.1 秒——聚类本身不是性能瓶颈。

### 2.4 聚类权重

每个典型日 $k$ 被赋予一个权重 $w_k$，等于其所代表的天数占总天数的比例：

$$w_k = \frac{|C_k|}{n_\text{days}}, \quad \sum_{k=1}^{K} w_k = 1$$

$w_k$ 用于将典型日尺度的成本估算扩展到全季尺度：

$$\text{cost}_\text{annual} \approx \left( \sum_{k=1}^{K} w_k \cdot \text{cost}_\text{daily}(k) \right) \times 365$$

（对于纯采暖季模式，乘以的是采暖季天数而非 365。）注意此近似仅对**线性目标函数**有效——投资 LP 的总成本是各天成本的线性加和（资本成本 + 运行成本），因此加权求和是精确的面积估计。非线性变换（如对成本取对数）会破坏加权求和的有效性——这是额外采用全年运行 LP 做全季验证的原因之一。

### 2.5 K 的选择与权衡

$K$ 是用户可配置参数，默认 $K = 12$（适用于纯采暖季 ~151 天）。$K$ 的取值存在以下权衡：

| K 值 | 典型日数 × 24h | 投资 LP 变量规模 | 求解时间 | 聚合误差 | 适用场景 |
|------|---------------|-----------------|---------|---------|---------|
| 6 | 144 h | ~40K | <10 s | 3--5% | 快速探索、粗筛方案 |
| 12 | 288 h | ~50K | <15 s | 1--3% | 标准采暖季分析（默认） |
| 18 | 432 h | ~60K | <20 s | <1.5% | 高精度校核 |
| 24 | 576 h | ~72K | <20 s | <1% | C13 跨季节储热（需覆盖全年 365 天） |

当 C13 跨典型日储热约束（seasonal storage state-of-charge continuity across typical days）激活时，$K$ 应设为 24——覆盖全年 365 天而非仅采暖季，使储热 SOC 递推有足够的时间覆盖范围。

### 2.6 典型日的双重职能与分离

典型日集合同时承担两个存在内在矛盾的职能（详见 DECISIONS.md, 2026-06-15）：

1. **无偏成本估计**：需要"平均日"——靠近概率密度峰值，确保加权成本估计接近真实的期望成本。
2. **容量可行性**：需要"极端日"——覆盖需求分布的支持集边界，确保安装的容量在全年最极端条件下足够。

k-medoids 天然偏向前者——medoid 是簇内"最中心"点，倾向于避开分布尾部的极端日。因此，ThermaNexus 将这两个职能分离：k-medoids 服务于成本估计；一条独立的峰值容量约束服务于容量可行性：

$$\sum_{i \in I} x^\text{cap}_{i,z} \geq \max_{t} q_{t,z} \quad \forall z \in Z$$

其中 $\max_t q_{t,z}$ 取**全季 3624 小时的最大值**（而非典型日集合内最大值）。这一行约束确保安装容量覆盖全季峰值——典型日不承担确定极端容量的职责。

多日时序依赖（连续寒潮导致储热触底）不在投资 LP 中解决——它由运行 LP 在全季 3624 小时连续时序上自然捕获，并通过松弛报告反馈修正投资 LP 的容量决策。

---

## 3 OPTICS 空间自动分区

### 3.1 问题场景

在新建区域（greenfield）或数据缺失的老旧城区，没有预定义的供热分区（zones）。传统做法是人工划分——工程师依据经验将城区大致分为若干片区，各片区内部建筑相对紧凑。人工分区有两个局限：(a) 经验依赖性强——不同工程师可能给出非常不同的分区方案；(b) 不可复现——方案评审无从验证"为什么边界划在这里"。

ThermaNexus 将此问题建模为**空间密度聚类**：给定建筑分布坐标（经投影后的欧几里得坐标，如 UTM），自动识别建筑密度高的紧密组团，每组对应一个候选 zone。低密度孤立建筑标记为噪声——它们适合分散式热泵而非集中供热管网。

### 3.2 为什么是 OPTICS 而非 DBSCAN 或 k-means

三类算法的适用性分析：

**k-means**：需要预设 $K$（zone 数量），且假设所有簇近球形（等方差）。城市建筑分布显然违反此假设——市中心高密区可能聚为一个球形团，而市郊沿主干道延伸形成狭长条带。k-means 强行将后者切为多个圆形片段，分区结果与实际街区结构不一致。

**DBSCAN**：密度聚类，不需要预设 $K$，但需要一个全局密度阈值 $\varepsilon$（最大邻域半径）。其核心假设是：数据集中所有簇的密度大致相等。城市建筑分布违反此假设——市中心（建筑间距 ~20 m）和远郊（建筑间距 ~200 m）相差一个量级。使用一个固定的 $\varepsilon$ 将表现为：(a) 若 $\varepsilon$ 设小（如 50 m）以适配市中心→远郊建筑全被标记为噪声；(b) 若 $\varepsilon$ 设大（如 300 m）以适配远郊→市中心全部合并为一个巨型簇。

**OPTICS**（Ankerst et al. 1999）：密度聚类，不需要预设簇数，且**不要求全局统一密度阈值**。OPTICS 不直接输出聚类标签——而是输出一个可达图（reachability plot），图中每个点的可达距离反映其所在位置的局部密度。聚类对应于可达图中**持续的低谷区域**（密度持续高于阈值的一段连续点序列）。不同谷可对应不同绝对密度——高密市中心对应深谷（可达距离 ~20 m），低密度远郊对应浅谷（可达距离 ~150 m）——它们都可在同一可达图中被自动识别为不同聚类。

在区域供热分区这一具体应用中，OPTICS 已被 Marquant (2017) 推荐为空间聚合的标准方法。ThermaNexus 沿用此推荐并适配参数到中国城市的建筑间距特征。

### 3.3 核心概念与定义

OPTICS 的四个核心量定义如下（Ankerst et al. 1999, Section 4.2）：

**核心距离** (core distance) $\text{cd}(p)$：点 $p$ 到其第 $\text{MinPts}$ 近邻的距离。若 $p$ 的邻域内点数不足 $\text{MinPts}$，则 $\text{cd}(p)$ 未定义（$p$ 不是核心点）。

$$\text{cd}(p) = \begin{cases} \text{dist}(p, p_{\text{MinPts}}) & \text{if } |N_\varepsilon(p)| \geq \text{MinPts} \\ \text{undefined} & \text{otherwise} \end{cases}$$

**可达距离** (reachability distance) $\text{rd}(p, q)$：$\max(\text{cd}(p), \text{dist}(p, q))$。从点 $p$ 出发"到达"点 $q$ 所需的最小距离——既不能小于 $p$ 的核心距离（$p$ 需要其邻域足够密），也不能小于 $p$ 和 $q$ 的实际距离。

$$\text{rd}(p, q) = \begin{cases} \max(\text{cd}(p), \text{dist}(p, q)) & \text{if } \text{cd}(p) \text{ is defined} \\ \text{undefined} & \text{otherwise} \end{cases}$$

**Xi 提取**：从可达图中提取聚类的算法。设 $\xi = 0.05$（陡度阈值），当可达距离在连续点上从较高水平（低密度）下降超过 $\xi$ 比例到达较低水平（高密度）时，此下降段被识别为聚类的起始边界；相应的上升段（从低到高）被识别为聚类的结束边界。

### 3.4 ThermaNexus 中的参数设定

| 参数 | 值 | 来源依据 |
|------|-----|---------|
| `min_samples` | 4 | 建筑集群最少 4 栋——与 `BuildingCluster` 概念一致 |
| `xi` | 0.05 | Ankerst 原文推荐区间 0.01--0.1 的中值——较小的 $\xi$ 产生更多更细的聚类 |
| `max_eps` | 200 m | 中国北方城市大型热力站服务半径 1--3 km 的下限——建筑间距超过 200 m 不再视为同一 zone |
| `metric` | `"euclidean"` | 建筑坐标使用 UTM 投影后的欧几里得坐标——平面近似在数公里尺度内精度足够 |

### 3.5 实现流程与输出

`forge/clustering.py` 中的 `suggest_zone_partitioning()` 直接调用 scikit-learn 的 `OPTICS` 类：

```python
from sklearn.cluster import OPTICS

clusterer = OPTICS(min_samples=4, xi=0.05, max_eps=200.0, metric="euclidean")
clusterer.fit(building_locations)
labels = clusterer.labels_         # 数组[n], 每栋建筑的zone标签 (-1=噪声)
reachability = clusterer.reachability_  # 数组[n], 可达距离(按访问顺序)
```

返回的 `ZonePartitioningSuggestion` 数据类包含：
- `labels`：每栋建筑的 zone 标签（`-1` 表示噪声/离群点——独立热泵候选）
- `outliers`：布尔掩码——标记哪些建筑被分类为噪声
- `reachability_plot`：可达距离数组（按 OPTICS 访问顺序排列）——用于在前端渲染可达图，使用户直观理解聚类结构

注意：OPTICS 建议的是 zone 边界——最终 zone 定义需经用户确认或调整后写入场景 JSON 的 `spatial.zones` 字段。OPTICS 提供的是数据驱动的初始方案，而非强制规则。

### 3.6 密度系数

`density_coefficient()` 函数为每个由 OPTICS 生成的 zone 计算建筑密集程度：

$$\text{raw\_density}_z = \frac{1}{1 + \bar{d}_z}, \quad \bar{d}_z = \frac{1}{n_z (n_z - 1)} \sum_{i,j \in z, i \neq j} \|p_i - p_j\|_2$$

$$\text{density\_coeff}_z = \frac{\text{raw\_density}_z}{\max_{z'} \text{raw\_density}_{z'}} \in (0, 1]$$

其中 $\bar{d}_z$ 为 zone $z$ 内建筑之间的平均欧几里得距离。密度系数通过以下路径流入范式分类引擎（`forge/classification.py`）：

- $\text{density\_coeff}_z > 0.6$：建筑紧凑——支持集中供热环网（centralized loop）
- $0.3 \leq \text{density\_coeff}_z \leq 0.6$：建筑中等分散——推荐微网（microgrid）
- $\text{density\_coeff}_z < 0.3$：建筑稀疏——集中供热不经济，推荐独立热泵（standalone heat pump）

当密度系数 $< 0.3$ 时，`classify_zone()` 将热密度判定下调一级（环网 → 微网，或微网 → 独立热泵）。

---

## 4 聚类权重与典型日聚合误差

### 4.1 加权成本估算

典型日方法将全季优化问题替换为加权典型日优化问题。设 $K$ 个典型日的调度成本分别为 $c_1, \ldots, c_K$（每日常总运行成本），各典型日权重为 $w_1, \ldots, w_K$（$\sum w_k = 1$），则年化成本的估计为：

$$C_\text{estimated} = C_\text{capital} + n_\text{days} \cdot \sum_{k=1}^{K} w_k \cdot c_k$$

其中 $C_\text{capital}$ 为年化资本成本（由投资 LP 直接决策），$n_\text{days}$ 为全年天数（或采暖季天数）。

### 4.2 聚合误差分解

估计值与真实全季成本之间的偏差称为聚合误差（aggregation error）：

$$\varepsilon_\text{agg} = \frac{|C_\text{estimated} - C_\text{true}|}{C_\text{true}} \times 100\%$$

聚合误差有两个来源：

**簇内方差**：同一簇内各天的实际需求并非完全相同——它们围绕 medoid 有一个分布。加权求和用单一 medoid 的成本代表整个簇，忽略了簇内日的成本差异。簇内方差随 $K$ 增大而减小（每个簇更紧凑）。

**跨日时序依赖被截断**：k-medoids 将每一天视为独立样本——各天的调度相互独立。现实采暖季存在跨日时序依赖：(a) 连续寒潮——5 天连续极低温可能使日储热在第二天触底，而 k-medoids 将每一天的储热充放视为独立决策；(b) 季初季末过渡——10 月与 3 月需求模式相似但热网储热基础不同。

第一个来源可通过增大 $K$ 直接控制；第二个来源需要额外机制处理——C13 跨典型日储热约束在投资 LP 中建立各典型日之间的 SOC（state-of-charge）连续性，部分恢复跨日时序信息。

### 4.3 聚合误差审计

`forge/diagnostics.py` 中的 `audit_aggregation_error()` 通过注入的投资 LP 求解函数，对不同 $K$ 值逐一计算聚类→求解→比较成本，输出推荐 $K$：

```python
n_typical_days_list = [6, 12, 18, 24]
for k in n_typical_days_list:
    medoid_indices, weights = select_typical_days(demand, k)
    # 切片 ModelInput → 构建投资模型 → 求解 → costs[k]

# 推荐: 最小 K 使得成本偏差 < 2%（相对参考 K=24 的成本）
```

典型输出：$K=6$ 偏差 3.8%、$K=12$ 偏差 1.2%、$K=18$ 偏差 0.5%——推荐 $K=12$。审计报告由编排层（API/scripts）消费，用于在求解精度与速度之间做数据驱动的折中。

---

## 5 聚类验证

### 5.1 同质性指数 (HI)

同质性指数衡量 zone 内建筑集群在**负荷模式**上的均一性（Jafari-Marandi et al. 2016）：

$$\text{HI}_z = \frac{2}{|C_z|(|C_z|-1)} \sum_{i,j \in C_z, i < j} \left|\text{corr}(Q_i(t), Q_j(t))\right|$$

其中 $Q_i(t)$ 为建筑集群 $i$ 的全采暖季逐时热需求序列，$\text{corr}(\cdot, \cdot)$ 为 Pearson 相关系数。取绝对值的原因：正相关和负相关均表示模式关联——两个建筑集群若呈完全负相关（一个高时另一个低），它们的组合需求在时间上互补，此结构是有效的集群划分信息。

HI 的阈值设定为 0.7——对应于 $R^2 \approx 0.5$（两集群逐时需求有约一半的共同方差）。HI < 0.7 的 zone 表明其内部集群需求模式差异过大——聚合的可解释变差不足一半——建议重分区或与相邻 zone 合并。

全局 HI 按需求加权平均：

$$\text{HI}_\text{global} = \sum_{z \in Z} w_z \cdot \text{HI}_z, \quad w_z = \frac{D_z}{\sum_{z'} D_{z'}}$$

其中 $D_z$ 为 zone $z$ 的峰值热需求——大 zone 的均一性对全局成本更关键，因而权重更大。

### 5.2 Leiden 社区检测交叉验证

Leiden 社区检测（Traag et al. 2019）提供独立于 OPTICS 的第二种分区方案——以图划分的视角验证 OPTICS 分区的合理性。将建筑集群建模为加权图 $G = (V, E, w)$：

- $V$：建筑集群（通常每 zone 3--5 个集群）
- $E$：若两集群质心距离 $d_{ij} < 500$ m，则连边
- $w_{ij}$：复合边权重——结合负荷相关性与地理邻接：

$$w_{ij} = \alpha \cdot |\text{corr}(Q_i, Q_j)| + \beta \cdot \exp(-d_{ij} / d_0)$$

其中 $\alpha = 0.7$（负荷相关性主成分权重），$\beta = 0.3$（地理邻接辅助权重），$d_0 = 200$ m。图划分使用 scipy 的连通分量检测（阈值 $w_{ij} > 0.5$），在当前的 $|V| \le 30$ 规模下足够有效。

两种分区方案的一致性以**调整兰德指数**（Adjusted Rand Index, ARI）度量：

$$\text{ARI} = \frac{\sum_{ij} \binom{n_{ij}}{2} - \left[\sum_i \binom{a_i}{2} \sum_j \binom{b_j}{2}\right] / \binom{n}{2}}{\frac{1}{2} \left[\sum_i \binom{a_i}{2} + \sum_j \binom{b_j}{2}\right] - \left[\sum_i \binom{a_i}{2} \sum_j \binom{b_j}{2}\right] / \binom{n}{2}}$$

其中 $n_{ij}$ 为同时在 OPTICS 簇 $i$ 和 Leiden 社区 $j$ 中的建筑数，$a_i = \sum_j n_{ij}$，$b_j = \sum_i n_{ij}$。ARI $\in [-1, 1]$——1 为完全一致，0 为随机一致。阈值 $\text{ARI} > 0.8$ 视为分区方案一致——低于此值触发用户审查提示。

### 5.3 验证协同

OPTICS、HI 和 Leiden 三者组成"分区→验证→交叉验证"闭环：

1. **OPTICS** 从建筑坐标自动建议 zone 边界（空间密度视角）
2. **HI** 评估各 zone 内负荷模式的均一性（时序相关性视角）
3. **Leiden** 以图划分独立产生另一种分区方案并与 OPTICS 比对（交叉验证视角）

三者分别从三个不同维度评估分区质量——空间紧凑性（OPTICS）、时序均一性（HI）、网络结构一致性（Leiden）。若三项指标均通过（ARI > 0.8，HI > 0.7），分区方案具有高可信度。若任一指标未通过，`forge/diagnostics.py` 返回具体的改进建议。

---

## 6 在项目代码中的位置

### 6.1 文件与职责

| 文件 | 职责 | 导出符号 |
|------|------|---------|
| `thermanexus/data/clustering.py` | k-medoids 核心实现（PAM + 聚类权重） | `select_typical_days()`, `compute_cluster_weights()` |
| `thermanexus/forge/clustering.py` | OPTICS 空间分区 + 密度系数 + k-medoids re-export | `suggest_zone_partitioning()`, `density_coefficient()`, `select_typical_days`（re-export） |
| `thermanexus/forge/diagnostics.py` | HI + 聚合误差审计 + Leiden 交叉验证 | `audit_homogeneity()`, `audit_aggregation_error()`, `cross_validate_leiden()` |
| `thermanexus/forge/classification.py` | 多范式规则引擎——消费密度系数 | `classify_zone()`, `classify_all_zones()` |

### 6.2 依赖关系

```
data/clustering.py         ← 零内部依赖（仅 NumPy + SciPy cdist）
    ↓ (re-exported by)
forge/clustering.py        ← 依赖 sklearn.cluster.OPTICS + numpy
    ↓ (feed into)
forge/diagnostics.py       ← 依赖 data/clustering.py + Config + ModelInput
    +                        (通过函数注入获得 solve_fn)
forge/classification.py    ← 依赖 forge/clustering.py 的 density_coefficient
```

`select_typical_days` 保留在 `data/` 非 `forge/` 的原因：它是投资 LP 的必经路径（D34 决策）——非可选步骤。`forge/` 不 import `optimization/`（R11 规则）——需 LP 求解的诊断函数通过编排层注入 `solve_fn: Callable`。

### 6.3 使用流程

```
1. 用户上传建筑坐标或选择预设场景
2. forge/clustering.py → OPTICS 建议 zone 边界 → 用户确认/调整
3. forge/clustering.py → 密度系数计算 → 输入 forge/classification.py
4. data/clustering.py → k-medoids 选取 K 个典型日 → 投资 LP
5. forge/diagnostics.py → HI 验证 + 聚合误差审计 + Leiden 交叉验证
6. 若诊断指标未通过 → 提示用户调整分区或增加 K → 返回步骤 2 或 4
```

### 6.4 关键文献

- **Ankerst, M., Breunig, M. M., Kriegel, H. P., & Sander, J.** (1999). OPTICS: Ordering points to identify the clustering structure. *ACM SIGMOD Record*, 28(2), 49--60. DOI: 10.1145/304181.304187. OPTICS 原始论文，定义了核心距离、可达距离和 Xi 提取方法。
- **Marquant, J. F., et al.** (2017). A holarchic approach for multi-scale distributed energy system optimisation. *Applied Energy*, 208, 935--953. 首次将 OPTICS 应用于区域供热空间聚合。
- **Jafari-Marandi, R., Hu, M., & Omitaomu, O. A.** (2016). A distributed decision framework for building clusters with different heterogeneity settings. *Applied Energy*, 165, 393--404. HI（同质性指数）的原始定义。
- **Traag, V. A., Waltman, L., & van Eck, N. J.** (2019). From Louvain to Leiden: guaranteeing well-connected communities. *Scientific Reports*, 9(1), 5233. Leiden 社区检测算法——优于 Louvain 的图划分质量保证。

### 6.5 延伸阅读——相关推导

- [`k-medoids 聚类质量上界`](../derivations/algorithm/18-kmedoids-clustering-quality-bound.md) —— k-medoids 聚类质量上界：K 增大时聚合误差的衰减速率与 K=12 推荐的理论依据
- [`OPTICS + HI + Leiden 三方交叉验证`](../derivations/cross-disciplinary/X4-optics-clustering-hi-leiden.md) —— OPTICS 聚类 + HI 均一性指数 + Leiden 社区检测的三方交叉验证框架
- [`两阶段分解中的典型日双重角色`](../derivations/algorithm/03-two-stage-decomposition.md) —— 典型日聚类的双重角色：无偏成本估计（k-medoids 中心）与容量可行性（独立峰值约束）

---

## 7 习题

**(a)** 给定 5 天的每日 24h 需求向量（仅 1 个 zone，仅展示前 4 小时）：

| 天 | h=0 | h=1 | h=2 | h=3 |
|----|-----|-----|-----|-----|
| A  | 100 | 105 | 110 | 108 |
| B  | 102 | 107 | 112 | 110 |
| C  | 200 | 210 | 220 | 215 |
| D  | 198 | 208 | 218 | 213 |
| E  | 150 | 140 | 130 | 135 |

计算所有 5 对 5 的成对欧几里得距离（可用 4 维向量，忽略其余 20 小时）。假设初始 medoid 为 {A, C}，执行一轮 PAM 的分配和更新步骤后，新的 medoid 是哪两天？聚类权重 $w_1, w_2$ 各为多少？

**(b)** 一个城市有两个区域：市中心（建筑间距约 20 m）和远郊（建筑间距约 200 m）。解释为什么 DBSCAN 使用单一 $\varepsilon$ 值无法同时正确聚类这两个区域。OPTICS 如何通过可达图和 Xi 提取处理这种多密度场景？

**(c)** 若 $K=6$ 个典型日的聚合误差为 4%，$K=12$ 为 1.2%，但 $K=6$ 的 LP 求解时间为 8 秒而 $K=12$ 为 15 秒。在以下两种使用场景中，你会选择哪个 $K$？论证你的选择：
- (i) 用户正在交互式地调整热源组合，每次调整后需要立即看到成本估算和 Pareto 前沿更新。
- (ii) C13 跨季节储热约束已激活，需要覆盖全年 365 天以建立储热 SOC 的跨月递推。

**(d) 进阶题**：假设某场景有 $|Z| = 4$ 个 zone，但你选择的 $K=12$ 个 medoid 天中，有一个 zone（zone 3）的日间需求标准差显著高于其他 zone（簇内 HI = 0.55 < 0.7）。`audit_homogeneity()` 返回的 `recommendation` 字段会包含什么内容？你作为用户，可能的响应措施有哪些？（提示：考虑 zone 重分区、该 zone 单独增加典型日、或接受偏差并标记。）

---

## 参考文献

1. Ankerst, M., Breunig, M. M., Kriegel, H. P., & Sander, J. (1999). OPTICS: Ordering points to identify the clustering structure. *ACM SIGMOD Record*, 28(2), 49--60. DOI: 10.1145/304181.304187.
2. Jafari-Marandi, R., Hu, M., & Omitaomu, O. A. (2016). A distributed decision framework for building clusters with different heterogeneity settings. *Applied Energy*, 165, 393--404. DOI: 10.1016/j.apenergy.2015.12.088.
3. Kaufman, L., & Rousseeuw, P. J. (1987). Clustering by means of medoids. In *Statistical Data Analysis Based on the L1-Norm and Related Methods* (pp. 405--416). North-Holland.
4. Marquant, J. F., Evins, R., & Carmeliet, J. (2017). A holarchic approach for multi-scale distributed energy system optimisation. *Applied Energy*, 208, 935--953.
5. Traag, V. A., Waltman, L., & van Eck, N. J. (2019). From Louvain to Leiden: guaranteeing well-connected communities. *Scientific Reports*, 9(1), 5233. DOI: 10.1038/s41598-019-41695-z.

---

*下一篇：P12 聚类诊断与交叉验证（待发布）*
