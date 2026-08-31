# ThermaNexus 核心文献阅读顺序

阅读顺序按 ThermaNexus 架构依赖链组织：框架 → 数学工具 → 物理模型 → 系统优化 → 控制 → 规模扩展 → 跨学科深化。🌐 = 跨学科文献（来自 `04-cross-disciplinary.md` 8 领域侦察），其余为领域内文献（来自 `01-filter.md`）。

每篇标注全文状态（✅ 已下载 / ❌ 未下载）、预估阅读时间和建议读者。

建议先完成 Phase 0–2（前 9 篇）建立竞赛语境和方法论共识，Phase 3–4（15 篇）按团队成员分工并行阅读，Phase 5–6（12 篇）在 Sprint 3–4 与控制模块开发同步阅读，Phase 7（5 篇）在 Sprint 5–6 报告写作时选择性阅读。

**阅读深度指南**（详见文末汇总表）：

| 深度 | 篇数 | 说明 |
|---|---|---|
| 精读（理解方法+公式） | ~16 | Phase 1–4 核心方法论 + Phase 5 Bemporad/Wabersich |
| 泛读（摘要+图表+结论） | ~14 | Phase 3 参数来源、Phase 5 Ni/Song/Wei、Phase 6 Cai/Mork |
| 引用即可（看摘要+05-report-citations.md 指南） | ~10 | Phase 7 全部、Mayne 2011、Chen PROF、政策背景 |

**优先级说明**：竞赛评审是 CABR 工程师，不是学术期刊审稿人。`ref/topic/` 下的竞赛文件比任何论文都优先——先理解赛事要求和评分标准，再读文献。

---

## Phase 0: 竞赛与政策背景（2 篇，~30min）

建立中国 DH 转型的定量背景。不读全文，看摘要 + 关键数字即可。

**0a. Zheng W. et al. (2020) — Cleaner heating in Northern China: potentials and regional balances**
filter 🟡#13 · ❌ (Resources, Conservation and Recycling) · ~15min · 总览

1,047 个县级清洁供热潜力-需求映射。88% 城市建筑面积有清洁热源接入。关键数字：中国北方清洁供热总潜力、区域分布不均程度、最大技术潜力 vs. 经济可行潜力差距。报告中引言放一张中国潜力分布图或一个关键数字，证明选题有意义。

**0b. Zhang Y. et al. (2022) — Clean heating in Northern China: roadmap to 2050**
filter 🟡#14 · ❌ (Applied Energy) · ~15min · 总览 · Appl. Energy · 1区 Top

北方清洁供热最优路径：~3 kgce/m² 一次能源，~6 CNY/m² 年化成本。报告结论/讨论中放一个对标——你的 LP 优化结果的年化成本和碳排放强度比这个基准好多少。同时提供行业公认的清洁供热经济性基准线。

---

## Phase 1: 总体框架（3 篇，~3h）

理解我们构建什么、为什么用这套方法。

**1. Pfenninger et al. (2014) — Energy systems modeling for 21st century energy challenges** · RSER · 1区 Top
filter §17 · ✅ EN+CN · ~1h · 总览

方法论总纲。将能源系统模型分为四类（优化、仿真、电力市场、定性情景），定义四项核心挑战——时空分辨率权衡、不确定性与透明度平衡、复杂性增长应对、人类行为整合。ThermaNexus 的关键设计决策均在此框架下定位：选择 LP 而非 MILP 对应"透明度优先"原则，两阶段分解对应"时空分辨率权衡"，小时分辨率对应物理合理性论证。报告中方法论总论部分的标准引用。

**2. Lund et al. (2014) — 4th Generation District Heating (4GDH)** · Energy · 1区 Top
filter §15 · ✅ EN+CN · ~45min · 总览

区域供热领域纲领性文献（2079 次引用）。定义 4GDH 概念和五项关键挑战：低温供热、低网损、可再生能源整合、智慧能源系统集成、合理规划与成本结构。ThermaNexus 的三层架构（投资 LP + 运行 LP + MPC）是 Challenge 5 的计算实现——将"合理规划"转化为具体的数学模型闭环。为报告提供对标的行业框架。

**3. Sameti & Haghighat (2017) — Optimization approaches in DH and cooling thermal network** · RSER · 1区 Top
filter §15 · ✅ EN+CN · ~1h · 总览

DH 优化方法最全面综述（217 次引用），覆盖 LP/MILP/MINLP/MPC，系统比较目标函数、约束类型、求解技术和线性化方法。为我们选择两阶段纯 LP 架构（非 MILP）提供文献支撑——综述明确指出 MILP 在城市级 DH 规划中的可求解性瓶颈，间接论证了我们的 LP + 分段线性化策略。

---

## Phase 2: 数学基础工具（4 篇，~3.5h）

ThermaNexus 核心技术基础，贯穿所有优化模块。在理解任何具体物理模型之前应先建立对这些数学工具的理解。

**4. Beale (1976) — Global optimization using special ordered sets** · Math. Program. · 2区 Top (小类1区)
filter §11a · ❌ · ~1h · LP部分

SOS2 公式的原始期刊文献。SOS2 用一组有序的 λ 权重（至多两个相邻非零）在纯连续变量空间中表示分段线性函数，无需引入二进制变量。ThermaNexus 全项目采用 SOS2 处理非线性：PiecewiseLinear1D（管道压降三段线性化）、PiecewiseLinear2D（热泵 COP 双线性网格）、ConvexHull（CHP 可行域）、SegmentedPipe（管道热损失指数衰减）。报告中分段线性化方法推导部分的核心引用。

**5. Vielma et al. (2010) — Mixed-integer models for nonseparable piecewise-linear optimization** · Oper. Res. · 4区 (UTD24, ABS 4*)
filter §11a · ❌ · ~1h · LP部分

Operations Research 发表（299 次引用）。对 SOS2、增量模型（incremental）、凸组合模型（convex combination）、对数模型（logarithmic）四种分段线性 MIP 公式进行了统一的理论性质和计算性能比较。为 ThermaNexus 选择 SOS2 公式提供理论依据——SOS2 在可分离函数上变量数最少、约束结构最简洁。报告方法论部分的标准引用。

**6. Mavrotas (2009) — Effective implementation of the ε-constraint method (AUGMECON)** · Appl. Math. Comput. · 2区 Top
filter §10 · ✅ EN+CN · ~45min · LP部分

AUGMECON 方法（2119 次引用）。核心改进：增广目标函数中额外加入松弛变量的微小项，消除弱 Pareto 解，保证生成的每个点都是严格 Pareto 最优；旁路系数（bypass coefficient）在目标函数改进不足时提前终止当前 ε 迭代，跳过不可行区域。ThermaNexus 的 `run_epsilon_constraint()` 和 `filter_pareto_set()` 算法逻辑基于 AUGMECON 框架。报告中多目标优化方法章节的核心引用。

**7. 🌐 Jakovetic et al. (2020) — Primal-Dual Methods for Large-Scale and Distributed Convex Optimization** · Proc. IEEE · 1区 Top
04-cross-disciplinary.md Field 6 · ❌ (Proc. IEEE) · ~45min · LP部分

分布式凸优化综述：增广拉格朗日法（ALM）、ADMM、共识优化。**核心结论：LP ADMM 以几何速率线性收敛**——比一般凸问题的 O(1/k) 快得多。为 ThermaNexus 的单次聚合 = 单次 ADMM 迭代提供了形式化收敛保证。不需要读完整篇，重点读 §III（ADMM）和 §V（收敛率分析）即可。报告 §3.9 层级分解方法论的核心理论引用。

---

## Phase 3: 物理组件模型（9 篇，~6.5h）

每个物理组件的行为模型和关键参数来源。按依赖关系组织：先理解管网的理论基础（环网为何不能简化、水力-热力耦合为何困难），再看工程实现方案（序贯 LP、误差量化、分段线性化），最后读热泵和储热的组件参数。建议重点阅读参数表格和核心公式。

### 3a. 管网理论基础（问题→方案，按此顺序读）

**8. Vesterlund et al. (2015) — A method for the simulation and optimization of DH systems with meshed networks** · Energy Convers. Manag. · 1区 Top
filter §26 · ❌ · ~1h · 管网部分

环网 DH 建模的里程碑论文（93 次引用）。核心贡献：提出过程集成方法，保留环网拓扑不做人为简化。常规 DH 建模方法必须"人工简化以消除环网特征"——但环网中环路和瓶颈对热能分配路径有"独特"影响，不能用枝状近似替代。以瑞典 Kiruna 镇复杂多环网为案例验证。**直接支撑 ThermaNexus 的图结构热力层设计**——双向流量变量对任意拓扑工作，热平衡方程不需要简化环网。

**9. Wang H. et al. (2018) — Modeling and optimization for hydraulic performance design in multi-source district heating with fluctuating renewables** · Energy Convers. Manag. · 1区 Top
filter 🟡#34 · ❌ · ~45min · 管网部分

多热源 + 环网拓扑 + 波动可再生能源的水力设计优化（66 次引用）。核心发现：三者叠加产生"严重非线性水力特性"，变速泵的选型在可再生能源波动时变得"相当困难"——最优泵曲线从 100% 负荷到 40% 负荷发生显著偏移。**反向验证了 ThermaNexus 的热力-水力解耦策略**：正因为联立求解高度非线性，序贯求解（先热力 LP、后水力校核）是务实的工程选择。

**10. Wang Y. et al. (2017) — Hydraulic performance optimization of meshed district heating network with multiple heat sources** · Energy · 1区 Top
filter 🟡#35 · ❌ · ~45min · 管网部分

多热源环网的水力性能优化（79 次引用）。揭示环网的核心物理行为：存在一个"水力交汇点"（hydraulic intersection point），随热源出力变化而移动，重新分配各热源的服务范围。GRG 算法优化泵频率和阀门开度后，泵功率比常规策略降低 20–65%。**证明水力优化是独立于热力调度的优化层**——热力 LP 决定出力分配，水力优化在此基础上调整泵工况，两者是互补关系而非替代关系。

### 3b. 管网工程实现

**11. Liu Z. et al. (2023) — An adaptive double-Newton-iteration hydraulic calculation method for optimal operation of the meshed DH network** · Energy · 1区 Top
04-cross-disciplinary.md Field 4 · ❌ (Energy) · ~30min · 管网部分

**唯一直接量化 DH 热工-水力解耦误差的论文**。提出双 Newton 法（压力 + 温度）全耦合迭代作为基准，序贯解耦方案的泵功估算误差为 2–5%。为 ThermaNexus 的热力 LP → 水力后校核算略提供了定量精度界——将隐含假设变为显式设计选择。ThermaNexus `physics/network.py` docstring 直接引用此误差限。短篇，公式为主，30 分钟足够。

**12. Wang X. et al. (2021) — Co-optimization planning of integrated electricity and DH systems** · Appl. Energy · 1区 Top
filter §4b · ✅ EN+CN · ~1h · 管网部分

变流量-变温度策略下的电-热协同规划模型。非线性水力条件（Darcy-Weisbach 管道压降）通过分段线性化近似，非凸热力条件通过二次凸松弛重构为线性约束。为 ThermaNexus 的水力约束分段线性化（PiecewiseLinear1D 处理管道压降）提供了方法论参照——证明三段 SOS2 在工程精度上可与 MILP 方案相当。Benders 分解 + 序贯边界收紧的求解策略为大规模 MILP 提供扩展路径。

### 3c. 热泵与储热参数

**13. Staffell et al. (2012) — A review of domestic heat pumps** · Energy Environ. Sci. · 1区 Top (IF 30.8)
filter §2 · ❌ · ~45min · 物理部分

热泵 COP 建模的标准参考文献。综述数百台空气源和地源热泵的实测性能数据，给出 COP = f(ΔT) 的二次回归系数——空气源 COP = 6.81 − 0.121ΔT + 0.000630ΔT²，地源 COP = 8.77 − 0.150ΔT + 0.000734ΔT²，其中 ΔT = T_supply − T_ambient。这些系数被 PyPSA-Eur 等主流能源模型采用，ThermaNexus 在 `heat_source.py` 中直接嵌入作为默认参数。报告中热泵模型章节的引用。

**14. N'Tsoukpoe et al. (2016) — Cascade thermochemical storage with internal condensation heat recovery** · Energy · 1区 Top
filter §5 · ✅ EN+CN · ~45min · 物理部分

热化学储能的㶲分析物理基础。盐水合物充热阶段约三分之二的充热量以冷凝热形式排放至环境。级联热回收方案将高温盐的冷凝热用于加热低温盐，㶲效率提升至经典方案的 1.8 倍，高温充热需求降至 55%。为 ThermaNexus 的 `add_exergy_constraints` 中"仅高品位热源（coal_chp、biomass_boiler）可为热化学储能充热"提供了物理依据——低温热源驱动热化学储能会造成严重㶲损失。报告中㶲分析章节的关键定量证据。

**15. Li Z. et al. (2021) — Thermochemical seasonal solar energy storage for DH in China** · Energy Convers. Manag. · 1区 Top
filter §5 · ❌ · ~45min · 物理部分

MgO/Mg(OH)₂ 体系在中国气象条件下的全动态充放热模拟。关键实测参数：充热温度窗口 >150°C、放热温度 >80°C、能量密度约 500 kWh/m³、放热阶段贡献 94.6% 供热需求、集热器面积较水罐方案减少 2/3。这些参数直接写入 ThermaNexus 的 ThermochemicalStorage 默认配置，为模型的中国本土适用性提供数据支撑。

---

## Phase 4: 系统集成优化（6 篇，~5h）

将组件组装为系统：投资决策、典型日聚合、碳捕集、灵活改造。这是 ThermaNexus 优化层的文献骨架。

**16. Gabrielli et al. (2018) — Optimal design of multi-energy systems with seasonal storage** · Appl. Energy · 1区 Top
filter §8 · ✅ EN+CN · ~1h · LP部分

两阶段 MILP + 典型日分解的一级参考文献（565 次引用）。核心思路：投资决策使用典型日缩减时间维度（保留需求分布形状），运行验证使用全时序（固定容量后校验可行性）。直接对应 ThermaNexus 的投资 LP（k-medoids 典型日，|T|=6-24 天）+ 运行 LP（全季 3624h 验证）两阶段架构。苏黎世街区案例验证了该方法在含季节性储能系统中的有效性。报告中两阶段分解方法论的直接引用。

**17. Nahmmacher et al. (2016) — Carpe diem: selecting representative days for power system modeling** · Appl. Energy · 1区 Top
filter §9 · ✅ EN+CN · ~45min · 数据部分

层次聚类选取代表性日的奠基文献（254 次引用）。论证了少量代表性日足以反映输入数据特征波动，关键在于选取方法需同时考虑负荷和可再生能源出力等多维时间序列。ThermaNexus 的 `select_typical_days()` 方法论来源。报告中典型日选取方法的标准引用。

**18. Kotzur et al. (2018) — Impact of time series aggregation on optimal energy system design** · Renew. Energy · 1区 Top
filter §9 · ✅ EN+CN · ~1h · 数据部分

k-means、k-medoids、层次聚类等方法的系统比较（321 次引用）。核心结论：聚类方法本身（k-means vs. k-medoids）影响较小，系统配置（集中式 vs. 高可再生能源占比）影响更显著；k-medoids 在使用聚类中心时优于 k-means，因为 medoid 是实际数据点，保留了时序特征；但现有典型时段整合方法对季节性储能系统尚不适用。ThermaNexus 选择 k-medoids（而非 k-means）的方法论依据，`compute_cluster_weights()` 权重计算方式参考本文框架。

**19. Beiron et al. (2023) — Carbon capture from CHP plants: impact on supply and cost of DH** · IJGGC · 3区
filter §8 · ✅ EN+CN · ~45min · 物理部分

ThermaNexus 碳捕集模块（`capture_unit.py` + `capture.py`）的核心参考文献。关键定量参数：MEA 再生气热耗 1.0 MWh/tCO₂、**热回收率 64–67%**。同一参数在 **Kumar TR, Beiron J et al. (2023/2025) — Applied Energy (1区)** 中有独立验证——MEA 可回收余热 2.09 MJ/kgCO₂，热回收比例 ~64%。**报告引用策略：Kumar 2023 作为 heat_recovery_fraction = 0.65 的主引用（1区），Beiron 2023 保留为城市能源系统 MILP 验证的补充引用。**

**20. Lerbinger et al. (2023) — Optimal decarbonization strategies for existing districts** · Energy Convers. Manag. · 1区 Top
filter §8 · ✅ EN+CN · ~1h · LP部分

MANGOret 多阶段 MILP 优化框架。将 CCS 作为排放削减技术纳入投资选项池，与热泵、储热、光伏并列竞争。Pareto 分析核心结论：(a) 改造（retrofit）是脱碳策略的主要成本驱动因素；(b) 能源系统的选择和规模为以适度成本增量换取大幅排放削减提供了更好的杠杆；(c) 在密集中心城区，DH + CCS 或生物质是成本-CO₂ 双最优方案；(d) 无 DH 条件下，热泵 + 热水储热 + 光伏已经是成本最优。支持 ThermaNexus 将碳捕集作为投资决策变量（而非固定参数）的设计选择，其 Pareto 分析证明 CCS 在成本-排放权衡中的竞争力。

**21. Li Z. et al. (2024) — Retrofit Planning and Flexible Operation Using SDDIP** · Appl. Energy · 1区 Top
filter §8b · ❌ · ~1h · LP部分

灵活改造规划（FRP）模型：最小出力和爬坡速率作为机组组合中的连续决策变量，改造深度是连续选择（非二元改造/不改造），目标函数在改造成本与运行成本之间权衡。直接对应 ThermaNexus 的 `retrofit.py` 设计——将 `retrofit_ramp_max` 和 `retrofit_min_load_min` 作为连续决策变量。Benders 分解 + 随机对偶动态整数规划（SDDIP）的求解策略虽然超出我们当前 LP 范围，但其改造变量连续化建模方式直接指导了我们的变量设计。

---

## Phase 5: MPC 与神经网络方法（10 篇，~8.5h）

控制层：理论基础 → 负荷预测 → 策略学习 → 约束强制执行 → 不确定性处理。这是 ThermaNexus 三层闭环的最外层，也是竞赛得分的关键差异化点。

### 5a. 理论基础（先读，建立 MPC 方法论框架）

**22. Killian & Kozek (2016) — Ten questions concerning MPC for energy efficient buildings** · Build. Environ. · 1区 Top
filter §12 · ✅ EN+CN · ~1h · 总览（MPC部分重点）

MPC 在建筑能效中的权威综述（389 次引用）。十个问题覆盖：(1) 模型选择（白箱/灰箱/黑箱），(2) 预测需求，(3) 约束处理，(4) 多目标权衡，(5) 部署架构等。ThermaNexus 的 MPC 设计可在此十个问题框架下逐一定位：灰箱 1R1C 模型（Q1）、48h 预测窗（Q2）、舒适度约束 T ∈ [18,22]°C（Q3）、成本-排放权衡（Q4）、NN + LP 双层架构（Q5/Q10）。为报告提供 MPC 方法论的框架性引用。

**23. 🌐 Bemporad et al. (2002) — The explicit linear quadratic regulator for constrained systems** · Automatica · 2区 Top (SJR 3.36)
04-cross-disciplinary.md Field 5 · ❌ (Automatica) · ~1h · MPC部分（必读）

**PWA 存在性证明**：约束线性系统的最优 MPC 策略在状态空间的多面体分区上是分段仿射（PWA）函数。这篇论文证明了两件事：(a) 最优 MPC 策略可以离线预计算为查找表（显式 MPC），(b) 这个策略的函数形式是 PWA。对 ThermaNexus 的意义：ReLU 网络是 PWA 函数的通用逼近器——因此 ResMLP 是逼近最优调度策略的正确函数类，不是随意选的架构。~3,300 次引用，控制论经典。重点读 §2–§4（多参数二次规划的几何结构和 PWA 性质），不需要读算法实现细节。

**24. 🌐 Wabersich et al. (2021) — A Predictive Safety Filter for Learning-Based Control** · IEEE Trans. Autom. Control · 2区 Top (SJR 3.93)
04-cross-disciplinary.md Field 5 · ❌ (IEEE TAC) · ~45min · MPC部分（必读）

**Predictive safety filter 的形式化定义**：学习策略提议动作 → MPC 安全滤波器接受或修正以保证约束满足。这篇论文给了 ThermaNexus 自创的 ResMLP → Projection LP 架构一个学界认可的名称和递归可行性保证。199 次引用，IEEE TAC。重点读 §III（安全滤波器设计）和 §IV（递归可行性证明）。读完这篇后，报告中可以写"我们的架构属于 predictive safety filter 框架（Wabersich et al., 2021）"，而不是"我们设计了 NN + LP 双层结构"。

**25. 🌐 Hewing et al. (2020) — Learning-Based MPC: Toward Safe Learning in Control** · Annu. Rev. Control Robot. · 1区 Top
04-cross-disciplinary.md Field 5 · ❌ (Annual Review) · ~45min · MPC部分

学习型 MPC 分类学综述（774 次引用）。将 MPC-学习融合策略分为四类，ThermaNexus 的 NN+LP 投影属于 category (c)——学习策略 + 优化安全网——最保守最安全的类别。读完这篇可以将 ThermaNexus 的架构选择定位在这个分类学中，说明我们选择了最稳健的方案而非冒险的端到端学习。重点读 §3（分类学框架）和 §5（安全学习保证）。

### 5b. 负荷预测

**26. Ni et al. (2024) — Deep learning-based multi-horizon building energy forecasting** · Energy Build. · 2区 Top
filter §13 · ✅ EN+CN · ~1h · MPC部分

TFT（Temporal Fusion Transformer）在建筑能耗预测中的标杆研究。8 种方法对比（7 种深度学习 + 1 种基准），TFT 在点预测和概率预测（P10/P50/P90 分位数）方面均表现最优：热负荷 CV-RMSE 8.7%，电力 CV-RMSE 29.7%。核心发现：纳入外生变量（室外温度、时间特征）的未来信息对多步幅预测精度至关重要；TFT 的变量选择网络（VSN）和多头注意力机制在捕捉复杂时序依赖方面优于 LSTM/GRU/TCN/N-HiTS。ThermaNexus 选择 TFT（而非 LSTM）作为负荷预测模型的核心实证支撑，`LoadForecasterTFT` 架构（4 头注意力、P10/P50/P90 分位数输出）直接参考本文配置。

**27. Song et al. (2025) — ResNet+TFT for DH heat load prediction** · Energy · 1区 Top
filter §13 · ✅ EN+CN · ~45min · MPC部分

唯一在中文 DH 数据上验证 TFT 的期刊论文。安阳 4 个热力站实测数据，ResNet 用于缺失值插补 + TFT 用于多气象因素耦合建模，MAPE 全部低于 5%，优于 LSTM、GRU、XGBoost 等对比模型。为竞赛评审中"为什么用 TFT 而不是 LSTM/GRU"的问题提供中国本土直接证据——TFT 不仅在国际公开数据集上表现好，在中国集中供热实测数据上也有效。

### 5c. 策略学习与约束执行

**28. Donti et al. (2021) — DC3: A learning method for optimization with hard constraints** · ICLR · CCF-A (等同1区)
filter §14 · ✅ PDF · ~1h · MPC部分

ICLR 2021 发表。DC3 框架——Deep Constrained Control via Completion：神经网络预测部分变量 → 等式约束补全剩余变量 → 梯度步修正不等式违反。这个"预测 → 补全 → 修正"三步逻辑直接对应 ThermaNexus 的 ResMLP → Projection LP 双层架构——NN 预测调度值，HiGHS LP 修正约束违反。交流最优潮流实验验证了最多两个数量级的加速。为报告 NN 约束满足策略章节提供核心方法引用。

**29. Wei et al. (2024) — MPC for seasonal thermochemical energy storage in DH** · Energy · 1区 Top
filter §5 · ✅ EN+CN · ~45min · MPC部分

热化学储能嵌入 MPC 框架。LSTM 进行多步热负荷预测（CVRMSE 9–11%），MILP 优化充放热时序。核心结论：MPC 策略在 80% 热源容量下有效利用储存热量满足需求，废热降至 4%；但 60% 容量时性能下降，表明系统设计中需审慎考虑供热容量。直接对应 ThermaNexus 的 `add_storage_dynamics` 中热化学储能充放热时序优化逻辑和容量约束设置。为报告中储能调度 MPC 章节提供比较基准。

### 5d. 不确定性处理

**30. 🌐 Mayne et al. (2011) — Tube-Based Robust Nonlinear MPC** · Automatica · 2区 Top (SJR 3.36)
04-cross-disciplinary.md Field 5 · ❌ (Automatica) · ~1h · MPC部分（可选）

Tube MPC 基础理论（420 次引用）。核心思想：标称轨迹在"管"的中心，管半径 ∝ 预报误差分布，所有约束按管半径收紧以保证管内所有可能实现均可行。P90 替代 = 简化特例（仅对需求约束收紧，管半径 = P90 − P50）。ThermaNexus 的 `UncertaintyHandler` 抽象接口的 `TubeMPC` 实现以此文为基础。不需要实现，但读完可以理解 P90 替代的理论位置——报告中写"P90 是简化 tube MPC"时，知道自己在说什么。重点读 §3（问题构造）和 §4（管的设计）。

**31. Chen et al. (2021) — Enforcing Policy Feasibility Constraints through Differentiable Projection (PROF)** · e-Energy · 无CCF评级
filter §14 · ❌ · ~45min · MPC部分（进阶，赛后方向引用）

PROF 方法：在 NN 策略中嵌入可微分凸 QP 投影层（cvxpylayers），通过 KKT 隐式微分实现端到端梯度传播。与 DC3 的关键区别：PROF 的投影是可微分的，NN 可以通过投影层反向传播梯度来学习约束感知策略；DC3 的 LP 投影是黑箱的，梯度在投影处截断。**报告引用策略：Donti 2021 (DC3, ICLR, CCF-A) 作为 NN+LP 投影架构的主引用；PROF 作为赛后可微投影升级方向的对比引用。两篇共同论证了"黑箱 LP 投影可行（DC3），可微投影更好但目前 ONNX 不成熟（PROF）"。**

---

## Phase 6: 层级空间分解与协调（4 篇，~3.5h）

解决大规模城市级优化的计算可解性问题。

**32. Marquant et al. (2018) — A holarchic approach for multi-scale distributed energy system optimisation** · Appl. Energy · 1区 Top
filter §12b · ✅ EN+CN · ~1h · 总览

全息（holarchic）多尺度优化方法。OPTICS 基于密度的聚类算法将城市级 MILP 智能分解为子优化簇，每个全息元（holon）既是父级的组件又是子级的整体。核心性能：计算时间减少 100 倍，精度损失 <1%。ThermaNexus 的层级递归聚合架构——BuildingNode → TreeAggregate → GraphAggregate——直接来源于本文的全息方法。NodeResponse 接口设计和 OPTICS 自动分区功能也基于本文框架。报告中多尺度分解方法论的一级引用。

**33. Wirtz et al. (2023) — 5GDH planning: A Dantzig-Wolfe decomposition approach** · Energy Convers. Manag. · 1区 Top
filter §12b · ✅ EN+CN · ~1h · LP部分

Dantzig-Wolfe 分解应用于 5GDHC 网络规划。将 MILP 分解为每个建筑的子问题和热力-电力网络及集中单元的主问题，三个对偶变量（π、μ、β）协调迭代聚合。德国实际案例：>10 栋建筑时计算时间平均减少 94%，解与未分解的单体 MILP 完全一致。ThermaNexus 的分区级平行子树 LP 求解 + 主图 LP 协调的模式与 Dantzig-Wolfe 分解逻辑一致，本文提供的收敛性证明为我们的分解策略奠定了理论基础。NodeResponse 的价格信号（marginal_price 及其 LMP 三分量）扩展直接来源于本文的分解框架。

**34. 🌐 Cai H. et al. (2020) — Agent-based distributed demand response in district heating systems** · Appl. Energy · 1区 Top
04-cross-disciplinary.md Field 6 · ✅ (Applied Energy, Elsevier — 可下载) · ~45min · LP部分/物理部分

Exchange ADMM 应用于 DH 需求响应：建筑级分布式供热优化，最小化隐私暴露。**三个结论直接验证 ThermaNexus 设计**：(a) Exchange ADMM 对凸 DH 问题产生与集中式优化一致的结果——分解是无损的；(b) 信息交换仅限于连接点的边界变量——恰好是 NodeResponse 模式；(c) 在真实 DH 拓扑上 <20 次迭代收敛。为单次聚合精度的独立实验验证。

**35. 🌐 Mork M. et al. (2022) — Nonlinear Distributed MPC for multi-zone building energy systems** · Energy Build. · 2区 Top
04-cross-disciplinary.md Field 6 · ✅ (Energy and Buildings, Elsevier — 可下载) · ~30min · 管网部分

**热耦合 vs. 水力耦合的可分解性区分**。多 zone 建筑 MPC：热耦合（通过墙体的传热）用非协作 Nash 均衡求解——各 zone 独立优化即可；水力耦合（共享 HVAC 的流量/压力约束）需要协作 ADMM——存在不可分的全局约束。对 ThermaNexus 的直接含义：zone 间热传输（热耦合）单次聚合足够；管网水力可行性（水力耦合）理论上需要 ADMM——但我们把水力作为后检查而非硬约束，避开了这个问题。短篇，30 分钟。读完可以理解为什么设计规格 §6.1 的水力后检查策略在理论上是正确的。

---

## Phase 7: 跨学科补充阅读（5 篇，~3h）

这些论文提供更深层的理论背景或分析方法。Sprint 5–6 报告写作时选择性阅读，不需要在实现阶段读。

**36. 🌐 Papoulias & Grossmann (1983) — A structural optimization approach in process synthesis-II: Heat recovery networks** · Comput. Chem. Eng. · 3区 · 736 cit
04-cross-disciplinary.md Field 1 · ❌ · ~45min · LP部分

**转运模型**：将最小公用工程问题构造为运输 LP——热量从热流股（按温度区间）"运"到冷流股，公用工程作为"供应商"和"客户"。约束矩阵是全幺模的——整数解不需要二进制变量。这是 ThermaNexus 的㶲级联约束的理论源头。736 次引用——1983 年的经典不受当代期刊分区限制。**报告引用策略：Papoulias 作为转运 LP 公式的原始出处；Klemeš et al. (2018, RSER, 1区 Top, CiteScore 36.8) 作为 Pinch Methodology 40 年演进的当代综述——证明该方法论体系至今成熟且被顶刊认可。** Scopus 检索确认："district heating" + "transshipment model" 交叉结果为零——ThermaNexus 首次将转运模型引入 DH 㶲约束。重点读 §II（转运模型构造）和 §IV（全幺模性证明）。

**37. 🌐 Graves & Willems (2000) — Optimizing strategic safety stock placement in supply chains** · M&SOM · 3区 (UTD24, FT50)
04-cross-disciplinary.md Field 3 · ❌ (Manufacturing & Service Operations Management) · ~45min · LP部分

**保证服务模型（GSM）**：将安全库存配置构造为生成树上的确定性优化。需求有界 → 安全库存需求是解析的，不需要仿真。直接适用于 ThermaNexus 的树状二级管网储热定容：SOC_min = k × σ_demand × √(τ_pipe + τ_charge)。为 ThermaNexus `analysis/storage_bound.py`（Sprint 5）提供解析公式。320 次引用。读完可以理解为什么储热容量存在解析下界，以及为什么储热应该放在"需求方差 × 补货提前期"最大的位置。

**38. 🌐 Zecevic et al. (2024) — Structural causal models reveal confounder bias in linear program modelling** · Machine Learning · 4区 · 1 cit（2024新文）
04-cross-disciplinary.md Field 7 · ❌ · ~45min · 分析部分

**SCM-LP 连接**：唯一直接证明 LP 参数化从底层 SCM 继承混杂结构的论文。当两个 LP 参数在现实中共享混杂因子时，独立变化它们会探索物理上不可能的参数组合——ThermaNexus 敏感性分析的独立性假设声明需要这篇论文的理论依据。1 次引用因是 2024 年新文而非质量差。**报告引用策略：Zecevic 作为 SCM→LP 桥接的唯一原始引用；补充 Ehyaei et al. (2024, NeurIPS, CCF-A) + Ehyaei et al. (2025, AAAI, CCF-A) 证明同一核心洞察（因果结构约束优化问题的物理可行性）在 DRO 领域被顶会独立验证——整个研究方向有 CCF-A 支撑。** 重点读 §3（SCM → LP 的混杂继承机制）。

**39. 🌐 Troitzsch S. et al. (2020) — Distribution locational marginal pricing for combined thermal and electric grid operation** · IEEE ISGT-Europe · 会议 · 6 cit
04-cross-disciplinary.md Field 2 · ✅ (ris-sorted) · ~30min · LP部分

将 DLMP 方法从电力配网扩展至热力管网（集中供热/供冷），建立热-电联合最优运行的线性近似模型，推导 DLMP 的三分量分解（能量/拥塞/损耗分量），在 22 个柔性负荷测试算例上验证了 DLMP 反映热网运行约束的能力。ThermaNexus `decompose_marginal_price()` 的直接学术验证——LMP 三分量结构（λ_energy + λ_congestion + λ_loss）适用于热力网络，管道容量约束对偶对应拥塞分量，管道热损失对偶对应损耗分量。LMP 三分量概念源自 Schweppe et al. (1988, *Spot Pricing of Electricity*, Kluwer) 的经典理论，本文完成了向热力领域的扩展。

**40. 🌐 Gao et al. (2023) — Tube-Based Robust MPC for Building HVAC** · Appl. Energy · 1区 Top
04-cross-disciplinary.md Field 5 · ❌ (Applied Energy) · ~30min · MPC部分（可选）

Tube MPC 在建筑 HVAC 上的直接应用。24% 成本降低 vs. 确定等价 MPC。为 ThermaNexus 的 `UncertaintyHandler` 接口中 `TubeMPC` 策略提供实现参考。读完可以估算 DH 级应用的预期效益（预计 5–10%，因为 DH 需求聚合程度更高、不确定性更低）。Applied Energy，Elsevier，可尝试下载。

---

## 汇总

共 43 篇文献：28 篇领域内（`01-filter.md` 🟢 must-ref）+ 2 篇政策背景（`01-filter.md` 🟡）+ 13 篇跨学科（`04-cross-disciplinary.md` 8 领域）。

| 类别 | 篇数 | 已下载 | 预估时间 |
|---|---|---|---|
| 竞赛政策背景 | 2 | 0 (非 Elsevier) | ~0.5h |
| 领域内 | 25 | 18 (17 Elsevier + 1 arXiv) | ~22h |
| 新增环网/水力支撑文献 | 3 | 0 (Elsevier 可下载) | ~2.5h |
| 跨学科 🌐 | 13 | ~3 (Elsevier 可下载) | ~7h |
| **合计** | **43** | **~21** | **~32h** |

**期刊质量分布**：中科院1区 23 篇 · 2区 8 篇 · CCF-A 2 篇 (ICLR, NeurIPS/AAAI) · 3区经典 3 篇 · 4区/无评级 3 篇 (均标注原因) · 未查分区 1 篇 (Zheng 2020)。

---

### 阅读深度分配

| 深度 | 篇数 | 论文 |
|---|---|---|
| **精读**（理解方法+公式，实现前必读） | ~16 | Pfenninger, Lund, Sameti, Beale, Vielma, Mavrotas, Gabrielli, Kotzur, Lerbinger, Killian, Bemporad (必读), Wabersich (必读), Donti, Marquant, Wirtz, Jakovetic |
| **泛读**（摘要+关键图表+结论，了解参数和验证结果） | ~16 | Vesterlund, Wang H., Wang Y., Staffell, Liu, Wang X., N'Tsoukpoe, Li Z. 2021, Nahmmacher, Beiron, Li Z. 2024, Ni, Song, Wei, Cai, Mork |
| **引用即可**（看摘要+`05-report-citations.md` 中的一句话使用指南） | ~10 | Zheng 2020, Zhang 2022, Hewing, Mayne, Chen PROF, Papoulias, Graves, Zecevic, Troitzsch, Gao |

**阅读前检查清单**：
1. `ref/topic/` 下的竞赛文件（赛事要求、评分标准）——比任何论文都优先
2. `docs/superpowers/specs/2026-06-11-thermanexus-design.md` ——理解你要实现什么，再读文献才知道论文里的哪部分对你有用
3. `ref/literature/analysis/05-report-citations.md` ——每篇论文在报告中支撑什么论点，带着目的读

三篇低分区论文均标注原因：Operations Research 4区但 UTD24/ABS 4*（实质顶级）；Machine Learning 4区但 SCM→LP 桥接为全球唯一；e-Energy 无 CCF 但赛后方向引用。

**Phase 1–4（领域内主体 + 跨学科基础）**：~24h，Sprint 2–3 期间完成。Phase 1–2 总览必读建立共识；Phase 3 管网部分（#8–#12）先读理论基础（Vesterlund/Wang H./Wang Y.）再读工程实现（Liu/Wang X.），物理部分（#13–#15）读组件参数；Phase 4 LP部分/数据部分分工读优化。#7 (Jakovetic) 和 #11 (Liu) 是跨学科中最早需要读的——分别支撑层级分解和管网模型设计。

**Phase 5（MPC）**：~8.5h，Sprint 4 与 NN 训练同步。#24 (Bemporad) 和 #25 (Wabersich) 是 MPC 理论基石，MPC 负责人在写 `MPCController` 之前必读。#31 (Mayne) 和 #32 (PROF) 可选。

**Phase 6（层级分解）**：~3.5h，Sprint 3–4。#35 (Cai) 和 #36 (Mork) 是跨学科中直接验证 ThermaNexus 设计的两篇。

**Phase 7（补充）**：~3.5h，Sprint 5–6 报告写作时选择性阅读。#37–#41 提供更深理论背景，不读也能写报告（`05-report-citations.md` 已有每篇的一句话使用指南），但读了能让方法论章节的论述更有深度。

**跨学科文献的全文获取**：大部分跨学科论文来自非 Elsevier 出版社（IEEE、INFORMS、Springer、Kluwer），机构订阅覆盖可能不全。优先下载 Elsevier 可获取的：#35 (Cai 2020, Applied Energy)、#36 (Mork 2022, Energy and Buildings)、#41 (Gao 2023, Applied Energy)。其余可依赖 `04-cross-disciplinary.md` 中的详细摘要和 `05-report-citations.md` 中的一句话使用指南——不需要全文也可正确引用。
