# 竞争格局分析与决赛策略

**日期**: 2026-07-10
**来源**: 5h+ 调研交互, 覆盖商业软件/学术对标/比赛策略/方法论创新

---

## 1. 核心结论

**定位**: 三层异构优化 + 多后端自适应 + 可计算的能质匹配。
这个定位在商业工具和学术文献中均未被完整覆盖。

**关键事实**: CABR 是北洋热能的合作伙伴。Tensok 是评委的参照系。
**防御**: ε-constraint 收敛保证 > NSGA-II 随机搜索; LP 确定性 > MILP 分支定界不确定性。
**进攻**: 能质系数(回应比赛方案"质"维度) + 三场景多后端自适应(最高级通用性表达)。

---

## 2. 已知差距与补充计划

### 2.1 必须补充 (初赛截止前)

| 差距 | 补充策略 | 责任人 | 预计工作量 |
|------|---------|--------|----------|
| 热力输运时延 | thermasim 中嵌入二阶隐式迎风 + BFS 拓扑排序 | 能源 1人 | 1周 |
| 物理模型验证 | 用 Aalborg 公开数据做交叉对比 + 自洽检验 | 能源 1人 | 1周 |
| Config schema 校验 | 在 contracts/ 中加入口校验: 必填字段/数值范围/时间一致性 | 数学 1人 | 2-3天 |
| Docker 部署 | `docker compose up` 一键拉起全部服务 | 1人 | 2-3天 |
| 规划仪表盘 | Pareto 前沿交互 + 能流桑基图 + 逐时供需匹配 | 前端 1-2人 | 2周 |

### 2.2 建议补充 (高回报)

| 项目 | 说明 | 工作量 |
|------|------|--------|
| 能质系数多目标 | 烟效率 = Σ(1-T₀/T_supply)×Q_supply / Σ燃料烟; 现有 LP 上加后处理 | 2人×2天 |
| Shapley 技术分解 | 6-8技术类别 × 256次 LP ≈ 2分钟; 解释"为什么这个方案好" | 1人×3天 |
| 三场景多后端对比 | 每个场景跑全部后端组合, 生成一张自适应选择矩阵 | 2人×1周 |

### 2.3 框架声明 (报告中写架构已就绪, 决赛阶段完成)

| 项目 | 说明 |
|------|------|
| Wasserstein DRO | 典型日不确定性 → 分布鲁棒; 数学上仍是 LP |
| GNN 热网状态估计 | 图神经网络替代水力求解器, MPC 推理 <1ms |
| 可微优化层 | NN 训练目标从预测 MSE 改为下游决策成本 |

### 2.4 做不到也不必做

- SCADA/工业协议集成 (非算法原型定位)
- 与 Termis/Tensok 匹敌的瞬态水力建模 (MOC/水锤)
- 实测数据验证 (CABR 数据尚未提供)

---

## 3. 已确认的方法论创新

### 3.1 三层异构优化 (已有, 需在报告中清晰论证)

**主张**: 供热规划不是单个优化问题, 而是三个具有根本不同数学结构的问题的级联。

| 层 | 时间尺度 | 数学结构 | 求解器 |
|----|---------|---------|--------|
| 投资 | 年 | 组合(SOS2 连续松弛) | LP + ε-constraint |
| 运行 | 季(典型日+全季校验) | 凸(固定容量最优调度) | LP |
| MPC | 时(48h 滚动) | 自适应(应对不确定性) | NN + Projection LP |

**与所有现有工具的区分**: energyPRO 有投资+运行两层(无 MPC); Termis 只有运行层; Tensok 运行+控制两层(无投资规划); 北洋课题组论文全是运行优化。

### 3.2 能质系数多目标 (待实现)

**主张**: 比赛方案反复强调"质"的维度 — 能质匹配。现有文献和工具中这停留在定性讨论。我们首次将其转化为可计算的多目标优化框架。

```
烟效率 = Σ_i (1 - T₀/T_supply_i) × Q_i / Σ_j m_j × LHV_j
```

加入 ε-constraint 框架作为第三个目标维度。Pareto 前沿从 2D (成本-CO₂) 升级到 3D 投影。

### 3.3 三场景多后端自适应 (已有架构, 需实验结果)

**主张**: 不同场景的数学特征不同 — 没有单一算法在所有场景下都是最优的。

| 场景 | 管网节点 | 推荐网络模型 | 推荐投资求解 | 推荐 MPC | 
|------|---------|------------|------------|---------|
| 北方大城市重构 | 30+ | 层级化分解 | LP SOS2 | LP |
| 北方小城市替代 | 10-15 | 全连通 | MILP-lite | LP |
| 南方新建 | 5-8 | 树形 | LP | NN+LP 混合 |

### 3.4 Shapley 技术组合分解 (待实现)

**主张**: 只知道最优方案不够 — 需要解释方案中每项技术的贡献。Shapley 值给出博弈论唯一分解。

### 3.5 ε-constraint vs 所有替代方案 (已有)

**主张**: 加权求和无法生成非凸 Pareto 前沿的凹陷区。NSGA-II 收敛无理论保证。ε-constraint 保证每个 ε_k 都是该约束下的全局最优。纯 LP 保证在 40K–250K 变量规模下确定性地 <20s 收敛。

---

## 4. 报告策略

### 4.1 叙事结构

```
§0 执行摘要 (1页独立可读)
§1 问题的重新表述: 这不是一个优化问题, 是三个
§2 方法论 (4页): 三层框架 + 能质系数 + 模块化后端
§3 三场景应用示范 (4页): 每场景=方法论的应用, 非单纯验证
§4 方法论贡献追溯 (1页): Shapley分解 + 灵活性的价格
§5 讨论与边界 (1页)
§6 结论 (半页)
```

### 4.2 8张核心图

| # | 图 | 承载的论点 |
|---|-----|----------|
| 1 | 三层分解的时空立方体 | "供热规划本质上是三个时间尺度的级联" |
| 2 | 成本-CO₂-能质 3D Pareto 投影 | "首次把能质匹配变成可计算目标" |
| 3 | 三场景×多后端的自适应矩阵 heatmap | "不同场景需要不同算法" |
| 4 | LP vs MILP 求解时间-scaling | "LP 在城市级规模是唯一可行选择" |
| 5 | 层级化分解 vs 全连通水力偏差分布 | "分解误差在可接受范围" |
| 6 | NN vs LP vs 混合推理时间 histogram | "NN 快但需要 LP 安全网" |
| 7 | Shapley 分解脱碳边际成本 waterfall | "脱碳的边际成本来自哪里" |
| 8 | 错误后端选择导致的效率损失 | "自动选择是正确的" |

### 4.3 方法论论证模板

报告中每个方法选择配一句驳斥:

| 选择 | 替代方案 | 一句驳斥 |
|------|---------|---------|
| 纯 LP + SOS2 | MILP | "14源×30节点 MILP 分支定界树不可控; SOS2 近似误差 << 参数不确定性" |
| ε-constraint | 加权求和 | "权重法无法生成非凸 Pareto 前沿凹陷区" |
| 三层分解 | 联合优化 | "时间尺度跨越 3 个数量级(年→时), 联合优化计算不可行" |
| 层级化网络 | 全连通环网 | "二级辐射网流向确定性消除二元变量; 子子树独立 LP 天然并行化" |
| NN+LP 双模 | 纯 LP 回退 | "TFT <15ms; Projection LP 保证可行性" |
| 1h MPC | 5min MPC | "锅炉爬坡 30min-2h; 建筑热惯性数小时; 5min 指令热源侧来不及响应" |

### 4.4 验证策略 (无需实测数据)

1. 质量守恒自洽: ΣQ_supply = ΣQ_demand + ΣQ_loss (误差 < 1e-6)
2. 行业直觉一致性: 低碳场景 → 热泵+储热占比增加; 高碳场景 → CHP+锅炉为主
3. 公开 literature benchmark: Aalborg 公开数据交叉对比
4. LP 数值稳定性: 全部 50 个 ε 值均收敛 (HiGHS 状态码=0)

---

## 5. 时间线 (W1–W9)

| 周 | 工作 | 产出 |
|----|------|------|
| W1 (now) | 确定报告叙事结构, 分配章节负责人 | 各章节 outline |
| W2–3 | 能质系数计算 + 生成三目标 Pareto 数据 | 图2 数据 |
| W3–4 | 多后端比较实验: 每个场景跑全部后端组合 | 图3–8 数据 |
| W4 | thermasim 时延建模 + config schema 校验 | 代码 |
| W5–6 | 报告正文撰写 (能源 §1–3, 数学 §2.2–2.4) | 初稿 |
| W5 | Docker 部署 + 规划仪表盘 | 代码 |
| W6–7 | 图表制作(专人) + Shapley 分析 | 全部图表 |
| W7–8 | 内部交叉评审 + 修改 + 格式统一 | 终稿 |
| W9 | 最终审校 + 提交格式转换 | 提交 |

---

## 6. 参考文献索引

### 商业软件

| 软件 | 调研文档 |
|------|---------|
| energyPRO, nPro, Termis, Balmorel, EnergyPLAN, TRNSYS, INDIGO | [ref/survey/commercial-software-survey.md](../../ref/survey/commercial-software-survey.md) |
| 北洋热能 (Tensok, Dr.AiBox) | [ref/survey/peiyang-thermal-energy.md](../../ref/survey/peiyang-thermal-energy.md) |

### 北洋课题组论文

| 内容 | 位置 |
|------|------|
| 39篇论文清单 + 方法论演进 + 关键启示 | [ref/survey/peiyang-papers.md](../../ref/survey/peiyang-papers.md) |

### 需重点阅读的文献

1. **Wang Y. et al. (2017).** Hydraulic performance optimization of meshed district heating network with multiple heat sources. *Energy*, 126, 603–621. (79引, 奠基作)
2. **Zheng X. et al. (2020).** Performance analysis of three iteration-free numerical methods for fast and accurate simulation of thermal dynamics in district heating pipeline. *Applied Thermal Engineering*, 178. (0.003s 计算时间)
3. **Wang Y. et al. (2020).** Thermo-hydraulic coupled analysis of meshed district heating networks based on improved breadth first search method. *Energy*, 205, 117950. (时延 210 min)
4. **Zheng X. et al. (2024).** Digital twin modeling for district heating network based on hydraulic resistance identification and heat load prediction. *Energy*, 288. (44引, APSO 水力辨识)
5. **Zheng X. et al. (2026).** Load Forecasting and Optimization of District Heating System Based on GAN Data Augmentation and LSTM–Prophet. *Energies*, 19(11). (38% 成本降)
6. **Wang Y. et al. (2026).** Data-driven optimization of multi-Source District heating systems based on load forecasting and coordinated control. *Applied Thermal Engineering*, 290. (气耗降 5.41%)
7. **Mohajerin Esfahani, P. & Kuhn, D. (2018).** Data-driven distributionally robust optimization using the Wasserstein metric: performance guarantees and tractable reformulations. *Mathematical Programming*, 171, 115–166. (1500+引, DRO 理论基础)
8. **Lin Q. et al. (2026).** Multi-objective dispatching optimization of district heating systems based on thermal energy quality coefficients. *Energy*, 349. (ε-constraint+TOPSIS, 烟效率+9.22%, 成本-3.27%, CO₂-26.75%) ⚠️ **直接竞争**
9. **Zhao J. et al. (2026).** A model predictive control method for system-wide optimization of district heating systems. *Energy*. (天津大学同期, 系统级 MPC)
10. **Boghetti R. et al. (2026).** Graph neural network-based surrogate modeling for fast and scalable simulations of meshed district heating networks. *Energy and AI*, 24. (GNN 代理模型, 85× 加速, 165 换热站, 6 内环) ⚠️ **GNN 方向已验证可行**
11. **Kök A. et al. (2026).** Beyond perfect foresight: Sequential investment optimization for district heating capacity expansion. *Energy Conversion and Management*, 357. (SDDP 多阶段随机优化, VSS=27% 风险中性, 39% 尾部风险; Stockholm 2025-2050) ⚠️ **投资规划方法论前沿**
12. **Tijani O.E. et al. (2026).** Dynamic real-time optimisation of district heating networks with online time-series training and machine learning forecasts. *Energy*, 348. (DRTO vs offline planning, online ML retraining; 欠预测精度下 DRTO 明显优于规划)
13. **Li S. et al. (2025).** Physics-Guided Graph Neural Operators for Real-Time, Safe Control of District Heating Networks. *SGEE 2025*. (PGGNO + 安全滤波 MPC, 850 节点, 预测误差降 25-40%)
14. **Langner F. et al. (2026).** Distributed model predictive control for district heating networks considering building and network flexibility. *Energy*, 350. (ADMM DMPC, 隐私保护, 计算时间降 15-74%)
15. **Hachez J. et al. (2026).** Climate-driven load shifts and the optimal design of district heating and cooling systems. *Applied Energy*, 410. (SDDP + SSPs 气候情景, 到 2100 年需求从供暖转向供冷)
16. **Chen X. et al. (2025).** Downscaling deconstruction, hybrid semi-mechanism state estimation and cascaded dynamic equivalent modelling of complex district heating networks. *Energy*, 322. (Tarjan 聚类降尺度 + 混合半机理状态估计, 中国北方实网验证)
17. **Ye S. et al. (2026).** Integrated Source-Network-Load Modeling and Optimization for District Heating Systems: Recent Advances and Future Directions. *International Journal of Energy Research*, 2026. (综述: MILP/PSO/NSGA-II 对比, 源网荷术语) ⚠️ **直接使用比赛术语的综述**
18. **Lin W.-T. et al. (2026).** Decentralized federated learning for coordinated dispatch of integrated energy and district heating systems. *Engineering Applications of Artificial Intelligence*, 165. (联邦学习 + 同态加密, 吉林案例)
19. **Lottis D. et al. (2025).** Performance assessment of nonconvex MINLP formulations for district heating model predictive control. *Energy*, 335. (非凸 MINLP vs 简化 LP, 简化版数秒出解适合实时应用)

### 关键竞赛文档

| 文档 | 位置 |
|------|------|
| 比赛方案 (完整) | [ref/topic/CP-202611比赛方案.md](../../ref/topic/CP-202611中国建筑科学研究院有限公司-面向供热格局变革的城镇供热源荷匹配与规划寻优模型构建比赛方案.md) |

---

## 8. 2024–2026 方法论前沿与竞争态势 (新增)

**检索日期**: 2026-07-10
**来源**: Scopus, 3 次检索共 528 条, 人工筛选 19 篇高度相关

### 8.1 五大方法论趋势

#### 趋势 1: GNN 替代物理仿真 — 2026 年最热方向

两篇独立论文验证了 GNN 用于供热管网的可行性:
- **Boghetti et al. (2026)**: GNN 代理模型, 环流重构 + 凝聚图表示克服 GNN 局部感受野限制, 85× 加速, 97% 工况匹配物理求解器
- **Li et al. (2025)**: PGGNO + 可微物理残差 + 安全滤波 MPC, 850 节点, 预测误差降 25-40%

**对 ThermaNexus**: 这证实 GNN 代理模型不是空想。你们可以引用 Boghetti 的工作论证 GNN 加速 MPC 的可行性。

#### 趋势 2: SDDP 投资规划 — 从确定性到多阶段随机

两篇独立论文使用 SDDP 解决供热投资规划中的不确定性:
- **Kök et al. (2026)**: VSS=27% 风险中性 → 39% 尾部风险。核心发现: 确定规划系统性低投"无悔"技术, 低估棕色地带的灵活价值
- **Hachez et al. (2026)**: 到 2100 年, 需求从供暖转向供冷。SDDP + SSPs 气候情景

**对 ThermaNexus**: SDDP 是投资 LP 的直接升级路径。但 SDDP 的实现复杂度高(需要 Benders 分解 + 多阶段情景树)。在初赛报告中声明"当前版本使用确定性 LP + Wasserstein DRO 框架, 未来可升级为 SDDP"即可。

#### 趋势 3: 能质系数多目标 — 同期竞争

- **Lin Q. et al. (2026)**, 天津大学, Energy: **与你们完全同频**。ε-constraint+TOPSIS, 烟效率+9.22%。天津教育园区案例
- **Ye S. et al. (2026)** 的综述使用了"源-网-荷"概念(与比赛术语一致)

**对 ThermaNexus**: ⚠️ 能质系数方向有直接竞争者。你们的区分点:
1. 你们的 ε-constraint 是**三目标**（成本-CO₂-能质），Lin 只做了两目标
2. 你们的应用是**投资规划**（选技术组合），Lin 是**运行调度**（给定设备的出力分配）
3. 你们可以引用 Lin 的工作作为"能质系数方向的先行验证"，然后论证投资规划中能质系数的增量价值

#### 趋势 4: 分布式/去中心化控制

- **Langner et al. (2026)**: ADMM DMPC, 额外成本 <1.5%, 计算时间降 15-74%
- **Lin W.-T. et al. (2026)**: 联邦学习 + 同态加密, 吉林案例

**对 ThermaNexus**: 分布式控制是你们层级化网络分解的天然延伸 — 子子树独立 LP 就是 DMPC 的一种形式。在报-告中可以论证"层级化分解 = 隐式的空间域分布式优化"。

#### 趋势 5: 在线学习 + 动态重优化

- **Tijani et al. (2026)**: DRTO vs 离线规划。预测精度差时 DRTO 明显更优。Pareto 分析: 长视界 → 热舒适, 短视界 → 成本效率
- **Lottis et al. (2025)**: 非凸 MINLP 全问题 vs 简化 LP 偏问题。简化版数秒出解 → 适合实时应用

**对 ThermaNexus**: Tijani 的工作证实了你们 NN 在线推理路线的价值。Lottis 的工作证实了"LP 简化版 = 实时可行"是学术界共识。

### 8.2 竞争风险矩阵

| 风险 | 严重度 | 可能性 | 缓解 |
|------|--------|--------|------|
| 能质系数被 Lin 抢先 | 中 | 已发生 | 区分: 三目标 vs 两目标, 投资 vs 调度 |
| GNN 被 Boghetti 抢先 | 低 | 已发生 | 引用验证, 不在初赛代码中实现 |
| SDDP 被 Kök 抢先 | 中 | — | 声明"框架支持 SDDP 升级", 初赛用 DRO |
| 其他参赛队引用 Lin/Ye | 高 | 高 | 你们也要引用, 并注明"我们拓展到投资规划" |

### 8.3 初赛场上的可能对手方法论

基于文献趋势推断, 初赛中可能出现的其他队方法:

| 方法 | 出现概率 | 代表文献 | 你们应如何区分 |
|------|---------|---------|--------------|
| NSGA-II 多目标 | 80% | Ye S. 综述推荐 | 论证"NSGA-II 无法保证收敛到全局 Pareto 前沿" |
| LSTM/CNN 负荷预测 | 90% | 大量文献 | 论证"纯数据驱动忽略物理因果 → 外推失效" |
| MILP + GAMS | 40% | energyPRO 范式 | 论证"城市规模 MILP 计算不可控" |
| 能质系数 + ε-constraint | 20% | Lin Q. 2026 | 区分: 投资规划 vs 运行调度, 三目标 vs 两目标 |
| GNN 代理模型 | 5% | Boghetti 2026 | 引用验证 + 声明你们有框架支持 |
| SDDP | <5% | Kök 2026 | 声明框架可升级, 当前用 DRO |

### 8.4 你们在文献地图中的位置

```
                    [运行调度]              [投资规划]
                   Lin Q. 2026 ◄────────► ThermaNexus
                   能质系数                  能质系数+Shapley
                       
physics-informed ── Li S. 2025 ──────────► Chen X. 2025
                    PGGNO                     HSM+级联等效

data-driven ────── Boghetti 2026 ────────► Tijani 2026
                    GNN代理模型               DRTO+online ML

stochastic ─────── Kök 2026 ─────────────► Hachez 2026
                    SDDP投资                  SDDP+气候
```

**你们的唯一性**: 没有人同时在**投资规划**的层用**能质系数多目标**做**模块化多后端自适应**。这三个特征的组合在文献中未见。

---

## 9. 关键论文深度分析（全文阅读后补充）

**阅读日期**: 2026-07-10
**已读全文**: Lin Q. (能质系数), Kök (SDDP投资), Boghetti (GNN代理), Langner (DMPC)

### 9.1 Lin Q. — 能质系数多目标调度 (Energy 349, 2026)

**作者**: Lin Quanyi, Yue Lu, Ma Yuge, Wang Ran, Lu Shilei（天津大学，非王雅然组）
**资助**: NSFC 52408124, CPSF 2024M762362, 天津市自然科学基金

**能质系数定义**（可直接复用的公式）:

| 能源类型 | 能质系数公式 | 案例值 |
|---------|------------|--------|
| 电力 | ε_e = 1 | 1.0 |
| 热负荷 | ε_h = 1 - T_a/(T_sup-T_re)·ln(T_sup/T_re) | 0.12 (45°/35°C) |
| 热泵 | ε_EHP = 1/COP = 1 - T_low/T_high | 0.34 (冬季) |
| 太阳能 | ε_SHS = ε_h·η_SHS | ≈ 0.07 |
| 生物质CHP | ε_CHP = 1 - T_a,s/(T_comb-T_a,s)·ln(T_comb/T_a,s) | 0.62 |
| 工业余热 | ε_WH = ε_h·η_WH | ≈ 0.11 |

**系统烟效率**:
```
η_ex = Σ(E_out,i · ε_out,i) / Σ(E_in,i · ε_in,i)
```

**凸化技巧**: 对分数目标函数 max F₁ = numerator/denominator，引入 y = 1/denominator → F₁ = numerator·y，加约束 y·denominator = 1。转为 MILP (Gurobi 求解)。

**梯级"供-储-用"约束**:
> 高品位热源不得降解供应低温负荷，除非整体烟效率不降。判断条件：
> If (Q_high − d_high > 0) AND (η_ex,high→low > η_ex,high→storage) → 允许降解供应

**三方案对比**:

| 方案 | 目标 | 总成本 (€/d) | 能效 (%) | 烟效率 (%) |
|------|------|------------|---------|-----------|
| S1 纯经济 | min F₂ | 27,644 | 86.44 | 65.00 |
| S2 经济+能效 | min(F₂,F₃) | 29,115 | 88.56 | 68.44 |
| S3 经济+烟效率 | min(F₂,F₁) | 28,162 | 84.65 | 74.75 |

S3 vs S2: 烟效率 +9.22%, 成本 -3.27%, CO₂ -26.75%

**系统配置**: 教育园区, PV 6000 kWe, SWHS 4000 m², 生物质CHP 3853 kWe, 热泵 581 kWe, EES 88 MWh, LHTES 12+6 MWh

**对 ThermaNexus 可用之处**:
1. 能质系数公式可直接复用并引用（§2.1 的 Eq. 4, 9, 12b, 13b）
2. 工业余热"零烟损失利用"的论证（η_ex,WH=1）→ 报告中论证余热优先调度
3. 凸化技巧适用于投资 LP 的能质效率目标函数
4. **区分点**: 他们只做两目标运行调度，你们做三目标投资规划；他们的系统容量是给定的（前期工作已优化），你们内生求解容量

### 9.2 Kök — SDDP 投资规划 (Energy Conversion and Management 357, 2026)

**作者**: Kök A., Hachez J., Kranzl L., Kumar S., Dalgren J.（TU Wien + 隆德大学）
**案例**: Stockholm, 800,000 居民, 2025–2050, 7902 GWh 基础热需求

**SDDP 结构**:
- 6 个模型年 (2025,30,35,40,45,50)，每年 = 投资阶段 + 运行阶段
- Policy Graph: 64 节点, 1458 条情景路径
- 运行层用 4 个典型代表周 (168h/周)
- 双不确定性: 温度路径（Stage 3 揭示, 50/50）+ Markov 能源价格（3 态，每期更新）

**延期分辨率**: 投资决策 vs 不确定性揭示的时间线:
```
Stage 1 (2025 invest) → 不知道温度路径，不知道价格
Stage 2 (2025 operate) → 价格揭示 (H/M/L)
Stage 3 (2030 invest) → 温度路径揭示 (HT/LT)
Stage 4+ → 价格 Markov 演化，投资可适应
```

**Vintage tracking**: 区分存量退役 (E_j,k 外生) 和新增容量 (x_vintage 内生)。λ_j,v,t 指示器确保容量在其技术寿命内可用。

**核心发现**:
1. "无悔"技术：Data Center HP (672 MW, 两路径同)，Wastewater HP (200 MW by 2030, 窄不确定性带)
2. "有条件"技术：Seawater HP (HT: 807 MW, LT: 874 MW, LT下宽不确定性带 469–874 MW 显示对电价敏感)
3. "仅在特定情景"技术：Biomass CHP (HT: 804 MW median, LT: 0 median 但上分位数有非零 → 期权价值)

**VSS 分解**:
- 总 VSS = 2.8 billion € (27.2%)
- HT 路径下 VSS = 4.8 billion € (37%)，原因是确定规划造成 330 MW 容量缺口
- LT 路径下 VSS = 0.5 billion € (7%)
- CVaR₀.₉₅ VSS = 5.6 billion € (39.4%)
- VSS 曲线在 β=0.6 处出现"膝点" → 中等风险厌恶就捕获大部分随机优化价值

**实施细节**: Julia + SDDP.jl + Gurobi, 24 核, 60–80 min 求解, 2000 迭代 + 1000 MC 仿真

**对 ThermaNexus 可用之处**:
1. 投资阶段 × 运行阶段交替结构 = 你们三层分解的理论支撑（学术文献有先例）
2. "无悔→有条件→仅特定情景"三级技术分类 = 你们 Shapley 分解的叙事框架
3. VSS 概念可用: 比较"确定性 LP(vs 完全预见)"与"考虑不确定性的 LP"(事后 Monte Carlo)
4. Vintage tracking 公式（Eq. 2–7, Appendix A.3 残值）可直接引用
5. 代表周聚合方法（4 周 × 168h）论证典型日聚类在投资规划中的合理性
6. **区分点**: SDDP 复杂度高，你们初赛用确定性 LP + 事后 DRO 论证，声明"框架支持升级至 SDDP"

### 9.3 Boghetti — GNN 代理模型 (Energy and AI 24, 2026)

**作者**: Boghetti R., Odobez J.-M., Kämpf J.H.（Idiap Research Institute + EPFL, 瑞士）
**案例**: Verbier, 瑞士, 165 换热站, 6 内环/线, 全操作包络

**核心方法创新**:

1. **环流重构**:
   - 传统: 求解每根管段的质量流量（含大量冗余变量）
   - 本文: m_dot = B_l^T · m_tilde_l，仅求解内环流量
   - 质量守恒自动满足（Kirchhoff 第一定律自动消去）

2. **凝聚二分图**:
   - 节点: 管段节点 (N_p) + 环节点 (N_c)
   - 边: 仅管段-环关系（无管段-管段连接）
   - 结果: 任意两根同环管段仅 2-hop 距离 → 浅层 GNN 即可捕获全局水力耦合

3. **两阶段 GNN 预测-校正**:
   - 第一阶段: 初始估计环流量
   - 第二阶段: 基于上一阶段的残差做校正
   - 模拟 Newton-Raphson 的迭代结构，但固定为恰好两次推理

4. **混合框架**: GNN 水力(可微) + 物理 Lagrangian 热力(GPU 并行)

**关键数据**:
- 85× 加速 (2187 hyd steps/s vs 25 hyd steps/s 物理求解器)
- 97% 测试工况压力残差 <100 Pa
- 合成数据覆盖全操作包络 → 插值可靠
- 真实监测数据: 热力预测精度与高保真仿真相当

**对 ThermaNexus 可用之处**:
1. 验证 GNN + 物理约束可行，引用论证"GNN 是可行的 MPC 推理加速方案"
2. 凝聚图方法 = 你们层级化网络分解的图论近亲
3. 混合框架（learned hyd + physics thermal）= NN + Projection LP 双重架构的论文支撑
4. 85× 加速数据可作为你们 GNN 加速目标的参考基准
5. **注意**: 他们假设固定拓扑 + 全操作包络内插值 → 不适用于拓扑变化的投资规划场景。你们的 GNN 用途是 MPC 层（固定容量下的运行），不涉及拓扑变化

### 9.4 Langner — 分布式 MPC (Energy 350, 2026)

**作者**: Langner F., Matthes J., Hagenmeyer V.（KIT, 德国）
**案例**: AROMA 基准热网, 5 集群 × 60 栋建筑, 7262 m 管道, 1 热泵

**ADMM DMPC 架构**:
- 每栋建筑: 局部 MPC 求解自己的供热计划（包含建筑热惯性）
- DHN 运营商: 协调各建筑的供热量，确保管网水力可行
- 仅交换: 计划供热量 + 协调信号（拉格朗日乘子）
- 不交换: 室内温度、占空状态、建筑参数

**建模细节**:
- 建筑: 1R1C 等效热参数模型（与你们的 1R1C DemandSource 直接对应）
- 管网: 稳态水力 + 瞬态热力（管段一维对流-热损方程, Eq. 5）
- MPC 视界: 24h, 1h 步长（与你们的 MPC 窗口一致）

**关键结果**:
- 额外成本 <1.5%（vs 集中式 MPC）
- 计算时间降 15–74%
- 热舒适无显著损失
- 9 个一周场景验证（变电价 × 变天气）

**对 ThermaNexus 可用之处**:
1. ADMM DMPC = 你们"子子树独立 LP"的数学形式化
2. <1.5% 额外成本 = 层级化分解误差的定量证据
3. 1R1C 建筑模型 + 管网输运时延 = 你们 thermasim 的建模参照
4. 分布式 = 隐私保护 + 可扩展 → 方法论优势论证
5. **区分点**: 他们没有投资规划层，控制对象是固定管网上的运行调度

---

## 10. 四篇论文的综合启示

### 10.1 你们在文献地图中的精确定位（修正版）

```
                        [运行调度]                [投资规划]
                       Lin Q. 2026 ◄────────── ThermaNexus
                       能质系数(两目标)          能质系数(三目标)+Shapley
                       固定容量调度               内生容量+多后端
                           
    physics-informed ── Langner 2026 ────────── Chen X. 2025
                        1R1C+DMPC+ADMM           Tarjan聚类+HSM级联
    
    data-driven ────── Boghetti 2026 ────────── Tijani 2026
                        GNN代理(85×加速)          DRTO+online ML
    
    stochastic ─────── Kök 2026 ─────────────── Hachez 2026
                        SDDP投资(VSS=27-39%)      SDDP+气候(到2100)
```

### 10.2 可直接引用的"论文支撑"（更新版）

| 你的方法 | 被哪篇论文验证 | 引用方式 |
|---------|-------------|---------|
| 能质系数作为优化目标 | Lin Q. 2026 | "Lin建立了能质系数的数学框架，本文将其从两目标调度拓展到三目标投资规划" |
| LP+NN 双模推理 | Boghetti 2026 | "85×加速的GNN-物理混合框架验证了learned+physics双模可行性" |
| 层级化网络分解 | Langner 2026 | "ADMM DMPC额外成本<1.5%，证明分布式分解在物理上可行" |
| 三层投资-运行-MPC分解 | Kök 2026 + Tijani 2026 | "Kök的SDDP投资-运行交替+Tijani的Planning→DRTO→MPC四层决策" |
| LP简化的合理性 | **Lottis 2025** | "非凸MINLP全公式vs简化LP: FPF冬季仅多省2€/MWh但计算时间长数百倍" |
| NN+LP双模是未来方向 | **Lottis 2025 §6** | "未来应探索ML+优化混合方法——本文的NN+Projection LP正是这一方向" |
| LP的确定性收敛优势 | **Lottis 2025 §5** | "FPF解法时间从1秒到2小时不可预测; PPF(LP)数秒内确定出解" |
| DRTO在线学习优势 | **Tijani 2026** | "DRTO在低预测精度下明显优于离线规划——递归重优化是核心" |

### 9.5 Tijani — DRTO 在线学习 (Energy 348, 2026)

**作者**: Tijani O.E., Untrau A., Reneaume J.-M., Viot H., Serra S.（法国 Pau 大学）
**案例**: 法国 Pau, 三代 DHN, 10 用户（8 种建筑类型）, 两分支

**核心方法**:
- 四层决策层级：Planning → Scheduling → **DRTO** → MPC → PID
- 本文做 Layer 3 DRTO（动态实时优化）vs 离线动态规划
- 四类 ML 预测模型并行对比（FNN, CNN, LSTM, XGBoost）
- 在线训练、验证、预测嵌入每个优化周期
- 12h DRTO 视界，每小时重优化 + 在线 ML 重训

**关键发现**:
- XGBoost 预测精度最高（超过所有神经网络模型）
- DRTO 在能源生成、输配、总运行成本上一致优于离线规划
- **关键**: 高预测精度下，离线规划的热舒适更好；低预测精度下，DRTO 明显更优 → 递归重优化 + 扰动更新是其核心优势
- Pareto 分析：长视界 → 热舒适，短视界 → 成本效率 + 计算效率

**对 ThermaNexus 可用之处**:
1. DRTO 的在线 ML 重训练 = 你们 NN MPC 在线推理的理论支撑
2. 四层决策层级框架可用于论证你们三层分解在决策理论中的位置
3. XGBoost 预测最优 → 你们的负荷预测可以考虑 XGBoost 作为 baseline 之一
4. **区分点**: 他们聚焦三代 DHN 输配段，不涉及投资规划

### 9.6 Lottis — MINLP MPC 性能评估 (Energy 335, 2025)

**作者**: Lottis D., Cadenbach A., Härtel P.（Fraunhofer IEE, 德国）
**案例**: Kassel District LAB, 4GDH, 锅炉 200 kW + 热泵 110 kW + 太阳能 150 m² + 储热 18 m³

**核心方法**:
- 两种 MINLP 公式：Full Problem (FPF，质量流量+温度+机组启停全决策) vs Partial Problem (PPF，固定温度)
- Pyomo + Gurobi 12，非凸 MINLP 用 spatial branching
- 48h 预测/控制视界，1h 步长（与你们一致）
- 对比基准：规则控制（RBC）
- **创新**: 用高保真瞬态热-水力仿真（MATLAB/Simscape, 秒级步长）验证优化结果

**关键发现**:
- 优化 > RBC: 成本节省 1–10 €/MWh
- **FPF vs PPF**: FPF 冬季额外节省 2 €/MWh，但计算时间从 PPF 的秒级膨胀到 FPF 的 2h（尚未收敛）
- PPF 5/5 时段数秒出解，FPF 仅 1/5 在 2h 内收敛
- **核心结论**: "the partial problem formulation, despite its simplified fixed-temperature approach, consistently delivers high-quality solutions in seconds, making it well-suited for real-time applications"
- Gurobi 非凸 MINLP 解法计算时间高度不可预测（1s–2h+）

**对 ThermaNexus 可用之处**:
1. **直接验证你们的 LP 设计**: "简化 LP 数秒出解 = 适合实时 MPC" ← 这就是 Lottis 的核心结论
2. FPF→PPF 的性能降幅很小（仅冬季有差别）→ 论证"物理模型简化（固定温度）在 LP 中误差可接受"
3. 高保真仿真验证方法论 → 你们可用此论证 thermasim 简化模型的验证策略
4. "未来应探索 ML+优化混合方法" ← 你们的 NN+LP 双模正是他们建议的方向
5. Gurobi 非凸 MINLP 计算时间不可预测 → 论证"LP 的确定性收敛优于 MINLP 的随机性"

### 9.7 Zhao — 系统级 MPC (Energy 348, 2026)

**作者**: Zhao J., Hu R., Li Y., Liu D.（天津大学，非王雅然组）
**案例**: 天津典型 DHS, 29 换热站

**核心方法**:
- BO-Attention-LSTM 预测（Bayesian 优化超参调优）
- PSO 滚动优化（多目标加权：室温偏差 + 电耗 + 热耗）
- 温度时延辨识算法
- TRNSYS 仿真验证
- 控制变量：热源出水温度 + 一次网循环泵流量 + 29 个换热站阀门开度

**关键结果**:
- 节电 3.68%，节热 5.76%（vs baseline 控制策略）
- 29 个换热站 × 多设备协调

**对 ThermaNexus 可用之处**:
1. 他们用 PSO → 你们用 LP。报告中可以论证"PSO 的随机性 vs LP 的确定性收敛"
2. TRNSYS 仿真 → 你们可以引用论证"TRNSYS 仅用于离线验证，不是优化引擎"
3. 时延辨识算法 → 参考 thermasim 的时延建模
4. **区分点**: 他们控制层聚焦，无投资规划；预测+优化两阶段分离（非可微优化层）
5. 参考文献 [20] 是 Y. Wang et al. 物理引导 LSTM — 引用王雅然组的负荷预测工作

### 9.8 其他论文速读

**Chen X. (2025, Energy 322)** — 降尺度级联等效:
- Tarjan 算法图分解 → 凝聚簇 → 混合半机理状态估计 → 级联动态等效
- 中国北方实网验证
- 与你们层级化网络分解的图论基础一致，可作为方法论支撑引用

**Hachez J. (2026, Applied Energy 410)** — SDDP + 气候:
- Kök 的合作者。SDDP + SSPs 气候情景到 2100 年
- 供暖需求 → 供冷需求的历史性转变（热损 -57%, 冷需 +291% by 2100）
- 比利时案例。核心结论：电气化 DHC + 季节储热 = 温带气候下的鲁棒方案

**Lin W.-T. (2026, EAAI 165)** — 联邦学习:
- 雾计算多智能体 + 去中心化 FL + 同态加密
- 吉林案例验证
- 与 ADMM DMPC 互补的分布式优化视角

---

### 10.3 论文中可直接复用的数学公式

1. **能质系数** (Lin Eq. 4, 9, 12b, 13b) → 你们 §2.2
2. **系统烟效率** (Lin Eq. 16) → 你们 §2.2
3. **Vintage tracking** (Kök Eq. 2–7) → 你们 §2.3（投资 LP 容量转移约束）
4. **环流约束** (Boghetti Eq. 4, 9) → 你们 §2.4（层级化网络分解的数学表述）
5. **ADMM 分解** (Langner §2.3) → 你们 §2.5（子子树独立 LP 的数学基础）
6. **VSS 定义** (Kök Eq. 20–21) → 你们 §4.2（LP vs 随机 LP 的比较指标）
7. **残值公式** (Kök Appendix A.3) → 你们投资 LP 的末期容量估值
