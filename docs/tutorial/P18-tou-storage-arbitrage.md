# P18: TOU 电价与储热套利经济学 (TOU Pricing and Storage Arbitrage Economics)

> 推导来源：[推导 22](../derivations/algorithm/22-tou-storage-arbitrage.md) -- TOU 电价下储热套利最优条件与年化收益量化
> 目标受众：能源与数学学院队员
> 前置要求：P1 (LP 基础)、P2 (对偶理论与影子价格)、P5 (热源与储热)
> 关联模块：`contracts/scenario.py` (EconomicParams)、`thermanexus/optimization/objectives.py` (电力成本项)、`thermanexus/optimization/constraints/_storage.py` (C3 储热动力学)、`thermanexus/optimization/constraints/_electric_balance.py` (C11 电平衡)、`thermanexus/optimization/constraints/_seasonal_storage.py` (C13 跨周期储热)
> 预估阅读时间：45 分钟

---

## 1. TOU 电价机制与中国实际

### 1.1 分时电价的基本结构

中国一般工商业用电实行分时电价 (Time-of-Use, TOU)，将一天划分为峰 (peak)、平 (flat)、谷 (valley) 三个时段，部分省份增设尖峰 (super-peak) 时段。典型的三段式 TOU 结构如下：

| 时段 | 时间范围 | 时长 (h) | 电价 (CNY/kWh) |
|------|----------|----------|-----------------|
| 谷 (valley) | 23:00--07:00 | 8 | 0.30--0.40 |
| 平 (flat) | 07:00--09:00, 12:00--17:00, 21:00--23:00 | 9 | 0.60--0.70 |
| 峰 (peak) | 09:00--12:00, 17:00--21:00 | 7 | 0.90--1.20 |

峰谷电价比 (peak-to-valley ratio) 约 **3:1 至 4:1**，这是储热套利经济可行性的核心驱动力。以北京市一般工商业 TOU 为参考：谷段 0.32 CNY/kWh，平段 0.68 CNY/kWh，峰段 0.98 CNY/kWh，峰谷比约 3.06:1。

### 1.2 项目中的电价建模

在 ThermaNexus 场景配置中，电价由 `EconomicParams` (定义于 `contracts/scenario.py`) 的两个字段控制：

- `electricity_price_CNY_per_MWh` (float)：统一电价，当全时段电价相同时使用
- `electricity_price_profile` (list[float] | None)：逐时电价数组 [CNY/MWh]，长度等于模拟时段数 |T|。**当此字段非 None 时，覆盖统一电价**，LP 在每个时间步看到不同的购电成本

在 LP 内部，此数组被注入为 Pyomo 参数 `m.electricity_price[t]`，目标函数逐项累加：

$$\min \sum_{t \in \mathcal{T}} p_t \cdot P_t^{\text{grid}} \cdot \Delta t + \text{燃料成本} + \text{碳成本} + \text{资本摊销}$$

其中 $P_t^{\text{grid}}$ 为从电网购电功率 [MW]，$p_t$ = `electricity_price[t]` [CNY/MWh]。正是这个 $p_t$ 的时变性，使储热套利成为可能。

### 1.3 TOU 电价的政策趋势

国家发展改革委自 2021 年起持续推进分时电价机制完善，要求各地科学划分峰谷时段、合理拉大峰谷价差。部分省份 (如山东、广东) 已试点峰谷比 5:1 以上的尖峰电价。这一政策趋势直接增强储热套利的经济性 -- 详见第 4.4 节灵敏度分析。

---

## 2. 储热套利的基本逻辑

### 2.1 热泵产热的有效成本

热泵消耗电力产出热量。给定电价 $p_t$ [CNY/MWh] 和热泵性能系数 $\eta_t^{\text{COP}}$ (COP)，每 MWh 热量的有效电力成本为：

$$c_t^{\text{heat}} = \frac{p_t}{\eta_t^{\text{COP}}} \quad \text{[CNY/MWh}_{\text{thermal}}\text{]}$$

COP 依赖于室外温度 $T_{\text{amb},t}$ -- 温度越低，COP 越低 (详见 P4 热泵 Lorenz-Carnot 模型)。这意味着冬季夜间 (谷电价时段) 产热效率最差 -- COP 与电价呈负相关，这增强了而非削弱了套利动机 (见第 3.4 节)。

代入典型值：

- 谷时段：$p_{\text{valley}} = 320$ CNY/MWh，夜间 $T_{\text{amb}} = -5$ deg C，COP = 2.8，产热成本 = 320/2.8 = **114 CNY/MWh_thermal**
- 峰时段：$p_{\text{peak}} = 980$ CNY/MWh，日间 $T_{\text{amb}} = 2$ deg C，COP = 3.2，产热成本 = 980/3.2 = **306 CNY/MWh_thermal**

峰谷产热成本差约 192 CNY/MWh_thermal，乘以年供热量即为无储热时因"被迫在峰电价时运行热泵"而多付的额外成本。

### 2.2 储热解耦产热时刻与用热时刻

无储热时，热泵必须在热负荷出现的时刻运行 -- 包括峰电价时段。设逐时热负荷为 $Q_t$ [MW]，无储热的总电力成本为：

$$C_{\text{no storage}} = \sum_{t \in \mathcal{T}} p_t \cdot \frac{Q_t}{\eta_t^{\text{COP}}} \cdot \Delta t \tag{1}$$

有储热时，热泵出力 $P_t^{\text{HP}}$ 与热负荷 $Q_t$ **解耦**。储热在谷电价时段充电 (热泵超额产热，多余热量存入储热装置)，在峰电价时段放电 (释热替代热泵运行)。充放电受 SOC (State of Charge) 递推方程约束 (推导 D1，C3 约束工厂)：

$$\text{SOC}[t+1] = \text{SOC}[t] \cdot (1 - \sigma \cdot \Delta t) + \frac{\eta_{\text{chg}} \cdot P_t^{\text{chg}} - P_t^{\text{dis}} / \eta_{\text{dis}}}{E_{\max} - E_{\min}} \cdot \Delta t \tag{2}$$

其中 $\sigma$ 为自放热率 [h$^{-1}$]，$\eta_{\text{chg}}$ 和 $\eta_{\text{dis}}$ 分别为充/放热端效率，往返效率 (RTE) 定义为：

$$\eta_{\text{RTE}} = \eta_{\text{chg}} \cdot \eta_{\text{sto}} \cdot \eta_{\text{dis}} \tag{3}$$

$\eta_{\text{sto}}$ 为储存效率 (($1 - \sigma \cdot \tau$)，$\tau$ 为储存时长)。

### 2.3 套利是 LP 的涌现行为

关键认识：**储热套利不需编码任何"套利规则"**。以下三个条件同时满足时，LP 自动产生谷充峰放行为：

1. **C3 储热动力学约束**：允许热量在时间上平移
2. **时变电价 $p_t$**：谷时段购电便宜，峰时段购电昂贵
3. **成本最小化目标**：LP 自然选择最便宜的购电时刻运行热泵

这是涌现行为 (emergent behavior)，非显式启发式规则。LP 在全程时序上对"何时充电、何时放电、充放多少"做全局最优决策，自动计入 COP 随温度变化、储热 RTE 损失、以及负荷形态的跨日相关性。

验证方式：若将 `electricity_price_profile` 设为常数 (无峰谷价差)，LP 将不使用储热做时间套利 -- 储热仅用于削峰填谷和 CHP 负载均衡。这证明套利行为确实由电价时序信号驱动，非硬编码逻辑。

---

## 3. 套利最优条件

### 3.1 两时段简化模型

推导 22 通过两时段模型导出套利盈利的充要条件。考虑时段 0 (谷，电价 $p_0$，COP = $\eta_0$) 和时段 1 (峰，电价 $p_1$，COP = $\eta_1$)，$p_1 > p_0$。忽略自放热 ($\sigma \cdot \Delta t \ll 1$，两时段间隔短)。

无储热时，全部负荷由对应时刻的热泵满足：

$$C_{\text{no}} = \frac{p_0 \cdot Q_0}{\eta_0} + \frac{p_1 \cdot Q_1}{\eta_1} \tag{4}$$

有储热时，时段 0 热泵额外产热 $Q_{\text{store}}$ [MWh] 充电 (有效充热量 $Q_{\text{store}} / \eta_{\text{chg}}$ 由热泵提供)，时段 1 释热 $Q_{\text{store}} \cdot \eta_{\text{dis}}$ [MWh] 替代部分峰电热泵出力：

$$C_{\text{with}} = \frac{p_0 \cdot (Q_0 + Q_{\text{store}} / \eta_{\text{chg}})}{\eta_0} + \frac{p_1 \cdot (Q_1 - Q_{\text{store}} \cdot \eta_{\text{dis}})}{\eta_1} \tag{5}$$

套利净节省为两者的差：

$$\Delta C = C_{\text{no}} - C_{\text{with}} = Q_{\text{store}} \cdot \left(\frac{p_1 \cdot \eta_{\text{dis}}}{\eta_1} - \frac{p_0}{\eta_0 \cdot \eta_{\text{chg}}}\right) \tag{6}$$

### 3.2 套利盈利的充要条件

$\Delta C > 0$ 等价于：

$$\boxed{\frac{p_1}{p_0} > \frac{\eta_1}{\eta_0 \cdot \eta_{\text{chg}} \cdot \eta_{\text{dis}}} = \frac{\eta_1}{\eta_0 \cdot \eta_{\text{RTE}}^{\text{充放}}}} \tag{7}$$

其中 $\eta_{\text{RTE}}^{\text{充放}} = \eta_{\text{chg}} \cdot \eta_{\text{dis}}$ 为不计自放热的充放往返效率。对于多时段长间隔，用完整 RTE $\eta_{\text{RTE}}$ 代入。

代入 TTES 常压水箱典型参数 (详见 P5 第 8 节)：

- 充放 RTE $\eta_{\text{RTE}}^{\text{充放}} = \eta_{\text{chg}} \cdot \eta_{\text{dis}} \approx 0.90 \times 0.90 = 0.81$
- 含自放热的完整 RTE (日调节，$\tau \approx 12$ h) $\eta_{\text{RTE}} \approx 0.88$
- 谷时 COP (夜间 $T_{\text{amb}} \approx -5$ deg C) $\eta_0 \approx 2.8$
- 峰时 COP (日间 $T_{\text{amb}} \approx 2$ deg C) $\eta_1 \approx 3.2$

$$\frac{p_1}{p_0} > \frac{3.2}{2.8 \times 0.85} \approx 1.34$$

实际中国 C&I TOU 峰谷比 $\approx 3.0$，远超门槛 1.34 -- **套利强烈盈利**。

### 3.3 简化判据：RTE 门槛

若忽略 COP 的昼夜差异 (取日平均 COP $\bar{\eta}$，$\eta_1 / \eta_0 \approx 1$)，式 (7) 退化为仅依赖 RTE 的充分条件：

$$\frac{p_1}{p_0} > \frac{1}{\eta_{\text{RTE}}} \tag{8}$$

- TTES ($\eta_{\text{RTE}} = 0.88$)：所需峰谷比 $> 1.14$，远低于中国实际 3.0
- PTES 跨季节 ($\eta_{\text{RTE}} = 0.68$)：所需峰谷比 $> 1.47$，仍低于 3.0
- 即使 RTE 降至 0.60：所需峰谷比 $> 1.67$，仍满足

**结论**：在中国现行 TOU 电价下，所有常见储热技术的 RTE 均满足套利盈利的峰谷比门槛。套利的约束不在 RTE，而在储热容量与功率的边际递减 (见第 4 节)。

### 3.4 COP 昼夜差异的方向性

夜间 COP 低于日间 ($T_{\text{amb}}$ 更低)，即 $\eta_0 < \eta_1$，故 COP 比 $\eta_1 / \eta_0 > 1$。这意味着 COP 差异**抬高**套利门槛 -- 夜间谷电产热的效率惩罚使每单位有效释热量需要更多谷电投入。

但此效应存在反向缓解：峰电价时段 (如北方冬季 18:00--23:00) 往往也是气温下降的时段，峰时 COP 并不一定高于谷时 COP。对于水源热泵 (蒸发侧温度取自 10--15 deg C 恒温地下水)，COP 昼夜差异极小，式 (8) 的简化判据精确适用。

### 3.5 对偶视角：SOC 约束的影子价格

套利行为在 LP 对偶空间中表现为储热 SOC 约束影子价格的时序变化 (详见 P2 对偶理论)：

- **谷电时段 (充热)**：SOC 上限约束 (SOC[t] <= 1) 的影子价格为正 -- 再多一点储热容量就能多存一点廉价谷电热量，边际价值高
- **峰电时段 (放热)**：SOC 下限约束 (SOC[t] >= 0) 的影子价格为正 -- 储热已放空，再多一点储热容量就能多替代一点昂贵的峰电热泵出力

换句话说，**SOC 约束的影子价格在充/放电时段间的差，量化了储热容量的边际套利价值**。在投资 LP 中，这个影子价格梯度直接驱动储热容量决策 -- 当影子价格差超过储热 CAPEX 的年化边际成本时，LP 会扩大储热容量。这是 KKT 条件在储热套利问题上的具体体现。

---

## 4. 储热容量与功率的权衡

### 4.1 容量决定"搬多少"，功率决定"搬多快"

储热装置有两个独立的投资维度：

- **能量容量 $E_{\max}$** [MWh]：决定储热装置可存储的总热量，即时间平移的"量"
- **充放功率 $P_{\max}^{\text{chg}}, P_{\max}^{\text{dis}}$** [MW]：决定充放热速率，即时间平移的"速度"。功率通过 C-rate = $P_{\max} / E_{\max}$ [h$^{-1}$] 与容量的相对关系来约束

在投资 LP 中，这两者都是决策变量 ($x_{\text{new}}^{\text{cap}}$ 和 $P_{\max}$，或等效地 $E_{\max}$ + C-rate)，各自乘以其单位投资成本进入目标函数：

$$\text{储能投资年化成本} = E_{\max} \cdot c_{\text{kWh}} \cdot \text{CRF} + P_{\max} \cdot c_{\text{kW}} \cdot \text{CRF}$$

其中 $c_{\text{kWh}}$ [CNY/kWh] 为储热容量单价，$c_{\text{kW}}$ [CNY/kW] 为充放功率单价，CRF 为资本回收系数 (capital recovery factor)。

### 4.2 套利收益的边际递减

储热容量对套利收益的贡献存在**边际递减**：

- **前 4 小时容量的套利价值最大**：捕获了最陡的峰谷价差 (晚间高峰 17:00--21:00，谷电 23:00--03:00 充电，间隔 ~6h)
- **4--8 小时捕获剩余大部分价值**：覆盖次高峰 (早高峰 09:00--12:00) 和跨日低谷的价差
- **超过 12 小时容量**：增量套利价值迅速衰减。原因：(a) 更长间隔的自放热损失累积；(b) 剩余价差已被更短间隔的循环捕获；(c) 更长时间尺度的电价-负荷相关性减弱

LP 的输出直接回答了"对该 TOU 电价和该负荷形态，最优储热规模是多少？"这一问题 -- 不需预设容量，不需启发式规则。边际递减曲线由 LP 的对偶变量自然描绘：$\text{SOC 约束影子价格} \times Q_{\text{dis}}(E_{\max})$ 随 $E_{\max}$ 增加而递减。

### 4.3 TTES 日调节 vs. PTES 季节调节的经济学差异

| 维度 | TTES (常压水箱) | PTES (坑式储热) |
|------|----------------|-----------------|
| RTE $\eta_{\text{RTE}}$ | 0.85--0.95 | 0.62--0.75 |
| 储存周期 $\tau$ | 4--24 h | 3--6 个月 |
| CAPEX 容量 ($c_{\text{kWh}}$) | 150--250 CNY/kWh | 20--80 CNY/kWh |
| CAPEX 功率 ($c_{\text{kW}}$) | 50--100 CNY/kW | 200--400 CNY/kW |
| 年循环次数 | 150--365 | 1--2 |
| 自放热率 $\sigma$ | 0.005--0.02 h$^{-1}$ | 0.0005--0.002 h$^{-1}$ |
| 套利机制 | 日内峰谷价差 | 季节性电价/需求差 |
| 投资 LP 的典型日需求 | $K \geq 12$ (日调节) | $K \geq 24$ (跨季节) |

PTES 的套利逻辑不同于 TTES：PTES 的季节性套利依赖**季节性电价差异** (如夏季谷电价格低于冬季峰电) 或**季节性热需求差异** (夏季负荷低、冬季负荷高 -- 夏季充电、冬季放热)。中国北方供暖季长达 5 个月，PTES 的季节性套利利用了跨季节的时间尺度 -- 这是典型日聚类数必须 $K \geq 24$ (而非日调节的 $K = 12$) 的根本原因：C13 约束需要足够的典型日以跨接供暖季内不同月份的需求和电价模式。

### 4.4 灵敏度：RTE 与电价价差对套利收益的影响

**RTE 灵敏度** (固定 $p_{\text{peak}} / p_{\text{valley}} = 3.0$，COP 取典型值)：

| $\eta_{\text{RTE}}$ | 单位套利节省 $\Delta c$ [CNY/MWh] | 年化收益 [万 CNY/yr] | 状态 |
|---------------------|-----------------------------------|----------------------|------|
| 0.95 | 283 | 64.1 | 优秀 TTES |
| 0.88 | 274 | 62.1 | TTES 标称值 |
| 0.75 | 252 | 57.1 | PTES 日调节等效 |
| 0.65 | 229 | 51.9 | PTES 跨季节 |
| 0.50 | 178 | 40.3 | 套利微利 |

$\eta_{\text{RTE}} < 0.60$ 时套利边际利润可能不抵储热增量投资和运维成本。

**电价价差灵敏度** (固定 $\eta_{\text{RTE}} = 0.85$，固定谷电价 300 CNY/MWh)：

| 峰谷比 | 峰电价 [CNY/MWh] | 年化收益 [万 CNY/yr] |
|--------|------------------|----------------------|
| 2.0 | 600 | 29.2 |
| 3.0 | 900 | 56.4 |
| 4.0 | 1200 | 83.6 |
| 5.0 | 1500 | 110.8 |

$\Delta c \propto (p_{\text{peak}} - p_{\text{valley}} / \eta_{\text{RTE}})$ -- 近似线性于峰电价。若未来峰谷比从 3:1 拉大至 5:1 (部分省份已试点)，套利收益约翻倍。这一政策情景在 LP 中可直接通过修改 `electricity_price_profile` 数组实现，不需改动任何约束工厂。

---

## 5. 套利对碳减排的协同效应

### 5.1 电网边际排放因子的时间异质性

储热套利通常由成本驱动 (谷电便宜，峰电昂贵)，但谷电的**碳排放强度**往往也低于峰电的边际排放强度 -- 原因是中国北方电网夜间风电渗透率较高，白天煤电边际机组占比更大。这意味着以成本最小化为目标的储热套利，同时也将热泵用电从高碳峰电转向低碳谷电，产生**减排协同效应**。

在项目模型中，这一效应由以下参数捕获：

- `grid_emission_factor_tCO2_per_MWh` (EconomicParams)：电网平均排放因子，用于计算购电的碳排放
- `electricity_price_profile` 与排放因子的**相关性**：如果 $p_t$ 低时电网边际排放因子也低，则成本驱动的套利自动贡献减排 -- 这是"免费"的减排，在 $\varepsilon$-约束 Pareto 前沿上位于"零额外成本"区域

### 5.2 量化"免费减排"vs."付费减排"

在 $\varepsilon$-约束法 (P2) 构造的 Pareto 前沿上，可区分两种减排：

- **"免费"减排 (cost-saving emission reduction)**：储热套利将热泵用电从高电价/高排放时段 (峰) 移至低电价/低排放时段 (谷)，同时降低了成本和排放。这在 Pareto 前沿上表现为同时向低成本-低排放方向移动
- **"付费"减排 (cost-increasing emission reduction)**：进一步减排需要额外投资 (更大储热容量、更多热泵容量替代 CHP)，成本上升

**量化方法**：构造两个反事实：

1. 无储热 (储热容量强制为零)：无套利，成本和排放均为基准
2. 有储热但固定电价 (无 TOU 价差)：储热仅用于削峰，不用于套利

$(1) - (2)$ 的差 = **储热削峰的减排贡献** (非套利)；$(2) - 实际解$ 的差 = **套利专属的减排贡献** (由 TOU 价差驱动)。两者均可在 Pareto 分析中定量分解。

### 5.3 局限性

当电网夜间以煤电为基荷时 (如中国三北地区冬季供暖季，风电弃风但煤电仍高负荷运行)，谷电的边际排放因子与峰电差异不大 -- 这种情况下套利的减排协同效应减弱。`grid_emission_factor_tCO2_per_MWh` 目前的实现为**时间均匀值** (不随时段变化)，这意味着在当前 LP 中碳成本与电价成本之间不存在时段结构性的权衡 -- LP 只看总碳排放，不区分排放发生的时段。若需精确捕获时段性碳排放差异，需将排放因子也设为逐时数组 (类似 `electricity_price_profile`)，这是未来扩展点。

---

## 6. 在项目代码中的位置

### 6.1 数据流

```
contracts/scenario.py
  EconomicParams
  ├─ electricity_price_profile: list[float] | None  ← TOU 逐时电价
  └─ electricity_price_CNY_per_MWh: float           ← 统一电价 (fallback)
       │
       ▼
thermanexus/optimization/_base_model.py
  → m.electricity_price[t]: Pyomo Param              ← 注入 LP 模型
       │
       ▼
thermanexus/optimization/objectives.py
  build_cost_objective(model, config):
    OPEX_elec = Σ p[t] · P_grid(t) · Δt              ← 电力成本项 (第 85 行附近)
       │
       ▼
thermanexus/optimization/constraints/_electric_balance.py  (C11)
  P_grid = Σ CHP_elec + P_import - P_export - Σ CC_elec    ← 电网购电定义
       │
       ▼
thermanexus/optimization/constraints/_storage.py  (C3)
  SOC[t+1] = SOC[t]·(1-σ) + η·P_chg(t) - P_dis(t)        ← 储热动力学
       │
       ▼
thermanexus/optimization/constraints/_seasonal_storage.py  (C13)
  跨典型日 SOC 连续性 → 季节级套利                          ← 投资 LP 跨周期
```

### 6.2 关键文件清单

| 文件 | 内容 | 套利角色 |
|------|------|---------|
| `contracts/scenario.py:251` | `EconomicParams.electricity_price_profile` | TOU 电价时序信号输入 |
| `thermanexus/optimization/objectives.py:85` | 电力成本项 $\sum p_t \cdot P_t^{\text{grid}}$ | 套利目标 -- 成本差 = 节省 |
| `thermanexus/optimization/constraints/_storage.py` | C3 SOC 递推 + 充放上下界 | 允许热量时间平移 |
| `thermanexus/optimization/constraints/_electric_balance.py` | C11 电网购电功率定义 | 电价信号与热泵用电桥接 |
| `thermanexus/optimization/constraints/_seasonal_storage.py` | C13 跨典型日 SOC 连续 | 季节级套利 (投资 LP 需要 $K \geq 24$) |
| `docs/derivations/algorithm/22-tou-storage-arbitrage.md` | 推导 22 | 套利最优条件完整推导 |
| `reports/260624/tutorial/P5-heat-sources-and-storage.md` | P5 储热技术参数 | TTES/PTES 的 RTE, CAPEX, 寿命等 |
| `reports/260624/tutorial/P2-advanced-linear-programming.md` | P2 对偶 + Pareto | $\varepsilon$-约束法量化套利减排 |
| `docs/design/architecture-overall.md` | 架构文档第 3.3.2 节 | 储热类型定义 (短期/日调节/季节) |

---

## 7. 习题

### 7.1 热成本计算与套利门槛

某区域采用三段式 TOU 电价：谷 0.32 CNY/kWh、平 0.68 CNY/kWh、峰 0.98 CNY/kWh。空气源热泵在三个时段的 COP 分别为 2.8 (谷/夜间)、3.0 (平)、3.2 (峰/日间)。

(a) 计算三个时段的产热成本 $c_t^{\text{heat}}$ [CNY/MWh_thermal]。

(b) 若采用 TTES 常压水箱储热 (充放 RTE $\eta_{\text{RTE}}^{\text{充放}} = 0.81$)，计算谷充峰放的最小峰谷电价比门槛 (式 7)。实际峰谷比 0.98/0.32 = 3.06 是否满足？谷充平放呢？

(c) TTES 容量单价 200 CNY/kWh，设计寿命 25 年，折现率 5%。计算资本回收系数 CRF 和年化 CAPEX [CNY/kWh/yr]。若年循环 150 次 (整个供暖季每天一次)，计算每次循环的 CAPEX 成本 [CNY/kWh_thermal]。与谷充峰放的单位套利利润 (式 6) 相比，套利净利是否为正？

### 7.2 PTES 季节套利 vs. TTES 日套利

(a) PTES 坑式储热 RTE = 0.68，TTES RTE = 0.88。两者的 RTE 差如何影响单位套利利润？仅从 RTE 角度，TTES 是否总是优于 PTES 做套利？

(b) PTES 季节套利的套利周期为 3--6 个月 (夏季充电，冬季放电)。年循环仅 1--2 次，而 TTES 日循环每年 150--365 次。解释为什么 PTES 容量单价 (~50 CNY/kWh) 远低于 TTES (~200 CNY/kWh) 对套利经济学的意义 -- 即为什么 PTES 可以靠更低容量单价弥补更少循环次数？

(c) 在投资 LP 中，PTES 季节套利要求 $K \geq 24$ 个典型日 (而 TTES 日套利仅需 $K \geq 12$)。解释典型日数量 ~ 时间分辨率和套利行为之间的关系：为什么更长储存周期要求更细的时间聚合粒度？

### 7.3 思考题：套利涌现性的验证

你如何设计一个最小 LP 测试用例来验证"套利是涌现行为而非硬编码规则"这一命题？具体说明：
- 需要多少时段？(建议 4--6)
- 电价如何设定才能同时包含"套利盈利"和"套利亏损"两种场景？
- 需要哪些约束？(热平衡、储热动力学、电平衡)
- 预期 LP 在"套利盈利"和"套利亏损"两种电价设定下，储热的充放模式有何不同？

---

## 参考文献

1. 推导 22 -- TOU 电价下储热套利最优条件与年化收益量化. `docs/derivations/algorithm/22-tou-storage-arbitrage.md`
2. 推导 D1 -- 储热能量平衡与 SOC 递推. `docs/derivations/physics/D1-storage-energy-balance.md`
3. 推导 B1 -- 热泵 COP Lorenz-Carnot 模型. `docs/derivations/physics/B1-heat-pump-COP.md`
4. P5 热源与储热. `reports/260624/tutorial/P5-heat-sources-and-storage.md`
5. P2 线性规划进阶：对偶理论、影子价格与 Pareto 前沿. `reports/260624/tutorial/P2-advanced-linear-programming.md`
6. C3 储热动力学约束工厂. `thermanexus/optimization/constraints/_storage.py`
7. C11 电平衡约束工厂. `thermanexus/optimization/constraints/_electric_balance.py`
8. C13 跨周期储热约束工厂. `thermanexus/optimization/constraints/_seasonal_storage.py`
9. EconomicParams 场景经济参数. `contracts/scenario.py`
10. 国家发展改革委. 关于进一步完善分时电价机制的通知. 发改价格〔2021〕1093 号.
11. Wirtz, M., Kivilip, L., Remmen, P., and Muller, D. (2023). 5th Generation District Heating and Cooling: A Modelica-based Techno-economic Assessment. *Applied Energy*, 334, 120644.
12. Gabrielli, P., Gazzani, M., Martelli, E., and Mazzotti, M. (2018). Optimal Design of Multi-energy Systems with Seasonal Storage. *Applied Energy*, 219, 408--424.
