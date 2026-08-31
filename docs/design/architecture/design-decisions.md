# 关键设计决策

> 拆分自 [architecture-overall.md](../architecture-overall.md)
## 7. 关键设计决策

每项决策记录：背景、可选方案、选择、理由、替代方案被拒原因。

### 7.1 面向城市级供热规划的高可解释快速寻优框架（LP + 分段线性化）

**定位**：ThermaNexus 的优化核心不是"退而求其次的纯 LP"，而是**面向城市级供热规划的高可解释快速寻优框架**——选择 LP 是刻意设计，以求解速度、透明性和工程可靠性换取 MILP 的表达力冗余。

**背景**：供热系统包含多种非线性物理——热泵 COP 随室外温度和供水温度变化、CHP 电-热耦合约束、管段指数热损、储热温度分层。传统做法用 MILP（二进制变量 + big-M）。

**可选方案**：

| 方案 | 变量 | 求解时间 | 稳定性 | 可解释性 |
|------|------|---------|--------|---------|
| A. MILP（二进制变量 per 单元） | ~300K (含整数) | 小时级, 可能不可解 | 低 | 中（big-M 逻辑隐式） |
| B. LP + 分段线性化 (SOS2) | ~40K–250K (全连续) | 秒–分钟级 | 高 | 高（每约束 = 物理守恒的线性编码） |
| C. 凸松弛（SOCP） | ~40K | 秒级 | 中 | 低（仅特定非线性可凸化） |

**选择**：方案 B——LP + SOS2 分段线性化。「高可解释」意味着评审者能追溯每一步：COP 分段线性化的断点来自制造商标称数据 → 热平衡约束是热力学第一定律的直接编码 → 储热动态是质量守恒的离散化。

**理由**：
- 城市级规划总需求 ~1,000 MW vs 单机 ~50 MW——舍入误差可忽略
- MILP branch-and-bound 在 30 空间节点 × 14 源规模下易组合爆炸
- HiGHS 原生支持 SOS2——LP 求解稳定且快
- 两阶段验证（投资 LP → 运行 LP 全时序）可检测分段线性化引起的可行性偏差

**被拒方案**：MILP——求解时间不可预测，且整数变量的离散性在规划尺度下不提供额外精度。SOCP——仅管段压损可凸化，COP 曲面和 CHP 可行域不适用。

**分段线性化映射**：

| 非线性 | LP 方案 | 模块 | 段数 |
|--------|---------|------|------|
| 热泵 COP = f(T_ambient, T_supply) | 2D SOS2 双线性网格 (3×3 或 5×5) | `PiecewiseLinear2D` | 3×3–5×4 |
| CHP 电-热可行域 | 凸多边形线性不等式 | `ConvexHull` | 3-6 边 |
| 管段热损 (指数衰减) | 分段管段 (3–5 等长子管段) | `SegmentedPipe` | 3–5 |
| 管段压损 (二次) | 1D SOS2 3 段 | `PiecewiseLinear1D` | 3 |
| 管段建设费用 (凹函数) | 1D SOS2 3 段 | `PiecewiseLinear1D` | 3 |
| 储热温度分层 | 双节点模型 (热/冷体) | `TwoNodeStorage` | — |

**范围限定**：以上"纯 LP"论述适用于 optimization/ 包——连续优化引擎。forge/ 包（离散决策引擎）对拓扑选择（Steiner tree on road graph）和热源站选址使用 MILP——但 forge/ 与 optimization/ 完全解耦（§7.12），MILP 求解的不确定性不影响 optimization/ 的稳定秒级 LP 求解。管径选型以离散枚举（非 MILP）实现，范式分类以规则引擎实现——Forge 并非"MILP 包"，而是"离散决策包"：仅为两个天然二元问题（管段存在性、站址选择）使用 MILP。

### 7.2 两阶段分解

**背景**：全采暖季逐时优化（3624 h × 4–6 zone × 8+ 源）若同时决策容量与调度, 变量规模 ~300K+，即使 LP 也可能 >10 min。

**选择**：投资 LP（典型日, |T| = 144–576 h）决策容量 → 运行 LP（全时序 3624 h）固定容量验证调度。

**典型日的双重角色与分离**：
- 投资 LP 用 k-medoids 选取典型日——保留概率密度的核心区域，服务无偏成本估算
- **但不负责容量可行性**——极端日（峰值负荷）通过单独的约束保证：`Σ capacity[z, tech] ≥ max_{t} demand[t, z]`（全时序最大值，非典型日最大值）
- 运行 LP 检测投资 LP 漏掉的 infeasibility（如多日连续冷波序列——典型日聚类按日切分, 无法捕获跨日时序依赖）

**两级验证闭环**：投资 LP（近似决策）→ 运行 LP（精确验证, 固定容量）→ 若 infeasible → 输出 slack report → 人工/LLM 调整容量 → 重运行 LP。

### 7.3 ε-约束 Pareto（非加权和）

**背景**：成本最小化与碳排放最小化是互斥目标——需要 Pareto 前沿供决策者权衡。

**可选方案**：

| 方案 | 优点 | 缺点 |
|------|------|------|
| A. 加权和 `min (w_cost·cost + w_emission·emission)` | 单次 LP, 快 | 需先验权重; 凹前沿上的点不可达 |
| B. ε-约束 `min cost s.t. emission ≤ ε_k` | 每个点回答"在 ε_k 排放约束下最便宜方案是什么?"; 决策者可滑动 ε | 需多次求解 (n_points 次 LP) |
| C. 多目标进化算法 (NSGA-II 等) | 一次运行得全前沿 | 无最优性保证; 对约束优化问题无效 |

**选择**：方案 B——ε-约束法。

**实现**：`run_epsilon_constraint()` → grill 排放范围 [emission_min, emission_max] → 等距取 n_points 个 ε_k → 每个调用 `build_operation_model()` + `solve()` → filter Pareto 前沿（去除非支配解）。

**交互**：前端 `ParetoChart` 展示散点图——用户点击前沿上任意点 → dashboard 更新为该点对应的容量配置 + 调度方案。

### 7.4 层级网络——环 + 枝

**背景**：单层图模型（zone 级）精度不足——无法分辨同一 zone 内不同建筑原型的热需求差异。全图模型（building 级）变量爆炸——10,000+ 楼宇节点不可解。

**选择**：图（一次网, zone 级, ~6 节点）+ 树（二次网, building cluster 级, 每 zone 3–5 叶节点）。

**理由**：
- 树结构消除流向变量（父→子固定）——子树 LP ~500 变量, 独立可并行
- 二次管网在 primary LP 确定跨 zone 传输后求解——分解为 1 + |Z| 个独立 LP
- 空间精度达建筑集群级 (~5 栋/集群), 变量规模可控
- **树假设的边界**：单热力站单根是默认情况。当关键 zone 从两个不同热源站获得冗余接入（§3.1.2），该 zone 内二次管网退化为小图 LP——取消方向固定，以节点流平衡替代。变量规模不变（~500），仅求解器内部无方向捷径

**关键 zone 冗余供热——源多样性约束**（PLANNED §8.2.3, Sprint 5）：数据中心、医院等关键建筑需双路热网接入（从不同热源站引入两路独立供热）。一次网侧：`forge/topology.py` 新增二元变量 `z_{v,s}`（关键 zone v 是否连接至热源 s），约束 `Σ_s z_{v,s} ≥ r_v`（r_v 为 redundancy 需求），MILP 自动选择两条边不相交通路分别连接不同热源站——等价于电力"双电源"非"双回路"。二次网侧：`distribution.py` 新增 `build_graph_flow_lp()`——双源 zone 切换为微型图 LP，取消方向固定假设。~80 行 Python（forge/topology.py）+ ~60 行 Python（distribution.py 图 LP）。

**超大城市扩展——可选超图层**：Z > 20 时（北京约 30–50 供热分区），两层分解的 Graph LP 规模随 Z² 增长。引入可选的超图层（hypergraph）将 Z 个区集聚为 S ≈ √Z 个超区，以块 Gauss-Seidel 热价协调三层 NodeResponse 求解——求解约 16 s（vs 两层 ~60 s），正常工况误差 <1.5%。超图层是求解期分解策略，非新物理模型——约束工厂、物理模型、目标函数全部复用。配置 `partition: null` 时退化至本节所述的两层环-枝，零破坏性变更。含新建/扩建区域的场景下，一次管网新增管段拓扑由 `forge/topology.py` 的 Steiner MILP 从候选集中选择最优连通子集（既有管段固定保留）。详细推导、误差上界与北京规模数值实例见推导 12。

### 7.5 MPC 双模式——LP + NN

**背景**：MPC 需每 1h 重解 48h 控制问题。LP 模式 ~0.5s——对实时控制足够, 但对回放/演示不够（几百步需数分钟）。NN 模式 ~15ms——可实时回放。

**设计**：LP 是真理源——生成训练数据、定义物理正确性上界。NN 从 LP 学到的不是"物理最优调度"而是"LP 认为的最优调度"。这不影响工程价值——因为我们没有比 LP 更精确的物理基准。

**两种模式**：

| 模式 | 延迟 | 用途 | 失效处理 |
|------|------|------|---------|
| LP mode | <0.5 s | 生产控制、结果验证 | —（始终可用） |
| NN mode | <15 ms | 演示回放、实时交互 | LP fallback 自动接管 |

**训练数据生成**：运行 MPC LP ~10,000 次, 随机初始化状态（SOC, T_indoor）和气象扰动。ResMLP 学习映射 `state → dispatch`。输出经 projection LP (~100 var, <5ms) 确保物理可行性。

### 7.6 需求端抽象

**背景**：赛题提供的数据可能是 SCADA 历史数据, 也可能是建筑信息 + 气象数据。需求源不确定。

**选择**：`DemandSource` ABC——三种实现 (`PhysicsDemandSource`, `HistoricalDemandSource`, `HybridDemandSource`)——统一接口 `get_demand(timestamps, zones) -> dict`。优化层接收 `demand[t, z]` 与来源无关。

**调度侧保持 LP-only**：(a) 投资规划需对未在历史数据中出现的技术做反事实推理; (b) 热平衡/储热动态/管网水力是守恒定律, 不可从数据学习; (c) 竞赛评分奖励显式全链条建模。`benchmarks.py` 将 LP 调度与数据驱动基线（持续性预测 + 规则调度）对比——将"LP-only"从防御主张转化为实证展示。

### 7.7 统一空间选址约束

**背景**：不同热源/储热技术受空间条件限制——太阳能需要用地、江水源需要水体、ATES 需要含水层、BTES 需要适合地质。传统做法：每个技术单独写约束 → 代码碎片化。

**选择**：`SitingConstraints` per zone——所有空间约束集中于一个 Pydantic 模型。`add_siting_constraints()` factory 读取 `zone.siting` → 不可用技术设零容量上限 → LP 自然排除。新增空间约束仅需在 `SitingConstraints` 加一个字段——零 LP 代码修改。站址优化（热源站 MILP + 热力站 MST 枚举 + 储热站 GIS 叠加）由 `forge/siting.py` 在 LP 外部完成——最优站点写入场景 JSON 的 `heat_source_sites` 等字段（§4.4.2）。

### 7.8 GIS 驱动管段生成

**背景**：候选管段集由 Delaunay 三角化所有 zone 质心 + GIS 过滤 + 道路路径长度自动生成——非既有管段的全部 Delaunay 边均进入候选集，允许在已有管段的 zone 对间加并行管段扩容。纯既有管网场景（所有 Delaunay 边均已建）候选集为空则自动跳过。

**选择**：Delaunay 三角化 zone 质心 → 过滤与道路/河流相交的边 → 沿 OSM 道路网络计算路径长度（非欧氏距离, 通过 `osmnx`）。产生稀疏候选集 (1.5–3 边/zone), 可复现且 GIS 可辩护。真实 CABR 坐标数据即插即用——同一管线消费任何坐标。管段候选生成（Delaunay+GIS）和最优拓扑选择（Steiner MILP）分别由 `forge/topology.py` 的两个方法实现；管径选型由 `forge/pipe_sizing.py` 离散枚举完成（§4.4.1, §4.4.5）。

### 7.9 建筑反向潮流——热产消者

**背景**：传统集中供热建筑仅消费热量。但低能耗建筑（U < 0.5）在日照充足时可能净产热——室内温度超过设定点, 多余热量可通过二次网回送。

**选择**：移除热需求计算的 `max(·, 0)` 钳位——净需求可为负。管段流变量和热平衡约束已支持双向流——~5 行代码变更, 架构影响是概念性的（使 ThermaNexus 兼容 4GDH 范式）。

### 7.10 水力-热力解耦验证

**背景**：热力 LP 后需校验水力可行性（压损是否超过泵扬程、节点压力是否满足最低要求）。传统做法：水力约束嵌入 LP → 变量膨胀 + 非线性 → 破坏纯 LP 结构。替代：解耦——先解纯热力 LP → 后验水力校核 → 若不满足, 标红管段, 调泵扬程或增大管径, 重解。

**选择**：解耦 + 可视化。30–120s 优化等待转化为物理演示——评审者看到模型诊断和解决 infeasibility 的过程：管段从红色变为绿色, 泵扬程调整, 系统收敛。

**核心问题**：Forge 生成的管径基于经济流速假设，LP 输出的流量基于热平衡（Kirchhoff 第一定律：节点流量守恒），但环状网的实际流量分配由压力降平衡（Kirchhoff 第二定律：环路压降代数和 = 0）决定。两条并联路径的流量分配是物理定律固定的，不是 LP 自由变量。LP 假设的流量分配可能与水力阻力不匹配——解物理不可实现。

**算法**：Hardy-Cross 迭代法（1936）解环状网水力方程组。输入 LP 输出的管段热功率 + 管网拓扑 + 管径 → 输出物理一致的流量分配与节点压力分布：

```
1. 热功率 → 质量流量转换：ṁ = P / (cp · ΔT)
2. 识别环路：BFS spanning tree → 余树边 → 基本环路集
3. 初始化：分配流量满足节点平衡（Kirchhoff 第一定律）
4. Hardy-Cross 迭代（每环路）：
   ΔP_ij = R_ij · L_ij · ṁ_ij²      （Darcy-Weisbach 压降）
   δṁ = −ΣΔP / (2 · Σ|R·L·ṁ|)      （流量修正量）
   收敛条件：max|δṁ| < ε
5. 节点压力：从热源出发累加 ΔP → 全节点压力
6. 最不利路径：压降最大的热源→用户路径
7. 校核：
   ├── 各管段流速 ∈ [v_min, v_max]？
   ├── 各节点压力 ≥ p_min（汽化压力 + 安全裕度）？
   ├── 最不利路径压降 ≤ 泵扬程？
   └── 总泵功率 = Σ ΔP·ṁ/η ≤ 额定？
```

**输出**：`HydraulicCheckReport`——`is_feasible` 布尔值 + 违规管段列表（含违规类型、实际值、限值、调整建议）+ 节点压力分布 + 临界路径 + 所需泵扬程 + 迭代次数 + 收敛残差。

**模块位置**：`analysis/hydraulic_checker.py`（~200 行）。放在 analysis/ 而非 forge/——消费 LP 结果（流量）+ 物理模型（PipeSegment.pressure_loss_coeff），纯后处理，零反向依赖。复用 `physics/network.py` 的 `PipeSegment.pressure_loss_coeff()` 和 `DistrictHeatingNetwork.adjacency`。

**与 CABR 水力模块的差异**：CABR 建研能碳云管网水力模块（2026-07 上线）是**模拟工具**（给定拓扑 + 管径 → 水力工况），不支持管径优化和环路修正反馈。ThermaNexus 的水力验证是**优化闭环的一环**——校核失败时输出可操作的修正建议，供 forge/pipe_sizing.py 迭代重选管径。

**前端可视化**（PLANNED §8.2.2, Sprint 4）：后端 `solve_with_hydraulic_feedback()` 每次热力-水力迭代后 yield 中间状态（per-pipe ΔP_actual ≤ ΔP_allowable 布尔值 + 当前泵功率）→ 流式传输至前端。`NetworkEditor.tsx` 新增 `violationHighlight` 模式：违反压力约束的管段以红色脉冲动画渲染；收敛时所有管段变绿——播放完整收敛序列。~60 行 Python（`solver.py`）+ ~120 行 TypeScript（`NetworkEditor.tsx` 动画扩展）。

**GIS 地图组件**（PLANNED §8.2.4, Sprint 4）：`components/network/GISMapView.tsx`（新，~250 行 TypeScript）——MapLibre GL JS（BSD，无 API Key）GIS 地图组件。当场景 JSON 含坐标数据时渲染地图叠加层，替代/补充 Cytoscape.js 力导向布局。三级分层：A 级（CABR 提供坐标）→ GeoJSON 叠加；B 级（OSM 伪坐标）→ 类地图可视化；C 级（无坐标）→ 零成本回退当前布局。响应赛题"空"维度的地理信息可视化需求。页面级条件渲染：有坐标 → `<GISMapView>`，无 → `<NetworkEditor>`（当前默认）。

### 7.11 多范式拓扑

**背景**：含新建/扩建区域的场景可能混合三种供热范式——城市核心区的集中环网（含既有管网改造）、中密度区的微网集群、低密度区的楼宇独立热泵。单图拓扑无法表达。

**选择**：场景 JSON 的 `spatial.network` 支持 `list[NetworkConfig]`——每图是独立 LP（共享碳预算）。楼宇级热泵建模为单建筑子树（热源在建筑节点, 零管段流）——无需 LP 结构变更, ~50 行配置扩展。范式自动分类由 `forge/classification.py` 规则引擎完成——三输入维度（热密度、建筑密度、既有管网）→ 三范式标签（§4.4.4）。

| 范式 | 拓扑 | 适用条件 | 热源 |
|------|------|---------|------|
| 集中环网 | 多 zone 互连图 | 热密度 >50 W/m² | CHP + 热泵 + 储热 |
| 微网集群 | 孤立 sub-graph (2–3 zone) | 热密度 20–50 W/m² | 热泵 + 储热 |
| 楼宇热泵 | 单建筑子树 | 热密度 <20 W/m² | 空气源热泵 |

### 7.12 CHP 启停消耗与最小运行时间——双层 LP 收紧（不引入 MILP）

> 背景：实际 CHP 冷态启动成本 ¥5–20 万元/次，最小连续运行 8–24 h。经典建模用 MILP 单元组合引入 0-1 二元变量和 big-M 约束。

**定位**：在 Pure LP 决策（§7.1）框架下，**CHP 启停消耗与最小连续运行时间不通过 MILP 建模**，而是通过双层 LP 收紧近似——两层均为纯 LP，不引入任何二元变量。

**背景**：若将 CHP 启停建模为 full MILP 单元组合：
- 引入 ~|I_CHP| × |T| 个 0-1 二元变量（每 CHP 每时段一个 on/off 指示）
- 最小运行时间约束用 big-M 法：`Σ x_on[τ] ≥ h · (x_on[t] − x_on[t−1])`
- Bischi 2014 在 4 源×24h 系统上 MILP 求解 ~5 min；按 14 源×3624h 推算 wall-clock 30 min+——**不可接受**

**三层保护梯级**：

| 层级 | 机制 | 引入 | 保证 |
|------|------|------|------|
| 1. **物理硬约束** | `source_type="must_run"` + `min_load=40%` | 无新变量类型 | 完全停机 ✗ |
| 2. **L1 startup penalty**（内层 LP） | 目标函数项 `c_start · Σ |x_out[t] − x_out[t−1]|` | 连续非负辅助变量 δ⁺/δ⁻ | 减少穿越 min_load 边界的频次（近似正确） |
| 3. **外层 tightening** | 对违反 run-hours 的短循环区间添加线性下界约束 `x_out ≥ min_load` | 无新变量（对现有变量加下界） | **物理硬约束**：连续运行时间必须 ≥ min_run_hours |

**双层接口**：内层 LP 解 → extract on/off pattern → scan 违反 run-hours 的 u=1 区间 → add tightening 约束 → 重新 LP → 循环直至 pattern 稳定。两层之间的 gap = `(cost_outer − cost_inner) / cost_inner` 是**可报告的质量 bound**——典型场景 gap < 1%，意味着本报告给出的调度方案 (1 + ε)-optimal 且物理可达。

**与 INSIGHTS.md / PLANNED.md / superpowers 的关系**：

| Where | What |
|-------|------|
| 归档 INSIGHTS §4.2发现3深入 | 物理事实 + 㶲-张力 + 三层保护映射 + 推荐路径 |
| 归档 INSIGHTS §5 设计缺口 | "CHP 启停消耗与 㶲-品位-启停张力" |
| report-strategy.md §10.2 问答 | 答辩套话 |
| superpowers/specs/2026-07-06-*-design.md | 数学形式 + 接口契约 |
| docs/archived/plans/2026-07-06-*-plan.md | Task 1-7 实施步骤 |
| **本节（§7.12）** | **架构定位 + 决策理由 + 三层保护**** |

**理由**：

| 方案 | 引入变量 | 求解增量 | Pure LP 兼容 | 可报告 |
|------|---------|---------|-------------|--------|
| A. MILP CHP commitment | ~14×3624 个二元 | 30 min+ | ❌ 破决策 | ✅ 精确 |
| B. 纯启发式 post-processing | 无（黑箱规则） | <1 s | ✅ | ❌ 无 bound |
| **C. 双层 LP 收紧 (本设计)** | ~14500 连续 | <5%（内+外 ≈ 2× LP） | ✅ | **✅ gap 可报告** |

**被拒方案**：A——违反 Pure LP 决策，且提供的精度（CHP 启动时间的物理不确定性 ≥50%）超出模型输入精度；B——无法解释"为什么这个调度是好的"。

**附加价值**：gap 数字是**评审加分项**——它把"我们相信这个方案可行"升级为"本方案 (1+ε)-optimal，ε = 0.8%"。

**实现规格**：详见 [specs/2026-07-06-chp-startup-tightening-design.md](../../superpowers/specs/2026-07-06-chp-startup-tightening-design.md)（算法、接口契约、TDD 策略）。

### 7.13 Forge-Optimization 边界——离散决策与连续优化的分离

**背景**：§7.1 确立了 optimization/ 的纯 LP 策略——所有非线性通过 SOS2 分段线性化处理，零二进制变量。但城市供热规划天然含有离散决策——管段建或不建（二元）、热源站址选哪个（组合）、区域分到哪类（分类）、管径选哪档（离散枚举）。这些离散问题在 §7.1 确立的纯 LP 框架内无法表达。

**选择**：将离散决策从 optimization/ 中分离，置于同级包 forge/ 中。Forge 使用适合离散问题的方法（MILP / 启发式 / 规则 / GIS），在 LP 外部完成所有离散决策，输出为场景 JSON——optimization/ 仅看到固定结构上的连续优化问题。

**边界原则**：

| 原则 | 说明 |
|------|------|
| Forge 回答"系统长什么样" | 拓扑、站址、分区、分类、管径——全部在 LP 外部完成 |
| Optimization 回答"系统该怎么运行" | 容量、调度、SOC——纯 LP + SOS2，固定结构 |
| 代码解耦，计算迭代 | forge/ 不 import optimization/。管径枚举和聚合审计通过 `solve_fn: Callable` 注入——迭代由编排层控制 |
| MILP 求解器隔离 | forge/ 可通过 optional dependency group 使用 Gurobi/COPT——不影响 optimization/ 的 HiGHS 纯 LP 依赖 |

**与 §7.1 的一致性**：§7.1 的"纯 LP"声明现在精确范围为 optimization/——连续优化引擎。forge/ 的 MILP 不是 optimization/ 的 MILP——它是场景生成阶段的一次性离散决策，与 optimization/ 的迭代求解完全解耦。在答辩中，这体现为"离散决策预处理 + 连续优化求解"的两阶段架构——MILP 的求解时间不确定性被隔离在一次性预处理中，不影响 optimization/ 的稳定秒级 LP 求解。

**边界决策——哪些决策归 Forge？哪些归 Optimization？**

| 决策 | 归属 | 理由 |
|------|------|------|
| 管段建或不建 | forge/ | 二元选择——纯 LP 无法表达 |
| 管段直径选型 | forge/ | 离散枚举——标准公称直径有限集 |
| 热源站/热力站选址 | forge/ | 组合选择——纯 LP 无法表达 |
| 区域分类（集中/微网/独立） | forge/ | 离散分类——纯 LP 无法表达 |
| 时空分区（k-medoids/OPTICS） | forge/ | 聚类——非优化问题 |
| 热源/储热容量 | optimization/ | 连续变量——纯 LP 自然表达 |
| 逐时调度 | optimization/ | 连续变量——全时序 LP |
| SOC 轨迹 | optimization/ | 连续变量——储热动态 LP |
| 碳捕集启用/不启用 | forge/ | 离散二元决策——但若启用, 再生热与电耗是连续变量（optimization/） |
| 储热类型选择 | forge/ (启用/禁用) | 场景配置阶段决策——LP 在启用类型中自动选择容量 |

**MILP 规模与可行性**：Steiner 拓扑 MILP（|V| ≤ 36, |E_cand| ≤ 100, 割平面 10–50 轮）和热源站选址 MILP（Z 个独立 MILP × ≤40 二元变量, 可全并发）均为小规模组合优化——HiGHS MILP 模式预计可解，Gurobi/COPT 通过 optional group 提供加速备份。详细形式化见[推导 13](../derivations/algorithm/13-steiner-tree-road-graph-milp.md) 和[推导 14](../derivations/algorithm/14-heat-source-siting-milp.md)。

---

---
