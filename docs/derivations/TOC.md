# 推导文档总目

> 2026-07-31 · 覆盖全栈 9 包——已实现 64 份 + 规划中 10 份（另有 physics/_shared/ 支持文档 5 份）
>
> 推导先于代码：每份推导提供数学上界或物理方程——可在竞赛报告附录引用。
> 定位：algorithm/（原创算法性质证明）、physics/（第一性原理模型方程）、architecture/（设计选择论证）、cross-disciplinary/（外部方法工程翻译）。

## 推导与包的交叉覆盖矩阵

| 包 | 已有推导 | 空缺 | 状态 |
|----|---------|------|------|
| **physics/** | A1–A4, B1–B5, C1–C4, C7, D1–D3, E1–E2, F1, G1, H1（23 份）+ _shared/ 5 份 | 4（A5 朝向分解, B6 环境折减, C5 热惰性, C6 传输延迟） | 🟢 基本完备 |
| **optimization/** | algorithm/ 01–24, 23, 25–32（32 份） | 0 | 🟢 核心完备 |
| **forge/** | 10, 13–16, 18–19, 33–34, D3–D4, X4 | 2（33 热力站 MST, 34 管径枚举） | 🟢 基本完备 |
| **control/** | 09, 17, 25–27（5 份） | 0 | 🟢 全部完备 ✅ |
| **analysis/** | X3, 28–32（7 份） | 2（X1 GSM, X2 LMP） | 🟡 GSM/LMP Sprint 5 |
| **architecture/** | D1–D4, D6–D8（7 份） | 1（D5 LS 标定） | 🟢 已实现 D1/D2/D6–D8 ✅ |
| **data/** | —（0 份） | 0（LS 标定归入 architecture/D5） | 🟢 无独立推导需求 |
| **config/** | — | — | — 无推导需求 |
| **api/** | — | — | — 无推导需求 |
| **frontend/** | — | — | — 无推导需求 |

---

## 一、physics/ — 物理模型推导（21 ✅ + 5 🔲）

### A. 建筑热物理

| # | 文件 | 核心内容 | 状态 |
|---|------|---------|------|
| A1 | [A1-1r1c-building-model.md](physics/A1-1r1c-building-model.md) | 五分量热平衡第一性原理、时间常数 τ、稳态假设判据、ISO 13790 出处 | ✅ |
| A2 | [A2-archetype-parameters.md](physics/A2-archetype-parameters.md) | 6 种原型参数从 GB 55015/50189/50736 派生，典型构造层次 U 值计算 | ✅ |
| A3 | [A3-building-prosumer-reverse-flow.md](physics/A3-building-prosumer-reverse-flow.md) | 建筑热产消者——移除 max(·,0) 钳位的 LP 凸性与双向流证明、4GDH 兼容 | ✅ |
| A4 | [A4-1r1c-error-bound.md](physics/A4-1r1c-error-bound.md) | 1R1C 相对全动态 RC 网络的频域模态截断误差上界——保守估计年供暖需求偏差约 5–12% | ✅ |
| A5 | `physics/A5-orientation-decomposition.md` | **1R1C 朝向分解——Perez 1990 斜面辐照度→分向太阳得热、南/北向 5–8× 差异量化、LP 入参格式**（PLANNED §8.1.6） | 🔲 |

### B. 热源热力学

| # | 文件 | 核心内容 | 状态 |
|---|------|---------|------|
| B1 | [B1-heat-pump-cop.md](physics/B1-heat-pump-cop.md) | Carnot→Lorenz→实际 COP、等熵效率、2D 网格、空气源 vs 水源差异 | ✅ |
| B2 | [B2-chp-feasible-region.md](physics/B2-chp-feasible-region.md) | Rankine 循环抽汽热力学、背压/抽凝凸多边形、α/β 从焓降推导 | ✅ |
| B3 | [B3-solar-thermal-collector.md](physics/B3-solar-thermal-collector.md) | HWB 方程、冬季 CF 量级估计（~0.4%）、入射角修正 | ✅ |
| B4 | [B4-combustion-sources.md](physics/B4-combustion-sources.md) | 煤/气/生物质燃烧化学计量、碳排放因子、部分负荷效率 | ✅ |
| B5 | [B5-waste-heat-electric-boiler.md](physics/B5-waste-heat-electric-boiler.md) | 余热温度分级、换热器端差、电锅炉 η≈0.99 与快速爬坡 | ✅ |
| B6 | `physics/B6-heat-source-ambient-derating.md` | **热泵最大出力环境温度折减——Bischi 2014 εq.14 的线性折减因子 k 推导、低温日容量高估量级估计**（PLANNED §8.1.2） | 🔲 可并入 B1 |

### C. 管网热物理与水力

| # | 文件 | 核心内容 | 状态 |
|---|------|---------|------|
| C1 | [C1-pipe-heat-loss.md](physics/C1-pipe-heat-loss.md) | 柱坐标稳态导热→指数衰减 ODE、k=UπD/(ṁcp)、分段线性化 | ✅ |
| C2 | [C2-pipe-pressure-loss.md](physics/C2-pipe-pressure-loss.md) | Darcy-Weisbach→ΔP=8fLṁ²/(ρπ²D⁵)、Churchill 摩擦因子、SOS2 三段 | ✅ |
| C3 | [C3-network-hydraulics.md](physics/C3-network-hydraulics.md) | 节点/环路守恒 (Kirchhoff)、泵相似律、树/环拓扑区别 | ✅ |
| C4 | [C4-distribution-tree.md](physics/C4-distribution-tree.md) | 树拓扑方向消去证明、温度递推、叶容量约束、子树独立可解性 | ✅ |
| C5 | `physics/C5-pipe-thermal-inertia.md` | **管段热惰性 RC 递推——管内水体 + 管壁热容的二阶 RC 模型、与建筑 1R1C 同构性证明、长输管线方案 B 激活判据**（PLANNED §8.1.7） | 🔲 |
| C6 | `physics/C6-pipe-transport-delay.md` | **管段传输延迟——plug-flow 延迟 τ=L/v、>10km 管线延迟 >1h 判据、LP 时滞约束 `flow[t]=flow[t−d]·(1−η)` 的线性性证明**（PLANNED §1.2） | 🔲 可并入 C5 |
| C7 | [C7-supply-temperature-feasibility-matrix.md](physics/C7-supply-temperature-feasibility-matrix.md) | C6 供温可行性矩阵 `feasible[I,T]` 构造——各热源 T_max 定义源 + 供暖曲线 → 逐时布尔矩阵的完整算法、低温直供旁路规则（地板供暖 ≤45°C 可 bypass 一次网）、矩阵稀疏性分析 | ✅ Sprint 2 |

### D. 储热热力学

| # | 文件 | 核心内容 | 状态 |
|---|------|---------|------|
| D1 | [D1-storage-energy-balance.md](physics/D1-storage-energy-balance.md) | 双节点分层、SOC 递推、RTE 三分量分解、四类储热 σ 从几何推导 | ✅ |
| D2 | [D2-thermochemical-storage.md](physics/D2-thermochemical-storage.md) | Clausius-Clapeyron→T_charge≈150°C、高品位充能约束、8.6× 能量密度 | ✅ |
| D3 | [D3-soc-recurrence-coefficient-splitting.md](physics/D3-soc-recurrence-coefficient-splitting.md) | SOC 递推系数 α=1−σ, β=√(rte), γ=1/√(rte) 的对称分摊论证——非对称方案等价性证明、对称分摊避免 LP 数值条件数恶化、边值条件 | ✅ Sprint 2 |

### E. 㶲分析与供温可行性

| # | 文件 | 核心内容 | 状态 |
|---|------|---------|------|
| E1 | [E1-heating-curve.md](physics/E1-heating-curve.md) | 散热器传热 Q=K·A·ΔT_m^n、质调节供温曲线、n=0.3 保守取值论证 | ✅ |
| E2 | [E2-exergy-fundamentals.md](physics/E2-exergy-fundamentals.md) | 㶲=Q·(1−T₀/T)、Carnot 因子、能量 vs 㶲效率悖论、时间性级联 | ✅ |

### F. 气象与边界条件

| # | 文件 | 核心内容 | 状态 |
|---|------|---------|------|
| F1 | [F1-weather-data-model.md](physics/F1-weather-data-model.md) | 太阳赤纬/高度角、Perez 1990 斜面辐照度模型、地温年周期解析解、TMY | ✅ |

### G. 碳捕集

| # | 文件 | 核心内容 | 状态 |
|---|------|---------|------|
| G1 | [G1-carbon-capture.md](physics/G1-carbon-capture.md) | MEA 再生热三分量 (0.84+1.5+1.82 GJ/tCO₂)、Beiron 65% 热回收、DH 回水温度热集成 | ✅ |

### H. 经济-物理交叉

| # | 文件 | 核心内容 | 状态 |
|---|------|---------|------|
| H1 | [H1-pipe-cost-economics.md](physics/H1-pipe-cost-economics.md) | 沟槽固定成本→凹单位造价、三段 SOS2 (20/80 MW)、CNY/(MW·km) 推导 | ✅ |

---

## 二、optimization/ — 算法推导（01–22, 24 已实现；23 规划中）

| # | 文件 | 内容 | 支撑的声称 | 状态 |
|---|------|------|-----------|------|
| 01 | [01-piecewise-error-propagation.md](algorithm/01-piecewise-error-propagation.md) | 六项非线性分段线性化单项误差 + 系统总偏差上界 | "分段线性化误差有界可量化，频率加权系统总偏差 ≤1.7%" | ✅ |
| 02 | [02-epsilon-constraint-pareto.md](algorithm/02-epsilon-constraint-pareto.md) | ε-约束法 Pareto 完备性证明 + 加权和法反例 | "ε-约束可到达非凸 Pareto 前沿任一点" | ✅ |
| 03 | [03-two-stage-decomposition.md](algorithm/03-two-stage-decomposition.md) | 典型日近似误差上界 + 峰值保留 + K 选择准则 | "投资 LP 次优性 ≤ 2L·Φ_K" | ✅ |
| 04 | [04-hierarchical-decomposition-error.md](algorithm/04-hierarchical-decomposition-error.md) | 单次聚合精确条件 + 误差上界 + 多轮收敛 | "正常工况单次聚合误差 <1%，寒潮需 2 轮" | ✅ |
| 05 | [05-warmstart-learning-bound.md](algorithm/05-warmstart-learning-bound.md) | 最优基分段常数性质 + VC 维 + 回退机制 | "热启动学习零正确性风险，加速比 O(10³)" | ✅ |
| 06 | [06-hydraulic-decoupling-error.md](algorithm/06-hydraulic-decoupling-error.md) | 泵功量级估计 + 拥塞重调度误差 + 收敛性 | "总解耦误差 ≤1.5%，1 轮反馈收敛" | ✅ |
| 07 | [07-exergy-grade-dynamics.md](algorithm/07-exergy-grade-dynamics.md) | 供温可行性驱动自动㶲级联 + 梯级利用涌现性证明 | "逐时 feasibility × 成本最小化 = 自动梯级利用" | ✅ |
| 08 | [08-building-aggregation-linearity.md](algorithm/08-building-aggregation-linearity.md) | 1R1C 五分量线性性 + 同/跨原型精确聚合 + 温降反馈截断误差 | "区内聚合精确，无 Jensen 修正" | ✅ |
| 09 | [09-mpc-recursive-feasibility.md](algorithm/09-mpc-recursive-feasibility.md) | 终端约束集控制不变性 + tail-and-pad 构造 + 递归可行性定理 | "若初始状态可行，所有后续 MPC 问题可行" | ✅ |
| 10 | [10-gis-pipe-candidate-generation.md](algorithm/10-gis-pipe-candidate-generation.md) | Delaunay 三角化 + GIS 过滤 + 道路网络最短路径 + 候选集完备性 | "候选管段由 GIS 自动生成——零手工标定，可复现" | ✅ |
| 11 | [11-multi-paradigm-topology.md](algorithm/11-multi-paradigm-topology.md) | 多图 Lagrangian 分解 + 碳价均等 + 独立 HP 退化 + 全局碳约束凸性 | "三种范式共存于同一 LP，仅一行共享碳约束耦合" | ✅ |
| 12 | [12-hypergraph-megacity-decomposition.md](algorithm/12-hypergraph-megacity-decomposition.md) | 超图→图→树三层递归聚合 + 误差上界 + 复杂度降阶比 + 北京规模实例 | "对 Z>20 的 megacity，三层分解比两层快约 4×，正常工况误差<1.5%" | ✅ |
| 13 | [13-steiner-tree-road-graph-milp.md](algorithm/13-steiner-tree-road-graph-milp.md) | 道路网络度量上的 Steiner 树 MILP——割约束 + 割平面分离 | "Steiner MILP 在 |V| ≤ 36 上通过割平面有效求解" | ✅ |
| 14 | [14-heat-source-siting-milp.md](algorithm/14-heat-source-siting-milp.md) | 热源站选址 MILP——zone 间解耦 + Z 个独立 MILP 全并发 | "Z 个独立 MILP 全并发 ~5 s" | ✅ |
| 15 | [15-gis-candidate-weak-completeness.md](algorithm/15-gis-candidate-weak-completeness.md) | GIS 候选管段弱完备性——候选集包含近似最优解的松弛保证 | "Delaunay + 道路过滤在道路度量下 2-近似完备" | ✅ |
| 16 | [16-hydraulic-thermal-monotone-convergence.md](algorithm/16-hydraulic-thermal-monotone-convergence.md) | 水力-热力迭代的单调收敛性——压力修正单调递减 + 有限步终止 | "每次迭代减少总不可行量，至多 N 步收敛" | ✅ |
| 17 | [17-projection-lp-feasibility.md](algorithm/17-projection-lp-feasibility.md) | 投影 LP 可行性恢复——NN 输出到可行调度的小型 LP 投影 | "~100 var LP 在 <5ms 内将 NN 输出投影至可行域" | ✅ |
| 18 | [18-kmedoids-clustering-quality-bound.md](algorithm/18-kmedoids-clustering-quality-bound.md) | k-medoids Φ_K 显式上界——用 1R1C 低维结构将 Φ_K 界表达为 L_T, ΔT, D, K | "Φ_K ≤ 24·L_T·D·ΔT/K，闭合推导 03 的次优性界" | ✅ |
| 19 | [19-steiner-milp-correctness.md](algorithm/19-steiner-milp-correctness.md) | Steiner MILP 正确性证明——割约束公式与原 Steiner 问题的等价性 | "MILP 方案等价于道路网络度量上的 Steiner 树" | ✅ |

**空缺**：

| # | 文件 | 内容 | 支撑的声称 | 依赖文献 | Sprint |
|---|------|------|-----------|---------|--------|
| 20 | [20-dispatch-variation-penalty.md](algorithm/20-dispatch-variation-penalty.md) | L1/L2 相邻时段调度变化惩罚——分段线性近似形式化、惩罚系数选取准则、对总成本的影响量级估计 | "调度变化惩罚消除集中式振荡，LP 兼容，成本增量 <2%" | ✅ | — |
| 21 | [21-cc-tces-coupling-decomposition.md](algorithm/21-cc-tces-coupling-decomposition.md) | CC/TCES Gauss-Seidel 块坐标下降——收敛条件、迭代次数上界、耦合强度系数定义 | "Gauss-Seidel 收敛，ρ≈0.49<1，但分解慢于整体 LP" | ✅ | — |
| 22 | [22-tou-storage-arbitrage.md](algorithm/22-tou-storage-arbitrage.md) | TOU 电价下储热套利最优条件——p1/p0 > COP1/(COP0·RTE)、年均储蓄 ~610K CNY/yr | "峰谷 3:1 电价下储热套利降低运行成本 8–15%" | ✅ | — |
| 23 | [23-full-season-dynamic-simulation.md](algorithm/23-full-season-dynamic-simulation.md) | 全季节动态仿真统一架构——投资 LP → 运行 LP → thermasim 2R1C → 后处理五阶段 pipeline；LP→thermasim 接口映射（zone 聚合能量守恒）；3648h 连续驱动 + 跨典型日 SOC 递推；过欠热统计/源荷匹配/经济指标统一输出 | "LP 调度经 2R1C 物理验证，全季轨迹分钟级完成" | — | ✅ Sprint 7–8 |
| 24 | [24-cross-typical-day-soc-carryover.md](algorithm/24-cross-typical-day-soc-carryover.md) | C13 跨典型日 SOC 递推形式化——自放热因子 float64 数值稳定性证明、周期性边界条件消除终端效应、PTES/BTES/TTES 自然解耦条件量化、K=24 聚类数选择依据 | "跨日 SOC 递推在 LP 中线性可解" | — | ✅ Sprint 2 |

---

## 三、forge/ — 离散决策引擎推导（8 ✅ + 2 🔲）

| # | 文件 | 内容 | 状态 |
|---|------|------|------|
| — | [10-gis-pipe-candidate-generation.md](algorithm/10-gis-pipe-candidate-generation.md) | Delaunay + GIS 候选管段生成（algorithm/，forge/topology.py 消费） | ✅ |
| — | [13-steiner-tree-road-graph-milp.md](algorithm/13-steiner-tree-road-graph-milp.md) | Steiner MILP 拓扑选择（algorithm/，forge/topology.py 消费） | ✅ |
| — | [14-heat-source-siting-milp.md](algorithm/14-heat-source-siting-milp.md) | 热源站选址 MILP（algorithm/，forge/siting.py 消费） | ✅ |
| — | [15-gis-candidate-weak-completeness.md](algorithm/15-gis-candidate-weak-completeness.md) | GIS 候选管段弱完备性（algorithm/） | ✅ |
| — | [16-hydraulic-thermal-monotone-convergence.md](algorithm/16-hydraulic-thermal-monotone-convergence.md) | 水力-热力单调收敛（algorithm/，forge/diagnostics.py 收敛判据） | ✅ |
| — | [18-kmedoids-clustering-quality-bound.md](algorithm/18-kmedoids-clustering-quality-bound.md) | k-medoids Φ_K 上界（algorithm/，forge/clustering.py 消费） | ✅ |
| — | [19-steiner-milp-correctness.md](algorithm/19-steiner-milp-correctness.md) | Steiner MILP 正确性（algorithm/，forge/topology.py 消费） | ✅ |
| D3 | [D3-pipe-diameter-fixed-parameter.md](architecture/D3-pipe-diameter-fixed-parameter.md) | 管径固定参数——为什么管径不做 LP 连续变量；离散枚举算法与 MILP 最优间隙上界 ≤4% | ✅ |
| D4 | [D4-classification-thresholds.md](architecture/D4-classification-thresholds.md) | 多范式分类规则引擎——热密度阈值 D_crit,1 ≈ 50, D_crit,2 ≈ 20 W/m² 的经济学断点分析 | ✅ |
| X4 | [X4-optics-clustering-hi-leiden.md](cross-disciplinary/X4-optics-clustering-hi-leiden.md) | OPTICS 空间聚类 + HI 均一性指数 + Leiden 社区检测——协同逻辑 | ✅ |
| — | `algorithm/33-substation-mst-optimality.md` | **热力站 MST 选址——MST 根枚举 vs 全枚举的最优性间隙证明、影响量级 ~0.9% 的数学依据**（PLANNED §1.1） | 🔲 |
| — | `algorithm/34-pipe-diameter-enumeration-optimality.md` | **离散管径枚举最优性间隙——经济流速初值 D₀ 的近似比、≤5 候选直径覆盖全局最优的概率下界、管段间并发无耦合的独立性证明** | 🔲 Sprint 3（forge/pipe_sizing.py 实现前提） |

---

## 四、control/ — MPC + 神经网络推导（5 份全部实现 ✅）

| # | 文件 | 内容 | 状态 |
|---|------|------|------|
| 09 | [09-mpc-recursive-feasibility.md](algorithm/09-mpc-recursive-feasibility.md) | MPC 递归可行性——终端约束集控制不变性 + tail-and-pad 构造 | ✅ |
| 17 | [17-projection-lp-feasibility.md](algorithm/17-projection-lp-feasibility.md) | 投影 LP 可行性恢复——NN 输出到可行调度的小型 LP 投影 | ✅ |

**空缺**：

| # | 文件 | 内容 | 支撑的声称 | 依赖文献 | Sprint |
|---|------|------|-----------|---------|--------|
| 25 | [25-tft-load-forecasting.md](algorithm/25-tft-load-forecasting.md) | TFT 架构选型论证——4 heads × 4 layers、input window 72h→output 48h 物理依据、pinball loss 分位数回归、训练数据生成 | "TFT 在 72h→48h 供热负荷预测上 P50 MAPE <5%" | ✅ | — |
| 26 | [26-resmlp-mpc-policy.md](algorithm/26-resmlp-mpc-policy.md) | ResMLP 策略网络——5 residual blocks × hidden_dim=512、~10K LP 样本训练、推理 <15ms | "NN 加速 + LP 保证可行性" | ✅ | — |
| 27 | [27-quantile-aware-mpc.md](algorithm/27-quantile-aware-mpc.md) | 分位数感知 MPC 调度——P90 舒适约束、P50 成本报告、P10 储热充能 | "分位数感知 MPC 在不完美预测下维持舒适约束满足率 ≥95%" | ✅ | — |

---

## 五、analysis/ — 后处理分析推导（7 ✅ + 2 🔲）

| # | 文件 | 内容 | 状态 |
|---|------|------|------|
| X3 | [X3-lp-milp-tightness-empirical.md](cross-disciplinary/X3-lp-milp-tightness-empirical.md) | LP-MILP 紧性——降阶场景全枚举 vs LP 最优解 gap 量化 | ✅ |

**跨学科翻译**（先有代码和数据，后写文档——Sprint 5）：

| # | 文件 | 原始出处 | 核心翻译 | 状态 |
|---|------|---------|---------|------|
| X1 | `cross-disciplinary/X1-gsm-storage-lower-bound.md` | Graves & Willems (2000) | GSM 多储罐下界→单区多储热类型聚合下界 | 🔲 |
| X2 | `cross-disciplinary/X2-lmp-decomposition.md` | Schweppe et al. (1988); Wirtz (2023) | LMP 三分量（能源/拥塞/损耗）→管网 dual variables 后处理分解 | 🔲 |

**空缺**：

| # | 文件 | 内容 | 支撑的声称 | Sprint |
|---|------|------|-----------|--------|
| 28 | [28-exergy-efficiency-decomposition.md](algorithm/28-exergy-efficiency-decomposition.md) | 㶲效率按品位/技术/时段三分量分解——E2 㶲基础的工程应用延伸、各分量计算公式、典型值范围 | "㶲效率分解揭示梯级利用的㶲节省量" | ✅ | — |
| 29 | [29-carbon-capture-economics.md](algorithm/29-carbon-capture-economics.md) | 碳捕集边际减排成本曲线 (MAC)——ε-约束每步捕集率 vs 排放影子价格、热回收三分量贡献分解、盈亏平衡碳价 NPV=0 推导 | "CC 在当前碳价下不经济，盈亏平衡碳价 ~180–280 CNY/tCO₂" | ✅ | — |
| 30 | [30-tces-grade-time-analysis.md](algorithm/30-tces-grade-time-analysis.md) | TCES 品位-时间图谱——高/中/低三带堆叠面积 + 充热高亮、CHP 额外出力 ΔP[t] 计算、品位约束经济成本 | "TCES 将夏季 CHP 过剩高温出力平移至冬季寒潮" | ✅ | — |
| 31 | [31-coupling-strength-coefficient.md](algorithm/31-coupling-strength-coefficient.md) | 耦合强度系数——谱范数定义、影子价格估计、Gauss-Seidel ρ≈0.24 收敛 | "耦合强度系数预测 Gauss-Seidel 迭代次数" | ✅ | — |
| 32 | [32-comfort-quality-metrics.md](algorithm/32-comfort-quality-metrics.md) | 舒适品质指标统计——CHR/FSR/超调率、统计置信区间 | "舒适满意度 >95%、温度波动 σ <0.5°C" | ✅ | — |

---

## 六、data/ — 数据管线推导（0 ✅ + 0 🔲）

data/ 包无独立推导需求。建筑参数 LS 标定的形式化论证归入 architecture/D5（设计选择论证），标定算法实现参考 `scipy.optimize.lsq_linear` 文档。

---

## 七、architecture/ — 设计论证（7 ✅ + 1 🔲）

| # | 文件 | 对应架构决策 | 状态 |
|---|------|-------------|------|
| D1 | [D1-demand-source-abstraction.md](architecture/D1-demand-source-abstraction.md) | §7.6 需求端三源统一接口 | ✅ |
| D2 | [D2-unified-siting-constraints.md](architecture/D2-unified-siting-constraints.md) | §7.7 集中式 per-zone siting vs 分布式 per-technology | ✅ |
| D3 | [D3-pipe-diameter-fixed-parameter.md](architecture/D3-pipe-diameter-fixed-parameter.md) | 归档 INSIGHTS §5, §7.12 管径固定参数论证 | ✅ |
| D4 | [D4-classification-thresholds.md](architecture/D4-classification-thresholds.md) | §3.1.4, §7.11 多范式分类阈值的经济学断点 | ✅ |
| D5 | `architecture/D5-building-calibration-ls.md` | 建筑参数最小二乘标定——可辨识性条件、参数不确定性传播 | 🔲 Sprint 3 |
| D6 | [D6-build-base-model-variable-sufficiency.md](architecture/D6-build-base-model-variable-sufficiency.md) | _build_base_model() 变量集充分性——8 Var + 4 Param 对投资 LP / 运行 LP / MPC 三者的完备性证明、MPC 额外需求的加性论证、约束工厂解耦证明 | ✅ Sprint 2 |
| D7 | [D7-electric-balance-completeness.md](architecture/D7-electric-balance-completeness.md) | C11 电平衡完备性——四项电力流完备证明、HP 压缩机功耗隐含于 COP 的非平凡论证 | ✅ Sprint 3 |
| D8 | [D8-modelinput-type-boundary.md](architecture/D8-modelinput-type-boundary.md) | ModelInput 类型边界——electricity_price 从 `list[float]\|None`(JSON 层) → `np.ndarray`(optimization 层) 的转换设计、None→常数广播消除下游分支、ndarray 对 Pyomo Param 构造快 ~3× 的微基准 | ✅ Sprint 2 |

---

## 统计

| 类别 | ✅ 已完成 | 🔲 规划中 | 合计 |
|------|----------|----------|------|
| physics/ | 23 | 4 | 27 |
| algorithm/（optimization + forge + control + analysis） | 32 | 2 | 34 |
| architecture/ | 7 | 1 | 8 |
| cross-disciplinary/ | 3 | 2 | 5 |
| **合计** | **64** | **10** | **74** |

---

## 与包的依赖关系

```
config/          ← 无推导需求（纯数据结构）
    ↓
physics/         ← A1–H1 (23 ✅ + 3 🔲): 第一性原理物理方程 + C7 供温可行性矩阵 ✅ + D3 SOC 系数分摊 ✅
    ↓
data/            ← 无独立推导需求（LS 标定归入 architecture/D5）
    ↓
forge/           ← 10, 13–16, 18–19, 33–34, D3–D4, X4 (12 份): 离散决策算法 + 设计论证 + 管径枚举
optimization/    ← 01–08, 11–12, 20–24, 23 (18 份): 连续优化算法 + 24 C13 ✅ + 20 调度 ✅ + 21 GS ✅ + 22 TOU ✅ + 23 全季仿真 ✅
    ↓
control/         ← 09, 17, 25–27 (6 份): MPC + NN + 25 TFT ✅ + 26 ResMLP ✅ + 27 分位数 ✅
analysis/        ← X1–X3, 28–32 (10 份): 后处理分析 + 28 㶲 ✅ + 29 MAC ✅ + 30 TCES ✅ + 31 耦合 ✅ + 32 comfort ✅
architecture/    ← D1–D4, D6–D8 (7 份): 设计选择论证 + D6 变量 ✅ + D7 电平衡 ✅ + D8 类型 ✅（D5 LS 标定 🔲）
```

---

*推导总目 · 2026-07-31 · 64 ✅ + 10 🔲 = 74 总 · 新增 Tier 3：21 GS + 22 TOU + 26 ResMLP + 27 分位数 MPC + 31 耦合 + 32 comfort + D7 电平衡 + D8 类型*
