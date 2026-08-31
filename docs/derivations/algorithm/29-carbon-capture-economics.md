# 29 — 碳捕集边际减排成本曲线与盈亏平衡碳价

> 与推导体系的关系：本推导从 ε-约束法（推导 02）生成的 Pareto 前沿出发，构造边际减排成本（MAC）曲线；以 G1（碳捕集热力学）的再生热三分量和热回收率为物理输入，建立碳捕集全生命期平准化成本模型；求解使 NPV = 0 的盈亏平衡碳价。本推导是唯一输出具体碳价数值的推导——直接面向 CABR 的政策评估需求。

## 1 问题陈述

G1 已从第一性原理证明：MEA 燃烧后碳捕集的再生热负荷可通过集中供热（DH）回水温度 ~50°C 实现有效热回收，净寄生热为 0.37 MWh/tCO₂。物理可行性成立后，经济问题是核心：碳捕集在什么碳价水平下具备正净现值？

本节需回答三个子问题：

（a）从 ε-约束 Pareto 前沿构造边际减排成本曲线——每额外减排一吨 CO₂ 的系统边际成本是多少？曲线形状如何反映减排技术的分段经济性？

（b）建立碳捕集全生命期平准化成本模型——投资、再生热、运维各占几何？热回收对成本的削减幅度有多大？

（c）求解盈亏平衡碳价 $P_{\mathrm{carbon}}^{\mathrm{BE}}$——在当前中国碳市场 ~70–80 CNY/tCO₂ 的水平下，差距有多大？交叉点预计出现在何时？

## 2 从 ε-约束构造边际减排成本曲线

### 2.1 构造方法

ε-约束法（推导 02）求解：

$$x^*(\varepsilon_k) = \arg\min_{x \in X} \; f_1(x) \quad \text{s.t.} \quad f_2(x) \leq \varepsilon_k, \quad k = 1, \ldots, K$$

其中 $f_1$ 为年化总成本（万元/年），$f_2$ 为年碳排放（tCO₂/年），$\varepsilon_k$ 为第 $k$ 个排放上限。Pareto 前沿点记为：

$$P_k = \bigl(C_k,\; E_k\bigr) = \bigl(f_1(x^*(\varepsilon_k)),\; f_2(x^*(\varepsilon_k))\bigr)$$

将 $K$ 个点按排放升序排列（$E_1 < E_2 < \cdots < E_K$），成本随之非递减。

### 2.2 边际减排成本定义

在 Pareto 前沿上，从点 $k-1$ 移动到点 $k$ 的边际减排成本为：

$$\boxed{\mathrm{MAC}_k = \frac{C_k - C_{k-1}}{E_{k-1} - E_k} \quad [\text{CNY/tCO}_2]} \tag{1}$$

分子为成本增量（CNY/年），分母为减排量（tCO₂/年）。$\mathrm{MAC}_k$ 的物理含义：在排放已降至 $E_{k-1}$ 的基础上，再减排 $(E_{k-1} - E_k)$ 吨所需的单位成本。

### 2.3 MAC 与排放约束影子价格的关系

ε-约束 LP 的排放约束（约束工厂 C5，`add_emission_cap`）的对偶变量 $\pi_k$ 即为排放的影子价格：

$$\pi_k = \frac{\partial C_k}{\partial \varepsilon_k} \quad [\text{CNY/tCO}_2]$$

在 LP 最优解处，$\mathrm{MAC}_k \approx \pi_k$——边际减排成本等于排放约束的影子价格。两者的微小差异来自 $\varepsilon_k$ 的离散步长：MAC 是差分近似，$\pi_k$ 是导数。当 $K$ 足够大（$\varepsilon$ 步长足够细），$\mathrm{MAC}_k \to \pi_k$。

这一等价性赋予 MAC 曲线直接的碳市场含义：若碳价为 $P_{\mathrm{carbon}}$，则排放约束的影子价格 $\pi_k \leq P_{\mathrm{carbon}}$ 时，进一步减排的成本低于买碳配额——系统应优先自主减排而非购买配额。

### 2.4 典型 MAC 曲线形态

对北京规模的集中供热系统（|I| = 8–14 个热源，|Z| = 4–6 个分区），MAC 曲线呈现典型的三段结构：

| 减排区间 | 累计减排比例 | MAC 范围 (CNY/tCO₂) | 主导技术 |
|----------|:------------:|:-------------------:|----------|
| 第一段 | 0–10% | < 50 | 燃料切换：煤 $\to$ 气，锅炉效率提升 |
| 第二段 | 10–30% | 100–300 | 热泵部署 + CHP 效率优化 + 储热调度 |
| 第三段 | > 30% | > 500 | 碳捕集 + 深度电气化 + 绿氢掺混 |

MAC 的非线性增长反映了减排的物理层级：低成本方案（燃料切换）耗尽后，中等成本方案（热泵、储热）接续；超过约 30% 减排后，碳捕集成为唯一可进一步削减排放的技术，边际成本跳升。这一结构是"先易后难"减排逻辑的数学表达。

### 2.5 MAC 曲线的政策用途

1. **碳价对标**：在 MAC 曲线上水平划线 $y = P_{\mathrm{carbon}}$，交点左侧的所有减排量"经济上应由碳市场驱动"（自主减排成本 < 买碳成本），交点右侧的减排量"应由政策强制驱动"（自主减排成本 > 买碳成本）。
2. **碳捕集触发点识别**：MAC 曲线第三段的起点（~30% 减排）标记了碳捕集成为经济最优选项的阈值——若政策要求减排超过此阈值，LP 求解器将自动选择碳捕集装置。
3. **碳价路径规划**：若碳价从当前 ~75 CNY 上升至 ~250 CNY（§5），MAC 曲线第三段将落入"经济自主减排区"——碳捕集从"被迫"变为"有利可图"。

## 3 碳捕集平准化成本模型

### 3.1 全生命期成本分解

碳捕集的平准化成本（levelized cost of CO₂ captured, LCOC）由三个分量组成：

$$\boxed{C_{\mathrm{CC}} = C_{\mathrm{capex}}^{\mathrm{annual}} + C_{\mathrm{heat}} + C_{\mathrm{O\&M}} \quad [\text{CNY/tCO}_2]} \tag{2}$$

### 3.2 年化投资成本

$$C_{\mathrm{capex}}^{\mathrm{annual}} = \frac{\mathrm{CRF} \cdot \mathrm{CAPEX}}{\eta_{\mathrm{capture}} \cdot \mathrm{CF} \cdot 8760} \tag{3}$$

其中：

- $\mathrm{CAPEX} \approx 500\text{–}800$ CNY/(tCO₂/yr)——MEA 燃烧后捕集装置的单位投资（含吸收塔、解吸塔、换热器、压缩机组，不含管道输送）。取中值 650 CNY/(tCO₂/yr)。
- $\mathrm{CRF} = r / (1 - (1+r)^{-L})$——资本回收系数。$r = 5\%$（社会折现率），$L = 20$ 年（装置寿命），$\mathrm{CRF} = 0.0802$。
- $\mathrm{CF} \approx 0.5$——容量因子（供热季运行，非供热季停运；若全年运行则 CF ≈ 0.85–0.90）。
- $\eta_{\mathrm{capture}} = 0.9$——设计捕集率（90% 为 MEA 标准值；推导 G1 §4 假设 2 指出 $\eta_{\mathrm{capture}}$ 在 50–100% 范围内对热回收率影响 < 5%）。

代入：

$$C_{\mathrm{capex}}^{\mathrm{annual}} = \frac{0.0802 \times 650}{0.9 \times 0.5 \times 8760} \cdot 10^3 \approx 100\ \text{CNY/tCO}_2 \tag{4}$$

（注意单位换算：CAPEX 单位为 CNY/(tCO₂/yr)，分母 $(0.9 \times 0.5 \times 8760)$ 的单位为 h/yr，除后得 CNY/(tCO₂·h) → 乘以运行小时数后回到 CNY/tCO₂；此处 $10^3$ 为 CNY/kCNY 换算。）

CAPEX 取 500–800 的区间对应 $C_{\mathrm{capex}}^{\mathrm{annual}} \approx 80\text{–}130$ CNY/tCO₂。

### 3.3 再生热成本

碳捕集再生热的成本取决于两个因素：净再生热负荷（考虑了热回收后的实际热消耗）和热价。

从 G1（§2.3）：MEA 再生热三分量合计 $Q_{\mathrm{des}} + Q_{\mathrm{sens}} + Q_{\mathrm{vap}} = 1.82 + 0.84 + 1.5 = 4.16$ GJ/tCO₂（无任何热回收的毛值）。贫富液交叉换热器将溶剂回路内的显热回收至溶剂预热，使进入再沸器的净热负荷降至 $Q_{\mathrm{regen}} \approx 3.8$ GJ/tCO₂（G1 §2.2）。再沸器排出的贫液余热（~55°C）和蒸汽冷凝液（~100°C）经 DH 热回收网络注入集中供热管网，Beiron et al.（2023）的过程模拟给出面向 DH 的热回收率 $\eta_{\mathrm{recovery}} = 0.64\text{–}0.67$（G1 §2.3）。

取 $\eta_{\mathrm{recovery}} = 0.65$，则 DH 回收热量为 $Q_{\mathrm{recovered}} = 3.8 \times 0.65 \approx 2.5$ GJ/tCO₂，净寄生热 $Q_{\mathrm{parasitic}} = 3.8 \times 0.35 \approx 1.33$ GJ/tCO₂ = 0.37 MWh/tCO₂（G1 式 7）。

在经济学核算中，有两个等价视角：

**视角 A（净成本法）**：碳捕集从 CHP 抽取的净不可回收热量 $Q_{\mathrm{parasitic}} = 1.33$ GJ/tCO₂ 按热价计为成本：

$$C_{\mathrm{heat}} = Q_{\mathrm{parasitic}} \cdot p_{\mathrm{heat}} \tag{5a}$$

**视角 B（毛成本减热回收收益法）**：碳捕集消耗的再沸器总热量 $Q_{\mathrm{regen}} = 3.8$ GJ/tCO₂ 计为成本，DH 回收热量 $Q_{\mathrm{recovered}} \approx 2.5$ GJ/tCO₂ 按热价计为收益（抵免）：

$$C_{\mathrm{heat}} = Q_{\mathrm{regen}} \cdot p_{\mathrm{heat}} - Q_{\mathrm{recovered}} \cdot p_{\mathrm{heat}}^{\mathrm{credit}} \tag{5b}$$

当 $p_{\mathrm{heat}} = p_{\mathrm{heat}}^{\mathrm{credit}}$ 时，两视角等价：$(3.8 - 2.5) \cdot p_{\mathrm{heat}} = 1.33 \cdot p_{\mathrm{heat}}$。

热价 $p_{\mathrm{heat}}$ 的取值取决于热的来源和机会成本：

| 热源 | $p_{\mathrm{heat}}$ (CNY/GJ) | 依据 |
|------|:---------------------------:|------|
| CHP 废热（供热季） | 20–40 | 热电联产供热边际成本——燃料成本扣除发电收益后的分摊 |
| 燃气锅炉 | 80–100 | 天然气 ~300 CNY/MWh ÷ 锅炉效率 0.9 = 333 CNY/MWh_th ≈ 93 CNY/GJ |
| 电网购电 + 热泵 | 50–80 | COP = 3 时，电价 ~0.6 CNY/kWh → 热价 ~56 CNY/GJ |

CHP 废热是碳捕集再生热的最低成本来源——烟气源自 CHP，碳捕集装置与 CHP 物理毗邻，再生热的能量品位恰与 CHP 供热参数匹配（G1 §2.4）。取 $p_{\mathrm{heat}} = 30$ CNY/GJ（CHP 供热季边际热价）作为基准：

$$C_{\mathrm{heat}} = 1.33 \times 30 \approx 40\ \text{CNY/tCO}_2 \tag{6}$$

若热回收不可用（$\eta_{\mathrm{recovery}} = 0$，如非供热季运行且无 DH 管网），则：

$$C_{\mathrm{heat}}^{\text{no recovery}} = 3.8 \times 30 \approx 114\ \text{CNY/tCO}_2$$

热回收使热成本降低约 65%（从 114 降至 40 CNY/tCO₂）——热回收是碳捕集经济可行性的决定性因素。

### 3.4 运维成本

运维成本包括溶剂补充（MEA 氧化/热降解消耗 0.5–2.0 kg MEA/tCO₂，G1 §4 假设 3）、电力消耗（风机 + 泵 + 压缩机合计 0.15 MWh/tCO₂，G1 §2.5 式 8）、人工和维护：

$$C_{\mathrm{O\&M}} \approx 30\text{–}50\ \text{CNY/tCO}_2 \tag{7}$$

取中值 40 CNY/tCO₂。

### 3.5 汇总

| 成本分量 | 低值 | 中值 | 高值 | 单位 |
|----------|:----:|:----:|:----:|------|
| $C_{\mathrm{capex}}^{\mathrm{annual}}$ | 80 | 100 | 130 | CNY/tCO₂ |
| $C_{\mathrm{heat}}$（含热回收） | 30 | 40 | 55 | CNY/tCO₂ |
| $C_{\mathrm{O\&M}}$ | 30 | 40 | 50 | CNY/tCO₂ |
| **合计 $C_{\mathrm{CC}}$** | **140** | **180** | **235** | **CNY/tCO₂** |

中值估计约 180 CNY/tCO₂——此即碳捕集的平准化减排成本。

## 4 热回收三分量贡献的经济核算

### 4.1 三分量热经济学分解

G1（§2.2）将 MEA 再生热分解为三个物理分量，各分量在经济学中的回收属性不同：

| 分量 | 数值 (GJ/tCO₂) | 回收方式 | 回收率 | 经济归属 |
|------|:--------------:|----------|:------:|----------|
| $Q_{\mathrm{sens}}$ 溶剂显热 | 0.84 | 贫富液交叉换热器（内部回收，不进入 DH） | ~94%（$\Delta T_{\mathrm{approach}} = 5$ K） | 已隐含在 $Q_{\mathrm{regen}} = 3.8$ 中——从 4.16 降至 3.8 的差额 |
| $Q_{\mathrm{vap}}$ 汽化热 | 1.5 | 蒸汽冷凝液（~100°C）注入 DH 供水 | 80–90%（品位匹配度高） | 贡献 DH 回收热量的 ~60%——热回收收益的主体 |
| $Q_{\mathrm{des}}$ 脱附反应焓 | 1.82 | 不可回收（化学键能，热力学下限） | 0% | 构成碳捕集热成本的物理下限——任何技术改进无法消除 |

### 4.2 热回收的经济贡献

从式 (5b) 出发，DH 回收热量 $Q_{\mathrm{recovered}} \approx 2.5$ GJ/tCO₂ 产生的热收益为：

$$R_{\mathrm{heat}} = Q_{\mathrm{recovered}} \cdot p_{\mathrm{heat}}^{\mathrm{credit}} \approx 2.5 \times 30 = 75\ \text{CNY/tCO}_2 \tag{8}$$

此 75 CNY/tCO₂ 的热回收收益将碳捕集毛热成本从 $3.8 \times 30 = 114$ CNY/tCO₂ 削减至 $114 - 75 \approx 39$ CNY/tCO₂（与式 6 的净成本法结果一致）。

若无热回收（即碳捕集装置的余热全部排空），碳捕集平准化成本将升至 $100 + 114 + 40 \approx 254$ CNY/tCO₂——在任何可预见的碳价水平（含欧盟 EU-ETS 的 ~80 EUR ≈ 650 CNY）下均不具备经济性。**热回收是碳捕集经济可行的必要条件。**

### 4.3 先进溶剂的降耗潜力

G1（§4 假设 1）指出，新一代溶剂（AMP/PZ 共混物 CESAR-1、无水胺、相变溶剂）可将 $Q_{\mathrm{regen}}$ 从 3.8 降低 20–30% 至 2.7–3.0 GJ/tCO₂。在 3.0 GJ/tCO₂、$\eta_{\mathrm{recovery}} = 0.65$ 下：

$$Q_{\mathrm{parasitic}}^{\mathrm{adv}} = 3.0 \times 0.35 \approx 1.05\ \text{GJ/tCO}_2$$

$$C_{\mathrm{heat}}^{\mathrm{adv}} = 1.05 \times 30 \approx 32\ \text{CNY/tCO}_2$$

$$C_{\mathrm{CC}}^{\mathrm{adv}} \approx 100 + 32 + 40 = 172\ \text{CNY/tCO}_2$$

先进溶剂使平准化成本降低约 5–10%——非颠覆性但边际改善显著。若叠加 CAPEX 学习效应（累计装机每翻一倍，CAPEX 下降 ~10%），$C_{\mathrm{CC}}$ 可进一步降至 140–160 CNY/tCO₂。

## 5 盈亏平衡碳价

### 5.1 净现值条件

碳捕集装置的净现值（NPV）为：

$$\mathrm{NPV} = \sum_{t=1}^{L} \frac{P_{\mathrm{carbon}} \cdot Q_{\mathrm{captured},t} - C_{\mathrm{CC}} \cdot Q_{\mathrm{captured},t} - C_{\mathrm{transport},t}}{(1+r)^t} - \mathrm{CAPEX} \cdot Q_{\mathrm{cap}} \tag{9}$$

其中 $Q_{\mathrm{captured},t}$ 为第 $t$ 年的捕集量（tCO₂/yr），$Q_{\mathrm{cap}}$ 为装置容量（tCO₂/yr 设计值），$C_{\mathrm{transport},t}$ 为 CO₂ 运输和封存（或利用）费用。

**简化假设**：年捕集量恒定 $Q_{\mathrm{captured},t} = Q$（稳态运行），成本恒定，运输/封存费按每吨平摊。在此假设下：

$$\mathrm{NPV} = Q \cdot \frac{P_{\mathrm{carbon}} - C_{\mathrm{CC}} - C_{\mathrm{TS}}}{\mathrm{CRF}} - \mathrm{CAPEX} \cdot Q$$

令 $\mathrm{NPV} = 0$ 并解出 $P_{\mathrm{carbon}}$：

$$\boxed{P_{\mathrm{carbon}}^{\mathrm{BE}} = C_{\mathrm{CC}} + C_{\mathrm{TS}} + \mathrm{CRF} \cdot \frac{\mathrm{CAPEX}}{Q_{\mathrm{captured}} / Q_{\mathrm{cap}}}} \tag{10}$$

其中最后一项 $\mathrm{CRF} \cdot \frac{\mathrm{CAPEX}}{\eta_{\mathrm{capture}} \cdot \mathrm{CF} \cdot 8760} = C_{\mathrm{capex}}^{\mathrm{annual}}$（即式 3）。故盈亏平衡碳价的紧凑形式为：

$$\boxed{P_{\mathrm{carbon}}^{\mathrm{BE}} = C_{\mathrm{capex}}^{\mathrm{annual}} + C_{\mathrm{heat}} + C_{\mathrm{O\&M}} + C_{\mathrm{TS}}} \tag{11}$$

即平准化成本加上运输/封存费。此结果的直观含义：碳价必须覆盖碳捕集全生命期的每吨成本，装置才能盈亏平衡。

### 5.2 数值结果

| 场景 | $C_{\mathrm{capex}}^{\mathrm{annual}}$ | $C_{\mathrm{heat}}$ | $C_{\mathrm{O\&M}}$ | $C_{\mathrm{TS}}$ | $P_{\mathrm{carbon}}^{\mathrm{BE}}$ |
|------|:---:|:---:|:---:|:---:|:---:|
| 基准（CHP 废热 + 热回收） | 100 | 40 | 40 | 0 | **180** |
| 基准 + 运输封存（EOR/盐水层） | 100 | 40 | 40 | 50–100 | **230–280** |
| 无热回收（余热排空） | 100 | 114 | 40 | 0 | **254** |
| 先进溶剂 + 学习效应 | 80 | 32 | 35 | 0 | **147** |
| 保守（高 CAPEX + 燃气锅炉供热） | 130 | 110 | 50 | 100 | **390** |

基准场景的 $P_{\mathrm{carbon}}^{\mathrm{BE}} \approx 180$ CNY/tCO₂（无运输封存）至 230–280 CNY/tCO₂（含运输封存）。若 CO₂ 可就地利用（温室大棚 CO₂ 施肥、微藻养殖、矿物碳化建材），$C_{\mathrm{TS}}$ 可降至零甚至为负（利用收益抵消部分成本）。

### 5.3 与中国碳市场的对比

| 指标 | 当前值 | 单位 | 来源 |
|------|:------:|------|------|
| 中国全国碳市场均价（2025） | ~70–80 | CNY/tCO₂ | 上海环境能源交易所 |
| 中国试点碳市场高价（北京） | ~100–120 | CNY/tCO₂ | 北京绿色交易所 |
| EU-ETS 碳价（2025） | ~70–80 | EUR/tCO₂ ≈ 560–650 CNY | European Energy Exchange |
| 碳捕集盈亏平衡碳价 | ~180–280 | CNY/tCO₂ | 本推导式 (11) |

**当前差距**：中国碳价 ~75 CNY vs. 盈亏平衡 ~180 CNY——差距约 2.4×。碳捕集在当前中国碳价下不具备经济性。但三个趋势正在缩小差距：

1. **碳价上涨**：中国碳价年均增速 5–10%（从 2021 年的 ~45 CNY 升至 2025 年的 ~75 CNY，年均 +13%）。若维持 8%/yr 增速，2035 年碳价约 160 CNY，2040 年约 235 CNY。
2. **碳捕集成本下降**：MEA 捕集技术的学习率约 10%（累计装机每翻一倍，CAPEX 下降 10%）。全球碳捕集装机预计从 2025 年的 ~50 MtCO₂/yr 增长至 2035 年的 ~500 MtCO₂/yr（IEA NZE 情景）——约 3.3 次翻倍，CAPEX 可下降约 30%。
3. **利用收益显现**：CO₂ 利用技术（合成甲醇、微藻、温室施肥）逐步商业化，可提供 50–100 CNY/tCO₂ 的利用收益，等效降低 $P_{\mathrm{carbon}}^{\mathrm{BE}}$。

**交叉点预估**：综合碳价 8%/yr 增长和 CC 成本 3%/yr 下降，$P_{\mathrm{carbon}}$ 与 $P_{\mathrm{carbon}}^{\mathrm{BE}}$ 的交叉点预计出现在 2035–2040 年。若碳价增速加快（如中国碳市场纳入更多行业、配额收紧），或 CC 成本因大规模部署加速下降，交叉点可能提前至 2030–2035 年。

## 6 政策含义

### 6.1 碳捕集经济可行的触发条件

碳捕集从 NPV 为负转为 NPV 为正，需满足以下任一条件（或组合）：

**条件 A：碳价超过阈值。** $P_{\mathrm{carbon}} > P_{\mathrm{carbon}}^{\mathrm{BE}} \approx 180$ CNY/tCO₂（无运输封存）。这是最直接的触发条件——碳市场为减排提供足够高的经济激励。

**条件 B：热回收率突破。** 若 $\eta_{\mathrm{recovery}}$ 从 0.65 提升至 0.75（通过降低贫富液换热器 $\Delta T_{\mathrm{approach}}$ 从 10 K 至 5 K + 蒸汽冷凝液深度回收），则：

$$Q_{\mathrm{parasitic}} = 3.8 \times 0.25 = 0.95\ \text{GJ/tCO}_2$$

$$C_{\mathrm{heat}} = 0.95 \times 30 \approx 29\ \text{CNY/tCO}_2$$

$$P_{\mathrm{carbon}}^{\mathrm{BE}} \approx 100 + 29 + 40 = 169\ \text{CNY/tCO}_2$$

热回收率每提升 10 个百分点，$P_{\mathrm{carbon}}^{\mathrm{BE}}$ 降低约 15 CNY/tCO₂。

**条件 C：CAPEX 下降。** 若 CAPEX 降至 400 CNY/(tCO₂/yr)（学习效应——约 2.5 次装机翻倍）：

$$C_{\mathrm{capex}}^{\mathrm{annual}} = \frac{0.0802 \times 400}{0.9 \times 0.5 \times 8760} \cdot 10^3 \approx 60\ \text{CNY/tCO}_2$$

$$P_{\mathrm{carbon}}^{\mathrm{BE}} \approx 60 + 40 + 40 = 140\ \text{CNY/tCO}_2$$

**条件 D：CO₂ 利用收益。** 若捕集的 CO₂ 用于温室大棚施肥（增产 30–50%，CO₂ 价值 100–200 CNY/tCO₂）或微藻养殖（藻粉收益），利用收益可抵消 50–100 CNY/tCO₂ 的成本：

$$P_{\mathrm{carbon}}^{\mathrm{BE,utilization}} \approx 180 - 75 = 105\ \text{CNY/tCO}_2$$

此时碳捕集在现行碳价（~75 CNY）下仍不经济，但差距已从 2.4× 缩小至 1.4×。

### 6.2 对 CABR 的政策建议

1. **近中期（2025–2030）**：碳捕集不应作为主要减排手段——燃料切换（煤→气）、热泵部署、CHP 效率优化和储热调度（MAC 曲线第一、二段）的成本远低于碳捕集。碳捕集装置可预留场地和管路接口，但不宜立即投资。

2. **中期（2030–2035）**：若碳价突破 120 CNY/tCO₂，应启动示范性碳捕集装置（单台 CHP 机组，10–20 万吨 CO₂/yr 级），积累运行数据和热集成经验。示范装置本身 NPV 为负，但其学习价值（为后续规模化降低 CAPEX 和运行风险）构成实物期权价值。

3. **远期（2035–2040）**：碳价预计突破 180 CNY/tCO₂，碳捕集进入经济可行区。此时应规模化部署——在主要 CHP 机组上加装碳捕集装置，并配套 CO₂ 运输管网（若 CO₂ 不能就地利用）。

4. **热回收不可妥协**：无论碳价如何，碳捕集装置必须与 DH 系统深度热集成——$\eta_{\mathrm{recovery}} \geq 0.60$ 是碳捕集经济性的硬底线。无热回收的碳捕集在碳价 < 250 CNY 下永远不经济。

## 7 LP 接口

碳捕集经济学函数位于 `thermanexus/analysis/carbon_capture_economics.py`，作为 ε-约束 Pareto 分析的后处理模块。

```python
from dataclasses import dataclass
import numpy as np

@dataclass
class ParetoPoint:
    """Single point on the Pareto frontier from ε-constraint LP."""
    epsilon: float          # emission cap [tCO₂/yr]
    objective: float        # annualized total cost [CNY/yr]
    emission: float         # actual emission [tCO₂/yr]
    shadow_price: float     # dual of emission constraint [CNY/tCO₂]


@dataclass
class MACCurve:
    """Marginal abatement cost curve."""
    emission: np.ndarray      # emission levels [tCO₂/yr] (ascending)
    cost: np.ndarray          # total cost [CNY/yr]
    abated: np.ndarray        # cumulative abatement [tCO₂/yr]
    mac: np.ndarray           # marginal abatement cost [CNY/tCO₂]
    shadow_price: np.ndarray  # dual variable at each epsilon

    def carbon_price_intersection(self, carbon_price: float) -> float:
        """Return abatement quantity where MAC = carbon_price [tCO₂/yr].
        
        Linear interpolation between MAC curve points.
        Returns 0 if carbon_price < min(MAC); returns max abated if > max(MAC).
        """


def compute_mac_curve(
    pareto_results: list[ParetoPoint],
) -> MACCurve:
    """Compute marginal abatement cost curve from ε-constraint results.
    
    Sorts Pareto points by emission ascending, computes MAC via
    finite difference (Eq. 1), and returns structured MACCurve.
    
    Args:
        pareto_results: List of K ParetoPoint from ε-constraint solves.
    
    Returns:
        MACCurve with emission, cost, abated, mac, shadow_price arrays.
    
    Raises:
        ValueError: If pareto_results has fewer than 2 points.
    """


@dataclass
class CCBreakevenResult:
    """Breakeven carbon price analysis result."""
    breakeven_price: float           # P_carbon^BE [CNY/tCO₂]
    capex_annual: float              # annualized CAPEX [CNY/tCO₂]
    heat_cost: float                 # regeneration heat cost [CNY/tCO₂]
    o_and_m_cost: float              # O&M cost [CNY/tCO₂]
    transport_storage_cost: float    # transport + storage [CNY/tCO₂]
    npv_vs_carbon_price: np.ndarray  # NPV at sampled carbon prices
    carbon_price_range: np.ndarray   # sampled carbon prices [CNY/tCO₂]


def compute_cc_breakeven_carbon_price(
    regeneration_heat_GJ_per_tCO2: float = 1.33,
    heat_price_CNY_per_GJ: float = 30.0,
    capex_CNY_per_tCO2_yr: float = 650.0,
    capacity_factor: float = 0.5,
    capture_rate: float = 0.9,
    o_and_m_CNY_per_tCO2: float = 40.0,
    transport_storage_CNY_per_tCO2: float = 0.0,
    discount_rate: float = 0.05,
    lifetime_yr: int = 20,
    n_carbon_price_samples: int = 100,
) -> CCBreakevenResult:
    """Compute breakeven carbon price for CC deployment.
    
    Implements Eq. (11): P_BE = C_capex + C_heat + C_O&M + C_TS.
    Also computes NPV curve over a range of carbon prices for
    sensitivity visualization.
    
    Args:
        regeneration_heat_GJ_per_tCO2: Net parasitic heat after
            heat recovery (G1 §2.3). Default 1.33 = 3.8 × (1 − 0.65).
        heat_price_CNY_per_GJ: Marginal cost of heat supplied to
            regenerator. Use ~30 for CHP waste heat, ~90 for gas boiler.
        capex_CNY_per_tCO2_yr: Unit CAPEX. Default 650.
        capacity_factor: Fraction of year CC plant operates.
        capture_rate: Design CO₂ capture rate (0–1).
        o_and_m_CNY_per_tCO2: Fixed + variable O&M.
        transport_storage_CNY_per_tCO2: CO₂ transport + storage fee
            (0 if CO₂ utilized on-site).
        discount_rate: Social discount rate (default 5%).
        lifetime_yr: Plant economic lifetime (default 20).
        n_carbon_price_samples: Resolution of NPV curve.
    
    Returns:
        CCBreakevenResult with breakeven price and NPV curve data.
    """
```

## 8 参考文献

| 编号 | 文献 | 用途 |
|------|------|------|
| [1] | Beiron, J., Normann, F., & Johnsson, F. (2023). Carbon capture from combined heat and power plants — Impact on the supply and cost of electricity and district heating in cities. *International Journal of Greenhouse Gas Control*, 129, 103973. | CHP-碳捕集集成系统热回收率（$\eta_{\mathrm{recovery}} = 0.64\text{–}0.67$）——碳捕集热成本计算的核心输入 |
| [2] | Abu-Zahra, M. R. M., Schneiders, L. H. J., Niederer, J. P. M., Feron, P. H. M., & Versteeg, G. F. (2007). CO₂ capture from power plants. Part I. A parametric study of the technical performance based on monoethanolamine. *International Journal of Greenhouse Gas Control*, 1(1), 37–46. | 标准 MEA 过程再生热基准值和 CAPEX 参数敏感性 |
| [3] | IEAGHG (2018). *Cost of CO₂ Capture in the Industrial Sector*. Technical Report 2018/TR03. | 碳捕集电力寄生负荷和运维成本的工程分解 |
| [4] | Feron, P. H. M. (2010). Exploring the potential for improvement of the energy performance of coal fired power plants with post-combustion capture of carbon dioxide. *International Journal of Greenhouse Gas Control*, 4(2), 152–160. | MEA 再生热最小化路径——先进溶剂和工艺改进的降耗潜力 |
| [5] | Mavrotas, G. (2009). Effective implementation of the ε-constraint method in multi-objective mathematical programming problems. *Applied Mathematics and Computation*, 213(2), 455–465. | Augmented ε-constraint——保证 Pareto 最优性，排除弱 Pareto 点 |
| [6] | IEA (2023). *Net Zero Roadmap: A Global Pathway to Keep the 1.5 °C Goal in Reach*. IEA, Paris. | 全球碳捕集装机增长路径（NZE 情景）——学习效应估算依据 |
| [7] | 推导 G1——碳捕集再生热：化学吸收热力学与热回收 | MEA 再生热三分量分解、热回收率、净寄生热、DH 热集成温度兼容性 |
| [8] | 推导 02——ε-约束法非凸 Pareto 前沿可达性证明 | ε-约束法构造 Pareto 前沿的数学完备性 |

---

*本推导用于竞赛报告附录 A.29，支撑 §5.3（碳捕集装置经济学）和 §6.2（碳价政策情景）的量化结论。MAC 曲线和盈亏平衡碳价是向 CABR 展示 ThermaNexus 政策分析能力的最直接输出——从物理热力学（G1）经 LP 优化（02）到经济决策支持，构成完整的"物理$\to$优化$\to$政策"分析链。*
