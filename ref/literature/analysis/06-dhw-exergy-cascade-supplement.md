# 补充文献检索：中国 DHW 独立性 + 供温调节 + 温度级联

**检索日期**: 2026-06-15
**检索范围**: Scopus（英文）+ 超星发现（中文）
**目的**: 验证 ThermaNexus 关于中国集中供热系统设计的三个关键假设，为㶲级联约束设计提供文献基础

---

## 关键结论

### 1. 生活热水（DHW）与集中供热的关系

**中国集中供热管网绝大多数仅供暖、不供生活热水。** DHW 由分散式热源独立提供（北方：63% 电热水器，21% 太阳能；南方：77% 燃气热水器）。

| # | 文献 | 关键发现 |
|---|------|---------|
| 1 | Zhang L. et al. (2016) — "Technical, economic and environmental investigation of using district heating to prepare domestic hot water in Chinese multi-storey buildings." *Energy*, 116, 281–292. DOI: 10.1016/j.energy.2016.09.019 （17 引） | "the vast majority of DH systems are SH only and do not provide DHW"——最直接的文献证据。提出 flat station 作为 DHW 接入 DH 网的改造方案 |
| 2 | Yang X. et al. (2016) — "Evaluations of different domestic hot water preparing methods with ultra-low-temperature district heating." *Energy*, 109, 248–259. DOI: 10.1016/j.energy.2016.04.109 （74 引） | 超低温 DH（供温 ≤46°C）下五种 DHW 制备方案的对比。内置电加热器的 substation 能耗最低 |
| 3 | Su C. et al. (2018) — "Heating solutions for residential buildings in China: Current status and future outlook." *Energy Conversion and Management*, 177, 493–510. DOI: 10.1016/j.enconman.2018.10.005 （171 引） | 中国住宅采暖方式综述：北方太阳能/电热水器，南方燃气热水器。煤基 DH 主导北方城市 |
| 4 | 王宏伟 等 (2007) — "集中供热单户式共用系统热水供应的工况分析." *沈阳建筑大学学报（自然科学版）*, (6), 986–989 | 中国最早提出将 DHW 纳入集中供热一次管网的方案——属于学术探索而非工程常态 |
| 5 | 余勋 (2024) — "空气源热泵辅助太阳能集中生活热水系统分析." *安徽建筑*, 31(3), 81–82 | DHW 由太阳能+热泵独立供应，不接入集中供暖管网 |

**对 ThermaNexus 的影响**: 默认不包含 DHW 负荷。`DemandSource` 保留 `include_dhw: bool = False` 开关，由场景配置决定。

### 2. 供温调节——中国集中供热的"质调节"策略

中国 DH 热力站标准采用基于室外温度的**前馈供温预测**（feed-forward supply temperature prediction）。这是质调节的核心实现，但缺乏闭环室温反馈。

| # | 文献 | 关键发现 |
|---|------|---------|
| 6 | Li Z. et al. (2023) — "Novel effective room temperature-based predictive feedback control method for large-scale district heating substation." *Applied Thermal Engineering*, 218. DOI: 10.1016/j.applthermaleng.2022.119241 （20 引） | **明确描述了中国 DH 热力站的标准控制策略**："Conventional DH substations in China use a feed-forward adjustment method that predicts the water supply temperature based on the outdoor temperature."新方法将室温波动从 ±1.1°C 降至 ±0.3°C，节能 6.1% |
| 7 | Bai Y. et al. (2020) — "A temperature control strategy to achieve low-temperature district heating in North China." *Int. J. Sustainable Energy Planning and Management*, 25, 3–12. DOI: 10.5278/ijsepm.3392 （4 引） | 基于室外温度的数据驱动供温控制——时均供温降低 >4°C。提出北方热力站向 LTDH 的改造指南 |
| 8 | Liu G. et al. (2023) — "Dynamic integrated control for Chinese district heating system to balance the heat supply and heat demand." *Sustainable Cities and Society*, 88. DOI: 10.1016/j.scs.2022.104286 （34 引） | 五种供暖模式 + 四种修正因子。12.75–31.08% 节热，5.23–24.62% 节电 |
| 9 | 梁艳辉 (2025) — "热力站二级管网质-量调节策略及系统设计应用." *制冷与空调（四川）*, 39(2), 268–273 | 基于热平衡方程 + 室外温度反馈的供温调节模型，引入系数修正相对负荷 |
| 10 | 赵耀华 等 (2024) — "低温回水热电联产供热技术和运行特性研究综述." *电力科技与环保*, 40(6), 572–581 | 清华大学团队综述——中国 CHP 供热三种调节方式（质调节/量调节/分阶段变流量质调节） |
| 11 | 温青梅 等 (2023) — "城镇集中供热一次管网动态调节延时分析." *区域供热*, (1), 74–77 | 一次网供温调节的时滞效应——MPC 优于静态质调节的关键论据 |
| 12 | 周璇 等 (2018) — "多建筑类型集中供热系统的节能优化策略." *华南理工大学学报（自然科学版）*, 46(4), 75–84 | 分时、分区、分温（三分离）控制——按需供热的工程实现 |

**对 ThermaNexus 的影响**: 供温曲线 T_supply(t) = f(T_out(t)) 有充分的工程实践支撑。Li Z. (2023) 明确指出静态前馈是现有标准——我们的 MPC 方案可论证为对此标准的改进。

### 3. 温度级联——梯级利用的工程与理论基础

"温度对口，梯级利用"是吴仲华院士总能系统理论的核心原则，在集中供热领域已有成熟的工程实现。

| # | 文献 | 关键发现 |
|---|------|---------|
| 13 | Volkova A. et al. (2020) — "Energy cascade connection of a low-temperature district heating network to the return line of a high-temperature district heating network." *Energy*, 198. DOI: 10.1016/j.energy.2020.117304 （61 引） | LTDH 接入 HTDH 回水管的级联方案——HTDH 回水 40–50°C 升温至 65°C 供 LTDH。比较混合分流 vs 三管连接 |
| 14 | Kofinger M. et al. (2017) — "Reduction of return temperatures in urban district heating systems by the implementation of energy-cascades." *Energy Procedia*, 116, 438–451. DOI: 10.1016/j.egypro.2017.05.091 （33 引） | 高温用户（散热器）的回水供给低温用户（地板供暖+DHW）。回水温度降低 >10K，输送能力提升 16% |
| 15 | Imran M. et al. (2017) — "The feasibility analysis for the concept of low temperature district heating network with cascade utilization of heat between networks." *Energy Procedia*, 116, 4–12. DOI: 10.1016/j.egypro.2017.05.050 （16 引） | 热泵将 ~45°C 回水升温至 60°C 供 LTDH。住宅 IRR 14–17%，逐时年仿真 |
| 16 | 邢晋 等 (2021) — "烟气余热能量的梯级增效机制在集中供热系统的技术研究." *电力学报*, 36(4), 349–354 | 引用"温度对口，梯级利用"作为理论原则——这是吴仲华总能系统理论在 DH 中的表述 |
| 17 | 李松秒 等 (2020) — "运行参数不同热用户系统级联方案及性能研究." *煤气与热力*, 40(10), 14–19 | 散热器与地面辐射用户共存时的级联方案——一次网和二次网的供温分配。**直接支撑 exergy_constraints 的工程场景** |
| 18 | 夏雨 等 (2018) — "降低回水温度的串级换热技术应用分析." *区域供热*, (5), 89–92 | 串级换热实现梯级供热——高温段散热器，低温段地板辐射 |
| 19 | 裴俊强 (2024) — "基于吸收式换热机组的新型供热系统研究." *区域供热*, (3), 72–82 | 太原热力集团实际工程——热网侧吸收式换热 + 热源侧梯级加热的双侧梯级利用 |
| 20 | 李岩 等 (2017) — "湿冷机组乏汽余热利用的新型热电联产系统集成优化." *中国电机工程学报*, 37(19), 5688–5695 | 多热源梯级加热热网水——高品位负责高温段，低品位负责低温预热段 |

**对 ThermaNexus 的影响**: 温度级联在工程中已有成熟先例（欧洲三级 cascade、中国串级换热）。我们的 exergy_constraints 不应是"三带刚性分配"，而是基于供温曲线的逐时可行性——21 篇文献中没有任何一篇提供天气依赖的动态品位边界的 LP 约束公式。**这可能是我们独有的贡献**。

### 4. 中国 DH 运行参数（实测数据）

| # | 文献 | 关键发现 |
|---|------|---------|
| 21 | Zhang Y. et al. (2020) — "Field tests on the operational energy consumption of Chinese district heating systems and evaluation of typical associated problems." *Energy and Buildings*, 224. DOI: 10.1016/j.enbuild.2020.110269 （57 引） | **38 个中国 DH 系统实测**：平均热耗 98.6 kWh/m²，节能建筑中过热 23%，管道热损 5–10% |
| 22 | 韩宝成 等 (2025) — "大型集中供热管网热延迟热衰减特性研究." *区域供热*, (1), 93–106 | 西安交大+西安市热力集团：一次网热损失约 5% |
| 23 | Yuan M. et al. (2024) — "Renewable energy and waste heat recovery in district heating systems in China: A systematic review." *Energy*, 294. DOI: 10.1016/j.energy.2024.130788 （88 引） | DH 渗透率 ~88% 北方城市，但 ~90% 仍依赖化石燃料 |
| 24 | 展浩 等 (2025) — "分时电价下供热管网储能优化与实证分析." *储能科学与技术*, 14(7), 2689–2697 | 哈工大最新——一次管网本身作为分布式储热单元，"质-量双调节"算法 |

### 5. 管网水力与运行优化

| # | 文献 | 关键发现 |
|---|------|---------|
| 25 | 周守军 等 (2012) — "城市集中供热系统一次网运行优化及算法." *北京工业大学学报*, 38(4), 628–635 | 供温+流量双变量非线性规划——可作为分段线性化对比基准 |
| 26 | Fang H. et al. (2013, 2015) — "Industrial waste heat utilization for low temperature district heating." *Energy Policy* (240 引); *Energy* (169 引) | 赤峰案例：390,000 GJ 余热回收，35,000 t CO₂ 减排。低温 DH 极大提升余热回收率 |
| 27 | Gong M. & Werner S. (2015) — "Exergy analysis of network temperature levels in Swedish and Danish district heating systems." *Renewable Energy*, 84, 106–113 （65 引） | 近三分之二的㶲输入在分配链中损失。当前供温可大幅降低——已收录于 01-filter.md #22 |

---

## 对㶲级联架构设计的综合影响

### 已验证的假设
- 一次网两管制（单供温，单回温） ✅
- 天气补偿供温曲线（质调节） ✅
- 中国 DH 标准不供生活热水 ✅

### 新的设计输入
1. 供温曲线的下限无 60°C DHW 门槛——过渡季供温可降得更低，中品位热泵运行窗口比预期更大
2. "温度对口，梯级利用"有明确的理论源头（吴仲华总能系统）和工程先例（串级换热、吸收式换热机组）——㶲约束在报告中有充分的文献支撑
3. 天气依赖的逐时供温可行性约束（T_source_max ≥ T_supply(t)）在现有文献中无先例——可能是独有的 LP 约束形式

### 需要新增到文献库的核心论文（建议 RIS 导出）
- Zhang L. (2016) — DHW 独立性
- Li Z. (2023) — 中国 DH 标准质调节策略描述
- Volkova A. (2020) — 温度级联 DH 核心论文
- Zhang Y. (2020) — 中国 DH 实测参数
- 李松秒 (2020) — 散热器+地暖级联方案

### 需要注意的文献局限
- 温度级联（energy cascade）文献几乎全是欧洲的——Scopus 上无中国案例。串级换热的中文文献支撑了这一缺口
- Li Z. (2023) 明确指出"Conventional DH substations use feed-forward supply temperature prediction"——这是我们 MPC 方案的对比基线
- 无可论文献提供"天气依赖的供温可行性"作为 LP 硬约束——这可能是 ThermaNexus 的独有贡献
