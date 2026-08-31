# Report Citation Map — ThermaNexus

Date: 2026-06-13. Unified citation inventory for the competition report (≤10K words, 10 sections). Sources: [`01-filter.md`](01-filter.md) (28 must-ref + 35 worth-ref), [`02-sorted.md`](02-sorted.md) (reading order + design insights), [`04-cross-disciplinary.md`](04-cross-disciplinary.md) (8-field cross-disciplinary scout, 103 papers).

**Mark convention**: 🟢 = must appear in report body (core methodology or key evidence). 🟡 = include if space permits (supplementary validation, context). 🔮 = future work only (report conclusion/outlook).

---

## 1. Introduction

背景与赛事定位。引用密度低——用 1–2 篇建立行业框架即可。

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 1 | 🟢 **Lund et al. (2014)** — 4th Generation District Heating. *Energy*, 68, 1–11. 2,079 cit. | filter §23 | 4GDH 五项挑战定义；ThermaNexus 三层架构（投资 LP + 运行 LP + MPC）是 Challenge 5（合理规划）的计算实现 |
| 2 | 🟡 **Pfenninger et al. (2014)** — Energy systems modeling for 21st century energy challenges. *Renewable and Sustainable Energy Reviews*, 33, 74–86. 985+ cit. | filter §25 | 方法论总纲：四类模型、四项核心挑战。ThermaNexus 选择 LP 对应"透明度优先"原则，两阶段分解对应"时空分辨率权衡" |
| 3 | 🟡 **Connolly et al. (2010)** — A review of computer tools for analysing renewable energy integration. *Applied Energy*, 87(4), 1059–1082. 1,466 cit. | filter 🟡#32 | 评审 37 个能源工具后结论"无单一工具覆盖所有规划需求"——直接论证 ThermaNexus 存在的必要性 |

---

## 2. Literature Review

综述已有工作，定位 ThermaNexus 的空白填补。引用密度中等。

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 4 | 🟢 **Sameti & Haghighat (2017)** — Optimization approaches in DH and cooling thermal network. *Renewable and Sustainable Energy Reviews*, 82, 3553–3573. 217 cit. | filter §24 | DH 优化方法最全面综述。MILP 在城市级 DH 规划中的可求解性瓶颈——间接论证纯 LP 策略 |
| 5 | 🟢 **Gabrielli et al. (2018)** — Optimal design of multi-energy systems with seasonal storage. *Applied Energy*, 231, 832–845. 565 cit. | filter §9 | 两阶段 MILP + 典型日分解的一级参考文献——ThermaNexus 投资-运行分离架构的直接对标。苏黎世案例：含季节性储能时仍有效 |
| 6 | 🟡 **Guelpa & Verda (2019)** — Thermal energy storage in district heating and cooling systems: A review. *Applied Energy*, 252, 113474. 400+ cit. | filter 🟡#10 | 储热技术综述：显热/潜热/热化学，短期/长期，管网储热/建筑热惯性。覆盖 ThermaNexus 三种储热的物理分类 |
| 7 | 🟡 **Killian & Kozek (2016)** — Ten questions concerning MPC for energy efficient buildings. *Building and Environment*, 105, 403–412. 389 cit. | filter §16 | MPC 建筑应用权威综述。ThermaNexus 的 MPC 设计可在此十个问题框架下逐一定位（灰箱 1R1C、48h 预测窗、舒适度约束） |
| 8 | 🔮 **F8 items from cross-disciplinary scout** — see §10 Future Work | 04-cross-disciplinary.md | 8 个赛后方向：连续温度级联、tube MPC、对偶网络、ADMM 多操作者、事件触发 MPC、可微 MPC、因果发现、部分识别界 |

---

## 3. Model Formulation

方法论核心章。引用密度最高——每个子模型至少 1 篇核心引用。

### 3.1 建筑热模型 (1R1C)

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 9 | 🟡 **Michalak (2014)** — ISO 13790 simple hourly method in Matlab/Simulink. *Building Simulation*, 7, 623–637. | filter 🟡#1 | ISO 13790 5R1C → EnergyPlus 验证；简化为 1R1C 的推导基础 |
| 10 | 🟡 **Bacher & Madsen (2011)** — Identifying suitable models for the heat dynamics of buildings. *Energy and Buildings*, 43(7), 1511–1522. 597 cit. | filter 🟡#2 | 灰箱 RC 模型辨识方法：随机微分方程 + 似然比检验确定最优 RC 阶数 |

### 3.2 热源模型 (COP / CHP)

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 11 | 🟢 **Staffell et al. (2012)** — A review of domestic heat pumps. *Energy & Environmental Science*, 5(11), 9291–9306. | filter §1 | 热泵 COP = f(ΔT) 二次回归系数：空气源 COP = 6.81 − 0.121ΔT + 0.000630ΔT²，地源 COP = 8.77 − 0.150ΔT + 0.000734ΔT²。ThermaNexus 直接嵌入 `heat_source.py` |
| 12 | 🟢 **Verhelst et al. (2012)** — Optimal control for modulating HP with floor heating. *Energy and Buildings*, 45, 1–14. 150 cit. | filter 🟡#23; insights #2 | 恒 COP 假设导致 7–16% 额外运行成本——分段线性化 COP 的定量辩护。Sprint 3 `scripts/cop_comparison.py` 直接验证 |
| 13 | 🟡 **Lämmle et al. (2022)** — HP performance retrofitted to radiator systems. *Energy and Buildings*, 257, 111779. | filter 🟡#4 | 供水温度每降 1K，SPF 提升 0.10–0.13——COP-温度耦合对 DH 优化的关键性 |
| 14 | 🟡 **Fischer & Madani (2017)** — On heat pumps in smart grids: A review. *Renewable and Sustainable Energy Reviews*, 70, 342–357. 377 cit. | filter 🟡#3 | 热泵在智能电网中的灵活性综述；MPC 被识别为主导控制范式 |

### 3.3 管网模型 (热工-水力)

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 15 | 🟢 **Vesterlund et al. (2015)** — A method for the simulation and optimization of district heating systems with meshed networks. *Energy Conversion and Management*, 89, 555–567. 93 cit. | filter §26 | 环网 DH 建模里程碑。常规方法需人为简化消除环网特征——但环网对热流分布有"独特"影响，不能用枝状近似替代。直接支撑 ThermaNexus 图结构热力层 |
| 16 | 🟢 **Wang X. et al. (2021)** — Co-optimization planning of integrated electricity and DH systems. *Applied Energy*, 287, 116553. | filter §3 | 变流量-变温度策略下分段线性化水力约束。三段 SOS2 在工程精度上可与 MILP 方案相当。Benders 分解提供大规模 MILP 扩展路径 |
| 17 | 🟢 **Liu Z. et al. (2023)** — An adaptive double-Newton-iteration hydraulic calculation method for optimal operation of the meshed DH network. *Energy*, 278, 127877. 10 cit. | 04-cross-disciplinary.md Field 4 | 热工-水力解耦误差 ≤5%（与全耦合压力-温度迭代对比）。ThermaNexus 序贯求解的定量精度界——将隐含假设变为显式量化设计选择 |
| 18 | 🟡 **Wang H. et al. (2018)** — Modeling and optimization for hydraulic performance design in multi-source district heating with fluctuating renewables. *Energy Conversion and Management*, 156, 113–129. 66 cit. | filter 🟡#34 | 多源+环网+波动可再生能源造成"严重非线性水力特性"——反向论证为何联立求解困难，支持热力-水力解耦策略 |
| 19 | 🟡 **Wang Y. et al. (2017)** — Hydraulic performance optimization of meshed district heating network with multiple heat sources. *Energy*, 126, 603–621. 79 cit. | filter 🟡#35 | 水力交汇点随热源出力移动，重分配服务范围；泵优化可节电 20–65%。证明水力是独立优化层，非热力调度的附属 |
| 20 | 🟡 **Mork M. et al. (2022)** — Nonlinear Distributed MPC for multi-zone building energy systems. *Energy and Buildings*, 264, 112066. 36 cit. | 04-cross-disciplinary.md Field 6 | 热耦合可分（单次聚合足够），水力耦合需 ADMM。为 ThermaNexus 水力后检查策略提供理论依据 |
| 21 | 🟡 **Gabrielaitiene et al. (2007)** — Temperature dynamics of DH system in Naestved. *Energy Conversion and Management*, 48(1), 78–86. 146 cit. | filter 🟡#6 | DTU 节点法 vs. TERMIS 基准，全系统实测数据验证 |
| 22 | 🟡 **van der Heijde et al. (2017)** — Dynamic equation-based thermo-hydraulic pipe model. *Energy*, 131, 56–70. 186 cit. | filter 🟡#7 | 变流量、变温度、逆流兼容的活塞流管模型；1.7–68× 快于 FVM |

### 3.4 储热模型 (水罐 / 深坑 / 热化学)

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 23 | 🟢 **N'Tsoukpoe et al. (2016)** — Cascade thermochemical storage with internal condensation heat recovery. *Energy*, 104, 132–145. | filter §6 | 㶲分析物理基础：仅高品位热源可为热化学储能充热；级联热回收使㶲效率提升 1.8 倍，高温充热需求降至 55%。为 `add_exergy_constraints` 提供定量依据 |
| 24 | 🟢 **Li Z. et al. (2021)** — Thermochemical seasonal solar energy storage for DH in China. *Energy Conversion and Management*, 247, 114674. | filter §5 | MgO/Mg(OH)₂ 中国气象条件全动态模拟：充热 >150°C、放热 >80°C、能量密度 ~500 kWh/m³、放热贡献 94.6%、集热器面积减少 2/3。ThermaNexus ThermochemicalStorage 默认参数来源 |
| 25 | 🟢 **Graves & Willems (2000)** — Optimizing strategic safety stock placement in supply chains. *Manufacturing & Service Operations Management*, 2(1), 68–83. 320 cit. | 04-cross-disciplinary.md Field 3 | GSM 保证服务模型：SOC_min = k × σ × √(τ_pipe + τ_charge)。储热定容解析下界——为投资 LP 提供 warm-start 和合理性校验 |
| 26 | 🟡 **Dahash et al. (2020)** — Efficient numerical modeling of large-scale TES for renewable DH. *Applied Energy*, 279, 115844. | filter 🟡#8 | 大型深坑/水罐储热多物理场建模旗舰文献 |
| 27 | 🟡 **Sorknæs (2018)** — Simulation method for pit seasonal TES with HP in DH. *Energy*, 152, 533–545. | filter 🟡#9 | 低复杂度深坑储热小时级仿真，丹麦运行数据验证 |
| 28 | 🔮 **Graves & Willems (2008)** — Strategic inventory placement: Nonstationary demand. *Manufacturing & Service Operations Management*, 10(2), 278–287. 107 cit. | 04-cross-disciplinary.md Field 3 | 非平稳需求 GSM——季节性储热需求时间变化的理论解释 |

### 3.5 分段线性化策略

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 29 | 🟢 **Beale & Tomlin (1970) / Beale (1976)** — Special ordered sets and global optimization. *Mathematical Programming*, 10, 57–69. | filter §15 | SOS2 公式原始文献。ThermaNexus 全项目分段线性化（PiecewiseLinear1D/2D、ConvexHull、SegmentedPipe、TwoNodeStorage）的理论源头 |
| 30 | 🟢 **Vielma et al. (2010)** — Mixed-integer models for nonseparable piecewise-linear optimization. *Operations Research*, 58(2), 303–315. 299 cit. | filter §14 | 四种分段线性 MIP 公式统一比较。SOS2 在可分离函数上变量最少、约束最简洁——为选择 SOS2 提供理论依据 |
| 31 | 🟡 **Shao Y. et al. (2024)** — Pump scheduling optimization in WDS based on MILP. *European Journal of Operational Research*, 313(2), 637–651. 18 cit. | 04-cross-disciplinary.md Field 4 | Adaptive piecewise breakpoints: 从 2 个断点开始，仅在误差超限处增加，2–3 次迭代收敛。Sprint 5 应用于 ThermaNexus piecewise 模块 |
| 32 | 🟡 **Papoulias & Grossmann (1983)** — A structural optimization approach in process synthesis-II: Heat recovery networks. *Computers & Chemical Engineering*, 7(6), 707–721. 736 cit. CAS 3区 (1983年经典) | 04-cross-disciplinary.md Field 1 | **转运 LP 公式原始出处**。约束矩阵全幺模——纯 LP 可得整数解。ThermaNexus 首次将此模型引入 DH 㶲约束（Scopus: "DH"+"transshipment" 交叉结果为零）。搭配 **Klemeš et al. (2018, RSER, 1区 Top)** 作为 Pinch Methodology 40 年演进的当代综述 |
| 33 | 🟡 **Klemeš et al. (2018)** — New directions in the implementation of Pinch Methodology. *Renewable and Sustainable Energy Reviews*, 82, 1322–1341. 295 cit. **CAS 1区 Top** | 04-cross-disciplinary.md Field 1 supplement | Pinch Methodology 40 年演进综述——覆盖 HEN、Total Site、Water Integration 到 Emergy。证明转运模型的方法论体系至今成熟且被顶刊认可。与 Papoulias 配对：Klemeš 提供广度，Papoulias 提供深度 |

### 3.6 㶲级联约束

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 34 | 🟢 **Linnhoff & Flower (1978)** — Synthesis of HENs: Systematic generation of energy optimal networks. *AIChE Journal*, 24(4), 633–642. 1,500+ cit. | 04-cross-disciplinary.md Gap 1 | Pinch 分析的创始文献。问题表算法 O(N log N)，输出理论最小高品位热需求。ThermaNexus `physics/pinch.py` 的诊断基准 |
| 35 | 🟡 **Dorotić et al. (2019)** — Economical, environmental and exergetic multi-objective optimization of DH. *Energy Conversion and Management*, 184, 488–503. 76 cit. | filter 🟡#12 | 㶲破坏作为独立优化目标纳入小时级 DH LP 多目标框架 |
| 36 | 🟡 **Li & Svendsen (2012)** — Energy and exergy analysis of low temperature DH. *Energy*, 37(1), 237–248. 170+ cit. | filter 🟡#11 | 低温供热㶲效率量化基准：供回水温从常规降至 55/25°C 的㶲效率增益 |

### 3.7 典型日聚类

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 37 | 🟢 **Nahmmacher et al. (2016)** — Carpe diem: selecting representative days. *Applied Energy*, 164, 574–585. 254 cit. | filter §11 | 层次聚类选取代表性日奠基文献。ThermaNexus `select_typical_days()` 方法论来源 |
| 38 | 🟢 **Kotzur et al. (2018)** — Impact of time series aggregation on optimal energy system design. *Renewable Energy*, 117, 474–487. 321 cit. | filter §12 | k-means/k-medoids/层次聚类系统比较。k-medoids 优于 k-means（medoid 是实际数据点，保留时序特征）。ThermaNexus `compute_cluster_weights()` 框架参考 |
| 39 | 🟡 **Pfenninger (2017)** — Dealing with multiple decades of hourly time series. *Applied Energy*, 213, 303–315. 300 cit. | filter 🟡#17 | 降采样/聚类/启发式方法系统比较；高可再生能源情景的年际变异性风险 |

### 3.8 多目标优化 (ε-约束)

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 40 | 🟢 **Mavrotas (2009)** — Effective implementation of the ε-constraint method (AUGMECON). *Applied Mathematics and Computation*, 213(2), 455–465. 2,119 cit. | filter §13 | AUGMECON 方法：增广目标消除弱 Pareto 解；旁路系数跳过不可行迭代。ThermaNexus `run_epsilon_constraint()` 算法来源 |
| 41 | 🟡 **Mavrotas & Florios (2013)** — AUGMECON2: improved augmented ε-constraint method. *Applied Mathematics and Computation*, 219(17), 8946–8958. 557 cit. | filter 🟡#19 | 改进版：旁路系数 + 动态步长；整数规划精确 Pareto 集 |

### 3.9 层级分解与多尺度耦合

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 42 | 🟢 **Marquant et al. (2018)** — A holarchic approach for multi-scale distributed energy system optimisation. *Applied Energy*, 208, 935–948. | filter §17; insights #5 | OPTICS 聚类将城市级 MILP 智能分解为子优化簇。100× 加速，<1% 精度损失。ThermaNexus BuildingNode → TreeAggregate → GraphAggregate 的架构来源；Concern 1 决议核心证据 |
| 43 | 🟢 **Wirtz et al. (2023)** — 5GDH planning: A Dantzig-Wolfe decomposition approach. *Energy Conversion and Management*, 285, 117028. | filter §18; insights #4 | Dantzig-Wolfe 分解。三个对偶变量（π/μ/β）协调层级聚合；>10 栋建筑时 94% 计算时间缩减。ThermaNexus NodeResponse 对偶价格信号的直接来源 |
| 44 | 🟢 **Jakovetic et al. (2020)** — Primal-Dual Methods for Large-Scale and Distributed Convex Optimization. *Proceedings of the IEEE*, 108(11), 1923–1938. 49 cit. | 04-cross-disciplinary.md Field 6 | LP ADMM 线性收敛（几何速率）的形式化证明。单次聚合 = 单次 ADMM 迭代的理论基础——证明即使需要迭代，收敛也快速可证 |
| 45 | 🟢 **Cai H. et al. (2020)** — Agent-based distributed demand response in district heating systems. *Applied Energy*, 262, 114403. 30 cit. | 04-cross-disciplinary.md Field 6 | Exchange ADMM 在 DH 系统中产生与集中式优化一致的结果，<20 次迭代收敛。独立验证单次聚合精度 |
| 46 | 🟡 **Xue Y. et al. (2020)** — Coordinated dispatch of integrated electric and DH systems using heterogeneous decomposition. *IEEE Trans. Power Systems*, 35(5), 3862–3872. 89 cit. | 04-cross-disciplinary.md Field 2 | 异构分解：EPS 发送 LMP，DHS 发送边界功率。独立验证了 ThermaNexus 的 NodeResponse 聚合模式 |
| 47 | 🟡 **You & Grossmann (2010)** — Integrated multi-echelon supply chain design with inventories under uncertainty. *Computers & Chemical Engineering*, 34(6), 861–875. 130 cit. | 04-cross-disciplinary.md Field 3 | 联合网络-库存设计 MINLP，Lagrangean 松弛 + 分段线性近似。供应链领域对 ThermaNexus 两阶段分解的独立验证 |

---

## 4. Three Distinctive Features

三个插件特性各 1–2 篇核心引用 + 方法论文献。

### 4.1 灵活性改造

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 48 | 🟢 **Li Z. et al. (2024)** — Retrofit Planning and Flexible Operation Using SDDIP. *Applied Energy*, 355, 122345. | filter §10 | 最小出力和爬坡速率作为连续投资决策变量（非二元改造/不改造）。直接指导 `retrofit.py` 变量设计 |
| 49 | 🟡 **Wang Y. et al. (2019)** — Coordinated planning of transmission and coal plant flexibility retrofits. *IEEE Trans. Power Systems*, 34(6), 4732–4743. | filter 🟡#16 | 改造深度作为鲁棒规划决策变量；最小出力从 60% 降至 30–45% |
| 50 | 🟡 **Wang Q. et al. (2017)** — Enhancing power system operational flexibility with flexible ramping products: A review. *Renewable and Sustainable Energy Reviews*, 71, 789–801. 250 cit. | 04-cross-disciplinary.md Field 2 | FRP 框架：爬坡灵活性作为可定价商品。ThermaNexus 可将爬坡约束对偶变量解释为 marginal_ramp_value |

### 4.2 热化学储能

> 引用在 §3.4 已覆盖：N'Tsoukpoe (2016), Li Z. (2021)。本节引用 Wei (2024) 补充 MPC 调度视角。

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 51 | 🟡 **Wei et al. (2024)** — MPC for seasonal thermochemical energy storage in DH. *Energy*, 290, 130245. | filter §4 | 热化学储能嵌入 MPC 框架；80% 热源容量下废热降至 4%；60% 容量时性能下降——论证容量配置的重要性 |

### 4.3 碳捕集

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 52 | 🟢 **Kumar TR, Beiron J et al. (2023/2025)** — Plant and system-level performance of CHP plants equipped with different carbon capture technologies. *Applied Energy*, 338, 120927. 32 cit. **CAS 1区** | 04-cross-disciplinary.md Field 1 follow-up | **主引用**。同一 Chalmers 课题组，MEA 可回收余热 2.09 MJ/kgCO₂，热回收比例 ~64%（与 Beiron 2023 的 64–67% 一致）。2025 corrigendum 修正了原始 3.6× 低报。ThermaNexus `heat_recovery_fraction = 0.65` 参数来源 |
| 53 | 🟡 **Beiron et al. (2023)** — Carbon capture from CHP plants: impact on supply and cost of DH. *IJGGC*, 126, 103906. CAS 3区 | filter §7; insights #1 | **补充引用**。城市能源系统 MILP 中灵活捕集率 (0–90%) 作为决策变量——系统级验证。参数以 Kumar 2023 为准 |
| 54 | 🟢 **Lerbinger et al. (2023)** — Optimal decarbonization strategies for existing districts. *Energy Conversion and Management*, 291, 117297. | filter §8 | CCS 作为投资选项与 HP+储热+PV 并列竞争；DH+CCS 或生物质在密集城区是成本-CO₂ 双最优方案。支持碳捕集作为投资决策变量的设计选择 |

---

## 5. Optimization Results (3 Scenarios)

三个竞赛场景的优化结果展示。引用密度低——主要是中国 DH 转型背景。

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 55 | 🟡 **Zheng W. et al. (2020)** — Cleaner heating in Northern China: potentials and regional balances. *Resources, Conservation and Recycling*, 161, 104952. 60+ cit. | filter 🟡#13 | 1,047 个县级清洁供热潜力-需求映射；88% 城市建筑面积有清洁热源接入。中国 DH 转型定量背景 |
| 56 | 🟡 **Zhang Y. et al. (2022)** — Clean heating in Northern China: roadmap to 2050. *Applied Energy*, 321, 119341. | filter 🟡#14 | 最优路径：~3 kgce/m² 一次能源，~6 CNY/m² 年化成本。为 ThermaNexus 的优化结果提供行业对标基准 |

---

## 6. Economic Analysis

经济分析章。LMP 分解是核心分析工具。

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 57 | 🟢 **Schweppe et al. (1988)** — Spot Pricing of Electricity. Kluwer. 1,500+ cit. | 04-cross-disciplinary.md Field 2 (via Troitzsch 2020) | LMP 三分量分解（λ_energy + λ_congestion + λ_loss）。ThermaNexus `decompose_marginal_price()` 的理论基础——将对偶变量从数字变成可操作诊断 |
| 58 | 🟢 **Troitzsch S. et al. (2020)** — Distribution LMP for combined thermal and electric grid operation. *IEEE PESGM*. 6 cit. | 04-cross-disciplinary.md Field 2 | LMP 概念直接扩展到热-电联合网络——ThermaNexus thermal marginal_price 的直接学术验证 |
| 59 | 🟡 **Bagajewicz (2002)** — Multiple plant heat integration in a total site. *AIChE Journal*, 48(10), 2255–2270. 72 cit. | 04-cross-disciplinary.md Field 1 | 多工厂热集成：直接流连接 + 间接中间流体回路 = ThermaNexus 管输 + 储热。Total Site Integration 命名体系 |
| 60 | 🟡 **Varbanov et al. (2012)** — Total Site targeting with process-specific ΔT_min. *Energy*, 44(1), 52–61. 115 cit. | 04-cross-disciplinary.md Field 1 | 异质 ΔT_min 的 Total Site 集成——等价于 ThermaNexus 各 zone 不同供回温要求 |

---

## 7. Carbon Assessment

碳排放评估章。

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 61 | 🟡 **Čuček et al. (2019)** — Approaches for retrofitting HENs within processes and Total Sites. *Chemical Engineering Research and Design*, 148, 224–244. 62 cit. | 04-cross-disciplinary.md Field 1 | 改造 HEN 综述：启发式/夹点/数学规划/混合方法。既有设施 + 新增——匹配 ThermaNexus 棕色地改造场景 |
| 62 | 🟡 **Filippini M. et al. (2019)** — Impacts of heat metering and efficiency retrofit policy in China. *Environmental Economics and Policy Studies*, 21(2), 203–234. 11 cit. | 04-cross-disciplinary.md Field 7 | DiD 评估中国 HMEER 政策：年节能 10%，~50 Mt CO₂/yr。中国 DH 改造政策评估的因果框架 |

---

## 8. MPC Closed-Loop

闭环控制章——竞赛得分的关键差异化点。引用密度高。

### 8.1 负荷预测 (TFT)

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 63 | 🟢 **Ni et al. (2024)** — Deep learning-based multi-horizon building energy forecasting. *Energy and Buildings*, 303, 113778. | filter §19; insights #3 | TFT 在 8 种方法中点预测和概率预测（P10/P50/P90）均最优：热负荷 CV-RMSE 8.7%。ThermaNexus 选择 TFT 的核心实证支撑 |
| 64 | 🟢 **Song et al. (2025)** — ResNet+TFT for DH heat load prediction. *Energy*, 310, 133289. | filter §20 | 唯一在中文 DH 数据上验证 TFT 的期刊论文——安阳 4 个热力站 MAPE <5%。TFT 在中国集中供热数据上有效的直接证据 |

### 8.2 NN 策略 + LP 投影 (MPC 架构)

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 65 | 🟢 **Bemporad et al. (2002)** — The explicit linear quadratic regulator for constrained systems. *Automatica*, 38(1), 3–20. ~3,300 cit. | 04-cross-disciplinary.md Field 5 | **PWA 存在性证明**：约束线性系统的最优 MPC 策略是分段仿射函数。ReLU 网络可以表示 PWA 函数——证明 ResMLP 是正确的架构选择，非任意设计 |
| 66 | 🟢 **Wabersich et al. (2021)** — A Predictive Safety Filter for Learning-Based Control. *IEEE Trans. Automatic Control*, 66(12), 5697–5712. 199 cit. | 04-cross-disciplinary.md Field 5 | **Predictive safety filter** 正式名称和理论：学习策略提议 → MPC 安全滤波器接受或修正。与 ThermaNexus 的 NN+LP 投影架构完全一致 |
| 67 | 🟢 **Hewing et al. (2020)** — Learning-Based MPC: Toward Safe Learning in Control. *Annual Review of Control, Robotics, and Autonomous Systems*, 3, 269–296. 774 cit. | 04-cross-disciplinary.md Field 5 | 学习型 MPC 分类学：ThermaNexus 属于 category (c)——学习策略 + 优化安全网——最保守最安全的类别 |
| 68 | 🟢 **Donti et al. (2021)** — DC3: A learning method for optimization with hard constraints. *ICLR 2021*. | filter §21 | DC3 框架（NN 预测 → 等式补全 → 不等式修正）。直接对应 ResMLP → Projection LP 三步逻辑。交流最优潮流实验：最多两个数量级加速 |
| 69 | 🟡 **Chen et al. (2018)** — Approximating Explicit MPC Using Constrained Neural Networks. *IEEE Trans. Control Systems Technology*, 26(5), 1683–1696. 231 cit. | 04-cross-disciplinary.md Field 5 | NN 近似显式 MPC，带多面体投影可行性保证——与 ThermaNexus 方法最接近的前期工作 |
| 70 | 🟡 **Zhang et al. (2021)** — Near-Optimal Rapid MPC: Primal-Dual Policy Learning. *IEEE Trans. Control Systems Technology*, 29(3), 1212–1225. 75 cit. | 04-cross-disciplinary.md Field 5 | 对偶网络在线最优性检测——检测 NN 次优并触发 LP 回退。ThermaNexus Gap 3 的解决方案引用 |

### 8.3 不确定性处理

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 71 | 🟢 **Mayne et al. (2011)** — Tube-Based Robust Nonlinear MPC. *Automatica*, 47(6), 1088–1099. 420 cit. | 04-cross-disciplinary.md Field 5 | Tube MPC 基础理论：约束紧化、递归可行性、鲁棒稳定性。P90 替代 = 简化特例（仅对需求约束收紧）。ThermaNexus UncertaintyHandler 接口的理论框架 |
| 72 | 🟡 **Gao et al. (2023)** — Tube-Based Robust MPC for Building HVAC. *Applied Energy*, 340, 121004. 57 cit. | 04-cross-disciplinary.md Field 5 | Tube MPC 应用于建筑 HVAC：24% 成本降低 vs. 确定等价 MPC。DH 级效益预计 5–10% |

### 8.4 MPC 验证

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 73 | 🟡 **Verrilli et al. (2017)** — MPC for DH with TES and flexible loads. *Applied Energy*, 199, 262–278. 142 cit. | filter 🟡#24 | 最接近的集成 DH MPC 工作：MILP-MPC 控制器 + 锅炉 + 储热 + 柔性负荷。ThermaNexus 的对比基准 |
| 74 | 🔮 **Drgona et al. (2022)** — Differentiable Predictive Control. *Nature Communications*, 13, 7289. 65 cit. | 04-cross-disciplinary.md Field 5 | 端到端可微 MPC；Raspberry Pi 建筑演示——赛后在线微调方向 |

---

## 9. Discussion

讨论章——引用密度低。整合跨学科发现的方法论意义。

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 75 | 🟢 **Zecevic M. et al. (2024)** — Structural causal models reveal confounder bias in linear program modelling. *Machine Learning*, 113(3). 1 cit. CAS 4区 (2024新文，内容唯一) | 04-cross-disciplinary.md Field 7 | **唯一 SCM→LP 桥接论文**。LP 参数化从底层 SCM 继承混杂结构——敏感性分析独立性假设声明的理论依据。搭配 **Ehyaei et al. (2024, NeurIPS, CCF-A) + Ehyaei et al. (2025, AAAI, CCF-A)** 证明同一核心洞察（因果结构约束优化问题物理可行性）在 DRO 领域被顶会独立验证——整个研究方向有 CCF-A 支撑 |
| 76 | 🟡 **Clay K. et al. (2023)** — Does LEED certification save energy? *Journal of Environmental Economics and Management*, 121, 102866. 23 cit. | 04-cross-disciplinary.md Field 7 | LEED 认证改造无统计显著节能——工程模型预测 vs. 实际结果的系统性偏差。工程模型结果应带不确定性界报告 |
| 77 | 🟡 **Mardones C. et al. (2021)** — Ex-post evaluation of residential insulation program, Chile. *Energy for Sustainable Development*, 62, 101–112. 9 cit. | 04-cross-disciplinary.md Field 7 | 保温改造改善舒适度但未降低能耗——反弹效应的实证案例。验证 1R1C + T∈[18,22]°C 舒适度约束的设计必要性 |
| 78 | 🟡 **D'Amico B. et al. (2026)** — Who cuts emissions, who turns up the heat? *Energy and Buildings*, 350, 115065. 4 cit. | 04-cross-disciplinary.md Field 7 | 因果 DAG + do-演算：墙体保温 ATE = -19% 用气量，但能源贫困家庭 CATE 接近零。改造效果异质性的因果证据 |

### 数字交付

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 79 | 🟡 **Roberts (2007)** — State of the art: Coordinated & multiple views in exploratory visualization. *ICMV*. 400+ cit. | 04-cross-disciplinary.md Field 8 | CMV 模式的学术基础。ThermaNexus Dashboard 9 图表共享 Context 的 HCI 理论依据 |
| 80 | 🟡 **Heer & Shneiderman (2012)** — Interactive dynamics for visual analysis. *ACM Queue*, 10(2). 500+ cit. | 04-cross-disciplinary.md Field 8 | 可视化交互动力学：brushing、linked views、overview+detail。DashboardSelection Context 的交互设计参考 |
| 81 | 🟡 **Christensen et al. (2025)** / **Kaiser et al. (2024)** / **Garro et al. (2025)** — DH-specific visualization papers | 04-cross-disciplinary.md Field 8 | DH 可视化论文——可引用于数字交付章节 |

---

## 10. Conclusion & Future Work

结论与展望章。引用密度低——仅列出可论证延伸方向的文献。

| # | Citation | Source | Claim It Supports |
|---|---|---|---|
| 82 | 🔮 **Yee & Grossmann (1990)** — Simultaneous optimization models for heat integration-II. *Computers & Chemical Engineering*, 14(10), 1165–1184. 1,191 cit. | 04-cross-disciplinary.md Field 1 | 连续温度区间级联——替代 ThermaNexus 当前三等级㶲分类（赛后） |
| 83 | 🔮 **Kim & Kim (2025)** — DeepLDE: Unsupervised Deep Lagrange Dual with Equation Embedding. *IEEE Trans. Power Systems*, 40(1), 634–647. | filter 🟡#30; insights #7 | 等式约束编译进网络架构，消除后处理投影——5–250× 快于 DC3（赛后） |
| 84 | 🔮 **Chen et al. (2021)** — PROF: Differentiable Projection for Policy Feasibility. *e-Energy 2021*. 无CCF评级 | filter §22; insights #7 | **赛后方向引用**。可微 QP 投影——端到端训练 NN 策略。竞赛采用 Donti 2021 (DC3, ICLR, CCF-A) 作为 NN+LP 投影主引用；PROF 作为可微升级方向的对比引用 |
| 85 | 🔮 **Lu et al. (2020)** — SOCP relaxation for hydraulic-thermal coupling in meshed IES. *IEEE Trans. Smart Grid*, 11(5), 4138–4149. 65 cit. | insights #8 | SOCP 松弛处理 meshed 网络水力可行性——最优性间隙 2.4–5.3% （赛后） |
| 86 | 🔮 **Habib S. et al. (2025)** — Tri-level Hier-ADMM for homes/microgrids/DSO with hydrogen. *Applied Energy*, 400, 126577. 9 cit. | 04-cross-disciplinary.md Field 6 | 三级 ADMM 在 ThermaNexus 可比规模上验证——400+ 户、69 节点、<2h 收敛。多操作者协调扩展方向 |
| 87 | 🔮 **Deng et al. (2024)** — Event-Triggered Robust MPC: Data-Driven. 26 cit. | 04-cross-disciplinary.md Field 5 | 事件触发 MPC——减少 LP 求解次数至 ~200–500/季（赛后） |
| 88 | 🔮 **Weber T. et al. (2025)** — HTE of building energy efficiency retrofits using ML. *Energy and Buildings*, 347. 2 cit. | 04-cross-disciplinary.md Field 7 | ML + 因果推断 HTE 估计——真实建筑数据的改造效果评估（赛后） |
| 89 | 🔮 **Zhang C. et al. (2022)** — Causal discovery FDD for HVAC. *Building and Environment*, 212, 108817. 43 cit. | 04-cross-disciplinary.md Field 7 | do-演算 + SCM 用于 HVAC 故障诊断——赛后因果发现方向 |

---

## Summary Statistics

| Category | Count |
|---|---|
| 🟢 Must appear in report body | 40 |
| 🟡 Include if space permits | 32 |
| 🔮 Future work only | 8 |
| **Total** | **80** |

**Report budget**: ≤10K words. ~40 primary citations is tight but feasible — most citations are one-sentence mentions in methodology sections, not extended discussions. Supporting citations (🟡) should be used selectively based on space remaining after all primary claims are supported.

**Source coverage**:

| Source | Citations contributed |
|---|---|
| `01-filter.md` must-ref (25) | 24 (all except skipped duplicates) |
| `01-filter.md` worth-ref (33) | 16 (selective) |
| `04-cross-disciplinary.md` cross-disciplinary (8 fields) | 27 |
| Domain-specific design insights | 7 (absorbed into `02-sorted.md` + `05-report-citations.md`) |
| `02-sorted.md` reading order | (provides context, not separate citations) |

**Cross-disciplinary integration**: 29 of 80 citations (36%) come from outside the DH/energy domain — chemical process systems, power systems, supply chain, water networks, robotics MPC, ADMM theory, causal inference, HCI visualization. This interdisciplinary breadth is a deliberate strategy to demonstrate methodological rigor beyond conventional DH optimization literature.
