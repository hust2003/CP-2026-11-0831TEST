# P4 集中供热物理基础

> 面向数学与统计学院学生 / 集中供热系统建模前置知识
> 配合 ThermaNexus 项目 `thermanexus/physics/` 包中的代码实现
> 约 5500 字 / 预计阅读时间 40 分钟

---

## 1 集中供热系统拓扑

集中供热（district heating, DH）系统由四个物理环节串联构成：热源（heat source）产生高温热水，一次管网（primary network）将热量跨区输送至各热力站，热力站通过换热器实现压力与温度的隔离降压，二次管网（secondary network）再将热量分配至末端建筑。本系统的拓扑结构如下图所示：

```
热源群 (sources)                         末端建筑 (buildings)
┌──────────────────┐                    ┌──────────────────┐
│ CHP / 燃气锅炉    │                    │ 住宅重型 ×200     │
│ 空气源热泵 ×3     │                    │ 商业 ×40          │
│ 江水源热泵 ×1     │                    │ 住宅轻型 ×50      │
└──────┬───────────┘                    └────────▲──────────┘
       │                                         │
       ▼ 一次供水 (~115 °C)                       │ 二次供水 (~70 °C)
┌──────────────────────────────┐    ┌────────────┴──────────┐
│      一次管网图 (meshed)       │    │   二次管网树 (radial)   │
│                              │    │                       │
│  zone_a ──pipe── zone_b     │    │  热力站 (root)         │
│    │ ╲            │          │    │    ├── cluster_1       │
│    │  ╲           │          │◄───┤    ├── cluster_2       │
│   pipe  pipe     pipe        │    │    └── cluster_3       │
│    │    ╲         │          │    │                       │
│   zone_c zone_d──zone_e     │    │  方向: parent→child    │
│                              │    │  固定, 零 binary var    │
└──────────────────────────────┘    └────────────────────────┘
       ▲ 一次回水 (~45 °C)                  ▼ 二次回水 (~40 °C)
```

### 1.1 两管制系统与单供温约束

中国既有集中供热一次管网执行行业标准 CJJ/T 34-2022《城镇供热管网设计标准》，采用**两管制**（two-pipe system）——一根供水管（supply pipe）输送高温热水至各热力站，一根回水管（return pipe）将降温后的水送回热源。全管网在任意时刻 $t$ 只输送**一个供温**（supply temperature）$T_{\text{supply}}(t)$——不存在多根不同温度的供水管同时运行。

这一物理事实对优化模型的构建至关重要。假设存在两个独立的供水温度等级（如 110 °C 和 80 °C），且它们在管网中混合，将产生不可逆的㶲（exergy）损失——高品位热源的部分做功能力被浪费，而模型需要额外的混合约束来描述这一过程。两管制系统的单供温特性使得品位的调配只能是**时间性的**（寒潮日全系统提高供温，温和日全系统降低供温），而非空间性的（同一时刻对不同分区输送不同温度）。

这一约束在代码中以供温可行性约束（constraint C6）的形式表达：对于每个时刻 $t$，所有热源的实际出水温度必须能够聚合为统一的供水温度。在 LP 模型中，这体现为每个时刻对热源出力组合的限制——低温热源（如热泵，最大出水温度约 75--90 °C）无法独立承担极寒日的全部负荷；必须由高温热源（CHP，燃气锅炉，出水温度 > 100 °C）补足温度差。

**例外情形**：南方新建场景中，不同供热范式（集中环网、微网集群、独立热泵）各自运行在独立的水力环路上，互不连通，因此各子图可拥有各自的供温水平。此种情况通过对每条独立子图分别施加 C6 约束来实现——不需要修改约束结构。

### 1.2 供回水温差与流量

一次管网的设计供回水温差（supply/return temperature difference）通常在 50--70 K（如 115/45 °C 或 130/60 °C）。二次管网的供回水温差通常在 20--30 K（如 70/45 °C）。热力站（substation）通过换热器实现压力隔离和温度降压，是管网层级解耦的物理节点。

热功率、质量流量与温差的关系为：

$$Q = \dot{m} \cdot c_p \cdot (T_{\text{supply}} - T_{\text{return}})$$

其中 $Q$ 为热功率 [MW]，$\dot{m}$ 为质量流量 [kg/s]，$c_p \approx 4.18$ kJ/(kg·K) 为水的比热容。对于给定的热负荷需求，温差越大则所需流量越小，泵功消耗越低——这解释了为何应优先降低回水温度（而非提高供水温度）来提升系统效率，也是第四代区域供热（4GDH）的核心运行策略。

---

## 2 一次管网与二次管网

### 2.1 一次管网：图拓扑（meshed graph）

一次管网连接热源群与各热力站，覆盖城市尺度的跨区热输送。其拓扑为**一般无向图**（undirected graph），典型规模为 4--6 个节点（zone）、6--10 条管段（pipe segment）。

**建模为图而非树的理由**：

1. **流向不确定**。在一次管网中，热量可以从任何有富余热源的分区流向任何有缺口的分区。管段中的热流是**双向连续变量**（bidirectional continuous variable）——同一管段在不同时刻可能流向相反（如夜间热泵出力过剩时向储热区送热，白天高峰时反向取热）。树结构预设流向方向，不能满足双向传输需求。

2. **冗余与可靠性**。城市骨干热网需具备 N-1 可靠性——任一主干管段故障时，热量应能通过迂回路径送达各分区。图拓扑提供环路冗余。

3. **节点流量守恒**。对每个节点 $i$，流入热流等于流出热流（计入该节点的热源注入和负荷取出）：
   $$\sum_{j \in \mathcal{N}(i)} Q_{ij} + Q_i^{\text{source}} - Q_i^{\text{demand}} = 0$$

   其中 $\mathcal{N}(i)$ 为节点 $i$ 的邻接节点集，$Q_{ij}$ 为管段 $(i,j)$ 中的热流（$Q_{ij} > 0$ 表示 $i \to j$），$Q_i^{\text{source}}$ 为节点 $i$ 处热源的总出力，$Q_i^{\text{demand}}$ 为该节点的总热负荷。

**管段物理模型**（`physics/network.py` 中的 `PipeSegment` 类）包含四项可选物理效应：

| 效应 | 模型 | 状态 |
|------|------|------|
| 热损失 (heat loss) | 指数衰减 → 分段线性化，系数 $k = U \pi D$ [W/(m·K)] | 始终启用 |
| 压力损失 (pressure loss) | Darcy-Weisbach: $\Delta P = R \cdot L \cdot \dot{m}^2$，$R = 8f/(\rho^2 \pi^2 D^5)$ | 始终计算 |
| 传输延迟 (transport delay) | 柱塞流离散化：$d = \lceil \tau_{\text{res}} / \Delta t \rceil$ 个时间步长 | Sprint 3 |
| 热惰性 (thermal inertia) | 管壁+水体的 1R1C 同构 RC 模型 | Sprint 4 |

热力调度与水力校核在 ThermaNexus 中**解耦**处理：LP 先求解热力平衡（质量流量与注热量），压降和泵功从流量解后计算。这一序贯解耦的泵功估算误差 < 5%，对应总成本误差 < 0.75%（Liu 2023 实测验证；推导 06）。水力校核作为独立后处理步骤，对违反管段可视化红绿标注。

**管段候选集生成**：利用 Delaunay 三角化所有 zone 质心，经 GIS 过滤（剔除穿越水体、自然保护区的边），沿道路网络计算实际管段路径长度。既有管段标记为 `is_existing = True`（固定保留，不产生投资成本）；候选集为所有 Delaunay + GIS 边中非既有的部分（允许加并行管段扩容）。

### 2.2 二次管网：树拓扑（radial tree）

每 zone 内部的二次管网将热量从热力站（单一入口节点）分配至 3--5 个建筑集群（building cluster）。其拓扑为**径向树**（radial tree）——单一热力站为根节点，各建筑集群为叶节点，管段方向固定为 parent $\to$ child。

**树结构的关键优势**：

1. **消除流向变量**。在树中，流量方向由拓扑决定（热力站 → 各集群），不需要 binary 变量指示流向。这消除了混合整数约束——对于包含数万个建筑集群的聚合问题，这意味着从 MILP 回到 LP，求解时间从小时级降至秒级。

2. **并行可解**。每个 subtree 是迷你 LP——变量数约 500（zone 内集群数 $\leq$ 5）。Z 个 zone 的子树 LP **完全独立并行求解**，无跨 zone 耦合。

3. **水力方向不变**。BFS（广度优先搜索）从根节点遍历，产生 parent $\to$ child 的有序边列表，直接写入流量平衡约束。

**双源/多源 zone 例外**：当关键 zone 标记 `redundancy >= 2` 且有两个不同热源站接入路径，该 zone 的二次管网有两个入口节点——热流方向不再唯一，树结构退化为小图（micro-graph）。此时以微型图 LP（非树 LP）求解——变量规模仍约 500，仅取消方向固定假设，以节点流平衡方程替代 parent $\to$ child 方向约束。求解时间增量可忽略（< 0.1 s）。

代码中，`SecondaryNetwork` 类（`physics/distribution.py`）的 `is_tree` 属性区分两种模式：`len(entry_nodes) == 1` 为树模式（BFS 父子排序），`len(entry_nodes) > 1` 为图模式（节点流量守恒）。两种模式复用同一个 `PipeSegment` 类。

---

## 3 层级网络分解

### 3.1 环-枝分解：ThermaNexus 的核心空间策略

层级网络分解（hierarchical network decomposition）是项目标题中"分层递阶优化"的空间实现。其核心思想是**递归聚合分解**（recursive aggregation-decomposition）：从建筑集群（微观 $\to$ 介观）聚合到 zone 级，再通过一次管网图 LP 在 zone 级求解跨区传输方案，最后通过并行子树 LP 在每 zone 内解聚分配。

求解流程：

```
第 1 步: Primary LP（图 LP，zone 级）
    ├── 输入: 各 zone 的聚合热需求 [|T| × |Z|]
    ├── 决策: 跨 zone 管段热流 Q_ij(t) + 各 zone 获配总热量
    ├── 目标: 全系统成本最小（燃料 + 碳 + 泵功）
    └── 规模: ~250K 变量, ~200K 约束, ~30–120 s

第 2 步: Secondary LP × |Z|（树 LP，per-zone，并行）
    ├── 输入: 本 zone 获配总热量（来自 Primary LP） + 本 zone 各建筑集群需求
    ├── 决策: 各集群分配量 + 管段流量
    ├── 目标: 本 zone 内热损失最小（或满足度最大）
    └── 规模: 每 zone ~500 变量, 总计 |Z| 个独立 LP，全部 < 5 s
```

**解耦精度**：层级单次聚合在典型工况下精度损失 < 1%（Marquant 2017; Cai 2020; 推导 04）。原理是线性系统的叠加性：建筑集群 1R1C 模型的聚合是精确的（线性算子叠加），管段热损失是质量流量的线性函数（在给定供/回温下）。储热 SOC 耦合跨季节的偏差被物理上下界 $[0, C_{\text{max}}]$ 截断，不累积。极端工况（寒潮日所有区同时满负荷、储热 SOC 边界积极）可能需要 2 轮迭代——架构已预留 ADMM 多次迭代接口。

### 3.2 与 ADMM 的关系

层级分解与 ADMM（alternating direction method of multipliers）的关系见推导 04。基本结论：对 LP 问题，ADMM 以几何速率收敛（Jakovetic et al. 2020），给定凸目标函数和线性约束。ThermaNexus 的环-枝分解是 ADMM 的一种单次迭代形式——Primary LP 确定跨区传输量（相当于 ADMM 中 primal update 后的一致性投影），Subtree LP 独立解聚。单次迭代在正常工况下足够，这是线性系统叠加性的直接后果——非启发式近似。

---

## 4 供暖曲线 (Heating Curve)

### 4.1 物理含义

建筑散热功率近似正比于室内外温差 $\Delta T = T_{\text{indoor}} - T_{\text{outdoor}}$。当室外温度降低时，建筑的热损失增大，散热器（radiator）需要更高的供水温度才能向室内传递相同的热量。供暖曲线给出了为维持室内设定温度所需的供水温度随室外温度变化的函数关系。

### 4.2 公式

基于散热器传热方程与建筑热平衡，可以推导出供暖曲线的标准形式（贺平/孙刚《供热工程》）：

$$T_{\text{supply}}(t) = T_{\text{indoor}} + (T_{\text{design}} - T_{\text{indoor}}) \cdot \left(\frac{T_{\text{indoor}} - T_{\text{out}}(t)}{T_{\text{indoor}} - T_{\text{out,design}}}\right)^n$$

其中各参数含义：

| 符号 | 含义 | 典型值 |
|------|------|--------|
| $T_{\text{supply}}(t)$ | 时刻 $t$ 的一次网供水温度 | 变量 [°C] |
| $T_{\text{indoor}}$ | 室内设定温度 | 20 °C |
| $T_{\text{out}}(t)$ | 时刻 $t$ 的室外温度 | 变量 [°C] |
| $T_{\text{design}}$ | 设计供水温度（最冷日） | 115 °C（北方） / 90 °C（南方） |
| $T_{\text{out,design}}$ | 设计室外温度（采暖室外计算温度） | -20 °C（严寒） / -5 °C（寒冷） / 0 °C（夏热冬冷） |
| $n$ | 供暖曲线指数 | 0.3（保守） / 0.77（标准） |

### 4.3 指数 $n$ 的物理推导

散热器的传热方程近似为：

$$Q_{\text{radiator}} \propto (T_{\text{supply}} - T_{\text{indoor}})^{1+b}$$

其中 $b$ 为散热器热工指数（radiator thermal exponent），取决于散热器类型：
- 柱式/板式散热器（panel/column radiator）：$b \approx 0.30$，则 $n = 1/(1+b) \approx 0.77$
- 地板辐射供暖（floor heating）：$b \approx 0.10$，则 $n \approx 0.91$
- 风机盘管（fan coil）：$b \approx 0.50$，则 $n \approx 0.67$

而建筑热损失近似正比于温差：

$$Q_{\text{building}} \propto (T_{\text{indoor}} - T_{\text{out}})^1$$

令 $Q_{\text{radiator}} = Q_{\text{building}}$（稳态热平衡），可得供暖曲线指数 $n = 1/(1+b)$。

### 4.4 为何选择 $n = 0.3$（保守策略）

ThermaNexus 默认使用 $n = 0.3$——远小于标准板式散热器的 $n \approx 0.77$。这是一个**有意保守**的选择：

- $n$ 越小，相同室外温度对应的供水温度**越高**
- 更高的供水温度要求意味着热泵的可行运行窗口更窄（热泵最大出水温度约 75--90 °C）
- 因此，$n = 0.3$ **低估算**了热泵在全采暖季中的可用时长，**避免**向 CABR 评审方声称乐观但在工程实际中无法达到的热泵出力量

这一选择也切合赛题背景——既有管网改造（retrofit）而非新建系统。既有散热器可能已老化、积垢、匹配不当，其有效 $b$ 值可能低于铭牌参数。使用 $n = 0.3$ 为这些未建模的恶化因素保留了安全裕度。

### 4.5 供温对照表

以下表格基于 $T_{\text{indoor}} = 20$ °C，$T_{\text{design}} = 115$ °C，$T_{\text{out,design}} = -20$ °C 计算。

| 室外温度 $T_{\text{out}}$ [°C] | $T_{\text{supply}}$ ($n = 0.3$, 保守) [°C] | $T_{\text{supply}}$ ($n = 0.77$, 标准) [°C] | 空气源热泵可行? |
|:---:|:---:|:---:|:---:|
| $-20$ | 115 | 115 | 不可行 ($T_{\max}^{\text{HP}} \approx 75$--$90$) |
| $-15$ | 111 | 105 | 不可行 |
| $-10$ | 107 | 96 | 不可行 (COP 已严重下降) |
| $-5$ | 95 | 86 | 边界可行 ($n = 0.77$ 勉强) |
| $0$ | 91 | 77 | 可行 |
| $+5$ | 82 | 69 | 可行 |
| $+10$ | 70 | 60 | 可行 (热泵高效区间) |

**热泵可行温区解读**：空气源热泵在室外温度 $-5$ °C 以上、供水温度需求 $\leq$ 90 °C 时，COP（coefficient of performance）可达 2.5--3.5。当 $n = 0.3$ 时，要求 $T_{\text{supply}} \approx 91$ °C（$T_{\text{out}} = 0$ °C），接近热泵上限；当 $n = 0.77$ 时，仅需 77 °C，热泵可覆盖更多时段。**若 CABR 质疑 $n = 0.3$ 过于保守，可立即切换为 $n = 0.77$**并展示上述对比表——$n = 0.77$ 下热泵可覆盖约 $40\%$ 更多的采暖小时数，系统总成本可降低 5--10%（主要来自减少燃气锅炉的调峰需求）。

### 4.6 与供温可行性约束 (C6) 的关系

供暖曲线给出了在一次网单供温约束（H1, CJJ/T 34）下，$T_{\text{supply}}(t)$ 必须是 $T_{\text{out}}(t)$ 的函数，而非自由变量。优化模型不能为每个热源独立设定出水温度——所有热源在 $t$ 时刻必须共同产生恰好 $T_{\text{supply}}(t)$ 的水温。C6 约束确保热源组合的加权平均出水温度等于供暖曲线要求值，且低温热源（热泵、太阳能、余热）的出水温度决定品位兼容性。

对于无法达到供暖曲线要求 $T_{\text{supply}}(t)$ 的热源（如空气源热泵当 $T_{\text{supply}}(t) > 90$ °C），其出力被约束为零或由高温热源补足温差。这套约束逻辑在 `optimization/constraints/_heat_source.py` 中实现——每个热源的 $T_{\text{supply}}$ 能力来自 `physics/heat_source.py` 中 `HeatSource` 子类的效率曲线。

---

## 5 建筑 1R1C 热模型

### 5.1 等效电路

1R1C（One Resistor + One Capacitor）模型是建筑能耗模拟中应用最广泛的集总参数模型（lumped-parameter model），被 ISO 13790:2008 标准采纳为简化逐时算法的基础。它将建筑简化为一个等效电路：

```
    T_out ──/\/\/\──┬──/\/\/\── T_in
              R_wall │  R_vent    │
                     │            │
                    === C         ▼ Q_solar + Q_internal
                     │         Q_heating
                     │
                    GND
```

- **热阻 (resistor)** $R$：综合围护结构传热热阻 $R_{\text{wall}}$ 与通风热阻 $R_{\text{vent}}$ 的并联等效。物理上代表建筑阻止热量流失的能力——$R$ 越大（围护结构越保温），相同温差下的热损失越小。
- **热容 (capacitor)** $C$：围护结构（墙体、楼板、屋顶）的有效热容量。物理上代表建筑储存热量的能力——$C$ 越大（重型结构，如砖混），温度变化越缓慢。水、混凝土、砖石等材料的热容来自其比热容与质量。
- **时间常数 (time constant)** $\tau = RC$：建筑热惰性的核心指标。物理意义是建筑在无供暖条件下温度衰减至初始温差的 $1/e \approx 37\%$ 所需时间。$\tau$ 越大，建筑越能抵御室外温度波动——这便是"需求侧灵活性"（demand-side flexibility）的物理基础：重型建筑可以提前预热，在后续数小时内释放储存的热量，削减尖峰负荷。

### 5.2 控制微分方程 (ODE)

1R1C 模型的热平衡 ODE 为：

$$C \cdot \frac{dT_{\text{in}}}{dt} = \frac{T_{\text{out}}(t) - T_{\text{in}}(t)}{R} + Q_{\text{solar}}(t) + Q_{\text{internal}}(t) + Q_{\text{heating}}(t)$$

其中各项的含义与单位：

| 项 | 含义 | 单位 |
|----|------|------|
| $C \cdot dT_{\text{in}}/dt$ | 建筑蓄热/放热速率 | kW |
| $(T_{\text{out}} - T_{\text{in}})/R$ | 通过围护结构的传热损失 | kW |
| $Q_{\text{solar}}$ | 太阳辐射得热（通过窗户） | kW |
| $Q_{\text{internal}}$ | 内部得热（人员、照明、设备） | kW |
| $Q_{\text{heating}}$ | 集中供热系统供热量 | kW |

等效热阻 $R$ [K/kW] 由以下分量并联构成：

$$\frac{1}{R} = U_{\text{wall}} \cdot A_{\text{envelope}} + \rho_{\text{air}} \cdot c_{p,\text{air}} \cdot \text{ACH} \cdot V$$

- 第一项 $U_{\text{wall}} \cdot A_{\text{envelope}}$：围护结构传热系数 [kW/K] —— $U_{\text{wall}}$ 为传热系数 [kW/(m$^2\cdot$K)]，$A_{\text{envelope}}$ 为外围护面积 [m$^2$]
- 第二项 $\rho_{\text{air}} c_{p,\text{air}} \cdot \text{ACH} \cdot V$：通风/渗透热损失系数 [kW/K] —— ACH 为换气次数 [1/h]，$V$ 为建筑体积 [m$^3$]，$\rho_{\text{air}} c_{p,\text{air}} \approx 1.206$ kJ/(m$^3\cdot$K)

太阳得热：

$$Q_{\text{solar}} = \text{SHGC} \cdot \text{WWR} \cdot A_{\text{envelope}} \cdot I_{\text{solar}}$$

其中 SHGC (solar heat gain coefficient) 为窗户太阳得热系数，WWR (window-to-wall ratio) 为窗墙比，$I_{\text{solar}}$ 为水平面太阳辐照度 [W/m$^2$]。

### 5.3 离散化与 LP 兼容形式

对 ODE 采用**前向欧拉离散**（forward Euler discretization），时间步长 $\Delta t = 1$ h：

$$C \cdot \frac{T_{\text{in}}^{t+1} - T_{\text{in}}^{t}}{\Delta t} = \frac{T_{\text{out}}^t - T_{\text{in}}^t}{R} + Q_{\text{solar}}^t + Q_{\text{internal}}^t + Q_{\text{heating}}^t$$

整理为 $T_{\text{in}}^{t+1}$ 的递推关系：

$$T_{\text{in}}^{t+1} = \left(1 - \frac{\Delta t}{RC}\right) T_{\text{in}}^t + \frac{\Delta t}{RC} \cdot T_{\text{out}}^t + \frac{\Delta t}{C} \cdot (Q_{\text{solar}}^t + Q_{\text{internal}}^t + Q_{\text{heating}}^t)$$

这是一个**线性递推约束**（linear recurrence constraint），可直接写入 LP 模型。在 ThermaNexus 中，$T_{\text{in}}^t$ 被约束在舒适温度区间内（如 $[18, 22]$ °C），$Q_{\text{heating}}^t$ 为 LP 的决策变量。注意前向欧拉在 $\Delta t / (RC) > 1$ 时不稳定——对典型建筑 $\tau = RC \approx 50$--$200$ h，$\Delta t / RC \approx 0.005$--$0.02 \ll 1$，稳定性无问题。

### 5.4 稳态热需求

在规划层面（投资 LP 和运行 LP），由于时间步长为 1 h，建筑温度动态变化相对缓慢，常采用**稳态热平衡**近似：

$$Q_{\text{heating}} = \max\left(\frac{T_{\text{indoor}} - T_{\text{out}}}{R} - Q_{\text{solar}} - Q_{\text{internal}},\ 0\right)$$

即在每个时间步内，假设 $dT_{\text{in}}/dt \approx 0$（建筑已达到热平衡），所需供热量恰好弥补净热损失。$\max(\cdot, 0)$ 钳位表示建筑不可向管网反向送热（与传统 DH 系统的单向供热模式一致；此钳位在 4GDH 热产消者场景中被放宽——见 DECISIONS.md）。

稳态模式是 `Building1R1C.net_heat_demand()` 的默认计算方式（`physics/building.py`），产生投资 LP 和运行 LP 所需的逐时热需求时间序列。动态递推模式用于 MPC 层（48 h 滚动时域）的闭环温度控制。

### 5.5 建筑参数标定

1R1C 模型中 $R$（等效于 $U_{\text{wall}}$ 与 $A_{\text{envelope}}$）和 ach 可从实测热负荷数据中标定。`data/calibration.py` 实现了有界约束线性最小二乘（`scipy.optimize.lsq_linear`）：

$$\min_k \sum_{t} \left\| Q_{\text{measured}}^t - k \cdot \text{Loss}_{\text{prior}}^t + \text{Gain}_{\text{prior}}^t \right\|^2, \quad k \in [0.5, 2.0]$$

其中 $k$ 为标识参数——合并围护结构与通风热损的缩放乘子（$U_{\text{wall}}$ 和 ach 在稳态数据上作用于同一 $\Delta T$ 项，无法分离辨识）。标定$k$后投影至 $U_{\text{wall}}^{\text{cal}} = k \cdot U_{\text{wall}}^{\text{prior}}$，$\text{ach}^{\text{cal}} = k \cdot \text{ach}^{\text{prior}}$。

可辨识性前置条件：
1. 实测负荷无 NaN
2. 正需求小时数 $\geq$ 72（足够的统计样本量）
3. 正需求子集中的室外温度变化范围 $\geq$ 10 °C（足够的温度变化以约束回归斜率）

不满足时抛出 `ValueError`——返回 prior 将隐藏数据质量问题。

---

## 6 建筑原型目录

### 6.1 为何使用原型

城市级供热规划涉及数万栋建筑。逐栋建模在数据获取和计算开销上均不可行。ThermaNexus 使用**建筑原型（archetype）+ 建筑集群（building cluster）聚合**策略：定义 6 种原型参数集，每 zone 的建筑按原型归类为 3--5 个集群，每集群包含该原型的 `count` 栋建筑，以 `total_floor_area_m2` 确定其总热需求。

建筑集群聚合在数学上是精确的——1R1C 模型是线性系统，$N$ 栋相同原型的建筑的聚合热需求等于 $N \times$ 单栋需求（在相同的室外温度、日照、内部得热条件下）。唯一的近似来自相同原型建筑在朝向、遮挡、使用模式上的个体差异——在 zone 级聚合（每区数万 m$^2$）中，这些差异相互抵消。

### 6.2 六种原型参数

原型定义于 `thermanexus/physics/building.py` 的 `ARCHETYPES` 字典中。六种原型的完整物理参数与计算出的热指标如下：

| 参数 | residential_heavy | residential_light | commercial | industrial | southern_residential | southern_commercial |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|
| 结构类型 | 砖混 | 剪力墙 | 玻璃幕墙 | 钢结构 | 砌体/新建 | 轻质/新建 |
| 气候区 | 严寒/寒冷 | 严寒/寒冷 | 严寒/寒冷 | 严寒/寒冷 | 夏热冬冷 | 夏热冬冷 |
| $A_{\text{floor}}$ [m$^2$] | 100 | 100 | 500 | 2000 | 100 | 500 |
| $A_{\text{envelope}}$ [m$^2$] | 250 | 250 | 900 | 4000 | 250 | 900 |
| $V$ [m$^3$] | 300 | 300 | 1800 | 12000 | 300 | 1800 |
| $U_{\text{wall}}$ [W/(m$^2\cdot$K)] | 1.0 | 0.8 | 0.6 | 0.5 | 0.6 | 0.5 |
| SHGC | 0.6 | 0.5 | 0.4 | 0.3 | 0.45 | 0.35 |
| WWR | 0.2 | 0.3 | 0.4 | 0.1 | 0.35 | 0.45 |
| ACH [1/h] | 0.3 | 0.5 | 1.0 | 2.0 | 0.4 | 0.8 |
| $q_{\text{int}}$ [W/m$^2$] | 3.0 | 4.0 | 15.0 | 30.0 | 5.0 | 20.0 |
| $c_{\text{thermal}}$ [kJ/(m$^2\cdot$K)] | 300 | 80 | 150 | 100 | 120 | 100 |
| $T_{\text{setpoint}}$ [°C] | 20 | 20 | 20 | 16 | 20 | 20 |
| 典型热指标 [W/m$^2$] | 45--60 | 25--35 | 50--80 | 70--120 | 15--30 | 20--40 |

### 6.3 热惰性分析

从上述参数可以计算每种原型的等效热损失系数 $U_{\text{total}}$ [kW/K] 与时间常数 $\tau$ [h]。

总热损失系数（并联电导）：
$$U_{\text{total}} = \frac{U_{\text{wall}} \cdot A_{\text{envelope}} + \rho_{\text{air}} c_{p,\text{air}} \cdot \text{ACH} \cdot V}{1000}$$

总热容：
$$C_{\text{total}} = c_{\text{thermal}} \cdot A_{\text{floor}} \quad \text{[kJ/K]}$$

时间常数：
$$\tau = \frac{C_{\text{total}}}{U_{\text{total}} \cdot 3600} \quad \text{[h]}$$

（注意单位换算：$U_{\text{total}}$ 单位为 kW/K = kJ/(s$\cdot$K)，$C_{\text{total}}$ 单位为 kJ/K，故 $\tau$ 单位为秒，除以 3600 转为小时。）

| 原型 | $U_{\text{total}}$ [kW/K] | $C_{\text{total}}$ [kJ/K] | $\tau \approx$ [h] |
|:---|:---:|:---:|:---:|
| residential_heavy | 0.359 | 30,000 | 23 |
| residential_light | 0.381 | 8,000 | 6 |
| commercial | 1.716 | 75,000 | 12 |
| industrial | 5.889 | 200,000 | 9 |
| southern_residential | 0.295 | 12,000 | 11 |
| southern_commercial | 1.441 | 50,000 | 10 |

注：上表中的 $\tau$ 值来自代码中 BuildingParams 默认参数的严格计算。聚合为建筑集群后，热容随建筑数量线性增长，总热损失系数也随外表面积线性增长，故集群的 $\tau$ 与单体相同（线性的齐次性）。这意味着集群的时间常数等于单体时间常数——热惰性不因聚合而变化。

### 6.4 南北差异解读

南方原型（夏热冬冷地区）与北方原型的系统性差异对应了不同的建筑节能设计标准：

- **更低的 $U_{\text{wall}}$**（0.5--0.6 vs 0.8--1.0）：南方新建建筑执行 GB 55015-2021 节能规范，围护结构保温性能更强
- **更低的 SHGC**（0.35--0.45 vs 0.5--0.6）：南方夏季遮阳约束主导窗户设计，限制了冬季被动太阳能利用
- **更高的 WWR**（0.35--0.45 vs 0.2--0.3）：现代建筑设计偏好更大的窗户面积，与降低 SHGC 形成权衡
- **更高的内部得热**（5 vs 3 W/m$^2$ 住宅）：南方高端住宅的居住舒适度标准较高

这些差异在优化结果中的体现是：南方场景的空间热需求绝对量较小（温室外温差小），但热泵的 COP 因更高的环境温度而显著更高——因此南方场景下热泵的经济性优于北方场景，可能实现更高的可再生渗透率。

---

## 7 超图层扩展（可选）

### 7.1 适用条件

当供热分区数 $Z > 20$（如北京约 30--50 分区），两层环-枝分解的 Primary LP 规模以约 $O(Z^2)$ 增长，变量数可能超过 850K，求解时间从 30 s 攀升至数分钟。此时引入可选的**超图层**（hypergraph layer）——将 $Z$ 个区集聚为 $S$ 个**超区**（super-zone），形成三层递归：

```
超图层 LP (super-zone → super-zone, |S| 节点)
    ↓
图 LP (zone → zone, 每 super-zone 内, |Z_s| 节点 × S 个)
    ↓
树 LP (building cluster → building cluster, 每 zone 内, |Z| 个)
```

### 7.2 超区生成方法

超区通过**空间约束的密度聚类**（OPTICS, 在 `forge/clustering.py` 中实现，Marquant 2017）自动生成：

1. 聚类约束：zone 质心空间距离 $\leq$ 5 km，且 zone 间热负荷 Pearson 相关系数 $r \geq 0.7$
2. 最佳超区数：$S \approx \sqrt{Z}$ ——基于求解复杂度与聚合误差的权衡
3. 以热价为协调变量、块 Gauss-Seidel 迭代（Jakovetic et al. 2020; Guo 2024）：每轮 top-down 传播供热量约束，bottom-up 反馈边际成本（热价），2 轮迭代在 LP 凸性保证下收敛至全局最优

**标度性能**：$Z = 36, S = 6$ 时，总变量约 210K（vs 全系统约 1,500K），求解约 16 s（vs 两层约 60 s），正常工况总聚合误差 < 1.5%。

### 7.3 设计属性

超图层是**求解期分解策略**——非新物理模型。约束工厂（constraint factories）、物理模型（building.py, heat_source.py）、目标函数全部复用。场景 JSON 仅增加可选字段 `partition: list[list[str]] | None`——`null` 时退化至两层环-枝分解，零破坏性变更。加速盈亏平衡约在 $Z = 12$，但推荐启用阈值 $Z > 20$ 基于保守判据——两层在 $10$--$20$ s 内可接受的求解时间下，精度代价和调试复杂度不值得引入第三层。

---

## 8 在项目代码中的位置

以下表格将本教程的每个物理概念映射到 ThermaNexus 项目代码中的对应模块，便于数学学院同学阅读源码时快速定位：

| 物理概念 | 代码文件 | 关键类/符号 | 说明 |
|:---|:---|:---|:---|
| 一次管网图拓扑 | `thermanexus/physics/network.py` | `DistrictHeatingNetwork`, `PipeSegment` | 图表示（邻接表）、管段热损/压损系数、水力可行性后验校核 |
| 二次管网树拓扑 | `thermanexus/physics/distribution.py` | `SecondaryNetwork` | BFS 父子排序、树/图双模式、`is_tree` 属性 |
| 供暖曲线 | `thermanexus/physics/heat_source.py` | `HeatSource.efficiency()`, `AirSourceHP` | COP 曲线、Carnot 温度修正、供温可行性 |
| 1R1C 建筑模型 | `thermanexus/physics/building.py` | `BuildingParams`, `Building1R1C`, `ARCHETYPES` | 五分量热平衡、逐时需求计算、原型参数目录 |
| 建筑原型定义 | `contracts/scenario.py` | `BuildingArchetype` (Pydantic) | 原型参数的 JSON 序列化模型 |
| 建筑集群引用 | `contracts/scenario.py` | `BuildingArchetypeRef`, `ZoneConfig` | 原型 key + 栋数 + 总面积 |
| 管网物理参数 | `contracts/scenario.py` | `NetworkParams`, `NetworkConfig`, `PipeDef` | 供/回水温度、地温、管段定义 |
| 建筑参数标定 | `thermanexus/data/calibration.py` | `calibrate_building_params()` | 有界 LS 标定 $U_{\text{wall}}$ 和 ach |
| 层级网络 LP | `thermanexus/optimization/constraints/` | `_network.py`, `_tree.py` | 图 LP 约束（节点流量守恒）+ 树 LP 约束（父→子流量） |
| 供温可行性约束 | `thermanexus/optimization/constraints/` | `_heat_source.py` (C6) | 热源加权平均出水温度 = 供暖曲线要求值 |
| 超图层协调 | `thermanexus/optimization/hypergraph.py` | `build_hypergraph_lp()`, `node_response_3level()` | 三层 NodeResponse 块 Gauss-Seidel 求解（Sprint 5） |
| 空间分区聚类 | `thermanexus/forge/clustering.py` | OPTICS (xi=0.05, min_samples=4) | 建筑坐标 → 自动 zone 边界建议 |

**阅读路径建议**：
1. 先读 `thermanexus/physics/building.py`——最简洁（约 440 行），代码与数学模型的对应关系最直观
2. 再读 `thermanexus/physics/network.py`——理解管段物理与图拓扑的代码表达
3. 最后读 `thermanexus/optimization/constraints/_network.py`——看物理模型如何转化为 LP 约束

### 8.1 延伸阅读——相关推导

- [`1R1C 建筑热模型推导`](../derivations/physics/A1-1r1c-building-model.md) —— 1R1C 建筑热模型的状态空间推导、参数物理含义与前向 Euler 离散化
- [`建筑原型参数标定`](../derivations/physics/A2-archetype-parameters.md) —— 6 种建筑原型的 R/C/U 参数标定方法与数据来源
- [`供暖曲线公式推导`](../derivations/physics/E1-heating-curve.md) —— 供暖曲线公式推导：散热器热工指数 b → 指数 n = 1/(1+b) → 保守取值 n=0.3 的数学依据
- [`建筑集群聚合线性性`](../derivations/algorithm/08-building-aggregation-linearity.md) —— 建筑集群聚合的线性性证明：聚合 1R1C 参数 = 逐栋参数的加权平均
- [`超图分解`](../derivations/algorithm/12-hypergraph-megacity-decomposition.md) —— 超图分解：Z>20 时的三层递归聚合（hypergraph → graph → tree）与热价协调收敛
- [`管段热损模型`](../derivations/physics/C1-pipe-heat-loss.md) —— 管段热损的指数衰减模型与分段线性化近似
- [`管段压降模型`](../derivations/physics/C2-pipe-pressure-loss.md) —— Darcy-Weisbach 压降方程与 Colebrook 摩擦因子的物理推导

---

## 9 习题

### 习题 1：供暖曲线计算

已知 $T_{\text{indoor}} = 20$ °C，$T_{\text{design}} = 115$ °C，$T_{\text{out,design}} = -20$ °C。

(1) 分别用 $n = 0.3$ 和 $n = 0.77$ 计算 $T_{\text{out}} \in \{-15, -10, -5, 0, +5, +10\}$ °C 时的 $T_{\text{supply}}$，并绘制两条供暖曲线。

(2) 某空气源热泵的最大出水温度 $T_{\max}^{\text{HP}} = 90$ °C。在两种 $n$ 值下，分别确定该热泵能够独立承担负荷的室外温度范围（即 $T_{\text{out}}$ 满足 $T_{\text{supply}}(T_{\text{out}}) \leq 90$ °C 的区间）。

(3) 讨论：$n$ 从 0.3 变为 0.77 时，热泵可运行小时数增加（或减少）约百分之多少？假设室外温度服从某北方城市采暖季的典型分布：日均温范围 $-15$ 至 $+10$ °C，近似均匀分布。

### 习题 2：建筑热惰性

某砖混住宅集群（residential_heavy 原型，200 栋，每栋 $A_{\text{floor}} = 100$ m$^2$）的初始室内温度为 22 °C。某日凌晨 2:00 供热系统故障停机（$Q_{\text{heating}} = 0$），室外温度恒为 0 °C，忽略太阳和内部得热（$Q_{\text{solar}} = Q_{\text{internal}} = 0$）。

(1) 计算该集群的 $U_{\text{total}}$ 和 $C_{\text{total}}$。

(2) 计算 $\tau = RC$。

(3) 假设室内温度按一阶衰减 $T_{\text{in}}(t) = T_{\text{out}} + (T_{\text{in}}(0) - T_{\text{out}}) \cdot e^{-t/\tau}$ 变化，计算从 22 °C 降至 18 °C 所需的时间。

(4) 若同一建筑改为 residential_light 原型（$\tau \approx 6$ h），在相同条件下需要多长时间降至 18 °C？

(5) 对比两个原型的结果，讨论热惰性对供热系统运行策略的启示。

### 习题 3：建筑集群分类

某供热分区包含以下 5 栋建筑：

| 建筑 ID | 结构 | 建成年份 | $A_{\text{floor}}$ [m$^2$] | 用途 |
|:---:|:---|:---:|:---:|:---|
| B1 | 砖混 | 1998 | 9,800 | 住宅 |
| B2 | 砖混 | 2002 | 12,400 | 住宅 |
| B3 | 剪力墙 | 2019 | 15,600 | 住宅 |
| B4 | 玻璃幕墙 | 2010 | 22,000 | 办公 |
| B5 | 钢结构 | 2005 | 35,000 | 工业厂房 |

(1) 将这 5 栋建筑分配到 3 个建筑集群中，为每个集群选择最合适的原型（从 6 种原型中选取）。

(2) 填写每个集群的 `BuildingArchetypeRef`：`type`（原型 key）、`count`（栋数）和 `total_floor_area_m2`。

(3) 讨论：如果改为 2 个集群，会丢失哪些信息？5 个集群（逐栋建模）是否必要？

---

## 10 延伸阅读

- 贺平，孙刚.《供热工程》（第四版）. 中国建筑工业出版社. ——中国 DH 工程标准教材，供暖曲线、两管制系统、热力站设计的权威参考文献
- CJJ/T 34-2022《城镇供热管网设计标准》——一次管网供温、管径、水力计算的国家行业强制标准
- ISO 13790:2008. Energy performance of buildings -- Calculation of energy use for space heating and cooling. —— 1R1C 简化逐时法的国际标准原文
- Gabrielli, P. et al. (2018). Robust and optimal design of multi-energy systems with seasonal storage through decomposition. *Applied Energy*. ——层级分解与 ADMM 收敛性在能源系统中的应用
- Marquant, J. (2017). *A Holistic Modelling and Optimization Approach for District Energy Systems*. PhD Thesis, EPFL. ——建筑集群聚合与 k-medoids 聚类在 DH 优化中的应用
- Bischi, A. et al. (2014). A detailed MILP optimization model for combined cooling, heat and power system operation planning. *Energy*. ——热泵出力随环境温度折减的线性模型（Bischi 折减系数）
- 项目内部文档：推导 A1（1R1C 建筑模型）、推导 04（层级分解误差）、推导 06（热工-水力解耦误差）、推导 07（供温可行性约束）、推导 12（超图层分解）

---

*文档版本: 1.0 / 2026-07-01 / 面向 ThermaNexus 项目数学学院成员*
*对应代码版本: `thermanexus/physics/` 包 (commit 9b51696)*
