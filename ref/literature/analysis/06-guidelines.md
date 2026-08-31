# ThermaNexus 文献阅读指南

---

## Phase 0: 竞赛与政策背景（3 份）

**比任何论文都优先。** 先理解赛事要求和评分标准，再读文献。

**0a. 赛题文件**

竞赛命题单位 CABR（环能科技）发布的正式比赛方案。包含三个必做场景的定义、五类交付物要求、四项评分标准（模型完备性 50 分 + 算法优化 25 分 + 可视化与分析 15 分 + 代码质量 10 分）。**全员必读，最先读。**

**0b. Zheng W. et al. (2020) — Cleaner heating in Northern China: potentials and regional balances** · *Resources, Conservation and Recycling*（泛读）

1,047 个县级清洁供热潜力-需求映射。88% 城市建筑面积有清洁热源接入。报告中引言放一个关键数字，证明选题有意义。

**0c. Zhang Y. et al. (2022) — Clean heating in Northern China: roadmap to 2050** · *Applied Energy*（泛读）

北方清洁供热最优路径：~3 kgce/m² 一次能源，~6 CNY/m² 年化成本。报告中结论部分放一个对标——LP 优化结果的年化成本和碳排放强度比这个基准好多少。

---

## Phase 1: 总体框架（3 篇）

理解我们构建什么、为什么用这套方法。

**1. Pfenninger et al. (2014) — Energy systems modeling for 21st century energy challenges** · *Renewable and Sustainable Energy Reviews*

方法论总纲。将能源系统模型分为四类，定义四项核心挑战——时空分辨率权衡、不确定性与透明度平衡、复杂性增长应对、人类行为整合。ThermaNexus 的关键设计决策均在此框架下定位：选择 LP 而非 MILP 对应"透明度优先"，两阶段分解对应"时空分辨率权衡"，逐时分辨率对应物理合理性论证。

**2. Lund et al. (2014) — 4th Generation District Heating (4GDH)** · *Energy*

区域供热纲领性文献。定义 4GDH 五项关键挑战：低温供热、低网损、可再生能源整合、智慧能源系统集成、合理规划与成本结构。ThermaNexus 的三层架构（投资 LP + 运行 LP + MPC）是 Challenge 5 的计算实现。

**3. Sameti & Haghighat (2017) — Optimization approaches in DH and cooling thermal network** · *Renewable and Sustainable Energy Reviews*

DH 优化方法最全面综述，覆盖 LP/MILP/MINLP/MPC。明确指出 MILP 在城市级 DH 规划中的可求解性瓶颈，间接论证了我们的 LP + 分段线性化策略。报告方法论章节的标准引用。

---

## Phase 2: 数学基础工具（4 篇）

ThermaNexus 核心技术基础，贯穿所有优化模块。

**4. Beale (1976) — Global optimization using special ordered sets** · *Mathematical Programming*

SOS2 公式的原始文献。SOS2 用有序 λ 权重（至多两个相邻非零）在纯连续变量空间中表示分段线性函数，无需二进制变量。ThermaNexus 全项目采用 SOS2 处理非线性：PiecewiseLinear1D、PiecewiseLinear2D、ConvexHull、SegmentedPipe、TwoNodeStorage。

**5. Vielma et al. (2010) — Mixed-integer models for nonseparable piecewise-linear optimization** · *Operations Research*

四种分段线性 MIP 公式的统一理论比较。为选择 SOS2 提供理论依据——SOS2 在可分离函数上变量数最少、约束结构最简洁。

**6. Mavrotas (2009) — Effective implementation of the ε-constraint method (AUGMECON)** · *Applied Mathematics and Computation*

AUGMECON 方法：增广目标消除弱 Pareto 解，旁路系数跳过不可行迭代。ThermaNexus `run_epsilon_constraint()` 算法来源。

**7. Jakovetic et al. (2020) — Primal-Dual Methods for Large-Scale and Distributed Convex Optimization** · *Proceedings of the IEEE*

分布式凸优化综述。核心结论：**LP ADMM 以几何速率线性收敛**——比一般凸问题的 O(1/k) 快得多。为单次聚合 = 单次 ADMM 迭代提供形式化收敛保证。重点读 §III（ADMM）和 §V（收敛率分析）。

---

## Phase 3: 物理组件模型（8 篇）

先理解管网的理论基础，再看工程实现方案，最后读热泵和储热的组件参数。**管网理论部分按顺序读。**

### 3a. 管网理论基础

**8. Vesterlund et al. (2015) — A method for the simulation and optimization of DH systems with meshed networks** · *Energy Conversion and Management*（泛读）

环网 DH 建模的里程碑。常规方法必须"人为简化以消除环网特征"——但环网对热流分布有"独特"影响，不能用枝状近似替代。直接支撑 ThermaNexus 的图结构热力层：双向流量变量对任意拓扑工作。

**9. Wang H. et al. (2018) — Modeling and optimization for hydraulic performance design in multi-source district heating with fluctuating renewables** · *Energy Conversion and Management*（泛读）

多源 + 环网 + 波动可再生能源造成"严重非线性水力特性"。反向验证了热力-水力解耦策略：正因为联立求解高度非线性，序贯求解是务实的工程选择。

**10. Wang Y. et al. (2017) — Hydraulic performance optimization of meshed district heating network with multiple heat sources** · *Energy*（泛读）

揭示环网核心物理行为：水力交汇点随热源出力移动，重分配服务范围。泵优化可节电 20–65%。证明水力是独立优化层，非热力调度的附属。

### 3b. 管网工程实现

**11. Liu Z. et al. (2023) — An adaptive double-Newton-iteration hydraulic calculation method for optimal operation of the meshed DH network** · *Energy*（泛读）

唯一直接量化 DH 热工-水力解耦误差的论文：序贯解耦方案泵功估算误差 2–5%。短篇，公式为主。

**12. Wang X. et al. (2021) — Co-optimization planning of integrated electricity and DH systems** · *Applied Energy*

变流量-变温度策略下分段线性化水力约束。证明三段 SOS2 在工程精度上可与 MILP 方案相当。为 PiecewiseLinear1D 处理管道压降提供方法论参照。

### 3c. 热泵与储热参数

**13. Staffell et al. (2012) — A review of domestic heat pumps** · *Energy & Environmental Science*（泛读）

热泵 COP 建模的标准参考文献。COP_ASHP = 6.81 − 0.121ΔT + 0.000630ΔT²。系数直接嵌入 `heat_source.py`。

**14. N'Tsoukpoe et al. (2016) — Cascade thermochemical storage with internal condensation heat recovery** · *Energy*（泛读）

热化学储能的㶲分析物理基础。级联热回收使㶲效率提升 1.8 倍，高温充热需求降至 55%。为 `add_exergy_constraints` 中"仅高品位热源可为热化学储能充热"提供物理依据。

**15. Li Z. et al. (2021) — Thermochemical seasonal solar energy storage for DH in China** · *Energy Conversion and Management*（泛读）

MgO/Mg(OH)₂ 中国气象条件全动态模拟。关键参数直接写入 ThermochemicalStorage 默认配置。

---

## Phase 4: 系统集成优化（6 篇）

将组件组装为系统。

**16. Gabrielli et al. (2018) — Optimal design of multi-energy systems with seasonal storage** · *Applied Energy*

两阶段 MILP + 典型日分解的一级参考文献。直接对应 ThermaNexus 的投资 LP + 运行 LP 两阶段架构。

**17. Nahmmacher et al. (2016) — Carpe diem: selecting representative days for power system modeling** · *Applied Energy*

层次聚类选取代表性日的奠基文献。`select_typical_days` 方法论来源。

**18. Kotzur et al. (2018) — Impact of time series aggregation on optimal energy system design** · *Renewable Energy*

k-means/k-medoids/层次聚类系统比较。k-medoids 优于 k-means——medoid 是实际数据点，保留时序特征。为 `compute_cluster_weights` 提供方法论依据。

**19. Beiron et al. (2023) — Carbon capture from CHP plants: impact on supply and cost of DH** · *International Journal of Greenhouse Gas Control*（泛读）

碳捕集模块核心参数：MEA 再生气热耗 1.0 MWh/tCO₂，热回收率 64–67%。Kumar 2023 (*Applied Energy*, 1 区) 独立验证了热回收比例 ~64%，作为主引用。

**20. Lerbinger et al. (2023) — Optimal decarbonization strategies for existing districts** · *Energy Conversion and Management*

将 CCS 作为投资选项与热泵、储热、光伏并列竞争。Pareto 分析证明 CCS 在成本-排放权衡中的竞争力。

**21. Li Z. et al. (2024) — Retrofit Planning and Flexible Operation Using SDDIP** · *Applied Energy*

灵活改造规划：最小出力和爬坡速率作为连续决策变量。直接指导 `retrofit.py` 变量设计。

---

## Phase 5: MPC 与神经网络方法（10 篇）

控制层——竞赛得分的关键差异化点。

### 5a. 理论基础

**22. Killian & Kozek (2016) — Ten questions concerning MPC for energy efficient buildings** · *Building and Environment*

MPC 建筑应用权威综述。十个问题覆盖建模、预测、约束处理、部署架构。ThermaNexus 的 MPC 设计可在此框架下逐一定位。

**23. Bemporad et al. (2002) — The explicit linear quadratic regulator for constrained systems** · *Automatica*

**PWA 存在性证明**：约束线性系统的最优 MPC 策略是分段仿射函数。ReLU 网络是 PWA 函数的通用逼近器——证明 ResMLP 是正确的架构选择，非随意设计。重点读 §2–§4。

**24. Wabersich et al. (2021) — A Predictive Safety Filter for Learning-Based Control** · *IEEE Trans. Automatic Control*

**Predictive safety filter** 的形式化定义：学习策略提议动作 → MPC 安全滤波器接受或修正。为 ResMLP → Projection LP 架构提供学界认可的名称和递归可行性保证。重点读 §III–§IV。

**25. Hewing et al. (2020) — Learning-Based MPC: Toward Safe Learning in Control** · *Annual Review of Control, Robotics, and Autonomous Systems*（泛读）

学习型 MPC 分类学。ThermaNexus 属于 category (c)——学习策略 + 优化安全网——最保守最安全的类别。

### 5b. 负荷预测

**26. Ni et al. (2024) — Deep learning-based multi-horizon building energy forecasting** · *Energy and Buildings*（泛读）

TFT 在建筑能耗预测中的标杆研究。8 种方法对比，TFT 在点预测和概率预测（P10/P50/P90）均最优：热负荷 CV-RMSE 8.7%。为选择 TFT 而非 LSTM 提供实证支撑。

**27. Song et al. (2025) — ResNet+TFT for DH heat load prediction** · *Energy*（泛读）

唯一在中文 DH 数据上验证 TFT 的论文。安阳 4 个热力站 MAPE <5%。为答辩"为什么用 TFT"提供中国本土证据。

### 5c. 策略学习与约束执行

**28. Donti et al. (2021) — DC3: A learning method for optimization with hard constraints** · *ICLR*

DC3 框架：NN 预测部分变量 → 等式约束补全剩余 → 梯度步修正不等式违反。直接对应 ResMLP → Projection LP 三步逻辑。报告 NN 约束满足策略的核心引用。

**29. Wei et al. (2024) — MPC for seasonal thermochemical energy storage in DH** · *Energy*（泛读）

热化学储能嵌入 MPC 框架。MPC 策略在 80% 热源容量下废热降至 4%。

### 5d. 不确定性处理（选读）

**30. Mayne et al. (2011) — Tube-Based Robust Nonlinear MPC** · *Automatica*（泛读）

Tube MPC 基础理论。P90 替代 = 简化特例。为 `UncertaintyHandler` 接口提供理论框架。选读。

**31. Chen et al. (2021) — PROF: Differentiable Projection for Policy Feasibility** · *e-Energy*（泛读）

可微 QP 投影——赛后升级方向。当前采用 DC3（不可微 LP 投影），PROF 为对比引用。选读。

---

## Phase 6: 层级空间分解与协调（4 篇）

解决大规模城市级优化的计算可解性问题。

**32. Marquant et al. (2018) — A holarchic approach for multi-scale distributed energy system optimisation** · *Applied Energy*

全息多尺度优化：计算时间减少 100 倍，精度损失 <1%。ThermaNexus 的 BuildingNode → TreeAggregate → GraphAggregate 架构直接来源于此。报告中多尺度分解方法论的一级引用。

**33. Wirtz et al. (2023) — 5GDH planning: A Dantzig-Wolfe decomposition approach** · *Energy Conversion and Management*

Dantzig-Wolfe 分解：>10 栋建筑时计算时间减少 94%，解与单体 MILP 完全一致。NodeResponse 价格信号的直接来源。

**34. Cai H. et al. (2020) — Agent-based distributed demand response in district heating systems** · *Applied Energy*（泛读）

Exchange ADMM 在 DH 中产生与集中式优化一致的结果，<20 次迭代收敛。独立验证单次聚合精度。

**35. Mork M. et al. (2022) — Nonlinear Distributed MPC for multi-zone building energy systems** · *Energy and Buildings*（泛读）

热耦合 vs. 水力耦合的可分解性区分。热耦合单次聚合足够，水力耦合需 ADMM——验证了水力后检查策略的理论正确性。

---

## Phase 7: 跨学科补充（选读，5 篇）

报告写作时按需查阅，提供更深理论背景。

**36. Papoulias & Grossmann (1983) — Heat recovery networks via transshipment LP** · *Computers & Chemical Engineering*（泛读）

转运 LP 模型——㶲级联约束的理论源头。首次将此模型引入 DH 领域。

**37. Graves & Willems (2000) — Optimizing strategic safety stock placement in supply chains** · *Manufacturing & Service Operations Management*（泛读）

保证服务模型（GSM）。为储热定容提供解析下界：SOC_min = k × σ × √(τ_pipe + τ_charge)。

**38. Zecevic et al. (2024) — Structural causal models reveal confounder bias in LP modelling** · *Machine Learning*（泛读）

SCM-LP 桥接——敏感性分析独立性假设的理论依据。

**39. Troitzsch S. et al. (2020) — Distribution LMP for combined thermal and electric grid operation** · *IEEE ISGT-Europe*（泛读）

DLMP 三分量分解（能量/拥塞/损耗）扩展至热力管网。`decompose_marginal_price` 的直接学术验证。

**40. Gao et al. (2023) — Tube-Based Robust MPC for Building HVAC** · *Applied Energy*（泛读）

Tube MPC 建筑应用：24% 成本降低 vs. 确定等价 MPC。DH 级预计 5–10%。

---

## 汇总

| 阶段 | 篇数 | 阅读方式 |
|---|---|---|
| Phase 0: 竞赛与政策 | 3 | 精读 1（赛题文件）+ 泛读 2 |
| Phase 1: 总体框架 | 3 | 全部精读 |
| Phase 2: 数学基础 | 4 | 全部精读 |
| Phase 3: 物理组件 | 8 | 精读 2 + 泛读 6 |
| Phase 4: 系统集成 | 6 | 精读 5 + 泛读 1 |
| Phase 5: MPC/NN | 10 | 精读 5 + 泛读 5（含 2 篇选读） |
| Phase 6: 层级分解 | 4 | 精读 2 + 泛读 2 |
| Phase 7: 跨学科补充 | 5 | 全部泛读（选读） |
| **合计** | **43** | **精读 22 + 泛读 21** |

### 阅读深度速查

**精读（理解方法+公式，实现前必读）**：Pfenninger, Lund, Sameti, Beale, Vielma, Mavrotas, Jakovetic, Wang X., Gabrielli, Nahmmacher, Kotzur, Lerbinger, Li Z. 2024, Killian, Bemporad, Wabersich, Donti, Marquant, Wirtz

**泛读（摘要+关键图表+结论）**：Vesterlund, Wang H., Wang Y., Liu Z., Staffell, N'Tsoukpoe, Li Z. 2021, Beiron, Hewing, Ni, Song, Wei, Mayne, Chen PROF, Cai, Mork, Papoulias, Graves, Zecevic, Troitzsch, Gao

### 阅读前须知

1. **竞赛文件优先**：赛题文件包里的赛事要求和评分标准比任何论文都优先阅读
2. **设计规格必读**：先理解你要实现什么，再读文献才知道哪部分对你有用
3. **带着目的读**：每篇论文在报告中有特定用途（参考报告引用清单），不是泛读
4. **竞赛评委是工程师，不是学术审稿人**：重点是参数取值和方法论证，不是文献综述的完整性
