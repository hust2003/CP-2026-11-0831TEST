# P5: 热源与储热 (Heat Sources and Storage)

> 面向数学学院队员的物理建模入门。目标读者：理解优化理论（LP、KKT 条件、对偶变量），但无需供热工程背景。全文约 4,500 字。

---

## 1. 热源技术目录（8 类）

ThermaNexus 建模 8 类候选热源，覆盖中国集中供热系统中全部可行技术路线。每类热源在场景 JSON 中由 `SourceParams` 对象描述，在代码中对应 `physics/heat_source.py` 的 `HeatSource` 子类。下表中的经济参数均取自项目 `config/techno_economic.json` 目录默认值，与架构文档附录 A 一致。

| # | 技术名称 | 供温范围 | 品位 | LCOH (CNY/MWh) | CAPEX (CNY/kW) | 关键特征 |
|---|---------|---------|------|-----------------|-----------------|---------|
| 1 | 燃煤热电联产 (coal_chp) | <= 200 deg C | high | 320 | 6,000 | 基荷必开 (must-run)；背压式；电-热耦合可行域为凸梯形；爬坡率 3%/h；最低负荷 40%；排放因子 0.34 tCO2/MWh |
| 2 | 燃气锅炉 (gas_boiler) | <= 200 deg C | high | 450 | 800 | 快速爬坡调峰 (50%/h)；最低负荷 10%；效率 92%；排放因子 0.20 tCO2/MWh；CAPEX 低但燃料成本高 |
| 3 | 空气源热泵 (air_source_hp) | <= 90 deg C | medium | 150 | 3,500 | COP = f(T_ambient, T_supply) 二维分段线性；Bischi 2014 低温出力折减 (k=0.012, T_ref=7 deg C)；爬坡率 30%/h |
| 4 | 水源热泵 (water_source_hp) | <= 90 deg C | medium | 180 | 4,000 | COP = f(T_source)，水温 2--20 deg C 窄幅范围，COP 稳定 (3.0--4.5)；需江河/湖/地下水体，受 siting 约束 (C10) |
| 5 | 太阳能集热 (solar_thermal) | <= 60 deg C | low | -- | 2,500 | HWB 方程：出力 = f(辐照度, T_ambient)；仅白天可用；无辐照时出力归零；无燃料成本，LCOH 由 CAPEX 主导 |
| 6 | 工业余热 (industrial_waste_heat) | 30--80 deg C | low | 50 | 1,000 | 工艺耦合，出力稳定；温度低（需热泵提级或直供低温末端）；爬坡率仅 10%/h；LCOH 极低 |
| 7 | 生物质锅炉 (biomass_boiler) | <= 150 deg C | high | 280 | 2,200 | 碳中性（IPCC 核算）；爬坡率 8%/h（固体燃料限制）；最低负荷 30%；受燃料供应半径约束 (50 km)；效率 82% |
| 8 | 电锅炉 (electric_boiler) | <= 120 deg C | high | 500 | 600 | 效率 ~99%；全调制范围 (0--100%)；CAPEX 极低但运行成本高（电价驱动）；零直接排放（排放归属电网侧 C11） |

**补充：城市低温余热 (urban waste heat)**。数据中心冷却水、污水源（<= 45 deg C，LCOH ~20 CNY/MWh）可通过直供地板供暖末端（无需经过一次管网），在 C6 约束中作为 `direct_low_grade` 路径处理。此类热源不进入 8 类主目录的高/中品位竞争，而是与低温末端需求 (floor heating demand) 直接匹配。

**从数学角度看此表**：LP 的目标函数包含每类热源的 `opex_variable`（可变运维 + 燃料成本）和 `opex_fixed`（年化固定运维），CAPEX 仅出现在投资 LP 的容量决策变量 `x_new[i,z]` 的年化成本系数中。各类热源的 `ramp_rate` 和 `min_load_pct` 分别转化为爬坡约束 (C5) 和最低出力约束——纯粹的上界/下界线性不等式。

---

## 2. 品位门控机制 (Grade Gating)

### 2.1 品位概念的物理来源

中国集中供热一次管网为标准两管制 (CJJ/T 34-2022)——一根供水管、一根回水管。全管网在时刻 t 只输送一个供水温度 T_supply(t)，不存在多根不同温度的供水管同时运行（假设 H1）。T_supply(t) 由供暖曲线 (heating curve) 根据室外温度 T_out(t) 确定——室外越冷，供温越高。

热源的品位 (grade) 定义为其最高可达到的供水温度 T_max：

- **高品位 (high)**：T_max >= 115 deg C——可在任何天气条件下服务。包括 coal_chp、gas_boiler、biomass_boiler、electric_boiler。
- **中品位 (medium)**：T_max ~ 90 deg C——在温和日至寒冷日服务。包括 air_source_hp、water_source_hp。
- **低品位 (low)**：T_max <= 60 deg C——仅服务低温末端或经热泵提级后进入一次网。包括 solar_thermal、industrial_waste_heat。

### 2.2 逐时供温可行性矩阵

预处理步骤将品位分类转化为 LP 可直接使用的二元矩阵：

```
feasible[i, t] = 1  若 T_max[i] >= T_supply(t)
                 0  否则
```

此矩阵由供暖曲线 (E1) 确定性计算——无误差、无随机性。在寒潮日 (T_out = -15 deg C, T_supply = 115 deg C)，仅高品位热源的 feasible[i,t] = 1；在温和日 (T_out = 5 deg C, T_supply = 69 deg C)，中品位热源的 feasible[i,t] 也变为 1。

### 2.3 C6 约束：涌现式梯级利用

约束 C6 (`_supply_temp.py`) 的形式极为简洁：

```
x_out[t, i, z] <= feasible[i, t] * cap[i, z]      (1)
```

其中 `x_out` 是热源 i 在时刻 t、分区 z 的实际出力，`cap` 是安装容量（投资 LP 中为变量，运行 LP 中为固定参数）。

**关键设计决策** (DECISIONS.md D20)：LP 中不硬编码三品位分配比例。寒潮日的高品位强制与温和日的热泵自动替代并非两条独立规则，而是同一约束 (1) 在不同 feasible 矩阵取值下的两个表现。LP 在可行集内最小化成本——当 T_supply(t) = 69 deg C 时，热泵 feasible 且 LCOH 150 < CHP 320，LP 自动将热泵出力拉满、CHP 出力推至零。梯级利用是成本最小化的涌现行为，不是预设的调度规则。

**案例**：
- 寒潮日 (T_out = -15 deg C, T_supply = 115 deg C)：feasible = [1, 1, 0, 0, 0, 0, 1, 1]（仅高品位可行）。LP 按 LCOH 排序：CHP (320) < 生物质 (280)？注意生物质燃料成本 80 CNY/MWh（opex_variable）使其综合 LCOH 为 280 vs CHP 燃料+可变运维 ~50。但 CHP 是 must-run（最低负荷 40%）——基荷已占，增量负荷由生物质/燃气/电锅炉竞争。LP 自动选择最便宜的 feasible 热源组合。
- 温和日 (T_out = 5 deg C, T_supply = 69 deg C)：feasible = [1, 1, 1, 1, 0, 0, 1, 1]（高+中品位均可行）。LP 自动选择 LCOH 最低的空气源热泵 (150)，CHP 出力可降至最低负荷 (40%) 以下？不——must_run 约束强制最低出力。剩余负荷完全由热泵覆盖。

**数学注释**：feasible[i,t] 是预计算参数（非变量），因此 (1) 是线性不等式——不引入整数变量，不破坏 LP 结构。这是 D20 决策的核心技术依据：一次网单供温使品位可行性退化为 0/1 判断，使问题保持为纯 LP。

### 2.4 C12 约束：高品位源门控（TCES 专用）

热化学储热 (TCES) 的充热过程要求热源温度 >= 150 deg C。约束 C12 (`_high_grade.py`)：

```
x_charge[t, "thermochemical", z] <= sum_{i: T_max[i] >= 150} x_out[t, i, z]   (2)
```

在当前 8 类热源中，仅 coal_chp (<= 200 deg C) 满足此条件。gas_boiler 供温 <= 200 deg C 理论上合格，但需确认设计参数。若场景中无 coal_chp 或高温工业余热，则 TCES 充热量恒为零——LP 自动弃用 TCES（详见第 8 节习题 3）。

---

## 3. 储热技术（4+1 类）

ThermaNexus 建模 4 类主流储热 + 1 类未来技术（TCES）。每类储热在场景 JSON 中由 `StorageParams` 对象描述，在代码中对应 `physics/storage.py` 的 `ThermalStorage` 子类。

| 类型 | 缩写 | 时间尺度 | 自放热率 sigma (%/h) | RTE | 关键特征 | 中国部署 |
|------|------|---------|---------------------|-----|---------|---------|
| 水罐储热 | TTES | 日调节 (diurnal) | 0.2 | 88% | 承压热水罐；C-rate 0.3；技术成熟 | 国电投累计约 100,000 m3 |
| 坑式储热 | PTES | 跨季节 (seasonal) | 0.03--0.05 | 62--75% | 水填充土坑加盖；无 GIS 约束——任何场景均可建；C-rate 无限制 | 济南唐冶 81,000 m3 (2024，清华鉴定"整体国际领先")；张家口黄帝城 23,000 m3 (2018) |
| 钻孔储热 | BTES | 跨季节 | 0.02 | ~70% | 地下钻孔群 (U 型管换热)；需适合地质条件 (GIS 门控)；C-rate 无限制 | 赤峰 468 口井 (2016，全球最大高温 BTES) |
| 含水层储热 | ATES | 跨季节 | 0.03--0.05 | 60--80% | 利用天然含水层注/采热水；需含水层+回灌条件 (GIS 门控)；C-rate ~0.2 | 上海鲜花港 (2015)，中国仅 10--20 套运行 (vs 荷兰 3,000+) |
| 热化学储热 | TCES | 跨季节 (未来) | ~0.01 | 75% | 吸附/化学反应储热；充热需 T >= 150 deg C (C12)；无供热运行案例 | 浙大/清华中试规模 |

**技术优先级排序** (DECISIONS.md D16)：PTES 为默认跨季节储热——济南唐冶运行实证、无 GIS 约束、成本适中。BTES/ATES 作为 GIS 激活选项保留——展示架构将空间数据转化为决策约束的能力。TCES 作为远期选项保留——展示技术前瞻性。

**与电储能的区别**：储热的自放热率 sigma 是连续衰减 (Newton 冷却)，非阶跃式自放热。sigma 量级差异是 RTE 差异的主要决定因素——PTES 的 sigma ~0.03%/h 意味着 6 个月后 SOC 保留约 88%（exp(-0.0003 * 24 * 180) ≈ 0.88），而 TTES 的 sigma 0.2%/h 意味着 24 小时后 SOC 保留约 95%（exp(-0.002 * 24) ≈ 0.953）。

---

## 4. 储热 SOC 动态

### 4.1 通用 SOC 递推方程

所有 5 类储热共享同一 SOC 动态结构 (D1 推导)，在 `physics/storage.py` 的 `SOCRecurrenceCoeffs` 中参数化：

```
SOC_{t+1} = SOC_t * (1 - sigma * Delta_t) + eta_ch * Q^ch_t - (1/eta_dis) * Q^dis_t   (3)
```

各系数的物理来源：

```
alpha = 1 - sigma * Delta_t          (自放热留存率，Delta_t = 1h)
beta  = sqrt(RTE)                    (充热效率)
gamma = 1 / sqrt(RTE)               (放热效率)
```

其中 RTE = eta_ch * eta_dis 为往返效率。对称假设下 eta_ch = eta_dis = sqrt(RTE)。

约束 C3 (`_storage.py`) 在 LP 中实现：

```
x_soc[t+1, s, z] == x_soc[t, s, z] * (1 - sigma_s) + sqrt(RTE_s) * x_charge[t, s, z]
                     - x_discharge[t, s, z] / sqrt(RTE_s)                            (4)
```

**线性性质**：(3) 是线性差分方程——SOC_t、Q^ch_t、Q^dis_t 均为连续变量，系数 alpha、beta、gamma 是物理参数（固定值）。LP 完美兼容。

### 4.2 sigma 的关键性

sigma 是储热选择的核心区分参数。对于日调节储热 (TTES)，sigma ~ 0.2%/h 在 24 小时内导致 ~4.7% 损耗——可接受。对于跨季节储热，PTES sigma ~ 0.03%/h 在 6 个月 (4,320 h) 后理论留存率约为 (1 - 0.0003)^4320 ≈ 27%。实际工程中保温层和水体热分层改善了此值——济南唐冶实测半年热损约 12%。

BTES 的 sigma ~ 0.02%/h 更优——因为地下土壤的热扩散率远低于水面散热。TCES 的 sigma ~ 0.01%/h 理论最优——反应产物常温储存零自放热，仅显热部分有损耗——但技术成熟度最低。

**从数学角度看季节性问题**：若 sigma = 0.03%/h，则 (1 - sigma)^(180*24) = 0.9997^4320 ≈ 0.27。此值偏低，意味着 RTE 主要由自放热决定而非充/放热效率。LP 在决定是否投资 PTES 时，隐式权衡了此衰减成本。

---

## 5. 储能类型选择逻辑

### 5.1 LP 自动选择

LP 不预设哪类储热被选中——所有启用的储热类型均作为候选，LP 通过投资变量 `x_stor_cap[s,z]` 自动分配容量。若某类储热的综合成本（CAPEX 年化 + 运行损耗）在所有可行方案中不具竞争力，其容量将优化至零。

选择由以下因素驱动：
- **经济参数**：CAPEX (CNY/kWh)、固定运维、寿命
- **物理参数**：RTE、sigma、C-rate 上限
- **空间约束** (C10)：PTES 土地面积 ~2--3 m2/MWh、BTES 钻孔密度、ATES 含水层渗透率——来自 `SitingConstraints` per zone

### 5.2 TwoNodeStorage 模型

`physics/piecewise.py` 中的 `TwoNodeStorage` 类提供储热分层物理基础。储热罐体分为热水层（上层）和冷水层（下层），总储能量：

```
E = rho * cp * (V_h * T_h + V_c * T_c)                                            (5)
```

该模型为 LP 提供：(a) 有效储热容量（受分层质量约束）；(b) 充/放热时的 exergy 损失（混合不可逆性）。此模型在 `optimization/constraints/_piecewise.py` 中由 `two_node_storage` 工具工厂消费，与其他 SOS2 工具共享注册机制。

### 5.3 选址约束

C10 (`_siting.py`) 读取每 zone 的 `SitingConstraints`：
- `ptes_max_mwh`：土地面积限制（None = 无限制，默认情况）
- `btes_max_mwh` / `btes_available`：地质条件激活/容量限制
- `ates_max_mwh` / `ates_available`：含水层条件激活/容量限制
- TCES 无空间约束但受 C12 品位门控

不可用技术类别被设为零容量上限——LP 自然排除，无需修改约束逻辑。

---

## 6. 跨季节储热的特殊性

### 6.1 典型日切分带来的问题

投资 LP 使用 k-medoids 选取 K 个典型日（每典型日 = 24 h）。典型日聚类按日切分——每个典型日的 SOC 轨迹独立优化：从 SOC_start[k] 出发，经历 24 小时充放循环，到达 SOC_end[k]。但跨季节储热的本质是"夏季充热、冬季放热"——此跨月行为在单典型日 24 h 窗口内不可见。

### 6.2 C13 约束：跨典型日 SOC 递推

C13 (`_seasonal_storage.py`) 解决了此问题。将 K 个典型日视为依次发生的"代表日"，相邻典型日之间的 SOC 按聚类权重 w_k 衰减传递：

```
SOC_start[k+1, s, z] = SOC_end[k, s, z] * (1 - sigma_s)^(w_k * 24)                (6)
```

其中 w_k 是该典型日代表的实际天数（聚类权重）。此约束仅在投资 LP 且 K = 24（全年 365 天覆盖）且跨季节储热启用时激活。

**周期边界条件**：最后一个典型日 (k = K-1) 的 SOC_end 按剩余天数衰减后与第一个典型日的 SOC_start 闭合——消除"终端效应"（年末 SOC 被优化至零的倾向）。当前 C13 实现中周期闭合由操作 LP 的全时序自然处理。

### 6.3 PTES 为默认选项的依据

PTES 无 GIS 约束——任何场景均可建造，不依赖地质/含水层数据。济南唐冶 81,000 m3 项目提供了中国实证——成本、热损、施工周期均有实际数据支撑。BTES/ATES 保留为 GIS 激活选项——当 CABR 提供地质/含水层数据时，架构可自动评估其可行性并可能因更低的自放热率而被 LP 优先选择。

---

## 7. 在项目代码中的位置

以下列出与 P5 模块直接相关的源文件和关键符号，便于队员在代码中定位：

**配置与参数**：
- `contracts/scenario.py`：`SourceParams`（行 31--91）、`StorageParams`（行 94+）——热源与储热的 Pydantic 数据模型定义
- `thermanexus/config/models.py`：上述符号的 re-export（保持现有 import 路径不变）
- `config/techno_economic.json`：8 类热源 + 5 类储热的技术经济参数目录默认值

**物理模型**：
- `thermanexus/physics/heat_source.py`：`HeatSource` ABC + 8 子类（`CoalCHP`、`GasBoiler`、`AirSourceHP`、`WaterSourceHP`、`SolarThermal`、`IndustrialWasteHeat`、`BiomassBoiler`、`ElectricBoiler`）+ 工厂方法 `from_params()`
- `thermanexus/physics/storage.py`：`ThermalStorage` ABC + 5 子类（`TankStorage`、`PitStorage`、`BoreholeStorage`、`AquiferStorage`、`ThermochemicalStorage`）+ `SOCRecurrenceCoeffs` dataclass + 工厂方法 `from_params()`
- `thermanexus/physics/piecewise.py`：`TwoNodeStorage`——储热双节点温度分层模型

**优化约束**：
- `thermanexus/optimization/constraints/_storage.py`：C3——SOC 递推平衡 + 上下界
- `thermanexus/optimization/constraints/_supply_temp.py`：C6——供水温度可行性矩阵约束
- `thermanexus/optimization/constraints/_high_grade.py`：C12——TCES 高品位热源门控
- `thermanexus/optimization/constraints/_seasonal_storage.py`：C13——跨典型日 SOC 传递
- `thermanexus/optimization/constraints/_siting.py`：C10——储热选址约束（PTES/BTES/ATES 空间可行性）

**关键设计决策**：
- `DECISIONS.md` D16——跨季节储热技术目录重构（PTES 替代 ATES 为默认）
- `DECISIONS.md` D20——exergy 级联 LP 约束形式（逐时供温可行性 vs 三带刚性分配）
- `docs/design/key-assumptions.md` H1——一次网单供温假设（品位门控的物理前提）
- `docs/design/architecture-overall.md` 附录 A——完整技术经济参数表

### 7.1 延伸阅读——相关推导

- [`热泵 COP 模型`](../derivations/physics/B1-heat-pump-cop.md) —— 热泵 COP 随 T_ambient 和 T_supply 的变化曲面、Carnot 基准 COP × 㶲效率的物理模型
- [`CHP 电-热可行域`](../derivations/physics/B2-chp-feasible-region.md) —— CHP 电-热可行域：背压/抽凝机组的凸多边形约束
- [`太阳能集热器效率曲线`](../derivations/physics/B3-solar-thermal-collector.md) —— 太阳能集热器效率曲线与冬季低容量因子的物理原因
- [`燃烧热源`](../derivations/physics/B4-combustion-sources.md) —— 燃烧热源（燃气/生物质/燃煤）的热效率与碳排放因子
- [`工业余热与电锅炉`](../derivations/physics/B5-waste-heat-electric-boiler.md) —— 工业余热与电锅炉的热力学特征与供温约束
- [`储热 SOC 能量平衡`](../derivations/physics/D1-storage-energy-balance.md) —— 储热 SOC 递推方程：自放热、充放效率、C-rate 的物理推导
- [`热化学储热 (TCES)`](../derivations/physics/D2-thermochemical-storage.md) —— TCES 热化学储热的充放电化学动力学与高品位充电门控
- [`SOC 递推系数拆分`](../derivations/physics/D3-soc-recurrence-coefficient-splitting.md) —— SOC 递推系数 α/β/γ 的物理拆分：自放热项、充电项、放电项的独立参数化
- [`C13 跨典型日 SOC 传递`](../derivations/algorithm/24-cross-typical-day-soc-carryover.md) —— C13 跨典型日 SOC 传递：K=24 全年覆盖时的相邻日 SOC 链接与周期边界条件

---

## 8. 习题

**习题 1：寒潮日可行性判定与 LP 调度排序**

已知某寒潮日 (T_out = -12 deg C) 的供水温度 T_supply = 108 deg C。场景中有 5 类热源：coal_chp (T_max = 200 deg C, LCOH = 320), gas_boiler (T_max = 200 deg C, LCOH = 450), air_source_hp (T_max = 90 deg C, LCOH = 150), electric_boiler (T_max = 120 deg C, LCOH = 500), industrial_waste_heat (T_max = 80 deg C, LCOH = 50)。

(a) 列出 feasible[i,t] = 1 的热源集合（高品位和中品位分别判定）。
(b) 假设 CHP 作为 must-run 已经贡献了其最低负荷（40% of capacity），增量需求为 50 MW。LP 将选择哪类热源满足增量负荷？说明推理。
(c) 若次日转为温和天气 T_supply = 72 deg C，feasible 集合如何变化？LP 的调度顺序如何变化？

**习题 2：SOC 自放热计算**

某 TTES 储热罐 SOC_0 = 500 MWh，sigma = 0.2%/h，RTE = 88%。无充放热操作。

(a) 计算 24 小时后的 SOC_24（使用精确指数衰减公式）。
(b) 与线性近似 SOC_24 ≈ SOC_0 * (1 - 24 * sigma) 对比，误差百分比是多少？
(c) 同一条件下改用 PTES (sigma = 0.03%/h, RTE = 68%)：重复 (a)(b)。为什么线性近似在 PTES 场景下精确度更高？
(d) 基于 (c) 的结果，估算 PTES 在 6 个月 (180 天) 后的 SOC 留存率。此值是否仍使跨季节储热在经济上可行？提示：假设夏季充热成本 50 CNY/MWh，冬季供热价值 320 CNY/MWh（替代 CHP 的 LCOH）。

**习题 3：TCES 的品位门控条件**

某场景包含 gas_boiler (T_max = 200 deg C)、air_source_hp (T_max = 90 deg C)、solar_thermal (T_max = 60 deg C)。启用了 thermochemical storage (TCES)。

(a) TCES 的充热温度门槛是多少（查阅代码 `physics/storage.py` 类 `ThermochemicalStorage`）？
(b) 该场景中有哪些热源满足 C12 约束的高品位门槛？gas_boiler 的 `grade` 是 "high"，但此标签仅仅表示 >= 115 deg C——C12 的门槛是 150 deg C。gas_boiler 的 T_max 为 200 deg C，是否满足？
(c) 若场景中所有热源 T_max < 150 deg C，C12 约束的效果是什么？TCES 的投资容量将被 LP 优化至多少？
(d) 讨论：为什么 TCES 的充热门槛是 150 deg C 而非 115 deg C？（提示：查阅推导 D2——热化学储热的吸附/反应热力学要求高温驱动。）

**习题 4：约束的线性性质与 LP 影响**

(a) 验证 C3（SOC 递推）方程 (3) 对所有变量 (SOC, Q^ch, Q^dis) 都是线性的。变量 `x_soc` 出现在方程两侧是否破坏线性？说明原因。
(b) C6（供温可行性）中 feasible[i,t] 是预计算参数（决策前确定）。若 feasible 是变量（取决于 LP 内部决策，如是否预热管网），约束将如何变化？是否会引入非线性或整数变量？
(c) C13（跨典型日 SOC）的衰减因子 (1 - sigma)^(w_k * 24) 是参数还是变量？它在 LP 构建时计算还是求解中计算？

---

*P5 教程 · 2026-07-01 · ThermaNexus 数学物理模块*
