# 数学推导论证

在投入编码前，对关键方法论环节做形式化推导。每份推导给出数学上界或复杂度，可在竞赛报告附录中直接引用。

## 文件索引

| # | 文件 | 内容 | 支撑的声称 |
|---|------|------|-----------|
| 1 | [01-piecewise-error-propagation.md](01-piecewise-error-propagation.md) | 六项非线性分段线性化单项误差 + 系统总偏差上界 | "分段线性化误差有界可量化，频率加权系统总偏差 ≤1.7%" |
| 2 | [02-epsilon-constraint-pareto.md](02-epsilon-constraint-pareto.md) | ε-约束法 Pareto 完备性证明 + 加权和法反例 | "ε-约束可到达非凸 Pareto 前沿任一点" |
| 3 | [03-two-stage-decomposition.md](03-two-stage-decomposition.md) | 典型日近似误差上界 + 峰值保留 + K 选择准则 | "投资 LP 次优性 ≤ 2L·Φ_K" |
| 4 | [04-hierarchical-decomposition-error.md](04-hierarchical-decomposition-error.md) | 单次聚合精确条件 + 误差上界 + 多轮收敛 | "正常工况单次聚合误差 <1%，寒潮需 2 轮" |
| 5 | [05-warmstart-learning-bound.md](05-warmstart-learning-bound.md) | 最优基分段常数性质 + VC 维 + 回退机制 | "热启动学习零正确性风险，加速比 O(10³)" |
| 6 | [06-hydraulic-decoupling-error.md](06-hydraulic-decoupling-error.md) | 泵功量级估计 + 拥塞重调度误差 + 收敛性 | "总解耦误差 ≤1.5%，1 轮反馈收敛" |
| 7 | [07-exergy-grade-dynamics.md](07-exergy-grade-dynamics.md) | 供温可行性驱动自动㶲级联 + 梯级利用涌现性证明 | "逐时 feasibility × 成本最小化 = 自动梯级利用" |
| 8 | [08-building-aggregation-linearity.md](08-building-aggregation-linearity.md) | 1R1C 五分量线性性 + 同/跨原型精确聚合 + 温降反馈截断误差 | "区内聚合精确，无 Jensen 修正" |
| 9 | [09-mpc-recursive-feasibility.md](09-mpc-recursive-feasibility.md) | 终端约束集控制不变性 + tail-and-pad 构造 + 递归可行性定理 | "若初始状态可行，所有后续 MPC 问题可行" |
| 10 | [10-gis-pipe-candidate-generation.md](10-gis-pipe-candidate-generation.md) | Delaunay 三角化 + GIS 过滤 + 道路网络最短路径 + 候选集完备性 | "候选管段由 GIS 自动生成——零手工标定，可复现" |
| 11 | [11-multi-paradigm-topology.md](11-multi-paradigm-topology.md) | 多图 Lagrangian 分解 + 碳价均等 + 独立 HP 退化 + 全局碳约束凸性 | "三种范式共存于同一 LP，仅一行共享碳约束耦合" |
| 12 | [12-hypergraph-megacity-decomposition.md](12-hypergraph-megacity-decomposition.md) | 超图→图→树三层递归聚合 + 误差上界 + 复杂度降阶比 + 北京规模实例 | "对 Z>20 的 megacity，三层分解比两层快约 4×，正常工况误差<1.5%" |
| 13 | [13-steiner-tree-road-graph-milp.md](13-steiner-tree-road-graph-milp.md) | 道路网络度量上的 Steiner 树 MILP——割约束 + 割平面分离 + 道路距离嵌入 | "Steiner MILP 在 $|V| \leq 36$, $|\mathcal{E}_{\text{cand}}| \approx 3Z$ 上通过割平面有效求解" |
| 14 | [14-heat-source-siting-milp.md](14-heat-source-siting-milp.md) | 热源站选址 MILP——zone 间解耦 + Z 个独立 MILP 全并发 + facility location | "Z 个独立 MILP（每 zone ≤45 二元变量）全并发 ~5 s" |
| 15 | [15-gis-candidate-weak-completeness.md](15-gis-candidate-weak-completeness.md) | GIS 候选管段弱完备性——候选集包含近似最优解的松弛保证 | "Delaunay + 道路过滤在道路度量下 2-近似完备" |
| 16 | [16-hydraulic-thermal-monotone-convergence.md](16-hydraulic-thermal-monotone-convergence.md) | 水力-热力迭代的单调收敛性——压力修正单调递减 + 有限步终止 | "每次迭代减少总不可行量，至多 N 步收敛" |
| 17 | [17-projection-lp-feasibility.md](17-projection-lp-feasibility.md) | 投影 LP 可行性恢复——NN 输出到可行调度的小型 LP 投影 | "~100 var LP 在 <5ms 内将 NN 输出投影至可行域" |
| 18 | [18-kmedoids-clustering-quality-bound.md](18-kmedoids-clustering-quality-bound.md) | k-medoids Φ_K 显式上界——用 1R1C 低维结构将 Φ_K 界表达为 L_T, ΔT, D, K | "Φ_K ≤ 24·L_T·D·ΔT/K，闭合推导 03 的次优性界" |
| 19 | [19-steiner-milp-correctness.md](19-steiner-milp-correctness.md) | Steiner MILP 正确性证明——割约束公式与原 Steiner 问题的等价性 | "MILP 方案等价于道路网络度量上的 Steiner 树" |
| 20 | [20-dispatch-variation-penalty.md](20-dispatch-variation-penalty.md) | 调度振荡惩罚——L1 线性化正确性与有界成本影响 | "振荡惩罚抑制频繁启停，成本影响有界" |
| 21 | [21-cc-tces-coupling-decomposition.md](21-cc-tces-coupling-decomposition.md) | 碳捕集–TCES 耦合分解——解耦条件与耦合系数 | "捕集–储热耦合系数有界，可分解求解" |
| 22 | [22-tou-storage-arbitrage.md](22-tou-storage-arbitrage.md) | TOU 电价套利最优条件——峰谷价比与 COP·RTE 阈值 | "TOU 套利最优条件: p₁/p₀ > COP₁/(COP₀·RTE)" |
| 24 | [24-cross-typical-day-soc-carryover.md](24-cross-typical-day-soc-carryover.md) | 跨典型日 SOC 递推——C13 约束的数值稳定性与周期边界 | "相邻典型日 SOC 链接 + 周期边界保证跨季储热可行性" |
| 25 | [25-tft-load-forecasting.md](25-tft-load-forecasting.md) | TFT 负荷预测——架构、训练策略、不确定性量化 | "TFT 72h→48h 负荷预测，<8ms 推理" |
| 26 | [26-resmlp-mpc-policy.md](26-resmlp-mpc-policy.md) | ResMLP 调度策略——MPC 策略网络架构与训练 | "ResMLP ~1.3M 参数策略网络，<15ms 推理" |
| 27 | [27-quantile-aware-mpc.md](27-quantile-aware-mpc.md) | 分位数感知 MPC——预测不确定性下的鲁棒约束 | "分量化处理预测不确定性，保证 MPC 可行性率" |
| 28 | [28-exergy-efficiency-decomposition.md](28-exergy-efficiency-decomposition.md) | 㶲效率分解——系统级㶲效率的分量溯源 | "㶲效率可分解至各组件贡献" |
| 29 | [29-carbon-capture-economics.md](29-carbon-capture-economics.md) | 碳捕集经济学——捕集成本与热集成的权衡 | "碳捕集经济性受再生热与热回收率支配" |
| 30 | [30-tces-grade-time-analysis.md](30-tces-grade-time-analysis.md) | TCES 品位-时间分析——充放能温度约束与时间耦合 | "TCES 仅限高品位热源充电，品位约束可线性化" |
| 31 | [31-coupling-strength-coefficient.md](31-coupling-strength-coefficient.md) | 耦合强度系数——子系统间耦合的谱范数估计 | "耦合系数有界，保证分解收敛" |
| 32 | [32-comfort-quality-metrics.md](32-comfort-quality-metrics.md) | 舒适度品质指标——室内温度偏离的量化与验证 | "舒适度可量化验证，T ∈ [18,22]°C" |

## 数值验证映射

以下计算实验（Sprint 2–5 执行）可与上述推导交叉验证：

| 推导 | 验证实验 |
|------|---------|
| 误差传播（#1） | 逐项切换 SOS2 分段数，对比目标值变化（Sprint 5） |
| Pareto 完备性（#2） | ε-约束 vs 加权和，在多区场景上对比前沿覆盖（Sprint 5） |
| 两阶段分解（#3） | K=4/6/12/24 的投资决策一致性（Sprint 2 操作 LP 就绪后） |
| 层级分解（#4） | 2 轮 vs 全系统 LP，三场景 × 寒潮工况（Sprint 5） |
| 热启动学习（#5） | 训练后准确率 + 加速比实测（Sprint 5，训练数据就绪后） |
| 水力解耦误差（#6） | 泵功实际占比（Sprint 2）+ 拥塞频率和量级（Sprint 3） |
| GIS 候选管段（#10） | OSM 实际道路网络 vs 欧氏距离管长偏差率（Sprint 3） |
| 多范式拓扑（#11） | 多图联合 LP vs Lagrangian 分解 wall-clock 对比（Sprint 5） |
| 超图三层分解（#12） | Z=36 合成场景 Monte Carlo 聚类质量扫描（Sprint 5） |
| k-medoids Φ_K 上界（#18） | 用 1R1C 参数计算 Φ_K 上界，与投资 LP 不同 K 的次优性实测对比 |
| TFT 预测（#25） | 三场景实测 MAPE 与推理延迟 |
| ResMLP 策略（#26） | MPC 可行性率 vs 纯 LP 对比 |

## 状态

- 2026-06-16：12 份算法推导完成（01–12）。数值验证待优化内核就绪后执行。
- 2026-06-17：5 份补充推导完成（15–19）：GIS 弱完备性、水力-热力单调收敛、投影 LP 可行性、k-medoids Φ_K 上界、Steiner MILP 正确性。
- 2026-06 后续：13 份补充推导完成（20–32）：调度惩罚、CC–TCES 耦合、TOU 套利、跨日 SOC、TFT/ResMLP/分位数 MPC、㶲效率分解、碳捕集经济学、TCES 品位时间、耦合系数、舒适度指标。总计 31 份。
